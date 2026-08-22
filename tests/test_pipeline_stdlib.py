import json
from pathlib import Path

from frontend_analyzer.config import AnalyzerConfig
from frontend_analyzer.llm.parser import parse_adaptation_response
from frontend_analyzer.patching.worktree import CandidateWorkspace
from frontend_analyzer.regression.compare import data_binding_check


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


def test_data_binding_rename():
    check = data_binding_check(
        [{"kind": "field_renamed", "old_path": "customerName", "new_path": "fullName"}],
        {"customerName": "Ali"},
        {"fullName": "Ali"},
        {"body_text": "Customer Ali"},
        {"body_text": "Customer Ali"},
    )
    assert check.status == "PASS"
