"""Which engine is running: its version and, in a source checkout, its commit.

Each turn's trace file records this (``storage.traces``), so a saved game says what played it without a note kept
somewhere else, and a game played across two engines shows where the boundary is.
"""

import functools
import subprocess
from importlib import metadata
from pathlib import Path
from typing import TypedDict

_PACKAGE = Path(__file__).resolve().parent
_GIT_TIMEOUT_S = 5


class EngineInfo(TypedDict):
    version: str
    commit: str  # the full hash; "" when the engine does not run from its own git checkout
    dirty: bool  # tracked files differ from the commit


def _git(*args: str) -> str | None:
    try:
        done = subprocess.run(  # noqa: S603 - fixed arguments, no shell
            ["git", *args],  # noqa: S607 - git from the PATH, as the developer's own shell would find it
            cwd=_PACKAGE,
            capture_output=True,
            text=True,
            timeout=_GIT_TIMEOUT_S,
            check=False,
        )
    except OSError, subprocess.SubprocessError:  # no git, or it hangs
        return None
    return done.stdout.strip() if done.returncode == 0 else None


@functools.cache
def engine() -> EngineInfo:
    """The running engine, read once per process (a checkout changed while the server runs is not seen)."""
    try:
        version = metadata.version("agentic-tavern")
    except metadata.PackageNotFoundError:
        version = ""
    top = _git("rev-parse", "--show-toplevel")
    # an installed copy that merely sits inside some other repository is not that repository's commit
    if top is None or (Path(top) / "src" / "agentic_tavern").resolve() != _PACKAGE:
        return {"version": version, "commit": "", "dirty": False}
    commit = _git("rev-parse", "HEAD") or ""
    dirty = bool(_git("status", "--porcelain", "--untracked-files=no"))
    return {"version": version, "commit": commit, "dirty": dirty}
