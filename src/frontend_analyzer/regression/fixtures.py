from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

from frontend_analyzer.config import AnalyzerConfig


def make_empty_payload(value: Any) -> Any:
    if isinstance(value, list):
        return []
    if isinstance(value, dict):
        # Preserve the response's top-level object shape where possible, but empty collections and
        # data-bearing scalar leaves. This is a generic default; scenario-specific fixtures can
        # override it for the controlled MS experiment.
        output = {}
        for key, item in value.items():
            if isinstance(item, list):
                output[key] = []
            elif isinstance(item, dict):
                output[key] = make_empty_payload(item)
            elif isinstance(item, bool):
                output[key] = False
            else:
                output[key] = None
        return output
    return None


def load_state_fixture(
    config: AnalyzerConfig,
    method: str,
    endpoint: str,
    state: str,
    default_payload: Any,
) -> Any:
    safe_endpoint = re.sub(r"[^A-Za-z0-9]+", "_", endpoint).strip("_") or "root"
    names = [
        f"{method.upper()}__{safe_endpoint}.{state}.json",
        f"{safe_endpoint}.{state}.json",
    ]
    for name in names:
        path = config.fixture_path / name
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    if state == "empty":
        return make_empty_payload(default_payload)
    return copy.deepcopy(default_payload)
