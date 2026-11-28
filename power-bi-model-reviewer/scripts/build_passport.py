#!/usr/bin/env python3
"""Build the Model Health Passport.

    build_passport.py <core.json> <checks.json> <handover-dir> <output-dir> [--coverage <dir>] [--ladders <dir>] [--previous <passport.json>] [--manifest <manifest.json>]

Eleven elements, each with a condition status derived from evidence: SUPPORTED, CONCERN, MATERIAL_CONCERN,
NOT_TESTED, INSUFFICIENT_EVIDENCE. "Further investigation required" is a legitimate outcome and is what
NOT_TESTED and INSUFFICIENT_EVIDENCE say. No overall score. The passport carries the model identity and
definition hash, review date, adapter and ruleset versions, and the previous passport's identity, so a
repeat review reports the delta per element.
"""
from __future__ import annotations
import argparse, json
from datetime import datetime, timezone
from pathlib import Path


def load(p):
    return json.loads(Path(p).read_text(encoding='utf-8')) if p and Path(p).exists() else None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('core')
    ap.add_argument('checks')
    ap.add_argument('handover')
    ap.add_argument('output_dir')
    ap.add_argument('--coverage')
    ap.add_argument('--ladders')
    ap.add_argument('--previous')
    ap.add_argument('--manifest')
    args = ap.parse_args()
    core = load(args.core)
    checks = load(args.checks) or {'results': []}
    hand = load(Path(args.handover) / 'handover.json') or {}
    cov = load(Path(args.coverage) / 'coverage.json') if args.coverage else None
    lad = load(Path(args.ladders) / 'ladders.json') if args.ladders else None
    prev = load(args.previous)
    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    rules = {}
    for r in checks['results']:
        rules.setdefault(r['rule_id'], []).append(r)
    evr = lambda *rids: [e for rid in rids for r in rules.get(rid, []) for e in r.get('evidence_refs', [])][:4]
    rt = core.get('runtime_evidence', [])
    tests = lambda prefix: [t for t in rt if str(t.get('test_id') or '').startswith(prefix)]
    failed = lambda ts: [t for t in ts if str(t.get('status') or '').upper() == 'FAIL']
    cap = any(a['adapter'] == 'capture-pack' for a in core.get('adapters', []))
    adapters = core.get('adapters', [])
    has_definition = any(a['adapter'] in ('tmdl', 'tmsl') for a in adapters)
    weak = [a for a in adapters if a.get('coverage_status') in ('UNKNOWN', 'RAW_TEXT_ONLY') and a['adapter'] not in ('none',)]
    unresolved_rel = [r for r in core['relationships'] if r.get('resolution') != 'RESOLVED']
    elements = []

    def el(name, status, rationale, evidence):
        elements.append({'element': name, 'status': status, 'rationale': rationale, 'evidence': evidence[:4]})

    # 1 evidence coverage
    if weak or unresolved_rel:
        el('Evidence coverage', 'INSUFFICIENT_EVIDENCE', f"{len(weak)} file(s) at reduced coverage; {len(unresolved_rel)} unresolved relationship(s)", [{'file': a['file']} for a in weak] or [e for r in unresolved_rel for e in r['evidence']])
    elif not has_definition:
        el('Evidence coverage', 'CONCERN', 'semantic-model metadata from the capture pack only; no definition files, so Power Query lineage and source analysis are not in evidence', [{'file': 'capture'}])
    elif not cap:
        el('Evidence coverage', 'CONCERN', 'definition files parsed in full; no capture pack, so nothing is tested against the deployed model', [{'file': 'manifest.json'}])
    else:
        el('Evidence coverage', 'SUPPORTED', 'definition files parsed in full and corroborated by the capture pack', [{'file': 'capture'}])
    # 2 grain
    key_tests = tests('T-KEY')
    if failed(key_tests):
        el('Grain', 'MATERIAL_CONCERN', f"{len(failed(key_tests))} one-side key(s) not unique", [e for t in failed(key_tests) for e in t['evidence']])
    elif key_tests:
        el('Grain', 'SUPPORTED', f"{len(key_tests)} one-side key(s) unique; fact grain still INFERRED from keys", [e for t in key_tests for e in t['evidence']])
    else:
        el('Grain', 'NOT_TESTED', 'grain inferred from keys and names; no uniqueness test has run', [e for t in core['tables'][:1] for e in t['evidence']])
    # 3 relationships
    orphan = tests('T-REL')
    if rules.get('REL-006') or failed(orphan):
        el('Relationships', 'MATERIAL_CONCERN', f"{len(rules.get('REL-006', []))} unresolved endpoint(s); {len(failed(orphan))} orphan/blank-key test(s) failed", evr('REL-006') + [e for t in failed(orphan) for e in t['evidence']])
    elif any(rules.get(r) for r in ('REL-001', 'REL-002', 'REL-005', 'REL-007', 'REL-008')):
        el('Relationships', 'CONCERN', 'candidates for review: ' + ', '.join(f"{r} x{len(rules[r])}" for r in ('REL-001', 'REL-002', 'REL-005', 'REL-007', 'REL-008') if rules.get(r)), evr('REL-001', 'REL-002', 'REL-005', 'REL-007', 'REL-008'))
    elif orphan:
        el('Relationships', 'SUPPORTED', f"no candidates; {len(orphan)} orphan/blank-key tests passed", [e for t in orphan for e in t['evidence']])
    else:
        el('Relationships', 'NOT_TESTED', 'no candidates in the definition; orphan tests have not run', [e for r in core['relationships'][:1] for e in r['evidence']])
    # 4 dimensions and conformance
    shape = ((lad or {}).get('ladders', {}).get('architecture', {}).get('rungs') or [{}])[0].get('evidence', '') if lad else ''
    fa = core.get('filter_analysis') or {}
    mixed = [t for t in core['tables'] if (t.get('role_by_topology') or {}).get('value') == 'snowflake_or_mixed']
    if fa.get('ambiguous_pairs') or fa.get('directed_cycle') or rules.get('REL-004'):
        el('Dimensions and conformance', 'MATERIAL_CONCERN', f"{len(fa.get('ambiguous_pairs', []))} ambiguous table pair(s); fact-to-fact edges {len(rules.get('REL-004', []))}", evr('REL-005', 'REL-004') or [e for t in core['tables'][:1] for e in t['evidence']])
    elif mixed:
        el('Dimensions and conformance', 'CONCERN', f"{len(mixed)} snowflaked or mixed-role table(s)", [e for t in mixed for e in t['evidence']])
    else:
        el('Dimensions and conformance', 'SUPPORTED', 'star or constellation with no ambiguous paths', [e for t in core['tables'][:1] for e in t['evidence']])
    # 5 DAX
    ctrl = tests('T-CTRL')
    if rules.get('DAX-004') or failed(ctrl):
        el('DAX', 'MATERIAL_CONCERN', f"unresolved references {len(rules.get('DAX-004', []))}; control totals failed {len(failed(ctrl))}", evr('DAX-004') + [e for t in failed(ctrl) for e in t['evidence']])
    elif any(rules.get(r) for r in ('DAX-001', 'DAX-002', 'DAX-003', 'DAX-006')):
        el('DAX', 'CONCERN', 'tier-1 DAX candidates: ' + ', '.join(f"{r} x{len(rules[r])}" for r in ('DAX-001', 'DAX-002', 'DAX-003', 'DAX-006') if rules.get(r)), evr('DAX-001', 'DAX-002', 'DAX-003', 'DAX-006'))
    elif ctrl:
        el('DAX', 'SUPPORTED', f"no tier-1 candidates; {len(ctrl)} control total(s) passed", [e for t in ctrl for e in t['evidence']])
    else:
        el('DAX', 'NOT_TESTED', 'no tier-1 candidates; no control total has been reconciled', [e for m in core['measures'][:1] for e in m['evidence']])
    # 6 storage and performance
    stats = any(t.get('statistics') for t in core['tables']) or any(c.get('statistics') for c in core['columns'])
    if not stats:
        el('Storage and performance', 'INSUFFICIENT_EVIDENCE', 'no row counts or cardinality in evidence (capture pack 07/08 not supplied)', [])
    elif any(rules.get(r) for r in ('PERF-002', 'PERF-004')):
        el('Storage and performance', 'CONCERN', 'high-cardinality or bidirectional-on-high-cardinality columns in evidence', evr('PERF-002', 'PERF-004'))
    else:
        el('Storage and performance', 'SUPPORTED', 'statistics present; no high-cardinality candidates', [])
    # 7 refresh and Power Query
    pq = [r for rid in ('PQ-001', 'PQ-002', 'GOV-004', 'GOV-005', 'GOV-006', 'GOV-007') for r in rules.get(rid, [])]
    el('Refresh and Power Query', 'CONCERN' if pq else 'SUPPORTED', (f"{len(pq)} query smell(s): " + ', '.join(sorted({r['rule_id'] for r in pq}))) if pq else 'no folding breakers, error swallowing, hard-coded dates or literal sources in evidence', [e for r in pq for e in r.get('evidence_refs', [])] or [e for q in core['queries'][:1] for e in q['evidence']])
    # 8 security
    identity = [c for c in core['columns'] if __import__('re').search(r'(?:^|[_ ])(upn|email|userprincipalname)$', c['name'] or '', __import__('re').I)]
    if rules.get('MOD-006'):
        el('Security', 'MATERIAL_CONCERN', 'identity columns present and no RLS role', evr('MOD-006'))
    elif core['roles']:
        st = 'CONCERN' if rules.get('REL-008') else 'NOT_TESTED'
        el('Security', st, f"{len(core['roles'])} role(s) defined" + ('; security filtering in both directions is a candidate' if rules.get('REL-008') else '') + '; role impersonation has not been tested', [e for r in core['roles'] for e in r['evidence']])
    elif not identity:
        el('Security', 'INSUFFICIENT_EVIDENCE', 'no roles and no identity columns; the audience model is not in evidence', [])
    else:
        el('Security', 'CONCERN', 'identity columns present, no roles', [e for c in identity for e in c['evidence']])
    # 9 report binding
    if not core['reports']:
        el('Report binding', 'INSUFFICIENT_EVIDENCE', 'no report supplied', [])
    elif rules.get('REP-008'):
        el('Report binding', 'MATERIAL_CONCERN', f"{len(rules['REP-008'])} visual binding(s) reference fields not in the model", evr('REP-008'))
    else:
        el('Report binding', 'SUPPORTED', f"all {len(core['report_bindings'])} bindings resolve", [e for b in core['report_bindings'][:1] for e in b['evidence']])
    # 10 decision coverage
    if not cov:
        el('Decision coverage', 'INSUFFICIENT_EVIDENCE', 'no requirements source resolved; run match_coverage.py', [])
    else:
        sup = [r for r in cov['rows'] if r.get('firm')]
        loose = [r for r in cov['rows'] if not r.get('firm')]
        base = sup or cov['rows']
        cvd = sum(1 for r in base if r['status'] == 'COVERED')
        ratio = cvd / max(1, len(base))
        st = 'SUPPORTED' if ratio >= 0.8 else ('CONCERN' if ratio >= 0.5 else 'MATERIAL_CONCERN')
        if not sup:
            st = 'NOT_TESTED'
        el('Decision coverage', st, f"{cvd}/{len(base)} {'client requirements and confirmed benchmarks' if sup else 'unconfirmed benchmarks'} covered" + (f"; {len(loose)} benchmark(s) unconfirmed" if sup and loose else '') + (f"; {len(cov.get('unconfirmed_matches', []))} match(es) unconfirmed" if cov.get('unconfirmed_matches') else ''), [])
    # 11 open gaps
    gaps = [r for r in (cov or {}).get('rows', []) if r.get('firm') and r['status'] in ('ABSENT', 'NOT_FEASIBLE')] if cov else []
    ladder = hand.get('trust_ladder', [])
    undefined = [l for l in ladder if l['rung'] == 'UNDEFINED']
    if gaps and any(g['status'] == 'NOT_FEASIBLE' for g in gaps):
        el('Open gaps', 'MATERIAL_CONCERN', f"{len(gaps)} client requirement(s) or confirmed benchmark(s) absent, of which {sum(1 for g in gaps if g['status'] == 'NOT_FEASIBLE')} not feasible with the current model; {len(undefined)} measure(s) undefined", [])
    elif gaps or len(undefined) > len(ladder) / 2:
        el('Open gaps', 'CONCERN', f"{len(gaps)} client requirement(s) or confirmed benchmark(s) absent; {len(undefined)}/{len(ladder)} measures undefined", [])
    elif not cov:
        el('Open gaps', 'INSUFFICIENT_EVIDENCE', f"no requirements source; {len(undefined)}/{len(ladder)} measures undefined", [])
    else:
        el('Open gaps', 'SUPPORTED', 'no client requirement or confirmed benchmark absent; most measures defined', [])

    model = (core.get('models') or [{}])[0]
    ruleset = sorted({f"{r['family']}" for r in checks['results']})
    identity = {'model_name': model.get('name'), 'model_format': model.get('format'), 'compatibility_level': model.get('compatibility_level'), 'definition_sha256': model.get('definition_sha256'),
                'reports': [{'name': r.get('name'), 'definition_sha256': r.get('definition_sha256')} for r in core.get('reports', [])],
                'intake_sha256': (core.get('intake') or {}).get('inputs_sha256'), 'review_date': datetime.now(timezone.utc).date().isoformat(), 'core_version': core.get('core_version'),
                'builder_version': core.get('builder_version'), 'checker_version': checks.get('checker_version'), 'rule_families': ruleset, 'capture_pack': cap}
    delta = None
    if prev:
        pe = {e['element']: e['status'] for e in prev.get('elements', [])}
        delta = {'previous_review_date': prev.get('identity', {}).get('review_date'), 'previous_definition_sha256': prev.get('identity', {}).get('definition_sha256'),
                 'definition_changed': prev.get('identity', {}).get('definition_sha256') != identity['definition_sha256'],
                 'changes': [{'element': e['element'], 'before': pe.get(e['element']), 'after': e['status']} for e in elements if pe.get(e['element']) != e['status']],
                 'unchanged': sum(1 for e in elements if pe.get(e['element']) == e['status'])}
    payload = {'passport_version': '1.0.0', 'basis': 'DERIVED', 'identity': identity, 'elements': elements, 'delta': delta,
               'note': 'Condition statuses per element; no overall score. NOT_TESTED and INSUFFICIENT_EVIDENCE mean further investigation required, which is a legitimate outcome.'}
    (out / 'passport.json').write_text(json.dumps(payload, indent=2), encoding='utf-8')
    md = [f"# Model Health Passport: {identity['model_name']}\n",
          f"Definition `{(identity['definition_sha256'] or '')[:16]}`, intake `{(identity['intake_sha256'] or '')[:16]}`, reviewed {identity['review_date']}, core {identity['core_version']}, checker {identity['checker_version']}, "
          f"capture pack {'yes' if cap else 'no'}" + (f"; previous review {delta['previous_review_date']}, definition {'changed' if delta['definition_changed'] else 'unchanged'}" if delta else '') + '.\n',
          '| Element | Status | Rationale |' + (' Previous |' if delta else ''), '|---|---|---|' + ('---|' if delta else '')]
    pe = {e['element']: e['status'] for e in prev.get('elements', [])} if prev else {}
    for e in elements:
        md.append(f"| {e['element']} | {e['status']} | {e['rationale']} |" + (f" {pe.get(e['element'], '-')} |" if delta else ''))
    if delta:
        md.append(f"\nDelta: {len(delta['changes'])} element(s) changed, {delta['unchanged']} unchanged." + (' ' + '; '.join(f"{c['element']} {c['before']} -> {c['after']}" for c in delta['changes']) if delta['changes'] else ''))
    md.append('\n' + payload['note'])
    (out / 'passport.md').write_text('\n'.join(md) + '\n', encoding='utf-8')
    print(json.dumps({'output_dir': str(out), 'statuses': {e['element']: e['status'] for e in elements}, 'delta': (len(delta['changes']) if delta else None)}))


if __name__ == '__main__':
    main()
