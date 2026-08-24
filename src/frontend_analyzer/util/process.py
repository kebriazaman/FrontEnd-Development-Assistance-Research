from __future__ import annotations

import os
import shutil
import subprocess
from typing import Sequence


def resolve_process_command(command: Sequence[str]) -> list[str]:
    """Resolve npm/npx-style launchers so subprocess works on Windows."""
    if not command:
        return []
    parts = [str(part) for part in command]
    exe = parts[0]
    if os.name != "nt":
        return parts
    resolved = shutil.which(exe) or shutil.which(f"{exe}.cmd") or shutil.which(f"{exe}.bat")
    if resolved:
        parts[0] = resolved
    return parts


def run_process(
    command: Sequence[str],
    *,
    cwd=None,
    env=None,
    text: bool = True,
    capture_output: bool = False,
    timeout: float | None = None,
    stdout=None,
    stderr=None,
) -> subprocess.CompletedProcess:
    """Run a command; on Windows use shell so .cmd shims like npm work."""
    resolved = resolve_process_command(command)
    kwargs: dict = {
        "cwd": cwd,
        "env": env,
        "text": text,
        "timeout": timeout,
    }
    if capture_output:
        kwargs["capture_output"] = True
    else:
        if stdout is not None:
            kwargs["stdout"] = stdout
        if stderr is not None:
            kwargs["stderr"] = stderr
    if os.name == "nt":
        kwargs["shell"] = True
        return subprocess.run(subprocess.list2cmdline(resolved), **kwargs)
    return subprocess.run(resolved, **kwargs)


def popen_process(
    command: Sequence[str],
    *,
    cwd=None,
    env=None,
    text: bool = True,
    stdout=None,
    stderr=None,
    **extra,
) -> subprocess.Popen:
    """Popen wrapper with Windows .cmd/shell support."""
    resolved = resolve_process_command(command)
    kwargs: dict = {
        "cwd": cwd,
        "env": env,
        "text": text,
        "stdout": stdout,
        "stderr": stderr,
        **extra,
    }
    if os.name == "nt":
        kwargs["shell"] = True
        return subprocess.Popen(subprocess.list2cmdline(resolved), **kwargs)
    return subprocess.Popen(resolved, **kwargs)
