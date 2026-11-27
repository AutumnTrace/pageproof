"""Screenshot an HTML report in Chromium, for the README.

    uv run pageproof check examples/resume-broken-a4.pdf --rules examples/rules.yml
    uv run --group browser python tools/screenshot_report.py pageproof-report/report.html \
        docs/media/broken-report.png

The screenshot is of the report exactly as written by pageproof: nothing is
staged or edited in the page.
"""

from __future__ import annotations

import argparse
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("report", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--width", type=int, default=1360)
    parser.add_argument("--height", type=int, default=860)
    parser.add_argument("--fragment", default="", help="optional #fragment to open, e.g. mark-projects-body")
    args = parser.parse_args()

    from playwright.sync_api import sync_playwright

    url = args.report.resolve().as_uri() + (f"#{args.fragment}" if args.fragment else "")
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": args.width, "height": args.height})
            page.goto(url)
            page.wait_for_load_state("load")
            args.out.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(args.out))
        finally:
            browser.close()
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
