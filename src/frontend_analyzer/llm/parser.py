from __future__ import annotations

import json
import re

from frontend_analyzer.models import AdaptationResponse


def parse_adaptation_response(text: str) -> AdaptationResponse:
    raw = text.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        start = raw.find("{")
        end = raw.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise ValueError("LLM did not return parseable JSON.")
        data = json.loads(raw[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("LLM response root must be a JSON object.")
    return AdaptationResponse.from_dict(data)
