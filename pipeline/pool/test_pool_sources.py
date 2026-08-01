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


def _fake_fetch_source(source: dict, group: dict, limit: int) -> list[dict]:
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
    def _empty_for_toggled(source: dict, group: dict, limit: int) -> list[dict]:
        if source["id"] == "toggled":
            return []
        return _fake_fetch_source(source, group, limit)

    monkeypatch.setattr(ps, "fetch_source", _empty_for_toggled)
    registry_path = _write_registry(tmp_path, enabled=True)

    result = _run(tmp_path, registry_path)
    missing_by_name = dict(result["missing"])

    assert missing_by_name.get("toggled") == "no_items"
    assert set(result["ok"]) == {"reliable-one", "reliable-two"}


def test_fetch_error_is_named_missing_with_machine_readable_reason(tmp_path, monkeypatch):
    def _raise_for_toggled(source: dict, group: dict, limit: int) -> list[dict]:
        if source["id"] == "toggled":
            raise TimeoutError("simulated fetch timeout")
        return _fake_fetch_source(source, group, limit)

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
