"""mitmproxy addon used by the analyzer.

Run by mitmdump, not directly:
    mitmdump -s /path/to/mitm_addon.py

The parent analyzer configures this addon through FDA_* environment variables.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

from mitmproxy import http

SENSITIVE_KEYS = {
    "password", "passwd", "pwd", "token", "access_token", "refresh_token",
    "authorization", "cookie", "secret", "api_key", "apikey", "credit_card",
    "card_number", "cvv",
}


def redact(value):
    if isinstance(value, dict):
        return {key: "<redacted>" if str(key).lower() in SENSITIVE_KEYS else redact(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact(item) for item in value]
    return value


def canonical_path(path: str) -> str:
    import re
    uuid_re = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F-]{27,}$")
    mongo_re = re.compile(r"^[0-9a-fA-F]{24}$")
    parts = []
    for part in path.split("/"):
        if not part:
            continue
        if part.isdigit() or uuid_re.match(part) or mongo_re.match(part):
            parts.append(":id")
        else:
            parts.append(part)
    return "/" + "/".join(parts)


class FrontendApiCapture:
    def __init__(self):
        self.event_dir = Path(os.environ.get("FDA_EVENT_DIR", ".fda/events")).expanduser()
        self.event_dir.mkdir(parents=True, exist_ok=True)
        self.allowed_hosts = {item.strip().lower() for item in os.environ.get("FDA_ALLOWED_HOSTS", "").split(",") if item.strip()}
        self.max_bytes = int(os.environ.get("FDA_MAX_JSON_BYTES", "2000000"))

    def response(self, flow: http.HTTPFlow) -> None:
        request = flow.request
        response = flow.response
        if request.method.upper() != "GET" or response is None:
            return
        if response.status_code < 200 or response.status_code >= 300:
            return
        host = (request.host or "").lower()
        if self.allowed_hosts and host not in self.allowed_hosts:
            return
        content_type = (response.headers.get("content-type") or "").lower()
        if "json" not in content_type:
            return
        raw = response.raw_content or b""
        if not raw or len(raw) > self.max_bytes:
            return
        try:
            payload = json.loads(response.get_text(strict=False))
        except Exception:
            return

        referer = request.headers.get("referer")
        route = None
        if referer:
            try:
                route = urlparse(referer).path or "/"
            except ValueError:
                route = None

        event = {
            "event_id": uuid.uuid4().hex,
            "observed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "method": "GET",
            "url": request.pretty_url,
            "endpoint": canonical_path(request.path.split("?", 1)[0]),
            "host": host,
            "status_code": response.status_code,
            "page_url": referer,
            "route": route,
            "response_json": redact(payload),
        }
        target = self.event_dir / f"{time.time_ns()}-{event['event_id']}.json"
        fd, temp_name = tempfile.mkstemp(prefix=".event-", dir=str(self.event_dir))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(event, handle, ensure_ascii=False)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, target)
        except Exception:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise


addons = [FrontendApiCapture()]
