from __future__ import annotations

import difflib
from pathlib import Path


def generate_unified_diff(original_root: Path, candidate_root: Path, files: list[str]) -> str:
    chunks: list[str] = []
    for rel in sorted(set(files)):
        old_path = original_root / rel
        new_path = candidate_root / rel
        old = old_path.read_text(encoding="utf-8").splitlines(keepends=True) if old_path.exists() else []
        new = new_path.read_text(encoding="utf-8").splitlines(keepends=True) if new_path.exists() else []
        chunks.extend(
            difflib.unified_diff(
                old,
                new,
                fromfile=f"a/{rel}",
                tofile=f"b/{rel}",
            )
        )
    return "".join(chunks)
