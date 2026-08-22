from __future__ import annotations

import re
from urllib.parse import urlparse

_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-5][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}$")
_HEX_RE = re.compile(r"^[0-9a-fA-F]{16,}$")
_INT_RE = re.compile(r"^\d+$")
_MONGO_RE = re.compile(r"^[0-9a-fA-F]{24}$")


def canonicalize_path(path: str) -> str:
    """Normalize runtime URL IDs so /users/42 and /users/43 map to one endpoint."""
    if not path:
        return "/"
    parts = []
    for part in path.split("/"):
        if not part:
            continue
        if _INT_RE.match(part) or _UUID_RE.match(part) or _MONGO_RE.match(part) or _HEX_RE.match(part):
            parts.append(":id")
        else:
            parts.append(part)
    return "/" + "/".join(parts)


def canonicalize_url(url: str) -> tuple[str, str]:
    parsed = urlparse(url)
    return parsed.hostname or "", canonicalize_path(parsed.path)


def route_from_referer(referer: str | None) -> str | None:
    if not referer:
        return None
    try:
        return urlparse(referer).path or "/"
    except ValueError:
        return None


def canonicalize_static_endpoint(raw: str) -> str:
    """Normalize a static JS URL/template into the same endpoint shape used at runtime."""
    text = raw.strip().strip("'\"`")
    # Template substitutions: /users/${id} -> /users/:id
    text = re.sub(r"\$\{[^}]+\}", ":id", text)
    if text.startswith("http://") or text.startswith("https://"):
        return canonicalize_url(text)[1]
    if "?" in text:
        text = text.split("?", 1)[0]
    return canonicalize_path(text)
