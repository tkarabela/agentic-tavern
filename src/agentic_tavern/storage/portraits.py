"""Player portraits: one image file per owner folder and name, ``<stem>.png`` / ``.jpg`` / ``.webp``.

The image type comes from the file's leading bytes, not from what the client claims, and only these three types are
kept, so the file is always served with the right media type. A saved player, an ingestion run and a game each keep
their own copy: a game shows the portrait its player had when it started, whatever happens to the saved player later.
"""

import shutil
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

MAX_BYTES = 10 * 1024 * 1024
MEDIA_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp"}


class PortraitError(ValueError):
    pass


def suffix_of(data: bytes) -> str:
    """The file suffix for an image's bytes; PortraitError if it is not a PNG, JPEG or WebP image, or too big."""
    if len(data) > MAX_BYTES:
        raise PortraitError(f"the image is larger than {MAX_BYTES // (1024 * 1024)} MB")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    raise PortraitError("the image must be a PNG, JPEG or WebP file")


def media_type(path: Path) -> str:
    return MEDIA_TYPES[path.suffix]


def find(folder: Path, stem: str) -> Path | None:
    """The portrait ``folder/stem.*``, if there is one."""
    return next((p for s in MEDIA_TYPES if (p := folder / f"{stem}{s}").is_file()), None)


def remove(folder: Path, stem: str) -> bool:
    """Delete the portrait; whether there was one."""
    found = False
    for suffix in MEDIA_TYPES:
        path = folder / f"{stem}{suffix}"
        if path.is_file():
            path.unlink()
            found = True
    return found


def write(folder: Path, stem: str, data: bytes) -> Path:
    """Save ``data`` as the portrait, replacing any earlier one (also of another type)."""
    path = folder / f"{stem}{suffix_of(data)}"
    folder.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp")
    tmp.write_bytes(data)
    remove(folder, stem)
    tmp.replace(path)
    return path


def copy(source: Path | None, folder: Path, stem: str) -> None:
    """Make ``folder/stem.*`` a copy of the portrait ``source``; with no source, remove the portrait there."""
    remove(folder, stem)
    if source is not None:
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, folder / f"{stem}{source.suffix}")
