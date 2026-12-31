# TW 8GB LLM Bench · 8GB 顯卡繁中實務模型天梯與每題耗電榜

> **Open reproducible benchmark for 8GB VRAM GPUs on Taiwan Traditional Chinese practical tasks, tool-calling accuracy, and energy per query (Wh).**
>
> 專為台灣常見 8GB 顯卡（RTX 3070／4060 等）打造的開源可重現評測框架：公開評比最新本地開源小模型在「台灣實務知識、繁中工具呼叫零幻覺率、生成速度與每題實測耗電（Wh）」的真實表現。

**互動天梯網站 / Live leaderboard：<https://kbs0830.github.io/tw-8gb-llm-bench/>**（[English](https://kbs0830.github.io/tw-8gb-llm-bench/en/)）

![準確率 × 每題顯卡耗電的 Pareto 散點圖（自動產生）](docs/pareto.svg)

實心點代表沒有更划算的選擇、空心點代表有更划算的、方形代表部分在 CPU 上算。耗電只算顯卡、是固定 10 題的平均（不是 100 題）；正確數只在一張 RTX 3070 上跑，相差 5 題以內不能排高下。完整限制見天梯網頁與 [`docs/FINDINGS_V3.md`](docs/FINDINGS_V3.md)。

- **License**: MIT
- **Target Stack (2027 Standards)**: Python 3.14 / Node 24 · Ollama / llama.cpp · NVML GPU Power Telemetry (Wh) · Deterministic Eval Harness · Static Leaderboard
- **Author**: [@kbs0830](https://github.com/kbs0830) · [kbs0830.com](https://kbs0830.com)

## What It Does / 核心功能

- **Deterministic, Anti-Vibe Evaluation** — No vague "LLM-as-a-judge" guessing: every task is graded deterministically against verified ground-truth rules (structured JSON tool-calling schemas, Taiwan railway/THSR transfer logic, Taiwan/Japan customs & tax calculations, Traditional Chinese vs. Simplified/mainland terminology precision, and abstention on unanswerable questions).
- **Hardware-Grounded Energy Telemetry (Wh / query & tok/Joule)** — Integrates high-frequency NVML GPU power sampling (baseline-subtracted with tail cooldown, isolating concurrent load) so developers can compare **Accuracy × Latency (TTFT / tok/s) × Energy (Wh/query)** on realistic 8GB VRAM consumer GPUs.
- **100% Open & Reproducible Leaderboard** — Every benchmark run outputs signed, version-pinned JSON reports (exact model quantization hash, runtime version, GPU temperature/VRAM peak, per-question pass/fail matrix) rendered into a zero-backend bilingual static leaderboard.

## 天梯網站

```bash
python -m bench.site                     # 產生 dist/（中英網頁、CSV、croissant.json、llms.txt）與 docs/pareto.svg
python -m http.server -d dist 8000       # 本機看
```

網頁測試需要 Node 24：`npm install`、`npx playwright install chromium`、`npm run typecheck`、`npm test`。

`dist/` 是純靜態檔案，可放任何靜態主機。頁面上的數字全部由 `results/` 算出來，不要手改。

## 用自己的顯卡跑並提交 PR 上榜

需要 NVIDIA 顯卡（用 `nvidia-smi` 量功率）、Python 3.14、Ollama。模型自己先下載好。

1. Fork 並 clone 這個倉庫。
2. 跑 100 題：`python -m bench.runner`（中斷後重跑同一指令會接著做）。
3. 量耗電：`python -m bench.v3 --deadline 07:00`。先量 `gemma3:1b` 與 `gemma3:4b`（兩個都要有），通過重複性門檻才量其他模型；量的時候不要用這台電腦。方法見 [`docs/METHODOLOGY_V3.md`](docs/METHODOLOGY_V3.md)。
4. 跑 `python -m bench.site`，再跑 `python -m unittest`，確認自己的顯卡出現在網頁上。
5. 開 PR，附上 `results/<你的顯卡>/` 的 JSON 與更新後的 `docs/pareto.svg`。請先打開 JSON 確認沒有不想公開的內容。

沒通過重複性門檻的耗電會顯示「未量測」，不畫在圖上。每張顯卡各自一區，不混在一起排名。

## Roadmap / 開發藍圖

See [GitHub Issues](https://github.com/kbs0830/tw-8gb-llm-bench/issues) for phased milestones:
1. Phase 0: Deterministic 100-item Taiwan Practical & Tool-Calling Eval Suite Design + NVML `Wh/query` measurement calibration (repeatability CV < 5%)
2. Reproducible Benchmark Runner: Automated Ollama / `llama.cpp` harness with strict VRAM/OOM guard, JSON Schema tool validator, and energy telemetry
3. First 8GB GPU Baseline Run: Benchmark 5–8 leading 2026–2027 open models (3B–14B quantizations fitting 8GB VRAM) and publish transparent raw results
4. Static Interactive Leaderboard & 2027 Standards: Accuracy-vs-Wh Pareto chart, `croissant.json` dataset export, bilingual `zh-TW`/`en`, WCAG 2.2 AA

## License

Released under the [MIT License](LICENSE).
