---
kanban-plugin: list
last_synced: 2026-07-25
---

## Inbox

- [ ] Run one Pitt/Paint design iteration on a single landing-page surface end-to-end, to test the workflow before scaling it.
- [ ] Decide on HZ ↔ Central Hub stale-data path (accept stale during HZ pause, or run read-only HZ batches).
- [ ] Landing page 375px overflow — pre-existing, flagged at DD-037 Phase 4 closeout. Small pass.
- [ ] SoD Museum Phase 1.5 (sensory pass) — vault DD-036, scheduled for vault Cycle 9.
- [ ] Judge dossiers — vault DD-043 (reserved, no card yet). One more manifest on the DD-037 seam; if it needs exporter rework beyond adding a manifest type, that is a seam defect, not a dossier property.


## Next

- [ ] **DD-041 P3 close** — 2 provenance WARNs remain (`24-2088`, `26-1575`, both odd-shaped). JR's hands.
- [ ] **DD-042 Phase 2b** — direct sources into the search, digest 9K→12K / output 2500→4K, weekly cadence system, `fallback_reason=` in the log line. **Now folded into vault DD-024** (external content API pool), Cycle 8's keystone — this repo is its first consumer.
- [ ] Keep `pipeline/SESSION-LOG.md` current per session. It went six weeks stale to 2026-06-13; catch-up entry landed 2026-07-25.


## In Progress



## Review



## Done

- [x] Commit and ship the in-flight changes from the Unity merge so the working tree is clean. — **done 2026-07-24**, publish commit `2fe76fc`, merged `0b29b3b`, pushed to origin.
- [x] Ensure the human-review gate (C-Comms → JR) is still the only path to any public surface. — **holds.** No autonomous posting; JR remains sole committer.
- [x] **DD-037** SR legal play-space + vault→manifest export seam — shipped 2026-07-14, JR-verified. Five phases; SYNC SR chain live 08:15.
- [x] **DD-042** Shade of News standing chain — shipped 2026-07-18, JR-verified. 08:30 daily; ran unattended 07-17 → 07-25.
- [x] **DD-041 P1+P2** — provenance contract in the vault skills; SR Portal Console in `_SR-INDEX.md`; `_SR-WAYPOINT.md` as the one hand-edited surface.
- [x] **JRD-012 fix-batch** (vault DD-038) — doc-truth fixes across `pipeline/AGENTS.md`, `DECISIONS.md`, READMEs, method-and-mailbox.
- [x] Repo hygiene — untracked a committed `.pyc`; gitignored `shade_of_news.log` per the `sync_sr.log` precedent.

*Carried but not closed:* "Confirm Unity's surface area is documented in `pipeline/PLATFORMS.md`" — dropped from Next as stale framing. Unity's status is settled (extension, not peer, since 2026-06-01) and recorded in `MR_C_INDEX.md`. Re-add if a real doc gap surfaces.




%% kanban:settings
```
{"kanban-plugin":"table","show-checkboxes":true,"full-list-lane-width":true,"move-tags":true}
```
%%
