"""Where the skill keeps things. Standard library only.

The skill folder holds only what came from upstream PulsarFW, so it can be shared as is.
Everything learned from a user's own server (the local profile) lives OUTSIDE it:

  $PULSAR_SKILL_LOCAL, if set
  otherwise ~/.claude/pulsar-framework-local/

  profile.json      which server folder(s) were read, and when
  api-index.md      the server's components and methods (overlay over the upstream index)
  api-names.json    the same, machine-readable, plus callbacks/events/items/jobs
  names-index.md    the server's callbacks, events, items and jobs
  differences.md    how the server differs from upstream PulsarFW (read this first)
"""
from __future__ import annotations

import os
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
REFERENCES = SKILL_DIR / "references"
BASE_NAMES = REFERENCES / "api-names.json"
UPSTREAM_FILES = REFERENCES / "upstream-files.json"


def local_dir() -> Path:
    env = os.environ.get("PULSAR_SKILL_LOCAL")
    if env:
        return Path(env).expanduser().resolve()
    return Path.home() / ".claude" / "pulsar-framework-local"


def local_names() -> Path:
    return local_dir() / "api-names.json"


def profile_path() -> Path:
    return local_dir() / "profile.json"
