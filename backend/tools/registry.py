from __future__ import annotations
from typing import Any, Dict
from pydantic import ValidationError

from .base import Tool

class ToolNotFound(Exception): ...
class ToolInputError(Exception):
    def __init__(self, errors):
        super().__init__("Invalid tool args")
        self.errors = errors

class ToolRegistry:
    def __init__(self) -> None:
        self._tools: Dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool:
        if name not in self._tools:
            raise ToolNotFound(name)
        return self._tools[name]

    def list_specs(self) -> list[dict]:
        return [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": t.Input.model_json_schema(),
            }
            for t in self._tools.values()
        ]

def run_tool(registry: ToolRegistry, name: str, raw_args: dict) -> Any:
    tool = registry.get(name)
    try:
        args = tool.Input.model_validate(raw_args)
    except ValidationError as e:
        raise ToolInputError(e.errors())
    return tool.run(args)