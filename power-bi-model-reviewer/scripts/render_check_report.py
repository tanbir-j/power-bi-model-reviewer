#!/usr/bin/env python3
"""Render the `check` report from the evidence core and the derived outputs.

    render_check_report.py <core.json> <checks.json> <out.md>
        [--handover <dir>] [--maps <dir>] [--findings <findings.json>] [--diff <dir>] [--posture own-model|client-engagement]

Follows the report skeleton in SKILL.md. When reviewer-written findings are supplied (validated
with validate_review_outputs.py) they are rendered by tier with falsifier and status; otherwise the
rule results are rendered as CANDIDATE/OBSERVED with a note that dispositions are still to be
written. Every statement is followed by where it comes from. Nothing here re-reads raw artefacts.
"""
from __future__ import annotations
import argparse, json, os
import sys
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))
from build_evidence_core import source_display  # noqa: E402
from collections import defaultdict
from pathlib import Path

TIER_NAME = {1: 'Tier 1 - correctness', 2: 'Tier 2 - performance', 3: 'Tier 3 - maintainability and governance', 4: 'Tier 4 - presentation'}


MAX_ROWS = 25  # long lists are cut here in the report; the full lists are the CSV files beside the handover guide


def capped(rows, csv_name):
    """The first MAX_ROWS rows of a table, with a line saying where the rest is. 0 means no limit."""
    rows = list(rows)
    if not MAX_ROWS or len(rows) <= MAX_ROWS:
        return rows
    return rows[:MAX_ROWS] + ['', f'_Showing {MAX_ROWS} of {len(rows)}. The full list is `data/{csv_name}`, written by `build_handover_guide.py`._']


def findings_of(data):
    """Findings from a file that holds either {"findings": [...]} or a bare list."""
    return data if isinstance(data, list) else (data or {}).get('findings')


def load(p):
    return json.loads(Path(p).read_text(encoding='utf-8')) if p and Path(p).exists() else None


def pct(n, d):
    return f'{(100 * n / d):.0f}%' if d else 'n/a'


def short_auth(a):
    return (a or '').split(';')[0].strip()


def names(core):
    n = {}
    for t in core['tables']:
        n[t['id']] = t['name']
    for c in core['columns']:
        n[c['id']] = f"{c['table']}[{c['name']}]"
    for m in core['measures']:
        n[m['id']] = f"[{m['name']}]"
    for r in core['relationships']:
        n[r['id']] = f"{r.get('from_table')}[{r.get('from_column')}] -> {r.get('to_table')}[{r.get('to_column')}]"
    for h in core['hierarchies']:
        n[h['id']] = f"{h['table']}.{h['name']}"
    for q in core['queries']:
        n[q['id']] = f"query {q['name']}"
    for s in core['sources']:
        n[s['id']] = s['name']
    for p in core['report_pages']:
        n[p['id']] = f"page {p.get('display_name') or p['name']}"
    for v in core['report_visuals']:
        n[v['id']] = f"{v.get('page')} / {v.get('name')}"
    for b in core['report_bindings']:
        n[b['id']] = f"binding {b.get('visual')}:{b.get('role')}"
    for t in core['report_themes']:
        n[t['id']] = f"theme {t.get('name')}"
    for m in core['models']:
        n[m['id']] = f"model {m.get('name')}"
    return n


def performance_baseline(core, results):
    """What to time before any structural change, so a later claim of improvement has something to stand on.
    Emitted only when a rule gives a reason to expect a remodel. Returns a list of lines, or []."""
    if not any(r['rule_id'] in ('REL-001', 'REL-002', 'REL-004', 'REL-005', 'PERF-002', 'PERF-003', 'PERF-004', 'MOD-008') for r in results):
        return []
    visible = {p['id']: p for p in core['report_pages'] if not p.get('hidden')}
    load = defaultdict(int)
    for b in core['report_bindings']:
        if b.get('page_id') in visible and b.get('kind') in ('measure', 'aggregation'):
            load[b.get('visual_id')] += 1
    vis = {v['id']: v for v in core['report_visuals']}
    top = sorted(load.items(), key=lambda kv: (-kv[1], str((vis.get(kv[0]) or {}).get('name'))))[:5]
    lines = [f"{(visible[vis[v]['page_id']].get('display_name') or vis[v].get('page'))} / {vis[v]['name']} ({vis[v].get('visual_type')}, {n} measure binding(s))" for v, n in top if v in vis]
    lines += ['full refresh duration', 'model size and the largest columns (capture pack 07 to 09)']
    return lines


def build_check(core, checks, handover=None, bus_md=None, findings=None, diff_md=None, posture='own-model', job='check', focus_md=None):
    """Return the ordered list of markdown blocks for sections 1-7, the diff section, section 12 and the appendices.
    render_understand_report.py inserts sections 8-11 before section 12."""
    nm = names(core)
    results = checks.get('results', [])
    md = []
    cap = None
    args = type('A', (), {'posture': posture})()

    # ------------------------------------------------------------------ 1 what this is
    model = (core.get('models') or [{}])[0]
    reports = core.get('reports') or []
    md.append(f"# Power BI model {job}: {model.get('name') or 'unnamed model'}\n")
    md.append('## 1. What this is\n')
    md.append(f"Job: **{job}** ({'builder' if job == 'check' else 'inheritor'}). Posture: **{args.posture}**. Evidence core {core.get('core_version')} built {core.get('created_at_utc', '')[:19]}.")
    md.append(f"Model **{model.get('name')}** ({model.get('format')}, compatibility level {model.get('compatibility_level') or 'unknown'}), definition hash `{(model.get('definition_sha256') or '')[:16]}`."
              + (f" Report{'s' if len(reports) > 1 else ''}: " + ', '.join(f"**{r.get('name')}** (`{(r.get('definition_sha256') or '')[:16]}`)" for r in reports) + '.' if reports else ' No report was supplied.'))
    adapters = defaultdict(lambda: defaultdict(int))
    for a in core.get('adapters', []):
        adapters[a['adapter'].split(':')[0]][a.get('coverage_status')] += 1
    md.append('\nEvidence sources and coverage:\n')
    md.append('| Adapter | Files | Coverage |\n|---|---|---|')
    for ad, cov in sorted(adapters.items()):
        md.append(f"| {ad} | {sum(cov.values())} | " + ', '.join(f'{k} ({v})' for k, v in cov.items()) + ' |')
    intake = core.get('intake') or {}
    counts = intake.get('counts') or {}
    md.append(f"\nIntake: {counts.get('EXAMINED', 0)} files examined and scanned, {counts.get('EXCLUDED_BY_POLICY', 0)} excluded by policy (project shell, local settings, cache, binary and image assets), "
              f"{counts.get('UNEXAMINED', 0)} unexamined. Intake hash `{(intake.get('inputs_sha256') or '')[:16]}`.")
    cap = next((a for a in core.get('adapters', []) if a['adapter'] == 'capture-pack'), None)
    md.append('Capture pack: ' + (f"supplied ({', '.join(cap.get('files', []))}); {len(core.get('runtime_evidence', []))} test results recorded as runtime evidence." if cap else 'not supplied; no test has been executed against the deployed model, so every test status below is NOT_RUN until the capture tests are run.'))
    ext = core.get('external_findings') or []
    if ext:
        md.append('External tool exports registered: ' + ', '.join(f"{e['tool']} ({Path(e['file']).name})" for e in ext) + '. Their results are read by the reviewer and cited where used.')
    s = core.get('summary', {})
    md.append(f"\nIn evidence: {s.get('tables', 0)} tables, {s.get('columns', 0)} columns, {s.get('relationships', 0)} relationships ({s.get('unresolved_relationships', 0)} unresolved), {s.get('measures', 0)} measures, "
              f"{s.get('calculated_columns', 0)} calculated columns, {s.get('calculation_groups', 0)} calculation groups, {s.get('roles', 0)} roles, {s.get('queries', 0)} queries from {s.get('sources', 0)} derived sources; "
              f"{s.get('report_pages', 0)} pages, {s.get('report_visuals', 0)} visuals, {s.get('report_bindings', 0)} bindings ({s.get('unresolved_bindings', 0)} unresolved).")
    md.append('\nWhat was not examined: data (no rows were read; counts come only from the capture pack where supplied), the Power BI Service (workspace, refresh history, usage, lineage to thin reports), and any report not in the pack. '
              'A `FULL_BY_ADAPTER` coverage is complete for that adapter\'s scope, not proof that the supplied project was complete.')
    for d in core.get('diagnostics', []):
        if d.get('objects'):
            md.append(f"\n**Drift:** {d['issue']}: {', '.join(d['objects'])}.")

    # ------------------------------------------------------------------ 2 bus matrix
    md.append('\n## 2. Bus matrix and shape\n')
    if bus_md:
        md.append(bus_md.replace('# Bus matrix (DERIVED)', '').strip())
    else:
        md.append('Run `generate_maps.py` and pass `--maps` to include the bus matrix.')
    roles = defaultdict(list)
    for t in core['tables']:
        roles[(t.get('role_by_topology') or {}).get('value', 'unknown')].append(t['name'])
    md.append('\nTable roles (DERIVED from topology): ' + '; '.join(f"{k}: {', '.join(v)}" for k, v in sorted(roles.items())) + '.')
    fa = core.get('filter_analysis') or {}
    if fa.get('ambiguous_pairs') and not bus_md:
        md.append('Ambiguity candidates: ' + '; '.join(f"{p['from_table']} -> {p['to_table']} ({p['path_count']} active paths)" for p in fa['ambiguous_pairs']) + '. Candidates for REL-005, not defects: the engine may refuse or weight some paths.')

    # ------------------------------------------------------------------ 3 findings
    md.append('\n## 3. Findings by tier\n')
    if findings:
        md.append(f'{len(findings)} findings written and validated. Statuses: ' + ', '.join(f"{k} {v}" for k, v in sorted(defaultdict(int, {f['test_status']: sum(1 for x in findings if x['test_status'] == f['test_status']) for f in findings}).items())) + '.\n')
        by_tier = defaultdict(list)
        for f in findings:
            by_tier[f.get('tier')].append(f)
        for tier in sorted(by_tier):
            md.append(f'### {TIER_NAME.get(tier, tier)}\n')
            for f in sorted(by_tier[tier], key=lambda x: ({'high': 0, 'review': 1, 'info': 2}.get(x.get('severity'), 3), x['finding_id'])):
                objs = ', '.join(nm.get(o, o) for o in f.get('affected_object_ids', [])[:6])
                md.append(f"**{f['finding_id']}** ({f['severity']}, {f['evidence_basis']}, test {f['test_status']}) {f['hypothesis']}")
                md.append(f"- Affects: {objs or '-'}")
                md.append(f"- Consequence: {f['consequence']}")
                md.append(f"- Authority: {f['authority']}")
                md.append(f"- Falsifier: {f['falsifier']}" + (f" Result: {f['test_result']}." if f.get('test_result') not in (None, '') else ''))
                md.append(f"- Recommendation: {f['recommendation']} Disposition: {f['disposition']}." + (f" Depends on: {f['dependency']}." if f.get('dependency') and f['dependency'].lower() != 'none' else ''))
                ill = f.get('illustration')
                if isinstance(ill, dict):
                    lang = (ill.get('language') or 'dax').lower()
                    md.append(f"- Illustration (PROPOSED, not applied). Equivalence test: {ill['equivalence_test']}")
                    md.append(f"\n  Before:\n\n```{lang}\n{ill['before']}\n```\n\n  After:\n\n```{lang}\n{ill['after']}\n```")
                md.append('')
    else:
        md.append(f"{len(results)} rule results ({checks.get('summary', {}).get('candidates', 0)} CANDIDATE, {checks.get('summary', {}).get('observed', 0)} OBSERVED). "
                  'No reviewer findings supplied yet: each row below needs a disposition, and CANDIDATEs need a falsifier before they become findings. Nothing here is PASS or FAIL.\n')
        by_tier = defaultdict(list)
        for r in results:
            by_tier[r.get('tier')].append(r)
        for tier in sorted(by_tier):
            md.append(f'### {TIER_NAME.get(tier, tier)}\n')
            md.append('| Rule | Type | Severity | Observation | Authority | Interpretation |\n|---|---|---|---|---|---|')
            for r in sorted(by_tier[tier], key=lambda x: ({'high': 0, 'review': 1, 'info': 2}.get(x.get('severity'), 3), x['rule_id'])):
                md.append(f"| {r['rule_id']} | {r['result_type']} | {r['severity']} | {r['message']} | {short_auth(r['authority'])} | {r['interpretation']} |")
            md.append('')

    # ------------------------------------------------------------------ 4 naming
    md.append('## 4. Naming and navigation\n')
    if handover:
        conv = handover.get('naming_conventions', {})
        t = conv.get('tables', {})
        vc = conv.get('visible_columns', {})
        vm = conv.get('visible_measures', {})
        md.append(f"Tables: {t.get('role_prefixed', 0)} of {t.get('total', 0)} carry a role prefix. Visible columns: dominant convention {vc.get('dominant') or 'none'} ({vc.get('counts')}). Visible measures: dominant {vm.get('dominant') or 'none'} ({vm.get('counts')}).")
        rm = handover.get('rename_map', [])
        if rm:
            md.append('\n| Kind | Current | Proposed | Rationale | Blast radius | Cheaper fix |\n|---|---|---|---|---|---|')
            for r in rm:
                md.append(f"| {r['kind']} | {r['current']} | {r['proposed'] or 'retire or hide'} | {r['rationale']} | {r['blast_radius']} | {'description or folder' if r['prefer_description_or_folder'] else '-'} |")
            md.append('\nBlast radius counts DAX references, relationships, sort-by, hierarchies, RLS and report bindings in the supplied evidence; it is a lower bound. ' + handover.get('caveat', ''))
        else:
            md.append('No convention breaks detected in the supplied evidence.')
        nav = [r for r in results if r['family'] == 'NAV']
        if nav:
            md.append('\n' + '\n'.join(f"- {r['rule_id']}: {r['message']}" for r in nav))
    else:
        md.append('Run `derive_handover.py` and pass `--handover` for the convention analysis and rename map.')

    # ------------------------------------------------------------------ 5 governance
    md.append('\n## 5. Governance and quality smells\n')
    ms = core['measures']
    tb = [t for t in core['tables'] if not t.get('is_calculation_group')]
    src = core['sources']
    desc_t = sum(1 for t in tb if t.get('description'))
    desc_m = sum(1 for m in ms if m.get('description'))
    fmt_m = sum(1 for m in ms if m.get('format_string'))
    fold_m = sum(1 for m in ms if m.get('display_folder'))
    modes = defaultdict(int)
    for p in core['partitions']:
        modes[str(p.get('mode') or 'unknown').lower()] += 1
    md.append(f"Posture, evidence by evidence: descriptions on {desc_t}/{len(tb)} tables ({pct(desc_t, len(tb))}) and {desc_m}/{len(ms)} measures ({pct(desc_m, len(ms))}); format strings on {fmt_m}/{len(ms)} measures; display folders on {fold_m}/{len(ms)}. "
              f"Sources: {len(src)} connector calls, {sum(1 for s_ in src if s_.get('argument_is_parameter'))} parameterised, {sum(1 for s_ in src if s_.get('first_argument', '').startswith(chr(34)) if s_.get('first_argument'))} with a literal first argument. "
              f"Storage: {', '.join(f'{k} ({v})' for k, v in modes.items()) or 'unknown'}. Roles: {len(core['roles'])}. "
              + ('The deployed model differs from the files (see drift above). ' if any(d.get('objects') for d in core.get('diagnostics', [])) else 'No drift between files and deployed model is in evidence' + (' (no capture pack).' if not cap else '.')))
    gov = [r for r in results if r['family'] in ('GOV', 'PQ')]
    if gov:
        md.append('\n| Rule | Observation | Consequence (interpretation) |\n|---|---|---|')
        for r in gov:
            md.append(f"| {r['rule_id']} | {r['message']} | {r['interpretation']} |")
    md.append('\nEach row is a smell with a stated consequence, not a data-defect claim. The falsifier for each is in `references/governance-and-quality-smells.md`.')
    if handover and handover.get('dead_objects'):
        dead = handover['dead_objects']
        md.append(f"\nUnused in the supplied evidence ({len(dead)}): " + ', '.join(d['name'] for d in dead) + f". {handover.get('caveat', '')} Confirm with the workspace lineage view before retiring anything.")

    # ------------------------------------------------------------------ 6 report design
    md.append('\n## 6. Report design\n')
    if core['report_pages']:
        md.append('| Page | Type | Hidden | Visuals | Filters |\n|---|---|---|---|---|')
        pf = defaultdict(int)
        for f in core['report_filters']:
            pf[f.get('owner')] += 1
        for p in sorted(core['report_pages'], key=lambda x: (x.get('order') is None, x.get('order') or 0)):
            md.append(f"| {p.get('display_name') or p['name']} | {p.get('page_type')} | {'yes' if p.get('hidden') else 'no'} | {p.get('visual_count', 0)} | {pf.get(p['name'], 0)} |")
        md.append('\n| Page / visual | Type | Bindings | Title | Alt text |\n|---|---|---|---|---|')
        bcount = defaultdict(int)
        for b in core['report_bindings']:
            bcount[b.get('visual_id')] += 1
        pages = {p['id']: p for p in core['report_pages']}
        vrows = []
        for v in core['report_visuals']:
            f = v.get('formatting') or {}
            vrows.append(f"| {(pages.get(v.get('page_id')) or {}).get('display_name') or v.get('page')} / {v.get('label') or v['name']} | {v.get('visual_type')} | {bcount.get(v['id'], 0)} | {f.get('title_text') or '-'} | {'yes' if f.get('alt_text') else 'no'} |")
        md += capped(vrows, 'visuals.csv')
        theme = core['report_themes'][0] if core['report_themes'] else None
        if theme:
            md.append(f"\nTheme {theme.get('name')}: {len(theme.get('data_colors') or [])} data colours, foreground {theme.get('foreground')} on background {theme.get('background')}.")
        rep = [r for r in results if r['family'] == 'REP']
        if rep:
            md.append('\n| Rule | Observation | Principle |\n|---|---|---|')
            for r in rep:
                md.append(f"| {r['rule_id']} | {r['message']} | {short_auth(r['authority'])} |")
        md.append('\nCommentary by page type (Few for operational and management pages, Knaflic for executive pages) is written by the reviewer against `references/report-design.md`, anchored to the visual ids above. Where a judgement needs the picture, the falsifier is "supply a render of this page".')
        if focus_md:
            md.append('\n### Where to focus (PROPOSED)\n')
            md.append(focus_md)
        else:
            md.append('\nRun `build_visual_focus.py` and pass `--focus` to add what each page is for and up to three before-and-after sketches.')
    else:
        md.append('No report in the pack; the model was checked without its consumers. Bindings, dead-object and blast-radius statements are limited accordingly.')

    # ------------------------------------------------------------------ 7 next rung (placeholder until ladders exist)
    md.append('\n## 7. Next rung on each ladder\n')
    md.append('Architecture, DAX and functional ladders are placed by the reviewer from the evidence triggers in this report (`references/art-of-the-possible.md`). Each suggestion must name its trigger, prerequisite and effort; nothing untriggered.')

    # ------------------------------------------------------------------ since last review (unnumbered; sits after section 7 in check, after the Passport in understand)
    if diff_md:
        md.append('\n## Since the previous review\n')
        md.append(diff_md.replace('# Since the previous review (DERIVED)', '').replace('\n## ', '\n### ').strip())

    # ------------------------------------------------------------------ 12 open items
    md.append('__INSERT_UNDERSTAND__')
    md.append('\n## 12. Open items and what would close them\n')
    items = []
    not_run = [k for k in checks.get('skipped') or [] if k.get('reason') != 'no handler']
    if not_run:
        items.append(f"{len(not_run)} rule(s) stopped with an error and gave no result: " + ', '.join(k['rule_id'] for k in not_run) + '. Their absence from this report is not a pass. Report the error with the model shape that caused it.')
    ur = [r for r in core['relationships'] if r.get('resolution') != 'RESOLVED']
    if ur:
        items.append(f"{len(ur)} relationship(s) reference tables not in the pack: " + ', '.join(nm[r['id']] for r in ur) + '. Supply the missing definitions or confirm they were removed.')
    ub = [b for b in core['report_bindings'] if b.get('resolution') == 'UNRESOLVED']
    if ub:
        items.append(f"{len(ub)} visual binding(s) point at fields not in the model: " + ', '.join(f"{b.get('visual')} -> {b.get('entity')}.{b.get('property') or b.get('hierarchy')}" for b in ub) + '. Either the pack is incomplete or the visuals are broken.')
    partial = [a for a in core.get('adapters', []) if a.get('coverage_status') in ('PARTIAL', 'RAW_TEXT_ONLY', 'UNKNOWN') and a['adapter'] not in ('pbir-visual',)]
    if partial:
        items.append(f"{len(partial)} file(s) at reduced coverage: " + ', '.join(sorted({a['adapter'] for a in partial})) + '. Statements drawn from them carry that coverage.')
    base = performance_baseline(core, results)
    if base:
        items.append('No performance baseline. Before any remodel, record Performance Analyzer timings under the same filters and cache state for: ' + '; '.join(base) + '. No improvement can be claimed without it.')
    if not cap:
        items.append('No capture pack: run `scripts/capture-pack/*.dax` and the generated tests query, return the CSVs, and rebuild the core with `--capture`. This is what turns NOT_RUN into PASS or FAIL.')
    if findings:
        nr = [f['finding_id'] for f in findings if f['test_status'] == 'NOT_RUN']
        if nr:
            items.append(f"{len(nr)} finding(s) untested: {', '.join(nr)}. Their falsifiers are stated above.")
    cands = [r for r in results if r['result_type'] == 'CANDIDATE']
    if not findings and cands:
        items.append(f"{len(cands)} CANDIDATE result(s) need a disposition (retain, refine, remodel, rebuild, retire, investigate) and a falsifier before they are findings.")
    for d in core.get('diagnostics', []):
        if d.get('objects'):
            items.append('Deployed model and files differ; agree which is the source of truth and re-capture after the next commit.')
    if handover and handover.get('dead_objects'):
        items.append('Dead-object list to confirm against workspace lineage (thin reports, Excel, composite models) before retirement.')
    md += [f'- {i}' for i in items] or ['- None. Every statement above is evidenced at the coverage stated.']

    # ------------------------------------------------------------------ appendices
    md.append('\n## Appendix A. Inventories\n')
    md.append('### Sources and queries\n')
    md.append('Addresses, parameter values and filter text are not reproduced in this report. They are in the code companion (`code/`), written by `build_handover_guide.py`.\n')
    md.append('| Source | Connector | Argument | Used by |\n|---|---|---|---|')
    for s_ in src:
        md.append(f"| {source_display(s_)} | {s_['connector']} | {'parameter' if s_.get('argument_is_parameter') else 'written into the query'} | {len(s_.get('used_by_query_ids', []))} queries |")
    md.append('\n| Query | Kind | Language | Loads to | Features |\n|---|---|---|---|---|')
    tn = {t['id']: t['name'] for t in core['tables']}
    md += capped((f"| {q['name']} | {q['kind']} | {q['language']} | {tn.get(q.get('destination_table_id'), '-')} | {', '.join(q.get('features', [])) or '-'} |" for q in core['queries']), 'queries.csv')
    md.append('\n### Semantic model\n')
    md.append('| Table | Role | Hidden | Columns | Measures | Rows (capture) | Description |\n|---|---|---|---|---|---|---|')
    ccount, mcount = defaultdict(int), defaultdict(int)
    for c in core['columns']:
        ccount[c['table_id']] += 1
    for m in ms:
        mcount[m['table_id']] += 1
    md += capped((f"| {t['name']} | {(t.get('role_by_topology') or {}).get('value')} | {'yes' if t.get('is_hidden') else 'no'} | {ccount[t['id']]} | {mcount[t['id']]} | {(t.get('statistics') or {}).get('row_count', '-')} | {'yes' if t.get('description') else 'no'} |"
                  for t in core['tables']), 'tables.csv')
    md.append('\n| Relationship | Cardinality | Direction | Active | Security |\n|---|---|---|---|---|')
    md += capped((f"| {nm[r['id']]} | {r.get('from_cardinality')}:{r.get('to_cardinality')} | {r.get('cross_filtering_behavior')} | {'yes' if r.get('is_active', True) else 'no'} | {r.get('security_filtering_behavior')} |"
                  for r in core['relationships']), 'relationships.csv')
    if core['roles']:
        md.append('\n| Role | Permission | Tables with a row filter | Filter text |\n|---|---|---|---|')
        for r in core['roles']:
            md.append(f"| {r['name']} | {r.get('model_permission')} | " + (', '.join(tp['table'] for tp in r['table_permissions'] if tp.get('filter_expression')) or '-') + ' | `code/roles/` |')
    md.append('\n### DAX catalogue\n')
    md.append('| Measure | Table | Folder | Format | Depends on | Described |\n|---|---|---|---|---|---|')
    md += capped((f"| [{m['name']}] | {m.get('table')} | {m.get('display_folder') or '-'} | {m.get('format_string') or '-'} | {', '.join(nm.get(x, x) for x in m.get('measure_dependencies', [])) or '-'} | {'yes' if m.get('description') else 'no'} |"
                  for m in ms), 'measures.csv')
    if core['calculation_groups']:
        for g in core['calculation_groups']:
            md.append(f"\nCalculation group {g['table']} (precedence {g.get('precedence')}): " + ', '.join(i['name'] for i in g['items']) + '.')

    md.append('\n## Appendix B. Matrices\n')
    md.append('### Storage mode\n')
    md.append('| Table | Mode | Source type |\n|---|---|---|')
    for p in core['partitions']:
        md.append(f"| {p['table']} | {p.get('mode') or '-'} | {p.get('source_type') or '-'} |")
    date_tables = {t['id']: t['name'] for t in core['tables'] if str(t.get('data_category') or '').lower() == 'time'}
    md.append('\n### Date roles\n')
    if date_tables:
        md.append('| From | To date table | Active | Role |\n|---|---|---|---|')
        for r in core['relationships']:
            if r.get('to_table_id') in date_tables or r.get('from_table_id') in date_tables:
                md.append(f"| {r.get('from_table')}[{r.get('from_column')}] | {r.get('to_table')} | {'yes' if r.get('is_active', True) else 'no'} | {'default' if r.get('is_active', True) else 'inactive role (needs USERELATIONSHIP)'} |")
    else:
        md.append('No table is marked as a date table (dataCategory Time); date roles cannot be mapped.')
    md.append('\n### Grain (INFERRED from keys and relationships; confirm with the owner)\n')
    md.append('| Fact table | Key columns in evidence | Inferred grain statement |\n|---|---|---|')
    fk_by_table = defaultdict(list)
    for r in core['relationships']:
        if str(r.get('from_cardinality')).lower() == 'many' and r.get('from_table_id'):
            fk_by_table[r['from_table_id']].append(r.get('from_column'))
    for t in core['tables']:
        if (t.get('role_by_topology') or {}).get('value') == 'fact':
            keys = fk_by_table.get(t['id'], [])
            md.append(f"| {t['name']} | {', '.join(keys) or '-'} | one row per combination of {', '.join(k.replace('Key', '') for k in keys) if keys else 'unknown'}" + (f"; {t['description']}" if t.get('description') else '') + ' |')
    return md


def focus_block(focus_dir, out_path):
    """The body of visual-focus.md, demoted to sit under section 6, with sketch paths made relative to the report."""
    if not focus_dir or not (Path(focus_dir) / 'visual-focus.md').exists():
        return None
    body = (Path(focus_dir) / 'visual-focus.md').read_text(encoding='utf-8').split('\n', 1)[1]
    rel = os.path.relpath(Path(focus_dir).resolve(), Path(out_path).resolve().parent).replace(os.sep, '/')
    body = body.replace('](focus-', '](' + ('' if rel == '.' else rel + '/') + 'focus-')
    return body.replace('\n### ', '\n##### ').replace('\n## ', '\n#### ').strip()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('core')
    ap.add_argument('checks')
    ap.add_argument('out')
    ap.add_argument('--handover')
    ap.add_argument('--maps')
    ap.add_argument('--findings')
    ap.add_argument('--diff')
    ap.add_argument('--focus', help='directory from build_visual_focus.py')
    ap.add_argument('--posture', default='own-model')
    ap.add_argument('--max-rows', type=int, default=MAX_ROWS, help='rows shown of each long list before pointing at its CSV file; 0 shows everything')
    args = ap.parse_args()
    globals()['MAX_ROWS'] = args.max_rows
    core = load(args.core)
    checks = load(args.checks) or {'results': []}
    handover = load(Path(args.handover) / 'handover.json') if args.handover else None
    bus_md = (Path(args.maps) / 'bus-matrix.md').read_text(encoding='utf-8') if args.maps and (Path(args.maps) / 'bus-matrix.md').exists() else None
    findings = findings_of(load(args.findings)) if args.findings else None
    diff_md = (Path(args.diff) / 'diff.md').read_text(encoding='utf-8') if args.diff and (Path(args.diff) / 'diff.md').exists() else None
    md = [b for b in build_check(core, checks, handover, bus_md, findings, diff_md, args.posture, focus_md=focus_block(args.focus, args.out)) if b != '__INSERT_UNDERSTAND__']
    Path(args.out).write_text('\n'.join(md) + '\n', encoding='utf-8')
    print(json.dumps({'output': args.out, 'sections': sum(1 for l in md if l.lstrip().startswith('## ')), 'findings_rendered': len(findings) if findings else 0, 'rule_results_rendered': 0 if findings else len(checks.get('results', []))}))


if __name__ == '__main__':
    main()
