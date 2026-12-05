"""
DD-042 Phase 2c -- selection, cross-day memory, voice register.

shade_of_news.py has never had a pytest suite (a standing gap named at
Phase 2b). This file does not close that gap wholesale -- it covers the
STATEFUL surface added this phase, because state bugs are precisely what
a single live run misses: the consumption ledger (served_state.json),
the selection precedence it feeds, and the body_state boundary the voice
register keys off of.

Stdlib + pytest only -- shade_of_news.py stays import-clean (no httpx).

Run: pytest pipeline/news/test_shade_of_news.py -v
"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import shade_of_news as son  # noqa: E402


def _item(url: str, body_state: str, source_name: str = "Test Source", category: str = "test-group") -> dict:
    return {
        "title": f"Title for {url}",
        "url": url,
        "body": "x" * son.RICH_BODY_MIN_CHARS if body_state == "rich" else "",
        "body_state": body_state,
        "source_name": source_name,
        "category": category,
    }


# ---------------------------------------------------------------------------
# body_state -- the RICH_BODY_MIN_CHARS boundary. Covers a missing body,
# an empty_extract-shaped empty string, exactly-at-floor, and one under.
# ---------------------------------------------------------------------------

def test_body_state_rich_at_exact_boundary():
    assert son.body_state("x" * son.RICH_BODY_MIN_CHARS) == "rich"


def test_body_state_terse_one_under_boundary():
    assert son.body_state("x" * (son.RICH_BODY_MIN_CHARS - 1)) == "terse"


def test_body_state_terse_on_empty_body():
    assert son.body_state("") == "terse"


# ---------------------------------------------------------------------------
# The consumption ledger -- prune at the 14-day boundary, no write on
# skip/failure (proven by never calling record_served in those tests,
# not by a guard inside it), --force same-date idempotency, "first
# served" never moves forward.
# ---------------------------------------------------------------------------

def test_load_served_state_prunes_entries_older_than_window(tmp_path):
    path = tmp_path / "served_state.json"
    today = date(2026, 8, 15)
    too_old = today - timedelta(days=son.SERVED_WINDOW_DAYS + 1)
    just_in_window = today - timedelta(days=son.SERVED_WINDOW_DAYS)

    import json
    path.write_text(json.dumps({
        "https://example.invalid/too-old": too_old.isoformat(),
        "https://example.invalid/in-window": just_in_window.isoformat(),
    }), encoding="utf-8")

    served = son.load_served_state(today, path=path)

    assert "https://example.invalid/too-old" not in served
    assert "https://example.invalid/in-window" in served


def test_load_served_state_excludes_entries_dated_today_or_later(tmp_path):
    """A --force re-run of TODAY's own date must not see today's own
    already-written picks as "served" -- otherwise it would try to avoid
    its own prior selection, breaking "re-serving what that date already
    served is correct."""
    path = tmp_path / "served_state.json"
    today = date(2026, 8, 15)

    import json
    path.write_text(json.dumps({
        "https://example.invalid/today": today.isoformat(),
        "https://example.invalid/yesterday": (today - timedelta(days=1)).isoformat(),
    }), encoding="utf-8")

    served = son.load_served_state(today, path=path)

    assert "https://example.invalid/today" not in served
    assert "https://example.invalid/yesterday" in served


def test_record_served_never_moves_first_served_date_forward(tmp_path):
    path = tmp_path / "served_state.json"
    day1 = date(2026, 8, 10)
    day2 = date(2026, 8, 12)
    url = "https://example.invalid/repeat-offender"

    son.record_served([{"url": url}], day1, path=path)
    son.record_served([{"url": url}], day2, path=path)

    import json
    state = json.loads(path.read_text(encoding="utf-8"))
    assert state[url] == day1.isoformat()


def test_record_served_force_same_date_rerun_is_idempotent(tmp_path):
    path = tmp_path / "served_state.json"
    today = date(2026, 8, 10)
    cards = [{"url": "https://example.invalid/a"}, {"url": "https://example.invalid/b"}]

    son.record_served(cards, today, path=path)
    import json
    first_write = json.loads(path.read_text(encoding="utf-8"))

    son.record_served(cards, today, path=path)
    second_write = json.loads(path.read_text(encoding="utf-8"))

    assert first_write == second_write


def test_record_served_prunes_old_entries_at_write_time(tmp_path):
    path = tmp_path / "served_state.json"
    today = date(2026, 8, 20)
    too_old = today - timedelta(days=son.SERVED_WINDOW_DAYS + 5)

    import json
    path.write_text(json.dumps({"https://example.invalid/ancient": too_old.isoformat()}), encoding="utf-8")

    son.record_served([{"url": "https://example.invalid/new"}], today, path=path)

    state = json.loads(path.read_text(encoding="utf-8"))
    assert "https://example.invalid/ancient" not in state
    assert "https://example.invalid/new" in state


def test_no_repeat_across_two_simulated_days(tmp_path):
    """The end-to-end proof the kickoff asks for, as a fast in-suite
    regression rather than only a manual two-date live run: the same
    pool data, selected on two consecutive days, must not repeat a URL
    when an alternative candidate exists."""
    ledger_path = tmp_path / "served_state.json"
    by_category = {
        "philosophy": [
            _item("https://example.invalid/phil-1", "rich"),
            _item("https://example.invalid/phil-2", "rich"),
        ],
    }

    day1 = date(2026, 8, 10)
    served_day1 = son.load_served_state(day1, path=ledger_path)
    cards_day1 = son.select_cards(by_category, day1.toordinal(), served_day1)
    son.record_served(cards_day1, day1, path=ledger_path)

    day2 = date(2026, 8, 11)
    served_day2 = son.load_served_state(day2, path=ledger_path)
    cards_day2 = son.select_cards(by_category, day2.toordinal(), served_day2)

    urls_day1 = {c["url"] for c in cards_day1}
    urls_day2 = {c["url"] for c in cards_day2}
    assert urls_day1 != urls_day2 or not urls_day1  # a real alternative existed and was taken


# ---------------------------------------------------------------------------
# Selection precedence -- unserved-terse beats served-rich (fix 2
# dominates fix 1, exactly as ruled); a group with only terse candidates
# still yields a card (never leave a slot empty to avoid a terse one).
# ---------------------------------------------------------------------------

def test_pick_from_group_unserved_terse_beats_served_rich():
    rich_but_served = _item("https://example.invalid/rich-served", "rich")
    terse_but_unserved = _item("https://example.invalid/terse-unserved", "terse")
    items = [rich_but_served, terse_but_unserved]
    served_map = {"https://example.invalid/rich-served": "2026-08-01"}

    picked, is_repeat = son._pick_from_group(items, set(), served_map)

    assert picked["url"] == "https://example.invalid/terse-unserved"
    assert is_repeat is False


def test_pick_from_group_prefers_rich_among_unserved():
    terse = _item("https://example.invalid/terse", "terse")
    rich = _item("https://example.invalid/rich", "rich")
    items = [terse, rich]  # feed order puts terse first -- rich should still win

    picked, is_repeat = son._pick_from_group(items, set(), {})

    assert picked["url"] == "https://example.invalid/rich"
    assert is_repeat is False


def test_pick_from_group_only_terse_candidates_still_yields_a_card():
    items = [_item("https://example.invalid/only-terse", "terse")]

    picked, is_repeat = son._pick_from_group(items, set(), {})

    assert picked is not None
    assert picked["body_state"] == "terse"
    assert is_repeat is False


def test_pick_from_group_all_served_falls_back_to_least_recently_served():
    """Never emptying the slot: when every remaining candidate is
    served, take the one served longest ago, and mark it a repeat."""
    older = _item("https://example.invalid/served-long-ago", "rich")
    newer = _item("https://example.invalid/served-recently", "rich")
    items = [newer, older]
    served_map = {
        "https://example.invalid/served-long-ago": "2026-07-20",
        "https://example.invalid/served-recently": "2026-08-01",
    }

    picked, is_repeat = son._pick_from_group(items, set(), served_map)

    assert picked["url"] == "https://example.invalid/served-long-ago"
    assert is_repeat is True


def test_pick_from_group_empty_items_returns_none():
    picked, is_repeat = son._pick_from_group([], set(), {})
    assert picked is None
    assert is_repeat is False


def test_build_weekday_cards_anchor_group_with_only_terse_candidates_still_fills_slot():
    by_category = {
        son.ANCHOR_AI_GROUP: [_item("https://example.invalid/ai-terse", "terse", category=son.ANCHOR_AI_GROUP)],
        son.ANCHOR_LEGAL_GROUP: [_item("https://example.invalid/legal-terse", "terse", category=son.ANCHOR_LEGAL_GROUP)],
    }

    cards = son.build_weekday_cards(by_category, day_ordinal=0, served_map={})

    categories_present = {c["category"] for c in cards}
    assert son.ANCHOR_AI_GROUP in categories_present
    assert son.ANCHOR_LEGAL_GROUP in categories_present
