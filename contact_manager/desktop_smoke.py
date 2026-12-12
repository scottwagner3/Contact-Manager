"""Exercise an installed development build with a disposable synthetic vault."""

import hashlib
import json
import os
import platform
import ssl
import sys
import tempfile
import tkinter as tk
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import quote, urlencode

from contact_manager import __version__, keys
from contact_manager.desktop import WorkspaceHost, desktop_instance, unlock_vault
from contact_manager.storage import StorageError, Vault, _close, _engine, write_download

_SYNTHETIC = (b"BEGIN:VCARD\r\nVERSION:3.0\r\nN:Testing;Synthetic;;;\r\nFN:Synthetic Testing\r\n"
              b"EMAIL:fixture@example.invalid\r\nX-SYNTHETIC:Preserve\r\nEND:VCARD\r\n")


def require(condition, detail):
    if not condition:
        raise RuntimeError(detail)


def request(server, path, *, status=200, body=None, headers=None, auth=True):
    client = HTTPConnection(*server.server_address, timeout=10)
    request_headers = dict(headers or {})
    if auth:
        request_headers["X-Contact-Session"] = server.session
    if isinstance(body, dict):
        body = json.dumps(body).encode()
        request_headers["Content-Type"] = "application/json"
    if body is not None:
        request_headers.update({"Origin": server.origin, "X-Contact-CSRF": server.csrf})
    try:
        client.request("GET" if body is None else "POST", path, body=body, headers=request_headers)
        response = client.getresponse()
        contents = response.read()
        require(response.status == status, f"{path.partition('?')[0]} returned HTTP {response.status}, expected {status}.")
        return contents
    finally:
        client.close()


def exercise_workspace(vault):
    with WorkspaceHost(vault) as workspace:
        server = workspace.server
        require(server.server_address[0] == "127.0.0.1", "Workspace is not confined to loopback.")
        for path in ("/", "/assets/main.js", "/assets/main.css"):
            require(bool(request(server, path, auth=False)), "Missing bundled frontend asset.")
        request(server, "/api/status", status=403, auth=False)
        request(server, "/api/status", status=403, headers={"Host": "external.invalid"})
        ready = json.loads(request(server, "/api/status"))
        require(ready["vault"] and ready["csrf"] == server.csrf, "Authenticated workspace did not start.")
        active = json.loads(request(server, "/api/import", status=201, body=_SYNTHETIC, headers={
            "Content-Type": "application/octet-stream",
            "X-Contact-Import": quote(json.dumps({
                "filename": "synthetic.vcf", "name": "Synthetic package smoke", "source": "generic",
                "destination": "generic", "intent": "cleanup"
            }), safe=""),
        }))
        session = active["id"]
        ids = {"session": session}
        rows = json.loads(request(server, "/api/contacts?" + urlencode(ids)))
        contact, = rows["contacts"]
        detail = json.loads(request(server, "/api/contact?" + urlencode({**ids, "id": contact["id"]})))
        name = next(field for field in detail["fields"] if field["name"] == "FN")
        payload = {**ids, "basis": detail["basis"], "contact": detail["id"], "revision": detail["revision"], "edits": [
            {"index": name["index"], "name": "FN", "parts": ["Synthetic Export"], "label": None}
        ]}
        staged = json.loads(request(server, "/api/contact/validate", body=payload))
        edited = json.loads(request(server, "/api/contact/save", body={**payload, "token": staged["token"]}))
        exported = request(server, "/api/session/export", body={
            **ids, "basis": edited["basis"], "epoch": edited["epoch"], "scope": "all", "selected": None,
            "filename": "synthetic-export.vcf", "acknowledgeWarnings": True,
        })
        require(b"FN:Synthetic Export" in exported and b"X-SYNTHETIC:Preserve" in exported,
                "Verified export did not retain the working values and protected field.")
        backup = request(server, "/api/session/backup?" + urlencode(ids))
        require(backup == _SYNTHETIC, "The exact original changed.")
        previous_secret = server.session

    with WorkspaceHost(vault) as restarted:
        require(restarted.server.session != previous_secret, "Restart reused the launch credential.")
        request(restarted.server, "/api/status", auth=False, status=403,
                headers={"X-Contact-Session": previous_secret})
        opened = json.loads(request(restarted.server, "/api/session/open", body=ids))
        require(opened["contacts"] == 1 and opened["modified"], "The encrypted working session did not reopen.")
    return session


def _exercise(report):
    def offline(event, args):
        if event == "socket.connect" and isinstance(args[1], tuple) and args[1][0] != "127.0.0.1":
            raise RuntimeError("The installed workspace attempted to connect outside loopback.")

    sys.addaudithook(offline)
    report["stage"] = "native runtime"
    if sys.platform == "linux" and not os.environ.get("DISPLAY"):
        report["tcl"] = str(tk.Tcl().call("info", "patchlevel"))
        report["tk"] = "headless Linux check"
    else:
        root = tk.Tk()
        root.withdraw()
        try:
            root.update_idletasks()
            report["tcl"] = str(root.tk.call("info", "patchlevel"))
            report["tk"] = str(root.tk.call("package", "present", "Tk"))
        finally:
            root.destroy()
    with _close(_engine().connect(":memory:")) as connection:
        connection.execute("PRAGMA key = 'synthetic runtime probe'")
        report["sqlcipher"] = connection.execute("PRAGMA cipher_version").fetchone()[0]
        report["nativeOpenSSL"] = connection.execute("PRAGMA cipher_provider_version").fetchone()[0]
        options = {option for option, in connection.execute("PRAGMA compile_options")}
        require({"OMIT_LOAD_EXTENSION", "TEMP_STORE=3"} <= options, "Required native storage compile options are missing.")
    report["stage"] = "vault startup and installed workspace"
    with tempfile.TemporaryDirectory(prefix="contact-manager-installed-smoke-") as temp:
        directory = Path(temp)
        with desktop_instance(directory):
            try:
                with desktop_instance(directory):
                    raise RuntimeError("A duplicate launcher acquired the active instance lock.")
            except StorageError:
                pass
            vault = Vault.initialize(directory / "Vault", confirm_key=lambda _: None)
            if keys.native_available():
                try:
                    keys.enroll(vault.directory, vault.key)
                    credential = unlock_vault(vault.directory)
                    require(credential.key == vault.key, "Native credential readback did not match.")
                    session = exercise_workspace(credential)
                finally:
                    # This account is bound to a new disposable directory and has no prior credential.
                    backend, account = keys._backend(), keys._account(vault.directory)
                    if backend.get_password(keys._SERVICE, account) is not None:
                        backend.delete_password(keys._SERVICE, account)
            else:
                session = exercise_workspace(vault)
            report["credentialStore"] = "enroll/read/use/delete" if keys.native_available() else "unavailable"
            report["stage"] = "recovery"
            recovered = unlock_vault(vault.directory, vault.key.hex())
            require(recovered.key == vault.key, "The saved code did not recover the working vault.")
            vault.catalog.unlink()
            archived, payload = recovered.original(session)
            destination = directory / "recovered-original.vcf"
            write_download(destination, payload)
            require(destination.read_bytes() == _SYNTHETIC and archived.sha256 == hashlib.sha256(payload).hexdigest(),
                    "Catalog-independent recovery did not preserve the original.")


def smoke_report(path):
    report = {"result": "failed", "version": __version__, "frozen": bool(getattr(sys, "frozen", False)),
              "platform": sys.platform, "architecture": platform.machine(), "python": platform.python_version(),
              "pythonOpenSSL": ssl.OPENSSL_VERSION}
    try:
        _exercise(report)
    except Exception as error:
        report["error"] = str(error) if isinstance(error, (RuntimeError, StorageError, keys.KeyError, tk.TclError)) else type(error).__name__
    else:
        report.update(result="passed", stage="finished")
    with path.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2)
    return 0 if report["result"] == "passed" else 1
