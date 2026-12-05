#!/usr/bin/env python3
"""
Shade of News -- DD-042 (C-Brief standing chain, mirrors DD-037 Phase 5 / SYNC SR).

ONE entry point. Both the on-demand trigger and the daily scheduled task
(see shade_of_news_task.md) run exactly:

    python pipeline/news/shade_of_news.py

No second code path, no flags that fork production behavior -- the extra
CLI flags below (--date, --force, --force-fallback) are verification aids
only; the scheduled task and on-demand trigger never pass them.

Steps (DD-024 Phase 2b rewiring): (a) read the DD-024 pool's own output
files off disk -- research/data/pool/<source_id>/<date>.json -- for every
source in the five registry groups this brief draws from (BRIEF_GROUPS);
this script NEVER imports pool_sources.py and NEVER makes a network call
itself, the same files-as-interface seam ALL_HEALTH uses; (b) assemble a
digest capped at ~12,000 tokens (chars/4 estimate, oldest-first trim);
(c) invoke headless `claude -p` on JR's Claude Code subscription for the
"why it matters" + "What to notice" lines only -- never a metered API
key; (d) write the brief to ../../Diary Reports/shade-of-news-YYYY-MM-DD.md;
(e) append one result line to shade_of_news.log. Idempotent per day: if
today's file already exists, log "skipped" and exit 0.

*** STDLIB-ONLY, NON-NEGOTIABLE. *** The scheduled task runs system Python,
which has no httpx (pool_sources.py's one third-party dependency). Reading
the pool's registry.toml is done here with tomllib (stdlib) directly --
never by importing pool_sources itself, which would reintroduce the exact
cross-repo/cross-environment dependency this rewiring exists to kill.

Phase 2c (selection, memory, voice): card selection now prefers items
that can actually carry prose (`body_state`, see RICH_BODY_MIN_CHARS)
and remembers what it served across days (`served_state.json`, see
SERVED_WINDOW_DAYS) before body-richness -- repetition is the worse sin
in a daily ritual. The synthesis prompt tells the model, per card by
index, which voice register to write in (rich vs. terse); more room to
write is never more license to invent.

NO GIT OPERATIONS, EVER. Same standing rule as sync_sr.py.

CLI:
  python pipeline/news/shade_of_news.py
  python pipeline/news/shade_of_news.py --force-fallback   (proves the fallback path)
  python pipeline/news/shade_of_news.py --date 2026-07-20 --force  (verification only)
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import tomllib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths -- machine-specific absolute paths hardcoded here follow the same
# precedent as sync_sr_task.md's python.exe path: verified-runnable beats
# PATH-resolvable for an unattended scheduled task.
# ---------------------------------------------------------------------------

CH_ROOT = Path(__file__).resolve().parents[2]          # Terminal/Central Hub
VAULT_ROOT = Path(__file__).resolve().parents[4]        # Chief of Staff Diary

POOL_REGISTRY_PATH = CH_ROOT / "pipeline" / "pool" / "registry.toml"
POOL_DATA_DIR = CH_ROOT / "research" / "data" / "pool"

DIARY_REPORTS_DIR = VAULT_ROOT / "Diary Reports"
DESIGNS_DIR = VAULT_ROOT / "References" / "Designs"
SHADING_DESIGNS_MD = VAULT_ROOT / "References" / "ShadingDesigns.md"
SYNC_SR_LOG = CH_ROOT / "pipeline" / "legal" / "sync_sr.log"

_LOG_PATH = Path(__file__).resolve().parent / "shade_of_news.log"
SERVED_STATE_PATH = Path(__file__).resolve().parent / "served_state.json"

# ---------------------------------------------------------------------------
# Tunables (JR-set caps per DD-042 acceptance; DIGEST_TOKEN_CAP and
# OUTPUT_TOKEN_CAP raised at Phase 2b per the DD card -- but see the
# Phase-2b kickoff's Finding A: the actual starvation point was the old
# body_excerpt[:1200] slice below the old line 330, not these caps, which
# had never bound even at their old 9K/2500 values. The lever was the
# slice; these are the headroom the card also asked for.)
# ---------------------------------------------------------------------------

DIGEST_TOKEN_CAP = 12_000
OUTPUT_TOKEN_CAP = 4_000
CHARS_PER_TOKEN = 4

MIN_CARDS = 3
MAX_CARDS = 5

# The five pool registry groups this brief draws from (DD-042 Phase 2b,
# item 1 on the card -- "direct sources into the search"). Config, not
# code: adding a sixth group here (or removing one) never touches the
# read/select/render logic below. Class C (lookup) sources are excluded
# by construction -- load_pool_sources() filters on class == "feed".
BRIEF_GROUPS = ("government", "legal", "tech-ai", "tech-general", "philosophy")

# A pool output file must be from THIS run cycle, not stale -- do not
# silently serve yesterday's news as today's. Same freshness discipline
# v1's own inbox-read guarded against a UTC/local date-boundary bug; the
# window is wider here (6h vs the old 15min) because the pool's own
# scheduled run cadence is daily, not tied to this script's own fetch.
POOL_FRESHNESS_S = 6 * 60 * 60

SYNTH_TIMEOUT_S = 300          # pre-decision 2's 5-minute ceiling

# ---------------------------------------------------------------------------
# Weekly cadence -- _morning-brief-format.md, "Cadence -- locked 2026-07-03".
# Mon-Fri: two anchor slots (AI, Legal) + one rotating slot, 3 headlines.
# Sat: OFF, no brief produced. Sun: 5-headline "meat" edition + Week
# compound. date.weekday(): Monday=0 ... Sunday=6.
#
# THE GAP, named rather than papered over: the format doc's rotating
# slot (Political/World Mon/Tue, federal-contracting-relevant Wed/Thu,
# Creative/LOFI Fri) and Sunday's own slots 3/4/5 name domains --
# political/world news, design/brand systems, indie music/lo-fi,
# federal-contracting/small-business-policy signal -- that have NO
# matching pool source today. The pool's five
# brief-eligible groups (BRIEF_GROUPS above) are government, legal,
# tech-ai, tech-general, philosophy; none of those is a political-news
# feed, a design feed, or a creative/lo-fi feed. Until sources for those
# domains are registered in the pool, the rotating slot draws from
# whichever NON-ANCHOR pool group actually has signal that day, labeled
# honestly by its real pool category -- never mislabeled as a domain the
# pool cannot actually supply. This is a missing-SOURCES gap, not a
# missing-CODE gap, and it is exactly the kind of absence this whole
# system is built to report rather than hide.
ANCHOR_AI_GROUP = "tech-ai"
ANCHOR_LEGAL_GROUP = "legal"
ROTATING_GROUPS = ("government", "tech-general", "philosophy")

# ---------------------------------------------------------------------------
# Phase 2c -- selection prefers real bodies, cross-day memory, voice
# register. RICH_BODY_MIN_CHARS and SERVED_WINDOW_DAYS are starting
# numbers, not doctrine (per the kickoff) -- if a live run says they're
# wrong, that's a finding to report with numbers, not a silent tweak.
# ---------------------------------------------------------------------------

RICH_BODY_MIN_CHARS = 400
SERVED_WINDOW_DAYS = 14

_HEADLINE_TITLE_RE = re.compile(r"^### (.+)$", re.MULTILINE)


# ---------------------------------------------------------------------------
# Pool registry read -- tomllib (stdlib) directly against registry.toml.
# NEVER `import pool_sources` here: that module imports httpx, and this
# script must keep running on the scheduled task's system Python, which
# has no httpx installed. Files are the interface; this is the one place
# that seam earns a D-NNN entry (see pipeline/DECISIONS.md).
# ---------------------------------------------------------------------------

def load_pool_sources() -> dict[str, dict]:
    """Maps source_id -> {"group": ..., "name": ...} for every Class A
    (class == "feed") source whose group is in BRIEF_GROUPS. Class C
    (lookup) sources are excluded by construction -- the brief draws from
    a scheduled digest, never an on-demand query."""
    with open(POOL_REGISTRY_PATH, "rb") as f:
        data = tomllib.load(f)
    return {
        s["id"]: {"group": s["group"], "name": s.get("name", s["id"])}
        for s in data.get("source", [])
        if s.get("class", "feed") == "feed" and s.get("group") in BRIEF_GROUPS
    }


def read_pool_items(today: date, data_dir: Path = POOL_DATA_DIR) -> dict[str, list[dict]]:
    """Reads the DD-024 pool's own output files off disk -- this script
    NEVER imports pool_sources.py and NEVER calls the network itself.
    Groups items by their source's registry `group`, so select_cards()'s
    existing round-robin keeps working unchanged (pool group becomes the
    brief's category).

    FRESHNESS: a source's file counts only if it exists AND its
    fetched_utc is within POOL_FRESHNESS_S of now -- otherwise that
    source is treated as absent for today's purposes, never silently
    served as yesterday's news."""
    sources = load_pool_sources()
    date_str = today.isoformat()
    now = datetime.now(timezone.utc)

    by_category: dict[str, list[dict]] = {}
    for source_id, meta in sources.items():
        path = data_dir / source_id / f"{date_str}.json"
        if not path.exists():
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue

        try:
            fetched_dt = datetime.strptime(payload.get("fetched_utc", ""), "%Y-%m-%dT%H:%M:%SZ")
            fetched_dt = fetched_dt.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            continue
        if (now - fetched_dt).total_seconds() > POOL_FRESHNESS_S:
            continue

        group_id = meta["group"]
        for item in payload.get("items", []):
            title = item.get("title")
            url = item.get("url")
            if not title or not url:
                continue
            body = item.get("body") or ""
            by_category.setdefault(group_id, []).append({
                "title": title,
                "url": url,
                "body": body,
                "body_state": body_state(body),
                "source_name": meta["name"],
                "category": group_id,
            })
    return by_category


def body_state(body: str) -> str:
    """"rich" if the body clears RICH_BODY_MIN_CHARS, "terse" otherwise --
    covers a missing body, an empty_extract, and a body merely under the
    floor with the SAME classification, on purpose (Phase 2c fix 1 is a
    general rule, not a per-reason special case)."""
    return "rich" if len(body) >= RICH_BODY_MIN_CHARS else "terse"


# ---------------------------------------------------------------------------
# The consumption ledger -- Phase 2c fix 2, cross-day memory. Mirrors
# pipeline/pool/pool_state.json's own shape/precedent (Phase 1) rather
# than inventing a second state convention.
#
# Format: { "<url>": "<YYYY-MM-DD first served>", ... }
#
# Failure mode this guards against, stated plainly because it is the one
# rule here worth getting right: RSS feeds hold their top item for days,
# so a quiet weekend source serves the SAME article Sat/Sun/Mon unless
# something remembers it was already shown.
# ---------------------------------------------------------------------------

def _safe_iso_date(text: str) -> date | None:
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def load_served_state(before_date: date, path: Path = SERVED_STATE_PATH) -> dict[str, str]:
    """Returns {url: first_served_date_str} for entries that are BOTH (a)
    within SERVED_WINDOW_DAYS of before_date and (b) served on a day
    STRICTLY EARLIER than before_date. (b) matters as much as (a): a
    --force re-run of TODAY's own date must not see today's own
    already-written picks as "served" and try to avoid them -- that
    would make "re-serving what that date already served is correct"
    (the kickoff's own rule) false. Entries outside either bound are
    silently absent, same fail-safe posture as the pool's own state
    reads -- the on-disk file is only pruned at write time, so a read
    can legitimately see a stale entry between writes."""
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    if not isinstance(raw, dict):
        return {}

    cutoff = before_date - timedelta(days=SERVED_WINDOW_DAYS)
    fresh: dict[str, str] = {}
    for url, served_date_str in raw.items():
        served_date = _safe_iso_date(served_date_str)
        if served_date is None:
            continue
        if cutoff <= served_date < before_date:
            fresh[url] = served_date_str
    return fresh


def record_served(cards: list[dict], today: date, path: Path = SERVED_STATE_PATH) -> None:
    """Call ONLY after a successful brief write -- never on an idempotent
    skip, never on Saturday-off, never if an exception fires before the
    write completes (natural consequence of this being the last
    statement in that path, not a special guard). "First served" never
    moves forward: a URL already in the ledger keeps its earlier date
    even if it's served again today (whether by genuine repetition or a
    --force re-run of the same date) -- idempotent either way. Prunes
    anything older than SERVED_WINDOW_DAYS on every write, so the file
    cannot grow without bound."""
    state: dict = {}
    if path.exists():
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            state = {}
    if not isinstance(state, dict):
        state = {}

    date_str = today.isoformat()
    for c in cards:
        url = c.get("url")
        if url and url not in state:
            state[url] = date_str

    cutoff = today - timedelta(days=SERVED_WINDOW_DAYS)
    pruned = {
        url: served_date_str
        for url, served_date_str in state.items()
        if (d := _safe_iso_date(served_date_str)) is not None and d >= cutoff
    }
    path.write_text(json.dumps(pruned, indent=2, sort_keys=True) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Card selection + digest budget
# ---------------------------------------------------------------------------

def _pick_from_group(items: list[dict], used_urls: set[str], served_map: dict[str, str]) -> tuple[dict | None, bool]:
    """Fix 1 + fix 2 ranking, in strict precedence order:
      (a) not previously served across days (served_map)  -- DOMINATES
      (b) body_state == "rich"
      (c) existing feed order (a stable sort preserves this for free)

    `used_urls` is THIS brief's own within-run dedup (a card already
    picked for one slot can't fill another); `served_map` is the
    cross-day ledger. Returns (item, is_repeat). NEVER returns None just
    because every remaining candidate is served -- a missing slot is a
    worse brief than a repeat (per the kickoff): if every candidate is
    already served, the LEAST-RECENTLY-SERVED one is returned instead,
    with is_repeat=True so the caller can count it for the log line."""
    candidates = [it for it in items if it["url"] not in used_urls]
    if not candidates:
        return None, False

    unserved = [it for it in candidates if it["url"] not in served_map]
    if unserved:
        ranked = sorted(unserved, key=lambda it: it.get("body_state") != "rich")
        picked = ranked[0]
        picked["is_repeat"] = False
        return picked, False

    least_recent = min(candidates, key=lambda it: served_map.get(it["url"], ""))
    least_recent["is_repeat"] = True
    return least_recent, True


def select_cards(by_category: dict[str, list[dict]], day_ordinal: int, served_map: dict[str, str] | None = None) -> list[dict]:
    """`is_repeat` is tagged directly on each returned card (not tracked
    as a separate counter) so a downstream trim_to_budget() drop still
    leaves an accurate repeat count derivable from whatever cards
    actually make the final brief -- see main()'s log-line composition."""
    served_map = served_map or {}
    categories = list(by_category.keys())
    if not categories:
        return []
    start = day_ordinal % len(categories)
    rotated = categories[start:] + categories[:start]

    selected: list[dict] = []
    used_urls: set[str] = set()

    for cat in rotated:
        if len(selected) >= MAX_CARDS:
            break
        item, _is_repeat = _pick_from_group(by_category.get(cat) or [], used_urls, served_map)
        if item:
            selected.append(item)
            used_urls.add(item["url"])

    # Tech-aggregator fallback rule (format note): sparse days top up from
    # the tech groups rather than ship under MIN_CARDS. Pool group names
    # replace the old feeds.toml category names ("tech"/"ai") at Phase 2b.
    if len(selected) < MIN_CARDS:
        for cat in ("tech-ai", "tech-general"):
            items = by_category.get(cat) or []
            while len(selected) < MIN_CARDS:
                item, _is_repeat = _pick_from_group(items, used_urls, served_map)
                if not item:
                    break
                selected.append(item)
                used_urls.add(item["url"])

    return selected[:MAX_CARDS]


def build_weekday_cards(by_category: dict[str, list[dict]], day_ordinal: int, served_map: dict[str, str] | None = None) -> list[dict]:
    """Mon-Fri cadence (_morning-brief-format.md): two anchor slots (AI,
    Legal -- the Legal slot was blocked at v1, unblocked by this same
    Phase 2b rewiring) plus one rotating slot. See the ROTATING_GROUPS
    module note for why the rotating slot draws from whatever non-anchor
    pool group has signal rather than JR's originally-named domains.
    `is_repeat` is tagged per-card (see select_cards's docstring)."""
    served_map = served_map or {}
    selected: list[dict] = []
    used_urls: set[str] = set()

    for group in (ANCHOR_AI_GROUP, ANCHOR_LEGAL_GROUP):
        item, _is_repeat = _pick_from_group(by_category.get(group) or [], used_urls, served_map)
        if item:
            selected.append(item)
            used_urls.add(item["url"])

    if ROTATING_GROUPS:
        start = day_ordinal % len(ROTATING_GROUPS)
        rotated = ROTATING_GROUPS[start:] + ROTATING_GROUPS[:start]
        for group in rotated:
            item, _is_repeat = _pick_from_group(by_category.get(group) or [], used_urls, served_map)
            if item:
                selected.append(item)
                used_urls.add(item["url"])
                break

    # Sparse-day fallback (format note's tech-aggregator rule): top up
    # from the tech groups rather than ship under MIN_CARDS.
    if len(selected) < MIN_CARDS:
        for group in (ANCHOR_AI_GROUP, "tech-general"):
            items = by_category.get(group) or []
            while len(selected) < MIN_CARDS:
                item, _is_repeat = _pick_from_group(items, used_urls, served_map)
                if not item:
                    break
                selected.append(item)
                used_urls.add(item["url"])

    return selected[:MIN_CARDS]


def week_headlines(before_date: date, days: int = 6, reports_dir: Path = DIARY_REPORTS_DIR) -> list[str]:
    """Collects headline titles (### lines) from the past `days` days'
    brief files, for Sunday's 'Week compound' synthesis -- a light,
    deterministic scan, not a second Inside read. A missing day (Saturday
    has no brief by design; any other day could be missing too) is
    skipped, never an error."""
    titles: list[str] = []
    for delta in range(1, days + 1):
        day = before_date - timedelta(days=delta)
        path = reports_dir / f"shade-of-news-{day.isoformat()}.md"
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        titles.extend(_HEADLINE_TITLE_RE.findall(text))
    return titles


def trim_to_budget(cards: list[dict]) -> list[dict]:
    budget_chars = DIGEST_TOKEN_CAP * CHARS_PER_TOKEN
    kept = list(cards)

    def total_chars(cs: list[dict]) -> int:
        return sum(len(c.get("title", "")) + len(c.get("body", "")) + len(c.get("source_name", "")) for c in cs)

    # "Oldest-first" trim: entries land in `selected` in round-robin pick
    # order, so the tail is the least-prioritized pick -- drop from there.
    while len(kept) > 1 and total_chars(kept) > budget_chars:
        kept.pop()
    return kept


# ---------------------------------------------------------------------------
# Inside section -- deterministic, no LLM.
# ---------------------------------------------------------------------------

def _read_frontmatter(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    block = text[3:end] if end != -1 else text[3:]
    fm: dict[str, str] = {}
    for line in block.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line or line.startswith("-"):
            continue
        key, _, val = line.partition(":")
        fm[key.strip()] = val.strip()
    return fm


def scan_dd_statuses() -> tuple[dict[str, int], list[str]]:
    """Live count of DD statuses from References/Designs/*.md frontmatter.

    DD-042 pre-decision 4 scopes Inside reads to ShadingDesigns.md
    frontmatter + the sync_sr.log tail only, but that frontmatter alone
    cannot populate the format note's required KPI fields (Internal
    in-flight / Decisions waiting -- those are dataviewjs-computed at
    render time, not stored statically). DD-014's own precedent explicitly
    allowed "a quick count of in-flight/accepted DDs from References/Designs/"
    for the same KPI fields. Extending that allowance here rather than
    shipping a permanently-broken KPI strip -- flagged in the DD-042 return
    for Fable/Mr.C to confirm or correct.
    """
    counts = {"in-flight": 0, "proposed": 0, "accepted": 0, "shipped": 0}
    in_flight_ids: list[str] = []
    for f in sorted(DESIGNS_DIR.glob("DD-*.md")):
        fm = _read_frontmatter(f)
        status = fm.get("status", "").strip().lower()
        if status in counts:
            counts[status] += 1
        if status == "in-flight":
            in_flight_ids.append(fm.get("id", f.stem))
    return counts, in_flight_ids


def read_sync_sr_status() -> str:
    if not SYNC_SR_LOG.exists():
        return "SR sync log not yet available."
    lines = [ln for ln in SYNC_SR_LOG.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if not lines:
        return "SR sync log not yet available."
    last = lines[-1]
    m = re.search(r"\[SYNC SR\]\s+(\S+)\s+OK.*changed=(\w+)", last)
    if m:
        return f"SR sync last ran {m.group(1)} (changed={m.group(2)})."
    if "FAILED" in last:
        return "SR sync's last run failed -- check sync_sr.log."
    return "SR sync log format unrecognized."


def compute_inside(cards_count: int) -> tuple[str, str, str]:
    shading_fm = _read_frontmatter(SHADING_DESIGNS_MD)
    cycle = shading_fm.get("cycle", "?")
    cycle_started_on = shading_fm.get("cycle_started_on", "?")

    counts, in_flight_ids = scan_dd_statuses()
    sync_line = read_sync_sr_status()

    sentences = [
        f"Cycle {cycle} opened {cycle_started_on}. "
        f"{counts['shipped']} directions shipped to date; {counts['accepted']} accepted and queued.",
        f"In-flight: {', '.join(in_flight_ids)}." if in_flight_ids else "Nothing in-flight today.",
    ]
    if counts["proposed"]:
        sentences.append(f"{counts['proposed']} in the inbox awaiting triage.")
    sentences.append(sync_line)
    inside_prose = " ".join(sentences)

    kpi_line = (
        f"> [!kpi]\n"
        f"> **External:** {cards_count} headlines · **Internal:** {counts['in-flight']} in-flight · "
        f"**Decisions:** {counts['proposed']} waiting · **Cycle:** {cycle}"
    )
    return kpi_line, inside_prose, str(cycle)


# ---------------------------------------------------------------------------
# Synthesis -- headless `claude -p` on subscription. Never a metered key.
# ---------------------------------------------------------------------------

_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "cards": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer"},
                    "why_it_matters": {"type": "string"},
                },
                "required": ["index", "why_it_matters"],
            },
        },
        "what_to_notice": {"type": "string"},
        # Sunday-only field (_morning-brief-format.md's "Week compound"
        # subsection). Present in the schema always, but only requested
        # (and only rendered) when build_prompt(sunday=True) -- optional
        # here so the weekday synthesis call never has to carry an unused
        # field through the schema.
        "week_compound": {"type": "string"},
    },
    "required": ["cards", "what_to_notice"],
}


def build_prompt(cards: list[dict], inside_prose: str, sunday: bool = False, week_titles: list[str] | None = None) -> str:
    """Phase 2c fix 3 -- the voice register. Each card is labeled with its
    body_state-derived register (RICH or TERSE), by index, in the
    headline listing below; the model is instructed to follow the
    register for that specific card and never blend them. This is safe
    ONLY because fix 1 (selection) already keeps the "rich" label
    honest -- a card is never marked RICH unless its body actually
    clears RICH_BODY_MIN_CHARS."""
    lines = [
        "You are Mr. C, ghost-writing two elements of today's Shade of News "
        "morning brief -- a daily briefing JR reads at breakfast pairing "
        "external news with internal portfolio status.",
        "",
        "Each headline below is labeled REGISTER=RICH or REGISTER=TERSE. "
        "Follow the register for THAT card exactly; do not blend them "
        "and do not upgrade a TERSE card because you wish it had more to "
        "say.",
        "",
        "REGISTER=RICH (2 to 4 sentences): open with what CONCRETELY "
        "happened, drawn from the card's own body text below -- not a "
        "restatement of the headline in other words. Then the turn: why "
        "it matters to JR's domains (AI/LLM industry, federal "
        "contracting / small-business policy, indie music/lo-fi scene, "
        "design/brand systems, legal-reasoning/LSAT-adjacent thinking), "
        "AS A CLAIM with a point of view -- say the actual thing and be "
        "willing to be wrong, not \"this is relevant to X.\" Where it "
        "genuinely earns one, name the pattern or reach for a structural "
        "analogy; where it does not, DO NOT MANUFACTURE ONE. Close on "
        "the hook: the specific thing the article holds that the card "
        "cannot -- the number, the ruling, the turn of events -- the "
        "thing that makes the link worth clicking.",
        "",
        "REGISTER=TERSE (exactly 1 sentence): strictly what the TITLE "
        "supports. No speculation, no inference, no \"this is the kind "
        "of thing that...\" construction. BANNED, by name: \"it's "
        "exactly the kind of X that Y\" and any other phrasing that "
        "gestures at significance without asserting a fact. If there is "
        "nothing to say, say the plain thing and stop.",
        "",
        "THE REAL-CONTENT BAR IS ABSOLUTE AT BOTH REGISTERS: you may not "
        "originate or alter a title, URL, source, or any fact not "
        "present in the text given below for that card. More words is "
        "NOT more license.",
        "",
    ]
    if sunday:
        lines.extend([
            "Today is the Sunday 'meat' edition -- write TWO TO THREE "
            "sentences for \"what_to_notice\" instead of one: first "
            "sentence is today's connecting read (same as a weekday); "
            "second sentence names what the week compounded into; a "
            "third sentence (optional) names the one signal to carry "
            "into next week. First person is not used -- write as Mr. C "
            "observing, not reporting.",
            "",
            "Also write a \"week_compound\" field: ONE PARAGRAPH naming "
            "the pattern that emerged across this week's headlines below "
            "-- what repeated, what connected, what's carrying into next "
            "week. If the week's headlines below are sparse or absent, "
            "say that plainly rather than inventing a pattern.",
            "",
        ])
        if week_titles:
            lines.append("This week's earlier headlines (pattern-spotting context only -- "
                          "do not re-summarize each one, these are not today's cards):")
            lines.extend(f"- {t}" for t in week_titles)
            lines.append("")
    else:
        lines.append(
            "Voice rule for \"what_to_notice\": first person is not used -- "
            "write as Mr. C observing, not reporting. One sentence connecting "
            "something in the headlines to the Inside status below. It should "
            "feel like the one thing worth carrying out of the morning ritual."
        )
        lines.append("")

    lines.append(
        "Headlines (use ONLY these -- do not invent, alter, or add "
        "headlines, titles, sources, or facts not present in the body "
        "text given for that card):"
    )
    lines.append("")
    for i, c in enumerate(cards):
        body_excerpt = c.get("body") or ""
        register = "RICH" if c.get("body_state") == "rich" else "TERSE"
        lines.append(f"[{i}] ({c.get('category')}) REGISTER={register} {c['title']} -- {c.get('source_name')}")
        lines.append(body_excerpt)
        lines.append("")

    lines.append("Inside (internal portfolio status today):")
    lines.append(inside_prose)
    lines.append("")
    lines.append(
        "Respond with structured JSON only. Include exactly one object in "
        "\"cards\" for each headline index above. Keep the entire response "
        f"under roughly {OUTPUT_TOKEN_CAP} tokens."
    )
    return "\n".join(lines)


def synthesize(prompt: str) -> tuple[dict | None, str | None]:
    """Returns (payload, fallback_reason) -- fallback_reason is None only
    when payload is not None. Distinguishing WHY synthesis failed (auth vs
    timeout vs parse) is what turns a streak of mode=fallback log lines
    into something diagnosable without a debugging session (DD-042 Phase
    2b item 4). "auth" only fires on positive evidence of an auth-shaped
    failure (the envelope's own is_error text naming oauth/token/401) --
    the real failure v1 hit ("401 OAuth access token has been revoked").
    A bare subprocess exception (CLI missing, launch failure) carries no
    such evidence, so it is classified "parse" rather than guessed at."""
    cmd = [
        "claude", "-p",
        "--output-format", "json",
        "--json-schema", json.dumps(_JSON_SCHEMA),
        "--tools", "",
    ]
    try:
        proc = subprocess.run(
            cmd, input=prompt, capture_output=True, text=True, timeout=SYNTH_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return None, "timeout"
    except Exception:  # noqa: BLE001 -- CLI absent/unreachable, no auth-shaped evidence
        return None, "parse"

    try:
        envelope = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None, "parse"

    if envelope.get("is_error"):
        error_text = f"{envelope.get('result', '')} {envelope.get('subtype', '')}".lower()
        if any(tok in error_text for tok in ("oauth", "401", "token", "auth")):
            return None, "auth"
        return None, "parse"

    result_text = envelope.get("result", "")
    result_text = re.sub(r"^```(json)?|```$", "", result_text.strip(), flags=re.MULTILINE).strip()

    try:
        payload = json.loads(result_text)
    except json.JSONDecodeError:
        return None, "parse"

    if not isinstance(payload, dict) or "cards" not in payload or "what_to_notice" not in payload:
        return None, "parse"

    return payload, None


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def render_cards_synth(cards: list[dict], payload: dict) -> str | None:
    by_index = {}
    for entry in payload.get("cards", []):
        idx = entry.get("index")
        if not isinstance(idx, int) or idx < 0 or idx >= len(cards):
            return None
        by_index[idx] = entry.get("why_it_matters", "").strip()

    if set(by_index.keys()) != set(range(len(cards))):
        return None

    blocks = []
    for i, c in enumerate(cards):
        blocks.append(
            f"### {c['title']}\n\n"
            f"**Why it matters:** {by_index[i]}\n"
            f"**Source:** [{c.get('source_name')}]({c['url']})"
        )
    return "\n\n---\n\n".join(blocks)


def render_cards_fallback(cards: list[dict]) -> str:
    blocks = []
    for c in cards:
        blocks.append(f"### {c['title']}\n\n**Source:** [{c.get('source_name')}]({c['url']})")
    return "\n\n---\n\n".join(blocks)


def assemble_brief(
    date_str: str,
    kpi_line: str,
    outside_md: str,
    inside_prose: str,
    notice_md: str,
    week_compound_md: str | None = None,
) -> str:
    """week_compound_md is Sunday-only (_morning-brief-format.md's "Week
    compound" subsection) -- None on every other day of the week, which
    omits the subsection entirely rather than rendering an empty one."""
    inside_block = inside_prose
    if week_compound_md is not None:
        inside_block += f"\n\n### Week compound\n\n{week_compound_md}"

    return (
        "---\n"
        "cssclasses: [sod-diary, sod-diary-briefing]\n"
        f"date: {date_str}\n"
        "type: morning-brief\n"
        "---\n"
        "\n"
        f"# Morning Brief · {date_str}\n"
        "\n"
        f"{kpi_line}\n"
        "\n"
        "## Outside\n"
        "\n"
        f"{outside_md}\n"
        "\n"
        "## Inside\n"
        "\n"
        f"{inside_block}\n"
        "\n"
        "## What to notice\n"
        "\n"
        f"{notice_md}\n"
        "\n"
        "![[_nav-footer]]\n"
    )


# ---------------------------------------------------------------------------
# Logging + main
# ---------------------------------------------------------------------------

def _append_log(line: str) -> None:
    with _LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Shade of News: daily brief automation")
    parser.add_argument("--date", type=str, default=None, help="Override date (YYYY-MM-DD) -- verification only")
    parser.add_argument("--force", action="store_true", help="Bypass idempotency check -- verification only")
    parser.add_argument("--force-fallback", action="store_true", help="Skip synthesis, prove the fallback path")
    args = parser.parse_args()

    today = date.fromisoformat(args.date) if args.date else date.today()
    date_str = today.isoformat()
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    weekday = today.weekday()  # Monday=0 ... Sunday=6

    # Saturday is OFF by design (_morning-brief-format.md's locked
    # cadence) -- no brief, nothing written, just a log line so the
    # absence is visible rather than silently missing.
    if weekday == 5:
        line = f"[SHADE OF NEWS] {ts} OK groups=- mode=- fallback_reason=- action=skipped-saturday date={date_str}"
        print(line)
        _append_log(line)
        return

    is_sunday = weekday == 6
    brief_path = DIARY_REPORTS_DIR / f"shade-of-news-{date_str}.md"

    if brief_path.exists() and not args.force:
        line = f"[SHADE OF NEWS] {ts} OK groups=- mode=- fallback_reason=- action=skipped path={brief_path}"
        print(line)
        _append_log(line)
        return

    by_category = read_pool_items(today)
    served_map = load_served_state(today)
    if is_sunday:
        cards = select_cards(by_category, today.toordinal(), served_map)
    else:
        cards = build_weekday_cards(by_category, today.toordinal(), served_map)
    cards = trim_to_budget(cards)

    # Every failure path is named, not returned indistinguishably as None
    # (DD-042 Phase 2b item 4). pool-stale and no-cards are the two
    # read/select-layer reasons; synthesize() supplies auth/timeout/parse
    # if a synthesis attempt is made and fails.
    if not by_category:
        fallback_reason: str | None = "pool-stale"
    elif not cards:
        fallback_reason = "no-cards"
    else:
        fallback_reason = None

    kpi_line, inside_prose, _cycle = compute_inside(len(cards))

    week_titles = week_headlines(today) if is_sunday else None

    mode = "fallback"
    outside_md = render_cards_fallback(cards)
    notice_md = "*(quiet synthesis today - headlines only)*"
    week_compound_md = "*(quiet synthesis today - no week compound available)*" if is_sunday else None

    if cards and not args.force_fallback:
        prompt = build_prompt(cards, inside_prose, sunday=is_sunday, week_titles=week_titles)
        payload, synth_reason = synthesize(prompt)
        if payload:
            rendered = render_cards_synth(cards, payload)
            if rendered:
                outside_md = rendered
                notice_md = payload.get("what_to_notice", "").strip() or notice_md
                if is_sunday:
                    week_compound_md = payload.get("week_compound", "").strip() or week_compound_md
                mode = "synthesis"
                fallback_reason = None
            else:
                fallback_reason = "parse"
        else:
            fallback_reason = synth_reason

    brief_text = assemble_brief(date_str, kpi_line, outside_md, inside_prose, notice_md, week_compound_md)
    DIARY_REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    brief_path.write_text(brief_text, encoding="utf-8")

    # Ledger write happens ONLY here, after a real write -- an idempotent
    # skip or an exception anywhere above never reaches this line, which
    # is what "write only on a successful brief write" means in practice
    # (no separate guard needed; it falls out of normal control flow).
    record_served(cards, today)

    rich_count = sum(1 for c in cards if c.get("body_state") == "rich")
    terse_count = sum(1 for c in cards if c.get("body_state") != "rich")
    repeat_count = sum(1 for c in cards if c.get("is_repeat"))

    groups_with_data = len(by_category)
    line = (
        f"[SHADE OF NEWS] {ts} OK groups={groups_with_data}/{len(BRIEF_GROUPS)} "
        f"mode={mode} fallback_reason={fallback_reason or '-'} "
        f"cards={len(cards)} rich={rich_count} terse={terse_count} repeats={repeat_count} "
        f"action=wrote path={brief_path}"
    )
    print(line)
    _append_log(line)


if __name__ == "__main__":
    main()
