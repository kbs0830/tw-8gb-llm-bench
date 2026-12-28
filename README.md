# TW 8GB LLM Bench · 8GB 顯卡繁中實務模型天梯與每題耗電榜

> **Open reproducible benchmark for 8GB VRAM GPUs on Taiwan Traditional Chinese practical tasks, tool-calling accuracy, and energy per query (Wh).**
>
> 專為台灣常見 8GB 顯卡（RTX 3070／4060 等）打造的開源可重現評測框架：公開評比最新本地開源小模型在「台灣實務知識、繁中工具呼叫零幻覺率、生成速度與每題實測耗電（Wh）」的真實表現。

- **License**: MIT
- **Target Stack (2027 Standards)**: Python 3.14 / Node 24 · Ollama / llama.cpp · NVML GPU Power Telemetry (Wh) · Deterministic Eval Harness · Static Leaderboard
- **Author**: [@kbs0830](https://github.com/kbs0830) · [kbs0830.com](https://kbs0830.com)

## What It Does / 核心功能

- **Deterministic, Anti-Vibe Evaluation** — No vague "LLM-as-a-judge" guessing: every task is graded deterministically against verified ground-truth rules (structured JSON tool-calling schemas, Taiwan railway/THSR transfer logic, Taiwan/Japan customs & tax calculations, Traditional Chinese vs. Simplified/mainland terminology precision, and abstention on unanswerable questions).
- **Hardware-Grounded Energy Telemetry (Wh / query & tok/Joule)** — Integrates high-frequency NVML GPU power sampling (baseline-subtracted with tail cooldown, isolating concurrent load) so developers can compare **Accuracy × Latency (TTFT / tok/s) × Energy (Wh/query)** on realistic 8GB VRAM consumer GPUs.
- **100% Open & Reproducible Leaderboard** — Every benchmark run outputs signed, version-pinned JSON reports (exact model quantization hash, runtime version, GPU temperature/VRAM peak, per-question pass/fail matrix) rendered into a zero-backend bilingual static leaderboard.

## Roadmap / 開發藍圖

See [GitHub Issues](https://github.com/kbs0830/tw-8gb-llm-bench/issues) for phased milestones:
1. Phase 0: Deterministic 100-item Taiwan Practical & Tool-Calling Eval Suite Design + NVML `Wh/query` measurement calibration (repeatability CV < 5%)
2. Reproducible Benchmark Runner: Automated Ollama / `llama.cpp` harness with strict VRAM/OOM guard, JSON Schema tool validator, and energy telemetry
3. First 8GB GPU Baseline Run: Benchmark 5–8 leading 2026–2027 open models (3B–14B quantizations fitting 8GB VRAM) and publish transparent raw results
4. Static Interactive Leaderboard & 2027 Standards: Accuracy-vs-Wh Pareto chart, `croissant.json` dataset export, bilingual `zh-TW`/`en`, WCAG 2.2 AA

## License

Released under the [MIT License](LICENSE).
