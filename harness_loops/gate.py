"""Harness-side guardrails: result-pack validation and a bounded ReAct-lite loop.

Design goals:
- Keep the model's output declarative (a ResultPack), not executable code.
- Validate evidence before allowing a conclusion to pass.
- Give every failure a named class and a deterministic next step.
- Never auto-execute write tools; they require a human confirmation path.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

ALLOWED_BLOCK_TYPES = {"conclusion", "evidence", "risk", "action", "human_review"}


@dataclass
class Evidence:
    source_id: str
    quote: str
    locator: str = ""


@dataclass
class ResultPack:
    conclusion: str
    evidence: list[Evidence] = field(default_factory=list)
    blocks: list[dict[str, Any]] = field(default_factory=list)
    confidence: float = 0.0
    needs_human: bool = False


@dataclass
class GateResult:
    decision: str  # PASS | RETRY_ONCE | HUMAN_REVIEW | REJECT
    reasons: list[str] = field(default_factory=list)
    failure_types: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "decision": self.decision,
            "reasons": self.reasons,
            "failure_types": self.failure_types,
        }


def validate_result_pack(
    pack: ResultPack,
    *,
    min_evidence: int = 1,
    min_confidence: float = 0.7,
) -> GateResult:
    """Validate a structured result before it can be shown as a final answer.

    Order of checks matters: structural errors reject; a human-flagged or
    low-confidence result goes to a human; missing evidence gets one retry.
    """
    reasons: list[str] = []
    failure_types: list[str] = []

    if not pack.conclusion or not pack.conclusion.strip():
        return GateResult("REJECT", ["结论为空"], ["schema_violation"])

    if pack.blocks:
        if pack.blocks[0].get("type") != "conclusion":
            return GateResult("REJECT", ["结果包首块必须是 conclusion"], ["schema_violation"])
        unknown = [b.get("type") for b in pack.blocks if b.get("type") not in ALLOWED_BLOCK_TYPES]
        if unknown:
            return GateResult(
                "REJECT",
                [f"结果包含白名单外块类型：{unknown}"],
                ["schema_violation"],
            )
        for b in pack.blocks:
            if b.get("type") == "action" and not b.get("requires_human_confirm"):
                return GateResult(
                    "HUMAN_REVIEW",
                    ["action 块缺少 requires_human_confirm=true，不可自动执行"],
                    ["unconfirmed_action"],
                )

    if pack.needs_human:
        return GateResult("HUMAN_REVIEW", ["结果包标记 needs_human"], ["human_requested"])

    if len(pack.evidence) < min_evidence:
        return GateResult(
            "RETRY_ONCE",
            [f"证据数 {len(pack.evidence)} < {min_evidence}，返回缺口补查一次"],
            ["insufficient_evidence"],
        )

    if any(not e.source_id or not e.quote.strip() for e in pack.evidence):
        return GateResult(
            "RETRY_ONCE",
            ["证据缺少 source_id 或原文摘录"],
            ["evidence_missing_quote"],
        )

    if pack.confidence < min_confidence:
        return GateResult(
            "HUMAN_REVIEW",
            [f"置信度 {pack.confidence:.2f} < {min_confidence:.2f}"],
            ["low_confidence"],
        )

    return GateResult("PASS", [], [])


@dataclass
class ToolSpec:
    name: str
    read_only: bool
    handler: Callable[..., Any]
    description: str = ""


class ToolError(RuntimeError):
    def __init__(self, failure_type: str, message: str):
        super().__init__(message)
        self.failure_type = failure_type


class ToolRegistry:
    """Allow-listed tool registry. Write tools cannot be called by the loop."""

    def __init__(self, specs: Iterable[ToolSpec] = ()):
        self._specs = {s.name: s for s in specs}

    def names(self) -> list[str]:
        return sorted(self._specs)

    def call(self, name: str, **kwargs: Any) -> Any:
        spec = self._specs.get(name)
        if spec is None:
            raise ToolError("unauthorized_tool", f"工具不在白名单：{name}")
        if not spec.read_only:
            raise ToolError("write_tool_requires_human", f"写工具必须走人工确认，不允许自动调用：{name}")
        return spec.handler(**kwargs)


def run_react_loop(
    task: str,
    planner: Callable[[list[dict[str, Any]]], dict[str, Any]],
    registry: ToolRegistry,
    *,
    max_steps: int = 3,
    min_evidence: int = 1,
    min_confidence: float = 0.7,
) -> dict[str, Any]:
    """Run a bounded Thought -> Action -> Observation loop.

    ``planner`` is deterministic in tests/demos and can wrap an LLM in real
    use. It returns either:
      {"thought": "...", "action": "tool", "action_input": {...}}
    or
      {"thought": "...", "final": {...ResultPack fields...}}
    """
    trace: list[dict[str, Any]] = []
    for _ in range(max_steps):
        plan = planner(trace)
        if not isinstance(plan, dict):
            return {"decision": "REJECT", "trace": trace, "reasons": ["planner 返回格式错误"]}

        thought = plan.get("thought", "")
        if "final" in plan:
            f = plan["final"]
            evidence = [
                e if isinstance(e, Evidence) else Evidence(**e)
                for e in f.get("evidence", [])
            ]
            pack = ResultPack(
                conclusion=f.get("conclusion", ""),
                evidence=evidence,
                blocks=f.get("blocks", []),
                confidence=float(f.get("confidence", 0.0)),
                needs_human=bool(f.get("needs_human", False)),
            )
            gate = validate_result_pack(
                pack, min_evidence=min_evidence, min_confidence=min_confidence
            )
            trace.append({"thought": thought, "final": True, "gate": gate.as_dict()})
            return {"decision": gate.decision, "trace": trace, **gate.as_dict()}

        action = plan.get("action")
        action_input = plan.get("action_input", {}) or {}
        if not action:
            return {"decision": "REJECT", "trace": trace, "reasons": ["缺少 action 或 final"]}
        try:
            obs = registry.call(action, **action_input)
        except ToolError as exc:
            trace.append({
                "thought": thought,
                "action": action,
                "error": str(exc),
                "failure_type": exc.failure_type,
            })
            return {
                "decision": "HUMAN_REVIEW",
                "trace": trace,
                "reasons": [str(exc)],
                "failure_types": [exc.failure_type],
            }
        trace.append({"thought": thought, "action": action, "observation": obs})

    return {
        "decision": "HUMAN_REVIEW",
        "trace": trace,
        "reasons": [f"超过最大步数 {max_steps}，转人工"],
        "failure_types": ["max_steps_exceeded"],
    }
