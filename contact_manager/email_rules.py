"""Conservative, offline email findings. Validation covers syntax, not delivery."""

import re
from dataclasses import dataclass

from .cleanup import Confidence, Mode, Rule, SharedRule
from .contact_fields import Entry, duplicates, entries, finding, labeled_notes, labels, split_finding, unescape
from .vcf import Card

_ATOM = r"[A-Za-z0-9!#$%&'*+\-/=?^_`{|}~]+"
_LOCAL = re.compile(rf"{_ATOM}(?:\.{_ATOM})*")
_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")
_TLD = re.compile(r"(?:[A-Za-z]{2,63}|xn--[A-Za-z0-9-]{1,59})", re.I)
_CONSUMER = {"hotmail.com", "gmail.com", "outlook.com", "icloud.com"}
_CASE_INSENSITIVE = _CONSUMER | {"live.com", "msn.com", "googlemail.com", "me.com", "mac.com", "yahoo.com", "aol.com"}
_TYPO_SUFFIX = {"con", "cmo", "comm"}
_PROVIDER_TYPOS = {
    "gmial.com": "gmail.com", "hotmial.com": "hotmail.com",
    "outlok.com": "outlook.com", "iclodu.com": "icloud.com",
}
_ALTERNATE = _CASE_INSENSITIVE | {"hotmail.co.uk", "outlook.fr", "outlook.de", "yahoo.co.uk", "hotmail.fr"}


@dataclass(frozen=True, slots=True)
class Address:
    local: str
    domain: str

    @property
    def value(self) -> str:
        return f"{self.local}@{self.domain}"

    @property
    def key(self) -> str:
        domain = self.domain.lower()
        base, plus, alias = self.local.partition("+")
        if domain in _CASE_INSENSITIVE:
            base = base.lower()
        return f"{base}{plus}{alias}@{domain}"


@dataclass(frozen=True, slots=True)
class EmailEntry:
    entry: Entry
    address: Address | None
    parts: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Context:
    rows: tuple[EmailEntry, ...]
    domains: dict[str, set[str]]
    joined: dict[str, set[str]]
    stems: dict[tuple[str, str], set[str]]


def parse(value: str) -> Address | None:
    # Keep the unparsed input for manual review, including quoted local parts and EAI.
    if not value.isascii() or len(value) > 254 or value.count("@") != 1:
        return None
    local, domain = value.split("@")
    labels_ = domain.split(".")
    if (len(local) <= 64 and _LOCAL.fullmatch(local) and len(labels_) >= 2
            and _TLD.fullmatch(labels_[-1]) and all(_LABEL.fullmatch(label) for label in labels_)):
        return Address(local, domain)
    return None


def _multi(value: str) -> tuple[str, ...]:
    # Process clear lists only. Quoted local parts are deliberately outside this parser.
    if '"' in value:
        return ()
    parts = tuple(part.strip(" ") for part in re.split(r"[,;\n]", unescape(value)))
    return parts if 1 < len(parts) <= 20 and all(parse(part) for part in parts) else ()


def context(card: Card) -> Context:
    rows = tuple(EmailEntry(entry, parse(entry.text.strip(" ")), _multi(entry.text))
                 for entry in entries(card, "EMAIL") if entry.text.strip())
    domains, joined, stems = {}, {}, {}
    for row in rows:
        if address := row.address:
            domain = address.domain.lower()
            domains.setdefault(domain, set()).add(address.local)
            joined.setdefault(address.local + address.domain, set()).add(address.value)
            stems.setdefault((address.local, domain.rpartition(".")[0]), set()).add(domain)
    return Context(rows, domains, joined, stems)


def _trim(data):
    for row in data.rows:
        if row.address and row.address.value != row.entry.text:
            yield finding("Only ASCII spaces outside one valid address are removed.", row.entry.edit(row.address.value))


def _domain_case(data):
    for row in data.rows:
        address = row.address
        if address and address.domain != address.domain.lower():
            updated = row.entry.text.replace("@" + address.domain, "@" + address.domain.lower(), 1)
            yield finding("Domain names are case-insensitive. The local part and alias are preserved.",
                          row.entry.edit(updated))


def _local_case(data):
    for row in data.rows:
        address = row.address
        if not address:
            continue
        base, plus, alias = address.local.partition("+")
        if base == base.lower():
            continue
        candidate = row.entry.text.replace(address.local + "@", base.lower() + plus + alias + "@", 1)
        if address.domain.lower() in _CASE_INSENSITIVE:
            yield finding("This known consumer provider supports case-insensitive usernames. Any plus alias stays exact.",
                          row.entry.edit(candidate))
        else:
            yield finding("A custom-domain local part can be case-sensitive. Confirm any change with the owner.",
                          row.entry.edit(candidate), minimum=Mode.APPROVAL, confidence=Confidence.MEDIUM)


def _domain_typo(data):
    for row in data.rows:
        if not row.address:
            continue
        local, domain = row.address.local, row.address.domain.lower()
        if domain in _ALTERNATE or len(data.domains[domain]) > 1:
            continue
        name, _, suffix = domain.rpartition(".")
        target = name + ".com"
        minimum = Mode.AUTOMATIC
        if suffix not in _TYPO_SUFFIX or target not in _CONSUMER:
            target = _PROVIDER_TYPOS.get(domain)
            minimum = Mode.APPROVAL
            if not target:
                # Require both the same local part and repeated use of the candidate domain.
                alternatives = {
                    variant for variant in _transpositions(domain)
                    if variant not in _ALTERNATE and len(data.domains.get(variant, ())) > 1
                    and local in data.domains[variant]
                }
                if len(alternatives) != 1:
                    continue
                target = alternatives.pop()
        yield finding(
            "A recognized consumer provider has an invalid lookalike top-level suffix."
            if minimum == Mode.AUTOMATIC else "A possible domain spelling change needs approval. The existing domain may be valid.",
            row.entry.edit(row.entry.text.replace("@" + row.address.domain, "@" + target, 1)),
            minimum=minimum, confidence=Confidence.HIGH if minimum == Mode.AUTOMATIC else Confidence.MEDIUM,
        )


def _transpositions(domain: str):
    for index in range(domain.rfind(".") - 1):
        pair = domain[index:index + 2]
        if pair[0] != pair[1] and "." not in pair:
            yield domain[:index] + pair[::-1] + domain[index + 2:]


def _missing_at(data):
    for row in data.rows:
        value = row.entry.text.strip(" ")
        if "@" in value or row.parts:
            continue
        candidates = data.joined.get(value, ())
        if len(candidates) == 1:
            yield finding("Another field on the same contact corroborates the exact position of a missing @.",
                          row.entry.edit(next(iter(candidates))), confidence=Confidence.MEDIUM)


def _missing_extension(data):
    for row in data.rows:
        if row.address or row.parts:
            continue
        local, sep, stem = row.entry.text.strip(" ").partition("@")
        if not sep or not _LOCAL.fullmatch(local) or not _LABEL.fullmatch(stem):
            continue
        choices = set(data.stems.get((local, stem.lower()), ()))
        provider = stem.lower() + ".com"
        if provider in _CONSUMER:
            choices.add(provider)
        if len(choices) == 1:
            candidate = f"{local}@{choices.pop()}"
            if parse(candidate):
                yield finding("A known consumer domain or corroborating address supports a possible extension.",
                              row.entry.edit(candidate), confidence=Confidence.MEDIUM)


def _internal_spaces(data):
    for row in data.rows:
        if row.address or row.parts:
            continue
        text = row.entry.text
        local, sep, domain = text.strip(" ").partition("@")
        if not sep:
            continue
        # Whitespace next to delimiters can be stray. Spaces splitting a word
        # could change the mailbox or domain, so leave those for review.
        candidate = f"{local.rstrip(' ')}@{re.sub(r' *\. *', '.', domain.lstrip(' '))}"
        if parse(candidate):
            yield finding("Spaces adjacent to email delimiters can be removed to form a single valid address.",
                          row.entry.edit(candidate))


def _split(data):
    for row in data.rows:
        if row.parts:
            yield split_finding(row.entry, list(row.parts),
                                "Explicit delimiters separate several valid email addresses. Approve splitting the field.")


def _note_value(value: str) -> str | None:
    return value if parse(value) else None


def _invalid(data):
    for row in data.rows:
        if not row.address and not row.parts:
            yield finding("The field does not match the supported email syntax. Preserve it for review.",
                          fields=(row.entry.field,), confidence=Confidence.MEDIUM)


def build_rules() -> tuple[Rule | SharedRule, ...]:
    def rule(id, mode, evaluate):
        return Rule(id, mode, evaluate, prepare=context)

    def keyed(card):
        for row in context(card).rows:
            if row.address:
                yield row.address.key, row.entry.field

    def values(data):
        return ((row.entry, row.address.key if row.address else None) for row in data.rows)

    return (
        rule("R026", Mode.AUTOMATIC, _trim),
        rule("R027", Mode.AUTOMATIC, _domain_case),
        rule("R028", Mode.AUTOMATIC, _local_case),
        rule("R029", Mode.AUTOMATIC, _domain_typo),
        rule("R030", Mode.APPROVAL, _missing_at),
        rule("R031", Mode.APPROVAL, _missing_extension),
        rule("R032", Mode.AUTOMATIC, _internal_spaces),
        rule("R033", Mode.AUTOMATIC, lambda data: duplicates(values(data))),
        rule("R034", Mode.APPROVAL, lambda data: duplicates(values(data), labels_differ=True)),
        rule("R035", Mode.APPROVAL, _split),
        Rule("R036", Mode.APPROVAL, lambda card: labeled_notes(card, r"e-?mail(?: address)?", "EMAIL", _note_value)),
        Rule("R037", Mode.AUTOMATIC, lambda card: labels(entries(card, "EMAIL"))),
        rule("R038", Mode.MANUAL, _invalid),
        SharedRule("R039", Mode.MANUAL, keyed,
                   "An equivalent email address occurs on another contact. Keep the records independent."),
    )
