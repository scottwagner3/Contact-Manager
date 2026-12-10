"""Vault recovery codes and explicit platform credential stores."""

import getpass
import hashlib
import os
import re
import secrets
import sys
import warnings
from pathlib import Path

_SERVICE = "Contact Manager encryption"
_CODE = re.compile(r"[0-9a-fA-F]{64}")


class KeyError(ValueError):
    """A safe key-management diagnostic."""


def parse_code(code: str) -> bytes:
    if not _CODE.fullmatch(code):
        raise KeyError("Enter a 64-character hexadecimal recovery code.")
    return bytes.fromhex(code)


def prompt_code(prompt: str = "Vault recovery code: ") -> bytes:
    if not sys.stdin.isatty():
        raise KeyError("Enter the recovery code from a private, interactive terminal.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            return parse_code(getpass.getpass(prompt))
    except getpass.GetPassWarning:
        raise KeyError("The terminal cannot conceal input.") from None


def confirm_new_code(key: bytes) -> None:
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise KeyError("Create the vault and record its recovery code in a private terminal.")
    print("Save this recovery code in a protected location separate from the vault.", file=sys.stderr)
    print(key.hex(), file=sys.stderr)
    if not secrets.compare_digest(prompt_code("Re-enter the generated recovery code: "), key):
        raise KeyError("The entered code did not match the generated recovery code.")


def native_available() -> bool:
    return sys.platform in {"win32", "darwin"}


def _backend():
    # Explicit selection prevents environment settings or third-party keyring
    # plugins from selecting an unencrypted file backend.
    if sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring

        backend = WinVaultKeyring()
        backend.persist = "local machine"
        return backend
    if sys.platform == "darwin":
        from keyring.backends.macOS import Keyring

        return Keyring()
    raise KeyError("This platform uses interactive recovery-code entry.")


def _account(directory: Path) -> str:
    canonical = os.path.normcase(str(directory.resolve()))
    return hashlib.sha256(os.fsencode(canonical)).hexdigest()


def load(directory: Path) -> bytes:
    try:
        password = _backend().get_password(_SERVICE, _account(directory))
    except Exception:
        raise KeyError("The OS credential store is unavailable. Use --recovery with your saved code.") from None
    if password is None:
        raise KeyError("No OS credential was found. Use --recovery or recover-key.") from None
    return parse_code(password)


def enroll(directory: Path, key: bytes) -> None:
    try:
        backend = _backend()
        account = _account(directory)
        backend.set_password(_SERVICE, account, key.hex())
        if backend.get_password(_SERVICE, account) != key.hex():
            raise RuntimeError
    except Exception:
        raise KeyError("Could not verify OS credential enrollment. Keep your recovery code and use --recovery.") from None
