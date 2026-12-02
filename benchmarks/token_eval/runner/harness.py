"""Multi-turn benchmark execution harness for 5-arm Token Efficiency Evaluation."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import random
import sys
import time
from typing import Any

_REPO_ROOT = str(Path(__file__).resolve().parents[3])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from benchmarks.token_eval.runner.arm_adapters import (
    DEFAULT_T5_C1_OVERLAY,
    ArmKAdapter,
    BaseArmAdapter,
    build_arm_adapter,
)
from benchmarks.token_eval.runner.openrouter_client import (
    DEFAULT_MODEL,
    DEFAULT_PRICING,
    DryRunClient,
    LLMResponse,
    OpenRouterClient,
    PricingConfig,
    estimate_tokens,
    estimate_tool_schema_tokens,
    redact_secrets,
    resolve_default_model,
)

BENCHMARK_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_FIXTURES_DIR = BENCHMARK_ROOT / "fixtures"
DEFAULT_RESULTS_DIR = BENCHMARK_ROOT / "results"
LONG_TASK_TYPES = frozenset({"impact_analysis", "scoped_edit_plan"})
RECOVERY_SYNTHESIS_PROMPT = "Synthesize your final grounded answer directly from the evidence already gathered above."


def resolve_task_max_tokens(
    task: dict[str, Any],
    *,
    max_tokens: int = 8192,
    long_task_max_tokens: int = 16384,
) -> int:
    """Select per-turn max_tokens budget, upgrading complex T3/T4 tasks to long_task_max_tokens."""
    task_type = str(task.get("type") or "").strip().lower()
    task_id = str(task.get("id") or "").strip().upper()
    if task_type in LONG_TASK_TYPES or task_id.startswith("T3") or task_id.startswith("T4"):
        return max(512, int(long_task_max_tokens))
    return max(512, int(max_tokens))


def _load_tasks(tasks_path: Path) -> list[dict[str, Any]]:
    raw = json.loads(tasks_path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return [t for t in raw if isinstance(t, dict)]
    if isinstance(raw, dict) and isinstance(raw.get("tasks"), list):
        return [t for t in raw["tasks"] if isinstance(t, dict)]
    raise ValueError(f"Invalid tasks.json format in {tasks_path}: expected list or {{'tasks': [...]}}.")


def _extract_t5_prompts(task: dict[str, Any]) -> tuple[str | None, str]:
    """Return (maintenance_prompt_or_none, query_prompt).

    Supports flexible field names from tasks.json:
    - `update_prompt` + `handoff_followup` / `handoff_query`
    - OR `prompt` (as maintenance) + `handoff_followup` / `handoff_query` (as query)
    """
    handoff = task.get("handoff_followup") or task.get("handoff_query")
    if isinstance(handoff, dict):
        handoff_text = str(handoff.get("prompt") or handoff.get("query") or "").strip()
    else:
        handoff_text = str(handoff or "").strip()

    update_prompt = str(task.get("update_prompt") or "").strip()
    base_prompt = str(task.get("prompt") or "").strip()

    if update_prompt and handoff_text:
        return update_prompt, handoff_text
    if handoff_text and base_prompt:
        return base_prompt, handoff_text
    if update_prompt and base_prompt:
        return update_prompt, base_prompt
    return None, base_prompt


def _resolve_c1_overlay(task: dict[str, Any]) -> list[tuple[str, str]]:
    """Return in-memory repo text replacements for C1 tasks (applied in BOTH maintenance and query phases, never touching disk)."""
    raw = task.get("c1_file_replacements") or task.get("file_replacements")
    if isinstance(raw, list) and raw:
        parsed: list[tuple[str, str]] = []
        for item in raw:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                parsed.append((str(item[0]), str(item[1])))
            elif isinstance(item, dict) and item.get("old") is not None and item.get("new") is not None:
                parsed.append((str(item["old"]), str(item["new"])))
        if parsed:
            return parsed

    task_id = str(task.get("id") or "").strip().upper()
    task_type = str(task.get("type") or "").strip().lower()
    if task_id == "T5" or (task_type == "sync_handoff" and not task_id.startswith("T5")):
        return list(DEFAULT_T5_C1_OVERLAY)
    return []


def _run_phase(
    *,
    run_id: str,
    client: OpenRouterClient | DryRunClient,
    adapter: BaseArmAdapter,
    task: dict[str, Any],
    repeat: int,
    phase: str,
    user_prompt: str,
    max_turns: int,
    model_call_rows: list[dict[str, Any]],
    tool_call_rows: list[dict[str, Any]],
    max_tokens: int | None = None,
) -> dict[str, Any]:
    """Execute one fresh conversation phase (query or maintenance) until final answer or max_turns."""
    secrets = client.secrets_to_redact
    tools = adapter.tools
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": adapter.system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    turns_log: list[dict[str, Any]] = []
    final_answer = ""
    recovery_used = False

    for turn in range(1, max_turns + 1):
        is_last_turn = turn == max_turns
        active_tools = None if is_last_turn else tools
        if is_last_turn and turn > 1:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "FINAL TURN — NO TOOLS AVAILABLE. Do NOT say 'let me check' or announce further searches. "
                        "Produce your complete, grounded final answer right now using only the evidence already gathered above."
                    ),
                }
            )

        resp: LLMResponse = client.chat(
            messages=messages,
            tools=active_tools,
            max_tokens=max_tokens,
            context={
                "arm": adapter.arm_id,
                "task": task,
                "phase": phase,
                "turn": turn,
                "repeat": repeat,
            },
        )

        reasoning_clean = redact_secrets(resp.reasoning, secrets)
        content_clean = redact_secrets(resp.content, secrets)

        model_call_rows.append(
            {
                "run_id": run_id,
                "arm": adapter.arm_id,
                "task_id": str(task.get("id") or ""),
                "task_type": str(task.get("type") or ""),
                "repeat": repeat,
                "phase": phase,
                "turn": turn,
                "model": resp.model,
                "prompt_tokens": resp.prompt_tokens,
                "cached_tokens": resp.cached_tokens,
                "tool_schema_tokens": resp.tool_schema_tokens,
                "completion_tokens": resp.completion_tokens,
                "reasoning_tokens": resp.reasoning_tokens,
                "total_tokens": resp.total_tokens,
                "cost_usd": resp.cost_usd,
                "latency_ms": resp.latency_ms,
                "reasoning_text_chars": len(reasoning_clean),
                "tool_calls_count": len(resp.tool_calls),
                "finish_reason": resp.finish_reason,
            }
        )

        turn_tool_records: list[dict[str, Any]] = []
        if resp.tool_calls and not is_last_turn:
            assistant_msg: dict[str, Any] = {
                "role": "assistant",
                "content": content_clean or None,
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": tc.raw_arguments or json.dumps(tc.arguments, ensure_ascii=False),
                        },
                    }
                    for tc in resp.tool_calls
                ],
            }
            messages.append(assistant_msg)

            for call_idx, tc in enumerate(resp.tool_calls):
                t0 = time.perf_counter()
                output_raw, err, call_meta = adapter.call_tool_with_meta(tc.name, tc.arguments)
                tool_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                output_clean = redact_secrets(output_raw, secrets)
                # Cap extremely large single tool outputs to protect context window
                if len(output_clean) > 24000:
                    output_clean = output_clean[:24000] + "\n... [truncated at 24000 chars]"
                payload_bytes = len(output_clean.encode("utf-8"))
                payload_tokens_est = estimate_tokens(output_clean)
                wire_bytes = int(call_meta.get("wire_bytes") or payload_bytes)
                text_bytes = int(call_meta.get("text_bytes") or payload_bytes)
                has_structured_content = bool(call_meta.get("has_structured_content", False))

                tool_call_rows.append(
                    {
                        "run_id": run_id,
                        "arm": adapter.arm_id,
                        "task_id": str(task.get("id") or ""),
                        "repeat": repeat,
                        "phase": phase,
                        "turn": turn,
                        "call_index": call_idx,
                        "tool_name": tc.name,
                        "arguments": tc.arguments,
                        "payload_bytes": payload_bytes,
                        "wire_bytes": wire_bytes,
                        "text_bytes": text_bytes,
                        "has_structured_content": has_structured_content,
                        "payload_tokens_est": payload_tokens_est,
                        "latency_ms": tool_ms,
                        "error": err,
                    }
                )
                turn_tool_records.append(
                    {
                        "id": tc.id,
                        "tool_name": tc.name,
                        "arguments": tc.arguments,
                        "output": output_clean,
                        "payload_bytes": payload_bytes,
                        "wire_bytes": wire_bytes,
                        "text_bytes": text_bytes,
                        "has_structured_content": has_structured_content,
                        "payload_tokens_est": payload_tokens_est,
                        "latency_ms": tool_ms,
                        "error": err,
                    }
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "name": tc.name,
                        "content": output_clean,
                    }
                )
        needs_length_recovery = (
            not recovery_used
            and str(resp.finish_reason or "").strip().lower() == "length"
            and not resp.tool_calls
            and not content_clean.strip()
        )

        if not (resp.tool_calls and not is_last_turn):
            if needs_length_recovery:
                messages.append(
                    {
                        "role": "assistant",
                        "content": "(previous turn hit token limit before producing visible output)",
                    }
                )
            else:
                final_answer = content_clean
                messages.append({"role": "assistant", "content": content_clean})

        turns_log.append(
            {
                "turn": turn,
                "phase": phase,
                "reasoning": reasoning_clean,
                "assistant_content": content_clean,
                "tool_calls": turn_tool_records,
                "prompt_tokens": resp.prompt_tokens,
                "cached_tokens": resp.cached_tokens,
                "tool_schema_tokens": resp.tool_schema_tokens,
                "completion_tokens": resp.completion_tokens,
                "reasoning_tokens": resp.reasoning_tokens,
                "total_tokens": resp.total_tokens,
                "cost_usd": resp.cost_usd,
                "latency_ms": resp.latency_ms,
                "finish_reason": resp.finish_reason,
            }
        )

        if needs_length_recovery:
            recovery_used = True
            recovery_turn = turn + 1
            messages.append({"role": "user", "content": RECOVERY_SYNTHESIS_PROMPT})
            rec_resp: LLMResponse = client.chat(
                messages=messages,
                tools=None,
                max_tokens=max_tokens,
                enable_reasoning=False,
                context={
                    "arm": adapter.arm_id,
                    "task": task,
                    "phase": phase,
                    "turn": recovery_turn,
                    "repeat": repeat,
                    "recovery": True,
                },
            )
            rec_reasoning_clean = redact_secrets(rec_resp.reasoning, secrets)
            rec_content_clean = redact_secrets(rec_resp.content, secrets)
            final_answer = rec_content_clean
            messages.append({"role": "assistant", "content": rec_content_clean})

            model_call_rows.append(
                {
                    "run_id": run_id,
                    "arm": adapter.arm_id,
                    "task_id": str(task.get("id") or ""),
                    "task_type": str(task.get("type") or ""),
                    "repeat": repeat,
                    "phase": phase,
                    "turn": recovery_turn,
                    "model": rec_resp.model,
                    "prompt_tokens": rec_resp.prompt_tokens,
                    "cached_tokens": rec_resp.cached_tokens,
                    "tool_schema_tokens": rec_resp.tool_schema_tokens,
                    "completion_tokens": rec_resp.completion_tokens,
                    "reasoning_tokens": rec_resp.reasoning_tokens,
                    "total_tokens": rec_resp.total_tokens,
                    "cost_usd": rec_resp.cost_usd,
                    "latency_ms": rec_resp.latency_ms,
                    "reasoning_text_chars": len(rec_reasoning_clean),
                    "tool_calls_count": 0,
                    "finish_reason": rec_resp.finish_reason,
                    "recovery": True,
                }
            )
            turns_log.append(
                {
                    "turn": recovery_turn,
                    "phase": phase,
                    "reasoning": rec_reasoning_clean,
                    "assistant_content": rec_content_clean,
                    "tool_calls": [],
                    "prompt_tokens": rec_resp.prompt_tokens,
                    "cached_tokens": rec_resp.cached_tokens,
                    "tool_schema_tokens": rec_resp.tool_schema_tokens,
                    "completion_tokens": rec_resp.completion_tokens,
                    "reasoning_tokens": rec_resp.reasoning_tokens,
                    "total_tokens": rec_resp.total_tokens,
                    "cost_usd": rec_resp.cost_usd,
                    "latency_ms": rec_resp.latency_ms,
                    "finish_reason": rec_resp.finish_reason,
                    "recovery": True,
                }
            )
            break

        if not resp.tool_calls or is_last_turn:
            break

    totals = _sum_turn_totals(turns_log, max_turns=max_turns)
    return {
        "phase": phase,
        "prompt": user_prompt,
        "final_answer": final_answer,
        "turns": turns_log,
        "totals": totals,
    }


def _sum_turn_totals(
    turns: list[dict[str, Any]],
    *,
    max_turns: int | None = None,
    pricing: PricingConfig = DEFAULT_PRICING,
) -> dict[str, Any]:
    prompt_tokens = sum(int(t.get("prompt_tokens") or 0) for t in turns)
    cached_tokens = sum(int(t.get("cached_tokens") or 0) for t in turns)
    tool_schema_tokens = sum(int(t.get("tool_schema_tokens") or 0) for t in turns)
    completion_tokens = sum(int(t.get("completion_tokens") or 0) for t in turns)
    reasoning_tokens = sum(int(t.get("reasoning_tokens") or 0) for t in turns)
    total_tokens = sum(int(t.get("total_tokens") or 0) for t in turns)
    cost_usd = round(sum(float(t.get("cost_usd") or 0.0) for t in turns), 8)
    cold_cost_usd = pricing.estimate_cold_cost(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        reasoning_tokens=reasoning_tokens,
    )
    billable_equiv = pricing.billable_token_equiv(
        prompt_tokens=prompt_tokens,
        cached_tokens=cached_tokens,
        completion_tokens=completion_tokens,
        reasoning_tokens=reasoning_tokens,
    )
    latency_ms = round(sum(float(t.get("latency_ms") or 0.0) for t in turns), 2)
    tool_calls_count = sum(len(t.get("tool_calls") or []) for t in turns)
    truncated_length_turns = sum(1 for t in turns if str(t.get("finish_reason") or "").lower() == "length")
    hit_max_turns = bool(max_turns is not None and len(turns) >= max_turns)
    wire_bytes_total = sum(
        int(tc.get("wire_bytes") or tc.get("payload_bytes") or 0)
        for t in turns
        for tc in (t.get("tool_calls") or [])
    )
    text_bytes_total = sum(
        int(tc.get("text_bytes") or tc.get("payload_bytes") or 0)
        for t in turns
        for tc in (t.get("tool_calls") or [])
    )
    structured_content_calls = sum(
        1
        for t in turns
        for tc in (t.get("tool_calls") or [])
        if tc.get("has_structured_content")
    )
    return {
        "turns": len(turns),
        "prompt_tokens": prompt_tokens,
        "cached_tokens": cached_tokens,
        "tool_schema_tokens": tool_schema_tokens,
        "completion_tokens": completion_tokens,
        "reasoning_tokens": reasoning_tokens,
        "total_tokens": total_tokens,
        "logic_tokens": max(0, total_tokens - tool_schema_tokens),
        "billable_token_equiv": billable_equiv,
        "cost_usd": cost_usd,
        "cold_cost_usd": cold_cost_usd,
        "latency_ms": latency_ms,
        "tool_calls_count": tool_calls_count,
        "truncated_length_turns": truncated_length_turns,
        "hit_max_turns": hit_max_turns,
        "wire_bytes_total": wire_bytes_total,
        "text_bytes_total": text_bytes_total,
        "structured_content_calls": structured_content_calls,
    }


def _load_measured_init_overhead(path: Path | None) -> tuple[dict[str, int], dict[str, float]]:
    """Load optional Phase B setup_cost.py output JSON for measured init tokens and USD cost."""
    if not path:
        return {}, {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    tokens_out: dict[str, int] = {}
    cost_out: dict[str, float] = {}
    arms_block = raw.get("arms") if isinstance(raw, dict) and isinstance(raw.get("arms"), dict) else raw
    if isinstance(arms_block, dict):
        for arm, info in arms_block.items():
            arm_u = str(arm).strip().upper()
            if isinstance(info, dict):
                tok = info.get("total_init_tokens")
                if tok is None:
                    tok = info.get("init_tokens_measured")
                if tok is not None:
                    tokens_out[arm_u] = int(round(float(tok)))
                cost = info.get("total_init_cost_usd")
                if cost is None:
                    cost = info.get("init_cost_usd_measured")
                if cost is not None:
                    cost_out[arm_u] = round(float(cost), 8)
            elif isinstance(info, (int, float)):
                tokens_out[arm_u] = int(round(float(info)))
    return tokens_out, cost_out


def build_execution_schedule(
    arms: list[str],
    tasks: list[dict[str, Any]],
    repeats: int,
    *,
    arm_order: str = "rotate",
    seed: int = 42,
) -> list[dict[str, Any]]:
    """Build deterministic execution order across (arm, task, repeat).

    Modes:
      - ``rotate`` (default): Paired Latin-square rotation across (task_idx, repeat) blocks so every
        arm appears equally across early/mid/late positions (eliminates temporal/routing/cache bias).
      - ``random``: Deterministic seeded shuffle of arms within each (task_idx, repeat) paired block.
      - ``fixed``: Legacy sequential order (for arm in arms: for task in tasks: for rep in repeats).
    """
    mode = str(arm_order or "rotate").strip().lower()
    if mode not in {"rotate", "random", "fixed"}:
        raise ValueError(f"Unsupported arm_order '{arm_order}'. Expected 'rotate', 'random', or 'fixed'.")
    if not arms or not tasks or repeats < 1:
        return []

    schedule: list[dict[str, Any]] = []
    if mode == "fixed":
        exec_order = 0
        for arm_pos, arm in enumerate(arms):
            for task_idx, task in enumerate(tasks):
                for rep in range(1, repeats + 1):
                    exec_order += 1
                    schedule.append(
                        {
                            "exec_order": exec_order,
                            "arm_order": mode,
                            "block_index": (rep - 1) * len(tasks) + task_idx,
                            "arm_position": arm_pos,
                            "arm": arm,
                            "task": task,
                            "repeat": rep,
                        }
                    )
        return schedule

    rng = random.Random(seed)
    exec_order = 0
    block_index = 0
    n_arms = len(arms)
    for rep in range(1, repeats + 1):
        for task_idx, task in enumerate(tasks):
            if mode == "rotate":
                shift = (task_idx + (rep - 1)) % n_arms
                ordered_arms = arms[shift:] + arms[:shift]
            else:
                ordered_arms = list(arms)
                rng.shuffle(ordered_arms)
            for arm_pos, arm in enumerate(ordered_arms):
                exec_order += 1
                schedule.append(
                    {
                        "exec_order": exec_order,
                        "arm_order": mode,
                        "block_index": block_index,
                        "arm_position": arm_pos,
                        "arm": arm,
                        "task": task,
                        "repeat": rep,
                    }
                )
            block_index += 1
    return schedule


def run_benchmark(
    *,
    target_repo: Path,
    fixture: str,
    arms: list[str],
    mode: str = "pilot",
    model: str | None = None,
    dry_run: bool = False,
    repeats: int = 1,
    max_turns: int = 16,
    max_tokens: int = 8192,
    long_task_max_tokens: int = 16384,
    arm_order: str = "rotate",
    schedule_seed: int = 42,
    knn_profile: str = "compact",
    knn_url: str | None = None,
    knn_token: str | None = None,
    knn_reset_blueprint: bool = False,
    init_overhead_path: Path | None = None,
    results_dir: Path = DEFAULT_RESULTS_DIR,
    run_id: str | None = None,
    task_filter: list[str] | None = None,
    enable_reasoning: bool = True,
    reasoning_effort: str = "medium",
    pricing: PricingConfig = DEFAULT_PRICING,
    skip_report: bool = False,
) -> Path:
    target_repo = target_repo.resolve()
    if not target_repo.is_dir():
        raise FileNotFoundError(f"Target repository directory not found: {target_repo}")

    fixture_dir = (DEFAULT_FIXTURES_DIR / fixture).resolve()
    tasks_path = fixture_dir / "tasks.json"
    if not tasks_path.is_file():
        raise FileNotFoundError(f"Fixture tasks.json not found: {tasks_path}")

    tasks = _load_tasks(tasks_path)
    if task_filter:
        wanted = {t.strip().upper() for t in task_filter if t.strip()}
        tasks = [t for t in tasks if str(t.get("id") or "").upper() in wanted]
    if not tasks:
        raise ValueError("No benchmark tasks selected to run.")

    resolved_model = resolve_default_model(model)
    client: OpenRouterClient | DryRunClient
    if dry_run:
        client = DryRunClient(model=resolved_model, pricing=pricing)
    else:
        client = OpenRouterClient(
            model=resolved_model,
            pricing=pricing,
            enable_reasoning=enable_reasoning,
            reasoning_effort=reasoning_effort,
            max_tokens=max_tokens,
        )

    ts = datetime.now(timezone.utc)
    if not run_id:
        suffix = "dryrun" if dry_run else "live"
        run_id = f"{ts.strftime('%Y%m%d_%H%M%S')}_{mode}_{knn_profile}_{suffix}"

    run_dir = (results_dir / run_id).resolve()
    traces_dir = run_dir / "traces"
    traces_dir.mkdir(parents=True, exist_ok=True)

    # Pre-measure static arm metadata (tool schema tokens, system prompt tokens, exact artifact size).
    arm_tool_schema_tokens: dict[str, int] = {}
    arm_system_prompt_tokens: dict[str, int] = {}
    arm_artifact_tokens: dict[str, int] = {}
    knn_live_tools_discovered = False
    for arm in arms:
        probe = build_arm_adapter(
            arm,
            target_repo=target_repo,
            fixture_dir=fixture_dir,
            knn_profile=knn_profile,
            knn_url=knn_url,
            knn_token=knn_token,
        )
        try:
            arm_tool_schema_tokens[arm] = estimate_tool_schema_tokens(probe.tools)
            arm_system_prompt_tokens[arm] = estimate_tokens(probe.system_prompt)
            arm_artifact_tokens[arm] = probe.estimate_artifact_tokens()
            if isinstance(probe, ArmKAdapter) and probe.live_tools_discovered:
                knn_live_tools_discovered = True
        finally:
            probe.cleanup()

    measured_init_tokens, measured_init_cost = _load_measured_init_overhead(init_overhead_path)
    init_overhead_source = "measured_phep_b" if measured_init_tokens else "artifact_lower_bound"
    init_overhead_tokens_effective = {
        arm: measured_init_tokens.get(arm, arm_artifact_tokens.get(arm, 0)) for arm in arms
    }

    resolved_arm_order = str(arm_order or "rotate").strip().lower()
    schedule = build_execution_schedule(arms, tasks, repeats, arm_order=resolved_arm_order, seed=schedule_seed)

    run_meta = {
        "run_id": run_id,
        "timestamp_utc": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mode": mode,
        "dry_run": dry_run,
        "model": resolved_model,
        "target_repo": str(target_repo),
        "fixture": fixture,
        "tasks_path": str(tasks_path),
        "arms": arms,
        "arm_order": resolved_arm_order,
        "schedule_seed": schedule_seed,
        "prompt_symmetry": "neutral_shared_rule5",
        "task_ids": [str(t.get("id") or "") for t in tasks],
        "repeats": repeats,
        "max_turns": max_turns,
        "max_tokens": max_tokens,
        "long_task_max_tokens": long_task_max_tokens,
        "enable_reasoning": enable_reasoning,
        "reasoning_effort": reasoning_effort,
        "knn_profile": knn_profile,
        "knn_url": knn_url,
        "knn_backend_mode": "live_mcp" if knn_url else "in_memory_sim",
        "knn_live_tools_discovered": knn_live_tools_discovered,
        "knn_reset_blueprint": knn_reset_blueprint,
        "pricing": pricing.to_dict(),
        "arm_tool_schema_tokens": arm_tool_schema_tokens,
        "arm_system_prompt_tokens": arm_system_prompt_tokens,
        "arm_artifact_tokens": arm_artifact_tokens,
        "init_overhead_source": init_overhead_source,
        "init_overhead_tokens_est": init_overhead_tokens_effective,
        "init_overhead_cost_usd_measured": measured_init_cost,
    }
    (run_dir / "run_meta.json").write_text(json.dumps(run_meta, indent=2, ensure_ascii=False), encoding="utf-8")

    model_call_rows: list[dict[str, Any]] = []
    tool_call_rows: list[dict[str, Any]] = []

    total_runs = len(schedule)
    completed = 0

    # Ensure live KNN server is seeded with the C0 fixture blueprint BEFORE running T1–T6.
    if "K" in arms and knn_url and not dry_run:
        seed_adapter = build_arm_adapter(
            "K",
            target_repo=target_repo,
            fixture_dir=fixture_dir,
            knn_profile=knn_profile,
            knn_url=knn_url,
            knn_token=knn_token,
        )
        try:
            if isinstance(seed_adapter, ArmKAdapter):
                seed_adapter.reset_live_blueprint()
                print(f"[setup] Seeded live KNN server ({knn_url}) with C0 blueprint for fixture '{fixture}'.")
        finally:
            seed_adapter.cleanup()

    for slot in schedule:
        arm = str(slot["arm"])
        task = slot["task"]
        rep = int(slot["repeat"])
        exec_order = int(slot["exec_order"])
        arm_position = int(slot["arm_position"])
        task_id = str(task.get("id") or "T")
        adapter = build_arm_adapter(
            arm,
            target_repo=target_repo,
            fixture_dir=fixture_dir,
            knn_profile=knn_profile,
            knn_url=knn_url,
            knn_token=knn_token,
        )
        try:
            maint_prompt, query_prompt = _extract_t5_prompts(task)
            c1_overlay = _resolve_c1_overlay(task)
            task_max_tokens = resolve_task_max_tokens(
                task,
                max_tokens=max_tokens,
                long_task_max_tokens=long_task_max_tokens,
            )
            phases_out: list[dict[str, Any]] = []
            maintenance_answer: str | None = None

            if maint_prompt and knn_reset_blueprint and isinstance(adapter, ArmKAdapter) and adapter.knn_url:
                adapter.reset_live_blueprint()

            if maint_prompt:
                # Apply C1 in-memory overlay in Phase 1 so the simulated repo on disk matches commit C1.
                adapter.set_repo_overlay(c1_overlay)
                p1 = _run_phase(
                    run_id=run_id,
                    client=client,
                    adapter=adapter,
                    task=task,
                    repeat=rep,
                    phase="maintenance",
                    user_prompt=maint_prompt,
                    max_turns=max_turns,
                    max_tokens=task_max_tokens,
                    model_call_rows=model_call_rows,
                    tool_call_rows=tool_call_rows,
                )
                phases_out.append(p1)
                maintenance_answer = p1["final_answer"]

            adapter.set_repo_overlay(c1_overlay)
            p2 = _run_phase(
                run_id=run_id,
                client=client,
                adapter=adapter,
                task=task,
                repeat=rep,
                phase="query",
                user_prompt=query_prompt,
                max_turns=max_turns,
                max_tokens=task_max_tokens,
                model_call_rows=model_call_rows,
                tool_call_rows=tool_call_rows,
            )
            phases_out.append(p2)

            all_turns = [turn for ph in phases_out for turn in ph["turns"]]
            totals = _sum_turn_totals(all_turns, pricing=pricing)
            totals["hit_max_turns"] = any(bool(ph["totals"].get("hit_max_turns")) for ph in phases_out)
            totals["query_total_tokens"] = p2["totals"]["total_tokens"]
            totals["query_cost_usd"] = p2["totals"]["cost_usd"]
            totals["maintenance_total_tokens"] = (
                phases_out[0]["totals"]["total_tokens"] if len(phases_out) > 1 else 0
            )
            totals["maintenance_cost_usd"] = (
                phases_out[0]["totals"]["cost_usd"] if len(phases_out) > 1 else 0.0
            )

            trace_doc = {
                "run_id": run_id,
                "arm": arm,
                "task_id": task_id,
                "task_type": str(task.get("type") or ""),
                "t5_submode": str(task.get("t5_submode") or "") or None,
                "title": str(task.get("title") or ""),
                "repeat": rep,
                "exec_order": exec_order,
                "arm_order": resolved_arm_order,
                "arm_position": arm_position,
                "model": resolved_model,
                "dry_run": dry_run,
                "task_max_tokens": task_max_tokens,
                "knn_profile": knn_profile if arm == "K" else None,
                "knn_backend_mode": ("live_mcp" if knn_url else "in_memory_sim") if arm == "K" else None,
                "query_overlay_rules": len(c1_overlay),
                "system_prompt_tokens_est": arm_system_prompt_tokens[arm],
                "tool_schema_tokens": arm_tool_schema_tokens[arm],
                "final_answer": p2["final_answer"],
                "maintenance_answer": maintenance_answer,
                "phases": phases_out,
                "turns": all_turns,
                "totals": totals,
            }
            trace_path = traces_dir / f"{arm}_{task_id}_r{rep}.json"
            trace_path.write_text(
                json.dumps(trace_doc, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            completed += 1
            print(
                f"[{completed}/{total_runs}] seq={exec_order} arm={arm}(pos={arm_position}) task={task_id} r={rep} "
                f"turns={totals['turns']} total_tok={totals['total_tokens']} "
                f"schema_tok={totals['tool_schema_tokens']} cost=${totals['cost_usd']:.5f}"
            )
        finally:
            adapter.cleanup()

    # Write JSONL logs atomically
    with (run_dir / "model_calls.jsonl").open("w", encoding="utf-8") as f:
        for row in model_call_rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    with (run_dir / "tool_calls.jsonl").open("w", encoding="utf-8") as f:
        for row in tool_call_rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    if not skip_report:
        try:
            from benchmarks.token_eval.grader.report import generate_report

            generate_report(run_dir, tasks_path=tasks_path)
            print(f"Report generated: {run_dir / 'SUMMARY.md'}")
        except ImportError as exc:
            print(f"[warn] Grader report module not available yet: {exc}", file=sys.stderr)
        except Exception as exc:
            print(f"[warn] Report generation failed: {exc}", file=sys.stderr)

    return run_dir


def _build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Run 5-Arm Token Efficiency Benchmark (R, M, S, O, K) with per-turn reasoning & token traces."
    )
    p.add_argument("--target-repo", required=True, help="Absolute path to the target repository (read-only).")
    p.add_argument("--fixture", default="steam_demo", help="Fixture folder name under benchmarks/token_eval/fixtures/.")
    p.add_argument("--arms", default="R,M,S,O,K", help="Comma-separated arms to run (subset of R,M,S,O,K).")
    p.add_argument("--mode", default="pilot", choices=["pilot", "full"], help="Run mode label.")
    p.add_argument("--model", default=None, help=f"OpenRouter model ID (default: {DEFAULT_MODEL}).")
    p.add_argument("--dry-run", action="store_true", help="Run deterministic zero-spend simulation exercising real tools.")
    p.add_argument("--repeats", type=int, default=1, help="Number of repeats per (arm, task).")
    p.add_argument("--max-turns", type=int, default=16, help="Max LLM turns per conversation phase (default: 16).")
    p.add_argument("--max-tokens", type=int, default=8192, help="Max completion+reasoning tokens per LLM turn (default: 8192).")
    p.add_argument(
        "--long-task-max-tokens",
        type=int,
        default=16384,
        help="Max completion+reasoning tokens per LLM turn for long/complex tasks T3/T4 (default: 16384).",
    )
    p.add_argument(
        "--arm-order",
        default="rotate",
        choices=["rotate", "random", "fixed"],
        help="Execution arm ordering: rotate (Latin-square per task/repeat, default), random (seeded per block), or fixed.",
    )
    p.add_argument("--seed", type=int, default=42, help="Random seed for --arm-order random (default: 42).")
    p.add_argument(
        "--knn-profile",
        default="compact",
        choices=["compact", "full"],
        help="KNN MCP tool profile: compact (6 core tools) or full (24 tools) to measure MCP schema overhead.",
    )
    p.add_argument("--knn-url", default=None, help="Optional live KNN MCP base URL (e.g. http://127.0.0.1:8000).")
    p.add_argument("--knn-token", default=None, help="Optional Bearer token for live KNN MCP endpoint.")
    p.add_argument(
        "--knn-reset-blueprint",
        action="store_true",
        help="When --knn-url is set, re-ingest the fixture C0 blueprint before each T5 repeat for repeat isolation.",
    )
    p.add_argument(
        "--init-overhead",
        default=None,
        help="Optional path to Phase B setup_cost.py JSON containing measured init tokens and USD cost.",
    )
    p.add_argument("--tasks", default=None, help="Optional comma-separated task IDs filter (e.g. T1a,T3a,T5a).")
    p.add_argument("--results-dir", default=str(DEFAULT_RESULTS_DIR), help="Output directory for benchmark runs.")
    p.add_argument("--run-id", default=None, help="Optional custom run ID.")
    p.add_argument("--no-reasoning", action="store_true", help="Disable reasoning request parameter on live OpenRouter calls.")
    p.add_argument("--reasoning-effort", default="medium", choices=["low", "medium", "high"])
    p.add_argument("--skip-report", action="store_true", help="Skip automatic grader/report generation.")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = _build_arg_parser()
    args = parser.parse_args(argv)
    arms = [a.strip().upper() for a in args.arms.split(",") if a.strip()]
    task_filter = [t.strip() for t in args.tasks.split(",") if t.strip()] if args.tasks else None
    repeats = args.repeats if args.repeats >= 1 else 1
    if args.mode == "full" and "--repeats" not in (argv if argv is not None else sys.argv[1:]):
        repeats = max(repeats, 3)

    run_dir = run_benchmark(
        target_repo=Path(args.target_repo),
        fixture=args.fixture,
        arms=arms,
        mode=args.mode,
        model=args.model,
        dry_run=args.dry_run,
        repeats=repeats,
        max_turns=max(2, args.max_turns),
        max_tokens=max(512, args.max_tokens),
        long_task_max_tokens=max(512, args.long_task_max_tokens),
        arm_order=args.arm_order,
        schedule_seed=args.seed,
        knn_profile=args.knn_profile,
        knn_url=args.knn_url,
        knn_token=args.knn_token,
        knn_reset_blueprint=bool(args.knn_reset_blueprint),
        init_overhead_path=Path(args.init_overhead) if args.init_overhead else None,
        results_dir=Path(args.results_dir),
        run_id=args.run_id,
        task_filter=task_filter,
        enable_reasoning=not args.no_reasoning,
        reasoning_effort=args.reasoning_effort,
        skip_report=args.skip_report,
    )
    print(f"Benchmark complete. Results saved to: {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
