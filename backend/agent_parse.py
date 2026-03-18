from __future__ import annotations
import json
from typing import Tuple
from pydantic import ValidationError

from agent_schemas import AgentAction


class ActionParseError(Exception):
    pass


def parse_action(raw: str) -> AgentAction:
    """
    raw: model output (should be JSON). Raises ActionParseError on JSON/validation issues.
    """
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ActionParseError(f"Invalid JSON: {e}")

    try:
        return AgentAction.model_validate(obj)
    except ValidationError as e:
        # Keep errors readable for timeline
        raise ActionParseError(f"Schema validation failed: {e.errors()}")