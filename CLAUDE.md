# CLAUDE.md
## 專案目標：`tw-8gb-llm-bench`

打造開源、可完全重現的 **「8GB VRAM 家用顯卡繁中實務模型評測與能耗（Wh/query）基準框架」**。

### 評測與科學誠實紅線
- **嚴禁主觀灌水與題庫外洩**：所有評測題目須具確定性自動計分規則（JSON Schema、數值容忍度、必要關鍵事實、拒答幻覺檢測），並清楚標註題庫版本與法規基準日期。
- **能耗量測可重現性**：NVML 功率取樣須扣除靜置基線（idle baseline）並等待尾段回落（參考先前重疊量測修正經驗，嚴格單執行緒排隊跑評測，絕不並發污染 Wh 讀數），且公開每次評測的硬體規格、量化版本、溫度與原始結果檔。

## 開發原則（必守）

1. **公開倉庫零個資紅線**：本倉庫為公開開源專案，嚴禁提交任何本機電腦路徑、個人真實姓名、私人 Email、內網 IP、API 金鑰或未授權商業資料。
2. **證據優先與 Phase 0 閘門**：每項演算法、物理或資料集實作皆須先通過對應 Issue 的 Phase 0 可行性與精準度檢核；若實證未達門檻，誠實記錄數據並縮減或止損，絕不捏造參數或硬湊結論。
3. **2027 工程基準**：
   - Rust 一律採用 **Edition 2024**，並配 `deny.toml`（`cargo-deny`）檢查授權與漏洞；
   - 前端與工具鏈採用 **Node 24 LTS**、嚴格 TypeScript、零 `unsafe-inline` 腳本之 CSP（含 Trusted Types 規劃）、`@view-transition`、`forced-colors: active` 與 WCAG 2.2 AA / 320px 無溢出；
   - GitHub Actions 一律使用 Node 24 版 Action、鎖定完整 **40 碼 commit SHA**、設定最小 `permissions` 與 `timeout-minutes`；
   - 公開互動頁提供中英雙語（`zh-TW` + `en`）與清楚的模型假設／限制揭露。
