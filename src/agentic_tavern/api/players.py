"""Saved player identities."""

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from agentic_tavern.models import PlayerProfile
from agentic_tavern.storage.portraits import MAX_BYTES, MEDIA_TYPES, PortraitError, media_type

from .deps import PlayersDep
from .schemas import ErrorDetail, PlayerDeleted, PlayerEntry, PlayerSaved, PortraitSaved

router = APIRouter(
    prefix="/api/players", responses={400: {"model": ErrorDetail}, 404: {"model": ErrorDetail}}
)


@router.get("")
def list_players(players: PlayersDep) -> list[PlayerEntry]:
    return [PlayerEntry.model_validate(p) for p in players.list()]


@router.put("/{slug}")
def put_player(slug: str, profile: PlayerProfile, players: PlayersDep) -> PlayerSaved:
    try:
        players.save(slug, profile)
    except FileNotFoundError as err:
        raise HTTPException(400, "invalid player id") from err
    return PlayerSaved(slug=slug)


@router.delete("/{slug}")
def delete_player(slug: str, players: PlayersDep) -> PlayerDeleted:
    try:
        players.delete(slug)
    except FileNotFoundError as err:
        raise HTTPException(404, "unknown player") from err
    return PlayerDeleted(deleted=slug)


# --- portraits ---------------------------------------------------------------------------------------------------

_IMAGE_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            t: {"schema": {"type": "string", "format": "binary"}} for t in MEDIA_TYPES.values()
        },
    }
}


@router.get(
    "/{slug}/portrait",
    response_class=FileResponse,
    responses={200: {"content": {t: {} for t in MEDIA_TYPES.values()}, "description": "The image"}},
)
def get_portrait(slug: str, players: PlayersDep) -> FileResponse:
    try:
        path = players.portrait(slug)
    except FileNotFoundError as err:
        raise HTTPException(404, "unknown player") from err
    if path is None:
        raise HTTPException(404, "the player has no portrait")
    return FileResponse(path, media_type=media_type(path))


@router.put("/{slug}/portrait", openapi_extra=_IMAGE_BODY, responses={413: {"model": ErrorDetail}})
async def put_portrait(slug: str, request: Request, players: PlayersDep) -> PortraitSaved:
    """Set the player's portrait: the request body is the image itself (PNG, JPEG or WebP)."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_BYTES:
            raise HTTPException(413, f"the image is larger than {MAX_BYTES // (1024 * 1024)} MB")
    try:
        players.save_portrait(slug, bytes(data))
    except FileNotFoundError as err:
        raise HTTPException(404, "unknown player") from err
    except PortraitError as err:
        raise HTTPException(400, str(err)) from err
    return PortraitSaved(slug=slug)


@router.delete("/{slug}/portrait")
def delete_portrait(slug: str, players: PlayersDep) -> PortraitSaved:
    try:
        players.delete_portrait(slug)
    except FileNotFoundError as err:
        raise HTTPException(404, "unknown player or no portrait") from err
    return PortraitSaved(slug=slug)
