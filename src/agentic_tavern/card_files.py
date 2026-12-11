"""TASK-104.3: card files written: a card edited in the GUI, made from scratch, imported, given an image, downloaded.

The raw card is the card's JSON as SillyTavern stores it, in the V2 shape (``{"spec": "chara_card_v2",
"spec_version": "2.0", "data": {...}}``); a V1 card is lifted into it, a V3 card keeps its own spec and fields. A PNG
card holds it in two text chunks, ``chara`` (V2, base64) and ``ccv3`` (V3, base64), as SillyTavern writes them; any
other chunk of the image is kept.
"""

import base64
import json
import struct
import zlib
from typing import TYPE_CHECKING, Any

from .cards import (
    PNG_SIGNATURE,
    CardParseError,
    card_json_from_png,
    decode_text,
    load_card,
    normalize_card,
)
from .storage.files import write_atomic_bytes
from .util import slugify

if TYPE_CHECKING:
    from pathlib import Path

    from .cards import CardLibrary, NormalizedCard

CARD_CHUNKS = (b"chara", b"ccv3")
V2 = {"spec": "chara_card_v2", "spec_version": "2.0"}
V3 = {"spec": "chara_card_v3", "spec_version": "3.0"}
# the fields of a V2 card's data (V3 adds its own, which are kept when present)
V2_FIELDS: dict[str, Any] = {
    "name": "",
    "description": "",
    "personality": "",
    "scenario": "",
    "first_mes": "",
    "mes_example": "",
    "creator_notes": "",
    "system_prompt": "",
    "post_history_instructions": "",
    "alternate_greetings": [],
    "tags": [],
    "creator": "",
    "character_version": "",
    "extensions": {},
}


def raw_from_bytes(data: bytes, *, png: bool) -> dict[str, Any]:
    """The card JSON of a ``.png`` or ``.json`` card file, in the V2 shape; CardParseError if it has none."""
    text = card_json_from_png(data) if png else decode_text(data)
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise CardParseError(f"card JSON is invalid: {exc}") from exc
    return shaped(raw)


def shaped(raw: object) -> dict[str, Any]:
    """``raw`` in the V2 shape: a V1 card (its fields at the top) is lifted into ``data``; the V2 fields it lacks are
    added empty. CardParseError for what is not a card object."""
    if not isinstance(raw, dict):
        raise CardParseError("card JSON is not an object")
    data = raw.get("data")
    if isinstance(data, dict):
        spec = {
            "spec": raw.get("spec") or V2["spec"],
            "spec_version": raw.get("spec_version") or "2.0",
        }
        return {**raw, **spec, "data": {**V2_FIELDS, **data}}
    return {**V2, "data": {**V2_FIELDS, **raw}}


def check(raw: dict[str, Any]) -> None:
    """CardParseError if the engine could not load the card (it has no name, a field of the wrong kind)."""
    if not isinstance(raw.get("data"), dict):
        raise CardParseError("the card has no data")
    normalize_card(json.dumps(raw), "check")


def card_json(raw: dict[str, Any]) -> bytes:
    """The ``.json`` card file."""
    return json.dumps(raw, ensure_ascii=False, indent=2).encode("utf-8")


# --- PNG ---------------------------------------------------------------------------------------------------------


def _chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def _chunks(png: bytes) -> list[tuple[bytes, bytes]]:
    """The image's chunks, (type, body); CardParseError if it is not a PNG."""
    if not png.startswith(PNG_SIGNATURE):
        raise CardParseError("not a PNG image")
    out, pos = [], len(PNG_SIGNATURE)
    while pos + 8 <= len(png):
        (length,) = struct.unpack(">I", png[pos : pos + 4])
        kind = png[pos + 4 : pos + 8]
        out.append((kind, png[pos + 8 : pos + 8 + length]))
        pos += 12 + length
        if kind == b"IEND":
            break
    return out


def _is_card_chunk(kind: bytes, body: bytes) -> bool:
    return kind in (b"tEXt", b"zTXt", b"iTXt") and body.partition(b"\0")[0] in CARD_CHUNKS


def with_card(png: bytes, raw: dict[str, Any]) -> bytes:
    """``png`` with ``raw`` in its card chunks (the old ones replaced), before its end."""
    v2 = {**raw, **V2}
    v3 = {**raw, **V3}
    text = [
        _chunk(b"tEXt", b"chara\0" + base64.b64encode(json.dumps(v2, ensure_ascii=False).encode())),
        _chunk(b"tEXt", b"ccv3\0" + base64.b64encode(json.dumps(v3, ensure_ascii=False).encode())),
    ]
    out = [PNG_SIGNATURE]
    for kind, body in _chunks(png):
        if _is_card_chunk(kind, body):
            continue
        if kind == b"IEND":
            out.extend(text)
        out.append(_chunk(kind, body))
    return b"".join(out)


def without_card(png: bytes) -> bytes:
    """``png`` with no card chunks (an image to put a card in)."""
    return PNG_SIGNATURE + b"".join(
        _chunk(kind, body) for kind, body in _chunks(png) if not _is_card_chunk(kind, body)
    )


def placeholder_png(width: int = 400, height: int = 600) -> bytes:
    """A plain image for a card that has none, so it can be downloaded as a PNG card."""
    top, bottom = (58, 52, 74), (26, 24, 36)
    rows = []
    for y in range(height):
        t = y / max(1, height - 1)
        pixel = bytes(round(a + (b - a) * t) for a, b in zip(top, bottom, strict=True))
        rows.append(b"\0" + pixel * width)
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        PNG_SIGNATURE
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
        + _chunk(b"IEND", b"")
    )


# --- the card folder ---------------------------------------------------------------------------------------------


def raw_of(library: CardLibrary, card: NormalizedCard) -> dict[str, Any]:
    """The card's raw JSON, read from its file."""
    path = library.file(card)
    return raw_from_bytes(path.read_bytes(), png=path.suffix.lower() == ".png")


def _free_name(directory: Path, name: str, suffix: str) -> str:
    """A file name for a new card called ``name`` that no file in ``directory`` has yet."""
    base = slugify(name)[:40] or "card"
    candidate, n = f"{base}{suffix}", 2
    while (directory / candidate).exists():
        candidate, n = f"{base}-{n}{suffix}", n + 1
    return candidate


def _load(library: CardLibrary, file_name: str) -> NormalizedCard:
    return load_card(library.directory / file_name)


def save(library: CardLibrary, card: NormalizedCard, raw: dict[str, Any]) -> NormalizedCard:
    """Write the edited ``raw`` over the card's file (a PNG keeps its image); the card as it now loads, with its new
    id. CardParseError for a card the engine could not load."""
    raw = shaped(raw)
    check(raw)
    path = library.file(card)
    if path.suffix.lower() == ".png":
        write_atomic_bytes(path, with_card(path.read_bytes(), raw))
    else:
        write_atomic_bytes(path, card_json(raw))
    return _load(library, path.name)


def create(library: CardLibrary, raw: dict[str, Any]) -> NormalizedCard:
    """A new ``.json`` card from ``raw`` (CardParseError for one the engine could not load)."""
    raw = shaped(raw)
    check(raw)
    name = _free_name(library.directory, str(raw["data"]["name"]), ".json")
    write_atomic_bytes(library.directory / name, card_json(raw))
    return _load(library, name)


def import_file(library: CardLibrary, file_name: str, data: bytes) -> NormalizedCard:
    """A card file the user uploaded (``.png`` or ``.json``), saved under a name of its own; CardParseError for a file
    that holds no card."""
    png = data.startswith(PNG_SIGNATURE)
    raw = raw_from_bytes(data, png=png)
    check(raw)
    stem = file_name.rsplit(".", 1)[0] or str(raw["data"]["name"])
    name = _free_name(library.directory, stem, ".png" if png else ".json")
    write_atomic_bytes(library.directory / name, data)
    return _load(library, name)


def set_image(library: CardLibrary, card: NormalizedCard, png: bytes) -> NormalizedCard:
    """Make ``png`` the card's image: the card is then a ``.png`` card (a ``.json`` one is replaced by it)."""
    raw = raw_of(library, card)
    path = library.file(card)
    target = path.with_suffix(".png")
    if target != path and target.exists():
        target = library.directory / _free_name(library.directory, path.stem, ".png")
    write_atomic_bytes(target, with_card(without_card(png), raw))
    if target != path:
        path.unlink()
    return _load(library, target.name)


def delete(library: CardLibrary, card: NormalizedCard) -> None:
    library.file(card).unlink()


def download(library: CardLibrary, card: NormalizedCard, fmt: str) -> tuple[bytes, str]:
    """The card as a ``"png"`` or ``"json"`` file, and its file name; a card without an image gets a plain one."""
    raw = raw_of(library, card)
    path = library.file(card)
    stem = path.name.removesuffix(path.suffix)
    if fmt == "json":
        return card_json(raw), f"{stem}.json"
    image = path.read_bytes() if path.suffix.lower() == ".png" else placeholder_png()
    return with_card(image, raw), f"{stem}.png"
