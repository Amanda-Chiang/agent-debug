from __future__ import annotations
from typing import Any, Type
from pydantic import BaseModel

class Tool:
    name: str
    description: str
    Input: Type[BaseModel]

    def run(self, args: BaseModel) -> Any:
        raise NotImplementedError