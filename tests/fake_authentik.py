"""In-memory fake of the Authentik user list (GET /api/v3/core/users/), with pages."""
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler

from fake_netbird import QuietServer

TOKEN = "akFakeTokenForTests0123456789"


class FakeAuthentik:
    def __init__(self):
        self.users = []
        self.requests = []
        self.page_size = 2
        self.answer = None          # (status, body) instead of the real answer
        self.broken_page = None     # this page answers 503

    def add(self, email, *groups, active=True):
        user = {"pk": len(self.users) + 1, "email": email, "is_active": active,
                "groups_obj": [{"name": g} for g in groups]}
        self.users.append(user)
        return user

    def respond(self, path, authorization):
        if authorization != "Bearer " + TOKEN:
            return 403, '{"detail":"Token invalid/expired"}'
        if self.answer:
            return self.answer
        url = urllib.parse.urlparse(path)
        query = dict(urllib.parse.parse_qsl(url.query))
        assert url.path == "/api/v3/core/users/" and query["include_groups"] == "true"
        page = int(query["page"])
        if page == self.broken_page:
            return 503, "{}"
        end = page * self.page_size
        return 200, json.dumps({"results": self.users[end - self.page_size:end], "pagination": {
            "next": page + 1 if end < len(self.users) else 0}})

    def __enter__(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                fake.requests.append(self.path)
                status, body = fake.respond(self.path, self.headers.get("Authorization"))
                data = body.encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = QuietServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.server.server_port
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01},
                         daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()
