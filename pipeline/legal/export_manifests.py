"""
C-Legal manifest exporter -- DD-037 Phase 1 (the vault->manifest seam),
extended in Phase 2 (the reading room), Phase 4 (the play space), and
Phase 5 (cadence + vault-native variant). Still one code path, one schema.

Reads research/data/legal/cases/*.md and research/data/legal/field-clerks/*.md,
parses YAML frontmatter, splits the markdown body into sections by H2 (## )
headings, and emits validated JSON manifests: cases.json, field-clerks.json,
and warchest.json.

ONE code path. No per-surface parsing anywhere else, ever -- every site
surface renders these manifests, never vault paths directly.

Phase 4 additions:
  - `source_slug` (the source file's stem, e.g. "trump_v_slaughter") is now
    on every entry. Some corpus files are named by docket number (its slug
    equals its id, a harmless redundancy); the Trump v. Cook / Trump v.
    Slaughter case files are named by a descriptive slug instead, and the
    corpus's own cross-refs use that slug ([[trump_v_cook|...]]), which the
    id-only lookup in Phase 2's renderer could never resolve. Exporting the
    slug lets the renderer alias it to the entry's canonical id.
  - `updated_at`, derived per Standing Rule #2 (missing UI-shaped field ->
    exporter derives it, corpus doesn't grow a new key): field-clerk
    frontmatter carries `sr_review_date`; case frontmatter carries
    `decision_date`. The browse-layer shelf needs one temporal field to sort
    both kinds together, so this picks whichever the doc's own frontmatter
    already has.
  - `warchest.json`: aggregates every Public field-clerk's
    `war_chest_candidates` array into named specimens (kebab name, the FC ids
    that named it, a count). No corpus file changes -- read-only aggregation
    over the same visibility-filtered set Phase 1 already established.

Phase 5 additions (DD-037 Phase 5, cadence + vault-native variant):
  - `source_url` (already on the page per Standing Rule #2 -- case frontmatter
    carries it today) is now on every manifest entry, passed through
    unchanged. Field-clerk frontmatter has no `source_url` key, so FC entries
    simply carry `null` -- the case template is the only renderer that reads
    it (FCs are internal work product, no source line). A case missing the
    field also renders `null` -- graceful absence, not a validation error.
  - `_SR-INDEX.md`: one Obsidian-side navigation note written to the corpus
    root (never the site data dir, never a site manifest), listing EVERY
    corpus doc -- Public AND Private, the boundary governs the site export
    only -- grouped Cases / Field Clerks, each a `[[wikilink]]` with docket,
    title, and its Public/Private marker. Regenerated whole-file on every
    run; never hand-edited. This is a navigation aid, not a manifest, so it
    does not share the Public-only schema-validation gate below: a sparse or
    malformed Private file still gets a best-effort line (title/docket fall
    back to the filename) rather than aborting the sync over a note nobody
    is publishing.

Phase 2 additions (DD-041 Phase 2 -- provenance strand + portal console):
  - `_SR-INDEX.md` becomes the SR PORTAL CONSOLE. Concept 1 (Tactical
    Console) locked as the template, four Peer B amendments folded in: (1)
    no inline HTML/style -- the two-column orientation layout is two
    consecutive callouts plus a `sod-portal-grid` CSS rule (DD-039's
    `sod-records.css`), never a wrapping `<div>` (Obsidian doesn't render
    callouts inside raw HTML blocks); (2) SESSION WAYPOINTS reads a tiny
    JR-owned `_SR-WAYPOINT.md` if present (hand-edited `focus`/`pending`
    frontmatter and/or a bullet list -- the ONE hand-edited surface in this
    flow) and always appends mechanical Recent Anchors (the 3
    most-recently-modified corpus docs); (3) all counters (cases by
    visibility, field clerks, warchest, WARNs) are exporter-computed static
    text -- no dataviewjs anywhere in the index, which also retires the old
    dataviewjs PDF-storage table; (4) the ledger glyph set locks in:
    visibility (🔓/🔒), origin (🌐 fetch-legal / 📥 self-split), and a 📄
    `[[pdf_path|pdf]]` wikilink when `pdf_path` exists.
  - **Provenance is cases-only.** `source_url`, `pdf_path`, `origin` are
    mandatory provenance fields on case frontmatter (DD-041); field clerks
    are internal synthesis work product with no source document of their
    own, so the Field Clerk Working Drafts section keeps its plain
    pre-Phase-2 line shape and never WARNs.
  - **Doctrine by reporting, never hiding (DD-041 pre-decision 3):** a case
    missing any of the three mandatory provenance fields still renders in
    the Substantive Case Manifests ledger, prefixed ⚠️, and is named again
    in a "Provenance WARNS" footer section with its missing field list.
    Nothing is excluded from the ledger over this -- only the site-export
    visibility gate (Standing Rule #6) excludes a doc from anything.
  - **Privacy wall as a test (DD-041 pre-decision 6):** `_assert_privacy_wall`
    scans the three serialized site-manifest JSON payloads for the literal
    keys `"pdf_path"` / `"origin"` and raises `ManifestValidationError`,
    aborting the whole export, if either vault-only field leaked onto a
    public surface. `source_url` passthrough is unaffected and unchanged.

CRITICAL RULE (DD-037 Standing Rule #6 -- visibility boundary, privacy):
  Only files with `visibility: Public` in frontmatter are emitted. A missing
  or absent visibility field means Private -- excluded, fail-safe, and this
  is NOT a validation error (most of the corpus is expected to be excluded
  this way).

Schema validation is a blocking gate, but only for files already marked
visibility: Public -- a Public file missing docket_number or a title (its H1
heading) aborts the WHOLE export with the file path and missing field named.
Never a partial or silently broken manifest.

Per DD-037 Standing Rule #2 ("upstream stays downstream-ignorant"): `id` and
`title` are not separate frontmatter fields in the corpus today, so this
exporter derives them (id <- docket_number, title <- the body's H1 heading)
rather than asking the corpus to grow UI-shaped fields. If a Public file
lacks the source data for a derivation, that IS a validation failure (see
above) -- the derivation doesn't paper over missing required data, it just
avoids inventing a new frontmatter key for something already on the page.

Phase 2 addition: content between a doc's H1 title and its first H2 heading
(a real construct in 26-1575.md's calibration blockquote) is now kept as an
unheaded lead section (heading: "") instead of being silently dropped. No
schema change -- "heading" was always a string; this just stops discarding
real content that happened to precede the first H2.

CLI:
  python pipeline/legal/export_manifests.py [--corpus-dir PATH] [--out-dir PATH]

Emits cases.json, field-clerks.json, warchest.json (+ .js siblings of all
three) under out_dir, and _SR-INDEX.md at the corpus root (vault-native,
never a site artifact).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

# parents[0]=legal, [1]=pipeline, [2]=Central Hub root
_CH_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_CORPUS_DIR = _CH_ROOT / "research" / "data" / "legal"
_DEFAULT_OUT_DIR = (
    _CH_ROOT / "quick-front-end" / "shade-of-design-landing" / "sr-playspace" / "data"
)
# Vault-native index lands at the corpus root, deliberately NOT under
# _DEFAULT_OUT_DIR -- it is never a site artifact (DD-037 Phase 5).
_SR_INDEX_FILENAME = "_SR-INDEX.md"

_FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?", re.DOTALL)
_H1_RE = re.compile(r"^#[ \t]+(.+?)[ \t]*$", re.MULTILINE)
_H2_RE = re.compile(r"^##[ \t]+(.+?)[ \t]*$", re.MULTILINE)
_WIKILINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)


class ManifestValidationError(Exception):
    """Raised on a blocking schema-validation failure for a Public file."""


def _parse_frontmatter(text: str, path: Path) -> tuple[dict, str]:
    m = _FRONTMATTER_RE.match(text)
    if not m:
        raise ManifestValidationError(f"{path}: no YAML frontmatter block found")
    body = text[m.end():]
    try:
        fm = yaml.safe_load(m.group(1))
    except yaml.YAMLError as exc:
        raise ManifestValidationError(f"{path}: frontmatter -- unparsable YAML ({exc})")
    if not isinstance(fm, dict):
        raise ManifestValidationError(f"{path}: frontmatter did not parse to a mapping")
    return fm, body


def _extract_title(body: str, path: Path) -> str:
    m = _H1_RE.search(body)
    if not m:
        raise ManifestValidationError(f"{path}: missing required field 'title' (no H1 '# ' heading found in body)")
    return m.group(1).strip()


def _split_sections(body: str) -> list[dict]:
    h1 = _H1_RE.search(body)
    rest = body[h1.end():] if h1 else body

    headings = list(_H2_RE.finditer(rest))
    sections = []

    # Preamble: content between the H1 title and the first H2 (e.g. 26-1575's
    # calibration blockquote). Phase 1 silently dropped this; Phase 2 keeps it
    # as an unheaded lead section rather than losing real corpus content.
    preamble_end = headings[0].start() if headings else len(rest)
    preamble = rest[:preamble_end].strip("\n")
    if preamble:
        sections.append({"heading": "", "content_markdown": preamble})

    for i, m in enumerate(headings):
        start = m.end()
        end = headings[i + 1].start() if i + 1 < len(headings) else len(rest)
        sections.append({
            "heading": m.group(1).strip(),
            "content_markdown": rest[start:end].strip("\n"),
        })
    return sections


def _extract_cross_refs(body: str) -> list[str]:
    refs: list[str] = []
    for m in _WIKILINK_RE.finditer(body):
        ref = m.group(1).strip()
        if ref and ref not in refs:
            refs.append(ref)
    return refs


_CATEGORY_SUFFIX_RE = re.compile(r"(?i)-category$")


def _kebab_name(raw: str) -> str:
    name = _CATEGORY_SUFFIX_RE.sub("", raw.strip())
    return name.lower()


def _iter_public(source_dir: Path):
    """Yield (path, fm, body) for every visibility: Public file in source_dir.

    Single shared scan so _export_dir and _export_warchest apply the exact
    same fail-safe visibility filter -- no second, drifting implementation.
    """
    if not source_dir.is_dir():
        return
    for path in sorted(source_dir.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        fm, body = _parse_frontmatter(text, path)
        if fm.get("visibility") != "Public":
            continue  # Private or absent -- fail-safe exclusion, not an error.
        yield path, fm, body


def _build_entry(path: Path, fm: dict, body: str) -> dict:
    docket_number = fm.get("docket_number")
    if not docket_number:
        raise ManifestValidationError(f"{path}: missing required field 'docket_number'")

    title = _extract_title(body, path)

    tags = fm.get("tags")
    if tags is None:
        tags = fm.get("area_of_law") or []

    # sr_review_date is written unquoted (2026-07-11) in FC frontmatter, so
    # YAML parses it as a date object; decision_date is written slash-style
    # ("2026/06/29") and stays a plain string. str() normalizes either shape
    # to the same manifest type without touching the corpus.
    updated_at_raw = fm.get("sr_review_date") or fm.get("decision_date")
    updated_at = str(updated_at_raw) if updated_at_raw is not None else None

    return {
        "id": str(docket_number),
        "docket_number": str(docket_number),
        "source_slug": path.stem,
        "title": title,
        "court": fm.get("court"),
        "decision_date": fm.get("decision_date"),
        "updated_at": updated_at,
        "tags": tags,
        "visibility": fm.get("visibility"),
        "source_url": fm.get("source_url"),
        "cross_refs": _extract_cross_refs(body),
        "sections": _split_sections(body),
    }


def _export_dir(source_dir: Path) -> list[dict]:
    return [_build_entry(path, fm, body) for path, fm, body in _iter_public(source_dir)]


def _export_warchest(field_clerks_dir: Path) -> list[dict]:
    buckets: dict[str, list[str]] = {}
    for path, fm, _body in _iter_public(field_clerks_dir):
        docket_number = fm.get("docket_number")
        if not docket_number:
            raise ManifestValidationError(f"{path}: missing required field 'docket_number'")
        fc_id = str(docket_number)
        for raw in fm.get("war_chest_candidates") or []:
            name = _kebab_name(str(raw))
            if not name:
                continue
            from_fcs = buckets.setdefault(name, [])
            if fc_id not in from_fcs:
                from_fcs.append(fc_id)
    return [
        {"name": name, "from_fcs": from_fcs, "count": len(from_fcs)}
        for name, from_fcs in sorted(buckets.items())
    ]


_ORIGIN_GLYPHS = {"fetch-legal": "\U0001F310", "self-split": "\U0001F4E5"}  # 🌐 / 📥

_WAYPOINT_FILENAME = "_SR-WAYPOINT.md"
_WAYPOINT_STARTER = """---
focus:
pending:
---

<!--
JR-owned hand-edited waypoint file -- the ONE hand-edited surface in the SR
Portal Console flow (DD-041 Phase 2). sync_sr.py reads this file and
renders its content into the SESSION WAYPOINTS callout of _SR-INDEX.md;
the index itself stays compiled and is never hand-edited.

Two ways to record where you left off (use either, or both):

1. Frontmatter fields:
   focus: [[cases/24-1990|Jacobson v. United States]] -- reviewing local archive changes
   pending: [[field-clerks/25-332|Field Clerk Draft -- Trump v. Slaughter]]

2. A bullet-list body (rendered verbatim into the callout):
   - **Active Focus:** [[cases/24-1990|Jacobson v. United States]]
   - **Pending Draft:** [[field-clerks/25-332|Trump v. Slaughter]]

Leave both empty (as now) and the console falls back to Recent Anchors
only -- the 3 most-recently-modified corpus docs, computed automatically
on every sync. This file is never overwritten by sync_sr.py once it
exists; only created fresh if missing.
-->
"""


def _provenance(fm: dict) -> dict:
    """Checks a case's frontmatter against DD-041's three mandatory
    provenance fields. Doctrine by reporting: a missing field never hides
    the doc from the ledger -- it's just named here so the index can WARN
    on it and the Provenance WARNS footer can list it. An `origin` value
    outside the two recognized lanes is treated as missing, same fail-safe
    posture as the visibility field elsewhere in this module.
    """
    missing: list[str] = []
    if not fm.get("source_url"):
        missing.append("source_url")
    pdf_path = fm.get("pdf_path") or None
    if not pdf_path:
        missing.append("pdf_path")
    origin = fm.get("origin")
    if origin not in _ORIGIN_GLYPHS:
        if "origin" not in missing:
            missing.append("origin")
        origin = None
    return {"missing": missing, "pdf_path": pdf_path, "origin": origin}


def _index_entry(path: Path, folder_prefix: str) -> dict:
    """Best-effort scan for the vault-native index -- lists EVERY corpus doc
    regardless of visibility, so it deliberately does NOT reuse _iter_public
    or _build_entry's Public-only validation gate. A sparse or malformed
    Private file still gets a navigation line; title/docket fall back to the
    filename stem rather than aborting the whole sync run over a note nobody
    is publishing (the blocking schema gate stays scoped to Public site
    manifests, per the module-level CRITICAL RULE).

    link_target is folder-qualified (e.g. "cases/21-1729"), not a bare
    stem: a docket-named case and its paired Field Clerk can share an exact
    filename (21-1729.md exists in both cases/ and field-clerks/ today), and
    a bare [[21-1729]] wikilink is ambiguous in Obsidian across two files
    with the same basename. The folder prefix disambiguates.

    Cases additionally carry DD-041 provenance data (`missing`, `pdf_path`,
    `origin`); field clerks don't -- provenance is a cases-only concept
    (Phase 2 scope, see module docstring).
    """
    text = path.read_text(encoding="utf-8")
    try:
        fm, body = _parse_frontmatter(text, path)
    except ManifestValidationError:
        fm, body = {}, text

    docket = fm.get("docket_number")
    docket = str(docket) if docket else path.stem

    try:
        title = _extract_title(body, path)
    except ManifestValidationError:
        title = docket

    visibility = "Public" if fm.get("visibility") == "Public" else "Private"

    entry = {
        "link_target": f"{folder_prefix}/{path.stem}",
        "docket": docket,
        "title": title,
        "visibility": visibility,
    }
    if folder_prefix == "cases":
        entry.update(_provenance(fm))
    return entry


def _index_group(source_dir: Path, folder_prefix: str) -> list[dict]:
    if not source_dir.is_dir():
        return []
    return [_index_entry(path, folder_prefix) for path in sorted(source_dir.glob("*.md"))]


def _index_lines(entries: list[dict]) -> list[str]:
    """Plain pre-Phase-2 line shape -- used for Field Clerk Working Drafts,
    which carry no provenance data (see module docstring, Phase 2 additions).
    """
    if not entries:
        return ["*(none yet)*"]
    return [
        f"- [[{e['link_target']}|{e['title']}]] -- {e['docket']} -- **{e['visibility']}**"
        for e in entries
    ]


def _case_ledger_lines(entries: list[dict]) -> list[str]:
    """DD-041 Phase 2 ledger line: visibility glyph + bold marker + wikilink
    + docket + origin glyph (only if `origin` is set) + pdf wikilink (only
    if `pdf_path` is set), prefixed ⚠️ when any mandatory field is missing.
    """
    if not entries:
        return ["*(none yet)*"]
    lines = []
    for e in entries:
        vis_glyph = "\U0001F513" if e["visibility"] == "Public" else "\U0001F512"  # 🔓 / 🔒
        warn = "⚠️ " if e["missing"] else ""
        line = f"- {warn}{vis_glyph} **{e['visibility']}** [[{e['link_target']}|{e['title']}]] `{e['docket']}`"
        if e["origin"]:
            line += f" {_ORIGIN_GLYPHS[e['origin']]} `{e['origin']}`"
        if e["pdf_path"]:
            line += f" \U0001F4C4 [[{e['pdf_path']}|pdf]]"
        lines.append(line)
    return lines


def _provenance_warns_lines(entries: list[dict]) -> list[str]:
    warns = [e for e in entries if e["missing"]]
    if not warns:
        return ["*(none -- every case carries all three provenance fields)*"]
    return [
        f"- [[{e['link_target']}|{e['title']}]] `{e['docket']}` -- missing: {', '.join(e['missing'])}"
        for e in warns
    ]


def _ledger_counts(cases_entries: list[dict], field_clerks_entries: list[dict], warchest_len: int) -> dict:
    """Every count the console prints, computed once at generation time --
    exporter-computed static text, never dataviewjs (DD-041 pre-decision 5).
    """
    public = sum(1 for e in cases_entries if e["visibility"] == "Public")
    return {
        "cases_total": len(cases_entries),
        "cases_public": public,
        "cases_private": len(cases_entries) - public,
        "field_clerks": len(field_clerks_entries),
        "warchest": warchest_len,
        "warns": sum(1 for e in cases_entries if e["missing"]),
    }


def _read_waypoint_entries(corpus_dir: Path) -> list[str]:
    """Reads the JR-owned hand-edited _SR-WAYPOINT.md (DD-041 pre-decision
    4/amendment 2) -- frontmatter `focus`/`pending` fields and/or a
    bullet-list body -- and returns rendered bullet strings. Absent, empty,
    or malformed file -> no entries; Recent Anchors always renders below
    regardless, per the data contract.

    HTML comments are stripped from the body before the bullet scan -- the
    starter file's own usage instructions are written as an HTML comment
    containing example bullet lines, which would otherwise be parsed back
    out as real waypoint entries on the very next sync.
    """
    path = corpus_dir / _WAYPOINT_FILENAME
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8")
    try:
        fm, body = _parse_frontmatter(text, path)
    except ManifestValidationError:
        fm, body = {}, text
    body = _HTML_COMMENT_RE.sub("", body)

    entries: list[str] = []
    focus = fm.get("focus")
    if focus:
        entries.append(f"**Active Focus:** {focus}")
    pending = fm.get("pending")
    if pending:
        entries.append(f"**Pending:** {pending}")

    for line in body.splitlines():
        stripped = line.strip()
        if stripped.startswith("- "):
            entries.append(stripped[2:].strip())

    return entries


def _corpus_docs(corpus_dir: Path) -> list[Path]:
    docs: list[Path] = []
    for folder in ("cases", "field-clerks"):
        d = corpus_dir / folder
        if d.is_dir():
            docs.extend(d.glob("*.md"))
    return docs


def _latest_corpus_activity(corpus_dir: Path) -> str:
    """Timestamp for the console's orientation callout, sourced from the
    corpus's own most-recent mtime rather than wall-clock now(). A
    wall-clock timestamp would make _SR-INDEX.md re-render with different
    bytes on every run regardless of whether the corpus moved, breaking the
    idempotency law (DD-037 Standing Law #8: unchanged corpus -> changed=no,
    byte-identical) -- this run's own dev-loop testing caught that the hard
    way (same-corpus back-to-back runs falsely reported changed=yes).
    """
    docs = _corpus_docs(corpus_dir)
    if not docs:
        return "unknown"
    latest = max(p.stat().st_mtime for p in docs)
    return datetime.fromtimestamp(latest, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _recent_anchors(corpus_dir: Path, n: int = 3) -> list[str]:
    """Mechanical fallback (and permanent supplement) for SESSION WAYPOINTS:
    the n most-recently-modified corpus docs across cases/ and
    field-clerks/, newest first.
    """
    candidates = sorted(_corpus_docs(corpus_dir), key=lambda p: p.stat().st_mtime, reverse=True)

    lines = []
    for path in candidates[:n]:
        folder_prefix = path.parent.name
        text = path.read_text(encoding="utf-8")
        try:
            fm, body = _parse_frontmatter(text, path)
        except ManifestValidationError:
            fm, body = {}, text
        try:
            title = _extract_title(body, path)
        except ManifestValidationError:
            title = path.stem
        modified = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).strftime("%Y-%m-%d")
        lines.append(f"Recent anchor: [[{folder_prefix}/{path.stem}|{title}]] (modified {modified})")
    return lines


# ---------------------------------------------------------------------------
# Vault floor-plan nav bar -- DD-035's canonical stop list (JR-authored).
# Rendered by the `[!nav]` callout styled in `.obsidian/snippets/sod-base.css`.
# This is a VAULT-SIDE surface only: it is emitted into `_SR-INDEX.md`, never
# into the site manifests (Standing Rule #2 / the DD-041 privacy wall -- vault
# paths must not reach a public surface).
# ---------------------------------------------------------------------------
_NAV_BAR = (
    "> [!nav] [[_Lobby|Lobby]]  | [[References/ShadingDesigns|War Room]]"
    " | [[Shade of Design/Central Hub|Gallery]] | [[_Almanac|HEALTH]]"
    " | [[_SR-INDEX|Study]]"
    " | [[Shade of Design/JR Extension/JR-STICKY_NOTES|Notepad]]"
    " | [[Shade of Design/JR Extension/Off_COS_PLANNING|DreamCatcher]]"
    " | [[COS-GlobalWorkbook.xlsm|AERIAL]]"
    " =+= [[_SR-WAYPOINT|SR]] =+= [[_General Curiosities|GC]]"
    " =+= [[_PhiloQuests|PQ]]"
)

def _render_sr_index(
    cases_entries: list[dict],
    field_clerks_entries: list[dict],
    counts: dict,
    waypoint_lines: list[str],
    recent_anchor_lines: list[str],
    sync_ts: str,
) -> str:
    """SR PORTAL CONSOLE -- DD-041 Phase 2, Concept 1 (Tactical Console)
    template + the four Peer B amendments (see module docstring). Plain
    markdown callouts + wikilinks ONLY -- no inline HTML/style, no
    dataview/dataviewjs, per standing law and the amendment set.
    """
    lines = [
        "---",
        "cssclasses:",
        "  - sod-room",
        "  - sod-records",
        "  - sod-portal-grid",
        "title: SR Portal Index",
        "---",
        "",
        # Vault floor-plan nav bar (JR, 2026-08-01). BAKED IN deliberately:
        # _SR-INDEX.md is regenerated on every sync, so a hand-added nav bar
        # is destroyed each run. Emitting it here is the only way it survives.
        # Keep in sync with the canonical bar in `_Lobby.md` -- DD-035 records
        # that bar as the standard, and its stop colours live in
        # `.obsidian/snippets/sod-base.css` (a stop with no colour rule
        # degrades silently to grey).
        _NAV_BAR,
        "",
        "> Auto-generated by `pipeline/legal/sync_sr.py` on every sync run --"
        " do not hand-edit, edits are overwritten on the next sync. Lists"
        " every corpus doc, Private and Public; the marker on each line"
        " mirrors that doc's own `visibility` frontmatter field (missing or"
        " absent means Private, fail-safe, same rule the site export uses)."
        " Cases missing a mandatory provenance field (`source_url` /"
        " `pdf_path` / `origin`) render prefixed ⚠️ and are listed"
        " in Provenance WARNS below -- doctrine by reporting, never by"
        " hiding.",
        "",
        "# ─── SR PORTAL CONSOLE ───",
        "",
        "> [!abstract] SYSTEM ORIENTATION",
        "> **Corpus State:** Vault-Verified Archive (Private Vault Active)",
        f"> **Last Corpus Activity:** `{sync_ts}` (most recently modified corpus doc)",
        f"> **Ledger:** {counts['cases_total']} cases"
        f" ({counts['cases_public']} Public / {counts['cases_private']} Private)"
        f" -- {counts['field_clerks']} field clerks"
        f" -- {counts['warchest']} war-chest specimens"
        f" -- {counts['warns']} provenance WARNs",
        "> *Any local modifications to this landing configuration will be"
        " programmatically overwritten on next repository sync.*",
        "",
        "> [!milestone] \U0001F3AF SESSION WAYPOINTS (Where You Left Off)",
    ]
    waypoint_body = waypoint_lines + recent_anchor_lines
    if not waypoint_body:
        waypoint_body = ["*(no waypoints yet)*"]
    lines.extend(f"> - {entry}" for entry in waypoint_body)
    lines.extend([
        "",
        "> [!settings] \U0001F511 VAULT PASSAGEWAYS (Surfaces)",
        "> - \U0001F310 **Live Reading Room:**"
        " [shadeofdesign.net/sr-playspace/](https://shadeofdesign.net/sr-playspace/)",
        "> - \U0001F5C3️ **The War Chest:** `ResearchForced/LegalOpinions/PDFS/`",
        "> - ✍️ **Field Clerk Station:** `research/data/legal/field-clerks/`",
        "",
        "---",
        "",
        "## ⚖️ THE LEGAL LEDGER",
        "",
        "### \U0001F4C2 Substantive Case Manifests",
        "",
    ])
    lines.extend(_case_ledger_lines(cases_entries))
    lines.append("")
    lines.append("### \U0001F58B️ Field Clerk Working Drafts")
    lines.append("")
    lines.extend(_index_lines(field_clerks_entries))
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## ⚠️ Provenance WARNS")
    lines.append("")
    lines.append("*Cases missing a mandatory provenance field -- this gap list is Phase 3's backfill input.*")
    lines.append("")
    lines.extend(_provenance_warns_lines(cases_entries))
    lines.append("")
    return "\n".join(lines)


def _ensure_waypoint_starter(corpus_dir: Path) -> None:
    """Creates the JR-owned _SR-WAYPOINT.md starter if absent. This is the
    ONE hand-edited surface in the SR Portal Console flow (DD-041 Phase 2
    amendment 2) -- the index itself stays compiled and is never
    hand-edited. Never touches an existing file.
    """
    path = corpus_dir / _WAYPOINT_FILENAME
    if not path.exists():
        path.write_text(_WAYPOINT_STARTER, encoding="utf-8")


def _write_sr_index(corpus_dir: Path, warchest_len: int) -> tuple[int, int]:
    """Writes _SR-INDEX.md to the corpus root. Returns (entry_count, warns).
    Plain markdown links ONLY -- no dataview/dataviewjs on nav, per standing
    law.
    """
    index_cases = _index_group(corpus_dir / "cases", "cases")
    index_field_clerks = _index_group(corpus_dir / "field-clerks", "field-clerks")
    counts = _ledger_counts(index_cases, index_field_clerks, warchest_len)
    waypoint_lines = _read_waypoint_entries(corpus_dir)
    recent_anchor_lines = _recent_anchors(corpus_dir)
    sync_ts = _latest_corpus_activity(corpus_dir)
    sr_index_md = _render_sr_index(
        index_cases, index_field_clerks, counts, waypoint_lines, recent_anchor_lines, sync_ts,
    )
    (corpus_dir / _SR_INDEX_FILENAME).write_text(sr_index_md, encoding="utf-8")
    _ensure_waypoint_starter(corpus_dir)
    return len(index_cases) + len(index_field_clerks), counts["warns"]


def _assert_privacy_wall(cases_json: str, fc_json: str, warchest_json: str) -> None:
    """DD-041 privacy wall (pre-decision 6): `pdf_path` and `origin` are
    vault-side-only fields (local filesystem layout + intake lane) and must
    never reach a site manifest. Cheap permanent regression guard, same
    spirit as sync_sr.py's idempotency check -- a violation aborts the
    whole export with a clear error rather than shipping a leak.
    """
    payloads = {"cases.json": cases_json, "field-clerks.json": fc_json, "warchest.json": warchest_json}
    for manifest_name, payload in payloads.items():
        for field in ("pdf_path", "origin"):
            if f'"{field}"' in payload:
                raise ManifestValidationError(
                    f"PRIVACY WALL VIOLATION: {manifest_name} contains vault-only field"
                    f" '{field}' -- aborting export (DD-041 pre-decision 6)"
                )


def run_export(corpus_dir: Path, out_dir: Path) -> dict:
    cases = _export_dir(corpus_dir / "cases")
    field_clerks = _export_dir(corpus_dir / "field-clerks")
    warchest = _export_warchest(corpus_dir / "field-clerks")

    out_dir.mkdir(parents=True, exist_ok=True)
    cases_json = json.dumps({"$schema_version": "1.0.0", "cases": cases}, indent=2, ensure_ascii=True)
    fc_json = json.dumps({"$schema_version": "1.0.0", "field_clerks": field_clerks}, indent=2, ensure_ascii=True)
    warchest_json = json.dumps({"$schema_version": "1.0.0", "warchest": warchest}, indent=2, ensure_ascii=True)

    _assert_privacy_wall(cases_json, fc_json, warchest_json)

    (out_dir / "cases.json").write_text(cases_json + "\n", encoding="utf-8")
    (out_dir / "field-clerks.json").write_text(fc_json + "\n", encoding="utf-8")
    (out_dir / "warchest.json").write_text(warchest_json + "\n", encoding="utf-8")

    # .js siblings of the same payloads, for file:// viewing (JR double-clicks
    # index.html to verify locally; browsers block fetch() on file:// but load
    # <script src> fine). Same compiled artifact, second wrapper -- never edit
    # by hand; the render route prefers fetch and falls back to these globals.
    (out_dir / "cases.js").write_text(
        "window.SOD_MANIFEST_CASES = " + cases_json + ";\n", encoding="utf-8",
    )
    (out_dir / "field-clerks.js").write_text(
        "window.SOD_MANIFEST_FIELD_CLERKS = " + fc_json + ";\n", encoding="utf-8",
    )
    (out_dir / "warchest.js").write_text(
        "window.SOD_MANIFEST_WARCHEST = " + warchest_json + ";\n", encoding="utf-8",
    )

    # Vault-native index: corpus root, never the site data dir, never a
    # site manifest (DD-037 Phase 5).
    index_entries, index_warns = _write_sr_index(corpus_dir, len(warchest))

    return {
        "cases": len(cases),
        "field_clerks": len(field_clerks),
        "warchest": len(warchest),
        "index_entries": index_entries,
        "warns": index_warns,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="DD-037 manifest exporter -- vault markdown -> validated JSON manifests (cases.json, field-clerks.json).",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--corpus-dir",
        default=None,
        help=f"Corpus root containing cases/ and field-clerks/ (default: {_DEFAULT_CORPUS_DIR})",
    )
    parser.add_argument(
        "--out-dir",
        default=None,
        help=f"Manifest output directory (default: {_DEFAULT_OUT_DIR})",
    )
    args = parser.parse_args()

    corpus_dir = Path(args.corpus_dir).resolve() if args.corpus_dir else _DEFAULT_CORPUS_DIR
    out_dir = Path(args.out_dir).resolve() if args.out_dir else _DEFAULT_OUT_DIR

    print(f"[CONFIG] corpus_dir = {corpus_dir}", file=sys.stderr)
    print(f"[CONFIG] out_dir    = {out_dir}", file=sys.stderr)

    try:
        counts = run_export(corpus_dir, out_dir)
    except ManifestValidationError as exc:
        print(f"[FATAL] {exc}", file=sys.stderr)
        sys.exit(1)

    print(f"[OK] cases.json: {counts['cases']} entries", file=sys.stderr)
    print(f"[OK] field-clerks.json: {counts['field_clerks']} entries", file=sys.stderr)
    print(f"[OK] warchest.json: {counts['warchest']} specimens", file=sys.stderr)
    print(f"[OK] written to {out_dir}", file=sys.stderr)
    print(f"[OK] {_SR_INDEX_FILENAME}: {counts['index_entries']} entries (vault-native, {corpus_dir})", file=sys.stderr)
    print(f"[OK] provenance WARNs: {counts['warns']} case(s) missing a mandatory field", file=sys.stderr)


if __name__ == "__main__":
    main()
