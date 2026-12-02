# Post-Fix Benchmark Baseline: `2026-12-02_knn_self_v1_post_fix`

> **Release State:** **Post-Fix Baseline** — Recorded **after** fixing the PostgreSQL HTTP 503 (`42P10`) bug in `resolve_node_ref` and adding guarded `content` → `description` / `heading` → `section_title` aliases in `sync_project_delta` (Auto & Review modes, `+0` compact MCP schema tokens). Compare directly against the Pre-Fix Baseline in [`2026-12-02_knn_self_v1_pre_fix.md`](2026-12-02_knn_self_v1_pre_fix.md).

- **Run ID:** `20261202_130715_full_compact_live` | **Mode:** `LIVE (full)` | **Traces:** `210` (14 tasks × 5 arms × 3 repeats)
- **Model:** `deepseek/deepseek-v4.1-flash-1017` | **Reasoning Effort:** `medium` | **Limits:** `max_tokens=8192`, `long_task_max_tokens=16384`, `max_turns=16`
- **Target Repo:** `.` | **Fixture:** `knn_self_v1` (70 nodes, 14 tasks `T1`–`T6`)
- **KNN Profile:** `compact` (6 core tools, `638` schema tok/turn with 3 repo tools, `has_structured_content=false` on 100% of calls) | **KNN Backend:** `live_mcp`
- **Init Overhead Source:** `measured_phep_b` (Phase B `setup_cost.py`) | **Report Generated (UTC):** `2026-12-02T16:26:15Z`
- **Machine-Readable Snapshot:** [`2026-12-02_knn_self_v1_post_fix.json`](2026-12-02_knn_self_v1_post_fix.json)

---

## 1. System Health & Pre-Fix → Post-Fix Delta (Arm K)

- **0 PostgreSQL HTTP 503 errors** across all 210 live runs (`analyze_change_impact`: 0 errors, down from 3/3 on `T3a`).
- **0 truncated turns (`finish_reason=length`)** across all 5 arms (210 runs).
- **0 data leakage** (`RepoToolBox` sandbox excludes `benchmarks/token_eval/**` and eval unit tests).

| Arm K Metric | Pre-Fix (`072501`) | Post-Fix (`130715`) | Improvement |
|:---|---:|---:|:---|
| **Logic Tokens** | 7,472,037 | **6,922,716** | **-7.4%** (#1 lowest of 5 arms) |
| **Billable Equiv Tokens** | 2,809,928 | **2,577,420** | **-8.3%** (#1 lowest; -12.0% vs `O`, -14.4% vs `R`) |
| **Cold-Cache Effective USD** | $1.13746 | **$1.05228** | **-7.5%** (#1 lowest; -9.0% vs `O`, -10.9% vs `R`) |
| **Pass Rate** | 39/42 (92.9%) | **39/42 (92.9%)** | **#1 tied** (+14.3% over `R`) |
| **Avg Turns / Median Latency** | 15.17t / 46,844 ms | **14.07t / 42,086 ms** | **-1.10 turns/task, -10.2% latency** |
| **K vs R Total Token Savings (95% CI)** | +1.4% `[-12.1%, +13.8%]` | **+11.1% `[+0.1%, +23.3%]`** | **95% CI now strictly > 0** |
| **Token Break-Even $Q^*(U=0/5/20)$ vs R** | 13 / 39 / 120 queries | **6 / 13 / 36 queries** | **2–3× faster break-even** |
| **`T1 · Locating` Avg Tokens** | 85,000 tok | **31,344 tok** | **-63.1%** |
| **`T5 · Sync & Handoff` Avg Tokens** | 169,221 tok | **131,169 tok** | **-22.5%** (#1 lowest of 5 arms) |

---

## 2. Five-Arm Summary (`R`, `M`, `S`, `O`, `K`)

| Arm | Logic Tokens | MCP Schema Tax | Cached Tokens | Billable Equiv | Effective USD (Warm / Cold) | Pass Rate | USD / Passed Task | Avg Turns | Trunc / MaxTurns | Median Latency |
|:---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **R (Repo Raw)** | 8,058,286 | 136,920 | 6,028,068 | 3,012,639 | $0.35285 / $1.18131 | 33/42 (78.6%) | $0.01069 | 16.33 | 0 / 32 | 47,584 ms |
| **M (Static RepoMap)** | 16,215,829 | 103,740 | 13,934,336 | 3,984,791 | $0.39882 / $2.31360 | 38/42 (90.5%) | $0.01050 | 12.21 | 0 / 19 | 34,354 ms |
| **S (Skill)** | 10,286,941 | 242,704 | 8,126,040 | 3,457,341 | $0.38838 / $1.50791 | 37/42 (88.1%) | $0.01050 | 15.40 | 0 / 29 | 52,083 ms |
| **O (Obsidian MCP)** | 7,590,953 | 413,624 | 5,923,968 | 2,929,904 | **$0.31358** / $1.15661 | **39/42 (92.9%)** | **$0.00804** | 14.88 | 0 / 28 | 47,505 ms |
| **K (KNN MCP)** | **6,922,716** | 361,746 | 5,487,640 | **2,577,420** | $0.32683 / **$1.05228** | **39/42 (92.9%)** | $0.00838 | **14.07** | **0 / 24** | **42,086 ms** |

> **Cache-Variance Note (`K` vs `O`):** Arm `K` uses **~720k fewer total tokens** (`7.28M` vs `8.00M`), **12.0% fewer Billable Equivalent tokens**, and **9.0% lower Cold-Cache USD** than Arm `O`. The minor Warm-Cache USD gap (`$0.32683` vs `$0.31358`, `+$0.013`) is driven by OpenRouter prompt-cache hit variance on `T2b` (`K: $0.01284` vs `O: $0.00424` despite nearly identical token counts `213.7k` vs `200.9k`).

---

## 3. Cluster Paired Bootstrap by Task (10,000 Resamples, 95% CI)

Criteria for **`KNN wins`**: Savings **>= 15.0%**, **95% CI excludes 0** (`CI_low > 0`), and **Pass Rate drop <= 5%** (`Δ Pass Rate >= -5.0%`).

| Comparison (`K` vs Baseline) | Clusters / Pairs | Effective USD Savings (%) | 95% CI (USD) | Total Token Savings (%) | 95% CI (Total) | Logic Token Savings (%) | Δ Pass Rate | Verdict (USD / Total) |
|:---|---:|---:|:---|---:|:---|---:|---:|:---|
| `K` vs `R (Repo Raw)` | 14t / 42p | **+7.4%** | [-15.1%, +24.1%] | **+11.1%** | **[+0.1%, +23.3%]** | **+14.1%** | **+14.3%** | Inconclusive / Inconclusive (savings <15%) |
| `K` vs `M (Static RepoMap)` | 14t / 42p | **+18.1%** | [-4.4%, +34.2%] | **+55.4%** | **[+45.8%, +63.9%]** | **+57.3%** | **+2.4%** | Inconclusive / **KNN wins** (all 3 criteria met) |
| `K` vs `S (Skill)` | 14t / 42p | **+15.8%** | [-5.4%, +32.9%] | **+30.8%** | **[+17.3%, +44.6%]** | **+32.7%** | **+4.8%** | Inconclusive / **KNN wins** (all 3 criteria met) |
| `K` vs `O (Obsidian MCP)` | 14t / 42p | -4.2% | [-40.8%, +22.0%] | +9.0% | [-8.2%, +26.0%] | +8.8% | 0.0% | Inconclusive / Inconclusive |

---

## 4. Break-Even Analysis ($Q, U$) — Phase B Measured

Formula: $Q^*(U) = \lceil (\Delta I + U \cdot \max(0, \Delta M)) / \Delta q \rceil$.

### By Tokens
| `K` vs Baseline | $\Delta I$ (Init Tokens) | $\Delta q$ (Savings / Query) | $\Delta M$ (Maint / Update) | $Q^*(U=0)$ | $Q^*(U=5)$ | $Q^*(U=20)$ |
|:---|---:|---:|---:|---:|---:|---:|
| `K` vs `R (Repo Raw)` | 143,107 | 27,713 | 42,202 | **6 queries** | **13 queries** | **36 queries** |
| `K` vs `M (Static RepoMap)` | 20,791 | 202,577 | -87,810 | **1 query** | **1 query** | **1 query** |
| `K` vs `S (Skill)` | 34,367 | 66,262 | -77,027 | **1 query** | **1 query** | **1 query** |
| `K` vs `O (Obsidian MCP)` | 31,209 | 8,833 | -58,190 | **4 queries** | **4 queries** | **4 queries** |

### By Effective USD
| `K` vs Baseline | $\Delta I$ (USD) | $\Delta q$ (USD / Query) | $\Delta M$ (USD / Update) | $Q^*_{USD}(U=0)$ | $Q^*_{USD}(U=5)$ | $Q^*_{USD}(U=20)$ |
|:---|---:|---:|---:|---:|---:|---:|
| `K` vs `R (Repo Raw)` | $0.00868 | $0.00095 | $0.00229 | **10 queries** | **22 queries** | **58 queries** |
| `K` vs `M (Static RepoMap)` | $0.00409 | $0.00166 | -$0.00036 | **3 queries** | **3 queries** | **3 queries** |
| `K` vs `S (Skill)` | $0.00000 | $0.00134 | -$0.00087 | **0 queries** | **0 queries** | **0 queries** |
| `K` vs `O (Obsidian MCP)` | $0.00346 | -$0.00071 | -$0.00278 | ∞ (no break-even) | ∞ (no break-even) | ∞ (no break-even) |

---

## 5. Per-Category Breakdown & Specialized Diagnostics (`T1`–`T6`)

| Category | Tasks | `R` (Pass · Tok · USD) | `M` (Pass · Tok · USD) | `S` (Pass · Tok · USD) | `O` (Pass · Tok · USD) | `K` (Pass · Tok · USD) | K vs R (USD) | K vs M (USD) |
|:---|---:|---:|---:|---:|---:|---:|---:|---:|
| **T1 · Locating** | 2 | 100% · 78,034 · $0.00269 | 100% · 83,156 · $0.00399 | 100% · 50,839 · $0.00382 | 100% · 47,666 · $0.00160 | **100% · 31,344 · $0.00200** | **+25.5%** | **+49.9%** |
| **T2 · Decision & Rule** | 3 | 67% · 223,418 · $0.00776 | 100% · 372,280 · $0.00906 | 100% · 279,871 · $0.00791 | 100% · 215,271 · $0.00812 | 100% · 216,712 · $0.01088 | -40.2% | -20.0% |
| **T3 · Multi-Hop Impact** | 3 | 89% · 276,949 · $0.01256 | 100% · 570,430 · $0.01075 | 100% · 330,033 · $0.01298 | 100% · 240,416 · $0.00889 | **100% · 262,809 · $0.00932** | **+25.8%** | **+13.3%** |
| **T4 · Scoped Edit Plan** | 2 | 100% · 239,384 · $0.01288 | 83% · 541,457 · $0.01901 | 100% · 288,586 · $0.01225 | 100% · 274,194 · $0.01008 | **100% · 238,297 · $0.01091** | **+15.3%** | **+42.6%** |
| **T5 · Sync & Handoff** | 2 | 50% · 177,471 · $0.00792 | 50% · 499,913 · $0.01013 | 33% · 331,120 · $0.01222 | 83% · 203,638 · $0.01138 | **83% · 131,169 · $0.00674** | **+14.9%** | **+33.5%** |
| **T6 · Missing Evidence** | 2 | 67% · 120,428 · $0.00485 | 100% · 181,336 · $0.00363 | 83% · 169,541 · $0.00511 | 67% · 125,068 · $0.00369 | 67% · 93,985 · $0.00453 | +6.5% | -25.0% |

| Arm | T3 Precision / Recall / F1 | T5 Stale Citations | T5 Maint / Query Tokens | T6 Hallucination Count |
|:---|---:|---:|---:|---:|
| **R (Repo Raw)** | 0.62 / 0.88 / 0.72 | 1 | 60,889 / 116,582 | 2 |
| **M (Static RepoMap)** | 0.73 / 1.00 / 0.84 | 1 | 190,902 / 309,011 | 0 |
| **S (Skill)** | 0.67 / 0.94 / 0.78 | 4 | 180,118 / 151,001 | 1 |
| **O (Obsidian MCP)** | 0.66 / 0.88 / 0.74 | 1 | 161,281 / 42,357 | 2 |
| **K (KNN MCP)** | 0.62 / **1.00** / 0.76 | 2 | **103,091 / 28,078** | 2 |

---

## 6. Anti-Bias & 3-Judge Deterministic Committee Audit

- **Arm Rotation:** `rotate` (`seed=42`) | **Prompt Symmetry:** `neutral_shared_rule5` | **Grader:** `100% deterministic absolute 10-pt rubric ($0)`
- **Evidence Grounding Rate (Avg):** `100.0%`
- **Unanimous Agreement Rate:** `87.6%` (`unanimous_pass=176`, `unanimous_fail=8`, `split_vote=26` / `210` traces; Arm `K` had only 2 split votes: `K_T3c_r1` and `K_T5a_r1`).
