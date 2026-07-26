# Shade of Design LLC


## Designing a Landing Page for myself as I learn

Original idea was to just see how a search tool can make things easier than navigating an unfriendly user experience interface

To be continued as I sharpen my reason...

---

*JR's words above stand as written (2026-06-18). What follows is orientation for whoever opens this repo next — human or model.*

## What this repo actually holds

What began as a landing page is now the portfolio's structural anchor. Four things live here:

| Surface | Where | What it is |
|---|---|---|
| **The landing site** | `quick-front-end/shade-of-design-landing/` | `shadeofdesign.net`. **The true working tree.** |
| **The content pipeline** | `pipeline/` | Five agents — C-Transit · C-Phile · C-SPOTTER · C-MainLiner · C-Comms — drafting content and surfacing NAICS-matched prospects. Plus two standing chains: SYNC SR and Shade of News. |
| **The Legal Research Archive** | `research/data/legal/` | Case syntheses, Field Clerk drafts, and the SR play space that renders them. |
| **Extensions** | `unite-passion/`, `SOD MUSEUM/` | Unite Passion (Pit/Paint dashboard) and the SoD Museum. |

## Before you change anything — five rules

1. **`shade-of-design-site/` and `shade-of-design-site-normalized/` are frozen port-bundle artifacts. Do not touch them.** The live site is `quick-front-end/shade-of-design-landing/`.
2. **No site surface reads vault paths directly.** An exporter compiles source markdown into validated JSON manifests; every surface renders manifests only.
3. **Visibility is fail-safe.** Corpus files carry `visibility: Private | Public`, defaulting to Private. A missing field is treated as Private. Only JR flips a file Public, by hand.
4. **Every public-facing output reaches JR for sign-off first.** Draft-only by default; no autonomous posting.
5. **JR is the sole committer.**

## Where the rules actually live

This repo **points at doctrine; it never copies it.** The canonical homes are in JR's Chief of Staff Diary vault:

- `C Roles/THE_ROTATION.md` — how work moves: **packet → forge → Ack → verify → PR → merge**, plus nine practices. Portfolio-wide across every Claude instance. **Read it before cutting a packet.**
- `C Roles/Pyramid.md` — the org chart and the Dispatch Decree.
- `pipeline/AGENTS.md` — per-agent contracts (repo-side, authoritative for agent behaviour).
- `pipeline/SESSION-LOG.md` — **read this first if you are a new instance.** What landed, what is open, what is brittle.

## Orientation order for a new instance

`CLAUDE.md` → `pipeline/SESSION-LOG.md` (newest entry) → `MR_C_INDEX.md` → `BACKLOG.md` → `pipeline/PIPELINE.md` if you are touching the pipeline.
