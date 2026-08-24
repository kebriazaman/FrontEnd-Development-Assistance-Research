from __future__ import annotations

import os
import subprocess
import time
import urllib.request
from pathlib import Path

from frontend_analyzer.config import AnalyzerConfig
from frontend_analyzer.util.process import popen_process


class ManagedDevServer:
    def __init__(self, config: AnalyzerConfig, root: Path, port: int):
        self.config = config
        self.root = root
        self.port = port
        self.process: subprocess.Popen | None = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> None:
        command = [part.replace("{port}", str(self.port)) for part in self.config.dev_server_command]
        if not command:
            raise RuntimeError("dev_server_command is empty.")
        env = os.environ.copy()
        env.setdefault("BROWSER", "none")
        popen_kwargs = {}
        if os.name == "nt":
            popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        self.process = popen_process(
            command,
            cwd=self.root,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            **popen_kwargs,
        )
        deadline = time.monotonic() + self.config.server_start_timeout_seconds
        last_error = ""
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                output = self.process.stdout.read() if self.process.stdout else ""
                raise RuntimeError(f"Frontend dev server exited early ({self.process.returncode}).\n{output[-5000:]}")
            try:
                with urllib.request.urlopen(self.base_url, timeout=1.0) as response:
                    if 200 <= response.status < 500:
                        return
            except Exception as exc:  # server may not be ready yet
                last_error = str(exc)
                time.sleep(0.35)
        self.stop()
        raise TimeoutError(f"Frontend dev server did not become ready at {self.base_url}: {last_error}")

    def stop(self) -> None:
        if not self.process:
            return
        if self.process.poll() is None:
            if os.name == "nt":
                # npm commonly launches node/vite as a child process. Kill the full tree so the
                # regression ports are released reliably between baseline/candidate runs.
                subprocess.run(
                    ["taskkill", "/PID", str(self.process.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
            else:
                self.process.terminate()
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=3)
        self.process = None

    def __enter__(self) -> "ManagedDevServer":
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()
