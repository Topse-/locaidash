# Fake Strata: answers GET /v1/models with one model id, so the start script's
# key pick-up path can be tested without a real Strata. Usage: py -3 fake-strata.py <port>
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/v1/models":
            body = json.dumps({"data": [{"id": "fake-model"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *a):
        pass


port = int(sys.argv[1])
HTTPServer(("127.0.0.1", port), H).serve_forever()