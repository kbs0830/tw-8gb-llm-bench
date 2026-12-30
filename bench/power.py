"""顯卡遙測：單一常駐 nvidia-smi 行程，要求每 100 毫秒回報一次。

能耗 = 功率對時間的梯形積分；淨耗電 = 總耗電 - 靜置功率 × 時間。
"""

from __future__ import annotations

import subprocess
import threading
import time
from bisect import bisect_left
from dataclasses import dataclass


@dataclass(frozen=True)
class Sample:
    t: float  # time.monotonic()
    watts: float
    temp: float
    mem_mb: float
    util: float


def integrate_joules(samples: list[Sample], t0: float, t1: float) -> float:
    """梯形積分 [t0, t1]；兩端點用線性內插（範圍外則取最近值）。"""
    if not samples or t1 <= t0:
        return 0.0
    times = [s.t for s in samples]

    def at(t: float) -> float:
        i = bisect_left(times, t)
        if i == 0:
            return samples[0].watts
        if i == len(samples):
            return samples[-1].watts
        a, b = samples[i - 1], samples[i]
        return a.watts + (b.watts - a.watts) * (t - a.t) / (b.t - a.t) if b.t > a.t else b.watts

    points = [(t0, at(t0))] + [(s.t, s.watts) for s in samples if t0 < s.t < t1] + [(t1, at(t1))]
    return sum((b[0] - a[0]) * (a[1] + b[1]) / 2 for a, b in zip(points, points[1:]))


def median(values: list[float]) -> float:
    v = sorted(values)
    n = len(v)
    return (v[n // 2] + v[(n - 1) // 2]) / 2


class Sampler:
    QUERY = "power.draw.instant,temperature.gpu,memory.used,utilization.gpu"

    def __init__(self, interval_ms: int = 100):
        self.interval_ms = interval_ms
        self.samples: list[Sample] = []
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    def start(self) -> None:
        self._proc = subprocess.Popen(
            ["nvidia-smi", "--id=0", f"--query-gpu={self.QUERY}", "--format=csv,noheader,nounits",
             f"--loop-ms={self.interval_ms}"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1,
        )
        threading.Thread(target=self._read, args=(self._proc,), daemon=True).start()
        deadline = time.monotonic() + 5
        while not self.samples:
            if time.monotonic() > deadline:
                raise RuntimeError("nvidia-smi 沒有回傳功率讀數")
            time.sleep(0.05)

    def _read(self, proc: subprocess.Popen) -> None:
        assert proc.stdout
        for line in proc.stdout:
            try:
                w, temp, mem, util = (float(x) for x in line.split(","))
            except ValueError:
                continue
            with self._lock:
                self.samples.append(Sample(time.monotonic(), w, temp, mem, util))

    def window(self, t0: float, t1: float, pad: float = 0.5) -> list[Sample]:
        with self._lock:
            return [s for s in self.samples if t0 - pad <= s.t <= t1 + pad]

    def latest(self) -> Sample:
        with self._lock:
            last = self.samples[-1]
        if time.monotonic() - last.t > 5:  # 取樣行程掛了就重開
            self.stop()
            self.samples = []
            self.start()
            return self.samples[-1]
        return last

    def trim(self, keep_s: float = 900) -> None:
        with self._lock:
            cut = time.monotonic() - keep_s
            self.samples = [s for s in self.samples if s.t >= cut]

    def stop(self) -> None:
        if self._proc:
            self._proc.terminate()  # 只結束自己開的行程
            self._proc.wait(timeout=5)
            self._proc = None


def gpu_label() -> str:
    """例如 rtx3070-8gb；不含主機名稱或序號。"""
    out = subprocess.check_output(
        ["nvidia-smi", "--id=0", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"],
        text=True, timeout=10)
    name, mem, _ = (x.strip() for x in out.split(","))
    short = name.lower().replace("nvidia", "").replace("geforce", "").replace(" ", "")
    return f"{short}-{round(float(mem) / 1024)}gb"


def driver_version() -> str:
    return subprocess.check_output(
        ["nvidia-smi", "--id=0", "--query-gpu=driver_version", "--format=csv,noheader"], text=True, timeout=10).strip()


def free_ram_gb() -> float | None:
    try:
        import ctypes

        class MemStatus(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (n, ctypes.c_ulonglong) for n in
                ("total", "avail", "total_page", "avail_page", "total_virtual", "avail_virtual", "avail_ext")]

        st = MemStatus()
        st.length = ctypes.sizeof(st)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
        return st.avail / 1024**3
    except AttributeError:  # 非 Windows
        try:
            with open("/proc/meminfo", encoding="ascii") as f:
                return int(next(x for x in f if x.startswith("MemAvailable")).split()[1]) / 1024**2
        except OSError:
            return None
