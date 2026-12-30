"""評測主程式。用法：python -m bench.runner --help

單行程、單題排隊；每題：靜置 5 秒量基線 → 推理 → 再錄 3 秒尾段。
中斷後重跑同一指令會接著做（--fresh 重來）。
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import re
import statistics
import sys
import tempfile
import time
import urllib.error
from pathlib import Path

from bench import power, report
from bench.client import OPTIONS, Client
from bench.grader import grade

ROOT = Path(__file__).resolve().parent.parent
TASKS = ROOT / "bench" / "tasks" / "v1.jsonl"
REPEAT_IDS = tuple(f"{c}-{i:02d}" for c in ("tool", "transit", "compliance", "zhtw", "abstain") for i in (1, 2))
CV_LIMIT = 0.05


class Guard:
    """事先定好的門檻（見 docs/METHODOLOGY.md），不要在量完之後調整。"""

    baseline_s = 5.0
    tail_s = 3.0
    busy_util = 15.0  # 基線期間平均 GPU 使用率超過就視為有人在用
    busy_retries = 3
    temp_pause = 83.0
    temp_resume = 70.0
    ram_min_gb = 6.0
    foreign_wait_s = 900.0
    poll_s = 15.0


def log(msg: str) -> None:
    print(f"{dt.datetime.now():%H:%M:%S} {msg}", flush=True)


def load_tasks(path: Path = TASKS) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x]


def foreign_models(client: Client, model: str) -> list[str]:
    return [m["name"] for m in client.loaded() if m["name"] != model]


def wait_ready(client: Client, sampler, model: str, guard: Guard) -> list[str]:
    flags = []
    waited = 0.0
    while True:
        ram = power.free_ram_gb()
        if ram is not None and ram < guard.ram_min_gb:
            log(f"可用記憶體 {ram:.1f} GB，低於下限，暫停")
        elif sampler.latest().temp > guard.temp_pause:
            log(f"顯卡 {sampler.latest().temp:.0f}°C，冷卻到 {guard.temp_resume:.0f}°C")
            while sampler.latest().temp > guard.temp_resume:
                time.sleep(guard.poll_s)
            continue
        elif (others := foreign_models(client, model)) and waited < guard.foreign_wait_s:
            if not waited:
                log(f"有其他模型在用顯卡：{others}，等它卸載")
            waited += guard.poll_s
        else:
            if foreign_models(client, model):
                flags.append("foreign_model_loaded")
            return flags
        time.sleep(guard.poll_s)


def baseline(sampler, guard: Guard) -> tuple[float, float, list[str]]:
    for _ in range(guard.busy_retries):
        t0 = time.monotonic()
        time.sleep(guard.baseline_s)
        seg = sampler.window(t0, time.monotonic(), pad=0)
        busy = statistics.fmean(s.util for s in seg) > guard.busy_util
        if not busy:
            break
        time.sleep(guard.poll_s)
    watts = [s.watts for s in seg]
    return power.median(watts), statistics.pstdev(watts), ["busy_baseline"] if busy else []


def run_one(client: Client, sampler, model: str, task: dict, guard: Guard) -> dict:
    flags = wait_ready(client, sampler, model, guard)
    idle_w, idle_sd, more = baseline(sampler, guard)
    flags += more
    row = {"id": task["id"], "category": task["category"], "idle_w": round(idle_w, 2), "idle_w_sd": round(idle_sd, 2)}
    t0 = time.monotonic()
    try:
        res = client.chat(model, task["system"], task["prompt"])
    except (TimeoutError, RuntimeError, urllib.error.HTTPError) as e:
        row.update(passed=False, format_ok=False, reply="", error=f"{type(e).__name__}: {e}"[:200], flags=flags)
        return row
    time.sleep(guard.tail_s)
    end = res["t1"] + guard.tail_s
    samples = sampler.window(t0, end)
    inside = [s for s in samples if t0 <= s.t <= end] or samples
    gross = power.integrate_joules(samples, t0, end)
    net = gross - idle_w * (end - t0)
    mine = next((m for m in client.loaded() if m["name"] == model), None)
    if foreign_models(client, model) and "foreign_model_loaded" not in flags:
        flags.append("foreign_model_loaded")
    mb = 1024 * 1024
    row.update(
        grade(task["grader"], res["reply"]),
        reply=res["reply"], done_reason=res["done_reason"],
        ttft_ms=None if res["ttft_s"] is None else round(res["ttft_s"] * 1000, 1),
        total_s=round(res["t1"] - t0, 3), eval_count=res["eval_count"],
        eval_s=None if res["eval_s"] is None else round(res["eval_s"], 4),
        window_s=round(end - t0, 3), samples=len(inside),
        gross_mwh=round(gross / 3.6, 3), net_mwh=round(net / 3.6, 3),
        temp_max_c=max(s.temp for s in inside), vram_peak_mb=max(s.mem_mb for s in inside),
        size_mb=round(mine["size"] / mb) if mine else None,
        size_vram_mb=round(mine["size_vram"] / mb) if mine else None,
        offloaded=None if not mine else mine["size_vram"] < mine["size"],
        flags=flags,
    )
    return row


def warm_up(client: Client, model: str) -> None:
    client.chat(model, "只回答數字。", "1+1=?")


def run_rows(client, sampler, model, tasks, partial: Path, guard, deadline) -> tuple[list[dict], bool]:
    """逐題執行並即時落地；回傳（結果, 是否全部完成）。"""
    done = {}
    if partial.exists():
        for line in partial.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
                done[r["key"]] = r
            except (ValueError, KeyError):
                continue
    partial.parent.mkdir(parents=True, exist_ok=True)
    todo = [t for t in tasks if t["key"] not in done]
    if todo:
        wait_ready(client, sampler, model, guard)
        warm_up(client, model)
    failures = 0
    for i, task in enumerate(todo, 1):
        if deadline and dt.datetime.now() >= deadline:
            log("到達截止時間，停止（重跑同一指令可續跑）")
            break
        try:
            row = run_one(client, sampler, model, task, guard)
        except (urllib.error.URLError, ConnectionError) as e:
            failures += 1
            log(f"{task['key']} 連線失敗（不記錄，之後續跑）：{e}")
            if failures >= 3:
                break
            time.sleep(guard.poll_s)
            continue
        failures = 0
        row["key"] = task["key"]
        done[row["key"]] = row
        with partial.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        sampler.trim()
        if i % 25 == 0 or i == len(todo):
            log(f"{model} {len(done)}/{len(tasks)} 答對 {sum(r['passed'] for r in done.values())}")
    rows = [done[t["key"]] for t in tasks if t["key"] in done]
    return rows, len(rows) == len(tasks)


def meta(client: Client, model: str, hardware: str) -> dict:
    info = next(m for m in client.models() if m["name"] == model)
    return {
        "bench_version": "v1", "hardware": hardware, "driver": power.driver_version() if hardware != "mock" else "mock",
        "backend": client.backend, "backend_version": client.version(), "model": model,
        "digest": info.get("digest"), "quant": info.get("details", {}).get("quantization_level") or "unknown",
        "options": OPTIONS, "baseline_s": Guard.baseline_s, "tail_s": Guard.tail_s,
        "tasks_sha256": __import__("hashlib").sha256(TASKS.read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
        "date": f"{dt.date.today()}",
    }


def safe(name: str) -> str:
    """檔名零件白名單：只留 A-Za-z0-9._-，不允許「..」與開頭的點。"""
    cleaned = re.sub(r"\.{2,}", "-", re.sub(r"[^A-Za-z0-9._-]", "-", name))
    return cleaned.lstrip(".") or "unknown"


def inside(root: Path, *parts: str) -> Path:
    """組出路徑並確認解析後仍在 root 裡面；寫入、刪除前都要經過這裡。"""
    path = root.joinpath(*parts)
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("輸出路徑跑到結果資料夾外面")
    return path


def stem_for(model: str, quant: str, repeat: bool) -> str:
    # 「@」是固定分隔字元（issue 2 指定 <model>@<quant>），兩邊零件各自過白名單
    return f"repeatability-{safe(model)}" if repeat else f"{safe(model)}@{safe(quant)}"


def finished(path: Path, info: dict) -> bool:
    """已有同模型、同題庫、同設定的完整成績單就不重跑。"""
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    keys = ("model", "digest", "tasks_sha256", "options")
    return bool(old.get("complete")) and report.verify(path) and all(old.get(k) == info.get(k) for k in keys)


def cv(values: list[float]) -> float:
    return statistics.stdev(values) / statistics.fmean(values)


def repeat_summary(rows: list[dict], rounds: int) -> dict:
    totals = [round(sum(r["net_mwh"] for r in rows if r["key"].startswith(f"r{k}:")), 3) for k in range(1, rounds + 1)]
    per_q = {}
    for r in rows:
        per_q.setdefault(r["id"], []).append(r["net_mwh"])
    q_cv = {q: round(cv(v), 4) if statistics.fmean(v) > 0 else math.inf for q, v in per_q.items()}
    same = sum(len({r["reply"] for r in rows if r["id"] == q}) == 1 for q in per_q)
    return {
        "round_total_net_mwh": totals, "round_total_cv": round(cv(totals), 4), "limit": CV_LIMIT,
        "pass": cv(totals) < CV_LIMIT, "per_question_cv": q_cv,
        "per_question_cv_median": round(statistics.median(q_cv.values()), 4),
        "per_question_cv_max": max(q_cv.values()),
        "per_question_over_limit": sum(v >= CV_LIMIT for v in q_cv.values()),
        "identical_reply_questions": same, "questions": len(per_q),
    }


def lock() -> Path:
    """避免兩個評測同時跑污染讀數。"""
    path = Path(tempfile.gettempdir()) / "tw8gb-bench.lock"
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        sys.exit(f"已有評測在跑（鎖檔 tw8gb-bench.lock 在系統暫存資料夾）；確認沒有之後刪掉它再跑")
    os.write(fd, str(os.getpid()).encode())
    os.close(fd)
    return path


def parse_deadline(text: str | None):
    if not text:
        return None
    now = dt.datetime.now()
    t = dt.datetime.combine(now.date(), dt.time.fromisoformat(text))
    return t if t > now else t + dt.timedelta(days=1)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--models", nargs="*", help="預設：所有非 embedding 模型，由小到大")
    ap.add_argument("--url", default=os.environ.get("BENCH_URL", "http://127.0.0.1:11434"))
    ap.add_argument("--backend", choices=("ollama", "openai"), default="ollama")
    ap.add_argument("--repeat-check", action="store_true", help="重複性檢查：固定 10 題跑 3 輪")
    ap.add_argument("--resume", action="store_true", help="續跑（預設行為）")
    ap.add_argument("--fresh", action="store_true", help="丟掉未完成的暫存，重新跑")
    ap.add_argument("--dry-run", action="store_true", help="只估計耗時")
    ap.add_argument("--deadline", help="HH:MM，到時間就停")
    ap.add_argument("--out", type=Path, default=ROOT / "results")
    args = ap.parse_args(argv)

    client = Client(args.url, args.backend)
    infos = client.models()
    names = args.models or [m["name"] for m in sorted(infos, key=lambda m: m.get("size", 0))
                            if "completion" in client.capabilities(m["name"])]
    tasks = load_tasks()
    if args.repeat_check:
        picked = [t for i in REPEAT_IDS for t in tasks if t["id"] == i]
        tasks = [{**t, "key": f"r{k}:{t['id']}"} for k in (1, 2, 3) for t in picked]
    else:
        tasks = [{**t, "key": t["id"]} for t in tasks]

    if args.dry_run:
        sizes = {m["name"]: m.get("size", 0) / 1e9 for m in infos}
        total = 0.0
        for n in names:
            # 粗估：固定 8 秒（基線＋尾段）加推理；超過約 6 GB 的模型假設退到 CPU
            per = Guard.baseline_s + Guard.tail_s + (20 if sizes.get(n, 0) > 6 else 1 + sizes.get(n, 0) * 0.6)
            total += per * len(tasks)
            print(f"{n}: 約 {per * len(tasks) / 60:.0f} 分鐘")
        print(f"合計約 {total / 60:.0f} 分鐘（粗估）")
        return 0

    deadline = parse_deadline(args.deadline)
    lock_path = lock()
    sampler = power.Sampler()
    try:
        hardware = power.gpu_label()
        sampler.start()
        for model in names:
            if deadline and dt.datetime.now() >= deadline:
                break
            info = meta(client, model, hardware)
            stem = stem_for(model, info["quant"], args.repeat_check)
            partial = inside(args.out, "tmp", f"{stem}.jsonl")
            final = inside(args.out, safe(hardware), f"{stem}.json")
            if args.fresh:
                partial.unlink(missing_ok=True)
            elif not partial.exists() and finished(final, info):
                log(f"{model} 已有完整成績單，略過（要重跑加 --fresh）")
                continue
            log(f"開始 {model}（{len(tasks)} 題）")
            try:
                rows, complete = run_rows(client, sampler, model, tasks, partial, Guard(), deadline)
            except Exception as e:  # noqa: BLE001 一個模型失敗不能拖垮整晚
                log(f"{model} 中止：{type(e).__name__}: {e}")
                continue
            finally:
                client.unload(model)
            doc = {**info, "complete": complete}
            if args.repeat_check:
                if complete:
                    doc["repeatability"] = repeat_summary(rows, 3)
                    log(f"{model} 重複性 CV={doc['repeatability']['round_total_cv']:.2%}")
            else:
                doc["summary"] = report.summarize(rows)
            doc["results"] = rows
            report.write(final, doc)
            if complete:
                partial.unlink(missing_ok=True)
            log(f"完成 {model} complete={complete}")
    finally:
        sampler.stop()
        lock_path.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
