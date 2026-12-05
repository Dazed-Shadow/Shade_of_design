"""
cos_portal.py -- local resolver for the COS Drive portal (two-machine setup).

Secrets moved out of the vault into the Google Drive portal so the vault can
live in git on more than one machine. This repo can't import the vault's
scripts/cos_paths.py, so it carries this small resolver with the same rules:

  1. env COS_PORTAL, if set
  2. else walk up from this file to the folder holding cos.portal.json and
     read its "portal" value

Used by legal_fetch.py, legal_fetch_queries.py and pipeline/pool/pool_sources.py.
Resolving a path never touches the network; a missing portal only surfaces
when the caller reads the file, and then with a clear message.

ASCII-only source per cycle-3 DD-005 encoding calibration. Stdlib only.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

POINTER_NAME = "cos.portal.json"
PORTAL_ENV = "COS_PORTAL"


def portal_root() -> Path:
    env = os.environ.get(PORTAL_ENV, "").strip()
    if env:
        return Path(env)
    for folder in Path(__file__).resolve().parents:
        pointer = folder / POINTER_NAME
        if pointer.is_file():
            try:
                return Path(json.loads(pointer.read_text(encoding="utf-8-sig"))["portal"])
            except (OSError, ValueError, KeyError) as exc:
                raise RuntimeError(f"Could not read 'portal' from {pointer}: {exc}") from exc
    raise RuntimeError(
        f"{POINTER_NAME} not found above {Path(__file__).resolve().parent} "
        f"and env {PORTAL_ENV} is not set."
    )


def secrets_file(name: str = "keys.txt") -> Path:
    """Path to <portal>/secrets/<name>. Fails loudly if the portal is unreachable."""
    portal = portal_root()
    if not portal.is_dir():
        raise RuntimeError(
            f"COS portal not reachable: {portal}. Is Google Drive for desktop running, "
            f"with COS-Portal set to 'Available offline'? (Override with env {PORTAL_ENV}.)"
        )
    return portal / "secrets" / name
