"""Phase B — Measured From-Scratch Setup Cost Tracker (R, M, S, O, K).

Measures real LLM token & USD cost to construct each arm's knowledge representation
starting from a raw repository (strictly read-only on --target-repo; zero disk mutations):

- Arm R: 0 tokens, $0.00 (no prebuilt knowledge layer).
- Arm M: LLM reads repo and synthesizes ARCHITECTURE.md.
- Arm S: LLM reads repo and synthesizes SKILL.md + references/*.md.
- Arm O: LLM reads repo and synthesizes Obsidian vault notes with [[wikilinks]].
- Arm K: Stage 1 runs deterministic `knn scan` (cli.knn_cli.bridge.scan_directory) at
  0 LLM tokens / $0.00 to build structural nodes, code anchors, and directed edges;
  Stage 2 (optional) runs a compact LLM enrichment pass for architectural briefs & rules.

Output JSON is directly consumable by `harness.py --init-overhead <path>` to compute
measured Break-Even Q*(U) in both tokens and Effective USD.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import fnmatch
import json
from pathlib import Path
import sys
import time
from typing import Any

_REPO_ROOT = str(Path(__file__).resolve().parents[3])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from benchmarks.token_eval.runner.arm_adapters import (
    DEFAULT_EXCLUDED_FILE_PATTERNS,
    DEFAULT_EXCLUDED_PREFIXES,
    REPO_TOOL_SCHEMAS,
    RepoToolBox,
)
from benchmarks.token_eval.runner.openrouter_client import (
    DEFAULT_MODEL,
    DEFAULT_PRICING,
    DryRunClient,
    OpenRouterClient,
    PricingConfig,
    estimate_tokens,
    estimate_tool_schema_tokens,
    redact_secrets,
    resolve_default_model,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_RESULTS_DIR = Path(__file__).resolve().parent.parent / "results"


def _run_knn_scan_zero_llm(target_repo: Path) -> tuple[dict[str, Any], float]:
    """Run deterministic stdlib `knn scan` (0 LLM tokens) and return (blueprint, elapsed_ms)."""
    cli_parent = str(REPO_ROOT)
    if cli_parent not in sys.path:
        sys.path.insert(0, cli_parent)
    from cli.knn_cli.bridge import scan_directory

    t0 = time.perf_counter()
    blueprint = scan_directory(target_repo)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return blueprint, elapsed_ms


def _is_benchmark_excluded_rel(rel_path: str) -> bool:
    norm = str(rel_path or "").replace("\\", "/").strip("/").lower()
    if not norm:
        return False
    for prefix in DEFAULT_EXCLUDED_PREFIXES:
        p_low = prefix.replace("\\", "/").strip("/").lower()
        if norm == p_low or norm.startswith(p_low + "/"):
            return True
    name_low = Path(norm).name.lower()
    for pat in DEFAULT_EXCLUDED_FILE_PATTERNS:
        if fnmatch.fnmatch(name_low, pat.lower()):
            return True
    return False


def build_compact_scan_summary(blueprint: dict[str, Any], *, max_tokens: int = 1500) -> str:
    """Build a bounded L0 Markdown summary (<= max_tokens) of zero-LLM `knn scan` output.

    Includes repository stats, nodes grouped by category (with file counts + top symbols),
    and a compact edge-type + top-hub summary while excluding benchmark evaluation files.
    """
    budget = max(250, int(max_tokens))
    raw_nodes = [n for n in (blueprint.get("nodes") or []) if isinstance(n, dict)]
    raw_edges = [e for e in (blueprint.get("edges") or []) if isinstance(e, dict)]

    # Filter out nodes whose files belong exclusively to excluded benchmark directories/tests.
    kept_nodes: list[dict[str, Any]] = []
    kept_refs: set[str] = set()
    ref_to_name: dict[str, str] = {}
    tracked_files: set[str] = set()

    for node in raw_nodes:
        meta = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}
        orig_files = [str(f) for f in (meta.get("files") or []) if str(f).strip()]
        clean_files = [f for f in orig_files if not _is_benchmark_excluded_rel(f)]
        if orig_files and not clean_files:
            continue
        name = str(node.get("name") or "").strip()
        if not name:
            continue
        ref = str(node.get("ref") or name)
        kept_refs.add(ref)
        ref_to_name[ref] = name
        tracked_files.update(clean_files)
        kept_nodes.append(
            {
                "ref": ref,
                "name": name,
                "category": str((node.get("categories") or ["Module"])[0] or "Module"),
                "file_count": len(clean_files),
                "symbols": [
                    str(s).strip()
                    for s in (meta.get("symbols") or [])
                    if isinstance(s, str) and 1 <= len(s.strip()) <= 40
                ],
            }
        )

    in_deg: Counter[str] = Counter()
    out_deg: Counter[str] = Counter()
    neighbors: dict[str, list[str]] = defaultdict(list)
    rel_counts: Counter[str] = Counter()
    valid_edges = 0

    for edge in raw_edges:
        src = str(edge.get("from") or edge.get("source") or edge.get("source_ref") or "")
        dst = str(edge.get("to") or edge.get("target") or edge.get("target_ref") or "")
        if src in kept_refs and dst in kept_refs and src != dst:
            valid_edges += 1
            out_deg[src] += 1
            in_deg[dst] += 1
            rel = str(edge.get("relation_type") or edge.get("relation") or "depends_on")
            rel_counts[rel] += 1
            dst_name = ref_to_name[dst]
            if dst_name not in neighbors[src]:
                neighbors[src].append(dst_name)

    project_name = str(blueprint.get("project_name") or "Project")
    tech_stack = ", ".join(str(x) for x in (blueprint.get("tech_stack") or [])[:8]) or "unknown"
    commit_sha = str(blueprint.get("last_synced_commit") or "")
    commit_bit = f" | Commit: `{commit_sha[:12]}`" if commit_sha else ""

    header_lines = [
        f"# Zero-LLM Scan Summary (L0): {project_name}",
        (
            f"- **Stats:** Stack: {tech_stack} | Nodes: {len(kept_nodes)} | "
            f"Edges: {valid_edges} | Tracked Files: {len(tracked_files)}{commit_bit} (0 LLM tokens)"
        ),
    ]

    # Edge & Hub Summary first so it is never cut off before long node lists.
    hub_lines: list[str] = []
    if rel_counts or kept_nodes:
        hub_lines.append("")
        hub_lines.append("## Structural Hubs & Edge Summary")
        if rel_counts:
            rel_str = ", ".join(f"`{rel}` ({cnt})" for rel, cnt in rel_counts.most_common(6))
            hub_lines.append(f"- **Edge types:** {rel_str}")
        ranked_hubs = sorted(
            kept_nodes,
            key=lambda n: (-(in_deg[n["ref"]] + out_deg[n["ref"]]), -n["file_count"], n["name"].lower()),
        )[:8]
        for h in ranked_hubs:
            ref = h["ref"]
            deg = in_deg[ref] + out_deg[ref]
            if deg == 0 and valid_edges > 0:
                continue
            top_nbs = neighbors.get(ref, [])[:3]
            nb_bit = f" -> {', '.join(top_nbs)}" if top_nbs else ""
            hub_lines.append(f"- **{h['name']}** (in={in_deg[ref]}, out={out_deg[ref]}, files={h['file_count']}){nb_bit}")

    # Nodes grouped by category with file counts + top symbols.
    cat_lines: list[str] = ["", "## Scanned Nodes by Category"]
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for n in kept_nodes:
        grouped[n["category"]].append(n)

    for cat in sorted(grouped.keys()):
        items = sorted(
            grouped[cat],
            key=lambda n: (-(in_deg[n["ref"]] + out_deg[n["ref"]]), -n["file_count"], n["name"].lower()),
        )
        cat_lines.append(f"### {cat} ({len(items)})")
        for n in items:
            deg = in_deg[n["ref"]] + out_deg[n["ref"]]
            top_syms = n["symbols"][:3]
            sym_bit = f" | syms: {', '.join(f'`{s}`' for s in top_syms)}" if top_syms else ""
            cat_lines.append(f"- `{n['name']}` ({n['file_count']}f, {deg}e){sym_bit}")

    all_lines = [*header_lines, *hub_lines, *cat_lines]
    # Enforce strict <= budget token ceiling using estimate_tokens().
    out_lines: list[str] = []
    trunc_note = f"... (trimmed to stay within <= {budget}-token L0 budget)"
    reserve = estimate_tokens(trunc_note) + 8
    truncated = False
    for line in all_lines:
        candidate = "\n".join([*out_lines, line])
        if estimate_tokens(candidate) > budget - reserve:
            truncated = True
            break
        out_lines.append(line)
    if truncated:
        out_lines.append(trunc_note)
    return "\n".join(out_lines)


def _build_setup_prompt(arm: str, *, repo_name: str, scan_summary: str = "") -> str:
    if arm == "M":
        return (
            f"Inspect the repository `{repo_name}` using `repo_list_dir`, `repo_grep`, and `repo_read_file`, "
            "then synthesize a grounded `ARCHITECTURE.md` covering core modules, data models, API/MCP contracts, "
            "key architectural rules/decisions, and exact relative file paths and symbol names."
        )
    if arm == "S":
        return (
            f"Inspect the repository `{repo_name}` using repo tools, then synthesize a progressive Skill package: "
            "a compact `SKILL.md` frontmatter/index plus 3–5 modular Markdown reference sections "
            "(architecture, data/storage, security/auth, interfaces, workflows) with exact file paths and symbols."
        )
    if arm == "O":
        return (
            f"Inspect the repository `{repo_name}` using repo tools, then synthesize an Obsidian Markdown vault "
            "consisting of an `INDEX.md` MOC and interlinked subsystem notes using `[[wikilinks]]`, citing exact "
            "relative file paths and symbols."
        )
    if arm == "K":
        return (
            f"Stage 1 (`knn scan`, 0 LLM tokens) already indexed all structural modules, file/symbol anchors, "
            f"and code dependency edges for `{repo_name}`:\n\n{scan_summary}\n\n"
            "Stage 2 (compact enrichment): Do NOT re-scan every file already indexed above. "
            "Read only 2–4 high-level docs or core entry files if needed, then output a concise JSON delta for "
            "`sync_project_delta` containing architectural briefs for key hubs, cross-cutting decision/rule nodes, "
            "and any missing high-level semantic edges."
        )
    raise ValueError(f"Unsupported setup arm: {arm}")


def _run_llm_setup_loop(
    *,
    arm: str,
    target_repo: Path,
    client: OpenRouterClient | DryRunClient,
    user_prompt: str,
    max_turns: int,
    pricing: PricingConfig,
) -> dict[str, Any]:
    """Run a bounded read-only repo exploration + artifact synthesis loop and measure exact tokens & USD."""
    toolbox = RepoToolBox(target_repo)
    secrets = client.secrets_to_redact
    system_prompt = (
        "You are an expert software architect generating a grounded repository knowledge representation.\n"
        "Use only the read-only repository tools (`repo_list_dir`, `repo_grep`, `repo_read_file`) to inspect files, "
        "and cite exact verified relative file paths and symbol names."
    )
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    synthetic_task = {
        "id": f"SETUP_{arm}",
        "type": "setup",
        "title": f"From-scratch knowledge generation ({arm})",
        "expected_files": [],
        "expected_symbols": [],
        "required_entities": [target_repo.name],
        "expected_terms": [target_repo.name],
    }

    prompt_tokens = 0
    cached_tokens = 0
    tool_schema_tokens = 0
    completion_tokens = 0
    reasoning_tokens = 0
    total_tokens = 0
    cost_usd = 0.0
    latency_ms = 0.0
    turns = 0
    final_output = ""

    for turn in range(1, max_turns + 1):
        turns = turn
        is_last = turn == max_turns
        active_tools = None if is_last else REPO_TOOL_SCHEMAS
        if is_last and turn > 1:
            messages.append(
                {
                    "role": "user",
                    "content": "FINAL TURN — NO TOOLS AVAILABLE. Output the complete synthesized artifact now.",
                }
            )

        resp = client.chat(
            messages=messages,
            tools=active_tools,
            context={"arm": arm, "task": synthetic_task, "phase": "setup", "turn": turn, "repeat": 1},
        )
        prompt_tokens += resp.prompt_tokens
        cached_tokens += resp.cached_tokens
        tool_schema_tokens += resp.tool_schema_tokens
        completion_tokens += resp.completion_tokens
        reasoning_tokens += resp.reasoning_tokens
        total_tokens += resp.total_tokens
        cost_usd += resp.cost_usd
        latency_ms += resp.latency_ms

        content_clean = redact_secrets(resp.content, secrets)
        if resp.tool_calls and not is_last:
            messages.append(
                {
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
            )
            for tc in resp.tool_calls:
                try:
                    out = toolbox.call(tc.name, tc.arguments)
                except Exception as exc:
                    out = f"Tool error ({tc.name}): {exc}"
                out = redact_secrets(out, secrets)
                if len(out) > 20000:
                    out = out[:20000] + "\n... [truncated]"
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "name": tc.name,
                        "content": out,
                    }
                )
        else:
            final_output = content_clean
            break

    return {
        "turns": turns,
        "prompt_tokens": prompt_tokens,
        "cached_tokens": cached_tokens,
        "tool_schema_tokens": tool_schema_tokens,
        "completion_tokens": completion_tokens,
        "reasoning_tokens": reasoning_tokens,
        "total_tokens": total_tokens,
        "billable_token_equiv": pricing.billable_token_equiv(
            prompt_tokens=prompt_tokens,
            cached_tokens=cached_tokens,
            completion_tokens=completion_tokens,
            reasoning_tokens=reasoning_tokens,
        ),
        "cost_usd": round(cost_usd, 8),
        "cold_cost_usd": pricing.estimate_cold_cost(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            reasoning_tokens=reasoning_tokens,
        ),
        "latency_ms": round(latency_ms, 2),
        "output_artifact_tokens": estimate_tokens(final_output),
        "tool_schema_tokens_per_turn": estimate_tool_schema_tokens(REPO_TOOL_SCHEMAS),
    }


def measure_setup_costs(
    *,
    target_repo: Path,
    arms: list[str],
    model: str | None = None,
    dry_run: bool = False,
    skip_k_enrichment: bool = False,
    max_turns: int = 12,
    max_tokens: int = 8192,
    pricing: PricingConfig = DEFAULT_PRICING,
    output_path: Path | None = None,
) -> dict[str, Any]:
    """Measure Phase B from-scratch setup cost across requested arms and save JSON."""
    repo = target_repo.resolve()
    if not repo.is_dir():
        raise FileNotFoundError(f"Target repository not found: {repo}")

    resolved_model = resolve_default_model(model)
    client: OpenRouterClient | DryRunClient
    if dry_run:
        client = DryRunClient(model=resolved_model, pricing=pricing)
    else:
        client = OpenRouterClient(
            model=resolved_model,
            pricing=pricing,
            max_tokens=max_tokens,
            enable_reasoning=True,
            reasoning_effort="medium",
        )

    arms_results: dict[str, dict[str, Any]] = {}
    for arm in arms:
        arm_u = arm.strip().upper()
        if arm_u == "R":
            arms_results["R"] = {
                "method": "none",
                "scan_llm_tokens": 0,
                "enrichment_llm_tokens": 0,
                "total_init_tokens": 0,
                "total_init_cost_usd": 0.0,
                "output_artifact_tokens": 0,
            }
            continue

        if arm_u == "K":
            blueprint, scan_ms = _run_knn_scan_zero_llm(repo)
            nodes = blueprint.get("nodes") or []
            edges = blueprint.get("edges") or []
            scan_artifact_tokens = estimate_tokens(json.dumps(blueprint, ensure_ascii=False))
            scan_summary = build_compact_scan_summary(blueprint, max_tokens=1500)
            stage2_prompt = _build_setup_prompt("K", repo_name=repo.name, scan_summary=scan_summary)
            scan_summary_tokens = estimate_tokens(scan_summary)
            stage2_prompt_tokens = estimate_tokens(stage2_prompt)

            if skip_k_enrichment:
                arms_results["K"] = {
                    "method": "knn_scan_only",
                    "scan_nodes": len(nodes),
                    "scan_edges": len(edges),
                    "scan_latency_ms": scan_ms,
                    "scan_llm_tokens": 0,
                    "scan_summary_tokens": scan_summary_tokens,
                    "stage2_prompt_tokens": stage2_prompt_tokens,
                    "enrichment_llm_tokens": 0,
                    "total_init_tokens": 0,
                    "total_init_cost_usd": 0.0,
                    "output_artifact_tokens": scan_artifact_tokens,
                }
            else:
                enrich = _run_llm_setup_loop(
                    arm="K",
                    target_repo=repo,
                    client=client,
                    user_prompt=stage2_prompt,
                    max_turns=max_turns,
                    pricing=pricing,
                )
                arms_results["K"] = {
                    "method": "knn_scan_plus_llm_enrichment",
                    "scan_nodes": len(nodes),
                    "scan_edges": len(edges),
                    "scan_latency_ms": scan_ms,
                    "scan_llm_tokens": 0,
                    "scan_summary_tokens": scan_summary_tokens,
                    "stage2_prompt_tokens": stage2_prompt_tokens,
                    "enrichment_llm_tokens": enrich["total_tokens"],
                    "enrichment_cost_usd": enrich["cost_usd"],
                    "total_init_tokens": enrich["total_tokens"],
                    "total_init_cost_usd": enrich["cost_usd"],
                    "output_artifact_tokens": scan_artifact_tokens + enrich["output_artifact_tokens"],
                    "llm_details": enrich,
                }
            continue

        if arm_u in ("M", "S", "O"):
            res = _run_llm_setup_loop(
                arm=arm_u,
                target_repo=repo,
                client=client,
                user_prompt=_build_setup_prompt(arm_u, repo_name=repo.name),
                max_turns=max_turns,
                pricing=pricing,
            )
            arms_results[arm_u] = {
                "method": "llm_from_scratch",
                "scan_llm_tokens": 0,
                "enrichment_llm_tokens": res["total_tokens"],
                "total_init_tokens": res["total_tokens"],
                "total_init_cost_usd": res["cost_usd"],
                "output_artifact_tokens": res["output_artifact_tokens"],
                "llm_details": res,
            }
            continue

        raise ValueError(f"Unsupported arm '{arm_u}'. Expected subset of R,M,S,O,K.")

    ts = datetime.now(timezone.utc)
    payload = {
        "schema_version": "1.0",
        "protocol": "phep_b_from_scratch_setup",
        "timestamp_utc": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dry_run": dry_run,
        "model": resolved_model,
        "target_repo": str(repo),
        "pricing": pricing.to_dict(),
        "arms": arms_results,
    }

    if output_path is None:
        DEFAULT_RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        suffix = "dryrun" if dry_run else "live"
        output_path = DEFAULT_RESULTS_DIR / f"init_overhead_{ts.strftime('%Y%m%d_%H%M%S')}_{suffix}.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    payload["output_path"] = str(output_path)
    return payload


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Phase B: Measure from-scratch setup tokens & USD per arm (R,M,S,O,K).")
    p.add_argument("--target-repo", required=True, help="Path to raw target repository (strictly read-only).")
    p.add_argument("--arms", default="R,M,S,O,K", help="Comma-separated arms to measure.")
    p.add_argument("--model", default=None, help=f"OpenRouter model ID (default: {DEFAULT_MODEL}).")
    p.add_argument("--dry-run", action="store_true", help="Run real zero-LLM `knn scan` + deterministic DryRunClient ($0).")
    p.add_argument(
        "--skip-k-enrichment",
        action="store_true",
        help="Measure Arm K using pure zero-LLM `knn scan` without Stage-2 LLM enrichment.",
    )
    p.add_argument("--max-turns", type=int, default=12)
    p.add_argument("--max-tokens", type=int, default=8192)
    p.add_argument("--output", type=Path, default=None, help="Output path for init_overhead.json.")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    arms = [a.strip().upper() for a in args.arms.split(",") if a.strip()]
    res = measure_setup_costs(
        target_repo=Path(args.target_repo),
        arms=arms,
        model=args.model,
        dry_run=args.dry_run,
        skip_k_enrichment=args.skip_k_enrichment,
        max_turns=max(2, args.max_turns),
        max_tokens=max(512, args.max_tokens),
        output_path=args.output,
    )
    print(f"Phase B setup cost saved to: {res['output_path']}")
    for arm, info in res["arms"].items():
        print(
            f"  Arm {arm}: method={info['method']} init_tokens={info['total_init_tokens']:,} "
            f"init_usd=${info['total_init_cost_usd']:.5f} artifact_tok={info['output_artifact_tokens']:,}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
