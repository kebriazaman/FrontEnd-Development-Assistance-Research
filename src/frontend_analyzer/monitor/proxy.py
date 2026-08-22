from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from frontend_analyzer.config import AnalyzerConfig


class ProxyProcess:
    def __init__(self, config: AnalyzerConfig):
        self.config = config
        self.process: subprocess.Popen | None = None

    def start(self) -> None:
        executable = shutil.which("mitmdump")
        if not executable:
            raise RuntimeError(
                "mitmdump was not found. Install mitmproxy using the official installer for your OS, "
                "then open a new terminal and ensure `mitmdump` is on PATH."
            )
        addon = Path(__file__).with_name("mitm_addon.py").resolve()
        env = os.environ.copy()
        env["FDA_EVENT_DIR"] = str(self.config.event_path)
        env["FDA_ALLOWED_HOSTS"] = ",".join(self.config.allowed_api_hosts)
        env["FDA_MAX_JSON_BYTES"] = str(self.config.max_json_bytes)
        command = [
            executable,
            "--listen-host", "127.0.0.1",
            "--listen-port", str(self.config.proxy_port),
            "--set", "block_global=false",
            "-q",
            "-s", str(addon),
        ]
        self.process = subprocess.Popen(command, env=env)

    def stop(self) -> None:
        if not self.process:
            return
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self.process = None
