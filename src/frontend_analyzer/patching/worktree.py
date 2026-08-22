from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

from frontend_analyzer.config import AnalyzerConfig
from frontend_analyzer.models import AdaptationResponse
from frontend_analyzer.util.jsonio import write_json_atomic


_COPY_IGNORE = shutil.ignore_patterns(
    ".git",
    ".fda",
    "node_modules",
    "dist",
    "build",
    "coverage",
    ".next",
    ".vite",
    "__pycache__",
)


class CandidateWorkspace:
    def __init__(self, config: AnalyzerConfig, run_id: str):
        self.config = config
        self.run_id = run_id
        self.root = config.worktree_path / run_id / "candidate"
        self.meta_dir = config.worktree_path / run_id

    def create(self, allowed_files: list[str]) -> Path:
        if self.root.exists():
            shutil.rmtree(self.root)
        self.meta_dir.mkdir(parents=True, exist_ok=True)
        shutil.copytree(self.config.project_path, self.root, ignore=_COPY_IGNORE)
        source_node_modules = self.config.project_path / "node_modules"
        target_node_modules = self.root / "node_modules"
        if source_node_modules.exists() and not target_node_modules.exists():
            try:
                target_node_modules.symlink_to(source_node_modules, target_is_directory=True)
            except OSError:
                if os.name == "nt":
                    # Windows symbolic links may require Developer Mode/admin rights. A directory
                    # junction normally works without those privileges and avoids copying a very
                    # large node_modules tree into every regression candidate.
                    result = subprocess.run(
                        ["cmd.exe", "/c", "mklink", "/J", str(target_node_modules), str(source_node_modules)],
                        capture_output=True,
                        text=True,
                    )
                    if result.returncode != 0:
                        raise RuntimeError(
                            "Could not link node_modules into the temporary candidate workspace. "
                            "Enable Windows Developer Mode or run npm install in the candidate. "
                            f"mklink output: {result.stdout} {result.stderr}"
                        )
                else:
                    # On other systems, validation can still work if dependencies are installed
                    # separately in the candidate workspace.
                    pass
        hashes = {}
        for rel in allowed_files:
            src = self.config.project_path / rel
            if src.exists() and src.is_file():
                hashes[rel] = sha256_file(src)
        write_json_atomic(self.meta_dir / "source_hashes.json", hashes)
        return self.root

    def apply(self, response: AdaptationResponse, allowed_files: set[str]) -> list[str]:
        changed: list[str] = []
        for change in response.changes:
            rel = _safe_relative(change.path)
            if rel not in allowed_files:
                raise ValueError(f"LLM attempted to modify unrelated file: {rel}")
            target = (self.root / rel).resolve()
            if self.root.resolve() not in target.parents and target != self.root.resolve():
                raise ValueError(f"Path escapes candidate workspace: {rel}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(change.new_content, encoding="utf-8")
            changed.append(rel)
        write_json_atomic(self.meta_dir / "changed_files.json", sorted(set(changed)))
        return sorted(set(changed))

    def reset_from_source(self, allowed_files: list[str]) -> None:
        for rel in allowed_files:
            src = self.config.project_path / rel
            dst = self.root / rel
            if src.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)

    def accept(self, *, force: bool = False) -> list[str]:
        hashes_path = self.meta_dir / "source_hashes.json"
        changed_path = self.meta_dir / "changed_files.json"
        if not hashes_path.exists() or not changed_path.exists():
            raise RuntimeError("Candidate workspace metadata is incomplete.")
        hashes = json.loads(hashes_path.read_text(encoding="utf-8"))
        changed = json.loads(changed_path.read_text(encoding="utf-8"))
        conflicts = []
        for rel in changed:
            current = self.config.project_path / rel
            expected = hashes.get(rel)
            if expected and current.exists() and sha256_file(current) != expected:
                conflicts.append(rel)
        if conflicts and not force:
            raise RuntimeError(
                "Developer source changed after this run. Refusing to overwrite: " + ", ".join(conflicts)
            )
        for rel in changed:
            src = self.root / rel
            dst = self.config.project_path / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        return changed

    def cleanup(self) -> None:
        parent = self.meta_dir
        if parent.exists():
            shutil.rmtree(parent)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_relative(value: str) -> str:
    path = Path(value)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"Unsafe file path: {value}")
    return path.as_posix()
