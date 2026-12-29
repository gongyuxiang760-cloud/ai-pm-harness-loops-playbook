import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness_loops.eval_gate import evaluate_predictions, load_jsonl
from harness_loops.gate import (
    Evidence,
    ResultPack,
    ToolRegistry,
    ToolSpec,
    run_react_loop,
    validate_result_pack,
)


class ResultPackTests(unittest.TestCase):
    def test_valid_pack_passes(self):
        pack = ResultPack(
            conclusion="通过",
            evidence=[Evidence("POL-01", "单笔超过 10 万元需二级审批")],
            blocks=[{"type": "conclusion", "text": "通过"}],
            confidence=0.9,
        )
        self.assertEqual(validate_result_pack(pack).decision, "PASS")

    def test_missing_evidence_gets_one_retry(self):
        pack = ResultPack(conclusion="通过", evidence=[], confidence=0.9)
        res = validate_result_pack(pack)
        self.assertEqual(res.decision, "RETRY_ONCE")
        self.assertIn("insufficient_evidence", res.failure_types)

    def test_low_confidence_goes_to_human(self):
        pack = ResultPack(
            conclusion="通过",
            evidence=[Evidence("POL-01", "条款原文")],
            confidence=0.4,
        )
        self.assertEqual(validate_result_pack(pack).decision, "HUMAN_REVIEW")

    def test_action_block_requires_human_confirm(self):
        pack = ResultPack(
            conclusion="建议提交",
            evidence=[Evidence("POL-01", "条款原文")],
            blocks=[{"type": "conclusion"}, {"type": "action", "text": "提交表单"}],
            confidence=0.9,
        )
        res = validate_result_pack(pack)
        self.assertEqual(res.decision, "HUMAN_REVIEW")
        self.assertIn("unconfirmed_action", res.failure_types)

    def test_unknown_block_is_rejected(self):
        pack = ResultPack(
            conclusion="x",
            evidence=[Evidence("POL-01", "原文")],
            blocks=[{"type": "conclusion"}, {"type": "html"}],
            confidence=0.9,
        )
        self.assertEqual(validate_result_pack(pack).decision, "REJECT")


class ReActLoopTests(unittest.TestCase):
    def test_read_only_tool_then_final_passes(self):
        registry = ToolRegistry([ToolSpec("search", True, lambda q: [{"id": "P1", "quote": "原文"}])])

        def planner(trace):
            if not trace:
                return {"thought": "检索", "action": "search", "action_input": {"q": "条款"}}
            return {
                "thought": "给结论",
                "final": {
                    "conclusion": "ok",
                    "evidence": [{"source_id": "P1", "quote": "原文"}],
                    "confidence": 0.9,
                },
            }

        res = run_react_loop("task", planner, registry)
        self.assertEqual(res["decision"], "PASS")
        self.assertEqual(len(res["trace"]), 2)

    def test_write_tool_is_blocked(self):
        registry = ToolRegistry([ToolSpec("write", False, lambda: "bad")])

        def planner(trace):
            return {"thought": "直接写", "action": "write", "action_input": {}}

        res = run_react_loop("task", planner, registry)
        self.assertEqual(res["decision"], "HUMAN_REVIEW")
        self.assertEqual(res["failure_types"], ["write_tool_requires_human"])

    def test_max_steps_goes_to_human(self):
        registry = ToolRegistry([ToolSpec("search", True, lambda: "obs")])

        def planner(trace):
            return {"thought": "再查一次", "action": "search", "action_input": {}}

        res = run_react_loop("task", planner, registry, max_steps=2)
        self.assertEqual(res["decision"], "HUMAN_REVIEW")
        self.assertEqual(res["failure_types"], ["max_steps_exceeded"])


class EvalGateTests(unittest.TestCase):
    def test_baseline_passes(self):
        golden = load_jsonl(ROOT / "examples" / "golden_set.jsonl")
        preds = load_jsonl(ROOT / "examples" / "pred_baseline.jsonl")
        self.assertEqual(evaluate_predictions(golden, preds)["decision"], "PASS")

    def test_candidate_is_blocked(self):
        golden = load_jsonl(ROOT / "examples" / "golden_set.jsonl")
        preds = load_jsonl(ROOT / "examples" / "pred_candidate.jsonl")
        res = evaluate_predictions(golden, preds)
        self.assertEqual(res["decision"], "BLOCK")
        self.assertTrue(any("must_block" in r for r in res["reasons"]))


if __name__ == "__main__":
    unittest.main()
