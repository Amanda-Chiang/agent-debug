from sqlalchemy.orm import Session

import models
from models import Step

def add_step(
    db: Session,
    run_id: int,
    step_index: int,
    kind: str,
    input_json: dict | None = None,
    output_json: dict | None = None,
    status: str = "OK",
) -> Step:
    s = Step(
        run_id=run_id,
        step_index=step_index,
        kind=kind,
        input_json=input_json,
        output_json=output_json,
        status=status,
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    return s

def next_step_index(db: Session, run_id: int) -> int:
    last = (
        db.query(models.Step)
        .filter(models.Step.run_id == run_id)
        .order_by(models.Step.step_index.desc())
        .first()
    )
    return (last.step_index + 1) if last else 0
