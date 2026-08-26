from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VERSION_FILE = ROOT / "api_version.txt"


def _read_version() -> str:
    if VERSION_FILE.exists():
        return VERSION_FILE.read_text(encoding="utf-8").strip() or "v1"
    return "v1"


def _write_version(version: str) -> None:
    VERSION_FILE.write_text(version + "\n", encoding="utf-8")


class Handler(BaseHTTPRequestHandler):
    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path != "/api/profile":
            self.send_response(404)
            self.end_headers()
            return
        version = _read_version()
        payload = (
            {"customerName": "Ali", "email": "ali@example.com"}
            if version == "v1"
            else {"fullName": "Ali", "email": "ali@example.com"}
        )
        self._json(200, payload)

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        # Demo trigger: flip API schema from v1 -> v2 so FDA can detect the change
        # on the next GET /api/profile (through the development proxy).
        if path != "/api/trigger-schema-change":
            self.send_response(404)
            self.end_headers()
            return
        previous = _read_version()
        next_version = "v2" if previous == "v1" else "v1"
        _write_version(next_version)
        self._json(
            200,
            {
                "ok": True,
                "previousVersion": previous,
                "version": next_version,
                "message": f"API schema switched {previous} -> {next_version}. Reload profile to observe the change.",
            },
        )

    def _json(self, status: int, payload: dict):
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self._cors()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def log_message(self, fmt, *args):
        pass


print("Mock API on http://127.0.0.1:8000")
print("  GET  /api/profile")
print("  POST /api/trigger-schema-change  (toggles api_version.txt v1 <-> v2)")
ThreadingHTTPServer(("127.0.0.1", 8000), Handler).serve_forever()
