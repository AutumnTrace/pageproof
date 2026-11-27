"""Highlight placement on a page whose crop box does not start at (0, 0).

tests/fixtures/cropped-a4.pdf is an A4 page with a magenta box printed at
40-120 mm across and 60-74 mm down, holding the word "Certifications" in white.
Its crop box trims 25 mm left, 30 mm top, 15 mm right and 20 mm bottom, so in
the rendered image the box must appear 15-95 mm across and 30-44 mm down.
At the default 144 dpi that is the pixel rectangle below.

Tolerance: 1.5 px. pdfium snaps antialiased fill edges to whole pixels, so an
edge at 538.58 px can end at pixel 539; anything beyond 1.5 px is a real offset.
"""

from __future__ import annotations

import ctypes

import pypdfium2.raw as pdfium_c
import pytest
from PIL import Image, ImageChops

from pageproof.geometry import PageTransform, PixelRect, Rect
from pageproof.pdf import open_document

from .conftest import CROPPED

MM = 72 / 25.4
SCALE = 2.0  # 144 dpi
PX_PER_MM = MM * SCALE
TOLERANCE_PX = 1.5
KNOWN_BOX = PixelRect(15 * PX_PER_MM, 30 * PX_PER_MM, 95 * PX_PER_MM, 44 * PX_PER_MM)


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
    assert page.media.left == 0 and page.media.bottom == 0
    assert page.visible.left == pytest.approx(25 * MM, abs=0.01)
    assert page.visible.bottom == pytest.approx(20 * MM, abs=0.01)
    assert page.media.right - page.visible.right == pytest.approx(15 * MM, abs=0.01)
    assert page.media.top - page.visible.top == pytest.approx(30 * MM, abs=0.01)


def test_rendered_image_has_the_transform_size(doc):
    image = doc.render(1, SCALE)
    assert image.size == doc.transform(1, SCALE).pixel_size


def test_known_rectangle_lands_where_the_transform_says(doc):
    image = doc.render(1, SCALE)
    assert_close(magenta(image), KNOWN_BOX)

    # The same rectangle from its page-space coordinates through PageTransform.
    page_top = doc.pages[0].media.top
    box_pt = Rect(40 * MM, page_top - 74 * MM, 120 * MM, page_top - 60 * MM)
    mapped = doc.transform(1, SCALE).rect(box_pt)
    assert_close((mapped.x0, mapped.y0, mapped.x1, mapped.y1), KNOWN_BOX, tol=0.05)


def test_heading_highlight_sits_inside_the_known_rectangle(doc):
    [match] = doc.find("Certifications")
    highlight = doc.transform(1, SCALE).rect(match.rect)

    outer = KNOWN_BOX.expanded(TOLERANCE_PX)
    assert outer.x0 <= highlight.x0 < highlight.x1 <= outer.x1
    assert outer.y0 <= highlight.y0 < highlight.y1 <= outer.y1

    # Every white glyph pixel of the word is covered by the highlight.
    ink = white_ink_inside(doc.render(1, SCALE), KNOWN_BOX)
    cover = highlight.expanded(TOLERANCE_PX)
    assert cover.x0 <= ink[0] and ink[2] <= cover.x1
    assert cover.y0 <= ink[1] and ink[3] <= cover.y1


def test_ignoring_the_crop_offset_would_miss_by_a_wide_margin(doc):
    [match] = doc.find("Certifications")
    naive = PageTransform(doc.pages[0].media, SCALE).rect(match.rect)
    assert naive.x0 - KNOWN_BOX.x0 > 100  # 25 mm at 144 dpi is 141.7 px
    assert naive.y0 - KNOWN_BOX.y0 > 100  # 30 mm is 170.1 px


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
    assert "Cut by the crop box" not in doc.pages[0].text
    assert doc.find("Cut by the crop box") == []
    assert doc.pages[0].text == "Certifications\nCloud data engineering, professional level, 2024"
