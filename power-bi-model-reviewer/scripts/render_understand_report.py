#!/usr/bin/env python3
"""Render the `understand` report: the check report plus sections 8-11.

    render_understand_report.py <core.json> <checks.json> <out.md> --handover <dir> [--maps <dir>] [--findings <findings.json>]
        [--coverage <dir>] [--ladders <dir>] [--passport <dir>] [--diff <dir>] [--posture own-model|client-engagement]

An executive assessment opens the report: one page derived from everything below it, with a proposed
disposition the reviewer confirms. Sections 1-7 and 12 come from render_check_report.build_check. Section 8 (handover) frames the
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
from collections import Counter
import render_check_report as check_report  # noqa: E402
from render_check_report import build_check, capped, findings_of, focus_block, load, names, performance_baseline  # noqa: E402


def demote(md_text, title_line):
    return md_text.replace(title_line, '').replace('\n## ', '\n### ').strip()


def section_executive(core, checks, hand, cov, lad, pp, bm, findings, focus=None):
    """One page a finance director can read in five minutes. Every line is derived from the sections that
    follow; the reviewer adds the judgement and confirms the proposed disposition."""
    results = checks.get('results', [])
    by_rule = Counter(r['rule_id'] for r in results)
    rule_name = {r['rule_id']: r['rule_name'] for r in results}
    shape = ((bm or {}).get('shape') or {}).get('value')
    fa = core.get('filter_analysis') or {}
    summ = core.get('summary', {})
    model = (core.get('models') or [{}])[0]
    md = ['\n## Executive assessment\n']
    # tables that share a shape (MOD-008) are a question about conformance, never on their own a reason to remodel
    structural = [f"{by_rule[r]} {rule_name[r].lower()}" for r in ('REL-004', 'REL-005') if by_rule.get(r)]
    tier1 = [r for r in results if r.get('tier') == 1]
    if summ.get('unresolved_relationships'):
        disp, why = 'Investigate', f"{summ['unresolved_relationships']} relationship(s) point at tables that were not supplied, so the model cannot be judged as a whole yet"
    elif structural or shape == 'TANGLED' or fa.get('directed_cycle'):
        disp, why = 'Remodel', ('the shape is ' + (shape or 'unclassified') + (': ' + '; '.join(structural) if structural else '') +
                                '. Keep the reporting that works and replace the relationships that are carrying business logic. Nothing in the evidence calls for a rebuild from scratch')
    elif tier1:
        disp, why = 'Refine', f"the structure is sound ({shape or 'unclassified'}) and {len(tier1)} correctness candidate(s) need review within it"
    else:
        disp, why = 'Retain', f"the structure is sound ({shape or 'unclassified'}) and no correctness candidate was raised"
    md.append(f"**Proposed disposition for {model.get('name') or 'the model'}: {disp}.** {why[0].upper() + why[1:]}. This is PROPOSED from the evidence; the reviewer confirms it.\n")
    # keep
    keep = []
    nb = len(core['report_bindings'])
    if nb:
        keep.append(f"{nb - summ.get('unresolved_bindings', 0)} of {nb} visual bindings resolve to the model")
    firm = [r for r in (cov or {}).get('rows', []) if r.get('firm')]
    covered = [r for r in firm if r['status'] == 'COVERED']
    if firm:
        keep.append(f"{len(covered)} of {len(firm)} stated requirements are already served" + (': ' + ', '.join(r['kpi'] for r in covered[:5]) if covered else ''))
    ladder = hand.get('trust_ladder', [])
    rec = [l['name'] for l in ladder if l['rung'] in ('RECONCILED', 'OWNED')]
    if rec:
        keep.append(f"{len(rec)} measure(s) reconciled to a control total: {', '.join(rec[:4])}")
    md.append('**Keep.** ' + ('; '.join(keep) if keep else 'Nothing can be confirmed as sound from the evidence supplied') + '.\n')
    # fix first
    if findings:
        top = sorted([f for f in findings if f.get('tier') == 1], key=lambda f: ({'high': 0, 'review': 1, 'info': 2}.get(f.get('severity'), 3), f['finding_id']))[:3]
        fix = [f"{f['finding_id']}: {f['consequence']}" for f in top]
    else:
        order = sorted({r['rule_id'] for r in tier1}, key=lambda rid: (0 if any(x['severity'] == 'high' for x in tier1 if x['rule_id'] == rid) else 1, -by_rule[rid], rid))[:3]
        fix = [f"{rule_name[rid]} ({by_rule[rid]}, {rid})" for rid in order]
    md.append('**Fix first.** ' + ('; '.join(fix) + '. These are candidates for review until tested, not confirmed defects' if fix else 'No correctness candidate was raised') + '.\n')
    # not shown to the reader
    hid, bms, rls = by_rule.get('REP-013', 0), [r for r in results if r['rule_id'] == 'REP-014'], [r for r in results if r['rule_id'] == 'MOD-009']
    unseen = []
    if hid:
        unseen.append(f"{hid} hidden or locked filter(s) hold a hard-coded value")
    if bms:
        stale = sum(1 for r in bms if r['result_type'] == 'OBSERVED')
        unseen.append(f"{len({r['affected_object_ids'][0] for r in bms})} bookmark(s) restore saved filters" + (f", {stale} of them on a field the model no longer has" if stale else ''))
    if rls:
        unseen.append('workspace Admins, Members and Contributors are exempt from row-level security: ' +
                      (f"{rls[0].get('assignments')} role assignment(s) at those levels were supplied" + (f", {rls[0]['group_assignments']} of them to groups of unknown size" if rls[0].get('group_assignments') else '')
                       if rls[0]['result_type'] == 'OBSERVED' else 'who holds those roles was not supplied'))
    if unseen:
        md.append('**Not shown to the reader.** ' + '; '.join(unseen)[0].upper() + '; '.join(unseen)[1:] + '. Each can be deliberate. None is visible on the page, so each needs an owner who can say it is meant.\n')
    # cannot yet say
    open_el = [e for e in (pp or {}).get('elements', []) if e['status'] in ('NOT_TESTED', 'INSUFFICIENT_EVIDENCE')]
    cap = any(a['adapter'] == 'capture-pack' for a in core.get('adapters', []))
    if pp:
        md.append('**Cannot yet say.** ' + ((', '.join(e['element'].lower() for e in open_el) + ' are untested or lack evidence' + ('' if cap else '. Running the capture pack in Power BI Desktop closes most of these')) if open_el else 'Every Passport element has evidence behind its status') + '.\n')
    # missing for the decisions
    if cov:
        bos = cov.get('build_or_source') or {}
        build = [b for b in bos.get('build_now', []) if b['firm']]
        src = [n for n in bos.get('needs_sourcing', []) if n['unlocks_firm']]
        loose = [r for r in cov['rows'] if not r.get('firm')]
        parts = []
        if cov.get('context'):
            parts.append(f"Context: {cov['context'].rstrip('.')}")
        if build:
            parts.append(f"{len(build)} requirement(s) can be built from the data already in the model ({', '.join(b['kpi'] for b in build[:4])})")
        if src:
            parts.append(f"{len({u for n in src for u in n['unlocks_firm']})} requirement(s) wait on data that is not in the model; the sources that unlock most are " +
                         ', '.join(f"{n['item']} ({len(n['unlocks_firm'])})" for n in src[:3]))
        if not build and not src and firm:
            parts.append('no stated requirement is missing from the model')
        if loose:
            parts.append(f"{len(loose)} researched benchmark(s) are questions for you, not gaps, until you confirm they apply")
        md.append('**Missing for the decisions.** ' + '. '.join(parts) + '.\n')
    else:
        md.append('**Missing for the decisions.** No requirements were supplied, so nothing is said here about whether the model serves the decisions it should.\n')
    # report
    if focus and focus.get('status') == 'OK':
        vis = [p for p in focus['pages'] if not p['hidden']]
        served = [p for p in vis if p['serves']]
        first = [f"{f.get('label') or f['visual']} on {f['page']}" for f in focus['focus']]
        parts = []
        if cov:
            parts.append(f"{len(served)} of {len(vis)} visible page(s) carry a measure matched to a stated requirement")
        if first:
            parts.append('look first at ' + ', '.join(first) + ' (sketched in section 6)')
        if parts:
            md.append('**Report.** ' + '; '.join(parts)[0].upper() + '; '.join(parts)[1:] + '. The sketches are pointers, not a redesign.\n')
    # next step
    if lad:
        nxt = [f"{('DAX' if k == 'dax' else k.capitalize())}: {v['next']}" for k, v in lad['ladders'].items() if v.get('next')]
        if nxt:
            md.append('**Next step on each ladder.** ' + '; '.join(nxt) + '.\n')
    md.append('_Reviewer: add the two or three sentences of judgement a finance director needs, and confirm or change the proposed disposition. Everything above is derived from the evidence in the sections that follow._\n')
    return md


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
    md += capped((f"| {g['name']} | {g['table']} | {g['display_folder'] or '-'} | {g['format_string'] or '-'} | {g['derived_meaning'] or '-'} | {g.get('plain_english') or (g['description'] or '_to write_')} | {g.get('accountable_role') or '_to confirm_'} | {', '.join(g['used_in']) or '-'} |"
                  for g in hand.get('glossary_stubs', [])), 'glossary.csv')
    md.append('\n### Trust ladder\n')
    counts = {}
    for l in hand.get('trust_ladder', []):
        counts[l['rung']] = counts.get(l['rung'], 0) + 1
    md.append('Rungs: ' + ', '.join(f"{r} {counts.get(r, 0)}" for r in ('UNDEFINED', 'DEFINED', 'TESTED', 'RECONCILED', 'OWNED')) + '. What can be trusted is what has been defined, tested and reconciled; the rest is what the builder believed. '
              'UNDEFINED means the measure has no description and no test in this pack. It does not mean the number is wrong: evidence held elsewhere, such as release tests or a reconciliation file, moves a measure up once it is supplied.\n')
    md.append('| Measure | Rung | Tests | Control totals passed |\n|---|---|---|---|')
    order = {'OWNED': 0, 'RECONCILED': 1, 'TESTED': 2, 'DEFINED': 3, 'UNDEFINED': 4}
    md += capped((f"| {l['name']} | {l['rung']} | {', '.join(l['tests']) or '-'} | {', '.join(l['control_totals_passed']) or '-'} |"
                  for l in sorted(hand.get('trust_ladder', []), key=lambda l: order.get(l['rung'], 9))), 'trust-ladder.csv')
    md.append('\n### Dead objects\n')
    dead = hand.get('dead_objects', [])
    md.append((f"{len(dead)} object(s) unused in the supplied evidence. " if dead else 'None found. ') + hand.get('caveat', '') + ' Confirm against the workspace lineage view before retiring anything. Retire in two steps: hide the object, leave it for a full reporting cycle, then remove it.\n')
    if dead:
        md.append('| Kind | Object | Hidden | Reason |\n|---|---|---|---|')
        md += capped((f"| {d['kind']} | {d['name']} | {'yes' if d['hidden'] else 'no'} | {d['reason']} |" for d in dead), 'dead-objects.csv')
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
            if not r.get('firm'):
                continue
            if r['status'] == 'NOT_FEASIBLE':
                gaps.append({'id': r['ref'], 'gap': f"{r['kpi']} ({r['decision'] or 'no decision stated'})", 'kind': 'NOT_FEASIBLE', 'closes_with': f"a source for {', '.join(r['missing_dimensions'])} and a measure with the stated definition"})
            elif r['status'] == 'ABSENT':
                gaps.append({'id': r['ref'], 'gap': f"{r['kpi']} ({r['decision'] or 'no decision stated'})", 'kind': 'ABSENT', 'closes_with': 'a measure with the stated definition' + ('; the control evidence already exists as ' + ', '.join(c['test_id'] for c in r.get('control_evidence', [])) if r.get('control_evidence') else '')})
            elif r['status'] == 'DEFINED_NOT_SURFACED':
                gaps.append({'id': r['ref'], 'gap': f"{r['kpi']} is defined ({r['matched_measure']}) but on no page", 'kind': 'DEFINED_NOT_SURFACED', 'closes_with': 'a visual on the page that serves the decision'})
            elif r['status'] == 'COVERED' and r.get('matched_measure') and ladder.get(r['matched_measure']) in ('UNDEFINED', None):
                gaps.append({'id': r['ref'], 'gap': f"{r['kpi']} is covered by {r['matched_measure']}, which is UNDEFINED", 'kind': 'TRUST', 'closes_with': 'a description, a control total and an owner for the measure'})
        for r in cov['rows']:
            if not r.get('firm') and r['status'] in ('ABSENT', 'NOT_FEASIBLE'):
                gaps.append({'id': r['ref'], 'gap': f"{r['kpi']}: not found; benchmark unconfirmed ({r['provenance']})", 'kind': 'UNCONFIRMED', 'closes_with': 'the client confirming whether this benchmark applies; until then it is a question, not a gap'})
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
    base = performance_baseline(core, results)
    if base:
        stab.append('Performance baseline before any remodel (Performance Analyzer, same filters and cache state): ' + '; '.join(base))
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
    ap.add_argument('--focus', help='directory from build_visual_focus.py')
    ap.add_argument('--posture', default='client-engagement')
    ap.add_argument('--max-rows', type=int, default=check_report.MAX_ROWS, help='rows shown of each long list before pointing at its CSV file; 0 shows everything')
    args = ap.parse_args()
    check_report.MAX_ROWS = args.max_rows
    core = load(args.core)
    checks = load(args.checks) or {'results': []}
    hand = load(Path(args.handover) / 'handover.json') or {}
    bus_md = (Path(args.maps) / 'bus-matrix.md').read_text(encoding='utf-8') if args.maps and (Path(args.maps) / 'bus-matrix.md').exists() else None
    findings = findings_of(load(args.findings)) if args.findings else None
    cov = load(Path(args.coverage) / 'coverage.json') if args.coverage else None
    cov_md = (Path(args.coverage) / 'coverage.md').read_text(encoding='utf-8') if args.coverage and (Path(args.coverage) / 'coverage.md').exists() else None
    lad = load(Path(args.ladders) / 'ladders.json') if args.ladders else None
    lad_md = (Path(args.ladders) / 'ladders.md').read_text(encoding='utf-8') if args.ladders and (Path(args.ladders) / 'ladders.md').exists() else None
    pp_md = (Path(args.passport) / 'passport.md').read_text(encoding='utf-8') if args.passport and (Path(args.passport) / 'passport.md').exists() else None
    diff_md = (Path(args.diff) / 'diff.md').read_text(encoding='utf-8') if args.diff and (Path(args.diff) / 'diff.md').exists() else None
    pp = load(Path(args.passport) / 'passport.json') if args.passport else None
    bm = load(Path(args.maps) / 'bus-matrix.json') if args.maps else None
    focus = load(Path(args.focus) / 'visual-focus.json') if args.focus else None
    blocks = build_check(core, checks, hand, bus_md, findings, diff_md, args.posture, job='understand', focus_md=focus_block(args.focus, args.out))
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
    md = md[:1] + section_executive(core, checks, hand, cov, lad, pp, bm, findings, focus) + md[1:]
    Path(args.out).write_text('\n'.join(md) + '\n', encoding='utf-8')
    print(json.dumps({'output': args.out, 'sections': sum(1 for l in md if l.lstrip().startswith('## ')), 'gaps': sum(1 for b in insert for l in b.splitlines() if l.startswith('| R-') or l.startswith('| B-') or l.startswith('| TRUST'))}))


if __name__ == '__main__':
    main()
