"""
DD-024 -- the predictability test, plus Phase 2's cadence/rotation gate.

JR's "more direct and expected" reframed as one assertion (see the DD-024
card): disable a registered source and the next run must report it
missing, by name, rather than silently returning less -- and the run
itself must not fail; the other registered sources still deliver.

This suite exercises run_pool()'s accounting directly (registry parsing,
missing/ok bookkeeping, file writes) with fetch_source() monkeypatched so
no network call is required to prove the reporting contract. Real live
fetches against the full registered roster are a separate, manual
verification step (see the DD-024 Phase 1 and Phase 2 Acks) -- this file
is the regression guard, not the live-fetch proof.

Run: pytest pipeline/pool/test_pool_sources.py -v
"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pool_sources as ps  # noqa: E402


_REGISTRY_TEMPLATE = """
[[group]]
id = "test-group"
max_items = 3
user_agent = "CentralHub-Pool-Test/1.0"

[[source]]
id = "reliable-one"
class = "feed"
group = "test-group"
name = "Reliable One"
kind = "rss"
endpoint = "https://example.invalid/reliable-one.xml"
auth = "none"
enabled = true

[[source]]
id = "reliable-two"
class = "feed"
group = "test-group"
name = "Reliable Two"
kind = "rss"
endpoint = "https://example.invalid/reliable-two.xml"
auth = "none"
enabled = true

[[source]]
id = "toggled"
class = "feed"
group = "test-group"
name = "Toggled Source"
kind = "rss"
endpoint = "https://example.invalid/toggled.xml"
auth = "none"
enabled = {enabled}
"""


def _write_registry(tmp_path: Path, enabled: bool) -> Path:
    text = _REGISTRY_TEMPLATE.format(enabled=str(enabled).lower())
    path = tmp_path / "registry.toml"
    path.write_text(text, encoding="utf-8")
    return path


def _fake_fetch_source(source: dict, group: dict, limit: int, log_path: Path | None = None) -> list[dict]:
    return [{
        "title": f"headline for {source['id']}",
        "url": f"https://example.invalid/{source['id']}/1",
        "published": "2026-01-01T00:00:00Z",
        "summary": "",
    }]


def _run(tmp_path: Path, registry_path: Path) -> dict:
    return ps.run_pool(
        run_date="2026-01-01",
        registry_path=registry_path,
        state_path=tmp_path / "state.json",
        log_path=tmp_path / "pool.log",
        data_dir=tmp_path / "pool_data",
    )


def test_disabled_source_is_named_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(ps, "fetch_source", _fake_fetch_source)
    registry_path = _write_registry(tmp_path, enabled=False)

    result = _run(tmp_path, registry_path)
    missing_by_name = dict(result["missing"])

    # The disabled source is REPORTED BY NAME, not silently dropped.
    assert "toggled" in missing_by_name
    assert missing_by_name["toggled"] == "disabled"

    # The run does NOT fail -- the other two sources still deliver.
    assert set(result["ok"]) == {"reliable-one", "reliable-two"}
    assert (tmp_path / "pool_data" / "reliable-one" / "2026-01-01.json").exists()
    assert (tmp_path / "pool_data" / "reliable-two" / "2026-01-01.json").exists()
    assert not (tmp_path / "pool_data" / "toggled").exists()

    # The reason is machine-readable in the one log line per run.
    assert "toggled:disabled" in result["log_line"]


def test_enabled_source_is_not_named_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(ps, "fetch_source", _fake_fetch_source)
    registry_path = _write_registry(tmp_path, enabled=True)

    result = _run(tmp_path, registry_path)
    missing_by_name = dict(result["missing"])

    assert "toggled" not in missing_by_name
    assert set(result["ok"]) == {"reliable-one", "reliable-two", "toggled"}


def test_empty_fetch_is_named_missing_not_silent_success(tmp_path, monkeypatch):
    def _empty_for_toggled(source: dict, group: dict, limit: int, log_path: Path | None = None) -> list[dict]:
        if source["id"] == "toggled":
            return []
        return _fake_fetch_source(source, group, limit, log_path)

    monkeypatch.setattr(ps, "fetch_source", _empty_for_toggled)
    registry_path = _write_registry(tmp_path, enabled=True)

    result = _run(tmp_path, registry_path)
    missing_by_name = dict(result["missing"])

    assert missing_by_name.get("toggled") == "no_items"
    assert set(result["ok"]) == {"reliable-one", "reliable-two"}


def test_fetch_error_is_named_missing_with_machine_readable_reason(tmp_path, monkeypatch):
    def _raise_for_toggled(source: dict, group: dict, limit: int, log_path: Path | None = None) -> list[dict]:
        if source["id"] == "toggled":
            raise TimeoutError("simulated fetch timeout")
        return _fake_fetch_source(source, group, limit, log_path)

    monkeypatch.setattr(ps, "fetch_source", _raise_for_toggled)
    registry_path = _write_registry(tmp_path, enabled=True)

    result = _run(tmp_path, registry_path)
    missing_by_name = dict(result["missing"])

    assert missing_by_name.get("toggled") == "error:TimeoutError"
    assert set(result["ok"]) == {"reliable-one", "reliable-two"}


# ---------------------------------------------------------------------------
# Phase 2 -- cadence + weekly rotation. Reddit-shaped groups (cadence =
# "weekly") must not be fetched on a plain default run unless it is their
# turn; --all and explicit --group/--source overrides must still reach them.
# ---------------------------------------------------------------------------

def test_due_group_ids_always_includes_daily_and_exactly_one_weekly():
    groups = {
        "daily-one": {"id": "daily-one", "cadence": "daily"},
        "weekly-a": {"id": "weekly-a", "cadence": "weekly"},
        "weekly-b": {"id": "weekly-b", "cadence": "weekly"},
    }

    d0 = date(2026, 1, 5)
    week0_parity = d0.isocalendar()[1] % 2
    d1 = d0 + timedelta(days=7)
    while d1.isocalendar()[1] % 2 == week0_parity:
        d1 += timedelta(days=7)

    due0 = ps._due_group_ids(groups, d0)
    due1 = ps._due_group_ids(groups, d1)

    assert "daily-one" in due0 and "daily-one" in due1
    weekly_due0 = due0 & {"weekly-a", "weekly-b"}
    weekly_due1 = due1 & {"weekly-a", "weekly-b"}
    assert len(weekly_due0) == 1
    assert len(weekly_due1) == 1
    # Different week parity must land on the other weekly group -- this is
    # the rotation, not just "some group is always due."
    assert weekly_due0 != weekly_due1


_MULTI_CADENCE_REGISTRY = """
[[group]]
id = "daily-group"
cadence = "daily"
max_items = 5
user_agent = "CentralHub-Pool-Test/1.0"

[[source]]
id = "daily-source"
class = "feed"
group = "daily-group"
name = "Daily Source"
kind = "rss"
endpoint = "https://example.invalid/daily.xml"
auth = "none"
enabled = true

[[group]]
id = "weekly-alpha"
cadence = "weekly"
max_items = 5
user_agent = "CentralHub-Pool-Test/1.0"

[[source]]
id = "weekly-alpha-source"
class = "feed"
group = "weekly-alpha"
name = "Weekly Alpha Source"
kind = "rss"
endpoint = "https://example.invalid/weekly-alpha.xml"
auth = "none"
enabled = true

[[group]]
id = "weekly-beta"
cadence = "weekly"
max_items = 5
user_agent = "CentralHub-Pool-Test/1.0"

[[source]]
id = "weekly-beta-source"
class = "feed"
group = "weekly-beta"
name = "Weekly Beta Source"
kind = "rss"
endpoint = "https://example.invalid/weekly-beta.xml"
auth = "none"
enabled = true
"""


def test_default_run_skips_the_not_due_weekly_group(tmp_path, monkeypatch):
    monkeypatch.setattr(ps, "fetch_source", _fake_fetch_source)
    registry_path = tmp_path / "registry.toml"
    registry_path.write_text(_MULTI_CADENCE_REGISTRY, encoding="utf-8")

    run_date = "2026-08-03"
    groups, _ = ps.load_registry(registry_path)
    expected_due = ps._due_group_ids(groups, date.fromisoformat(run_date))
    not_due_weekly = {"weekly-alpha", "weekly-beta"} - expected_due
    assert len(not_due_weekly) == 1  # sanity: exactly one weekly group is not due

    result = ps.run_pool(
        run_date=run_date,
        registry_path=registry_path,
        state_path=tmp_path / "state.json",
        log_path=tmp_path / "pool.log",
        data_dir=tmp_path / "pool_data",
    )

    not_due_source = f"{next(iter(not_due_weekly))}-source"
    assert not_due_source not in result["ok"]
    # Not-due is a scoping decision, not an absence -- it must NOT show up
    # in `missing` either. Only in-scope sources get named as missing.
    assert not_due_source not in dict(result["missing"])
    assert "daily-source" in result["ok"]


def test_all_flag_fetches_every_group_regardless_of_cadence(tmp_path, monkeypatch):
    monkeypatch.setattr(ps, "fetch_source", _fake_fetch_source)
    registry_path = tmp_path / "registry.toml"
    registry_path.write_text(_MULTI_CADENCE_REGISTRY, encoding="utf-8")

    result = ps.run_pool(
        run_date="2026-08-03",
        include_all=True,
        registry_path=registry_path,
        state_path=tmp_path / "state.json",
        log_path=tmp_path / "pool.log",
        data_dir=tmp_path / "pool_data",
    )

    assert set(result["ok"]) == {"daily-source", "weekly-alpha-source", "weekly-beta-source"}


def test_explicit_group_filter_bypasses_cadence_gate(tmp_path, monkeypatch):
    monkeypatch.setattr(ps, "fetch_source", _fake_fetch_source)
    registry_path = tmp_path / "registry.toml"
    registry_path.write_text(_MULTI_CADENCE_REGISTRY, encoding="utf-8")

    run_date = "2026-08-03"
    groups, _ = ps.load_registry(registry_path)
    expected_due = ps._due_group_ids(groups, date.fromisoformat(run_date))
    not_due_weekly = next(iter({"weekly-alpha", "weekly-beta"} - expected_due))

    # An explicit --group for the NOT-due weekly group must still fetch it --
    # this is a verification aid, same precedent as Phase 1's --source.
    result = ps.run_pool(
        group_filter=not_due_weekly,
        run_date=run_date,
        registry_path=registry_path,
        state_path=tmp_path / "state.json",
        log_path=tmp_path / "pool.log",
        data_dir=tmp_path / "pool_data",
    )

    assert result["ok"] == [f"{not_due_weekly}-source"]


# ---------------------------------------------------------------------------
# Phase 3b -- pin the Class A / Class C exclusion invariant with a test.
# Phase 3's Ack proved "--group lookup returns 0/0 sources" LIVE, in a
# session that is now over. The invariant -- "lookup is never a declared
# [[group]]" -- is held by ABSENCE, and absence is exactly what a future
# edit quietly fills (e.g. someone giving the lookup sources a shared
# user_agent would naturally reach for `[[group]] id = "lookup"`, which
# would silently enroll archive.org's advancedsearch.php in the daily
# feed run). These tests run against the REAL registry.toml -- the
# invariant under test is a property of the shared production file, not
# a synthetic fixture -- with fetch_source monkeypatched so no lookup
# source's absence here is a network artifact.
# ---------------------------------------------------------------------------

def _lookup_source_ids(registry_path: Path = ps.REGISTRY_PATH) -> set[str]:
    _groups, sources = ps.load_registry(registry_path)
    return {sid for sid, s in sources.items() if s.get("class") == "lookup"}


def test_lookup_sources_excluded_from_default_run(tmp_path, monkeypatch):
    monkeypatch.setattr(ps, "fetch_source", _fake_fetch_source)
    lookup_ids = _lookup_source_ids()
    assert lookup_ids, "sanity: the real registry should have Class C lookup sources"

    result = ps.run_pool(
        run_date="2026-08-01",
        registry_path=ps.REGISTRY_PATH,
        state_path=tmp_path / "state.json",
        log_path=tmp_path / "pool.log",
        data_dir=tmp_path / "pool_data",
    )

    assert not (set(result["ok"]) & lookup_ids)
    assert not (set(dict(result["missing"])) & lookup_ids)


def test_lookup_sources_excluded_from_all_flag(tmp_path, monkeypatch):
    monkeypatch.setattr(ps, "fetch_source", _fake_fetch_source)
    lookup_ids = _lookup_source_ids()

    result = ps.run_pool(
        run_date="2026-08-01",
        include_all=True,
        registry_path=ps.REGISTRY_PATH,
        state_path=tmp_path / "state.json",
        log_path=tmp_path / "pool.log",
        data_dir=tmp_path / "pool_data",
    )

    # --all bypasses the WEEKLY-CADENCE gate, not the group-declaration
    # gate -- a "lookup" group filter still can't resolve to anything
    # in_scope_groups, since no [[group]] id == "lookup" exists to be in it.
    assert not (set(result["ok"]) & lookup_ids)
    assert not (set(dict(result["missing"])) & lookup_ids)


def test_lookup_sources_excluded_from_explicit_group_filter(tmp_path, monkeypatch):
    monkeypatch.setattr(ps, "fetch_source", _fake_fetch_source)

    result = ps.run_pool(
        group_filter="lookup",
        run_date="2026-08-01",
        registry_path=ps.REGISTRY_PATH,
        state_path=tmp_path / "state.json",
        log_path=tmp_path / "pool.log",
        data_dir=tmp_path / "pool_data",
    )

    assert result["ok"] == []
    assert result["missing"] == []


def test_lookup_source_excluded_from_explicit_source_filter(tmp_path, monkeypatch):
    monkeypatch.setattr(ps, "fetch_source", _fake_fetch_source)
    lookup_ids = _lookup_source_ids()
    assert "archive-org" in lookup_ids  # sanity

    result = ps.run_pool(
        source_filter="archive-org",
        run_date="2026-08-01",
        registry_path=ps.REGISTRY_PATH,
        state_path=tmp_path / "state.json",
        log_path=tmp_path / "pool.log",
        data_dir=tmp_path / "pool_data",
    )

    assert result["ok"] == []
    assert result["missing"] == []


def test_no_group_named_lookup_is_ever_declared():
    groups, _sources = ps.load_registry(ps.REGISTRY_PATH)
    assert "lookup" not in groups, (
        "A [[group]] block with id == 'lookup' must NEVER be declared in "
        "registry.toml. Class C's lookup sources deliberately carry "
        "group = \"lookup\" as a placeholder naming NO real group, so "
        "run_pool()'s group-scoping (`s[\"group\"] in in_scope_groups`, "
        "built from the declared [[group]] table) can never pick them up -- "
        "with zero code changes to run_pool() itself. Declaring a real "
        "'lookup' group (e.g. to give the lookup sources a shared "
        "user_agent) would silently enroll every Class C source in Class "
        "A's scheduled feed run: archive.org's advancedsearch.php and "
        "MedlinePlus's wsearch endpoint would start getting hit on a daily "
        "cadence as if they were news feeds -- exactly the regression this "
        "test exists to catch before it ships."
    )


# ---------------------------------------------------------------------------
# DD-042 Phase 2b -- body capture. Opt-in per group (`fetch_body`); a
# body-fetch failure must never fail the item (same doctrine as a dead
# feed -- the trace is the product working). fetch_rss/fetch_body_text
# are monkeypatched here; no real network call.
# ---------------------------------------------------------------------------

_BODY_SOURCE = {"id": "s1", "kind": "rss", "endpoint": "https://example.invalid/feed.xml"}


def _fake_rss_one_item(url, user_agent, limit):
    return [{"title": "t", "url": "https://example.invalid/a", "published": "", "summary": ""}]


def test_fetch_body_disabled_by_default_never_calls_the_fetcher(monkeypatch):
    monkeypatch.setattr(ps, "fetch_rss", _fake_rss_one_item)

    def _should_not_be_called(url, user_agent, max_chars):
        raise AssertionError("fetch_body_text must not be called when the group has no fetch_body flag")

    monkeypatch.setattr(ps, "fetch_body_text", _should_not_be_called)

    items = ps.fetch_source(_BODY_SOURCE, {"user_agent": "UA/1.0"}, 5)

    assert "body" not in items[0]


def test_fetch_body_enabled_adds_body_field_and_logs_nothing_on_success(tmp_path, monkeypatch):
    monkeypatch.setattr(ps, "fetch_rss", _fake_rss_one_item)
    monkeypatch.setattr(ps, "fetch_body_text", lambda url, user_agent, max_chars: ("full article text", None))
    log_path = tmp_path / "pool.log"

    items = ps.fetch_source(_BODY_SOURCE, {"user_agent": "UA/1.0", "fetch_body": True, "max_body_chars": 100}, 5, log_path)

    assert items[0]["body"] == "full article text"
    assert not log_path.exists()  # no failure -> nothing logged


def test_fetch_body_failure_keeps_the_item_with_empty_body_and_logs_the_reason(tmp_path, monkeypatch):
    monkeypatch.setattr(ps, "fetch_rss", _fake_rss_one_item)
    monkeypatch.setattr(ps, "fetch_body_text", lambda url, user_agent, max_chars: ("", "timeout"))
    log_path = tmp_path / "pool.log"

    items = ps.fetch_source(_BODY_SOURCE, {"user_agent": "UA/1.0", "fetch_body": True}, 5, log_path)

    # The item survives a body-fetch failure -- it is not dropped from the
    # run, same predictability doctrine as a dead feed.
    assert len(items) == 1
    assert items[0]["body"] == ""
    log_text = log_path.read_text(encoding="utf-8")
    assert "BODY_FETCH_FAILED" in log_text
    assert "source=s1" in log_text
    assert "reason=timeout" in log_text


def test_fetch_body_text_empty_extraction_is_reported_not_silent(monkeypatch):
    """A 2xx response that strips down to zero text (observed live:
    CourtListener opinion pages return HTTP 202 with an empty body) must
    not read as a silent, signal-free success -- it is named the same way
    a network failure would be."""

    class _FakeResp:
        text = "<html><body></body></html>"

    monkeypatch.setattr(ps, "_http_get", lambda url, headers=None, params=None, timeout=None: _FakeResp())

    body, reason = ps.fetch_body_text("https://example.invalid/a", "UA/1.0", 3000)

    assert body == ""
    assert reason == "empty_extract"


def test_extract_body_text_strips_script_and_style_and_unescapes_entities():
    html_text = (
        "<html><head><style>.a{color:red}</style></head>"
        "<body><script>alert(1)</script><p>Hello &amp; welcome</p></body></html>"
    )
    text = ps._extract_body_text(html_text, max_chars=1000)

    assert "alert" not in text
    assert "color:red" not in text
    assert "Hello & welcome" in text


def test_extract_body_text_caps_at_max_chars():
    text = ps._extract_body_text("<p>" + ("a" * 5000) + "</p>", max_chars=100)

    assert len(text) == 100
