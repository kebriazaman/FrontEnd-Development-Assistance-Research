from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from frontend_analyzer.config import AnalyzerConfig
from frontend_analyzer.models import RegressionCheck, RegressionReport
from frontend_analyzer.regression.compare import (
    compare_accessibility,
    compare_dom,
    compare_layout,
    compare_runtime,
    compare_visual,
    data_binding_check,
)
from frontend_analyzer.regression.fixtures import load_state_fixture
from frontend_analyzer.regression.server import ManagedDevServer
from frontend_analyzer.regression.snapshot import BrowserSnapshotter, SnapshotRequest
from frontend_analyzer.util.jsonio import write_json_atomic


class HybridRegressionEvaluator:
    def __init__(self, config: AnalyzerConfig):
        self.config = config

    def run(
        self,
        run_dir: Path,
        candidate_root: Path,
        *,
        attempt: int,
    ) -> RegressionReport:
        event = _load_json(run_dir / "runtime_event.json")
        package = _load_json(run_dir / "affected_code_package.json")
        old_payload = _load_json(run_dir / "old_payload.json")
        new_payload = _load_json(run_dir / "new_payload.json")
        changes = _load_json(run_dir / "schema_diff.json")
        route = package.get("route") or _route_from_page(package.get("page_url")) or "/"
        endpoint_path = urlparse(event.get("url", "")).path or package.get("endpoint")

        regression_root = run_dir / "regression" / f"attempt-{attempt}"
        baseline_root = regression_root / "baseline"
        candidate_out = regression_root / "candidate"
        state_results: dict[str, Any] = {}
        state_checks: list[RegressionCheck] = []

        # Original developer source + old API payload reconstructs the stable baseline; the
        # candidate source + new API payload represents the adapted UI.
        with ManagedDevServer(self.config, self.config.project_path, self.config.baseline_port) as baseline_server:
            with ManagedDevServer(self.config, candidate_root, self.config.candidate_port) as candidate_server:
                for state in self.config.regression_states:
                    old_state_payload = load_state_fixture(self.config, package["method"], package["endpoint"], state, old_payload)
                    new_state_payload = load_state_fixture(self.config, package["method"], package["endpoint"], state, new_payload)
                    status_code = 500 if state == "error" else 200
                    baseline_request = SnapshotRequest(
                        state=state,
                        page_url=baseline_server.base_url + route,
                        endpoint_path=endpoint_path,
                        payload={"error": "Synthetic regression error"} if state == "error" else old_state_payload,
                        status_code=status_code,
                    )
                    candidate_request = SnapshotRequest(
                        state=state,
                        page_url=candidate_server.base_url + route,
                        endpoint_path=endpoint_path,
                        payload={"error": "Synthetic regression error"} if state == "error" else new_state_payload,
                        status_code=status_code,
                    )
                    baseline = BrowserSnapshotter(self.config, self.config.project_path).capture(
                        baseline_request, baseline_root / state
                    )
                    candidate = BrowserSnapshotter(self.config, candidate_root).capture(
                        candidate_request, candidate_out / state
                    )
                    checks = [compare_dom(baseline, candidate), compare_layout(baseline, candidate), compare_runtime(baseline, candidate)]
                    if state == "success":
                        checks.append(data_binding_check(changes, old_payload, new_payload, baseline, candidate))
                    checks.append(compare_accessibility(self.config, baseline, candidate))
                    visual_check = compare_visual(
                        self.config,
                        Path(baseline["screenshot"]),
                        Path(candidate["screenshot"]),
                        regression_root / "diff" / f"{state}.png",
                    )
                    # A true field removal can legitimately remove data-bearing UI. Treat a large
                    # screenshot delta as evidence requiring review, not by itself as proof of a
                    # regression. Data-binding, DOM, runtime, state, layout and accessibility
                    # evidence still determine whether the adapted UI is broken.
                    pure_removal = bool(changes) and all(c.get("kind") == "field_removed" for c in changes)
                    if pure_removal and visual_check.status == "FAIL":
                        visual_check.status = "WARN"
                        visual_check.summary += " Visual change may be schema-required because the API field was removed."
                    checks.append(visual_check)
                    state_passed = all(check.status not in {"FAIL"} for check in checks)
                    state_results[state] = {
                        "passed": state_passed,
                        "checks": [check.to_dict() for check in checks],
                        "baseline_snapshot": str(baseline_root / state / "snapshot.json"),
                        "candidate_snapshot": str(candidate_out / state / "snapshot.json"),
                    }
                    state_checks.append(
                        RegressionCheck(
                            name=f"state:{state}",
                            status="PASS" if state_passed else "FAIL",
                            summary=f"{state.capitalize()} state {'preserved' if state_passed else 'regressed'}.",
                            evidence={"checks": [check.to_dict() for check in checks]},
                        )
                    )

        # Aggregate the proposal's six regression evidence categories across states.
        category_checks = _aggregate_categories(state_results)
        all_checks = category_checks + state_checks
        passed = all(check.status != "FAIL" for check in all_checks)
        report = RegressionReport(passed=passed, checks=all_checks, state_results=state_results, attempt=attempt)
        write_json_atomic(regression_root / "report.json", report.to_dict())
        return report


def _aggregate_categories(state_results: dict[str, Any]) -> list[RegressionCheck]:
    categories = ["dom", "data_binding", "layout", "visual", "runtime", "accessibility"]
    output = []
    for category in categories:
        matching = []
        for state, result in state_results.items():
            for check in result.get("checks", []):
                if check.get("name") == category:
                    matching.append({"state": state, **check})
        if not matching:
            continue
        if any(item["status"] == "FAIL" for item in matching):
            status = "FAIL"
        elif any(item["status"] == "WARN" for item in matching):
            status = "WARN"
        elif all(item["status"] == "SKIP" for item in matching):
            status = "SKIP"
        else:
            status = "PASS"
        output.append(
            RegressionCheck(
                name=category,
                status=status,
                summary=f"{category} across tested UI states: {status}.",
                evidence={"states": matching},
            )
        )
    # State validation is explicit in the proposal and is derived from the four controlled states.
    state_failed = [state for state, result in state_results.items() if not result.get("passed")]
    output.append(
        RegressionCheck(
            name="state_validation",
            status="FAIL" if state_failed else "PASS",
            summary="Loading, success, empty, and error states are preserved." if not state_failed else f"Regressions in states: {', '.join(state_failed)}.",
            evidence={"failed_states": state_failed},
        )
    )
    return output


def _route_from_page(page_url: str | None) -> str | None:
    if not page_url:
        return None
    parsed = urlparse(page_url)
    route = parsed.path or "/"
    if parsed.query:
        route += "?" + parsed.query
    return route


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))
