#!/usr/bin/env python3
"""Build skill.zip, the upload artefact, from power-bi-model-reviewer/.

    python build_skill_zip.py

The package is the skill as it runs: instructions, references, rules, schemas, scripts and templates. The
regression suite and its fixtures stay in the repository and are left out, for two reasons found the hard
way. Claude's skill upload refuses an archive with a path more than ten folders deep, and a Power BI
project fixture is that deep. It also refuses an archive that holds another archive, so the fixtures cannot
travel zipped inside it.

An installed copy checks itself with scripts/self_check.py, which runs the pipeline on one small synthetic
model. That model is copied into the package as templates/sample-model.bim.

The source folder is not changed. Works on Windows, macOS and Linux; needs only Python.
"""
from __future__ import annotations

import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SKILL = 'power-bi-model-reviewer'
OUT = ROOT / 'skill.zip'
MAX_FOLDERS = 5                 # the upload limit is ten; stay well inside it
ARCHIVES = {'.zip', '.skill', '.plugin', '.tar', '.gz', '.tgz', '.7z', '.rar'}
STAMP = (2026, 1, 1, 0, 0, 0)   # fixed, so the same source gives the same archive


def wanted(p: Path, src: Path) -> bool:
    rel = p.relative_to(src)
    return p.is_file() and '__pycache__' not in rel.parts and p.suffix != '.pyc' and rel.parts[0] != 'tests'


def add(z: zipfile.ZipFile, name: str, data: bytes) -> None:
    info = zipfile.ZipInfo(name, date_time=STAMP)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o644 << 16
    z.writestr(info, data)


def main() -> int:
    src = ROOT / SKILL
    sample = src / 'tests' / 'fixtures' / 'synthetic-model.bim'
    for need in (src / 'SKILL.md', src / 'VERSION', src / 'scripts' / 'self_check.py', sample):
        if not need.exists():
            print(f'{need} not found', file=sys.stderr)
            return 1
    files = {f'{SKILL}/' + p.relative_to(src).as_posix(): p.read_bytes() for p in src.rglob('*') if wanted(p, src)}
    files[f'{SKILL}/templates/sample-model.bim'] = sample.read_bytes()
    problems = [f'{n}: {n.count("/")} folders deep' for n in files if n.count('/') > MAX_FOLDERS]
    problems += [f'{n}: an archive inside the archive' for n in files if Path(n).suffix.lower() in ARCHIVES or files[n][:4] == b'PK\x03\x04']
    if problems:
        print('\n'.join(problems), file=sys.stderr)
        return 1
    with zipfile.ZipFile(OUT, 'w') as z:
        for name in sorted(files):
            add(z, name, files[name])
    version = (src / 'VERSION').read_text(encoding='utf-8').strip()
    print(f'{OUT.name}: version {version}, {len(files)} files, deepest path {max(n.count("/") for n in files)} folders, no nested archives, {OUT.stat().st_size:,} bytes')
    return 0


if __name__ == '__main__':
    sys.exit(main())
