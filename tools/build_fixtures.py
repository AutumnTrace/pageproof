"""Regenerate the fixture PDFs from fixtures/src with Playwright's Chromium.

This is a developer command. The checker itself never needs a browser: the PDFs it
produces are committed, so tests and the quick start work from a clean checkout.

    uv run --group browser python -m playwright install chromium   # once
    uv run --group browser python tools/build_fixtures.py

Every PDF comes from the same HTML and the bundled Lato font. Chromium stamps a
creation date and a document ID into each file, so a rebuild changes bytes even
when nothing moved. The summary printed at the end shows where each heading
landed, which is what the tests care about.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "fixtures" / "src"
EXAMPLES = ROOT / "examples"
TEST_FIXTURES = ROOT / "tests" / "fixtures"


# An earlier draft left a second "Projects" heading above Education.
DUPLICATE_HEADING_JS = """
() => {
  const h = document.createElement('h2');
  h.textContent = 'Projects';
  const p = document.createElement('p');
  p.textContent = 'Selected work is listed above.';
  const education = document.getElementById('education');
  education.before(h, p);
}
"""


@dataclass
class Variant:
    out: Path
    html: str
    paper: str
    extra_css: list[str] = field(default_factory=list)
    script: str | None = None
    # Crop box as PDF points trimmed from (left, top, right, bottom).
    crop_pt: tuple[float, float, float, float] | None = None


VARIANTS = [
    Variant(EXAMPLES / "resume-broken-a4.pdf", "resume.html", "A4"),
    Variant(EXAMPLES / "resume-fixed-a4.pdf", "resume.html", "A4", extra_css=["print-fix.css"]),
    Variant(EXAMPLES / "resume-letter.pdf", "resume.html", "Letter"),
    Variant(
        TEST_FIXTURES / "duplicate-heading-a4.pdf",
        "resume.html",
        "A4",
        script=DUPLICATE_HEADING_JS,
    ),
    Variant(TEST_FIXTURES / "cropped-a4.pdf", "cropped.html", "A4", crop_pt=(72, 90, 36, 54)),
]


def print_variants(variants: list[Variant]) -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            for v in variants:
                page = browser.new_page()
                page.goto((SRC / v.html).as_uri())
                for css in v.extra_css:
                    page.add_style_tag(path=str(SRC / css))
                if v.script:
                    page.evaluate(v.script)
                page.evaluate("document.fonts.ready.then(() => document.fonts.size)")
                page.emulate_media(media="print")
                v.out.parent.mkdir(parents=True, exist_ok=True)
                page.pdf(path=str(v.out), format=v.paper, print_background=True)
                page.close()
                if v.crop_pt:
                    apply_crop(v.out, v.crop_pt)
                print(f"wrote {v.out.relative_to(ROOT)}")
        finally:
            browser.close()


def apply_crop(path: Path, trim_pt: tuple[float, float, float, float]) -> None:
    left, top, right, bottom = trim_pt
    pdf = pdfium.PdfDocument(path)
    try:
        page = pdf[0]
        x0, y0, x1, y1 = page.get_mediabox()
        page.set_cropbox(x0 + left, y0 + bottom, x1 - right, y1 - top)
        tmp = path.with_suffix(".tmp.pdf")
        pdf.save(tmp)
    finally:
        pdf.close()
    tmp.replace(path)


def make_scanned(source: Path, out: Path, dpi: int = 100) -> None:
    """Rasterise every page of a text PDF into an image-only PDF, like a scan."""
    pdf = pdfium.PdfDocument(source)
    try:
        images: list[Image.Image] = [
            pdf[i].render(scale=dpi / 72).to_pil().convert("L") for i in range(len(pdf))
        ]
    finally:
        pdf.close()
    images[0].save(out, "PDF", resolution=float(dpi), save_all=True, append_images=images[1:])
    print(f"wrote {out.relative_to(ROOT)} ({len(images)} image-only pages at {dpi} dpi)")


def summarise() -> None:
    sys.path.insert(0, str(ROOT / "src"))
    from pageproof.pdf import open_document

    for path in sorted([*EXAMPLES.glob("*.pdf"), *TEST_FIXTURES.glob("*.pdf")]):
        with open_document(path) as doc:
            print(f"\n{path.relative_to(ROOT)}: {len(doc.pages)} page(s)")
            for page in doc.pages:
                lines = page.text.split("\n")
                print(
                    f"  page {page.number}: {page.width:.1f} x {page.height:.1f} pt, "
                    f"{page.char_count} chars, last line: {lines[-1][:60]!r}"
                )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--summary-only",
        action="store_true",
        help="print the summary of the committed PDFs without rebuilding",
    )
    parser.add_argument(
        "--only",
        action="append",
        metavar="NAME",
        help="rebuild only this fixture, by file name without .pdf (repeatable), e.g. cropped-a4",
    )
    args = parser.parse_args()
    if not args.summary_only:
        variants = [v for v in VARIANTS if not args.only or v.out.stem in args.only]
        if args.only and not variants and "scanned-a4" not in args.only:
            parser.error(f"no fixture named {', '.join(args.only)}")
        if variants:
            print_variants(variants)
        if not args.only or "scanned-a4" in args.only:
            make_scanned(EXAMPLES / "resume-broken-a4.pdf", TEST_FIXTURES / "scanned-a4.pdf")
    summarise()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
