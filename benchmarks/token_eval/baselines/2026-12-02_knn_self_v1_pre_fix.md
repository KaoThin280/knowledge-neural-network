# Recorded Benchmark Baseline: `knn_self_v1` (Pre-Fix Release — 2026-12-02)

- **Run ID:** `20261202_072501_full_compact_live`
- **Mode:** `LIVE (full)` | **Model:** `deepseek/deepseek-v4.1-flash-1017` | **KNN Profile:** `compact` (6 tools) | **KNN Backend:** `live_mcp`
- **Target Repo:** `.` | **Fixture:** `knn_self_v1` (70 nodes, 180 directed edges, 14 tasks × 3 repeats = 42 runs/arm, 210 traces total)
- **Limits:** `max_tokens=8192`, `long_task_max_tokens=16384` (for `T3`/`T4`), `max_turns=16`, `reasoning_effort=medium`
- **Init Overhead Source:** `measured_phep_b` (Phase B measured via `setup_cost.py`, timestamp `2026-12-02T07:22:57Z`)
- **Pricing (USD / 1M tokens):** Prompt `$0.14`, Cached `$0.014`, Completion `$0.28`, Reasoning `$0.28`
- **Generated At (UTC):** `2026-12-02T10:47:10.671864+00:00`
- **Machine-Readable Snapshot:** [2026-12-02_knn_self_v1_pre_fix.json](2026-12-02_knn_self_v1_pre_fix.json)

---

## Pre-Fix Caveats

This baseline was captured **before** the backend PostgreSQL and MCP field-alias fixes. Two known pre-fix issues impacted Arm `K` (`KNN MCP`) during this live run (accounting for all `4` tool errors recorded on Arm `K`):

1. **PostgreSQL HTTP 503 on `analyze_change_impact` (`T3a`, 3/3 repeats):**
   - Calling `analyze_change_impact` on `T3a` triggered PostgreSQL error `42P10` (`InvalidColumnReference` in `resolve_node_ref` due to `SELECT DISTINCT ... ORDER BY n.id`), returning HTTP 503 on all 3 repeats.
   - As a result, Arm `K` could not use 1-shot graph traversal on `T3a` and had to fall back to `repo_grep` / `repo_read_file` for 15 turns (`284,788` avg tokens, `16.0` avg turns). Despite this fallback, Arm `K` still passed 3/3 repeats on `T3a` and led the `T3` category overall (`1.00` recall, `0.83` F1, `+22.0%` USD savings vs `R`, `+49.2%` vs `M`).
2. **`sync_project_delta` field-alias friction (`T5a` & `T5b_r3`, 1 HTTP 400):**
   - On `T5a`, the model attempted to pass `content` instead of `description` when updating node body prose, causing extra verification/retry turns before discovering `description`.
   - On `T5b_r3`, the model passed `heading` instead of `section_title`, triggering 1 HTTP 400 validation error.

Post-fix benchmark runs will be diffed directly against this baseline snapshot.

---

## 1. Five-Arm Summary (`R`, `M`, `S`, `O`, `K`)

| Arm | Logic Tokens | MCP Schema Tax | Cached Tokens | Billable Equiv | Effective USD (Warm / Cold) | Pass Rate | USD / Passed Task | Avg Turns | Trunc / MaxTurns | Median Latency |
|:---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **R (Repo Raw)** | 7,837,903 | 137,970 | 5,903,936 | 2,901,928 | $0.34274 / $1.15017 | 35/42 (83.3%) | $0.00979 | 16.45 | 0 / 33 | 45,417 ms |
| **M (Static RepoMap)** | 16,230,612 | 104,580 | 13,954,112 | 4,011,665 | $0.43241 / $2.31985 | 38/42 (90.5%) | $0.01138 | 12.36 | 1 / 20 | 39,046 ms |
| **S (Skill)** | 10,300,525 | 244,674 | 8,111,398 | 3,493,042 | $0.42375 / $1.51106 | 37/42 (88.1%) | $0.01145 | 15.50 | 0 / 30 | 47,595 ms |
| **O (Obsidian MCP)** | 7,611,413 | 408,766 | 6,016,000 | 2,859,239 | $0.32241 / $1.15831 | 36/42 (85.7%) | $0.00896 | 14.74 | 0 / 30 | 46,392 ms |
| **K (KNN MCP)** | 7,472,037 | 387,904 | 5,905,280 | 2,809,928 | $0.32120 / $1.13746 | 39/42 (92.9%) | $0.00824 | 15.17 | 2 / 28 | 46,844 ms |

> **Notes:**
> - `Logic Tokens = Total Tokens - MCP Schema Tax`.
> - `Billable Equiv` weights tokens by actual price ratio (`1.0× uncached prompt + 0.1× cached + 2.0× completion`).
> - `Effective USD (Warm / Cold)` compares actual warm-cache spend against a cold-cache counterfactual (`cached_tokens = 0`).
> - `Trunc / MaxTurns` counts turns truncated by `finish_reason=length` and runs reaching `max_turns`.
> - Arm `K` achieved the highest pass rate (`92.9%`, `39/42`), lowest Effective USD (`$0.32120`), and lowest cost per passed task (`$0.00824`).

---

## 2. Cluster Paired Bootstrap by Task (10,000 Resamples, 95% CI)

Resampling is clustered by **Task** (`n_tasks=14`, `n_pairs=42`, keeping all 3 repeats of each task together to avoid artificially narrow CIs).
Criteria for **`KNN wins`**: Savings **>= 15.0%**, **95% CI excludes 0** (`CI_low > 0`), and **Pass Rate drop <= 5%** (`Δ Pass Rate >= -5.0%`).

| Comparison (`K` vs Baseline) | Task Clusters / Pairs | Effective USD Savings (%) | 95% CI (USD) | Total Token Savings (%) | 95% CI (Total) | Logic Token Savings (%) | Δ Pass Rate | Verdict (USD / Total) |
|:---|---:|---:|:---|---:|:---|---:|---:|:---|
| `K` vs `R (Repo Raw)` | 14t / 42p | **+6.3%** | [-12.8%, +21.8%] | +1.4% | [-12.1%, +13.8%] | +4.7% | +9.5% | Inconclusive / Inconclusive (savings <15%, 95% CI includes 0) |
| `K` vs `M (Static RepoMap)` | 14t / 42p | **+25.7%** | [-6.5%, +45.7%] | +51.9% | [+41.6%, +59.4%] | +54.0% | +2.4% | Inconclusive / KNN wins (all 3 criteria met) |
| `K` vs `S (Skill)` | 14t / 42p | **+24.2%** | [+4.8%, +41.1%] | +25.5% | [+15.6%, +34.4%] | +27.5% | +4.8% | **KNN wins** / KNN wins |
| `K` vs `O (Obsidian MCP)` | 14t / 42p | **+0.4%** | [-24.1%, +20.8%] | +2.0% | [-13.1%, +13.8%] | +1.8% | +7.2% | Inconclusive / Inconclusive (savings <15%, 95% CI includes 0) |

---

## 3. Phase B Break-Even Analysis $Q^*(U)$ (Tokens & Effective USD)

Init overhead source: **`measured_phep_b`** (measured from scratch via `setup_cost.py`).

### Measured Phase B Init Overhead (`init_overhead_knn_self_v1.json`)

| Arm | Method | Scan LLM Tokens | Enrichment LLM Tokens | Total Init Tokens | Init Cost (USD) | Output Artifact Tokens |
|:---|:---|---:|---:|---:|---:|---:|
| **R (Repo Raw)** | `none` | 0 | 0 | 0 | $0.00000 | 0 |
| **M (Static RepoMap)** | `llm_from_scratch` | 0 | 122,316 | 122,316 | $0.00459 | 6,722 |
| **S (Skill)** | `llm_from_scratch` | 0 | 108,740 | 108,740 | $0.02191 | 6,956 |
| **O (Obsidian MCP)** | `llm_from_scratch` | 0 | 111,898 | 111,898 | $0.00522 | 7,112 |
| **K (KNN MCP)** | `knn_scan_plus_llm_enrichment` | 0 (27 nodes / 98 edges in 553 ms) | 143,107 | 143,107 | $0.00868 | 25,918 |

Formula: $Q^*(U) = \lceil (\Delta I + U \cdot \max(0, \Delta M)) / \Delta q \rceil$, where $\Delta I = \max(0, I_K - I_B)$ is init overhead delta, $\Delta q$ is mean savings per query (query phase), and $\Delta M$ is maintenance delta per repo update $U$ (`T5` maintenance phase).

### Break-Even by Total Tokens

| `K` vs Baseline | $\Delta I$ (Init Tokens) | $\Delta q$ (Savings / Query) | $\Delta M$ (Maint / Update) | $Q^*(U=0)$ | $Q^*(U=5)$ | $Q^*(U=20)$ |
|:---|---:|---:|---:|---:|---:|---:|
| `K` vs `R (Repo Raw)` | 143,107 | 11,683 | 62,459 | 13 queries | 39 queries | 120 queries |
| `K` vs `M (Static RepoMap)` | 20,791 | 186,204 | -109,110 | 1 queries | 1 queries | 1 queries |
| `K` vs `S (Skill)` | 34,367 | 62,424 | -10,572 | 1 queries | 1 queries | 1 queries |
| `K` vs `O (Obsidian MCP)` | 31,209 | 3,554 | -1,831 | 9 queries | 9 queries | 9 queries |

### Break-Even by Effective USD (Phase B Measured)

| `K` vs Baseline | $\Delta I$ (USD) | $\Delta q$ (USD / Query) | $\Delta M$ (USD / Update) | $Q^*_{USD}(U=0)$ | $Q^*_{USD}(U=5)$ | $Q^*_{USD}(U=20)$ |
|:---|---:|---:|---:|---:|---:|---:|
| `K` vs `R (Repo Raw)` | $0.00868 | $0.00075 | $0.00166 | 12 queries | 23 queries | 56 queries |
| `K` vs `M (Static RepoMap)` | $0.00409 | $0.00265 | $0.00002 | 2 queries | 2 queries | 2 queries |
| `K` vs `S (Skill)` | $0.00000 | $0.00231 | -$0.00094 | 0 queries | 0 queries | 0 queries |
| `K` vs `O (Obsidian MCP)` | $0.00346 | -$0.00044 | -$0.00329 | ∞ (no break-even) | ∞ (no break-even) | ∞ (no break-even) |

---

## 4. Per-Category (`T1`–`T6`) & Diagnostic Breakdown

### 4.1. Per-Category Summary

| Category | Tasks | `R` (Pass / Avg Tok / Avg USD) | `M` (Pass / Avg Tok / Avg USD) | `S` (Pass / Avg Tok / Avg USD) | `O` (Pass / Avg Tok / Avg USD) | `K` (Pass / Avg Tok / Avg USD) | K vs R (USD) | K vs M (USD) |
|:---|---:|---:|---:|---:|---:|---:|---:|---:|
| **T1 · Locating** | 2 | 100% · 69,554 · $0.00266 | 100% · 88,028 · $0.00375 | 100% · 95,571 · $0.00399 | 100% · 62,628 · $0.00148 | 100% · 85,000 · $0.00242 | +9.3% | +35.6% |
| **T2 · Decision & Rule** | 3 | 67% · 216,852 · $0.00827 | 100% · 295,890 · $0.00814 | 100% · 281,774 · $0.00867 | 100% · 223,772 · $0.00854 | 100% · 218,720 · $0.01040 | -25.8% | -27.8% |
| **T3 · Multi-Hop Impact** | 3 | 100% · 262,936 · $0.01077 | 100% · 586,008 · $0.01653 | 100% · 332,371 · $0.01583 | 100% · 281,535 · $0.01211 | 100% · 242,086 · $0.00840 | +22.0% | +49.2% |
| **T4 · Scoped Edit Plan** | 2 | 100% · 254,157 · $0.01318 | 100% · 565,948 · $0.01884 | 100% · 298,066 · $0.01255 | 100% · 257,595 · $0.00806 | 100% · 271,690 · $0.01198 | +9.1% | +36.4% |
| **T5 · Sync & Handoff** | 2 | 50% · 205,334 · $0.00837 | 33% · 530,012 · $0.00925 | 50% · 290,396 · $0.01138 | 67% · 151,609 · $0.00952 | 83% · 169,221 · $0.00663 | +20.7% | +28.4% |
| **T6 · Missing Evidence** | 2 | 83% · 80,587 · $0.00436 | 100% · 215,698 · $0.00322 | 67% · 152,282 · $0.00594 | 33% · 106,904 · $0.00369 | 67% · 92,870 · $0.00430 | +1.4% | -33.4% |

### 4.2. Specialized Diagnostics (`T3`, `T5`, `T6`)

| Arm | T3 Precision / Recall / F1 | T5 Stale Citations | T5 Maint / Query Tokens | T6 Hallucination Count |
|:---|---:|---:|---:|---:|
| **R (Repo Raw)** | 0.63 / 0.88 / 0.72 | 0 | 71,778 / 133,555 | 1 |
| **M (Static RepoMap)** | 0.65 / 1.00 / 0.78 | 3 | 243,348 / 286,664 | 0 |
| **S (Skill)** | 0.69 / 0.94 / 0.79 | 2 | 144,809 / 145,587 | 2 |
| **O (Obsidian MCP)** | 0.69 / 0.94 / 0.78 | 3 | 136,068 / 15,541 | 4 |
| **K (KNN MCP)** | 0.71 / 1.00 / 0.83 | 1 | 134,238 / 34,984 | 2 |

---

## 5. Anti-Bias & Grader Audit (3-Judge Deterministic Committee)

- **Arm Rotation Mode:** `rotate` (`schedule_seed=42`) | **Prompt Symmetry:** `neutral_shared_rule5`
- **Grader Mode:** `deterministic_absolute_rubric_3judge_committee` (`$0` cost, 100% reproducible)
- **Model Calls / Tool Calls / Traces:** `3,117` model calls | `5,966` tool calls | `210` traces (`88.1%` overall pass rate)
- **Evidence Grounding Rate (Avg):** `100.0%` (`0.9996`)
- **Unanimous Agreement Rate:** `87.1%` (`unanimous_pass=174`, `unanimous_fail=9`, `split_vote=27` / `210` traces)
  - Split-vote breakdown by arm: `K=2` (`K_T2a_r2`, `K_T5b_r2`), `M=5`, `S=4`, `O=6`, `R=10`.
