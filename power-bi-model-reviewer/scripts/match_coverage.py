#!/usr/bin/env python3
"""Match requirement rows to the model and classify coverage.

    match_coverage.py <evidence-core.json> <requirements.json> <output-dir>

Per row:
  COVERED               a matching measure exists and is bound in a supplied report visual
  DEFINED_NOT_SURFACED  a matching measure exists but no supplied visual or filter uses it
  ABSENT                no matching measure, but the required dimensions are available in the model
  NOT_FEASIBLE          no matching measure and at least one required dimension has no candidate table

Matching is by the reviewer's `matched_measure` when set, else exact normalised name, else token overlap
between the KPI name/definition and measure names and derived meanings. Anything below exact is a
CANDIDATE match the reviewer confirms by setting `matched_measure`. Every row carries its provenance and
basis from the requirements record, so a WEB_RESEARCH row can never read as a client requirement.
Writes coverage.json and coverage.md; also validates the requirements file against its schema.
"""
from __future__ import annotations
import argparse, json, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_review_outputs import schema_errors  # noqa: E402

STOP = {'of', 'the', 'and', 'vs', 'versus', 'to', 'by', 'per', 'in', 'a', 'an', 'for', 'this', 'year', 'date', 'as', 'at', 'with'}
SYN = {'ytd': 'yeartodate', 'py': 'prioryear', 'prior': 'prioryear', 'previous': 'prioryear', 'last': 'prioryear', 'ly': 'prioryear', 'budget': 'budget', 'plan': 'budget', 'planned': 'budget',
       'forecast': 'forecast', 'actual': 'actual', 'actuals': 'actual', 'spend': 'amount', 'spent': 'amount', 'cost': 'amount', 'costs': 'amount', 'expense': 'amount', 'expenses': 'amount',
       'amounts': 'amount', 'value': 'amount', 'variance': 'variance', 'var': 'variance', 'diff': 'variance', 'difference': 'variance', 'pct': 'percent', '%': 'percent', 'percentage': 'percent',
       'count': 'count', 'number': 'count', 'headcount': 'headcount', 'fte': 'headcount', 'ftes': 'headcount', 'sum': 'total', 'mtd': 'monthtodate', 'qtd': 'quartertodate', 'rate': 'rate',
       'average': 'average', 'avg': 'average', 'mean': 'average'}
# period and arithmetic qualifiers discriminate between measures that share a base, so they weigh double
QUALIFIER = {'yeartodate', 'prioryear', 'monthtodate', 'quartertodate', 'percent', 'variance', 'budget', 'forecast', 'count', 'average', 'rate'}


def tokens(s):
    out = set()
    for t in re.findall(r'[a-z0-9%]+', (s or '').lower()):
        if t in STOP:
            continue
        out.add(SYN.get(t, t))
    return out


def weight(ts):
    return sum(2 if t in QUALIFIER else 1 for t in ts)


def score_match(kpi, definition, mname, mdesc):
    """Weighted Jaccard on names, plus a small bonus for definition/description overlap."""
    a, b = tokens(kpi), tokens(mname)
    if not a or not b:
        return 0.0
    base = weight(a & b) / weight(a | b)
    da, db = tokens(definition) - a, tokens(mdesc) - b
    bonus = 0.15 * (len((a | da) & (b | db)) - len(a & b)) / max(1, len(a | da)) if (da or db) else 0.0
    return min(1.0, base + max(0.0, bonus))


def norm_name(s):
    return re.sub(r'[^a-z0-9]', '', (s or '').lower())


def dim_candidates(core, dim):
    """Tables or columns whose name matches a required dimension word."""
    d = norm_name(dim)
    hits = []
    for t in core['tables']:
        n = norm_name(re.sub(r'^(dim|fact|bridge)', '', t['name'], flags=re.I))
        if d and (d == n or d in n or n in d):
            hits.append(f"table {t['name']}")
    for c in core['columns']:
        if d and d == norm_name(c['name']):
            hits.append(f"{c['table']}[{c['name']}]")
    return hits


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('evidence_core')
    ap.add_argument('requirements')
    ap.add_argument('output_dir')
    ap.add_argument('--min-overlap', type=float, default=0.5)
    args = ap.parse_args()
    core = json.loads(Path(args.evidence_core).read_text(encoding='utf-8'))
    req = json.loads(Path(args.requirements).read_text(encoding='utf-8'))
    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    schema_path = Path(__file__).resolve().parent.parent / 'schemas' / 'requirements.schema.json'
    errs = schema_errors(req, json.loads(schema_path.read_text(encoding='utf-8'))) if schema_path.exists() else []
    # ownership is role-first and provenance-bound: a researched benchmark may say who typically owns a KPI,
    # never who owns it at this client
    for r in req.get('rows', []) if not errs else []:
        if r.get('provenance') != 'SUPPLIED' and (r.get('accountable_role') or r.get('named_owner')):
            errs.append(f"{r.get('requirement_id')}: accountable_role and named_owner are for SUPPLIED rows only; use typical_owner_role on a {r.get('provenance')} row")
        if r.get('provenance') == 'SUPPLIED' and r.get('typical_owner_role'):
            errs.append(f"{r.get('requirement_id')}: typical_owner_role is for researched rows; a SUPPLIED row states accountable_role")
    if errs:
        (out / 'coverage.json').write_text(json.dumps({'status': 'INVALID_REQUIREMENTS', 'errors': errs}, indent=2), encoding='utf-8')
        print(json.dumps({'status': 'INVALID_REQUIREMENTS', 'errors': errs[:10]}))
        return 2
    measures = core['measures']
    bound = {b['resolved_object_id'] for b in core['report_bindings'] if b.get('resolved_object_id')} | {f.get('resolved_object_id') for f in core['report_filters'] if f.get('resolved_object_id')}
    has_reports = bool(core['reports'])
    controls = [r for r in core.get('runtime_evidence', []) if str(r.get('test_id') or '').startswith('T-CTRL')]
    rows = []
    for r in req['rows']:
        want = tokens(r['kpi']) | tokens(r.get('definition') or '')
        match, basis, score = None, None, 0.0
        if r.get('matched_measure'):
            match = next((m for m in measures if m['name'] == r['matched_measure']), None)
            basis = 'REVIEWER_CONFIRMED' if match else None
        if not match:
            match = next((m for m in measures if norm_name(m['name']) == norm_name(r['kpi'])), None)
            basis = 'EXACT_NAME' if match else None
        if not match and want:
            best = None
            for m in measures:
                sc = score_match(r['kpi'], r.get('definition'), m['name'], m.get('description'))
                if sc > score:
                    best, score = m, sc
            if best and score >= args.min_overlap:
                match, basis = best, 'TOKEN_OVERLAP'
        ctrl = [c for c in controls if tokens(c.get('subject') or '') & tokens(r['kpi'])] if controls else []
        dims = {d: dim_candidates(core, d) for d in (r.get('required_dimensions') or [])}
        missing = [d for d, hits in dims.items() if not hits]
        if match:
            status = 'COVERED' if match['id'] in bound else 'DEFINED_NOT_SURFACED'
        else:
            status = 'NOT_FEASIBLE' if missing else 'ABSENT'
        confidence = 'CONFIRMED' if basis in ('REVIEWER_CONFIRMED', 'EXACT_NAME') else ('CANDIDATE' if match else None)
        rows.append({'requirement_id': r['requirement_id'], 'kpi': r['kpi'], 'decision': r.get('decision'), 'question': r.get('question'), 'definition': r.get('definition'),
                     'required_grain': r.get('required_grain'), 'cadence': r.get('cadence'), 'threshold_or_action': r.get('threshold_or_action'), 'status': status, 'match_confidence': confidence, 'match_basis': basis,
                     'match_score': round(score, 2) if basis == 'TOKEN_OVERLAP' else None, 'matched_measure': f"[{match['name']}]" if match else None, 'matched_measure_id': match['id'] if match else None,
                     'surfaced_in': sorted({f"{b.get('page')} / {b.get('visual')}" for b in core['report_bindings'] if match and b.get('resolved_object_id') == match['id']}) if match else [],
                     'required_dimensions': dims, 'missing_dimensions': missing, 'provenance': r['provenance'], 'basis': r['basis'], 'source_tier': r.get('source_tier'),
                     'accountable_role': r.get('accountable_role'), 'named_owner': r.get('named_owner'), 'typical_owner_role': r.get('typical_owner_role'), 'locator': r.get('locator'),
                     'control_evidence': [{'test_id': c.get('test_id'), 'status': c.get('status'), 'id': c['id']} for c in ctrl],
                     'note': ('no report supplied: COVERED cannot be established; DEFINED_NOT_SURFACED means defined in the model' if (match and not has_reports) else None)})
    counts = {s: sum(1 for x in rows if x['status'] == s) for s in ('COVERED', 'DEFINED_NOT_SURFACED', 'ABSENT', 'NOT_FEASIBLE')}
    unconfirmed = [x['requirement_id'] for x in rows if x['match_confidence'] == 'CANDIDATE']
    payload = {'status': 'OK', 'basis': 'DERIVED', 'requirements_provenance': req['source']['provenance'], 'scope': req['source'].get('scope'), 'documents': req['source'].get('documents', []),
               'searches': req['source'].get('searches', []), 'report_coverage': 'SUPPLIED' if has_reports else 'NONE', 'counts': counts, 'unconfirmed_matches': unconfirmed, 'rows': rows,
               'note': 'A KPI absent from the model against an unconfirmed (WEB_RESEARCH or MODEL_KNOWLEDGE) benchmark is "not found; benchmark unconfirmed", never a defect. CANDIDATE matches need the reviewer to set matched_measure.'}
    (out / 'coverage.json').write_text(json.dumps(payload, indent=2), encoding='utf-8')
    md = ['# Coverage matrix (DERIVED)\n', f"Requirements provenance: **{payload['requirements_provenance']}**" + (f"; scope: {payload['scope']}" if payload['scope'] else '') + '.']
    if payload['documents']:
        md.append('Sources: ' + '; '.join(f"{d['name']}" + (f" ({d.get('kind')}, v{d.get('version')})" if d.get('version') else f" ({d.get('kind')})" if d.get('kind') else '') for d in payload['documents']) + '.')
    if payload['searches']:
        md.append('Searches: ' + '; '.join(f"\"{s['query']}\" retrieved {s['retrieved_on']}" for s in payload['searches']) + '.')
    md.append(f"Report coverage: {payload['report_coverage']}. Counts: " + ', '.join(f'{k} {v}' for k, v in counts.items()) + '.\n')
    md.append('| Req | KPI | Decision | Status | Matched measure | Match | Surfaced in | Missing dimensions | Provenance / basis | Accountable role |\n|---|---|---|---|---|---|---|---|---|---|')
    for x in rows:
        md.append(f"| {x['requirement_id']} | {x['kpi']} | {x['decision'] or '-'} | {x['status']} | {x['matched_measure'] or '-'} | {x['match_confidence'] or '-'}" + (f" ({x['match_basis']}{', ' + str(x['match_score']) if x['match_score'] is not None else ''})" if x['match_basis'] else '') +
                  f" | {', '.join(x['surfaced_in']) or '-'} | {', '.join(x['missing_dimensions']) or '-'} | {x['provenance']} / {x['basis']}" + (f", {x['source_tier']}" if x['source_tier'] else '') + f" | {(x['accountable_role'] or '') + (' (' + x['named_owner'] + ')' if x['named_owner'] else '') or ('typical: ' + x['typical_owner_role'] if x['typical_owner_role'] else '-')} |")
    if unconfirmed:
        md.append(f"\nCandidate matches to confirm by setting `matched_measure`: {', '.join(unconfirmed)}.")
    md.append('\n' + payload['note'])
    (out / 'coverage.md').write_text('\n'.join(md) + '\n', encoding='utf-8')
    print(json.dumps({'output_dir': str(out), **counts, 'unconfirmed': len(unconfirmed)}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
