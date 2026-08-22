from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from frontend_analyzer.config import AnalyzerConfig
from frontend_analyzer.llm.base import LLMProvider


class CommandLLMProvider(LLMProvider):
    """Model-independent provider.

    The configured command receives the complete prompt on stdin and must write the model
    response to stdout. This makes the research framework compatible with local-model CLIs,
    hosted-model wrapper scripts, or any other code-capable LLM provider.
    """

    def __init__(self, command: list[str], timeout_seconds: int = 300):
        if not command:
            raise ValueError("llm_command is empty. Configure a command or use another llm_provider.")
        self.command = command
        self.timeout_seconds = timeout_seconds

    def complete(self, prompt: str) -> str:
        result = subprocess.run(
            self.command,
            input=prompt,
            text=True,
            capture_output=True,
            timeout=self.timeout_seconds,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"LLM command failed ({result.returncode}): {result.stderr[-4000:]}"
            )
        return result.stdout


class OpenAIResponsesProvider(LLMProvider):
    """Optional OpenAI provider using the Responses API.

    The import is intentionally lazy so the analyzer remains model-independent and does not
    require the OpenAI SDK when another provider is selected.
    """

    def __init__(self, model: str, timeout_seconds: int = 300):
        if not model:
            raise ValueError("llm_model must be configured for the OpenAI provider.")
        try:
            from openai import OpenAI  # type: ignore
        except ImportError as exc:
            raise RuntimeError("Install the optional LLM dependency: pip install -e '.[llm]'") from exc
        self.client = OpenAI(timeout=timeout_seconds)
        self.model = model

    def complete(self, prompt: str) -> str:
        response = self.client.responses.create(model=self.model, input=prompt)
        text = getattr(response, "output_text", None)
        if not text:
            raise RuntimeError("OpenAI Responses API returned no output_text.")
        return str(text)


class MockLLMProvider(LLMProvider):
    """Offline development/test provider. Not intended as an experimental LLM baseline.

    It performs only obvious old-leaf -> new-path replacements inside the affected files supplied
    in the prompt. It exists so the orchestration and regression pipeline can be tested without
    spending LLM tokens.
    """

    def complete(self, prompt: str) -> str:
        payload = _extract_embedded_payload(prompt)
        files: dict[str, str] = payload.get("file_context", {})
        changes = payload.get("schema_changes", [])
        replacements: list[tuple[str, str]] = []
        for change in changes:
            old_path = change.get("old_path")
            new_path = change.get("new_path")
            if not old_path or not new_path:
                continue
            old_leaf = str(old_path).replace("[]", "").split(".")[-1]
            new_clean = str(new_path).replace("[]", "")
            replacements.append((old_leaf, new_clean))

        output = []
        for path, content in files.items():
            updated = content
            for old_leaf, new_path in replacements:
                # Preserve the object root: profile.customerName -> profile.fullName or
                # order.totalPrice -> order.amount.value.
                updated = re.sub(
                    rf"(?P<root>[A-Za-z_$][\w$]*)\??\.{re.escape(old_leaf)}\b",
                    lambda m: f"{m.group('root')}?.{new_path}" if "?." in m.group(0) else f"{m.group('root')}.{new_path}",
                    updated,
                )
            if updated != content:
                output.append({"path": path, "new_content": updated, "rationale": "Offline mock replacement"})
        return json.dumps(
            {
                "summary": "Offline mock adaptation for pipeline testing",
                "changes": output,
                "confidence": 0.2,
                "requires_manual_review": True,
                "notes": ["Mock provider is not an LLM and must not be used for research results."],
            }
        )


def _extract_embedded_payload(prompt: str) -> dict[str, Any]:
    start = prompt.find("<FDA_INPUT_JSON>")
    end = prompt.find("</FDA_INPUT_JSON>")
    if start == -1 or end == -1:
        return {}
    raw = prompt[start + len("<FDA_INPUT_JSON>") : end].strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {}


def create_provider(config: AnalyzerConfig) -> LLMProvider:
    provider = config.llm_provider.lower().strip()
    if provider == "command":
        return CommandLLMProvider(config.llm_command, config.llm_timeout_seconds)
    if provider == "openai":
        return OpenAIResponsesProvider(config.llm_model, config.llm_timeout_seconds)
    if provider == "mock":
        return MockLLMProvider()
    raise ValueError(f"Unsupported llm_provider: {config.llm_provider}")
