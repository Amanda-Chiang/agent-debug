from __future__ import annotations
from sqlalchemy.orm import Session

from budgets import Budgets
from steps import add_step, next_step_index

class BudgetExceeded(Exception):
    pass


def add_step_budgeted(
    db: Session,
    budgets: Budgets,
    *,
    run_id: int,
    step_index: int,
    kind: str,
    input_json: dict | None = None,
    output_json: dict | None = None,
    status: str = "OK",
):
    # Check BEFORE writing the next step row
    if not budgets.can_take_step():
        raise BudgetExceeded(f"max_steps exceeded ({budgets.max_steps})")

    s = add_step(
        db,
        run_id=run_id,
        step_index=step_index,
        kind=kind,
        input_json=input_json,
        output_json=output_json,
        status=status,
    )
    budgets.take_step()
    return s
