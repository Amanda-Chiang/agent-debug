"""
Tests for replay state reconstruction logic.

Covers:
  - _apply_state_delta (pure function, no DB)
  - reconstruct_state_at_step (SQLite in-memory integration tests)

Run with:
    cd backend && python test_replay.py
"""
from __future__ import annotations

import os

# Must be set before any local import that chains to database.py
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import models
from budgets import Budgets
from state_snapshots import (
    _apply_state_delta,
    add_state_base_step,
    add_state_delta_step,
    reconstruct_state_at_step,
)
from steps import add_step


# ── Helpers ───────────────────────────────────────────────────────────────────

def make_db():
    """Fresh isolated in-memory SQLite session for each test."""
    engine = create_engine("sqlite:///:memory:")
    models.Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    return Session()


def make_run(db, prompt: str = "test prompt") -> models.Run:
    task = models.Task(prompt=prompt)
    db.add(task)
    db.commit()
    run = models.Run(task_id=task.id, status="RUNNING")
    db.add(run)
    db.commit()
    return run


# ── Pure function tests: _apply_state_delta ───────────────────────────────────

def test_apply_delta_appends_messages():
    state = {"messages": [{"role": "user", "content": "hi"}], "waiting": False, "budgets": {}}
    _apply_state_delta(state, {"messages_appended": [{"role": "assistant", "content": "hello"}]})
    assert len(state["messages"]) == 2
    assert state["messages"][1]["content"] == "hello"


def test_apply_delta_sets_waiting():
    state = {"messages": [], "waiting": False, "budgets": {}}
    _apply_state_delta(state, {"waiting": True})
    assert state["waiting"] is True


def test_apply_delta_updates_budgets():
    state = {"messages": [], "waiting": False, "budgets": {"steps_used": 1, "retries_used": 0}}
    _apply_state_delta(state, {"budgets": {"steps_used": 5, "retries_used": 1}})
    assert state["budgets"]["steps_used"] == 5
    assert state["budgets"]["retries_used"] == 1


def test_apply_delta_empty_messages_not_appended():
    """An empty messages_appended list should not change state["messages"]."""
    state = {"messages": [{"role": "user", "content": "hi"}], "waiting": False, "budgets": {}}
    _apply_state_delta(state, {"messages_appended": []})
    assert len(state["messages"]) == 1


def test_apply_delta_no_waiting_key_unchanged():
    """Omitting 'waiting' from the delta must not flip the flag."""
    state = {"messages": [], "waiting": True, "budgets": {}}
    _apply_state_delta(state, {"budgets": {"steps_used": 2}})
    assert state["waiting"] is True


# ── Integration tests: reconstruct_state_at_step ──────────────────────────────

def test_reconstruct_base_only():
    """A single STATE_BASE is reconstructed correctly at any K >= its index."""
    db = make_db()
    run = make_run(db)
    budgets = Budgets(max_steps=10, max_retries=1, steps_used=3)
    msgs = [{"role": "user", "content": "hello"}]

    add_state_base_step(db, budgets, run_id=run.id, messages=msgs, waiting=False)

    state = reconstruct_state_at_step(db, run.id, step_index=100)
    assert state["messages"] == msgs
    assert state["waiting"] is False
    assert state["budgets"]["steps_used"] == 3


def test_reconstruct_delta_cutoff():
    """
    With BASE at 0, DELTA-1 at 1, DELTA-2 at 2:
    reconstruct at K=1 should include only BASE + DELTA-1.
    """
    db = make_db()
    run = make_run(db)
    budgets = Budgets(max_steps=10, max_retries=1)

    add_state_base_step(
        db, budgets, run_id=run.id,
        messages=[{"role": "user", "content": "start"}],
        waiting=False,
    )
    add_state_delta_step(
        db, budgets, run_id=run.id,
        messages_appended=[{"role": "assistant", "content": "mid"}],
    )
    add_state_delta_step(
        db, budgets, run_id=run.id,
        messages_appended=[{"role": "user", "content": "after"}],
    )

    state = reconstruct_state_at_step(db, run.id, step_index=1)
    assert len(state["messages"]) == 2
    assert state["messages"][-1]["content"] == "mid"


def test_reconstruct_includes_all_deltas_up_to_k():
    """
    With BASE at 0, DELTA at 1, DELTA at 2:
    reconstruct at K=2 should include all three.
    """
    db = make_db()
    run = make_run(db)
    budgets = Budgets(max_steps=10, max_retries=1)

    add_state_base_step(
        db, budgets, run_id=run.id,
        messages=[{"role": "user", "content": "start"}],
        waiting=False,
    )
    add_state_delta_step(
        db, budgets, run_id=run.id,
        messages_appended=[{"role": "assistant", "content": "mid"}],
    )
    add_state_delta_step(
        db, budgets, run_id=run.id,
        messages_appended=[{"role": "user", "content": "after"}],
    )

    state = reconstruct_state_at_step(db, run.id, step_index=2)
    assert len(state["messages"]) == 3
    assert state["messages"][-1]["content"] == "after"


def test_reconstruct_waiting_flag_propagated():
    """A STATE_DELTA that flips waiting=True is reflected in output."""
    db = make_db()
    run = make_run(db)
    budgets = Budgets(max_steps=10, max_retries=1)

    add_state_base_step(db, budgets, run_id=run.id, messages=[], waiting=False)
    add_state_delta_step(db, budgets, run_id=run.id, waiting=True)

    state = reconstruct_state_at_step(db, run.id, step_index=1)
    assert state["waiting"] is True


def test_reconstruct_no_snapshots_raises():
    """A run with no STATE_BASE/STATE_DELTA steps should raise ValueError."""
    db = make_db()
    run = make_run(db)

    try:
        reconstruct_state_at_step(db, run.id, step_index=10)
        raise AssertionError("Expected ValueError")
    except ValueError:
        pass


def test_reconstruct_no_base_before_k_raises():
    """
    If only a STATE_DELTA exists before K (no STATE_BASE), it should raise
    because there is nothing to apply deltas onto.
    """
    db = make_db()
    run = make_run(db)

    # Insert a lone STATE_DELTA (no STATE_BASE) at step 0
    add_step(
        db,
        run_id=run.id,
        step_index=0,
        kind="STATE_DELTA",
        output_json={"delta": {"budgets": {"steps_used": 1}}},
        status="OK",
    )

    try:
        reconstruct_state_at_step(db, run.id, step_index=0)
        raise AssertionError("Expected ValueError")
    except ValueError:
        pass


def test_reconstruct_base_after_k_not_visible():
    """
    If STATE_BASE exists at step 5 but K=2, reconstruct should raise because
    there is no valid base at or before K.
    """
    db = make_db()
    run = make_run(db)
    budgets = Budgets(max_steps=10, max_retries=1)

    # Manually place some non-snapshot steps first to push the base to index 5
    for i in range(5):
        add_step(db, run_id=run.id, step_index=i, kind="LLM_REQUEST", status="OK")

    add_state_base_step(
        db, budgets, run_id=run.id,
        messages=[{"role": "user", "content": "late base"}],
        waiting=False,
    )

    try:
        reconstruct_state_at_step(db, run.id, step_index=2)
        raise AssertionError("Expected ValueError")
    except ValueError:
        pass


# ── Runner ────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    tests = [
        test_apply_delta_appends_messages,
        test_apply_delta_sets_waiting,
        test_apply_delta_updates_budgets,
        test_apply_delta_empty_messages_not_appended,
        test_apply_delta_no_waiting_key_unchanged,
        test_reconstruct_base_only,
        test_reconstruct_delta_cutoff,
        test_reconstruct_includes_all_deltas_up_to_k,
        test_reconstruct_waiting_flag_propagated,
        test_reconstruct_no_snapshots_raises,
        test_reconstruct_no_base_before_k_raises,
        test_reconstruct_base_after_k_not_visible,
    ]

    passed = 0
    failed = 0
    for t in tests:
        try:
            t()
            print(f"  ✅ {t.__name__}")
            passed += 1
        except Exception as e:
            print(f"  ❌ {t.__name__}: {e}")
            failed += 1

    print(f"\n{passed} passed, {failed} failed")
    if failed:
        raise SystemExit(1)
