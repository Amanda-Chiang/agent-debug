# backend/main.py
import datetime
import threading

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database import engine, Base, get_db, SessionLocal
import models
from agent import AgentPaused, resume_agent_from_state, run_agent
from tools import REGISTRY
from tools.registry import run_tool, ToolNotFound, ToolInputError
from steps import add_step
from models import Step

from budgeted_steps import BudgetExceeded, add_step_budgeted
from budgets import Budgets
from state_snapshots import (
    add_state_delta_step,
    budgets_from_state,
    reconstruct_state_for_run,
    reconstruct_state_at_step,
)

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup():
    Base.metadata.create_all(bind=engine)


# ── Pydantic request models ──────────────────────────────────────────────────

class CreateTaskPayload(BaseModel):
    prompt: str
    workspace_path: str = ""


class UserInputPayload(BaseModel):
    message: str


class BranchPayload(BaseModel):
    message_index: int
    new_content: str


# ── Shared helpers ───────────────────────────────────────────────────────────

def _run_dict(run: models.Run) -> dict:
    return {
        "id": run.id,
        "task_id": run.task_id,
        "status": run.status,
        "parent_run_id": run.parent_run_id,
        "forked_from_step_index": run.forked_from_step_index,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "ended_at": run.ended_at.isoformat() if run.ended_at else None,
    }


def _add_aborted_step(db: Session, run_id: int, reason: str) -> None:
    try:
        last = (
            db.query(models.Step)
            .filter(models.Step.run_id == run_id)
            .order_by(models.Step.step_index.desc())
            .first()
        )
        idx = (last.step_index + 1) if last else 0
        add_step(
            db,
            run_id=run_id,
            step_index=idx,
            kind="ABORTED",
            output_json={"reason": reason},
            status="ERROR",
        )
    except Exception:
        pass


def _finish_run(db: Session, run_id: int, new_status: str) -> None:
    run = db.query(models.Run).filter(models.Run.id == run_id).first()
    if run:
        run.status = new_status
        if new_status in ("COMPLETED", "FAILED"):
            run.ended_at = datetime.datetime.now()
        db.commit()


# ── Background thread workers ────────────────────────────────────────────────

def _run_agent_background(run_id: int, prompt: str) -> None:
    """Run a fresh agent in a background thread with its own DB session."""
    db = SessionLocal()
    new_status = "FAILED"
    try:
        run_agent(db, run_id, prompt)
        new_status = "COMPLETED"
    except AgentPaused:
        new_status = "WAITING"
    except BudgetExceeded as e:
        _add_aborted_step(db, run_id, str(e))
    except Exception:
        pass
    finally:
        _finish_run(db, run_id, new_status)
        db.close()


def _resume_agent_background(run_id: int, state: dict) -> None:
    """Resume an existing run in a background thread with its own DB session."""
    db = SessionLocal()
    new_status = "FAILED"
    try:
        resume_agent_from_state(db, run_id, state)
        new_status = "COMPLETED"
    except AgentPaused:
        new_status = "WAITING"
    except BudgetExceeded as e:
        _add_aborted_step(db, run_id, str(e))
    except Exception:
        pass
    finally:
        _finish_run(db, run_id, new_status)
        db.close()


# ── Endpoints ────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/tasks")
def list_tasks(workspace_path: str | None = None, db: Session = Depends(get_db)):
    q = db.query(models.Task)
    if workspace_path:
        q = q.filter(models.Task.workspace_path == workspace_path)
    tasks = q.order_by(models.Task.id.desc()).all()
    return [
        {
            "id": t.id,
            "prompt": t.prompt,
            "workspace_path": t.workspace_path,
            "created_at": t.created_at.isoformat() if t.created_at else None,
        }
        for t in tasks
    ]


@app.post("/tasks")
def create_task(payload: CreateTaskPayload, db: Session = Depends(get_db)):
    t = models.Task(prompt=payload.prompt, workspace_path=payload.workspace_path or None)
    db.add(t)
    db.commit()
    db.refresh(t)
    return {
        "id": t.id,
        "prompt": t.prompt,
        "workspace_path": t.workspace_path,
        "created_at": t.created_at.isoformat() if t.created_at else None,
    }


@app.get("/runs")
def list_runs(task_id: int | None = None, db: Session = Depends(get_db)):
    q = db.query(models.Run)
    if task_id is not None:
        q = q.filter(models.Run.task_id == task_id)
    runs = q.order_by(models.Run.id.desc()).all()
    return [_run_dict(r) for r in runs]


@app.get("/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_db)):
    run = db.query(models.Run).filter(models.Run.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    return _run_dict(run)


@app.get("/runs/{run_id}/steps")
def get_steps(run_id: int, db: Session = Depends(get_db)):
    run = db.query(models.Run).filter(models.Run.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    steps = (
        db.query(models.Step)
        .filter(models.Step.run_id == run_id)
        .order_by(models.Step.step_index.asc())
        .all()
    )
    return [
        {
            "id": s.id,
            "run_id": s.run_id,
            "step_index": s.step_index,
            "kind": s.kind,
            "input_json": s.input_json,
            "output_json": s.output_json,
            "status": s.status,
            "created_at": s.created_at.isoformat() if s.created_at else None,
        }
        for s in steps
    ]


@app.post("/tasks/{task_id}/runs")
def create_run(task_id: int, db: Session = Depends(get_db)):
    task = db.query(models.Task).filter(models.Task.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")

    run = models.Run(
        task_id=task_id,
        status="RUNNING",
        started_at=datetime.datetime.now(),
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    threading.Thread(
        target=_run_agent_background,
        args=(run.id, task.prompt),
        daemon=True,
    ).start()

    return {"run_id": run.id, "task_id": task_id, "status": run.status}


@app.post("/runs/{run_id}/input")
def provide_run_input(run_id: int, payload: UserInputPayload, db: Session = Depends(get_db)):
    """Resume a WAITING run by appending a new user message and continuing the agent loop."""
    run = db.query(models.Run).filter(models.Run.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")

    if run.status != "WAITING":
        raise HTTPException(
            status_code=409,
            detail=f"Run {run_id} is not waiting for input (status={run.status}).",
        )

    try:
        state = reconstruct_state_for_run(db, run_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    user_message = {"role": "user", "content": payload.message}
    messages_before = state.get("messages") or []
    updated_messages = list(messages_before) + [user_message]
    state["messages"] = updated_messages
    state["waiting"] = False

    budgets = budgets_from_state(state)
    last = (
        db.query(models.Step)
        .filter(models.Step.run_id == run_id)
        .order_by(models.Step.step_index.desc())
        .first()
    )
    next_index = (last.step_index + 1) if last else 0

    add_step_budgeted(
        db,
        budgets,
        run_id=run_id,
        step_index=next_index,
        kind="USER_INPUT",
        input_json={"message": payload.message},
        output_json={"message_index": len(messages_before)},
        status="OK",
    )
    add_state_delta_step(
        db,
        budgets,
        run_id=run_id,
        messages_appended=[user_message],
        waiting=False,
    )

    state_budgets = state.setdefault("budgets", {})
    state_budgets["steps_used"] = budgets.steps_used
    state_budgets["retries_used"] = budgets.retries_used

    run.status = "RUNNING"
    db.commit()

    threading.Thread(
        target=_resume_agent_background,
        args=(run_id, state),
        daemon=True,
    ).start()

    return {"run_id": run_id, "status": "RUNNING"}


@app.post("/runs/{run_id}/replay")
def replay_run(run_id: int, from_step: int, db: Session = Depends(get_db)):
    """Fork a run at step `from_step`, copying history then resuming fresh."""
    run = db.query(models.Run).filter(models.Run.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")

    if run.status == "RUNNING":
        raise HTTPException(
            status_code=409,
            detail=f"Cannot replay run {run_id} while it is RUNNING.",
        )

    # Try to reconstruct state at from_step. If it fails and from_step == 0
    # (no snapshot was written for this run), fall back to a fresh start from
    # the task's original prompt so old runs without STATE_BASE still work.
    state = None
    try:
        state = reconstruct_state_at_step(db, run_id, from_step)
        state["waiting"] = False
    except ValueError as e:
        if from_step != 0:
            raise HTTPException(status_code=400, detail=str(e))
        # from_step == 0 and no snapshot → treat as fresh start

    child_run = models.Run(
        task_id=run.task_id,
        status="RUNNING",
        started_at=datetime.datetime.now(),
        parent_run_id=run_id,
        forked_from_step_index=from_step,
    )
    db.add(child_run)
    db.flush()

    if state is not None:
        parent_steps = (
            db.query(models.Step)
            .filter(models.Step.run_id == run_id, models.Step.step_index <= from_step)
            .order_by(models.Step.step_index.asc())
            .all()
        )
        for s in parent_steps:
            db.add(models.Step(
                run_id=child_run.id,
                step_index=s.step_index,
                kind=s.kind,
                input_json=s.input_json,
                output_json=s.output_json,
                status=s.status,
            ))
        db.commit()
        threading.Thread(
            target=_resume_agent_background,
            args=(child_run.id, state),
            daemon=True,
        ).start()
    else:
        # No snapshot at step 0 — re-run from the task's original prompt.
        task = db.query(models.Task).filter(models.Task.id == run.task_id).first()
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        db.commit()
        threading.Thread(
            target=_run_agent_background,
            args=(child_run.id, task.prompt),
            daemon=True,
        ).start()

    return {
        "child_run_id": child_run.id,
        "parent_run_id": run_id,
        "forked_from_step_index": from_step,
        "status": "RUNNING",
    }


@app.post("/runs/{run_id}/branch")
def branch_run(run_id: int, from_step: int, payload: BranchPayload, db: Session = Depends(get_db)):
    """Fork a run with an edited message at step `from_step`."""
    run = db.query(models.Run).filter(models.Run.id == run_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")

    if run.status == "RUNNING":
        raise HTTPException(
            status_code=409,
            detail=f"Cannot branch run {run_id} while it is RUNNING.",
        )

    try:
        state = reconstruct_state_at_step(db, run_id, from_step)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    messages = state.get("messages") or []
    if payload.message_index < 0 or payload.message_index >= len(messages):
        raise HTTPException(
            status_code=422,
            detail=(
                f"message_index {payload.message_index} is out of range "
                f"(state has {len(messages)} messages at step {from_step})."
            ),
        )

    original_content = messages[payload.message_index].get("content", "")
    messages[payload.message_index] = {
        **messages[payload.message_index],
        "content": payload.new_content,
    }
    state["messages"] = messages
    state["waiting"] = False

    child_run = models.Run(
        task_id=run.task_id,
        status="RUNNING",
        started_at=datetime.datetime.now(),
        parent_run_id=run_id,
        forked_from_step_index=from_step,
    )
    db.add(child_run)
    db.flush()

    parent_steps = (
        db.query(models.Step)
        .filter(models.Step.run_id == run_id, models.Step.step_index <= from_step)
        .order_by(models.Step.step_index.asc())
        .all()
    )
    for s in parent_steps:
        db.add(models.Step(
            run_id=child_run.id,
            step_index=s.step_index,
            kind=s.kind,
            input_json=s.input_json,
            output_json=s.output_json,
            status=s.status,
        ))

    override_index = from_step + 1
    add_step(
        db,
        run_id=child_run.id,
        step_index=override_index,
        kind="STEP_OVERRIDE",
        output_json={
            "override": {
                "message_index": payload.message_index,
                "original_content": original_content,
                "new_content": payload.new_content,
            }
        },
        status="OK",
    )
    add_step(
        db,
        run_id=child_run.id,
        step_index=override_index + 1,
        kind="STATE_BASE",
        output_json={"state": state},
        status="OK",
    )
    db.commit()

    threading.Thread(
        target=_resume_agent_background,
        args=(child_run.id, state),
        daemon=True,
    ).start()

    return {
        "child_run_id": child_run.id,
        "parent_run_id": run_id,
        "forked_from_step_index": from_step,
        "override": {
            "message_index": payload.message_index,
            "original_content": original_content,
            "new_content": payload.new_content,
        },
        "status": "RUNNING",
    }


@app.get("/tools")
def list_tools():
    return REGISTRY.list_specs()


@app.post("/tools/{name}")
def call_tool(name: str, payload: dict):
    try:
        return run_tool(REGISTRY, name, payload)
    except ToolNotFound:
        raise HTTPException(status_code=404, detail=f"Unknown tool: {name}")
    except ToolInputError as e:
        raise HTTPException(status_code=400, detail={"error": "invalid_args", "issues": e.errors})
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/runs/{run_id}/tools/{tool_name}")
def call_tool_for_run(
    run_id: int,
    tool_name: str,
    payload: dict,
    db: Session = Depends(get_db),
):
    last = (
        db.query(Step)
        .filter(Step.run_id == run_id)
        .order_by(Step.step_index.desc())
        .first()
    )
    next_index = (last.step_index + 1) if last else 0
    budgets = Budgets(max_steps=50, max_retries=1)

    add_step_budgeted(
        db,
        budgets,
        run_id=run_id,
        step_index=next_index,
        kind="TOOL_CALL",
        input_json={"tool": tool_name, "args": payload},
        status="RUNNING",
    )

    try:
        result = run_tool(REGISTRY, tool_name, payload)
        add_step_budgeted(
            db,
            budgets,
            run_id=run_id,
            step_index=next_index + 1,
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
            step_index=next_index + 1,
            kind="TOOL_RESULT",
            output_json={"tool": tool_name, "error": str(e)},
            status="ERROR",
        )
        raise
