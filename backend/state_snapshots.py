from __future__ import annotations

from typing import Any, Dict, List, Tuple

from sqlalchemy.orm import Session

from budgets import Budgets
from budgeted_steps import add_step_budgeted
from models import Step
from steps import next_step_index


AgentState = Dict[str, Any]


def build_state(messages: List[Dict[str, Any]], budgets: Budgets, waiting: bool) -> AgentState:
    """
    Canonical in-memory representation of the agent state that we snapshot.
    """
    return {
        "messages": list(messages),
        "waiting": bool(waiting),
        "budgets": {
            "max_steps": budgets.max_steps,
            "max_retries": budgets.max_retries,
            "steps_used": budgets.steps_used,
            "retries_used": budgets.retries_used,
        },
    }


def add_state_base_step(
    db: Session,
    budgets: Budgets,
    *,
    run_id: int,
    messages: List[Dict[str, Any]],
    waiting: bool,
) -> Step:
    """
    Write a STATE_BASE step with the full state snapshot.

    The caller does not control step_index; we always append at the end
    using next_step_index to avoid collisions with other step producers.
    """
    idx = next_step_index(db, run_id)
    state = build_state(messages, budgets, waiting)

    return add_step_budgeted(
        db,
        budgets,
        run_id=run_id,
        step_index=idx,
        kind="STATE_BASE",
        output_json={"state": state},
        status="OK",
    )


def add_state_delta_step(
    db: Session,
    budgets: Budgets,
    *,
    run_id: int,
    messages_appended: List[Dict[str, Any]] | None = None,
    waiting: bool | None = None,
) -> Step:
    """
    Write a STATE_DELTA step capturing incremental changes.

    - messages_appended: list of new messages to append (if any)
    - waiting: new waiting flag value (only include if it changed)

    Budgets are stored as absolute values after this change; we only include
    the fields that matter for replay (steps_used / retries_used).
    """
    idx = next_step_index(db, run_id)

    delta: Dict[str, Any] = {}
    if messages_appended:
        delta["messages_appended"] = messages_appended
    if waiting is not None:
        delta["waiting"] = waiting

    # Always include the latest budget usage so replay can reconstruct
    delta["budgets"] = {
        "steps_used": budgets.steps_used,
        "retries_used": budgets.retries_used,
    }

    return add_step_budgeted(
        db,
        budgets,
        run_id=run_id,
        step_index=idx,
        kind="STATE_DELTA",
        output_json={"delta": delta},
        status="OK",
    )


def _apply_state_delta(state: AgentState, delta: Dict[str, Any]) -> AgentState:
    """
    Pure function: apply one STATE_DELTA payload onto an in-memory state dict.
    """
    messages_appended = delta.get("messages_appended") or []
    if messages_appended:
        state_messages = state.setdefault("messages", [])
        state_messages.extend(messages_appended)

    if "waiting" in delta:
        state["waiting"] = bool(delta["waiting"])

    budgets_delta = delta.get("budgets") or {}
    if budgets_delta:
        budgets_state = state.setdefault("budgets", {})
        for key, value in budgets_delta.items():
            budgets_state[key] = value

    return state


def reconstruct_state_for_run(db: Session, run_id: int) -> AgentState:
    """
    Rebuild the latest agent state for a run using:
    - the most recent STATE_BASE step
    - all subsequent STATE_DELTA steps
    """
    steps: List[Step] = (
        db.query(Step)
        .filter(
            Step.run_id == run_id,
            Step.kind.in_(["STATE_BASE", "STATE_DELTA"]),
        )
        .order_by(Step.step_index.asc())
        .all()
    )

    if not steps:
        raise ValueError(f"No STATE_BASE/STATE_DELTA steps found for run {run_id}")

    # Find the latest STATE_BASE
    base_step: Step | None = None
    for s in steps:
        if s.kind == "STATE_BASE":
            base_step = s

    if base_step is None or not base_step.output_json:
        raise ValueError(f"No valid STATE_BASE step found for run {run_id}")

    base_state = base_step.output_json.get("state")
    if not isinstance(base_state, dict):
        raise ValueError(f"Malformed STATE_BASE output_json for run {run_id}")

    state: AgentState = {
        "messages": list(base_state.get("messages") or []),
        "waiting": bool(base_state.get("waiting", False)),
        "budgets": dict(base_state.get("budgets") or {}),
    }

    # Apply all STATE_DELTA steps after the base
    for s in steps:
        if s.step_index <= base_step.step_index:
            continue
        if s.kind != "STATE_DELTA" or not s.output_json:
            continue
        delta_payload = s.output_json.get("delta")
        if not isinstance(delta_payload, dict):
            continue
        _apply_state_delta(state, delta_payload)

    return state


def reconstruct_state_at_step(db: Session, run_id: int, step_index: int) -> AgentState:
    """
    Rebuild agent state as it was at (or just before) step_index.

    Finds the latest STATE_BASE at or before step_index, then applies
    all STATE_DELTA steps that come after that base and at or before step_index.
    """
    steps: List[Step] = (
        db.query(Step)
        .filter(
            Step.run_id == run_id,
            Step.kind.in_(["STATE_BASE", "STATE_DELTA"]),
            Step.step_index <= step_index,
        )
        .order_by(Step.step_index.asc())
        .all()
    )

    if not steps:
        raise ValueError(
            f"No STATE_BASE/STATE_DELTA steps found for run {run_id} "
            f"at or before step {step_index}"
        )

    base_step: Step | None = None
    for s in steps:
        if s.kind == "STATE_BASE":
            base_step = s

    if base_step is None or not base_step.output_json:
        raise ValueError(
            f"No valid STATE_BASE step found for run {run_id} "
            f"at or before step {step_index}"
        )

    base_state = base_step.output_json.get("state")
    if not isinstance(base_state, dict):
        raise ValueError(f"Malformed STATE_BASE output_json for run {run_id}")

    state: AgentState = {
        "messages": list(base_state.get("messages") or []),
        "waiting": bool(base_state.get("waiting", False)),
        "budgets": dict(base_state.get("budgets") or {}),
    }

    for s in steps:
        if s.step_index <= base_step.step_index:
            continue
        if s.kind != "STATE_DELTA" or not s.output_json:
            continue
        delta_payload = s.output_json.get("delta")
        if not isinstance(delta_payload, dict):
            continue
        _apply_state_delta(state, delta_payload)

    return state


def budgets_from_state(state: AgentState) -> Budgets:
    """
    Recreate a Budgets object from a reconstructed AgentState.
    """
    b = state.get("budgets") or {}
    return Budgets(
        max_steps=int(b.get("max_steps", 30)),
        max_retries=int(b.get("max_retries", 1)),
        steps_used=int(b.get("steps_used", 0)),
        retries_used=int(b.get("retries_used", 0)),
    )

