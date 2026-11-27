"""Highlight placement on a page whose crop box does not start at (0, 0).

tests/fixtures/cropped-a4.pdf is an A4 page (595.92 x 842.88 pt as Chromium
prints it) with a magenta box holding the word "Certifications" in white. The
box spans 114-339 pt across and 171-210 pt down from the page's top-left
corner (fixtures/src/cropped.html). The crop box trims 72 pt on the left,
90 pt at the top, 36 pt on the right and 54 pt at the bottom.

So in the rendering the box must start 42 pt right and 81 pt down from the
crop's corner, and end at 267 pt and 120 pt. At 144 dpi (2 px per pt) that is
the pixel rectangle (84, 162)-(534, 240).

Tolerance: 1 px. pdfium fills a rectangle outward to whole pixels, so a box
whose right edge is exactly at x = 534 also paints column 534: the painted
box measures (84, 162)-(535, 241). An error in the crop offset or the vertical
flip moves the box by 144 px or more.
"""

from __future__ import annotations

import ctypes

import pypdfium2.raw as pdfium_c
import pytest
from PIL import Image, ImageChops

from pageproof.geometry import PageTransform, PixelRect, Rect
from pageproof.pdf import open_document

from .conftest import CROPPED

SCALE = 2.0  # 144 dpi
TOLERANCE_PX = 1.0
PAGE_HEIGHT_PT = 842.88
TRIM_PT = {"left": 72, "top": 90, "right": 36, "bottom": 54}
BOX_PT = Rect(left=114, bottom=PAGE_HEIGHT_PT - 210, right=339, top=PAGE_HEIGHT_PT - 171)
KNOWN_BOX = PixelRect(84, 162, 534, 240)


def mask_bbox(image: Image.Image, keep) -> tuple[int, int, int, int]:
    r, g, b = image.convert("RGB").split()
    masks = [band.point(lambda v, f=f: 255 if f(v) else 0) for band, f in zip((r, g, b), keep, strict=True)]
    bbox = ImageChops.multiply(ImageChops.multiply(masks[0], masks[1]), masks[2]).getbbox()
    assert bbox is not None
    return bbox


def magenta(image: Image.Image) -> tuple[int, int, int, int]:
    return mask_bbox(image, (lambda v: v > 240, lambda v: v < 20, lambda v: v > 240))


def white_ink_inside(image: Image.Image, box: PixelRect) -> tuple[int, int, int, int]:
    x0, y0, x1, y1 = box.rounded()
    crop = image.crop((x0 + 2, y0 + 2, x1 - 2, y1 - 2))
    bx0, by0, bx1, by1 = mask_bbox(crop, (lambda v: v > 200,) * 3)
    return (bx0 + x0 + 2, by0 + y0 + 2, bx1 + x0 + 2, by1 + y0 + 2)


def assert_close(actual, expected: PixelRect, tol: float = TOLERANCE_PX):
    for a, e in zip(actual, (expected.x0, expected.y0, expected.x1, expected.y1), strict=True):
        assert abs(a - e) <= tol, f"{actual} vs {expected}"


@pytest.fixture(scope="module")
def doc():
    with open_document(CROPPED) as d:
        yield d


def test_visible_area_is_the_crop_box(doc):
    page = doc.pages[0]
    assert (page.media.left, page.media.bottom) == (0, 0)
    assert page.media.top == pytest.approx(PAGE_HEIGHT_PT, abs=0.01)
    assert page.visible.left == pytest.approx(TRIM_PT["left"], abs=0.01)
    assert page.visible.bottom == pytest.approx(TRIM_PT["bottom"], abs=0.01)
    assert page.media.right - page.visible.right == pytest.approx(TRIM_PT["right"], abs=0.01)
    assert page.media.top - page.visible.top == pytest.approx(TRIM_PT["top"], abs=0.01)


def test_magenta_box_is_where_the_html_put_it(doc):
    """The known rectangle in PDF space, read from the fill path, not from text."""
    page = doc._pdf[0]
    try:
        paths = []
        for i in range(pdfium_c.FPDFPage_CountObjects(page.raw)):
            obj = pdfium_c.FPDFPage_GetObject(page.raw, i)
            if pdfium_c.FPDFPageObj_GetType(obj) == pdfium_c.FPDF_PAGEOBJ_PATH:
                edges = [ctypes.c_float() for _ in range(4)]
                assert pdfium_c.FPDFPageObj_GetBounds(obj, *edges)
                paths.append(Rect(*(e.value for e in edges)))
    finally:
        page.close()
    [box] = paths
    assert box.as_list() == pytest.approx(BOX_PT.as_list(), abs=0.01)


def test_rendered_image_has_the_transform_size(doc):
    image = doc.render(1, SCALE)
    assert image.size == doc.transform(1, SCALE).pixel_size


def test_known_rectangle_lands_where_the_transform_says(doc):
    mapped = doc.transform(1, SCALE).rect(BOX_PT)
    assert_close((mapped.x0, mapped.y0, mapped.x1, mapped.y1), KNOWN_BOX, tol=0.02)

    painted = magenta(doc.render(1, SCALE))
    assert_close(painted, KNOWN_BOX)
    assert painted == (84, 162, 535, 241)


def test_heading_highlight_sits_inside_the_known_rectangle(doc):
    [match] = doc.find("Certifications")
    highlight = doc.transform(1, SCALE).rect(match.rect)

    outer = KNOWN_BOX.expanded(TOLERANCE_PX)
    assert outer.x0 <= highlight.x0 < highlight.x1 <= outer.x1
    assert outer.y0 <= highlight.y0 < highlight.y1 <= outer.y1
    # 24 CSS px of padding = 18 pt = 36 px from the box's left edge.
    assert highlight.x0 == pytest.approx(KNOWN_BOX.x0 + 36, abs=TOLERANCE_PX)

    # Every white glyph pixel of the word is covered by the highlight.
    ink = white_ink_inside(doc.render(1, SCALE), KNOWN_BOX)
    cover = highlight.expanded(TOLERANCE_PX)
    assert cover.x0 <= ink[0] and ink[2] <= cover.x1
    assert cover.y0 <= ink[1] and ink[3] <= cover.y1


def test_ignoring_the_crop_offset_would_miss_by_a_wide_margin(doc):
    [match] = doc.find("Certifications")
    right = doc.transform(1, SCALE).rect(match.rect)
    naive = PageTransform(doc.pages[0].media, SCALE).rect(match.rect)
    assert naive.x0 - right.x0 == pytest.approx(TRIM_PT["left"] * SCALE)  # 144 px
    assert naive.y0 - right.y0 == pytest.approx(TRIM_PT["top"] * SCALE)  # 180 px


def test_transform_agrees_with_pdfium_page_to_device(doc):
    t = doc.transform(1, SCALE)
    width, height = t.pixel_size
    v = doc.pages[0].visible
    page = doc._pdf[0]
    try:
        dx, dy = ctypes.c_int(), ctypes.c_int()
        for x in (v.left, v.left + 59.5, 300.25, v.right):
            for y in (v.bottom, 400.75, v.top - 33.3, v.top):
                ok = pdfium_c.FPDF_PageToDevice(page.raw, 0, 0, width, height, 0, x, y, dx, dy)
                assert ok
                px, py = t.point(x, y)
                assert abs(px - dx.value) <= 1.0 and abs(py - dy.value) <= 1.0, (x, y)
    finally:
        page.close()


def test_text_outside_the_crop_box_is_not_searchable(doc):
    assert doc.find("Cut by the crop box") == []
    assert doc.pages[0].text == "Certifications\nCloud data engineering, professional level, 2024"
