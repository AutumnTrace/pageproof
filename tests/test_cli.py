from __future__ import annotations

import shutil
import subprocess
import sys

import pytest

from pageproof import __version__
from pageproof.cli import main

from .conftest import BROKEN, CROPPED, DUPLICATE, FIXED, LETTER, RULES, SCANNED


def check(capsys, *args):
    code = main(["check", *map(str, args)])
    out, err = capsys.readouterr()
    return code, out, err


@pytest.mark.parametrize(
    ("pdf", "code", "line"),
    [
        (BROKEN, 1, "FAIL        projects    heading is on page 1, its first body line is on page 2"),
        (FIXED, 0, "pass        projects    page 2, gap 13.1 pt (max 24 pt)"),
        (LETTER, 0, "pass        projects    page 2, gap 13.1 pt (max 24 pt)"),
        (DUPLICATE, 2, 'AMBIGUOUS   projects    heading "Projects" occurs 2 times (pages 1, 2)'),
        (SCANNED, 2, "page 1: no text layer (image-only page, probably scanned)"),
    ],
)
def test_exit_codes_and_result_lines(capsys, tmp_path, pdf, code, line):
    got, out, err = check(capsys, pdf, "--rules", RULES, "--out", tmp_path / "report")
    assert got == code
    assert line in out
    assert out.rstrip().splitlines()[-1].startswith(f"exit {code}: ")
    assert err == ""


def test_broken_summary_lines(capsys, tmp_path):
    _, out, _ = check(capsys, BROKEN, "--rules", RULES, "--out", tmp_path)
    lines = out.rstrip().splitlines()
    assert lines[0] == f"pageproof {__version__}"
    assert lines[1].endswith("resume-broken-a4.pdf: 2 pages, A4, 595.9 x 842.9 pt")
    assert lines[-3:] == [
        "4 passed, 1 failed",
        f"report: {tmp_path / 'report.html'}",
        "exit 1: 1 layout violation",
    ]


def test_unevaluable_rule_wins_over_layout_failure(capsys, tmp_path):
    rules = tmp_path / "rules.yml"
    rules.write_text(
        "version: 1\nrules:\n"
        "  - {id: split, heading: Projects, body: Kestrel Replay}\n"
        "  - {id: gone, heading: Volunteering, body: Kestrel Replay}\n",
        encoding="utf-8",
    )
    code, out, _ = check(capsys, BROKEN, "--rules", rules, "--no-report")
    assert code == 2
    assert "FAIL        split" in out
    assert 'MISSING     gone   heading "Volunteering" not found' in out
    assert out.rstrip().endswith("exit 2: 1 rule could not be evaluated")


def test_cropped_fixture_passes(capsys, tmp_path):
    rules = tmp_path / "rules.yml"
    rules.write_text(
        "version: 1\nrules:\n  - id: cert\n    heading: Certifications\n"
        "    body: Cloud data engineering, professional level\n",
        encoding="utf-8",
    )
    code, out, _ = check(capsys, CROPPED, "--rules", rules, "--no-report")
    assert code == 0
    assert "custom size, 487.9 x 698.9 pt" in out
    assert "(1 rule)" in out


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ([BROKEN, "--rules", "nope.yml"], "nope.yml: rules file not found"),
        (["nope.pdf", "--rules", RULES], "nope.pdf: file not found"),
        ([RULES, "--rules", RULES], "cannot open as PDF"),
    ],
)
def test_invalid_input_exits_2_with_message_on_stderr(capsys, tmp_path, args, message):
    code, out, err = check(capsys, *args, "--out", tmp_path / "r")
    assert code == 2
    assert out == ""
    assert err.startswith("pageproof: error: ") and message in err
    assert not (tmp_path / "r").exists()


def test_invalid_rules_file_exits_2(capsys, tmp_path):
    rules = tmp_path / "bad.yml"
    rules.write_text("version: 1\nrules:\n  - heading: Projects\n", encoding="utf-8")
    code, _, err = check(capsys, BROKEN, "--rules", rules, "--no-report")
    assert code == 2
    assert "rules[1].body: expected a non-empty string" in err


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["check"],
        ["check", str(BROKEN)],
        ["check", str(BROKEN), "--rules", str(RULES), "--dpi", "20"],
        ["check", str(BROKEN), "--rules", str(RULES), "--dpi", "high"],
        ["check", str(BROKEN), "--rules", str(RULES), "--colour"],
        ["lint", str(BROKEN)],
    ],
)
def test_bad_invocation_exits_2(capsys, argv):
    with pytest.raises(SystemExit) as exc:
        if main(argv) == 2:  # no subcommand returns instead of exiting
            raise SystemExit(2)
    assert exc.value.code == 2
    assert "usage: pageproof" in capsys.readouterr().err


def test_no_report_writes_nothing(capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    code, out, _ = check(capsys, BROKEN, "--rules", RULES, "--no-report")
    assert code == 1
    assert "report:" not in out
    assert list(tmp_path.iterdir()) == []


def test_report_files_and_stale_pages(capsys, tmp_path):
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "page-7.png").write_bytes(b"old")
    check(capsys, BROKEN, "--rules", RULES, "--out", out_dir)
    assert sorted(p.name for p in out_dir.iterdir()) == ["page-1.png", "page-2.png", "report.html"]


def test_non_ascii_path(capsys, tmp_path):
    copy = tmp_path / "résumé Ana Ionescu.pdf"
    shutil.copy(BROKEN, copy)
    code, out, _ = check(capsys, copy, "--rules", RULES, "--out", tmp_path / "rapport")
    assert code == 1
    assert "résumé Ana Ionescu.pdf: 2 pages" in out


def test_module_entry_point_and_version():
    run = subprocess.run(
        [sys.executable, "-m", "pageproof", "--version"], capture_output=True, text=True, check=False
    )
    assert run.returncode == 0
    assert run.stdout.strip() == f"pageproof {__version__}"


def test_module_entry_point_exit_code(tmp_path):
    run = subprocess.run(
        [sys.executable, "-m", "pageproof", "check", str(BROKEN), "--rules", str(RULES), "--no-report"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 1
    assert "exit 1: 1 layout violation" in run.stdout
