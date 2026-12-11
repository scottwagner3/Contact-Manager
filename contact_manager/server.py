"""Serve Contact Manager and its authenticated workspace on the IPv4 loopback."""

import argparse
import json
import re
import re
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from secrets import compare_digest
from threading import BoundedSemaphore, Lock
from time import monotonic
from urllib.parse import parse_qsl, quote, unquote, urlsplit

from . import keys, spreadsheet_io, vcf
from .storage import ImportSetup, StorageError, Vault
from .workspace import Workspace, WorkspaceError

LOOPBACK = "127.0.0.1"
FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
MAX_JSON_BYTES = 1024 * 1024
MAX_CONNECTIONS = 16
SOCKET_IDLE_SECONDS = 5
UPLOAD_SECONDS = 30
_TRACKED = {"/api/import", "/api/session/open", "/api/review/automatic", "/api/session/export",
            "/api/session/export/preview", "/api/session/export/report", "/api/spreadsheet/download"}


class Operation:
    def __init__(self, identifier):
        self.id = identifier
        self.lock = Lock()
        self.stage = "Preparing local operation…"
        self.cancellable = True
        self.cancelling = False

    def advance(self, stage, *, cancellable=True, cancelled="Operation cancelled. No output was delivered."):
        with self.lock:
            if self.cancelling:
                raise WorkspaceError(cancelled, 409)
            self.stage, self.cancellable = stage, cancellable

    def status(self, *, cancel=False):
        with self.lock:
            if cancel and self.cancellable:
                self.cancelling = True
            return {"stage": self.stage, "cancellable": self.cancellable and not self.cancelling,
                    "cancelling": self.cancelling}


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _invalid_constant(_):
    raise ValueError("Invalid JSON number")


class LocalServer(ThreadingHTTPServer):
    def __init__(self, port: int, frontend: Path, vault: Vault | None = None) -> None:
        self.session = secrets.token_hex(32)
        self.csrf = secrets.token_hex(32)
        self.workspace = Workspace(vault) if vault else None
        self.workspace_lock = Lock()
        self.operation: Operation | None = None
        self._connections = BoundedSemaphore(MAX_CONNECTIONS)
        self.assets = {
            "/": ("text/html; charset=utf-8", (frontend / "index.html").read_bytes()),
            "/assets/main.js": ("text/javascript; charset=utf-8", (frontend / "dist/main.js").read_bytes()),
            "/assets/main.css": ("text/css; charset=utf-8", (frontend / "dist/main.css").read_bytes()),
        }
        super().__init__((LOOPBACK, port), LocalHandler)
        self.vault_lock = None
        try:
            if vault is not None:
                self.vault_lock = vault.acquire_workspace()
        except (OSError, StorageError):
            super().server_close()
            raise
        self.host = f"{LOOPBACK}:{self.server_port}"
        self.origin = f"http://{self.host}"

    @property
    def launch_url(self) -> str:
        return f"{self.origin}/#access={self.session}"

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(SOCKET_IDLE_SECONDS)
        return connection, address

    def process_request(self, request, client_address):
        if not self._connections.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._connections.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._connections.release()

    def handle_error(self, request, client_address):
        # Unexpected HTTP failures must never log request data or headers.
        return

    def server_close(self):
        try:
            super().server_close()
        finally:
            if getattr(self, "vault_lock", None) is not None:
                self.vault_lock.close()
                self.vault_lock = None


class LocalHandler(BaseHTTPRequestHandler):
    server: LocalServer
    server_version = "ContactManager"
    sys_version = ""

    def log_message(self, format: str, *args: object) -> None:
        return

    def _reply(self, status: int, content_type: str, body: bytes, **headers: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in headers.items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, result, status=200):
        self._reply(status, "application/json", json.dumps(result).encode("utf-8"))

    def send_error(self, code: int, message=None, explain=None) -> None:
        self._reply(code, "text/plain; charset=utf-8", (self.responses[code][0] + "\n").encode())

    def _trusted(self, *, mutation: bool) -> bool:
        origin = self.headers.get_all("Origin")
        site = self.headers.get_all("Sec-Fetch-Site")
        if self.headers.get_all("Host") != [self.server.host]:
            return False
        if mutation:
            return origin == [self.server.origin] and site in (None, ["same-origin"])
        return origin in (None, [self.server.origin]) and site in (None, ["none"], ["same-origin"])

    def _token(self, header: str, expected: str) -> bool:
        values = self.headers.get_all(header, [])
        return len(values) == 1 and compare_digest(values[0].encode("latin-1"), expected.encode("ascii"))

    def do_GET(self) -> None:
        if not self._trusted(mutation=False):
            self.send_error(403)
        elif self.path in self.server.assets:
            self._reply(200, *self.server.assets[self.path])
        elif self.path.startswith("/api/"):
            self._api()
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        if not self._trusted(mutation=True) or not self.path.startswith("/api/"):
            self.send_error(403)
        else:
            self._api()

    def _api(self):
        if not self._token("X-Contact-Session", self.server.session) or (
            self.command == "POST" and not self._token("X-Contact-CSRF", self.server.csrf)
        ):
            self.send_error(403)
            return
        if self.path == "/api/status" and self.command == "GET":
            self._json({"status": "ready", "vault": self.server.workspace is not None, "csrf": self.server.csrf})
            return
        workspace = self.server.workspace
        if workspace is None:
            self._json({"error": "Start Contact Manager with an unlocked vault to work with contacts."}, 503)
            return
        ids = self.headers.get_all("X-Contact-Operation", [])
        side_channel = (self.command, self.path) in {("GET", "/api/operation"), ("POST", "/api/operation/cancel")}
        if (ids or side_channel) and (len(ids) != 1 or not re.fullmatch(r"[a-f0-9]{32}", ids[0])
                                     or not side_channel and (self.command != "POST" or self.path not in _TRACKED)):
            self._json({"error": "Choose a valid local operation."}, 400)
            return
        if side_channel:
            operation = self.server.operation
            if operation is None or operation.id != ids[0]:
                self._json({"stage": "", "cancellable": False, "cancelling": False})
            else:
                self._json(operation.status(cancel=self.command == "POST"))
            return
        lock = self.server.workspace_lock
        # A response can reach the browser just before the preceding handler
        # exits. Let follow-up requests pass that short handoff.
        if not lock.acquire(timeout=1):
            self._json({"error": "The workspace is busy. Wait for the current operation to finish and try again."}, 409)
            return
        try:
            self.server.operation = Operation(ids[0]) if ids else None
            self._dispatch(workspace)
        except WorkspaceError as error:
            self._json({"error": str(error)}, error.status)
        except StorageError as error:
            self._json({"error": str(error)}, 409)
        except vcf.VcfError:
            self._json({"error": "Independent export verification failed. Review compatibility or download the verified original backup."}, 409)
        except OSError:
            self._json({"error": "The local operation failed. Check disk space, permissions and the verified backup."}, 409)
        finally:
            self.server.operation = None
            lock.release()

    def _advance(self, stage, **options):
        if self.server.operation is not None:
            self.server.operation.advance(stage, **options)

    def _body(self, media_type: str, limit: int) -> bytes:
        if self.headers.get_all("Content-Type") != [media_type]:
            raise WorkspaceError("The request uses an unsupported data format.", 415)
        length = self.headers.get_all("Content-Length", [])
        if self.headers.get_all("Transfer-Encoding") or len(length) != 1 or not re.fullmatch(r"[0-9]{1,10}", length[0]):
            raise WorkspaceError("The request has an invalid upload length.")
        size = int(length[0])
        if size > limit:
            raise WorkspaceError("The file or draft exceeds the upload limit.", 413)
        if not size:
            raise WorkspaceError("Choose a nonempty file or send a valid draft.")
        deadline = monotonic() + UPLOAD_SECONDS
        previous_timeout = self.connection.gettimeout()
        result = bytearray()
        try:
            while len(result) < size:
                remaining_time = deadline - monotonic()
                if remaining_time <= 0:
                    raise TimeoutError
                self.connection.settimeout(min(SOCKET_IDLE_SECONDS, remaining_time))
                # read1 issues at most one raw read. A trickle of bytes cannot
                # reset the total upload deadline or indefinitely hold the vault lock.
                chunk = self.rfile.read1(min(size - len(result), 64 * 1024))
                if not chunk:
                    raise WorkspaceError("The upload was interrupted. Choose the file again.")
                result.extend(chunk)
            return bytes(result)
        except TimeoutError:
            raise WorkspaceError("The upload timed out. Choose the file again.", 408) from None
        finally:
            self.connection.settimeout(previous_timeout)

    @staticmethod
    def _object(value: str | bytes) -> dict:
        try:
            result = json.loads(value, object_pairs_hook=_unique_object, parse_constant=_invalid_constant)
        except (ValueError, RecursionError):
            raise WorkspaceError("The request data is malformed.") from None
        if not isinstance(result, dict):
            raise WorkspaceError("The request data must be an object.")
        return result

    def _import(self, workspace: Workspace):
        if workspace.active is not None:
            raise WorkspaceError("Close the active session before importing another.", 409)
        header = self.headers.get_all("X-Contact-Import", [])
        if len(header) != 1 or len(header[0]) > 4096 or not header[0].isascii():
            raise WorkspaceError("Choose a file and complete the import setup.")
        try:
            setup = self._object(unquote(header[0], errors="strict"))
        except UnicodeDecodeError:
            raise WorkspaceError("The import setup contains an invalid filename or name.") from None
        if set(setup) != {"filename", "name", "source", "destination", "intent"}:
            raise WorkspaceError("Complete all import setup fields.")
        filename = setup.pop("filename")
        config = ImportSetup(**setup)
        self._advance("Receiving vCard file…")
        data = self._body("application/octet-stream", vcf.MAX_FILE_BYTES)
        self._json(workspace.import_bytes(filename, data, config, progress=self._advance), 201)

    def _dispatch(self, workspace: Workspace):
        if self.command == "POST":
            if self.path == "/api/import":
                self._import(workspace)
                return
            if self.path == "/api/spreadsheet/download":
                self._advance("Generating and verifying spreadsheet…")
                result = workspace.spreadsheet_download(self._object(self._body("application/json", MAX_JSON_BYTES)))
                self._advance("Sending verified spreadsheet…", cancellable=False)
                self._spreadsheet_download(result)
                return
            if self.path in {"/api/spreadsheet/preview", "/api/spreadsheet/apply"}:
                header = self.headers.get_all("X-Contact-Spreadsheet", [])
                if len(header) != 1 or len(header[0]) > 2048:
                    raise WorkspaceError("Choose the workbook and current session.")
                metadata = self._object(header[0])
                data = self._body("application/octet-stream", spreadsheet_io.MAX_UPLOAD)
                self._json(workspace.spreadsheet_import(metadata, data, apply=self.path.endswith("/apply")))
                return
            if self.path == "/api/session/export":
                filename, exported = workspace.export(self._object(self._body("application/json", MAX_JSON_BYTES)), progress=self._advance)
                self._advance("Sending verified export…", cancellable=False)
                media_type = "text/csv; charset=utf-8" if filename.lower().endswith(".csv") else "application/octet-stream"
                self._reply(200, media_type, exported.payload, **{
                    "Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename, safe=""),
                    "X-Contact-Count": str(len(exported.contact_ids)), "X-Contact-SHA256": exported.sha256,
                })
                return
            if self.path == "/api/session/export/report":
                report = workspace.export_preview(self._object(self._body("application/json", MAX_JSON_BYTES)),
                                                  report=True, progress=self._advance)
                self._advance("Sending compatibility report…", cancellable=False)
                self._reply(200, "application/json", json.dumps(report, ensure_ascii=True).encode(), **{
                    "Content-Disposition": "attachment; filename=contact-compatibility-report.json",
                })
                return
            handlers = {
                "/api/session/open": lambda payload: workspace.open(payload.get("session"), progress=self._advance),
                "/api/session/close": lambda payload: workspace.close(payload.get("session")),
                "/api/contact/validate": workspace.validate_draft, "/api/contact/save": workspace.save_draft,
                "/api/contact/membership": workspace.contact_membership,
                "/api/review/decide": workspace.decide, "/api/session/undo": workspace.undo,
                "/api/review/automatic": lambda payload: workspace.apply_automatic(payload, progress=self._advance),
                "/api/merge/preview": workspace.merge_preview, "/api/merge/apply": workspace.merge,
                "/api/merge/decision": workspace.duplicate_decision,
                "/api/session/restore": workspace.restore,
                "/api/session/export/preview": lambda payload: workspace.export_preview(payload, progress=self._advance),
                "/api/settings": workspace.save_settings, "/api/settings/session": workspace.configure_session,
                "/api/storage/delete": workspace.delete_storage,
            }
            if handler := handlers.get(self.path):
                self._json(handler(self._object(self._body("application/json", MAX_JSON_BYTES))))
                return
            self.send_error(404)
            return

        url = urlsplit(self.path)
        if url.path == "/api/spreadsheet/template" and not url.query:
            self._spreadsheet_download(workspace.spreadsheet_template())
            return
        if url.path == "/api/workspace" and not url.query:
            self._json(workspace.home())
            return
        if url.path == "/api/settings" and not url.query:
            self._json(workspace.settings())
            return
        if url.path == "/api/storage" and not url.query:
            self._json(workspace.storage())
            return
        if url.path not in {"/api/contacts", "/api/contact", "/api/session/backup", "/api/review",
                            "/api/duplicates", "/api/history", "/api/history/event", "/api/storage/backup"}:
            self.send_error(404)
            return
        try:
            queries = parse_qsl(url.query, keep_blank_values=True,
                                max_num_fields=8 if url.path == "/api/contacts" else 6, errors="strict")
        except ValueError:
            raise WorkspaceError("The contact query is invalid.") from None
        args = dict(queries)
        if len(args) != len(queries):
            raise WorkspaceError("The contact query contains a repeated parameter.")
        if url.path == "/api/storage/backup":
            if set(args) != {"id"}:
                raise WorkspaceError("Choose the exact original backup to download.")
            archived, payload = workspace.vault.original(args["id"])
            self._reply(200, "application/octet-stream", payload, **{
                "Content-Disposition": "attachment; filename*=UTF-8''" + quote(archived.backup_name, safe=""),
            })
            return
        active = workspace.require_active(args.pop("session", None))
        if url.path == "/api/contacts":
            self._json(workspace.browse(active, args))
        elif url.path == "/api/review":
            self._json(workspace.review_page(active, args))
        elif url.path == "/api/duplicates":
            self._json(workspace.duplicate_page(active, args))
        elif url.path == "/api/history":
            self._json(workspace.history_page(active, args))
        elif url.path == "/api/history/event":
            self._json(workspace.history_event(active, args))
        elif url.path == "/api/contact":
            self._json(active.detail(args.get("id", "")))
        else:
            archived, payload = workspace.vault.original(active.snapshot.id)
            if archived.sha256 != active.snapshot.sha256:
                raise WorkspaceError("The backup checksum changed. Reopen the session.", 409)
            self._reply(200, "application/octet-stream", payload, **{
                "Content-Disposition": "attachment; filename*=UTF-8''" + quote(archived.backup_name, safe=""),
            })

    def _spreadsheet_download(self, result):
        filename, content_type, payload = result
        self._reply(200, content_type, payload, **{
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename, safe=""),
        })


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=3000)
    parser.add_argument("--vault", type=Path, help="Existing encrypted vault")
    parser.add_argument("--recovery", action="store_true", help="Prompt for the saved recovery code")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("port must be between 0 and 65535")
    try:
        vault = None
        if args.vault:
            key = keys.prompt_code() if args.recovery or not keys.native_available() else keys.load(args.vault)
            vault = Vault(args.vault, key)
            vault.verify_key()
        server = LocalServer(args.port, FRONTEND, vault)
    except FileNotFoundError:
        parser.exit(1, "Vault or frontend files are missing. Check the vault and build the frontend.\n")
    except (keys.KeyError, StorageError) as error:
        parser.exit(1, f"{error}\n")
    except OSError:
        parser.exit(1, "Unable to start Contact Manager. Check the local port and permissions.\n")
    with server:
        print(f"Open Contact Manager privately at {server.launch_url}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
