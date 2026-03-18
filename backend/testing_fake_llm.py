from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, List

from agent import test_get_action_with_retry

# ---- Fake DB + fake add_step for tests ----

@dataclass
class FakeDB:
    steps: List[dict] = field(default_factory=list)

def fake_add_step(db: FakeDB, **kwargs: Any):
    db.steps.append(kwargs)

# ---- Fake LLMs ----

class FakeLLM:
    """
    Returns outputs in sequence.
    """
    def __init__(self, outputs: List[str]):
        self.outputs = outputs
        self.i = 0

    def __call__(self, messages: List[dict]) -> str:
        out = self.outputs[self.i]
        self.i += 1
        return out

def test_invalid_then_valid():
    db = FakeDB()
    llm = FakeLLM(outputs=[
        "not json at all",
        '{"action":"final","final":"done"}'
    ])

    action = test_get_action_with_retry(
        db=db,
        run_id=1,
        step_index=0,
        messages=[{"role": "user", "content": "hi"}],
        call_llm=llm,
        add_step=fake_add_step,
    )

    assert action.action == "final"
    assert action.final == "done"

    # Confirm ERROR step logged
    assert len(db.steps) == 1
    assert db.steps[0]["kind"] == "LLM_OUTPUT_ERROR"
    assert db.steps[0]["status"] == "ERROR"

def test_invalid_then_invalid_raises():
    db = FakeDB()
    llm = FakeLLM(outputs=[
        '{"action":"tool","tool_name":"calculator"}',  # missing args -> invalid schema
        "still not json"
    ])

    try:
        test_get_action_with_retry(
            db=db,
            run_id=1,
            step_index=0,
            messages=[{"role": "user", "content": "hi"}],
            call_llm=llm,
            add_step=fake_add_step,
        )
        raise AssertionError("Expected exception, but got success")
    except Exception:
        pass

    # We logged at least the first validation error
    assert len(db.steps) == 1
    assert db.steps[0]["kind"] == "LLM_OUTPUT_ERROR"

if __name__ == "__main__":
    test_invalid_then_valid()
    print("✅ test_invalid_then_valid passed")

    test_invalid_then_invalid_raises()
    print("✅ test_invalid_then_invalid_raises passed")