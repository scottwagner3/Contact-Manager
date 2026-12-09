"""Serve the built frontend and a read-only API on the IPv4 loopback."""

import argparse
import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from secrets import compare_digest

LOOPBACK = "127.0.0.1"
FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
SESSION_MARKER = b"__CONTACT_MANAGER_SESSION__"
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


class LocalServer(ThreadingHTTPServer):
    def __init__(self, port: int, frontend: Path) -> None:
        self.session = secrets.token_hex(32)
        index = (frontend / "index.html").read_bytes()
        if index.count(SESSION_MARKER) != 1:
            raise ValueError("The frontend must have one session bootstrap marker.")
        self.assets = {
            "/": ("text/html; charset=utf-8", index.replace(SESSION_MARKER, self.session.encode())),
            "/assets/main.js": (
                "text/javascript; charset=utf-8", (frontend / "dist/main.js").read_bytes()
            ),
            "/assets/main.css": (
                "text/css; charset=utf-8", (frontend / "dist/main.css").read_bytes()
            ),
        }
        super().__init__((LOOPBACK, port), LocalHandler)
        self.host = f"{LOOPBACK}:{self.server_port}"
        self.origin = f"http://{self.host}"

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(5)
        return connection, address


class LocalHandler(BaseHTTPRequestHandler):
    server: LocalServer
    server_version = "ContactManager"
    sys_version = ""

    def log_message(self, format: str, *args: object) -> None:
        # Avoid recording request paths or headers in local diagnostics.
        return

    def _reply(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_error(self, code: int, message=None, explain=None) -> None:
        self._reply(code, "text/plain; charset=utf-8", (self.responses[code][0] + "\n").encode())

    def do_GET(self) -> None:
        if self.headers.get_all("Host") != [self.server.host]:
            self.send_error(403)
            return
        origin = self.headers.get_all("Origin")
        fetch_site = self.headers.get_all("Sec-Fetch-Site")
        if (origin is not None and origin != [self.server.origin]) or fetch_site not in (
            None, ["none"], ["same-origin"]
        ):
            self.send_error(403)
            return

        if self.path == "/api/status":
            session = self.headers.get_all("X-Contact-Session", [])
            if len(session) != 1 or not compare_digest(
                session[0].encode("latin-1"), self.server.session.encode()
            ):
                self.send_error(403)
                return
            self._reply(200, "application/json", json.dumps({"status": "ready"}).encode())
            return

        asset = self.server.assets.get(self.path)
        if asset is None:
            self.send_error(404)
            return
        self._reply(200, *asset)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=3000)
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("port must be between 0 and 65535")
    try:
        server = LocalServer(args.port, FRONTEND)
    except FileNotFoundError:
        parser.exit(1, "Frontend files are missing. Run npm ci and npm run build in frontend.\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"Unable to start Contact Manager: {error}\n")
    with server:
        print(f"Contact Manager is listening at {server.origin}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
