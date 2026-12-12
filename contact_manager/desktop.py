"""Native launcher for the encrypted, browser-based workspace."""

import os
import secrets
import sys
import tkinter as tk
import webbrowser
from contextlib import ExitStack, contextmanager
from pathlib import Path
from threading import Thread
from tkinter import filedialog, messagebox, simpledialog, ttk

from contact_manager import __version__, keys
from contact_manager.server import FRONTEND, LocalServer
from contact_manager.storage import StorageError, Vault, process_lock, write_download

APP_NAME = "Contact Manager"
WINDOWS_MUTEX = r"Local\ContactManagerDesktop"


def data_directory() -> Path:
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA")
        if not local or not Path(local).is_absolute():
            raise StorageError("Windows did not provide a per-user application data directory.")
        return Path(local) / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    return Path.home() / ".local" / "state" / "contact-manager"


@contextmanager
def desktop_instance(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name != "nt" and directory.stat().st_mode & 0o077:
        raise StorageError("The application data directory must be private to the current account.")
    with ExitStack() as cleanup:
        cleanup.enter_context(process_lock(directory / ".desktop.lock", "Contact Manager is already open. Use its launcher window."))
        if sys.platform == "win32":
            # Inno Setup checks the same mutex before replacing running files.
            import ctypes
            from ctypes import wintypes

            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
            kernel.CreateMutexW.restype = wintypes.HANDLE
            kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
            handle = kernel.CreateMutexW(None, False, WINDOWS_MUTEX)
            error = ctypes.get_last_error()
            if not handle:
                raise StorageError("Could not start the desktop instance. Check Windows permissions.")
            cleanup.callback(kernel.CloseHandle, handle)
            if error == 183:  # ERROR_ALREADY_EXISTS
                raise StorageError("Contact Manager is already open. Use its launcher window.")
        yield


def unlock_vault(directory: Path, recovery: str | None = None) -> Vault:
    key = keys.load(directory) if recovery is None else keys.parse_code(recovery)
    vault = Vault(directory, key)
    vault.verify_key()
    return vault


class WorkspaceHost:
    def __init__(self, vault):
        self.server = LocalServer(0, FRONTEND, vault)
        # Finish accepted requests before releasing the vault and instance locks.
        self.server.daemon_threads = False
        self.thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": .1})
        try:
            self.thread.start()
        except RuntimeError:
            self.server.server_close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exception):
        self.close()

    def close(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()


class RecoveryConfirmation(simpledialog.Dialog):
    def __init__(self, parent, generated):
        self.generated = generated
        super().__init__(parent, "Save your recovery code")

    def body(self, frame):
        ttk.Label(frame, text="Save this code privately, outside the vault.\n"
                              "Re-enter it to confirm that you can recover your data.").pack(anchor="w", pady=(0, 8))
        display = ttk.Entry(frame, width=68)
        display.insert(0, self.generated.hex())
        display.configure(state="readonly")
        display.pack(fill="x")
        ttk.Label(frame, text="Confirm saved recovery code").pack(anchor="w", pady=(8, 0))
        self.confirm = ttk.Entry(frame, show="•", width=68)
        self.confirm.pack(fill="x")
        return self.confirm

    def validate(self):
        try:
            if secrets.compare_digest(keys.parse_code(self.confirm.get().strip()), self.generated):
                return True
        except keys.KeyError:
            pass
        messagebox.showerror(APP_NAME, "The entered code does not match. Check your saved copy.", parent=self)
        return False

    def apply(self):
        self.result = True


class BackupSelection(simpledialog.Dialog):
    def __init__(self, parent, identifiers):
        self.identifiers = identifiers
        super().__init__(parent, "Recover an original backup")

    def body(self, frame):
        ttk.Label(frame, text="Select an encrypted archive. The restored vCard will be plaintext.").pack(anchor="w")
        self.choice = ttk.Combobox(frame, values=self.identifiers, state="readonly", width=44)
        self.choice.current(0)
        self.choice.pack(fill="x", pady=8)
        return self.choice

    def apply(self):
        self.result = self.choice.get()


class Cancelled(Exception):
    """The user closed the new-vault confirmation."""


class Launcher:
    def __init__(self, root, directory):
        self.root = root
        self.directory = directory / "Vault"
        self.host = None
        self.vault = None
        self.shutdown = None
        root.title(APP_NAME)
        root.protocol("WM_DELETE_WINDOW", self.quit)
        if sys.platform == "darwin":
            root.createcommand("tk::mac::Quit", self.quit)
        frame = ttk.Frame(root, padding=20)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text=APP_NAME, font=("TkDefaultFont", 18, "bold")).pack(anchor="w")
        ttk.Label(frame, text=f"{__version__} · Development build").pack(anchor="w", pady=(2, 12))
        self.status = tk.StringVar()
        ttk.Label(frame, textvariable=self.status, wraplength=440).pack(anchor="w", fill="x", pady=(0, 12))
        self.primary = ttk.Button(frame, command=self.primary_action)
        self.primary.pack(anchor="w", fill="x", pady=3)
        self.recover = ttk.Button(frame, text="Unlock with recovery code…", command=self.recovery)
        self.recover.pack(anchor="w", fill="x", pady=3)
        self.archive = ttk.Button(frame, text="Recover a verified original…", command=self.recover_original)
        self.archive.pack(anchor="w", fill="x", pady=3)
        self.restart = ttk.Button(frame, text="Restart workspace…", command=lambda: self.stop(restart=True))
        self.restart.pack(anchor="w", fill="x", pady=3)
        self.exit = ttk.Button(frame, text="Quit Contact Manager", command=self.quit)
        self.exit.pack(anchor="w", fill="x", pady=(10, 0))
        self.state("Choose Create encrypted vault to begin with synthetic data.")
        if self.directory.exists():
            self.status.set("Unlocking the saved vault…")
            root.after(50, self.open_saved)

    def state(self, status):
        self.status.set(status)
        running = self.host is not None
        exists = self.directory.exists()
        label = "Open workspace in browser" if running else "Open saved vault" if exists else "Create encrypted vault…"
        self.primary.configure(text=label, state="disabled" if self.shutdown else "normal")
        self.recover.configure(state="normal" if exists and not running and not self.shutdown else "disabled")
        self.archive.configure(state="normal" if exists and not running and not self.shutdown else "disabled")
        self.restart.configure(state="normal" if running and not self.shutdown else "disabled")
        self.exit.configure(state="disabled" if self.shutdown else "normal")

    def primary_action(self):
        if self.host:
            self.open_browser()
        elif self.directory.exists():
            self.open_saved()
        else:
            self.create_vault()

    def open_saved(self):
        try:
            self.start(unlock_vault(self.directory))
        except (keys.KeyError, StorageError, OSError):
            self.state("The stored OS credential could not open this vault. Use your saved recovery code. "
                       "If the catalog is unavailable, recover an original backup.")

    def create_vault(self):
        def confirm(key):
            if not RecoveryConfirmation(self.root, key).result:
                raise Cancelled

        try:
            vault = Vault.initialize(self.directory, confirm_key=confirm)
        except Cancelled:
            return
        except (StorageError, OSError):
            self.state("Could not create the vault. Check permissions and free space. Existing files were kept.")
            return
        self.enroll_and_start(vault)

    def recovery(self):
        code = simpledialog.askstring("Unlock vault", "Enter your saved recovery code.", show="•", parent=self.root)
        if code is None:
            return
        try:
            vault = unlock_vault(self.directory, code.strip())
        except (keys.KeyError, StorageError, OSError):
            self.state("Could not unlock the catalog. Check your saved code. "
                       "If the catalog was damaged, try recovering a verified original.")
            return
        if keys.native_available() and messagebox.askyesno(APP_NAME, "Save this verified key in your OS credential store?",
                                                           parent=self.root):
            self.enroll_and_start(vault)
        else:
            self.start(vault)

    def enroll_and_start(self, vault):
        note = ""
        if keys.native_available():
            try:
                keys.enroll(self.directory, vault.key)
            except keys.KeyError:
                note = " Keep your recovery code. The OS credential store could not save the key."
        self.start(vault, note)

    def recover_original(self):
        code = simpledialog.askstring("Recover an original", "Enter your saved recovery code.",
                                      show="•", parent=self.root)
        if code is None:
            return
        try:
            vault = Vault(self.directory, keys.parse_code(code.strip()))
            with vault.acquire_workspace():
                identifiers = vault.backup_ids()
                if not identifiers:
                    self.state("No encrypted originals are available in this vault.")
                    return
                identifier = BackupSelection(self.root, identifiers).result
                if identifier is None:
                    return
                archived, payload = vault.original(identifier)
                chosen = filedialog.asksaveasfilename(parent=self.root, title="Save verified plaintext vCard",
                    initialfile=archived.backup_name, defaultextension=".vcf")
                if chosen:
                    write_download(Path(chosen), payload)
                    self.state("Verified original saved. Keep the plaintext vCard in a private location.")
        except (keys.KeyError, StorageError, OSError) as error:
            self.state(str(error) if isinstance(error, (StorageError, keys.KeyError)) else
                       "Could not recover this original. Check available disk space and permissions.")

    def start(self, vault, note=""):
        try:
            self.host = WorkspaceHost(vault)
        except (StorageError, OSError, RuntimeError) as error:
            self.state(str(error) if isinstance(error, StorageError) else
                       "Could not start the local workspace. Check installation files and permissions.")
            return
        self.vault = vault
        self.state("Workspace running locally. Keep this window open while you work." + note)
        self.open_browser()

    def open_browser(self):
        try:
            opened = webbrowser.open(self.host.server.launch_url)
        except (OSError, webbrowser.Error):
            opened = False
        if not opened:
            self.state("Could not open the default browser. Set a default browser and try again.")

    def quit(self):
        if self.host:
            self.stop(restart=False)
        elif not self.shutdown:
            self.root.destroy()

    def stop(self, *, restart):
        if self.shutdown or not self.host:
            return
        action = "Restart" if restart else "Quit"
        if not messagebox.askyesno(APP_NAME, f"{action} the workspace? Save any browser drafts first. "
                                             "The current operation will finish before shutdown.", parent=self.root):
            return
        self.shutdown = Thread(target=self.host.close)
        self.state("Finishing local work and closing the workspace…")
        self.shutdown.start()

        def finish():
            if self.shutdown.is_alive():
                self.root.after(100, finish)
                return
            self.host = None
            self.shutdown = None
            if restart:
                self.start(self.vault)
            else:
                self.vault = None
                self.root.destroy()

        self.root.after(100, finish)


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--development-smoke":
        from contact_manager.desktop_smoke import smoke_report

        return smoke_report(Path(sys.argv[2]))
    root = tk.Tk()
    root.withdraw()
    root.report_callback_exception = lambda *_: messagebox.showerror(
        APP_NAME, "The local action failed. Check the installation and vault permissions.", parent=root)
    try:
        directory = data_directory()
        with desktop_instance(directory):
            launcher = Launcher(root, directory)
            root.deiconify()
            try:
                root.mainloop()
            finally:
                if launcher.shutdown:
                    launcher.shutdown.join()
                elif launcher.host:
                    launcher.host.close()
    except (StorageError, OSError) as error:
        messagebox.showerror(APP_NAME, str(error) if isinstance(error, StorageError) else
                             "Could not open the per-user application data directory.", parent=root)
        root.destroy()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
