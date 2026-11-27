from __future__ import annotations

import shutil

import pypdfium2 as pdfium
import pytest

from pageproof.check import EXIT_INVALID, EXIT_LAYOUT, EXIT_PASS, Status, check_document
from pageproof.geometry import paper_name
from pageproof.pdf import PdfInputError, open_document
from pageproof.rules import parse_rules

from .conftest import BROKEN, DUPLICATE, FIXED, LETTER, SCANNED, one_rule


def run(pdf, ruleset):
    with open_document(pdf) as doc:
        return check_document(doc, ruleset)


def by_id(result):
    return {r.rule.id: r for r in result.results}


def test_broken_a4_strands_projects_heading_on_page_one(resume_rules):
    result = run(BROKEN, resume_rules)
    rules = by_id(result)

    projects = rules["projects"]
    assert projects.status is Status.FAIL
    assert projects.heading.match.page == 1
    assert projects.body.match.page == 2
    assert projects.message == "heading is on page 1, its first body line is on page 2"
    # The heading is the last thing on page 1: nothing visible sits below it.
    with open_document(BROKEN) as doc:
        lowest = min(g.box.bottom for g in doc.pages[0].glyphs if g.box and g.visible)
    assert projects.heading.match.rect.bottom == pytest.approx(lowest)
    # ...and the body line is the first line of page 2.
    assert projects.body.match.rect.top > 780

    assert {k: r.status for k, r in rules.items() if k != "projects"} == {
        "summary": Status.PASS,
        "experience": Status.PASS,
        "education": Status.PASS,
        "skills": Status.PASS,
    }
    assert result.exit_code == EXIT_LAYOUT


def test_fixed_a4_passes_with_heading_and_body_together(resume_rules):
    result = run(FIXED, resume_rules)
    assert all(r.status is Status.PASS for r in result.results)
    projects = by_id(result)["projects"]
    assert (projects.heading.match.page, projects.body.match.page) == (2, 2)
    assert 0 < projects.gap_pt < 24
    assert result.exit_code == EXIT_PASS


def test_letter_control_passes_without_the_fix(resume_rules):
    with open_document(LETTER) as doc:
        assert paper_name(doc.pages[0].width, doc.pages[0].height) == "Letter"
    result = run(LETTER, resume_rules)
    assert [r.status for r in result.results] == [Status.PASS] * 5
    assert result.exit_code == EXIT_PASS


def test_both_a4_fixtures_are_a4():
    for pdf in (BROKEN, FIXED, DUPLICATE):
        with open_document(pdf) as doc:
            assert [paper_name(p.width, p.height) for p in doc.pages] == ["A4", "A4"]


def test_duplicate_heading_is_ambiguous_not_a_layout_failure(resume_rules):
    result = run(DUPLICATE, resume_rules)
    projects = by_id(result)["projects"]
    assert projects.status is Status.AMBIGUOUS
    assert projects.heading.status == "ambiguous"
    assert [m.page for m in projects.heading.matches] == [1, 2]
    assert projects.message == 'heading "Projects" occurs 2 times (pages 1, 2)'
    assert result.exit_code == EXIT_INVALID


def test_missing_text_is_reported_separately():
    result = run(BROKEN, one_rule("Volunteering", "Kestrel Replay"))
    r = result.results[0]
    assert r.status is Status.MISSING
    assert r.heading.status == "missing" and r.body.status == "found"
    assert r.message == 'heading "Volunteering" not found'
    assert result.exit_code == EXIT_INVALID


def test_missing_and_ambiguous_together_reports_both():
    r = run(BROKEN, one_rule("Data Engineer", "Nowhere to be found")).results[0]
    assert r.status is Status.AMBIGUOUS
    assert r.message == (
        'heading "Data Engineer" occurs 3 times (page 1); body "Nowhere to be found" not found'
    )


def test_unevaluable_rule_takes_precedence_over_layout_failure():
    rs = parse_rules(
        """
version: 1
rules:
  - {id: split, heading: Projects, body: Kestrel Replay}
  - {id: gone, heading: Volunteering, body: Kestrel Replay}
"""
    )
    result = run(BROKEN, rs)
    assert [r.status for r in result.results] == [Status.FAIL, Status.MISSING]
    assert result.exit_code == EXIT_INVALID


@pytest.mark.parametrize(("max_gap", "status"), [(10, Status.FAIL), (13.5, Status.PASS), (0, Status.FAIL)])
def test_max_gap_is_measured_in_points(max_gap, status):
    r = run(FIXED, one_rule("Projects", "Kestrel Replay", max_gap_pt=max_gap)).results[0]
    # Heading bottom 782.36 pt, body top 769.24 pt in the committed fixture.
    assert r.gap_pt == pytest.approx(13.12, abs=0.05)
    assert r.status is status
    if status is Status.FAIL:
        assert r.message == f"gap of 13.1 pt on page 2 is more than the {max_gap:g} pt allowed"


def test_body_above_heading_fails():
    r = run(FIXED, one_rule("Education", "Kestrel Replay", max_gap_pt=1000)).results[0]
    assert r.status is Status.FAIL
    assert r.message.startswith("body is not below the heading on page 2")


def test_anchors_match_whole_words_only():
    with open_document(BROKEN) as doc:
        assert doc.find("Experienc") == []
        assert len(doc.find("Data Engineer")) == 3
        assert len(doc.find("Experience")) == 1


def test_anchor_can_span_a_line_break():
    with open_document(BROKEN) as doc:
        lines = doc.pages[0].text.split("\n")
        # Pick two consecutive lines of the first bullet that wraps.
        i = next(k for k, line in enumerate(lines) if line.startswith("Led the move"))
        needle = f"{lines[i].split()[-1]} {lines[i + 1].split()[0]}"
        matches = doc.find(needle)
        assert len(matches) == 1
        one_line = doc.find(lines[i].split()[-1])[0].rect.height
        assert matches[0].rect.height > 1.5 * one_line


def test_scanned_pages_make_every_rule_unsupported(resume_rules):
    result = run(SCANNED, resume_rules)
    assert [(i.page, i.reason) for i in result.page_issues] == [
        (1, "no text layer (image-only page, probably scanned)"),
        (2, "no text layer (image-only page, probably scanned)"),
    ]
    assert {r.status for r in result.results} == {Status.UNSUPPORTED}
    assert result.results[0].message == (
        "not evaluated: no text layer (image-only page, probably scanned) on pages 1, 2"
    )
    assert result.exit_code == EXIT_INVALID


def test_rotated_page_is_unsupported(tmp_path, resume_rules):
    rotated = tmp_path / "rotated.pdf"
    pdf = pdfium.PdfDocument(FIXED)
    pdf[1].set_rotation(90)
    pdf.save(rotated)
    pdf.close()
    result = run(rotated, resume_rules)
    assert [(i.page, i.reason) for i in result.page_issues] == [(2, "page rotated by 90 degrees")]
    assert result.exit_code == EXIT_INVALID


def test_result_does_not_depend_on_metadata_timestamps(tmp_path, resume_rules):
    data = BROKEN.read_bytes()
    for key in (b"/CreationDate (D:", b"/ModDate (D:"):
        start = data.index(key) + len(key)
        data = data[:start] + b"19990101000000" + data[start + 14 :]
    restamped = tmp_path / "restamped.pdf"
    restamped.write_bytes(data)
    assert restamped.read_bytes() != BROKEN.read_bytes()

    def summary(result):
        return [
            (
                r.rule.id,
                r.status,
                r.message,
                r.heading.match and r.heading.match.rect.as_list(),
                r.body.match and r.body.match.rect.as_list(),
            )
            for r in result.results
        ]

    assert summary(run(restamped, resume_rules)) == summary(run(BROKEN, resume_rules))


def test_unreadable_inputs_raise_pdf_input_error(tmp_path):
    not_pdf = tmp_path / "notes.pdf"
    not_pdf.write_text("this is not a PDF", encoding="utf-8")
    truncated = tmp_path / "truncated.pdf"
    truncated.write_bytes(BROKEN.read_bytes()[:400])
    for path, message in [
        (tmp_path / "missing.pdf", "file not found"),
        (tmp_path, "not a file"),
        (not_pdf, "cannot open as PDF"),
        (truncated, "cannot open as PDF"),
    ]:
        with pytest.raises(PdfInputError, match=message):
            open_document(path)


def test_copied_fixture_gives_same_result(tmp_path, resume_rules):
    copy = tmp_path / "résumé copy.pdf"
    shutil.copy(BROKEN, copy)
    assert run(copy, resume_rules).exit_code == EXIT_LAYOUT
