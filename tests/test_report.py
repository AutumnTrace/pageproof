from __future__ import annotations

import re
from html.parser import HTMLParser

import pytest
from PIL import Image

from pageproof.check import Status, check_document
from pageproof.geometry import PageTransform, Rect
from pageproof.pdf import open_document
from pageproof.report import COLOURS, MARK_PADDING_PT, Mark, annotate, write_report

from .conftest import BROKEN, CROPPED, FIXED, RULES, SCANNED, one_rule


class Collector(HTMLParser):
    """Collects tags with their attributes, in document order."""

    def __init__(self):
        super().__init__()
        self.tags: list[tuple[str, dict[str, str]]] = []
        self.stack: list[str] = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, {k: v or "" for k, v in attrs} | {"_parents": "/".join(self.stack)}))
        if tag not in ("img", "br", "meta"):
            self.stack.append(f"{tag}#{dict(attrs).get('id', '')}")

    def handle_endtag(self, tag):
        while self.stack:
            if self.stack.pop().startswith(tag + "#"):
                break


def write(pdf, rules, out):
    with open_document(pdf) as doc:
        result = check_document(doc, rules)
        return write_report(doc, result, str(RULES), out), result


@pytest.fixture(scope="module")
def broken_report(tmp_path_factory, resume_rules):
    out = tmp_path_factory.mktemp("broken")
    path, _ = write(BROKEN, resume_rules, out)
    html = path.read_text(encoding="utf-8")
    parsed = Collector()
    parsed.feed(html)
    return out, html, parsed.tags


def test_report_is_self_contained(broken_report):
    _, html, tags = broken_report
    srcs = [a["src"] for t, a in tags if "src" in a]
    assert srcs and all(s.startswith("data:image/png;base64,") for s in srcs)
    hrefs = [a["href"] for t, a in tags if "href" in a]
    assert hrefs and all(h.startswith("#") for h in hrefs)
    assert "<script" not in html and "<link" not in html and "@import" not in html


def test_report_opens_on_page_one_with_the_heading_marked(broken_report):
    _, _, tags = broken_report
    main_children = [(t, a) for t, a in tags if a["_parents"] == "html#/body#/main#"]
    first_tag, first = main_children[0]
    assert (first_tag, first["id"]) == ("figure", "excerpt-projects")
    images = [a for t, a in tags if t == "img" and "excerpt-projects" in a["_parents"]]
    assert [img["alt"] for img in images] == [
        "The end of page 1, with the projects anchors outlined",
        "The start of page 2, with the projects anchors outlined",
    ]


def test_heading_links_to_first_body_line_on_page_two(broken_report):
    _, _, tags = broken_report
    marks = {a["id"]: a for t, a in tags if t == "a" and a.get("id", "").startswith("mark-")}
    heading = marks["mark-projects-heading"]
    body = marks["mark-projects-body"]
    assert heading["href"] == "#mark-projects-body"
    assert heading["title"] == "projects: heading. Go to its first body line on page 2."
    assert "figure#page-1" in heading["_parents"]
    assert body["href"] == "#mark-projects-heading"
    assert "figure#page-2" in body["_parents"]
    assert "fail" in heading["class"] and "fail" in body["class"]
    # The overlay sits where the heading is: bottom of page 1, left margin.
    top = float(re.search(r"top:([\d.]+)%", heading["style"]).group(1))
    left = float(re.search(r"left:([\d.]+)%", heading["style"]).group(1))
    assert 89 < top < 93 and 7 < left < 9


def test_report_lists_rule_pages_and_bounds(broken_report):
    _, html, _ = broken_report
    assert "FAIL: exit 1, 1 layout violation" in html
    assert '<a href="#mark-projects-heading">page 1</a> [51.0, 55.6, 98.1, 71.2] pt' in html
    assert '<a href="#mark-projects-body">page 2</a> [51.0, 784.4, 117.8, 797.0] pt' in html
    # Problems are listed before passing rules.
    assert html.index('id="rule-projects"') < html.index('id="rule-summary"')


def test_page_png_has_the_failing_heading_outlined(broken_report, resume_rules):
    out, _, _ = broken_report
    image = Image.open(out / "page-1.png").convert("RGB")
    with open_document(BROKEN) as doc:
        [match] = doc.find("Projects")
        box = doc.transform(1, 2.0).rect(match.rect).expanded(MARK_PADDING_PT * 2.0)
    x0, y0, x1, y1 = box.rounded()
    assert image.getpixel((x0 + 1, (y0 + y1) // 2)) == COLOURS[Status.FAIL]
    assert image.getpixel(((x0 + x1) // 2, y1 - 1)) == COLOURS[Status.FAIL]
    assert image.size == (1192, 1686)


def test_fixed_report_has_no_excerpt_and_both_anchors_on_page_two(tmp_path, resume_rules):
    path, result = write(FIXED, resume_rules, tmp_path)
    html = path.read_text(encoding="utf-8")
    assert result.exit_code == 0
    assert "PASS: exit 0, all rules passed" in html
    assert 'class="excerpt"' not in html
    page2 = html[html.index('id="page-2"') :]
    assert 'id="mark-projects-heading"' in page2 and 'id="mark-projects-body"' in page2


def test_ambiguous_marks_are_numbered_and_link_to_the_rule(tmp_path, resume_rules):
    from .conftest import DUPLICATE

    path, _ = write(DUPLICATE, resume_rules, tmp_path)
    html = path.read_text(encoding="utf-8")
    for n in (1, 2):
        assert f'id="mark-projects-heading-{n}" href="#rule-projects"' in html
    assert "occurs 2 times (pages 1, 2)" in html


def test_scanned_report_shows_the_unreadable_pages(tmp_path, resume_rules):
    path, _ = write(SCANNED, resume_rules, tmp_path)
    html = path.read_text(encoding="utf-8")
    assert "ERROR: exit 2, 2 pages cannot be checked" in html
    assert "Page 1: <span" in html and "no text layer (image-only page, probably scanned)" in html
    assert sorted(p.name for p in tmp_path.glob("page-*.png")) == ["page-1.png", "page-2.png"]


def test_report_is_byte_identical_across_runs(tmp_path, resume_rules):
    a, _ = write(BROKEN, resume_rules, tmp_path / "a")
    b, _ = write(BROKEN, resume_rules, tmp_path / "b")
    assert a.read_bytes() == b.read_bytes()
    assert (tmp_path / "a" / "page-1.png").read_bytes() == (tmp_path / "b" / "page-1.png").read_bytes()


def test_annotate_draws_through_the_crop_transform():
    # A blank canvas the size of the cropped fixture's rendering.
    with open_document(CROPPED) as doc:
        transform = doc.transform(1, 2.0)
        [match] = doc.find("Certifications")
    canvas = Image.new("RGB", transform.pixel_size, "white")
    mark = Mark("cert", "heading", 1, 1, 1, match.rect, Status.FAIL)
    image, boxes = annotate(canvas, transform, [mark])
    [(_, box)] = boxes
    assert box == transform.rect(match.rect).expanded(MARK_PADDING_PT * 2.0)
    x0, y0, x1, y1 = box.rounded()
    assert image.getpixel((x0 + 1, (y0 + y1) // 2)) == COLOURS[Status.FAIL]
    assert image.getpixel((x0 - 3, (y0 + y1) // 2)) == (255, 255, 255)


def test_label_stays_on_the_image_near_the_top_edge():
    transform = PageTransform(Rect(0, 0, 200, 100), 2.0)
    canvas = Image.new("RGB", transform.pixel_size, "white")
    mark = Mark("top", "heading", 1, 1, 1, Rect(5, 90, 60, 99), Status.FAIL)
    image, _ = annotate(canvas, transform, [mark])
    assert image.size == canvas.size  # nothing drawn outside; label moved below the box


def test_missing_anchor_report_has_no_pages(tmp_path):
    path, _ = write(BROKEN, one_rule("Volunteering", "Community work"), tmp_path)
    html = path.read_text(encoding="utf-8")
    assert "No anchor was found on any page" in html
    assert list(tmp_path.glob("page-*.png")) == []


@pytest.mark.parametrize(
    ("heading", "body", "max_gap", "message"),
    [
        ("Projects", "Kestrel Replay", 10, "gap of 13.1 pt on page 2 is more than the 10 pt allowed"),
        ("Education", "Kestrel Replay", 1000, "body is not below the heading on page 2"),
    ],
)
def test_same_page_failure_gets_a_single_excerpt(tmp_path, heading, body, max_gap, message):
    path, result = write(FIXED, one_rule(heading, body, max_gap_pt=max_gap, rule_id="r"), tmp_path)
    assert result.exit_code == 1
    html = path.read_text(encoding="utf-8")
    excerpt = html[html.index('id="excerpt-r"') : html.index("</figure>")]
    assert message in excerpt
    assert excerpt.count("<img") == 1
    assert 'alt="The part of page 2, with the r anchors outlined"' in excerpt
    assert 'class="break"' not in excerpt
