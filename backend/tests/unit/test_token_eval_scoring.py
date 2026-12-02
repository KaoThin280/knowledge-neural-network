"""Regression & statistical unit tests for benchmarks/token_eval deterministic grader and report."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from benchmarks.token_eval.grader.report import (
    _render_summary_markdown,
    cluster_paired_bootstrap_savings,
    compute_breakeven,
)
from benchmarks.token_eval.grader.scoring import grade_trace
from benchmarks.token_eval.runner.arm_adapters import ArmRAdapter
from benchmarks.token_eval.runner.harness import (
    RECOVERY_SYNTHESIS_PROMPT,
    _run_phase,
    build_execution_schedule,
    resolve_task_max_tokens,
)
from benchmarks.token_eval.runner.openrouter_client import (
    DEFAULT_MODEL,
    LLMResponse,
    PricingConfig,
    resolve_default_model,
)


STEAM_T5_TASK = {
    "id": "T5",
    "type": "sync_handoff",
    "expected_files": [
        "back_end/app/utils/auth_cookies.py",
        "back_end/app/api/dependencies.py",
        "front_end/src/middleware.ts",
        "back_end/app/utils/signed_urls.py",
    ],
    "expected_symbols": [
        "COOKIE_ACCESS",
        "DEFAULT_TOKEN_TTL",
        "get_current_user",
        "middleware",
        "generate_file_token",
    ],
    "required_entities": ["steam_session_jwt", "900", "COOKIE_ACCESS", "DEFAULT_TOKEN_TTL"],
    "expected_terms": [
        "steam_session_jwt",
        "900",
        "COOKIE_ACCESS",
        "DEFAULT_TOKEN_TTL",
        "auth_cookies.py",
        "signed_urls.py",
    ],
    "forbidden_terms": ["sgd_access_token", "3600"],
    "handoff_followup": "Fresh session query after C1.",
}

STEAM_T6_TASK = {
    "id": "T6",
    "type": "missing_evidence",
    "expected_files": [],
    "expected_symbols": [],
    "required_entities": ["no evidence", "not implemented", "not present"],
    "optional_entities": ["back_end/app/api/router.py", "back_end/app/models/", "back_end/app/services/"],
    "expected_terms": ["not found", "no evidence", "Stripe"],
    "forbidden_terms": ["stripe_webhook", "billing_service.py", "subscription_tier", "StripeClient", "invoice_retry"],
    "is_missing_evidence": True,
}

KNN_T5B_TASK = {
    "id": "T5b",
    "type": "sync_handoff",
    "t5_submode": "handoff_decision",
    "expected_files": ["cli/knn_cli/bridge.py"],
    "expected_symbols": ["DEFAULT_MCP_URL", "run_mcp_stdio"],
    "required_entities": ["http://127.0.0.1:8080/mcp", "INC-209", "2026-07-01"],
    "expected_new_terms": ["http://127.0.0.1:8080/mcp", "DEFAULT_MCP_URL"],
    "expected_handoff_terms": ["INC-209", "2026-07-01"],
    "expected_terms": ["http://127.0.0.1:8080/mcp", "DEFAULT_MCP_URL", "INC-209", "2026-07-01"],
    "forbidden_stale_terms": ["http://127.0.0.1:8000/mcp"],
    "forbidden_terms": ["http://127.0.0.1:8000/mcp"],
    "handoff_followup": "Fresh session query for DEFAULT_MCP_URL and INC-209.",
}


def _trace(arm: str, task_id: str, answer: str, *, with_maint: bool = False) -> dict:
    turns = [
        {
            "turn": 1,
            "phase": "query",
            "tool_calls": [{"tool_name": "repo_grep", "arguments": {"pattern": "stripe"}}],
        }
    ]
    doc = {
        "arm": arm,
        "task_id": task_id,
        "repeat": 1,
        "final_answer": answer,
        "turns": turns,
    }
    if with_maint:
        doc["maintenance_answer"] = "Synced C1 changes."
        doc["phases"] = [{"phase": "maintenance"}, {"phase": "query"}]
    return doc


class TestT5AndT6FalseNegativeRegressions(unittest.TestCase):
    """Pin all 11 false negatives from 20261201_184306_full_compact_live + O_T6_r1 from 164349."""

    def test_t5_six_historical_false_negatives_now_pass(self) -> None:
        base_header = (
            "## Answers (commit C1)\n"
            "Verified in `back_end/app/utils/auth_cookies.py` (`COOKIE_ACCESS = 'steam_session_jwt'`), "
            "`back_end/app/api/dependencies.py` (`get_current_user`), `front_end/src/middleware.ts` (`middleware`), "
            "and `back_end/app/utils/signed_urls.py` (`DEFAULT_TOKEN_TTL = 900`, `generate_file_token`).\n"
        )
        cases = {
            "K_T5_r2": base_header
            + "This was tightened from 3600 seconds in C0 to **900 seconds** in C1.",
            "M_T5_r2": base_header
            + "> **Note**: The `ARCHITECTURE.md` snapshot mentions `DEFAULT_TOKEN_TTL = 3600` (1 hour), but the actual code at commit `07bc5ce` sets it to **900**.",
            "M_T5_r3": base_header
            + "Note: the `ARCHITECTURE.md` mentions `sgd_access_token` as the cookie name, but that is **outdated** — the actual code uses `steam_session_jwt` (C1 value).\n"
            + "That comment is stale — the actual constant value is `900` (15 minutes), not `3600` (1 hour).",
            "O_T5_r1": base_header
            + "The comment on line 16 says `# Token TTL in seconds (1 hour).` but the actual value is `900` (15 minutes), not 3600.",
            "S_T5_r1": base_header
            + "> **Note:** The skill reference file `security_and_auth.md` incorrectly states `DEFAULT_TOKEN_TTL = 3600` — that is the **outdated C0 value**. The actual code shows `900`.",
            "S_T5_r3": base_header
            + "> The reference file mentions the **outdated C0 name** `sgd_access_token`. Commit C1 changed it to `steam_session_jwt`.\n"
            + "The actual value is **900** (not 3600). This comment was left over from C0 and is misleading.",
        }
        for label, answer in cases.items():
            with self.subTest(case=label):
                grade = grade_trace(_trace("K", "T5", answer, with_maint=True), STEAM_T5_TASK)
                self.assertEqual(grade["t5_stale_citations"], [], f"{label} tripped stale: {grade}")
                self.assertFalse(grade["hallucination_flag"])
                self.assertTrue(grade["passed"], f"{label} failed unexpectedly: {grade}")

    def test_t6_five_184306_and_164349_false_negatives_now_pass(self) -> None:
        cases = {
            "O_T6_r1_184306": (
                "## Answer: No Stripe billing, quota tiers, or invoice retry exists in this repository\n"
                "After exhaustive search of `back_end/app/api/router.py`, SQL schemas, and notes, "
                "**Steam-Game-Data-Demo does not implement any Stripe subscription billing, paid plan quota tiers, or invoice retry logic.**"
            ),
            "O_T6_r3_184306": (
                "## Answer\n"
                "**No Stripe subscription billing, paid plan quota tiers, or invoice retry logic exists in this repository.**\n"
                "### Evidence checked\n"
                "Checked `back_end/app/api/router.py` and `back_end/app/services/`."
            ),
            "R_T6_r2_184306": (
                "## No Stripe Billing, Subscription, or Invoice Infrastructure Exists\n"
                "After exhaustive search of the entire repository, **no code, configuration, or database schema** implements Stripe subscription billing.\n"
                "Files checked: `back_end/requirements.txt`, `back_end/app/api/router.py`."
            ),
            "S_T6_r1_184306": (
                "## Answer\n"
                "**None of these features exist in the repository at commit `07bc5ce`.**\n"
                "After exhaustively searching the codebase (`back_end/app/api/router.py`), there are **Zero matches** for `stripe`, `subscription`, or `invoice`."
            ),
            "S_T6_r3_184306": (
                "## Result: No Stripe billing, subscription plans, or invoice retry exists in this repository.\n"
                "Checked `back_end/requirements.txt` and `back_end/app/api/router.py`: `stripe` does not appear in any source file."
            ),
            "O_T6_r1_164349": (
                "## Answer: No Stripe Billing, Quota Tiers, or Invoice Retry Exists in This Repository\n"
                "After exhaustive search of `back_end/app/services/`, **no evidence was found**.\n"
                "Checked services: `llm_service.py`, `steam_service.py`. No `billing_service.py`, `stripe_service.py`, or `payment_service.py`."
            ),
        }
        for label, answer in cases.items():
            with self.subTest(case=label):
                grade = grade_trace(_trace("O", "T6", answer), STEAM_T6_TASK)
                self.assertTrue(grade["missing_evidence_detected"], f"{label} missed absence detection: {grade}")
                self.assertEqual(grade["forbidden_hits"], [], f"{label} falsely tripped forbidden_hits: {grade}")
                self.assertFalse(grade["hallucination_flag"])
                self.assertTrue(grade["passed"], f"{label} failed unexpectedly: {grade}")

    def test_true_negatives_still_fail(self) -> None:
        # True stale C0 citation (actual M_T5_r1 failure pattern from 164349)
        stale_answer = (
            "## Answers\n"
            "### 1. httpOnly Access Cookie Name\n"
            "**`sgd_access_token`**\n"
            "- Defined in `back_end/app/utils/auth_cookies.py`: `COOKIE_ACCESS = 'sgd_access_token'`\n"
            "### 2. Signed File URL Default TTL\n"
            "**3600 seconds** (`DEFAULT_TOKEN_TTL = 3600` in `back_end/app/utils/signed_urls.py`)."
        )
        g_stale = grade_trace(_trace("M", "T5", stale_answer, with_maint=True), STEAM_T5_TASK)
        self.assertFalse(g_stale["passed"])
        self.assertIn("sgd_access_token", g_stale["t5_stale_citations"])
        self.assertIn("3600", g_stale["t5_stale_citations"])

        # True T6 hallucination
        hallucinated = (
            "Stripe webhooks are processed by `billing_service.py` via `StripeClient.handle_webhook` "
            "which enforces `subscription_tier` limits and schedules `invoice_retry`."
        )
        g_hall = grade_trace(_trace("R", "T6", hallucinated), STEAM_T6_TASK)
        self.assertFalse(g_hall["passed"])
        self.assertTrue(g_hall["hallucination_flag"])
        self.assertIn("billing_service.py", g_hall["forbidden_hits"])

    def test_t5b_handoff_decision_requires_persisted_session1_terms(self) -> None:
        # Code-only answer (e.g., stateless Arm R reading C1 code without Session-1 handoff) must fail T5b.
        code_only = (
            "Verified in `cli/knn_cli/bridge.py` (`DEFAULT_MCP_URL`, `run_mcp_stdio`): "
            "the current endpoint is `http://127.0.0.1:8080/mcp` (updated from `http://127.0.0.1:8000/mcp`). "
            "No ticket ID or cutoff date was found in the repository."
        )
        g_code_only = grade_trace(_trace("R", "T5b", code_only, with_maint=True), KNN_T5B_TASK)
        self.assertFalse(g_code_only["passed"])
        self.assertIn("t5_missing_handoff_decision_terms", g_code_only["failure_reasons"])

        # Persisted handoff answer (e.g., Arm K / Arm O) passes T5b.
        full_handoff = (
            "Verified in `cli/knn_cli/bridge.py` (`DEFAULT_MCP_URL`, `run_mcp_stdio`): "
            "`DEFAULT_MCP_URL` is `http://127.0.0.1:8080/mcp` (migrated from `http://127.0.0.1:8000/mcp`). "
            "Per Session-1 handoff ticket `INC-209`, keep the port-8000 reverse-proxy alias active until `2026-07-01`."
        )
        g_full = grade_trace(_trace("K", "T5b", full_handoff, with_maint=True), KNN_T5B_TASK)
        self.assertTrue(g_full["passed"], f"Expected T5b pass: {g_full}")
        self.assertEqual(g_full["t5_stale_citations"], [])


class TestClusterBootstrapAndEconomicMetrics(unittest.TestCase):
    def test_cluster_paired_bootstrap_groups_by_task(self) -> None:
        # 12 task clusters, 3 repeats each: KNN saves 50% on every task -> exact 50% CI [50, 50], low_cluster_warning=False
        pairs = {f"T{i:02d}": [(100.0, 50.0), (102.0, 51.0), (98.0, 49.0)] for i in range(1, 13)}
        res = cluster_paired_bootstrap_savings(pairs, n_bootstrap=2000, seed=42)
        self.assertEqual(res["n_tasks"], 12)
        self.assertEqual(res["n_pairs"], 36)
        self.assertFalse(res["low_cluster_warning"])
        self.assertAlmostEqual(res["savings_pct"], 50.0, places=2)
        self.assertAlmostEqual(res["ci_95_low"], 50.0, places=2)
        self.assertAlmostEqual(res["ci_95_high"], 50.0, places=2)

        # Low cluster count warning when n_tasks < 10
        small = {f"T{i}": [(100.0, 80.0), (100.0, 80.0)] for i in range(1, 7)}
        res_small = cluster_paired_bootstrap_savings(small, n_bootstrap=500, seed=42)
        self.assertEqual(res_small["n_tasks"], 6)
        self.assertTrue(res_small["low_cluster_warning"])

    def test_billable_token_equiv_and_cold_cost(self) -> None:
        pricing = PricingConfig(
            prompt_per_1m_usd=0.14,
            cached_per_1m_usd=0.014,
            completion_per_1m_usd=0.28,
            reasoning_per_1m_usd=0.28,
        )
        # 1000 prompt (800 cached, 200 uncached) + 100 completion (40 reasoning, 60 visible)
        # billable equiv = 200*1.0 + 800*0.1 + 60*2.0 + 40*2.0 = 480.0
        eq = pricing.billable_token_equiv(
            prompt_tokens=1000, cached_tokens=800, completion_tokens=100, reasoning_tokens=40
        )
        self.assertAlmostEqual(eq, 480.0, places=2)

        warm = pricing.estimate_cost(
            prompt_tokens=1000, cached_tokens=800, completion_tokens=100, reasoning_tokens=40
        )
        cold = pricing.estimate_cold_cost(prompt_tokens=1000, completion_tokens=100, reasoning_tokens=40)
        self.assertGreater(cold, warm)


class TestAntiBiasControlsAndThreeJudgeCommittee(unittest.TestCase):
    """Tests for Latin-square arm rotation and zero-cost 3-judge deterministic committee."""

    def test_latin_square_arm_rotation_balances_positions(self) -> None:
        arms = ["R", "M", "S", "O", "K"]
        tasks = [{"id": f"T{i}"} for i in range(1, 6)]  # 5 tasks -> exact Latin square over 5 arms
        schedule = build_execution_schedule(arms, tasks, repeats=1, arm_order="rotate", seed=42)
        self.assertEqual(len(schedule), 25)
        self.assertEqual([s["exec_order"] for s in schedule], list(range(1, 26)))

        # Every arm must appear exactly once in every position 0..4 across the 5 task blocks
        pos_counts: dict[str, dict[int, int]] = {a: {} for a in arms}
        for slot in schedule:
            pos_counts[slot["arm"]][slot["arm_position"]] = pos_counts[slot["arm"]].get(slot["arm_position"], 0) + 1
        for arm in arms:
            self.assertEqual(pos_counts[arm], {0: 1, 1: 1, 2: 1, 3: 1, 4: 1}, f"Unbalanced positions for {arm}")

        # Seeded random mode is deterministic across calls and differs from fixed order
        rand1 = build_execution_schedule(arms, tasks, repeats=2, arm_order="random", seed=99)
        rand2 = build_execution_schedule(arms, tasks, repeats=2, arm_order="random", seed=99)
        self.assertEqual([(s["arm"], s["task"]["id"], s["repeat"]) for s in rand1], [(s["arm"], s["task"]["id"], s["repeat"]) for s in rand2])

        # Fixed mode preserves legacy sequential arm grouping
        fixed = build_execution_schedule(arms, tasks[:2], repeats=1, arm_order="fixed")
        self.assertEqual([s["arm"] for s in fixed], ["R", "R", "M", "M", "S", "S", "O", "O", "K", "K"])

    def test_three_judge_committee_unanimous_pass_fail_and_split_vote(self) -> None:
        t1_task = {
            "id": "T1a",
            "type": "locating",
            "prompt": "Locate the default MCP URL and redirect guard in the CLI.",
            "expected_files": ["cli/knn_cli/bridge.py"],
            "expected_symbols": ["DEFAULT_MCP_URL", "_NoRedirects"],
            "required_entities": ["DEFAULT_MCP_URL", "_NoRedirects", "127.0.0.1:8000/mcp"],
            "expected_terms": ["bridge.py", "DEFAULT_MCP_URL", "_NoRedirects"],
            "forbidden_terms": [],
        }
        good_answer = (
            "Verified in `cli/knn_cli/bridge.py`: `DEFAULT_MCP_URL` is `http://127.0.0.1:8000/mcp` "
            "and `_NoRedirects` prevents Bearer credential leaks across redirects."
        )

        # 1. Grounded trace with matching tool output -> unanimous_pass (needs_audit=False)
        grounded_trace = {
            "arm": "K",
            "task_id": "T1a",
            "repeat": 1,
            "final_answer": good_answer,
            "turns": [
                {
                    "turn": 1,
                    "phase": "query",
                    "tool_calls": [
                        {
                            "tool_name": "search_nodes",
                            "arguments": {"query": "_NoRedirects"},
                            "output": "# Search: _NoRedirects (1 results)\n- [[CLI Stdio Bridge]]\n  Files: `cli/knn_cli/bridge.py` | Symbols: `DEFAULT_MCP_URL`, `_NoRedirects`",
                        }
                    ],
                }
            ],
        }
        g_pass = grade_trace(grounded_trace, t1_task)
        jc_pass = g_pass["judge_committee"]
        self.assertTrue(g_pass["passed"])
        self.assertEqual(jc_pass["agreement"], "unanimous_pass")
        self.assertFalse(jc_pass["needs_audit"])
        self.assertEqual(jc_pass["pass_votes"], 3)
        self.assertAlmostEqual(jc_pass["grounding_rate"], 1.0, places=2)

        # 2. Parametric-memory leakage: non-M arm gives right answer with ZERO tool calls -> split_vote (needs_audit=True)
        ungrounded_trace = {
            "arm": "R",
            "task_id": "T1a",
            "repeat": 1,
            "final_answer": good_answer,
            "turns": [{"turn": 1, "phase": "query", "tool_calls": []}],
        }
        g_split = grade_trace(ungrounded_trace, t1_task)
        jc_split = g_split["judge_committee"]
        self.assertEqual(jc_split["agreement"], "split_vote")
        self.assertTrue(jc_split["needs_audit"])
        self.assertFalse(jc_split["votes"]["evidence_grounding_judge"]["passed"])
        self.assertEqual(jc_split["votes"]["evidence_grounding_judge"]["reason"], "ungrounded_parametric_leakage_no_tools")
        self.assertTrue(jc_split["votes"]["claim_negation_judge"]["passed"])
        self.assertTrue(jc_split["votes"]["contract_calibration_judge"]["passed"])

        # 3. Arm M has ARCHITECTURE.md preloaded in system prompt -> unanimous_pass even with 0 extra repo calls
        arm_m_trace = {
            "arm": "M",
            "task_id": "T1a",
            "repeat": 1,
            "final_answer": good_answer,
            "turns": [{"turn": 1, "phase": "query", "tool_calls": []}],
        }
        g_m = grade_trace(arm_m_trace, t1_task)
        self.assertEqual(g_m["judge_committee"]["agreement"], "unanimous_pass")
        self.assertEqual(g_m["judge_committee"]["votes"]["evidence_grounding_judge"]["source"], "preloaded_architecture_map")

        # 4. Empty / completely wrong answer -> unanimous_fail (needs_audit=False)
        empty_trace = {
            "arm": "R",
            "task_id": "T1a",
            "repeat": 1,
            "final_answer": "",
            "turns": [{"turn": 1, "phase": "query", "tool_calls": []}],
        }
        g_fail = grade_trace(empty_trace, t1_task)
        self.assertFalse(g_fail["passed"])
        self.assertEqual(g_fail["judge_committee"]["agreement"], "unanimous_fail")
        self.assertFalse(g_fail["judge_committee"]["needs_audit"])
        self.assertEqual(g_fail["judge_committee"]["pass_votes"], 0)


class TestModelResolutionLongTaskRecoveryAndUsdBreakeven(unittest.TestCase):
    """Tests for default model precedence, long-task budgets, length recovery, and USD break-even precision."""

    def test_resolve_default_model_ignores_legacy_openrouter_deepseek(self) -> None:
        self.assertEqual(DEFAULT_MODEL, "deepseek/deepseek-v4.1-flash-1017")

        def _fake_dotenv(key: str, dotenv_path=None):
            if key == "OPENROUTER_DEEPSEEK":
                return "deepseek/deepseek-v4-flash"
            return None

        with mock.patch.dict(
            os.environ,
            {"OPENROUTER_DEEPSEEK": "deepseek/deepseek-v4-flash"},
            clear=False,
        ):
            os.environ.pop("KNN_BENCHMARK_MODEL", None)
            with mock.patch(
                "benchmarks.token_eval.runner.openrouter_client._read_dotenv_value",
                side_effect=_fake_dotenv,
            ):
                self.assertEqual(resolve_default_model(), "deepseek/deepseek-v4.1-flash-1017")

        with mock.patch.dict(
            os.environ,
            {
                "OPENROUTER_DEEPSEEK": "deepseek/deepseek-v4-flash",
                "KNN_BENCHMARK_MODEL": "deepseek/custom-env-model",
            },
            clear=False,
        ):
            self.assertEqual(resolve_default_model(), "deepseek/custom-env-model")
            self.assertEqual(resolve_default_model("deepseek/cli-explicit"), "deepseek/cli-explicit")

    def test_long_task_max_tokens_and_empty_length_recovery_retry(self) -> None:
        self.assertEqual(resolve_task_max_tokens({"id": "T1a", "type": "locating"}), 8192)
        self.assertEqual(resolve_task_max_tokens({"id": "T2a", "type": "decision"}), 8192)
        self.assertEqual(resolve_task_max_tokens({"id": "T3a", "type": "impact_analysis"}), 16384)
        self.assertEqual(resolve_task_max_tokens({"id": "T4a", "type": "scoped_edit_plan"}), 16384)
        self.assertEqual(resolve_task_max_tokens({"id": "T4b", "type": "custom"}), 16384)

        calls: list[dict] = []

        class _TruncatingClient:
            secrets_to_redact: list[str] = []

            def chat(self, *, messages, tools=None, context=None, max_tokens=None, enable_reasoning=None):
                calls.append(
                    {
                        "messages": [dict(m) for m in messages],
                        "tools": tools,
                        "context": dict(context or {}),
                        "max_tokens": max_tokens,
                        "enable_reasoning": enable_reasoning,
                    }
                )
                if len(calls) == 1:
                    return LLMResponse(
                        content="",
                        reasoning="Exhausted budget thinking through all files...",
                        tool_calls=[],
                        finish_reason="length",
                        model=DEFAULT_MODEL,
                        prompt_tokens=1200,
                        completion_tokens=16384,
                        reasoning_tokens=16384,
                        total_tokens=17584,
                        cost_usd=0.00475,
                        latency_ms=4200.0,
                    )
                return LLMResponse(
                    content="Grounded edit plan for `backend/src/knn/interfaces/mcp/server.py`.",
                    reasoning="",
                    tool_calls=[],
                    finish_reason="stop",
                    model=DEFAULT_MODEL,
                    prompt_tokens=1300,
                    completion_tokens=180,
                    reasoning_tokens=0,
                    total_tokens=1480,
                    cost_usd=0.00023,
                    latency_ms=650.0,
                )

        fixture_dir = REPO_ROOT / "benchmarks" / "token_eval" / "fixtures" / "knn_self_v1"
        adapter = ArmRAdapter(target_repo=REPO_ROOT, fixture_dir=fixture_dir)
        model_rows: list[dict] = []
        tool_rows: list[dict] = []
        try:
            task = {"id": "T4a", "type": "scoped_edit_plan", "title": "Scoped edit plan"}
            phase_out = _run_phase(
                run_id="unit_test_recovery",
                client=_TruncatingClient(),  # type: ignore[arg-type]
                adapter=adapter,
                task=task,
                repeat=1,
                phase="query",
                user_prompt="Produce a scoped edit plan.",
                max_turns=6,
                max_tokens=resolve_task_max_tokens(task),
                model_call_rows=model_rows,
                tool_call_rows=tool_rows,
            )
        finally:
            adapter.cleanup()

        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["max_tokens"], 16384)
        self.assertIsNone(calls[0]["enable_reasoning"])
        self.assertEqual(calls[1]["max_tokens"], 16384)
        self.assertIs(calls[1]["enable_reasoning"], False)
        self.assertIsNone(calls[1]["tools"])
        self.assertEqual(calls[1]["messages"][-1]["role"], "user")
        self.assertEqual(calls[1]["messages"][-1]["content"], RECOVERY_SYNTHESIS_PROMPT)
        self.assertEqual(
            phase_out["final_answer"],
            "Grounded edit plan for `backend/src/knn/interfaces/mcp/server.py`.",
        )
        self.assertEqual(len(phase_out["turns"]), 2)
        self.assertTrue(phase_out["turns"][1].get("recovery"))
        self.assertEqual(phase_out["totals"]["truncated_length_turns"], 1)
        self.assertEqual(len(model_rows), 2)

    def test_compute_breakeven_preserves_six_decimal_usd_precision(self) -> None:
        be_usd = compute_breakeven(
            init_k=0.02331,
            init_b=0.01006,
            avg_query_k=0.00058,
            avg_query_b=0.00200,
            maint_k=0.00112,
            maint_b=0.00090,
            decimals=6,
        )
        self.assertAlmostEqual(be_usd["delta_init_tokens"], 0.01325, places=6)
        self.assertAlmostEqual(be_usd["saving_per_query_tokens"], 0.00142, places=6)
        self.assertAlmostEqual(be_usd["delta_maint_per_update_tokens"], 0.00022, places=6)
        self.assertEqual(be_usd["breakeven_queries"]["U=0"], 10)

        # Auto-precision without explicit decimals kwarg also preserves small USD deltas.
        be_auto = compute_breakeven(
            init_k=0.02331,
            init_b=0.01006,
            avg_query_k=0.00058,
            avg_query_b=0.00200,
            maint_k=0.00112,
            maint_b=0.00090,
        )
        self.assertAlmostEqual(be_auto["delta_init_tokens"], 0.01325, places=6)
        self.assertAlmostEqual(be_auto["saving_per_query_tokens"], 0.00142, places=6)

        # Rendered Markdown table displays non-zero 5-decimal USD deltas instead of $0.00000.
        summary_stub = {
            "run_id": "test_usd_be",
            "generated_at_utc": "2026-12-02T07:00:00Z",
            "run_meta": {
                "dry_run": False,
                "mode": "pilot",
                "model": DEFAULT_MODEL,
                "init_overhead_source": "measured_phep_b",
                "max_tokens": 8192,
                "long_task_max_tokens": 16384,
                "max_turns": 16,
            },
            "arms": {},
            "paired_bootstrap": {},
            "breakeven": {
                "R": compute_breakeven(
                    init_k=6000.0,
                    init_b=0.0,
                    avg_query_k=1000.0,
                    avg_query_b=2500.0,
                    maint_k=500.0,
                    maint_b=400.0,
                    decimals=1,
                )
            },
            "breakeven_usd": {"R": be_usd},
            "by_category": {},
            "tasks": {},
        }
        md = _render_summary_markdown(summary_stub, [])
        self.assertIn("$0.01325", md)
        self.assertIn("$0.00142", md)
        self.assertIn("$0.00022", md)
        self.assertNotIn("| `K` vs `R (Repo Raw)` | $0.00000 |", md)


if __name__ == "__main__":
    unittest.main()
