from __future__ import annotations

import subprocess
import time
from pathlib import Path
from typing import Any

from frontend_analyzer.config import AnalyzerConfig, ValidationCommandConfig
from frontend_analyzer.models import CommandResult, ValidationReport
from frontend_analyzer.util.process import run_process


class StaticValidator:
    def __init__(self, config: AnalyzerConfig):
        self.config = config

    def run(self, candidate_root: Path, changed_files: list[str], *, attempt: int) -> ValidationReport:
        syntax_results = [self._check_syntax(candidate_root / rel, rel) for rel in changed_files]
        syntax_passed = all(item["status"] in {"PASS", "SKIP"} for item in syntax_results)
        command_results = [self._run_command(candidate_root, command) for command in self.config.validation_commands]
        commands_passed = all(
            result.status == "PASS" or (result.status == "SKIP" and not cfg.required)
            for result, cfg in zip(command_results, self.config.validation_commands)
        )
        return ValidationReport(
            passed=syntax_passed and commands_passed,
            syntax=syntax_results,
            commands=command_results,
            attempt=attempt,
        )

    def _check_syntax(self, path: Path, rel: str) -> dict[str, Any]:
        if path.suffix.lower() not in {".js", ".jsx", ".mjs", ".cjs"}:
            return {"file": rel, "status": "SKIP", "reason": "Not a JavaScript/JSX source file."}
        try:
            from frontend_analyzer.analysis.js_parser import JavaScriptParser
            parser = JavaScriptParser()
            tree = parser.parse(path.read_text(encoding="utf-8").encode("utf-8"))
            root = tree.root_node
            has_error = bool(getattr(root, "has_error", False))
            return {
                "file": rel,
                "status": "FAIL" if has_error else "PASS",
                "reason": "Tree-sitter parse contains syntax errors." if has_error else "JavaScript/JSX parsed successfully.",
            }
        except Exception as exc:
            return {"file": rel, "status": "FAIL", "reason": f"Syntax validation error: {exc}"}

    def _run_command(self, cwd: Path, config: ValidationCommandConfig) -> CommandResult:
        start = time.monotonic()
        if not config.command:
            return CommandResult(config.name, [], None, "", "", "SKIP", 0.0)
        try:
            result = run_process(
                config.command,
                cwd=cwd,
                text=True,
                capture_output=True,
                timeout=config.timeout_seconds,
            )
            status = "PASS" if result.returncode == 0 else "FAIL"
            return CommandResult(
                name=config.name,
                command=config.command,
                returncode=result.returncode,
                stdout=result.stdout[-20000:],
                stderr=result.stderr[-20000:],
                status=status,
                duration_seconds=round(time.monotonic() - start, 3),
            )
        except FileNotFoundError as exc:
            return CommandResult(
                name=config.name,
                command=config.command,
                returncode=None,
                stdout="",
                stderr=str(exc),
                status="FAIL" if config.required else "SKIP",
                duration_seconds=round(time.monotonic() - start, 3),
            )
        except subprocess.TimeoutExpired as exc:
            stdout = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            stderr = exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            return CommandResult(
                name=config.name,
                command=config.command,
                returncode=None,
                stdout=stdout[-20000:],
                stderr=(stderr + f"\nTimed out after {config.timeout_seconds}s")[-20000:],
                status="FAIL",
                duration_seconds=round(time.monotonic() - start, 3),
            )
