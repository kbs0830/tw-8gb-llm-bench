"""v2：同一題連續推理的耗電量測，以及正確率重跑。方法見 docs/METHODOLOGY_V2.md。

python -m bench.v2 --deadline 07:20
"""

from __future__ import annotations

import argparse
import ctypes
import json
import random
import statistics
import sys
import time
import urllib.error
from pathlib import Path

from bench import power, report, runner
from bench.client import Client
from bench.grader import grade

PHASE1 = ("gemma3:1b", "gemma3:4b")
ROUNDS = 5
SEED = 20261231


class Plan:
    baseline_s = 10.0
    tail_s = 3.0
    segment_s = 25.0
    min_reps = 3
    stable_timeout_s = 300.0
    stable_temp_s = 30.0
    stable_power_s = 10.0


def energy_counter():
    """回傳讀取累積能量（焦耳）的函式；讀不到回傳 None。"""
    try:
        nvml = ctypes.CDLL("nvml.dll" if sys.platform == "win32" else "libnvidia-ml.so.1")
        handle = ctypes.c_void_p()
        if nvml.nvmlInit_v2() or nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle)):
            return None

        def read():
            value = ctypes.c_ulonglong()
            if nvml.nvmlDeviceGetTotalEnergyConsumption(handle, ctypes.byref(value)):
                return None
            return value.value / 1000

        return read if read() is not None else None
    except (OSError, AttributeError):
        return None


def cpu_times() -> tuple[int, int] | None:
    """（忙碌, 總計）；只有 Windows。"""
    try:
        idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
        ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
    except AttributeError:
        return None
    total = kernel.value + user.value  # kernel 已含 idle
    return total - idle.value, total


def cpu_percent(a, b) -> float | None:
    if not a or not b or b[1] == a[1]:
        return None
    return round(100 * (b[0] - a[0]) / (b[1] - a[1]), 1)


def wait_stable(sampler, plan) -> list[str]:
    start = time.monotonic()
    while True:
        time.sleep(min(plan.stable_temp_s, plan.stable_timeout_s))
        now = time.monotonic()
        temps = [s.temp for s in sampler.window(now - plan.stable_temp_s, now, pad=0)]
        recent = sampler.window(now - plan.stable_power_s, now, pad=0)
        if (temps and recent and max(temps) - min(temps) <= 1
                and statistics.pstdev(s.watts for s in recent) < 2
                and statistics.fmean(s.util for s in recent) < 15):
            return []
        if now - start >= plan.stable_timeout_s:
            return ["unstable_start"]


def measure(client, sampler, counter, model, task, reps, plan) -> dict:
    """一段：基線 → 背靠背推理 → 尾段。reps=None 時由時間決定次數。"""
    flags = runner.wait_ready(client, sampler, model, runner.Guard())
    b0, e0 = time.monotonic(), counter() if counter else None
    time.sleep(plan.baseline_s)
    b1, e1 = time.monotonic(), counter() if counter else None
    base = sampler.window(b0, b1, pad=0)
    idle = power.median([s.watts for s in base])
    cpu0 = cpu_times()
    replies, tokens = [], 0
    t0 = time.monotonic()
    i = 0
    while (i < reps) if reps else (i < plan.min_reps or time.monotonic() - t0 < plan.segment_s):
        res = client.chat(model, f"編號{i:04d}。{task['system']}", task["prompt"])
        replies.append(res["reply"])
        tokens += res["eval_count"] or 0
        i += 1
    time.sleep(plan.tail_s)
    end, e2 = time.monotonic(), counter() if counter else None
    cpu = cpu_percent(cpu0, cpu_times())
    samples = sampler.window(t0, end)
    gross = power.integrate_joules(samples, t0, end)
    mine = next((m for m in client.loaded() if m["name"] == model), None)
    if runner.foreign_models(client, model):
        flags.append("foreign_model_loaded")
    if cpu is not None and cpu > 50:
        flags.append("cpu_busy")
    row = {
        "id": task["id"], "reps": i, "window_s": round(end - t0, 2), "idle_w": round(idle, 2),
        "idle_w_sd": round(statistics.pstdev(s.watts for s in base), 2),
        "gross_mwh_per_query": round(gross / 3.6 / i, 4),
        "net_mwh_per_query": round((gross - idle * (end - t0)) / 3.6 / i, 4),
        "tokens_per_query": round(tokens / i, 1), "cpu_percent": cpu,
        "temp_max_c": max(s.temp for s in samples), "offloaded": None if not mine else mine["size_vram"] < mine["size"],
        "distinct_replies": len(set(replies)), "flags": flags,
    }
    if e0 is not None and e1 is not None and e2 is not None:
        idle_counter = (e1 - e0) / (b1 - b0)
        # 累積能量的區間從基線結束起算，和 t0 相差不到幾毫秒
        row["counter_net_mwh_per_query"] = round((e2 - e1 - idle_counter * (end - b1)) / 3.6 / i, 4)
    return row


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def summarize(rows: list[dict], rounds: int, key: str = "net_mwh_per_query") -> dict | None:
    per_round = [[r for r in rows if r["round"] == k] for k in range(1, rounds + 1)]
    if any(len(x) != len(runner.REPEAT_IDS) or any(key not in r for r in x) for x in per_round):
        return None
    totals = [round(sum(r[key] for r in x), 3) for x in per_round]
    per_q = [[r[key] for r in rows if r["id"] == q] for q in runner.REPEAT_IDS]
    q_cv = [runner.cv(v) for v in per_q if statistics.fmean(v) > 0]
    return {
        "round_totals_mwh": totals, "mean_query_mwh": round(statistics.fmean(totals) / len(runner.REPEAT_IDS), 3),
        "cv": round(runner.cv(totals), 4), "limit": runner.CV_LIMIT, "pass": runner.cv(totals) < runner.CV_LIMIT,
        "per_question_cv_median": round(statistics.median(q_cv), 4), "per_question_cv_max": round(max(q_cv), 4),
    }


def energy(client, sampler, counter, models, out: Path, hardware, deadline, plan=Plan, rounds=ROUNDS) -> dict:
    """量 models 各 rounds 輪（順序打亂），回傳各模型摘要（沒量完為 None）。"""
    tasks = {t["id"]: t for t in runner.load_tasks() if t["id"] in runner.REPEAT_IDS}
    paths = {m: runner.inside(out, "tmp", f"v2-{runner.safe(m)}.jsonl") for m in models}
    for k in range(1, rounds + 1):
        rng = random.Random(SEED + k)
        order = rng.sample(list(models), len(models))
        ids = rng.sample(list(runner.REPEAT_IDS), len(runner.REPEAT_IDS))
        for model in order:
            rows = read_jsonl(paths[model])
            todo = [q for q in ids if not any(r["round"] == k and r["id"] == q for r in rows)]
            if not todo:
                continue
            if deadline and runner.dt.datetime.now() >= deadline:
                break
            paths[model].parent.mkdir(parents=True, exist_ok=True)
            runner.wait_ready(client, sampler, model, runner.Guard())
            runner.warm_up(client, model)
            start_flags = wait_stable(sampler, plan)
            for q in todo:
                if deadline and runner.dt.datetime.now() >= deadline:
                    break
                reps = next((r["reps"] for r in rows if r["id"] == q and r["round"] == 1), None)
                try:
                    row = measure(client, sampler, counter, model, tasks[q], reps, plan)
                    if "foreign_model_loaded" in row["flags"]:
                        row = measure(client, sampler, counter, model, tasks[q], reps or row["reps"], plan)
                        row["flags"].append("remeasured")
                except (TimeoutError, RuntimeError, urllib.error.URLError, ConnectionError) as e:
                    runner.log(f"{model} r{k} {q} 失敗：{type(e).__name__}")
                    continue
                row.update(round=k, order=order.index(model) + 1)
                row["flags"] += start_flags
                with paths[model].open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
                sampler.trim()
            client.unload(model)
            runner.log(f"{model} 第 {k} 輪結束")
    result = {}
    for model in models:
        rows = read_jsonl(paths[model])
        summary = summarize(rows, rounds)
        result[model] = summary
        doc = {**runner.meta(client, model, hardware), "method": "v2", "rounds": rounds, "complete": bool(summary),
               "summary": summary, "counter_summary": summarize(rows, rounds, "counter_net_mwh_per_query"),
               "results": rows}
        doc.update(baseline_s=plan.baseline_s, tail_s=plan.tail_s)
        report.write(runner.inside(out, runner.safe(hardware), f"energy-v2-{runner.safe(model)}.json"), doc)
        runner.log(f"{model} CV={summary['cv']:.2%}" if summary else f"{model} 未量完")
    return result


def rerun(client, sampler, models, out: Path, hardware, deadline) -> None:
    tasks = runner.load_tasks()
    for model in models:
        info = runner.meta(client, model, hardware)
        path = runner.inside(out, runner.safe(hardware), f"rerun2-{runner.stem_for(model, info['quant'], False)}.json")
        if path.exists() or (deadline and runner.dt.datetime.now() >= deadline):
            continue
        runner.wait_ready(client, sampler, model, runner.Guard())
        runner.warm_up(client, model)
        rows = []
        for task in tasks:
            flags = runner.wait_ready(client, sampler, model, runner.Guard())
            row = {"id": task["id"], "category": task["category"], "flags": flags}
            try:
                res = client.chat(model, task["system"], task["prompt"])
                row.update(grade(task["grader"], res["reply"]), reply=res["reply"])
            except (TimeoutError, RuntimeError, urllib.error.URLError, ConnectionError) as e:
                row.update(passed=False, format_ok=False, reply="", error=type(e).__name__)
            rows.append(row)
            sampler.trim()
        client.unload(model)
        correct = sum(r["passed"] for r in rows)
        report.write(path, {**info, "run": 2, "complete": True, "correct": correct, "results": rows})
        runner.log(f"重跑 {model} 答對 {correct}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url", default="http://127.0.0.1:11434")
    ap.add_argument("--deadline")
    ap.add_argument("--out", type=Path, default=runner.ROOT / "results")
    args = ap.parse_args(argv)
    client = Client(args.url)
    deadline = runner.parse_deadline(args.deadline)
    infos = sorted(client.models(), key=lambda m: m.get("size", 0))
    names = [m["name"] for m in infos if "completion" in client.capabilities(m["name"])]
    lock = runner.lock()
    sampler = power.Sampler()
    try:
        hardware = power.gpu_label()
        sampler.start()
        rerun(client, sampler, names, args.out, hardware, deadline)
        counter = energy_counter()
        first = energy(client, sampler, counter, PHASE1, args.out, hardware, deadline)
        if all(s and s["pass"] for s in first.values()):
            runner.log("第一階段通過，量其餘模型")
            energy(client, sampler, counter, [n for n in names if n not in PHASE1], args.out, hardware, deadline)
        else:
            runner.log("第一階段未通過或未量完，停止")
    finally:
        sampler.stop()
        lock.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
