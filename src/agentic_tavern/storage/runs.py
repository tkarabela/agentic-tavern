"""Ingestion runs.

runs/<run_id>/
    player.json                     the player profile the run was ingested for
    portrait.png                    the player's portrait (or .jpg / .webp), if they had one
    <card_id>.json                  each card's SessionState
    openings/<card_id>.<n>.json     a card's alternate opening n, prepared when first played
"""

from datetime import datetime
from typing import TYPE_CHECKING, TypedDict

from agentic_tavern.models import PlayerProfile, SessionState

from . import portraits
from .files import checked_id, read_model, write_model

if TYPE_CHECKING:
    from pathlib import Path

PLAYER_FILE = "player.json"
PORTRAIT = "portrait"


class RunListing(TypedDict):
    run_id: str
    player_name: str
    player: PlayerProfile
    cards: int


class RunDir:
    """One run's folder."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.run_id = path.name

    def player(self) -> PlayerProfile:
        """FileNotFoundError if the run has no player file."""
        player = read_model(self.path / PLAYER_FILE, PlayerProfile)
        if player is None:
            raise FileNotFoundError(self.run_id)
        return player

    def portrait(self) -> Path | None:
        return portraits.find(self.path, PORTRAIT)

    def set_portrait(self, source: Path | None) -> None:
        """Copy the player's portrait into the run (None: the player has none, so the run has none either)."""
        portraits.copy(source, self.path, PORTRAIT)

    def state_files(self) -> list[Path]:
        # openings live in a subfolder, so they are not taken for card states
        return [p for p in sorted(self.path.glob("*.json")) if p.name != PLAYER_FILE]

    def states(self) -> list[SessionState]:
        return [
            SessionState.model_validate_json(p.read_text(encoding="utf-8"))
            for p in self.state_files()
        ]

    def save_state(self, state: SessionState) -> None:
        write_model(self.path / f"{checked_id(state.card_id)}.json", state, indent=1)

    def _opening(self, card_id: str, greeting: int) -> Path:
        return self.path / "openings" / f"{checked_id(card_id)}.{greeting}.json"

    def save_opening(self, state: SessionState) -> None:
        write_model(self._opening(state.card_id, state.greeting), state, indent=1)

    def load_opening(self, card_id: str, greeting: int) -> SessionState | None:
        """A prepared alternate opening of this run's card (None if not prepared yet or unreadable)."""
        try:
            return read_model(self._opening(card_id, greeting), SessionState)
        except ValueError:
            return None

    def clear_openings(self, card_id: str) -> None:
        for path in (self.path / "openings").glob(f"{checked_id(card_id)}.*.json"):
            path.unlink(missing_ok=True)


class RunStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def new_id(self) -> str:
        """A timestamp; suffixed when a run already started within the same second (a run dir is never reused)."""
        base = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
        run_id, n = base, 2
        while (self.root / run_id).exists():
            run_id, n = f"{base}-{n}", n + 1
        return run_id

    def start(self, player: PlayerProfile, run_id: str | None = None) -> RunDir:
        run = RunDir(self.root / checked_id(run_id or self.new_id()))
        write_model(run.path / PLAYER_FILE, player, indent=1)
        return run

    def get(self, run_id: str) -> RunDir:
        """FileNotFoundError for an unknown run."""
        run = RunDir(self.root / checked_id(run_id))
        if not (run.path / PLAYER_FILE).exists():
            raise FileNotFoundError(run_id)
        return run

    def player(self, run_id: str) -> PlayerProfile | None:
        """The player profile a run was ingested for (None if there is no such run)."""
        try:
            return self.get(run_id).player()
        except FileNotFoundError:
            return None

    def list(self) -> list[RunListing]:
        if not self.root.exists():
            return []
        runs: list[RunListing] = []
        for d in sorted(self.root.iterdir(), reverse=True):
            if not (d / PLAYER_FILE).exists():
                continue
            run = RunDir(d)
            try:
                player = run.player()
            except ValueError:
                continue
            runs.append(
                {
                    "run_id": run.run_id,
                    "player_name": player.name,
                    "player": player,
                    "cards": len(run.state_files()),
                }
            )
        return runs
