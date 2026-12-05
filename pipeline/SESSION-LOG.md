# Session Log

A rolling record of cross-session work — handoffs between Claude Code instances
(cloud and local), Claude Design, and any future Opus orchestrator.

**Purpose:** When a new Claude instance walks into this repo, this file is the
first read. Each entry is one session's worth of: what landed, what's open,
what's brittle, and what the human is actually trying to do next.

**Convention:**
- Newest entry at the top.
- Entries appended (never edited) by the `session-handoff` skill at end-of-session.
- Pair this with `pipeline/DECISIONS.md` for the *why* and `BACKLOG.md` files
  for the *what's next*.

**Entry template** — see `.claude/skills/session-handoff/SKILL.md`.

---

## 2026-08-01 · DD-042 Phase 2c — selection prefers real bodies, cross-day memory, the voice register

**Instance:** C-Build (Claude Code, Sonnet) — forged per the Dispatch Decree, kickoff `C Roles/Strategies/kickoffs/DD-042-CBuild-phase2c-selection-and-voice.md`
**Operator:** JR
**Branch:** `main` (no commit made this session — THE ROTATION: forge returns uncommitted, JR is sole committer)
**Final commit on main:** unchanged from session start; this session's files are untracked/uncommitted
**Deploy target:** n/a (pipeline plumbing)

### What the human was trying to do

Phase 2b doubled what reaches the model but the brief still didn't read the way JR wanted — the desk closeout found `build_prompt`'s "write ONE sentence" instruction was untouched since v1, so the output cap raise had nothing spending it. But raising the word count alone would have made things worse: today's live brief showed the CourtListener card (`empty_extract`, no body at all) getting padded with hedge-phrase filler ("it's exactly the kind of X that Y") specifically because it had nothing real to say. So this packet is three fixes shipped together: selection stops anchoring on cards that can't carry prose, a cross-day ledger stops repeating the same headline across quiet days, and only then does the voice register change — richer prose for cards with real substrate, strictly title-bound terseness for the rest.

### What shipped

1. **`body_state` classification** (`RICH_BODY_MIN_CHARS = 400`) — every card is tagged "rich" or "terse" once at read time, uniformly regardless of *why* it's terse (missing body, `empty_extract`, or merely short).
2. **The consumption ledger** (`pipeline/news/served_state.json`, mirroring `pool_state.json`'s own shape) — `{url: first_served_date}`, pruned to a 14-day window on every write, written ONLY after a successful brief write (never on an idempotent skip, Saturday-off, or a run that fails before the write completes — falls out of normal control flow, no special guard needed).
3. **Selection ranking rewritten** (`_pick_from_group`): not-previously-served dominates, then `body_state == rich`, then existing feed order. Never leaves a slot empty to avoid a terse card; when every candidate in a group is already served, takes the least-recently-served one and marks it a repeat rather than silently emptying the slot.
4. **The voice register**: `build_prompt` now labels each card `REGISTER=RICH` or `REGISTER=TERSE` by index and gives the model two distinct instruction sets — 2-4 sentences with a concrete opening, a point-of-view claim, and a closing hook for rich cards (voice borrowed from the legal field-clerk register, form not borrowed); exactly one sentence, strictly title-bound, with the specimen padding construction explicitly banned by name, for terse cards.
5. **The log line grows** `cards=N rich=N terse=N repeats=N`, computed from the final post-trim card list (not a pre-trim counter, since `trim_to_budget` can drop cards).
6. **`pipeline/news/test_shade_of_news.py`** (new, 15 tests) — the first pytest coverage this file has ever had, scoped to the new stateful surface: ledger pruning/idempotency/same-day-exclusion, selection precedence, `body_state`'s exact boundary.

### Files touched

- `pipeline/news/shade_of_news.py` — selection ranking, the ledger, the two-register prompt, the extended log line
- `pipeline/news/test_shade_of_news.py` — new
- `pipeline/news/served_state.json` — new (clean `{}` after verification)

### Open follow-ups

- THE GAP (Political/World, design, indie-music pool sources) remains untouched, per JR's standing ruling.
- `RICH_BODY_MIN_CHARS = 400` wasn't stress-tested at its exact boundary against real content this session (everything real was either ~3000 chars or 0) — not a finding against the number, just unexercised at the edge.

### What's brittle / assumptions

- CourtListener will keep surfacing as the Legal anchor's terse fallback whenever its rich siblings are all in the 14-day-served ledger — this is fix 1 + fix 2 working as intended, not a defect, but it ties the Legal slot's average richness to how fast the other three legal sources' real supply turns over.

### Hand-off note to the next instance

The two-register comparison is worth re-reading if anyone doubts the fix mattered: same model, same live data, same run — the terse CourtListener card dropped from a padded, hedging sentence to one flat, title-bound fact, while the rich Hacker News card gained a real point of view and a closing hook. That comparison lives in this phase's kickoff Ack, quoted in full.

---

## 2026-08-01 · DD-042 Phase 2b — pool wiring + the meat fix (Parts A and B, both shipped)

**Instance:** C-Build (Claude Code, Sonnet) — forged per the Dispatch Decree, kickoff `C Roles/Strategies/kickoffs/DD-042-CBuild-phase2b-pool-wiring.md`
**Operator:** JR
**Branch:** `main` (no commit made this session — THE ROTATION: forge returns uncommitted, JR is sole committer)
**Final commit on main:** unchanged from session start; this session's files are untracked/uncommitted
**Deploy target:** n/a (pipeline plumbing + vault content)

### What the human was trying to do

This is DD-024's real acceptance test: until a consumer actually draws from the pool, the pool is infrastructure serving nothing. Wire Shade of News onto the DD-024 pool (12 groups, 42 sources, real body capture) instead of its old cross-repo HZ dependency, and fix what actually starves the brief — JR's felt-review said it "reads a lot lighter than expected," and the kickoff's own pre-analysis (Finding A) found the real cause was a `[:1200]` body-slice bug, not the digest token cap the original DD card blamed.

### What shipped

**Part A — the wiring and the meat:**
1. **Body capture in the pool** (`pool_sources.py`): opt-in per-group `fetch_body`/`max_body_chars` registry flags, reusing `_http_get`. Enabled on the five groups Shade of News draws from (government, legal, tech-ai, tech-general, philosophy); Reddit stays off. A body-fetch failure never fails the item — and a live-testing surprise (CourtListener returns HTTP 202 with an empty body, no exception) led to treating a textless-but-technically-successful fetch the same way, named `empty_extract`.
2. **Shade of News reads pool files, never imports the pool.** The entire HZ subprocess/venv dependency is deleted (`run_ctransit_fetch`, `read_fresh_inbox`, `_slugify`, `load_feed_registry`, all `HZ_*` constants). New `read_pool_items()` reads `research/data/pool/<source_id>/<date>.json` directly, with a 6h freshness gate; `load_pool_sources()` reads `registry.toml` via `tomllib` (stdlib) for group/name lookup, never importing `pool_sources.py` (which needs `httpx`).
3. **The actual starvation fix**: the old `body_excerpt[:1200]` slice is gone (bodies are already bounded upstream by the pool's `max_body_chars`); `DIGEST_TOKEN_CAP` 9K→12K, `OUTPUT_TOKEN_CAP` 2500→4K. Measured live: 5,155→10,555 chars reaching the model (~2x), confirming the kickoff's own prediction that the slice was the real bottleneck and the cap raise alone is headroom.
4. **`fallback_reason=` in every log line** (`auth`/`timeout`/`parse`/`pool-stale`/`no-cards`) instead of an indistinguishable `None` — `auth` only fires on positive evidence in the CLI's own error text.

**Part B — the weekly cadence** (context held, so this shipped in the same session rather than being deferred):
5. Mon-Fri: two anchor slots (AI → `tech-ai`, Legal → `legal` — unblocked by this same rewiring, v1 had no matching source at all) + one rotating slot. Saturday: OFF, nothing written. Sunday: 5-headline edition with a synthesized "Week compound" paragraph drawing on the past week's real headline titles. **Named, unsolved gap:** the format doc's rotating/Sunday-slot domains (Political/World, design, creative/lo-fi, federal-contracting week-in-review) have no matching pool source today — the rotating slot draws from whatever non-anchor pool group has real signal, labeled honestly, never mislabeled as a domain the pool can't supply.

### Files touched

- `pipeline/pool/pool_sources.py` — `fetch_body_text()`, `_extract_body_text()`, body capture wired into `fetch_source()`
- `pipeline/pool/registry.toml` — `fetch_body`/`max_body_chars` on 5 groups
- `pipeline/pool/test_pool_sources.py` — 8 new tests
- `pipeline/news/shade_of_news.py` — full rewiring (see above); no HZ references remain (grep-confirmed)
- `pipeline/news/shade_of_news_task.md` — de-referenced the deleted dependency, documents the new pool-freshness scheduling constraint
- `pipeline/DECISIONS.md` — new **D-042**
- `research/data/pool/<source_id>/2026-08-01.json` — real body-capture output across all 5 brief-eligible groups

### Open follow-ups

- Real pool sources for Political/World, design/brand-systems, and creative/lo-fi domains, if Part B's rotating slot is meant to match the format doc literally rather than "whatever's available."
- CourtListener's body capture is structurally near-useless under the naive strip-tags extractor (SPA shell) — a headless-rendering project, not a tuning pass, if richer content is wanted from that source specifically.
- No pytest suite exists for `shade_of_news.py` itself (matches v1's precedent — verification here has always been live-run based).

### What's brittle / assumptions

- **The pool's own scheduled run and Shade of News's scheduled run now have a real ordering dependency** that didn't exist before: the pool must complete within its 6h freshness window before Shade of News fires, or the brief ships with `fallback_reason=pool-stale` for that day.
- **I overwrote today's real production brief during verification** (the scheduled task had already run this morning with the old code before this session started; the vault has no git/OneDrive history to recover from). Disclosed to JR mid-session; JR's call was to keep the new content and continue. A feedback memory (`feedback_verification_dates.md`) now flags this for future sessions — check existing file content before `--force`-testing against a real dated file.

### Hand-off note to the next instance

DD-042 Phase 2b closes the loop DD-024 was built to prove: Shade of News is now a real, non-docked consumer reading the pool's files exactly the way ALL_HEALTH (the docked consumer) will. If a future session wants Part B's rotating slot to actually mean "Political/World" or "Design" rather than "whatever's available," that's a new pool-sources decision for JR, not a code fix here — the gap is named in a large comment block right above `ANCHOR_AI_GROUP` in `shade_of_news.py`.

---

## 2026-08-01 · DD-024 Phase 3b — guard scope (repairs Phase 3's over-refusal, not a redo)

**Instance:** C-Build (Claude Code, Sonnet) — forged per the Dispatch Decree, kickoff `C Roles/Strategies/kickoffs/DD-024-CBuild-phase3b-guard-scope.md`
**Operator:** JR
**Branch:** `main` (no commit made this session — THE ROTATION: forge returns uncommitted, JR is sole committer)
**Final commit on main:** unchanged from session start; this session's files are untracked/uncommitted
**Deploy target:** n/a (pipeline plumbing)

### What the human was trying to do

Phase 3 shipped one privacy guard shared by both Class C call shapes (`--query` and `--archive`). The desk found it over-rejected real URLs after acceptance: hyphenated path slugs are word-boundary-separated, so `https://www.nih.gov/about-nih/who-we-are` and `https://www.si.edu/spotlight/my-collection` both wrongly refused — the flagship archive-a-URL mode was switched off for a URL shape that's everywhere. JR ruled: scope the guard to where caller-supplied data actually lands (the query string / fragment), not the publisher-authored path. Plus two smaller repairs: a bare "I" over-firing on legal enumerators ("Title I of the ADA"), and pinning the Class A/C registry-exclusion invariant with a real test instead of a one-off live proof from a closed session.

### What shipped

1. **Split the guard in two** (`pipeline/pool/pool_lookup.py`): `guard_query` (`--query` only, unchanged behavior on real personalised health questions) and new `guard_archive_url` (`--archive` only) — accepts host+path unconditionally, rejects a non-http(s) scheme, embedded userinfo (`user:pass@host`), or a first-person token in the URL-decoded query string/fragment. `run_archive_mode` now calls the new guard; `run_lookup` unchanged.
2. **Fixed the natural-language token list**: bare "I" is exempted only when immediately preceded by an enumerating noun (`title|section|part|chapter|article|phase|type|class|war|volume|book|appendix|schedule|exhibit`, case-insensitive) — "Title I" accepts, "I have a headache" still rejects. Confirmed "us" stays excluded (documented in a code comment per JR's ruling, so nobody re-adds it). Proper-noun over-rejection ("the Our Common Agenda UN report") is left as-is by design — no semantic classifier — with a new `hint` field on every structured refusal telling the caller how to route around it.
3. **Caught a real bug while verifying the credential check**: a `credential_in_url` rejection's `offending_token` was already redacted per spec, but the payload's own `query` field was still echoing the raw `user:pass@host` URL straight back out. Fixed with `_redact_url_credentials()`; a test now asserts the literal credential never appears anywhere in the returned payload or the log file.
4. **Pinned the Class A/C exclusion invariant** in `test_pool_sources.py` — 5 new tests against the REAL `registry.toml`, not a fixture, covering all four entry paths (default, `--all`, `--group lookup`, `--source archive-org`) plus a test that no `[[group]]` block is ever declared with `id == "lookup"`, with a full-reasoning assertion message.
5. **Mutation-tested every reject branch individually** — `guard_query`'s one branch and `guard_archive_url`'s three (scheme, userinfo, query-string/fragment) — each disabled live, `pytest` run, confirmed the expected tests fail, reverted, confirmed 37/37 green again.
6. **Live re-verification**: `--archive https://www.nih.gov/about-nih/who-we-are` — the exact URL this packet exists for — now returns a real Wayback snapshot instead of a refusal, read back off disk.

### Files touched

- `pipeline/pool/pool_lookup.py` — guard split, enumerator exemption, `hint` field, credential redaction fix
- `pipeline/pool/test_pool_lookup.py` — 12 new tests (24 total)
- `pipeline/pool/test_pool_sources.py` — 5 new tests (13 total)
- `research/data/pool/lookup/archive-org/https-www-nih-gov-about-nih-who-we-are.json` — new, live verification
- **Not touched:** `pipeline/pool/pool_sources.py`'s run logic (tests only added against it), `pipeline/pool/registry.toml`, everything else accepted in Phase 3

### Open follow-ups

- `guard_archive_url`'s query-string scan shares `_scan_personal_pronoun` with `guard_query` (so the enumerator exemption applies there too) but has no dedicated test for that specific overlap (e.g. `?section=I`) — a gap, not a defect, and not required by this packet's scope.
- DD-042 Phase 2b wiring — carried again, unchanged, fourth packet running.

### What's brittle / assumptions

- The scheme and userinfo checks in `guard_archive_url` are scoped exactly to what this packet named. A new URL-shaped privacy risk showing up later (e.g. IP-literal hosts, other schemes) is a new ruling to seek, not something to fold in quietly.

### Hand-off note to the next instance

DD-024's Class C guard now treats the path as publisher-authored (always accepted) and the query string/fragment as caller-supplied (scanned). If a future consumer reports the guard still rejecting a legitimate `--archive` URL, check first whether the personal-sounding word is in the query string (correctly rejected) or the path (should be accepted) before assuming a new bug — this is precisely the distinction Phase 3b drew.

---

## 2026-08-01 · DD-024 Phase 3 — Class C (LOOKUP): archive.org + MedlinePlus, the privacy guard

**Instance:** C-Build (Claude Code, Sonnet) — forged per the Dispatch Decree, kickoff `C Roles/Strategies/kickoffs/DD-024-CBuild-phase3.md`
**Operator:** JR
**Branch:** `main` (no commit made this session — THE ROTATION: forge returns uncommitted, JR is sole committer)
**Final commit on main:** unchanged from session start; this session's files are untracked/uncommitted
**Deploy target:** n/a (pipeline plumbing)

### What the human was trying to do

Complete DD-024's third and final class. Class A (Phases 1-2) answers "what is new since I last asked"; Class C answers "answer this specific question" — on demand, one call, an answer with a citation, deliberately NOT bent into Class A's fetch-all/daily-file shape. The acceptance criterion this phase was graded on: a privacy guard that rejects a personalised health query BEFORE any network call, because JR ruled 2026-07-26 that the doctrine applies to the query itself, not just the answer.

### What shipped

1. **`pipeline/pool/pool_lookup.py`** (new) — two lookup providers, two call shapes:
   - `archive-org`: SEARCH mode (`advancedsearch.php`, full-text query → answer + citation) and ARCHIVE-A-URL mode (`wayback/available` — the flagship: a permanent Wayback snapshot for any URL, or an honest "none exists," never an invented one).
   - `medlineplus`: NIH health-topic lookup (`wsearch.nlm.nih.gov`), the ruled WebMD replacement — title, summary, and the canonical MedlinePlus URL as citation.
   - `archived_url` best-effort auto-enrichment: any non-archive.org citation gets its own URL checked against the Availability API, hardening the citation the same way DD-041's provenance contract wants.
2. **The privacy guard** (`guard_query`) — rejects a query carrying a first-person pronoun/possessive (`I, me, my, mine, we, our`, case-insensitive, word-boundary matched) before any network call. A rejection is a structured refusal (offending token named, logged), not an error.
3. **`pipeline/pool/registry.toml`** — +2 sources, `class = "lookup"`, `group = "lookup"` (a placeholder naming no real `[[group]]` block, so Class A's `run_pool()`/`--status` scoping — unmodified — never picks these up). 42 sources total now.
4. **`pipeline/pool/test_pool_lookup.py`** (new) — 12 tests, all green: the accept/reject guard pairs, rejection-never-calls-network, honest-absence paths for both providers, archive-org's own citations not being re-archived, and an in-suite mutation-test proof (`test_guard_rejects_personalised_query_is_mutation_tested`).
5. **The mutation test, twice over**: the permanent in-suite version above, plus a literal source-level mutation this session — commented out the guard's reject branch, ran `pytest`, watched 6 tests fail, reverted, confirmed 20/20 green again.
6. **CLI**: `pool_lookup.py --provider <id> --query "..." --purpose "..."` plus `--archive <url>` for the availability mode. `--purpose` is required and logged on every call, including rejections.

### Files touched

- `pipeline/pool/pool_lookup.py` — new
- `pipeline/pool/registry.toml` — +2 lookup sources (archive-org, medlineplus)
- `pipeline/pool/test_pool_lookup.py` — new, 12 tests
- `research/data/pool/lookup/medlineplus/*.json`, `research/data/pool/lookup/archive-org/*.json` — live verification output, read back off disk
- **Not touched:** `pipeline/pool/pool_sources.py`, `pipeline/news/shade_of_news.py`, `pipeline/legal/export_manifests.py` (read-only, for provenance field shape)

### Open follow-ups

- **Class B (podcasts)** — still blocked only on JR's 7 signature-episode pins; should be a pure config add once those land.
- **DD-042 Phase 2b wiring** onto the pool — still its own separate packet, unchanged.
- **Only 2 lookup providers exist** (archive-org, medlineplus); PubMed and openFDA remain available Class-C candidates if a future question needs literature or drug/device data — additive under the same `LOOKUP_PROVIDERS` dispatch shape, not a rewrite.

### What's brittle / assumptions

- MedlinePlus's search rewards keyword terms over full natural-language questions — the DD's own example query returned 0 results live; the keyword form found the exact topic. Not a bug, but worth knowing for any future caller composing queries.
- archive.org's `advancedsearch.php` can return list-valued `title`/`description` fields for some records (Solr multi-valued fields) — defensively normalized, not observed to actually fire this session.

### Hand-off note to the next instance

DD-024 is now complete across all three classes as scoped for this cycle (Class A at scale, Class B blocked only on JR's pins, Class C shipped). The registry is genuinely one file for all three classes now — Class A and Class C sources coexist there without either's run flow bleeding into the other, proven by `--group lookup` returning `0/0` and the full 20-test suite passing clean. If Class B turns out to need real code once the podcast pins land, that's the signal worth flagging loudest — it would mean the registry shape didn't generalise a third time.

---

## 2026-08-01 · DD-024 Phase 2 — Class A at scale (JR's rosters + real groups + the live predictability proof)

**Instance:** C-Build (Claude Code, Sonnet) — forged per the Dispatch Decree, kickoff `C Roles/Strategies/kickoffs/DD-024-CBuild-phase2.md`
**Operator:** JR
**Branch:** `main` (no commit made this session — THE ROTATION: forge returns uncommitted, JR is sole committer)
**Final commit on main:** unchanged from session start; this session's files are untracked/uncommitted
**Deploy target:** n/a (pipeline plumbing)

### What the human was trying to do

Phase 1 built the skeleton on five sources; Phase 2 is "the phase that pays for it" — prove the config-only registry shape holds at real scale (JR's 8 editorial feeds + the 28-subreddit roster) with almost no code change, plus prove the missing-source test against live infrastructure instead of a fixture.

### What shipped

1. **Registry split + scaled** (`pipeline/pool/registry.toml`): the Phase-1 `tech-news` group (which held CourtListener and Federal Register — neither tech news) is gone, replaced by 12 correctly-named groups: `government`, `legal`, `tech-ai`, `tech-general`, `philosophy` (all daily) plus 7 Reddit groups (`reddit-ai`, `reddit-law`, `reddit-philosophy`, `reddit-education`, `reddit-headlines`, `reddit-gaming`, `reddit-misc`, all weekly). 40 sources total: Phase 1's 5 (courtlistener and federal-register re-grouped, techcrunch moved not duplicated) + 7 new editorial (scotusblog, aba-journal, volokh, hacker-news, sep, aeon, daily-nous) + 28 Reddit subreddits, JR's URLs used verbatim.
2. **Cadence + weekly rotation** (`pool_sources.py`): a `cadence` field (`daily`/`weekly`) on each group; a default run fetches every daily group plus exactly one weekly group chosen by ISO-week rotation (`_due_group_ids`, same day-ordinal-modulo shape as `shade_of_news.py`'s own category rotation, applied to groups/weeks instead of categories/days). `--group`/`--source`/`--all` all bypass the gate as verification aids.
3. **Generic 429 backoff** in the shared HTTP layer (`_http_get`) used by both fetch_rss and fetch_api — one retry honoring `Retry-After`/`x-ratelimit-reset`, capped at 10s so one throttled source can't stall a run. Reasons are now HTTP-status-specific (`http_error:404`, `http_error:429`, `timeout`, `connect_error`) rather than just the exception class name.
4. **`--status --no-probe`** — cached-only status read from `pool_state.json`, no live network, for use once the roster is large enough that probing every endpoint on every status call is rude.
5. **Per-group item-count summary** printed after every non-status run, so the `max_items` cap is visible, not just asserted.
6. **The live predictability proof**: deliberately broke `aba-journal`'s endpoint in the registry, ran `--all` for real — the run named it (`aba-journal:http_error:404`), wrote no output file for it, while the other 3 legal-group sources and everything else in scope still delivered. Reverted; re-ran; confirmed healthy again with real content.
7. **4 new cadence/rotation tests** added to `test_pool_sources.py` (8 total, all green) covering: exactly-one-weekly-group-due, default run skips the not-due weekly group without reporting it missing, `--all` bypasses the gate, explicit `--group` bypasses the gate.

### Files touched

- `pipeline/pool/registry.toml` — rebuilt: 12 groups, 40 sources
- `pipeline/pool/pool_sources.py` — cadence/rotation, generic 429 backoff, `--all`, `--status --no-probe`, per-group summary, HTTP-status-aware error classification
- `pipeline/pool/test_pool_sources.py` — 4 new tests (8 total)
- `research/data/pool/<source_id>/2026-08-01.json` — live output for every source that delivered this session (18 of 40 by end of session; see the Phase-2 Ack for the exact Reddit breakdown)
- **Not touched:** `pipeline/news/shade_of_news.py`, Class B/C, the sentiment-gauge layer

### Open follow-ups

- **22 of 28 Reddit sources have not yet had a live successful fetch this session** — every attempt returned `http_error:429` under this sandbox's anonymous rate limit (observed as tight as ~1 request per 20-60s window, independent of User-Agent). They are correctly registered and correctly reported missing by name every time, never silently dropped — see the Ack for the full list. Worth a real-world retry from JR's own machine/IP, which will not share this sandbox's exhausted quota.
- **Wiring DD-042 Phase 2b onto this pool** is still a separate, later packet (unchanged from Phase 1's flag).

### What's brittle / assumptions

- Reddit's anonymous RSS/Atom endpoint rate limit is observed, not documented — Reddit publishes no public SLA for it. The backoff-and-report design assumes occasional 429s are normal and treats them as a predictability-test success case (named absence), not a bug to chase.
- The two Feedburner legal feeds (aba-journal, volokh) and the plain-`http://` one (volokh) are exactly as fragile as the DD card warned — aba-journal was trivial to break for the live proof, which is itself the evidence the card wanted.

### Hand-off note to the next instance

The registry shape held: Phase 2 added 35 sources and 7 groups as a config-only edit — zero new fetch code paths, only a new `cadence` field and its rotation logic. If Phase 3 (Class C, archive.org/MedlinePlus) needs on-demand query semantics that don't fit the FEED shape, that's expected — the DD card already scopes Class C as a different call shape, not a Class A extension.

---

## 2026-07-31 · DD-024 Phase 1 — the pool's walking skeleton (Class A)

**Instance:** C-Build (Claude Code, Sonnet) — forged per the Dispatch Decree, kickoff `C Roles/Strategies/kickoffs/DD-024-CBuild-phase1.md`
**Operator:** JR
**Branch:** `main` (no commit made this session — THE ROTATION: forge returns uncommitted, JR is sole committer)
**Final commit on main:** unchanged — `995411a` was HEAD at session start and remains HEAD; this session's files are untracked/uncommitted
**Deploy target:** n/a (pipeline plumbing, no site surface touched)

### What the human was trying to do

Cycle 8's keystone DD, Phase 1 only: build the walking skeleton of the external-content source pool — Class A (FEED) plus the source registry plus the missing-source predictability test — so the two waiting consumers (DD-042 Phase 2b, ALL_HEALTH's Dispatches seam) have a real foundation to draw from instead of the old 6-category round-robin. JR's reframe: *"more direct and expected"* — predictability, not coverage.

### What shipped

1. **`pipeline/pool/registry.toml`** — the source registry, config-only. Five named sources (courtlistener, federal-register, ars-technica, techcrunch, the-verge), all in one `group = "tech-news"` with a shared `user_agent` and `max_items = 5` cap. `group` is load-bearing now so Phase 2's ~42 feeds are a config edit, not a rewrite.
2. **`pipeline/pool/pool_sources.py`** — one RSS/Atom reader (namespace-stripped, handles RSS 2.0 `<item>` and Atom `<entry>` — The Verge is Atom, the other two are RSS) and one API caller (CourtListener SEARCH API reusing `legal_fetch.load_courtlistener_token`; Federal Register documents API, no auth). `resolve_feed()` (site → feed via `<link rel="alternate">`) and `verify_feed()` (parseable + dated items) built per 1b, small, unused in the Phase-1 run path since all five endpoints were supplied direct. `--status` does a live reachability probe per source plus persisted last-success time (`pool_state.json`). Output: `research/data/pool/<source_id>/<YYYY-MM-DD>.json`, one file per source per day.
3. **`pipeline/pool/test_pool_sources.py`** — the predictability test: a disabled source is asserted present in the run's `missing` list by name with reason `disabled`, and the other sources still deliver. Plus empty-fetch and fetch-error variants (`no_items`, `error:<ExceptionType>`). Mutation-tested live during this session: silenced the disabled-source report, confirmed `test_disabled_source_is_named_missing` FAILED, reverted, confirmed it passes again.
4. **Live verification, all five sources real-fetched**, output files read back off disk (not trusted from return values) — real headlines, real URLs, real dates confirmed for each.

### Files touched

- `pipeline/pool/registry.toml` — new, the registry
- `pipeline/pool/pool_sources.py` — new, fetch layer + CLI
- `pipeline/pool/test_pool_sources.py` — new, predictability test suite
- `pipeline/pool/pool_state.json` — new, runtime last-success/reachability state (written by the live verification run)
- `research/data/pool/<source_id>/2026-07-31.json` × 5 — new, live-fetched output
- `.gitignore` — added `pipeline/pool/pool.log` and `.pytest_cache/`
- **Not touched:** `pipeline/news/shade_of_news.py`, `Diary Reports/`, anything Class B/C — all explicitly out of scope this phase

### Open follow-ups

- **Phase 2** — wire the ~30 Reddit feeds (8 groups) and Ms.G's ~12 editorial feeds using this registry shape; rewire `shade_of_news.py` onto the pool (deliberately not done this phase so the unattended chain keeps running).
- **Class B (gallery/podcasts)** — blocked on JR's 7 signature-episode URLs; separate DD-044.
- **Class C (lookup)** — Phase 3, archive.org + MedlinePlus.

### What's brittle / assumptions

- Two of Phase 2's real editorial feeds (ABA Journal, Volokh Conspiracy) are Feedburner and one is `http://` — a legacy Google service in decline. Not exercised this phase (Phase 1 is five sources only) but flagged per the kickoff as the most likely near-term missing-source-test trigger.
- CourtListener Class-A feed here is a broad recent-opinions pull (`type=o`, `order_by=dateFiled desc`, no court filter) — a different query shape than `legal_fetch_queries.py`'s targeted CAFC/SCOTUS/CADC queries. Same token, same auth loader, deliberately different query — this is a "what's new" feed, not the legal-research fetch.
- Console mojibake was observed reading UTF-8 curly-quotes back via a Windows terminal during verification — confirmed to be a display artifact only; the on-disk JSON bytes are correct UTF-8 (`’` etc.), not corrupted.

### Hand-off note to the next instance

The registry is genuinely the only place a source is named — Phase 2 should be additive TOML entries (new `[[group]]` blocks + `[[source]]` blocks referencing them), not code changes, unless a source needs a fetch `kind` this phase didn't anticipate (Reddit is still `kind = "rss"`, just needs its own group's `user_agent` set — that one line is already the intended seam). Do not touch `shade_of_news.py` until the Phase 2 rewiring DD says so explicitly.

---

## 2026-07-25 · CATCH-UP — six weeks of vault-side work that landed in this repo

> ⚠️ **This is a reconstruction, not a live handoff.** It covers 2026-06-13 → 2026-07-25, a gap where real work landed in this repo and no entry was written. Reconstructed from DD cards, `pipeline/DECISIONS.md`, and git history. Treat the *narrative* as reliable and the *per-session detail* as thinner than a real-time entry would be — that thinness is the cost of the gap and the reason it should not recur.

**Instance:** Mr.C (Claude Opus, vault-rooted Claude Code) writing on behalf of several sessions — Fable (coverage 07-16→19), C-Build ×3 forges, Mr.C
**Operator:** JR
**Branch:** `claude/dark-pivot` → merged to `main`
**Final commit on main:** `0b29b3b` (merge) — publish commit `2fe76fc`; pushed to origin 07-24
**Deploy target:** Netlify (auto-deploys on `main` push)

### Why this gap happened — the useful part of this entry

DD-033 registered the CH `handoff` skill's prompt as **ambient harness noise to ignore without narrating**. That rule is still correct for the *nudge*. But we generalised it from the nudge to the **artifact** and simply stopped writing the log. Six weeks and four DDs later, a file whose entire job is to brief the next instance was briefing it on a world that no longer existed.

**Correction, now doctrine:** *the ignore covers the prompt, never the artifact.* If a session does material work in this repo, the log gets an entry before the session ends — whether or not anything prompted it. Recorded in the vault at `_BOOTSTRAPS.md` (§A, two-session-log convention) and found by the JRD-012 audit → [[DD-038]].

### What the human was trying to do

Two things, in sequence. First, ship the legal-research corpus a real home — a browsable play space fed by a manifest seam, then a provenance discipline so the corpus could not quietly lie about where its documents came from. Second, make the vault itself honest: a full freshness audit whose deliverable was a *repeatable instrument*, not a one-time sweep.

### What shipped

1. **DD-037 — SR legal play-space + vault→manifest export seam** (07-14, JR-verified) — commits `65cd504`, `392b7a3`, `b99b1e5`, `037fbc4`, `f330ca1`; PRs #8–#11.
   - Five phases: manifest seam + reading room · regal register (token-only diff) · the play space (shelf, war-chest drawer, gallery, Horizon, tile 06) · cadence + vault-native variant.
   - **Standing rule that governs this repo:** no site surface reads vault paths directly. The exporter compiles vault markdown → validated JSON manifests; every surface renders **manifests only**.
   - **Visibility boundary (Standing Rule #6):** `visibility: Private | Public` on case/FC/digest files, defaulting Private. The exporter emits to the public manifest **only** on explicit `Public`. Missing field = Private, fail-safe.
   - SYNC SR standing chain live — 08:15 daily.
2. **DD-039 — Vault Palace room-distinct visual system** (07-12, JR-verified) — vault-side CSS, but the register it defines is what the play-space surfaces inherit.
3. **DD-042 — Shade of News standing chain** (07-18, JR-verified) — `pipeline/news/`.
   - Fetches via HZ's C-Transit machinery (subprocess), synthesises per-headline prose through headless `claude -p` on subscription, **deterministic fallback on any synthesis failure**, writes one file per day to the vault's `Diary Reports/`.
   - **Budget-exception doctrine born here:** named ceiling + deterministic fallback, subscription-first. 9K digest in / 2500 out. Phase 2b registered (direct sources, 12K/4K, weekly cadence, `fallback_reason`).
   - Both legs proven live before ship. 08:30 daily task installed. **Ran unattended 07-17 → 07-25.**
4. **DD-041 — corpus provenance strand** (P1+P2 built and merged; P3 at 2 of 12 remaining).
   - **P2 (C-Build):** SR Portal Console in `_SR-INDEX.md` — Ms.G's Concept 1 plus four desk amendments, exporter-computed counters, WARN-never-hide doctrine, privacy wall proven by a forced-failure demo. New `_SR-WAYPOINT.md` is the **one hand-edited surface**; everything else is generated.
   - **P1:** provenance contract enforced in vault Skills 4/6/7 — mandatory verified `source_url` / `pdf_path` / `origin`, **refuse-to-finish** if any is missing or placeholder. The type specimen it exists to prevent: a `<placeholder>` source_url on 21-1729 that sat stale for months.
   - **P3:** JR's origin backfill took provenance WARNs from **12 → 2**.
5. **JRD-012 fix-batch → [[DD-038]]** — doc-truth fixes across `pipeline/AGENTS.md`, `pipeline/DECISIONS.md`, READMEs, and the vault's method-and-mailbox convention.
6. **Corpus growth under the new contract** — 16 PDFs fetched; five briefs authored with full provenance (24-1458, 24-1996, 25-1254, 23-5103, 25-7008). 26-5253 **skipped** by the Skill-4 ORDER rule, which fired on its own author and was obeyed. Index 17 → 22 entries. Plus two Deep Research pieces under `research/data/MS C - Deep Research/`.

### Files touched (this repo)

- `pipeline/news/` — **new**: `shade_of_news.py`, `shade_of_news_task.md` (log is gitignored)
- `pipeline/legal/export_manifests.py`, `sync_sr.py`, `sync_sr_task.md` — exporter + cadence
- `pipeline/AGENTS.md`, `pipeline/DECISIONS.md` — D-037→D-041; Decree + ROTATION pointers
- `research/data/legal/_SR-INDEX.md` — the SR Portal Console
- `research/data/legal/_SR-WAYPOINT.md` — **new**, the one hand-edited surface
- `research/data/legal/cases/*.md` — 5 new, 12 updated with provenance
- `quick-front-end/shade-of-design-landing/sr-playspace/data/*.{js,json}` — regenerated manifests
- `CLAUDE.md`, `_commits.md`, `_decisions.md`, `.gitignore`

### Repo hygiene done in the publish commit

- Untracked `pipeline/legal/__pycache__/legal_fetch.cpython-312.pyc` — covered by `__pycache__/` but committed before that rule existed.
- Added `pipeline/news/shade_of_news.log` to `.gitignore`, matching the `sync_sr.log` precedent: **logs are local working artifacts, not publish artifacts.**

### What's brittle

- **`shade_of_news.py` depends on the HZ repo's fetcher** (`scripts/transit_fetch_feeds.py`) via subprocess. If HZ moves or its fetcher changes shape, the chain falls to deterministic fallback and keeps running — check `mode=fallback` streaks in the log. A streak usually means CLI auth, not a code fault.
- **`shade-of-design-site/` and `-normalized/` are FROZEN port-bundle artifacts — do not touch.** The true working tree is `quick-front-end/shade-of-design-landing/`. This trips up every new instance.
- The exporter is the single code path for both the scheduled export and the on-demand `SYNC SR` trigger. **Do not add a second path.**

### Open follow-ups

- **DD-041 P3:** 2 provenance WARNs remain (`24-2088`, `26-1575`, both odd-shaped). JR's hands.
- **DD-042 Phase 2b:** direct sources, 12K/4K budgets, weekly cadence, `fallback_reason` logging. Now folded into **DD-024** (external content API pool), the vault's **Cycle 8 keystone**.
- **JR is the sole committer** for this repo — the no-auto-git law is unchanged. The 07-24 commit and push were on JR's explicit authorisation.

---

## 2026-06-13 · Unite Passion v2 — bugs, league boards, comment wall, coming-soon wrap

**Instance:** Claude Code on the web (cloud container) · Sonnet 4.6, with Opus 4.7 cap at end
**Operator:** JR (Mr. C)
**Branch:** `claude/nascar-basketball-project-EG02R` → merged to `main`
**Final commit on main:** `dc5dea4` (merge) — last feature commit `3526c54`
**Deploy target:** Netlify (auto-deploys on `main` push)

### What the human was trying to do

Carry "The Pit Stop & The Paint" dashboard from working prototype to closer-to-finished:
fix two visible bugs, deepen visual identity, add real "league board" data for both sports,
and stand up a cross-device family comment wall. Then wrap both Unite Passion and Lofi
Sanctuary as coming-soon on the landing page so the site can keep iterating in semi-private.

### What shipped

1. **Bug fixes** (`df8cd98`)
   - Driver card links pointed to broken `nascar.com` paths — swapped to ESPN `statsUrl`.
   - Knicks missing from "New York Records" — ESPN nests teams in division children;
     added `flattenAllEntries` recursive helper.
2. **Panel color identity** (`df8cd98`)
   - NASCAR panel: ocean-blue tinted body. Hoops panel: ember-amber tinted body.
3. **League boards** (`cca4b67`)
   - `NascarLeaderBoard`: full last-race top-10 + season win leaders (W / Top-5 / Pts).
   - `NbaLeaderBoard`: enhanced last NY-game box + PPG/APG/RPG leaders.
   - New endpoint: `NBA_LEADERS_URL` (ESPN, no auth).
4. **Family comment wall** (`15a25e4` + activated in `1dae81e`)
   - Supabase JS via CDN. Title + body + optional author. 20-comment feed.
   - Setup SQL embedded in the JSX comment header. Credentials live in `nascar-basketball.jsx`
     as `SUPABASE_URL` / `SUPABASE_KEY` constants (publishable key — safe with RLS).
5. **Coming-soon wrap** (`3526c54`)
   - `unite-passion/nascar-basketball.html` → branded coming-soon page (dual-sport banner, pulse badge).
   - Working dashboard renamed to `nascar-basketball_dev.html` (full URL still works).
   - Landing tiles 03 (Lofi Sanctuary) and 04 (Pit/Paint) flipped to `status: "soon"`.

### Files touched (cloud-side)

- `quick-front-end/shade-of-design-landing/BACKLOG.md` — sprint items closed + follow-ups added
- `quick-front-end/shade-of-design-landing/landing.jsx` — tiles 03/04 → `"soon"`
- `quick-front-end/shade-of-design-landing/unite-passion/nascar-basketball.html` — replaced with coming-soon page
- `quick-front-end/shade-of-design-landing/unite-passion/nascar-basketball_dev.html` — moved from old `nascar-basketball.html`
- `quick-front-end/shade-of-design-landing/unite-passion/nascar-basketball.jsx` — bug fixes, leader boards, comment wall, Supabase creds
- `quick-front-end/shade-of-design-landing/unite-passion/nascar-basketball.css` — panel tints, leader-table styles, comment wall styles
- `pipeline/DECISIONS.md` — D-022 entry (visual flare + links + news) was already in place from prior session

### Open follow-ups

- **Lofi Sanctuary coming-soon page** — needs to land in the *separate* `lofi-sanctuary` repo;
  this session only hid the landing-page link.
- **Supabase JWT fallback** — current code uses the new `sb_publishable_*` format; if the JS v2
  client rejects it on first load, swap to the long `eyJ...` JWT from Settings → API.
- **Command-center MD unification** — JR plans an evening/weekend Opus session to fold this
  repo's `pipeline/`, Horizon Search `BACKLOG.md`, and Claude Design notes into one readable hub.

### What's brittle / assumptions

- **ESPN public API** has no SLA. Any of the 7 endpoints can quietly change shape or 404.
  Code uses `Promise.allSettled` and `?.` chaining so one bad endpoint doesn't take down the page,
  but if many drift at once the dashboard goes empty.
- **Supabase credentials are committed in source.** This is intentional — the publishable key
  has RLS-enforced read+insert-only policies on a single `comments` table. Do not extend that
  client to anything sensitive without revisiting auth.
- **Cloud-vs-local drift** (this session's lesson): cloud Claude pushed directly to GitHub. JR's
  local machine needs `git pull origin main` to see any of this. Going forward, this skill
  should be invoked before ending any session so the local instance has a paper trail.

### Hand-off note to the next instance

If the user (JR) returns wanting to:
- **Activate the live dashboard** publicly: flip `landing.jsx` tile 04 back to `status: "live"`,
  and either rename the coming-soon page or point its link to `nascar-basketball_dev.html`.
- **Add a new card/section** to the dashboard: work in `nascar-basketball_dev.html` and its `.jsx`.
  Coming-soon page is intentionally simple HTML/CSS, no React.
- **Unify the command center**: do not start until JR is in a fresh session with Opus on deck —
  this is the orchestral piece they specifically want a Chief of Staff for.

---
