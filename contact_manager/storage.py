"""Encrypted VCF originals and a transactional, provider-independent contact index."""

import hashlib
import os
import re
import secrets
import stat
import tempfile
import uuid
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Self

from . import providers, vcf

CATALOG = "workspace.sqlite3"
ORIGINALS = "originals"
_SQLCIPHER = "4.21.0 community"
_OPENSSL = re.compile(r"OpenSSL 3\.5\.10(?:\s|$)")


class StorageError(ValueError):
    """An operation failed without exposing paths, contact values, or keys."""


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@lru_cache(maxsize=1)
def _engine():
    try:
        from sqlcipher3 import dbapi2
    except ImportError:
        raise StorageError("The audited SQLCipher build is required.") from None
    with _close(dbapi2.connect(":memory:")) as probe:
        probe.execute("PRAGMA key = 'version-check'")
        version = probe.execute("PRAGMA cipher_version").fetchone()
        provider = probe.execute("PRAGMA cipher_provider_version").fetchone()
    if version != (_SQLCIPHER,) or not provider or not _OPENSSL.match(provider[0]):
        raise StorageError("Storage requires SQLCipher 4.21.0 Community and OpenSSL 3.5.10.")
    return dbapi2


@contextmanager
def _close(connection):
    try:
        yield connection
    finally:
        connection.close()


@contextmanager
def _database(path: Path, key: bytes, mode: str):
    dbapi = _engine()
    if len(key) != 32:
        raise StorageError("A 256-bit vault key is required.")
    try:
        with _close(dbapi.connect(f"{path.resolve().as_uri()}?mode={mode}", uri=True)) as connection:
            # SQLite PRAGMAs do not accept bind parameters. Key material is hex from bytes.
            connection.execute(f"""PRAGMA key = "x'{key.hex()}'" """)
            connection.execute("PRAGMA temp_store = MEMORY")
            connection.execute("PRAGMA trusted_schema = OFF")
            connection.execute("PRAGMA foreign_keys = ON")
            if mode != "ro":
                connection.execute("PRAGMA synchronous = EXTRA")
            # Authenticate before any write, including schema changes.
            connection.execute("SELECT count(*) FROM sqlite_master").fetchone()
            yield connection
    except dbapi.Error:
        raise StorageError("Could not open or update the encrypted database. Check the vault key and disk state.") from None


def _sync_directory(directory: Path) -> None:
    if os.name != "nt":
        descriptor = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def _publish(temporary: Path, destination: Path) -> None:
    # A hard link publishes the complete file atomically and fails if it exists.
    os.link(temporary, destination)
    _sync_directory(destination.parent)


def write_download(destination: Path, payload: bytes) -> None:
    """Write a user-requested plaintext file without replacing an existing path."""
    try:
        with tempfile.TemporaryDirectory(prefix=".contact-export-", dir=destination.parent) as directory:
            temporary = Path(directory) / "download"
            with temporary.open("xb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            with temporary.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != _digest(payload):
                    raise StorageError("The staged download failed SHA-256 verification.")
            _publish(temporary, destination)
    except FileExistsError:
        raise StorageError("The destination already exists.") from None
    except OSError:
        raise StorageError("Could not write the download. Check free space and destination permissions.") from None


def _session_id(value: str) -> str:
    try:
        return str(uuid.UUID(value))
    except (ValueError, AttributeError):
        raise StorageError("Invalid session or contact identifier.") from None


def process_lock(path: Path, message: str):
    """Hold an OS-released file lock without writing any contents."""
    locked = os.fdopen(os.open(path, os.O_CREAT | os.O_RDWR, 0o600), "r+b")
    try:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(locked.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(locked.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        locked.close()
        raise StorageError(message) from None
    return locked


PROVIDERS = frozenset(providers.PROVIDERS)


@dataclass(frozen=True, slots=True)
class ImportSetup:
    name: str
    source: str
    destination: str
    intent: str

    def __post_init__(self):
        if not isinstance(self.name, str) or not 1 <= len(self.name.strip()) <= 120 or not self.name.isprintable():
            raise StorageError("Enter a session name of at most 120 printable characters.")
        if (not isinstance(self.source, str) or self.source not in PROVIDERS
                or not isinstance(self.destination, str) or self.destination not in PROVIDERS
                or self.intent not in ("cleanup", "migration", "combined")):
            raise StorageError("Choose a source, destination and workflow from the available options.")


@dataclass(frozen=True, slots=True)
class SavedSession:
    id: str
    filename: str
    imported_at: str
    contacts: int
    setup: ImportSetup | None
    backup_available: bool = True


def validate_filename(filename: str, *, extensions=(".vcf", ".vcard")) -> None:
    if (not isinstance(filename, str) or not 1 <= len(filename) <= 255
            or not filename.isprintable() or any(character in filename for character in "/\\:")
            or Path(filename).suffix.lower() not in extensions):
        raise StorageError(f"Choose a valid filename ending in {' or '.join(extensions)}.")


@dataclass(frozen=True, slots=True)
class Record:
    id: str
    card: vcf.Card


@dataclass(frozen=True, slots=True)
class Snapshot:
    id: str
    filename: str
    imported_at: str
    sha256: str
    records: tuple[Record, ...]
    issues: tuple[vcf.Issue, ...]

    @property
    def backup_name(self) -> str:
        timestamp = datetime.fromisoformat(self.imported_at).strftime("%Y%m%dT%H%M%SZ")
        stem = Path(self.filename).stem
        safe = re.sub(r"[^a-zA-Z0-9_. -]", "_", stem).strip(" .")[:90] or "contacts"
        return f"{safe}-backup-{timestamp}.vcf"


@dataclass(frozen=True, slots=True)
class Export:
    payload: bytes
    contact_ids: tuple[str, ...]
    sha256: str
    warnings: tuple[vcf.Issue, ...]


class Vault:
    def __init__(self, directory: Path, key: bytes) -> None:
        self.directory = directory.resolve()
        self.key = key
        self.catalog = self.directory / CATALOG
        self.originals = self.directory / ORIGINALS

    @classmethod
    def initialize(cls, directory: Path, *, confirm_key: Callable[[bytes], None]) -> Self:
        _engine()
        vault = cls(directory, secrets.token_bytes(32))
        if vault.directory.exists():
            raise StorageError("The vault path already exists.")
        confirm_key(vault.key)
        try:
            vault.directory.mkdir(mode=0o700)
        except FileExistsError:
            raise StorageError("The vault path already exists.") from None
        # Build the schema transactionally before publishing its filename.
        vault.originals.mkdir(mode=0o700)
        with tempfile.TemporaryDirectory(prefix=".setup-", dir=vault.directory) as staging:
            temporary = Path(staging) / CATALOG
            with _database(temporary, vault.key, "rwc") as connection, connection:
                connection.executescript("""
                    BEGIN IMMEDIATE;
                    CREATE TABLE vault (version INTEGER NOT NULL CHECK (version = 1));
                    INSERT INTO vault VALUES (1);
                    CREATE TABLE imports (
                        id TEXT PRIMARY KEY, filename TEXT NOT NULL,
                        imported_at TEXT NOT NULL, digest TEXT NOT NULL
                    );
                    CREATE TABLE records (
                        session_id TEXT NOT NULL REFERENCES imports(id),
                        ordinal INTEGER NOT NULL, id TEXT NOT NULL UNIQUE,
                        start INTEGER NOT NULL, end INTEGER NOT NULL,
                        PRIMARY KEY (session_id, ordinal)
                    );
                """)
            _publish(temporary, vault.catalog)
        return vault

    def _private(self) -> None:
        if not self.directory.is_dir():
            raise StorageError("The vault directory does not exist.")
        if os.name != "nt" and stat.S_IMODE(self.directory.stat().st_mode) & 0o077:
            raise StorageError("The vault directory must be private to the current account.")

    def verify_key(self) -> None:
        self._private()
        with _database(self.catalog, self.key, "ro") as connection:
            if connection.execute("SELECT version FROM vault").fetchall() != [(1,)]:
                raise StorageError("Unsupported vault format.")

    def _archive_path(self, session_id: str) -> Path:
        return self.originals / f"{_session_id(session_id)}.sqlite3"

    def acquire_workspace(self):
        """Hold a process lock for the local server. OS closure releases it after interruption."""
        self._private()
        return process_lock(self.directory / ".workspace.lock",
                            "Another Contact Manager workspace has this vault open, or its lock is unavailable.")

    def _read_archive(self, path: Path) -> tuple[str, str, str, str, bytes]:
        with _database(path, self.key, "ro") as connection:
            rows = connection.execute(
                "SELECT id, filename, imported_at, digest, length(payload) FROM original"
            ).fetchmany(2)
            if len(rows) != 1 or not 0 <= rows[0][4] <= vcf.MAX_FILE_BYTES:
                raise StorageError("The encrypted original backup has invalid metadata.")
            session_id, filename, imported_at, digest, _ = rows[0]
            payload = connection.execute("SELECT payload FROM original").fetchone()[0]
        if not isinstance(payload, bytes) or _digest(payload) != digest:
            raise StorageError("The encrypted original backup failed SHA-256 verification.")
        return session_id, filename, imported_at, digest, payload

    def _backup(self, session_id: str, filename: str, imported_at: str, digest: str, data: bytes) -> None:
        with tempfile.TemporaryDirectory(prefix=".import-", dir=self.originals) as directory:
            temporary = Path(directory) / "original.sqlite3"
            expected = session_id, filename, imported_at, digest, data
            with _database(temporary, self.key, "rwc") as connection, connection:
                connection.execute(
                    """CREATE TABLE original (id TEXT PRIMARY KEY, filename TEXT NOT NULL,
                       imported_at TEXT NOT NULL, digest TEXT NOT NULL, payload BLOB NOT NULL)"""
                )
                connection.execute("INSERT INTO original VALUES (?, ?, ?, ?, ?)", expected)
            if self._read_archive(temporary) != expected:
                raise StorageError("The encrypted original backup failed read-back verification.")
            _publish(temporary, self._archive_path(session_id))

    @staticmethod
    def _index(session_id: str, inspection: vcf.Inspection) -> tuple[Record, ...]:
        namespace = uuid.UUID(session_id)
        return tuple(
            Record(str(uuid.uuid5(namespace, str(ordinal))), card)
            for ordinal, card in enumerate(inspection.cards)
        )

    def import_file(self, source: Path) -> Snapshot:
        validate_filename(source.name)
        if not source.is_file():
            raise StorageError("Choose a regular .vcf or .vcard file.")
        with source.open("rb") as stream:
            data = stream.read(vcf.MAX_FILE_BYTES + 1)
        return self.import_bytes(source.name, data)

    def import_bytes(self, filename: str, data: bytes, *, setup: ImportSetup | None = None) -> Snapshot:
        """Verify and archive exact input bytes before writing the working index."""
        from . import preferences

        validate_filename(filename)
        if len(data) > vcf.MAX_FILE_BYTES:
            raise StorageError("The VCF exceeds the import size limit.")
        self.verify_key()
        session_id = str(uuid.uuid4())
        timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        digest = _digest(data)
        inspection = vcf.inspect(data)
        records = self._index(session_id, inspection)
        with _database(self.catalog, self.key, "rw") as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            # Serializing publication with catalog writers prevents backup deletion
            # from racing the interval between archive publication and indexing.
            self._backup(session_id, filename, timestamp, digest, data)
            connection.execute("INSERT INTO imports VALUES (?, ?, ?, ?)", (session_id, filename, timestamp, digest))
            preferences.save_session(connection, session_id, preferences.Session(preferences.application(connection).standard))
            connection.executemany(
                "INSERT INTO records VALUES (?, ?, ?, ?, ?)",
                [(session_id, n, record.id, record.card.start, record.card.end) for n, record in enumerate(records)],
            )
            if setup is not None:
                connection.execute("""CREATE TABLE IF NOT EXISTS import_setup (
                    session_id TEXT PRIMARY KEY REFERENCES imports(id), name TEXT NOT NULL,
                    source TEXT NOT NULL, destination TEXT NOT NULL, intent TEXT NOT NULL
                )""")
                connection.execute("INSERT INTO import_setup VALUES (?, ?, ?, ?, ?)",
                                   (session_id, setup.name, setup.source, setup.destination, setup.intent))
                preferences.remember(connection, session_id)
        return Snapshot(session_id, filename, timestamp, digest, records, inspection.issues)

    def sessions(self) -> tuple[SavedSession, ...]:
        self._private()
        with _database(self.catalog, self.key, "ro") as connection:
            setups = {}
            if connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'import_setup'").fetchone():
                setups = {identifier: ImportSetup(*fields) for identifier, *fields in connection.execute(
                    "SELECT session_id, name, source, destination, intent FROM import_setup")}
            retired = {}
            if connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'session_merges'").fetchone():
                retired = dict(connection.execute("SELECT session_id, count(*) FROM session_merges GROUP BY session_id"))
            if connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'spreadsheet_membership'").fetchone():
                for session, count in connection.execute(
                    "SELECT session_id, count(*) FROM spreadsheet_membership WHERE present = 0 GROUP BY session_id"
                ):
                    retired[session] = retired.get(session, 0) + count
            return tuple(SavedSession(identifier, filename, timestamp, count - retired.get(identifier, 0),
                                      setups.get(identifier), self._archive_path(identifier).is_file())
                         for identifier, filename, timestamp, count in connection.execute(
                             """SELECT id, filename, imported_at,
                             (SELECT count(*) FROM records WHERE session_id = imports.id)
                             FROM imports ORDER BY imported_at DESC, id DESC"""))

    def backup_ids(self) -> tuple[str, ...]:
        self._private()
        # Separate originals remain discoverable even after catalog loss.
        return tuple(
            path.stem for path in sorted(self.originals.glob("*.sqlite3"))
            if re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", path.stem)
        )

    def original(self, session_id: str) -> tuple[Snapshot, bytes]:
        self._private()
        normalized = _session_id(session_id)
        stored_id, filename, timestamp, digest, data = self._read_archive(self._archive_path(normalized))
        if normalized != stored_id:
            raise StorageError("The encrypted backup does not match the requested session.")
        return Snapshot(normalized, filename, timestamp, digest, (), ()), data

    def detached_backups(self, retention_days: int) -> list[dict]:
        with _database(self.catalog, self.key, "ro") as conn:
            attached = {row[0] for row in conn.execute("SELECT id FROM imports")}
        cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
        result = []
        for identifier in self.backup_ids():
            if identifier in attached:
                continue
            try:
                with _database(self._archive_path(identifier), self.key, "ro") as conn:
                    rows = conn.execute("SELECT id, filename, imported_at FROM original").fetchmany(2)
                if len(rows) != 1 or rows[0][0] != identifier:
                    raise StorageError("Archive identity mismatch.")
                _, filename, timestamp = rows[0]
                due = bool(retention_days and datetime.fromisoformat(timestamp) <= cutoff)
                result.append({"id": identifier, "filename": filename, "imported_at": timestamp,
                               "due": due, "available": True})
            except (StorageError, OSError, TypeError, ValueError):
                result.append({"id": identifier, "filename": None, "imported_at": None,
                               "due": False, "available": False})
        return result

    def delete_session(self, identifier: str) -> None:
        from .preferences import installed

        identifier = _session_id(identifier)
        with _database(self.catalog, self.key, "rw") as conn, conn:
            conn.execute("PRAGMA secure_delete = ON")
            conn.execute("BEGIN IMMEDIATE")
            # Never discard the working session when its recovery copy is missing or invalid.
            self._verified_session(conn, identifier)
            for table in ("review_decisions", "change_history", "session_merges", "working_cards",
                          "spreadsheet_membership", "session_preferences", "import_setup", "records"):
                if installed(conn, table):
                    conn.execute(f"DELETE FROM {table} WHERE session_id = ?", (identifier,))
            conn.execute("DELETE FROM imports WHERE id = ?", (identifier,))

    def delete_detached_backup(self, identifier: str) -> None:
        identifier = _session_id(identifier)
        with _database(self.catalog, self.key, "rw") as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM imports WHERE id = ?", (identifier,)).fetchone():
                raise StorageError("That original is required by a saved session. Close and delete the session first.")
            self.original(identifier)
            self._archive_path(identifier).unlink()
            _sync_directory(self.originals)

    def _verified_session(self, connection, session_id: str) -> tuple[Snapshot, bytes]:
        archived, data = self.original(session_id)
        inspection = vcf.inspect(data)
        indexed = self._index(archived.id, inspection)
        session = connection.execute(
            "SELECT filename, imported_at, digest FROM imports WHERE id = ?", (archived.id,)
        ).fetchone()
        rows = connection.execute(
            "SELECT id, start, end FROM records WHERE session_id = ? "
            "AND NOT (ordinal < 0 AND start = -1 AND end = -1) ORDER BY ordinal", (archived.id,)
        ).fetchall()
        if session != (archived.filename, archived.imported_at, archived.sha256) or rows != [
            (record.id, record.card.start, record.card.end) for record in indexed
        ]:
            raise StorageError("The working index does not match the verified original backup.")
        return Snapshot(
            archived.id, archived.filename, archived.imported_at, archived.sha256, indexed, inspection.issues
        ), data

    def inspect(self, session_id: str) -> Snapshot:
        from .working import read
        return read(self, session_id).snapshot

    def export(self, session_id: str, *, selected: tuple[str, ...] | None,
               acknowledge_warnings: bool = False, expected_epoch: int | None = None) -> Export:
        """Independently validate the exact working snapshot before any download."""
        with self.export_snapshot(session_id, selected=selected, expected_epoch=expected_epoch) as (state, data, records):
            return verified_working_vcf(state, data, records, all_contacts=selected is None,
                                        acknowledge_warnings=acknowledge_warnings)

    @contextmanager
    def export_snapshot(self, session_id: str, *, selected: tuple[str, ...] | None, expected_epoch: int | None = None):
        if selected is not None and not selected:
            raise StorageError("Select at least one contact for export.")
        from . import working

        with _database(self.catalog, self.key, "ro") as connection:
            connection.execute("BEGIN")
            original, data = self._verified_session(connection, session_id)
            state = working._state(connection, original)
            snapshot = state.snapshot
            if expected_epoch is not None and expected_epoch != state.epoch:
                raise StorageError("The session changed. Refresh the export selection.")
            if not snapshot.records or any(issue.blocking for issue in original.issues):
                raise StorageError("Unresolved VCF integrity issues block export. The original backup is available.")
            if selected is None:
                records = snapshot.records
            else:
                wanted = {_session_id(value) for value in selected}
                if len(wanted) != len(selected):
                    raise StorageError("Select each contact only once.")
                records = tuple(record for record in snapshot.records if record.id in wanted)
                if len(records) != len(wanted):
                    raise StorageError("The selection contains contacts outside this import or absent from the active working records.")
            yield state, data, records


def verified_working_vcf(state, data, records, *, all_contacts, acknowledge_warnings):
    """Publish only independently validated, selected bytes from a verified snapshot."""
    from . import modified_export

    original = state.original
    if state.modified:
        payload = modified_export.render(data, original.records, records)
        issues = vcf.inspect(payload).issues
        if any(issue.blocking or issue.code == "duplicate-provider-uid" for issue in issues):
            raise StorageError("Unresolved VCF integrity issues block modified export.")
        warnings = tuple(dict.fromkeys((*original.issues, *issues)))
        if warnings and not acknowledge_warnings:
            raise StorageError("Review the VCF compatibility warnings before exporting.")
        modified_export.verify(payload, data, original.records, records)
    else:
        warnings = original.issues
        if warnings and not acknowledge_warnings:
            raise StorageError("Review the VCF compatibility warnings before exporting.")
        pieces = (data,) if all_contacts else tuple(
            data[record.card.start:record.card.end] for record in records)
        payload = b"".join(pieces)
        vcf.verify_reimport(payload, pieces, tuple(record.card for record in records))
    return Export(payload, tuple(record.id for record in records), _digest(payload), warnings)
