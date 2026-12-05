#!/usr/bin/env python3
"""
DD-024 -- the external content source pool.

Class A (FEED) only: "what is new since I last asked" -- named, direct,
expected sources, never a category round-robin. The registry
(registry.toml) is the ONLY place a source is named; this module holds
exactly two fetch code paths (one RSS reader, one API caller), never one
module per outlet -- Phase 2 took the roster from 5 sources to ~40 as a
config edit against that same shape.

THE PREDICTABILITY TEST is the acceptance criterion: a registered source
that returns nothing -- disabled, timed out, empty, unparseable, rate-
limited -- is a REPORTED ABSENCE by name, with a machine-readable
reason, never a silent empty success. The run itself never fails
because one source is down; the other registered sources still
deliver. See test_pool_sources.py.

Output contract: files, not just return values --
    research/data/pool/<source_id>/<YYYY-MM-DD>.json
so a consumer (e.g. ALL_HEALTH, docked and unable to make outbound
calls) can read a result without calling anything.

Cadence + rotation (Phase 2): a group carries a `cadence` of "daily" or
"weekly". A default run (no --group/--source/--all) fetches every daily
group plus exactly one weekly group, chosen by ISO-week rotation --
Reddit is pulse, not headlines, and 28 subreddits in a daily brief is
noise wearing news clothes. `--group`, `--source`, and `--all` all
bypass the rotation gate; they are verification aids, never used by a
scheduled task.

CLI:
  python pipeline/pool/pool_sources.py                 (daily groups + this week's due weekly group)
  python pipeline/pool/pool_sources.py --all            (every group, bypassing cadence -- verification only)
  python pipeline/pool/pool_sources.py --group legal
  python pipeline/pool/pool_sources.py --source techcrunch   (verification aid)
  python pipeline/pool/pool_sources.py --status
  python pipeline/pool/pool_sources.py --status --no-probe   (cached state only, no live network)
  python pipeline/pool/pool_sources.py --resolve https://example.com
  python pipeline/pool/pool_sources.py --verify https://example.com/feed.xml
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import time
import tomllib
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urljoin
from xml.etree import ElementTree as ET

import httpx

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

_THIS_DIR = Path(__file__).resolve().parent
CH_ROOT = _THIS_DIR.parents[1]          # Terminal/Central Hub
VAULT_ROOT = _THIS_DIR.parents[3]       # Chief of Staff Diary

REGISTRY_PATH = _THIS_DIR / "registry.toml"
STATE_PATH = _THIS_DIR / "pool_state.json"
LOG_PATH = _THIS_DIR / "pool.log"
POOL_DATA_DIR = CH_ROOT / "research" / "data" / "pool"

# Reuse C-Legal's existing CourtListener token loader -- do NOT add a
# second secrets parser (DD-024 Phase 1 instruction; C-Legal doctrine).
sys.path.insert(0, str(CH_ROOT / "pipeline" / "legal"))
from legal_fetch import load_courtlistener_token  # noqa: E402
# Two-machine setup: secrets live in the COS Drive portal; resolved lazily so
# auth=none sources still run when Drive is offline.
from cos_portal import secrets_file  # noqa: E402

DEFAULT_USER_AGENT = "CentralHub-Pool/1.0 (educational; the.riveraj@gmail.com)"
DEFAULT_MAX_ITEMS = 5
DEFAULT_MAX_BODY_CHARS = 3_000
FETCH_TIMEOUT_S = 30
STATUS_TIMEOUT_S = 10

# A full anonymous cooldown (observed live against Reddit) can run 60s+.
# This is a courtesy backoff on one retry, not a queue -- cap it so one
# throttled source cannot stall an entire run.
RATE_LIMIT_MAX_WAIT_S = 10.0


# ---------------------------------------------------------------------------
# Shared HTTP layer -- the one place either fetch code path talks HTTP.
# 429 handling lives here, generically, because rate-limiting is a general
# HTTP courtesy concern, not a Reddit-specific one; Reddit is simply the
# one source hitting it today (see the Phase-2 Ack).
# ---------------------------------------------------------------------------

def _retry_after_seconds(resp: httpx.Response, default: float = 5.0) -> float:
    for header in ("Retry-After", "x-ratelimit-reset"):
        val = resp.headers.get(header)
        if val:
            try:
                return float(val)
            except ValueError:
                continue
    return default


def _http_get(url: str, headers: dict | None = None, params: dict | None = None, timeout: float = FETCH_TIMEOUT_S) -> httpx.Response:
    """GET with ONE retry on 429, honoring Retry-After / x-ratelimit-reset
    (capped). A second 429 is raised for the caller to report, not retried
    again -- retrying forever would turn one throttled source into a hung
    run, which is its own kind of unpredictability."""
    resp = httpx.get(url, headers=headers or {}, params=params, timeout=timeout, follow_redirects=True)
    if resp.status_code == 429:
        time.sleep(min(_retry_after_seconds(resp), RATE_LIMIT_MAX_WAIT_S))
        resp = httpx.get(url, headers=headers or {}, params=params, timeout=timeout, follow_redirects=True)
    resp.raise_for_status()
    return resp


def _classify_error(exc: Exception) -> str:
    """Machine-readable failure reason for the per-run report."""
    if isinstance(exc, httpx.HTTPStatusError):
        return f"http_error:{exc.response.status_code}"
    if isinstance(exc, httpx.TimeoutException):
        return "timeout"
    if isinstance(exc, httpx.ConnectError):
        return "connect_error"
    return f"error:{exc.__class__.__name__}"


# ---------------------------------------------------------------------------
# Registry + state
# ---------------------------------------------------------------------------

def load_registry(path: Path = REGISTRY_PATH) -> tuple[dict[str, dict], dict[str, dict]]:
    """Returns (groups_by_id, sources_by_id). The registry file is the only
    place a source is declared -- nothing here discovers sources at runtime."""
    with open(path, "rb") as f:
        data = tomllib.load(f)
    groups = {g["id"]: g for g in data.get("group", [])}
    sources = {s["id"]: s for s in data.get("source", [])}
    return groups, sources


def load_state(path: Path = STATE_PATH) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def save_state(state: dict, path: Path = STATE_PATH) -> None:
    path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Auth postures -- named in the registry, resolved here. Adding a new auth
# posture is a one-line addition to this dict, never a second loader.
# ---------------------------------------------------------------------------

def _auth_none() -> dict:
    return {}


def _auth_courtlistener_token() -> dict:
    token = load_courtlistener_token(secrets_file("keys.txt"))
    return {"Authorization": f"Token {token}"}


AUTH_LOADERS = {
    "none": _auth_none,
    "courtlistener-token": _auth_courtlistener_token,
}


def resolve_auth(auth_posture: str) -> dict:
    loader = AUTH_LOADERS.get(auth_posture)
    if loader is None:
        raise RuntimeError(f"Unknown auth posture: {auth_posture}")
    return loader()


# ---------------------------------------------------------------------------
# RSS/Atom reader -- ONE code path for every "kind = rss" source, regardless
# of dialect. Namespaces are stripped so RSS 2.0 <item> and Atom <entry>
# (e.g. The Verge) are handled by the same walk.
# ---------------------------------------------------------------------------

def _local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _entry_link(entry: ET.Element) -> str:
    # RSS: <link>text</link>. Atom: one or more <link href="..." rel="...">;
    # prefer rel="alternate" (or unmarked), which is the human-readable page.
    fallback = ""
    for child in entry:
        if _local_tag(child.tag) != "link":
            continue
        href = child.get("href")
        if href:
            if child.get("rel") in (None, "alternate") and not fallback:
                fallback = href
            continue
        if child.text and child.text.strip() and not fallback:
            fallback = child.text.strip()
    return fallback


def fetch_rss(url: str, user_agent: str, limit: int) -> list[dict]:
    resp = _http_get(url, headers={"User-Agent": user_agent}, timeout=FETCH_TIMEOUT_S)
    root = ET.fromstring(resp.content)

    entries = [el for el in root.iter() if _local_tag(el.tag) in ("item", "entry")]

    items: list[dict] = []
    for entry in entries[:limit]:
        fields = {_local_tag(child.tag): child for child in entry}

        title = (fields["title"].text or "").strip() if "title" in fields else ""
        url_out = _entry_link(entry)

        published = ""
        for key in ("pubDate", "published", "updated"):
            if key in fields and fields[key].text:
                published = fields[key].text.strip()
                break

        summary = ""
        for key in ("description", "summary", "content"):
            if key in fields and fields[key].text:
                summary = re.sub(r"<[^>]+>", " ", fields[key].text)
                summary = re.sub(r"\s+", " ", summary).strip()
                break

        if not title or not url_out:
            continue
        items.append({"title": title, "url": url_out, "published": published, "summary": summary[:500]})

    return items


# ---------------------------------------------------------------------------
# API caller -- ONE code path (HTTP GET + auth headers + JSON decode) for
# every "kind = api" source. Response shapes genuinely differ between
# providers, so each source names a small params-builder + parser pair;
# neither talks HTTP directly -- fetch_api does that once.
# ---------------------------------------------------------------------------

def _courtlistener_params(limit: int) -> dict:
    return {
        "type": "o",
        "order_by": "dateFiled desc",
        "stat_Published": "on",
        "format": "json",
    }


def _courtlistener_parse(data: dict, limit: int) -> list[dict]:
    items = []
    for res in data.get("results", [])[:limit]:
        title = (res.get("caseName") or "").strip()
        abs_url = (res.get("absolute_url") or "").strip()
        url = f"https://www.courtlistener.com{abs_url}" if abs_url.startswith("/") else abs_url
        published = (res.get("dateFiled") or "").strip()
        opinions = res.get("opinions") or []
        summary = (opinions[0].get("snippet") or "") if opinions else ""
        summary = re.sub(r"\s+", " ", summary).strip()
        if not title or not url:
            continue
        items.append({"title": title, "url": url, "published": published, "summary": summary[:500]})
    return items


def _federal_register_params(limit: int) -> dict:
    return {"per_page": limit, "order": "newest"}


def _federal_register_parse(data: dict, limit: int) -> list[dict]:
    items = []
    for res in data.get("results", [])[:limit]:
        title = (res.get("title") or "").strip()
        url = (res.get("html_url") or "").strip()
        published = (res.get("publication_date") or "").strip()
        summary = (res.get("abstract") or "") or ""
        if not title or not url:
            continue
        items.append({"title": title, "url": url, "published": published, "summary": summary.strip()[:500]})
    return items


API_PARAMS = {
    "courtlistener": _courtlistener_params,
    "federal-register": _federal_register_params,
}
API_PARSERS = {
    "courtlistener": _courtlistener_parse,
    "federal-register": _federal_register_parse,
}


def fetch_api(source: dict, limit: int, user_agent: str) -> list[dict]:
    sid = source["id"]
    if sid not in API_PARAMS or sid not in API_PARSERS:
        raise RuntimeError(f"No API params/parser registered for source: {sid}")

    headers = {"User-Agent": user_agent}
    headers.update(resolve_auth(source["auth"]))
    params = API_PARAMS[sid](limit)

    resp = _http_get(source["endpoint"], headers=headers, params=params, timeout=FETCH_TIMEOUT_S)
    data = resp.json()
    return API_PARSERS[sid](data, limit)


# ---------------------------------------------------------------------------
# Body capture -- DD-042 Phase 2b, opt-in per group (registry `fetch_body`).
# Reuses _http_get, the same 429 backoff and status-specific reasons as
# every other call in this module -- a second fetcher would be the
# third one written for this codebase, and the first two are a
# cautionary tale (see the Phase-2 Ack).
# ---------------------------------------------------------------------------

_SCRIPT_STYLE_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL)
_BODY_TAG_RE = re.compile(r"<[^>]+>")


def _extract_body_text(html_text: str, max_chars: int) -> str:
    text = _SCRIPT_STYLE_RE.sub(" ", html_text)
    text = _BODY_TAG_RE.sub(" ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_chars]


def fetch_body_text(url: str, user_agent: str, max_chars: int) -> tuple[str, str | None]:
    """Fetches an item's own article page and returns (body, failure_reason).
    failure_reason is None only when body is non-empty -- a 2xx response
    that strips down to zero extractable text (observed live: CourtListener
    opinion pages return HTTP 202 with an empty body, no exception at all)
    is just as much a "no meat" outcome as a network failure, and is named
    the same way (`empty_extract`) rather than left as a silent, signal-free
    empty string. A failure here must NEVER raise -- the caller keeps the
    item with an empty body and names the reason in the log line, same
    predictability doctrine as a dead feed."""
    try:
        resp = _http_get(url, headers={"User-Agent": user_agent}, timeout=FETCH_TIMEOUT_S)
    except Exception as exc:
        return "", _classify_error(exc)
    text = _extract_body_text(resp.text, max_chars)
    if not text:
        return "", "empty_extract"
    return text, None


def fetch_source(source: dict, group: dict, limit: int, log_path: Path = LOG_PATH) -> list[dict]:
    """The dispatcher: exactly one branch per fetch kind, never per outlet.

    DD-042 Phase 2b: if the group opts in (`fetch_body = true`), each
    returned item's own URL is additionally fetched and stored as `body`
    -- see fetch_body_text() below. Default OFF; a body-fetch failure
    never fails the item (same doctrine as a dead feed -- the trace is
    the product working)."""
    user_agent = group.get("user_agent", DEFAULT_USER_AGENT)
    kind = source["kind"]
    if kind == "rss":
        items = fetch_rss(source["endpoint"], user_agent, limit)
    elif kind == "api":
        items = fetch_api(source, limit, user_agent)
    else:
        raise RuntimeError(f"Unknown fetch kind: {kind}")

    if group.get("fetch_body"):
        max_body_chars = group.get("max_body_chars", DEFAULT_MAX_BODY_CHARS)
        for item in items:
            body, reason = fetch_body_text(item["url"], user_agent, max_body_chars)
            item["body"] = body
            if reason:
                ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                _append_log(
                    f"[POOL] {ts} BODY_FETCH_FAILED source={source['id']} url={item['url']} reason={reason}",
                    log_path,
                )

    return items


# ---------------------------------------------------------------------------
# Resolution + verification -- 1b. Resolution is a convenience for a bare
# site URL with no known feed (Class B's podcast host URLs will need this;
# built small, not gold-plated). Verification is mandatory before a source
# is trusted: a URL must return parseable XML with dated items.
# ---------------------------------------------------------------------------

_FEED_LINK_RE = re.compile(
    r'<link\b[^>]*?rel=["\']alternate["\'][^>]*?type=["\']application/(?:rss|atom)\+xml["\'][^>]*?href=["\']([^"\']+)["\']',
    re.IGNORECASE,
)
_FEED_LINK_RE_HREF_FIRST = re.compile(
    r'<link\b[^>]*?type=["\']application/(?:rss|atom)\+xml["\'][^>]*?href=["\']([^"\']+)["\'][^>]*?rel=["\']alternate["\']',
    re.IGNORECASE,
)


def resolve_feed(site_url: str, user_agent: str = DEFAULT_USER_AGENT) -> str | None:
    """Given a bare site URL, find its feed via <link rel="alternate"
    type="application/rss+xml"> in the HTML head. Attribute order varies
    (rel-before-href or href-before-rel) so both are tried. Returns None,
    never a guess, if no such link tag is found."""
    try:
        resp = _http_get(site_url, headers={"User-Agent": user_agent}, timeout=FETCH_TIMEOUT_S)
    except Exception:
        return None
    match = _FEED_LINK_RE.search(resp.text) or _FEED_LINK_RE_HREF_FIRST.search(resp.text)
    if not match:
        return None
    return urljoin(str(resp.url), match.group(1))


def verify_feed(url: str, user_agent: str = DEFAULT_USER_AGENT) -> tuple[bool, str]:
    """A registered feed URL must return parseable XML with DATED items
    before it is trusted. Never register a URL that has not been fetched."""
    try:
        items = fetch_rss(url, user_agent, limit=5)
    except Exception as exc:
        return False, f"fetch_error:{exc.__class__.__name__}"
    if not items:
        return False, "no_items"
    if not any(it["published"] for it in items):
        return False, "no_dates"
    return True, "ok"


# ---------------------------------------------------------------------------
# Output -- files, not just return values.
# ---------------------------------------------------------------------------

def write_output(source_id: str, items: list[dict], run_date: str, fetched_utc: str, data_dir: Path = POOL_DATA_DIR) -> Path:
    out_dir = data_dir / source_id
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{run_date}.json"
    payload = {
        "source_id": source_id,
        "fetched_utc": fetched_utc,
        "item_count": len(items),
        "items": items,
    }
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return out_path


def _append_log(line: str, log_path: Path = LOG_PATH) -> None:
    with log_path.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


# ---------------------------------------------------------------------------
# Cadence + rotation -- a group not filed explicitly (--group/--source/
# --all) is only fetched if it is "due" this run: every daily group, plus
# exactly one weekly group chosen by ISO-week rotation. Deterministic and
# stateless -- the same mechanism shade_of_news.py already uses for its
# category round-robin (day-ordinal modulo), applied to groups instead of
# categories and to weeks instead of days.
# ---------------------------------------------------------------------------

def _due_group_ids(groups: dict[str, dict], run_date_obj: date) -> set[str]:
    daily_ids = {gid for gid, g in groups.items() if g.get("cadence", "daily") != "weekly"}
    weekly_ids = sorted(gid for gid, g in groups.items() if g.get("cadence") == "weekly")

    due = set(daily_ids)
    if weekly_ids:
        idx = run_date_obj.isocalendar()[1] % len(weekly_ids)
        due.add(weekly_ids[idx])
    return due


# ---------------------------------------------------------------------------
# The run -- THE PREDICTABILITY TEST lives here. Every in-scope registered
# source is accounted for: either it delivers and a file is written, or it
# is named in `missing` with a machine-readable reason. A disabled source
# is never silently dropped from the loop -- it is reported "disabled" by
# name, same as a live failure. A group that is simply not due this run
# (weekly rotation) is a scoping decision, not an absence, and is neither
# fetched nor reported missing -- same semantics as an explicit --group
# filter excluding it.
# ---------------------------------------------------------------------------

def run_pool(
    group_filter: str | None = None,
    source_filter: str | None = None,
    run_date: str | None = None,
    include_all: bool = False,
    registry_path: Path = REGISTRY_PATH,
    state_path: Path = STATE_PATH,
    log_path: Path = LOG_PATH,
    data_dir: Path = POOL_DATA_DIR,
) -> dict:
    run_date = run_date or date.today().isoformat()
    run_date_obj = date.fromisoformat(run_date)
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    groups, sources = load_registry(registry_path)
    state = load_state(state_path)

    explicit_filter = group_filter is not None or source_filter is not None
    in_scope_groups = set(groups.keys()) if (include_all or explicit_filter) else _due_group_ids(groups, run_date_obj)

    ordered = [
        s for s in sources.values()
        if (source_filter is None or s["id"] == source_filter)
        and (group_filter is None or s["group"] == group_filter)
        and s["group"] in in_scope_groups
    ]

    ok: list[str] = []
    missing: list[tuple[str, str]] = []
    item_counts: dict[str, int] = {}

    for source in ordered:
        sid = source["id"]
        group = groups.get(source["group"], {})
        max_items = source.get("max_items", group.get("max_items", DEFAULT_MAX_ITEMS))
        entry = state.setdefault(sid, {})

        if not source.get("enabled", True):
            missing.append((sid, "disabled"))
            entry["last_reason"] = "disabled"
            continue

        try:
            items = fetch_source(source, group, max_items, log_path)
        except Exception as exc:
            reason = _classify_error(exc)
            missing.append((sid, reason))
            entry["last_reason"] = reason
            continue

        if not items:
            missing.append((sid, "no_items"))
            entry["last_reason"] = "no_items"
            continue

        write_output(sid, items, run_date, ts, data_dir)
        ok.append(sid)
        item_counts[sid] = len(items)
        entry["last_success_utc"] = ts
        entry["last_reason"] = None

    save_state(state, state_path)

    groups_str = ",".join(sorted({s["group"] for s in ordered})) or "-"
    missing_str = ",".join(f"{name}:{reason}" for name, reason in missing) if missing else "-"
    log_line = (
        f"[POOL] {ts} OK sources={len(ok)}/{len(ordered)} "
        f"missing={missing_str} groups={groups_str}"
    )
    print(log_line)
    _append_log(log_line, log_path)

    return {
        "ok": ok,
        "missing": missing,
        "item_counts": item_counts,
        "log_line": log_line,
        "run_date": run_date,
    }


# ---------------------------------------------------------------------------
# Status -- /pool/sources, as a CLI. Live reachability probe (short
# timeout, single attempt -- no 429 backoff here, a status call for ~40
# sources should stay fast) plus the persisted last-success timestamp.
# `--no-probe` skips the network entirely and reports cached state only.
# ---------------------------------------------------------------------------

def _probe_reachability(source: dict, user_agent: str) -> str:
    try:
        if source["kind"] == "rss":
            resp = httpx.get(source["endpoint"], headers={"User-Agent": user_agent}, timeout=STATUS_TIMEOUT_S, follow_redirects=True)
        else:
            headers = {"User-Agent": user_agent}
            headers.update(resolve_auth(source["auth"]))
            params = API_PARAMS.get(source["id"], lambda n: {})(1)
            resp = httpx.get(source["endpoint"], headers=headers, params=params, timeout=STATUS_TIMEOUT_S)
        return "reachable" if resp.status_code < 400 else f"unreachable:{resp.status_code}"
    except Exception as exc:
        return f"unreachable:{exc.__class__.__name__}"


def _cached_reachability(sid: str, state: dict) -> str:
    entry = state.get(sid, {})
    if entry.get("last_reason"):
        return f"cached:{entry['last_reason']}"
    if entry.get("last_success_utc"):
        return "cached:ok"
    return "cached:unknown"


def print_status(
    group_filter: str | None = None,
    no_probe: bool = False,
    registry_path: Path = REGISTRY_PATH,
    state_path: Path = STATE_PATH,
) -> None:
    groups, sources = load_registry(registry_path)
    state = load_state(state_path)
    due_ids = _due_group_ids(groups, date.today())

    ordered = [s for s in sources.values() if group_filter is None or s["group"] == group_filter]

    header = f"{'source_id':<26}{'class':<8}{'auth':<22}{'cadence':<16}{'last_success':<24}{'reachable'}"
    print(header)
    print("-" * len(header))

    for source in ordered:
        sid = source["id"]
        group = groups.get(source["group"], {})
        user_agent = group.get("user_agent", DEFAULT_USER_AGENT)
        last_success = state.get(sid, {}).get("last_success_utc") or "never"

        cadence = group.get("cadence", "daily")
        cadence_label = f"{cadence}(due)" if cadence == "weekly" and source["group"] in due_ids else cadence

        if not source.get("enabled", True):
            reachable = "disabled"
        elif no_probe:
            reachable = _cached_reachability(sid, state)
        else:
            reachable = _probe_reachability(source, user_agent)

        print(f"{sid:<26}{source.get('class', 'feed'):<8}{source.get('auth', 'none'):<22}{cadence_label:<16}{last_success:<24}{reachable}")


# ---------------------------------------------------------------------------
# Per-group item-count summary -- printed after a normal run so the caps
# (and the rotation gate) are visible, not just asserted.
# ---------------------------------------------------------------------------

def _print_group_summary(sources: dict[str, dict], result: dict) -> None:
    by_group: dict[str, list[tuple[str, int]]] = {}
    for sid, count in result["item_counts"].items():
        gid = sources[sid]["group"]
        by_group.setdefault(gid, []).append((sid, count))

    for gid in sorted(by_group):
        entries = sorted(by_group[gid])
        total = sum(c for _, c in entries)
        detail = ", ".join(f"{sid}={c}" for sid, c in entries)
        print(f"  group={gid:<18} total_items={total:<4} {detail}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="DD-024: Class A (FEED) source pool.")
    parser.add_argument("--status", action="store_true", help="Print the registry with reachability; do not fetch or write.")
    parser.add_argument("--no-probe", action="store_true", help="With --status: skip live reachability probes, report cached state only.")
    parser.add_argument("--group", type=str, default=None, help="Restrict to one group (the fetch unit). Bypasses weekly-cadence gating.")
    parser.add_argument("--source", type=str, default=None, help="Restrict to one source id -- verification aid only. Bypasses weekly-cadence gating.")
    parser.add_argument("--all", action="store_true", help="Fetch every registered group, bypassing weekly-cadence rotation. Verification only -- the scheduled task never passes this.")
    parser.add_argument("--date", type=str, default=None, help="Override run date (YYYY-MM-DD) -- verification only; also shifts which weekly group is due.")
    parser.add_argument("--resolve", type=str, default=None, metavar="URL", help="Resolve a bare site URL to its feed URL and exit.")
    parser.add_argument("--verify", type=str, default=None, metavar="URL", help="Verify a feed URL returns parseable, dated items and exit.")
    args = parser.parse_args()

    if args.resolve:
        feed_url = resolve_feed(args.resolve)
        print(feed_url or "NOT FOUND")
        return

    if args.verify:
        ok, reason = verify_feed(args.verify)
        print(f"{'VERIFIED' if ok else 'FAILED'} reason={reason}")
        return

    if args.status:
        print_status(args.group, no_probe=args.no_probe)
        return

    result = run_pool(group_filter=args.group, source_filter=args.source, run_date=args.date, include_all=args.all)
    if result["item_counts"]:
        _, sources = load_registry()
        _print_group_summary(sources, result)


if __name__ == "__main__":
    main()
