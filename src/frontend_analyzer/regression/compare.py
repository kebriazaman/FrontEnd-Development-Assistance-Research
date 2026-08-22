from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from frontend_analyzer.config import AnalyzerConfig
from frontend_analyzer.models import RegressionCheck


BAD_RENDER_TOKENS = ("undefined", "null", "nan", "[object object]")


def compare_dom(baseline: dict[str, Any], candidate: dict[str, Any]) -> RegressionCheck:
    base_nodes = {item["key"]: item for item in baseline.get("dom", [])}
    cand_nodes = {item["key"]: item for item in candidate.get("dom", [])}
    missing = sorted(set(base_nodes) - set(cand_nodes))
    blanked = []
    for key in set(base_nodes) & set(cand_nodes):
        old = str(base_nodes[key].get("text", "")).strip()
        new = str(cand_nodes[key].get("text", "")).strip()
        if old and not new and base_nodes[key].get("tag") in {"h1", "h2", "h3", "h4", "h5", "h6", "button", "td", "th", "a"}:
            blanked.append(key)
    # Critical loss only. Generic sections can legitimately change after an API update.
    critical_missing = [
        key for key in missing if base_nodes[key].get("tag") in {"button", "input", "select", "textarea", "table", "h1", "h2", "h3", "a"}
    ]
    status = "FAIL" if critical_missing or blanked else "PASS"
    return RegressionCheck(
        name="dom",
        status=status,
        summary=(
            "Important DOM structure is preserved."
            if status == "PASS"
            else f"Missing critical elements={len(critical_missing)}, blanked important elements={len(blanked)}."
        ),
        evidence={"missing_keys": missing[:100], "critical_missing": critical_missing[:100], "blanked": blanked[:100]},
    )


def compare_runtime(baseline: dict[str, Any], candidate: dict[str, Any]) -> RegressionCheck:
    base_errors = set(baseline.get("console_errors", []) + baseline.get("page_errors", []))
    candidate_errors = candidate.get("console_errors", []) + candidate.get("page_errors", [])
    new_errors = [item for item in candidate_errors if item not in base_errors]
    nav = candidate.get("navigation_error")
    if nav:
        new_errors.append(f"navigation: {nav}")
    if not candidate.get("api_response_seen"):
        new_errors.append("Expected affected API request was not observed in candidate browser run.")
    status = "FAIL" if new_errors else "PASS"
    return RegressionCheck(
        name="runtime",
        status=status,
        summary="No new browser/runtime errors and the affected API was exercised." if status == "PASS" else f"{len(new_errors)} runtime/test-environment problems detected.",
        evidence={"new_errors": new_errors[:100], "baseline_errors": list(base_errors)[:100], "api_response_seen": candidate.get("api_response_seen")},
    )


def compare_layout(baseline: dict[str, Any], candidate: dict[str, Any]) -> RegressionCheck:
    base = {json.dumps(item, sort_keys=True) for item in baseline.get("layout_issues", [])}
    candidate_issues = candidate.get("layout_issues", [])
    new_issues = [item for item in candidate_issues if json.dumps(item, sort_keys=True) not in base]
    status = "FAIL" if new_issues else "PASS"
    return RegressionCheck(
        name="layout",
        status=status,
        summary="No new overflow/off-screen layout problems." if status == "PASS" else f"{len(new_issues)} new layout problems detected.",
        evidence={"new_layout_issues": new_issues, "baseline_layout_issues": baseline.get("layout_issues", [])},
    )

def compare_accessibility(config: AnalyzerConfig, baseline: dict[str, Any], candidate: dict[str, Any]) -> RegressionCheck:
    base = baseline.get("accessibility", {})
    cand = candidate.get("accessibility", {})
    if not cand.get("available"):
        return RegressionCheck(
            name="accessibility",
            status="FAIL" if config.strict_accessibility else "SKIP",
            summary="Accessibility scan unavailable: " + str(cand.get("reason", "axe-core unavailable")),
            evidence=cand,
        )
    base_keys = _violation_keys(base.get("violations", [])) if base.get("available") else set()
    new_violations = []
    for violation in cand.get("violations", []):
        key = _violation_key(violation)
        if key not in base_keys:
            new_violations.append(violation)
    serious = [v for v in new_violations if v.get("impact") in {"serious", "critical"}]
    status = "FAIL" if serious else ("WARN" if new_violations else "PASS")
    return RegressionCheck(
        name="accessibility",
        status=status,
        summary=(
            "No new accessibility violations."
            if status == "PASS"
            else f"New accessibility violations={len(new_violations)}, serious/critical={len(serious)}."
        ),
        evidence={"new_violations": new_violations},
    )


def compare_visual(config: AnalyzerConfig, baseline_path: Path, candidate_path: Path, diff_path: Path) -> RegressionCheck:
    try:
        from PIL import Image, ImageChops  # type: ignore
    except ImportError:
        return RegressionCheck(
            name="visual",
            status="SKIP",
            summary="Pillow is not installed; visual pixel comparison was skipped.",
        )
    if not baseline_path.exists() or not candidate_path.exists():
        return RegressionCheck(
            name="visual",
            status="FAIL",
            summary="One or both screenshots are missing.",
            evidence={"baseline": str(baseline_path), "candidate": str(candidate_path)},
        )
    a = Image.open(baseline_path).convert("RGB")
    b = Image.open(candidate_path).convert("RGB")
    size_changed = a.size != b.size
    if size_changed:
        # Pad both to a common canvas rather than distorting by resizing.
        width, height = max(a.width, b.width), max(a.height, b.height)
        aa = Image.new("RGB", (width, height), (255, 255, 255))
        bb = Image.new("RGB", (width, height), (255, 255, 255))
        aa.paste(a, (0, 0)); bb.paste(b, (0, 0))
        a, b = aa, bb
    # Count pixels where at least one channel exceeds the configured threshold.
    pixels_a = a.load(); pixels_b = b.load()
    changed = 0
    total = a.width * a.height
    threshold = config.visual_pixel_channel_threshold
    diff = Image.new("RGB", a.size, (0, 0, 0))
    diff_pixels = diff.load()
    for y in range(a.height):
        for x in range(a.width):
            pa, pb = pixels_a[x, y], pixels_b[x, y]
            delta = tuple(abs(pa[i] - pb[i]) for i in range(3))
            if max(delta) > threshold:
                changed += 1
                diff_pixels[x, y] = delta
    ratio = changed / total if total else 0.0
    diff_path.parent.mkdir(parents=True, exist_ok=True)
    diff.save(diff_path)
    status = "FAIL" if ratio > config.visual_diff_threshold else "PASS"
    return RegressionCheck(
        name="visual",
        status=status,
        summary=f"Visual changed-pixel ratio={ratio:.4f}; allowed={config.visual_diff_threshold:.4f}.",
        evidence={
            "changed_pixel_ratio": ratio,
            "threshold": config.visual_diff_threshold,
            "size_changed": size_changed,
            "baseline_size": list(Image.open(baseline_path).size),
            "candidate_size": list(Image.open(candidate_path).size),
            "diff_image": str(diff_path),
        },
    )


def data_binding_check(
    changes: list[dict[str, Any]],
    old_payload: Any,
    new_payload: Any,
    baseline: dict[str, Any],
    candidate: dict[str, Any],
) -> RegressionCheck:
    baseline_text = str(baseline.get("body_text", ""))
    candidate_text = str(candidate.get("body_text", ""))
    failures = []
    evidence = []
    for change in changes:
        old_path = change.get("old_path")
        new_path = change.get("new_path")
        old_value = _get_path(old_payload, old_path) if old_path else None
        new_value = _get_path(new_payload, new_path) if new_path else None
        old_scalar = _display_scalar(old_value)
        new_scalar = _display_scalar(new_value)
        was_visible = bool(old_scalar and _contains_value(baseline_text, old_scalar))
        now_visible = bool(new_scalar and _contains_value(candidate_text, new_scalar))
        item = {
            "kind": change.get("kind"),
            "old_path": old_path,
            "new_path": new_path,
            "old_value": old_scalar,
            "new_value": new_scalar,
            "old_value_was_visible": was_visible,
            "new_value_is_visible": now_visible,
        }
        if was_visible and new_path and new_scalar and not now_visible:
            failures.append({**item, "reason": "A value that was rendered in the stable UI is no longer rendered from its mapped new field."})
        if was_visible and not new_path and old_scalar:
            dangling = _detect_dangling_removed_binding(old_scalar, baseline.get("dom", []), candidate.get("dom", []))
            if dangling:
                failures.append({**item, "reason": "Removed API value disappeared but its UI label/container appears to remain as dangling content.", "dangling_nodes": dangling})
        evidence.append(item)

    lower = candidate_text.lower()
    bad_tokens = [token for token in BAD_RENDER_TOKENS if token in lower]
    if bad_tokens:
        failures.append({"reason": "Broken placeholder/runtime values are visible in the candidate UI.", "tokens": bad_tokens})
    status = "FAIL" if failures else "PASS"
    return RegressionCheck(
        name="data_binding",
        status=status,
        summary="Changed API data remains bound to visible UI where expected." if status == "PASS" else f"{len(failures)} data-binding problems detected.",
        evidence={"field_evidence": evidence, "failures": failures},
    )


def _detect_dangling_removed_binding(old_scalar: str, baseline_nodes: list[dict[str, Any]], candidate_nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    candidate_by_key = {node.get("key"): node for node in candidate_nodes}
    output = []
    for old_node in baseline_nodes:
        old_text = str(old_node.get("text", ""))
        if not _contains_value(old_text, old_scalar):
            continue
        new_node = candidate_by_key.get(old_node.get("key"))
        if not new_node:
            # Removing the data-bearing element is a legitimate response to a field removal.
            continue
        new_text = str(new_node.get("text", "")).strip()
        expected_dangling = old_text.replace(old_scalar, "").strip()
        if expected_dangling and new_text == expected_dangling:
            output.append({"key": old_node.get("key"), "before": old_text, "after": new_text})
    return output


def _contains_value(text: str, scalar: str) -> bool:
    if scalar in text:
        return True
    # Numeric UI formatting frequently inserts currency symbols or separators. Compare a
    # punctuation-light representation as a secondary signal.
    compact_text = "".join(ch.lower() for ch in text if ch.isalnum() or ch in {".", "-"})
    compact_scalar = "".join(ch.lower() for ch in scalar if ch.isalnum() or ch in {".", "-"})
    return bool(compact_scalar and compact_scalar in compact_text)


def _get_path(payload: Any, path: str | None) -> Any:
    if payload is None or not path:
        return None
    current = payload
    parts = path.split(".")
    for raw in parts:
        is_array = raw.endswith("[]")
        key = raw[:-2] if is_array else raw
        if isinstance(current, dict):
            current = current.get(key)
        else:
            return None
        if is_array:
            if not isinstance(current, list) or not current:
                return None
            current = current[0]
    return current


def _display_scalar(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (str, int, float)):
        return str(value)
    return None


def _violation_key(v: dict[str, Any]) -> tuple:
    targets = tuple(sorted(str(x) for x in v.get("nodes", [])))
    return (v.get("id"), targets)


def _violation_keys(values: list[dict[str, Any]]) -> set[tuple]:
    return {_violation_key(v) for v in values}
