#!/usr/bin/env python3
"""Derive the handover pack inputs from the evidence core.

    derive_handover.py <evidence-core.json> <output-dir>

Writes handover.json and handover.md containing, all DERIVED from the core:
  dead_objects     measures, columns, tables, hierarchies and shared queries that nothing in evidence uses,
                   with the report-coverage caveat stated on every entry
  change_impact    per object: what references it (DAX, relationships, sort-by, hierarchies, RLS, bindings,
                   filters), transitively for measures, with a blast radius count
  trust_ladder     per measure: UNDEFINED, DEFINED, TESTED, RECONCILED, OWNED from evidence only
  glossary_stubs   per visible measure: a derived meaning where the expression matches a recognisable
                   pattern, otherwise null for the reviewer to write
  rename_map       objects breaking the detected naming convention, a proposal, the blast radius of the
                   rename, and whether a description or display folder would do instead

Nothing here is a finding. The reviewer reads these and writes the handover narrative and findings.
"""
from __future__ import annotations
import argparse, json, re
from collections import defaultdict
from pathlib import Path

KEY_NAME = re.compile(r'(?<=[a-z0-9])(?:Key|ID|Id|SK|Ordinal)$|(?<=[_ ])(?:[Kk]ey|[Ii][Dd]|SK|sk|[Oo]rdinal|[Ss]ort(?:[Oo]rder)?)$|^(?:ID|Id|id|Key|key|Ordinal|ordinal|Sort ?Order|sort ?order)$')
VARIANT = re.compile(r'\s*(copy|\d+|new|old|v\d+|\(\d+\)|test|tmp|temp)$', re.I)


def q(name):
    return name if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name or '') else f"'{name}'"


def build_references(core):
    """Return dict object_id -> list of {by, kind, name, via} references."""
    refs = defaultdict(list)
    mname = {m['id']: m['name'] for m in core['measures']}
    for m in core['measures']:
        for d in m.get('measure_dependencies', []):
            refs[d].append({'by': m['id'], 'kind': 'measure', 'name': m['name'], 'via': 'dax'})
        for d in m.get('column_dependencies', []):
            refs[d].append({'by': m['id'], 'kind': 'measure', 'name': m['name'], 'via': 'dax'})
        for d in m.get('table_dependencies', []):
            refs[d].append({'by': m['id'], 'kind': 'measure', 'name': m['name'], 'via': 'dax'})
    for c in core['calculated_columns']:
        for d in c.get('measure_dependencies', []) + c.get('column_dependencies', []) + c.get('table_dependencies', []):
            refs[d].append({'by': c['id'], 'kind': 'calculated_column', 'name': f"{c['table']}[{c['name']}]", 'via': 'dax'})
    for t in core.get('calculated_tables', []):
        # a calculated table is built from these at refresh: none of them is dead while it exists
        for d in t.get('measure_dependencies', []) + t.get('column_dependencies', []) + t.get('table_dependencies', []):
            refs[d].append({'by': t['table_id'], 'kind': 'calculated_table', 'name': t['table'], 'via': 'dax'})
    for g in core['calculation_groups']:
        for it in g['items']:
            for d in it.get('measure_dependencies', []) + it.get('column_dependencies', []):
                refs[d].append({'by': g['id'], 'kind': 'calculation_item', 'name': f"{g['table']}/{it['name']}", 'via': 'dax'})
    for r in core['roles']:
        for tp in r['table_permissions']:
            for d in tp.get('column_dependencies', []) + tp.get('measure_dependencies', []) + tp.get('table_dependencies', []):
                refs[d].append({'by': r['id'], 'kind': 'role', 'name': r['name'], 'via': 'rls'})
            if tp.get('table_id') and tp.get('filter_expression'):
                refs[tp['table_id']].append({'by': r['id'], 'kind': 'role', 'name': r['name'], 'via': 'rls_filter'})
    for r in core['relationships']:
        for cid in (r.get('from_column_id'), r.get('to_column_id')):
            if cid:
                refs[cid].append({'by': r['id'], 'kind': 'relationship', 'name': r['name'], 'via': 'relationship'})
        for tid in (r.get('from_table_id'), r.get('to_table_id')):
            if tid:
                refs[tid].append({'by': r['id'], 'kind': 'relationship', 'name': r['name'], 'via': 'relationship'})
    cols_by = {(c['table'], c['name']): c for c in core['columns']}
    for c in core['columns']:
        if c.get('sort_by_column'):
            tgt = cols_by.get((c['table'], c['sort_by_column']))
            if tgt:
                refs[tgt['id']].append({'by': c['id'], 'kind': 'column', 'name': f"{c['table']}[{c['name']}]", 'via': 'sort_by'})
    for h in core['hierarchies']:
        for l in h['levels']:
            tgt = cols_by.get((h['table'], l.get('column')))
            if tgt:
                refs[tgt['id']].append({'by': h['id'], 'kind': 'hierarchy', 'name': f"{h['table']}.{h['name']}", 'via': 'hierarchy_level'})
    pages = {p['id']: p for p in core['report_pages']}
    visuals = {v['id']: v for v in core['report_visuals']}
    for b in core['report_bindings']:
        if b.get('resolved_object_id'):
            v = visuals.get(b.get('visual_id')) or {}
            pg = pages.get(b.get('page_id')) or {}
            refs[b['resolved_object_id']].append({'by': b.get('visual_id'), 'kind': 'visual', 'name': f"{pg.get('display_name') or b.get('page')} / {b.get('visual')}", 'via': f"binding:{b.get('role')}"})
    for f in core['report_filters']:
        if f.get('resolved_object_id'):
            refs[f['resolved_object_id']].append({'by': f['id'], 'kind': 'filter', 'name': f"{f['level']} filter on {f['owner']}", 'via': 'filter'})
    for qq in core['queries']:
        for d in qq.get('referenced_query_ids', []):
            refs[d].append({'by': qq['id'], 'kind': 'query', 'name': qq['name'], 'via': 'm_reference'})
    return refs, mname


def transitive_measures(core, refs):
    """measure_id -> set of measure ids that depend on it transitively."""
    direct = defaultdict(set)
    for mid, rs in refs.items():
        for r in rs:
            if r['kind'] == 'measure':
                direct[mid].add(r['by'])
    out = {}
    for m in core['measures']:
        seen, stack = set(), list(direct.get(m['id'], []))
        while stack:
            x = stack.pop()
            if x in seen:
                continue
            seen.add(x)
            stack.extend(direct.get(x, []))
        out[m['id']] = seen
    return out


def derived_meaning(m, cols, measures_by_id):
    e = re.sub(r'\s+', ' ', (m.get('expression') or '').strip())
    col = lambda mm: f"{mm.group(1) or mm.group(2)}[{mm.group(3)}]"
    pat = r"(?:'([^']+)'|([A-Za-z_][A-Za-z0-9_]*))\s*\[([^\]]+)\]"
    mm = re.fullmatch(r'(SUM|AVERAGE|MIN|MAX|COUNT|DISTINCTCOUNT|COUNTROWS)\s*\(\s*' + pat + r'\s*\)', e, re.I)
    if mm:
        fn = mm.group(1).upper()
        target = f"{mm.group(2) or mm.group(3)}[{mm.group(4)}]"
        word = {'SUM': 'Sum of', 'AVERAGE': 'Average of', 'MIN': 'Minimum of', 'MAX': 'Maximum of', 'COUNT': 'Count of non-blank', 'DISTINCTCOUNT': 'Distinct count of', 'COUNTROWS': 'Row count of'}[fn]
        return f'{word} {target}'
    mm = re.fullmatch(r'COUNTROWS\s*\(\s*\'?([^\'()]+?)\'?\s*\)', e, re.I)
    if mm:
        return f'Row count of {mm.group(1)}'
    mm = re.fullmatch(r'CALCULATE\s*\(\s*\[([^\]]+)\]\s*,\s*(DATESYTD|TOTALYTD|SAMEPERIODLASTYEAR|DATESMTD|DATESQTD|PREVIOUSMONTH|PREVIOUSYEAR)\s*\(.*\)\s*\)', e, re.I)
    if mm:
        word = {'DATESYTD': 'year to date', 'TOTALYTD': 'year to date', 'SAMEPERIODLASTYEAR': 'same period last year', 'DATESMTD': 'month to date', 'DATESQTD': 'quarter to date',
                'PREVIOUSMONTH': 'previous month', 'PREVIOUSYEAR': 'previous year'}[mm.group(2).upper()]
        return f'[{mm.group(1)}] {word}'
    mm = re.fullmatch(r'\[([^\]]+)\]\s*-\s*\[([^\]]+)\]', e)
    if mm:
        return f'[{mm.group(1)}] less [{mm.group(2)}]'
    mm = re.fullmatch(r'DIVIDE\s*\(\s*\[([^\]]+)\]\s*,\s*\[([^\]]+)\]\s*(?:,\s*[^)]*)?\)', e, re.I)
    if mm:
        return f'[{mm.group(1)}] divided by [{mm.group(2)}]'
    mm = re.fullmatch(r'DIVIDE\s*\(\s*\(?\s*\[([^\]]+)\]\s*-\s*\[([^\]]+)\]\s*\)?\s*,\s*\[([^\]]+)\]\s*(?:,\s*[^)]*)?\)', e, re.I)
    if mm:
        return f'[{mm.group(1)}] less [{mm.group(2)}], as a proportion of [{mm.group(3)}]'
    return None


def naming_convention(names):
    """Classify names; return (dominant, counts, per-name class)."""
    def cls(n):
        if re.fullmatch(r'[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+', n):
            return 'PascalCase'
        if re.fullmatch(r'[a-z0-9]+(?:_[a-z0-9]+)+', n):
            return 'snake_case'
        if re.fullmatch(r'[A-Z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+', n):
            return 'Pascal_Snake'
        if ' ' in n and re.fullmatch(r'[A-Z][^_]*', n):
            return 'Spaced Title'
        if ' ' in n:
            return 'spaced lower'
        if re.fullmatch(r'[A-Z][a-z0-9]+', n):
            return 'SingleWord'
        if re.fullmatch(r'[a-z][a-z0-9]*(?:[A-Z][a-z0-9]+)+', n):
            return 'camelCase'
        return 'other'
    per = {n: cls(n) for n in names}
    counts = defaultdict(int)
    for n, c in per.items():
        if c != 'SingleWord':
            counts[c] += 1
    ranked = sorted(counts.items(), key=lambda kv: -kv[1])
    dominant = ranked[0][0] if ranked and (len(ranked) == 1 or ranked[0][1] > ranked[1][1]) else None
    return dominant, dict(counts), per


def to_spaced(n):
    s = re.sub(r'[_]+', ' ', n)
    s = re.sub(r'(?<=[a-z0-9])(?=[A-Z])', ' ', s)
    s = re.sub(r'(?<=[A-Z])(?=[A-Z][a-z])', ' ', s)
    return ' '.join(w if w.isupper() else w[:1].upper() + w[1:] for w in s.split())


def to_pascal(n):
    return ''.join(w[:1].upper() + w[1:] for w in re.split(r'[\s_]+', n) if w)


def propose(name, dominant):
    if dominant in ('Spaced Title',):
        p = to_spaced(name)
    elif dominant in ('PascalCase',):
        p = to_pascal(name)
    elif dominant == 'snake_case':
        p = re.sub(r'(?<=[a-z0-9])(?=[A-Z])', '_', re.sub(r'\s+', '_', name)).lower()
    else:
        return None
    return p if p != name else None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('evidence_core')
    ap.add_argument('output_dir')
    args = ap.parse_args()
    core = json.loads(Path(args.evidence_core).read_text(encoding='utf-8'))
    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    refs, mname = build_references(core)
    trans = transitive_measures(core, refs)
    has_reports = bool(core['reports'])
    report_caveat = ('usage is judged against the supplied report(s) only; thin reports, Excel connections, composite models and Analyze-in-Excel users are not in evidence'
                     if has_reports else 'no report was supplied; usage can only be judged within the model, so "unused" means unreferenced by any measure, relationship, hierarchy, sort-by or RLS filter')
    tables = {t['id']: t for t in core['tables']}
    cols = {c['id']: c for c in core['columns']}
    measures_by_id = {m['id']: m for m in core['measures']}
    ev = lambda rec: rec.get('evidence', [])

    # ---- dead objects
    dead = []
    for m in core['measures']:
        rs = refs.get(m['id'], [])
        if not rs:
            dead.append({'kind': 'measure', 'id': m['id'], 'name': f"[{m['name']}]", 'hidden': m.get('is_hidden', False),
                         'reason': 'bound to no visual or filter and referenced by no measure, calculated column, calculation item or role' if has_reports else 'referenced by no measure, calculated column, calculation item or role',
                         'basis': 'DERIVED', 'caveat': report_caveat, 'evidence': ev(m)})
    date_key_ids = {c['id'] for c in core['columns'] if str((tables.get(c['table_id']) or {}).get('data_category') or '').lower() == 'time' and c.get('is_key')}
    for c in core['columns']:
        rs = refs.get(c['id'], [])
        if not rs and c['id'] not in date_key_ids and not (tables.get(c['table_id']) or {}).get('is_calculation_group'):
            dead.append({'kind': 'column', 'id': c['id'], 'name': f"{c['table']}[{c['name']}]", 'hidden': c.get('is_hidden', False),
                         'reason': 'in no relationship, hierarchy, sort-by, DAX expression, RLS filter, visual or filter', 'basis': 'DERIVED', 'caveat': report_caveat, 'evidence': ev(c)})
    for t in core['tables']:
        used_cols = any(refs.get(c['id']) for c in core['columns'] if c['table_id'] == t['id'])
        used_measures = any(refs.get(m['id']) for m in core['measures'] if m['table_id'] == t['id'])
        rel = any(r['kind'] == 'relationship' for r in refs.get(t['id'], []))
        if not (used_cols or used_measures or rel or t.get('is_calculation_group')):
            dead.append({'kind': 'table', 'id': t['id'], 'name': t['name'], 'hidden': t.get('is_hidden', False), 'reason': 'no relationship, no used column, no used measure',
                         'basis': 'DERIVED', 'caveat': report_caveat, 'evidence': ev(t)})
    for h in core['hierarchies']:
        if not refs.get(h['id']):
            dead.append({'kind': 'hierarchy', 'id': h['id'], 'name': f"{h['table']}.{h['name']}", 'hidden': h.get('is_hidden', False), 'reason': 'bound to no visual', 'basis': 'DERIVED', 'caveat': report_caveat, 'evidence': ev(h)})
    for qq in core['queries']:
        if qq.get('kind') == 'shared_expression' and not refs.get(qq['id']):
            dead.append({'kind': 'query', 'id': qq['id'], 'name': qq['name'], 'hidden': False, 'reason': 'shared expression referenced by no partition or other query', 'basis': 'DERIVED',
                         'caveat': 'a shared expression may be consumed by a dataflow or another model not in evidence', 'evidence': ev(qq)})
    for p in core['report_pages']:
        if p.get('hidden') and not any(b.get('target_page') == p['name'] for b in core['report_bookmarks']):
            dead.append({'kind': 'page', 'id': p['id'], 'name': p.get('display_name') or p['name'], 'hidden': True,
                         'reason': f"hidden {p.get('page_type', 'page').lower()} page targeted by no bookmark", 'basis': 'DERIVED',
                         'caveat': 'tooltip and drillthrough pages are reached through visual settings the adapter does not fully read; confirm before retiring', 'evidence': ev(p)})

    # ---- change impact
    impact = []
    for m in core['measures']:
        direct = refs.get(m['id'], [])
        tr = trans.get(m['id'], set())
        impact.append({'kind': 'measure', 'id': m['id'], 'name': f"[{m['name']}]", 'direct_references': direct,
                       'transitive_measures': sorted(f"[{mname[x]}]" for x in tr if x in mname),
                       'blast_radius': {'rename': len(direct) + len(tr), 'remove': len(direct) + len(tr)}, 'basis': 'DERIVED', 'caveat': report_caveat})
    for c in core['columns']:
        direct = refs.get(c['id'], [])
        dax_users = [r for r in direct if r['via'] == 'dax']
        tr = set()
        for r in dax_users:
            if r['kind'] == 'measure':
                tr |= trans.get(r['by'], set()) | {r['by']}
        impact.append({'kind': 'column', 'id': c['id'], 'name': f"{c['table']}[{c['name']}]", 'direct_references': direct,
                       'transitive_measures': sorted(f"[{mname[x]}]" for x in tr if x in mname),
                       'blast_radius': {'rename': len(direct) + len(tr - {r['by'] for r in dax_users}), 'remove': len(direct) + len(tr - {r['by'] for r in dax_users})},
                       'basis': 'DERIVED', 'caveat': report_caveat})
    for t in core['tables']:
        own_cols = [c for c in core['columns'] if c['table_id'] == t['id']]
        own_measures = [m for m in core['measures'] if m['table_id'] == t['id']]
        direct = refs.get(t['id'], [])
        col_refs = sum(len(refs.get(c['id'], [])) for c in own_cols)
        meas_refs = sum(len(refs.get(m['id'], [])) + len(trans.get(m['id'], set())) for m in own_measures)
        impact.append({'kind': 'table', 'id': t['id'], 'name': t['name'], 'direct_references': direct, 'column_count': len(own_cols), 'measure_count': len(own_measures),
                       'blast_radius': {'rename': len(direct) + col_refs + sum(len(refs.get(m['id'], [])) for m in own_measures), 'remove': len(direct) + col_refs + meas_refs},
                       'basis': 'DERIVED', 'caveat': report_caveat})
    for h in core['hierarchies']:
        direct = refs.get(h['id'], [])
        impact.append({'kind': 'hierarchy', 'id': h['id'], 'name': f"{h['table']}.{h['name']}", 'direct_references': direct, 'blast_radius': {'rename': len(direct), 'remove': len(direct)}, 'basis': 'DERIVED', 'caveat': report_caveat})
    impact.sort(key=lambda x: -x['blast_radius']['remove'])

    # ---- trust ladder
    ladder = []
    rt = core.get('runtime_evidence', [])
    reqs = core.get('requirements', [])
    for m in core['measures']:
        tests = [r for r in rt if f"[{m['name']}]" in (r.get('subject') or '')]
        ctrl = [r for r in tests if str(r.get('test_id') or '').startswith('T-CTRL') and str(r.get('status') or '').upper() == 'PASS']
        owned = any(m['name'] in json.dumps(rq) and (rq.get('accountable_role') or rq.get('named_owner')) for rq in reqs if isinstance(rq, dict))
        if owned:
            rung = 'OWNED'
        elif ctrl:
            rung = 'RECONCILED'
        elif tests:
            rung = 'TESTED'
        elif m.get('description'):
            rung = 'DEFINED'
        else:
            rung = 'UNDEFINED'
        ladder.append({'id': m['id'], 'name': f"[{m['name']}]", 'rung': rung, 'description_present': bool(m.get('description')), 'tests': [t.get('test_id') for t in tests],
                       'control_totals_passed': [t.get('test_id') for t in ctrl], 'basis': 'DERIVED', 'evidence': ev(m) + [e for t in tests for e in t.get('evidence', [])]})

    # ---- glossary stubs
    glossary = []
    for m in core['measures']:
        if m.get('is_hidden'):
            continue
        meaning = derived_meaning(m, cols, measures_by_id)
        glossary.append({'id': m['id'], 'name': m['name'], 'table': m['table'], 'format_string': m.get('format_string'), 'display_folder': m.get('display_folder'),
                         'description': m.get('description'), 'derived_meaning': meaning, 'meaning_basis': 'DERIVED' if meaning else None,
                         'plain_english': None, 'accountable_role': None, 'status': 'INFERRED', 'used_in': sorted({r['name'] for r in refs.get(m['id'], []) if r['kind'] == 'visual'}), 'evidence': ev(m)})

    # ---- rename map
    rename = []
    imp_by_id = {x['id']: x for x in impact}
    table_names = [t['name'] for t in core['tables'] if not t.get('is_calculation_group')]
    role = {t['id']: (t.get('role_by_topology') or {}).get('value') for t in core['tables']}
    prefixed = [n for n in table_names if re.match(r'^(Dim|Fact|Bridge)[A-Z]', n)]
    if len(prefixed) >= max(2, 0.6 * len(table_names)):
        for t in core['tables']:
            n = t['name']
            if t.get('is_calculation_group') or re.match(r'^(Dim|Fact|Bridge)[A-Z]', n):
                continue
            pre = {'fact': 'Fact', 'dimension': 'Dim', 'bridge': 'Bridge'}.get(role[t['id']])
            if pre:
                rename.append({'kind': 'table', 'id': t['id'], 'current': n, 'proposed': pre + to_pascal(n), 'rationale': f"{len(prefixed)} of {len(table_names)} tables use a role prefix; this one does not",
                               'blast_radius': imp_by_id[t['id']]['blast_radius']['rename'], 'prefer_description_or_folder': False, 'basis': 'DERIVED'})
    visible_cols = [c for c in core['columns'] if not c.get('is_hidden') and not (tables.get(c['table_id']) or {}).get('is_hidden')]
    dominant, counts, per = naming_convention([c['name'] for c in visible_cols])
    total_classed = sum(counts.values())
    if dominant and total_classed and counts[dominant] / total_classed >= 0.7:
        for c in visible_cols:
            if per[c['name']] not in (dominant, 'SingleWord'):
                p = propose(c['name'], dominant)
                if p:
                    rename.append({'kind': 'column', 'id': c['id'], 'current': f"{c['table']}[{c['name']}]", 'proposed': f"{c['table']}[{p}]", 'rationale': f"visible columns are {counts[dominant]}/{total_classed} {dominant}",
                                   'blast_radius': imp_by_id[c['id']]['blast_radius']['rename'], 'prefer_description_or_folder': imp_by_id[c['id']]['blast_radius']['rename'] > 3, 'basis': 'DERIVED'})
    for c in visible_cols:
        if KEY_NAME.search(c['name'] or '') and role.get(c['table_id']) in ('dimension', 'snowflake_or_mixed', 'fact'):
            rename.append({'kind': 'column', 'id': c['id'], 'current': f"{c['table']}[{c['name']}]", 'proposed': None, 'rationale': 'technical column visible to users; hide rather than rename',
                           'blast_radius': imp_by_id[c['id']]['blast_radius']['rename'], 'prefer_description_or_folder': True, 'basis': 'DERIVED'})
    names = {m['name']: m for m in core['measures']}
    for n, m in names.items():
        base = VARIANT.sub('', n).strip()
        if base and base != n and base in names:
            rename.append({'kind': 'measure', 'id': m['id'], 'current': f'[{n}]', 'proposed': None, 'rationale': f'variant of [{base}]; retire or give it a name that states the difference',
                           'blast_radius': imp_by_id[m['id']]['blast_radius']['rename'], 'prefer_description_or_folder': False, 'basis': 'DERIVED'})
    mdom, mcounts, mper = naming_convention([m['name'] for m in core['measures'] if not m.get('is_hidden')])
    mtotal = sum(mcounts.values())
    if mdom and mtotal and mcounts[mdom] / mtotal >= 0.7:
        for m in core['measures']:
            if not m.get('is_hidden') and mper.get(m['name']) not in (mdom, 'SingleWord'):
                p = propose(m['name'], mdom)
                if p:
                    rename.append({'kind': 'measure', 'id': m['id'], 'current': f"[{m['name']}]", 'proposed': f'[{p}]', 'rationale': f'visible measures are {mcounts[mdom]}/{mtotal} {mdom}',
                                   'blast_radius': imp_by_id[m['id']]['blast_radius']['rename'], 'prefer_description_or_folder': False, 'basis': 'DERIVED'})
    conventions = {'tables': {'role_prefixed': len(prefixed), 'total': len(table_names)}, 'visible_columns': {'dominant': dominant, 'counts': counts}, 'visible_measures': {'dominant': mdom, 'counts': mcounts}}

    payload = {'basis': 'DERIVED', 'report_coverage': 'SUPPLIED' if has_reports else 'NONE', 'caveat': report_caveat, 'dead_objects': dead, 'change_impact': impact,
               'trust_ladder': ladder, 'glossary_stubs': glossary, 'naming_conventions': conventions, 'rename_map': rename}
    (out / 'handover.json').write_text(json.dumps(payload, indent=2), encoding='utf-8')

    # ---- markdown
    md = ['# Handover derivations (DERIVED from the evidence core)\n', f'Report coverage: **{payload["report_coverage"]}**. {report_caveat}.\n', '## Dead objects\n']
    if dead:
        md.append('| Kind | Object | Hidden | Reason |\n|---|---|---|---|')
        md += [f"| {d['kind']} | {d['name']} | {'yes' if d['hidden'] else 'no'} | {d['reason']} |" for d in dead]
    else:
        md.append('None found.')
    md.append('\n## Change impact (largest blast radius first)\n')
    md.append('| Kind | Object | Direct refs | Transitive measures | Remove radius |\n|---|---|---|---|---|')
    md += [f"| {x['kind']} | {x['name']} | {len(x['direct_references'])} | {len(x.get('transitive_measures', []))} | {x['blast_radius']['remove']} |" for x in impact[:25]]
    md.append('\n## Trust ladder\n')
    md.append('UNDEFINED means no description and no test in this pack, not that the number is wrong.\n')
    md.append('| Measure | Rung | Tests | Control totals passed |\n|---|---|---|---|')
    md += [f"| {l['name']} | {l['rung']} | {', '.join(l['tests']) or '-'} | {', '.join(l['control_totals_passed']) or '-'} |" for l in ladder]
    md.append('\n## Glossary stubs (meaning is DERIVED from expression patterns where possible; plain English and accountable role are for the reviewer and the client)\n')
    md.append('| Measure | Table | Folder | Format | Derived meaning | Used in |\n|---|---|---|---|---|---|')
    md += [f"| {g['name']} | {g['table']} | {g['display_folder'] or '-'} | {g['format_string'] or '-'} | {g['derived_meaning'] or '-'} | {', '.join(g['used_in']) or '-'} |" for g in glossary]
    md.append('\n## Rename map\n')
    if rename:
        md.append('| Kind | Current | Proposed | Rationale | Blast radius | Prefer description/folder |\n|---|---|---|---|---|---|')
        md += [f"| {r['kind']} | {r['current']} | {r['proposed'] or '(retire or hide)'} | {r['rationale']} | {r['blast_radius']} | {'yes' if r['prefer_description_or_folder'] else 'no'} |" for r in rename]
    else:
        md.append('No convention breaks detected.')
    (out / 'handover.md').write_text('\n'.join(md) + '\n', encoding='utf-8')
    print(json.dumps({'output_dir': str(out), 'dead_objects': len(dead), 'change_impact': len(impact), 'trust_ladder': {r: sum(1 for l in ladder if l['rung'] == r) for r in ('UNDEFINED', 'DEFINED', 'TESTED', 'RECONCILED', 'OWNED')},
                      'glossary_stubs': len(glossary), 'derived_meanings': sum(1 for g in glossary if g['derived_meaning']), 'rename_map': len(rename)}))


if __name__ == '__main__':
    main()
