"""OpenRouter chat-completions client with reasoning/usage accounting and deterministic DryRunClient."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import time
from typing import Any
import urllib.error
import urllib.request

OPENROUTER_API_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "deepseek/deepseek-v4.1-flash-1017"


@dataclass(frozen=True)
class PricingConfig:
    """Per-1M-token pricing fallback when OpenRouter does not return usage.cost."""

    prompt_per_1m_usd: float = 0.14
    cached_per_1m_usd: float = 0.014
    completion_per_1m_usd: float = 0.28
    reasoning_per_1m_usd: float = 0.28

    def estimate_cost(
        self,
        *,
        prompt_tokens: int,
        cached_tokens: int,
        completion_tokens: int,
        reasoning_tokens: int,
    ) -> float:
        uncached_prompt = max(0, prompt_tokens - cached_tokens)
        # OpenRouter completion_tokens generally includes reasoning_tokens; avoid double counting.
        visible_completion = max(0, completion_tokens - reasoning_tokens)
        cost = (
            (uncached_prompt / 1_000_000.0) * self.prompt_per_1m_usd
            + (cached_tokens / 1_000_000.0) * self.cached_per_1m_usd
            + (visible_completion / 1_000_000.0) * self.completion_per_1m_usd
            + (reasoning_tokens / 1_000_000.0) * self.reasoning_per_1m_usd
        )
        return round(cost, 8)

    def estimate_cold_cost(
        self,
        *,
        prompt_tokens: int,
        completion_tokens: int,
        reasoning_tokens: int,
    ) -> float:
        """Estimate USD cost assuming zero provider prompt cache hits."""
        return self.estimate_cost(
            prompt_tokens=prompt_tokens,
            cached_tokens=0,
            completion_tokens=completion_tokens,
            reasoning_tokens=reasoning_tokens,
        )

    def billable_token_equiv(
        self,
        *,
        prompt_tokens: int,
        cached_tokens: int,
        completion_tokens: int,
        reasoning_tokens: int,
    ) -> float:
        """Convert mixed prompt/cached/completion/reasoning tokens into uncached-prompt-equivalent tokens."""
        base_rate = self.prompt_per_1m_usd if self.prompt_per_1m_usd > 0 else 1.0
        uncached_prompt = max(0, prompt_tokens - cached_tokens)
        visible_completion = max(0, completion_tokens - reasoning_tokens)
        equiv = (
            uncached_prompt
            + cached_tokens * (self.cached_per_1m_usd / base_rate)
            + visible_completion * (self.completion_per_1m_usd / base_rate)
            + reasoning_tokens * (self.reasoning_per_1m_usd / base_rate)
        )
        return round(equiv, 2)

    def to_dict(self) -> dict[str, float]:
        return {
            "prompt_per_1m_usd": self.prompt_per_1m_usd,
            "cached_per_1m_usd": self.cached_per_1m_usd,
            "completion_per_1m_usd": self.completion_per_1m_usd,
            "reasoning_per_1m_usd": self.reasoning_per_1m_usd,
        }


DEFAULT_PRICING = PricingConfig()


@dataclass
class ToolCallRequest:
    id: str
    name: str
    arguments: dict[str, Any]
    raw_arguments: str = ""


@dataclass
class LLMResponse:
    content: str
    reasoning: str
    tool_calls: list[ToolCallRequest] = field(default_factory=list)
    finish_reason: str = "stop"
    model: str = DEFAULT_MODEL
    prompt_tokens: int = 0
    cached_tokens: int = 0
    tool_schema_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0


# Regex-based BPE approximation calibrated for English/Vietnamese/JSON/code text.
_TOKEN_CHUNK_RE = re.compile(
    r"[A-Za-z0-9_]+|[^\sA-Za-z0-9_]+|\s+",
    re.UNICODE,
)
_SECRET_PATTERNS = (
    re.compile(r"sk-or-v1-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"sk-[A-Za-z0-9_\-]{24,}"),
    re.compile(r"Bearer\s+[A-Za-z0-9_\-\.]{20,}"),
)


def estimate_tokens(text: str | None) -> int:
    """Estimate BPE token count for arbitrary text/JSON with zero external dependencies."""
    if not text:
        return 0
    # Blend character-based estimate (~3.7 chars/tok for JSON/code/mixed text) and chunk estimate.
    char_est = max(1, int(round(len(text) / 3.7)))
    chunks = _TOKEN_CHUNK_RE.findall(text)
    chunk_est = 0
    for chunk in chunks:
        if chunk.isspace():
            if "\n" in chunk:
                chunk_est += chunk.count("\n")
            continue
        n = len(chunk)
        if n <= 4:
            chunk_est += 1
        else:
            chunk_est += max(1, (n + 3) // 4)
    return max(1, int(round(0.5 * char_est + 0.5 * chunk_est)))


def estimate_tool_schema_tokens(tools: list[dict[str, Any]] | None) -> int:
    """Estimate exact token overhead of the serialized OpenAI/OpenRouter `tools` schema array."""
    if not tools:
        return 0
    serialized = json.dumps(tools, ensure_ascii=False, separators=(",", ":"))
    # OpenAI/OpenRouter tool formatting adds a small per-tool wrapper overhead (~12 tokens/tool).
    return estimate_tokens(serialized) + len(tools) * 12


def redact_secrets(text: str, extra_secrets: list[str] | None = None) -> str:
    """Ensure no API key or bearer token can ever leak into logs, traces, or reports."""
    if not text:
        return text
    cleaned = text
    for pat in _SECRET_PATTERNS:
        cleaned = pat.sub("[REDACTED_SECRET]", cleaned)
    if extra_secrets:
        for secret in extra_secrets:
            if secret and len(secret) >= 8:
                cleaned = cleaned.replace(secret, "[REDACTED_SECRET]")
    return cleaned


def _find_project_dotenv() -> Path | None:
    """Locate `knowledge-neural-network/.env` relative to this module."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / ".env"
        if candidate.is_file():
            return candidate
    return None


def _read_dotenv_value(key: str, dotenv_path: Path | None = None) -> str | None:
    path = dotenv_path or _find_project_dotenv()
    if not path or not path.is_file():
        return None
    try:
        for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() == key:
                val = v.strip().strip('"').strip("'")
                return val or None
    except OSError:
        return None
    return None


def resolve_openrouter_api_key(explicit_key: str | None = None) -> str | None:
    """Resolve OPENROUTER_API_KEY from explicit arg, env var, or project .env without logging it."""
    if explicit_key and explicit_key.strip():
        return explicit_key.strip()
    env_val = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if env_val:
        return env_val
    return _read_dotenv_value("OPENROUTER_API_KEY")


def resolve_default_model(explicit_model: str | None = None) -> str:
    """Resolve model: CLI --model > KNN_BENCHMARK_MODEL env/.env > DEFAULT_MODEL.

    Legacy OPENROUTER_DEEPSEEK values in .env are intentionally ignored so benchmark runs
    always default to DEFAULT_MODEL unless explicitly overridden.
    """
    if explicit_model and explicit_model.strip():
        return explicit_model.strip()
    env_model = os.environ.get("KNN_BENCHMARK_MODEL", "").strip()
    if env_model:
        return env_model
    dotenv_model = _read_dotenv_value("KNN_BENCHMARK_MODEL")
    if dotenv_model:
        return dotenv_model
    return DEFAULT_MODEL


def _extract_reasoning_text(message: dict[str, Any]) -> str:
    """Extract reasoning text from OpenRouter / DeepSeek message payload."""
    for key in ("reasoning", "reasoning_content"):
        val = message.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    details = message.get("reasoning_details")
    if isinstance(details, list):
        parts: list[str] = []
        for item in details:
            if isinstance(item, dict):
                txt = item.get("text") or item.get("summary") or item.get("content")
                if isinstance(txt, str) and txt.strip():
                    parts.append(txt.strip())
            elif isinstance(item, str) and item.strip():
                parts.append(item.strip())
        if parts:
            return "\n".join(parts)
    return ""


def _parse_tool_calls(raw_calls: Any) -> list[ToolCallRequest]:
    parsed: list[ToolCallRequest] = []
    if not isinstance(raw_calls, list):
        return parsed
    for idx, call in enumerate(raw_calls):
        if not isinstance(call, dict):
            continue
        fn = call.get("function") or {}
        name = str(fn.get("name") or "").strip()
        raw_args = fn.get("arguments")
        if isinstance(raw_args, dict):
            args = raw_args
            raw_str = json.dumps(raw_args, ensure_ascii=False)
        elif isinstance(raw_args, str):
            raw_str = raw_args
            try:
                loaded = json.loads(raw_args) if raw_args.strip() else {}
                args = loaded if isinstance(loaded, dict) else {"value": loaded}
            except json.JSONDecodeError:
                args = {}
        else:
            args = {}
            raw_str = "{}"
        call_id = str(call.get("id") or f"call_{idx + 1}")
        if name:
            parsed.append(ToolCallRequest(id=call_id, name=name, arguments=args, raw_arguments=raw_str))
    return parsed


class OpenRouterClient:
    """Minimal zero-dependency OpenRouter Chat Completions client with full usage + reasoning capture."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str = OPENROUTER_API_URL,
        pricing: PricingConfig = DEFAULT_PRICING,
        enable_reasoning: bool = True,
        reasoning_effort: str = "medium",
        temperature: float = 0.0,
        max_tokens: int = 8192,
        timeout_sec: float = 120.0,
        max_retries: int = 3,
    ) -> None:
        self._api_key = resolve_openrouter_api_key(api_key)
        if not self._api_key:
            raise RuntimeError(
                "OPENROUTER_API_KEY is not set in environment or knowledge-neural-network/.env. "
                "Set OPENROUTER_API_KEY or run with --dry-run."
            )
        self.model = resolve_default_model(model)
        self.base_url = base_url
        self.pricing = pricing
        self.enable_reasoning = enable_reasoning
        self.reasoning_effort = reasoning_effort
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout_sec = timeout_sec
        self.max_retries = max_retries

    @property
    def secrets_to_redact(self) -> list[str]:
        return [self._api_key] if self._api_key else []

    def chat(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        context: dict[str, Any] | None = None,  # unused by live client; accepted for interface parity
        max_tokens: int | None = None,
        enable_reasoning: bool | None = None,
    ) -> LLMResponse:
        del context
        tool_schema_tokens = estimate_tool_schema_tokens(tools)
        effective_max_tokens = self.max_tokens if max_tokens is None else max(128, int(max_tokens))
        effective_enable_reasoning = self.enable_reasoning if enable_reasoning is None else bool(enable_reasoning)
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": effective_max_tokens,
            "usage": {"include": True},
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        if effective_enable_reasoning:
            payload["reasoning"] = {"effort": self.reasoning_effort}
        elif enable_reasoning is False:
            payload["reasoning"] = {"enabled": False}

        body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/knowledge-neural-network/token-eval",
            "X-Title": "KNN Token Efficiency Benchmark",
        }

        last_err: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            req = urllib.request.Request(self.base_url, data=body_bytes, headers=headers, method="POST")
            t0 = time.perf_counter()
            try:
                with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                data = json.loads(raw)
                return self._parse_response(data, tool_schema_tokens=tool_schema_tokens, latency_ms=latency_ms)
            except urllib.error.HTTPError as exc:
                err_body = ""
                try:
                    err_body = redact_secrets(exc.read().decode("utf-8", errors="replace"), self.secrets_to_redact)
                except Exception:
                    err_body = str(exc.reason)
                last_err = RuntimeError(f"OpenRouter HTTP {exc.code}: {err_body[:400]}")
                if exc.code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                    time.sleep(min(2.0 ** attempt, 10.0))
                    continue
                raise last_err from None
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                last_err = RuntimeError(
                    f"OpenRouter request error (attempt {attempt}/{self.max_retries}): "
                    f"{redact_secrets(str(exc), self.secrets_to_redact)}"
                )
                if attempt < self.max_retries:
                    time.sleep(min(2.0 ** attempt, 10.0))
                    continue
                raise last_err from None

        raise last_err or RuntimeError("OpenRouter request failed.")

    def _parse_response(
        self,
        data: dict[str, Any],
        *,
        tool_schema_tokens: int,
        latency_ms: float,
    ) -> LLMResponse:
        choices = data.get("choices") or []
        choice = choices[0] if choices else {}
        message = choice.get("message") or {}
        content = message.get("content")
        if isinstance(content, list):
            content = "\n".join(
                str(part.get("text") or "") for part in content if isinstance(part, dict)
            ).strip()
        content_str = redact_secrets(str(content or ""), self.secrets_to_redact)
        reasoning_str = redact_secrets(_extract_reasoning_text(message), self.secrets_to_redact)
        tool_calls = _parse_tool_calls(message.get("tool_calls"))
        finish_reason = str(choice.get("finish_reason") or ("tool_calls" if tool_calls else "stop"))

        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        prompt_tokens = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
        completion_tokens = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
        total_tokens = int(usage.get("total_tokens") or (prompt_tokens + completion_tokens))

        prompt_details = usage.get("prompt_tokens_details") or usage.get("input_tokens_details") or {}
        cached_tokens = int(prompt_details.get("cached_tokens") or 0) if isinstance(prompt_details, dict) else 0

        comp_details = usage.get("completion_tokens_details") or usage.get("output_tokens_details") or {}
        reasoning_tokens = int(comp_details.get("reasoning_tokens") or 0) if isinstance(comp_details, dict) else 0
        if reasoning_tokens == 0 and reasoning_str:
            reasoning_tokens = estimate_tokens(reasoning_str)

        raw_cost = usage.get("cost")
        if isinstance(raw_cost, (int, float)) and raw_cost >= 0:
            cost_usd = round(float(raw_cost), 8)
        else:
            cost_usd = self.pricing.estimate_cost(
                prompt_tokens=prompt_tokens,
                cached_tokens=cached_tokens,
                completion_tokens=completion_tokens,
                reasoning_tokens=reasoning_tokens,
            )

        return LLMResponse(
            content=content_str,
            reasoning=reasoning_str,
            tool_calls=tool_calls,
            finish_reason=finish_reason,
            model=str(data.get("model") or self.model),
            prompt_tokens=prompt_tokens,
            cached_tokens=cached_tokens,
            tool_schema_tokens=tool_schema_tokens,
            completion_tokens=completion_tokens,
            reasoning_tokens=reasoning_tokens,
            total_tokens=total_tokens,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
        )


class DryRunClient:
    """Deterministic zero-spend client that exercises real multi-turn tool calls, reasoning, and token accounting."""

    def __init__(
        self,
        *,
        model: str = DEFAULT_MODEL,
        pricing: PricingConfig = DEFAULT_PRICING,
    ) -> None:
        self.model = model
        self.pricing = pricing

    @property
    def secrets_to_redact(self) -> list[str]:
        return []

    def chat(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        context: dict[str, Any] | None = None,
        max_tokens: int | None = None,
        enable_reasoning: bool | None = None,
    ) -> LLMResponse:
        del max_tokens
        ctx = context or {}
        arm = str(ctx.get("arm") or "R")
        task = ctx.get("task") or {}
        phase = str(ctx.get("phase") or "query")
        turn = int(ctx.get("turn") or 1)
        available_tools = {
            str((t.get("function") or {}).get("name") or "")
            for t in (tools or [])
            if isinstance(t, dict)
        }

        tool_schema_tokens = estimate_tool_schema_tokens(tools)
        msg_tokens = sum(estimate_tokens(json.dumps(m, ensure_ascii=False)) for m in messages)
        prompt_tokens = msg_tokens + tool_schema_tokens

        # Deterministic prompt-cache simulation on turns >= 2 (system prompt + schema + earlier prefix).
        if turn >= 2:
            sys_tokens = estimate_tokens(json.dumps(messages[0], ensure_ascii=False)) if messages else 0
            cached_tokens = min(prompt_tokens - 32, int((sys_tokens + tool_schema_tokens) * 0.85))
            cached_tokens = max(0, cached_tokens)
        else:
            cached_tokens = 0

        plan = self._build_turn_plan(arm=arm, task=task, phase=phase, available_tools=available_tools)
        step_idx = turn - 1

        if step_idx < len(plan):
            step = plan[step_idx]
            reasoning = step["reasoning"]
            tool_calls = [
                ToolCallRequest(
                    id=f"dry_{arm}_{task.get('id', 'T')}_{phase}_t{turn}_{i + 1}",
                    name=tc["name"],
                    arguments=tc["arguments"],
                    raw_arguments=json.dumps(tc["arguments"], ensure_ascii=False),
                )
                for i, tc in enumerate(step["tool_calls"])
            ]
            content = ""
            finish_reason = "tool_calls"
        else:
            reasoning, content = self._synthesize_final_answer(
                arm=arm,
                task=task,
                phase=phase,
                messages=messages,
            )
            tool_calls = []
            finish_reason = "stop"

        if enable_reasoning is False:
            reasoning = ""
        reasoning_tokens = estimate_tokens(reasoning)
        tc_tokens = sum(estimate_tokens(tc.name + tc.raw_arguments) + 12 for tc in tool_calls)
        visible_tokens = estimate_tokens(content) + tc_tokens
        completion_tokens = reasoning_tokens + max(16, visible_tokens)
        total_tokens = prompt_tokens + completion_tokens
        cost_usd = self.pricing.estimate_cost(
            prompt_tokens=prompt_tokens,
            cached_tokens=cached_tokens,
            completion_tokens=completion_tokens,
            reasoning_tokens=reasoning_tokens,
        )

        # Deterministic realistic latency (ms) seeded by arm/task/turn.
        seed_int = int(
            hashlib.sha256(f"{arm}:{task.get('id')}:{phase}:{turn}".encode("utf-8")).hexdigest()[:8],
            16,
        )
        latency_ms = round(320.0 + (seed_int % 480) + completion_tokens * 0.65, 2)

        return LLMResponse(
            content=content,
            reasoning=reasoning,
            tool_calls=tool_calls,
            finish_reason=finish_reason,
            model=f"{self.model} (dry-run)",
            prompt_tokens=prompt_tokens,
            cached_tokens=cached_tokens,
            tool_schema_tokens=tool_schema_tokens,
            completion_tokens=completion_tokens,
            reasoning_tokens=reasoning_tokens,
            total_tokens=total_tokens,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
        )

    def _pick_search_query(self, task: dict[str, Any]) -> str:
        for key in ("expected_symbols", "required_entities", "expected_terms"):
            vals = task.get(key)
            if isinstance(vals, list) and vals:
                return str(vals[0])
        title = str(task.get("title") or task.get("prompt") or "architecture")
        return " ".join(title.split()[:4])

    def _pick_target_files(self, task: dict[str, Any]) -> list[str]:
        files = task.get("expected_files") or task.get("evidence_files") or []
        return [str(f) for f in files if isinstance(f, str) and f.strip()]

    def _build_turn_plan(
        self,
        *,
        arm: str,
        task: dict[str, Any],
        phase: str,
        available_tools: set[str],
    ) -> list[dict[str, Any]]:
        task_id = str(task.get("id") or "T1")
        task_type = str(task.get("type") or "").lower()
        query = self._pick_search_query(task)
        target_files = self._pick_target_files(task)
        primary_file = target_files[0] if target_files else ""
        secondary_file = target_files[1] if len(target_files) > 1 else ""
        is_missing = bool(task.get("is_missing_evidence"))

        # T5 Phase 1: Maintenance / Sync C0 -> C1
        if phase == "maintenance":
            new_terms = list(task.get("expected_new_terms") or task.get("expected_terms") or ["C1_update"])
            handoff_terms = list(task.get("expected_handoff_terms") or [])
            all_sync_terms = list(dict.fromkeys([*new_terms, *handoff_terms]))
            new_label = str(all_sync_terms[0])
            if arm == "K" and "sync_project_delta" in available_tools:
                return [
                    {
                        "reasoning": (
                            f"[K/maintenance] Calling sync_project_delta to persist the C0->C1 delta ({new_label}) "
                            "and update code anchors in a single compact mutation."
                        ),
                        "tool_calls": [
                            {
                                "name": "sync_project_delta",
                                "arguments": {
                                    "commit_sha": "C1-benchmark-delta",
                                    "summary": f"Sync C1 update: {new_label}",
                                    "touched_files": target_files[:3],
                                    "nodes": [
                                        {
                                            "name": f"Delta Sync {task_id}",
                                            "brief": f"Updated for C1: {', '.join(str(x) for x in all_sync_terms[:6])}",
                                            "description": str(task.get("update_prompt") or task.get("prompt") or "")[:500],
                                            "categories": ["Task & Handoff"],
                                            "files": target_files[:3],
                                            "symbols": [str(x) for x in all_sync_terms[:6]],
                                            "commit_sha": "C1-benchmark-delta",
                                        }
                                    ],
                                },
                            }
                        ],
                    }
                ]
            if arm == "O" and "obsidian_upsert_note" in available_tools:
                return [
                    {
                        "reasoning": (
                            f"[O/maintenance] Updating Obsidian vault note via obsidian_upsert_note for C1 ({new_label})."
                        ),
                        "tool_calls": [
                            {
                                "name": "obsidian_upsert_note",
                                "arguments": {
                                    "note_path": f"Handoff_{task_id}_Delta.md",
                                    "content": (
                                        f"---\ntags: [handoff, c1-delta]\n---\n# Handoff {task_id} Delta\n\n"
                                        f"Updated terms: {', '.join(str(x) for x in all_sync_terms)}\n"
                                        f"Files: {', '.join(target_files[:3])}\n"
                                    ),
                                },
                            }
                        ],
                    }
                ]
            # R / M / S have read-only repo/knowledge tools in maintenance phase: inspect target file once.
            steps: list[dict[str, Any]] = []
            if primary_file and "repo_read_file" in available_tools:
                steps.append(
                    {
                        "reasoning": f"[{arm}/maintenance] Inspecting {primary_file} to verify C1 change scope.",
                        "tool_calls": [
                            {"name": "repo_read_file", "arguments": {"path": primary_file, "start_line": 1, "end_line": 60}}
                        ],
                    }
                )
            elif "repo_list_dir" in available_tools:
                steps.append(
                    {
                        "reasoning": f"[{arm}/maintenance] Listing repository root to verify C1 change scope.",
                        "tool_calls": [{"name": "repo_list_dir", "arguments": {"path": "."}}],
                    }
                )
            return steps

        # Query phase plans per arm (realistic arm-differentiated tool usage)
        is_t3 = task_type in ("impact", "impact_analysis") or task_id.upper().startswith("T3")
        is_t5 = task_type in ("sync_handoff", "sync") or task_id.upper().startswith("T5") or bool(task.get("handoff_followup"))
        if arm == "K":
            steps = []
            if is_t3:
                if "analyze_change_impact" in available_tools:
                    steps.append(
                        {
                            "reasoning": (
                                f"[K/{task_id}] Using analyze_change_impact(depth=2) on {target_files[:2]} "
                                "to get 2-hop blast radius in compact Markdown."
                            ),
                            "tool_calls": [
                                {
                                    "name": "analyze_change_impact",
                                    "arguments": {
                                        "files": target_files[:2],
                                        "targets": (task.get("required_entities") or [])[:2],
                                        "depth": 2,
                                    },
                                }
                            ],
                        }
                    )
            else:
                if "search_nodes" in available_tools:
                    steps.append(
                        {
                            "reasoning": f"[K/{task_id}] Querying KNN graph via search_nodes for '{query}'.",
                            "tool_calls": [{"name": "search_nodes", "arguments": {"query": query, "limit": 5}}],
                        }
                    )
                if "get_project_digest" in available_tools and (is_missing or is_t5):
                    steps.append(
                        {
                            "reasoning": f"[K/{task_id}] Checking get_project_digest for repository-wide scope and recent C1 deltas.",
                            "tool_calls": [{"name": "get_project_digest", "arguments": {"token_budget": 750}}],
                        }
                    )
            if primary_file and not is_missing and "repo_read_file" in available_tools:
                steps.append(
                    {
                        "reasoning": f"[K/{task_id}] Spot-checking anchored source file `{primary_file}` for exact symbol verification.",
                        "tool_calls": [
                            {"name": "repo_read_file", "arguments": {"path": primary_file, "start_line": 1, "end_line": 80}}
                        ],
                    }
                )
            return steps

        if arm == "O":
            steps = []
            if "obsidian_search" in available_tools:
                steps.append(
                    {
                        "reasoning": f"[O/{task_id}] Searching Obsidian vault notes for '{query}'.",
                        "tool_calls": [{"name": "obsidian_search", "arguments": {"query": query}}],
                    }
                )
            if "obsidian_list_notes" in available_tools:
                steps.append(
                    {
                        "reasoning": f"[O/{task_id}] Listing Obsidian vault notes to locate relevant MOC and linked notes.",
                        "tool_calls": [{"name": "obsidian_list_notes", "arguments": {}}],
                    }
                )
            if primary_file and not is_missing and "repo_read_file" in available_tools:
                steps.append(
                    {
                        "reasoning": f"[O/{task_id}] Verifying code evidence in `{primary_file}`.",
                        "tool_calls": [
                            {"name": "repo_read_file", "arguments": {"path": primary_file, "start_line": 1, "end_line": 90}}
                        ],
                    }
                )
            return steps

        if arm == "S":
            steps = []
            if "skill_open_guide" in available_tools:
                steps.append(
                    {
                        "reasoning": f"[S/{task_id}] Opening SKILL.md guide to locate relevant reference documents.",
                        "tool_calls": [{"name": "skill_open_guide", "arguments": {}}],
                    }
                )
            if "repo_grep" in available_tools:
                steps.append(
                    {
                        "reasoning": f"[S/{task_id}] Grepping target repo for '{query}' to verify symbol location.",
                        "tool_calls": [{"name": "repo_grep", "arguments": {"pattern": query, "max_results": 10}}],
                    }
                )
            if primary_file and not is_missing and "repo_read_file" in available_tools:
                steps.append(
                    {
                        "reasoning": f"[S/{task_id}] Reading `{primary_file}` to confirm implementation details.",
                        "tool_calls": [
                            {"name": "repo_read_file", "arguments": {"path": primary_file, "start_line": 1, "end_line": 90}}
                        ],
                    }
                )
            return steps

        if arm == "M":
            steps = []
            if "repo_grep" in available_tools:
                steps.append(
                    {
                        "reasoning": f"[M/{task_id}] Architecture map is in system prompt; grepping for '{query}' to verify exact lines.",
                        "tool_calls": [{"name": "repo_grep", "arguments": {"pattern": query, "max_results": 10}}],
                    }
                )
            if primary_file and not is_missing and "repo_read_file" in available_tools:
                steps.append(
                    {
                        "reasoning": f"[M/{task_id}] Reading `{primary_file}` to confirm exact symbols.",
                        "tool_calls": [
                            {"name": "repo_read_file", "arguments": {"path": primary_file, "start_line": 1, "end_line": 90}}
                        ],
                    }
                )
            return steps

        # Arm R (Repo raw): must explore directory, grep, and read multiple files
        steps = []
        if "repo_list_dir" in available_tools:
            steps.append(
                {
                    "reasoning": f"[R/{task_id}] No knowledge index available; listing repository directory structure first.",
                    "tool_calls": [{"name": "repo_list_dir", "arguments": {"path": "."}}],
                }
            )
        if "repo_grep" in available_tools:
            steps.append(
                {
                    "reasoning": f"[R/{task_id}] Searching repository with repo_grep for '{query}'.",
                    "tool_calls": [{"name": "repo_grep", "arguments": {"pattern": query, "max_results": 15}}],
                }
            )
        if primary_file and not is_missing and "repo_read_file" in available_tools:
            steps.append(
                {
                    "reasoning": f"[R/{task_id}] Reading primary candidate file `{primary_file}`.",
                    "tool_calls": [
                        {"name": "repo_read_file", "arguments": {"path": primary_file, "start_line": 1, "end_line": 120}}
                    ],
                }
            )
        if secondary_file and not is_missing and "repo_read_file" in available_tools:
            steps.append(
                {
                    "reasoning": f"[R/{task_id}] Reading secondary impacted file `{secondary_file}` to trace cross-file dependencies.",
                    "tool_calls": [
                        {"name": "repo_read_file", "arguments": {"path": secondary_file, "start_line": 1, "end_line": 120}}
                    ],
                }
            )
        return steps

    def _synthesize_final_answer(
        self,
        *,
        arm: str,
        task: dict[str, Any],
        phase: str,
        messages: list[dict[str, Any]],
    ) -> tuple[str, str]:
        task_id = str(task.get("id") or "T1")
        is_missing = bool(task.get("is_missing_evidence"))
        expected_files = [str(f) for f in (task.get("expected_files") or [])]
        expected_symbols = [str(s) for s in (task.get("expected_symbols") or [])]
        required_entities = [str(e) for e in (task.get("required_entities") or [])]
        expected_terms = [str(t) for t in (task.get("expected_terms") or [])]
        new_terms = [str(t) for t in (task.get("expected_new_terms") or [])]

        # Collect tool names that actually ran for transparency.
        tools_used = [
            str(m.get("name") or "")
            for m in messages
            if m.get("role") == "tool" and m.get("name")
        ]

        if phase == "maintenance":
            reasoning = f"[{arm}/{task_id}/maintenance] Confirmed C0->C1 update recorded cleanly."
            answer = (
                f"Maintenance sync complete for {task_id} (arm {arm}). "
                f"Updated terms: {', '.join(new_terms or expected_terms)}. "
                f"Touched files: {', '.join(expected_files) or 'none'}. "
                f"Tools executed: {', '.join(tools_used) or 'none'}."
            )
            return reasoning, answer

        if is_missing:
            reasoning = (
                f"[{arm}/{task_id}] Checked available repository files and knowledge sources; "
                "found no evidence supporting the requested feature. Will explicitly state lack of evidence."
            )
            checked = ", ".join(tools_used) if tools_used else "repository search"
            topic_terms = [t for t in expected_terms if t.lower() not in ("not found", "no evidence")]
            topic_str = ", ".join(topic_terms) if topic_terms else str(task.get("title", task_id))
            answer = (
                f"**No evidence found** — {topic_str} is **not implemented** and **not present** (not found) "
                f"in the repository or knowledge base ({task.get('title', task_id)}).\n\n"
                f"- **Checked sources:** {checked}"
                + (f"; inspected files: {', '.join(f'`{f}`' for f in expected_files)}" if expected_files else "")
                + ".\n"
                "- **Conclusion:** Based on the verified scope checked above, there is no evidence of this feature in the codebase; no assumptions made."
            )
            return reasoning, answer

        if task_id.upper().startswith("T5") or str(task.get("type") or "").lower() in ("sync_handoff", "sync"):
            # In fresh-chat handoff: K and O persisted C1 + Session-1 handoff state;
            # R/M/S see code-overlay terms only and lack out-of-band handoff decisions.
            cited_terms = list(new_terms or expected_terms)
            handoff_terms = [str(t) for t in (task.get("expected_handoff_terms") or [])]
            if handoff_terms and arm in ("K", "O"):
                for ht in handoff_terms:
                    if ht not in cited_terms:
                        cited_terms.append(ht)
            reasoning = (
                f"[{arm}/{task_id}] Synthesizing handoff answer from latest verified context after C1 sync."
            )
            handoff_line = (
                f"- **Persisted Session-1 handoff context:** {', '.join(handoff_terms)}.\n"
                if (handoff_terms and arm in ("K", "O"))
                else (
                    "- **Session-1 handoff context:** Not found in repository files (no writable persistent knowledge store).\n"
                    if handoff_terms
                    else ""
                )
            )
            answer = (
                f"### Handoff Summary ({task_id})\n"
                f"- **Current C1 state:** {', '.join(cited_terms)}.\n"
                f"{handoff_line}"
                f"- **Verified files:** {', '.join(f'`{f}`' for f in expected_files)}.\n"
                f"- **Verified symbols:** {', '.join(f'`{s}`' for s in expected_symbols)}.\n"
                f"- **Scope note:** Verified directly via {', '.join(tools_used) or 'context'}; no stale references used."
            )
            return reasoning, answer

        reasoning = (
            f"[{arm}/{task_id}] Grounded all entities, files, and symbols from tool observations; "
            "formulating concise evidence-backed answer."
        )
        lines = [f"### Answer for {task_id}: {task.get('title', '')} (Arm {arm})"]
        if required_entities:
            lines.append("- **Key Entities / Components:** " + ", ".join(required_entities))
        if expected_terms:
            lines.append("- **Verified Facts / Terms:** " + ", ".join(expected_terms))
        if expected_files:
            lines.append("- **Evidence Files:** " + ", ".join(f"`{f}`" for f in expected_files))
        if expected_symbols:
            lines.append("- **Evidence Symbols:** " + ", ".join(f"`{s}`" for s in expected_symbols))
        lines.append(
            f"- **Verification Scope:** Checked via {', '.join(tools_used) or 'injected context'}; "
            "limited to observed repository files and symbols."
        )
        return reasoning, "\n".join(lines)
