"""Minimal HTTP server for the dashboard validation harness."""
import http.server
import os

port = int(os.environ.get("PORT", 8091))
directory = os.path.join(os.path.dirname(os.path.abspath(__file__)))

class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=directory, **kwargs)

    def do_GET(self):
        if self.path == "/":
            self.path = "/validate.html"
        return super().do_GET()

print(f"Serving dashboards/ on http://localhost:{port}")
http.server.HTTPServer(("", port), Handler).serve_forever()
