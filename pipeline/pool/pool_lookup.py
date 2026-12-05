#!/usr/bin/env python3
"""
DD-024 -- Class C (LOOKUP): "answer this specific question."

Class A (pool_sources.py) answers "what is new since I last asked" on a
schedule, against named registered feeds. Class C answers a single query
on demand -- no cadence, no group rotation, no max_items, no daily-dated
file. It shares the registry (registry.toml, class = "lookup") and the
files-as-interface law, and nothing else of Class A's run flow. Lookup
sources carry group = "lookup", a placeholder that names no real
[[group]] block, so pool_sources.py's group-scoping never picks them up
and this module never touches pool_sources.py's run path.

Two providers:
  - archive-org    Wayback Availability API (does a permanent snapshot
                    exist for a URL?) + full-text search, both no-auth.
                    The Availability call is the flagship: a Wayback
                    snapshot is a citation that CANNOT ROT -- it is what
                    could make DD-041's provenance contract durable
                    rather than merely current.
  - medlineplus     NIH health-topic reference (the ruled Counsel/WebMD
                    replacement -- MedlinePlus, not WebMD, per JR's
                    2026-07-26 ruling). Free, no auth, documented.

THE PRIVACY GUARD (Phase 3's acceptance criterion): JR ruled 2026-07-26
that privacy applies to the QUERY, not just the answer -- "elevated
resting heart rate causes" is already a disclosure of health context
even though no row of data leaves the machine. A rejection is not an
error -- it is a structured refusal naming the offending token (plus a
"hint" nudging the caller toward a rephrase, Phase 3b), logged, with
the caller left to decide what to do with it. See test_pool_lookup.py
for the mutation-test proof (each guard disabled in turn, the suite
failing, then reverted).

TWO GUARDS, ONE PER INPUT SHAPE (Phase 3b -- split after Phase 3
over-rejected real URLs; see the guard section below for the full
reasoning):
  - guard_query()       --query only. Natural-language scan for a
                         first-person pronoun/possessive anywhere in
                         the text (I, me, my, mine, we, our).
  - guard_archive_url() --archive only. Accepts the host and path
                         unconditionally (publisher-authored, discloses
                         nothing about the caller); rejects a non-
                         http(s) scheme, embedded userinfo, or a
                         first-person token in the URL-decoded query
                         string/fragment (caller-supplied data).

Output contract, same law as Class A, different shape (no daily file --
a lookup has no cadence):
    research/data/pool/lookup/<provider>/<query-slug>.json
carrying provider, query, purpose, found, answer, citation (url + title),
archived_url (best-effort, via the Availability API, when archive.org
can supply one for the citation's own URL), fetched_utc. This is the
whole reason ALL_HEALTH (docked, no outbound HTTP) can read a lookup
result without ever issuing one.

CLI:
  python pipeline/pool/pool_lookup.py --provider medlineplus --query "..." --purpose "..."
  python pipeline/pool/pool_lookup.py --provider archive-org --query "..." --purpose "..."
  python pipeline/pool/pool_lookup.py --provider archive-org --archive <url> --purpose "..."
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit, urlunsplit
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pool_sources as ps  # noqa: E402

# ---------------------------------------------------------------------------
# Paths -- reuse pool_sources's, never a second convention.
# ---------------------------------------------------------------------------

REGISTRY_PATH = ps.REGISTRY_PATH
LOG_PATH = ps.LOG_PATH
LOOKUP_DATA_DIR = ps.POOL_DATA_DIR / "lookup"

ARCHIVE_ORG_SEARCH_ENDPOINT = "https://archive.org/advancedsearch.php"
ARCHIVE_ORG_AVAILABILITY_ENDPOINT = "https://archive.org/wayback/available"
MEDLINEPLUS_ENDPOINT = "https://wsearch.nlm.nih.gov/ws/query"


# ---------------------------------------------------------------------------
# The privacy guard -- crisp and testable on purpose (JR, 2026-07-26). A
# generic reference question never needs first person; this is that rule
# made executable, not a semantic-intent classifier.
#
# NOTE: "us" is deliberately NOT in this token list. JR considered and
# ruled against it 2026-08-01: "US" is the United States and appears in
# nearly every legal query this pool will ever run ("what is the US
# Supreme Court standard for..."). The false-positive cost of adding it
# dwarfs the rare, barely-grammatical false negative it would close
# ("what should us patients do"). Set-completion is not a reason to add
# a token -- do not re-add "us" without a new ruling.
# ---------------------------------------------------------------------------

_PERSONAL_PRONOUN_RE = re.compile(r"\b(i|me|my|mine|we|our)\b", re.IGNORECASE)

# Bare "I" immediately preceded by one of these (case-insensitive) is an
# enumerator/label -- a Roman numeral, not the pronoun ("Title I of the
# ADA", "Phase I trial"). Only "i" gets this exemption: every other
# pronoun/possessive in the list still rejects regardless of what
# precedes it -- there is no legitimate enumerator reading of "my" or
# "our".
_ENUMERATOR_NOUNS = {
    "title", "section", "part", "chapter", "article", "phase", "type",
    "class", "war", "volume", "book", "appendix", "schedule", "exhibit",
}
_PRECEDING_WORD_RE = re.compile(r"([A-Za-z]+)\s*$")


def _is_enumerator_i(text: str, match: re.Match) -> bool:
    if match.group(0).lower() != "i":
        return False
    preceding = _PRECEDING_WORD_RE.search(text[: match.start()])
    return bool(preceding) and preceding.group(1).lower() in _ENUMERATOR_NOUNS


def _scan_personal_pronoun(text: str) -> str | None:
    """Returns the first first-person pronoun/possessive token that
    survives the enumerator-noun exemption, or None. Shared scan logic
    for both guards below -- the pattern and the exemption rule stay
    one place; only the slice of text each guard hands it differs."""
    for match in _PERSONAL_PRONOUN_RE.finditer(text):
        if _is_enumerator_i(text, match):
            continue
        return match.group(0)
    return None


def guard_query(text: str) -> tuple[bool, str | None]:
    """--query ONLY. Natural-language scan across the whole string.
    Returns (accepted, offending_token). Must run before any network
    call -- see run_lookup, which checks this first."""
    token = _scan_personal_pronoun(text)
    if token:
        return False, token
    return True, None


def guard_archive_url(url: str) -> tuple[bool, str | None, str | None]:
    """--archive ONLY (Phase 3b). A path segment is PUBLISHER-authored
    ("/about-nih/who-we-are") and discloses nothing about the caller; a
    query string or fragment is where CALLER-supplied data lands
    ("?q=why+is+my+resting+heart+rate+58"). The doctrine guards what the
    machine discloses BY ASKING, so this guard accepts the host and
    path unconditionally and only scans the query string + fragment
    (URL-decoded first, so "+"/percent-encoding can't hide a token).

    Two structural URL-shaped risks get checked first, ahead of the
    text scan, because neither is a language question:
      - a non-http(s) scheme (file://, data:, ftp -- not a document
        this pool has any business resolving)
      - embedded userinfo ("user:pass@host") -- an actual credential
        disclosure, the one genuinely URL-shaped privacy risk.

    Returns (accepted, reason, offending_token). `offending_token` for
    a credential rejection is a fixed redaction marker, never the real
    userinfo -- logging the credential the guard exists to stop would
    defeat the point."""
    parts = urlsplit(url)

    if parts.scheme not in ("http", "https"):
        return False, "invalid_scheme", (parts.scheme or "(none)")

    if "@" in parts.netloc:
        return False, "credential_in_url", "(userinfo redacted)"

    decoded = f"{unquote(parts.query)} {unquote(parts.fragment)}"
    token = _scan_personal_pronoun(decoded)
    if token:
        return False, "personalised_query", token

    return True, None, None


def _redact_url_credentials(url: str) -> str:
    """Strips userinfo from a URL before it is echoed anywhere in a
    returned payload or logged -- the `query` field of a
    credential_in_url rejection must not carry the credential right
    back out, which would make the guard leak the very thing it exists
    to stop (see the offending_token redaction in guard_archive_url)."""
    parts = urlsplit(url)
    netloc = parts.netloc.rsplit("@", 1)[-1] if "@" in parts.netloc else parts.netloc
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def _rejection_hint(reason: str, token: str | None) -> str:
    """A caller-actionable nudge alongside the refusal (Phase 3b). A
    proper-noun title containing a first-person word (e.g. "the Our
    Common Agenda UN report") still over-rejects, on purpose -- JR
    ruled against building a semantic proper-noun classifier for it,
    which the guard is deliberately not built to do. The accepted cost
    is an over-refusal the caller can route around; this hint is the
    routing-around mechanism."""
    if reason == "personalised_query":
        return f"Rephrase without the word '{token}' -- ask a generic reference question rather than a personal one."
    if reason == "invalid_scheme":
        return "Only http:// and https:// URLs can be archived."
    if reason == "credential_in_url":
        return "Remove the embedded username/password from the URL before archiving it."
    return "Rephrase the request and try again."


# ---------------------------------------------------------------------------
# Small text helpers -- MedlinePlus and archive.org both return HTML-ish
# text in their content fields.
# ---------------------------------------------------------------------------

_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(text: str) -> str:
    text = _TAG_RE.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip()


_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(text: str, max_len: int = 60) -> str:
    slug = _SLUG_RE.sub("-", text.strip().lower()).strip("-")
    return (slug or "query")[:max_len].strip("-") or "query"


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# archive.org -- two call modes.
# (a) SEARCH: full-text/metadata query -> an answer + a citation.
# (b) ARCHIVE-A-URL: the Availability API, the flagship. Given any URL,
#     return its permanent Wayback snapshot, or say plainly that none
#     exists -- never invent one, never return the live URL as if it
#     were archived.
# ---------------------------------------------------------------------------

def _lookup_archive_org(query: str) -> dict:
    resp = ps._http_get(
        ARCHIVE_ORG_SEARCH_ENDPOINT,
        headers={"User-Agent": ps.DEFAULT_USER_AGENT},
        params={
            "q": query,
            "fl[]": ["identifier", "title", "description"],
            "rows": 1,
            "page": 1,
            "output": "json",
        },
        timeout=ps.FETCH_TIMEOUT_S,
    )
    docs = resp.json().get("response", {}).get("docs", [])
    if not docs:
        return {"answer": None, "citation": None}

    top = docs[0]
    identifier = top.get("identifier")
    if not identifier:
        return {"answer": None, "citation": None}

    title = top.get("title")
    if isinstance(title, list):
        title = title[0] if title else identifier
    title = title or identifier

    description = top.get("description")
    if isinstance(description, list):
        description = description[0] if description else ""
    answer = _strip_html(description)[:1000] if description else title

    return {
        "answer": answer,
        "citation": {"url": f"https://archive.org/details/{identifier}", "title": title},
    }


def archive_org_availability(url: str) -> dict | None:
    """The Availability API call. Returns None -- an honest absence, not
    an error -- if no Wayback snapshot exists for this URL."""
    resp = ps._http_get(
        ARCHIVE_ORG_AVAILABILITY_ENDPOINT,
        headers={"User-Agent": ps.DEFAULT_USER_AGENT},
        params={"url": url},
        timeout=ps.FETCH_TIMEOUT_S,
    )
    closest = resp.json().get("archived_snapshots", {}).get("closest")
    if not closest or not closest.get("available"):
        return None
    return {"url": closest.get("url"), "timestamp": closest.get("timestamp")}


# ---------------------------------------------------------------------------
# MedlinePlus -- NIH health-topic lookup, free, no auth. The ruled
# Counsel/WebMD replacement (JR, 2026-07-26): a health suggestion citing
# NIH reads differently than one citing WebMD.
# ---------------------------------------------------------------------------

def _lookup_medlineplus(query: str) -> dict:
    resp = ps._http_get(
        MEDLINEPLUS_ENDPOINT,
        headers={"User-Agent": ps.DEFAULT_USER_AGENT},
        params={"db": "healthTopics", "term": query},
        timeout=ps.FETCH_TIMEOUT_S,
    )
    root = ET.fromstring(resp.content)
    doc = root.find(".//document")  # rank="0" sorts first in document order
    if doc is None:
        return {"answer": None, "citation": None}

    fields: dict[str, str] = {}
    for content in doc.findall("content"):
        name = content.get("name")
        if name and name not in fields:
            fields[name] = _strip_html("".join(content.itertext()))

    title = fields.get("title")
    canonical_url = doc.get("url")
    if not title or not canonical_url:
        return {"answer": None, "citation": None}

    summary = fields.get("FullSummary") or fields.get("snippet") or ""
    return {
        "answer": summary[:1000] if summary else title,
        "citation": {"url": canonical_url, "title": title},
    }


LOOKUP_PROVIDERS = {
    "archive-org": _lookup_archive_org,
    "medlineplus": _lookup_medlineplus,
}


# ---------------------------------------------------------------------------
# Output -- files, same law as Class A, no cadence in the path.
# ---------------------------------------------------------------------------

def write_lookup_output(provider_id: str, query: str, payload: dict, data_dir: Path = LOOKUP_DATA_DIR) -> Path:
    out_dir = data_dir / provider_id
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{_slugify(query)}.json"
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return out_path


def _append_log(line: str, log_path: Path = LOG_PATH) -> None:
    ps._append_log(line, log_path)


# ---------------------------------------------------------------------------
# The two entry points -- query mode (either provider) and archive-a-url
# mode (archive-org only). Both: guard first, network second, file third.
# ---------------------------------------------------------------------------

def run_lookup(
    provider_id: str,
    query: str,
    purpose: str,
    data_dir: Path = LOOKUP_DATA_DIR,
    log_path: Path = LOG_PATH,
) -> dict:
    ts = _now_iso()

    accepted, token = guard_query(query)
    if not accepted:
        _append_log(
            f"[LOOKUP] {ts} REJECTED provider={provider_id} token={token!r} purpose={purpose!r}",
            log_path,
        )
        return {
            "provider": provider_id,
            "query": query,
            "purpose": purpose,
            "rejected": True,
            "reason": "personalised_query",
            "offending_token": token,
            "hint": _rejection_hint("personalised_query", token),
            "fetched_utc": ts,
        }

    fn = LOOKUP_PROVIDERS.get(provider_id)
    if fn is None:
        raise RuntimeError(f"Unknown lookup provider: {provider_id}")

    try:
        result = fn(query)
    except Exception as exc:
        reason = ps._classify_error(exc)
        _append_log(
            f"[LOOKUP] {ts} ERROR provider={provider_id} reason={reason} purpose={purpose!r}",
            log_path,
        )
        return {
            "provider": provider_id,
            "query": query,
            "purpose": purpose,
            "rejected": False,
            "error": reason,
            "fetched_utc": ts,
        }

    citation = result.get("citation")
    archived_url = None
    # Best-effort provenance hardening: archive.org's own search hits are
    # already archive.org-native permanent identifiers, so only enrich a
    # citation that points somewhere else (e.g. MedlinePlus's own page).
    if citation and citation.get("url") and provider_id != "archive-org":
        try:
            snapshot = archive_org_availability(citation["url"])
            archived_url = snapshot["url"] if snapshot else None
        except Exception:
            archived_url = None

    payload = {
        "provider": provider_id,
        "query": query,
        "purpose": purpose,
        "found": citation is not None,
        "answer": result.get("answer"),
        "citation": citation,
        "archived_url": archived_url,
        "fetched_utc": ts,
    }
    out_path = write_lookup_output(provider_id, query, payload, data_dir)
    _append_log(
        f"[LOOKUP] {ts} OK provider={provider_id} found={payload['found']} query={query!r} purpose={purpose!r} file={out_path}",
        log_path,
    )
    return payload


def run_archive_mode(
    url: str,
    purpose: str,
    data_dir: Path = LOOKUP_DATA_DIR,
    log_path: Path = LOG_PATH,
) -> dict:
    """Mode (b), the provenance mode: given any URL, return its permanent
    Wayback snapshot, or say plainly that none exists."""
    ts = _now_iso()

    accepted, reason, token = guard_archive_url(url)
    if not accepted:
        _append_log(
            f"[LOOKUP] {ts} REJECTED provider=archive-org mode=archive-url reason={reason} token={token!r} purpose={purpose!r}",
            log_path,
        )
        # A credential_in_url rejection must not echo the credential back
        # out via the `query` field -- redact before it ever leaves guard_
        # archive_url's scope, same posture as offending_token above.
        echoed_url = _redact_url_credentials(url) if reason == "credential_in_url" else url
        return {
            "provider": "archive-org",
            "query": echoed_url,
            "purpose": purpose,
            "rejected": True,
            "reason": reason,
            "offending_token": token,
            "hint": _rejection_hint(reason, token),
            "fetched_utc": ts,
        }

    try:
        snapshot = archive_org_availability(url)
    except Exception as exc:
        reason = ps._classify_error(exc)
        _append_log(
            f"[LOOKUP] {ts} ERROR provider=archive-org mode=archive-url reason={reason} purpose={purpose!r}",
            log_path,
        )
        return {
            "provider": "archive-org",
            "query": url,
            "purpose": purpose,
            "rejected": False,
            "error": reason,
            "fetched_utc": ts,
        }

    found = snapshot is not None
    payload = {
        "provider": "archive-org",
        "query": url,
        "purpose": purpose,
        "found": found,
        "answer": "Archived snapshot found." if found else "No archived snapshot found for this URL.",
        "citation": {"url": url, "title": None},
        "archived_url": snapshot["url"] if found else None,
        "fetched_utc": ts,
    }
    out_path = write_lookup_output("archive-org", url, payload, data_dir)
    _append_log(
        f"[LOOKUP] {ts} OK provider=archive-org mode=archive-url found={found} query={url!r} purpose={purpose!r} file={out_path}",
        log_path,
    )
    return payload


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="DD-024 Phase 3: Class C (LOOKUP) -- on-demand query/answer with citation.")
    parser.add_argument("--provider", required=True, choices=sorted(LOOKUP_PROVIDERS.keys()), help="Lookup provider.")
    parser.add_argument("--query", default=None, help="Generic reference question. Rejected if it carries first-person language.")
    parser.add_argument("--archive", dest="archive_url", default=None, metavar="URL", help="Archive-a-URL mode (2b) -- archive-org only.")
    parser.add_argument("--purpose", required=True, help="Why this lookup is being made. Always logged.")
    args = parser.parse_args()

    if args.query and args.archive_url:
        parser.error("--query and --archive are mutually exclusive")
    if not args.query and not args.archive_url:
        parser.error("one of --query or --archive is required")
    if args.archive_url and args.provider != "archive-org":
        parser.error("--archive is only supported with --provider archive-org")

    if args.archive_url:
        result = run_archive_mode(args.archive_url, args.purpose)
    else:
        result = run_lookup(args.provider, args.query, args.purpose)

    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
