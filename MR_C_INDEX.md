---
code: CENTRAL_HUB
name: Central Hub (Shade_of_design)
stage: Active build
purpose: The portfolio's structural anchor — a five-agent content + outreach pipeline (C-Transit, C-Phile, C-SPOTTER, C-MainLiner, C-Comms), the Shade of Design landing site and its extensions (Unite Passion, SoD Museum, SR play-space), and the Legal Research Archive. All public-facing output routes through JR's human-review gate.
owner: JR
collaborators: [Mr.C (Opus, vault-rooted), C-Build (Sonnet), Opus@CH, Ms.G (design rounds), Claude Design (surfacing)]
last_synced: 2026-07-25
related: [HZ, PROJECT_UNITY, SR, SOD_MUSEUM]
sub_components: [PROJECT_UNITY, SOD_MUSEUM, SR play-space]
vault_cycle: 8
---

## Why it exists

Central Hub is the portfolio's structural anchor. It pairs HZ's contract-search backend with a content arm, hosts the Shade of Design brand surface, and — since Cycle 7 — carries the **Legal Research Archive and its play space**. Every other project either feeds Central Hub or references its brand system.

**Framing (clarified 2026-06-15):** Central Hub is the conceptual umbrella. The Chief of Staff Diary vault is its *operating* view; `shadeofdesign.net` is its *brand* view.

## Current state (2026-07-25)

- **`main` @ `0b29b3b`**, working tree clean, pushed to origin. The six-week publish commit landed 2026-07-24 on JR's authorisation.
- **Vault Cycle 7 closed 2026-07-25.** This repo carried four of its five ships (DD-037, DD-041 P1/P2, DD-042, and the JRD-012 fix-batch).
- **Two standing chains run unattended from here:** SYNC SR (08:15) and Shade of News (08:30). Both healthy; Shade of News ran 07-17 → 07-25 with zero intervention.
- **Legal corpus:** 22 index entries, 5 Field Clerks, provenance contract enforced at authoring time. 2 WARNs remain (JR's hands).
- Landing site: `quick-front-end/shade-of-design-landing/` — **the true working tree.**

## ⚠️ Traps for a new instance

1. **`shade-of-design-site/` and `shade-of-design-site-normalized/` are FROZEN port-bundle artifacts. Do not touch them.** The live site is `quick-front-end/shade-of-design-landing/`. This is the most common misstep in this repo.
2. **No site surface reads vault paths directly** (DD-037 standing rule). The exporter compiles vault markdown → validated JSON manifests; surfaces render **manifests only**.
3. **Visibility is fail-safe** (DD-037 Standing Rule #6). Corpus files carry `visibility: Private | Public`, defaulting Private; a missing field is treated as Private. **Only JR flips a file Public, by hand.**
4. **JR is the sole committer.** The no-auto-git law is unchanged and load-bearing.
5. **One code path for the exporter** — the scheduled export and the on-demand `SYNC SR` trigger are two invocations of the same script. Do not add a second.

## Next 3 moves

1. **DD-041 P3 close** — 2 provenance WARNs (`24-2088`, `26-1575`, both odd-shaped). JR's hands.
2. **DD-024 (vault Cycle 8 keystone)** — external content API pool. This repo is its **first consumer**: DD-042 Phase 2b's "direct sources" is precisely the pool's purpose. Reframed DoD — **predictability, not coverage**.
3. **Keep SESSION-LOG current.** It went six weeks stale to 2026-06-13; a catch-up entry landed 07-25. *The ignore covers the prompt, never the artifact.*

## Cross-project hooks

- **Pulls from HZ:** contract opportunities + NAICS data → C-SPOTTER / C-MainLiner. **Also a live runtime dependency** — Shade of News shells out to HZ's `scripts/transit_fetch_feeds.py`.
- **Hosts PROJECT_UNITY** (Unite Passion) and **SOD_MUSEUM** as extension surfaces.
- **Hosts the SR corpus + play space** — `research/data/legal/`.
- **Shares brand language** with ALL_HEALTH's evergreen palette. ⚠️ **A language reference, not a structural dependency.** ALL_HEALTH is a **docked** project (JR_DD013) and deliberately does not depend on Central Hub — its own index dropped `CENTRAL_HUB` from `related:` on 2026-07-25 and the vault agrees. **Do not create that dependency.**

## Mr. C notes

- **This is the keystone repo.** Portfolio-structure decisions land here first.
- **Doctrine lives in the vault; this repo points.** `CLAUDE.md` and `pipeline/AGENTS.md` carry one-line pointers to `C Roles/Pyramid.md` (Dispatch Decree) and `C Roles/THE_ROTATION.md` (packet → forge → Ack → verify → PR → merge, portfolio-wide). **Never copy doctrine here** — the duplicated-doctrine lesson, DD-038.
- **Stale-index history, recorded so it is not repeated:** this file sat at `last_synced: 2026-06-02` until 2026-07-25, describing an "18 dirty files" Unity-merge state that had shipped weeks earlier. It was a carrier teaching the next reader something false — the exact failure DD-038 was run to find. Refresh on any stage change, convention shift, or cycle close.
