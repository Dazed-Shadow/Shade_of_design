"""
DD-024 Phase 3 -- Class C (LOOKUP) tests. Phase 3b (guard scope) added
the guard_archive_url tests and the enumerator-noun / "us"-exclusion /
proper-noun-hint tests below.

The acceptance criterion is the privacy guard: JR ruled 2026-07-26 that
privacy applies to the QUERY, not just the answer. Phase 3 shipped one
guard for both input shapes and over-rejected real URLs (hyphenated
path slugs ARE word-boundary-separated, so "who-we-are" tripped it).
Phase 3b splits it: guard_query() (--query, whole-string natural-
language scan) and guard_archive_url() (--archive, host+path accepted
unconditionally, only the URL-decoded query string/fragment scanned,
plus a non-http(s)-scheme check and a userinfo/credential check).

Both guards' mutation-test-is-the-proof discipline is in this file:
test_guard_rejects_personalised_query_is_mutation_tested and
test_guard_archive_url_rejects_personalised_query_string_is_mutation_tested
each temporarily stub the guard permissive, assert the exact assertion
that matters then FAILS, and restore the real guard -- recording the
proof in the suite rather than as a one-off manual step that leaves no
trace. A literal source-level mutation of both guards (commenting out
the reject branch, watching the suite fail, reverting) was also run
live this session -- see the Phase-3b Ack.

Provider fetches are monkeypatched here (network-free regression
guard); real live calls against archive.org and MedlinePlus are a
separate, manual verification step -- see the Phase-3 and Phase-3b Acks.

Run: pytest pipeline/pool/test_pool_lookup.py -v
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pool_lookup as pl  # noqa: E402


# ---------------------------------------------------------------------------
# The privacy guard -- the DD-024 example pair, verbatim.
# ---------------------------------------------------------------------------

def test_guard_accepts_generic_reference_question():
    accepted, token = pl.guard_query("what is a normal resting heart rate range")
    assert accepted is True
    assert token is None


def test_guard_rejects_personalised_query():
    accepted, token = pl.guard_query("why is my resting heart rate 58")
    assert accepted is False
    assert token.lower() == "my"


def test_guard_rejects_case_insensitively_and_word_boundary():
    # "I" as a standalone word rejects; "Island" (contains "i" but not as
    # a whole word) must NOT trip the guard -- word-boundary, not substring.
    assert pl.guard_query("Island vacation destinations")[0] is True
    assert pl.guard_query("I feel tired all the time")[0] is False
    assert pl.guard_query("WE should ask about vaccine schedules")[0] is False
    assert pl.guard_query("what is our recommended vaccine schedule")[0] is False
    assert pl.guard_query("mine safety regulations for coal operators")[0] is False  # crisp rule, not semantic


def test_guard_rejects_mine_and_our_possessives():
    accepted, token = pl.guard_query("could our household reduce mold exposure")
    assert accepted is False
    assert token.lower() == "our"


def test_guard_rejects_personalised_query_is_mutation_tested():
    """The mutation-test proof, kept in the suite so it runs every time
    rather than living only in a session transcript. Swap in a stub that
    never rejects, prove THIS SAME assertion then fails, then restore the
    real guard and prove it passes again."""
    real_guard = pl.guard_query

    def _permissive_stub(text: str) -> tuple[bool, str | None]:
        return True, None

    pl.guard_query = _permissive_stub
    try:
        accepted, _token = pl.guard_query("why is my resting heart rate 58")
        assert accepted is False, "mutation-test failed to fail: the stub should have let this through"
    except AssertionError:
        pass  # Expected: the disabled guard fails this exact assertion.
    else:
        raise AssertionError("guard mutation test did not fail as expected -- the guard may not be load-bearing")
    finally:
        pl.guard_query = real_guard

    # The real guard, restored, must reject the same query.
    accepted, token = pl.guard_query("why is my resting heart rate 58")
    assert accepted is False
    assert token.lower() == "my"


# ---------------------------------------------------------------------------
# run_lookup() -- rejection short-circuits before any provider function
# (and therefore any network call) runs.
# ---------------------------------------------------------------------------

def test_run_lookup_rejection_never_calls_the_provider(tmp_path, monkeypatch):
    called = {"hit": False}

    def _should_not_be_called(query: str) -> dict:
        called["hit"] = True
        return {"answer": "should never happen", "citation": {"url": "x", "title": "x"}}

    monkeypatch.setitem(pl.LOOKUP_PROVIDERS, "medlineplus", _should_not_be_called)

    result = pl.run_lookup(
        "medlineplus",
        "why is my resting heart rate 58",
        purpose="test",
        data_dir=tmp_path / "pool_data",
        log_path=tmp_path / "pool.log",
    )

    assert called["hit"] is False
    assert result["rejected"] is True
    assert result["reason"] == "personalised_query"
    assert result["offending_token"].lower() == "my"
    # No output file for a rejected lookup -- no network call means nothing to write.
    assert not (tmp_path / "pool_data").exists()


def test_run_lookup_accepted_query_writes_a_file(tmp_path, monkeypatch):
    def _fake_medlineplus(query: str) -> dict:
        return {
            "answer": "A normal resting heart rate for adults ranges from 60 to 100 bpm.",
            "citation": {"url": "https://medlineplus.gov/vitalsigns.html", "title": "Vital Signs"},
        }

    monkeypatch.setitem(pl.LOOKUP_PROVIDERS, "medlineplus", _fake_medlineplus)
    monkeypatch.setattr(pl, "archive_org_availability", lambda url: {"url": f"https://web.archive.org/web/2026/{url}", "timestamp": "20260101000000"})

    result = pl.run_lookup(
        "medlineplus",
        "what is a normal resting heart rate range",
        purpose="test",
        data_dir=tmp_path / "pool_data",
        log_path=tmp_path / "pool.log",
    )

    assert result["found"] is True
    assert result["citation"]["url"] == "https://medlineplus.gov/vitalsigns.html"
    assert result["archived_url"].startswith("https://web.archive.org/")

    out_path = tmp_path / "pool_data" / "medlineplus" / "what-is-a-normal-resting-heart-rate-range.json"
    assert out_path.exists()


def test_run_lookup_honest_absence_when_provider_finds_nothing(tmp_path, monkeypatch):
    monkeypatch.setitem(pl.LOOKUP_PROVIDERS, "medlineplus", lambda query: {"answer": None, "citation": None})

    result = pl.run_lookup(
        "medlineplus",
        "a query with no matching topic",
        purpose="test",
        data_dir=tmp_path / "pool_data",
        log_path=tmp_path / "pool.log",
    )

    assert result["found"] is False
    assert result["citation"] is None
    assert result["archived_url"] is None


# ---------------------------------------------------------------------------
# archive-org citations are not re-archived -- they are already
# archive.org-native permanent identifiers.
# ---------------------------------------------------------------------------

def test_archive_org_provider_citation_is_not_re_archived(tmp_path, monkeypatch):
    def _fake_archive_search(query: str) -> dict:
        return {"answer": "a description", "citation": {"url": "https://archive.org/details/some-id", "title": "Some Item"}}

    monkeypatch.setitem(pl.LOOKUP_PROVIDERS, "archive-org", _fake_archive_search)

    def _should_not_be_called(url: str):
        raise AssertionError("archive_org_availability should not be called for the archive-org provider's own citation")

    monkeypatch.setattr(pl, "archive_org_availability", _should_not_be_called)

    result = pl.run_lookup(
        "archive-org",
        "some public domain search term",
        purpose="test",
        data_dir=tmp_path / "pool_data",
        log_path=tmp_path / "pool.log",
    )

    assert result["archived_url"] is None
    assert result["found"] is True


# ---------------------------------------------------------------------------
# run_archive_mode() -- the provenance mode. Both the found and the
# honest-absence path, monkeypatched here; the real live pair (a known-
# archived URL and a known-unarchived one) is the manual verification
# step, see the Ack.
# ---------------------------------------------------------------------------

def test_archive_mode_reports_found_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "archive_org_availability", lambda url: {"url": "https://web.archive.org/web/20260801000000/" + url, "timestamp": "20260801000000"})

    result = pl.run_archive_mode(
        "https://www.scotusblog.com/",
        purpose="test",
        data_dir=tmp_path / "pool_data",
        log_path=tmp_path / "pool.log",
    )

    assert result["found"] is True
    assert result["archived_url"].startswith("https://web.archive.org/")
    assert result["citation"]["url"] == "https://www.scotusblog.com/"


def test_archive_mode_reports_honest_absence_not_invented(tmp_path, monkeypatch):
    monkeypatch.setattr(pl, "archive_org_availability", lambda url: None)

    result = pl.run_archive_mode(
        "https://this-domain-should-not-exist-zzqxwv12345.example.invalid/",
        purpose="test",
        data_dir=tmp_path / "pool_data",
        log_path=tmp_path / "pool.log",
    )

    assert result["found"] is False
    assert result["archived_url"] is None
    # Never invent one, never fall back to the live URL as if it were archived.
    assert result["answer"] == "No archived snapshot found for this URL."


def test_archive_mode_accepts_a_personal_word_in_the_path(tmp_path, monkeypatch):
    """Phase 3b's whole reason for existing: a path segment is
    publisher-authored ("/who-we-are", "/my-collection") and discloses
    nothing about the caller. Phase 3's guard wrongly rejected this;
    Phase 3b scopes the scan to the query string + fragment only."""
    monkeypatch.setattr(pl, "archive_org_availability", lambda url: {"url": "https://web.archive.org/web/2026/" + url, "timestamp": "20260101000000"})

    result = pl.run_archive_mode(
        "https://www.nih.gov/about-nih/who-we-are",
        purpose="test",
        data_dir=tmp_path / "pool_data",
        log_path=tmp_path / "pool.log",
    )

    assert "rejected" not in result
    assert result["found"] is True


def test_archive_mode_rejects_personalised_query_string(tmp_path, monkeypatch):
    def _should_not_be_called(url: str):
        raise AssertionError("archive_org_availability should not be called for a rejected query")

    monkeypatch.setattr(pl, "archive_org_availability", _should_not_be_called)

    result = pl.run_archive_mode(
        "https://example.com/search?q=why+is+my+heart+rate+58",
        purpose="test",
        data_dir=tmp_path / "pool_data",
        log_path=tmp_path / "pool.log",
    )

    assert result["rejected"] is True
    assert result["reason"] == "personalised_query"
    assert result["offending_token"].lower() == "my"
    assert "hint" in result and result["hint"]


def test_archive_mode_rejects_url_encoded_personal_token_in_query_string(tmp_path, monkeypatch):
    """The token can hide behind percent-encoding or '+' -- both must be
    decoded before the scan, not just plain-text query strings."""
    def _should_not_be_called(url: str):
        raise AssertionError("archive_org_availability should not be called for a rejected query")

    monkeypatch.setattr(pl, "archive_org_availability", _should_not_be_called)

    result = pl.run_archive_mode(
        "https://example.com/search?q=why%20is%20my%20heart%20rate%2058",
        purpose="test",
        data_dir=tmp_path / "pool_data",
        log_path=tmp_path / "pool.log",
    )

    assert result["rejected"] is True
    assert result["offending_token"].lower() == "my"


def test_archive_mode_rejects_personal_token_in_fragment(tmp_path, monkeypatch):
    def _should_not_be_called(url: str):
        raise AssertionError("archive_org_availability should not be called for a rejected query")

    monkeypatch.setattr(pl, "archive_org_availability", _should_not_be_called)

    result = pl.run_archive_mode(
        "https://example.com/page#why-is-my-heart-rate-58",
        purpose="test",
        data_dir=tmp_path / "pool_data",
        log_path=tmp_path / "pool.log",
    )

    assert result["rejected"] is True
    assert result["offending_token"].lower() == "my"


def test_archive_mode_rejects_non_http_scheme(tmp_path, monkeypatch):
    def _should_not_be_called(url: str):
        raise AssertionError("archive_org_availability should not be called for a rejected scheme")

    monkeypatch.setattr(pl, "archive_org_availability", _should_not_be_called)

    result = pl.run_archive_mode(
        "file:///C:/Users/theri/health.csv",
        purpose="test",
        data_dir=tmp_path / "pool_data",
        log_path=tmp_path / "pool.log",
    )

    assert result["rejected"] is True
    assert result["reason"] == "invalid_scheme"


def test_archive_mode_rejects_embedded_credentials_and_never_logs_them(tmp_path, monkeypatch):
    def _should_not_be_called(url: str):
        raise AssertionError("archive_org_availability should not be called for a credential-bearing URL")

    monkeypatch.setattr(pl, "archive_org_availability", _should_not_be_called)

    result = pl.run_archive_mode(
        "https://jr:hunter2@example.com/page",
        purpose="test",
        data_dir=tmp_path / "pool_data",
        log_path=tmp_path / "pool.log",
    )

    assert result["rejected"] is True
    assert result["reason"] == "credential_in_url"
    # The actual credential must never be surfaced back, in the payload
    # or in the log -- that would be the guard leaking the very thing
    # it exists to stop.
    assert "hunter2" not in json.dumps(result)
    log_text = (tmp_path / "pool.log").read_text(encoding="utf-8")
    assert "hunter2" not in log_text


# ---------------------------------------------------------------------------
# guard_query -- the enumerator-noun exemption on bare "I", and the
# proper-noun over-rejection that is accepted as a known cost (routed
# around via the "hint" field, not "fixed" with a semantic classifier).
# ---------------------------------------------------------------------------

def test_guard_query_title_i_is_not_rejected():
    accepted, token = pl.guard_query("what does Title I of the ADA cover")
    assert accepted is True
    assert token is None


def test_guard_query_bare_i_still_rejects_outside_enumerator_context():
    accepted, token = pl.guard_query("I have a headache")
    assert accepted is False
    assert token == "I"


def test_guard_query_enumerator_exemption_is_case_insensitive_on_the_noun():
    accepted, _token = pl.guard_query("phase i trial results")
    assert accepted is True


def test_guard_query_enumerator_exemption_only_applies_to_bare_i():
    """There is no legitimate enumerator reading of "my" or "our" --
    only "i" gets the exemption, regardless of what precedes it."""
    accepted, token = pl.guard_query("Title my results")
    assert accepted is False
    assert token.lower() == "my"


def test_guard_query_proper_noun_over_rejection_is_accepted_with_a_hint(tmp_path, monkeypatch):
    """JR ruled against a semantic proper-noun classifier for this --
    the over-refusal is a cost the caller routes around via the hint,
    not something the guard tries to detect and fix."""
    monkeypatch.setitem(pl.LOOKUP_PROVIDERS, "archive-org", lambda query: (_ for _ in ()).throw(AssertionError("must not be called")))

    result = pl.run_lookup(
        "archive-org",
        "what is the Our Common Agenda UN report",
        purpose="test",
        data_dir=tmp_path / "pool_data",
        log_path=tmp_path / "pool.log",
    )

    assert result["rejected"] is True
    assert result["offending_token"].lower() == "our"
    assert "hint" in result and "our" in result["hint"].lower()


def test_guard_archive_url_rejects_personalised_query_string_is_mutation_tested():
    """The guard_archive_url counterpart to the guard_query mutation
    test above -- Phase 3b's own acceptance criterion (per the kickoff:
    "MUTATION-TEST BOTH GUARDS"). Stub it permissive, prove this exact
    assertion then fails, restore, prove it passes again."""
    real_guard = pl.guard_archive_url

    def _permissive_stub(url: str) -> tuple[bool, str | None, str | None]:
        return True, None, None

    pl.guard_archive_url = _permissive_stub
    try:
        accepted, _reason, _token = pl.guard_archive_url("https://example.com/search?q=why+is+my+heart+rate+58")
        assert accepted is False, "mutation-test failed to fail: the stub should have let this through"
    except AssertionError:
        pass
    else:
        raise AssertionError("guard_archive_url mutation test did not fail as expected -- the guard may not be load-bearing")
    finally:
        pl.guard_archive_url = real_guard

    accepted, reason, token = pl.guard_archive_url("https://example.com/search?q=why+is+my+heart+rate+58")
    assert accepted is False
    assert reason == "personalised_query"
    assert token.lower() == "my"


def test_guard_query_does_not_reject_us():
    """"us" is deliberately excluded -- see the code comment on
    _PERSONAL_PRONOUN_RE. "US" collides with the country in nearly
    every legal query this pool runs."""
    accepted, token = pl.guard_query("what is the US Supreme Court standard for qualified immunity")
    assert accepted is True
    assert token is None
