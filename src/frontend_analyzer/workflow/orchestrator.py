from __future__ import annotations

import json
import traceback
from pathlib import Path
from typing import Any

from frontend_analyzer.config import AnalyzerConfig
from frontend_analyzer.llm.parser import parse_adaptation_response
from frontend_analyzer.llm.prompt_builder import build_adaptation_prompt, build_regression_reasoning_prompt
from frontend_analyzer.llm.providers import create_provider
from frontend_analyzer.patching.diff import generate_unified_diff
from frontend_analyzer.patching.worktree import CandidateWorkspace
from frontend_analyzer.regression.runner import HybridRegressionEvaluator
from frontend_analyzer.storage.database import AnalyzerDatabase
from frontend_analyzer.util.jsonio import write_json_atomic
from frontend_analyzer.validation.runner import StaticValidator


class WorkflowOrchestrator:
    """Runs the proposal workflow after affected-code localization is ready.

    affected-code package -> LLM -> temporary candidate -> static validation -> hybrid UI
    regression -> optional limited refinement -> developer review bundle.
    """

    def __init__(self, config: AnalyzerConfig):
        self.config = config
        self.provider = create_provider(config)

    def run(self, run_id: str) -> dict[str, Any]:
        run_dir = self.config.run_path / run_id
        if not run_dir.exists():
            raise FileNotFoundError(f"Unknown run: {run_id}")
        db = AnalyzerDatabase(self.config.db_path)
        try:
            return self._run(run_dir, run_id, db)
        except Exception as exc:
            db.update_run_status(run_id, "failed", "REJECT")
            write_json_atomic(
                run_dir / "pipeline_error.json",
                {"error": str(exc), "traceback": traceback.format_exc()},
            )
            raise
        finally:
            db.close()

    def _run(self, run_dir: Path, run_id: str, db: AnalyzerDatabase) -> dict[str, Any]:
        package = _load_json(run_dir / "affected_code_package.json")
        allowed_files = _allowed_files(package)
        if not allowed_files:
            # No code localization evidence is itself a review-worthy condition rather than a
            # reason to let an LLM roam the project.
            bundle = self._finalize(
                run_dir,
                run_id,
                db,
                recommendation="REVIEW",
                patch_text="",
                changed_files=[],
                adaptation=None,
                validation=None,
                regression=None,
                notes=["No localized frontend source files were found. The LLM was not allowed to inspect unrelated code."],
            )
            return bundle

        workspace = CandidateWorkspace(self.config, run_id)
        candidate_root = workspace.create(allowed_files)
        validator = StaticValidator(self.config)
        regression = HybridRegressionEvaluator(self.config)

        feedback: dict[str, Any] | None = None
        validation_refinements = 0
        regression_refinements = 0
        attempt = 0
        last_adaptation = None
        last_validation = None
        last_regression = None
        changed_files: list[str] = []

        while True:
            attempt += 1
            db.update_run_status(run_id, "llm_adapting")
            prompt = build_adaptation_prompt(self.config, run_dir, feedback=feedback)
            llm_dir = run_dir / "llm" / f"attempt-{attempt}"
            llm_dir.mkdir(parents=True, exist_ok=True)
            (llm_dir / "request.txt").write_text(prompt, encoding="utf-8")
            raw_response = self.provider.complete(prompt)
            (llm_dir / "raw_response.txt").write_text(raw_response, encoding="utf-8")
            adaptation = parse_adaptation_response(raw_response)
            write_json_atomic(llm_dir / "response.json", adaptation.to_dict())
            last_adaptation = adaptation

            workspace.reset_from_source(allowed_files)
            changed_files = workspace.apply(adaptation, set(allowed_files))
            patch_text = generate_unified_diff(self.config.project_path, candidate_root, changed_files)
            (run_dir / "patch.diff").write_text(patch_text, encoding="utf-8")

            db.update_run_status(run_id, "validating")
            validation_report = validator.run(candidate_root, changed_files, attempt=attempt)
            last_validation = validation_report
            validation_dir = run_dir / "validation"
            validation_dir.mkdir(parents=True, exist_ok=True)
            write_json_atomic(validation_dir / f"attempt-{attempt}.json", validation_report.to_dict())

            if not validation_report.passed:
                if validation_refinements < self.config.max_validation_refinements:
                    validation_refinements += 1
                    feedback = {
                        "kind": "static_validation_failure",
                        "instruction": "Correct the focused patch using these compiler/lint/test/build errors. Return complete replacement contents for allowed affected files only.",
                        "report": validation_report.to_dict(),
                    }
                    continue
                return self._finalize(
                    run_dir,
                    run_id,
                    db,
                    recommendation="REJECT",
                    patch_text=patch_text,
                    changed_files=changed_files,
                    adaptation=adaptation.to_dict(),
                    validation=validation_report.to_dict(),
                    regression=None,
                    notes=["Static validation did not pass within the configured limited refinement cycle."],
                )

            if not self.config.regression_enabled:
                return self._finalize(
                    run_dir,
                    run_id,
                    db,
                    recommendation="REVIEW",
                    patch_text=patch_text,
                    changed_files=changed_files,
                    adaptation=adaptation.to_dict(),
                    validation=validation_report.to_dict(),
                    regression=None,
                    notes=["Regression evaluation is disabled; developer review is required."],
                )

            db.update_run_status(run_id, "regression_testing")
            regression_report = regression.run(run_dir, candidate_root, attempt=attempt)
            last_regression = regression_report

            # The proposal uses LLM reasoning only as a supporting interpretation layer.
            reasoning_prompt = build_regression_reasoning_prompt(run_dir, regression_report.to_dict())
            try:
                reasoning = self.provider.complete(reasoning_prompt)
            except Exception as exc:
                reasoning = f"Regression reasoning unavailable: {exc}"
            regression_report.llm_reasoning = reasoning
            report_path = run_dir / "regression" / f"attempt-{attempt}" / "report.json"
            write_json_atomic(report_path, regression_report.to_dict())

            if not regression_report.passed:
                if regression_refinements < self.config.max_regression_refinements:
                    regression_refinements += 1
                    feedback = {
                        "kind": "hybrid_regression_failure",
                        "instruction": "Refine the focused adaptation. Deterministic regression checks found UI degradation. Use the evidence and preserve the previous stable UI behavior with the new API contract.",
                        "regression_report": regression_report.to_dict(),
                        "supporting_reasoning": reasoning,
                    }
                    continue
                return self._finalize(
                    run_dir,
                    run_id,
                    db,
                    recommendation="REJECT",
                    patch_text=patch_text,
                    changed_files=changed_files,
                    adaptation=adaptation.to_dict(),
                    validation=validation_report.to_dict(),
                    regression=regression_report.to_dict(),
                    notes=["Hybrid frontend regression remained after the configured limited refinement cycle."],
                )

            warnings = [check for check in regression_report.checks if check.status in {"WARN", "SKIP"}]
            recommendation = "REVIEW" if warnings or adaptation.requires_manual_review else "ACCEPT"
            return self._finalize(
                run_dir,
                run_id,
                db,
                recommendation=recommendation,
                patch_text=patch_text,
                changed_files=changed_files,
                adaptation=adaptation.to_dict(),
                validation=validation_report.to_dict(),
                regression=regression_report.to_dict(),
                notes=["Patch passed static validation and hybrid frontend regression evaluation."],
            )

    def _finalize(
        self,
        run_dir: Path,
        run_id: str,
        db: AnalyzerDatabase,
        *,
        recommendation: str,
        patch_text: str,
        changed_files: list[str],
        adaptation: dict[str, Any] | None,
        validation: dict[str, Any] | None,
        regression: dict[str, Any] | None,
        notes: list[str],
    ) -> dict[str, Any]:
        package = _load_json(run_dir / "affected_code_package.json")
        bundle = {
            "run_id": run_id,
            "status": "review_ready",
            "recommendation": recommendation,
            "schema_change": package.get("changes", []),
            "endpoint": {"method": package.get("method"), "path": package.get("endpoint")},
            "page_url": package.get("page_url"),
            "route": package.get("route"),
            "affected_evidence": package.get("evidence", []),
            "changed_files": changed_files,
            "adaptation": adaptation,
            "patch_file": str(run_dir / "patch.diff"),
            "candidate_root": str(self.config.worktree_path / run_id / "candidate"),
            "validation": validation,
            "regression": regression,
            "developer_actions": ["ACCEPT", "DECLINE", "MANUAL_REVIEW"],
            "notes": notes,
        }
        write_json_atomic(run_dir / "review_bundle.json", bundle)
        db.update_run_status(run_id, "review_ready", recommendation)
        return bundle


def _allowed_files(package: dict[str, Any]) -> list[str]:
    files = []
    for snippet in package.get("snippets", []):
        rel = snippet.get("file")
        if not rel:
            continue
        path = Path(rel)
        # Snippets should be relative; skip absolutes and normalize separators for Windows.
        if path.is_absolute():
            continue
        rel = path.as_posix()
        if rel not in files:
            files.append(rel)
    for evidence in package.get("evidence", []):
        rel = evidence.get("file")
        if not rel:
            continue
        path = Path(rel)
        # The locator may store absolute paths in evidence while snippets are relative.
        if path.is_absolute():
            continue
        rel = path.as_posix()
        if rel not in files:
            files.append(rel)
    return sorted(files)


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))
