"""Rectangles in PDF space and the transform from PDF points to raster pixels.

PDF user space has its origin at the bottom-left and y grows upwards. A raster
image has its origin at the top-left and y grows downwards. The visible page is
the crop box (intersected with the media box), which need not start at (0, 0):
a page cropped 25 mm from the left shows user-space x = 70.87 pt at pixel 0.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Rect:
    """A rectangle in PDF user space, in points, with y pointing up."""

    left: float
    bottom: float
    right: float
    top: float

    @property
    def width(self) -> float:
        return self.right - self.left

    @property
    def height(self) -> float:
        return self.top - self.bottom

    @property
    def center(self) -> tuple[float, float]:
        return ((self.left + self.right) / 2, (self.bottom + self.top) / 2)

    def union(self, other: Rect) -> Rect:
        return Rect(
            min(self.left, other.left),
            min(self.bottom, other.bottom),
            max(self.right, other.right),
            max(self.top, other.top),
        )

    def contains_point(self, x: float, y: float) -> bool:
        return self.left <= x <= self.right and self.bottom <= y <= self.top

    def as_list(self, digits: int = 2) -> list[float]:
        return [round(v, digits) for v in (self.left, self.bottom, self.right, self.top)]


@dataclass(frozen=True)
class PixelRect:
    """A rectangle in raster pixels, origin top-left, y pointing down."""

    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    def expanded(self, by: float) -> PixelRect:
        return PixelRect(self.x0 - by, self.y0 - by, self.x1 + by, self.y1 + by)

    def rounded(self) -> tuple[int, int, int, int]:
        """Smallest whole-pixel box that covers the rectangle."""
        return (
            math.floor(self.x0),
            math.floor(self.y0),
            math.ceil(self.x1),
            math.ceil(self.y1),
        )


@dataclass(frozen=True)
class PageTransform:
    """Maps PDF user space on one unrotated page to pixels of its rendering.

    ``visible`` is the page's crop box clipped to its media box, which is the
    area a renderer draws. The affine matrix is::

        [ px ]   [ s   0 ] [ x - visible.left ]
        [ py ] = [ 0  -s ] [ y - visible.top  ]

    so the crop offset is removed first and the vertical axis is flipped.
    """

    visible: Rect
    scale: float

    def point(self, x: float, y: float) -> tuple[float, float]:
        return ((x - self.visible.left) * self.scale, (self.visible.top - y) * self.scale)

    def rect(self, r: Rect) -> PixelRect:
        x0, y0 = self.point(r.left, r.top)
        x1, y1 = self.point(r.right, r.bottom)
        return PixelRect(x0, y0, x1, y1)

    def inverse_point(self, px: float, py: float) -> tuple[float, float]:
        return (px / self.scale + self.visible.left, self.visible.top - py / self.scale)

    @property
    def pixel_size(self) -> tuple[int, int]:
        """Bitmap size pdfium produces for this page and scale."""
        return (
            math.ceil(self.visible.width * self.scale),
            math.ceil(self.visible.height * self.scale),
        )


A4_PT = (595.28, 841.89)
LETTER_PT = (612.0, 792.0)


def paper_name(width: float, height: float, tolerance: float = 1.5) -> str:
    """Name the paper size of a visible page area, if it is a common one."""
    for name, (w, h) in (("A4", A4_PT), ("Letter", LETTER_PT)):
        if abs(width - w) <= tolerance and abs(height - h) <= tolerance:
            return name
        if abs(width - h) <= tolerance and abs(height - w) <= tolerance:
            return f"{name} landscape"
    return "custom size"
