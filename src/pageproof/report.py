"""Annotated page images and a self-contained HTML report.

Pages that hold an anchor, or that could not be checked, are rendered with
pdfium and marked with Pillow in the colour of each rule's outcome. The HTML
puts a link over every mark: a heading links to its body line, a body line back
to its heading. For each layout failure the report opens with an excerpt: the
end of the heading's page and the start of the body's page, one above the other,
which is how a reader meets them on paper.

All images are embedded as data URIs, so report.html is one file that opens
without the PNGs next to it. The PNGs of the marked pages are written as well.
"""

from __future__ import annotations

import base64
import hashlib
import html
import io
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import __version__
from .check import CheckResult, RuleResult, Status, describe_issues
from .geometry import PageTransform, PixelRect, Rect, paper_name
from .pdf import Document

POINTS_PER_INCH = 72
DEFAULT_DPI = 144
MARK_PADDING_PT = 2.0
# How much of the page an excerpt shows above a heading and below a body line.
EXCERPT_ABOVE_PT = 110.0
EXCERPT_BELOW_PT = 60.0

COLOURS: dict[Status, tuple[int, int, int]] = {
    Status.PASS: (26, 127, 55),
    Status.FAIL: (207, 34, 46),
    Status.MISSING: (154, 103, 0),
    Status.AMBIGUOUS: (154, 103, 0),
    Status.UNSUPPORTED: (154, 103, 0),
}


def mark_id(rule_id: str, role: str, occurrence: int = 1, count: int = 1) -> str:
    """HTML id of an anchor's mark; numbered only when the anchor is ambiguous."""
    return f"mark-{rule_id}-{role}" + (f"-{occurrence}" if count > 1 else "")


@dataclass(frozen=True)
class Mark:
    rule_id: str
    role: str  # "heading" or "body"
    occurrence: int  # 1-based; more than one only for ambiguous anchors
    count: int
    page: int
    rect: Rect
    status: Status

    @property
    def dom_id(self) -> str:
        return mark_id(self.rule_id, self.role, self.occurrence, self.count)

    @property
    def label(self) -> str:
        suffix = f" {self.occurrence}/{self.count}" if self.count > 1 else ""
        return f"{self.rule_id}: {self.role}{suffix}"


@dataclass(frozen=True)
class RenderedPage:
    number: int
    image: Image.Image  # annotated
    png: bytes
    marks: tuple[tuple[Mark, PixelRect], ...]
    issue: str | None

    @property
    def size(self) -> tuple[int, int]:
        return self.image.size


@dataclass(frozen=True)
class Crop:
    page: int
    top: int  # pixel rows of the annotated page image
    bottom: int
    png: bytes
    size: tuple[int, int]
    marks: tuple[tuple[Mark, PixelRect], ...]  # the rule's marks inside the crop


@dataclass(frozen=True)
class Excerpt:
    result: RuleResult
    crops: tuple[Crop, ...]


def collect_marks(result: CheckResult) -> list[Mark]:
    marks: list[Mark] = []
    for r in result.results:
        for anchor in (r.heading, r.body):
            n = len(anchor.matches)
            for i, match in enumerate(anchor.matches, start=1):
                marks.append(Mark(r.rule.id, anchor.role, i, n, match.page, match.rect, r.status))
    return marks


def render_pages(doc: Document, result: CheckResult, dpi: int = DEFAULT_DPI) -> list[RenderedPage]:
    scale = dpi / POINTS_PER_INCH
    marks = collect_marks(result)
    issues = {i.page: i.reason for i in result.page_issues}
    pages: list[RenderedPage] = []
    for number in sorted({m.page for m in marks} | set(issues)):
        transform = doc.transform(number, scale)
        image = doc.render(number, scale)
        annotated, boxes = annotate(image, transform, [m for m in marks if m.page == number])
        pages.append(RenderedPage(number, annotated, _png(annotated), tuple(boxes), issues.get(number)))
    return pages


def annotate(
    image: Image.Image, transform: PageTransform, marks: list[Mark]
) -> tuple[Image.Image, list[tuple[Mark, PixelRect]]]:
    """Draw marks on a page image; return the image and each mark's pixel box."""
    scale = transform.scale
    base = image.convert("RGBA")
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    font = _font(round(7.5 * scale))
    boxes: list[tuple[Mark, PixelRect]] = []
    # Passing marks are drawn thin and unlabelled, and first, so problems sit on top.
    for mark in sorted(marks, key=lambda m: m.status is not Status.PASS):
        colour = COLOURS[mark.status]
        box = transform.rect(mark.rect).expanded(MARK_PADDING_PT * scale)
        boxes.append((mark, box))
        x0, y0, x1, y1 = box.rounded()
        if mark.status is Status.PASS:
            width = max(1, round(0.5 * scale))
            draw.rectangle((x0, y0, x1, y1), fill=(*colour, 22), outline=(*colour, 170), width=width)
        else:
            width = max(2, round(1.25 * scale))
            draw.rectangle((x0, y0, x1, y1), fill=(*colour, 40), outline=(*colour, 255), width=width)
            _label(draw, font, mark.label, colour, (x0, y0, x1, y1), base.size)
    out = Image.alpha_composite(base, layer).convert("RGB")
    boxes.sort(key=lambda mb: (mb[1].y0, mb[1].x0))
    return out, boxes


def build_excerpts(pages: list[RenderedPage], result: CheckResult, dpi: int) -> list[Excerpt]:
    """For each layout failure, crop the part of the page(s) a reader would compare."""
    scale = dpi / POINTS_PER_INCH
    by_number = {p.number: p for p in pages}
    excerpts: list[Excerpt] = []
    for r in result.results:
        if r.status is not Status.FAIL:
            continue
        h, b = r.heading.match, r.body.match
        assert h is not None and b is not None
        hp, bp = by_number[h.page], by_number[b.page]
        hbox = _box_of(hp, r.rule.id, "heading")
        bbox = _box_of(bp, r.rule.id, "body")
        above, below = EXCERPT_ABOVE_PT * scale, EXCERPT_BELOW_PT * scale
        rule = r.rule.id
        if h.page != b.page:
            crops = (
                _crop(hp, rule, hbox.y0 - above, hp.size[1]),
                _crop(bp, rule, 0, bbox.y1 + below),
            )
        else:
            crops = (_crop(hp, rule, min(hbox.y0, bbox.y0) - above, max(hbox.y1, bbox.y1) + below),)
        excerpts.append(Excerpt(r, crops))
    return excerpts


def _box_of(page: RenderedPage, rule_id: str, role: str) -> PixelRect:
    target = mark_id(rule_id, role)
    return next(box for mark, box in page.marks if mark.dom_id == target)


def _crop(page: RenderedPage, rule_id: str, top: float, bottom: float) -> Crop:
    w, h = page.size
    t = _blank_row(page.image, max(0, int(top)), step=-1)
    b = _blank_row(page.image, min(h, int(bottom + 0.999)), step=1)
    image = page.image.crop((0, t, w, b))
    marks = tuple((m, box) for m, box in page.marks if m.rule_id == rule_id and box.y1 > t and box.y0 < b)
    return Crop(page.number, t, b, _png(image), image.size, marks)


def _blank_row(image: Image.Image, y: int, step: int, limit: int = 40) -> int:
    """Move a crop edge to the nearest all-white pixel row, so it does not cut a line of text."""
    w, h = image.size
    for i in range(limit):
        row = y + i * step
        if row <= 0 or row >= h:
            return max(0, min(h, row))
        lo = min(band[0] for band in image.crop((0, row, w, row + 1)).getextrema())
        if lo >= 250:
            return row
    return y


def _png(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except (TypeError, OSError):  # Pillow built without FreeType
        return ImageFont.load_default()


def _label(draw, font, text: str, colour, box: tuple[int, int, int, int], size: tuple[int, int]) -> None:
    x0, y0, x1, y1 = box
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    w, h = right - left + 10, bottom - top + 8
    lx = min(max(0, x0), size[0] - w)
    ly = y0 - h if y0 - h >= 0 else min(y1, size[1] - h)
    draw.rectangle((lx, ly, lx + w, ly + h), fill=(*colour, 255))
    draw.text((lx + 5 - left, ly + 4 - top), text, font=font, fill=(255, 255, 255, 255))


def write_report(
    doc: Document,
    result: CheckResult,
    rules_source: str,
    out_dir: Path,
    dpi: int = DEFAULT_DPI,
) -> Path:
    pages = render_pages(doc, result, dpi)
    excerpts = build_excerpts(pages, result, dpi)
    out_dir.mkdir(parents=True, exist_ok=True)
    for stale in out_dir.glob("page-*.png"):
        stale.unlink()
    for page in pages:
        (out_dir / f"page-{page.number}.png").write_bytes(page.png)
    report = out_dir / "report.html"
    report.write_bytes(build_html(doc, result, rules_source, pages, excerpts, dpi).encode("utf-8"))
    return report


def verdict(result: CheckResult) -> tuple[str, str]:
    code = result.exit_code
    if code == 0:
        return "pass", "all rules passed"
    if code == 1:
        n = result.count(Status.FAIL)
        return "fail", f"{n} layout {'violation' if n == 1 else 'violations'}"
    if result.page_issues:
        n = len(result.page_issues)
        return "error", f"{n} {'page' if n == 1 else 'pages'} cannot be checked"
    n = sum(1 for r in result.results if not r.status.evaluable)
    return "error", f"{n} {'rule' if n == 1 else 'rules'} could not be evaluated"


def document_paper(doc: Document) -> str:
    sizes = {(round(p.width, 1), round(p.height, 1)) for p in doc.pages}
    if len(sizes) != 1:
        return "mixed page sizes"
    w, h = next(iter(sizes))
    return f"{paper_name(w, h)}, {w:g} x {h:g} pt"


def build_html(
    doc: Document,
    result: CheckResult,
    rules_source: str,
    pages: list[RenderedPage],
    excerpts: list[Excerpt],
    dpi: int,
) -> str:
    e = html.escape
    kind, summary = verdict(result)
    digest = hashlib.sha256(doc.path.read_bytes()).hexdigest()
    rendered = {p.number for p in pages}

    # Problems first; within each group, the order of the rules file.
    ordered = sorted(result.results, key=lambda r: r.status is Status.PASS)
    rule_items = "\n".join(_rule_item(r, rendered) for r in ordered)
    issues = ""
    if result.page_issues:
        issues = f'<p class="issues">Cannot check: {e(describe_issues(result.page_issues))}.</p>'

    parts = [_excerpt(x, result) for x in excerpts]
    parts += [_figure(p, result) for p in pages]
    if not pages:
        parts.append('<p class="empty">No anchor was found on any page, so no page is shown.</p>')

    counts = ", ".join(f"{result.count(s)} {s.value}" for s in Status if result.count(s))
    return _TEMPLATE.format(
        title=e(f"pageproof: {doc.path.name}, {summary}"),
        kind=kind,
        verdict=e(f"{kind.upper()}: exit {result.exit_code}, {summary}"),
        name=e(doc.path.name),
        pages=len(doc.pages),
        paper=e(document_paper(doc)),
        rules=e(Path(rules_source).name),
        rule_count=len(result.results),
        counts=e(counts),
        digest=digest,
        version=e(__version__),
        dpi=dpi,
        issues=issues,
        rule_items=rule_items,
        main="\n".join(parts),
    )


def _bounds(rect: Rect) -> str:
    return "[" + ", ".join(f"{v:.1f}" for v in rect.as_list()) + "] pt"


def _rule_item(r: RuleResult, rendered: set[int]) -> str:
    e = html.escape
    rows = []
    for anchor in (r.heading, r.body):
        if not anchor.matches:
            where = '<span class="none">not found</span>'
        else:
            n = len(anchor.matches)
            links = []
            for i, m in enumerate(anchor.matches, start=1):
                href = f' href="#{mark_id(r.rule.id, anchor.role, i, n)}"' if m.page in rendered else ""
                links.append(f"<a{href}>page {m.page}</a> {_bounds(m.rect)}")
            where = "<br>".join(links)
        rows.append(f"<dt>{anchor.role}</dt><dd><q>{e(anchor.text)}</q><br>{where}</dd>")
    gap = "n/a" if r.gap_pt is None else f"{r.gap_pt:.1f} pt"
    rows.append(f"<dt>gap</dt><dd>{gap} (max {r.rule.max_gap_pt:g} pt)</dd>")
    return (
        f'<li class="rule {r.status.value}" id="rule-{e(r.rule.id)}">'
        f'<p class="rule-head"><span class="badge">{r.status.value}</span> <b>{e(r.rule.id)}</b></p>'
        f'<p class="msg">{e(r.message)}</p><dl>{"".join(rows)}</dl></li>'
    )


def _link_target(mark: Mark, result: CheckResult) -> tuple[str, str]:
    r = next(x for x in result.results if x.rule.id == mark.rule_id)
    other = r.body if mark.role == "heading" else r.heading
    if mark.count == 1 and len(other.matches) == 1:
        page = other.matches[0].page
        what = "first body line" if other.role == "body" else "heading"
        return "#" + mark_id(mark.rule_id, other.role), f"{mark.label}. Go to its {what} on page {page}."
    return f"#rule-{mark.rule_id}", f"{mark.label}. Go to the rule."


def _overlay(
    mark: Mark, box: PixelRect, result: CheckResult, frame: tuple[int, int, int], with_id: bool
) -> str:
    """A link positioned over a mark, in percentages of the image it sits on."""
    top, w, h = frame
    href, hint = _link_target(mark, result)
    style = (
        f"left:{box.x0 / w * 100:.3f}%;top:{(box.y0 - top) / h * 100:.3f}%;"
        f"width:{box.width / w * 100:.3f}%;height:{box.height / h * 100:.3f}%"
    )
    ident = f' id="{html.escape(mark.dom_id)}"' if with_id else ""
    return (
        f'<a class="mark {mark.status.value}"{ident} href="{html.escape(href)}" style="{style}" '
        f'title="{html.escape(hint)}" aria-label="{html.escape(hint)}"></a>'
    )


def _img(png: bytes, size: tuple[int, int], alt: str) -> str:
    data = base64.b64encode(png).decode("ascii")
    w, h = size
    return f'<img src="data:image/png;base64,{data}" width="{w}" height="{h}" alt="{html.escape(alt)}">'


def _figure(page: RenderedPage, result: CheckResult) -> str:
    w, h = page.size
    links = "".join(_overlay(m, box, result, (0, w, h), with_id=True) for m, box in page.marks)
    caption = f"Page {page.number}"
    if page.issue:
        caption += f': <span class="none">{html.escape(page.issue)}</span>'
    alt = f"Page {page.number} rendered at report resolution, with each anchor outlined"
    return (
        f'<figure class="page" id="page-{page.number}"><figcaption>{caption}</figcaption>'
        f'<div class="sheet" style="aspect-ratio:{w}/{h}">{_img(page.png, page.size, alt)}{links}</div>'
        f"</figure>"
    )


def _excerpt(x: Excerpt, result: CheckResult) -> str:
    e = html.escape
    r = x.result
    body = []
    for i, crop in enumerate(x.crops):
        if i:
            prev = x.crops[i - 1].page
            body.append(f'<div class="break">end of page {prev} / start of page {crop.page}</div>')
        w, h = crop.size
        links = "".join(_overlay(m, box, result, (crop.top, w, h), with_id=False) for m, box in crop.marks)
        where = "end" if (len(x.crops) > 1 and i == 0) else ("start" if len(x.crops) > 1 else "part")
        alt = f"The {where} of page {crop.page}, with the {r.rule.id} anchors outlined"
        image = _img(crop.png, crop.size, alt)
        body.append(f'<div class="sheet crop" style="aspect-ratio:{w}/{h}">{image}{links}</div>')
    return (
        f'<figure class="excerpt" id="excerpt-{e(r.rule.id)}">'
        f'<figcaption><span class="badge fail">fail</span> <b>{e(r.rule.id)}</b>: {e(r.message)}</figcaption>'
        f"{''.join(body)}</figure>"
    )


_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
:root {{ --pass: #1a7f37; --fail: #cf222e; --warn: #9a6700; --ink: #1f2328; --muted: #59636e;
  --line: #d1d9e0; --bg: #f6f8fa; --link: #0969da; color-scheme: light; }}
* {{ box-sizing: border-box; }}
body {{ margin: 0; font: 14px/1.45 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  color: var(--ink); background: var(--bg); display: grid; grid-template-columns: 380px 1fr;
  min-height: 100vh; }}
a {{ color: var(--link); }}
aside {{ background: #fff; border-right: 1px solid var(--line); padding: 20px 20px 28px;
  position: sticky; top: 0; height: 100vh; overflow: auto; }}
main {{ padding: 20px 28px 40px; }}
h1 {{ font-size: 17px; margin: 8px 0 10px; overflow-wrap: anywhere; }}
.verdict {{ display: inline-block; margin: 0; padding: 3px 9px; border-radius: 4px; color: #fff;
  font-weight: 600; font-size: 13px; }}
.verdict.pass {{ background: var(--pass); }} .verdict.fail {{ background: var(--fail); }}
.verdict.error {{ background: var(--warn); }}
.meta {{ display: grid; grid-template-columns: auto 1fr; gap: 2px 10px; margin: 0 0 14px;
  color: var(--muted); font-size: 13px; }}
.meta dt {{ font-weight: 600; }} .meta dd {{ margin: 0; overflow-wrap: anywhere; }}
.issues {{ border-left: 3px solid var(--warn); padding: 4px 10px; background: #fff8c5; }}
ol.rules {{ list-style: none; margin: 0; padding: 0; }}
.rule {{ border: 1px solid var(--line); border-left-width: 4px; border-radius: 6px;
  padding: 8px 10px; margin: 0 0 10px; }}
.rule.pass {{ border-left-color: var(--pass); }} .rule.fail {{ border-left-color: var(--fail); }}
.rule.missing, .rule.ambiguous, .rule.unsupported {{ border-left-color: var(--warn); }}
.rule:target {{ outline: 2px solid var(--link); }}
.rule-head {{ margin: 0; }}
.badge {{ text-transform: uppercase; font-size: 11px; font-weight: 700; letter-spacing: .03em; }}
.pass .badge {{ color: var(--pass); }} .fail .badge, .badge.fail {{ color: var(--fail); }}
.missing .badge, .ambiguous .badge, .unsupported .badge {{ color: var(--warn); }}
.msg {{ margin: 2px 0 6px; }}
.rule dl {{ display: grid; grid-template-columns: auto 1fr; gap: 2px 10px; margin: 0;
  font-size: 12.5px; }}
.rule dt {{ color: var(--muted); }} .rule dd {{ margin: 0; }}
.rule q {{ font-weight: 600; }} .none {{ color: var(--warn); }}
.rule.pass dl {{ display: none; }} .rule.pass:target dl {{ display: grid; }}
.note {{ color: var(--muted); font-size: 12px; }}
figure {{ margin: 0 auto 28px; max-width: 860px; }}
figcaption {{ color: var(--muted); font-size: 13px; margin-bottom: 6px; }}
.excerpt figcaption {{ color: var(--ink); font-size: 14px; }}
.sheet {{ position: relative; width: 100%; background: #fff; box-shadow: 0 1px 4px rgba(0,0,0,.18); }}
.sheet img {{ display: block; width: 100%; height: 100%; }}
.break {{ text-align: center; color: var(--muted); font-size: 12px; padding: 8px 0;
  border-top: 2px dashed var(--line); margin-top: 12px; }}
a.mark {{ position: absolute; display: block; border-radius: 2px; }}
a.mark:hover, a.mark:focus-visible {{ outline: 2px solid var(--link); outline-offset: 2px; }}
a.mark:target {{ outline: 3px solid var(--link); outline-offset: 3px; }}
.empty {{ color: var(--muted); }}
@media (max-width: 900px) {{ body {{ display: block; }}
  aside {{ position: static; height: auto; border-right: 0; border-bottom: 1px solid var(--line); }} }}
</style>
</head>
<body>
<aside>
<p class="verdict {kind}">{verdict}</p>
<h1>{name}</h1>
<dl class="meta">
<dt>Pages</dt><dd>{pages} ({paper})</dd>
<dt>Rules</dt><dd>{rules}: {rule_count} rules, {counts}</dd>
<dt>SHA-256</dt><dd><code>{digest}</code></dd>
<dt>Checked by</dt><dd>pageproof {version}, pages rendered at {dpi} dpi</dd>
</dl>
{issues}
<ol class="rules">
{rule_items}
</ol>
<p class="note">Bounds are [left, bottom, right, top] in PDF points, measured from the
bottom-left corner of the page's media box. Click a marked heading to jump to its first body
line, and a body line to jump back.</p>
</aside>
<main>
{main}
</main>
</body>
</html>
"""
