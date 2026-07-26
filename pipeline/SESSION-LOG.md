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
