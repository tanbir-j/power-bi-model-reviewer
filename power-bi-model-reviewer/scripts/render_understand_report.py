#!/usr/bin/env python3
"""Render the `understand` report: the check report plus sections 8-11.

    render_understand_report.py <core.json> <checks.json> <out.md> --handover <dir> [--maps <dir>] [--findings <findings.json>]
        [--coverage <dir>] [--ladders <dir>] [--passport <dir>] [--diff <dir>] [--posture own-model|client-engagement]

Sections 1-7 and 12 come from render_check_report.build_check. Section 8 (handover) frames the
narrative the reviewer writes around the derived facts and tables; 9 embeds the coverage matrix;
10 derives the gap register and a backlog sequenced Stabilise, Standardise, Enhance, Extend, each
item citing its rule, requirement or ladder trigger; 11 embeds the Passport. The re-run diff, when
supplied, follows the Passport.
"""
from __future__ import annotations
import argparse, json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from render_check_report import build_check, load, names  # noqa: E402


def demote(md_text, title_line):
    return md_text.replace(title_line, '').replace('\n## ', '\n### ').strip()


def section_handover(core, hand, nm):
    md = ['\n## 8. Handover\n']
    facts = [t for t in core['tables'] if (t.get('role_by_topology') or {}).get('value') == 'fact']
    dims = [t for t in core['tables'] if (t.get('role_by_topology') or {}).get('value') in ('dimension', 'snowflake_or_mixed')]
    date_tables = [t for t in core['tables'] if str(t.get('data_category') or '').lower() == 'time']
    fk = {}
    for r in core['relationships']:
        if str(r.get('from_cardinality')).lower() == 'many' and r.get('from_table_id'):
            fk.setdefault(r['from_table_id'], []).append(r)
    md.append('### What this model is\n')
    md.append('_Reviewer writes the purpose in one paragraph, from the model and report evidence and the requirements source. The facts below are what the evidence supports; the meaning is INFERRED until an owner confirms it._\n')
    for t in facts:
        keys = fk.get(t['id'], [])
        md.append(f"- **{t['name']}**: fact-role table (DERIVED). Keys to " + ', '.join(f"{r['to_table']} via {r['from_column']}" + ('' if r.get('is_active', True) else ' (inactive)') for r in keys) +
                  f". Grain INFERRED as one row per {', '.join(r['from_column'].replace('Key', '') for r in keys) or 'unknown'}" + (f". Description: {t['description']}" if t.get('description') else '. No description.') +
                  (f" Rows: {t['statistics']['row_count']:,} (capture)." if isinstance((t.get('statistics') or {}).get('row_count'), (int, float)) else ''))
    md.append('- **Dimensions**: ' + ', '.join(t['name'] + (' (conformed)' if sum(1 for r in core['relationships'] if r.get('to_table_id') == t['id'] and r.get('from_table_id') in {f['id'] for f in facts}) > 1 else '') for t in dims) + '.')
    if date_tables:
        for t in date_tables:
            roles = [r for r in core['relationships'] if r.get('to_table_id') == t['id']]
            hier = [h for h in core['hierarchies'] if h['table_id'] == t['id']]
            md.append(f"- **Time**: {t['name']} is marked as the date table; {len(roles)} relationship(s) into it ({sum(1 for r in roles if r.get('is_active', True))} active, {sum(1 for r in roles if not r.get('is_active', True))} inactive role-playing)" +
                      (f"; hierarchy {', '.join(h['name'] for h in hier)}" if hier else '; no hierarchy') + '.')
    else:
        md.append('- **Time**: no table is marked as a date table.')
    if core['roles']:
        md.append('- **Security**: ' + '; '.join(f"role {r['name']} ({r.get('model_permission')}) filters " + ', '.join(f"{tp['table']}" for tp in r['table_permissions']) for r in core['roles']) + '. Role impersonation is untested unless a capture test says otherwise.')
    else:
        md.append('- **Security**: no roles defined.')
    modes = sorted({str(p.get('mode') or 'unknown') for p in core['partitions']})
    md.append(f"- **Sources and refresh**: {len(core['sources'])} connector call(s) ({', '.join(s['connector'] for s in core['sources'])}); storage modes {', '.join(modes)}; parameters {', '.join(q['name'] for q in core['queries'] if q['kind'] == 'parameter') or 'none'}.")
    if core['reports']:
        md.append(f"- **Report**: {', '.join(r.get('name') for r in core['reports'])} with {len(core['report_pages'])} page(s): " + ', '.join(f"{p.get('display_name') or p['name']} ({p.get('page_type')}{', hidden' if p.get('hidden') else ''})" for p in core['report_pages']) + '.')
    md.append('\n### Glossary\n')
    md.append('_Derived meaning comes from the expression where the pattern is recognisable. Plain English and accountable role are filled by the reviewer and the client; every row is INFERRED until an owner confirms it._\n')
    md.append('| Measure | Table | Folder | Format | Derived meaning | Plain English | Accountable role | Used in |\n|---|---|---|---|---|---|---|---|')
    for g in hand.get('glossary_stubs', []):
        md.append(f"| {g['name']} | {g['table']} | {g['display_folder'] or '-'} | {g['format_string'] or '-'} | {g['derived_meaning'] or '-'} | {g.get('plain_english') or (g['description'] or '_to write_')} | {g.get('accountable_role') or '_to confirm_'} | {', '.join(g['used_in']) or '-'} |")
    md.append('\n### Trust ladder\n')
    counts = {}
    for l in hand.get('trust_ladder', []):
        counts[l['rung']] = counts.get(l['rung'], 0) + 1
    md.append('Rungs: ' + ', '.join(f"{r} {counts.get(r, 0)}" for r in ('UNDEFINED', 'DEFINED', 'TESTED', 'RECONCILED', 'OWNED')) + '. What can be trusted is what has been defined, tested and reconciled; the rest is what the builder believed.\n')
    md.append('| Measure | Rung | Tests | Control totals passed |\n|---|---|---|---|')
    for l in hand.get('trust_ladder', []):
        md.append(f"| {l['name']} | {l['rung']} | {', '.join(l['tests']) or '-'} | {', '.join(l['control_totals_passed']) or '-'} |")
    md.append('\n### Dead objects\n')
    dead = hand.get('dead_objects', [])
    md.append((f"{len(dead)} object(s) unused in the supplied evidence. " if dead else 'None found. ') + hand.get('caveat', '') + ' Confirm against the workspace lineage view before retiring anything.\n')
    if dead:
        md.append('| Kind | Object | Hidden | Reason |\n|---|---|---|---|')
        md += [f"| {d['kind']} | {d['name']} | {'yes' if d['hidden'] else 'no'} | {d['reason']} |" for d in dead]
    md.append('\n### Change impact\n')
    md.append('What breaks if you change it, largest first. Remove radius counts direct references plus transitive dependent measures; a lower bound from the supplied evidence.\n')
    md.append('| Kind | Object | Direct references | Transitive measures | Rename radius | Remove radius |\n|---|---|---|---|---|---|')
    for x in hand.get('change_impact', [])[:15]:
        md.append(f"| {x['kind']} | {x['name']} | {len(x['direct_references'])} | {', '.join(x.get('transitive_measures', [])) or '-'} | {x['blast_radius']['rename']} | {x['blast_radius']['remove']} |")
    return md


def section_coverage(cov_md):
    md = ['\n## 9. Benchmark and coverage\n']
    if cov_md:
        md.append(demote(cov_md, '# Coverage matrix (DERIVED)'))
    else:
        md.append('No requirements source resolved. Extract the information strategy or KPI source into `requirements.json` (see `references/benchmark-and-coverage.md`) and run `match_coverage.py`. Without it, decision coverage is INSUFFICIENT_EVIDENCE.')
    return md


def section_gaps_backlog(core, checks, hand, cov, lad, findings):
    md = ['\n## 10. Gap register and backlog\n', '### Gap register\n']
    gaps = []
    ladder = {l['name']: l['rung'] for l in hand.get('trust_ladder', [])}
    if cov:
        for r in cov['rows']:
            if r['provenance'] != 'SUPPLIED':
                continue
            if r['status'] == 'NOT_FEASIBLE':
                gaps.append({'id': r['requirement_id'], 'gap': f"{r['kpi']} ({r['decision'] or 'no decision stated'})", 'kind': 'NOT_FEASIBLE', 'closes_with': f"a source for {', '.join(r['missing_dimensions'])} and a measure with the stated definition"})
            elif r['status'] == 'ABSENT':
                gaps.append({'id': r['requirement_id'], 'gap': f"{r['kpi']} ({r['decision'] or 'no decision stated'})", 'kind': 'ABSENT', 'closes_with': 'a measure with the stated definition' + ('; the control evidence already exists as ' + ', '.join(c['test_id'] for c in r.get('control_evidence', [])) if r.get('control_evidence') else '')})
            elif r['status'] == 'DEFINED_NOT_SURFACED':
                gaps.append({'id': r['requirement_id'], 'gap': f"{r['kpi']} is defined ({r['matched_measure']}) but on no page", 'kind': 'DEFINED_NOT_SURFACED', 'closes_with': 'a visual on the page that serves the decision'})
            elif r['status'] == 'COVERED' and r.get('matched_measure') and ladder.get(r['matched_measure']) in ('UNDEFINED', None):
                gaps.append({'id': r['requirement_id'], 'gap': f"{r['kpi']} is covered by {r['matched_measure']}, which is UNDEFINED", 'kind': 'TRUST', 'closes_with': 'a description, a control total and an owner for the measure'})
        for r in cov['rows']:
            if r['provenance'] != 'SUPPLIED' and r['status'] in ('ABSENT', 'NOT_FEASIBLE'):
                gaps.append({'id': r['requirement_id'], 'gap': f"{r['kpi']}: not found; benchmark unconfirmed ({r['provenance']})", 'kind': 'UNCONFIRMED', 'closes_with': 'the owner confirming whether this KPI is wanted'})
    else:
        md.append('No requirements source; the gap register is limited to trust shortfalls.\n')
    undefined = [n for n, r in ladder.items() if r == 'UNDEFINED']
    if undefined and not any(g['kind'] == 'TRUST' for g in gaps):
        gaps.append({'id': 'TRUST', 'gap': f"{len(undefined)} measure(s) have no definition: {', '.join(undefined[:8])}{'...' if len(undefined) > 8 else ''}", 'kind': 'TRUST', 'closes_with': 'descriptions from the glossary stubs, confirmed by an owner'})
    if gaps:
        md.append('| Ref | Gap | Kind | Closes with |\n|---|---|---|---|')
        md += [f"| {g['id']} | {g['gap']} | {g['kind']} | {g['closes_with']} |" for g in gaps]
    else:
        md.append('No gaps against the supplied requirements.')
    # backlog
    md.append('\n### Backlog\n')
    md.append('Sequenced Stabilise, Standardise, Enhance, Extend. Each item cites its rule, requirement or ladder trigger. No dates unless the client supplies capacity.\n')
    results = checks.get('results', [])
    rules = {}
    for r in results:
        rules.setdefault(r['rule_id'], []).append(r)
    stab, stand, enh, ext = [], [], [], []
    if findings:
        for f in findings:
            if f.get('tier') == 1 and f.get('severity') in ('high', 'review'):
                stab.append(f"{f['finding_id']}: {f['recommendation']}")
    else:
        for rid in ('REP-008', 'REL-006', 'DAX-004', 'REL-005', 'REL-001', 'REL-002', 'REL-008', 'DAX-001', 'DAX-002', 'MOD-002', 'MOD-004'):
            for r in rules.get(rid, []):
                stab.append(f"{rid}: {r['message']}")
    for d in core.get('diagnostics', []):
        if d.get('objects'):
            stab.append('GOV-008: agree the source of truth between files and the deployed model')
    for rid in ('GOV-001', 'GOV-002', 'GOV-003', 'GOV-004', 'GOV-005', 'GOV-006', 'GOV-007', 'NAV-001', 'NAV-002', 'NAV-003', 'NAV-004', 'MOD-005', 'PQ-001', 'PQ-002'):
        n = len(rules.get(rid, []))
        if n:
            stand.append(f"{rid} x{n}: {rules[rid][0]['rule_name']}")
    if not any(a['adapter'] == 'capture-pack' for a in core.get('adapters', [])):
        stand.append('Capture pack: run the metadata and tests rounds; every NOT_RUN becomes PASS or FAIL')
    if any(r == 'UNDEFINED' for r in ladder.values()):
        stand.append('Trust ladder: descriptions and control totals for the material measures (glossary stubs are the starting text)')
    for s_ in (lad or {}).get('suggestions', []):
        (ext if s_.get('stability') == 'VERIFY' else enh).append(f"{s_['ladder']}: {s_['title']} (trigger: {s_['trigger']}; effort {s_['effort']})")
    for g in gaps:
        if g['kind'] in ('ABSENT', 'NOT_FEASIBLE', 'DEFINED_NOT_SURFACED'):
            ext.append(f"{g['id']}: {g['gap']} - {g['closes_with']}")
    for title, items in (('Stabilise', stab), ('Standardise', stand), ('Enhance', enh), ('Extend', ext)):
        md.append(f'**{title}**' + ('' if items else ' - nothing outstanding'))
        md += [f'- {i}' for i in items]
        md.append('')
    return md


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('core')
    ap.add_argument('checks')
    ap.add_argument('out')
    ap.add_argument('--handover', required=True)
    ap.add_argument('--maps')
    ap.add_argument('--findings')
    ap.add_argument('--coverage')
    ap.add_argument('--ladders')
    ap.add_argument('--passport')
    ap.add_argument('--diff')
    ap.add_argument('--posture', default='client-engagement')
    args = ap.parse_args()
    core = load(args.core)
    checks = load(args.checks) or {'results': []}
    hand = load(Path(args.handover) / 'handover.json') or {}
    bus_md = (Path(args.maps) / 'bus-matrix.md').read_text(encoding='utf-8') if args.maps and (Path(args.maps) / 'bus-matrix.md').exists() else None
    findings = (load(args.findings) or {}).get('findings') if args.findings else None
    cov = load(Path(args.coverage) / 'coverage.json') if args.coverage else None
    cov_md = (Path(args.coverage) / 'coverage.md').read_text(encoding='utf-8') if args.coverage and (Path(args.coverage) / 'coverage.md').exists() else None
    lad = load(Path(args.ladders) / 'ladders.json') if args.ladders else None
    lad_md = (Path(args.ladders) / 'ladders.md').read_text(encoding='utf-8') if args.ladders and (Path(args.ladders) / 'ladders.md').exists() else None
    pp_md = (Path(args.passport) / 'passport.md').read_text(encoding='utf-8') if args.passport and (Path(args.passport) / 'passport.md').exists() else None
    diff_md = (Path(args.diff) / 'diff.md').read_text(encoding='utf-8') if args.diff and (Path(args.diff) / 'diff.md').exists() else None
    blocks = build_check(core, checks, hand, bus_md, findings, diff_md, args.posture, job='understand')
    # relocate the diff block after the Passport
    diff_block = next((b for b in blocks if b.startswith('\n## Since the previous review')), None)
    if diff_block:
        blocks.remove(diff_block)
    # replace the section-7 placeholder with the ladders when supplied
    if lad_md:
        i = next(i for i, b in enumerate(blocks) if b.startswith('\n## 7. Next rung on each ladder'))
        blocks[i + 1] = demote(lad_md, '# Ladders and next rungs (PROPOSED, trigger-led)')
    insert = section_handover(core, hand, names(core)) + section_coverage(cov_md) + section_gaps_backlog(core, checks, hand, cov, lad, findings)
    insert += ['\n## 11. Model Health Passport\n', demote(pp_md, pp_md.splitlines()[0]) if pp_md else 'Run `build_passport.py` and pass `--passport`.']
    if diff_block:
        insert.append(diff_block)
    i = blocks.index('__INSERT_UNDERSTAND__')
    md = blocks[:i] + insert + blocks[i + 1:]
    Path(args.out).write_text('\n'.join(md) + '\n', encoding='utf-8')
    print(json.dumps({'output': args.out, 'sections': sum(1 for l in md if l.lstrip().startswith('## ')), 'gaps': sum(1 for b in insert for l in b.splitlines() if l.startswith('| R-') or l.startswith('| TRUST'))}))


if __name__ == '__main__':
    main()
