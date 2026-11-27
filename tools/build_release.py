"""Build the release assets and smoke-test the wheel in a clean virtual environment.

    uv run python tools/build_release.py [--tag v0.1.0] [--out release-assets]

The release workflow runs this same script on the tagged revision:

1. If --tag is given, it must equal "v" + the version in pyproject.toml and
   pageproof/__init__.py.
2. `uv build --wheel` builds the wheel.
3. A new virtual environment outside the repository gets only that wheel and
   its dependencies from PyPI.
4. From a scratch directory, the installed `pageproof` checks copies of the
   broken and fixed PDFs: the broken one must exit 1 with the projects rule
   failing, the fixed one must exit 0.
5. The wheel, both PDFs, the rules file and the two reports produced in step 4
   are copied to the output directory with a SHA256SUMS file.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"


def version() -> str:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    init = (ROOT / "src" / "pageproof" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'__version__ = "([^"]+)"', init)
    if not match or match.group(1) != project:
        sys.exit(
            f"version mismatch: pyproject.toml has {project}, __init__.py has {match and match.group(1)}"
        )
    return project


def run(cmd: list[str], cwd: Path | None = None, expect: int = 0) -> subprocess.CompletedProcess[str]:
    print("$ " + " ".join(str(c) for c in cmd), flush=True)
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", check=False)
    if proc.stdout:
        print(proc.stdout.rstrip())
    if proc.stderr:
        print(proc.stderr.rstrip(), file=sys.stderr)
    if proc.returncode != expect:
        sys.exit(f"expected exit {expect}, got {proc.returncode}: {' '.join(map(str, cmd))}")
    return proc


def venv_bin(venv: Path, name: str) -> Path:
    scripts = venv / ("Scripts" if os.name == "nt" else "bin")
    return scripts / (name + (".exe" if os.name == "nt" else ""))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tag", help="release tag; must match the package version")
    parser.add_argument("--out", type=Path, default=ROOT / "release-assets")
    args = parser.parse_args()

    ver = version()
    if args.tag and args.tag != f"v{ver}":
        sys.exit(f"tag {args.tag} does not match package version {ver}")
    uv = shutil.which("uv") or sys.exit("uv is required on PATH")

    scratch = Path(tempfile.mkdtemp(prefix="pageproof-release-"))
    try:
        dist = scratch / "dist"
        run([uv, "build", "--wheel", "--out-dir", str(dist)], cwd=ROOT)
        [wheel] = list(dist.glob("pageproof-*.whl"))
        if wheel.name != f"pageproof-{ver}-py3-none-any.whl":
            sys.exit(f"unexpected wheel name {wheel.name}")

        venv = scratch / "venv"
        run([uv, "venv", "--python", sys.executable, str(venv)])
        python = venv_bin(venv, "python")
        run([uv, "pip", "install", "--python", str(python), str(wheel)])

        work = scratch / "smoke"
        work.mkdir()
        for name in ("resume-broken-a4.pdf", "resume-fixed-a4.pdf", "rules.yml"):
            shutil.copy(EXAMPLES / name, work / name)

        where = run([str(python), "-c", "import pageproof; print(pageproof.__file__)"], cwd=work)
        if Path(where.stdout.strip()).resolve().is_relative_to(ROOT):
            sys.exit("smoke test imported pageproof from the repository, not from the wheel")

        exe = str(venv_bin(venv, "pageproof"))
        out = run([exe, "--version"], cwd=work).stdout.strip()
        if out != f"pageproof {ver}":
            sys.exit(f"unexpected --version output: {out!r}")

        broken = run(
            [exe, "check", "resume-broken-a4.pdf", "--rules", "rules.yml", "--out", "broken"],
            cwd=work,
            expect=1,
        )
        want = "FAIL        projects    heading is on page 1, its first body line is on page 2"
        if want not in broken.stdout:
            sys.exit("broken check did not report the stranded Projects heading")
        run(
            [exe, "check", "resume-fixed-a4.pdf", "--rules", "rules.yml", "--out", "fixed"],
            cwd=work,
            expect=0,
        )

        for report in (work / "broken" / "report.html", work / "fixed" / "report.html"):
            html = report.read_text(encoding="utf-8")
            if re.search(r'src="(?!data:)', html) or "<script" in html:
                sys.exit(f"{report} is not self-contained")

        if args.out.exists():
            shutil.rmtree(args.out)
        args.out.mkdir(parents=True)
        assets = {
            wheel.name: wheel,
            "resume-broken-a4.pdf": EXAMPLES / "resume-broken-a4.pdf",
            "resume-fixed-a4.pdf": EXAMPLES / "resume-fixed-a4.pdf",
            "rules.yml": EXAMPLES / "rules.yml",
            "resume-broken-a4.report.html": work / "broken" / "report.html",
            "resume-fixed-a4.report.html": work / "fixed" / "report.html",
        }
        lines = []
        for name, src in sorted(assets.items()):
            shutil.copy(src, args.out / name)
            digest = hashlib.sha256((args.out / name).read_bytes()).hexdigest()
            lines.append(f"{digest}  {name}\n")
        (args.out / "SHA256SUMS").write_text("".join(lines), encoding="utf-8", newline="\n")
    finally:
        shutil.rmtree(scratch, ignore_errors=True)

    print(f"\nrelease assets for {ver} in {args.out}:")
    for path in sorted(args.out.iterdir()):
        print(f"  {path.name:34} {path.stat().st_size:>9,} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
