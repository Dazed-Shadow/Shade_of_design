# SHADE OF NEWS -- Windows scheduled task (DD-042)

C-Build authors this file; C-Build does NOT run the `/create` line. JR runs
it by his own hand -- system settings are his, same reasoning as the
gallery publish gate (DD-037 Phase 4) and SYNC SR's own task (`sync_sr_task.md`).

The scheduled task and the on-demand "SHADE OF NEWS" trigger both run the
exact same command:

```
python pipeline/news/shade_of_news.py
```

There is no second code path. `shade_of_news.py` reads the DD-024 pool's
own output files off disk (`research/data/pool/<source_id>/<date>.json`,
one file per source per day, written separately by
`pipeline/pool/pool_sources.py`'s own scheduled run) -- it never shells
out to another repo and never makes a network call itself. It assembles
the digest, invokes headless `claude -p` for synthesis (falling back to
a deterministic headline-only brief on any synthesis failure), writes
one file to `Diary Reports/`, appends one line to
`pipeline/news/shade_of_news.log`, and never touches git. Idempotent
per day: if today's brief already exists, the run logs "skipped" and
exits 0 without re-reading.

**This script's own freshness requirement:** it only counts a pool
source's file as data for today if it exists AND its `fetched_utc` is
within 6 hours of now -- so the pool's own scheduled run (see
`pipeline/pool/pool_sources.py`) needs to have run for today BEFORE this
task fires, or the brief ships with `fallback_reason=pool-stale` (still
a real brief, per DD-014's law -- just an empty Outside section that
day). Schedule the pool's own run early enough to clear that window.

## Create (run once, JR's hand)

**Run this from `cmd.exe` (Command Prompt), NOT PowerShell** -- the `\"`
escaping below is cmd-style and PowerShell mangles it (the same lesson
JR hit installing SYNC SR, 2026-07-14):

```
schtasks /create /tn "SHADE OF NEWS" /tr "\"C:\Users\theri\AppData\Local\Microsoft\WindowsApps\PythonSoftwareFoundation.Python.3.12_qbz5n2kfra8p0\python.exe\" \"C:\Users\theri\Chief of Staff Diary\Terminal\Central Hub\pipeline\news\shade_of_news.py\"" /sc daily /st 08:30 /f
```

If PowerShell is what's open, prefix the same line with the stop-parsing
token so PowerShell passes it through untouched:

```
schtasks --% /create /tn "SHADE OF NEWS" /tr "\"C:\Users\theri\AppData\Local\Microsoft\WindowsApps\PythonSoftwareFoundation.Python.3.12_qbz5n2kfra8p0\python.exe\" \"C:\Users\theri\Chief of Staff Diary\Terminal\Central Hub\pipeline\news\shade_of_news.py\"" /sc daily /st 08:30 /f
```

**Missed-run behavior:** same as SYNC SR -- Task Scheduler is
local-machine only. If the computer is off or asleep at 08:30, that day's
run is silently MISSED -- no catch-up by default. A missed day is
harmless: the next run is idempotent (today's file doesn't exist yet, so
it just runs normally), and the on-demand trigger covers any urgency.
Optional belt: in Task Scheduler's GUI (task Properties -> Settings),
tick "Run task as soon as possible after a scheduled start is missed" --
the schtasks CLI cannot set that flag, GUI only.

- `/tn "SHADE OF NEWS"` -- task name, matches the skill-trigger name
  pattern established by `SYNC SR`.
- `/tr` -- the exact command: absolute path to `python.exe` (this
  machine's real interpreter, not the WindowsApps alias stub -- verified
  directly runnable), absolute path to `shade_of_news.py`. The script
  resolves the vault root, Central Hub root, and the pool's registry/data
  paths from `Path(__file__).resolve()`, not from the current working
  directory, so the task's working directory does not matter.
- `/sc daily /st 08:30` -- once a day, **8:30 AM local**, 15 minutes
  after SYNC SR's 08:15 slot so the Inside section reads freshly-synced
  SR state (DD-042 pre-decision 5). This is the cadence ceiling -- do not
  schedule more often than daily.
- `/f` -- overwrite without prompting if a task of this name already
  exists (safe to re-run this line; idempotent registration).

## Delete (JR's hand, if the task needs to come out)

```
schtasks /delete /tn "SHADE OF NEWS" /f
```

## Verifying the installed task

After JR runs the create line, a one-shot proof without waiting for
8:30 AM:

```
schtasks /run /tn "SHADE OF NEWS"
```

Then check `pipeline/news/shade_of_news.log` for a new line, confirm
`Diary Reports/shade-of-news-<today>.md` exists with real headlines (not
placeholders), and confirm `git status` in `Terminal/Central Hub/` shows
no staged or committed changes -- the run only reads
`research/data/pool/` (written by the pool's own separate scheduled run)
and writes to the vault's `Diary Reports/`; it never touches this repo's
tracked working tree.

## Silent-skip-when-off

If JR wants the brief OFF for a stretch (travel, vacation coverage,
etc.) without deleting the task: the idempotency check means a brief
never regenerates for a day whose file already exists, but it does
**not** silently no-op on an "off" day the way SYNC SR's corpus-driven
cadence does -- Shade of News will still fetch and write for any day
without a file. To actually silence it, delete the task (above) and
recreate when ready; there is no separate "paused" flag by design, per
pre-decision 1's one-entry-point rule (no forked behavior).

## Notes

- **No cross-project dependency (DD-024 Phase 2b rewiring).** `shade_of_news.py`
  reads `research/data/pool/<source_id>/<date>.json` off disk and never
  imports `pipeline/pool/pool_sources.py` (which needs `httpx`, a
  third-party dependency system Python running this task does not have).
  It reads `pipeline/pool/registry.toml` directly via `tomllib` (stdlib)
  to learn each source's group. This script stays 100% stdlib-only --
  verified each rewiring session by running it under a fresh venv with no
  `httpx` installed. **The pool's own scheduled run is a separate task**
  (see `pipeline/pool/` docs) and must run before this one fires, or the
  brief ships with `fallback_reason=pool-stale` for that day.
- **Synthesis depends on live Claude Code CLI auth.** `claude -p` runs
  under whatever account is logged into Claude Code on this machine. If
  that session's OAuth is stale/revoked when Task Scheduler fires (a real
  risk headless/unattended -- confirmed during this DD's own verification
  run, see the DD-042 Return), synthesis fails and the deterministic
  fallback ships instead: real headlines and real Inside state, no
  synthesized "why it matters" or "what to notice" line. The brief still
  ships either way (DD-014's law), but a string of fallback-only days is
  a signal the CLI auth needs refreshing, not a script bug.
- No auto-git, ever. This task only writes `Diary Reports/shade-of-news-<date>.md`
  and its own log. JR's own vault sync/commit habits are unaffected;
  there is no CH-repo commit step here at all (unlike SYNC SR, this
  script never wrote to a repo's tracked working tree in the first
  place).
