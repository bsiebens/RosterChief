"""Smaller copies of the member pictures, so lists and avatars do not download the full upload.

A copy is made the first time a size is asked for (``members.views.MemberPhotoView`` with ``?size=``) and kept next to the
original in private storage, so it also covers pictures uploaded before sizes existed and any copy that went missing. The
originals get a new random file name on every upload, so a copy never goes stale: replacing a picture leaves the old copies
behind, which ``delete_picture`` removes together with the original."""

import contextlib
import os
import posixpath
import uuid

from PIL import Image, ImageOps

#: The longest side, in pixels, of each size: avatars and list rows, cards, and a profile page.
SIZES = {"sm": 160, "md": 320, "lg": 800}
QUALITY = 82
CONTENT_TYPE = "image/webp"


def _copy_name(name: str, size: str) -> str:
    """The pixel size is part of the name, so changing ``SIZES`` makes fresh copies instead of serving stale ones."""
    folder, base = posixpath.split(name)
    return posixpath.join(folder, "sizes", f"{size}{SIZES[size]}-{posixpath.splitext(base)[0]}.webp")


def _legacy_copy_name(name: str, size: str) -> str:
    folder, base = posixpath.split(name)
    return posixpath.join(folder, "sizes", f"{size}-{posixpath.splitext(base)[0]}.webp")


def sized_name(storage, name: str, size: str) -> str | None:
    """The stored name of the ``size`` copy of ``name``, made now when missing; ``None`` when it cannot be made
    (the caller then serves the original)."""
    if size not in SIZES:
        return None
    target = _copy_name(name, size)
    if storage.exists(target):
        return target
    try:
        with storage.open(name, "rb") as handle, Image.open(handle) as img:
            img = ImageOps.exif_transpose(img)
            img.thumbnail((SIZES[size], SIZES[size]), Image.Resampling.LANCZOS)  # shrinks only, never enlarges a small picture
            img = img.convert("RGBA" if "A" in img.getbands() or img.mode == "P" else "RGB")
            path = storage.path(target)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            temp = f"{path}.{uuid.uuid4().hex}.tmp"  # written aside, then moved in one step, so a parallel request never reads half a file
            try:
                img.save(temp, "WEBP", quality=QUALITY, method=4)
                os.replace(temp, path)
            finally:
                with contextlib.suppress(FileNotFoundError):
                    os.remove(temp)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None
    return target


def delete_picture(storage, name: str) -> None:
    """Delete the original and every copy of it."""
    for size in SIZES:
        storage.delete(_copy_name(name, size))
        storage.delete(_legacy_copy_name(name, size))  # copies made before the pixel size was in the name
    storage.delete(name)
