# SYNC SR -- Windows scheduled task (DD-037 Phase 5)

C-Build authors this file; C-Build does NOT run the `/create` line. JR runs
it by his own hand -- system settings are his, same reasoning as the
gallery publish gate (DD-037 Phase 4).

The scheduled task and the on-demand "SYNC SR" trigger both run the exact
same command:

```
python pipeline/legal/sync_sr.py
```

There is no second code path. `sync_sr.py` calls
`export_manifests.run_export()` once, prints a one-line result, appends it
to `pipeline/legal/sync_sr.log`, and never touches git. Daily is a
**ceiling**, not a target -- the corpus moves at JR's curation speed, not
faster.

## Create (run once, JR's hand)

**Run this from `cmd.exe` (Command Prompt), NOT PowerShell** -- the `\"`
escaping below is cmd-style and PowerShell mangles it (this is the error
JR hit on the first install attempt, 2026-07-14):

```
schtasks /create /tn "SYNC SR" /tr "\"C:\Users\theri\AppData\Local\Microsoft\WindowsApps\PythonSoftwareFoundation.Python.3.12_qbz5n2kfra8p0\python.exe\" \"C:\Users\theri\Chief of Staff Diary\Terminal\Central Hub\pipeline\legal\sync_sr.py\"" /sc daily /st 08:15 /f
```

If PowerShell is what's open, prefix the same line with the stop-parsing
token so PowerShell passes it through untouched:

```
schtasks --% /create /tn "SYNC SR" /tr "\"C:\Users\theri\AppData\Local\Microsoft\WindowsApps\PythonSoftwareFoundation.Python.3.12_qbz5n2kfra8p0\python.exe\" \"C:\Users\theri\Chief of Staff Diary\Terminal\Central Hub\pipeline\legal\sync_sr.py\"" /sc daily /st 08:15 /f
```

**Missed-run behavior (the 03:15 -> 08:15 change, JR's call, ratified):**
Task Scheduler is local-machine only. If the computer is off or asleep at
the trigger time, that day's run is silently MISSED -- no catch-up by
default, nothing cloud-side. 08:15 (a typically-awake hour) is therefore
the better slot. A missed day is harmless anyway: the next run is
idempotent over whatever the corpus holds (`changed=no` on a quiet day),
and the on-demand SYNC SR trigger covers any urgency. Optional belt: in
Task Scheduler's GUI (task Properties -> Settings), tick "Run task as soon
as possible after a scheduled start is missed" -- the schtasks CLI cannot
set that flag, GUI only.

- `/tn "SYNC SR"` -- task name, matches the ratified skill-trigger name.
- `/tr` -- the exact command: absolute path to `python.exe`, absolute path
  to `sync_sr.py`. Both `export_manifests.py` and `sync_sr.py` resolve the
  corpus + output directories from `Path(__file__).resolve()`, not from the
  current working directory, so the task's working directory (whatever
  Task Scheduler defaults to) does not matter.
- `/sc daily /st 08:15` -- once a day, 8:15 AM local time (a
  typically-awake hour; see the missed-run note above -- an off machine
  means a silently skipped day, so a quiet-but-awake slot beats a quieter
  hour the machine sleeps through). This is the cadence ceiling -- do not
  schedule more often than daily.
- `/f` -- overwrite without prompting if a task of this name already
  exists (safe to re-run this line; idempotent registration).

## Delete (JR's hand, if the task needs to come out)

```
schtasks /delete /tn "SYNC SR" /f
```

## Verifying the installed task

After JR runs the create line, a one-shot proof without waiting for
8:15 AM:

```
schtasks /run /tn "SYNC SR"
```

Then check `pipeline/legal/sync_sr.log` for a new line and confirm
`git status` in `Terminal/Central Hub/` shows no staged or committed
changes -- the run only touches the working tree.

## Counting semantics (DD-041 Phase 2)

The log line (and the SR Portal Console's own Ledger line) prints several
counts that are easy to conflate:

- **`cases=`** counts only Public, site-exported cases -- the same
  visibility-boundary-filtered set `cases.json` carries (Standing Rule #6).
  This is the number that moves when JR flips a case's `visibility`
  frontmatter field, or when a wholly new case file lands with
  `visibility: Public` already set.
- **`index_entries=`** counts ALL corpus docs, Private and Public alike --
  cases + field clerks (12 + 5 = 17 as of this writing). This number moves
  only when a doc is added to or removed from `cases/` or `field-clerks/`.
  It does **not** move when an existing doc's `visibility` field changes.
- **`warns=`** counts cases missing one or more of the three DD-041
  mandatory provenance fields (`source_url`, `pdf_path`, `origin`) --
  cases-only, Private and Public alike (provenance doctrine isn't gated by
  the site-export boundary). See `export_manifests.py`'s Phase 2 docstring
  section for the full contract.

**A frozen `index_entries=` while `cases=` moves is a visibility flip, not
new content.** If a sync's log line shows `index_entries` unchanged from
the prior run but `cases` up or down by one, read that as "a doc's
`visibility` frontmatter changed," not "a corpus doc appeared or
vanished" -- the two counters are answering different questions
(what's public-facing vs. what exists at all) and are expected to diverge.

## Notes

- The `python.exe` path above is this machine's real interpreter path
  (`sys.executable`), not the `WindowsApps\python.exe` alias stub --
  verified directly runnable, not just PATH-resolvable, so Task Scheduler
  (which does not inherit an interactive shell's PATH resolution the same
  way) launches it reliably. If Python is ever reinstalled or the venv
  changes, re-resolve via `python -c "import sys; print(sys.executable)"`
  and update both this file and the installed task (`/create` with `/f`
  again is sufficient -- no need to `/delete` first).
- No auto-git, ever. This task only regenerates manifests + the
  vault-native index in the working tree. JR's commit + merge to main is
  the publish step.
