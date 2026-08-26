from __future__ import annotations

import datetime as dt
import json
import shutil
from pathlib import Path
from typing import Any

from frontend_analyzer.config import AnalyzerConfig
from frontend_analyzer.patching.worktree import CandidateWorkspace
from frontend_analyzer.storage.database import AnalyzerDatabase
from frontend_analyzer.util.jsonio import write_json_atomic


class ReviewManager:
    def __init__(self, config: AnalyzerConfig):
        self.config = config

    def load(self, run_id: str) -> dict[str, Any]:
        path = self.config.run_path / run_id / "review_bundle.json"
        if not path.exists():
            raise FileNotFoundError(f"Run is not ready for review: {run_id}")
        return json.loads(path.read_text(encoding="utf-8"))

    def accept(self, run_id: str, *, force: bool = False) -> list[str]:
        bundle = self.load(run_id)
        if bundle.get("recommendation") == "REJECT" and not force:
            raise RuntimeError("Regression/validation recommends REJECT. Use --force only after manual inspection.")
        workspace = CandidateWorkspace(self.config, run_id)
        changed = workspace.accept(force=force)
        mirrored_to = self._mirror_accepted_files(changed)
        self._decision(
            run_id,
            "accepted",
            {"files": changed, "forced": force, "mirrored_to": mirrored_to},
        )
        if not self.config.keep_candidate_worktrees:
            workspace.cleanup()
        return changed

    def decline(self, run_id: str) -> None:
        self.load(run_id)
        self._decision(run_id, "declined", {})
        if not self.config.keep_candidate_worktrees:
            CandidateWorkspace(self.config, run_id).cleanup()

    def _mirror_accepted_files(self, changed: list[str]) -> list[str]:
        """Copy accepted files from the primary project into configured mirror roots."""
        mirrored: list[str] = []
        if not changed or not self.config.accept_mirror_roots:
            return mirrored
        primary = self.config.project_path
        for raw in self.config.accept_mirror_roots:
            mirror = Path(raw).expanduser()
            if not mirror.is_absolute():
                mirror = (primary / mirror).resolve()
            else:
                mirror = mirror.resolve()
            if not mirror.exists() or not mirror.is_dir():
                print(f"[Review] Accept mirror skipped (missing): {mirror}")
                continue
            for rel in changed:
                src = primary / rel
                if not src.exists() or not src.is_file():
                    print(f"[Review] Accept mirror skipped missing primary file: {rel}")
                    continue
                dst = mirror / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
            mirrored.append(str(mirror))
            print(f"[Review] Mirrored accepted files to: {mirror}")
        return mirrored

    def _decision(self, run_id: str, decision: str, detail: dict[str, Any]) -> None:
        timestamp = dt.datetime.now(dt.timezone.utc).isoformat()
        record = {"run_id": run_id, "decision": decision, "decision_at": timestamp, **detail}
        write_json_atomic(self.config.run_path / run_id / "developer_decision.json", record)
        db = AnalyzerDatabase(self.config.db_path)
        try:
            db.set_decision(run_id, decision, timestamp)
        finally:
            db.close()
