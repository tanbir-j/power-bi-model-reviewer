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
import argparse, json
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
    'report_filters': ['field', 'type', 'resolution'],
    'report_themes': ['data_colors', 'background', 'foreground', 'text_classes'],
    'sources': ['connector', 'first_argument', 'argument_is_parameter'],
}
LABEL = {'tables': lambda x: x['name'], 'columns': lambda x: f"{x['table']}[{x['name']}]", 'measures': lambda x: f"[{x['name']}]",
         'relationships': lambda x: f"{x.get('from_table')}[{x.get('from_column')}] -> {x.get('to_table')}[{x.get('to_column')}]",
         'hierarchies': lambda x: f"{x['table']}.{x['name']}", 'partitions': lambda x: f"{x['table']}/{x.get('name')}", 'queries': lambda x: x['name'],
         'roles': lambda x: x['name'], 'calculation_groups': lambda x: x['table'], 'report_pages': lambda x: x.get('display_name') or x['name'],
         'report_visuals': lambda x: f"{x.get('page')} / {x.get('name')}", 'report_bindings': lambda x: f"{x.get('page')} / {x.get('visual')} : {x.get('role')} -> {x.get('entity')}.{x.get('property') or x.get('hierarchy')}",
         'report_filters': lambda x: f"{x.get('level')} filter {x.get('name')}", 'report_themes': lambda x: x.get('name'), 'sources': lambda x: x.get('name')}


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
    payload = {'basis': 'DERIVED', 'identity': identity, 'summary': summary, 'total_changes': total, 'sections': sections, 'filter_analysis': filt, 'checks': checks,
               'note': 'objects matched by stable id; a rename appears as removed plus added unless flagged as a probable rename; property changes limited to review-relevant fields'}
    (out / 'diff.json').write_text(json.dumps(payload, indent=2), encoding='utf-8')
    md = ['# Since the previous review (DERIVED)\n']
    md.append(f"Model: {identity['current']['name']} (previous: {identity['previous']['name']}). Definition hash {'changed' if identity['definition_changed'] else 'unchanged'}. "
              f"Previous core built {identity['previous']['created_at_utc']}, current {identity['current']['created_at_utc']}. {total} change(s) across {sum(1 for v in summary.values() if any(v.values()))} section(s).\n")
    if not identity['same_model_name']:
        md.append('**Warning: model names differ; confirm this is the same model before reading the delta as change.**\n')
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
    print(json.dumps({'output_dir': str(out), 'total_changes': total, 'definition_changed': identity['definition_changed'],
                      'checks': {'new': len(checks['new']), 'resolved': len(checks['resolved'])} if checks else None}))


if __name__ == '__main__':
    main()
