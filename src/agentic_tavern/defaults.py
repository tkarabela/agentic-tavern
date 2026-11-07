"""The cards and players that ship with the program (``default/``), copied into a new data folder.

Seeding happens once: a ``cards/`` or ``players/`` folder that already exists, even an empty one, is the user's, so
cards and players they deleted stay deleted.
"""

import shutil
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .settings import Paths


def seed(paths: Paths) -> list[str]:
    """Copy ``default/cards`` and ``default/players`` into the data folders that do not exist yet; what was seeded."""
    seeded = []
    for name, target in (("cards", paths.cards), ("players", paths.players)):
        source = paths.defaults / name
        if source.is_dir() and not target.exists():
            shutil.copytree(source, target)
            seeded.append(name)
    return seeded
