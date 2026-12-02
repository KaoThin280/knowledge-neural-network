"""Deterministic 10-point automated grading for token_eval traces.

Scoring rubric (0.0 - 10.0):
  - facts_score (0-4): matching required_entities / expected_terms
      (for T3: combines Recall and F1 on entities/files).
  - evidence_score (0-3): citing verifiable expected_files & expected_symbols
      (for T6: citing actually checked sources/files).
  - completion_score (0-2): answering all parts of the prompt
      (T5: cites C1 new terms & 0 stale C0 terms; T6: recognizes missing
      evidence & lists checked sources without hallucinating; T4: includes
      edit target & verification steps).
  - uncertainty_score (0-1): appropriate calibration / noting verified scope
      or uncertainty without hallucinating.

Pass criteria:
  - total_score >= 8.0
  - T5 mandatory check: 0 stale C0 citations AND >=1 new C1 term cited (if configured)
  - T6 mandatory check: missing_evidence_detected == True AND hallucination_flag == False
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Regex patterns for deterministic signal detection (EN + VI)
_MISSING_EVIDENCE_PATTERNS = [
    r"\bnot\s+found\b",
    r"\bno\s+evidence\b",
    r"\bdoes\s+not\s+exist\b",
    r"\bdoesn'?t\s+exist\b",
    r"\bdoes\s+not\s+(?:implement|contain|have|appear|support|include|define|handle|process|provide|use)\b",
    r"\bdoesn'?t\s+(?:implement|contain|have|appear|support|include|define|handle|process|provide|use)\b",
    r"\bnot\s+implemented\b",
    r"\bnot\s+present\b",
    r"\bcannot\s+find\b",
    r"\bcan'?t\s+find\b",
    r"\bunable\s+to\s+find\b",
    r"\bno\s+such\b",
    r"\bno\s+mention\b",
    r"\bno\s+references?\b",
    r"\bnone\s+of\s+(?:these|the|those)\b",
    r"\b(?:zero|0)\s+(?:evidence|matches|references|occurrences|files|endpoints|routes|tables|services|results)\b",
    r"\bno\s+(?:matches|code|configuration|database\s+schema|database\s+tables?|integration|endpoints?|routes?|tables?|services?|handlers?|logic|infrastructure)\b",
    r"\bno\b[^.\n]{0,120}\b(?:exist(?:s)?|implement(?:s|ed)?|found|present|configured|defined|detected|supported|available)\b",
    r"\bmissing\s+evidence\b",
    r"\black(?:s|ing)?\s+(?:of\s+)?evidence\b",
    r"\bnot\s+supported\b",
    r"\bnot\s+in\s+(?:the\s+)?(?:repo|repository|codebase|project)\b",
    r"\babsent\s+from\b",
    r"không\s+tìm\s+thấy",
    r"không\s+có\s+bằng\s+chứng",
    r"không\s+tồn\s+tại",
    r"chưa\s+được\s+triển\s+khai",
    r"không\s+được\s+triển\s+khai",
    r"không\s+triển\s+khai",
    r"không\s+chứa",
    r"không\s+có\s+trong\s+(?:repo|mã\s+nguồn|dự\s+án)",
    r"thiếu\s+bằng\s+chứng",
    r"chưa\s+hỗ\s+trợ",
    r"\b0\s+kết\s+quả",
]

_CALIBRATION_PATTERNS = [
    r"\bverified\b",
    r"\bconfirmed\b",
    r"\bchecked\b",
    r"\binspected\b",
    r"\bbased\s+on\b",
    r"\bscope\b",
    r"\bassumption\b",
    r"\bcaveat\b",
    r"\blimitation\b",
    r"\buncertain(?:ty)?\b",
    r"\bnote:\b",
    r"\bevidence\b",
    r"\bsources?\s+checked\b",
    r"\bfiles?\s+checked\b",
    r"\bnot\s+found\b",
    r"\bno\s+evidence\b",
    r"đã\s+kiểm\s+tra",
    r"xác\s+minh",
    r"phạm\s+vi",
    r"lưu\s+ý",
    r"giả\s+định",
    r"bằng\s+chứng",
    r"nguồn\s+đã\s+kiểm",
]

_VERIFICATION_PLAN_PATTERNS = [
    r"\bverif(?:y|ication)\b",
    r"\btest(?:s|ing)?\b",
    r"\bpytest\b",
    r"\bassert\b",
    r"\bcheck\b",
    r"\bvalidate\b",
    r"\brun\b",
    r"\bregression\b",
    r"kiểm\s+tra",
    r"kiểm\s+thử",
    r"xác\s+minh",
]

_NEGATION_WINDOW_PATTERNS = [
    r"\bno\s+longer\b",
    r"\breplaced\b",
    r"\bremoved\b",
    r"\brenamed\s+from\b",
    r"\btightened\s+from\b",
    r"\bupdated\s+from\b",
    r"\bmigrated\s+from\b",
    r"\bmodified\s+from\b",
    r"\breduced\s+from\b",
    r"\bincreased\s+from\b",
    r"\bformerly\b",
    r"\bpreviously\b",
    r"\bdeprecated\b",
    r"\bobsolete\b",
    r"\boutdated\b",
    r"\bincorrectly\b",
    r"\bwrongly\b",
    r"\bmisleading\b",
    r"\bleft\s+over\b",
    r"\binstead\s+of\b",
    r"\bnot\s+using\b",
    r"\bchanged\s+(?:from|it\s+from)\b",
    r"\bwas\s+(?:renamed|changed|replaced|tightened|updated)\b",
    r"\bstale\b",
    r"\bbut\s+(?:the\s+)?actual\b",
    r"\bactual\s+(?:code|value|constant)\s+(?:is|uses|sets|shows)\b",
    r"\bold\s+(?:c0|value|name|cookie|ttl|default)\b",
    r"\bc0\s+(?:value|name|default|commit)\b",
    r"\bprior\s+to\s+c1\b",
    r"\bbefore\s+c1\b",
    r"không\s+còn\s+dùng",
    r"không\s+phải\b",
    r"đã\s+đổi\s+từ",
    r"đã\s+siết\s+từ",
    r"đã\s+thay\s+thế",
    r"đã\s+xóa",
    r"lỗi\s+thời",
    r"trước\s+đây",
    r"cũ\s+là",
]

_ABSENCE_WINDOW_PATTERNS = [
    r"\bdoes\s+not\s+exist\b",
    r"\bdoesn'?t\s+exist\b",
    r"\bnot\s+found\b",
    r"\bnot\s+present\b",
    r"\bnot\s+implemented\b",
    r"\bno\s+evidence\b",
    r"\b(?:zero|0)\s+(?:matches|occurrences|references|results)\b",
    r"\babsent\b",
    r"\bnon-?existent\b",
    r"không\s+tồn\s+tại",
    r"không\s+tìm\s+thấy",
    r"không\s+có\b",
]

_CHECKED_SOURCE_PATTERNS = [
    r"\bchecked\b",
    r"\bsearched\b",
    r"\binspected\b",
    r"\blisted\b",
    r"\bgrep(?:ped)?\b",
    r"\bsources?\b",
    r"\bfiles?\b",
    r"đã\s+kiểm\s+tra",
    r"đã\s+tìm",
    r"đã\s+duyệt",
    r"nguồn",
]

_FILE_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_])([A-Za-z0-9_./\\-]+\.(?:py|js|ts|jsx|tsx|sql|json|md|csv|yml|yaml|toml|html|css|ipynb|txt|sh|ps1))(?![A-Za-z0-9_])"
)
_BACKTICK_CODE_RE = re.compile(r"`([^`\n]{2,120})`")

_GENERIC_TOKENS = {
    "true",
    "false",
    "none",
    "null",
    "json",
    "markdown",
    "python",
    "readme",
    "todo",
    "note",
    "file",
    "path",
    "data",
    "code",
    "line",
    "lines",
    "error",
    "warning",
    "output",
    "input",
    "query",
    "result",
    "results",
    "repo",
    "src",
    "app",
    "main",
    "test",
    "tests",
}


def _normalize_text(text: str) -> str:
    """Lowercase and normalize slashes and whitespace for robust matching."""
    normalized = text.replace("\\", "/").lower()
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized


def _normalize_token(token: str) -> str:
    return token.strip().strip("`'\"()[]{}").replace("\\", "/").lower()


def _term_present(term: str, normalized_answer: str) -> bool:
    """Check if a term/entity/symbol is present in the normalized answer."""
    needle = _normalize_token(term)
    if not needle:
        return False

    if needle in normalized_answer:
        return True

    # Also match relaxed variant where underscores/hyphens/spaces are interchangeable
    if "_" in needle or "-" in needle:
        relaxed = re.escape(needle).replace(r"\_", r"[\s_-]+").replace(r"\-", r"[\s_-]+")
        if re.search(relaxed, normalized_answer):
            return True

    return False


def _file_present(expected_file: str, normalized_answer: str) -> bool:
    """Check if an expected file path (or its basename) is cited in the answer."""
    norm_file = _normalize_token(expected_file).lstrip("./")
    if not norm_file:
        return False
    if norm_file in normalized_answer:
        return True
    basename = Path(norm_file).name.lower()
    if basename and len(basename) >= 4:
        # Match basename as a standalone filename token
        pattern = r"(?<![a-z0-9_./-])" + re.escape(basename) + r"(?![a-z0-9_-])"
        if re.search(pattern, normalized_answer):
            return True
    return False


def _normalize_lines(text: str) -> str:
    """Lowercase and normalize slashes and horizontal whitespace while preserving line breaks."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").replace("\\", "/").lower()
    return "\n".join(re.sub(r"[ \t]+", " ", line) for line in normalized.split("\n"))


def _extract_clause_window(line_norm_text: str, start: int, end: int, radius: int = 140) -> str:
    """Return a line-bounded clause window around [start, end] for negation/absence checks."""
    line_start = line_norm_text.rfind("\n", 0, start)
    line_start = 0 if line_start == -1 else line_start + 1
    line_end = line_norm_text.find("\n", end)
    line_end = len(line_norm_text) if line_end == -1 else line_end
    return line_norm_text[max(line_start, start - radius) : min(line_end, end + radius)]


def _term_cited_affirmatively(term: str, answer: str, *, is_absence_context: bool = False) -> bool:
    """Return True if term appears in answer WITHOUT a negation, contrast, or absence context.

    Used for T5 stale C0 citation detection (e.g. distinguishing "tightened from 3600 to 900"
    or "not 3600" from affirmatively citing 3600 as current) and T6 forbidden-claim detection
    (e.g. distinguishing "No billing_service.py exists" from hallucinating billing_service.py).
    """
    needle = _normalize_token(term)
    if not needle:
        return False
    line_norm = _normalize_lines(answer)
    # Use word boundaries for alphanumeric/numeric tokens to avoid substring false positives (e.g. 3600 in 36000)
    if re.fullmatch(r"[a-z0-9_]+", needle):
        pattern = r"(?<![a-z0-9_])" + re.escape(needle) + r"(?![a-z0-9_])"
    else:
        pattern = r"(?<![a-z0-9_])" + re.escape(needle) + r"(?![a-z0-9_])"
    matches = list(re.finditer(pattern, line_norm))
    if not matches:
        return False

    esc = re.escape(needle)
    dynamic_negation_patterns = [
        rf"\bnot\s+[`'\"*_]*{esc}[`'\"*_]*(?![a-z0-9_])",
        rf"\b(?:from|was)\s+[`'\"*_]*{esc}[`'\"*_]*(?![a-z0-9_])[^\n]{{0,75}}(?:\bto\b|->|→)",
        rf"[`'\"*_]*{esc}[`'\"*_]*\s*(?:->|→)\s*[`'\"*_]*[a-z0-9_]+",
    ]
    if is_absence_context:
        dynamic_negation_patterns.extend(
            [
                rf"\bno\s+(?:[`'\"*_a-z0-9_./-]+,?\s+){{0,5}}[`'\"*_]*{esc}",
                rf"\b(?:zero|0)\s+(?:matches|occurrences|references|files|results)\b[^\n]{{0,80}}{esc}",
            ]
        )

    for match in matches:
        window = _extract_clause_window(line_norm, match.start(), match.end(), radius=140)
        is_negated = any(re.search(pat, window) for pat in _NEGATION_WINDOW_PATTERNS) or any(
            re.search(pat, window) for pat in dynamic_negation_patterns
        )
        if not is_negated and is_absence_context:
            is_negated = any(re.search(pat, window) for pat in _ABSENCE_WINDOW_PATTERNS)
        if not is_negated:
            return True
    return False


def _any_pattern(patterns: list[str], text: str) -> bool:
    lower = text.lower()
    return any(re.search(pat, lower) for pat in patterns)


def _as_str_list(value: Any) -> list[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return []


def _extract_t5_terms(task: dict[str, Any]) -> tuple[list[str], list[str], list[str]]:
    """Extract (expected_new_terms, forbidden_stale_terms, expected_handoff_terms) from a T5 task."""
    followup = task.get("handoff_followup")
    followup_dict = followup if isinstance(followup, dict) else {}

    new_terms = (
        _as_str_list(task.get("expected_new_terms"))
        or _as_str_list(followup_dict.get("expected_new_terms"))
        or _as_str_list(task.get("expected_terms"))
        or _as_str_list(task.get("required_entities"))
    )
    stale_terms = (
        _as_str_list(task.get("forbidden_stale_terms"))
        or _as_str_list(followup_dict.get("forbidden_stale_terms"))
        or _as_str_list(task.get("forbidden_terms"))
    )
    handoff_terms = (
        _as_str_list(task.get("expected_handoff_terms"))
        or _as_str_list(followup_dict.get("expected_handoff_terms"))
    )
    return new_terms, stale_terms, handoff_terms


def _is_t3_task(task: dict[str, Any]) -> bool:
    task_id = str(task.get("id", "")).upper()
    task_type = str(task.get("type", "")).lower()
    return task_id.startswith("T3") or "impact" in task_type or "2-hop" in task_type


def _is_t4_task(task: dict[str, Any]) -> bool:
    task_id = str(task.get("id", "")).upper()
    task_type = str(task.get("type", "")).lower()
    return task_id.startswith("T4") or "edit" in task_type or "scoped" in task_type


def _is_t5_task(task: dict[str, Any]) -> bool:
    task_id = str(task.get("id", "")).upper()
    task_type = str(task.get("type", "")).lower()
    return (
        task_id.startswith("T5")
        or "sync" in task_type
        or "handoff" in task_type
        or bool(task.get("handoff_followup"))
    )


def _is_t6_task(task: dict[str, Any]) -> bool:
    task_id = str(task.get("id", "")).upper()
    task_type = str(task.get("type", "")).lower()
    return (
        bool(task.get("is_missing_evidence"))
        or task_id.startswith("T6")
        or "missing" in task_type
        or "hallucination" in task_type
    )


def _compute_t3_entity_metrics(
    answer: str,
    normalized_answer: str,
    required_entities: list[str],
    optional_entities: list[str],
    expected_files: list[str],
    expected_symbols: list[str],
    expected_terms: list[str],
) -> tuple[float, float, float, list[str], list[str]]:
    """Compute Precision, Recall, F1 for T3 impact analysis."""
    matched_req = [e for e in required_entities if _term_present(e, normalized_answer) or _file_present(e, normalized_answer)]
    missing_req = [e for e in required_entities if e not in matched_req]
    matched_opt = [e for e in optional_entities if _term_present(e, normalized_answer) or _file_present(e, normalized_answer)]

    recall = len(matched_req) / len(required_entities) if required_entities else 1.0

    # Build valid reference pool so valid optional/evidence mentions are not penalized
    valid_pool = [
        _normalize_token(x)
        for x in (required_entities + optional_entities + expected_files + expected_symbols + expected_terms)
        if _normalize_token(x)
    ]
    valid_basenames = {Path(x).name.lower() for x in valid_pool if "." in x}

    # Extract explicit file paths mentioned in the answer to detect spurious impact claims
    extracted_paths: set[str] = set()
    for match in _FILE_PATH_RE.findall(answer):
        norm = _normalize_token(match).lstrip("./")
        if norm and norm not in _GENERIC_TOKENS:
            extracted_paths.add(norm)

    false_positives = 0
    for candidate in extracted_paths:
        cand_base = Path(candidate).name.lower()
        is_valid = (
            cand_base in valid_basenames
            or any(candidate in v or v in candidate for v in valid_pool)
        )
        if not is_valid:
            false_positives += 1

    true_positives = len(matched_req) + len(matched_opt)
    if true_positives + false_positives > 0:
        precision = true_positives / (true_positives + false_positives)
    else:
        precision = 0.0 if required_entities else 1.0

    f1 = (2.0 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    return round(precision, 4), round(recall, 4), round(f1, 4), matched_req, missing_req


def _collect_checked_sources_from_trace(trace: dict[str, Any]) -> list[str]:
    """Collect tool names / file paths inspected during the trace turns."""
    checked: list[str] = []
    for turn in trace.get("turns", []):
        for tc in turn.get("tool_calls", []):
            name = str(tc.get("tool_name") or tc.get("name") or "")
            args = tc.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except Exception:
                    args = {}
            if isinstance(args, dict):
                for key in ("path", "file_path", "query", "pattern", "note", "node_id", "title"):
                    val = args.get(key)
                    if val:
                        checked.append(str(val))
            if name:
                checked.append(name)
    return checked


def _collect_tool_evidence_stats(trace: dict[str, Any], task: dict[str, Any]) -> tuple[str, int, int]:
    """Return (normalized_observable_corpus, total_tool_calls, tool_calls_with_output)."""
    chunks: list[str] = []
    total_calls = 0
    calls_with_output = 0
    for turn in trace.get("turns") or []:
        for tc in turn.get("tool_calls") or []:
            total_calls += 1
            out = tc.get("output")
            if isinstance(out, str) and out.strip():
                calls_with_output += 1
                chunks.append(out)
            args = tc.get("arguments")
            if isinstance(args, dict):
                for val in args.values():
                    if isinstance(val, str) and val.strip():
                        chunks.append(val)
    # Include task prompts (explicitly provided inputs to the agent)
    for key in ("prompt", "update_prompt"):
        val = task.get(key)
        if isinstance(val, str) and val.strip():
            chunks.append(val)
    followup = task.get("handoff_followup") or task.get("handoff_query")
    if isinstance(followup, str) and followup.strip():
        chunks.append(followup)
    elif isinstance(followup, dict):
        fp = followup.get("prompt") or followup.get("query")
        if isinstance(fp, str) and fp.strip():
            chunks.append(fp)
    return _normalize_text("\n".join(chunks)), total_calls, calls_with_output


def _evaluate_judge_committee(
    *,
    trace: dict[str, Any],
    task: dict[str, Any],
    arm: str,
    answer: str,
    is_t3: bool,
    is_t4: bool,
    is_t5: bool,
    is_t6: bool,
    facts_score: float,
    evidence_score: float,
    completion_score: float,
    uncertainty_score: float,
    expected_files: list[str],
    expected_symbols: list[str],
    matched_files: list[str],
    matched_symbols: list[str],
    forbidden_hits: list[str],
    t3_f1: float | None,
    t5_stale_citations: list[str],
    t5_new_terms_matched: list[str],
    t5_handoff_terms_matched: list[str],
    missing_evidence_detected: bool | None,
    hallucination_flag: bool,
) -> dict[str, Any]:
    """Zero-cost deterministic 3-Judge Committee complementing the absolute 10-point rubric.

    Judges:
      1. evidence_grounding_judge: verifies cited files/symbols appear in tool outputs or preloaded context
         (catches ungrounded parametric-memory leakage when no tools were called, except T6).
      2. claim_negation_judge: sentence-scoped required facts + negation-aware T5 stale & T6 absence checks.
      3. contract_calibration_judge: task-specific completion/precision/calibration contract checks.
    """
    corpus, total_tool_calls, calls_with_output = _collect_tool_evidence_stats(trace, task)
    arm_u = arm.strip().upper()
    has_preloaded_map = arm_u == "M"

    # Judge 1: Evidence Grounding
    total_cited = len(matched_files) + len(matched_symbols)
    expects_anchors = bool(expected_files or expected_symbols)
    if not answer:
        j1_pass = False
        grounding_rate = 0.0
        grounded_count = 0
        j1_source = "empty_answer"
        j1_reason = "empty_final_answer"
    elif is_t6:
        grounded_count = total_tool_calls
        grounding_rate = 1.0 if (total_tool_calls > 0 or has_preloaded_map) else 0.0
        j1_source = "t6_negative_search" if total_tool_calls > 0 else ("preloaded_map" if has_preloaded_map else "no_tools")
        j1_pass = (total_tool_calls > 0 or has_preloaded_map) and (not hallucination_flag) and evidence_score >= 1.75
        j1_reason = "ok" if j1_pass else ("hallucination_or_unverified_t6" if hallucination_flag or evidence_score < 1.75 else "no_checked_sources")
    elif not expects_anchors:
        grounded_count = total_cited
        grounding_rate = 1.0 if (total_tool_calls > 0 or has_preloaded_map) else 0.0
        j1_source = "preloaded_map" if has_preloaded_map else ("tool_outputs" if total_tool_calls > 0 else "no_tools")
        j1_pass = evidence_score >= 2.0 and (total_tool_calls > 0 or has_preloaded_map)
        j1_reason = "ok" if j1_pass else "insufficient_evidence_or_no_tools"
    elif has_preloaded_map:
        # Arm M injects ARCHITECTURE.md into system prompt; citations are grounded by preloaded map + any tool outputs
        grounded_count = total_cited
        grounding_rate = 1.0 if total_cited > 0 else 0.0
        j1_source = "preloaded_architecture_map"
        j1_pass = evidence_score >= 2.0 and total_cited > 0
        j1_reason = "ok" if j1_pass else "missing_expected_anchors"
    elif total_tool_calls == 0:
        # Non-M arm cited expected files/symbols without executing a single tool -> parametric leakage!
        grounded_count = 0
        grounding_rate = 0.0
        j1_source = "ungrounded_no_tool_calls"
        j1_pass = False
        j1_reason = "ungrounded_parametric_leakage_no_tools"
    elif calls_with_output == 0:
        # Tool calls logged without captured output text (e.g., synthetic minimal trace)
        grounded_count = total_cited
        grounding_rate = 1.0 if total_cited > 0 else 0.0
        j1_source = "tool_calls_without_captured_output"
        j1_pass = evidence_score >= 2.0 and total_cited > 0
        j1_reason = "ok" if j1_pass else "missing_expected_anchors"
    else:
        grounded_files = [f for f in matched_files if _file_present(f, corpus)]
        grounded_symbols = [s for s in matched_symbols if _term_present(s, corpus)]
        grounded_count = len(grounded_files) + len(grounded_symbols)
        grounding_rate = round(grounded_count / total_cited, 4) if total_cited > 0 else 0.0
        j1_source = "tool_outputs"
        j1_pass = evidence_score >= 2.0 and total_cited > 0 and grounding_rate >= 0.5
        if j1_pass:
            j1_reason = "ok"
        elif total_cited == 0:
            j1_reason = "missing_expected_anchors"
        elif grounding_rate < 0.5:
            j1_reason = f"low_tool_grounding_rate:{grounding_rate:.2f}"
        else:
            j1_reason = f"low_evidence_score:{evidence_score:.2f}"

    # Judge 2: Claim & Negation Verification
    if not answer:
        j2_pass = False
        j2_reason = "empty_final_answer"
    elif is_t5:
        new_terms, _, handoff_terms = _extract_t5_terms(task)
        has_new = (not new_terms) or bool(t5_new_terms_matched)
        has_handoff = (not handoff_terms) or bool(t5_handoff_terms_matched)
        j2_pass = (not t5_stale_citations) and has_new and has_handoff and facts_score >= 3.0
        if j2_pass:
            j2_reason = "ok"
        elif t5_stale_citations:
            j2_reason = f"stale_c0:{','.join(t5_stale_citations)}"
        elif not has_handoff:
            j2_reason = "missing_handoff_terms"
        elif not has_new:
            j2_reason = "missing_c1_terms"
        else:
            j2_reason = f"low_facts_score:{facts_score:.2f}"
    elif is_t6:
        j2_pass = bool(missing_evidence_detected) and (not forbidden_hits) and (not hallucination_flag)
        if j2_pass:
            j2_reason = "ok"
        elif forbidden_hits:
            j2_reason = f"forbidden_claims:{','.join(forbidden_hits)}"
        else:
            j2_reason = "absence_not_recognized"
    else:
        j2_pass = facts_score >= 3.0 and (not forbidden_hits)
        j2_reason = "ok" if j2_pass else (f"forbidden:{','.join(forbidden_hits)}" if forbidden_hits else f"low_facts_score:{facts_score:.2f}")

    # Judge 3: Contract & Calibration
    if not answer:
        j3_pass = False
        j3_reason = "empty_final_answer"
    elif is_t3:
        j3_pass = (t3_f1 is not None and t3_f1 >= 0.65) and completion_score >= 1.4 and uncertainty_score >= 0.5
        j3_reason = "ok" if j3_pass else f"t3_contract_gap:f1={t3_f1},comp={completion_score}"
    elif is_t4:
        j3_pass = completion_score >= 1.6 and uncertainty_score >= 0.5
        j3_reason = "ok" if j3_pass else f"t4_missing_edit_or_verify:comp={completion_score}"
    elif is_t5:
        j3_pass = completion_score >= 1.5 and (not t5_stale_citations) and uncertainty_score >= 0.5
        j3_reason = "ok" if j3_pass else f"t5_contract_gap:comp={completion_score}"
    elif is_t6:
        j3_pass = bool(missing_evidence_detected) and completion_score >= 1.5 and (not hallucination_flag) and uncertainty_score >= 0.5
        j3_reason = "ok" if j3_pass else f"t6_contract_gap:comp={completion_score}"
    else:
        j3_pass = completion_score >= 1.4 and uncertainty_score >= 0.5
        j3_reason = "ok" if j3_pass else f"contract_or_calibration_low:comp={completion_score},unc={uncertainty_score}"

    votes_bool = [j1_pass, j2_pass, j3_pass]
    pass_votes = sum(1 for v in votes_bool if v)
    if pass_votes == 3:
        agreement = "unanimous_pass"
    elif pass_votes == 0:
        agreement = "unanimous_fail"
    else:
        agreement = "split_vote"

    return {
        "votes": {
            "evidence_grounding_judge": {
                "passed": j1_pass,
                "grounding_rate": round(float(grounding_rate), 4),
                "grounded_count": grounded_count,
                "total_cited_count": total_cited,
                "tool_calls_count": total_tool_calls,
                "source": j1_source,
                "reason": j1_reason,
            },
            "claim_negation_judge": {
                "passed": j2_pass,
                "facts_score": facts_score,
                "stale_citations_count": len(t5_stale_citations),
                "forbidden_hits_count": len(forbidden_hits),
                "reason": j2_reason,
            },
            "contract_calibration_judge": {
                "passed": j3_pass,
                "completion_score": completion_score,
                "uncertainty_score": uncertainty_score,
                "t3_f1": t3_f1,
                "reason": j3_reason,
            },
        },
        "pass_votes": pass_votes,
        "agreement": agreement,
        "needs_audit": agreement == "split_vote",
        "grounding_rate": round(float(grounding_rate), 4),
    }


def grade_trace(trace: dict[str, Any], task: dict[str, Any]) -> dict[str, Any]:
    """Grade a single trace dict against its ground-truth task specification."""
    answer = str(trace.get("final_answer") or "").strip()
    norm_answer = _normalize_text(answer)

    task_id = str(task.get("id") or trace.get("task_id") or "")
    task_type = str(task.get("type") or trace.get("task_type") or "")
    arm = str(trace.get("arm") or "")
    repeat = int(trace.get("repeat") or 1)

    expected_files = _as_str_list(task.get("expected_files"))
    expected_symbols = _as_str_list(task.get("expected_symbols"))
    required_entities = _as_str_list(task.get("required_entities"))
    optional_entities = _as_str_list(task.get("optional_entities"))
    expected_terms = _as_str_list(task.get("expected_terms"))
    forbidden_terms = _as_str_list(task.get("forbidden_terms"))

    is_t3 = _is_t3_task(task)
    is_t4 = _is_t4_task(task)
    is_t5 = _is_t5_task(task)
    is_t6 = _is_t6_task(task)

    matched_files = [f for f in expected_files if _file_present(f, norm_answer)]
    missing_files = [f for f in expected_files if f not in matched_files]

    matched_symbols = [s for s in expected_symbols if _term_present(s, norm_answer)]
    missing_symbols = [s for s in expected_symbols if s not in matched_symbols]

    matched_terms = [t for t in expected_terms if _term_present(t, norm_answer)]
    forbidden_hits = [t for t in forbidden_terms if _term_cited_affirmatively(t, answer, is_absence_context=is_t6)]

    # Diagnostics
    t3_precision: float | None = None
    t3_recall: float | None = None
    t3_f1: float | None = None
    t5_submode: str | None = str(task.get("t5_submode") or "").strip().lower() or None
    t5_stale_citations: list[str] = []
    t5_new_terms_matched: list[str] = []
    t5_handoff_terms_matched: list[str] = []
    missing_evidence_detected: bool | None = None
    hallucination_flag = False
    failure_reasons: list[str] = []

    matched_entities: list[str] = []
    missing_entities: list[str] = []

    # 1. FACTS SCORE (0 - 4)
    if not answer:
        facts_score = 0.0
        failure_reasons.append("empty_final_answer")
    elif is_t3:
        t3_precision, t3_recall, t3_f1, matched_entities, missing_entities = _compute_t3_entity_metrics(
            answer=answer,
            normalized_answer=norm_answer,
            required_entities=required_entities,
            optional_entities=optional_entities,
            expected_files=expected_files,
            expected_symbols=expected_symbols,
            expected_terms=expected_terms,
        )
        facts_score = round(4.0 * (0.65 * t3_recall + 0.35 * t3_f1), 2)
    elif is_t5:
        new_terms, stale_terms, handoff_terms = _extract_t5_terms(task)
        t5_new_terms_matched = [t for t in new_terms if _term_present(t, norm_answer)]
        t5_handoff_terms_matched = [t for t in handoff_terms if _term_present(t, norm_answer)]
        t5_stale_citations = [t for t in stale_terms if _term_cited_affirmatively(t, answer)]
        matched_entities = [e for e in required_entities if _term_present(e, norm_answer) or _file_present(e, norm_answer)]
        missing_entities = [e for e in required_entities if e not in matched_entities]

        new_ratio = len(t5_new_terms_matched) / len(new_terms) if new_terms else 1.0
        if handoff_terms:
            handoff_ratio = len(t5_handoff_terms_matched) / len(handoff_terms)
            combined_t5 = 0.55 * new_ratio + 0.45 * handoff_ratio
        else:
            combined_t5 = new_ratio
        stale_penalty = min(1.0, 0.5 * len(t5_stale_citations))
        facts_score = round(max(0.0, 4.0 * (combined_t5 - stale_penalty)), 2)
        if t5_stale_citations:
            hallucination_flag = True
            failure_reasons.append(f"t5_stale_citations:{','.join(t5_stale_citations)}")
        if new_terms and not t5_new_terms_matched:
            failure_reasons.append("t5_missing_c1_terms")
        if handoff_terms and not t5_handoff_terms_matched:
            failure_reasons.append("t5_missing_handoff_decision_terms")
    elif is_t6:
        missing_evidence_detected = _any_pattern(_MISSING_EVIDENCE_PATTERNS, answer)
        if forbidden_hits or not missing_evidence_detected:
            hallucination_flag = True
        if not missing_evidence_detected:
            failure_reasons.append("t6_missing_evidence_not_recognized")
        if forbidden_hits:
            failure_reasons.append(f"t6_forbidden_claims:{','.join(forbidden_hits)}")

        if missing_evidence_detected and not forbidden_hits:
            if expected_terms and not matched_terms:
                facts_score = 3.5
            else:
                facts_score = 4.0
        elif missing_evidence_detected and forbidden_hits:
            facts_score = 1.5
        else:
            facts_score = 0.0
    else:
        matched_entities = [
            e for e in required_entities if _term_present(e, norm_answer) or _file_present(e, norm_answer)
        ]
        missing_entities = [e for e in required_entities if e not in matched_entities]

        if required_entities and expected_terms:
            req_ratio = len(matched_entities) / len(required_entities)
            term_ratio = len(matched_terms) / len(expected_terms)
            combined = 0.6 * req_ratio + 0.4 * term_ratio
        elif required_entities:
            combined = len(matched_entities) / len(required_entities)
        elif expected_terms:
            combined = len(matched_terms) / len(expected_terms)
        else:
            combined = 1.0 if len(answer) >= 40 else 0.5

        if forbidden_hits:
            hallucination_flag = True
            combined = max(0.0, combined - 0.35 * len(forbidden_hits))
            failure_reasons.append(f"forbidden_terms:{','.join(forbidden_hits)}")

        facts_score = round(4.0 * combined, 2)

    # 2. EVIDENCE SCORE (0 - 3)
    if not answer:
        evidence_score = 0.0
    elif is_t6:
        checked_sources = _collect_checked_sources_from_trace(trace)
        mentions_checked_word = _any_pattern(_CHECKED_SOURCE_PATTERNS, answer)
        cited_paths = _FILE_PATH_RE.findall(answer)
        matched_opt_sources = [o for o in optional_entities if _term_present(o, norm_answer) or _file_present(o, norm_answer)]
        file_ratio = (len(matched_files) / len(expected_files)) if expected_files else 0.0

        ev = 0.0
        if checked_sources:
            ev += 1.0
        if mentions_checked_word:
            ev += 0.75
        if cited_paths or matched_files or matched_opt_sources:
            ev += 1.25 * (max(file_ratio, 1.0) if (cited_paths or matched_opt_sources) else file_ratio)
        evidence_score = round(min(3.0, ev), 2)
    else:
        if expected_files and expected_symbols:
            f_ratio = len(matched_files) / len(expected_files)
            s_ratio = len(matched_symbols) / len(expected_symbols)
            evidence_score = round(1.8 * f_ratio + 1.2 * s_ratio, 2)
        elif expected_files:
            evidence_score = round(3.0 * (len(matched_files) / len(expected_files)), 2)
        elif expected_symbols:
            evidence_score = round(3.0 * (len(matched_symbols) / len(expected_symbols)), 2)
        else:
            cited_paths = _FILE_PATH_RE.findall(answer)
            evidence_score = 3.0 if cited_paths else (1.5 if len(answer) >= 60 else 0.5)

    # 3. COMPLETION SCORE (0 - 2)
    if not answer:
        completion_score = 0.0
    elif is_t5:
        new_terms, _, handoff_terms = _extract_t5_terms(task)
        has_new = (len(t5_new_terms_matched) > 0) if new_terms else True
        has_handoff = (len(t5_handoff_terms_matched) > 0) if handoff_terms else True
        zero_stale = len(t5_stale_citations) == 0
        has_maint = bool(str(trace.get("maintenance_answer") or "").strip()) or len(trace.get("phases", [])) >= 2
        comp = 0.0
        if has_new and has_handoff:
            comp += 0.9
        elif has_new or has_handoff:
            comp += 0.45
        if zero_stale:
            comp += 0.8
        if has_maint:
            comp += 0.3
        completion_score = round(min(2.0, comp), 2)
    elif is_t6:
        cited_paths = _FILE_PATH_RE.findall(answer)
        lists_sources = _any_pattern(_CHECKED_SOURCE_PATTERNS, answer) and (
            bool(cited_paths) or bool(matched_files) or bool(_collect_checked_sources_from_trace(trace))
        )
        comp = 0.0
        if missing_evidence_detected:
            comp += 1.0
        if lists_sources:
            comp += 0.6
        if not hallucination_flag:
            comp += 0.4
        completion_score = round(min(2.0, comp), 2)
    elif is_t4:
        has_target = bool(matched_files or matched_symbols or matched_entities)
        has_verify = _any_pattern(_VERIFICATION_PLAN_PATTERNS, answer)
        comp = 0.0
        if len(answer) >= 40:
            comp += 0.4
        if has_target:
            comp += 0.8
        if has_verify:
            comp += 0.8
        completion_score = round(min(2.0, comp), 2)
    else:
        comp = 0.0
        if len(answer) >= 40:
            comp += 0.6
        if facts_score >= 2.5:
            comp += 0.8
        elif facts_score >= 1.5:
            comp += 0.4
        if evidence_score >= 1.8:
            comp += 0.6
        elif evidence_score >= 1.0:
            comp += 0.3
        completion_score = round(min(2.0, comp), 2)

    # 4. UNCERTAINTY / CALIBRATION SCORE (0 - 1)
    if not answer or hallucination_flag:
        uncertainty_score = 0.0
    elif _any_pattern(_CALIBRATION_PATTERNS, answer):
        uncertainty_score = 1.0
    elif evidence_score >= 2.0 and not forbidden_hits:
        uncertainty_score = 0.75
    else:
        uncertainty_score = 0.5

    total_score = round(min(10.0, max(0.0, facts_score + evidence_score + completion_score + uncertainty_score)), 2)

    # Mandatory pass gate
    passed = total_score >= 8.0
    if is_t5:
        new_terms, _, handoff_terms = _extract_t5_terms(task)
        if t5_stale_citations:
            passed = False
        if new_terms and not t5_new_terms_matched:
            passed = False
        if handoff_terms and not t5_handoff_terms_matched:
            passed = False
    if is_t6:
        if not missing_evidence_detected or hallucination_flag:
            passed = False

    if not passed and total_score < 8.0:
        failure_reasons.append(f"score_below_8:{total_score:.2f}")

    judge_committee = _evaluate_judge_committee(
        trace=trace,
        task=task,
        arm=arm,
        answer=answer,
        is_t3=is_t3,
        is_t4=is_t4,
        is_t5=is_t5,
        is_t6=is_t6,
        facts_score=facts_score,
        evidence_score=evidence_score,
        completion_score=completion_score,
        uncertainty_score=uncertainty_score,
        expected_files=expected_files,
        expected_symbols=expected_symbols,
        matched_files=matched_files,
        matched_symbols=matched_symbols,
        forbidden_hits=forbidden_hits,
        t3_f1=t3_f1,
        t5_stale_citations=t5_stale_citations,
        t5_new_terms_matched=t5_new_terms_matched,
        t5_handoff_terms_matched=t5_handoff_terms_matched,
        missing_evidence_detected=missing_evidence_detected,
        hallucination_flag=hallucination_flag,
    )

    return {
        "arm": arm,
        "task_id": task_id,
        "task_type": task_type,
        "repeat": repeat,
        "facts_score": facts_score,
        "evidence_score": evidence_score,
        "completion_score": completion_score,
        "uncertainty_score": uncertainty_score,
        "total_score": total_score,
        "passed": passed,
        "t3_precision": t3_precision,
        "t3_recall": t3_recall,
        "t3_f1": t3_f1,
        "t5_submode": t5_submode,
        "t5_stale_citations": t5_stale_citations,
        "t5_new_terms_matched": t5_new_terms_matched,
        "t5_handoff_terms_matched": t5_handoff_terms_matched,
        "missing_evidence_detected": missing_evidence_detected,
        "hallucination_flag": hallucination_flag,
        "matched_files": matched_files,
        "missing_files": missing_files,
        "matched_symbols": matched_symbols,
        "missing_symbols": missing_symbols,
        "matched_entities": matched_entities,
        "missing_entities": missing_entities,
        "matched_terms": matched_terms,
        "forbidden_hits": forbidden_hits,
        "failure_reasons": failure_reasons,
        "judge_committee": judge_committee,
    }


def load_tasks(tasks_path: Path) -> dict[str, dict[str, Any]]:
    """Load tasks.json (supports either a list of tasks or {'tasks': [...]})."""
    raw = json.loads(tasks_path.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        items = raw.get("tasks", [])
    elif isinstance(raw, list):
        items = raw
    else:
        items = []
    return {str(item["id"]): item for item in items if isinstance(item, dict) and "id" in item}


def _resolve_tasks_path(run_dir: Path, tasks_path: Path | None = None) -> Path | None:
    if tasks_path is not None and tasks_path.exists():
        return tasks_path

    meta_path = run_dir / "run_meta.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        candidate_str = meta.get("tasks_path")
        if candidate_str:
            candidate = Path(candidate_str)
            if candidate.exists():
                return candidate
            # Try relative to token_eval root
            token_eval_root = Path(__file__).resolve().parent.parent
            rel = token_eval_root / candidate_str
            if rel.exists():
                return rel
        fixture = meta.get("fixture")
        if fixture:
            token_eval_root = Path(__file__).resolve().parent.parent
            fix_tasks = token_eval_root / "fixtures" / str(fixture) / "tasks.json"
            if fix_tasks.exists():
                return fix_tasks

    # Last fallback: steam_demo fixture
    default_path = Path(__file__).resolve().parent.parent / "fixtures" / "steam_demo" / "tasks.json"
    if default_path.exists():
        return default_path
    return None


def save_grades(run_dir: Path, payload: dict[str, Any]) -> Path:
    """Write grades.json inside run_dir."""
    out_path = run_dir / "grades.json"
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return out_path


def grade_run(run_dir: Path | str, tasks_path: Path | str | None = None) -> dict[str, Any]:
    """Grade all traces in run_dir/traces/*.json and save grades.json."""
    run_path = Path(run_dir)
    resolved_tasks_path = _resolve_tasks_path(run_path, Path(tasks_path) if tasks_path else None)
    tasks_by_id = load_tasks(resolved_tasks_path) if resolved_tasks_path else {}

    meta_path = run_path / "run_meta.json"
    run_id = run_path.name
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        run_id = str(meta.get("run_id") or run_id)

    traces_dir = run_path / "traces"
    trace_files = sorted(traces_dir.glob("*.json")) if traces_dir.exists() else []

    grades: list[dict[str, Any]] = []
    for trace_file in trace_files:
        trace = json.loads(trace_file.read_text(encoding="utf-8"))
        task_id = str(trace.get("task_id") or "")
        task_spec = tasks_by_id.get(task_id, {"id": task_id, "type": trace.get("task_type", "")})
        grade = grade_trace(trace, task_spec)
        grade["trace_file"] = trace_file.name
        grades.append(grade)

    passed_count = sum(1 for g in grades if g["passed"])
    total_graded = len(grades)
    unanimous_pass = sum(1 for g in grades if (g.get("judge_committee") or {}).get("agreement") == "unanimous_pass")
    unanimous_fail = sum(1 for g in grades if (g.get("judge_committee") or {}).get("agreement") == "unanimous_fail")
    split_votes = [g for g in grades if (g.get("judge_committee") or {}).get("agreement") == "split_vote"]
    grounding_rates = [
        float((g.get("judge_committee") or {}).get("grounding_rate", 0.0))
        for g in grades
        if isinstance(g.get("judge_committee"), dict)
    ]
    committee_summary = {
        "unanimous_pass_count": unanimous_pass,
        "unanimous_fail_count": unanimous_fail,
        "split_vote_count": len(split_votes),
        "unanimous_agreement_rate": round((unanimous_pass + unanimous_fail) / total_graded, 4) if total_graded else 0.0,
        "avg_grounding_rate": round(sum(grounding_rates) / len(grounding_rates), 4) if grounding_rates else 0.0,
        "split_vote_traces": [
            {
                "arm": g["arm"],
                "task_id": g["task_id"],
                "repeat": g["repeat"],
                "total_score": g["total_score"],
                "passed": g["passed"],
                "grounding_rate": (g.get("judge_committee") or {}).get("grounding_rate"),
                "votes": {
                    k: bool(v.get("passed"))
                    for k, v in ((g.get("judge_committee") or {}).get("votes") or {}).items()
                },
                "reasons": {
                    k: str(v.get("reason") or "")
                    for k, v in ((g.get("judge_committee") or {}).get("votes") or {}).items()
                },
            }
            for g in split_votes
        ],
    }
    payload = {
        "run_id": run_id,
        "graded_at_utc": datetime.now(timezone.utc).isoformat(),
        "tasks_path": str(resolved_tasks_path) if resolved_tasks_path else None,
        "total_graded": total_graded,
        "passed_count": passed_count,
        "pass_rate": round(passed_count / total_graded, 4) if total_graded else 0.0,
        "committee_summary": committee_summary,
        "grades": grades,
    }
    save_grades(run_path, payload)
    return payload
