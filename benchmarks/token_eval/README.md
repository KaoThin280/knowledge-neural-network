# KNN Token Efficiency Benchmark (`benchmarks/token_eval`)

A reproducible, scientifically rigorous benchmark harness for quantitatively measuring **token usage**, **Effective Cost (USD)**, **accuracy**, and **break-even thresholds** of **Knowledge Neural Network (KNN MCP)** against four baseline context strategies on the same codebase (`--target-repo` is strictly read-only — **zero disk mutations**).

---

## 1. Five Experimental Arms (Symmetric Prompts)

All five arms share the exact same three read-only repository tools (`repo_list_dir`, `repo_grep`, `repo_read_file`) and identical epistemic guidance (`BASE_SYSTEM_PROMPT` Rule 5 — no arm-label leakage, no `"CALL FIRST"` or asymmetric trust coaching).

| Arm | Strategy | Knowledge Source | What It Measures |
| --- | -------- | ---------------- | ---------------- |
| **R** | Repo Raw | Direct codebase exploration via repo tools only | Stateless baseline with zero indexing overhead |
| **M** | Static RepoMap | Full `ARCHITECTURE.md` injected into the system prompt | Static context bloat vs provider prompt-cache hits |
| **S** | Progressive Skill | Compact `SKILL.md` frontmatter/index + `skill_open_guide` and `skill_read_reference` | File-based progressive disclosure |
| **O** | Obsidian MCP | Isolated temp copy of local Markdown vault + 5 `obsidian_*` tools (`list`, `search`, `read`, `backlinks`, `upsert`) | Writable flat `[[wikilink]]` note graph baseline |
| **K** | **KNN MCP** | 3-tier L0/L1/L2 Markdown (`compact` 6-tool default vs `full` 24-tool opt-in) via live `--knn-url` or parity-checked `InMemoryKNNGraph` | Structured directed knowledge graph with code anchors, bounded wire format, and isolated MCP schema tax |

---

## 2. Six Task Categories (`T1`–`T6`) & Honest Expectations

- **T1 (`locating`):** Pinpoint exact files and symbols for a config/guard. *Honest expectation:* M/S/K competitive; R slightly higher.
- **T2 (`decision`):** Explain cross-layer architectural rules/invariants with grounded citations. *Honest expectation:* K saves prompt tokens vs bloated M at medium scale (~70+ nodes).
- **T3 (`impact_analysis`):** 2-hop upstream callers & downstream dependencies (`Precision / Recall / F1`). *Honest expectation:* **KNN strongly wins** via 1-shot `analyze_change_impact`.
- **T4 (`scoped_edit_plan`):** Cross-module edit & verification plan (no disk edits). *Honest expectation:* K wins or ties M at lower effective cost.
- **T5 (`sync_handoff`):** Two-phase evaluation with strictly in-memory C1 overlays (zero disk mutations, C1 applied in **both** maintenance and query phases):
  - **T5a (`code_delta_drift`):** Tests C0->C1 sync and stale-doc drift resistance (M/S static docs remain at C0 while repo is at C1).
  - **T5b (`handoff_decision`):** Combines C1 code delta + out-of-band Session-1 rollout decision, cleanly isolating persistent writable memory (K/O) vs static docs (M/S) and stateless repo (R).
- **T6 (`missing_evidence`):** Hallucination trap for features that do **not** exist. *Honest expectation:* All arms pass; R/M may remain competitive because negative confirmation requires exhaustive search.

---

## 3. Built-In Fixtures (Strictly `<= 500` Nodes)

| Fixture | Target Repo | Scale | Tasks | Purpose |
| --- | --- | --- | --- | --- |
| `sample_project` | `.` | 4 facts | 2 (`T1`, `T2`) | Fast smoke test |
| `steam_demo` | External `Steam-Game-Data-Demo` | 12 nodes / 20 facts (~2.6k-tok `ARCHITECTURE.md`) | 6 (`T1`–`T6`) | Small-repo baseline |
| **`knn_self_v1`** | `.` (`knowledge-neural-network`) | **70 nodes / 180 directed edges** (~20k-tok `ARCHITECTURE.md`) | **14 (`T1a`–`T6b`)** | Realistic medium-scale public benchmark with `n_tasks=14` clusters for valid Cluster Paired Bootstrap CIs |

---

## 4. Quickstart

Run all commands from the `knowledge-neural-network/` repository root.

### A. Zero-Cost `--dry-run` on `knn_self_v1` (`$0`)

```bash
python -m benchmarks.token_eval.runner.harness \
  --target-repo . \
  --fixture knn_self_v1 \
  --arms R,M,S,O,K \
  --mode pilot \
  --repeats 1 \
  --dry-run
```

### B. Phase B — Measuring From-Scratch Setup Cost (`knn scan` = 0 LLM Tokens)

```bash
# Dry-run ($0, runs real stdlib `knn scan` at 0 LLM tokens + synthetic enrichment)
python -m benchmarks.token_eval.runner.setup_cost \
  --target-repo . \
  --arms R,M,S,O,K \
  --dry-run

# Live Phase B measurement (writes init_overhead_<ts>_live.json for Break-Even Q*(U))
python -m benchmarks.token_eval.runner.setup_cost \
  --target-repo . \
  --arms R,M,S,O,K \
  --model deepseek/deepseek-v4.1-flash-1017
```

### C. Phase A — Live Full Run Against Real Local KNN MCP Backend (`--knn-url`)

Start local KNN (`knn start` at `http://127.0.0.1:8000`), ingest `knn_self_v1` blueprint, then run:

```bash
python -m benchmarks.token_eval.runner.harness \
  --target-repo . \
  --fixture knn_self_v1 \
  --arms R,M,S,O,K \
  --mode full \
  --repeats 3 \
  --max-tokens 8192 \
  --long-task-max-tokens 16384 \
  --reasoning-effort medium \
  --max-turns 16 \
  --model deepseek/deepseek-v4.1-flash-1017 \
  --knn-url "http://127.0.0.1:8000" \
  --knn-profile compact \
  --knn-reset-blueprint \
  --init-overhead benchmarks/token_eval/results/init_overhead_<ts>_live.json
```

Compare MCP schema & wire overhead (`compact` 6 tools without `structuredContent` vs `full` 24 tools):

```bash
python -m benchmarks.token_eval.runner.harness \
  --target-repo . \
  --fixture knn_self_v1 \
  --arms K \
  --mode pilot \
  --max-tokens 8192 \
  --long-task-max-tokens 16384 \
  --knn-url "http://127.0.0.1:8000" \
  --knn-profile full
```

### D. Offline Re-Grading & Reporting (`$0`, 100% Deterministic)

```bash
python -m benchmarks.token_eval.grader.report benchmarks/token_eval/results/<run_id>
```

---

## 5. Statistical, Economic & Anti-Bias Methodology

- **Paired A/B Latin-Square Arm Rotation (`--arm-order {rotate,random,fixed}`, default `rotate`):** Rotates arm execution order across `(task_idx, repeat)` blocks so every arm appears evenly across early/mid/late slots, eliminating temporal, OpenRouter routing, and prompt-cache carryover bias. Logs `arm_order`, `exec_order`, and `arm_position` in `run_meta.json` and trace JSONs.
- **100% Free & Automated Deterministic Grader + 3-Judge Committee (`grader/scoring.py`):** Uses an absolute 10-point rubric (never pairwise ranking) paired with 3 independent zero-cost sub-judges (`evidence_grounding_judge` detecting ungrounded/parametric leakage without tool calls, `claim_negation_judge`, and `contract_calibration_judge`). Emits `unanimous_pass` / `unanimous_fail` / `split_vote` (`needs_audit: true`) in `grades.json` and an **Anti-Bias & Grader Audit** section in `SUMMARY.md`.
- **Cluster Paired Bootstrap by Task (`grader/report.py`):** 10,000 resamples grouped by `task_id` (preventing correlated repeats from artificially narrowing 95% CIs), warning whenever `n_tasks < 10`.
- **Cache-Aware Economic Metrics:** Reports **Effective Cost (USD)** (Warm vs Cold Cache), **Billable Token Equivalent** (`1.0× uncached prompt + 0.1× cached + 2.0× completion`), **Per-Category Breakdown**, **MCP Wire Bytes** (`wire_bytes` vs `text_bytes`, `has_structured_content`), and truncation/turn-cap diagnostics (`truncated_length_turns`, `hit_max_turns`).
- **Honest Init Overhead:** Replaces arbitrary multipliers with exact `artifact_lower_bound` in Phase A or measured `measured_phep_b` tokens & USD from `setup_cost.py` (Stage 1 zero-LLM `knn scan` + compact `<= 1,500`-token L0 Stage-2 enrichment summary).
- **Anti-Leakage Sandbox & Long-Task Reliability:** `RepoToolBox` excludes `benchmarks/token_eval/` and eval unit tests (`test_token_eval*.py`, `test_knn_inmemory_parity*.py`) from `list_dir`, `grep`, and `read_file` across both Phase A and Phase B. Default model is `deepseek/deepseek-v4.1-flash-1017` (overridable via `--model` or `KNN_BENCHMARK_MODEL`), with `--reasoning-effort medium`, `--long-task-max-tokens 16384` for `T3`/`T4`, and 1-turn non-reasoning synthesis recovery on empty `finish_reason=length` turns.

---

## 6. Recorded Baselines

| Date | Fixture | Release State | Report | Machine-Readable Snapshot |
| --- | --- | --- | --- | --- |
| `2026-12-02` | `knn_self_v1` | **Post-Fix (Latest)** (`compact` 6-tool live MCP, 210 traces, 0 PG 503) | [2026-12-02_knn_self_v1_post_fix.md](baselines/2026-12-02_knn_self_v1_post_fix.md) | [2026-12-02_knn_self_v1_post_fix.json](baselines/2026-12-02_knn_self_v1_post_fix.json) |
| `2026-12-02` | `knn_self_v1` | Pre-Fix (`compact` 6-tool live MCP, 210 traces) | [2026-12-02_knn_self_v1_pre_fix.md](baselines/2026-12-02_knn_self_v1_pre_fix.md) | [2026-12-02_knn_self_v1_pre_fix.json](baselines/2026-12-02_knn_self_v1_pre_fix.json) |
