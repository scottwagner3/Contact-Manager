"""Offline VCF import, verified original backup, inspection, and export."""

import argparse
import json
import secrets
import sys
from pathlib import Path

from . import keys, vcf
from .storage import StorageError, Vault, write_download


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vault", type=Path, help="Vault directory in your private user profile")
    parser.add_argument("--recovery", action="store_true", help="Prompt for a saved recovery code")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("new-recovery-code", help="Generate a 256-bit code in a private terminal")
    commands.add_parser("init", help="Create an encrypted vault")
    commands.add_parser("recover-key", help="Verify a saved recovery code and enroll it in the OS store")
    commands.add_parser("list-backups", help="List encrypted original backup IDs")
    importing = commands.add_parser("import", help="Back up and inspect a VCF")
    importing.add_argument("source", type=Path)
    for name in ("inspect", "backup", "export"):
        command = commands.add_parser(name)
        command.add_argument("session")
        if name in {"backup", "export"}:
            command.add_argument("--out", type=Path, required=name == "export")
        if name == "export":
            command.add_argument("--contact", action="append", default=[], help="Select an internal contact ID")
            command.add_argument("--accept-warnings", action="store_true")
    args = parser.parse_args(argv)
    if args.command != "new-recovery-code" and args.vault is None:
        parser.error("--vault is required for this command")
    return args


def _summary(snapshot) -> dict:
    return {
        "session": snapshot.id,
        "sha256": snapshot.sha256,
        "contacts": [{"id": record.id, "version": record.card.version} for record in snapshot.records],
        "issues": [
            {"code": issue.code, "line": issue.line, "blocks_export": issue.blocking}
            for issue in snapshot.issues
        ],
    }


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    try:
        if args.command == "new-recovery-code":
            if not sys.stdin.isatty() or not sys.stderr.isatty():
                raise keys.KeyError("Generate and record the recovery code in a private terminal.")
            print(secrets.token_hex(32), file=sys.stderr)
            return 0

        if args.recovery or args.command in {"init", "recover-key"} or not keys.native_available():
            key = keys.prompt_code()
        else:
            key = keys.load(args.vault)
        vault = Vault(args.vault, key)

        if args.command == "init":
            vault.initialize()
            if keys.native_available() and not args.recovery:
                keys.enroll(vault.directory, key)
            print("Encrypted vault created.")
        elif args.command == "recover-key":
            if not keys.native_available():
                raise keys.KeyError("Use the recovery code when opening this vault.")
            vault.verify_key()
            keys.enroll(vault.directory, key)
            print("Verified key enrolled in the OS credential store.")
        elif args.command == "import":
            print(json.dumps(_summary(vault.import_file(args.source)), indent=2))
        elif args.command == "inspect":
            print(json.dumps(_summary(vault.inspect(args.session)), indent=2))
        elif args.command == "list-backups":
            print(json.dumps(vault.backup_ids()))
        elif args.command == "backup":
            archive, payload = vault.original(args.session)
            destination = args.out or Path(archive.backup_name)
            write_download(destination, payload)
            print(f"Original backup verified and written. SHA-256 {archive.sha256}")
        else:
            exported = vault.export(args.session, selected=tuple(args.contact), acknowledge_warnings=args.accept_warnings)
            write_download(args.out, exported.payload)
            print(f"Verified and exported {len(exported.contact_ids)} records. SHA-256 {exported.sha256}")
        return 0
    except (StorageError, vcf.VcfError, keys.KeyError) as error:
        print(error, file=sys.stderr)
    except OSError:
        print("The local file operation failed. Check permissions, available space, and the vault path.", file=sys.stderr)
    except KeyboardInterrupt:
        print("\nOperation interrupted.", file=sys.stderr)
        return 130
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
