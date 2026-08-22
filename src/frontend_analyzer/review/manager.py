from __future__ import annotations

import datetime as dt
import json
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
        self._decision(run_id, "accepted", {"files": changed, "forced": force})
        if not self.config.keep_candidate_worktrees:
            workspace.cleanup()
        return changed

    def decline(self, run_id: str) -> None:
        self.load(run_id)
        self._decision(run_id, "declined", {})
        if not self.config.keep_candidate_worktrees:
            CandidateWorkspace(self.config, run_id).cleanup()

    def _decision(self, run_id: str, decision: str, detail: dict[str, Any]) -> None:
        timestamp = dt.datetime.now(dt.timezone.utc).isoformat()
        record = {"run_id": run_id, "decision": decision, "decision_at": timestamp, **detail}
        write_json_atomic(self.config.run_path / run_id / "developer_decision.json", record)
        db = AnalyzerDatabase(self.config.db_path)
        try:
            db.set_decision(run_id, decision, timestamp)
        finally:
            db.close()
