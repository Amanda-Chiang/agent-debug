# only supports + - * / () and numbers
from __future__ import annotations
import ast
import operator as op
from pydantic import BaseModel, Field

from .base import Tool

class CalculatorInput(BaseModel):
    expression: str = Field(..., description="Math like '2*(3+4)'")

_ALLOWED_BINOPS = {
    ast.Add: op.add,
    ast.Sub: op.sub,
    ast.Mult: op.mul,
    ast.Div: op.truediv,
}
_ALLOWED_UNARYOPS = {
    ast.UAdd: op.pos,
    ast.USub: op.neg,
}

def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_BINOPS:
        return _ALLOWED_BINOPS[type(node.op)](_eval(node.left), _eval(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _ALLOWED_UNARYOPS:
        return _ALLOWED_UNARYOPS[type(node.op)](_eval(node.operand))
    raise ValueError("Unsupported expression")

class CalculatorTool(Tool):
    name = "calculator"
    description = "Evaluate a basic arithmetic expression."
    Input = CalculatorInput

    def run(self, args: CalculatorInput) -> dict:
        tree = ast.parse(args.expression, mode="eval")
        value = _eval(tree)
        return {"expression": args.expression, "value": value}