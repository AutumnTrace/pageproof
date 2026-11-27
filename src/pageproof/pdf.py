"""Read text geometry out of a PDF with pdfium.

Each page becomes a list of glyphs with their loose character boxes (the font's
ascent-to-descent box rather than the ink, so "a" and "l" on one line share a
top and bottom). Text is searched after a light normalisation: Unicode NFKC,
soft hyphens dropped, and every run of whitespace, including the line breaks
pdfium inserts between lines, collapsed to one space.
"""

from __future__ import annotations

import math
import unicodedata
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from PIL import Image

from .geometry import PageTransform, Rect

HIDDEN = "\x00"  # stands in for glyphs outside the visible page; matches nothing
SOFT_HYPHENS = {"­", "\x02"}  # pdfium reports a soft hyphen at a line end as U+0002


class PdfInputError(Exception):
    """The file is missing, unreadable, encrypted or not a PDF."""


@dataclass(frozen=True)
class Glyph:
    char: str
    box: Rect | None  # None for whitespace and characters pdfium generated
    angle: float  # radians; 0 for upright text
    visible: bool


@dataclass(frozen=True)
class Match:
    page: int  # 1-based
    rect: Rect
    angle: float  # largest absolute glyph angle in the match, radians


@dataclass
class Page:
    number: int  # 1-based
    visible: Rect  # crop box clipped to the media box: the area a viewer shows
    media: Rect
    rotation: int  # degrees, from /Rotate
    object_count: int
    image_count: int
    glyphs: list[Glyph] = field(repr=False)

    @property
    def width(self) -> float:
        return self.visible.width

    @property
    def height(self) -> float:
        return self.visible.height

    @property
    def text(self) -> str:
        """Visible text as pdfium extracted it, with \\n between lines."""
        out = "".join(g.char if g.visible else "" for g in self.glyphs)
        return out.replace("\r\n", "\n").replace("\r", "\n").strip()

    @property
    def char_count(self) -> int:
        """Visible, non-whitespace characters on the page."""
        return sum(1 for g in self.glyphs if g.visible and g.box is not None)

    @property
    def unsupported_reason(self) -> str | None:
        if self.rotation % 360:
            return f"page rotated by {self.rotation % 360} degrees"
        if self.char_count == 0 and self.object_count > 0:
            if self.image_count:
                return "no text layer (image-only page, probably scanned)"
            return "no text layer (content without extractable text)"
        return None

    @cached_property
    def _search_index(self) -> tuple[str, list[int]]:
        chars: list[str] = []
        owners: list[int] = []
        for i, glyph in enumerate(self.glyphs):
            piece = normalise_char(glyph.char) if glyph.visible else HIDDEN
            for ch in piece:
                if ch == " " and (not chars or chars[-1] == " "):
                    continue
                chars.append(ch)
                owners.append(i)
        return "".join(chars), owners

    def find(self, needle: str) -> list[Match]:
        """Every whole-word occurrence of an already normalised needle on this page."""
        if not needle:
            return []
        hay, owners = self._search_index
        found: list[Match] = []
        start = 0
        while (i := hay.find(needle, start)) >= 0:
            j = i + len(needle)
            start = i + 1
            if needle[0].isalnum() and i > 0 and hay[i - 1].isalnum():
                continue
            if needle[-1].isalnum() and j < len(hay) and hay[j].isalnum():
                continue
            glyphs = [self.glyphs[k] for k in sorted(set(owners[i:j]))]
            boxes = [g.box for g in glyphs if g.box is not None]
            if not boxes:
                continue
            rect = boxes[0]
            for box in boxes[1:]:
                rect = rect.union(box)
            angle = max(abs(g.angle) for g in glyphs if g.box is not None)
            found.append(Match(self.number, rect, angle))
        return found


def normalise_char(ch: str) -> str:
    if ch in SOFT_HYPHENS:
        return ""
    folded = unicodedata.normalize("NFKC", ch)
    if folded.isspace():
        return " "
    return "".join(" " if c.isspace() else c for c in folded)


def normalise_text(text: str) -> str:
    """Normalise an anchor string the same way page text is normalised."""
    out: list[str] = []
    for ch in text:
        for c in normalise_char(ch):
            if c == " " and (not out or out[-1] == " "):
                continue
            out.append(c)
    return "".join(out).strip()


class Document:
    """An open PDF: page text geometry plus rendering. Use as a context manager."""

    def __init__(self, path: Path, pdf: pdfium.PdfDocument):
        self.path = path
        self._pdf = pdf
        self.pages: list[Page] = [_read_page(pdf, i) for i in range(len(pdf))]

    def __enter__(self) -> Document:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._pdf.close()

    def transform(self, page_number: int, scale: float) -> PageTransform:
        return PageTransform(self.pages[page_number - 1].visible, scale)

    def render(self, page_number: int, scale: float) -> Image.Image:
        page = self._pdf[page_number - 1]
        try:
            return page.render(scale=scale).to_pil().convert("RGB")
        finally:
            page.close()

    def find(self, needle: str) -> list[Match]:
        matches: list[Match] = []
        for page in self.pages:
            matches.extend(page.find(needle))
        return matches


def open_document(path: str | Path) -> Document:
    path = Path(path)
    if not path.exists():
        raise PdfInputError(f"{path}: file not found")
    if not path.is_file():
        raise PdfInputError(f"{path}: not a file")
    try:
        pdf = pdfium.PdfDocument(path)
    except pdfium.PdfiumError as exc:
        raise PdfInputError(f"{path}: cannot open as PDF ({exc})") from exc
    try:
        if len(pdf) == 0:
            raise PdfInputError(f"{path}: the PDF has no pages")
        return Document(path, pdf)
    except BaseException:
        pdf.close()
        raise


def _read_page(pdf: pdfium.PdfDocument, index: int) -> Page:
    page = pdf[index]
    try:
        media = Rect(*page.get_mediabox())
        visible = Rect(*page.get_bbox())
        rotation = page.get_rotation()
        object_count = pdfium_c.FPDFPage_CountObjects(page.raw)
        image_count = sum(
            1
            for i in range(object_count)
            if pdfium_c.FPDFPageObj_GetType(pdfium_c.FPDFPage_GetObject(page.raw, i))
            == pdfium_c.FPDF_PAGEOBJ_IMAGE
        )
        textpage = page.get_textpage()
        try:
            glyphs = _read_glyphs(textpage, visible)
        finally:
            textpage.close()
    finally:
        page.close()
    return Page(index + 1, visible, media, rotation, object_count, image_count, glyphs)


def _read_glyphs(textpage: pdfium.PdfTextPage, visible: Rect) -> list[Glyph]:
    raw = textpage.raw
    glyphs: list[Glyph] = []
    for i in range(textpage.count_chars()):
        code = pdfium_c.FPDFText_GetUnicode(raw, i)
        ch = chr(code) if 0 < code < 0x110000 else ""
        generated = pdfium_c.FPDFText_IsGenerated(raw, i) == 1
        if not ch or ch.isspace() or generated:
            glyphs.append(Glyph(ch if ch.isspace() or generated else "", None, 0.0, True))
            continue
        box = Rect(*textpage.get_charbox(i, loose=True))
        angle = pdfium_c.FPDFText_GetCharAngle(raw, i)
        angle = 0.0 if angle < 0 or math.isnan(angle) else _signed_angle(angle)
        cx, cy = box.center
        glyphs.append(Glyph(ch, box, angle, visible.contains_point(cx, cy)))
    return glyphs


def _signed_angle(angle: float) -> float:
    """pdfium reports 0..2*pi; fold to -pi..pi so a hair under 2*pi reads as upright."""
    return angle - 2 * math.pi if angle > math.pi else angle
