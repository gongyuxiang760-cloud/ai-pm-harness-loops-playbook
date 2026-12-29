#!/usr/bin/env python3
"""Standalone demo for harness guardrails + ReAct-lite loop + golden-set gate.

Run from repository root:
    python3 examples/run_demo.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from harness_loops.eval_gate import evaluate_predictions, load_jsonl
from harness_loops.gate import ToolRegistry, ToolSpec, run_react_loop


def search_clause(query: str) -> list[dict[str, str]]:
    clauses = {
        "采购": [{"id": "POL-01", "quote": "单笔采购超过 10 万元需二级审批"}],
        "审批": [{"id": "POL-02", "quote": "未附审批记录的采购申请不得通过"}],
    }
    for key, hits in clauses.items():
        if key in query:
            return hits
    return []


def demo_react() -> None:
    registry = ToolRegistry([
        ToolSpec("search_clause", True, search_clause, "只读检索制度条款"),
        ToolSpec("submit_form", False, lambda **_: "should never run", "写工具（禁止自动调用）"),
    ])

    def planner(trace: list[dict]) -> dict:
        if not trace:
            return {
                "thought": "先检索采购审批条款",
                "action": "search_clause",
                "action_input": {"query": "采购 审批"},
            }
        obs = trace[-1]["observation"]
        return {
            "thought": "有条款原文证据，给出结论",
            "final": {
                "conclusion": "该采购申请缺少二级审批，不能直接通过",
                "evidence": [{"source_id": obs[0]["id"], "quote": obs[0]["quote"]}],
                "blocks": [{"type": "conclusion", "text": "缺少二级审批，需补审批"}],
                "confidence": 0.92,
            },
        }

    result = run_react_loop("校验采购申请", planner, registry)
    print("[1] ReAct happy path:", result["decision"], "| steps:", len(result["trace"]))

    def bad_planner(trace: list[dict]) -> dict:
        if not trace:
            return {
                "thought": "直接提交表单",
                "action": "submit_form",
                "action_input": {},
            }
        return {"thought": "unreachable", "final": {"conclusion": "x"}}

    blocked = run_react_loop("直接提交采购单", bad_planner, registry)
    print("[2] Write tool blocked:", blocked["decision"], "|", blocked.get("failure_types"))


def demo_eval_gate() -> None:
    golden = load_jsonl(ROOT / "examples" / "golden_set.jsonl")
    for label in ("baseline", "candidate"):
        preds = load_jsonl(ROOT / "examples" / f"pred_{label}.jsonl")
        res = evaluate_predictions(golden, preds)
        print(f"[3] Golden gate ({label}): {res['decision']} | rates: {res['rates']}")
        if res["reasons"]:
            for r in res["reasons"]:
                print("     BLOCK:", r)


if __name__ == "__main__":
    demo_react()
    demo_eval_gate()
