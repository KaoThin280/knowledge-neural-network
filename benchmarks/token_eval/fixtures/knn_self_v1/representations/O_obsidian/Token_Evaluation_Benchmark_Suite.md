---
title: "Token Evaluation Benchmark Suite"
category: "Module"
aliases: ["benchmarks/token_eval", "harness.py", "scoring.py", "report.py"]
commit: "591422d37156bda0a42bf43009de31bbcb57dfa6"
---

# Token Evaluation Benchmark Suite

**Brief:** 5-arm (R/M/S/O/K) multi-turn LLM evaluation harness with symmetric prompts, deterministic grader, task-clustered paired bootstrap, Effective USD accounting, and Phase B setup cost tracker.
**Files:** `benchmarks/token_eval/runner/harness.py`, `benchmarks/token_eval/runner/arm_adapters.py`, `benchmarks/token_eval/runner/openrouter_client.py`, `benchmarks/token_eval/runner/setup_cost.py`, `benchmarks/token_eval/grader/scoring.py`, `benchmarks/token_eval/grader/report.py`
**Symbols:** `run_benchmark`, `build_arm_adapter`, `grade_trace`, `cluster_paired_bootstrap_savings`, `measure_setup_costs`

## Description
Evaluates KNN MCP against Raw Repo (R), Static RepoMap (M), Progressive Skill (S), and Obsidian MCP (O) across T1-T6 tasks in `benchmarks/token_eval/` without modifying target repositories on disk.

## Implementation & Invariants
Supports both `--dry-run` ($0) and live OpenRouter + live `--knn-url` execution across `compact` and `full` MCP profiles.

## Links
- Outgoing `calls` -> [[MCP_JSON_RPC_2_0_Server_Profile_Router|MCP JSON-RPC 2.0 Server & Profile Router]]
- Outgoing `calls` -> [[CLI_Stdio_Bridge_Zero_LLM_Scanner|CLI Stdio Bridge & Zero-LLM Scanner]]
- Index: [[INDEX]]
