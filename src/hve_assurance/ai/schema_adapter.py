"""Convert pydantic JSON Schemas into the strict structured-output form required by
Groq (``strict: true``) and Azure OpenAI.

Strict mode rules (Groq docs, structured-outputs; Azure equivalent):
* every object property is listed in ``required``;
* every object has ``additionalProperties: false``;
* fields whose type allows ``None`` keep their ``null`` union (pydantic emits it); fields that merely have a
  default become required and non-null, so the model must send a real value that pydantic will accept;
* only a core keyword subset is supported, so ``default``, ``format``, ``title``,
  ``examples``, numeric bounds and similar annotations are removed.
"""

from __future__ import annotations

import copy
from typing import Any

from pydantic import BaseModel

KEEP_KEYS = {"type", "properties", "required", "additionalProperties", "items", "enum", "anyOf", "description",
             "$ref", "$defs", "const"}


def _strict(node: Any) -> Any:
    if isinstance(node, list):
        return [_strict(n) for n in node]
    if not isinstance(node, dict):
        return node
    out = {k: _strict(v) for k, v in node.items() if k in KEEP_KEYS or k == "properties"}
    if "properties" in node:
        props = {name: _strict(sub) for name, sub in node["properties"].items()}
        out["properties"] = props
        out["required"] = list(props)
        out["additionalProperties"] = False
        out.setdefault("type", "object")
    if "$defs" in node:
        out["$defs"] = {name: _strict(sub) for name, sub in node["$defs"].items()}
    # pydantic emits Optional[X] as anyOf [X, null]; collapse simple scalar unions into a type list
    if "anyOf" in out and all(set(s) <= {"type"} for s in out["anyOf"]):
        types = [s["type"] for s in out["anyOf"]]
        if all(isinstance(t, str) for t in types):
            out.pop("anyOf")
            out["type"] = types
    return out


def to_strict(model: type[BaseModel]) -> dict[str, Any]:
    """Strict JSON schema for ``model`` (a deep copy; the pydantic schema is untouched)."""
    return _strict(copy.deepcopy(model.model_json_schema()))


def response_format(model: type[BaseModel], strict: bool = True) -> dict[str, Any]:
    return {"type": "json_schema",
            "json_schema": {"name": model.__name__, "strict": strict, "schema": to_strict(model)}}
