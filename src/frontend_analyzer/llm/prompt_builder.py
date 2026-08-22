from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from frontend_analyzer.config import AnalyzerConfig


SYSTEM_INSTRUCTIONS = """You are the code-adaptation module of a development-time frontend maintenance research framework.
Your job is to adapt ONLY frontend JavaScript/JSX code that is demonstrably affected by an observed REST/JSON API response-schema change.

Hard constraints:
1. Do not change backend code.
2. Do not modify unrelated frontend files.
3. Preserve the existing UI structure and behavior unless the API change requires a safe adaptation.
4. Preserve loading, success, empty, and error states.
5. Handle null, undefined, removed, moved, renamed, and type-changed data safely.
6. Do not invent backend fields that do not exist in the new schema/payload.
7. Prefer minimal focused changes.
8. Return STRICT JSON only. No markdown fences and no commentary outside JSON.

Required JSON shape:
{
  "summary": "short explanation",
  "changes": [
    {
      "path": "relative/path/from/project/root.jsx",
      "new_content": "COMPLETE replacement content for this file",
      "rationale": "why this file had to change"
    }
  ],
  "confidence": 0.0,
  "requires_manual_review": false,
  "notes": []
}

The `changes` array may be empty if no frontend code change is actually necessary. Never return partial snippets in `new_content`; return the complete file content for every file you change.
"""


def build_adaptation_prompt(
    config: AnalyzerConfig,
    run_dir: Path,
    *,
    feedback: dict[str, Any] | None = None,
) -> str:
    package = json.loads((run_dir / "affected_code_package.json").read_text(encoding="utf-8"))
    old_payload = _load_json(run_dir / "old_payload.json")
    new_payload = _load_json(run_dir / "new_payload.json")
    dependency_graph = _load_json(run_dir / "dependency_graph.json") or {"nodes": [], "edges": []}

    affected_files = sorted({item["file"] for item in package.get("snippets", [])})
    # Evidence can point at a file even when a snippet fallback failed; include that file too.
    affected_files.extend(
        item["file"] for item in package.get("evidence", []) if item.get("file") and item["file"] not in affected_files
    )
    file_context: dict[str, str] = {}
    for rel in affected_files:
        path = config.project_path / rel
        if path.exists() and path.is_file():
            try:
                file_context[rel] = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue

    focused_graph = _focused_graph_context(dependency_graph, set(affected_files), package.get("method"), package.get("endpoint"))

    payload = {
        "run_id": package.get("run_id"),
        "endpoint": {"method": package.get("method"), "path": package.get("endpoint")},
        "page_url": package.get("page_url"),
        "route": package.get("route"),
        "old_schema": package.get("old_schema"),
        "new_schema": package.get("new_schema"),
        "old_payload_sample": old_payload,
        "new_payload_sample": new_payload,
        "schema_changes": package.get("changes", []),
        "dependency_evidence": package.get("evidence", []),
        "focused_dependency_graph": focused_graph,
        "affected_snippets": package.get("snippets", []),
        "constraints": package.get("constraints", []),
        "allowed_files": sorted(file_context),
        "file_context": file_context,
        "feedback_from_previous_attempt": feedback,
    }
    return SYSTEM_INSTRUCTIONS + "\n<FDA_INPUT_JSON>\n" + json.dumps(payload, indent=2, ensure_ascii=False) + "\n</FDA_INPUT_JSON>\n"


def build_regression_reasoning_prompt(run_dir: Path, regression_report: dict[str, Any]) -> str:
    package = _load_json(run_dir / "affected_code_package.json")
    return """You are the supporting reasoning layer of a hybrid frontend regression evaluator.
Deterministic checks have already been executed. Do NOT override their pass/fail results.
Explain the likely UI regression cause, connect it to the API schema change and affected code, and give concise repair suggestions for the next refinement attempt.
Return plain text, maximum 500 words.

Evidence JSON:
""" + json.dumps({"affected_code": package, "regression_report": regression_report}, indent=2, ensure_ascii=False)


def _focused_graph_context(graph: dict[str, Any], affected_files: set[str], method: str | None, endpoint: str | None) -> dict[str, Any]:
    nodes_raw = graph.get("nodes", [])
    # DependencyGraph serialization may use a dict keyed by node id.
    if isinstance(nodes_raw, dict):
        nodes = list(nodes_raw.values())
    else:
        nodes = list(nodes_raw)
    endpoint_name = f"{method} {endpoint}" if method and endpoint else None
    selected_ids = set()
    for node in nodes:
        file_value = node.get("file")
        rel_match = False
        if file_value:
            try:
                rel = Path(file_value).as_posix()
                rel_match = any(rel.endswith(item) for item in affected_files)
            except Exception:
                pass
        if rel_match or (endpoint_name and node.get("name") == endpoint_name):
            selected_ids.add(node.get("id"))
    edges = [edge for edge in graph.get("edges", []) if edge.get("source") in selected_ids or edge.get("target") in selected_ids or edge.get("from") in selected_ids or edge.get("to") in selected_ids]
    # One-hop edge neighbors make state/prop/call relationships understandable without sending the whole graph.
    for edge in edges:
        selected_ids.add(edge.get("source") or edge.get("from")); selected_ids.add(edge.get("target") or edge.get("to"))
    return {
        "nodes": [node for node in nodes if node.get("id") in selected_ids],
        "edges": [edge for edge in graph.get("edges", []) if (edge.get("source") or edge.get("from")) in selected_ids and (edge.get("target") or edge.get("to")) in selected_ids],
    }


def _load_json(path: Path) -> Any:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))
