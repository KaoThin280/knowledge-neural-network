"""Statistical aggregation, paired bootstrap, break-even analysis, and Markdown reporting.

CLI:
    py -3 -m benchmarks.token_eval.grader.report <run_dir> [--tasks <tasks.json>]
"""

from __future__ import annotations

import argparse
import json
import math
import random
import re
import statistics
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .scoring import grade_run
from benchmarks.token_eval.runner.openrouter_client import DEFAULT_PRICING, PricingConfig

ARM_ORDER = ["R", "M", "S", "O", "K"]
ARM_LABELS = {
    "R": "R (Repo Raw)",
    "M": "M (Static RepoMap)",
    "S": "S (Skill)",
    "O": "O (Obsidian MCP)",
    "K": "K (KNN MCP)",
}

CATEGORY_ORDER = [
    "locating",
    "decision",
    "impact_analysis",
    "scoped_edit_plan",
    "sync_handoff",
    "missing_evidence",
]
CATEGORY_LABELS = {
    "locating": "T1 · Locating",
    "decision": "T2 · Decision & Rule",
    "impact_analysis": "T3 · Multi-Hop Impact",
    "scoped_edit_plan": "T4 · Scoped Edit Plan",
    "sync_handoff": "T5 · Sync & Handoff",
    "missing_evidence": "T6 · Missing Evidence",
}

# Fallback artifact-size lower bounds (tokens) if run_meta omits them
DEFAULT_INIT_OVERHEAD = {
    "R": 0,
    "M": 2500,
    "S": 2800,
    "O": 4000,
    "K": 6000,
}


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        rows.append(json.loads(line))
    return rows


def _fmt_int(value: float | int | None) -> str:
    if value is None:
        return "N/A"
    return f"{int(round(value)):,}"


def _fmt_float(value: float | None, decimals: int = 2) -> str:
    if value is None:
        return "N/A"
    return f"{value:.{decimals}f}"


def _fmt_usd(value: float | None, decimals: int = 5) -> str:
    if value is None:
        return "N/A"
    if value < 0:
        return f"-${abs(value):.{decimals}f}"
    return f"${value:.{decimals}f}"


def _fmt_pct(value: float | None, signed: bool = False) -> str:
    if value is None:
        return "N/A"
    sign = "+" if signed and value > 0 else ""
    return f"{sign}{value:.1f}%"


def _escape_md_cell(text: str, max_len: int = 90) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "").strip()).replace("|", "\\|")
    if len(cleaned) > max_len:
        return cleaned[: max_len - 1] + "…"
    return cleaned or "—"


def _quantile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    n = len(sorted_vals)
    pos = q * (n - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def paired_bootstrap_savings(
    baseline_vals: list[float],
    knn_vals: list[float],
    n_bootstrap: int = 10000,
    seed: int = 42,
) -> dict[str, Any]:
    """Compute paired % token savings of KNN vs baseline with 10,000x paired bootstrap 95% CI.

    Savings % = (sum(baseline) - sum(knn)) / sum(baseline) * 100.
    """
    n = min(len(baseline_vals), len(knn_vals))
    if n == 0:
        return {
            "n_pairs": 0,
            "baseline_sum": 0.0,
            "knn_sum": 0.0,
            "savings_pct": None,
            "ci_95_low": None,
            "ci_95_high": None,
            "n_bootstrap": n_bootstrap,
        }

    b_sum = sum(baseline_vals[:n])
    k_sum = sum(knn_vals[:n])
    point_est = ((b_sum - k_sum) / b_sum * 100.0) if b_sum > 0 else 0.0

    rng = random.Random(seed)
    samples: list[float] = []
    for _ in range(n_bootstrap):
        sb = 0.0
        sk = 0.0
        for _ in range(n):
            idx = rng.randrange(n)
            sb += baseline_vals[idx]
            sk += knn_vals[idx]
        if sb > 0:
            samples.append((sb - sk) / sb * 100.0)
        else:
            samples.append(0.0)

    samples.sort()
    ci_low = _quantile(samples, 0.025)
    ci_high = _quantile(samples, 0.975)

    return {
        "n_pairs": n,
        "baseline_sum": round(b_sum, 2),
        "knn_sum": round(k_sum, 2),
        "savings_pct": round(point_est, 2),
        "ci_95_low": round(ci_low, 2),
        "ci_95_high": round(ci_high, 2),
        "n_bootstrap": n_bootstrap,
    }


def cluster_paired_bootstrap_savings(
    pairs_by_task: dict[str, list[tuple[float, float]]],
    n_bootstrap: int = 10000,
    seed: int = 42,
) -> dict[str, Any]:
    """Cluster paired bootstrap resampling by task_id (keeping repeats grouped per task).

    Prevents artificially narrow CIs caused by treating correlated repeats of the same task as i.i.d.
    """
    task_clusters: list[tuple[float, float]] = []
    n_pairs = 0
    for task_id in sorted(pairs_by_task.keys()):
        pairs = pairs_by_task[task_id]
        if not pairs:
            continue
        n_pairs += len(pairs)
        task_clusters.append((sum(b for b, _ in pairs), sum(k for _, k in pairs)))

    n_tasks = len(task_clusters)
    if n_tasks == 0:
        return {
            "n_tasks": 0,
            "n_pairs": 0,
            "low_cluster_warning": True,
            "baseline_sum": 0.0,
            "knn_sum": 0.0,
            "savings_pct": None,
            "ci_95_low": None,
            "ci_95_high": None,
            "n_bootstrap": n_bootstrap,
        }

    b_sum = sum(b for b, _ in task_clusters)
    k_sum = sum(k for _, k in task_clusters)
    point_est = ((b_sum - k_sum) / b_sum * 100.0) if b_sum > 0 else 0.0

    rng = random.Random(seed)
    samples: list[float] = []
    for _ in range(n_bootstrap):
        sb = 0.0
        sk = 0.0
        for _ in range(n_tasks):
            b_c, k_c = task_clusters[rng.randrange(n_tasks)]
            sb += b_c
            sk += k_c
        if sb > 0:
            samples.append((sb - sk) / sb * 100.0)
        else:
            samples.append(0.0)

    samples.sort()
    ci_low = _quantile(samples, 0.025)
    ci_high = _quantile(samples, 0.975)

    return {
        "n_tasks": n_tasks,
        "n_pairs": n_pairs,
        "low_cluster_warning": n_tasks < 10,
        "baseline_sum": round(b_sum, 6),
        "knn_sum": round(k_sum, 6),
        "savings_pct": round(point_est, 2),
        "ci_95_low": round(ci_low, 2),
        "ci_95_high": round(ci_high, 2),
        "n_bootstrap": n_bootstrap,
    }


def compute_breakeven(
    init_k: float,
    init_b: float,
    avg_query_k: float,
    avg_query_b: float,
    maint_k: float,
    maint_b: float,
    update_scenarios: tuple[int, ...] = (0, 5, 20),
    decimals: int | None = None,
) -> dict[str, Any]:
    """Compute break-even query count Q*(U) needed for KNN to amortize setup & maintenance.

    Formula:
        delta_init = max(0, init_k - init_b)
        saving_per_query = avg_query_b - avg_query_k
        delta_maint = maint_k - maint_b
        Q*(U) = ceil((delta_init + U * max(0, delta_maint)) / saving_per_query)
    """
    delta_init = max(0.0, init_k - init_b)
    saving_per_query = avg_query_b - avg_query_k
    delta_maint = maint_k - maint_b

    if decimals is None:
        max_abs = max(
            abs(init_k),
            abs(init_b),
            abs(avg_query_k),
            abs(avg_query_b),
            abs(maint_k),
            abs(maint_b),
        )
        round_digits = 6 if (0.0 < max_abs < 10.0) else 1
    else:
        round_digits = max(0, int(decimals))

    q_by_u: dict[str, int | None] = {}
    for u in update_scenarios:
        if saving_per_query <= 0:
            q_by_u[f"U={u}"] = None
        else:
            total_overhead = delta_init + u * max(0.0, delta_maint)
            q_by_u[f"U={u}"] = int(math.ceil(total_overhead / saving_per_query)) if total_overhead > 0 else 0

    return {
        "init_k_tokens": round(init_k, round_digits),
        "init_baseline_tokens": round(init_b, round_digits),
        "delta_init_tokens": round(delta_init, round_digits),
        "avg_query_k_tokens": round(avg_query_k, round_digits),
        "avg_query_baseline_tokens": round(avg_query_b, round_digits),
        "saving_per_query_tokens": round(saving_per_query, round_digits),
        "maint_k_tokens": round(maint_k, round_digits),
        "maint_baseline_tokens": round(maint_b, round_digits),
        "delta_maint_per_update_tokens": round(delta_maint, round_digits),
        "breakeven_queries": q_by_u,
    }


def _resolve_pricing(run_meta: dict[str, Any]) -> PricingConfig:
    raw = run_meta.get("pricing")
    if isinstance(raw, dict):
        return PricingConfig(
            prompt_per_1m_usd=float(raw.get("prompt_per_1m_usd", DEFAULT_PRICING.prompt_per_1m_usd)),
            cached_per_1m_usd=float(raw.get("cached_per_1m_usd", DEFAULT_PRICING.cached_per_1m_usd)),
            completion_per_1m_usd=float(raw.get("completion_per_1m_usd", DEFAULT_PRICING.completion_per_1m_usd)),
            reasoning_per_1m_usd=float(raw.get("reasoning_per_1m_usd", DEFAULT_PRICING.reasoning_per_1m_usd)),
        )
    return DEFAULT_PRICING


def _extract_trace_totals(trace: dict[str, Any], pricing: PricingConfig = DEFAULT_PRICING) -> dict[str, float]:
    """Normalize totals from a trace JSON (with fallback to summing turns and pricing estimates)."""
    totals = trace.get("totals") or {}
    turns = trace.get("turns") or []

    def _get(key: str) -> float:
        if key in totals and totals[key] is not None:
            return float(totals[key])
        return sum(float(t.get(key) or 0.0) for t in turns)

    prompt_tokens = _get("prompt_tokens")
    cached_tokens = _get("cached_tokens")
    completion_tokens = _get("completion_tokens")
    reasoning_tokens = _get("reasoning_tokens")
    total_tokens = _get("total_tokens")
    tool_schema_tokens = _get("tool_schema_tokens")
    logic_tokens = (
        float(totals["logic_tokens"])
        if "logic_tokens" in totals and totals["logic_tokens"] is not None
        else max(0.0, total_tokens - tool_schema_tokens)
    )
    cost_usd = _get("cost_usd")
    cold_cost_usd = (
        float(totals["cold_cost_usd"])
        if "cold_cost_usd" in totals and totals["cold_cost_usd"] is not None
        else pricing.estimate_cold_cost(
            prompt_tokens=int(prompt_tokens),
            completion_tokens=int(completion_tokens),
            reasoning_tokens=int(reasoning_tokens),
        )
    )
    billable_equiv = (
        float(totals["billable_token_equiv"])
        if "billable_token_equiv" in totals and totals["billable_token_equiv"] is not None
        else pricing.billable_token_equiv(
            prompt_tokens=int(prompt_tokens),
            cached_tokens=int(cached_tokens),
            completion_tokens=int(completion_tokens),
            reasoning_tokens=int(reasoning_tokens),
        )
    )
    query_tokens = (
        float(totals["query_total_tokens"])
        if "query_total_tokens" in totals and totals["query_total_tokens"] is not None
        else sum(float(t.get("total_tokens") or 0.0) for t in turns if str(t.get("phase") or "query") == "query")
    )
    query_cost_usd = (
        float(totals["query_cost_usd"])
        if "query_cost_usd" in totals and totals["query_cost_usd"] is not None
        else sum(float(t.get("cost_usd") or 0.0) for t in turns if str(t.get("phase") or "query") == "query")
    )
    maint_tokens = (
        float(totals["maintenance_total_tokens"])
        if "maintenance_total_tokens" in totals and totals["maintenance_total_tokens"] is not None
        else sum(float(t.get("total_tokens") or 0.0) for t in turns if str(t.get("phase") or "") == "maintenance")
    )
    maint_cost_usd = (
        float(totals["maintenance_cost_usd"])
        if "maintenance_cost_usd" in totals and totals["maintenance_cost_usd"] is not None
        else sum(float(t.get("cost_usd") or 0.0) for t in turns if str(t.get("phase") or "") == "maintenance")
    )
    truncated_length_turns = (
        float(totals["truncated_length_turns"])
        if "truncated_length_turns" in totals and totals["truncated_length_turns"] is not None
        else float(sum(1 for t in turns if str(t.get("finish_reason") or "").lower() == "length"))
    )
    hit_max_turns = float(1.0 if totals.get("hit_max_turns") else 0.0)
    wire_bytes_total = (
        float(totals["wire_bytes_total"])
        if "wire_bytes_total" in totals and totals["wire_bytes_total"] is not None
        else float(
            sum(
                int(tc.get("wire_bytes") or tc.get("payload_bytes") or 0)
                for t in turns
                for tc in (t.get("tool_calls") or [])
            )
        )
    )
    text_bytes_total = (
        float(totals["text_bytes_total"])
        if "text_bytes_total" in totals and totals["text_bytes_total"] is not None
        else float(
            sum(
                int(tc.get("text_bytes") or tc.get("payload_bytes") or 0)
                for t in turns
                for tc in (t.get("tool_calls") or [])
            )
        )
    )
    structured_content_calls = (
        float(totals["structured_content_calls"])
        if "structured_content_calls" in totals and totals["structured_content_calls"] is not None
        else float(
            sum(
                1
                for t in turns
                for tc in (t.get("tool_calls") or [])
                if tc.get("has_structured_content")
            )
        )
    )

    return {
        "turns": float(totals.get("turns") if totals.get("turns") is not None else len(turns)),
        "prompt_tokens": prompt_tokens,
        "cached_tokens": cached_tokens,
        "tool_schema_tokens": tool_schema_tokens,
        "completion_tokens": completion_tokens,
        "reasoning_tokens": reasoning_tokens,
        "total_tokens": total_tokens,
        "logic_tokens": logic_tokens,
        "billable_token_equiv": billable_equiv,
        "cost_usd": cost_usd,
        "cold_cost_usd": cold_cost_usd,
        "latency_ms": _get("latency_ms"),
        "tool_calls_count": float(
            totals.get("tool_calls_count")
            if totals.get("tool_calls_count") is not None
            else sum(len(t.get("tool_calls") or []) for t in turns)
        ),
        "query_total_tokens": query_tokens,
        "query_cost_usd": query_cost_usd,
        "maintenance_total_tokens": maint_tokens,
        "maintenance_cost_usd": maint_cost_usd,
        "truncated_length_turns": truncated_length_turns,
        "hit_max_turns": hit_max_turns,
        "wire_bytes_total": wire_bytes_total,
        "text_bytes_total": text_bytes_total,
        "structured_content_calls": structured_content_calls,
    }


def _select_representative_traces(
    traces_by_key: dict[tuple[str, str, int], dict[str, Any]],
    arms_present: list[str],
    task_ids: list[str],
) -> list[dict[str, Any]]:
    """Select representative traces for Turn-by-Turn Markdown breakdown."""
    selected: list[dict[str, Any]] = []
    seen: set[tuple[str, str, int]] = set()

    def _pick(arm: str, task_id: str) -> None:
        key = (arm, task_id, 1)
        if key in traces_by_key and key not in seen:
            seen.add(key)
            selected.append(traces_by_key[key])

    # Prioritize T3 (2-hop impact) comparing K vs R, and T5 (sync + handoff) for K
    t3_id = next((tid for tid in task_ids if tid.upper().startswith("T3")), None)
    t5_id = next((tid for tid in task_ids if tid.upper().startswith("T5")), None)

    if t3_id:
        for arm in ("K", "R"):
            if arm in arms_present:
                _pick(arm, t3_id)
    if t5_id and "K" in arms_present:
        _pick("K", t5_id)

    # Fallback if neither T3 nor T5 was run
    if not selected and task_ids:
        first_task = task_ids[0]
        for arm in arms_present[:2]:
            _pick(arm, first_task)

    return selected


def _build_turn_breakdown_md(trace: dict[str, Any]) -> list[str]:
    """Render a Turn-by-Turn token breakdown table for a single trace."""
    arm = str(trace.get("arm", ""))
    task_id = str(trace.get("task_id", ""))
    title = str(trace.get("title", ""))
    repeat = trace.get("repeat", 1)
    totals = _extract_trace_totals(trace)

    lines = [
        f"#### Trace `{arm}_{task_id}_r{repeat}` — {ARM_LABELS.get(arm, arm)} on `{task_id}` ({title})",
        "",
        f"- **Turns:** {int(totals['turns'])} | **Total Tokens:** {_fmt_int(totals['total_tokens'])} "
        f"(Logic: {_fmt_int(totals['logic_tokens'])}, Schema Tax: {_fmt_int(totals['tool_schema_tokens'])}, "
        f"Reasoning: {_fmt_int(totals['reasoning_tokens'])}) | **Latency:** {_fmt_int(totals['latency_ms'])} ms",
        "",
        "| Turn | Phase | Tools Called | Prompt | Cached | Schema Tax | Reasoning | Completion | Total | Latency (ms) | Thinking / Reasoning Snippet |",
        "|---:|:---|:---|---:|---:|---:|---:|---:|---:|---:|:---|",
    ]

    for idx, turn in enumerate(trace.get("turns") or [], start=1):
        t_num = turn.get("turn", idx)
        phase = str(turn.get("phase") or "query")
        tcs = turn.get("tool_calls") or []
        tool_names = ", ".join(str(tc.get("tool_name") or tc.get("name") or "?") for tc in tcs) or "*(final answer)*"
        reasoning_text = str(turn.get("reasoning") or turn.get("assistant_content") or "")
        snippet = _escape_md_cell(reasoning_text, max_len=75)
        lines.append(
            f"| {t_num} | {phase} | `{_escape_md_cell(tool_names, 45)}` | "
            f"{_fmt_int(turn.get('prompt_tokens', 0))} | "
            f"{_fmt_int(turn.get('cached_tokens', 0))} | "
            f"{_fmt_int(turn.get('tool_schema_tokens', 0))} | "
            f"{_fmt_int(turn.get('reasoning_tokens', 0))} | "
            f"{_fmt_int(turn.get('completion_tokens', 0))} | "
            f"{_fmt_int(turn.get('total_tokens', 0))} | "
            f"{_fmt_int(turn.get('latency_ms', 0))} | "
            f"{snippet} |"
        )
    lines.append("")
    return lines


def _render_summary_markdown(summary: dict[str, Any], representative_traces: list[dict[str, Any]]) -> str:
    meta = summary.get("run_meta") or {}
    arm_metrics = summary.get("arms") or {}
    arms_present = [a for a in ARM_ORDER if a in arm_metrics] + [a for a in arm_metrics if a not in ARM_ORDER]
    bootstrap_results = summary.get("paired_bootstrap") or {}
    breakeven_results = summary.get("breakeven") or {}
    breakeven_usd_results = summary.get("breakeven_usd") or {}
    category_breakdown = summary.get("by_category") or {}
    task_breakdown = summary.get("tasks") or {}

    mode_badge = "DRY-RUN (Synthetic $0)" if meta.get("dry_run") else f"LIVE ({meta.get('mode', 'pilot')})"
    backend_mode = meta.get("knn_backend_mode") or ("live_mcp" if meta.get("knn_url") else "in_memory_sim")
    init_source = meta.get("init_overhead_source") or "artifact_lower_bound"
    max_tok_str = meta.get("max_tokens", "default")
    long_max_tok_str = meta.get("long_task_max_tokens")
    max_turns_str = meta.get("max_turns", "default")
    limits_str = (
        f"`max_tokens={max_tok_str}`, `long_task_max_tokens={long_max_tok_str}`, `max_turns={max_turns_str}`"
        if long_max_tok_str is not None
        else f"`max_tokens={max_tok_str}`, `max_turns={max_turns_str}`"
    )

    lines: list[str] = [
        f"# Token & Performance Evaluation Report: `{summary.get('run_id', '')}`",
        "",
        f"- **Mode:** `{mode_badge}` | **Model:** `{meta.get('model', 'unknown')}` | **KNN Profile:** `{meta.get('knn_profile', 'compact')}` | **KNN Backend:** `{backend_mode}`",
        f"- **Target Repo:** `{meta.get('target_repo', '')}` | **Fixture:** `{meta.get('fixture', '')}` | **Limits:** {limits_str}",
        f"- **Init Overhead Source:** `{init_source}` | **Report Generated (UTC):** `{summary.get('generated_at_utc', '')}`",
        "",
        "---",
        "",
        "## 1. Five-Arm Summary (`R`, `M`, `S`, `O`, `K`)",
        "",
        "| Arm | Logic Tokens | MCP Schema Tax | Cached Tokens | Billable Equiv | Effective USD (Warm / Cold) | Pass Rate | USD / Passed Task | Avg Turns | Trunc / MaxTurns | Median Latency |",
        "|:---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]

    for arm in arms_present:
        m = arm_metrics[arm]
        pass_str = f"{m['passed_count']}/{m['total_runs']} ({m['pass_rate'] * 100:.1f}%)"
        usd_per_pass = _fmt_usd(m["cost_per_passed_task_usd"]) if m.get("cost_per_passed_task_usd") is not None else "∞ (0 passed)"
        usd_warm_cold = f"{_fmt_usd(m['total_cost_usd'])} / {_fmt_usd(m['total_cold_cost_usd'])}"
        trunc_str = f"{m.get('truncated_length_turns', 0)} / {m.get('hit_max_turns_runs', 0)}"
        lat_str = f"{_fmt_int(m['median_latency_ms'])} ms"
        lines.append(
            f"| **{ARM_LABELS.get(arm, arm)}** | "
            f"{_fmt_int(m['total_logic_tokens'])} | "
            f"{_fmt_int(m['total_tool_schema_tokens'])} | "
            f"{_fmt_int(m['total_cached_tokens'])} | "
            f"{_fmt_int(m['total_billable_token_equiv'])} | "
            f"{usd_warm_cold} | "
            f"{pass_str} | "
            f"{usd_per_pass} | "
            f"{_fmt_float(m['avg_turns'], 2)} | "
            f"{trunc_str} | "
            f"{lat_str} |"
        )

    lines.extend(
        [
            "",
            "> **Note:** `Logic Tokens = Total Tokens - MCP Schema Tax`. "
            "`Billable Equiv` weights tokens by actual price ratio (`1.0× uncached prompt + 0.1× cached + 2.0× completion`). "
            "`Effective USD (Warm / Cold)` compares actual warm-cache spend against a cold-cache counterfactual (`cached_tokens=0`). "
            "`Trunc / MaxTurns` counts turns truncated by `finish_reason=length` and runs reaching `max_turns`.",
            "",
            "---",
            "",
            "## 2. Paired Comparison & Cluster Paired Bootstrap by Task (10,000 Resamples, 95% CI)",
            "",
            "Resampling is clustered by **Task** (keeping all repeats of a task grouped together to avoid artificially narrow CIs). "
            "Criteria for **`KNN wins`**: Savings **>= 15.0%**, **95% CI excludes 0** (`CI_low > 0`), "
            "and **Pass Rate drop <= 5%** (`Δ Pass Rate >= -5.0%`).",
            "",
        ]
    )

    if bootstrap_results:
        any_low_cluster = any(
            bool((res.get("effective_cost_usd") or {}).get("low_cluster_warning"))
            for res in bootstrap_results.values()
        )
        lines.extend(
            [
                "| Comparison (`K` vs Baseline) | Task Clusters / Pairs | Effective USD Savings (%) | 95% CI (USD) | Total Token Savings (%) | 95% CI (Total) | Logic Token Savings (%) | Δ Pass Rate | Verdict (USD / Total) |",
                "|:---|---:|---:|:---|---:|:---|---:|---:|:---|",
            ]
        )
        for baseline, res in bootstrap_results.items():
            usd = res["effective_cost_usd"]
            tot = res["total_tokens"]
            log = res["logic_tokens"]
            ci_usd = f"[{_fmt_pct(usd['ci_95_low'], True)}, {_fmt_pct(usd['ci_95_high'], True)}]"
            ci_tot = f"[{_fmt_pct(tot['ci_95_low'], True)}, {_fmt_pct(tot['ci_95_high'], True)}]"
            v_usd = res.get("verdict_usd", res["verdict"])
            v_tot = res["verdict"]
            verdict_cell = f"**{v_usd}** / {v_tot}" if v_usd == "KNN wins" else f"{v_usd} / {v_tot} ({res['verdict_reason']})"
            lines.append(
                f"| `K` vs `{ARM_LABELS.get(baseline, baseline)}` | {tot['n_tasks']}t / {tot['n_pairs']}p | "
                f"**{_fmt_pct(usd['savings_pct'], True)}** | {ci_usd} | "
                f"{_fmt_pct(tot['savings_pct'], True)} | {ci_tot} | "
                f"{_fmt_pct(log['savings_pct'], True)} | "
                f"{_fmt_pct(res['pass_rate_delta_pct'], True)} | {verdict_cell} |"
            )
        if any_low_cluster:
            lines.extend(
                [
                    "",
                    "> **Statistical Warning:** Fewer than 10 task clusters (`n_tasks < 10`) yields coarser, wider Cluster Bootstrap confidence intervals; run a fixture with >= 12 tasks (such as `knn_self_v1`) for higher statistical reliability.",
                ]
            )
    else:
        lines.append("*Insufficient paired data with arm `K` to run Cluster Paired Bootstrap.*")

    lines.extend(
        [
            "",
            "---",
            "",
            "## 3. Break-Even Analysis ($Q, U$)",
            "",
            f"Init overhead source (`init_overhead_source`): **`{init_source}`** "
            + (
                "(measured from Phase B `setup_cost.py`)."
                if init_source == "measured_phep_b"
                else "(lower bound = raw artifact size, NO arbitrary 2.5× multiplier; run `setup_cost.py` for Phase B to measure actual generation cost)."
            ),
            "",
            "Formula: $Q^*(U) = \\lceil (\\Delta I + U \\cdot \\max(0, \\Delta M)) / \\Delta q \\rceil$, "
            "where $\\Delta I$ is the init overhead delta, $\\Delta q$ is mean savings per query (query phase), "
            "and $\\Delta M$ is the maintenance delta per repo update $U$ (`T5` maintenance phase).",
            "",
        ]
    )

    if breakeven_results:
        lines.extend(
            [
                "| `K` vs Baseline | $\\Delta I$ (Init Tokens) | $\\Delta q$ (Savings / Query) | $\\Delta M$ (Maint / Update) | $Q^*(U=0)$ | $Q^*(U=5)$ | $Q^*(U=20)$ |",
                "|:---|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for baseline, be in breakeven_results.items():
            q_map = be["breakeven_queries"]

            def _fmt_q(val: int | None) -> str:
                return f"{val:,} queries" if val is not None else "∞ (no break-even)"

            lines.append(
                f"| `K` vs `{ARM_LABELS.get(baseline, baseline)}` | "
                f"{_fmt_int(be['delta_init_tokens'])} | "
                f"{_fmt_int(be['saving_per_query_tokens'])} | "
                f"{_fmt_int(be['delta_maint_per_update_tokens'])} | "
                f"{_fmt_q(q_map.get('U=0'))} | "
                f"{_fmt_q(q_map.get('U=5'))} | "
                f"{_fmt_q(q_map.get('U=20'))} |"
            )
        if breakeven_usd_results:
            lines.extend(
                [
                    "",
                    "#### Break-Even by Effective USD (Phase B Measured)",
                    "",
                    "| `K` vs Baseline | $\\Delta I$ (USD) | $\\Delta q$ (USD / Query) | $\\Delta M$ (USD / Update) | $Q^*_{USD}(U=0)$ | $Q^*_{USD}(U=5)$ | $Q^*_{USD}(U=20)$ |",
                    "|:---|---:|---:|---:|---:|---:|---:|",
                ]
            )
            for baseline, be_u in breakeven_usd_results.items():
                q_map = be_u["breakeven_queries"]
                lines.append(
                    f"| `K` vs `{ARM_LABELS.get(baseline, baseline)}` | "
                    f"{_fmt_usd(be_u['delta_init_tokens'])} | "
                    f"{_fmt_usd(be_u['saving_per_query_tokens'])} | "
                    f"{_fmt_usd(be_u['delta_maint_per_update_tokens'])} | "
                    f"{_fmt_q(q_map.get('U=0'))} | "
                    f"{_fmt_q(q_map.get('U=5'))} | "
                    f"{_fmt_q(q_map.get('U=20'))} |"
                )
    else:
        lines.append("*No arm `K` data available to compute break-even.*")

    lines.extend(
        [
            "",
            "---",
            "",
            "## 4. Per-Category & Per-Task Breakdown (`T1`–`T6`)",
            "",
        ]
    )

    if category_breakdown:
        lines.extend(
            [
                "### 4.0. Per-Category Summary",
                "",
            ]
        )
        cat_cols = (
            ["Category", "Tasks"]
            + [f"`{a}` (Pass / Avg Tok / Avg USD)" for a in arms_present]
            + ["K vs R (USD)", "K vs M (USD)"]
        )
        lines.append("| " + " | ".join(cat_cols) + " |")
        lines.append("|:---|---:|" + "---:|" * len(arms_present) + "---:|---:|")
        ordered_cats = [c for c in CATEGORY_ORDER if c in category_breakdown] + [
            c for c in category_breakdown if c not in CATEGORY_ORDER
        ]
        for cat in ordered_cats:
            c_info = category_breakdown[cat]
            per_arm = c_info.get("arms") or {}
            row = [f"**{CATEGORY_LABELS.get(cat, cat)}**", str(c_info.get("task_count", 0))]
            for arm in arms_present:
                am = per_arm.get(arm)
                if not am:
                    row.append("—")
                else:
                    row.append(
                        f"{am['pass_rate']*100:.0f}% · {_fmt_int(am['avg_total_tokens'])} · {_fmt_usd(am['avg_cost_usd'])}"
                    )
            sav = c_info.get("k_usd_savings_vs") or {}
            row.append(_fmt_pct(sav.get("R"), True) if sav.get("R") is not None else "—")
            row.append(_fmt_pct(sav.get("M"), True) if sav.get("M") is not None else "—")
            lines.append("| " + " | ".join(row) + " |")
        lines.append("")

    lines.extend(
        [
            "### 4.1. Per-Task Results & Winning Arm",
            "",
        ]
    )

    header_cols = ["Task", "Type"] + [f"`{a}` (Score / Tokens / USD / Turns)" for a in arms_present] + ["Winning Arm"]
    lines.append("| " + " | ".join(header_cols) + " |")
    lines.append("|:---|:---|" + "---:|" * len(arms_present) + ":---|")

    for task_id, t_info in task_breakdown.items():
        row = [f"**{task_id}**", str(t_info.get("task_type") or "")]
        per_arm = t_info.get("arms") or {}
        for arm in arms_present:
            am = per_arm.get(arm)
            if not am:
                row.append("—")
            else:
                icon = "✅" if am["pass_rate"] >= 1.0 else ("⚠️" if am["pass_rate"] > 0 else "❌")
                row.append(
                    f"{icon} {am['avg_score']:.1f}/10 · {_fmt_int(am['avg_total_tokens'])} tok · "
                    f"{_fmt_usd(am['avg_cost_usd'])} · {am['avg_turns']:.1f}t"
                )
        winner = t_info.get("winning_arm")
        row.append(f"**{ARM_LABELS.get(winner, winner)}**" if winner else "—")
        lines.append("| " + " | ".join(row) + " |")

    # Diagnostics summary for T3, T5, T6
    lines.extend(["", "### 4.2. Specialized Diagnostics (`T3`, `T5`, `T6`)", ""])
    diag_rows: list[str] = []
    for arm in arms_present:
        m = arm_metrics[arm]
        d = m.get("diagnostics") or {}
        t3_p = _fmt_float(d.get("t3_avg_precision"), 2) if d.get("t3_avg_precision") is not None else "—"
        t3_r = _fmt_float(d.get("t3_avg_recall"), 2) if d.get("t3_avg_recall") is not None else "—"
        t3_f1 = _fmt_float(d.get("t3_avg_f1"), 2) if d.get("t3_avg_f1") is not None else "—"
        t5_stale = d.get("t5_total_stale_citations", 0)
        t5_maint = _fmt_int(d.get("t5_avg_maintenance_tokens"))
        t5_query = _fmt_int(d.get("t5_avg_query_tokens"))
        t6_hall = d.get("t6_hallucination_count", 0)
        diag_rows.append(
            f"| **{ARM_LABELS.get(arm, arm)}** | {t3_p} / {t3_r} / {t3_f1} | {t5_stale} | {t5_maint} / {t5_query} | {t6_hall} |"
        )
    lines.extend(
        [
            "| Arm | T3 Precision / Recall / F1 | T5 Stale Citations | T5 Maint / Query Tokens | T6 Hallucination Count |",
            "|:---|---:|---:|---:|---:|",
            *diag_rows,
            "",
            "### 4.3. Turn-by-Turn Token Breakdown",
            "",
        ]
    )

    if representative_traces:
        for trace in representative_traces:
            lines.extend(_build_turn_breakdown_md(trace))
    else:
        lines.append("*No traces found to display turn-by-turn breakdown.*")

    # Section 5: Anti-Bias & Grader Audit (3-Judge Deterministic Committee)
    audit = summary.get("anti_bias_audit") or {}
    if audit:
        arm_order_mode = audit.get("arm_order") or "fixed (legacy)"
        prompt_sym = audit.get("prompt_symmetry") or "neutral_shared_rule5"
        total_tr = int(audit.get("total_traces") or 0)
        u_pass = int(audit.get("unanimous_pass_count") or 0)
        u_fail = int(audit.get("unanimous_fail_count") or 0)
        s_cnt = int(audit.get("split_vote_count") or 0)
        agree_rate = float(audit.get("unanimous_agreement_rate") or 0.0) * 100.0
        ground_rate = float(audit.get("avg_grounding_rate") or 0.0) * 100.0
        split_list = audit.get("split_vote_traces") or []

        lines.extend(
            [
                "---",
                "",
                "## 5. Anti-Bias & Grader Audit (3-Judge Deterministic Committee)",
                "",
                f"- **Arm Rotation Mode:** `{arm_order_mode}` | **Prompt Symmetry:** `{prompt_sym}` | **Grader:** `100% deterministic absolute 10-pt rubric ($0)`",
                f"- **Evidence Grounding Rate (Avg):** `{ground_rate:.1f}%` | **Unanimous Agreement Rate:** `{agree_rate:.1f}%` "
                f"(`unanimous_pass={u_pass}`, `unanimous_fail={u_fail}`, `split_vote={s_cnt}` / `{total_tr}` traces)",
                "",
            ]
        )
        if split_list:
            lines.extend(
                [
                    "#### Traces Flagged `split_vote` (`needs_audit=true`)",
                    "",
                    "| Trace | Score | Passed | Grounding | Evidence Judge | Claim/Negation Judge | Contract/Calib Judge |",
                    "|:---|---:|:---:|---:|:---|:---|:---|",
                ]
            )
            for sv in split_list:
                v = sv.get("votes") or {}
                r = sv.get("reasons") or {}
                j1 = f"{'✅' if v.get('evidence_grounding_judge') else '❌'} {_escape_md_cell(r.get('evidence_grounding_judge', ''), 32)}"
                j2 = f"{'✅' if v.get('claim_negation_judge') else '❌'} {_escape_md_cell(r.get('claim_negation_judge', ''), 32)}"
                j3 = f"{'✅' if v.get('contract_calibration_judge') else '❌'} {_escape_md_cell(r.get('contract_calibration_judge', ''), 32)}"
                gr_pct = f"{float(sv.get('grounding_rate') or 0.0) * 100.0:.0f}%"
                lines.append(
                    f"| `{sv.get('arm')}_{sv.get('task_id')}_r{sv.get('repeat')}` | "
                    f"{_fmt_float(sv.get('total_score'), 2)} | "
                    f"{'✅' if sv.get('passed') else '❌'} | {gr_pct} | {j1} | {j2} | {j3} |"
                )
            lines.append("")
        else:
            lines.append("*No `split_vote` traces — 100% unanimous agreement across all 3 independent sub-judges.*")
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def generate_report(
    run_dir: Path | str,
    tasks_path: Path | str | None = None,
    bootstrap_samples: int = 10000,
    seed: int = 42,
) -> dict[str, Any]:
    """Aggregate run outputs, grade all traces, and write grades.json, summary.json, SUMMARY.md."""
    run_path = Path(run_dir)
    meta_path = run_path / "run_meta.json"
    run_meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    run_id = str(run_meta.get("run_id") or run_path.name)

    # 1. Grade all traces and save grades.json
    grades_payload = grade_run(run_path, tasks_path=tasks_path)
    grades_list = grades_payload.get("grades", [])
    grades_by_key: dict[tuple[str, str, int], dict[str, Any]] = {
        (str(g["arm"]), str(g["task_id"]), int(g["repeat"])): g for g in grades_list
    }

    # 2. Load traces, model_calls.jsonl, tool_calls.jsonl
    traces_dir = run_path / "traces"
    traces_by_key: dict[tuple[str, str, int], dict[str, Any]] = {}
    if traces_dir.exists():
        for trace_file in sorted(traces_dir.glob("*.json")):
            tr = json.loads(trace_file.read_text(encoding="utf-8"))
            key = (str(tr.get("arm") or ""), str(tr.get("task_id") or ""), int(tr.get("repeat") or 1))
            traces_by_key[key] = tr

    model_calls = _read_jsonl(run_path / "model_calls.jsonl")
    tool_calls = _read_jsonl(run_path / "tool_calls.jsonl")

    # Collect ordered arms and tasks
    arms_found = {k[0] for k in traces_by_key} | {str(mc.get("arm")) for mc in model_calls if mc.get("arm")}
    arms_present = [a for a in ARM_ORDER if a in arms_found] + sorted(a for a in arms_found if a not in ARM_ORDER)
    task_ids = sorted({k[1] for k in traces_by_key} | {str(mc.get("task_id")) for mc in model_calls if mc.get("task_id")})

    # Per-arm tool usage counts
    tool_usage_by_arm: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    tool_errors_by_arm: dict[str, int] = defaultdict(int)
    for tc in tool_calls:
        arm = str(tc.get("arm") or "")
        tname = str(tc.get("tool_name") or "unknown")
        if arm:
            tool_usage_by_arm[arm][tname] += 1
            if tc.get("error"):
                tool_errors_by_arm[arm] += 1

    # 3. Aggregate metrics per arm
    pricing = _resolve_pricing(run_meta)
    arm_metrics: dict[str, dict[str, Any]] = {}
    # Keep per-arm maps of (task_id, repeat) -> metrics for task-clustered paired bootstrap
    paired_total_tokens: dict[str, dict[tuple[str, int], float]] = defaultdict(dict)
    paired_logic_tokens: dict[str, dict[tuple[str, int], float]] = defaultdict(dict)
    paired_billable_equiv: dict[str, dict[tuple[str, int], float]] = defaultdict(dict)
    paired_cost_usd: dict[str, dict[tuple[str, int], float]] = defaultdict(dict)

    for arm in arms_present:
        arm_trace_keys = sorted(k for k in traces_by_key if k[0] == arm)
        total_runs = len(arm_trace_keys)

        sum_total_tokens = 0.0
        sum_logic_tokens = 0.0
        sum_schema_tokens = 0.0
        sum_prompt_tokens = 0.0
        sum_cached_tokens = 0.0
        sum_reasoning_tokens = 0.0
        sum_completion_tokens = 0.0
        sum_billable_equiv = 0.0
        sum_cost_usd = 0.0
        sum_cold_cost_usd = 0.0
        sum_turns = 0.0
        sum_tool_calls = 0.0
        sum_truncated_length = 0
        sum_hit_max_turns = 0
        sum_wire_bytes = 0
        sum_text_bytes = 0
        sum_structured_calls = 0
        latencies: list[float] = []
        query_tokens_list: list[float] = []
        query_cost_list: list[float] = []
        t5_maint_tokens_list: list[float] = []
        t5_maint_cost_list: list[float] = []
        t5_query_tokens_list: list[float] = []

        passed_count = 0
        scores: list[float] = []
        t3_precisions: list[float] = []
        t3_recalls: list[float] = []
        t3_f1s: list[float] = []
        t5_stale_total = 0
        t6_hallucinations = 0

        for key in arm_trace_keys:
            _, task_id, rep = key
            tr = traces_by_key[key]
            tot = _extract_trace_totals(tr, pricing=pricing)
            g = grades_by_key.get(key)

            sum_total_tokens += tot["total_tokens"]
            sum_logic_tokens += tot["logic_tokens"]
            sum_schema_tokens += tot["tool_schema_tokens"]
            sum_prompt_tokens += tot["prompt_tokens"]
            sum_cached_tokens += tot["cached_tokens"]
            sum_reasoning_tokens += tot["reasoning_tokens"]
            sum_completion_tokens += tot["completion_tokens"]
            sum_billable_equiv += tot["billable_token_equiv"]
            sum_cost_usd += tot["cost_usd"]
            sum_cold_cost_usd += tot["cold_cost_usd"]
            sum_turns += tot["turns"]
            sum_tool_calls += tot["tool_calls_count"]
            sum_truncated_length += int(tot["truncated_length_turns"])
            sum_hit_max_turns += int(tot["hit_max_turns"])
            sum_wire_bytes += int(tot["wire_bytes_total"])
            sum_text_bytes += int(tot["text_bytes_total"])
            sum_structured_calls += int(tot["structured_content_calls"])
            latencies.append(tot["latency_ms"])

            paired_total_tokens[arm][(task_id, rep)] = tot["total_tokens"]
            paired_logic_tokens[arm][(task_id, rep)] = tot["logic_tokens"]
            paired_billable_equiv[arm][(task_id, rep)] = tot["billable_token_equiv"]
            paired_cost_usd[arm][(task_id, rep)] = tot["cost_usd"]

            if tot["query_total_tokens"] > 0:
                query_tokens_list.append(tot["query_total_tokens"])
            else:
                query_tokens_list.append(tot["total_tokens"])

            if tot["query_cost_usd"] > 0:
                query_cost_list.append(tot["query_cost_usd"])
            else:
                query_cost_list.append(tot["cost_usd"])

            if task_id.upper().startswith("T5"):
                t5_maint_tokens_list.append(tot["maintenance_total_tokens"])
                t5_maint_cost_list.append(tot["maintenance_cost_usd"])
                t5_query_tokens_list.append(tot["query_total_tokens"])

            if g:
                scores.append(float(g["total_score"]))
                if g["passed"]:
                    passed_count += 1
                if g.get("t3_precision") is not None:
                    t3_precisions.append(float(g["t3_precision"]))
                if g.get("t3_recall") is not None:
                    t3_recalls.append(float(g["t3_recall"]))
                if g.get("t3_f1") is not None:
                    t3_f1s.append(float(g["t3_f1"]))
                if task_id.upper().startswith("T5"):
                    t5_stale_total += len(g.get("t5_stale_citations") or [])
                if task_id.upper().startswith("T6") and g.get("hallucination_flag"):
                    t6_hallucinations += 1

        pass_rate = (passed_count / total_runs) if total_runs else 0.0
        tokens_per_passed = (sum_total_tokens / passed_count) if passed_count > 0 else None
        cost_per_passed = (sum_cost_usd / passed_count) if passed_count > 0 else None
        median_latency = statistics.median(latencies) if latencies else 0.0
        avg_turns = (sum_turns / total_runs) if total_runs else 0.0
        avg_score = statistics.mean(scores) if scores else 0.0
        avg_query_tokens = statistics.mean(query_tokens_list) if query_tokens_list else 0.0
        avg_query_cost = statistics.mean(query_cost_list) if query_cost_list else 0.0
        avg_maint_tokens = statistics.mean(t5_maint_tokens_list) if t5_maint_tokens_list else 0.0
        avg_maint_cost = statistics.mean(t5_maint_cost_list) if t5_maint_cost_list else 0.0

        arm_metrics[arm] = {
            "label": ARM_LABELS.get(arm, arm),
            "total_runs": total_runs,
            "passed_count": passed_count,
            "pass_rate": round(pass_rate, 4),
            "avg_score": round(avg_score, 2),
            "total_tokens": round(sum_total_tokens, 2),
            "total_logic_tokens": round(sum_logic_tokens, 2),
            "total_tool_schema_tokens": round(sum_schema_tokens, 2),
            "total_prompt_tokens": round(sum_prompt_tokens, 2),
            "total_cached_tokens": round(sum_cached_tokens, 2),
            "total_reasoning_tokens": round(sum_reasoning_tokens, 2),
            "total_completion_tokens": round(sum_completion_tokens, 2),
            "total_billable_token_equiv": round(sum_billable_equiv, 2),
            "total_cost_usd": round(sum_cost_usd, 6),
            "total_cold_cost_usd": round(sum_cold_cost_usd, 6),
            "tokens_per_passed_task": round(tokens_per_passed, 2) if tokens_per_passed is not None else None,
            "cost_per_passed_task_usd": round(cost_per_passed, 6) if cost_per_passed is not None else None,
            "avg_turns": round(avg_turns, 2),
            "avg_tool_calls": round(sum_tool_calls / total_runs, 2) if total_runs else 0.0,
            "median_latency_ms": round(median_latency, 1),
            "avg_query_tokens": round(avg_query_tokens, 1),
            "avg_query_cost_usd": round(avg_query_cost, 6),
            "avg_maintenance_tokens": round(avg_maint_tokens, 1),
            "avg_maintenance_cost_usd": round(avg_maint_cost, 6),
            "truncated_length_turns": sum_truncated_length,
            "hit_max_turns_runs": sum_hit_max_turns,
            "wire_bytes_total": sum_wire_bytes,
            "text_bytes_total": sum_text_bytes,
            "structured_content_calls": sum_structured_calls,
            "tool_usage": dict(tool_usage_by_arm.get(arm, {})),
            "tool_errors": int(tool_errors_by_arm.get(arm, 0)),
            "diagnostics": {
                "t3_avg_precision": round(statistics.mean(t3_precisions), 4) if t3_precisions else None,
                "t3_avg_recall": round(statistics.mean(t3_recalls), 4) if t3_recalls else None,
                "t3_avg_f1": round(statistics.mean(t3_f1s), 4) if t3_f1s else None,
                "t5_total_stale_citations": t5_stale_total,
                "t5_avg_maintenance_tokens": round(avg_maint_tokens, 1) if t5_maint_tokens_list else None,
                "t5_avg_query_tokens": round(statistics.mean(t5_query_tokens_list), 1) if t5_query_tokens_list else None,
                "t6_hallucination_count": t6_hallucinations,
            },
        }

    # 4. Cluster Paired Bootstrap by Task (10,000x, 95% CI): K vs each baseline (R, M, S, O)
    paired_bootstrap: dict[str, dict[str, Any]] = {}
    if "K" in arm_metrics:
        k_pass_rate = arm_metrics["K"]["pass_rate"]
        for baseline in arms_present:
            if baseline == "K":
                continue
            shared_keys = sorted(set(paired_total_tokens["K"]) & set(paired_total_tokens[baseline]))
            tot_by_task: dict[str, list[tuple[float, float]]] = defaultdict(list)
            log_by_task: dict[str, list[tuple[float, float]]] = defaultdict(list)
            eq_by_task: dict[str, list[tuple[float, float]]] = defaultdict(list)
            usd_by_task: dict[str, list[tuple[float, float]]] = defaultdict(list)
            for k in shared_keys:
                tid = k[0]
                tot_by_task[tid].append((paired_total_tokens[baseline][k], paired_total_tokens["K"][k]))
                log_by_task[tid].append((paired_logic_tokens[baseline][k], paired_logic_tokens["K"][k]))
                eq_by_task[tid].append((paired_billable_equiv[baseline][k], paired_billable_equiv["K"][k]))
                usd_by_task[tid].append((paired_cost_usd[baseline][k], paired_cost_usd["K"][k]))

            tot_bs = cluster_paired_bootstrap_savings(tot_by_task, n_bootstrap=bootstrap_samples, seed=seed)
            log_bs = cluster_paired_bootstrap_savings(log_by_task, n_bootstrap=bootstrap_samples, seed=seed)
            eq_bs = cluster_paired_bootstrap_savings(eq_by_task, n_bootstrap=bootstrap_samples, seed=seed)
            usd_bs = cluster_paired_bootstrap_savings(usd_by_task, n_bootstrap=bootstrap_samples, seed=seed)
            pass_delta = k_pass_rate - arm_metrics[baseline]["pass_rate"]

            def _judge(bs: dict[str, Any]) -> tuple[str, str]:
                reasons: list[str] = []
                if bs["savings_pct"] is None or bs["savings_pct"] < 15.0:
                    reasons.append("savings <15%")
                if bs["ci_95_low"] is None or bs["ci_95_low"] <= 0.0:
                    reasons.append("95% CI includes 0")
                if pass_delta < -0.05:
                    reasons.append("pass rate dropped >5%")
                return ("KNN wins" if not reasons else "Inconclusive"), (
                    ", ".join(reasons) if reasons else "all 3 criteria met"
                )

            verdict_tot, reason_tot = _judge(tot_bs)
            verdict_usd, reason_usd = _judge(usd_bs)
            paired_bootstrap[baseline] = {
                "bootstrap_method": "cluster_by_task",
                "effective_cost_usd": usd_bs,
                "billable_token_equiv": eq_bs,
                "total_tokens": tot_bs,
                "logic_tokens": log_bs,
                "pass_rate_k": k_pass_rate,
                "pass_rate_baseline": arm_metrics[baseline]["pass_rate"],
                "pass_rate_delta_pct": round(pass_delta * 100.0, 2),
                "verdict": verdict_tot,
                "verdict_reason": reason_tot,
                "verdict_usd": verdict_usd,
                "verdict_usd_reason": reason_usd,
            }

    # 5. Break-even analysis (Q, U) — Tokens & Optional Measured USD (Phase B)
    init_overheads = run_meta.get("init_overhead_tokens_est") or run_meta.get("arm_artifact_tokens") or {}
    init_costs_usd = run_meta.get("init_overhead_cost_usd_measured") or {}
    breakeven: dict[str, dict[str, Any]] = {}
    breakeven_usd: dict[str, dict[str, Any]] = {}
    if "K" in arm_metrics:
        init_k = float(init_overheads.get("K", DEFAULT_INIT_OVERHEAD["K"]))
        for baseline in arms_present:
            if baseline == "K":
                continue
            init_b = float(init_overheads.get(baseline, DEFAULT_INIT_OVERHEAD.get(baseline, 0)))
            breakeven[baseline] = compute_breakeven(
                init_k=init_k,
                init_b=init_b,
                avg_query_k=arm_metrics["K"]["avg_query_tokens"],
                avg_query_b=arm_metrics[baseline]["avg_query_tokens"],
                maint_k=arm_metrics["K"]["avg_maintenance_tokens"],
                maint_b=arm_metrics[baseline]["avg_maintenance_tokens"],
                decimals=1,
            )
            if "K" in init_costs_usd and baseline in init_costs_usd:
                breakeven_usd[baseline] = compute_breakeven(
                    init_k=float(init_costs_usd["K"]),
                    init_b=float(init_costs_usd[baseline]),
                    avg_query_k=arm_metrics["K"]["avg_query_cost_usd"],
                    avg_query_b=arm_metrics[baseline]["avg_query_cost_usd"],
                    maint_k=arm_metrics["K"]["avg_maintenance_cost_usd"],
                    maint_b=arm_metrics[baseline]["avg_maintenance_cost_usd"],
                    decimals=6,
                )

    # 6. Per-task & Per-category breakdown (T1-T6)
    task_breakdown: dict[str, dict[str, Any]] = {}
    cat_task_ids: dict[str, set[str]] = defaultdict(set)
    cat_arm_totals: dict[str, dict[str, list[dict[str, float]]]] = defaultdict(lambda: defaultdict(list))
    cat_arm_grades: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))

    for task_id in task_ids:
        task_type = ""
        task_title = ""
        per_arm: dict[str, dict[str, Any]] = {}
        for arm in arms_present:
            keys = sorted(k for k in traces_by_key if k[0] == arm and k[1] == task_id)
            if not keys:
                continue
            t_totals = [_extract_trace_totals(traces_by_key[k], pricing=pricing) for k in keys]
            t_grades = [grades_by_key[k] for k in keys if k in grades_by_key]
            if not task_type:
                task_type = str(traces_by_key[keys[0]].get("task_type") or "")
            if not task_title:
                task_title = str(traces_by_key[keys[0]].get("title") or "")

            cat_key = task_type or "other"
            cat_task_ids[cat_key].add(task_id)
            cat_arm_totals[cat_key][arm].extend(t_totals)
            cat_arm_grades[cat_key][arm].extend(t_grades)

            p_count = sum(1 for g in t_grades if g["passed"])
            per_arm[arm] = {
                "runs": len(keys),
                "passed_count": p_count,
                "pass_rate": round(p_count / len(keys), 4) if keys else 0.0,
                "avg_score": round(statistics.mean(g["total_score"] for g in t_grades), 2) if t_grades else 0.0,
                "avg_total_tokens": round(statistics.mean(t["total_tokens"] for t in t_totals), 1),
                "avg_logic_tokens": round(statistics.mean(t["logic_tokens"] for t in t_totals), 1),
                "avg_cost_usd": round(statistics.mean(t["cost_usd"] for t in t_totals), 6),
                "avg_turns": round(statistics.mean(t["turns"] for t in t_totals), 2),
                "avg_latency_ms": round(statistics.mean(t["latency_ms"] for t in t_totals), 1),
            }

        # Winning arm: among arms with pass_rate > 0, highest pass_rate then lowest avg_cost_usd (tie-break avg_total_tokens)
        passing_arms = [a for a, m in per_arm.items() if m["pass_rate"] > 0]
        if passing_arms:
            winning_arm = min(
                passing_arms,
                key=lambda a: (-per_arm[a]["pass_rate"], per_arm[a]["avg_cost_usd"], per_arm[a]["avg_total_tokens"]),
            )
        elif per_arm:
            winning_arm = min(
                per_arm,
                key=lambda a: (-per_arm[a]["avg_score"], per_arm[a]["avg_cost_usd"], per_arm[a]["avg_total_tokens"]),
            )
        else:
            winning_arm = None

        task_breakdown[task_id] = {
            "task_type": task_type,
            "title": task_title,
            "winning_arm": winning_arm,
            "arms": per_arm,
        }

    by_category: dict[str, dict[str, Any]] = {}
    ordered_cats = [c for c in CATEGORY_ORDER if c in cat_task_ids] + sorted(
        c for c in cat_task_ids if c not in CATEGORY_ORDER
    )
    for cat in ordered_cats:
        cat_arms: dict[str, dict[str, Any]] = {}
        for arm in arms_present:
            t_list = cat_arm_totals[cat].get(arm) or []
            g_list = cat_arm_grades[cat].get(arm) or []
            if not t_list:
                continue
            p_count = sum(1 for g in g_list if g["passed"])
            cat_arms[arm] = {
                "runs": len(t_list),
                "passed_count": p_count,
                "pass_rate": round(p_count / len(t_list), 4),
                "avg_score": round(statistics.mean(g["total_score"] for g in g_list), 2) if g_list else 0.0,
                "avg_total_tokens": round(statistics.mean(t["total_tokens"] for t in t_list), 1),
                "avg_billable_token_equiv": round(statistics.mean(t["billable_token_equiv"] for t in t_list), 1),
                "avg_cost_usd": round(statistics.mean(t["cost_usd"] for t in t_list), 6),
                "avg_turns": round(statistics.mean(t["turns"] for t in t_list), 2),
            }
        k_usd_savings_vs: dict[str, float | None] = {}
        if "K" in cat_arms:
            k_usd = cat_arms["K"]["avg_cost_usd"]
            for base_arm in arms_present:
                if base_arm == "K" or base_arm not in cat_arms:
                    continue
                b_usd = cat_arms[base_arm]["avg_cost_usd"]
                k_usd_savings_vs[base_arm] = round((b_usd - k_usd) / b_usd * 100.0, 2) if b_usd > 0 else None
        by_category[cat] = {
            "label": CATEGORY_LABELS.get(cat, cat),
            "task_count": len(cat_task_ids[cat]),
            "task_ids": sorted(cat_task_ids[cat]),
            "arms": cat_arms,
            "k_usd_savings_vs": k_usd_savings_vs,
        }

    # 7. Assemble summary.json and SUMMARY.md
    committee_summary = grades_payload.get("committee_summary") or {}
    anti_bias_audit = {
        "arm_order": run_meta.get("arm_order") or "fixed (legacy)",
        "schedule_seed": run_meta.get("schedule_seed"),
        "prompt_symmetry": run_meta.get("prompt_symmetry") or "neutral_shared_rule5",
        "grader_mode": "deterministic_absolute_rubric_3judge_committee",
        "total_traces": len(grades_list),
        "avg_grounding_rate": committee_summary.get("avg_grounding_rate", 0.0),
        "unanimous_pass_count": committee_summary.get("unanimous_pass_count", 0),
        "unanimous_fail_count": committee_summary.get("unanimous_fail_count", 0),
        "split_vote_count": committee_summary.get("split_vote_count", 0),
        "unanimous_agreement_rate": committee_summary.get("unanimous_agreement_rate", 0.0),
        "split_vote_traces": committee_summary.get("split_vote_traces", []),
    }

    summary: dict[str, Any] = {
        "run_id": run_id,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "run_meta": run_meta,
        "model_calls_count": len(model_calls),
        "tool_calls_count": len(tool_calls),
        "traces_count": len(traces_by_key),
        "overall_pass_rate": grades_payload.get("pass_rate", 0.0),
        "anti_bias_audit": anti_bias_audit,
        "arms": arm_metrics,
        "paired_bootstrap": paired_bootstrap,
        "breakeven": breakeven,
        "breakeven_usd": breakeven_usd,
        "by_category": by_category,
        "tasks": task_breakdown,
    }

    summary_json_path = run_path / "summary.json"
    summary_json_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    rep_traces = _select_representative_traces(traces_by_key, arms_present, task_ids)
    summary_md = _render_summary_markdown(summary, rep_traces)
    summary_md_path = run_path / "SUMMARY.md"
    summary_md_path.write_text(summary_md, encoding="utf-8")

    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate token_eval grades, summary.json, and SUMMARY.md")
    parser.add_argument("run_dir", type=Path, help="Path to a benchmark run directory (results/<run_id>)")
    parser.add_argument("--tasks", type=Path, default=None, help="Optional explicit path to tasks.json")
    parser.add_argument("--bootstrap-samples", type=int, default=10000, help="Number of paired bootstrap resamples")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for paired bootstrap")
    args = parser.parse_args()

    summary = generate_report(
        run_dir=args.run_dir,
        tasks_path=args.tasks,
        bootstrap_samples=args.bootstrap_samples,
        seed=args.seed,
    )
    print(
        f"[token_eval.grader] Graded {summary['traces_count']} traces "
        f"(pass_rate={summary['overall_pass_rate']*100:.1f}%) -> "
        f"{args.run_dir / 'SUMMARY.md'}"
    )


if __name__ == "__main__":
    main()
