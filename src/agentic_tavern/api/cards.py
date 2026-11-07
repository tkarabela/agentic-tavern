"""Character cards in the data directory, and the online status of the models.

The card handlers are sync: FastAPI runs them in a thread, so parsing card files does not block the event loop.
"""

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from .deps import CardsDep, ModelsDep
from .schemas import CardDetail, CardList, CardSummary, ErrorDetail, ModelsStatus

router = APIRouter(prefix="/api", responses={404: {"model": ErrorDetail}})


@router.get("/cards")
def list_cards(cards: CardsDep) -> CardList:
    loaded, errors = cards.load()
    return CardList(
        cards=[
            CardSummary(
                card_id=c.card_id,
                name=c.name,
                source_file=c.source_file,
                spec=c.spec,
                tags=c.tags,
                total_chars=c.total_chars(),
                avatar=c.source_file.lower().endswith(".png"),
                greetings=len(c.greetings),
            )
            for c in loaded
        ],
        errors=errors,
    )


@router.get("/cards/{card_id}")
def get_card(card_id: str, cards: CardsDep) -> CardDetail:
    card = cards.get(card_id)
    if card is None:
        raise HTTPException(404, f"unknown card {card_id}")
    return CardDetail(**card.model_dump(), counts=card.char_counts())


@router.get(
    "/cards/{card_id}/avatar",
    response_class=FileResponse,
    responses={200: {"content": {"image/png": {}}, "description": "The card image"}},
)
def get_card_avatar(card_id: str, cards: CardsDep) -> FileResponse:
    card = cards.get(card_id)
    if card is None:
        raise HTTPException(404, f"unknown card {card_id}")
    path = cards.file(card)
    if path.suffix.lower() != ".png":
        raise HTTPException(404, "card has no image")
    return FileResponse(path, media_type="image/png")


@router.get("/models/status", responses={500: {"model": ErrorDetail}})
async def get_models_status(models: ModelsDep, refresh: bool = False) -> ModelsStatus:  # noqa: FBT001, FBT002 - a query flag
    """Are the planner and writer endpoints online and accepting our credentials? (cached for a few seconds)"""
    return ModelsStatus(roles=await models.status(refresh=refresh), models=models.describe())
