from __future__ import annotations

from difflib import SequenceMatcher
from typing import Any

from frontend_analyzer.models import SchemaChange
from frontend_analyzer.schema.extractor import flatten_schema, flatten_values


def _leaf(path: str) -> str:
    return path.replace("[]", "").split(".")[-1]


def _types_compatible(a: Any, b: Any) -> bool:
    if a == b:
        return True
    numeric = {"integer", "number"}
    if a in numeric and b in numeric:
        return True
    if isinstance(a, list) and b in a:
        return True
    if isinstance(b, list) and a in b:
        return True
    return False


def _value_similarity(a: Any, b: Any) -> float:
    if a == b and a is not None:
        return 1.0
    if isinstance(a, str) and isinstance(b, str):
        return SequenceMatcher(None, a.lower(), b.lower()).ratio()
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if a == b:
            return 1.0
        scale = max(abs(float(a)), abs(float(b)), 1.0)
        return max(0.0, 1.0 - abs(float(a) - float(b)) / scale)
    return 0.0


def _rename_score(old_path: str, new_path: str, old_type: Any, new_type: Any, old_value: Any, new_value: Any) -> tuple[float, dict[str, float]]:
    name_score = SequenceMatcher(None, _leaf(old_path).lower(), _leaf(new_path).lower()).ratio()
    value_score = _value_similarity(old_value, new_value)
    type_score = 1.0 if _types_compatible(old_type, new_type) else 0.0
    # Same observed semantic value is strong evidence, type compatibility is mandatory-ish,
    # name similarity helps distinguish candidates.
    score = 0.50 * value_score + 0.30 * name_score + 0.20 * type_score
    return round(score, 4), {
        "value_similarity": round(value_score, 4),
        "name_similarity": round(name_score, 4),
        "type_compatibility": round(type_score, 4),
    }


def diff_schemas(old_schema: dict[str, Any], new_schema: dict[str, Any], old_payload: Any = None, new_payload: Any = None) -> list[SchemaChange]:
    old_fields = flatten_schema(old_schema)
    new_fields = flatten_schema(new_schema)
    old_values = flatten_values(old_payload) if old_payload is not None else {}
    new_values = flatten_values(new_payload) if new_payload is not None else {}

    removed = {path: old_fields[path] for path in old_fields.keys() - new_fields.keys()}
    added = {path: new_fields[path] for path in new_fields.keys() - old_fields.keys()}
    common = old_fields.keys() & new_fields.keys()

    changes: list[SchemaChange] = []
    for path in sorted(common):
        if old_fields[path] != new_fields[path]:
            changes.append(
                SchemaChange(
                    kind="type_changed",
                    old_path=path,
                    new_path=path,
                    old_type=old_fields[path],
                    new_type=new_fields[path],
                )
            )

    candidates: list[tuple[float, str, str, dict[str, float]]] = []
    for old_path, old_type in removed.items():
        for new_path, new_type in added.items():
            if not _types_compatible(old_type, new_type):
                continue
            score, evidence = _rename_score(
                old_path,
                new_path,
                old_type,
                new_type,
                old_values.get(old_path),
                new_values.get(new_path),
            )
            if score >= 0.62:
                candidates.append((score, old_path, new_path, evidence))

    matched_old: set[str] = set()
    matched_new: set[str] = set()
    for score, old_path, new_path, evidence in sorted(candidates, reverse=True):
        if old_path in matched_old or new_path in matched_new:
            continue
        kind = "field_renamed"
        old_parent = old_path.rsplit(".", 1)[0] if "." in old_path else ""
        new_parent = new_path.rsplit(".", 1)[0] if "." in new_path else ""
        if old_parent != new_parent:
            kind = "field_moved_or_restructured"
        changes.append(
            SchemaChange(
                kind=kind,
                old_path=old_path,
                new_path=new_path,
                old_type=removed[old_path],
                new_type=added[new_path],
                confidence=score,
                evidence=evidence,
            )
        )
        matched_old.add(old_path)
        matched_new.add(new_path)

    for path, field_type in sorted(removed.items()):
        if path not in matched_old:
            changes.append(SchemaChange(kind="field_removed", old_path=path, old_type=field_type))
    for path, field_type in sorted(added.items()):
        if path not in matched_new:
            changes.append(SchemaChange(kind="field_added", new_path=path, new_type=field_type))

    return changes
