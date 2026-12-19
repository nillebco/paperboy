"""The issue's front page: masthead, date, and the day's headlines.

Three layouts, chosen per catalogue: **front** (the headlines, a readable
contents page), **lead** (the lead story's picture and headline) and
**minimal** (a quiet title page).

It is the EPUB cover image, so it is both the first page and the library
thumbnail — a shelf of issues then reads as a stack of newspapers instead of
a column of identical title cards. Drawn for e-ink: white paper, black ink,
grey only for secondary lines, nothing thinner than two pixels.
"""

import io
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlsplit

from PIL import Image, ImageDraw

from ..covers import H, W, _font, _wrap

DEFAULT_NAME = "Matins"
WORDS_PER_MINUTE = 250

MARGIN = 90
PAPER = (255, 255, 255)
INK = (0, 0, 0)
GREY = (70, 70, 70)


@dataclass(frozen=True)
class Headline:
    title: str
    source: str
    word_count: int = 0


LAYOUTS = {
    "front": "Front page — the day's headlines",
    "lead": "Lead story — its picture and headline",
    "minimal": "Minimal — title and date",
}
DEFAULT_LAYOUT = "front"


@dataclass(frozen=True)
class FrontPageOptions:
    name: str = DEFAULT_NAME
    reading_time: bool = True
    layout: str = DEFAULT_LAYOUT


def headline(title: str, section: str, source_url: str | None, word_count: int) -> Headline:
    """The source line is the feed's name, else the article's domain."""
    source = section or ""
    if not source and source_url:
        source = urlsplit(source_url).hostname or ""
        source = source.removeprefix("www.")
    return Headline(title=title or "Untitled", source=source, word_count=word_count)


def minutes(words: int) -> int:
    return max(1, round(words / WORDS_PER_MINUTE))


def render(
    headlines: list[Headline],
    issue_date: datetime,
    options: FrontPageOptions,
    hero: bytes | None = None,
) -> bytes:
    """JPEG bytes of the front page. `hero` is the lead story's picture."""
    canvas = Image.new("RGB", (W, H), PAPER)
    draw = ImageDraw.Draw(canvas)
    layout = options.layout if options.layout in LAYOUTS else DEFAULT_LAYOUT
    picture = _picture(hero) if layout == "lead" and hero else None
    if layout == "minimal":
        _minimal(draw, headlines, issue_date, options)
    elif picture is not None:
        _lead(canvas, draw, headlines, issue_date, options, picture)
    else:
        _front(draw, headlines, issue_date, options, _masthead(draw, issue_date, headlines, options))
    buf = io.BytesIO()
    canvas.convert("L").save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def _masthead(draw, issue_date, headlines, options, *, size: int = 170) -> int:
    """Name, heavy rule, dateline, light rule. Returns the y below it."""
    width = W - 2 * MARGIN
    y = MARGIN - 10
    # As large as fits on one line, capped so a short name does not shout.
    name = (options.name or DEFAULT_NAME).strip() or DEFAULT_NAME
    font = _font(size, 800)
    while draw.textlength(name, font=font) > width and size > 60:
        size -= 6
        font = _font(size, 800)
    line = _wrap(draw, name, font, width)[0]
    draw.text(((W - draw.textlength(line, font=font)) / 2, y), line, fill=INK, font=font)
    y += int(size * 1.05)

    # Dateline between a heavy and a light rule, like a broadsheet's folio.
    draw.rectangle((MARGIN, y, W - MARGIN, y + 7), fill=INK)
    y += 24
    small = _font(38, 500)
    draw.text((MARGIN, y), f"{issue_date:%A %d %B %Y}", fill=INK, font=small)
    count = _count(headlines, options)
    draw.text((W - MARGIN - draw.textlength(count, font=small), y), count, fill=INK, font=small)
    y += 38 + 22
    draw.rectangle((MARGIN, y, W - MARGIN, y + 2), fill=INK)
    return y + 50


def _front(draw, headlines, issue_date, options, y: int, *, start: int = 0) -> None:
    """Headlines from `start` down the page, the first one large."""
    width = W - 2 * MARGIN
    bottom = H - MARGIN
    more_font = _font(36, 500)
    reserve = 36 + 30  # room for the "+ N more inside" line
    for index in range(start, len(headlines)):
        item = headlines[index]
        lead = index == 0
        tfont = _font(78 if lead else 50, 700 if lead else 650)
        sfont = _font(36 if lead else 32, 450)
        lines = _wrap(draw, item.title, tfont, width)[: 4 if lead else 3]
        meta = _meta(item, options)
        height = len(lines) * int(tfont.size * 1.15) + (sfont.size + 14 if meta else 0)
        remaining = len(headlines) - index
        if y + height > bottom - (reserve if remaining > 1 else 0):
            _more(draw, remaining, y, more_font)
            return
        for text in lines:
            draw.text((MARGIN, y), text, fill=INK, font=tfont)
            y += int(tfont.size * 1.15)
        if meta:
            y += 8
            draw.text((MARGIN, y), meta, fill=GREY, font=sfont)
            y += sfont.size + 6
        y += 40 if lead else 30
        if lead and len(headlines) > 1:
            draw.rectangle((MARGIN, y - 12, W - MARGIN, y - 10), fill=INK)
            y += 28


def _lead(canvas, draw, headlines, issue_date, options, picture: Image.Image) -> None:
    y = _masthead(draw, issue_date, headlines, options, size=120)
    canvas.paste(picture, ((W - picture.width) // 2, y))
    y += picture.height + 40
    _front(draw, headlines, issue_date, options, y)


def _minimal(draw, headlines, issue_date, options) -> None:
    width = W - 2 * MARGIN
    name = (options.name or DEFAULT_NAME).strip() or DEFAULT_NAME
    size = 190
    font = _font(size, 800)
    lines = _wrap(draw, name, font, width)
    while len(lines) > 2 and size > 70:
        size -= 10
        font = _font(size, 800)
        lines = _wrap(draw, name, font, width)
    block = len(lines) * int(size * 1.1) + 60 + 56 + 40 + 44
    y = (H - block) // 2 - 60
    for text in lines:
        draw.text(((W - draw.textlength(text, font=font)) / 2, y), text, fill=INK, font=font)
        y += int(size * 1.1)
    y += 30
    draw.rectangle((W // 2 - 160, y, W // 2 + 160, y + 6), fill=INK)
    y += 50
    for text, f, colour in (
        (f"{issue_date:%A %d %B %Y}", _font(52, 500), INK),
        (_count(headlines, options), _font(40, 450), GREY),
    ):
        draw.text(((W - draw.textlength(text, font=f)) / 2, y), text, fill=colour, font=f)
        y += f.size + 30


def _picture(content: bytes) -> Image.Image | None:
    """The hero, greyscale, full text width, at most 40% of the page."""
    try:
        with Image.open(io.BytesIO(content)) as image:
            image.load()
            picture = image.convert("L").convert("RGB")
    except Exception:
        return None
    width = W - 2 * MARGIN
    height = round(picture.height * width / picture.width)
    picture = picture.resize((width, height), Image.LANCZOS)
    cap = int(H * 0.4)
    if height > cap:
        top = (height - cap) // 2
        picture = picture.crop((0, top, width, top + cap))
    return picture


def _count(headlines: list[Headline], options: FrontPageOptions) -> str:
    count = f"{len(headlines)} article{'s' if len(headlines) != 1 else ''}"
    if options.reading_time:
        count += f" · {minutes(sum(h.word_count for h in headlines))} min"
    return count


def _meta(item: Headline, options: FrontPageOptions) -> str:
    parts = [item.source] if item.source else []
    if options.reading_time and item.word_count:
        parts.append(f"{minutes(item.word_count)} min")
    return " · ".join(parts)


def _more(draw: ImageDraw.ImageDraw, remaining: int, y: int, font) -> None:
    draw.text((MARGIN, y + 10), f"+ {remaining} more inside", fill=GREY, font=font)
