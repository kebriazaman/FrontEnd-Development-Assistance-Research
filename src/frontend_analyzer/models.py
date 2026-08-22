from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(slots=True)
class RuntimeApiEvent:
    event_id: str
    observed_at: str
    method: str
    url: str
    endpoint: str
    host: str
    status_code: int
    page_url: str | None
    route: str | None
    response_json: Any

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class SchemaChange:
    kind: str
    old_path: str | None = None
    new_path: str | None = None
    old_type: str | list[str] | None = None
    new_type: str | list[str] | None = None
    confidence: float | None = None
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ImportBinding:
    local_name: str
    imported_name: str
    source_module: str
    line: int


@dataclass(slots=True)
class FunctionSymbol:
    id: str
    name: str
    file: str
    start_line: int
    end_line: int
    kind: str
    source: str


@dataclass(slots=True)
class ApiCall:
    file: str
    line: int
    enclosing_symbol: str | None
    method: str
    endpoint: str
    raw_url: str
    callee: str


@dataclass(slots=True)
class FunctionCall:
    file: str
    line: int
    enclosing_symbol: str | None
    callee: str


@dataclass(slots=True)
class StateBinding:
    file: str
    line: int
    enclosing_symbol: str | None
    state_name: str
    setter_name: str


@dataclass(slots=True)
class FieldUse:
    file: str
    line: int
    enclosing_symbol: str | None
    expression: str
    root: str
    path: str
    leaf: str
    in_jsx: bool
    jsx_element: str | None = None


@dataclass(slots=True)
class RenderedComponent:
    file: str
    line: int
    enclosing_symbol: str | None
    component_name: str


@dataclass(slots=True)
class PropPass:
    file: str
    line: int
    enclosing_symbol: str | None
    component_name: str
    prop_name: str
    expression: str


@dataclass(slots=True)
class PropBinding:
    file: str
    line: int
    component_name: str
    prop_name: str


@dataclass(slots=True)
class FileAnalysis:
    file: str
    imports: list[ImportBinding] = field(default_factory=list)
    symbols: list[FunctionSymbol] = field(default_factory=list)
    api_calls: list[ApiCall] = field(default_factory=list)
    function_calls: list[FunctionCall] = field(default_factory=list)
    states: list[StateBinding] = field(default_factory=list)
    field_uses: list[FieldUse] = field(default_factory=list)
    rendered_components: list[RenderedComponent] = field(default_factory=list)
    prop_passes: list[PropPass] = field(default_factory=list)
    prop_bindings: list[PropBinding] = field(default_factory=list)


@dataclass(slots=True)
class AffectedEvidence:
    file: str
    symbol: str | None
    line: int | None
    reason: str
    field_expression: str | None = None
    dependency_path: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class AffectedSnippet:
    file: str
    symbol: str
    kind: str
    start_line: int
    end_line: int
    source: str
    reasons: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class AffectedCodePackage:
    run_id: str
    endpoint: str
    method: str
    page_url: str | None
    route: str | None
    old_schema: dict[str, Any]
    new_schema: dict[str, Any]
    changes: list[SchemaChange]
    evidence: list[AffectedEvidence]
    snippets: list[AffectedSnippet]
    constraints: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "endpoint": self.endpoint,
            "method": self.method,
            "page_url": self.page_url,
            "route": self.route,
            "old_schema": self.old_schema,
            "new_schema": self.new_schema,
            "changes": [item.to_dict() for item in self.changes],
            "evidence": [item.to_dict() for item in self.evidence],
            "snippets": [item.to_dict() for item in self.snippets],
            "constraints": self.constraints,
        }


@dataclass(slots=True)
class FileReplacement:
    path: str
    new_content: str
    rationale: str = ""

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FileReplacement":
        return cls(path=str(data["path"]), new_content=str(data["new_content"]), rationale=str(data.get("rationale", "")))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class AdaptationResponse:
    summary: str
    changes: list[FileReplacement]
    confidence: float | None = None
    requires_manual_review: bool = False
    notes: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AdaptationResponse":
        return cls(
            summary=str(data.get("summary", "LLM adaptation")),
            changes=[FileReplacement.from_dict(item) for item in data.get("changes", [])],
            confidence=float(data["confidence"]) if data.get("confidence") is not None else None,
            requires_manual_review=bool(data.get("requires_manual_review", False)),
            notes=[str(x) for x in data.get("notes", [])],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "summary": self.summary,
            "changes": [item.to_dict() for item in self.changes],
            "confidence": self.confidence,
            "requires_manual_review": self.requires_manual_review,
            "notes": self.notes,
        }


@dataclass(slots=True)
class CommandResult:
    name: str
    command: list[str]
    returncode: int | None
    stdout: str
    stderr: str
    status: str  # PASS | FAIL | SKIP | ERROR
    duration_seconds: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ValidationReport:
    passed: bool
    syntax: list[dict[str, Any]]
    commands: list[CommandResult]
    attempt: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "syntax": self.syntax,
            "commands": [item.to_dict() for item in self.commands],
            "attempt": self.attempt,
        }


@dataclass(slots=True)
class RegressionCheck:
    name: str
    status: str  # PASS | FAIL | WARN | SKIP
    summary: str
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class RegressionReport:
    passed: bool
    checks: list[RegressionCheck]
    state_results: dict[str, Any]
    llm_reasoning: str | None = None
    attempt: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "checks": [item.to_dict() for item in self.checks],
            "state_results": self.state_results,
            "llm_reasoning": self.llm_reasoning,
            "attempt": self.attempt,
        }
