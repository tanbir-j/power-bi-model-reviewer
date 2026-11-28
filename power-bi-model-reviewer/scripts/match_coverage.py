#!/usr/bin/env python3
"""Match client requirements and benchmarks to the model and classify coverage.

    match_coverage.py <evidence-core.json> <requirements.json> <output-dir>

Per row:
  COVERED               a matching measure exists and is bound in a supplied report visual
  DEFINED_NOT_SURFACED  a matching measure exists but no supplied visual or filter uses it
  ABSENT                no matching measure, but the required dimensions are available in the model
  NOT_FEASIBLE          no matching measure and at least one required dimension has no candidate table

Matching is by the reviewer's `matched_measure` when set, else exact normalised name, else token overlap
between the KPI name/definition and measure names and derived meanings. Anything below exact is a
CANDIDATE match the reviewer confirms by setting `matched_measure`.

The input keeps two lists apart: `requirements` (what the client asked for) and `benchmarks` (what research
or model knowledge suggests). A row is `firm` when it is a client requirement, or a benchmark the client has
confirmed applies (applicability IN_SCOPE with a note). Only firm rows count towards coverage ratios and gaps.
An unconfirmed benchmark that the model lacks is "not found; benchmark unconfirmed", never a defect, and an
out-of-scope benchmark is listed and not classified. Writes coverage.json and coverage.md.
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


GENERIC = {'posting', 'ledger', 'data', 'line', 'history', 'record', 'table', 'transaction', 'register', 'balance', 'entry', 'feed', 'extract', 'system', 'crm', 'erp', 'gl', 'hr',
           'subledger', 'detail', 'schedule', 'list', 'file', 'the', 'of', 'and', 'by', 'per'}


def singular(w):
    if w.endswith('ies') and len(w) > 4:
        return w[:-3] + 'y'
    return w[:-1] if w.endswith('s') and not w.endswith('ss') and len(w) > 3 else w


def data_candidates(core, item):
    """Fact-type tables whose name carries the distinguishing noun of a required data item. Dimensions are
    excluded: a Cost Centre dimension is not evidence that cost postings are in the model."""
    words = [singular(w) for w in re.findall(r'[a-z0-9]+', (item or '').lower())]
    keys = [w for w in words if w not in GENERIC] or words
    hits = []
    for t in core['tables']:
        role = (t.get('role_by_topology') or {}).get('value')
        if role in ('dimension', 'calculation_group') or t.get('is_calculation_group'):
            continue
        n = norm_name(re.sub(r'^(dim|fact|bridge)', '', t['name'], flags=re.I))
        if any(k in n for k in keys):
            hits.append(t['name'])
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
    if isinstance(req, dict) and 'rows' in req:
        errs.append('this file uses the earlier single-list format; split `rows` into `requirements` (what the client asked for) and `benchmarks` (what research suggests)')
    reqs = (req.get('requirements') or []) if isinstance(req, dict) else []
    bms = (req.get('benchmarks') or []) if isinstance(req, dict) else []
    if not errs:
        if not reqs and not bms:
            errs.append('no requirements and no benchmarks: nothing to match')
        seen = set()
        for r in reqs:
            rid = r['requirement_id']
            if rid in seen:
                errs.append(f'{rid}: duplicate id')
            seen.add(rid)
            if r.get('typical_owner_role'):
                errs.append(f'{rid}: typical_owner_role belongs on a benchmark; a client requirement states accountable_role')
        for b in bms:
            bid = b['benchmark_id']
            if bid in seen:
                errs.append(f'{bid}: duplicate id')
            seen.add(bid)
            # a benchmark may say who typically owns a KPI, never who owns it at this client
            if b.get('accountable_role') or b.get('named_owner'):
                errs.append(f'{bid}: a benchmark states typical_owner_role, never accountable_role or named_owner; research does not assign ownership at the client')
            if b['applicability'] in ('IN_SCOPE', 'OUT_OF_SCOPE') and not (b.get('applicability_note') or '').strip():
                errs.append(f"{bid}: applicability {b['applicability']} needs applicability_note: who confirmed it and when, or why it is out of scope")
            if b['provenance'] == 'WEB_RESEARCH' and not (b.get('source_reference') and b.get('checked_date')):
                errs.append(f'{bid}: a WEB_RESEARCH benchmark needs source_reference and checked_date')
    if errs:
        (out / 'coverage.json').write_text(json.dumps({'status': 'INVALID_REQUIREMENTS', 'errors': errs}, indent=2), encoding='utf-8')
        print(json.dumps({'status': 'INVALID_REQUIREMENTS', 'errors': errs[:10]}))
        return 2
    measures = core['measures']
    bound = {b['resolved_object_id'] for b in core['report_bindings'] if b.get('resolved_object_id')} | {f.get('resolved_object_id') for f in core['report_filters'] if f.get('resolved_object_id')}
    has_reports = bool(core['reports'])
    controls = [r for r in core.get('runtime_evidence', []) if str(r.get('test_id') or '').startswith('T-CTRL')]
    items = [('requirement', r) for r in reqs] + [('benchmark', b) for b in bms if b['applicability'] != 'OUT_OF_SCOPE']
    out_of_scope = [{'ref': b['benchmark_id'], 'kpi': b['kpi'], 'applicability_note': b.get('applicability_note'), 'provenance': b['provenance']} for b in bms if b['applicability'] == 'OUT_OF_SCOPE']
    rows = []
    for record, r in items:
        ref = r['requirement_id'] if record == 'requirement' else r['benchmark_id']
        want = tokens(r['kpi']) | tokens(r.get('definition') or '')
        match, basis, score = None, None, 0.0
        rejected = r.get('matched_measure') == 'NONE'  # the reviewer has looked and no measure in the model is this KPI
        if r.get('matched_measure') and not rejected:
            match = next((m for m in measures if m['name'] == r['matched_measure']), None)
            basis = 'REVIEWER_CONFIRMED' if match else None
        if not match and not rejected:
            match = next((m for m in measures if norm_name(m['name']) == norm_name(r['kpi'])), None)
            basis = 'EXACT_NAME' if match else None
        if rejected:
            basis = 'REVIEWER_REJECTED'
        if not match and not rejected and want:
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
        data = {d: data_candidates(core, d) for d in (r.get('required_data') or [])}
        missing_data = [d for d, hits in data.items() if not hits]
        override = r.get('feasibility_override')
        if match:
            status = 'COVERED' if match['id'] in bound else 'DEFINED_NOT_SURFACED'
        elif override:
            status = 'ABSENT' if override == 'BUILDABLE' else 'NOT_FEASIBLE'
        else:
            status = 'NOT_FEASIBLE' if (missing or missing_data) else 'ABSENT'
        confidence = 'CONFIRMED' if basis in ('REVIEWER_CONFIRMED', 'EXACT_NAME') else ('CANDIDATE' if match else None)
        applicability = None if record == 'requirement' else r['applicability']
        rows.append({'ref': ref, 'record': record, 'firm': record == 'requirement' or applicability == 'IN_SCOPE', 'applicability': applicability, 'applicability_note': r.get('applicability_note'),
                     'kpi': r['kpi'], 'decision': r.get('decision'), 'question': r.get('question'), 'definition': r.get('definition'),
                     'required_grain': r.get('required_grain'), 'cadence': r.get('cadence'), 'threshold_or_action': r.get('threshold_or_action'), 'status': status, 'match_confidence': confidence, 'match_basis': basis,
                     'match_score': round(score, 2) if basis == 'TOKEN_OVERLAP' else None, 'matched_measure': f"[{match['name']}]" if match else None, 'matched_measure_id': match['id'] if match else None,
                     'surfaced_in': sorted({f"{b.get('page')} / {b.get('visual')}" for b in core['report_bindings'] if match and b.get('resolved_object_id') == match['id']}) if match else [],
                     'required_dimensions': dims, 'missing_dimensions': missing, 'required_data': data, 'missing_data': missing_data,
                     'feasibility_basis': 'REVIEWER_CONFIRMED' if (override and not match) else 'NAME_MATCH', 'audience': r.get('audience'), 'stage': r.get('stage'),
                     'provenance': 'SUPPLIED' if record == 'requirement' else r['provenance'], 'basis': r['basis'] if record == 'requirement' else 'PROPOSED',
                     'source_tier': r.get('source_tier'), 'source_reference': r.get('source_reference'), 'checked_date': r.get('checked_date'),
                     'accountable_role': r.get('accountable_role'), 'named_owner': r.get('named_owner'), 'typical_owner_role': r.get('typical_owner_role'), 'locator': r.get('locator'),
                     'control_level': r.get('control_level'), 'acceptance_criteria': r.get('acceptance_criteria'), 'timeliness': r.get('timeliness'), 'horizon': r.get('horizon'),
                     'control_evidence': [{'test_id': c.get('test_id'), 'status': c.get('status'), 'id': c['id']} for c in ctrl],
                     'note': ('no report supplied: COVERED cannot be established; DEFINED_NOT_SURFACED means defined in the model' if (match and not has_reports) else None)})
    statuses = ('COVERED', 'DEFINED_NOT_SURFACED', 'ABSENT', 'NOT_FEASIBLE')
    counts = {s: sum(1 for x in rows if x['status'] == s) for s in statuses}
    firm_counts = {s: sum(1 for x in rows if x['firm'] and x['status'] == s) for s in statuses}
    summary = {'requirements': len(reqs), 'benchmarks_in_scope': sum(1 for b in bms if b['applicability'] == 'IN_SCOPE'),
               'benchmarks_unconfirmed': sum(1 for b in bms if b['applicability'] == 'UNCONFIRMED'), 'benchmarks_out_of_scope': len(out_of_scope)}
    unconfirmed = [x['ref'] for x in rows if x['match_confidence'] == 'CANDIDATE']
    source = req.get('source') or {}
    # build or source: what can be made from the model as it stands, and what each missing source would unlock
    needs = {}
    for x in rows:
        if x['status'] != 'NOT_FEASIBLE':
            continue
        for kind, items in (('dimension', x['missing_dimensions']), ('data', x['missing_data'])):
            for it in items:
                n = needs.setdefault((kind, it.strip().lower()), {'item': it, 'kind': kind, 'unlocks_firm': [], 'unlocks_if_confirmed': [], 'audiences': set()})
                n['unlocks_firm' if x['firm'] else 'unlocks_if_confirmed'].append(f"{x['ref']} {x['kpi']}")
                if x.get('audience'):
                    n['audiences'].add(x['audience'])
    sourcing = sorted(({**n, 'audiences': sorted(n['audiences'])} for n in needs.values()), key=lambda n: (-len(n['unlocks_firm']), -len(n['unlocks_if_confirmed']), n['item']))
    brief = lambda x: {'ref': x['ref'], 'kpi': x['kpi'], 'firm': x['firm'], 'audience': x.get('audience'), 'matched_measure': x['matched_measure']}
    build_or_source = {'build_now': [brief(x) for x in rows if x['status'] == 'ABSENT'], 'surface_now': [brief(x) for x in rows if x['status'] == 'DEFINED_NOT_SURFACED'],
                       'needs_sourcing': sourcing, 'unexplained': [brief(x) for x in rows if x['status'] == 'NOT_FEASIBLE' and not x['missing_dimensions'] and not x['missing_data']]}

    def tally(key, order=None):
        out = {}
        for x in rows:
            k = x.get(key) or 'unstated'
            t = out.setdefault(k, {'firm': 0, 'firm_covered': 0, 'unconfirmed': 0})
            if x['firm']:
                t['firm'] += 1
                t['firm_covered'] += x['status'] == 'COVERED'
            else:
                t['unconfirmed'] += 1
        keys = [k for k in (order or []) if k in out] + sorted(k for k in out if k not in (order or []))
        return {k: out[k] for k in keys}
    by_audience = tally('audience')
    by_stage = tally('stage', source.get('stages')) if any(x.get('stage') for x in rows) else {}
    payload = {'status': 'OK', 'basis': 'DERIVED', 'summary': summary, 'context': source.get('context'), 'by_audience': by_audience, 'by_stage': by_stage, 'build_or_source': build_or_source, 'scope': source.get('scope'), 'documents': source.get('documents', []),
               'searches': source.get('searches', []), 'report_coverage': 'SUPPLIED' if has_reports else 'NONE', 'counts': counts, 'firm_counts': firm_counts,
               'unconfirmed_matches': unconfirmed, 'rows': rows, 'out_of_scope': out_of_scope,
               'note': 'Only client requirements and benchmarks the client has confirmed count towards coverage and gaps. A KPI the model lacks against an unconfirmed benchmark is "not found; benchmark unconfirmed", never a defect. CANDIDATE matches need the reviewer to set matched_measure.'}
    (out / 'coverage.json').write_text(json.dumps(payload, indent=2), encoding='utf-8')
    md = ['# Coverage matrix (DERIVED)\n', f"Client requirements: **{summary['requirements']}**" + (f"; scope: {payload['scope']}" if payload['scope'] else '') + '.',
          f"Benchmarks: **{len(bms)}** ({summary['benchmarks_in_scope']} confirmed in scope, {summary['benchmarks_unconfirmed']} unconfirmed, {summary['benchmarks_out_of_scope']} out of scope)."]
    if payload['context']:
        md.append(f"Context: {payload['context']}")
    if payload['documents']:
        md.append('Client sources: ' + '; '.join(f"{d['name']}" + (f" ({d.get('kind')}, v{d.get('version')})" if d.get('version') else f" ({d.get('kind')})" if d.get('kind') else '') for d in payload['documents']) + '.')
    if payload['searches']:
        md.append('Searches: ' + '; '.join(f"\"{s['query']}\" retrieved {s['retrieved_on']}" for s in payload['searches']) + '.')
    md.append(f"Report coverage: {payload['report_coverage']}. Requirements and confirmed benchmarks: " + ', '.join(f'{k} {v}' for k, v in firm_counts.items()) + '. All classified rows: ' + ', '.join(f'{k} {v}' for k, v in counts.items()) + '.\n')
    fmt = lambda t: f"{t['firm_covered']}/{t['firm']} covered" + (f", {t['unconfirmed']} unconfirmed benchmark(s)" if t['unconfirmed'] else '')
    if len(by_audience) > 1 or 'unstated' not in by_audience:
        md.append('By audience: ' + '; '.join(f'{k} {fmt(t)}' for k, t in by_audience.items()) + '.')
    if by_stage:
        md.append('By stage: ' + ' -> '.join(f'{k} {fmt(t)}' for k, t in by_stage.items()) + '.')
    md.append('')
    md.append('| Ref | Record | Audience | KPI | Decision | Status | Matched measure | Match | Surfaced in | Missing | Source | Role |\n|---|---|---|---|---|---|---|---|---|---|---|---|')
    for x in rows:
        record = 'requirement' if x['record'] == 'requirement' else ('benchmark, confirmed in scope' if x['firm'] else 'benchmark, unconfirmed')
        src = (f"client document, {x['basis']}" + (f", {x['locator']}" if x['locator'] else '')) if x['record'] == 'requirement' else (x['provenance'] + (f", {x['source_tier']}" if x['source_tier'] else '') + (f", checked {x['checked_date']}" if x['checked_date'] else ''))
        role = (x['accountable_role'] or '') + (' (' + x['named_owner'] + ')' if x['named_owner'] else '') or ('typical: ' + x['typical_owner_role'] if x['typical_owner_role'] else '-')
        md.append(f"| {x['ref']} | {record} | {x.get('audience') or '-'} | {x['kpi']} | {x['decision'] or '-'} | {x['status']} | {x['matched_measure'] or '-'} | {x['match_confidence'] or '-'}" + (f" ({x['match_basis']}{', ' + str(x['match_score']) if x['match_score'] is not None else ''})" if x['match_basis'] else '') +
                  f" | {', '.join(x['surfaced_in']) or '-'} | {', '.join([d + ' (dimension)' for d in x['missing_dimensions']] + [d + ' (data)' for d in x['missing_data']]) or '-'} | {src} | {role} |")
    if out_of_scope:
        md.append('\nOut of scope, noted and not classified: ' + '; '.join(f"{o['ref']} {o['kpi']} ({o['applicability_note']})" for o in out_of_scope))
    if unconfirmed:
        md.append(f"\nCandidate matches to confirm by setting `matched_measure`: {', '.join(unconfirmed)}.")
    md.append('\n## Build or source\n')
    lab = lambda b: f"{b['ref']} {b['kpi']}" + ('' if b['firm'] else ' (benchmark, unconfirmed)')
    md.append('Build from the model as it stands: ' + ('; '.join(lab(b) for b in build_or_source['build_now']) or 'nothing') + '.')
    md.append('Already defined, needs a page: ' + ('; '.join(lab(b) + f" as {b['matched_measure']}" for b in build_or_source['surface_now']) or 'nothing') + '.')
    if sourcing:
        md.append('\nNeeds sourcing, most valuable first. A source is ranked by the client requirements and confirmed benchmarks it unlocks.\n')
        md.append('| Missing | Kind | Unlocks | Would unlock if the benchmark is confirmed | Audiences |\n|---|---|---|---|---|')
        for n in sourcing:
            md.append(f"| {n['item']} | {n['kind']} | {'; '.join(n['unlocks_firm']) or '-'} | {'; '.join(n['unlocks_if_confirmed']) or '-'} | {', '.join(n['audiences']) or '-'} |")
    else:
        md.append('Nothing needs sourcing for the rows supplied.')
    md.append('\nBuildable and needs-sourcing are judged from table and column names (DERIVED). A KPI that needs data the row does not name will read as buildable; state `required_data`, or set `feasibility_override` where the name check is wrong.')
    md.append('\n' + payload['note'])
    (out / 'coverage.md').write_text('\n'.join(md) + '\n', encoding='utf-8')
    print(json.dumps({'output_dir': str(out), **counts, 'firm': sum(1 for x in rows if x['firm']), 'unconfirmed': len(unconfirmed)}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
