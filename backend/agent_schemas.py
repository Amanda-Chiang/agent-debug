from __future__ import annotations
from typing import Any, Dict, Literal, Optional
from pydantic import BaseModel, model_validator


class AgentAction(BaseModel):
    action: Literal["tool", "final"]
    tool_name: Optional[str] = None
    args: Optional[Dict[str, Any]] = None
    final: Optional[str] = None

    @model_validator(mode="after")
    def _check_consistency(self):
        if self.action == "tool":
            if not self.tool_name:
                raise ValueError("tool_name required when action='tool'")
            if self.args is None:
                raise ValueError("args required when action='tool'")
        if self.action == "final":
            if not self.final:
                raise ValueError("final required when action='final'")
        return self