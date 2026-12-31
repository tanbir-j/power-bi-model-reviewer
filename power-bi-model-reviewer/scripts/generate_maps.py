#!/usr/bin/env python3
"""Generate maps from the evidence core. Never re-reads raw artefacts.

    generate_maps.py <evidence-core.json> <output-dir>

Outputs (Mermaid .mmd, Markdown .md and one neutral graph JSON):
  bus-matrix.md / bus-matrix.json   facts x dimensions with conformance, plus shape classification (DERIVED)
  model-topology.mmd                tables and relationships; unresolved endpoints drawn as dashed placeholder nodes
  filter-propagation.mmd            direction, active state, many-to-many and security filtering
  hierarchies.mmd                   explicit hierarchies (inferred/proposed would be typed differently)
  date-roles.mmd                    date-category tables and every relationship into them, active or not
  query-lineage.mmd                 source -> query -> table, parameters and shared expressions
  dax-dependencies.mmd              measure -> measure and measure -> column
  report-bindings.mmd               visual -> measure/column/hierarchy, unresolved bindings drawn
  model-graph.json                  all nodes and edges with ids and evidence refs
"""
from __future__ import annotations
import argparse, json, re
import sys
sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))
from build_evidence_core import source_display  # noqa: E402
from collections import defaultdict
from pathlib import Path


def safe(s):
    return re.sub(r'[^A-Za-z0-9_]', '_', str(s))[:80]


def q(s):
    return str(s).replace('"', '#quot;').replace('<', '#lt;').replace('>', '#gt;')


def is_bidi(r):
    return str(r.get('cross_filtering_behavior') or '').lower() in {'both', 'bidirectional', 'bothdirections'}


def is_m2m(r):
    return str(r.get('from_cardinality')).lower() == 'many' and str(r.get('to_cardinality')).lower() == 'many'


def classify_shape(tables, rels, filter_analysis=None):
    fa = filter_analysis or {}
    roles = {t['id']: (t.get('role_by_topology') or {}).get('value', 'isolated') for t in tables}
    facts = [t for t in tables if roles[t['id']] == 'fact']
    dims = [t for t in tables if roles[t['id']] == 'dimension']
    mixed = [t for t in tables if roles[t['id']] == 'snowflake_or_mixed']
    resolved = [r for r in rels if r.get('resolution') == 'RESOLVED']
    dim_to_dim = [r for r in resolved if roles.get(r['from_table_id']) in ('dimension', 'snowflake_or_mixed') and roles.get(r['to_table_id']) in ('dimension', 'snowflake_or_mixed')]
    fact_to_fact = [r for r in resolved if roles.get(r['from_table_id']) == 'fact' and roles.get(r['to_table_id']) == 'fact']
    has_cycle = bool(fa.get('directed_cycle'))
    ambiguous = len(fa.get('ambiguous_pairs') or [])
    if not resolved and len(tables) <= 1:
        shape = 'FLAT'
    elif has_cycle or fact_to_fact or ambiguous:
        shape = 'TANGLED'
    elif dim_to_dim or mixed:
        shape = 'SNOWFLAKE'
    elif len(facts) > 1:
        shape = 'CONSTELLATION'
    elif len(facts) == 1:
        shape = 'STAR'
    else:
        shape = 'UNCLASSIFIED'
    return {'value': shape, 'basis': 'DERIVED', 'fact_count': len(facts), 'dimension_count': len(dims), 'mixed_count': len(mixed),
            'dimension_to_dimension_edges': len(dim_to_dim), 'fact_to_fact_edges': len(fact_to_fact), 'directed_filter_cycle': has_cycle,
            'ambiguous_pairs': ambiguous, 'unresolved_relationships': sum(1 for r in rels if r.get('resolution') != 'RESOLVED')}


def bus_matrix(core):
    tables = core['tables']
    rels = [r for r in core['relationships'] if r.get('resolution') == 'RESOLVED']
    role = {t['id']: (t.get('role_by_topology') or {}).get('value') for t in tables}
    name = {t['id']: t['name'] for t in tables}
    facts = sorted([t['id'] for t in tables if role[t['id']] in ('fact',)], key=lambda i: name[i])
    dims = sorted([t['id'] for t in tables if role[t['id']] in ('dimension', 'snowflake_or_mixed')], key=lambda i: name[i])
    bridges = [t['id'] for t in tables if role[t['id']] == 'bridge']
    cell = defaultdict(list)
    for r in rels:
        a, b = r['from_table_id'], r['to_table_id']
        for f, d in ((a, b), (b, a)):
            if f in facts and d in dims:
                cell[(f, d)].append(('inactive' if not r.get('is_active', True) else 'active') + ('/bidi' if is_bidi(r) else '') + ('/m2m' if is_m2m(r) else ''))
        # bridge-mediated: fact -> bridge -> dim
        for f, br in ((a, b), (b, a)):
            if f in facts and br in bridges:
                for r2 in rels:
                    for x, y in ((r2['from_table_id'], r2['to_table_id']), (r2['to_table_id'], r2['from_table_id'])):
                        if x == br and y in dims:
                            cell[(f, y)].append('via ' + name[br])
    conformed = {d: sum(1 for f in facts if cell.get((f, d))) for d in dims}
    matrix = {'basis': 'DERIVED', 'facts': [{'id': f, 'name': name[f]} for f in facts], 'dimensions': [{'id': d, 'name': name[d], 'conformed_across': conformed[d]} for d in dims],
              'bridges': [{'id': b, 'name': name[b]} for b in bridges],
              'cells': [{'fact_id': f, 'dimension_id': d, 'links': cell[(f, d)]} for f in facts for d in dims if cell.get((f, d))],
              'shape': classify_shape(tables, core['relationships'], core.get('filter_analysis'))}
    lines = [f"# Bus matrix (DERIVED)\n", f"Shape: **{matrix['shape']['value']}** - facts {matrix['shape']['fact_count']}, dimensions {matrix['shape']['dimension_count']}, "
             f"dimension-to-dimension edges {matrix['shape']['dimension_to_dimension_edges']}, fact-to-fact edges {matrix['shape']['fact_to_fact_edges']}, "
             f"directed filter cycle {'yes' if matrix['shape']['directed_filter_cycle'] else 'no'}, ambiguous table pairs {matrix['shape']['ambiguous_pairs']}, unresolved relationships {matrix['shape']['unresolved_relationships']}\n"]
    for pair in (core.get('filter_analysis') or {}).get('ambiguous_pairs', []):
        lines.append(f"- Ambiguity candidate: {pair['from_table']} -> {pair['to_table']} has {pair['path_count']} active filter paths")
    if facts and dims:
        lines.append('| Fact \\ Dimension | ' + ' | '.join(name[d] + (' (conformed)' if conformed[d] > 1 else '') for d in dims) + ' |')
        lines.append('|---|' + '---|' * len(dims))
        for f in facts:
            lines.append(f'| {name[f]} | ' + ' | '.join(', '.join(cell[(f, d)]) if cell.get((f, d)) else '' for d in dims) + ' |')
    else:
        lines.append('No fact/dimension pairs could be derived from resolved relationships.')
    if bridges:
        lines.append('\nBridges: ' + ', '.join(name[b] for b in bridges))
    return matrix, '\n'.join(lines) + '\n'


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('evidence_core')
    ap.add_argument('output_dir')
    args = ap.parse_args()
    core = json.loads(Path(args.evidence_core).read_text(encoding='utf-8'))
    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    tables = core['tables']
    tname = {t['id']: t['name'] for t in tables}
    nodes, edges = [], []

    # ---- bus matrix
    matrix, md = bus_matrix(core)
    (out / 'bus-matrix.md').write_text(md, encoding='utf-8')
    (out / 'bus-matrix.json').write_text(json.dumps(matrix, indent=2), encoding='utf-8')

    # ---- topology + filter propagation
    topo = ['flowchart LR']
    flow = ['flowchart LR']
    for t in tables:
        role = (t.get('role_by_topology') or {}).get('value', 'unknown')
        label = f"{q(t['name'])}<br/>{role}" + ('<br/>(hidden)' if t.get('is_hidden') else '')
        shape = ('[[', ']]') if role == 'fact' else (('([', '])') if role == 'dimension' else (('{{', '}}') if role == 'bridge' else ('[', ']')))
        topo.append(f'  {safe(t["id"])}{shape[0]}"{label}"{shape[1]}')
        flow.append(f'  {safe(t["id"])}{shape[0]}"{label}"{shape[1]}')
        nodes.append({'id': t['id'], 'kind': 'table', 'label': t['name'], 'role': role, 'evidence': t.get('evidence', [])})
    placeholders = {}
    for r in core['relationships']:
        a, b = r.get('from_table_id'), r.get('to_table_id')
        for side, tid, nm in (('from', a, r.get('from_table')), ('to', b, r.get('to_table'))):
            if not tid:
                key = f'unresolved_{safe(nm or side)}'
                if key not in placeholders:
                    placeholders[key] = nm or f'<unresolved {side}>'
                    topo.append(f'  {key}("{q(placeholders[key])}<br/>UNRESOLVED"):::unresolved')
                    flow.append(f'  {key}("{q(placeholders[key])}<br/>UNRESOLVED"):::unresolved')
        an = safe(a) if a else f'unresolved_{safe(r.get("from_table") or "from")}'
        bn = safe(b) if b else f'unresolved_{safe(r.get("to_table") or "to")}'
        card = f"{r.get('from_cardinality')}:{r.get('to_cardinality')}"
        active = r.get('is_active', True)
        label = f"{q(r.get('from_column'))} -> {q(r.get('to_column'))}<br/>{card}" + ('' if active else '<br/>inactive')
        arrow = '<-->' if is_bidi(r) else '-->'
        dash = '-.->' if not active or r.get('resolution') != 'RESOLVED' else arrow
        if dash == '-.->' and is_bidi(r):
            dash = '<-.->'
        topo.append(f'  {an} {dash}|"{label}"| {bn}')
        flabel = ('both directions' if is_bidi(r) else 'single') + ('; m2m' if is_m2m(r) else '') + ('' if active else '; inactive') + \
                 ('; RLS both' if str(r.get('security_filtering_behavior') or '').lower() == 'bothdirections' else '')
        flow.append(f'  {an} {dash}|"{q(flabel)}"| {bn}')
        edges.append({'id': r['id'], 'kind': 'relationship', 'from': a, 'to': b, 'from_name': r.get('from_table'), 'to_name': r.get('to_table'), 'resolution': r.get('resolution'),
                      'cross_filtering_behavior': r.get('cross_filtering_behavior'), 'is_active': active, 'from_cardinality': r.get('from_cardinality'), 'to_cardinality': r.get('to_cardinality'),
                      'security_filtering_behavior': r.get('security_filtering_behavior'), 'evidence': r.get('evidence', [])})
    style = '  classDef unresolved stroke-dasharray: 5 5,stroke:#c00;'
    (out / 'model-topology.mmd').write_text('\n'.join(topo + [style]) + '\n', encoding='utf-8')
    (out / 'filter-propagation.mmd').write_text('\n'.join(flow + [style]) + '\n', encoding='utf-8')

    # ---- hierarchies
    h = ['flowchart TD']
    for x in core['hierarchies']:
        root = safe(x['id'])
        h.append(f'  {root}["{q(x.get("table", ""))}.{q(x.get("name", ""))}<br/>[{x.get("kind", "EXPLICIT")}]"]')
        prev = root
        for i, l in enumerate(x.get('levels', [])):
            nid = f'{root}_L{i}'
            h.append(f'  {nid}["{q(l.get("name") or l.get("column") or i)}"]')
            h.append(f'  {prev} --> {nid}')
            prev = nid
        nodes.append({'id': x['id'], 'kind': 'hierarchy', 'label': f"{x.get('table')}.{x.get('name')}", 'hierarchy_kind': x.get('kind'), 'evidence': x.get('evidence', [])})
    if len(h) == 1:
        h.append('  none["No explicit hierarchies in evidence"]')
    (out / 'hierarchies.mmd').write_text('\n'.join(h) + '\n', encoding='utf-8')

    # ---- date roles
    d = ['flowchart LR']
    date_tables = [t for t in tables if str(t.get('data_category') or '').lower() == 'time' or (t.get('type_hint') or {}).get('method') == 'date-like name']
    for t in date_tables:
        d.append(f'  {safe(t["id"])}(["{q(t["name"])}<br/>date table"])')
    for r in core['relationships']:
        if r.get('to_table_id') in {t['id'] for t in date_tables} or r.get('from_table_id') in {t['id'] for t in date_tables}:
            a = safe(r.get('from_table_id') or 'unresolved')
            b = safe(r.get('to_table_id') or 'unresolved')
            if r.get('from_table_id') and r.get('from_table_id') not in {t['id'] for t in date_tables}:
                d.append(f'  {a}["{q(tname.get(r["from_table_id"], r.get("from_table")))}"]')
            lab = f"{q(r.get('from_column'))}" + (' (active)' if r.get('is_active', True) else ' (inactive role)')
            d.append(f'  {a} {"-->" if r.get("is_active", True) else "-.->"}|"{lab}"| {b}')
    if not date_tables:
        d.append('  none["No table marked as a date table (dataCategory: Time); date roles cannot be mapped"]')
    (out / 'date-roles.mmd').write_text('\n'.join(d) + '\n', encoding='utf-8')

    # ---- query lineage
    l = ['flowchart LR']
    qid = {qq['id']: safe(qq['id']) for qq in core['queries']}
    for s in core['sources']:
        l.append(f'  {safe(s["id"])}[("{q(source_display(s))}<br/>{s.get("basis")}")]')
        for qi in s.get('used_by_query_ids', []):
            l.append(f'  {safe(s["id"])} --> {qid.get(qi, safe(qi))}')
        nodes.append({'id': s['id'], 'kind': 'source', 'label': source_display(s), 'basis': s.get('basis'), 'evidence': s.get('evidence', [])})
    for qq in core['queries']:
        kind = qq.get('kind')
        shp = ('>"', '"]') if kind == 'parameter' else ('["', '"]')
        l.append(f'  {qid[qq["id"]]}{shp[0]}{q(qq["name"])}<br/>{kind}{shp[1]}')
        for ref in qq.get('referenced_query_ids', []):
            l.append(f'  {qid.get(ref, safe(ref))} --> {qid[qq["id"]]}')
        if qq.get('destination_table_id'):
            l.append(f'  {qid[qq["id"]]} ==> {safe(qq["destination_table_id"])}')
            l.append(f'  {safe(qq["destination_table_id"])}[["{q(tname.get(qq["destination_table_id"], "?"))}"]]')
        nodes.append({'id': qq['id'], 'kind': 'query', 'label': qq['name'], 'query_kind': kind, 'evidence': qq.get('evidence', [])})
        for ref in qq.get('referenced_query_ids', []):
            edges.append({'id': f'{ref}->{qq["id"]}', 'kind': 'query_reference', 'from': ref, 'to': qq['id']})
    (out / 'query-lineage.mmd').write_text('\n'.join(l) + '\n', encoding='utf-8')

    # ---- DAX dependencies
    dd = ['flowchart LR']
    mids = {m['id']: safe(m['id']) for m in core['measures']}
    cids = {c['id']: safe(c['id']) for c in core['columns']}
    used_cols = set()
    for m in core['measures']:
        dd.append(f'  {mids[m["id"]]}["{q(m["name"])}"]')
        nodes.append({'id': m['id'], 'kind': 'measure', 'label': m['name'], 'evidence': m.get('evidence', [])})
        for dep in m.get('measure_dependencies', []):
            if dep in mids:
                dd.append(f'  {mids[m["id"]]} --> {mids[dep]}')
                edges.append({'id': f'{m["id"]}->{dep}', 'kind': 'measure_dependency', 'from': m['id'], 'to': dep})
        for dep in m.get('column_dependencies', []):
            if dep in cids:
                used_cols.add(dep)
                dd.append(f'  {mids[m["id"]]} -.-> {cids[dep]}')
                edges.append({'id': f'{m["id"]}->{dep}', 'kind': 'column_dependency', 'from': m['id'], 'to': dep})
        for un in m.get('unresolved_references', []):
            key = f'unres_{safe(un)}'
            dd.append(f'  {key}("{q(un)}<br/>UNRESOLVED"):::unresolved')
            dd.append(f'  {mids[m["id"]]} -.-> {key}')
    cname = {c['id']: f"{c['table']}[{c['name']}]" for c in core['columns']}
    for cid in used_cols:
        dd.append(f'  {cids[cid]}[("{q(cname[cid])}")]')
    (out / 'dax-dependencies.mmd').write_text('\n'.join(dd + [style]) + '\n', encoding='utf-8')

    # ---- report bindings
    rb = ['flowchart LR']
    vids = {v['id']: safe(v['id']) for v in core['report_visuals']}
    pages = {p['id']: p for p in core['report_pages']}
    for v in core['report_visuals']:
        page = pages.get(v.get('page_id'), {})
        rb.append(f'  {vids[v["id"]]}["{q(page.get("display_name") or v.get("page"))} / {q(v.get("name"))}<br/>{q(v.get("visual_type"))}"]')
        nodes.append({'id': v['id'], 'kind': 'visual', 'label': v.get('name'), 'visual_type': v.get('visual_type'), 'page_id': v.get('page_id'), 'evidence': v.get('evidence', [])})
    seen_targets = set()
    for b in core['report_bindings']:
        v = vids.get(b.get('visual_id'))
        if not v:
            continue
        target = b.get('resolved_object_id')
        if target:
            tn = safe(target)
            if target not in seen_targets:
                label = cname.get(target) or next((m['name'] for m in core['measures'] if m['id'] == target), None) or next((f"{h['table']}.{h['name']}" for h in core['hierarchies'] if h['id'] == target), target)
                rb.append(f'  {tn}(["{q(label)}"])')
                seen_targets.add(target)
            rb.append(f'  {v} -->|"{q(b.get("role"))}"| {tn}')
            edges.append({'id': b['id'], 'kind': 'binding', 'from': b.get('visual_id'), 'to': target, 'role': b.get('role'), 'evidence': b.get('evidence', [])})
        elif b.get('resolution') == 'UNRESOLVED':
            key = f'unres_{safe(b.get("entity"))}_{safe(b.get("property") or b.get("hierarchy"))}'
            rb.append(f'  {key}("{q(b.get("entity"))}.{q(b.get("property") or b.get("hierarchy"))}<br/>UNRESOLVED"):::unresolved')
            rb.append(f'  {v} -.->|"{q(b.get("role"))}"| {key}')
            edges.append({'id': b['id'], 'kind': 'binding', 'from': b.get('visual_id'), 'to': None, 'resolution': 'UNRESOLVED', 'role': b.get('role'), 'evidence': b.get('evidence', [])})
    if len(rb) == 1:
        rb.append('  none["No report bindings in evidence"]')
    (out / 'report-bindings.mmd').write_text('\n'.join(rb + [style]) + '\n', encoding='utf-8')

    graph = {'core_version': core.get('core_version'), 'shape': matrix['shape'], 'nodes': nodes, 'edges': edges}
    (out / 'model-graph.json').write_text(json.dumps(graph, indent=2), encoding='utf-8')
    print(json.dumps({'output_dir': str(out), 'files': 10, 'shape': matrix['shape']['value'], 'nodes': len(nodes), 'edges': len(edges)}))


if __name__ == '__main__':
    main()
