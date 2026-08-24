from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
ROOT = Path(__file__).resolve().parent
class Handler(BaseHTTPRequestHandler):
    def do_OPTIONS(self):
        self.send_response(204); self._cors(); self.end_headers()
    def do_GET(self):
        if self.path.split('?',1)[0] != '/api/profile':
            self.send_response(404); self.end_headers(); return
        version = (ROOT / 'api_version.txt').read_text().strip() if (ROOT / 'api_version.txt').exists() else 'v1'
        payload = {'customerName': 'Ali', 'email': 'ali@example.com'} if version == 'v1' else {'fullName': 'Ali', 'email': 'ali@example.com'}
        raw = json.dumps(payload).encode()
        self.send_response(200); self._cors(); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(raw))); self.end_headers(); self.wfile.write(raw)
    def _cors(self):
        self.send_header('Access-Control-Allow-Origin','*'); self.send_header('Access-Control-Allow-Headers','*')
    def log_message(self, fmt, *args): pass
print('Mock API on http://127.0.0.1:8000; edit api_version.txt from v1 to v2 to trigger the schema change.')
ThreadingHTTPServer(('127.0.0.1',8000), Handler).serve_forever()
