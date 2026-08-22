from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

from frontend_analyzer.analysis.project_index import ProjectIndex
from frontend_analyzer.config import AnalyzerConfig
from frontend_analyzer.localization.locator import AffectedCodeLocator
from frontend_analyzer.localization.packager import make_package
from frontend_analyzer.models import RuntimeApiEvent
from frontend_analyzer.schema.diff import diff_schemas
from frontend_analyzer.schema.extractor import extract_schema, schema_hash
from frontend_analyzer.storage.database import AnalyzerDatabase
from frontend_analyzer.util.jsonio import write_json_atomic


class EventProcessor:
    def __init__(self, config: AnalyzerConfig, index: ProjectIndex, database: AnalyzerDatabase):
        self.config = config
        self.index = index
        self.database = database
        self.locator = AffectedCodeLocator(index)

    def process_file(self, event_file: Path) -> dict | None:
        raw = json.loads(event_file.read_text(encoding="utf-8"))
        event = RuntimeApiEvent(**raw)
        result = self.process_event(event)
        processed = self.config.event_path / "processed"
        processed.mkdir(parents=True, exist_ok=True)
        event_file.replace(processed / event_file.name)
        return result

    def process_event(self, event: RuntimeApiEvent) -> dict | None:
        current_schema = extract_schema(event.response_json)
        current_hash = schema_hash(current_schema)
        previous = self.database.get_endpoint_state(event.method, event.endpoint, event.host)

        if previous is None:
            self.database.save_endpoint_state(
                method=event.method,
                endpoint=event.endpoint,
                host=event.host,
                schema_hash=current_hash,
                schema=current_schema,
                payload=event.response_json,
                page_url=event.page_url,
                route=event.route,
                observed_at=event.observed_at,
            )
            return {
                "kind": "baseline_stored",
                "method": event.method,
                "endpoint": event.endpoint,
                "host": event.host,
            }

        if previous["schema_hash"] == current_hash:
            return None

        changes = diff_schemas(previous["schema"], current_schema, previous.get("payload"), event.response_json)
        run_id = f"run-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"
        evidence, snippets = self.locator.locate(event.method, event.endpoint, changes)
        package = make_package(
            run_id=run_id,
            event=event,
            old_schema=previous["schema"],
            new_schema=current_schema,
            changes=changes,
            evidence=evidence,
            snippets=snippets,
        )

        run_dir = self.config.run_path / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        write_json_atomic(run_dir / "runtime_event.json", event.to_dict())
        write_json_atomic(run_dir / "old_schema.json", previous["schema"])
        write_json_atomic(run_dir / "new_schema.json", current_schema)
        write_json_atomic(run_dir / "old_payload.json", previous.get("payload"))
        write_json_atomic(run_dir / "new_payload.json", event.response_json)
        write_json_atomic(run_dir / "schema_diff.json", [change.to_dict() for change in changes])
        write_json_atomic(run_dir / "affected_code_package.json", package.to_dict())
        write_json_atomic(run_dir / "dependency_graph.json", self.index.graph.to_dict())

        self.database.create_run(run_id, event.observed_at, event.method, event.endpoint, event.host, str(run_dir))
        self.database.save_endpoint_state(
            method=event.method,
            endpoint=event.endpoint,
            host=event.host,
            schema_hash=current_hash,
            schema=current_schema,
            payload=event.response_json,
            page_url=event.page_url or previous.get("page_url"),
            route=event.route or previous.get("route"),
            observed_at=event.observed_at,
        )
        return {
            "kind": "schema_change",
            "run_id": run_id,
            "method": event.method,
            "endpoint": event.endpoint,
            "host": event.host,
            "changes": [change.to_dict() for change in changes],
            "affected_snippets": len(snippets),
            "output_dir": str(run_dir),
        }
