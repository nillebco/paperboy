"""Make an article's markup safe for a stock e-reader renderer.

Kobo's stock reader (Adobe RMSDK) is the weakest renderer an issue meets, and
one bad resource can take the device down rather than just a page: a Libra 2
rebooted on the 19 December 2026 issue, which carried a WebP image, five
remote animated GIFs that were never embedded, and ten namespace-less inline
SVG icons from a GitHub README. So every issue goes through this pass:

- **Images are re-encoded** to what every reader decodes: greyscale baseline
  JPEG (photos) or PNG (flat graphics), first frame only, no larger than the
  screen. WebP, animation and 4000-pixel originals never reach the device —
  and the download gets smaller, which the morning radio appreciates.
- **Whatever is still remote is dropped.** A reader cannot fetch it, and some
  renderers stall trying.
- **Inline SVG is dropped.** In articles it is decoration (link icons, logos);
  HTML parsing lowercases `viewBox` and loses the SVG namespace anyway, so what
  reaches the book is not valid SVG. SVG *files* in `<img>` are left alone:
  they were sanitized on download and RMSDK renders them.
"""

import io
import logging

from ebooklib import epub
from PIL import Image, ImageOps

logger = logging.getLogger(__name__)

# Libra 2 / Clara 2E / Sage-class panels; larger only costs bytes.
MAX_W, MAX_H = 1264, 1680
JPEG_QUALITY = 80
# A palette this small is a diagram or a screenshot: PNG keeps it sharp.
FLAT_COLOURS = 64

_DROP = ("svg", "picture", "video", "audio", "source", "iframe", "object", "embed", "canvas")


def prepare(doc, items: list[epub.EpubItem]) -> list[epub.EpubItem]:
    """Re-encode `items` (rewriting `doc`'s references), then scrub `doc`.

    Returns the items to put in the book. An image that cannot be decoded is
    dropped along with its `<img>`: a missing picture beats a crashed reader."""
    by_name = {item.file_name: item for item in items}
    kept: list[epub.EpubItem] = []
    renamed: dict[str, str] = {}
    for item in items:
        if item.media_type == "image/svg+xml":
            kept.append(item)
            continue
        converted = _reencode(item.content)
        if converted is None:
            logger.info("dropping undecodable image %s", item.file_name)
            renamed[item.file_name] = ""
            continue
        content, ext, media_type = converted
        stem = item.file_name.rsplit(".", 1)[0]
        new_name = f"{stem}.{ext}"
        renamed[item.file_name] = new_name
        kept.append(
            epub.EpubItem(
                uid=item.id, file_name=new_name, media_type=media_type, content=content
            )
        )

    for img in list(doc.iter("img")):
        src = img.get("src") or ""
        if src in renamed:
            if renamed[src]:
                img.set("src", renamed[src])
            else:
                _remove(img)
        elif src not in by_name:
            # Never embedded: remote, data:, or relative to a site we left.
            _remove(img)

    for tag in _DROP:
        for el in list(doc.iter(tag, f"{{http://www.w3.org/2000/svg}}{tag}")):
            _remove(el)
    return kept


def first_image(items: list[epub.EpubItem]) -> bytes | None:
    """The first raster image, for a front page that wants a picture."""
    for item in items:
        if item.media_type in ("image/jpeg", "image/png"):
            return item.content
    return None


def _reencode(content: bytes) -> tuple[bytes, str, str] | None:
    try:
        with Image.open(io.BytesIO(content)) as image:
            image.seek(0)  # first frame of an animation
            image.load()
            flat = _is_flat(image)
            grey = _greyscale(image)
    except Exception:
        return None
    grey.thumbnail((MAX_W, MAX_H), Image.LANCZOS)
    buf = io.BytesIO()
    if flat:
        grey.save(buf, format="PNG", optimize=True)
        return buf.getvalue(), "png", "image/png"
    grey.save(buf, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    return buf.getvalue(), "jpg", "image/jpeg"


def _greyscale(image: Image.Image) -> Image.Image:
    """Flatten transparency onto white paper, then drop colour."""
    image = ImageOps.exif_transpose(image) if image.format == "JPEG" else image
    if image.mode in ("RGBA", "LA", "P") or "transparency" in image.info:
        rgba = image.convert("RGBA")
        paper = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        paper.alpha_composite(rgba)
        image = paper
    return image.convert("L")


def _is_flat(image: Image.Image) -> bool:
    if image.format not in ("PNG", "GIF"):
        return False
    sample = image.convert("RGB")
    sample.thumbnail((256, 256))
    colours = sample.getcolors(maxcolors=FLAT_COLOURS + 1)
    return colours is not None


def _remove(el) -> None:
    """Remove an element but keep the text that followed it."""
    parent = el.getparent()
    if parent is None:
        return
    tail = el.tail
    previous = el.getprevious()
    parent.remove(el)
    if tail:
        if previous is not None:
            previous.tail = (previous.tail or "") + tail
        else:
            parent.text = (parent.text or "") + tail
