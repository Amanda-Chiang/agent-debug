# backend/agent.py
from __future__ import annotations

import json

from tools import REGISTRY
from tools.registry import run_tool

from typing import Callable, List, Any
from sqlalchemy.orm import Session

import models
from agent_parse import parse_action, ActionParseError
from agent_schemas import AgentAction
from budgets import Budgets
from budgeted_steps import add_step_budgeted, BudgetExceeded

from llm.call_llm import call_llm
from llm.instrumented_llm import call_llm_instrumented
from state_snapshots import (
    AgentState,
    add_state_base_step,
    budgets_from_state,
)
from steps import add_step, next_step_index

SYSTEM_INSTRUCTIONS = """You are an agent controller.
Return ONLY valid JSON with this schema:
{
  "action": "tool" | "final",
  "tool_name": string (required if action="tool"),
  "args": object (required if action="tool"),
  "final": string (required if action="final")
}
No extra text.

Available tools:
- calculator: evaluate basic arithmetic. args: {"expression": "<math string>"}
- note_writer: save a note. args: {"title": "<string>", "content": "<string>"}
- wait_for_user: pause and wait for the human to reply. args: {}

To pause for human input use: {"action": "tool", "tool_name": "wait_for_user", "args": {}}
To finish use: {"action": "final", "final": "<answer>"}
Only call tools that are listed above. Never use a tool name as the "action" value.
"""


WAIT_FOR_USER_TOOL_NAME = "wait_for_user"


class AgentPaused(Exception):
    """Raised when the agent intentionally pauses for user input."""

    pass

# for testing with fake LLM
def test_get_action_with_retry(
    db: Any,
    run_id: int,
    step_index: int,
    messages: List[dict],
    call_llm: Callable[[List[dict]], str],
    add_step_budgeted: Callable[..., Any],
    budgets: Budgets
) -> AgentAction:
    raw1 = call_llm(messages)
    try:
        return parse_action(raw1)
    except ActionParseError as e1:
        add_step_budgeted(
            db,
            budgets,
            run_id=run_id,
            step_index=step_index,
            kind="LLM_OUTPUT_ERROR",
            input_json={"raw_output": raw1},
            output_json={"error": str(e1)},
            status="ERROR",
        )

        fix_messages = messages + [
            {
                "role": "user",
                "content": (
                    "Your previous output was invalid. Return ONLY valid JSON "
                    "that matches the schema exactly. No markdown, no commentary."
                ),
            }
        ]
        raw2 = call_llm(fix_messages)
        try:
            return parse_action(raw2)
        except ActionParseError as e2:
            # We already consumed our retry budget for this attempt
            raise BudgetExceeded("Max Retries Exceeded")


def get_action_with_retry(
    db: Session,
    run_id: int,
    step_index: int,
    messages: List[dict],
    budgets: Budgets,
    call_llm_fn=call_llm # by default
) -> AgentAction:
    """
    Calls the LLM, validates output. On validation error:
    - log an ERROR step
    - retry once with a stricter correction prompt
    """
    raw1 = call_llm_fn(messages)
    try:
        return parse_action(raw1)
    except ActionParseError as e1:
        add_step_budgeted(
            db,
            budgets,
            run_id=run_id,
            step_index=step_index,
            kind="LLM_OUTPUT_ERROR",
            input_json={"raw_output": raw1},
            output_json={"error": str(e1)},
            status="ERROR",
        )

        # Retry once with a correction message
        fix_messages = messages + [
            {
                "role": "user",
                "content": (
                    "Your previous output was invalid. "
                    "Return ONLY valid JSON that matches the schema exactly. "
                    "No markdown, no commentary."
                ),
            }
        ]
        
        # If this fails too, let it raise (you can log again if you want)
        if not budgets.can_retry():
           raise BudgetExceeded("Max Retries Exceeded")
        budgets.take_retry()
        raw2 = call_llm_fn(fix_messages)
        try:
            return parse_action(raw2)
        except ActionParseError as e2:
            # We already consumed our retry budget for this attempt
            raise BudgetExceeded("Max Retries Exceeded")


def _pause_for_user(
    db: Session,
    run_id: int,
    messages: List[dict],
    budgets: Budgets,
) -> None:
    """
    Log WAIT_FOR_USER + full state snapshot and raise AgentPaused.

    Always writes a STATE_BASE with the complete current message history so
    that reconstruct_state_at_step sees the full conversation (including any
    tool results accumulated before the pause) as the authoritative base.
    """
    wait_idx = next_step_index(db, run_id)
    add_step_budgeted(
        db,
        budgets,
        run_id=run_id,
        step_index=wait_idx,
        kind="WAIT_FOR_USER",
        status="OK",
    )

    # Full snapshot with current messages and waiting=True.
    add_state_base_step(
        db,
        budgets,
        run_id=run_id,
        messages=messages,
        waiting=True,
    )

    raise AgentPaused("Agent is waiting for user input")


def _run_loop(
    db: Session,
    run_id: int,
    messages: List[dict],
    budgets: Budgets,
    step_index: int,
) -> None:
    """
    Core agent loop used for both fresh runs and resumed runs.
    """

    def call_llm_with_metadata(msgs: List[dict]) -> str:
        # IMPORTANT: use the *current* step_index variable each call
        return call_llm_instrumented(
            db=db,
            budgets=budgets,
            run_id=run_id,
            step_index=step_index,
            messages=msgs,
            metadata={
                "run_id": str(run_id),
                "step_index": str(step_index),
            },
        )

    while True:
        action = get_action_with_retry(
            db, run_id, step_index, messages, budgets, call_llm_fn=call_llm_with_metadata
        )
        # LLM_REQUEST + LLM_RESPONSE were logged at step_index and step_index+1.
        step_index += 2

        # Append the agent's decision so subsequent LLM calls see the full history.
        messages.append({"role": "assistant", "content": json.dumps(action.model_dump(exclude_none=True))})

        if action.action == "final":
            add_step_budgeted(
                db,
                budgets=budgets,
                run_id=run_id,
                step_index=step_index,
                kind="FINAL",
                output_json={"final": action.final},
                status="OK",
            )
            return

        # action.action == "tool"
        add_step_budgeted(
            db,
            budgets=budgets,
            run_id=run_id,
            step_index=step_index,
            kind="TOOL_DECISION",
            output_json={"tool": action.tool_name, "args": action.args},
            status="OK",
        )
        step_index += 1

        # Special "tool" that pauses the run for human input.
        if action.tool_name == WAIT_FOR_USER_TOOL_NAME:
            _pause_for_user(db, run_id, messages, budgets)
            # _pause_for_user always raises AgentPaused; unreachable.

        # Execute the tool, log TOOL_CALL + TOOL_RESULT, append result to messages.
        try:
            result = run_tool_with_logging(
                db, budgets, run_id, step_index, action.tool_name, action.args or {}
            )
            messages.append({
                "role": "user",
                "content": f"Tool {action.tool_name} returned: {json.dumps(result)}",
            })
        except Exception as e:
            messages.append({
                "role": "user",
                "content": f"Tool {action.tool_name} failed: {e}",
            })
        step_index += 2  # TOOL_CALL + TOOL_RESULT


def run_agent(db: Session, run_id: int, user_prompt: str) -> None:
    """
    Entry point for a brand-new run for a given task prompt.
    """
    budgets = Budgets(max_steps=50, max_retries=1)
    messages: List[dict] = [
        {"role": "system", "content": SYSTEM_INSTRUCTIONS},
        {"role": "user", "content": user_prompt},
    ]

    # Write initial STATE_BASE so replay/branch is always possible from step 0.
    add_state_base_step(db, budgets, run_id=run_id, messages=messages, waiting=False)

    step_index = next_step_index(db, run_id)
    _run_loop(db, run_id, messages, budgets, step_index)


def resume_agent_from_state(db: Session, run_id: int, state: AgentState) -> None:
    """
    Resume a waiting run using a reconstructed AgentState.
    """
    budgets = budgets_from_state(state)
    messages = list(state.get("messages") or [])

    step_index = next_step_index(db, run_id)
    _run_loop(db, run_id, messages, budgets, step_index)

def run_tool_with_logging(db, budgets, run_id: int, step_index: int, tool_name: str, args: dict):
    # Step A: record the call (this is what your UI needs)
    add_step_budgeted(
        db,
        budgets,
        run_id=run_id,
        step_index=step_index,
        kind="TOOL_CALL",
        input_json={"tool": tool_name, "args": args},
        status="RUNNING",
    )

    try:
        result = run_tool(REGISTRY, tool_name, args)

        # Step B: record result
        add_step_budgeted(
            db,
            budgets,
            run_id=run_id,
            step_index=step_index + 1,
            kind="TOOL_RESULT",
            output_json={"tool": tool_name, "result": result},
            status="OK",
        )
        return result

    except Exception as e:
        add_step_budgeted(
            db,
            budgets,
            run_id=run_id,
            step_index=step_index + 1,
            kind="TOOL_RESULT",
            output_json={"tool": tool_name, "error": str(e)},
            status="ERROR",
        )
        raise
