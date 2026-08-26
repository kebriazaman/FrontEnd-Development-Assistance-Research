from __future__ import annotations

import json
import os
import shlex
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


def split_command(value: str) -> list[str]:
    """Split a configured command on POSIX and Windows without eating Windows backslashes."""
    if os.name != "nt":
        return shlex.split(value)
    tokens = shlex.split(value, posix=False)
    cleaned: list[str] = []
    for token in tokens:
        if len(token) >= 2 and token[0] == token[-1] and token[0] in {"'", '"'}:
            token = token[1:-1]
        cleaned.append(token)
    return cleaned


@dataclass(slots=True)
class ValidationCommandConfig:
    name: str
    command: list[str]
    required: bool = True
    timeout_seconds: int = 180

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ValidationCommandConfig":
        command = data.get("command", [])
        if isinstance(command, str):
            command = split_command(command)
        return cls(
            name=str(data["name"]),
            command=list(command),
            required=bool(data.get("required", True)),
            timeout_seconds=int(data.get("timeout_seconds", 180)),
        )


@dataclass(slots=True)
class AnalyzerConfig:
    project_name: str
    project_root: str
    source_roots: list[str] = field(default_factory=lambda: ["src"])
    allowed_api_hosts: list[str] = field(default_factory=list)
    proxy_port: int = 8080
    state_dir: str = ".fda"
    max_json_bytes: int = 2_000_000
    source_extensions: list[str] = field(default_factory=lambda: [".js", ".jsx", ".mjs", ".cjs"])
    ignored_dirs: list[str] = field(
        default_factory=lambda: ["node_modules", ".git", "dist", "build", "coverage", ".next", ".vite", ".fda"]
    )
    http_client_names: list[str] = field(
        default_factory=lambda: ["axios", "api", "apiClient", "client", "http", "httpClient"]
    )

    # Full workflow / LLM settings.
    auto_pipeline: bool = True
    llm_provider: str = "command"  # command | openai | mock
    llm_model: str = ""
    llm_command: list[str] = field(default_factory=list)
    max_validation_refinements: int = 2
    max_regression_refinements: int = 2
    llm_timeout_seconds: int = 300

    # Candidate working-copy settings.
    worktree_dir_name: str = "worktrees"
    keep_candidate_worktrees: bool = True
    # Extra project roots that receive a copy of accepted files (relative to project_root or absolute).
    accept_mirror_roots: list[str] = field(default_factory=list)

    # Frontend validation. These run *against the temporary candidate copy*.
    validation_commands: list[ValidationCommandConfig] = field(
        default_factory=lambda: [
            ValidationCommandConfig("lint", ["npm", "run", "lint"], True, 180),
            ValidationCommandConfig("test", ["npm", "run", "test", "--", "--run"], True, 240),
            ValidationCommandConfig("build", ["npm", "run", "build"], True, 300),
        ]
    )

    # Browser regression settings. The command is started twice, once for baseline and once
    # for the adapted candidate. {port} is replaced at runtime.
    regression_enabled: bool = True
    dev_server_command: list[str] = field(
        default_factory=lambda: ["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", "{port}"]
    )
    baseline_port: int = 41730
    candidate_port: int = 41731
    server_start_timeout_seconds: int = 60
    browser: str = "chromium"
    browser_headless: bool = True
    viewport_width: int = 1440
    viewport_height: int = 900
    settle_ms: int = 700
    loading_capture_ms: int = 300
    loading_response_delay_ms: int = 1800
    visual_diff_threshold: float = 0.035
    visual_pixel_channel_threshold: int = 24
    strict_accessibility: bool = True
    axe_core_path: str | None = None
    regression_states: list[str] = field(default_factory=lambda: ["success", "loading", "empty", "error"])

    # Optional state fixture directory. Files are named, for example:
    # GET__api_profile.empty.json or GET__api_profile.error.json.
    fixture_dir: str = ".fda/fixtures"

    @property
    def project_path(self) -> Path:
        return Path(self.project_root).expanduser().resolve()

    @property
    def state_path(self) -> Path:
        raw = Path(self.state_dir).expanduser()
        if raw.is_absolute():
            return raw
        return self.project_path / raw

    @property
    def event_path(self) -> Path:
        return self.state_path / "events"

    @property
    def run_path(self) -> Path:
        return self.state_path / "runs"

    @property
    def db_path(self) -> Path:
        return self.state_path / "analyzer.sqlite3"

    @property
    def worktree_path(self) -> Path:
        return self.state_path / self.worktree_dir_name

    @property
    def fixture_path(self) -> Path:
        raw = Path(self.fixture_dir).expanduser()
        if raw.is_absolute():
            return raw
        return self.project_path / raw

    @classmethod
    def load(cls, path: str | Path) -> "AnalyzerConfig":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        commands = data.get("validation_commands")
        if commands is not None:
            data["validation_commands"] = [ValidationCommandConfig.from_dict(item) for item in commands]
        for key in ("llm_command", "dev_server_command"):
            value = data.get(key)
            if isinstance(value, str):
                data[key] = split_command(value)
        return cls(**data)

    def save(self, path: str | Path) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
