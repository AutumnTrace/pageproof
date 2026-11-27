# pageproof

[![CI](https://github.com/AutumnTrace/pageproof/actions/workflows/ci.yml/badge.svg)](https://github.com/AutumnTrace/pageproof/actions/workflows/ci.yml)

A résumé that looks right in the HTML preview can still export to a PDF with a
section heading alone at the bottom of a page; pageproof checks the exported PDF
for headings separated from the first line of their section.

![pageproof's HTML report for resume-broken-a4.pdf. The left panel says "FAIL: exit 1, 1 layout violation" and lists the projects rule first: heading "Projects" on page 1 at [51.0, 55.6, 98.1, 71.2] pt, body "Kestrel Replay" on page 2. The main area shows the end of page 1, where the "Projects" heading is outlined in red with nothing under it, a dashed line labelled "end of page 1 / start of page 2", and the top of page 2, where "Kestrel Replay" is outlined in red. Below that, the full page 1 begins, with the passing headings outlined thinly in green.](docs/media/broken-report.png)

The screenshot is the report pageproof wrote for `examples/resume-broken-a4.pdf`,
opened in Chromium. Nothing in it was edited.

## Try this example

With [uv](https://docs.astral.sh/uv/) installed:

```sh
git clone https://github.com/AutumnTrace/pageproof
cd pageproof
uv run pageproof check examples/resume-broken-a4.pdf --rules examples/rules.yml
```

Then open `pageproof-report/report.html`. Click the red "Projects" heading to
jump to its first body line on page 2. To see the same résumé after the print
CSS fix, run the command with `examples/resume-fixed-a4.pdf`.

Without cloning or installing anything, download
`resume-broken-a4.report.html` from the
[v0.1.0 release](https://github.com/AutumnTrace/pageproof/releases/tag/v0.1.0)
and open it in a browser: the page images are embedded in the file.

## Input and output

A rules file names each heading and the first words of the line that should
follow it ([`examples/rules.yml`](examples/rules.yml)):

```yaml
version: 1
max_gap_pt: 24 # PDF points between the heading's bottom and the body's top
rules:
  - id: projects
    heading: Projects
    body: Kestrel Replay
  # ... four more sections
```

Checking the A4 export of the résumé (on Windows the paths print with
backslashes):

```text
$ pageproof check examples/resume-broken-a4.pdf --rules examples/rules.yml
pageproof 0.1.0
examples/resume-broken-a4.pdf: 2 pages, A4, 595.9 x 842.9 pt
rules: examples/rules.yml (5 rules)

  pass        summary     page 1, gap 11.4 pt (max 24 pt)
  pass        experience  page 1, gap 13.1 pt (max 24 pt)
  FAIL        projects    heading is on page 1, its first body line is on page 2
  pass        education   page 2, gap 13.1 pt (max 24 pt)
  pass        skills      page 2, gap 14.4 pt (max 24 pt)

4 passed, 1 failed
report: pageproof-report/report.html
exit 1: 1 layout violation
```

Each rule passes when the heading text and the body text each occur exactly
once in the document, on the same page, with the body below the heading and at
most `max_gap_pt` points between them. The outcomes are kept apart:

| Outcome | Meaning | Exit code |
| --- | --- | --- |
| `pass` | Both strings found once, layout is right. | 0 if every rule passes |
| `FAIL` | Both strings found once, and they are on different pages, the body is not below the heading, or the gap is too large. | 1 |
| `MISSING` | A string does not occur. | 2 |
| `AMBIGUOUS` | A string occurs more than once, so pageproof cannot tell which one the rule means. | 2 |
| `UNSUPPORTED` | A page has no text layer or is rotated, or the anchor is on rotated text. | 2 |

Exit 2 also covers a missing or unreadable PDF and an invalid rules file, and
it takes precedence over 1: if one rule fails and another could not be
evaluated, the exit code is 2, because the run did not check everything it
was asked to.

The broken, fixed and Letter PDFs were printed by Chromium from one HTML file,
[`fixtures/src/resume.html`](fixtures/src/resume.html), a résumé of an invented
person. The only difference between the broken and the fixed A4 PDF is
[`fixtures/src/print-fix.css`](fixtures/src/print-fix.css):

```css
h2, h3 { break-after: avoid-page; }
.meta, li { break-inside: avoid-page; }
```

The same HTML printed on US Letter without the fix passes: the page is 51 pt
shorter, so the heading is pushed to page 2 together with its section.
[`examples/resume-letter.pdf`](examples/resume-letter.pdf) is kept as that
control. The bug depends on the paper size, which is why the HTML preview never
shows it.

## The key decision: measure the PDF, not the HTML

Pagination only exists after the PDF is produced, so pageproof reads the
finished file and never the HTML or CSS. That keeps it independent of the tool
that made the PDF, and it is why the installed checker needs no browser.

- **Text geometry.** pdfium reports every character with its box in PDF user
  space. pageproof uses the *loose* box (font ascent to descent), so a heading's
  top and bottom do not depend on whether it contains letters like "g" or "l".
- **Anchors are plain strings.** Page text and anchors are normalised the same
  way (Unicode NFKC, soft hyphens removed, every run of whitespace, including
  line breaks, collapsed to one space) and matched case-sensitively on whole
  words. An anchor can span a line break, but not a page break.
- **Pixels go through the page transform.** A renderer draws the crop box (clipped
  to the media box), not the whole media box, and PDF y grows upwards. A point
  maps to the image as `px = (x - crop.left) * s`, `py = (crop.top - y) * s`
  ([`geometry.py`](src/pageproof/geometry.py)). Skipping the crop offset puts a
  highlight on the cropped test page 144 px too far right and 180 px too low,
  which [`tests/test_crop.py`](tests/test_crop.py) checks.

## How it is verified

`uv run pytest` runs 98 tests in about 5 seconds. The acceptance cases from the
design are each a named test:

| Case | Test |
| --- | --- |
| Broken A4: heading on page 1, body on page 2, exit 1 | `tests/test_check.py::test_broken_a4_strands_projects_heading_on_page_one`, `tests/test_cli.py::test_exit_codes_and_result_lines` |
| Fixed A4 passes | `tests/test_check.py::test_fixed_a4_passes_with_heading_and_body_together` |
| Letter control passes without the fix | `tests/test_check.py::test_letter_control_passes_without_the_fix` |
| Duplicate heading is an ambiguous-anchor diagnostic, not a layout failure | `tests/test_check.py::test_duplicate_heading_is_ambiguous_not_a_layout_failure` |
| Missing text is reported apart from layout | `tests/test_check.py::test_missing_text_is_reported_separately` |
| Maximum gap in points | `tests/test_check.py::test_max_gap_is_measured_in_points` |
| Cropped page: highlight against a known rectangle | `tests/test_crop.py` |
| Scanned and rotated pages are unsupported | `tests/test_check.py::test_scanned_pages_make_every_rule_unsupported`, `::test_rotated_page_is_unsupported` |
| Exit 2 wins over 1 | `tests/test_check.py::test_unevaluable_rule_takes_precedence_over_layout_failure`, `tests/test_cli.py::test_unevaluable_rule_wins_over_layout_failure` |
| Results do not depend on PDF timestamps | `tests/test_check.py::test_result_does_not_depend_on_metadata_timestamps` |
| Report opens on page 1 and links the heading to its body | `tests/test_report.py::test_report_opens_on_page_one_with_the_heading_marked`, `::test_heading_links_to_first_body_line_on_page_two` |

The cropped fixture is an A4 page with a magenta box at 114–339 pt across and
171–210 pt down from the top-left corner, holding the word "Certifications". Its
crop box trims 72 pt left, 90 pt top, 36 pt right and 54 pt bottom, so at 144 dpi
the box must appear at pixels (84, 162)–(534, 240) of the rendering. The
tolerance is 1 px: pdfium fills rectangles outward to whole pixels, and the
painted box measures (84, 162)–(535, 241). The test also requires the
"Certifications" highlight to sit inside that rectangle and to cover every white
glyph pixel of the word.

Tests assert page numbers, coordinates and outcomes, never file bytes. One test
rewrites the PDF's `/CreationDate` and `/ModDate` and checks that every result
stays the same.

## Supported scope

- Text-based PDFs with unrotated pages. Any producer should work, but only
  Chromium (Skia) output was tested.
- Single-column layouts. "Below" means a lower position on the page.
- Any paper size. Crop boxes are honoured, and characters whose centre is
  outside the crop box are ignored, as a viewer would hide them.
- Python 3.11 to 3.14. Tested on Windows 11; Linux and macOS are in the CI
  matrix.

### Limitations

- **Every page must have a text layer.** If one page is an image (a scanned
  certificate appended to the CV, say), every rule is `UNSUPPORTED` and the run
  exits 2, even for headings on other pages, because uniqueness can no longer be
  proven. The fix is to check the PDF before appending scans.
- **Rotated pages and rotated text are not checked.** One landscape page stored
  with `/Rotate 90` makes the whole run exit 2.
- **Anchors match exact characters.** If the PDF contains a curly apostrophe
  (’) and the rule a straight one ('), the anchor is `MISSING` rather than
  matched. Case also has to match: a CSS `text-transform: uppercase` heading has
  to be written in capitals in the rules.
- **An anchor cannot cross a page boundary.** A body anchor that starts at the
  foot of page 1 and continues on page 2 is reported `MISSING`, not as a split,
  so keep body anchors to the first few words of a line.
- **No column awareness.** In a two-column layout, a body line lower down in the
  other column passes, although a reader would not see it under the heading.
- **Fonts without a Unicode map.** Text that pdfium cannot map to Unicode, from
  some subset fonts without a ToUnicode table, does not match its anchor, so
  such files report `MISSING` instead of a layout result.

## Commands

| Task | Command |
| --- | --- |
| Set up a dev environment | `uv sync` |
| Run the tests | `uv run pytest` |
| Lint and format check | `uv run ruff check . && uv run ruff format --check .` |
| Demo: broken résumé | `uv run pageproof check examples/resume-broken-a4.pdf --rules examples/rules.yml` |
| Demo: fixed résumé | `uv run pageproof check examples/resume-fixed-a4.pdf --rules examples/rules.yml` |
| All options | `uv run pageproof check --help` |
| Rebuild the fixture PDFs (needs Chromium) | `uv run --group browser python -m playwright install chromium`, then `uv run --group browser python tools/build_fixtures.py` |
| Retake the README screenshot | `uv run --group browser python tools/screenshot_report.py release-assets/resume-broken-a4.report.html docs/media/broken-report.png` |
| Build and smoke-test the release assets | `uv run python tools/build_release.py` |
| Release | Push a `vX.Y.Z` tag that has `docs/releases/vX.Y.Z.md`; `.github/workflows/release.yml` tests, builds and publishes. |

`check` writes `report.html` and `page-N.png` for every marked page into
`--out` (default `./pageproof-report`). `--no-report` only prints the result.
`--dpi` sets the image resolution (default 144). With the report, a check of the
two-page example takes a median of 0.37 s; with `--no-report`, 0.15 s (7 runs
each on an AMD Ryzen 7 9800X3D, Windows 11). The broken report is 735 KB.

Fixture PDFs are committed, so tests and the demo need no browser. Chromium
writes a creation date into each PDF, so a rebuild changes bytes even when no
text moved; `tools/build_fixtures.py` prints where each page ends to compare.

## Install the release

pageproof is not on PyPI. Install the wheel from the release:

```sh
uv tool install https://github.com/AutumnTrace/pageproof/releases/download/v0.1.0/pageproof-0.1.0-py3-none-any.whl
# or: pip install pageproof-0.1.0-py3-none-any.whl
pageproof check your-cv.pdf --rules rules.yml
```

The wheel depends on pypdfium2, Pillow and PyYAML. It does not need Node,
Chromium or Playwright.

## Tested toolchain

Checked on 2026-11-27 from a fresh `git clone` of this repository on
Windows 11 Pro 10.0.26200 (AMD Ryzen 7 9800X3D), with uv 0.13.5. Locked
versions: pypdfium2 5.15.2 (PDFium 159.0.8149.0), Pillow 13.0.0, PyYAML 6.0.4,
pytest 9.2.0, ruff 0.17.6.

| Command | Result |
| --- | --- |
| `uv sync --locked` | Installs the dev group only; Playwright is not installed. |
| `uv run --locked ruff check .` and `ruff format --check .` | Clean. |
| `uv run --locked pytest` (CPython 3.12.15) | 98 passed in 4.1 s. |
| The same on CPython 3.11.17 and 3.14.9 | 98 passed on each. |
| Lowest allowed versions (pypdfium2 5.15.0, Pillow 11.0.0, PyYAML 6.0.2) on 3.11.17 | 98 passed. |
| `uv run pageproof check examples/resume-broken-a4.pdf --rules examples/rules.yml` | `projects` fails, exit 1, report written. |
| The same with `examples/resume-fixed-a4.pdf` | 5 passed, exit 0. |
| `uv run python tools/build_release.py --tag v0.1.0` | Wheel installed into a clean virtual environment; broken exits 1, fixed exits 0; 7 assets with SHA256SUMS. |
| `uv run --group browser python tools/build_fixtures.py` (Playwright 1.65.2, Chrome for Testing 159.0.8154.6) | All six fixtures rebuilt; 98 passed against the rebuilt files. |

The report's links were also clicked in Chromium once: the excerpt's heading
jumps to the body line on page 2, and the body line jumps back. That check is
not part of the test suite.

Not verified yet: the GitHub Actions workflows, which have not run, and Linux
and macOS, which only the CI matrix covers.

## Files

- [`src/pageproof/pdf.py`](src/pageproof/pdf.py): text geometry and anchor search.
- [`src/pageproof/check.py`](src/pageproof/check.py): rule outcomes and exit codes.
- [`src/pageproof/geometry.py`](src/pageproof/geometry.py): the PDF-to-pixel transform.
- [`src/pageproof/report.py`](src/pageproof/report.py): annotated PNGs and the HTML report.
- [`tools/build_fixtures.py`](tools/build_fixtures.py): prints every fixture PDF with Chromium.

## Data and licences

The résumé, its person, employers and projects are invented for this repository.
The cropped, duplicate-heading and scanned fixtures are derived from it or from
[`fixtures/src/cropped.html`](fixtures/src/cropped.html). The code and these
files are MIT licensed ([LICENSE](LICENSE)). The bundled Lato font is under the
SIL Open Font License 1.1; see [`fixtures/src/fonts/`](fixtures/src/fonts/) for
its source and checksums.
