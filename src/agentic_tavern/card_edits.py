"""TASK-117: what ingestion made of a card, edited on the card screen: step 1 (the analysis and the characters) and
step 2 (per player and opening: the player's integration, the opening scene, the director's threads, arc and seed
events).

An edit is held to ingestion's own checks (``ingest.step_one_problems``, ``ingest.step_two_problems``). It is refused
for the problems it brings; those the step already had are not the edit's, and are reported as warnings. A refused
edit writes nothing. Saving or discarding an edited step 1 removes the card's step 2 entries, which were built on the
one it replaces.
"""

from typing import TYPE_CHECKING

from pydantic import Field

from .errors import InvalidRequestError, NotFoundError
from .ingest import apply_npc_views, step_one_problems, step_two_problems, validate_state
from .models import (
    BaseModel,
    CardAnalysis,
    CharacterRecord,
    DirectorArc,
    IngestStage,
    PlayerIntegration,
    SceneSnapshot,
    SeedEvent,
    SessionState,
    Thread,
)

if TYPE_CHECKING:
    from .cards import NormalizedCard
    from .storage import Storage

EDITED = "edited on the card screen"


class AnalysisEdit(BaseModel):
    """TASK-117.1: a card's step 1 as edited: its analysis and its characters' records."""

    analysis: CardAnalysis
    characters: list[CharacterRecord]


class PreparedEdit(BaseModel):
    """TASK-117.2: the editable parts of a card prepared for a player and an opening."""

    player_integration: PlayerIntegration
    scene: SceneSnapshot
    threads: list[Thread] = Field(default_factory=list)
    arc: DirectorArc
    events: list[SeedEvent] = Field(default_factory=list)


class EditRefusedError(InvalidRequestError):
    """An edit that ingestion's checks refuse: nothing was written."""

    def __init__(self, problems: list[str]) -> None:
        n = len(problems)
        super().__init__(f"Not saved: {n} problem{'' if n == 1 else 's'} to fix first.")
        self.problems = problems


def _brought(before: list[str], after: list[str]) -> list[str]:
    """The problems in ``after`` that ``before`` did not have."""
    return [p for p in after if p not in before]


def step_one_warnings(card: NormalizedCard | None, storage: Storage) -> list[str]:
    """What ingestion's checks find in the card's step 1 as it is (none for a card no longer in the library)."""
    current = storage.cache.load(card.card_id) if card else None
    if card is None or current is None:
        return []
    analysis, characters, _ = current
    return step_one_problems(card, analysis, characters)


def save_step_one(storage: Storage, card: NormalizedCard, edit: AnalysisEdit) -> int:
    """Keep ``edit`` as the card's step 1 (EditRefusedError: the problems it brings) and remove the card's step 2
    entries; how many were removed."""
    current = storage.cache.load(card.card_id)
    if current is None:
        raise NotFoundError("the card has not been analysed yet")
    analysis, characters, trace = current
    edited = [c.model_copy(update={"source_card_id": card.card_id}) for c in edit.characters]
    refused = _brought(
        step_one_problems(card, analysis, characters),
        step_one_problems(card, edit.analysis, edited),
    )
    if refused:
        raise EditRefusedError(refused)
    storage.cache.save_edited(card.card_id, edit.analysis, edited, trace)
    return storage.prepared.clear(card.card_id)


def discard_step_one(storage: Storage, card_id: str) -> tuple[bool, int]:
    """Drop the card's edited step 1: (whether there was one, how many step 2 entries built on it were removed)."""
    if not storage.cache.discard_edits(card_id):
        return False, 0
    return True, storage.prepared.clear(card_id)


def save_step_two(
    storage: Storage, card_id: str, key: str, greeting: int, edit: PreparedEdit
) -> SessionState:
    """Keep ``edit`` as the card's step 2 for the player ``key`` and opening ``greeting`` (EditRefusedError: the
    problems it brings); the state saved."""
    old = storage.prepared.load(card_id, key, greeting)
    if old is None:
        raise NotFoundError("not prepared")
    new = old.model_copy(deep=True)
    new.player_integration = edit.player_integration
    new.scene, new.threads, new.arc, new.events = edit.scene, edit.threads, edit.arc, edit.events
    apply_npc_views(edit.player_integration, new.characters)
    refused = _brought(step_two_problems(old), step_two_problems(new))
    if refused:
        raise EditRefusedError(refused)
    new.validation_warnings = validate_state(new)
    for stage in (IngestStage.PLAYER, IngestStage.DIRECTOR):
        new.stages[stage].detail = EDITED
    storage.prepared.save_edited(new)
    return new
