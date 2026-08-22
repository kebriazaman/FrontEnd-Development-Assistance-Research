from __future__ import annotations

import signal
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

from frontend_analyzer.analysis.project_index import ProjectIndex
from frontend_analyzer.config import AnalyzerConfig
from frontend_analyzer.monitor.processor import EventProcessor
from frontend_analyzer.monitor.proxy import ProxyProcess
from frontend_analyzer.storage.database import AnalyzerDatabase
from frontend_analyzer.util.jsonio import write_json_atomic
from frontend_analyzer.workflow.orchestrator import WorkflowOrchestrator


class DevelopmentAnalyzerAgent:
    """Persistent development-time assistant.

    It keeps the JavaScript/JSX dependency graph fresh, consumes GET+JSON runtime API events,
    detects schema changes, and schedules the full LLM -> validation -> regression -> review
    workflow without blocking the traffic-monitoring loop.
    """

    def __init__(self, config: AnalyzerConfig):
        self.config = config
        self.config.state_path.mkdir(parents=True, exist_ok=True)
        self.config.event_path.mkdir(parents=True, exist_ok=True)
        self.config.run_path.mkdir(parents=True, exist_ok=True)
        self.index = ProjectIndex(config)
        self.database = AnalyzerDatabase(config.db_path)
        self.processor = EventProcessor(config, self.index, self.database)
        self.proxy = ProxyProcess(config)
        self.running = False
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fda-pipeline")
        self.pipeline_futures: dict[str, Future] = {}

    def index_project(self) -> dict[str, int]:
        print(f"[Analyzer] Indexing {self.config.project_path}")
        self.index.build()
        summary = self.index.summary()
        write_json_atomic(self.config.state_path / "dependency_graph.json", self.index.graph.to_dict())
        print(
            "[Analyzer] Indexed "
            f"{summary['files']} files, {summary['symbols']} symbols, "
            f"{summary['api_calls']} API calls, {summary['field_uses']} field uses."
        )
        return summary

    def run(self, *, start_proxy: bool = True) -> None:
        self.index_project()
        if start_proxy:
            self.proxy.start()
            print(f"[Monitor] Proxy listening at 127.0.0.1:{self.config.proxy_port}")
            print("[Monitor] The running frontend application issues API calls; the browser executes them through this development proxy.")
        else:
            print("[Monitor] Proxy startup skipped; consuming event files only.")

        self.running = True
        previous_handler = signal.getsignal(signal.SIGINT)
        signal.signal(signal.SIGINT, self._signal_stop)
        try:
            while self.running:
                if self.index.refresh_if_changed():
                    self.processor.locator = __import__(
                        "frontend_analyzer.localization.locator", fromlist=["AffectedCodeLocator"]
                    ).AffectedCodeLocator(self.index)
                    write_json_atomic(self.config.state_path / "dependency_graph.json", self.index.graph.to_dict())
                    print("[Analyzer] Source changes detected; dependency graph refreshed.")
                self._consume_events()
                self._report_completed_pipelines()
                time.sleep(0.4)
        finally:
            self.proxy.stop()
            self.executor.shutdown(wait=False, cancel_futures=False)
            self.database.close()
            signal.signal(signal.SIGINT, previous_handler)
            print("[Agent] Stopped.")

    def _consume_events(self) -> None:
        for event_file in sorted(self.config.event_path.glob("*.json")):
            try:
                result = self.processor.process_file(event_file)
            except Exception as exc:
                failed = self.config.event_path / "failed"
                failed.mkdir(parents=True, exist_ok=True)
                event_file.replace(failed / event_file.name)
                print(f"[Monitor] Failed event {event_file.name}: {exc}")
                continue
            if not result:
                continue
            if result["kind"] == "baseline_stored":
                print(f"[Schema] Baseline stored: {result['method']} {result['endpoint']} ({result['host']})")
            elif result["kind"] == "schema_change":
                print("\n[Schema] CHANGE DETECTED")
                print(f"         {result['method']} {result['endpoint']} ({result['host']})")
                for change in result["changes"]:
                    old_path = change.get("old_path") or "-"
                    new_path = change.get("new_path") or "-"
                    confidence = change.get("confidence")
                    suffix = f" confidence={confidence:.2f}" if isinstance(confidence, float) else ""
                    print(f"         - {change['kind']}: {old_path} -> {new_path}{suffix}")
                print(f"[Analyzer] Affected snippets: {result['affected_snippets']}")
                print(f"[Analyzer] LLM-ready package: {Path(result['output_dir']) / 'affected_code_package.json'}")
                if self.config.auto_pipeline:
                    self._schedule_pipeline(result["run_id"])
                else:
                    print(f"[Workflow] Auto pipeline disabled. Run: fda run-pipeline --config <config> --run-id {result['run_id']}\n")

    def _schedule_pipeline(self, run_id: str) -> None:
        if run_id in self.pipeline_futures:
            return
        print(f"[Workflow] Scheduling full adaptation/regression pipeline for {run_id}.")
        future = self.executor.submit(self._run_pipeline_job, run_id)
        self.pipeline_futures[run_id] = future

    def _run_pipeline_job(self, run_id: str):
        return WorkflowOrchestrator(self.config).run(run_id)

    def _report_completed_pipelines(self) -> None:
        done = [run_id for run_id, future in self.pipeline_futures.items() if future.done()]
        for run_id in done:
            future = self.pipeline_futures.pop(run_id)
            try:
                bundle = future.result()
                print(
                    f"[Workflow] {run_id} ready for developer review. "
                    f"Recommendation={bundle.get('recommendation')}."
                )
                print(f"[Workflow] Review bundle: {self.config.run_path / run_id / 'review_bundle.json'}\n")
            except Exception as exc:
                print(f"[Workflow] {run_id} failed: {exc}\n")

    def _signal_stop(self, _signum, _frame) -> None:
        self.running = False
