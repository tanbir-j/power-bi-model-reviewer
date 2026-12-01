#!/usr/bin/env python3
"""Diff two evidence cores of the same model so a repeat review reports the delta.

    diff_evidence_cores.py <previous-core.json> <current-core.json> <output-dir>
                           [--previous-checks <checks.json>] [--current-checks <checks.json>]

Writes diff.json and diff.md. Objects are matched by their stable id (a hash of kind and qualified
name), so a rename appears as a removal plus an addition and is flagged as a probable rename when
the expression or position is identical. Property changes are listed per object for the fields
that matter to a review. Rule results are matched by rule id and affected object ids.
"""
from __future__ import annotations
import argparse, hashlib, json, re
from collections import defaultdict
from pathlib import Path

WATCH = {
    'tables': ['name', 'is_hidden', 'data_category', 'description'],
    'columns': ['data_type', 'is_hidden', 'is_key', 'summarize_by', 'sort_by_column', 'format_string', 'display_folder', 'description', 'expression'],
    'measures': ['expression', 'format_string', 'display_folder', 'description', 'is_hidden', 'table'],
    'relationships': ['from_table', 'from_column', 'to_table', 'to_column', 'from_cardinality', 'to_cardinality', 'cross_filtering_behavior', 'is_active', 'security_filtering_behavior', 'resolution'],
    'hierarchies': ['levels', 'is_hidden'],
    'partitions': ['mode', 'source_type', 'expression'],
    'queries': ['expression', 'kind', 'features'],
    'roles': ['model_permission', 'table_permissions'],
    'calculation_groups': ['precedence', 'items'],
    'report_pages': ['display_name', 'hidden', 'page_type', 'visual_count', 'order'],
    'report_visuals': ['visual_type', 'position', 'formatting', 'hidden'],
    'report_bindings': ['kind', 'entity', 'property', 'hierarchy', 'level', 'role', 'resolution'],
    'report_filters': ['field', 'type', 'resolution', 'hidden', 'locked', 'literal_count', 'operators', 'fingerprint'],
    'report_bookmarks': ['target_page', 'suppress_data', 'filters'],
    'report_measures': ['expression', 'entity'],
    'report_themes': ['data_colors', 'background', 'foreground', 'text_classes'],
    'sources': ['connector', 'first_argument', 'argument_is_parameter'],
}
LABEL = {'tables': lambda x: x['name'], 'columns': lambda x: f"{x['table']}[{x['name']}]", 'measures': lambda x: f"[{x['name']}]",
         'relationships': lambda x: f"{x.get('from_table')}[{x.get('from_column')}] -> {x.get('to_table')}[{x.get('to_column')}]",
         'hierarchies': lambda x: f"{x['table']}.{x['name']}", 'partitions': lambda x: f"{x['table']}/{x.get('name')}", 'queries': lambda x: x['name'],
         'roles': lambda x: x['name'], 'calculation_groups': lambda x: x['table'], 'report_pages': lambda x: x.get('display_name') or x['name'],
         'report_visuals': lambda x: f"{x.get('page')} / {x.get('name')}", 'report_bindings': lambda x: f"{x.get('page')} / {x.get('visual')} : {x.get('role')} -> {x.get('entity')}.{x.get('property') or x.get('hierarchy')}",
         'report_filters': lambda x: f"{x.get('level')} filter {x.get('name')}", 'report_themes': lambda x: x.get('name'), 'sources': lambda x: x.get('name'),
         'report_bookmarks': lambda x: x.get('display_name') or x.get('name'), 'report_measures': lambda x: f"[{x.get('name')}] (report-level)"}


def _masked(text):
    if not isinstance(text, str):
        return text
    return f'<{len(text)} characters, {hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]}>'


def norm(v):
    if isinstance(v, str):
        return ' '.join(v.split())
    return v


def diff_section(prev, cur, section):
    p = {x['id']: x for x in prev.get(section, []) if isinstance(x, dict) and x.get('id')}
    c = {x['id']: x for x in cur.get(section, []) if isinstance(x, dict) and x.get('id')}
    added = [c[i] for i in c if i not in p]
    removed = [p[i] for i in p if i not in c]
    changed = []
    for i in c:
        if i in p:
            deltas = {}
            for f in WATCH.get(section, []):
                a, b = norm(p[i].get(f)), norm(c[i].get(f))
                if a != b:
                    if isinstance(a, dict) and isinstance(b, dict):
                        for k in sorted(set(a) | set(b)):
                            if norm(a.get(k)) != norm(b.get(k)):
                                deltas[f'{f}.{k}'] = {'before': a.get(k), 'after': b.get(k)}
                    elif f == 'expression' and section in ('queries', 'partitions'):
                        # Power Query text can hold a file path or a server name. Say that it changed, and by how much; do not reprint it.
                        deltas[f] = {'before': _masked(a), 'after': _masked(b)}
                    else:
                        deltas[f] = {'before': a, 'after': b}
            if deltas:
                changed.append({'id': i, 'label': LABEL[section](c[i]), 'changes': deltas})
    # probable renames: removed + added with identical expression/position
    renames = []
    for r in list(removed):
        key = norm(r.get('expression')) if section in ('measures', 'columns', 'queries') else (json.dumps(r.get('position')) if section == 'report_visuals' else None)
        if not key:
            continue
        for a in list(added):
            akey = norm(a.get('expression')) if section in ('measures', 'columns', 'queries') else (json.dumps(a.get('position')) if section == 'report_visuals' else None)
            if akey == key and LABEL[section](a) != LABEL[section](r):
                renames.append({'from': LABEL[section](r), 'to': LABEL[section](a), 'from_id': r['id'], 'to_id': a['id'], 'basis': 'INFERRED', 'note': 'identical expression or position; probable rename'})
                removed.remove(r)
                added.remove(a)
                break
    return {'added': [{'id': x['id'], 'label': LABEL[section](x)} for x in added], 'removed': [{'id': x['id'], 'label': LABEL[section](x)} for x in removed],
            'changed': changed, 'probable_renames': renames}


CLASS_ORDER = ['DEFINITION_CHANGED', 'SECURITY_CHANGED', 'HIDDEN_FILTER_CHANGED', 'REMOVED_IN_USE', 'FILTER_PATH_CHANGED', 'TYPE_CHANGED', 'RENAMED_IN_USE']
CLASS_TITLE = {'DEFINITION_CHANGED': 'Same name, different definition', 'SECURITY_CHANGED': 'Security changed', 'HIDDEN_FILTER_CHANGED': 'A filter the reader cannot see or change',
               'REMOVED_IN_USE': 'Removed while in use', 'FILTER_PATH_CHANGED': 'Filter path changed', 'TYPE_CHANGED': 'Data type changed', 'RENAMED_IN_USE': 'Renamed while in use'}
USAGE_COVERAGE = ('Followed: visuals and filters bound to the object, measures that depend on it at any depth, and report-level measures that name it. '
                  'Not followed: calculation items, calculated columns, thin reports, Excel connections and composite models.')


def _usage(core):
    """What an object feeds, from one core: the visuals bound to it, and the measures that depend on it at any depth."""
    direct_vis, deps = defaultdict(set), defaultdict(set)
    name = {m['id']: f"[{m['name']}]" for m in core.get('measures') or []}
    for b in (core.get('report_bindings') or []) + (core.get('report_filters') or []):
        if b.get('resolved_object_id'):
            direct_vis[b['resolved_object_id']].add(b.get('visual_id') or b.get('id'))
    for m in core.get('measures') or []:
        for k in ('measure_dependencies', 'column_dependencies', 'table_dependencies'):
            for o in m.get(k) or []:
                deps[o].add(m['id'])
    by_name = {m['name'].lower(): m['id'] for m in core.get('measures') or []}
    for rm in core.get('report_measures') or []:  # a report-level measure names model measures in square brackets
        name[rm['id']] = f"[{rm.get('name')}] (report-level)"
        for ref in set(re.findall(r'\[([^\]]+)\]', rm.get('expression') or '')):
            if ref.lower() in by_name:
                deps[by_name[ref.lower()]].add(rm['id'])
    for c in core.get('columns') or []:  # a table is in use when any of its columns is
        direct_vis[c.get('table_id')] |= direct_vis.get(c['id'], set())
        deps[c.get('table_id')] |= deps.get(c['id'], set())

    def footprint(oid_):
        seen, stack = set(), list(deps.get(oid_, ()))
        while stack:
            x = stack.pop()
            if x not in seen:
                seen.add(x)
                stack.extend(deps.get(x, ()))
        dv = set(direct_vis.get(oid_, ()))
        iv = set().union(*[direct_vis.get(m, set()) for m in seen]) - dv if seen else set()
        return len(dv), len(iv), sorted(name.get(m, m) for m in seen)
    return footprint


def _feeds(nd, ni, dm):
    parts = []
    if nd:
        parts.append(f'{nd} visual(s) or filter(s) directly')
    if dm:
        parts.append(f"{len(dm)} dependent measure(s) ({', '.join(dm[:4])}{' and more' if len(dm) > 4 else ''})" + (f', which feed {ni} more visual(s)' if ni else ''))
    return ' and '.join(parts) or 'nothing in the supplied report(s)'


def _q(name):
    return "'" + str(name).replace("'", "''") + "'"


def equivalence_tests(prev, cur, sections):
    """For each measure whose definition changed under the same name: DAX that evaluates the previous definition beside the
    current one, in the current model, at the grand total and across up to three columns the measure is shown against.
    A changed expression is not proof of a changed number. These tests are what settles it."""
    pm = {m['id']: m for m in prev.get('measures') or []}
    cm = {m['id']: m for m in cur.get('measures') or []}
    cols = {c['id']: c for c in cur.get('columns') or []}
    vis_of, cols_on = defaultdict(set), defaultdict(list)
    for b in cur.get('report_bindings') or []:
        rid = b.get('resolved_object_id')
        if rid in cm:
            vis_of[rid].add(b.get('visual_id'))
        elif b.get('kind') == 'column' and rid in cols:
            cols_on[b.get('visual_id')].append(rid)
    defines, rows, tests = [], [], []
    n = 0
    for ch in sections['measures']['changed']:
        if 'expression' not in ch['changes'] or ch['id'] not in pm or ch['id'] not in cm or not pm[ch['id']].get('expression'):
            continue
        n += 1
        m = cm[ch['id']]
        cur_ref, prev_name = '[' + m['name'].replace(']', ']]') + ']', '__previous ' + m['name'].replace(']', ']]')
        body = '\n'.join('        ' + line for line in str(pm[ch['id']]['expression']).strip().splitlines())
        defines.append(f"    MEASURE {_q(m['table'])}[{prev_name}] =\n{body}")
        differs = f'NOT ({cur_ref} == [{prev_name}])'
        contexts = [('at the grand total', f'IF({differs}, 1, 0)')]
        seen = []
        for v in sorted(x for x in vis_of.get(ch['id'], ()) if x):
            for cid in cols_on.get(v, []):
                if cid not in seen:
                    seen.append(cid)
        for cid in seen[:3]:
            c = cols[cid]
            contexts.append((f"by {c['table']}[{c['name']}]", f"COUNTROWS(FILTER(VALUES({_q(c['table'])}[{c['name']}]), {differs})) + 0"))
        for i, (label, expr) in enumerate(contexts, 1):
            tid = f'T-EQV-{n:02d}-{i:02d}'
            subject = f"[{m['name']}] previous against current definition, {label}".replace('"', '""')
            rows.append(f'    ROW(\n        "test_id", "{tid}",\n        "subject", "{subject}",\n        "result", {expr},\n        "expected", 0,\n'
                        f'        "status", IF({expr} = 0, "PASS", "FAIL")\n    )')
            tests.append({'test_id': tid, 'measure_id': ch['id'], 'measure': f"[{m['name']}]", 'context': label})
    if not rows:
        return None, []
    dax = ('// Equivalence tests - generated by diff_evidence_cores.py. Run in DAX query view against the CURRENT model; export as tests.csv.\n'
           '// Each previous definition is restated as a query-scoped measure and compared with the current measure. The result is a count of\n'
           '// contexts where they differ, so nothing but counts leaves the model. PASS on every row shows the result is unchanged in the contexts\n'
           '// tested. It does not prove equivalence everywhere. The comparison is strict, so BLANK and 0 count as different.\n'
           '// The previous definition runs in the current model: if something it depends on has also changed, test that measure as well.\n'
           'DEFINE\n' + '\n'.join(defines) + '\nEVALUATE\n' + ('UNION(\n' + ',\n'.join(rows) + '\n)\n' if len(rows) > 1 else rows[0].strip() + '\n'))
    return dax, tests


def breaking_changes(prev, cur, sections, tests=()):
    """Which changes can alter a number or break a report. A changed definition under an unchanged name comes first: nothing
    breaks, so nothing warns. Whether the number changed is not established here; the equivalence tests establish it."""
    fp_prev, fp_cur = _usage(prev), _usage(cur)
    out = []

    def add(cls, label, oid_, detail, foot=(0, 0, ()), **extra):
        nd, ni, dm = foot
        out.append({'class': cls, 'label': label, 'id': oid_, 'detail': detail, 'visuals_direct': nd, 'visuals_indirect': ni, 'dependent_measures': list(dm), 'basis': 'DERIVED', **extra})

    test_ids = defaultdict(list)
    for t in tests:
        test_ids[t['measure_id']].append(t['test_id'])
    for sec, noun in (('measures', 'Measure'), ('columns', 'Calculated column')):
        for ch in sections[sec]['changed']:
            if 'expression' in ch['changes']:
                foot = fp_cur(ch['id'])
                ids = test_ids.get(ch['id'], [])
                how = (f" Run {ids[0]} to {ids[-1]} in equivalence-tests.dax" if len(ids) > 1 else (f' Run {ids[0]} in equivalence-tests.dax' if ids else ' No equivalence test could be generated for it'))
                add('DEFINITION_CHANGED', ch['label'], ch['id'], f"{noun} {ch['label']} keeps its name and has a new definition. Whether its result changed has not been established."
                    f"{how}. It feeds {_feeds(*foot)}", foot, numerical_equivalence='NOT_ESTABLISHED', equivalence_tests=ids)
    for ch in sections.get('report_measures', {}).get('changed', []):
        if 'expression' in ch['changes']:
            add('DEFINITION_CHANGED', ch['label'], ch['id'], f"Report-level measure {ch['label']} keeps its name and has a new definition. Whether its result changed has not been established",
                fp_cur(ch['id']), numerical_equivalence='NOT_ESTABLISHED', equivalence_tests=[])
    for r in sections['roles']['removed']:
        add('SECURITY_CHANGED', r['label'], r['id'], f"Security role {r['label']} was removed. Rows it restricted are no longer restricted by it")
    for r in sections['roles']['added']:
        add('SECURITY_CHANGED', r['label'], r['id'], f"Security role {r['label']} was added. Readers assigned to it see fewer rows than before")
    for ch in sections['roles']['changed']:
        add('SECURITY_CHANGED', ch['label'], ch['id'], f"Security role {ch['label']} has a different filter ({', '.join(sorted(ch['changes']))})")
    pf = {f['id']: f for f in prev.get('report_filters') or []}
    cf = {f['id']: f for f in cur.get('report_filters') or []}

    def restricted(f):
        return bool(f) and bool(f.get('hidden') or f.get('locked')) and (f.get('literal_count') or 0) > 0

    for a in sections['report_filters']['added']:
        if restricted(cf.get(a['id'])):
            add('HIDDEN_FILTER_CHANGED', a['label'], a['id'], f"A hidden or locked {a['label']} with a hard-coded value was added. The population the report shows may have narrowed")
    for r in sections['report_filters']['removed']:
        if restricted(pf.get(r['id'])):
            add('HIDDEN_FILTER_CHANGED', r['label'], r['id'], f"A hidden or locked {r['label']} with a hard-coded value was removed. The population the report shows may have widened")
    for ch in sections['report_filters']['changed']:
        if not (restricted(pf.get(ch['id'])) or restricted(cf.get(ch['id']))):
            continue
        keys, said = set(ch['changes']), []
        if any(k == 'field' or k.startswith('field.') for k in keys):
            said.append('the field it filters')
        if 'hidden' in keys:
            said.append('whether it is hidden')
        if 'locked' in keys:
            said.append('whether it is locked')
        if 'literal_count' in keys:
            said.append('the number of hard-coded values')
        elif 'fingerprint' in keys:
            said.append('its hard-coded value(s), which are not shown here')
        if 'operators' in keys:
            said.append('its condition')
        if said:
            add('HIDDEN_FILTER_CHANGED', ch['label'], ch['id'], f"The {ch['label']} changed in {', '.join(said)}")
    quiet = 0
    for sec, noun in (('measures', 'Measure'), ('columns', 'Column'), ('tables', 'Table')):
        for r in sections[sec]['removed']:
            foot = fp_prev(r['id'])
            if foot[0] or foot[2]:
                add('REMOVED_IN_USE', r['label'], r['id'], f"{noun} {r['label']} was removed while it fed {_feeds(*foot)}", foot)
            else:
                quiet += 1
    for r in sections['relationships']['removed']:
        add('FILTER_PATH_CHANGED', r['label'], r['id'], f"Relationship {r['label']} was removed. Filters no longer travel along it")
    for r in sections['relationships']['added']:
        add('FILTER_PATH_CHANGED', r['label'], r['id'], f"Relationship {r['label']} was added. Filters now travel along it")
    for ch in sections['relationships']['changed']:
        keys = sorted(set(ch['changes']) & {'is_active', 'from_cardinality', 'to_cardinality', 'cross_filtering_behavior', 'security_filtering_behavior', 'from_column', 'to_column'})
        if keys:
            add('FILTER_PATH_CHANGED', ch['label'], ch['id'], f"Relationship {ch['label']} changed in {', '.join(keys)}")
    for ch in sections['columns']['changed']:
        if 'data_type' in ch['changes']:
            d = ch['changes']['data_type']
            add('TYPE_CHANGED', ch['label'], ch['id'], f"Column {ch['label']} changed type from {d['before']} to {d['after']}. Joins, sorts and comparisons on it can behave differently", fp_cur(ch['id']))
    for sec in ('measures', 'columns'):
        for r in sections[sec]['probable_renames']:
            foot = fp_prev(r['from_id'])
            if foot[0] or foot[2]:
                add('RENAMED_IN_USE', f"{r['from']} -> {r['to']}", r['to_id'], f"{r['from']} was renamed to {r['to']} while it fed {_feeds(*foot)}. Power BI carries a rename into the same "
                    'project, and not into thin reports, Excel connections or composite models', foot)
    out.sort(key=lambda b: (CLASS_ORDER.index(b['class']), -(b['visuals_direct'] + b['visuals_indirect'] + len(b['dependent_measures'])), b['label']))
    return out, quiet


def diff_checks(prev, cur, id_map=None):
    if not (prev and cur):
        return None
    id_map = id_map or {}
    key = lambda r, m: (r['rule_id'], tuple(sorted(m.get(x, x) for x in r.get('affected_object_ids', []))))
    p = {key(r, id_map): r for r in prev.get('results', [])}
    c = {key(r, {}): r for r in cur.get('results', [])}
    new = [c[k] for k in c if k not in p]
    resolved = [p[k] for k in p if k not in c]
    return {'new': [{'rule_id': r['rule_id'], 'tier': r.get('tier'), 'message': r['message']} for r in new],
            'resolved': [{'rule_id': r['rule_id'], 'tier': r.get('tier'), 'message': r['message']} for r in resolved],
            'unchanged': sum(1 for k in c if k in p)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('previous_core')
    ap.add_argument('current_core')
    ap.add_argument('output_dir')
    ap.add_argument('--previous-checks')
    ap.add_argument('--current-checks')
    args = ap.parse_args()
    prev = json.loads(Path(args.previous_core).read_text(encoding='utf-8'))
    cur = json.loads(Path(args.current_core).read_text(encoding='utf-8'))
    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    pm = (prev.get('models') or [{}])[0]
    cm = (cur.get('models') or [{}])[0]
    identity = {'previous': {'name': pm.get('name'), 'definition_sha256': pm.get('definition_sha256'), 'created_at_utc': prev.get('created_at_utc'), 'core_version': prev.get('core_version')},
                'current': {'name': cm.get('name'), 'definition_sha256': cm.get('definition_sha256'), 'created_at_utc': cur.get('created_at_utc'), 'core_version': cur.get('core_version')},
                'same_model_name': pm.get('name') == cm.get('name'), 'definition_changed': pm.get('definition_sha256') != cm.get('definition_sha256'),
                'same_core_version': prev.get('core_version') == cur.get('core_version')}
    sections = {s: diff_section(prev, cur, s) for s in WATCH}
    pc = json.loads(Path(args.previous_checks).read_text(encoding='utf-8')) if args.previous_checks else None
    cc = json.loads(Path(args.current_checks).read_text(encoding='utf-8')) if args.current_checks else None
    id_map = {r['from_id']: r['to_id'] for d in sections.values() for r in d['probable_renames']}
    checks = diff_checks(pc, cc, id_map)
    pf, cf = prev.get('filter_analysis') or {}, cur.get('filter_analysis') or {}
    filt = {'ambiguous_pairs_before': len(pf.get('ambiguous_pairs', [])), 'ambiguous_pairs_after': len(cf.get('ambiguous_pairs', [])),
            'directed_cycle_before': pf.get('directed_cycle'), 'directed_cycle_after': cf.get('directed_cycle')}
    summary = {s: {'added': len(d['added']), 'removed': len(d['removed']), 'changed': len(d['changed']), 'probable_renames': len(d['probable_renames'])} for s, d in sections.items()}
    total = sum(v['added'] + v['removed'] + v['changed'] + v['probable_renames'] for v in summary.values())
    eq_dax, eq_tests = equivalence_tests(prev, cur, sections)
    breaking, quiet = breaking_changes(prev, cur, sections, eq_tests)
    if eq_dax:
        (out / 'equivalence-tests.dax').write_text(eq_dax, encoding='utf-8')
    payload = {'basis': 'DERIVED', 'identity': identity, 'summary': summary, 'total_changes': total, 'breaking': breaking, 'removed_without_known_use': quiet,
               'equivalence_tests': eq_tests, 'usage_coverage': USAGE_COVERAGE,
               'sections': sections, 'filter_analysis': filt, 'checks': checks,
               'note': 'objects matched by stable id; a rename appears as removed plus added unless flagged as a probable rename; property changes limited to review-relevant fields'}
    (out / 'diff.json').write_text(json.dumps(payload, indent=2), encoding='utf-8')
    md = ['# Since the previous review (DERIVED)\n']
    md.append(f"Model: {identity['current']['name']} (previous: {identity['previous']['name']}). Definition hash {'changed' if identity['definition_changed'] else 'unchanged'}. "
              f"Previous core built {identity['previous']['created_at_utc']}, current {identity['current']['created_at_utc']}. {total} change(s) across {sum(1 for v in summary.values() if any(v.values()))} section(s).\n")
    if not identity['same_model_name']:
        md.append('**Warning: model names differ; confirm this is the same model before reading the delta as change.**\n')
    md.append('## Changes that can alter numbers or break reports\n')
    if breaking:
        md.append('Read these first. A definition that changes under the same name breaks nothing and warns nobody, so it leads. A changed expression is not proof of a changed number: '
                  + ('run `equivalence-tests.dax` against the current model and return the result as tests.csv. A PASS shows the result is unchanged in the contexts tested, not everywhere.\n' if eq_tests else 'no equivalence test was needed here.\n'))
        md.append(USAGE_COVERAGE + '\n')
        for cls in CLASS_ORDER:
            rows = [b for b in breaking if b['class'] == cls]
            if rows:
                md.append(f'**{CLASS_TITLE[cls]}**\n')
                md += [f"- {b['detail']}." for b in rows]
                md.append('')
    else:
        md.append('None. No definition, security role, hidden filter, filter path or data type changed, and nothing in use was removed or renamed.\n')
    if quiet:
        md.append(f'{quiet} removed object(s) had no use in the supplied report(s) or measures. Thin reports, Excel connections and composite models are not in evidence.\n')
    for s, d in sections.items():
        if not any((d['added'], d['removed'], d['changed'], d['probable_renames'])):
            continue
        md.append(f'## {s.replace("_", " ")}\n')
        for r in d['probable_renames']:
            md.append(f"- probable rename: {r['from']} -> {r['to']} (INFERRED)")
        for a in d['added']:
            md.append(f"- added: {a['label']}")
        for r in d['removed']:
            md.append(f"- removed: {r['label']}")
        for ch in d['changed']:
            md.append(f"- changed: {ch['label']}")
            for f, v in ch['changes'].items():
                b, a = json.dumps(v['before'])[:90], json.dumps(v['after'])[:90]
                md.append(f"    - {f}: {b} -> {a}")
        md.append('')
    if filt['ambiguous_pairs_before'] != filt['ambiguous_pairs_after'] or filt['directed_cycle_before'] != filt['directed_cycle_after']:
        md.append(f"## filter analysis\n\n- ambiguous table pairs: {filt['ambiguous_pairs_before']} -> {filt['ambiguous_pairs_after']}; directed cycle: {filt['directed_cycle_before']} -> {filt['directed_cycle_after']}\n")
    if checks:
        md.append(f"## rule results\n\n{len(checks['new'])} new, {len(checks['resolved'])} resolved, {checks['unchanged']} unchanged.\n")
        for r in checks['new']:
            md.append(f"- new: {r['rule_id']} (tier {r['tier']}) {r['message']}")
        for r in checks['resolved']:
            md.append(f"- resolved: {r['rule_id']} (tier {r['tier']}) {r['message']}")
    (out / 'diff.md').write_text('\n'.join(md) + '\n', encoding='utf-8')
    print(json.dumps({'output_dir': str(out), 'total_changes': total, 'breaking': len(breaking), 'definition_changed': identity['definition_changed'],
                      'checks': {'new': len(checks['new']), 'resolved': len(checks['resolved'])} if checks else None}))


if __name__ == '__main__':
    main()
