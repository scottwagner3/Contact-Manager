"""Offline VCF import, verified backup, cleanup scanning, and export."""

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from . import address_rules, email_rules, keys, organization_rules, phone_rules, remaining_rules, vcf
from .cleanup import CleanupError, Engine, Mode
from .name_rules import NameOrder, build_rules
from .storage import Snapshot, StorageError, Vault, write_download


def _mode_override(value: str) -> tuple[str, Mode]:
    rule, _, mode = value.partition("=")
    try:
        return rule, Mode(mode)
    except ValueError:
        raise argparse.ArgumentTypeError("Use RULE=A, RULE=P, RULE=M, or RULE=I.") from None


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vault", type=Path, help="Vault directory in your private user profile")
    parser.add_argument("--recovery", action="store_true",
                        help="Prompt for a saved code, or skip OS credential enrollment on init")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Create an encrypted vault")
    commands.add_parser("recover-key", help="Verify a saved recovery code and enroll it in the OS store")
    commands.add_parser("list-backups", help="List encrypted original backup IDs")
    importing = commands.add_parser("import", help="Back up and inspect a VCF")
    importing.add_argument("source", type=Path)
    scan = commands.add_parser("scan", help="Preview cleanup on a verified import")
    scan.add_argument("session")
    scan.add_argument("--mode", action="append", type=_mode_override, default=[], metavar="RULE=MODE",
                      help="Use a more conservative rule mode or ignore a rule. Repeat as needed.")
    scan.add_argument("--name-order", type=NameOrder, choices=tuple(NameOrder),
                      help="Preferred order for proposed display names")
    scan.add_argument("--phone-region", type=phone_rules.scan_region, metavar="COUNTRY",
                      help="Country evidence for local numbers, as a two-letter region code")
    scan.add_argument("--phone-format", type=phone_rules.Format, choices=tuple(phone_rules.Format),
                      default=phone_rules.Format.INTERNATIONAL)
    scan.add_argument("--region-style", type=address_rules.Style, choices=tuple(address_rules.Style),
                      default=address_rules.Style.ABBREVIATED)
    scan.add_argument("--street-style", type=address_rules.Style, choices=tuple(address_rules.Style),
                      default=address_rules.Style.ABBREVIATED)
    scan.add_argument("--show-values", action="store_true", help="Show proposed values in a private terminal")
    for name in ("inspect", "backup", "export"):
        command = commands.add_parser(name)
        command.add_argument("session")
        if name in {"backup", "export"}:
            command.add_argument("--out", type=Path, required=name == "export")
        if name == "export":
            scope = command.add_mutually_exclusive_group(required=True)
            scope.add_argument("--all", action="store_true", help="Export every contact in the import")
            scope.add_argument("--contact", action="append", help="Select an internal contact ID. Repeat as needed.")
            command.add_argument("--accept-warnings", action="store_true")
    args = parser.parse_args(argv)
    if args.vault is None:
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


def _scan(snapshot: Snapshot, engine: Engine, show_values: bool) -> None:
    if any(issue.blocking for issue in snapshot.issues):
        raise CleanupError("Resolve the import integrity issues before running cleanup.")
    print(json.dumps({"session": snapshot.id, "sha256": snapshot.sha256, "contacts": len(snapshot.records)}))
    scans = engine.scan_session(record.card for record in snapshot.records)
    for record, findings in zip(snapshot.records, scans, strict=True):
        for finding in findings:
            evidence = finding.evidence
            result = {
                "contact": record.id,
                "rule": finding.rule_id,
                "mode": finding.mode,
                "confidence": evidence.confidence,
                "reason": evidence.reason,
                "fields": [asdict(field) for field in evidence.fields],
                "has_proposal": bool(evidence.changes or evidence.choices),
            }
            if evidence.choices:
                result["choices"] = evidence.choices
            if show_values and evidence.changes:
                result["changes"] = [asdict(change) for change in evidence.changes]
            print(json.dumps(result))


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    try:
        if args.command == "init":
            vault = Vault.initialize(args.vault, confirm_key=keys.confirm_new_code)
            if keys.native_available() and not args.recovery:
                keys.enroll(vault.directory, vault.key)
            print("Encrypted vault created.")
            return 0

        if args.recovery or args.command == "recover-key" or not keys.native_available():
            key = keys.prompt_code()
        else:
            key = keys.load(args.vault)
        vault = Vault(args.vault, key)

        if args.command == "recover-key":
            if not keys.native_available():
                raise keys.KeyError("Use the recovery code when opening this vault.")
            vault.verify_key()
            keys.enroll(vault.directory, key)
            print("Verified key enrolled in the OS credential store.")
        elif args.command == "import":
            print(json.dumps(_summary(vault.import_file(args.source)), indent=2))
        elif args.command == "inspect":
            print(json.dumps(_summary(vault.inspect(args.session)), indent=2))
        elif args.command == "scan":
            if args.show_values and not sys.stdout.isatty():
                raise CleanupError("Show contact values only in a private terminal.")
            rules = (
                *build_rules(args.name_order),
                *phone_rules.build_rules(args.phone_format, args.phone_region),
                *email_rules.build_rules(),
                *address_rules.build_rules(args.region_style, args.street_style),
                *organization_rules.build_rules(),
                *remaining_rules.build_rules(),
            )
            engine = Engine(rules, dict(args.mode))
            _scan(vault.inspect(args.session), engine, args.show_values)
        elif args.command == "list-backups":
            print(json.dumps(vault.backup_ids()))
        elif args.command == "backup":
            archive, payload = vault.original(args.session)
            destination = args.out or Path(archive.backup_name)
            write_download(destination, payload)
            print(f"Original backup verified and written. SHA-256 {archive.sha256}")
        else:
            selection = None if args.all else tuple(args.contact)
            exported = vault.export(args.session, selected=selection, acknowledge_warnings=args.accept_warnings)
            write_download(args.out, exported.payload)
            print(f"Verified and exported {len(exported.contact_ids)} records. SHA-256 {exported.sha256}")
        return 0
    except (CleanupError, StorageError, vcf.VcfError, keys.KeyError) as error:
        print(error, file=sys.stderr)
    except OSError:
        print("The local file operation failed. Check permissions, available space, and the vault path.", file=sys.stderr)
    except KeyboardInterrupt:
        print("\nOperation interrupted.", file=sys.stderr)
        return 130
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
