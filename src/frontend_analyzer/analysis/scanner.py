from __future__ import annotations

from pathlib import Path

from frontend_analyzer.config import AnalyzerConfig


def scan_source_files(config: AnalyzerConfig) -> list[Path]:
    files: list[Path] = []
    root = config.project_path
    ignored = set(config.ignored_dirs)
    extensions = set(config.source_extensions)

    for source_root in config.source_roots:
        base = (root / source_root).resolve()
        if not base.exists():
            continue
        for path in base.rglob("*"):
            if not path.is_file() or path.suffix not in extensions:
                continue
            try:
                relative_parts = path.relative_to(root).parts
            except ValueError:
                continue
            if any(part in ignored for part in relative_parts):
                continue
            files.append(path)
    return sorted(files)
