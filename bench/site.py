"""從 results/ 的 JSON 產生靜態天梯網站、CSV、Croissant、llms.txt 與 README 用的散點圖。

用法：python -m bench.site [--out dist] [--svg docs/pareto.svg]

只用標準函式庫。頁面上的數字全部由這裡算出來，不手抄：
正確率取 v1 那輪 100 題（<模型>@<量化>.json），耗電取 v3（energy-v3-*.json 的 mean_query_mwh 與 cv），
誤差範圍取 v1 與重跑（rerun2-*.json）之間對錯改變的最多題數。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import re
import shutil
from html import escape
from pathlib import Path

from bench import report

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
REPO = "https://github.com/kbs0830/tw-8gb-llm-bench"
# GitHub Pages 專案網站，在子路徑底下：頁內連結一律用相對路徑，只有給外部讀的網址用這個
SITE = "https://kbs0830.github.io/tw-8gb-llm-bench/"
CATEGORIES = ("tool", "transit", "compliance", "zhtw", "abstain")
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src data:; base-uri 'none'; "
       "form-action 'none'; require-trusted-types-for 'script'")

TEXT = {
    "zh": {
        "lang": "zh-TW", "title": "8GB 顯卡繁中模型天梯：答對幾題、每題耗多少電",
        "desc": "本地開源小模型在同一張 8GB 顯卡上的 100 題繁中實務正確數與每題顯卡耗電。",
        "skip": "跳到主要內容", "other": "English", "other_lang": "en",
        "h1": "8GB 顯卡模型天梯", "sub": "答對幾題，對上每答一題花多少電",
        "conclusion": "先講結論", "limits": "看數字之前要知道的限制",
        "chart": "答對題數 × 耗電", "key": "耗電只算顯卡。", "spill_short": "部分在 CPU",
        "chart_hint": "越左上越好。「有更划算的選擇」指另一個模型耗電不比它多、答對不比它少，而且至少一項更好。點一下可選取。",
        "legend_front": "沒有更划算的", "legend_dom": "有更划算的選擇", "legend_cpu": "方形：部分在 CPU 上算",
        "metric": "正確率看哪一組", "metric_all": "全部 100 題", "metric_tool": "只看工具呼叫 20 題",
        "fit": "只看完全放得進 8GB 顯示記憶體的模型",
        "sort": "排序依據", "s_correct": "答對題數", "s_tool": "工具呼叫答對", "s_energy": "每題耗電",
        "s_speed": "生成速度", "s_name": "模型名稱", "desc_dir": "高到低", "asc_dir": "低到高", "dir": "排序方向",
        "list": "模型清單", "correct": "答對", "tool": "工具", "energy": "每題耗電", "speed": "生成速度",
        "spills": "部分在 CPU 上算", "front": "沒有更划算的", "dom": "有更划算的選擇",
        "unit_speed": "token/秒", "unmeasured": "未量測",
        "compare": "兩個模型逐題比較", "compare_hint": "在圖或清單上選兩個模型，這裡會列出 100 題的勝負。",
        "noscript": "停用 JavaScript 時只能看圖與清單；篩選、排序、逐題比較需要 JavaScript。",
        "selected": "已選取", "pair": "A 是 {a}，B 是 {b}。", "both": "兩個都對", "only": "只有 {m} 對", "neither": "兩個都錯",
        "differs": "對錯不同的題目（{n} 題）", "grid_label": "逐題結果格子：= 兩個都對，A 或 B 只有該模型對，× 兩個都錯",
        "within": "總分只差 {d} 題，不超過 {noise} 題，分不出高下。", "over": "總分差 {d} 題。",
        "x_axis": "每題顯卡耗電（mWh，越少越好）", "y_all": "答對題數（滿分 100）", "y_tool": "工具呼叫答對（滿分 20）",
        "point": "{m}：答對 {c}/{t}，每題 {e} mWh，{f}",
        "cat_tool": "工具呼叫", "cat_transit": "交通時刻", "cat_compliance": "合規算術",
        "cat_zhtw": "繁中用語與摘要", "cat_abstain": "拒答",
        "c_top": "答對最多：{m}（{c}/100）", "c_top_cpu": "，但這張卡放不下。", "stop": "。",
        "c_value": "放得下的裡面最划算：{m}（{c}），跟最高的 {best}（{bc}）分不出高下，耗電只有 {pct}%。",
        "c_value_best": "放得下的裡面答對最多：{m}（{c}/100），每題 {e} mWh。",
        "c_low": "最省電：{m}（{e} mWh），但只答對 {c}。",
        "l_gpu": "耗電只算顯卡板卡功率，不含 CPU、記憶體與主機。",
        "l_ten": "耗電是固定 10 題的平均（v3 量測，5 輪變異係數最大 {cv}%），不是 100 題的平均。",
        "l_cpu": "{m} 有一部分在 CPU 上算，實際耗電更高。",
        "l_card": "正確數只在同一張卡上跑，每個模型 100 題一次。換卡或換版本不保證相同。",
        "l_noise": "重跑一次最多有 {noise} 題對錯改變；相差 {noise} 題以內不能排高下。",
        "l_close": "{a} 與 {b} 的耗電差距小於量測變動，分不出高下。",
        "data": "資料下載", "csv": "CSV", "croissant": "Croissant 中繼資料", "source": "原始碼與原始結果",
        "method": "量測日期 {date}，Ollama {ver}，驅動 {drv}，量化 {quant}。",
    },
    "en": {
        "lang": "en", "title": "8GB GPU model ladder: accuracy vs. energy per query",
        "desc": "Accuracy on 100 Traditional Chinese practical tasks and GPU energy per query for local open models on one 8GB GPU.",
        "skip": "Skip to main content", "other": "Chinese (Traditional)", "other_lang": "zh-TW",
        "h1": "8GB GPU model ladder", "sub": "Correct answers against the energy each query costs",
        "conclusion": "The short answer", "limits": "Limits to know before reading the numbers",
        "chart": "Accuracy × energy", "key": "Energy counts the GPU only.", "spill_short": "Partly on CPU",
        "chart_hint": "Up and left is better. A better deal means another model uses no more energy, answers no fewer and beats it on at least one. Select a point to mark it.",
        "legend_front": "Nothing beats it", "legend_dom": "A better deal exists", "legend_cpu": "Square: partly on CPU",
        "metric": "Accuracy measure", "metric_all": "All 100 questions", "metric_tool": "20 tool-calling questions only",
        "fit": "Only models that fit entirely in 8GB of VRAM",
        "sort": "Sort by", "s_correct": "Correct answers", "s_tool": "Tool-calling correct", "s_energy": "Energy per query",
        "s_speed": "Generation speed", "s_name": "Model name", "desc_dir": "High to low", "asc_dir": "Low to high",
        "dir": "Sort direction",
        "list": "Models", "correct": "Correct", "tool": "Tools", "energy": "Energy per query", "speed": "Speed",
        "spills": "Partly on CPU", "front": "Nothing beats it", "dom": "A better deal exists",
        "unit_speed": "tok/s", "unmeasured": "Not measured",
        "compare": "Question-by-question comparison",
        "compare_hint": "Select two models in the chart or list to see who won each of the 100 questions.",
        "noscript": "Without JavaScript only the chart and list are shown; filtering, sorting and comparison need it.",
        "selected": "Selected", "pair": "A = {a}, B = {b}. ", "both": "Both right", "only": "Only {m} right", "neither": "Both wrong",
        "differs": "Questions where they differ ({n})",
        "grid_label": "Per-question grid: = both right, A or B only that model, × both wrong",
        "within": "Totals differ by {d}, within {noise} questions: too close to rank.", "over": "Totals differ by {d}.",
        "x_axis": "GPU energy per query (mWh, lower is better)", "y_all": "Correct answers (of 100)",
        "y_tool": "Tool-calling correct (of 20)",
        "point": "{m}: {c}/{t} correct, {e} mWh per query, {f}",
        "cat_tool": "Tool calling", "cat_transit": "Transit times", "cat_compliance": "Rules and arithmetic",
        "cat_zhtw": "Wording and summaries", "cat_abstain": "Abstention",
        "c_top": "Most correct: {m} ({c}/100)",
        "c_top_cpu": ", but it does not fit on this card.", "stop": ".",
        "c_value": "Best deal that fits: {m} ({c}), too close to {best} ({bc}) to rank, at {pct}% of the energy.",
        "c_value_best": "Most correct that fits: {m} ({c}/100) at {e} mWh per query.",
        "c_low": "Least energy: {m} ({e} mWh), but only {c} correct.",
        "l_gpu": "Energy covers GPU board power only, not the CPU, memory or the rest of the machine.",
        "l_ten": "Energy is the average over a fixed set of 10 questions (v3 run, worst 5-round CV {cv}%), not over all 100.",
        "l_cpu": "{m} runs partly on the CPU, so it uses more energy than shown.",
        "l_card": "Accuracy was run on this one card, each model once over 100 questions. Other cards or versions may differ.",
        "l_noise": "A rerun changed the verdict on up to {noise} questions; gaps of {noise} or fewer cannot be ranked.",
        "l_close": "The energy gap between {a} and {b} is smaller than measurement variation.",
        "data": "Data", "csv": "CSV", "croissant": "Croissant metadata", "source": "Source and raw results",
        "method": "Measured {date}, Ollama {ver}, driver {drv}, quantization {quant}.",
    },
}


def _read(path: Path) -> dict:
    if not report.verify(path):
        raise ValueError(f"{path.name} 的 sha256 校驗不符")
    return json.loads(path.read_text(encoding="utf-8"))


def _flips(first: dict, again: dict) -> int:
    later = {r["id"]: r["passed"] for r in again["results"]}
    return sum(r["passed"] != later[r["id"]] for r in first["results"] if r["id"] in later)


def load_board(folder: Path) -> dict:
    """讀一張顯卡的結果。沒跑完的成績單不上榜；耗電沒通過重複性門檻就當作未量。"""
    energy = {}
    for path in sorted(folder.glob("energy-v3-*.json")):
        doc = _read(path)
        energy[doc["model"]] = doc
    reruns = {}
    for path in sorted(folder.glob("rerun2-*.json")):
        doc = _read(path)
        reruns[doc["model"]] = doc
    models, noise = [], []
    for path in sorted(folder.glob("*@*.json")):
        if path.name.startswith("rerun"):
            continue
        doc = _read(path)
        if not doc.get("complete"):
            continue
        name, s = doc["model"], doc["summary"]
        e = energy.get(name)
        if e and (e["digest"], e["tasks_sha256"]) != (doc["digest"], doc["tasks_sha256"]):
            raise ValueError(f"{name}：耗電與正確率用的模型或題庫版本不同")
        ok = bool(e and e.get("summary") and e["summary"]["pass"])
        if again := reruns.get(name):
            noise.append(_flips(doc, again))
        models.append({
            "name": name.removesuffix(":latest"), "digest": doc["digest"], "quant": doc["quant"],
            "correct": s["correct"], "tool": s["by_category"]["tool"]["correct"],
            "by_category": {c: s["by_category"][c]["correct"] for c in CATEGORIES},
            "energy": e["summary"]["mean_query_mwh"] if ok else None,
            "cv": e["summary"]["cv"] if ok else None,
            "speed": s["tok_per_s"], "offloaded": s["offloaded"],
            "size_mb": s["model_size_mb"], "size_vram_mb": s["model_size_vram_mb"],
            "ids": [r["id"] for r in doc["results"]],
            "passed": "".join("1" if r["passed"] else "0" for r in doc["results"]),
            "date": max(doc["date"], e["date"]) if ok else doc["date"],
            "backend_version": doc["backend_version"], "driver": doc["driver"], "tasks_sha256": doc["tasks_sha256"],
        })
    if models and any(m["ids"] != models[0]["ids"] for m in models):
        raise ValueError(f"{folder.name}：各模型的題目順序不一致")
    return {"hardware": folder.name, "models": models, "noise": max(noise, default=None)}


def load_boards(results: Path) -> list[dict]:
    boards = [load_board(d) for d in sorted(results.iterdir()) if d.is_dir() and d.name != "tmp"]
    boards = [b for b in boards if b["models"]]
    if not boards:
        raise ValueError("results/ 裡沒有完整的成績單")
    # 沒有重跑資料的顯卡沿用其他卡量到的誤差範圍
    fallback = max((b["noise"] for b in boards if b["noise"] is not None), default=0)
    for b in boards:
        b["noise"] = fallback if b["noise"] is None else b["noise"]
    return boards


def frontier(models: list[dict], metric: str) -> set[str]:
    """沒有被任何模型支配的模型名稱。支配＝耗電不多、答對不少，且至少一項嚴格較好。"""
    pts = [m for m in models if m["energy"] is not None]
    return {a["name"] for a in pts
            if not any(b["energy"] <= a["energy"] and b[metric] >= a[metric]
                       and (b["energy"] < a["energy"] or b[metric] > a[metric]) for b in pts)}


def conclusions(board: dict, lang: str) -> list[str]:
    t, models, noise = TEXT[lang], board["models"], board["noise"]
    top = max(models, key=lambda m: m["correct"])
    out = [t["c_top"].format(m=top["name"], c=top["correct"]) + t["c_top_cpu" if top["offloaded"] else "stop"]]
    fit = [m for m in models if not m["offloaded"] and m["energy"] is not None]
    if fit:
        best = max(fit, key=lambda m: m["correct"])
        value = min((m for m in fit if best["correct"] - m["correct"] <= noise), key=lambda m: m["energy"])
        if value is best:
            out.append(t["c_value_best"].format(m=best["name"], c=best["correct"], e=f"{best['energy']:.2f}"))
        else:
            out.append(t["c_value"].format(m=value["name"], c=value["correct"], best=best["name"], bc=best["correct"],
                                           pct=round(value["energy"] / best["energy"] * 100)))
    measured = [m for m in models if m["energy"] is not None]
    if measured:
        low = min(measured, key=lambda m: m["energy"])
        out.append(t["c_low"].format(m=low["name"], e=f"{low['energy']:.2f}", c=low["correct"]))
    return out


def key_limit(board: dict, lang: str) -> str:
    """最重要的限制，放在圖的正下方。"""
    t = TEXT[lang]
    spilled = [t["l_cpu"].format(m=m["name"]) for m in board["models"] if m["offloaded"]]
    return ("" if lang == "zh" else " ").join([t["key"], *spilled])


def limits(board: dict, lang: str) -> list[str]:
    t, models = TEXT[lang], board["models"]
    measured = [m for m in models if m["energy"] is not None]
    out = [t["l_gpu"]]
    if measured:
        out.append(t["l_ten"].format(cv=f"{max(m['cv'] for m in measured) * 100:.2f}"))
    out += [t["l_card"], t["l_noise"].format(noise=board["noise"])]
    for i, a in enumerate(measured):
        for b in measured[i + 1:]:
            if abs(a["energy"] - b["energy"]) <= max(a["cv"] * a["energy"], b["cv"] * b["energy"]):
                out.append(t["l_close"].format(a=a["name"], b=b["name"]))
    return out


def board_title(hardware: str) -> str:
    """rtx3070-8gb → RTX 3070 8GB。"""
    return re.sub(r"(?<=[A-Z])(?=\d{3})", " ", hardware.upper().replace("-", " "))


def _step(top: float) -> int:
    for step in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000):
        if top / step <= 5:
            return step
    return math.ceil(top / 5)


def scatter(models: list[dict], lang: str, metric: str, *, standalone: bool = False) -> str:
    """散點圖。顏色寫在呈現屬性上（README 直接可看），網頁再用 CSS 覆蓋成深色與 forced-colors。"""
    t = TEXT[lang]
    total = 100 if metric == "correct" else 20
    pts = [m for m in models if m["energy"] is not None]
    front = frontier(models, metric)
    step = _step(max((m["energy"] for m in pts), default=1) * 1.05)
    xmax = math.ceil(max((m["energy"] for m in pts), default=1) * 1.05 / step) * step
    w, h, left, right, top, bottom = 360, 320, 36, 12, 30, 44

    def px(v: float) -> float:
        return round(left + v / xmax * (w - left - right), 1)

    def py(v: float) -> float:
        return round(h - bottom - v / total * (h - top - bottom), 1)

    head = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" class="chart" font-family="sans-serif" font-size="11"'
    y_title, x_title = t["y_all" if metric == "correct" else "y_tool"], t["x_axis"]
    if standalone:
        out = [f'{head} width="{w * 2}" height="{h * 2}" role="img">', f"<title>{escape(t['title'])}</title>",
               f'<rect width="{w}" height="{h}" fill="#fafaf8"/>']
    else:
        out = [f'{head} role="group" aria-label="{escape(y_title)} / {escape(x_title)}">']
    for i in range(6):
        v = total * i // 5
        out.append(f'<line class="grid" x1="{left}" x2="{w - right}" y1="{py(v)}" y2="{py(v)}" stroke="#e2ded7"/>'
                   f'<text class="tick" x="{left - 5}" y="{py(v) + 4}" text-anchor="end" fill="#1a1a1a">{v}</text>')
    for v in range(0, xmax + 1, step):
        out.append(f'<text class="tick" x="{px(v)}" y="{h - bottom + 15}" text-anchor="middle" fill="#1a1a1a">{v}</text>')
    out.append(f'<text class="tick" x="4" y="14" fill="#1a1a1a">{escape(y_title)}</text>'
               f'<text class="tick" x="{w - right}" y="{h - 8}" text-anchor="end" fill="#1a1a1a">{escape(x_title)}</text>')
    line = sorted((m for m in pts if m["name"] in front), key=lambda m: m["energy"])
    if len(line) > 1:
        coords = " ".join(f"{px(m['energy'])},{py(m[metric])}" for m in line)
        out.append(f'<polyline class="front-line" points="{coords}" fill="none" stroke="#2d5a8e" stroke-dasharray="4 3"/>')
    for m in pts:
        x, y, on = px(m["energy"]), py(m[metric]), m["name"] in front
        label = t["point"].format(m=m["name"], c=m[metric], t=total, e=f"{m['energy']:.2f}", f=t["front" if on else "dom"])
        if m["offloaded"]:
            label += f" ({t['spills']})"
        attrs = "" if standalone else f' role="button" tabindex="0" aria-pressed="false" aria-label="{escape(label)}" data-model="{escape(m["name"])}"'
        look = f'class="mark {"front" if on else "dom"}" fill="{"#2d5a8e" if on else "#fafaf8"}" stroke="#2d5a8e" stroke-width="2"'
        shape = (f'<rect x="{x - 5}" y="{y - 5}" width="10" height="10" {look}/>' if m["offloaded"]
                 else f'<circle cx="{x}" cy="{y}" r="5.5" {look}/>')
        flip = x > w * 0.6
        hit = "" if standalone else f'<circle class="hit" cx="{x}" cy="{y}" r="28" fill="transparent"/><circle class="ring" cx="{x}" cy="{y}" r="10" fill="none"/>'
        out.append(f'<g class="pt"{attrs}>{hit}{shape}<text x="{x - 13 if flip else x + 13}" y="{y + 4}" '
                   f'text-anchor="{"end" if flip else "start"}" fill="#1a1a1a" stroke="#fafaf8" stroke-width="4" paint-order="stroke">{escape(m["name"])}</text></g>')
    out.append("</svg>")
    return "".join(out)


def _options(t: dict, keys: list[tuple[str, str]]) -> str:
    return "".join(f'<option value="{v}">{escape(t[k])}</option>' for v, k in keys)


def _row(m: dict, t: dict, front: bool) -> str:
    energy = f"{m['energy']:.2f} mWh" if m["energy"] is not None else t["unmeasured"]
    status = "" if m["energy"] is None else t["front" if front else "dom"]
    spill = f'<span class="spill">{escape(t["spill_short"])}</span>' if m["offloaded"] else ""
    attrs = (f'data-model="{escape(m["name"])}" data-correct="{m["correct"]}" data-tool="{m["tool"]}" '
             f'data-energy="{"" if m["energy"] is None else m["energy"]}" data-speed="{m["speed"]}" '
             f'data-fit="{0 if m["offloaded"] else 1}"')
    # 第三欄：畫面上是否顯示欄名（mWh、token/秒 本身看得懂，欄名只留給螢幕閱讀器）
    cells = [(t["correct"], f"{m['correct']}/100", ""), (t["tool"], f"{m['tool']}/20", ""),
             (t["energy"], energy, "sr"), (t["speed"], f"{m['speed']:.1f} {t['unit_speed']}", "sr")]
    dl = "".join(f'<div><dt class="{c}">{escape(k)}</dt><dd>{escape(v)}</dd></div>' for k, v, c in cells)
    return (f'<li class="row" {attrs}><button type="button" class="pick" aria-pressed="false">'
            f'<span class="name">{escape(m["name"])}</span>'
            f'<span class="tags">{spill}<span class="status">{escape(status)}</span></span></button>'
            f"<dl>{dl}</dl></li>")


def _section(board: dict, index: int, lang: str, prompts: dict) -> str:
    t, models = TEXT[lang], board["models"]
    front = frontier(models, "correct")
    charts = []
    for metric in ("correct", "tool"):
        for fit in (0, 1):
            shown = [m for m in models if not (fit and m["offloaded"])]
            hidden = "" if (metric, fit) == ("correct", 0) else " hidden"
            charts.append(f'<div class="chartbox" data-metric="{metric}" data-fit="{fit}"{hidden}>{scatter(shown, lang, metric)}</div>')
    ranked = sorted(models, key=lambda m: (-m["correct"], m["name"]))
    data = {
        "noise": board["noise"],
        "ids": models[0]["ids"],
        "models": {m["name"]: m["passed"] for m in models},
        "front": {f"{metric}{fit}": sorted(frontier([m for m in models if not (fit and m["offloaded"])], metric))
                  for metric in ("correct", "tool") for fit in (0, 1)},
        "categories": {c: t[f"cat_{c}"] for c in CATEGORIES},
        # 題目原文是中文，英文頁只列題號
        "prompts": {i: prompts[i] for i in models[0]["ids"] if i in prompts} if lang == "zh" else {},
        "text": {k: t[k] for k in ("selected", "pair", "both", "only", "neither", "differs", "grid_label", "within", "over",
                                   "compare_hint", "front", "dom")},
    }
    blob = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    first = models[0]
    quants = ", ".join(sorted({m["quant"] for m in models}))
    method = t["method"].format(date=max(m["date"] for m in models), ver=first["backend_version"],
                                drv=first["driver"], quant=quants)
    n = f"b{index}"
    return f"""<section class="board" aria-labelledby="{n}-h">
<h2 id="{n}-h">{escape(board_title(board["hardware"]))}</h2>
<h3 class="lead">{escape(t["conclusion"])}</h3>
<ul class="conclusion">{"".join(f"<li>{escape(x)}</li>" for x in conclusions(board, lang))}</ul>
<div class="layout">
<div class="col">
<h3>{escape(t["chart"])}</h3>
<figure>
{"".join(charts)}
<figcaption><p class="key">{escape(key_limit(board, lang))}</p><p class="legend"><span>● {escape(t["legend_front"])}</span> <span>○ {escape(t["legend_dom"])}</span> <span>□ {escape(t["legend_cpu"])}</span></p><p>{escape(t["chart_hint"])}</p></figcaption>
</figure>
</div>
<div class="col">
<h3>{escape(t["list"])}</h3>
<div class="controls" hidden>
<label>{escape(t["metric"])} <select class="metric">{_options(t, [("correct", "metric_all"), ("tool", "metric_tool")])}</select></label>
<label>{escape(t["sort"])} <select class="sort">{_options(t, [("correct", "s_correct"), ("tool", "s_tool"), ("energy", "s_energy"), ("speed", "s_speed"), ("model", "s_name")])}</select></label>
<label>{escape(t["dir"])} <select class="dir">{_options(t, [("desc", "desc_dir"), ("asc", "asc_dir")])}</select></label>
<label class="check"><input type="checkbox" class="fit"> {escape(t["fit"])}</label>
</div>
<ol class="models">{"".join(_row(m, t, m["name"] in front) for m in ranked)}</ol>
</div>
</div>
<div class="compare">
<h3>{escape(t["compare"])}</h3>
<p class="status-line" role="status">{escape(t["compare_hint"])}</p>
<div class="matrix"></div>
</div>
<h3>{escape(t["limits"])}</h3>
<ul class="limits">{"".join(f"<li>{escape(x)}</li>" for x in limits(board, lang))}</ul>
<p class="meta">{escape(method)}</p>
<script type="application/json" class="data">{blob}</script>
</section>"""


def page(boards: list[dict], lang: str, prompts: dict) -> str:
    t = TEXT[lang]
    base = "" if lang == "zh" else "../"
    other = "en/index.html" if lang == "zh" else "../index.html"
    sections = "\n".join(_section(b, i, lang, prompts) for i, b in enumerate(boards))
    return f"""<!doctype html>
<html lang="{t["lang"]}">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{CSP}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<meta name="description" content="{escape(t["desc"])}">
<title>{escape(t["title"])}</title>
<link rel="icon" href="data:,">
<link rel="canonical" href="{SITE}{"" if lang == "zh" else "en/"}">
<link rel="alternate" hreflang="zh-TW" href="{SITE}">
<link rel="alternate" hreflang="en" href="{SITE}en/">
<link rel="alternate" hreflang="x-default" href="{SITE}">
<link rel="stylesheet" href="{base}style.css">
<script src="{base}app.js" defer></script>
</head>
<body>
<a class="skip" href="#main">{escape(t["skip"])}</a>
<header>
<p class="lang"><a href="{other}" hreflang="{t["other_lang"]}">{escape(t["other"])}</a></p>
<h1>{escape(t["h1"])}</h1>
<p class="sub">{escape(t["sub"])}</p>
</header>
<main id="main" tabindex="-1">
<noscript><p>{escape(t["noscript"])}</p></noscript>
{sections}
</main>
<footer>
<h2>{escape(t["data"])}</h2>
<ul>
<li><a href="{base}leaderboard.csv">{escape(t["csv"])}</a></li>
<li><a href="{base}croissant.json">{escape(t["croissant"])}</a></li>
<li><a href="{base}llms.txt">llms.txt</a></li>
<li><a href="{REPO}">{escape(t["source"])}</a></li>
</ul>
</footer>
</body>
</html>
"""


# 欄名、Croissant 型別、說明
COLUMNS = (
    ("hardware", "sc:Text", "GPU label (results folder name)."),
    ("model", "sc:Text", "Ollama model tag."),
    ("quantization", "sc:Text", "Quantization level."),
    ("digest", "sc:Text", "Model digest reported by the backend."),
    ("correct", "sc:Integer", "Correct answers out of 100 (first v1 run)."),
    *((f"correct_{c}", "sc:Integer", f"Correct answers out of 20 in the {c} category.") for c in CATEGORIES),
    ("gpu_energy_mwh_per_query", "sc:Float", "v3 net GPU board energy per query, mean over a fixed 10-question set. CPU energy not included."),
    ("energy_cv", "sc:Float", "Coefficient of variation of the 5 measurement rounds."),
    ("tokens_per_second", "sc:Float", "Generation speed during the 100-question run."),
    ("offloaded_to_cpu", "sc:Boolean", "True if part of the model ran on the CPU."),
    ("pareto_frontier", "sc:Boolean", "True if not dominated on energy and total correct within the same GPU."),
)


def to_csv(boards: list[dict]) -> str:
    buf = io.StringIO()
    out = csv.writer(buf, lineterminator="\n")
    out.writerow([c[0] for c in COLUMNS])
    for b in boards:
        front = frontier(b["models"], "correct")
        for m in b["models"]:
            out.writerow([b["hardware"], m["name"], m["quant"], m["digest"], m["correct"],
                          *(m["by_category"][c] for c in CATEGORIES),
                          "" if m["energy"] is None else m["energy"], "" if m["cv"] is None else m["cv"],
                          m["speed"], str(m["offloaded"]).lower(), str(m["name"] in front).lower()])
    return buf.getvalue()


def croissant(boards: list[dict], csv_text: str) -> dict:
    plain = ("citeAs", "column", "extract", "field", "fileProperty", "fileObject", "fileSet", "format", "includes",
             "isLiveDataset", "jsonPath", "key", "md5", "parentField", "path", "recordSet", "references", "regex",
             "repeated", "replace", "separator", "source", "subField", "transform")
    context = {
        "@language": "en", "@vocab": "https://schema.org/", "sc": "https://schema.org/",
        "cr": "http://mlcommons.org/croissant/", "rai": "http://mlcommons.org/croissant/RAI/",
        "dct": "http://purl.org/dc/terms/", "conformsTo": "dct:conformsTo",
        "data": {"@id": "cr:data", "@type": "@json"}, "dataType": {"@id": "cr:dataType", "@type": "@vocab"},
        "examples": {"@id": "cr:examples", "@type": "@json"},
        **{k: f"cr:{k}" for k in plain},
    }
    models = [m for b in boards for m in b["models"]]
    return {
        "@context": context, "@type": "sc:Dataset", "conformsTo": "http://mlcommons.org/croissant/1.0",
        "name": "tw-8gb-llm-bench", "version": "1.0.0",
        "description": ("Accuracy on 100 Traditional Chinese practical tasks and GPU energy per query for local open "
                        "models on 8GB GPUs. Energy covers the GPU only and is averaged over a fixed 10-question set."),
        "url": SITE, "sameAs": REPO, "license": "https://opensource.org/license/mit",
        "creator": {"@type": "sc:Person", "name": "kbs0830", "url": "https://github.com/kbs0830"},
        "datePublished": max(m["date"] for m in models),
        "citeAs": f"kbs0830. tw-8gb-llm-bench. {REPO}",
        "distribution": [{
            "@type": "cr:FileObject", "@id": "leaderboard.csv", "name": "leaderboard.csv",
            "contentUrl": f"{SITE}leaderboard.csv", "encodingFormat": "text/csv",
            "sha256": hashlib.sha256(csv_text.encode("utf-8")).hexdigest(),
        }],
        "recordSet": [{
            "@type": "cr:RecordSet", "@id": "leaderboard", "name": "leaderboard",
            "field": [{
                "@type": "cr:Field", "@id": f"leaderboard/{name}", "name": name, "description": desc, "dataType": kind,
                "source": {"fileObject": {"@id": "leaderboard.csv"}, "extract": {"column": name}},
            } for name, kind, desc in COLUMNS],
        }],
    }


def llms_txt(boards: list[dict]) -> str:
    out = ["# tw-8gb-llm-bench", "", f"> {TEXT['en']['desc']}", ""]
    for b in boards:
        out += [f"## {b['hardware']}", "", "| model | correct/100 | tool/20 | GPU mWh/query | partly on CPU |",
                "|---|---|---|---|---|"]
        for m in sorted(b["models"], key=lambda m: -m["correct"]):
            energy = "not measured" if m["energy"] is None else f"{m['energy']:.2f}"
            out.append(f"| {m['name']} | {m['correct']} | {m['tool']} | {energy} | {'yes' if m['offloaded'] else 'no'} |")
        out += ["", "Limits:", f"- {key_limit(b, 'en')}", *(f"- {x}" for x in limits(b, "en")), ""]
    out += ["## Files", "", f"- [CSV]({SITE}leaderboard.csv)", f"- [Croissant metadata]({SITE}croissant.json)",
            f"- [English page]({SITE}en/)", f"- [Traditional Chinese page]({SITE})", f"- [Source]({REPO})", ""]
    return "\n".join(out)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def build(out: Path, svg: Path | None = None, results: Path = ROOT / "results") -> list[dict]:
    boards = load_boards(results)
    tasks = (ROOT / "bench" / "tasks" / "v1.jsonl").read_text(encoding="utf-8").splitlines()
    prompts = {t["id"]: t["prompt"] for t in map(json.loads, filter(None, tasks))}
    _write(out / "index.html", page(boards, "zh", prompts))
    _write(out / "en" / "index.html", page(boards, "en", prompts))
    for name in ("style.css", "app.js"):
        shutil.copyfile(WEB / name, out / name)
    csv_text = to_csv(boards)
    _write(out / "leaderboard.csv", csv_text)
    _write(out / "croissant.json", json.dumps(croissant(boards, csv_text), ensure_ascii=False, indent=1) + "\n")
    _write(out / "llms.txt", llms_txt(boards))
    if svg:
        _write(svg, scatter(boards[0]["models"], "zh", "correct", standalone=True) + "\n")
    return boards


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=ROOT / "dist")
    ap.add_argument("--svg", type=Path, default=ROOT / "docs" / "pareto.svg")
    args = ap.parse_args(argv)
    boards = build(args.out, args.svg)
    print(f"完成：{sum(len(b['models']) for b in boards)} 個模型、{len(boards)} 張顯卡")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
