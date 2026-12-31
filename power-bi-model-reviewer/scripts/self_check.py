#!/usr/bin/env python3
"""Smoke test for an installed copy of the skill.

    python3 scripts/self_check.py

Runs the pipeline end to end on the small synthetic model that ships with the skill and checks that each
stage produced what it should. It answers one question: do the scripts work in this environment? It is not
the regression suite. The full suite, with its Power BI project fixtures, lives in the repository and is
run there before a release; the installed package leaves it out because skill uploaders refuse deep folder
trees and nested archives.

Exit code 0 when every stage passes, 1 otherwise.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
S = ROOT / 'scripts'
SAMPLE = next((p for p in (ROOT / 'templates' / 'sample-model.bim', ROOT / 'tests' / 'fixtures' / 'synthetic-model.bim') if p.exists()), None)


def run(*args):
    p = subprocess.run([sys.executable, *[str(a) for a in args]], capture_output=True, text=True, cwd=str(ROOT))
    if p.returncode not in (0, 2, 3):
        raise RuntimeError(f'{Path(str(args[0])).name} failed (exit {p.returncode}): {p.stderr.strip()[-400:]}')
    return p


def load(p):
    return json.loads(Path(p).read_text(encoding='utf-8'))


def main() -> int:
    version = (ROOT / 'VERSION').read_text(encoding='utf-8').strip() if (ROOT / 'VERSION').exists() else 'unknown'
    print(f'Power BI Model Reviewer {version}, Python {sys.version.split()[0]}')
    if SAMPLE is None:
        print('FAIL  sample model not found (templates/sample-model.bim)')
        return 1
    tmp = Path(tempfile.mkdtemp(prefix='pbi-review-selfcheck-'))
    steps, ok = [], True

    def step(name, fn):
        nonlocal ok
        try:
            detail = fn()
            steps.append(('PASS', name, detail))
        except Exception as e:  # report every stage, then fail
            ok = False
            steps.append(('FAIL', name, str(e)))

    src = tmp / 'src'
    src.mkdir()
    shutil.copy(SAMPLE, src / 'model.bim')

    def intake():
        run(S / 'prepare_review_pack.py', src, tmp / 'pack', '--no-gitleaks')
        m = load(tmp / 'pack' / 'manifest.json')
        assert m['status'] == 'READY', m['status']
        return f"intake {m['status']}"

    def core():
        run(S / 'build_evidence_core.py', tmp / 'pack', tmp / 'core.json')
        c = load(tmp / 'core.json')
        assert c['tables'] and c['measures'] and c['relationships'], 'empty evidence core'
        return f"{len(c['tables'])} tables, {len(c['measures'])} measures, {len(c['relationships'])} relationships"

    def rules():
        run(S / 'run_structural_checks.py', tmp / 'core.json', ROOT / 'rules', tmp / 'checks.json')
        k = load(tmp / 'checks.json')
        n = sum(len(load(p)['rules']) for p in sorted((ROOT / 'rules').glob('*.json')))
        assert k['results'], 'no rule results'
        assert not k['skipped'], 'rules that did not run: ' + ', '.join(f"{x['rule_id']} ({x['reason']})" for x in k['skipped'])
        return f"{n} rules loaded, {len(k['results'])} results"

    def maps():
        run(S / 'generate_maps.py', tmp / 'core.json', tmp / 'maps')
        assert any((tmp / 'maps').iterdir()), 'no maps written'
        return f"{len(list((tmp / 'maps').iterdir()))} map files"

    def handover():
        run(S / 'derive_handover.py', tmp / 'core.json', tmp / 'handover')
        assert (tmp / 'handover' / 'handover.json').exists()
        return 'handover derived'

    def coverage():
        run(S / 'match_coverage.py', tmp / 'core.json', ROOT / 'templates' / 'requirements.example.json', tmp / 'coverage')
        assert load(tmp / 'coverage' / 'coverage.json')['rows'], 'no coverage rows'
        return 'coverage matched'

    def passport():
        run(S / 'place_ladders.py', tmp / 'core.json', tmp / 'checks.json', tmp / 'handover', tmp / 'ladders', '--coverage', tmp / 'coverage', '--maps', tmp / 'maps')
        run(S / 'build_passport.py', tmp / 'core.json', tmp / 'checks.json', tmp / 'handover', tmp / 'passport', '--coverage', tmp / 'coverage', '--ladders', tmp / 'ladders')
        assert (tmp / 'passport' / 'passport.json').exists()
        return 'ladders and Passport built'

    def report():
        run(S / 'build_visual_focus.py', tmp / 'core.json', tmp / 'checks.json', tmp / 'focus')
        run(S / 'render_understand_report.py', tmp / 'core.json', tmp / 'checks.json', tmp / 'understand.md', '--handover', tmp / 'handover', '--maps', tmp / 'maps',
            '--coverage', tmp / 'coverage', '--ladders', tmp / 'ladders', '--passport', tmp / 'passport', '--focus', tmp / 'focus')
        text = (tmp / 'understand.md').read_text(encoding='utf-8')
        assert '## Executive assessment' in text or 'Executive assessment' in text, 'report has no executive assessment'
        return f'report rendered, {len(text.splitlines())} lines'

    def guide():
        run(S / 'build_handover_guide.py', tmp / 'core.json', tmp / 'checks.json', tmp / 'guide', '--handover', tmp / 'handover', '--passport', tmp / 'passport')
        page = (tmp / 'guide' / 'handover-guide.html').read_text(encoding='utf-8')
        n = len([p for p in (tmp / 'guide' / 'diagrams').glob('*.svg') if not p.name.endswith('-detail.svg')])
        assert n and page.count('<svg') == n, 'guide has no diagrams'
        code = [p for p in (tmp / 'guide' / 'code').rglob('*') if p.suffix in ('.dax', '.m')]
        assert code and (tmp / 'guide' / 'code' / 'technical-reference.html').exists(), 'code companion was not written'
        return f"handover guide built, {n} diagram(s), {len(list((tmp / 'guide' / 'data').glob('*.csv')))} data files, {len(code)} code files"

    def diff():
        run(S / 'diff_evidence_cores.py', tmp / 'core.json', tmp / 'core.json', tmp / 'diff')
        assert load(tmp / 'diff' / 'diff.json')['breaking'] == []
        return 'diff of a model against itself is empty'

    for name, fn in (('intake', intake), ('evidence core', core), ('rules', rules), ('maps', maps), ('handover', handover), ('coverage', coverage),
                     ('ladders and Passport', passport), ('report', report), ('handover guide', guide), ('diff', diff)):
        step(name, fn)
    for status, name, detail in steps:
        print(f'{status}  {name}: {detail}')
    shutil.rmtree(tmp, ignore_errors=True)
    print('Self-check passed.' if ok else 'Self-check FAILED. Do not use the scripts on a client file until this is resolved.')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
