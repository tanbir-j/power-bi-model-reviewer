#!/usr/bin/env python3
"""Place the model on the three art-of-the-possible ladders and list the next rung on each.

    place_ladders.py <core.json> <checks.json> <handover-dir> <output-dir> [--coverage <coverage-dir>]

Every suggestion names its trigger in the evidence, its prerequisite, an effort band and what it
enables. Nothing untriggered is emitted: a feature the evidence gives no reason for is vendor
marketing, not review. Modelling and DAX patterns are STABLE; platform features are marked VERIFY
and must be checked by web search and stamped with the date before they go in a report.
Output is PROPOSED, always the next rung, never the summit.
"""
from __future__ import annotations
import argparse, json, re
from pathlib import Path


def load(p):
    return json.loads(Path(p).read_text(encoding='utf-8')) if p and Path(p).exists() else None


TI = re.compile(r'\b(DATESYTD|TOTALYTD|SAMEPERIODLASTYEAR|DATEADD|DATESINPERIOD|PREVIOUSMONTH|PREVIOUSYEAR|PARALLELPERIOD|DATESMTD|DATESQTD|TOTALMTD|TOTALQTD)\s*\(', re.I)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('core')
    ap.add_argument('checks')
    ap.add_argument('handover')
    ap.add_argument('output_dir')
    ap.add_argument('--coverage')
    ap.add_argument('--maps', help='maps directory, for the shape classification in bus-matrix.json')
    args = ap.parse_args()
    core = load(args.core)
    checks = load(args.checks) or {'results': []}
    hand = load(Path(args.handover) / 'handover.json') or {}
    cov = load(Path(args.coverage) / 'coverage.json') if args.coverage else None
    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    rules = {}
    for r in checks['results']:
        rules.setdefault(r['rule_id'], []).append(r)
    ev = lambda rid: [e for r in rules.get(rid, []) for e in r.get('evidence_refs', [])][:3]
    tables = core['tables']
    measures = core['measures']
    partitions = core['partitions']
    shape = None
    bm = load(Path(args.maps) / 'bus-matrix.json') if args.maps else None
    fa = core.get('filter_analysis') or {}
    roles = {t['id']: (t.get('role_by_topology') or {}).get('value') for t in tables}
    facts = [t for t in tables if roles[t['id']] == 'fact']
    dims = [t for t in tables if roles[t['id']] == 'dimension']
    mixed = [t for t in tables if roles[t['id']] == 'snowflake_or_mixed']
    date_marked = [t for t in tables if str(t.get('data_category') or '').lower() == 'time']
    fact_fk_visible = [r for r in rules.get('MOD-005', [])]
    desc_t = sum(1 for t in tables if t.get('description') and not t.get('is_calculation_group'))
    desc_m = sum(1 for m in measures if m.get('description'))
    n_t = max(1, sum(1 for t in tables if not t.get('is_calculation_group')))
    n_m = max(1, len(measures))
    literal_sources = rules.get('GOV-007', [])
    identity_cols = [c for c in core['columns'] if re.search(r'(?:^|[_ ])(upn|email|userprincipalname)$', c['name'] or '', re.I)]
    has_rls = bool(core['roles'])
    ti_measures = [m for m in measures if TI.search(m.get('expression') or '')]
    calc_groups = core['calculation_groups']
    ladder = {l['name']: l['rung'] for l in hand.get('trust_ladder', [])}
    tested = [n for n, r in ladder.items() if r in ('TESTED', 'RECONCILED', 'OWNED')]
    import_facts = [t for t in facts if any(str(p.get('mode') or '').lower() == 'import' for p in partitions if p['table_id'] == t['id'])]
    dq_facts = [t for t in facts if any(str(p.get('mode') or '').lower() == 'directquery' for p in partitions if p['table_id'] == t['id'])]
    big_facts = [t for t in facts if isinstance((t.get('statistics') or {}).get('row_count'), (int, float)) and t['statistics']['row_count'] >= 1_000_000]
    multi_partition = [t for t in tables if sum(1 for p in partitions if p['table_id'] == t['id']) > 1]
    refresh_policy = [t for t in tables if any('refreshPolicy' in json.dumps(p) for p in partitions if p['table_id'] == t['id'])]
    budget_measures = [m for m in measures if re.search(r'budget|plan|forecast', m['name'], re.I)]
    variance_measures = [m for m in measures if re.search(r'variance|vs |versus|diff', m['name'], re.I)]
    bound = {b.get('resolved_object_id') for b in core['report_bindings'] if b.get('resolved_object_id')}
    line_bound_ti = [m for m in ti_measures if m['id'] in bound]
    threshold_measures = [m for m in measures if re.search(r'\bIF\s*\(.*[<>]=?\s*[\d\[]', m.get('expression') or '', re.I | re.S) or re.search(r'status|flag|rag|alert|breach|exception', m['name'], re.I)]
    supplied_rows = [r for r in (cov or {}).get('rows', []) if r.get('firm')] if cov else []
    covered = [r for r in supplied_rows if r['status'] == 'COVERED']
    threshold_rows = [r for r in (cov or {}).get('rows', []) if r.get('threshold_or_action')] if cov else []

    def rung(name, satisfied, evidence, note=None):
        return {'rung': name, 'satisfied': bool(satisfied), 'evidence': evidence, 'note': note}

    # ------------------------------------------------------------ architecture ladder
    arch = [
        rung('A1 Star or constellation', shape_ok := ((len(facts) >= 1 and len(dims) >= 1 and not mixed and not fa.get('directed_cycle') and not fa.get('ambiguous_pairs'))),
             f"facts {len(facts)}, dimensions {len(dims)}, mixed {len(mixed)}, ambiguous pairs {len(fa.get('ambiguous_pairs', []))}, shape {(bm or {}).get('shape', {}).get('value', 'unknown')}"),
        rung('A2 Governed star', shape_ok and date_marked and not fact_fk_visible and desc_t / n_t >= 0.8 and not literal_sources and (has_rls or not identity_cols),
             f"date table marked {bool(date_marked)}, visible foreign keys {len(fact_fk_visible)}, table descriptions {desc_t}/{n_t}, literal sources {len(literal_sources)}, RLS {has_rls} (identity columns {len(identity_cols)})"),
        rung('A3 Refresh-engineered', bool(refresh_policy or multi_partition) or (not big_facts and not import_facts),
             f"incremental refresh policy on {len(refresh_policy)} table(s), multi-partition tables {len(multi_partition)}, import facts >= 1M rows {len(big_facts)} (statistics {'present' if any(t.get('statistics') for t in tables) else 'absent'})",
             None if any(t.get('statistics') for t in tables) else 'row counts absent; supply the capture pack before placing this rung'),
        rung('A4 Shared and certified', False, 'workspace endorsement, thin reports and lineage are not in artefact evidence', 'not determinable from artefacts; ask for the workspace lineage view'),
    ]
    # ------------------------------------------------------------ DAX ladder
    dax_t1 = [r for rid in ('DAX-001', 'DAX-002', 'DAX-004') for r in rules.get(rid, [])]
    dax = [
        rung('D1 Clean base measures', not dax_t1 and sum(1 for m in measures if m.get('format_string')) / n_m >= 0.8,
             f"duplicate/IFERROR/unresolved results {len(dax_t1)}, format strings {sum(1 for m in measures if m.get('format_string'))}/{n_m}"),
        rung('D2 Time intelligence on a marked date table', bool(ti_measures) and bool(date_marked), f"time-intelligence measures {len(ti_measures)}, date table marked {bool(date_marked)}"),
        rung('D3 Variant logic centralised', bool(calc_groups) or len(ti_measures) <= 2, f"calculation groups {len(calc_groups)}, time-intelligence measures {len(ti_measures)}"),
        rung('D4 Documented and tested', desc_m / n_m >= 0.8 and bool(tested), f"measure descriptions {desc_m}/{n_m}, measures with test evidence {len(tested)}"),
    ]
    # ------------------------------------------------------------ functional ladder
    func = [
        rung('F1 Variance to plan', bool(budget_measures) and bool(variance_measures), f"budget-type measures {len(budget_measures)}, variance measures {len(variance_measures)}"),
        rung('F2 Trend and prior period', bool(ti_measures) and bool(line_bound_ti), f"time-intelligence measures {len(ti_measures)}, of which bound to visuals {len(line_bound_ti)}"),
        rung('F3 Exceptions and thresholds', bool(threshold_measures), f"threshold/exception measures {len(threshold_measures)}, requirements with a stated threshold {len(threshold_rows) if cov else 'unknown (no coverage file)'}"),
        rung('F4 Decision coverage', bool(cov) and bool(supplied_rows) and len(covered) / max(1, len(supplied_rows)) >= 0.8,
             f"client requirements and confirmed benchmarks covered {len(covered)}/{len(supplied_rows)}" if cov else 'no coverage file', None if cov else 'run match_coverage.py before placing this rung'),
    ]

    def place(rs):
        cur = 0
        for r in rs:
            if r['satisfied']:
                cur += 1
            else:
                break
        return cur

    ladders = {'architecture': {'rungs': arch, 'current': place(arch)}, 'dax': {'rungs': dax, 'current': place(dax)}, 'functional': {'rungs': func, 'current': place(func)}}
    for l in ladders.values():
        l['next'] = l['rungs'][l['current']]['rung'] if l['current'] < len(l['rungs']) else None

    # ------------------------------------------------------------ triggered suggestions (next rung only)
    sug = []

    def add(ladder, title, trigger, evidence, prerequisite, effort, enables, stability='STABLE'):
        sug.append({'ladder': ladder, 'title': title, 'trigger': trigger, 'evidence': evidence, 'prerequisite': prerequisite, 'effort': effort, 'enables': enables,
                    'stability': stability, 'basis': 'PROPOSED', 'currency': None if stability == 'STABLE' else 'verify by web search and stamp the date checked'})

    if fa.get('ambiguous_pairs') or rules.get('REL-005'):  # a bidirectional bridge with no ambiguous path is a pattern, not a problem
        add('architecture', 'Single-direction star: remove bidirectional filters, move slicer effects to CROSSFILTER or the dimension side', 'REL-001 / REL-005 results', ev('REL-001') or ev('REL-005'), 'none', 'S', 'unambiguous filter paths; RLS that cannot leak through a bidirectional edge')
    if mixed:
        add('architecture', 'Flatten snowflaked dimensions into the conformed dimension', f"{len(mixed)} table(s) both on the one and many side", [e for t in mixed for e in t['evidence']][:3], 'source query change', 'M', 'one hop per filter; simpler DAX')
    if not date_marked and (rules.get('MOD-002') or rules.get('MOD-003')):
        add('architecture', 'Add and mark a date table; turn off auto date/time', 'MOD-002 / MOD-003', ev('MOD-002') or ev('MOD-003'), 'none', 'S', 'correct time intelligence; fiscal calendars')
    if fact_fk_visible:
        add('architecture', 'Hide foreign keys and technical columns; set summarisation to none', 'MOD-004 / MOD-005', ev('MOD-005'), 'none', 'S', 'a field list users can read')
    if literal_sources:
        add('architecture', 'Parameterise sources and adopt deployment rules', 'GOV-007', ev('GOV-007'), 'workspace per environment', 'S', 'dev/test/prod promotion without editing M')
    if identity_cols and not has_rls:
        add('architecture', 'Add row-level security over the identity columns', 'MOD-006', ev('MOD-006'), 'an owner for the user-to-scope mapping', 'M', 'one model for every audience')
    if big_facts and not refresh_policy:
        add('architecture', 'Incremental refresh on the large Import fact', f"{', '.join(t['name'] for t in big_facts)} at >= 1M rows with full refresh", [e for t in big_facts for e in t['evidence']][:2], 'a date column and RangeStart/RangeEnd parameters', 'M', 'shorter refresh; history retained without reload')
    if dq_facts:
        add('architecture', 'Move DirectQuery facts on file sources to an Import or Direct Lake table', f"DirectQuery on {', '.join(t['name'] for t in dq_facts)}", [e for t in dq_facts for e in t['evidence']][:2], 'Fabric capacity for Direct Lake; otherwise Import with refresh', 'M', 'query performance; no per-visual source round trips', 'VERIFY')
    if any(d.get('objects') for d in core.get('diagnostics', [])):
        add('architecture', 'Make the files the source of truth: git integration and a BPA check in CI', 'GOV-008 drift between files and deployed model', [{'file': 'capture'}], 'Fabric git integration or a PBIP repository', 'M', 'reviewable change history; no silent drift', 'VERIFY')
    if rules.get('DAX-002') or rules.get('DAX-005'):
        add('dax', 'Replace IFERROR and the / operator with DIVIDE', 'DAX-002 / DAX-005', ev('DAX-002') or ev('DAX-005'), 'none', 'S', 'errors surface instead of hiding; faster plans')
    if rules.get('DAX-001'):
        add('dax', 'Retire duplicate measures and record the canonical definition', 'DAX-001', ev('DAX-001'), 'agreement on which is canonical', 'S', 'one number per name')
    if len(ti_measures) >= 3 and not calc_groups:
        add('dax', 'Calculation group for time variants (YTD, PY, MTD) instead of one measure per variant', f"{len(ti_measures)} time-intelligence measures, no calculation group", [e for m in ti_measures for e in m['evidence']][:3], 'compatibility level 1500+; users learn to pick the variant', 'M', 'every base measure gets every variant; fewer measures to maintain')
    if desc_m / n_m < 0.8:
        add('dax', 'Describe every visible measure; the glossary stubs in handover.json are the starting text', f"descriptions on {desc_m}/{n_m} measures", [], 'an owner per measure', 'S', 'DEFINED on the trust ladder; tooltips in the field list')
    if not tested:
        add('dax', 'Run the generated capture tests and add control totals for the material measures', 'no measure has test evidence', [], 'the capture pack round', 'S', 'TESTED and RECONCILED rungs; PASS/FAIL instead of NOT_RUN')
    if budget_measures and not variance_measures:
        add('functional', 'Variance and variance % measures against the budget that already exists', f"budget measures present, no variance measure", [e for m in budget_measures for e in m['evidence']][:2], 'none', 'S', 'variance-to-plan reporting')
    if variance_measures and not [m for m in variance_measures if m['id'] in bound]:
        add('functional', 'Surface the variance measures that exist but are not on any page', 'DEFINED_NOT_SURFACED variance measures', [e for m in variance_measures for e in m['evidence']][:2], 'none', 'S', 'the report answers "where are we over budget"')
    if ti_measures and not line_bound_ti:
        add('functional', 'Bind the time-intelligence measures to a trend visual', 'time-intelligence measures exist and none is bound', [e for m in ti_measures for e in m['evidence']][:2], 'none', 'S', 'trend and prior-period comparison')
    if not threshold_measures:
        add('functional', 'Exception measures with stated thresholds, driving conditional formatting or a RAG status', 'no threshold or exception measure in evidence' + (f"; {len(threshold_rows)} requirement(s) state a threshold" if cov else ''), [], 'agreed thresholds from the owner', 'S', 'the page shows what needs action, not just what happened')
    if cov and supplied_rows and len(covered) < len(supplied_rows):
        add('functional', 'Close the ABSENT and NOT_FEASIBLE rows in the coverage matrix in decision order', f"{len(covered)}/{len(supplied_rows)} client requirements and confirmed benchmarks covered", [], 'sources for the missing dimensions', 'M', 'decision coverage')
    payload = {'basis': 'PROPOSED', 'ladders': ladders, 'suggestions': sug,
               'note': 'Placement is the highest contiguous rung whose evidence test passes. Suggestions are the next rung only and each names its trigger. VERIFY items are platform features whose current form must be checked by web search and dated before they go in a report.'}
    (out / 'ladders.json').write_text(json.dumps(payload, indent=2), encoding='utf-8')
    md = ['# Ladders and next rungs (PROPOSED, trigger-led)\n']
    for name, l in ladders.items():
        md.append(f"## {name.upper() if name == 'dax' else name.capitalize()} ladder: at rung {l['current']} of {len(l['rungs'])}" + (f", next {l['next']}" if l['next'] else ', top rung reached') + '\n')
        md.append('| Rung | Satisfied | Evidence |\n|---|---|---|')
        for r in l['rungs']:
            md.append(f"| {r['rung']} | {'yes' if r['satisfied'] else 'no'} | {r['evidence']}" + (f" ({r['note']})" if r.get('note') else '') + ' |')
        md.append('')
    md.append('## Suggestions (next rung only)\n')
    if sug:
        md.append('| Ladder | Suggestion | Trigger | Prerequisite | Effort | Enables | Stability |\n|---|---|---|---|---|---|---|')
        for s_ in sug:
            md.append(f"| {s_['ladder']} | {s_['title']} | {s_['trigger']} | {s_['prerequisite']} | {s_['effort']} | {s_['enables']} | {s_['stability']} |")
    else:
        md.append('No triggered suggestions; the evidence gives no reason for a next step.')
    md.append('\n' + payload['note'])
    (out / 'ladders.md').write_text('\n'.join(md) + '\n', encoding='utf-8')
    print(json.dumps({'output_dir': str(out), 'placement': {k: f"{v['current']}/{len(v['rungs'])}" for k, v in ladders.items()}, 'suggestions': len(sug), 'verify': sum(1 for s_ in sug if s_['stability'] == 'VERIFY')}))


if __name__ == '__main__':
    main()
