"""Validated cleanup configuration in the encrypted vault catalog."""

import json
from dataclasses import dataclass, fields, replace
from functools import lru_cache

from phonenumbers import SUPPORTED_REGIONS

from . import address_rules, merge_planning, name_rules, phone_rules
from .cleanup import Engine, Mode
from .rule_set import rules
from .storage import StorageError, _database

_CATEGORIES = ((10, "Names"), (25, "Phones"), (41, "Email"), (59, "Organizations"),
               (83, "Addresses"), (105, "Duplicates"), (130, "Contact fields"), (155, "Data integrity"))
# Parser quarantine, identity and export checks are independently mandatory. Keep
# these implemented preservation findings visible even when optional rules are disabled.
_REQUIRED = frozenset({"R138", "R146", "R152", "R153", "R154"})
_DEFAULT_DISPLAY = {"theme": "system", "textSize": "standard", "contrast": "standard", "sidebar": "expanded",
                    "columns": ["email", "phone"], "sort": "name:asc", "dateFormat": "system"}
_CHOICES = {"theme": ("system", "light", "dark"), "textSize": ("standard", "large"),
            "contrast": ("standard", "high"), "sidebar": ("expanded", "compact"),
            "sort": ("name:asc", "name:desc", "organization:asc", "organization:desc", "email:asc", "email:desc"),
            "dateFormat": ("system", "ymd", "mdy", "dmy")}
_PROFILE_CHOICES = {"name_order": (None, *name_rules.NameOrder), "phone_format": tuple(phone_rules.Format),
                    "region_style": tuple(address_rules.Style), "street_style": tuple(address_rules.Style)}


@dataclass(frozen=True, slots=True)
class Profile:
    name_order: str | None = None
    phone_format: str = "international"
    phone_region: str | None = None
    alternate_regions: tuple[str, ...] = ()
    region_style: str = "abbreviated"
    street_style: str = "abbreviated"
    modes: tuple[tuple[str, Mode], ...] = ()

    def public(self):
        return {**{field.name: getattr(self, field.name) for field in fields(self)}, "modes": dict(self.modes),
                "alternate_regions": list(self.alternate_regions)}

    def pair_modes(self):
        return {key: mode for key, mode in self.modes if key in merge_planning.MATCH_MODES}

    def engine_options(self):
        return {"name_order": self.name_order, "phone_format": self.phone_format,
                "phone_region": self.phone_region, "alternate_regions": self.alternate_regions,
                "region_style": self.region_style, "street_style": self.street_style}


@lru_cache(maxsize=32)
def engine(profile: Profile = Profile()):
    modes = {key: mode for key, mode in profile.modes if key not in merge_planning.MATCH_MODES}
    return Engine(rules(**profile.engine_options()), modes)


def category(rule: str) -> str:
    return next(name for limit, name in _CATEGORIES if int(rule[1:]) <= limit)


@lru_cache(maxsize=1)
def rule_specs():
    defaults = {**{rule.id: rule.default for rule in rules()}, **merge_planning.MATCH_MODES}
    all_modes = tuple(Mode)
    return tuple({"id": key, "category": category(key), "default": default,
                  "allowed": tuple(mode for mode in all_modes[all_modes.index(default):]
                                   if mode != Mode.IGNORE or key not in _REQUIRED)}
                 for key, default in sorted(defaults.items()))


def _mode_map(value, *, inherited=False):
    allowed = {spec["id"]: spec["allowed"] for spec in rule_specs()}
    if not isinstance(value, dict) or any(key not in allowed or mode not in allowed[key]
                                         and not (inherited and mode is None) for key, mode in value.items()):
        raise StorageError("A cleanup rule mode is unavailable or would bypass its safety requirement.")
    return dict(sorted((key, Mode(mode) if mode is not None else None) for key, mode in value.items()))


def _profile_fields(value):
    if not isinstance(value, dict) or value.keys() - (set(_PROFILE_CHOICES) | {"phone_region", "alternate_regions", "modes"}):
        raise StorageError("Select supported Standard profile settings.")
    result = dict(value)
    for key, allowed in _PROFILE_CHOICES.items():
        if key in value and value[key] not in allowed:
            raise StorageError("Select a supported cleanup format.")
    region = value.get("phone_region")
    if region is not None and (not isinstance(region, str) or region not in SUPPORTED_REGIONS):
        raise StorageError("Choose a supported default phone region.")
    if "alternate_regions" in value:
        alternate = value["alternate_regions"]
        if (not isinstance(alternate, list) or len(alternate) > 8
                or any(not isinstance(code, str) or code not in SUPPORTED_REGIONS for code in alternate)
                or len(set(alternate)) != len(alternate)):
            raise StorageError("Choose up to eight distinct supported fallback regions.")
        result["alternate_regions"] = tuple(alternate)
    return result


def parse_profile(value):
    options = _profile_fields(value)
    options["modes"] = tuple(_mode_map(options.get("modes", {})).items())
    return Profile(**options)


def parse_overrides(value):
    result = _profile_fields(value)
    if "alternate_regions" in result:
        result["alternate_regions"] = list(result["alternate_regions"])
    if "modes" in result:
        result["modes"] = _mode_map(result["modes"], inherited=True)
    return result


def effective(standard: Profile, overrides: dict) -> Profile:
    options = {**standard.public(), **overrides}
    modes = {**dict(standard.modes), **overrides.get("modes", {})}
    return parse_profile({**options, "modes": {key: mode for key, mode in modes.items() if mode is not None}})


def validate_display(value):
    if not isinstance(value, dict) or value.keys() - _DEFAULT_DISPLAY.keys():
        raise StorageError("Select supported appearance and display preferences.")
    for key, allowed in _CHOICES.items():
        if key in value and value[key] not in allowed:
            raise StorageError("Select a supported display preference.")
    if "columns" in value:
        cols = value["columns"]
        if (not isinstance(cols, list) or any(item not in ("email", "phone", "organization") for item in cols)
                or len(set(cols)) != len(cols)):
            raise StorageError("Choose recognized contact table columns.")
    return {**_DEFAULT_DISPLAY, **value}


@dataclass(frozen=True, slots=True)
class Application:
    revision: int
    standard: Profile
    display: dict
    retention_days: int
    region_confirmed: bool

    def public(self):
        return {"revision": self.revision, "standard": self.standard.public(), "display": self.display,
                "retentionDays": self.retention_days, "regionConfirmed": self.region_confirmed}


@dataclass(frozen=True, slots=True)
class Session:
    standard: Profile = Profile()
    overrides: dict | None = None

    def effective(self):
        return effective(self.standard, self.overrides or {})

    def public(self):
        return {"standard": self.standard.public(), "overrides": self.overrides or {},
                "effective": self.effective().public()}


def installed(conn, name):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (name,)).fetchone() is not None


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _read_json(raw):
    try:
        return json.loads(raw)
    except (ValueError, RecursionError):
        raise StorageError("Saved preferences could not be read. Restore the encrypted catalog from a known good backup.") from None


def application(conn):
    row = conn.execute("SELECT revision, preferences FROM application_preferences WHERE id = 1").fetchone() if installed(
        conn, "application_preferences") else None
    base = Application(0, Profile(), validate_display({}), 0, False)
    return _updated(base, _read_json(row[1]), revision=row[0]) if row else base


def read(vault):
    with _database(vault.catalog, vault.key, "ro") as conn:
        return application(conn)


def _updated(current, changes, *, revision):
    if not isinstance(changes, dict) or changes.keys() - {"standard", "display", "retentionDays", "regionConfirmed"}:
        raise StorageError("Select supported application settings.")
    retention = changes.get("retentionDays", current.retention_days)
    confirmed = changes.get("regionConfirmed", current.region_confirmed)
    if type(retention) is not int or retention not in (0, 30, 90, 365) or type(confirmed) is not bool:
        raise StorageError("Select a supported retention period and region confirmation.")
    display = current.display
    if "display" in changes:
        if not isinstance(changes["display"], dict):
            raise StorageError("Select supported display preferences.")
        display = validate_display({**display, **changes["display"]})
    return Application(revision, parse_profile(changes["standard"]) if "standard" in changes else current.standard,
                       display, retention, confirmed)


def save_application(conn, expected, changes):
    current = application(conn)
    if type(expected) is not int or expected != current.revision:
        raise StorageError("Application preferences changed. Refresh settings and try again.")
    next_ = _updated(current, changes, revision=current.revision + 1)
    if next_ == replace(current, revision=next_.revision):
        return current
    conn.execute("""CREATE TABLE IF NOT EXISTS application_preferences (
        id INTEGER PRIMARY KEY CHECK(id = 1), revision INTEGER NOT NULL, preferences TEXT NOT NULL)""")
    conn.execute("""INSERT INTO application_preferences VALUES (1, ?, ?) ON CONFLICT(id) DO UPDATE SET
        revision=excluded.revision, preferences=excluded.preferences""",
        (next_.revision, _json({key: value for key, value in next_.public().items() if key != "revision"})))
    return next_


def session(conn, identifier):
    row = conn.execute("SELECT standard, overrides FROM session_preferences WHERE session_id = ?", (identifier,)).fetchone() if installed(
        conn, "session_preferences") else None
    return Session(parse_profile(_read_json(row[0])), parse_overrides(_read_json(row[1]))) if row else Session()


def save_session(conn, identifier, prefs):
    conn.execute("""CREATE TABLE IF NOT EXISTS session_preferences (
        session_id TEXT PRIMARY KEY REFERENCES imports(id), standard TEXT NOT NULL, overrides TEXT NOT NULL)""")
    conn.execute("""INSERT INTO session_preferences VALUES (?, ?, ?) ON CONFLICT(session_id) DO UPDATE SET
        standard=excluded.standard, overrides=excluded.overrides""",
        (identifier, _json(prefs.standard.public()), _json(prefs.overrides or {})))


def remember(conn, identifier):
    conn.execute("""CREATE TABLE IF NOT EXISTS recent_session (
        id INTEGER PRIMARY KEY CHECK(id = 1), session_id TEXT NOT NULL REFERENCES imports(id) ON DELETE CASCADE)""")
    conn.execute("""INSERT INTO recent_session VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET session_id=excluded.session_id""",
                 (identifier,))


def recent(vault):
    with _database(vault.catalog, vault.key, "ro") as conn:
        row = conn.execute("SELECT session_id FROM recent_session WHERE id = 1").fetchone() if installed(
            conn, "recent_session") else None
        return row[0] if row else None
