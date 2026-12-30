"""彙總、SHA-256 校驗與寫檔。"""

from __future__ import annotations

import hashlib
import json
import statistics
from pathlib import Path


def checksum(report: dict) -> str:
    body = {k: v for k, v in report.items() if k != "sha256"}
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def verify(path: Path) -> bool:
    report = json.loads(path.read_text(encoding="utf-8"))
    return report.get("sha256") == checksum(report)


def write(path: Path, report: dict) -> None:
    report["sha256"] = checksum(report)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    tmp.replace(path)


def _median(rows, key):
    values = [r[key] for r in rows if r.get(key) is not None]
    return round(statistics.median(values), 3) if values else None


def summarize(rows: list[dict]) -> dict:
    n = len(rows)
    correct = sum(r["passed"] for r in rows)
    energy = [r["net_mwh"] for r in rows if r.get("net_mwh") is not None]
    tokens = sum(r.get("eval_count") or 0 for r in rows)
    eval_s = sum(r.get("eval_s") or 0 for r in rows)
    cats = sorted({r["category"] for r in rows})
    return {
        "questions": n,
        "correct": correct,
        "accuracy": round(correct / n, 4) if n else None,
        "by_category": {c: {"correct": sum(r["passed"] for r in rows if r["category"] == c),
                            "total": sum(r["category"] == c for r in rows),
                            "format_ok": sum(r["format_ok"] for r in rows if r["category"] == c)} for c in cats},
        "format_ok": sum(r["format_ok"] for r in rows),
        "tok_per_s": round(tokens / eval_s, 2) if eval_s else None,
        "ttft_ms_median": _median(rows, "ttft_ms"),
        "total_s_median": _median(rows, "total_s"),
        "net_mwh_mean": round(sum(energy) / len(energy), 3) if energy else None,
        "net_mwh_per_correct": round(sum(energy) / correct, 3) if energy and correct else None,
        "tokens_per_joule": round(tokens / (sum(energy) * 3.6), 3) if energy and sum(energy) > 0 else None,
        "vram_peak_mb_gpu_total": max((r.get("vram_peak_mb") or 0 for r in rows), default=None),
        "model_size_mb": max((r.get("size_mb") or 0 for r in rows), default=None),
        "model_size_vram_mb": min((r["size_vram_mb"] for r in rows if r.get("size_vram_mb") is not None), default=None),
        "offloaded": any(r.get("offloaded") for r in rows),
        "temp_max_c": max((r.get("temp_max_c") or 0 for r in rows), default=None),
        "errors": sum(bool(r.get("error")) for r in rows),
        "flagged": sum(bool(r.get("flags")) for r in rows),
        "truncated": sum(r.get("done_reason") == "length" for r in rows),
    }
