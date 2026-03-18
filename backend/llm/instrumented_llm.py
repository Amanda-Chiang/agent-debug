from typing import List, Dict, Optional, Any
import time

from .call_llm import call_llm
from budgets import Budgets
from budgeted_steps import add_step_budgeted


def call_llm_instrumented(
    *,
    db: Any,
    budgets: Budgets,
    run_id: int,
    step_index: int,
    messages: List[Dict[str, str]],
    model: str = "gpt-4.1-mini",
    temperature: float = 0.0,
    max_output_tokens: int = 800,
    metadata: Optional[Dict[str, str]] = None,
) -> str:

    add_step_budgeted(
        db,
        budgets,
        run_id=run_id,
        step_index=step_index,
        kind="LLM_REQUEST",
        input_json={
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_output_tokens": max_output_tokens,
        },
        status="RUNNING",
    )

    t0 = time.time()

    try:
        text = call_llm(
            messages=messages,
            model=model,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            metadata=metadata,
        )

        elapsed_ms = int((time.time() - t0) * 1000)

        add_step_budgeted(
            db,
            budgets,
            run_id=run_id,
            step_index=step_index + 1,
            kind="LLM_RESPONSE",
            output_json={
                "text": text,
                "elapsed_ms": elapsed_ms,
            },
            status="OK",
        )

        return text

    except Exception as e:
        add_step_budgeted(
            db,
            budgets,
            run_id=run_id,
            step_index=step_index + 1,
            kind="LLM_ERROR",
            output_json={"error": str(e)},
            status="ERROR",
        )
        raise
