from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from typing import Any


def primitive_type(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int) and not isinstance(value, bool):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _type_union(a: Any, b: Any) -> list[str]:
    def flatten(value: Any) -> list[str]:
        if isinstance(value, list):
            return [str(x) for x in value]
        return [str(value)]

    return sorted(set(flatten(a)) | set(flatten(b)))


def merge_schema(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    if a.get("type") != b.get("type"):
        return {"type": _type_union(a.get("type"), b.get("type"))}

    kind = a.get("type")
    if kind == "object":
        result = {"type": "object", "properties": {}}
        a_props = a.get("properties", {})
        b_props = b.get("properties", {})
        all_keys = sorted(set(a_props) | set(b_props))
        for key in all_keys:
            if key in a_props and key in b_props:
                result["properties"][key] = merge_schema(a_props[key], b_props[key])
            elif key in a_props:
                result["properties"][key] = deepcopy(a_props[key])
            else:
                result["properties"][key] = deepcopy(b_props[key])
        return result

    if kind == "array":
        if "items" in a and "items" in b:
            return {"type": "array", "items": merge_schema(a["items"], b["items"])}
        return {"type": "array", "items": deepcopy(a.get("items") or b.get("items") or {"type": "unknown"})}

    return {"type": kind}


def extract_schema(value: Any, *, array_sample_limit: int = 20) -> dict[str, Any]:
    kind = primitive_type(value)
    if kind == "object":
        return {
            "type": "object",
            "properties": {str(k): extract_schema(v, array_sample_limit=array_sample_limit) for k, v in sorted(value.items())},
        }
    if kind == "array":
        if not value:
            return {"type": "array", "items": {"type": "unknown"}}
        item_schema = extract_schema(value[0], array_sample_limit=array_sample_limit)
        for item in value[1:array_sample_limit]:
            item_schema = merge_schema(item_schema, extract_schema(item, array_sample_limit=array_sample_limit))
        return {"type": "array", "items": item_schema}
    return {"type": kind}


def schema_hash(schema: dict[str, Any]) -> str:
    canonical = json.dumps(schema, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def flatten_schema(schema: dict[str, Any], prefix: str = "") -> dict[str, str | list[str]]:
    output: dict[str, str | list[str]] = {}
    kind = schema.get("type", "unknown")
    if kind == "object":
        for key, child in schema.get("properties", {}).items():
            path = f"{prefix}.{key}" if prefix else key
            output.update(flatten_schema(child, path))
        if not schema.get("properties") and prefix:
            output[prefix] = "object"
        return output
    if kind == "array":
        array_path = f"{prefix}[]" if prefix else "[]"
        items = schema.get("items", {"type": "unknown"})
        if items.get("type") in {"object", "array"}:
            output.update(flatten_schema(items, array_path))
        else:
            output[array_path] = items.get("type", "unknown")
        return output
    if prefix:
        output[prefix] = kind
    return output


def flatten_values(value: Any, prefix: str = "") -> dict[str, Any]:
    output: dict[str, Any] = {}
    if isinstance(value, dict):
        for key, child in value.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            output.update(flatten_values(child, path))
        return output
    if isinstance(value, list):
        if not value:
            if prefix:
                output[f"{prefix}[]"] = []
            return output
        # Use the first representative element for rename/move evidence.
        return flatten_values(value[0], f"{prefix}[]")
    if prefix:
        output[prefix] = value
    return output
