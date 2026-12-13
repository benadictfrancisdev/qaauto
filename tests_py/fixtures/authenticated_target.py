from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading


class ExternalAssetHandler(BaseHTTPRequestHandler):
    hits = 0

    def do_GET(self):
        type(self).hits += 1
        self.send_response(200)
        self.send_header("Content-Type", "image/gif")
        self.send_header("Content-Length", "1")
        self.end_headers()
        self.wfile.write(b"x")

    def log_message(self, _format: str, *_args: object) -> None:
        return


class AuthenticatedTargetHandler(BaseHTTPRequestHandler):
    external_url = ""

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        role = self._role()
        if path in {"/dashboard", "/leave", "/profile", "/admin"} and not role:
            self.send_response(302)
            self.send_header("Location", "/login")
            self.end_headers()
            return

        if path == "/login":
            self._respond(
                "<!doctype html><title>Sign in</title><body><h1>Sign in</h1>"
                "<label>Username <input name='username'></label>"
                "<label>Password <input type='password' name='password'></label></body>"
            )
            return

        if path == "/dashboard":
            self._respond(
                "<!doctype html><title>QA Dashboard</title><body>"
                f"<header>Signed in as {role}</header><h1>Dashboard</h1><p>Role: {role}</p>"
                "<nav aria-label='Primary'><a href='/leave'>Leave Requests</a>"
                "<a href='/profile'>My Profile</a><button type='button' aria-haspopup='menu' "
                "aria-expanded='false'>More</button><div id='more-menu' role='menu' hidden></div></nav>"
                "<script>document.querySelector('[aria-haspopup=menu]').addEventListener('click', event => {"
                "const menu = document.getElementById('more-menu');"
                "menu.hidden = !menu.hidden;"
                "event.currentTarget.setAttribute('aria-expanded', String(!menu.hidden));"
                "if (!menu.hidden) menu.innerHTML = \"<a role='menuitem' href='/admin'>Admin</a>\";"
                "});</script></body>"
            )
            return

        if path == "/leave":
            self._respond(
                "<!doctype html><title>Leave Requests</title><body><h1>Leave Requests</h1>"
                f"<header>Signed in as {role}</header>"
                "<label>Search requests <input type='search' aria-label='Search requests'></label>"
                "<table><tbody><tr><td>Annual leave</td></tr><tr><td>Sick leave</td></tr></tbody></table>"
                "<button type='button'>Pending filter</button><button type='button'>Delete request</button>"
                "<a href='/profile'>My Profile</a></body>"
            )
            return

        if path == "/profile":
            self._respond(
                "<!doctype html><title>Profile</title><body><h1>My Profile</h1>"
                "<p>Profile details</p><a href='/dashboard'>Dashboard</a></body>"
            )
            return

        if path == "/admin":
            self._respond(
                "<!doctype html><title>Admin</title><body><h1>Administration</h1>"
                "<p>Read-only admin overview</p><a href='/dashboard'>Dashboard</a></body>"
            )
            return

        self.send_error(404)

    def _role(self) -> str:
        cookies = self.headers.get("Cookie", "")
        for item in cookies.split(";"):
            name, separator, value = item.strip().partition("=")
            if separator and name == "qa_role":
                return "" if value == "expired" else value
        return ""

    def _respond(self, content: str) -> None:
        if self.external_url:
            content = content.replace("</body>", f"<img src='{self.external_url}'></body>")
        body = content.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format: str, *_args: object) -> None:
        return


class AuthenticatedTarget:
    def __init__(self):
        self.external_server = ThreadingHTTPServer(("127.0.0.1", 0), ExternalAssetHandler)
        self.external_thread = threading.Thread(target=self.external_server.serve_forever, daemon=True)
        self.external_thread.start()
        ExternalAssetHandler.hits = 0
        AuthenticatedTargetHandler.external_url = f"http://127.0.0.1:{self.external_server.server_port}/pixel"
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), AuthenticatedTargetHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.origin = f"http://127.0.0.1:{self.server.server_port}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.external_server.shutdown()
        self.external_server.server_close()
        self.external_thread.join(timeout=2)
        AuthenticatedTargetHandler.external_url = ""
