#!/usr/bin/env python3
"""
Shade of News -- DD-042 (C-Brief standing chain, mirrors DD-037 Phase 5 / SYNC SR).

ONE entry point. Both the on-demand trigger and the daily scheduled task
(see shade_of_news_task.md) run exactly:

    python pipeline/news/shade_of_news.py

No second code path, no flags that fork production behavior -- the extra
CLI flags below (--date, --force, --force-fallback) are verification aids
only; the scheduled task and on-demand trigger never pass them.

Steps: (a) reuse C-Transit's own CLI (scripts/transit_fetch_feeds.py) in
the HZ project to pull research/feeds.toml -- no second fetcher is written
here, this script only shells out to the real one and reads its inbox
output; (b) assemble a digest capped at ~9,000 tokens (chars/4 estimate,
oldest-first trim); (c) invoke headless `claude -p` on JR's Claude Code
subscription for the "why it matters" + "What to notice" lines only --
never a metered API key; (d) write the brief to
../../Diary Reports/shade-of-news-YYYY-MM-DD.md; (e) append one result
line to shade_of_news.log. Idempotent per day: if today's file already
exists, log "skipped" and exit 0.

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
import sys
import time
import tomllib
from datetime import date, datetime, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths -- machine-specific absolute paths hardcoded here follow the same
# precedent as sync_sr_task.md's python.exe path: verified-runnable beats
# PATH-resolvable for an unattended scheduled task.
# ---------------------------------------------------------------------------

CH_ROOT = Path(__file__).resolve().parents[2]          # Terminal/Central Hub
VAULT_ROOT = Path(__file__).resolve().parents[4]        # Chief of Staff Diary

HZ_ROOT = Path(r"C:\Users\theri\OneDrive\Terminal\MR_C\GIT PROJS\HZ")
HZ_VENV_PYTHON = HZ_ROOT / "backend" / ".venv" / "Scripts" / "python.exe"
HZ_TRANSIT_SCRIPT = HZ_ROOT / "scripts" / "transit_fetch_feeds.py"
HZ_FEEDS_TOML = HZ_ROOT / "research" / "feeds.toml"
HZ_INBOX_DIR = HZ_ROOT / "research" / "data" / "inbox"

DIARY_REPORTS_DIR = VAULT_ROOT / "Diary Reports"
DESIGNS_DIR = VAULT_ROOT / "References" / "Designs"
SHADING_DESIGNS_MD = VAULT_ROOT / "References" / "ShadingDesigns.md"
SYNC_SR_LOG = CH_ROOT / "pipeline" / "legal" / "sync_sr.log"

_LOG_PATH = Path(__file__).resolve().parent / "shade_of_news.log"

# ---------------------------------------------------------------------------
# Tunables (JR-set caps per DD-042 acceptance)
# ---------------------------------------------------------------------------

DIGEST_TOKEN_CAP = 9_000
OUTPUT_TOKEN_CAP = 2_500
CHARS_PER_TOKEN = 4

MIN_CARDS = 3
MAX_CARDS = 5

PER_FEED_LIMIT = 3
BODY_DELAY = 0.5
MAX_BODY_CHARS = 3_000

FETCH_TIMEOUT_S = 300
FETCH_FRESHNESS_S = 900       # inbox files older than this weren't from this run
SYNTH_TIMEOUT_S = 300          # pre-decision 2's 5-minute ceiling


# ---------------------------------------------------------------------------
# C-Transit reuse -- shells out to the real fetcher, then reads its output.
# Keeping shade_of_news.py stdlib-only (feedparser/httpx/bs4 live in HZ's
# own venv, not this machine's system Python that runs the scheduled task).
# ---------------------------------------------------------------------------

def _slugify(name: str) -> str:
    """Mirrors transit_fetch_feeds.py's own _feed_slug() -- needed only to
    name-match its output files, not to reimplement any fetch logic."""
    slug = name.lower()
    slug = re.sub(r"[^a-z0-9]+", "_", slug)
    return slug.strip("_")


def load_feed_registry() -> list[dict]:
    with open(HZ_FEEDS_TOML, "rb") as f:
        data = tomllib.load(f)
    feeds = [fd for fd in data.get("feeds", []) if fd.get("enabled", True)]
    for fd in feeds:
        fd["slug"] = _slugify(fd["name"])
    return feeds


def run_ctransit_fetch() -> tuple[bool, str]:
    cmd = [
        str(HZ_VENV_PYTHON), str(HZ_TRANSIT_SCRIPT),
        "--limit", str(PER_FEED_LIMIT),
        "--body-delay", str(BODY_DELAY),
        "--max-body-chars", str(MAX_BODY_CHARS),
    ]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=FETCH_TIMEOUT_S,
            cwd=str(HZ_ROOT),
        )
        return proc.returncode == 0, (proc.stdout + proc.stderr)
    except Exception as exc:  # noqa: BLE001 -- fetch outage, not a code bug
        return False, str(exc)


def read_fresh_inbox(feeds: list[dict]) -> dict[str, list[dict]]:
    """Reads each feed's newest inbox JSONL, but only if it was written in
    the last FETCH_FRESHNESS_S seconds (i.e. by the run above) -- avoids a
    UTC/local date-boundary mismatch with transit_fetch_feeds.py's own
    UTC-dated filenames."""
    now = time.time()
    by_category: dict[str, list[dict]] = {}
    for feed in feeds:
        candidates = sorted(
            HZ_INBOX_DIR.glob(f"{feed['slug']}_*.jsonl"),
            key=lambda p: p.stat().st_mtime, reverse=True,
        )
        if not candidates or (now - candidates[0].stat().st_mtime) > FETCH_FRESHNESS_S:
            continue
        for line in candidates[0].read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            by_category.setdefault(rec.get("category", feed["category"]), []).append(rec)
    return by_category


# ---------------------------------------------------------------------------
# Card selection + digest budget
# ---------------------------------------------------------------------------

def select_cards(by_category: dict[str, list[dict]], day_ordinal: int) -> list[dict]:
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
        items = by_category.get(cat) or []
        if items and items[0]["url"] not in used_urls:
            selected.append(items[0])
            used_urls.add(items[0]["url"])

    # Tech-aggregator fallback rule (format note): sparse days top up from
    # tech/ai rather than ship under MIN_CARDS.
    if len(selected) < MIN_CARDS:
        for cat in ("tech", "ai"):
            for item in by_category.get(cat, [])[1:]:
                if len(selected) >= MIN_CARDS:
                    break
                if item["url"] not in used_urls:
                    selected.append(item)
                    used_urls.add(item["url"])

    return selected[:MAX_CARDS]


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
    },
    "required": ["cards", "what_to_notice"],
}


def build_prompt(cards: list[dict], inside_prose: str) -> str:
    lines = [
        "You are Mr. C, ghost-writing two elements of today's Shade of News "
        "morning brief -- a daily briefing JR reads at breakfast pairing "
        "external news with internal portfolio status.",
        "",
        "For each headline below, write ONE sentence explaining why it "
        "matters to JR's domains: AI/LLM industry, federal contracting / "
        "small-business policy, indie music/lo-fi scene, design/brand "
        "systems, legal-reasoning/LSAT-adjacent thinking.",
        "",
        "Voice rule for \"what_to_notice\": first person is not used -- "
        "write as Mr. C observing, not reporting. One sentence connecting "
        "something in the headlines to the Inside status below. It should "
        "feel like the one thing worth carrying out of the morning ritual.",
        "",
        "Headlines (use ONLY these -- do not invent, alter, or add "
        "headlines, titles, sources, or facts not present in the excerpt):",
        "",
    ]
    for i, c in enumerate(cards):
        body_excerpt = (c.get("body") or "")[:1200]
        lines.append(f"[{i}] ({c.get('category')}) {c['title']} -- {c.get('source_name')}")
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


def synthesize(prompt: str) -> dict | None:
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
    except Exception:  # noqa: BLE001 -- absent CLI, timeout, anything -> fallback
        return None

    try:
        envelope = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None

    if envelope.get("is_error"):
        return None

    result_text = envelope.get("result", "")
    result_text = re.sub(r"^```(json)?|```$", "", result_text.strip(), flags=re.MULTILINE).strip()

    try:
        payload = json.loads(result_text)
    except json.JSONDecodeError:
        return None

    if not isinstance(payload, dict) or "cards" not in payload or "what_to_notice" not in payload:
        return None

    return payload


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


def assemble_brief(date_str: str, kpi_line: str, outside_md: str, inside_prose: str, notice_md: str) -> str:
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
        f"{inside_prose}\n"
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

    brief_path = DIARY_REPORTS_DIR / f"shade-of-news-{date_str}.md"

    if brief_path.exists() and not args.force:
        line = f"[SHADE OF NEWS] {ts} OK feeds=- mode=- action=skipped path={brief_path}"
        print(line)
        _append_log(line)
        return

    feeds = load_feed_registry()
    fetch_ok, fetch_log = run_ctransit_fetch()
    by_category = read_fresh_inbox(feeds)

    if not by_category:
        line = f"[SHADE OF NEWS] {ts} FAILED -- no fresh feed data (fetch_ok={fetch_ok})"
        print(line, file=sys.stderr)
        print(fetch_log, file=sys.stderr)
        _append_log(line)
        sys.exit(1)

    cards = select_cards(by_category, today.toordinal())
    cards = trim_to_budget(cards)

    kpi_line, inside_prose, _cycle = compute_inside(len(cards))

    mode = "fallback"
    outside_md = render_cards_fallback(cards)
    notice_md = "*(quiet synthesis today - headlines only)*"

    if not args.force_fallback:
        prompt = build_prompt(cards, inside_prose)
        payload = synthesize(prompt)
        if payload:
            rendered = render_cards_synth(cards, payload)
            if rendered:
                outside_md = rendered
                notice_md = payload.get("what_to_notice", "").strip() or notice_md
                mode = "synthesis"

    brief_text = assemble_brief(date_str, kpi_line, outside_md, inside_prose, notice_md)
    DIARY_REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    brief_path.write_text(brief_text, encoding="utf-8")

    feeds_with_data = len(set(k for k in by_category))
    line = (
        f"[SHADE OF NEWS] {ts} OK feeds={feeds_with_data}/{len(feeds)} "
        f"mode={mode} action=wrote path={brief_path}"
    )
    print(line)
    _append_log(line)


if __name__ == "__main__":
    main()
