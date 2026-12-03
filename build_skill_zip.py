#!/usr/bin/env python3
"""Build skill.zip, the upload artefact, from power-bi-model-reviewer/.

    python build_skill_zip.py

The test fixtures include a Power BI project, and a Power BI project is nested ten folders deep. Claude's
skill upload refuses an archive that holds a path that deep. So the fixtures travel as one inner archive,
tests/fixtures.zip, which the regression suite unpacks when it runs. Everything else is copied as it is.

The source folder is not changed. Works on Windows, macOS and Linux; needs only Python.
"""
from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SKILL = 'power-bi-model-reviewer'
OUT = ROOT / 'skill.zip'
MAX_FOLDERS = 6          # the upload limit is ten; stay well inside it
STAMP = (2026, 1, 1, 0, 0, 0)  # fixed, so the same source gives the same archive


def wanted(p: Path) -> bool:
    return p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc'


def add(z: zipfile.ZipFile, name: str, data: bytes) -> None:
    info = zipfile.ZipInfo(name, date_time=STAMP)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    z.writestr(info, data)


def main() -> int:
    src = ROOT / SKILL
    if not (src / 'SKILL.md').exists():
        print(f'{src}/SKILL.md not found', file=sys.stderr)
        return 1
    fixtures = src / 'tests' / 'fixtures'
    inner = io.BytesIO()
    n_fix = 0
    with zipfile.ZipFile(inner, 'w') as z:
        for p in sorted(x for x in fixtures.rglob('*') if wanted(x)):
            add(z, 'fixtures/' + p.relative_to(fixtures).as_posix(), p.read_bytes())
            n_fix += 1
    names = []
    with zipfile.ZipFile(OUT, 'w') as z:
        for p in sorted(x for x in src.rglob('*') if wanted(x) and fixtures not in x.parents):
            name = f'{SKILL}/' + p.relative_to(src).as_posix()
            add(z, name, p.read_bytes())
            names.append(name)
        name = f'{SKILL}/tests/fixtures.zip'
        add(z, name, inner.getvalue())
        names.append(name)
    deepest = max(n.count('/') for n in names)
    if deepest > MAX_FOLDERS:
        print(f'a path is {deepest} folders deep; the limit set here is {MAX_FOLDERS}', file=sys.stderr)
        return 1
    print(f'{OUT.name}: {len(names)} files, deepest path {deepest} folders, {n_fix} fixture files inside tests/fixtures.zip, {OUT.stat().st_size:,} bytes')
    return 0


if __name__ == '__main__':
    sys.exit(main())
