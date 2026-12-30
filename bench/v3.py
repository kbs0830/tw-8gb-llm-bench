"""v3：逐段檢查環境的耗電量測。方法與門檻見 docs/METHODOLOGY_V3.md。

python -m bench.v3 --start 04:05 --deadline 07:15
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import statistics
import sys
import time
import urllib.error
from pathlib import Path

from bench import power, report, runner, v2
from bench.client import OPTIONS, Client

PHASE1 = ("gemma3:1b", "gemma3:4b")


class Rules:
    baseline_s = 10.0
    tail_s = 3.0
    segment_s = 20.0
    min_reps = 3
    idle_max_w = 55.0
    idle_sd_w = 2.0
    util_max = 15.0
    cpu_max = 50.0
    ram_min_gb = 6.0
    temp_max = 83.0
    wait_cap_s = 180.0
    retry_s = 15.0
    segment_voids = 3
    round_voids = 3
    after_void_s = 60.0
    poll_loaded_s = 2.0


class Void(Exception):
    """整輪作廢。"""


class Stop(Exception):
    """到達截止時間。"""


def check_deadline(deadline) -> None:
    if deadline and dt.datetime.now() >= deadline:
        raise Stop


def foreign(client, model) -> list[str]:
    loaded = client.loaded()
    out = ["foreign_model" for m in loaded if m["name"] != model][:1]
    if any(m["name"] == model and m.get("context_length", OPTIONS["num_ctx"]) != OPTIONS["num_ctx"] for m in loaded):
        out.append("context_changed")
    return out


def baseline(client, sampler, model, rules) -> dict:
    """量一次基線並列出不合格原因（空清單＝合格）。"""
    cpu0 = v2.cpu_times()
    t0 = time.monotonic()
    time.sleep(rules.baseline_s)
    seg = sampler.window(t0, time.monotonic(), pad=0)
    cpu = v2.cpu_percent(cpu0, v2.cpu_times())
    watts = [s.watts for s in seg]
    base = {"idle_w": round(power.median(watts), 2), "idle_w_sd": round(statistics.pstdev(watts), 2),
            "util": round(statistics.fmean(s.util for s in seg), 1), "cpu": cpu, "ram_gb": power.free_ram_gb()}
    why = foreign(client, model)
    if base["idle_w"] > rules.idle_max_w:
        why.append("idle_power")
    if base["idle_w_sd"] > rules.idle_sd_w:
        why.append("idle_noisy")
    if base["util"] > rules.util_max:
        why.append("gpu_busy")
    if cpu is not None and cpu > rules.cpu_max:
        why.append("cpu_busy")
    if base["ram_gb"] is not None and base["ram_gb"] < rules.ram_min_gb:
        why.append("low_ram")
    if max(s.temp for s in seg) > rules.temp_max:
        why.append("hot")
    base["why"] = why
    return base


def gate(client, sampler, model, rules, deadline, note) -> dict:
    """等到基線合格；超過等待上限就作廢整輪。"""
    start = time.monotonic()
    while True:
        check_deadline(deadline)
        base = baseline(client, sampler, model, rules)
        if not base["why"]:
            return base
        if time.monotonic() - start >= rules.wait_cap_s:
            note("gate_timeout", why=base["why"])
            raise Void("gate:" + ",".join(base["why"]))
        time.sleep(rules.retry_s)


def segment(client, sampler, counter, model, task, base, rules, deadline) -> tuple[dict, list[str]]:
    """回傳（量測值, 段中發現的環境問題）。"""
    cpu0 = v2.cpu_times()
    e0 = counter() if counter else None
    why, tokens, i = [], 0, 0
    t0 = next_poll = time.monotonic()
    while i < rules.min_reps or time.monotonic() - t0 < rules.segment_s:
        check_deadline(deadline)
        res = client.chat(model, f"編號{i:04d}。{task['system']}", task["prompt"])
        tokens += res["eval_count"] or 0
        i += 1
        if time.monotonic() >= next_poll:
            next_poll = time.monotonic() + rules.poll_loaded_s
            ram = power.free_ram_gb()
            why = foreign(client, model) + (["low_ram"] if ram is not None and ram < rules.ram_min_gb else [])
            if why:
                break
    time.sleep(rules.tail_s)
    end, e1 = time.monotonic(), counter() if counter else None
    why = why or foreign(client, model)
    samples = sampler.window(t0, end)
    gross = power.integrate_joules(samples, t0, end)
    idle = base["idle_w"]
    mine = next((m for m in client.loaded() if m["name"] == model), None)
    row = {
        "id": task["id"], "reps": i, "window_s": round(end - t0, 2), "idle_w": idle, "idle_w_sd": base["idle_w_sd"],
        "gross_mwh_per_query": round(gross / 3.6 / i, 4),
        "net_mwh_per_query": round((gross - idle * (end - t0)) / 3.6 / i, 4), "tokens_per_query": round(tokens / i, 1),
        "cpu_percent": v2.cpu_percent(cpu0, v2.cpu_times()), "temp_max_c": max(s.temp for s in samples),
        "offloaded": None if not mine else mine["size_vram"] < mine["size"],
    }
    if e0 is not None and e1 is not None:
        # 累積能量沒有自己的基線窗，沿用功率取樣的基線
        row["counter_net_mwh_per_query"] = round((e1 - e0 - idle * (end - t0)) / 3.6 / i, 4)
    return row, why


def measure_round(client, sampler, counter, model, tasks, ids, rules, deadline, note) -> list[dict]:
    runner.warm_up(client, model)
    rows, base = [], None
    for q in ids:
        for attempt in range(1, rules.segment_voids + 1):
            base = base or gate(client, sampler, model, rules, deadline, note)
            try:
                row, why = segment(client, sampler, counter, model, tasks[q], base, rules, deadline)
            except (TimeoutError, RuntimeError, urllib.error.URLError, ConnectionError) as e:
                row, why = None, ["error:" + type(e).__name__]
            after = None
            if not why:
                after = baseline(client, sampler, model, rules)
                why = ["after:" + w for w in after["why"]]
            if not why:
                rows.append(row)
                base = after
                break
            note("void_segment", id=q, attempt=attempt, why=why)
            base = None
            sampler.trim()
        else:
            raise Void("segment:" + q)
    return rows


class Log:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.events = v2.read_jsonl(path)

    def add(self, kind: str, **data) -> None:
        event = {"type": kind, "time": f"{dt.datetime.now():%H:%M:%S}", **data}
        self.events.append(event)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")

    def of(self, kind: str, model: str) -> list[dict]:
        return [e for e in self.events if e["type"] == kind and e["model"] == model]


def model_report(log: Log, model: str, rounds: int, rules) -> dict:
    ok = sorted(log.of("round_ok", model), key=lambda e: e["round"])
    rows = [{**r, "round": e["round"]} for e in ok for r in e["rows"]]
    summary = v2.summarize(rows, rounds)
    voids = log.of("void_round", model)
    reasons: dict[str, int] = {}
    for e in log.of("void_segment", model) + log.of("gate_timeout", model):
        for w in e["why"]:
            reasons[w] = reasons.get(w, 0) + 1
    failed_by_voids = len(voids) > rules.round_voids
    if summary and failed_by_voids:
        summary["pass"] = False
    return {
        "valid_rounds": len(ok), "complete": bool(summary), "failed_by_voids": failed_by_voids, "summary": summary,
        "counter_summary": v2.summarize(rows, rounds, "counter_net_mwh_per_query"),
        "void_rounds": len(voids), "void_segments": len(log.of("void_segment", model)), "void_reasons": reasons,
        "results": rows,
    }


def campaign(client, sampler, counter, models, log, out, hardware, deadline, rules=Rules, rounds=5) -> dict:
    tasks = {t["id"]: t for t in runner.load_tasks() if t["id"] in runner.REPEAT_IDS}
    try:
        for k in range(1, rounds + 1):
            rng = random.Random(v2.SEED + k)
            order = rng.sample(list(models), len(models))
            ids = rng.sample(list(runner.REPEAT_IDS), len(runner.REPEAT_IDS))
            for model in order:
                while (not any(e["round"] == k for e in log.of("round_ok", model))
                       and len(log.of("void_round", model)) <= rules.round_voids):
                    check_deadline(deadline)

                    def note(kind, _m=model, _k=k, **data):
                        log.add(kind, model=_m, round=_k, **data)

                    try:
                        rows = measure_round(client, sampler, counter, model, tasks, ids, rules, deadline, note)
                        note("round_ok", rows=rows)
                        runner.log(f"{model} 第 {k} 輪完成")
                    except (Void, TimeoutError, RuntimeError, urllib.error.URLError, ConnectionError) as e:
                        note("void_round", why=str(e)[:200])
                        runner.log(f"{model} 第 {k} 輪作廢：{e}")
                        client.unload(model)
                        time.sleep(rules.after_void_s)
                    sampler.trim()
                client.unload(model)
    except Stop:
        runner.log("到達截止時間")
    finally:
        for model in models:
            client.unload(model)
    result = {}
    for model in models:
        result[model] = model_report(log, model, rounds, rules)
        doc = {**runner.meta(client, model, hardware), "method": "v3", **result[model],
               "baseline_s": rules.baseline_s, "tail_s": rules.tail_s}
        report.write(runner.inside(out, runner.safe(hardware), f"energy-v3-{runner.safe(model)}.json"), doc)
        s = result[model]["summary"]
        runner.log(f"{model} 有效 {result[model]['valid_rounds']} 輪 " + (f"CV={s['cv']:.2%}" if s else ""))
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url", default="http://127.0.0.1:11434")
    ap.add_argument("--start", help="HH:MM，之前先等著")
    ap.add_argument("--deadline", required=True)
    ap.add_argument("--out", type=Path, default=runner.ROOT / "results")
    args = ap.parse_args(argv)
    deadline = runner.parse_deadline(args.deadline)
    if args.start:
        start = dt.datetime.combine(dt.date.today(), dt.time.fromisoformat(args.start))
        while dt.datetime.now() < start:
            time.sleep(30)
    client = Client(args.url)
    infos = sorted(client.models(), key=lambda m: m.get("size", 0))
    names = [m["name"] for m in infos if "completion" in client.capabilities(m["name"])]
    lock = runner.lock()
    sampler = power.Sampler()
    try:
        hardware = power.gpu_label()
        sampler.start()
        counter = v2.energy_counter()
        log = Log(runner.inside(args.out, runner.safe(hardware), "energy-v3-log.jsonl"))
        first = campaign(client, sampler, counter, PHASE1, log, args.out, hardware, deadline)
        if all(r["summary"] and r["summary"]["pass"] for r in first.values()):
            runner.log("第一階段通過，量其餘模型")
            campaign(client, sampler, counter, [n for n in names if n not in PHASE1], log, args.out, hardware,
                     deadline)
        else:
            runner.log("第一階段未通過或未量完，停止")
    finally:
        sampler.stop()
        lock.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
