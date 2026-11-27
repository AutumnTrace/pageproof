from __future__ import annotations

import pytest

from pageproof.geometry import PageTransform, PixelRect, Rect, paper_name

MM = 72 / 25.4


def test_transform_removes_crop_offset_and_flips_y():
    # A4 page cropped 25 mm from the left and 30 mm from the top, rendered at 2 px/pt.
    visible = Rect(25 * MM, 20 * MM, 195 * MM, 267 * MM)
    t = PageTransform(visible, scale=2.0)

    # The visible top-left corner is pixel (0, 0); bottom-right is the image size.
    assert t.point(visible.left, visible.top) == pytest.approx((0.0, 0.0))
    assert t.point(visible.right, visible.bottom) == pytest.approx((170 * MM * 2, 247 * MM * 2))

    # A point 40 mm from the page's left edge and 60 mm from its top edge
    # lands 15 mm right and 30 mm down from the crop's corner.
    page_top = 297 * MM
    px, py = t.point(40 * MM, page_top - 60 * MM)
    assert px == pytest.approx(15 * MM * 2)
    assert py == pytest.approx(30 * MM * 2)


def test_rect_maps_top_left_and_bottom_right():
    t = PageTransform(Rect(10, 20, 110, 220), scale=3.0)
    r = t.rect(Rect(left=30, bottom=100, right=60, top=150))
    assert r == PixelRect(x0=60.0, y0=210.0, x1=150.0, y1=360.0)
    assert r.width == 90 and r.height == 150


def test_inverse_point_round_trips():
    t = PageTransform(Rect(70.87, 56.69, 553.4, 757.84), scale=2.0)
    for x, y in [(70.87, 757.84), (130.4, 643.7), (553.4, 56.69)]:
        assert t.inverse_point(*t.point(x, y)) == pytest.approx((x, y))


def test_pixel_size_rounds_up_like_pdfium():
    t = PageTransform(Rect(0, 0, 595.92, 842.88), scale=2.0)
    assert t.pixel_size == (1192, 1686)


def test_pixel_rect_rounding_covers_fractional_edges():
    assert PixelRect(1.2, 2.8, 10.1, 20.0).rounded() == (1, 2, 11, 20)
    assert PixelRect(5, 5, 10, 10).expanded(2) == PixelRect(3, 3, 12, 12)


@pytest.mark.parametrize(
    ("size", "name"),
    [
        ((595.92, 842.88), "A4"),
        ((612, 792), "Letter"),
        ((842.0, 595.0), "A4 landscape"),
        ((482.5, 701.1), "custom size"),
    ],
)
def test_paper_name(size, name):
    assert paper_name(*size) == name
