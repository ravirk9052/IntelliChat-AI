"""Allowlisted, typed tool registry. Model supplied input is data, never executable code."""
import ast
import operator
from datetime import datetime, timezone
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class ToolCall(BaseModel):
    id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=64)
    arguments: dict[str, Any]


class CalculationArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expression: str = Field(min_length=1, max_length=160)


class ClockArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


_OPS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
}


def _calculate(expression: str) -> float:
    tree = ast.parse(expression, mode="eval")
    def visit(node: ast.AST) -> float:
        if isinstance(node, ast.Expression): return visit(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float): return float(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = visit(node.operand)
            return value if isinstance(node.op, ast.UAdd) else -value
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            left, right = visit(node.left), visit(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 8: raise ValueError("Exponent is too large.")
            result = _OPS[type(node.op)](left, right)
            if abs(result) > 1e15: raise ValueError("Result is too large.")
            return result
        raise ValueError("Only basic arithmetic expressions are supported.")
    return visit(tree)


class ToolSpec(BaseModel):
    name: str
    description: str
    parameters: dict[str, Any]
    argument_model: type[BaseModel]
    handler: Callable[[BaseModel], Any]


def _now(_: BaseModel) -> dict[str, str]:
    return {"utc": datetime.now(timezone.utc).isoformat()}


TOOLS: dict[str, ToolSpec] = {
    "calculator": ToolSpec(
        name="calculator", description="Evaluate a basic arithmetic expression.",
        parameters={"type": "object", "properties": {"expression": {"type": "string", "description": "Arithmetic expression, such as (12 + 4) / 2"}}, "required": ["expression"], "additionalProperties": False},
        argument_model=CalculationArgs, handler=lambda args: {"result": _calculate(args.expression)},
    ),
    "current_time": ToolSpec(
        name="current_time", description="Get the current time in UTC.",
        parameters={"type": "object", "properties": {}, "additionalProperties": False},
        argument_model=ClockArgs, handler=_now,
    ),
}


def public_tool_definitions(provider: str) -> list[dict[str, Any]]:
    """Translate registry definitions into the selected provider's supported schema."""
    if provider == "groq":
        return [{"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}} for t in TOOLS.values()]
    return [{"name": t.name, "description": t.description, "parameters": t.parameters} for t in TOOLS.values()]


def execute_tool(call: ToolCall) -> Any:
    spec = TOOLS.get(call.name)
    if spec is None:
        raise ValueError("Requested tool is not available.")
    args = spec.argument_model.model_validate(call.arguments)
    return spec.handler(args)
