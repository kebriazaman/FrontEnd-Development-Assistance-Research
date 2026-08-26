import json
from pathlib import Path

from frontend_analyzer.config import AnalyzerConfig
from frontend_analyzer.llm.parser import parse_adaptation_response
from frontend_analyzer.patching.worktree import CandidateWorkspace
from frontend_analyzer.regression.compare import data_binding_check
from frontend_analyzer.review.manager import ReviewManager
from frontend_analyzer.workflow.orchestrator import _allowed_files


def test_llm_json_parser():
    parsed = parse_adaptation_response(json.dumps({
        "summary": "rename",
        "changes": [{"path": "src/a.js", "new_content": "const x=1;"}],
        "confidence": 0.8,
    }))
    assert parsed.changes[0].path == "src/a.js"


def test_candidate_workspace_accept(tmp_path: Path):
    project = tmp_path / "project"
    (project / "src").mkdir(parents=True)
    (project / "src" / "a.js").write_text("const oldName = 1;\n")
    config = AnalyzerConfig(project_name="x", project_root=str(project), auto_pipeline=False)
    ws = CandidateWorkspace(config, "run-1")
    ws.create(["src/a.js"])
    response = parse_adaptation_response(json.dumps({
        "summary": "change",
        "changes": [{"path": "src/a.js", "new_content": "const newName = 1;\n"}],
    }))
    ws.apply(response, {"src/a.js"})
    ws.accept()
    assert (project / "src" / "a.js").read_text() == "const newName = 1;\n"


def test_accept_mirrors_changed_files(tmp_path: Path):
    primary = tmp_path / "react_demo_app"
    mirror = tmp_path / "react_demo"
    (primary / "src").mkdir(parents=True)
    (mirror / "src").mkdir(parents=True)
    (primary / "src" / "a.js").write_text("const oldName = 1;\n", encoding="utf-8")
    (mirror / "src" / "a.js").write_text("const oldName = 1;\n", encoding="utf-8")

    config = AnalyzerConfig(
        project_name="x",
        project_root=str(primary),
        auto_pipeline=False,
        accept_mirror_roots=["../react_demo"],
        keep_candidate_worktrees=True,
    )
    run_id = "run-mirror-1"
    ws = CandidateWorkspace(config, run_id)
    ws.create(["src/a.js"])
    response = parse_adaptation_response(json.dumps({
        "summary": "change",
        "changes": [{"path": "src/a.js", "new_content": "const newName = 1;\n"}],
    }))
    ws.apply(response, {"src/a.js"})

    run_dir = config.run_path / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "review_bundle.json").write_text(
        json.dumps({"recommendation": "ACCEPT", "run_id": run_id}),
        encoding="utf-8",
    )

    changed = ReviewManager(config).accept(run_id)
    assert changed == ["src/a.js"]
    assert (primary / "src" / "a.js").read_text(encoding="utf-8") == "const newName = 1;\n"
    assert (mirror / "src" / "a.js").read_text(encoding="utf-8") == "const newName = 1;\n"

    decision = json.loads((run_dir / "developer_decision.json").read_text(encoding="utf-8"))
    assert decision["decision"] == "accepted"
    assert any(Path(path).resolve() == mirror.resolve() for path in decision["mirrored_to"])


def test_allowed_files_normalizes_windows_separators(tmp_path: Path):
    package = {
        "snippets": [
            {"file": r"src\components\ProfileHeader.jsx", "source": "x"},
        ],
        "evidence": [
            {"file": str(tmp_path / "src" / "components" / "ProfileHeader.jsx")},
            {"file": r"src\hooks\useProfile.js"},
        ],
    }
    allowed = _allowed_files(package)
    assert allowed == [
        "src/components/ProfileHeader.jsx",
        "src/hooks/useProfile.js",
    ]

    project = tmp_path / "project"
    header = project / "src" / "components" / "ProfileHeader.jsx"
    header.parent.mkdir(parents=True)
    header.write_text("const old = 1;\n", encoding="utf-8")
    config = AnalyzerConfig(project_name="x", project_root=str(project), auto_pipeline=False)
    ws = CandidateWorkspace(config, "run-win-paths")
    ws.create(allowed)
    response = parse_adaptation_response(json.dumps({
        "summary": "rename",
        "changes": [{
            "path": "src/components/ProfileHeader.jsx",
            "new_content": "const next = 1;\n",
        }],
    }))
    changed = ws.apply(response, set(allowed))
    assert changed == ["src/components/ProfileHeader.jsx"]
    assert (ws.root / "src/components/ProfileHeader.jsx").read_text(encoding="utf-8") == "const next = 1;\n"


def test_data_binding_rename():
    check = data_binding_check(
        [{"kind": "field_renamed", "old_path": "customerName", "new_path": "fullName"}],
        {"customerName": "Ali"},
        {"fullName": "Ali"},
        {"body_text": "Customer Ali"},
        {"body_text": "Customer Ali"},
    )
    assert check.status == "PASS"
