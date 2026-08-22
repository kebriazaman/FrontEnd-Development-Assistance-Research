from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any


class AnalyzerDatabase:
    def __init__(self, db_path: str | Path):
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def close(self) -> None:
        self.conn.close()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS endpoint_state (
                method TEXT NOT NULL,
                endpoint TEXT NOT NULL,
                host TEXT NOT NULL,
                schema_hash TEXT NOT NULL,
                schema_json TEXT NOT NULL,
                payload_json TEXT,
                page_url TEXT,
                route TEXT,
                observed_at TEXT NOT NULL,
                PRIMARY KEY(method, endpoint, host)
            );

            CREATE TABLE IF NOT EXISTS schema_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                method TEXT NOT NULL,
                endpoint TEXT NOT NULL,
                host TEXT NOT NULL,
                schema_hash TEXT NOT NULL,
                schema_json TEXT NOT NULL,
                payload_json TEXT,
                page_url TEXT,
                route TEXT,
                observed_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS runs (
                run_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                method TEXT NOT NULL,
                endpoint TEXT NOT NULL,
                host TEXT NOT NULL,
                status TEXT NOT NULL,
                output_dir TEXT NOT NULL,
                recommendation TEXT,
                decision TEXT,
                decision_at TEXT
            );
            """
        )
        # Lightweight migration for older prototype databases.
        existing = {row[1] for row in self.conn.execute("PRAGMA table_info(runs)").fetchall()}
        for name, ddl in (
            ("recommendation", "ALTER TABLE runs ADD COLUMN recommendation TEXT"),
            ("decision", "ALTER TABLE runs ADD COLUMN decision TEXT"),
            ("decision_at", "ALTER TABLE runs ADD COLUMN decision_at TEXT"),
        ):
            if name not in existing:
                self.conn.execute(ddl)
        self.conn.commit()

    def get_endpoint_state(self, method: str, endpoint: str, host: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM endpoint_state WHERE method=? AND endpoint=? AND host=?",
            (method, endpoint, host),
        ).fetchone()
        if not row:
            return None
        data = dict(row)
        data["schema"] = json.loads(data.pop("schema_json"))
        payload = data.pop("payload_json")
        data["payload"] = json.loads(payload) if payload else None
        return data

    def save_endpoint_state(
        self,
        *,
        method: str,
        endpoint: str,
        host: str,
        schema_hash: str,
        schema: dict[str, Any],
        payload: Any,
        page_url: str | None,
        route: str | None,
        observed_at: str,
    ) -> None:
        schema_json = json.dumps(schema, sort_keys=True, ensure_ascii=False)
        payload_json = json.dumps(payload, ensure_ascii=False) if payload is not None else None
        self.conn.execute(
            """
            INSERT INTO schema_history(method, endpoint, host, schema_hash, schema_json, payload_json, page_url, route, observed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (method, endpoint, host, schema_hash, schema_json, payload_json, page_url, route, observed_at),
        )
        self.conn.execute(
            """
            INSERT INTO endpoint_state(method, endpoint, host, schema_hash, schema_json, payload_json, page_url, route, observed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(method, endpoint, host) DO UPDATE SET
                schema_hash=excluded.schema_hash,
                schema_json=excluded.schema_json,
                payload_json=excluded.payload_json,
                page_url=excluded.page_url,
                route=excluded.route,
                observed_at=excluded.observed_at
            """,
            (method, endpoint, host, schema_hash, schema_json, payload_json, page_url, route, observed_at),
        )
        self.conn.commit()

    def create_run(self, run_id: str, created_at: str, method: str, endpoint: str, host: str, output_dir: str) -> None:
        self.conn.execute(
            "INSERT INTO runs(run_id, created_at, method, endpoint, host, status, output_dir) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (run_id, created_at, method, endpoint, host, "affected_code_ready", output_dir),
        )
        self.conn.commit()

    def update_run_status(self, run_id: str, status: str, recommendation: str | None = None) -> None:
        if recommendation is None:
            self.conn.execute("UPDATE runs SET status=? WHERE run_id=?", (status, run_id))
        else:
            self.conn.execute(
                "UPDATE runs SET status=?, recommendation=? WHERE run_id=?", (status, recommendation, run_id)
            )
        self.conn.commit()

    def set_decision(self, run_id: str, decision: str, decision_at: str) -> None:
        self.conn.execute(
            "UPDATE runs SET decision=?, decision_at=?, status=? WHERE run_id=?",
            (decision, decision_at, decision, run_id),
        )
        self.conn.commit()

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
        return dict(row) if row else None

    def list_runs(self, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM runs ORDER BY created_at DESC LIMIT ?", (int(limit),)
        ).fetchall()
        return [dict(row) for row in rows]
