from __future__ import annotations

import argparse
import json
import os
import shutil
from pathlib import Path

from dotenv import load_dotenv

from frontend_analyzer.agent import DevelopmentAnalyzerAgent
from frontend_analyzer.analysis.project_index import ProjectIndex
from frontend_analyzer.config import AnalyzerConfig, split_command
from frontend_analyzer.monitor.processor import EventProcessor
from frontend_analyzer.review.manager import ReviewManager
from frontend_analyzer.storage.database import AnalyzerDatabase
from frontend_analyzer.util.jsonio import write_json_atomic
from frontend_analyzer.workflow.orchestrator import WorkflowOrchestrator


def _config_path(value: str | None) -> Path:
    return Path(value or ".fda/config.json").expanduser().resolve()


def command_init(args) -> int:
    project = Path(args.project).expanduser().resolve()
    llm_command = split_command(args.llm_command) if args.llm_command else []
    dev_command = split_command(args.dev_command) if args.dev_command else AnalyzerConfig.__dataclass_fields__["dev_server_command"].default_factory()
    config = AnalyzerConfig(
        project_name=args.name or project.name,
        project_root=str(project),
        allowed_api_hosts=args.api_host or [],
        proxy_port=args.proxy_port,
        llm_provider=args.llm_provider,
        llm_model=args.llm_model or "",
        llm_command=llm_command,
        auto_pipeline=not args.no_auto_pipeline,
        dev_server_command=dev_command,
    )
    path = _config_path(args.config) if args.config else project / ".fda" / "config.json"
    config.save(path)
    print(f"Created analyzer config: {path}")
    print("Next: fda doctor --config", path)
    print("Then: fda monitor --config", path)
    return 0


def command_index(args) -> int:
    config = AnalyzerConfig.load(_config_path(args.config))
    index = ProjectIndex(config)
    index.build()
    config.state_path.mkdir(parents=True, exist_ok=True)
    write_json_atomic(config.state_path / "dependency_graph.json", index.graph.to_dict())
    print(json.dumps(index.summary(), indent=2))
    return 0


def command_monitor(args) -> int:
    config = AnalyzerConfig.load(_config_path(args.config))
    agent = DevelopmentAnalyzerAgent(config)
    agent.run(start_proxy=not args.no_proxy)
    return 0


def command_process_event(args) -> int:
    config = AnalyzerConfig.load(_config_path(args.config))
    index = ProjectIndex(config)
    index.build()
    db = AnalyzerDatabase(config.db_path)
    try:
        processor = EventProcessor(config, index, db)
        raw = json.loads(Path(args.event).read_text(encoding="utf-8"))
        from frontend_analyzer.models import RuntimeApiEvent
        result = processor.process_event(RuntimeApiEvent(**raw))
        print(json.dumps(result, indent=2))
    finally:
        db.close()
    return 0


def command_pipeline(args) -> int:
    config = AnalyzerConfig.load(_config_path(args.config))
    bundle = WorkflowOrchestrator(config).run(args.run_id)
    print(json.dumps(bundle, indent=2, ensure_ascii=False))
    return 0


def command_review(args) -> int:
    config = AnalyzerConfig.load(_config_path(args.config))
    bundle = ReviewManager(config).load(args.run_id)
    print(json.dumps(bundle, indent=2, ensure_ascii=False))
    patch_path = config.run_path / args.run_id / "patch.diff"
    if patch_path.exists():
        print("\n--- PATCH ---\n")
        print(patch_path.read_text(encoding="utf-8"))
    return 0


def command_accept(args) -> int:
    config = AnalyzerConfig.load(_config_path(args.config))
    changed = ReviewManager(config).accept(args.run_id, force=args.force)
    print("Accepted patch. Updated files:")
    for path in changed:
        print(" -", path)
    return 0


def command_decline(args) -> int:
    config = AnalyzerConfig.load(_config_path(args.config))
    ReviewManager(config).decline(args.run_id)
    print(f"Declined {args.run_id}. Developer source was not modified.")
    return 0


def command_runs(args) -> int:
    config = AnalyzerConfig.load(_config_path(args.config))
    db = AnalyzerDatabase(config.db_path)
    try:
        print(json.dumps(db.list_runs(args.limit), indent=2))
    finally:
        db.close()
    return 0


def command_doctor(args) -> int:
    config = AnalyzerConfig.load(_config_path(args.config))
    checks = []
    checks.append(("project", config.project_path.exists(), str(config.project_path)))
    checks.append(("mitmdump", shutil.which("mitmdump") is not None, shutil.which("mitmdump") or "not found"))
    checks.append(("node", shutil.which("node") is not None, shutil.which("node") or "not found"))
    checks.append(("npm", shutil.which("npm") is not None, shutil.which("npm") or "not found"))
    try:
        import tree_sitter  # noqa: F401
        import tree_sitter_javascript  # noqa: F401
        checks.append(("tree-sitter", True, "installed"))
    except ImportError as exc:
        checks.append(("tree-sitter", False, str(exc)))
    try:
        import playwright  # noqa: F401
        checks.append(("playwright-python", True, "installed"))
    except ImportError:
        checks.append(("playwright-python", False, "pip install -e '.[regression]'"))
    axe = config.axe_core_path
    axe_candidates = [
        Path(axe).expanduser() if axe else None,
        config.project_path / "node_modules" / "axe-core" / "axe.min.js",
    ]
    axe_found = next((p for p in axe_candidates if p and p.exists()), None)
    checks.append(("axe-core", axe_found is not None, str(axe_found or "npm install -D axe-core in target frontend")))
    if config.llm_provider == "command":
        llm_ok = bool(config.llm_command) and shutil.which(config.llm_command[0]) is not None
        checks.append(("llm-command", llm_ok, " ".join(config.llm_command) or "not configured"))
    elif config.llm_provider == "openai":
        try:
            import openai  # noqa: F401
            llm_ok = bool(os.environ.get("OPENAI_API_KEY")) and bool(config.llm_model)
            detail = "SDK installed; API key/model configured" if llm_ok else "Need OPENAI_API_KEY and llm_model"
        except ImportError:
            llm_ok, detail = False, "pip install -e '.[llm]'"
        checks.append(("llm-openai", llm_ok, detail))
    else:
        checks.append(("llm-provider", True, config.llm_provider))

    failed = False
    for name, ok, detail in checks:
        print(f"{'PASS' if ok else 'FAIL':4}  {name:20} {detail}")
        failed = failed or not ok
    return 1 if failed else 0


def command_desktop(args) -> int:
    from frontend_analyzer.desktop.app import run_desktop
    return run_desktop(str(_config_path(args.config)))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fda", description="Development-time LLM-assisted frontend API adaptation + regression framework")
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="Register a frontend project")
    init.add_argument("--project", required=True)
    init.add_argument("--name")
    init.add_argument("--api-host", action="append", default=[], help="API host to capture; repeat for multiple hosts")
    init.add_argument("--proxy-port", type=int, default=8080)
    init.add_argument("--config")
    init.add_argument("--llm-provider", choices=["command", "openai", "mock"], default="command")
    init.add_argument("--llm-model")
    init.add_argument("--llm-command", help="External LLM command. Prompt is sent on stdin; JSON response must be written to stdout.")
    init.add_argument("--dev-command", help="Frontend dev-server command; use {port} placeholder.")
    init.add_argument("--no-auto-pipeline", action="store_true")
    init.set_defaults(func=command_init)

    index = sub.add_parser("index", help="Build the JavaScript/JSX dependency graph")
    index.add_argument("--config", required=True)
    index.set_defaults(func=command_index)

    monitor = sub.add_parser("monitor", help="Run active code/API monitoring and automatically trigger the complete workflow")
    monitor.add_argument("--config", required=True)
    monitor.add_argument("--no-proxy", action="store_true", help="Do not start mitmdump; consume externally-produced event files")
    monitor.set_defaults(func=command_monitor)

    event = sub.add_parser("process-event", help="Process one captured runtime event")
    event.add_argument("--config", required=True)
    event.add_argument("--event", required=True)
    event.set_defaults(func=command_process_event)

    pipeline = sub.add_parser("run-pipeline", help="Run LLM adaptation, validation, regression, and create review bundle")
    pipeline.add_argument("--config", required=True)
    pipeline.add_argument("--run-id", required=True)
    pipeline.set_defaults(func=command_pipeline)

    review = sub.add_parser("review", help="Show patch + regression evidence for a review-ready run")
    review.add_argument("--config", required=True)
    review.add_argument("--run-id", required=True)
    review.set_defaults(func=command_review)

    accept = sub.add_parser("accept", help="Accept a reviewed patch into the developer working tree")
    accept.add_argument("--config", required=True)
    accept.add_argument("--run-id", required=True)
    accept.add_argument("--force", action="store_true", help="Override reject recommendation/source-hash conflict after manual review")
    accept.set_defaults(func=command_accept)

    decline = sub.add_parser("decline", help="Decline a reviewed patch without modifying developer source")
    decline.add_argument("--config", required=True)
    decline.add_argument("--run-id", required=True)
    decline.set_defaults(func=command_decline)

    runs = sub.add_parser("runs", help="List recent analyzer runs")
    runs.add_argument("--config", required=True)
    runs.add_argument("--limit", type=int, default=50)
    runs.set_defaults(func=command_runs)

    doctor = sub.add_parser("doctor", help="Check analyzer, LLM, browser-regression, and target-project prerequisites")
    doctor.add_argument("--config", required=True)
    doctor.set_defaults(func=command_doctor)

    desktop = sub.add_parser("desktop", help="Launch the optional PySide6 desktop/tray reviewer")
    desktop.add_argument("--config", required=True)
    desktop.set_defaults(func=command_desktop)
    return parser


def main() -> int:
    load_dotenv()
    parser = build_parser()
    args = parser.parse_args()
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
