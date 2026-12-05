# POOL — Windows scheduled task (DD-024)

Mr.C authors this file; Mr.C does NOT run the `/create` line. **JR runs it by
his own hand** — system settings are his, same reasoning as SYNC SR
(`pipeline/legal/sync_sr_task.md`), SHADE OF NEWS (`pipeline/news/shade_of_news_task.md`),
and the gallery publish gate (DD-037 Phase 4).

The scheduled task and the on-demand trigger both run the exact same command:

```
python pipeline/pool/pool_sources.py
```

No flags. A bare run fetches **every daily group plus exactly one weekly group**,
chosen by ISO-week rotation. `--all`, `--group`, and `--source` bypass that
rotation gate and are **verification aids only — the scheduled task never passes
them.** One entry point, no forked behavior.

## Why 08:00

This task is the **head of the morning chain**, and the chain now has a real
ordering dependency that did not exist before DD-024 Phase 2b:

| Time | Task | Depends on |
|---|---|---|
| **08:00** | **POOL** ← this task | nothing |
| 08:15 | SYNC SR | nothing |
| 08:30 | SHADE OF NEWS | **the pool's files, ≤6h old** |

`shade_of_news.py` counts a pool source as data for today only if its file
exists **and** its `fetched_utc` is within 6 hours. An 08:00 start clears that
window with 30 minutes to spare. If the pool has not run, the brief still ships
— with `fallback_reason=pool-stale` and an empty Outside section. Real, honest,
and visibly degraded rather than silently wrong (DD-014's law).

**Do not move this later than 08:15.** Body capture (below) makes this run
longer than a plain feed sweep, and the margin in front of 08:30 is the whole
point of the slot.

## Create (run once, JR's hand)

**Run this from `cmd.exe` (Command Prompt), NOT PowerShell** — the `\"` escaping
is cmd-style and PowerShell mangles it (the lesson JR hit installing SYNC SR,
2026-07-14):

```
schtasks /create /tn "POOL" /tr "\"C:\Users\theri\AppData\Local\Microsoft\WindowsApps\PythonSoftwareFoundation.Python.3.12_qbz5n2kfra8p0\python.exe\" \"C:\Users\theri\Chief of Staff Diary\Terminal\Central Hub\pipeline\pool\pool_sources.py\"" /sc daily /st 08:00 /f
```

If PowerShell is what's open, prefix with the stop-parsing token so PowerShell
passes it through untouched:

```
schtasks --% /create /tn "POOL" /tr "\"C:\Users\theri\AppData\Local\Microsoft\WindowsApps\PythonSoftwareFoundation.Python.3.12_qbz5n2kfra8p0\python.exe\" \"C:\Users\theri\Chief of Staff Diary\Terminal\Central Hub\pipeline\pool\pool_sources.py\"" /sc daily /st 08:00 /f
```

- `/tn "POOL"` — task name, matching the `SYNC SR` / `SHADE OF NEWS` /
  `CAMP PACK` skill-trigger naming pattern.
- `/tr` — absolute path to this machine's real `python.exe` (not the
  WindowsApps alias stub), absolute path to `pool_sources.py`. The script
  resolves registry, state, log, and data paths from `Path(__file__).resolve()`,
  never from the working directory, so the task's start-in folder does not matter.
- `/sc daily /st 08:00` — once a day, **8:00 AM local**. This is the cadence
  ceiling; do not schedule more often than daily. Weekly groups (all seven
  Reddit groups) rotate *within* this daily run — one per ISO week — so a more
  frequent schedule buys nothing and costs rate limits.
- `/f` — overwrite without prompting if the task already exists. Safe to re-run;
  registration is idempotent.

## ⚠ This task has a dependency SHADE OF NEWS deliberately does not

`pool_sources.py` **imports `httpx`** (third-party). `shade_of_news.py` is
deliberately stdlib-only so it can never break this way.

Verified 2026-08-01: the interpreter in the create line above has **httpx
0.28.1** installed, so the task will run. But note the asymmetry, because it is
the failure mode to recognise:

> **If httpx is ever removed from that interpreter, the POOL task dies and the
> brief keeps running.** You would not see an error in the brief — you would see
> `fallback_reason=pool-stale` every morning and an empty Outside section. The
> log line in `pipeline/pool/pool.log` is where the real reason lives.

A string of `pool-stale` days means **check this task first**, not the brief.

## Body capture makes this run longer than a feed sweep

Five groups (`government`, `legal`, `tech-ai`, `tech-general`, `philosophy`)
carry `fetch_body = true`, so the run fetches each item's *article page* in
addition to its feed — roughly 5 items × ~11 sources of extra HTTP, plus the
weekly Reddit group's plain feed reads. A body fetch that fails does **not**
fail its item: the item is kept, `body` is left empty, and the reason is named
in the log. Same doctrine as a dead feed — the trace is the product working.

Reddit groups have `fetch_body` **off** by design: Reddit already rate-limits
hard (22 of 28 throttled in live testing), and the brief does not draw cards
from Reddit groups.

## Missed-run behavior

Task Scheduler is local-machine only. If the computer is off or asleep at 08:00,
that day's run is **silently missed** — no catch-up by default. Consequence:
SHADE OF NEWS at 08:30 will find no fresh pool files and ship
`fallback_reason=pool-stale`.

The pool itself recovers cleanly — `filed_after` derives from its own state, so
skipped results are **not lost**; they reappear on the next run.

Optional belt: Task Scheduler GUI → task Properties → Settings → tick *"Run task
as soon as possible after a scheduled start is missed."* The `schtasks` CLI
cannot set that flag; GUI only.

## Delete (JR's hand, if the task needs to come out)

```
schtasks /delete /tn "POOL" /f
```

## Verifying the installed task

A one-shot proof without waiting for 8:00 AM:

```
schtasks /run /tn "POOL"
```

Then:
1. Check `pipeline/pool/pool.log` for a new run block — per-source `OK` / named
   failure reasons.
2. Confirm `research/data/pool/<source_id>/<today>.json` files exist and carry
   real `items` with non-empty `body` on the five body-capture groups.
3. Confirm `git status` shows **no commits** — this task writes data files and
   its own log, and never touches git.

## Notes

- **No auto-git, ever.** JR is the sole committer (Dispatch Decree).
- **Open decision — repo churn.** This task writes one JSON file per source per
  day into `research/data/pool/`, which is currently **tracked**. At ~40 sources
  that is ~40 new files a day, with article bodies. Left as-is the repo
  accumulates roughly 15k files a year and `git status` is never clean.
  **JR's call, and it should be made before this task has run for long:** keep
  it as a tracked archive (it *is* an archive, and DD-041's provenance culture
  argues for it), or add `research/data/pool/` to `.gitignore` and treat pool
  output as regenerable cache. **Not decided; flagged deliberately.**
- **Class C (`pool_lookup.py`) is NOT part of this task.** Lookup is on demand,
  has no cadence, and writes no dated file. It is never scheduled.
