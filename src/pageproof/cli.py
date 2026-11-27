"""pageproof command line.

    pageproof check resume.pdf --rules rules.yml [--out DIR] [--dpi N] [--no-report]

Exit codes: 0 every rule passed; 1 at least one layout violation; 2 invalid
input, or a rule that could not be evaluated (2 wins over 1).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .check import EXIT_INVALID, CheckResult, Status, check_document
from .pdf import PdfInputError, open_document
from .report import DEFAULT_DPI, document_paper, verdict, write_report
from .rules import RulesError, load_rules


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # argparse exits 2 too; keep the usage short
        self.print_usage(sys.stderr)
        self.exit(EXIT_INVALID, f"pageproof: error: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="pageproof",
        description="Check an exported PDF for section headings stranded away from their body.",
    )
    parser.add_argument("--version", action="version", version=f"pageproof {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="command", parser_class=_Parser)
    check = sub.add_parser(
        "check",
        help="check a PDF against a rules file",
        description="Check a PDF against heading/body rules and write an HTML report.",
        epilog="Exit codes: 0 pass, 1 layout violation, 2 invalid input or unevaluable rules.",
    )
    check.add_argument("pdf", type=Path, help="the PDF to check")
    check.add_argument("--rules", required=True, type=Path, help="YAML rules file")
    check.add_argument(
        "--out",
        type=Path,
        default=Path("pageproof-report"),
        help="directory for report.html and page PNGs (default: ./pageproof-report)",
    )
    check.add_argument(
        "--dpi",
        type=_dpi,
        default=DEFAULT_DPI,
        help=f"resolution of the page images, 36-600 (default: {DEFAULT_DPI})",
    )
    check.add_argument("--no-report", action="store_true", help="only print the result")
    return parser


def _dpi(value: str) -> int:
    try:
        dpi = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected a whole number, got {value!r}") from None
    if not 36 <= dpi <= 600:
        raise argparse.ArgumentTypeError(f"expected 36-600, got {dpi}")
    return dpi


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="backslashreplace")
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command != "check":
        parser.print_help(sys.stderr)
        return EXIT_INVALID
    return run_check(args.pdf, args.rules, None if args.no_report else args.out, args.dpi)


def run_check(pdf: Path, rules: Path, out: Path | None, dpi: int = DEFAULT_DPI) -> int:
    try:
        ruleset = load_rules(rules)
        doc = open_document(pdf)
    except (RulesError, PdfInputError) as exc:
        print(f"pageproof: error: {exc}", file=sys.stderr)
        return EXIT_INVALID

    with doc:
        result = check_document(doc, ruleset)
        print(f"pageproof {__version__}")
        print(f"{pdf}: {len(doc.pages)} {'page' if len(doc.pages) == 1 else 'pages'}, {document_paper(doc)}")
        n = len(ruleset.rules)
        print(f"rules: {rules} ({n} {'rule' if n == 1 else 'rules'})")
        print()
        _print_results(result)
        report = None
        if out is not None:
            try:
                report = write_report(doc, result, str(rules), out, dpi)
            except OSError as exc:
                print(f"pageproof: error: cannot write the report to {out}: {exc}", file=sys.stderr)
                return EXIT_INVALID

    print()
    counts = ", ".join(f"{result.count(s)} {_past(s)}" for s in Status if result.count(s))
    print(counts)
    if report is not None:
        print(f"report: {report}")
    _, summary = verdict(result)
    print(f"exit {result.exit_code}: {summary}")
    return result.exit_code


def _print_results(result: CheckResult) -> None:
    for issue in result.page_issues:
        print(f"  page {issue.page}: {issue.reason}")
    if result.page_issues:
        print()
    width = max(len(r.rule.id) for r in result.results)
    for r in result.results:
        label = r.status.value if r.status is Status.PASS else r.status.value.upper()
        print(f"  {label:<11} {r.rule.id:<{width}}  {r.message}")


def _past(status: Status) -> str:
    return {
        Status.PASS: "passed",
        Status.FAIL: "failed",
        Status.MISSING: "missing",
        Status.AMBIGUOUS: "ambiguous",
        Status.UNSUPPORTED: "unsupported",
    }[status]


if __name__ == "__main__":
    raise SystemExit(main())
