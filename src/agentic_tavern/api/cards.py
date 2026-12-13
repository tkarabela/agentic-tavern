"""Character cards in the data directory, and the online status of the models.

TASK-104.3: a card's raw JSON is read and written here (the card form of the GUI), a card is made, imported, given an
image, deleted and downloaded. TASK-104.1: what ingestion made of a card, step 1 (the card alone) and step 2 (per
player and opening); TASK-117: both edited on the card screen.

The card handlers are sync: FastAPI runs them in a thread, so parsing card files does not block the event loop.
"""

from typing import Annotated, Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response

from agentic_tavern import card_edits, card_files
from agentic_tavern.card_edits import AnalysisEdit, PreparedEdit
from agentic_tavern.cards import CardLibrary, CardParseError, NormalizedCard
from agentic_tavern.errors import InvalidRequestError, NotFoundError
from agentic_tavern.models import SessionState
from agentic_tavern.storage.portraits import MAX_BYTES

from .deps import CardsDep, ModelsDep, Services, ServicesDep
from .schemas import (
    AnalysisSaved,
    CardAnalysisView,
    CardDeleted,
    CardDetail,
    CardList,
    CardSaved,
    CardSummary,
    EditRefused,
    EditsDiscarded,
    ErrorDetail,
    ModelsStatus,
    PreparedEntry,
    RawCard,
    StepEdits,
)

router = APIRouter(prefix="/api", responses={404: {"model": ErrorDetail}})


def _summary(c: NormalizedCard) -> CardSummary:
    return CardSummary(
        card_id=c.card_id,
        name=c.name,
        source_file=c.source_file,
        spec=c.spec,
        tags=c.tags,
        total_chars=c.total_chars(),
        avatar=c.source_file.lower().endswith(".png"),
        greetings=len(c.greetings),
    )


def _card(cards: CardLibrary, card_id: str) -> NormalizedCard:
    card = cards.get(card_id)
    if card is None:
        raise HTTPException(404, f"unknown card {card_id}")
    return card


@router.get("/cards")
def list_cards(cards: CardsDep) -> CardList:
    loaded, errors = cards.load()
    return CardList(cards=[_summary(c) for c in loaded], errors=errors)


@router.get("/cards/{card_id}")
def get_card(card_id: str, cards: CardsDep) -> CardDetail:
    card = _card(cards, card_id)
    return CardDetail(**card.model_dump(), counts=card.char_counts())


@router.get(
    "/cards/{card_id}/avatar",
    response_class=FileResponse,
    responses={200: {"content": {"image/png": {}}, "description": "The card image"}},
)
def get_card_avatar(card_id: str, cards: CardsDep) -> FileResponse:
    card = _card(cards, card_id)
    path = cards.file(card)
    if path.suffix.lower() != ".png":
        raise HTTPException(404, "card has no image")
    return FileResponse(path, media_type="image/png")


# --- TASK-104.3: the raw card, edited ------------------------------------------------------------------------------

_BAD_CARD: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorDetail, "description": "Not a card the engine can load"}
}
_TOO_BIG: dict[int | str, dict[str, Any]] = {413: {"model": ErrorDetail}}


def _saved(card: NormalizedCard) -> CardSaved:
    return CardSaved(card_id=card.card_id, card=_summary(card))


@router.get("/cards/{card_id}/raw", responses=_BAD_CARD)
def get_card_raw(card_id: str, cards: CardsDep) -> RawCard:
    """The card's JSON as its file holds it, in the V2 shape (``spec``, ``spec_version``, ``data``): every field,
    those the engine does not read included."""
    try:
        return RawCard.model_validate(card_files.raw_of(cards, _card(cards, card_id)))
    except CardParseError as err:
        raise InvalidRequestError(str(err)) from err


@router.put("/cards/{card_id}/raw", responses=_BAD_CARD)
def put_card_raw(card_id: str, raw: RawCard, cards: CardsDep) -> CardSaved:
    """Save the edited card over its file (a PNG card keeps its image). The card's id changes with its content, so
    it is analysed again before its next game; games already started keep their own copy."""
    try:
        return _saved(card_files.save(cards, _card(cards, card_id), raw.model_dump()))
    except CardParseError as err:
        raise InvalidRequestError(str(err)) from err


@router.post("/cards", responses=_BAD_CARD)
def create_card(raw: RawCard, cards: CardsDep) -> CardSaved:
    """A new card from its JSON (from scratch, a name is all it needs), saved as a ``.json`` card."""
    try:
        return _saved(card_files.create(cards, raw.model_dump()))
    except CardParseError as err:
        raise InvalidRequestError(str(err)) from err


async def _body(request: Request) -> bytes:
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_BYTES:
            raise HTTPException(413, f"the file is larger than {MAX_BYTES // (1024 * 1024)} MB")
    return bytes(data)


def _binary(*types: str) -> dict[str, Any]:
    return {
        "requestBody": {
            "required": True,
            "content": {t: {"schema": {"type": "string", "format": "binary"}} for t in types},
        }
    }


@router.post(
    "/cards/import",
    openapi_extra=_binary("image/png", "application/json", "application/octet-stream"),
    responses=_BAD_CARD | _TOO_BIG,
)
async def import_card(
    request: Request, services: ServicesDep, name: Annotated[str, Query()] = "card"
) -> CardSaved:
    """Add a card file (a ``.png`` or ``.json`` character card): the request body is the file, ``name`` its name."""
    data = await _body(request)
    try:
        return _saved(card_files.import_file(services.cards, name, data))
    except CardParseError as err:
        raise InvalidRequestError(str(err)) from err


@router.put(
    "/cards/{card_id}/image",
    openapi_extra=_binary("image/png"),
    responses=_BAD_CARD | _TOO_BIG,
)
async def put_card_image(card_id: str, request: Request, services: ServicesDep) -> CardSaved:
    """Set the card's image (a PNG; the GUI converts other images). A ``.json`` card becomes a ``.png`` card."""
    data = await _body(request)
    card = _card(services.cards, card_id)
    try:
        return _saved(card_files.set_image(services.cards, card, data))
    except CardParseError as err:
        raise InvalidRequestError(str(err)) from err


@router.delete("/cards/{card_id}")
def delete_card(card_id: str, cards: CardsDep) -> CardDeleted:
    """Delete the card's file. Games started from it keep their own copy."""
    card_files.delete(cards, _card(cards, card_id))
    return CardDeleted(deleted=card_id)


def attachment(name: str) -> str:
    """A Content-Disposition that saves the response as the file ``name``."""
    plain = name.encode("ascii", "replace").decode().replace('"', "")
    return f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(name)}"


@router.get(
    "/cards/{card_id}/download",
    response_class=Response,
    responses={
        200: {"content": {"image/png": {}, "application/json": {}}, "description": "The card file"}
    },
)
def download_card(
    card_id: str,
    cards: CardsDep,
    format: Literal["png", "json"] = "png",  # noqa: A002 - the query parameter's name
) -> Response:
    """The card as a file to save: a PNG card (a card without an image gets a plain one) or its JSON."""
    data, name = card_files.download(cards, _card(cards, card_id), format)
    return Response(
        data,
        media_type="image/png" if format == "png" else "application/json",
        headers={"Content-Disposition": attachment(name)},
    )


# --- TASK-104.1: what ingestion made of the card ------------------------------------------------------------------


_REFUSED: dict[int | str, dict[str, Any]] = {
    400: {"model": EditRefused, "description": "Refused by ingestion's checks: nothing was written"}
}


def _analysis_view(card_id: str, services: Services) -> CardAnalysisView:
    try:
        cached = services.storage.cache.load(card_id)
        edits = services.storage.cache.edits(card_id)
    except FileNotFoundError as err:
        raise NotFoundError("unknown card") from err
    if cached is None:
        why = f" (its edited analysis does not read: {edits['problem']})" if edits else ""
        raise NotFoundError(f"the card has not been analysed yet{why}")
    analysis, characters, trace = cached
    return CardAnalysisView(
        analysis=analysis,
        characters=characters,
        trace=trace,
        edited=StepEdits.model_validate(edits) if edits else None,
        warnings=card_edits.step_one_warnings(services.cards.get(card_id), services.storage),
    )


@router.get("/cards/{card_id}/analysis")
def get_card_analysis(card_id: str, services: ServicesDep) -> CardAnalysisView:
    """Ingestion's step 1 of the card (its analysis and characters, read from the card alone) as cached, or as edited
    (TASK-117.1); a 404 while the card has not been analysed."""
    return _analysis_view(card_id, services)


@router.put("/cards/{card_id}/analysis", responses=_REFUSED)
def put_card_analysis(card_id: str, edit: AnalysisEdit, services: ServicesDep) -> AnalysisSaved:
    """TASK-117.1: save the card's step 1 as edited, checked by ingestion's own checks (refused for the problems the
    edit brings). It is kept across prompt versions, until its edits are discarded. The card's step 2 entries, built
    on the step 1 it replaces, are removed."""
    card = _card(services.cards, card_id)
    removed = card_edits.save_step_one(services.storage, card, edit)
    return AnalysisSaved(analysis=_analysis_view(card_id, services), prepared_removed=removed)


@router.delete("/cards/{card_id}/analysis/edits")
def discard_card_analysis_edits(card_id: str, services: ServicesDep) -> EditsDiscarded:
    """TASK-117.1: drop the card's edited step 1: ingestion's is used again (or made again, at the next
    preparation). The card's step 2 entries built on the edited one are removed."""
    try:
        discarded, removed = card_edits.discard_step_one(services.storage, card_id)
    except FileNotFoundError as err:
        raise NotFoundError("unknown card") from err
    return EditsDiscarded(discarded=discarded, prepared_removed=removed)


@router.get("/cards/{card_id}/prepared")
def list_prepared(card_id: str, services: ServicesDep) -> list[PreparedEntry]:
    """The card's step 2 as cached, per player and opening, newest first."""
    try:
        return [PreparedEntry.model_validate(p) for p in services.storage.prepared.list(card_id)]
    except FileNotFoundError as err:
        raise NotFoundError("unknown card") from err


@router.get("/cards/{card_id}/prepared/{player_key}/{greeting}")
def get_prepared(
    card_id: str, player_key: str, greeting: int, services: ServicesDep
) -> SessionState:
    """The card as prepared for a player (by the key ``list_prepared`` gives) and an opening."""
    try:
        state = services.storage.prepared.load(card_id, player_key, greeting)
    except FileNotFoundError as err:
        raise NotFoundError("not prepared") from err
    if state is None:
        raise NotFoundError("not prepared")
    return state


@router.put("/cards/{card_id}/prepared/{player_key}/{greeting}", responses=_REFUSED)
def put_prepared(
    card_id: str, player_key: str, greeting: int, edit: PreparedEdit, services: ServicesDep
) -> SessionState:
    """TASK-117.2: save the card as prepared for a player and an opening with its player's integration, opening scene,
    threads, arc and seed events edited, checked by ingestion's own checks (refused for the problems the edit
    brings). It is used until the card's step 1 changes or its edits are discarded."""
    try:
        return card_edits.save_step_two(services.storage, card_id, player_key, greeting, edit)
    except FileNotFoundError as err:
        raise NotFoundError("not prepared") from err


@router.delete("/cards/{card_id}/prepared/{player_key}/{greeting}/edits")
def discard_prepared_edits(
    card_id: str, player_key: str, greeting: int, services: ServicesDep
) -> EditsDiscarded:
    """TASK-117.2: drop the edits of the card as prepared for a player and an opening: the preparation they were made
    on is used again."""
    try:
        discarded = services.storage.prepared.discard_edits(card_id, player_key, greeting)
    except FileNotFoundError as err:
        raise NotFoundError("not prepared") from err
    return EditsDiscarded(discarded=discarded, prepared_removed=0)


@router.get("/models/status", responses={500: {"model": ErrorDetail}})
async def get_models_status(models: ModelsDep, refresh: bool = False) -> ModelsStatus:  # noqa: FBT001, FBT002 - a query flag
    """Are the planner and writer endpoints online and accepting our credentials? (cached for a few seconds)"""
    return ModelsStatus(roles=await models.status(refresh=refresh), models=models.describe())
