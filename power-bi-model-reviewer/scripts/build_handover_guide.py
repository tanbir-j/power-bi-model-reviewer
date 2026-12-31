#!/usr/bin/env python3
"""Build the handover guide: a document a person can read, with a diagram for each subject area.

    build_handover_guide.py <core> <checks> <out_dir> [--handover <dir>] [--findings <file>] [--passport <dir>]
                            [--content <guide-content.json>] [--title <text>] [--no-code] [--zip]

The evidence pack answers "what did the review find". This answers "how does this model work", for whoever
picks it up next. It is written from the evidence core, so everything in it can be traced, and it is short.

Outputs
  guide-content.json   the content of the guide, held once: derived facts, plus the reviewer's own text.
                       Edit the text here (prose, table notes, subject-area grouping) and run the script again
                       with --content. Edits are kept; derived facts are rebuilt.
  handover-guide.html  the guide: one self-contained page with the diagrams inline. Opens anywhere, prints to PDF.
  diagrams/*.svg       each diagram on its own, for a slide or a document; a detailed variant of each subject area.
  data/*.csv           the full lists: tables, columns, relationships, measures, dependencies and the rest.
  code/                the model's code as built, one file per object, and the technical reference page
                       (build_technical_reference.py). The only place the client's code is reproduced. --no-code leaves it out.
  handover-pack.zip    everything above in one file, with --zip.

Nothing here reads data or changes the model. Purpose and grain are INFERRED until an owner confirms them, and
the guide says so where it matters.
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import re
import sys
import zipfile
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_evidence_core import security_reach, source_display  # noqa: E402
from model_diagram import security_svg, subject_area_svg  # noqa: E402

MAX_FACTS_PER_DIAGRAM = 3
PROSE_PROMPTS = {
    'purpose': 'What this model is for, who reads its reports and which decisions they take from them. One paragraph.',
    'conventions': 'How the numbers are built: sign convention, period and year-to-date logic, currency, what each headline measure includes and leaves out.',
    'business_rules': 'Rules held in the model that belong to the business: classifications, mappings, thresholds, hard-coded lists. Say who owns each.',
    'operating_notes': 'How it is run: refresh schedule and order, what fails and how to tell, who to call, what must be checked after a release.',
    'judgement': 'The two or three things the next owner most needs to know, in plain words.',
}


def load(p):
    p = Path(p)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None


def pretty(name):
    n = re.sub(r'^(fct|fact|f|dim|d|ctl|bridge|brg|map|sec|stg|src)[_ ]', '', str(name), flags=re.I)
    n = re.sub(r'^(Fact|Dim|Bridge)(?=[A-Z])', '', n)
    n = re.sub(r'(?<=[a-z0-9])(?=[A-Z])', ' ', n.replace('_', ' '))
    return n.strip() or str(name)


def kind_label(role):
    return {'isolated': 'not joined', 'disconnected': 'not joined', None: 'table'}.get(role, str(role).replace('_', ' '))


def pl(n, one, many=None):
    return f"{n} {one if n == 1 else (many or one + 's')}"


def join_names(names):
    names = list(names)
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]


def first_sentence(text, limit=110):
    t = re.sub(r'\s+', ' ', str(text or '')).strip()
    if not t:
        return ''
    m = re.match(r'(.+?[.!?])(\s|$)', t)
    s = (m.group(1) if m else t)
    return s if len(s) <= limit else s[:limit - 1].rstrip() + '…'


# ------------------------------------------------------------------------------------------ model facts

class Model:
    def __init__(self, core):
        self.core = core
        self.tables = {t['id']: t for t in core['tables']}
        self.by_name = {t['name']: t for t in core['tables']}
        self.role = {t['id']: (t.get('role_by_topology') or {}).get('value') for t in core['tables']}
        self.cols = defaultdict(list)
        for c in core['columns']:
            self.cols[c['table_id']].append(c)
        self.calc = {t['table_id']: t for t in core.get('calculated_tables') or []}
        self.reach = security_reach(core)
        self.secured = {t: set(v['direct']) for t, v in self.reach.items() if v['direct']}
        self.rels = [r for r in core['relationships'] if r.get('resolution') == 'RESOLVED']
        self.dims_of = defaultdict(list)   # fact id -> [(dim id, relationship)]
        for r in self.rels:
            fc, tc = str(r.get('from_cardinality')).lower(), str(r.get('to_cardinality')).lower()
            if fc == 'many' and tc == 'one':
                self.dims_of[r['from_table_id']].append((r['to_table_id'], r, r['from_column'], r['to_column']))
            elif fc == 'one' and tc == 'many':
                self.dims_of[r['to_table_id']].append((r['from_table_id'], r, r['to_column'], r['from_column']))
        self.partitions = defaultdict(list)
        for p in core.get('partitions') or []:
            self.partitions[p['table_id']].append(p)
        self.queries = {q['id']: q for q in core.get('queries') or []}
        self.shared = {q['name']: q for q in core.get('queries') or [] if q.get('kind') in ('shared_expression', 'function')}

    def security_text(self, tid):
        rc = self.reach.get(tid)
        if not rc:
            return 'no row filter reaches it' if self.reach else 'no security roles'
        if rc['direct']:
            return 'row filter on the table'
        return 'filtered through ' + ', '.join(sorted(self.tables[v]['name'] for v in rc['via'] if v in self.tables))

    def source_of(self, tid):
        if tid in self.calc:
            deps = [self.tables[d]['name'] for d in self.calc[tid].get('table_dependencies') or [] if d in self.tables]
            return 'calculated from ' + (', '.join(deps[:2]) + (' and more' if len(deps) > 2 else '') if deps else 'DAX')
        for p in self.partitions.get(tid, []):
            expr = str(p.get('expression') or '')
            hit = [n for n in self.shared if re.search(r'(?<![\w"#])' + re.escape(n) + r'(?![\w"])', expr) or f'#"{n}"' in expr]
            if hit:
                return sorted(hit, key=len, reverse=True)[0]
            m = re.search(r'\b([A-Z][A-Za-z]+\.[A-Z][A-Za-z]+)\s*\(', expr)
            if m:
                return m.group(1)
        return None


def stated_grain(description):
    d = str(description or '')
    m1 = re.search(r'\b((?:one|a|each)\s+row\s+(?:per|for\s+each)\s+[^.;]{3,80})', d, re.I)
    if m1:
        return m1.group(1).strip() + ' (from the description)'
    m2 = re.search(r'\bat\s+(?:the\s+|an?\s+)?([\w\- ]{3,40}?)\s+(?:grain|level)\b', d, re.I) or re.search(r'\bgrain\s*(?:is|:)\s*([^.;]{3,60})', d, re.I)
    return f'{m2.group(1).strip()} (from the description)' if m2 else None


def derive_subject_areas(m: Model, override=None):
    """Group facts that share most of their dimensions, at most three to a diagram. A reviewer's grouping wins."""
    facts = [t for t in m.core['tables'] if m.role[t['id']] == 'fact' and m.dims_of.get(t['id'])]
    dimset = {f['id']: {d for d, *_ in m.dims_of[f['id']]} for f in facts}
    areas, used = [], set()
    for o in override or []:
        fs = [m.by_name[n] for n in o.get('facts') or [] if n in m.by_name and m.by_name[n]['id'] in dimset and m.by_name[n]['id'] not in used]
        if fs:
            used.update(f['id'] for f in fs)
            areas.append({'title': o.get('title') or join_names(pretty(f['name']) for f in fs), 'subtitle': o.get('subtitle'), 'facts': [f['name'] for f in fs], 'grouping': 'REVIEWER'})
    rest = sorted((f for f in facts if f['id'] not in used), key=lambda f: (-len(dimset[f['id']]), f['name']))
    for f in rest:
        if f['id'] in used:
            continue
        group = [f]
        used.add(f['id'])
        cands = []
        for g in rest:
            if g['id'] in used:
                continue
            a, b = dimset[f['id']], dimset[g['id']]
            j = len(a & b) / len(a | b)
            if j >= 0.5:
                cands.append((-j, g['name'], g))
        for _, _, g in sorted(cands)[:MAX_FACTS_PER_DIAGRAM - 1]:
            group.append(g)
            used.add(g['id'])
        areas.append({'title': join_names(pretty(x['name']) for x in group), 'subtitle': None, 'facts': [x['name'] for x in group], 'grouping': 'DERIVED'})
    return areas


def area_spec(m: Model, area, notes, model_name):
    facts = [m.by_name[n] for n in area['facts'] if n in m.by_name]
    edges, dim_ids = [], []
    for f in facts:
        for did, r, fcol, dcol in m.dims_of[f['id']]:
            edges.append({'fact': f['name'], 'dim': m.tables[did]['name'], 'fact_col': fcol, 'dim_col': dcol, 'active': r.get('is_active', True) is not False,
                          'bidirectional': str(r.get('cross_filtering_behavior') or '').lower().startswith('both'), 'many_to_many': False})
            if did not in dim_ids:
                dim_ids.append(did)
    fspecs = []
    for f in facts:
        n = notes.get(f['name']) or {}
        grain = n.get('grain') or stated_grain(f.get('description')) or f"not stated; joins to {pl(len({d for d, *_ in m.dims_of[f['id']]}), 'dimension')}"
        extra = []
        cc = sum(1 for c in m.cols[f['id']] if c.get('expression'))
        if cc:
            extra.append(pl(cc, 'calculated column'))
        if n.get('purpose'):
            extra.insert(0, n['purpose'])
        fspecs.append({'name': f['name'], 'grain': grain, 'source': m.source_of(f['id']), 'notes': extra, 'secured': f['id'] in m.secured, 'calculated': f['id'] in m.calc,
                       'security': m.security_text(f['id'])})
    outs = []
    for did in dim_ids:
        d = m.tables[did]
        for r in m.rels:
            other = r['to_table_id'] if r['from_table_id'] == did else (r['from_table_id'] if r['to_table_id'] == did else None)
            if other is None or other in dim_ids or other in {f['id'] for f in facts}:
                continue
            if m.role.get(other) == 'bridge':
                far = [(x['to_table_id'] if x['from_table_id'] == other else x['from_table_id'], x) for x in m.rels if other in (x['from_table_id'], x['to_table_id']) and did not in (x['from_table_id'], x['to_table_id'])]
                both = any(str(x.get('cross_filtering_behavior') or '').lower().startswith('both') for x in m.rels if other in (x['from_table_id'], x['to_table_id']))
                for fid, _ in far[:1]:
                    if fid in m.tables and not any(o['dim'] == d['name'] for o in outs):
                        outs.append({'dim': d['name'], 'to': m.tables[fid]['name'], 'via': m.tables[other]['name'], 'bidirectional': both, 'secured': fid in m.secured,
                                     'note': (notes.get(m.tables[other]['name']) or {}).get('purpose')})
            elif m.role.get(other) == 'dimension' and str(r.get('from_cardinality')).lower() == 'many' and r['from_table_id'] == did:
                if not any(o['dim'] == d['name'] for o in outs):
                    outs.append({'dim': d['name'], 'to': m.tables[other]['name'], 'via': 'a direct relationship', 'bidirectional': False, 'secured': other in m.secured, 'note': None})
    dims = [{'name': m.tables[d]['name'], 'calculated': d in m.calc, 'secured': d in m.secured, 'note': (notes.get(m.tables[d]['name']) or {}).get('note')} for d in dim_ids]
    sub = area.get('subtitle') or f"{model_name} · {pl(len(facts), 'fact table')}, {pl(len(dims), 'dimension')}, {pl(len(edges), 'relationship')} · drawn from the model definition"
    return {'title': area['title'], 'subtitle': sub, 'facts': fspecs, 'dims': dims, 'edges': edges, 'outriggers': outs,
            'footer': ['Grain is shown only where the model or the reviewer states it. Purpose is inferred until an owner confirms it.']}


def security_view(m: Model, checks):
    roles = m.core.get('roles') or []
    open_calc = {oid_ for r in (checks or {}).get('results', []) if r['rule_id'] == 'MOD-010' for oid_ in r.get('affected_object_ids', [])[:1]}
    rows = []
    for t in sorted(m.core['tables'], key=lambda t: ({'fact': 0, 'dimension': 1, 'bridge': 2}.get(m.role[t['id']], 3), t['name'])):
        if m.role[t['id']] == 'calculation_group':
            continue  # holds no rows to restrict
        rc = m.reach.get(t['id']) or {}
        rows.append({'table': t['name'], 'role': m.role[t['id']], 'filtered_by': sorted(m.secured.get(t['id'], ())), 'calculated': t['id'] in m.calc,
                     'reached_from': sorted(m.tables[v]['name'] for v in rc.get('via') or [] if v in m.tables),
                     'built_from_secured': t['id'] in open_calc, 'hidden': bool(t.get('is_hidden'))})
    vol = sorted({f for r in roles for tp in r.get('table_permissions') or [] for f in tp.get('volatile_functions') or []})
    return {'roles': [{'name': r['name'], 'permission': r.get('model_permission'), 'tables_filtered': sum(1 for tp in r.get('table_permissions') or [] if tp.get('filter_expression')),
                       'tables': [tp.get('table') for tp in r.get('table_permissions') or [] if tp.get('filter_expression')],
                       'lookup_calls': sum(tp.get('lookup_calls') or 0 for tp in r.get('table_permissions') or [])} for r in roles],
            'tables': rows, 'unfiltered': sum(1 for x in rows if not x['filtered_by']), 'unreached': sum(1 for x in rows if not x['filtered_by'] and not x['reached_from']),
            'facts_unreached': [x['table'] for x in rows if x['role'] == 'fact' and not x['filtered_by'] and not x['reached_from']], 'volatile': vol,
            'workspace_access': m.core.get('workspace_access') or [], 'basis': 'DERIVED'}


def build_order(m: Model):
    """Loaded tables first; then calculated tables in the order their inputs allow. Each calculated table is recomputed after every refresh."""
    layer, pending = {}, dict(m.calc)
    for t in m.core['tables']:
        if t['id'] not in m.calc:
            layer[t['id']] = 1
    guard = 0
    while pending and guard < 20:
        guard += 1
        for tid, ct in list(pending.items()):
            deps = [d for d in ct.get('table_dependencies') or [] if d in m.tables and d != tid]
            if all(d in layer for d in deps):
                layer[tid] = 1 + max([layer[d] for d in deps] or [1])
                del pending[tid]
    for tid in pending:
        layer[tid] = 99  # a cycle or an input not in evidence
    out = []
    for tid, ct in m.calc.items():
        out.append({'table': m.tables[tid]['name'], 'step': layer[tid] - 1 if layer[tid] < 99 else 99, 'built_from': [m.tables[d]['name'] for d in ct.get('table_dependencies') or [] if d in m.tables],
                    'volatile': ct.get('volatile_functions') or []})
    return {'loaded_tables': sum(1 for v in layer.values() if v == 1), 'calculated': sorted(out, key=lambda x: (x['step'], x['table'])), 'basis': 'DERIVED'}


def lineage(m: Model):
    rev = defaultdict(set)
    for q in m.queries.values():
        for r in q.get('referenced_query_ids') or []:
            rev[r].add(q['id'])
    rows = []
    for s in m.core.get('sources') or []:
        seen, stack = set(), list(s.get('used_by_query_ids') or [])
        while stack:
            x = stack.pop()
            if x not in seen:
                seen.add(x)
                stack.extend(rev.get(x, ()))
        fed = sorted({m.tables[m.queries[q]['destination_table_id']]['name'] for q in seen if q in m.queries and m.queries[q].get('destination_table_id') in m.tables})
        where = source_display(s)
        where = where[where.index('(') + 1:-1] if '(' in where else 'not stated'
        rows.append({'source': where, 'connector': s.get('connector'), 'parameterised': bool(s.get('argument_is_parameter')), 'queries': len(seen), 'tables': fed})
    staging = [q for q in m.queries.values() if q.get('kind') == 'shared_expression']
    return {'sources': rows, 'shared_queries': len(staging), 'functions': sum(1 for q in m.queries.values() if q.get('kind') == 'function'),
            'parameters': sum(1 for q in m.queries.values() if q.get('kind') == 'parameter'), 'basis': 'DERIVED'}


def derive(core, checks, handover, passport, findings):
    m = Model(core)
    s = core.get('summary') or {}
    model = (core.get('models') or [{}])[0]
    pages = core.get('report_pages') or []
    results = (checks or {}).get('results') or []
    by_tier = Counter(r.get('tier') for r in results)
    folders = Counter((x.get('display_folder') or '(no folder)').split('\\')[0] for x in core.get('measures') or [])
    impact = sorted((handover or {}).get('change_impact') or [], key=lambda e: -((e.get('blast_radius') or {}).get('remove') or 0))
    ladder = Counter(x.get('rung') for x in (handover or {}).get('trust_ladder') or [])
    holders = Counter(x['table_id'] for x in core['measures'])
    other = [{'table': t['name'], 'role': kind_label(m.role[t['id']]), 'hidden': bool(t.get('is_hidden')),
              'what': first_sentence(t.get('description'), 120) or (f"holds {pl(holders[t['id']], 'measure')}" if holders.get(t['id']) else '')}
             for t in sorted(core['tables'], key=lambda t: t['name'])]
    types = defaultdict(Counter)
    for v in core.get('report_visuals') or []:
        if not v.get('is_group'):
            types[v.get('page_id')][v.get('visual_type') or 'unknown'] += 1
    fl = findings if isinstance(findings, list) else (findings or {}).get('findings') or []
    return m, {
        'model': {'name': model.get('name'), 'format': model.get('format'), 'definition_hash': (model.get('definition_sha256') or '')[:16]},
        'counts': {'tables': s.get('tables'), 'relationships': s.get('relationships'), 'measures': s.get('measures'), 'calculated_tables': s.get('calculated_tables'),
                   'calculated_columns': s.get('calculated_columns'), 'roles': s.get('roles'), 'queries': s.get('queries'),
                   'pages': len(pages), 'pages_hidden': sum(1 for p in pages if p.get('hidden')), 'visuals': s.get('report_visuals'), 'bindings': s.get('report_bindings'),
                   'unresolved_bindings': s.get('unresolved_bindings'), 'facts': sum(1 for v in m.role.values() if v == 'fact'), 'dimensions': sum(1 for v in m.role.values() if v == 'dimension')},
        'shape': ((core.get('filter_analysis') or {}).get('ambiguous_pairs') and 'ambiguous filter paths present') or 'no ambiguous filter paths',
        'security': security_view(m, checks), 'build_order': build_order(m), 'lineage': lineage(m), 'other_tables': other,
        'measure_folders': [{'folder': k, 'measures': v} for k, v in folders.most_common(12)],
        'touch_with_care': [{'object': e.get('name'), 'kind': e.get('kind'), 'breaks_if_removed': (e.get('blast_radius') or {}).get('remove'), 'breaks_if_renamed': (e.get('blast_radius') or {}).get('rename')}
                            for e in impact[:12] if (e.get('blast_radius') or {}).get('remove')],
        'trust': {'rungs': {k: ladder.get(k, 0) for k in ('UNDEFINED', 'DEFINED', 'TESTED', 'RECONCILED', 'OWNED')}, 'tests_in_evidence': len(core.get('runtime_evidence') or [])},
        'review': {'results_by_tier': {str(k): v for k, v in sorted(by_tier.items(), key=lambda kv: str(kv[0]))},
                   'findings': [{'id': f.get('finding_id'), 'severity': f.get('severity'), 'what': first_sentence(f.get('hypothesis'), 200), 'disposition': f.get('disposition'),
                                 'test_status': f.get('test_status'), 'consequence': first_sentence(f.get('consequence'), 160)} for f in fl],
                   'passport': [{'element': e.get('element'), 'status': e.get('status')} for e in ((passport or {}).get('elements') or [])]},
        'pages': [{'page': p.get('display_name') or p.get('name'), 'hidden': bool(p.get('hidden')), 'visuals': p.get('visual_count'), 'kind': p.get('page_type'),
                   'mostly': [f'{k} ({n})' if n > 1 else k for k, n in types[p['id']].most_common(3)]} for p in sorted(pages, key=lambda p: (p.get('order') is None, p.get('order') or 0))],
    }


def write_data(m: Model, handover, folder, objs=None):
    """The long lists, as CSV files a person can filter and sort. The reports show the first rows and point here."""
    core = m.core
    folder.mkdir(parents=True, exist_ok=True)

    def save(name, header, rows):
        rows = list(rows)
        with (folder / name).open('w', newline='', encoding='utf-8-sig') as fh:
            w = csv.writer(fh)
            w.writerow(header)
            w.writerows([[safe(v) for v in r] for r in rows])
        return name

    def safe(v):
        # a cell that starts like a formula would be run by a spreadsheet; a leading apostrophe keeps it as text
        v = '' if v is None else v
        return "'" + v if isinstance(v, str) and v[:1] in ('=', '+', '-', '@', '\t', '\r') else v

    yn = lambda v: 'yes' if v else 'no'  # noqa: E731
    ncols, nmeas = Counter(c['table_id'] for c in core['columns']), Counter(x['table_id'] for x in core['measures'])
    mname = {x['id']: x['name'] for x in core['measures']}
    hand = handover or {}
    rung = {x['id']: x['rung'] for x in hand.get('trust_ladder') or []}
    used = {x['id']: x for x in hand.get('glossary_stubs') or []}
    bcount = Counter(b.get('visual_id') for b in core.get('report_bindings') or [])
    pages = {p['id']: p.get('display_name') or p.get('name') for p in core.get('report_pages') or []}
    tn = {t['id']: t['name'] for t in core['tables']}
    code_file = {o['id']: 'code/' + o['file'] for o in objs or [] if o.get('id')}
    label, kind_of = {}, {}
    for t in core['tables']:
        label[t['id']], kind_of[t['id']] = t['name'], 'table'
    for c in core['columns']:
        label[c['id']], kind_of[c['id']] = f"{c['table']}[{c['name']}]", 'column'
    for x in core['measures']:
        label[x['id']], kind_of[x['id']] = f"[{x['name']}]", 'measure'
    try:
        from derive_handover import build_references
        refs, _ = build_references(core)
    except Exception:  # a partial core still gets its other lists
        refs = {}
    files = [
        save('tables.csv', ['table', 'kind', 'hidden', 'calculated', 'columns', 'measures', 'row_level_security', 'description'],
             ([t['name'], kind_label(m.role[t['id']]), yn(t.get('is_hidden')), yn(t['id'] in m.calc), ncols[t['id']], nmeas[t['id']], m.security_text(t['id']), t.get('description')] for t in core['tables'])),
        save('columns.csv', ['table', 'column', 'data_type', 'hidden', 'calculated', 'format', 'display_folder', 'description'],
             ([c['table'], c['name'], c.get('data_type'), yn(c.get('is_hidden')), yn(c.get('expression')), c.get('format_string'), c.get('display_folder'), c.get('description')] for c in core['columns'])),
        save('relationships.csv', ['from_table', 'from_column', 'to_table', 'to_column', 'cardinality', 'cross_filter', 'active', 'security_filter'],
             ([r.get('from_table'), r.get('from_column'), r.get('to_table'), r.get('to_column'), f"{r.get('from_cardinality')}:{r.get('to_cardinality')}", r.get('cross_filtering_behavior'), yn(r.get('is_active', True) is not False), r.get('security_filtering_behavior')]
              for r in core['relationships'])),
        save('measures.csv', ['measure', 'table', 'display_folder', 'format', 'hidden', 'trust_rung', 'used_on_pages', 'depends_on_measures', 'description', 'code_file'],
             ([x['name'], x.get('table'), x.get('display_folder'), x.get('format_string'), yn(x.get('is_hidden')), rung.get(x['id']), '; '.join((used.get(x['id']) or {}).get('used_in') or []),
               '; '.join(mname.get(d, d) for d in x.get('measure_dependencies') or []), x.get('description'), code_file.get(x['id'])] for x in core['measures'])),
        save('calculated-columns.csv', ['table', 'column', 'data_type', 'depends_on', 'depends_on_the_day', 'code_file'],
             ([c['table'], c['name'], c.get('data_type'), '; '.join(label.get(d, d) for d in (c.get('column_dependencies') or []) + (c.get('measure_dependencies') or []) + (c.get('table_dependencies') or [])),
               '; '.join(c.get('volatile_functions') or []), code_file.get(c['id'])] for c in core.get('calculated_columns') or [])),
        save('dependencies.csv', ['object_kind', 'object', 'depends_on_kind', 'depends_on', 'through'],
             sorted([r['kind'].replace('_', ' '), r['name'], kind_of.get(target, 'object'), label.get(target, target), {'dax': 'DAX', 'rls': 'role filter', 'rls_filter': 'role filter on the table'}.get(r.get('via'), r.get('via'))]
                    for target, rs in refs.items() for r in rs if r['kind'] not in ('visual', 'filter', 'bookmark') and target in label)),
        save('queries.csv', ['query', 'kind', 'loads_to', 'features'], ([q['name'], q.get('kind'), tn.get(q.get('destination_table_id')), '; '.join(q.get('features') or [])] for q in core.get('queries') or [])),
    ]
    if core.get('report_visuals'):
        files.append(save('visuals.csv', ['page', 'visual', 'type', 'title', 'fields_bound', 'hidden'],
                          ([pages.get(v.get('page_id')) or v.get('page'), v.get('label') or v.get('name'), v.get('visual_type'), (v.get('formatting') or {}).get('title_text'), bcount.get(v['id'], 0), yn(v.get('hidden'))]
                           for v in core['report_visuals'] if not v.get('is_group'))))
    if objs:
        keys = ('text_comparisons', 'list_items', 'branches', 'number_comparisons', 'fixed_dates', 'replace_steps', 'row_filter_steps', 'inline_tables', 'total')
        files.append(save('hard-coded-values.csv', ['kind', 'object', *keys, 'code_file'],
                          ([o['kind'], o['name'], *(o['written_in'][k] for k in keys), 'code/' + o['file']] for o in sorted(objs, key=lambda o: -o['written_in']['total']) if o['written_in']['total'] and o['kind'] != 'parameter')))
    if handover:
        files += [
            save('glossary.csv', ['measure', 'table', 'display_folder', 'format', 'derived_meaning', 'plain_english', 'accountable_role', 'used_on_pages'],
                 ([g['name'], g.get('table'), g.get('display_folder'), g.get('format_string'), g.get('derived_meaning'), g.get('plain_english') or g.get('description'), g.get('accountable_role'), '; '.join(g.get('used_in') or [])] for g in hand.get('glossary_stubs') or [])),
            save('trust-ladder.csv', ['measure', 'rung', 'tests', 'control_totals_passed'], ([x['name'], x['rung'], '; '.join(x.get('tests') or []), '; '.join(x.get('control_totals_passed') or [])] for x in hand.get('trust_ladder') or [])),
            save('dead-objects.csv', ['kind', 'object', 'hidden', 'reason'], ([x['kind'], x['name'], yn(x.get('hidden')), x.get('reason')] for x in hand.get('dead_objects') or [])),
            save('change-impact.csv', ['kind', 'object', 'direct_references', 'breaks_if_renamed', 'breaks_if_removed'],
                 ([x['kind'], x['name'], len(x.get('direct_references') or []), (x.get('blast_radius') or {}).get('rename'), (x.get('blast_radius') or {}).get('remove')] for x in hand.get('change_impact') or [])),
            save('rename-map.csv', ['kind', 'current', 'proposed', 'rationale', 'breaks_if_renamed'], ([x['kind'], x['current'], x.get('proposed'), x.get('rationale'), x.get('blast_radius')] for x in hand.get('rename_map') or [])),
        ]
    return files


# ------------------------------------------------------------------------------------------ html

CSS = """
:root{--ink:#1B2733;--muted:#64748B;--rule:#D8DEE6;--paper:#F6F8FA;--card:#FFFFFF;--accent:#1F5FA8;--warn:#8A5A00;--warnbg:#FFF4E0;--good:#1E6B4A;--goodbg:#E6F4EC}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:15px/1.55 'Segoe UI',Inter,Helvetica,Arial,sans-serif}
main{max-width:1180px;margin:0 auto;padding:40px 28px 80px}
h1{font-size:30px;line-height:1.2;margin:0 0 6px;font-weight:650}h2{font-size:21px;margin:44px 0 10px;padding-top:18px;border-top:1px solid var(--rule);font-weight:650}
h3{font-size:16px;margin:26px 0 8px;font-weight:650}p{margin:8px 0;max-width:86ch}.lede{color:var(--muted);font-size:16px;margin:0 0 22px}
.num{color:var(--accent);font-variant-numeric:tabular-nums;margin-right:10px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:18px 0}
.tile{background:var(--card);border:1px solid var(--rule);border-radius:10px;padding:14px 16px}.tile b{display:block;font-size:26px;line-height:1.1;font-weight:650}.tile span{color:var(--muted);font-size:13px}
table{border-collapse:collapse;width:100%;background:var(--card);border:1px solid var(--rule);border-radius:10px;overflow:hidden;margin:12px 0;font-size:14px}
th{background:#EEF2F6;text-align:left;font-weight:600;padding:9px 12px;border-bottom:1px solid var(--rule)}td{padding:8px 12px;border-top:1px solid #EDF0F3;vertical-align:top}
tr:first-child td{border-top:0}td code{white-space:nowrap}a{color:var(--accent)}code{font:13px/1.4 Consolas,Menlo,monospace;background:#EEF2F6;padding:1px 5px;border-radius:4px}
.chip{display:inline-block;font-size:11px;font-weight:650;letter-spacing:.03em;padding:2px 8px;border-radius:999px;background:#EEF2F6;color:var(--muted);vertical-align:middle}
.chip.warn{background:var(--warnbg);color:var(--warn)}.chip.good{background:var(--goodbg);color:var(--good)}
.figure{background:var(--card);border:1px solid var(--rule);border-radius:12px;margin:14px 0 6px;overflow:hidden}.figure svg{display:block;width:100%;height:auto}
figcaption{padding:8px 14px 10px;color:var(--muted);font-size:12.5px;border-top:1px solid var(--rule)}
.todo{border:1.5px dashed #B9C4D0;border-radius:10px;padding:12px 16px;color:var(--muted);background:#FBFCFD;margin:10px 0}.todo b{color:var(--ink)}
.flow{display:grid;grid-template-columns:1fr 26px 1fr 26px 1fr 26px 1fr;align-items:stretch;gap:0;margin:16px 0}
.flow .box{background:var(--card);border:1px solid var(--rule);border-radius:10px;padding:14px 16px}.flow .box h4{margin:0 0 6px;font-size:13px;letter-spacing:.04em;text-transform:uppercase;color:var(--muted)}
.flow .box b{font-size:20px;display:block;font-weight:650}.flow .box small{color:var(--muted);display:block;margin-top:4px;line-height:1.4}
.flow .arrow{display:flex;align-items:center;justify-content:center;color:#9AA7B5;font-size:20px}
.note{color:var(--muted);font-size:13px}.cols2{display:grid;grid-template-columns:1fr 1fr;gap:18px}
footer{margin-top:50px;padding-top:16px;border-top:1px solid var(--rule);color:var(--muted);font-size:13px}
@media (max-width:820px){.flow{grid-template-columns:1fr}.flow .arrow{transform:rotate(90deg);padding:4px}.cols2{grid-template-columns:1fr}}
@media print{body{background:#fff}main{padding:0;max-width:none}h2{break-after:avoid}.figure,table,.tile{break-inside:avoid}.todo{display:none}}
"""


def e(x):
    return html.escape('' if x is None else str(x))


def prose_html(text):
    out, bullets = [], []
    for para in re.split(r'\n\s*\n', str(text).strip()):
        lines = [ln.strip() for ln in para.splitlines() if ln.strip()]
        if lines and all(ln.startswith(('- ', '* ')) for ln in lines):
            out.append('<ul>' + ''.join(f'<li>{e(ln[2:])}</li>' for ln in lines) + '</ul>')
        elif lines:
            out.append('<p>' + e(' '.join(lines)) + '</p>')
    return ''.join(out + bullets)


def slot(content, key):
    text = (content.get('prose') or {}).get(key)
    if text and str(text).strip():
        return prose_html(text)
    return f'<div class="todo"><b>To be written by the reviewer.</b> {e(PROSE_PROMPTS[key])}</div>'


def table(headers, rows, empty='Nothing in evidence.'):
    if not rows:
        return f'<p class="note">{e(empty)}</p>'
    return '<table><thead><tr>' + ''.join(f'<th>{e(h)}</th>' for h in headers) + '</tr></thead><tbody>' + ''.join('<tr>' + ''.join(f'<td>{c}</td>' for c in r) + '</tr>' for r in rows) + '</tbody></table>'


def render(content, svgs):
    d, c = content['derived'], content['derived']['counts']
    sec = d['security']
    h = ['<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
         f'<title>{e(content["title"])}</title><style>{CSS}</style></head><body><main>',
         f'<h1>{e(content["title"])}</h1>',
         f'<p class="lede">Handover guide for the semantic model <b>{e(d["model"]["name"])}</b>. Generated {e(content["generated"])} by Power BI Model Reviewer {e(content["skill_version"])} from the model definition. '
         'Read-only: nothing was refreshed, published or changed.</p>']
    n = [0]

    def h2(title, chip=None):
        n[0] += 1
        h.append(f'<h2 id="s{n[0]}"><span class="num">{n[0]}</span>{e(title)}' + (f' <span class="chip">{e(chip)}</span>' if chip else '') + '</h2>')

    def figure(key, caption):
        h.append(f'<figure class="figure">{svgs[key]}<figcaption>{e(caption)} Saved separately as <code>{e(key)}</code>.</figcaption></figure>')

    # 1
    h2('The solution at a glance')
    h.append(slot(content, 'purpose'))
    h.append('<div class="tiles">' + ''.join(f'<div class="tile"><b>{e(v)}</b><span>{e(k)}</span></div>' for k, v in (
        ('tables', c['tables']), ('relationships', c['relationships']), ('measures', c['measures']), ('report pages', c['pages']), ('visuals', c['visuals']), ('security roles', c['roles']))) + '</div>')
    ln = d['lineage']
    conns = Counter(s['connector'] for s in ln['sources'])
    resolved = (c['bindings'] or 0) - (c['unresolved_bindings'] or 0)
    h.append('<div class="flow">'
             f'<div class="box"><h4>Sources</h4><b>{len(ln["sources"])}</b><small>{e(", ".join(f"{k} ({v})" if v > 1 else k for k, v in conns.most_common(4)) or "none in evidence")}</small></div><div class="arrow">→</div>'
             f'<div class="box"><h4>Power Query</h4><b>{e(pl(c["queries"] or 0, "query", "queries"))}</b><small>{e(pl(ln["shared_queries"], "shared query", "shared queries"))}, {e(pl(ln["functions"], "function"))}, {e(pl(ln["parameters"], "parameter"))}</small></div><div class="arrow">→</div>'
             f'<div class="box"><h4>Semantic model</h4><b>{e(pl(c["tables"] or 0, "table"))}</b><small>{e(pl(c["facts"], "fact"))}, {e(pl(c["dimensions"], "dimension"))}, {e(pl(c["calculated_tables"] or 0, "calculated table"))}, {e(pl(c["measures"] or 0, "measure"))}</small></div><div class="arrow">→</div>'
             f'<div class="box"><h4>Report</h4><b>{e(pl(c["pages"], "page"))}</b><small>{e(pl(c["visuals"] or 0, "visual"))}; {resolved} of {c["bindings"] or 0} field bindings resolve to the model</small></div></div>')
    if str((content.get('prose') or {}).get('judgement') or '').strip():
        h.append('<h3>What the next owner most needs to know</h3>' + prose_html(content['prose']['judgement']))
    else:
        h.append(slot(content, 'judgement'))
    # 2
    h2('The data model', 'drawn from the definition')
    h.append(f'<p>The model has {e(pl(c["facts"], "fact table"))} and {e(pl(c["dimensions"], "dimension"))}, with {e(d["shape"])}. It is shown one subject area at a time: facts in the centre, the dimensions they share either side, '
             'and anything reached through a bridge on the outside.</p>')
    for a in content['subject_areas']:
        h.append(f'<h3>{e(a["title"])}' + (' <span class="chip">grouped by the reviewer</span>' if a.get('grouping') == 'REVIEWER' else '') + '</h3>')
        figure(a['diagram'], a['caption'])
        h.append(table(['Fact table', 'Grain', 'Source', 'Security'],
                       [(f'<code>{e(f["name"])}</code>', e(f['grain']), e(f.get('source') or 'not identified'), e(f.get('security'))) for f in a['fact_rows']]))
    if content['tables_not_drawn']:
        h.append('<h3>Tables not on a diagram</h3><p class="note">Not joined to a fact: measure holders, calculation groups, parameter and axis tables, security and staging tables.</p>')
        h.append(table(['Table', 'Kind', 'What it is'], [(f'<code>{e(t["table"])}</code>' + (' <span class="chip">hidden</span>' if t['hidden'] else ''), e(t['role']), e(t['what']) or '<span class="note">no description in the model</span>') for t in content['tables_not_drawn']]))
    # 3
    h2('How the numbers are calculated')
    h.append(slot(content, 'conventions'))
    h.append('<h3>Where the measures live</h3>' + table(['Display folder', 'Measures'], [(e(f['folder']), f['measures']) for f in d['measure_folders']]))
    # 4
    h2('The report pages', 'from the report definition')
    h.append(table(['Page', 'Visuals', 'Mostly'], [(e(p['page']) + (' <span class="chip">hidden</span>' if p['hidden'] else '') + (f' <span class="chip">{e(str(p["kind"]).lower())}</span>' if p.get('kind') and str(p['kind']).lower() not in ('', 'none', 'default', 'page') else ''),
                                                   p['visuals'], e(', '.join(p['mostly']))) for p in d['pages']], 'No report was supplied.'))
    # 5
    h2('Security as built', 'derived from roles and relationships')
    if not sec['roles']:
        h.append('<p>No security role is defined. Every reader of the model sees every row.</p>')
    else:
        h.append('<p>' + '; '.join(f"Role <code>{e(r['name'])}</code> filters {e(pl(r['tables_filtered'], 'table'))}" + (f" and calls LOOKUPVALUE {e(pl(r['lookup_calls'], 'time'))} in its filters" if r['lookup_calls'] else '') for r in sec['roles'])
                 + f". A row filter also restricts every table it reaches through active relationships. {sec['unreached']} of {len(sec['tables'])} tables are not reached by any row filter"
                 + (f", including the fact {'table' if len(sec['facts_unreached']) == 1 else 'tables'} " + ', '.join(f'<code>{e(x)}</code>' for x in sec['facts_unreached'][:6]) + (f' and {len(sec["facts_unreached"]) - 6} more' if len(sec['facts_unreached']) > 6 else '') if sec['facts_unreached'] else '')
                 + '. This is what the relationships allow; view the report as a member of each role before relying on it.</p>')
        figure('diagrams/security.svg', 'Where each row filter sits and how far it travels.')
        flagged = [t for t in sec['tables'] if t['built_from_secured']]
        if flagged:
            h.append('<p><span class="chip warn">check</span> ' + ', '.join(f'<code>{e(t["table"])}</code>' for t in flagged)
                     + (' is a calculated table' if len(flagged) == 1 else ' are calculated tables') + ' that no row filter reaches, built from restricted tables. Calculated tables are filled at refresh, without the reader\'s role, so every reader can list their rows.</p>')
        rows = []
        for t in sec['tables']:
            state = ('<span class="chip good">row filter on the table</span>' if t['filtered_by'] else
                     (f'filtered through {e(", ".join(t["reached_from"]))}' if t['reached_from'] else
                      ('<span class="chip warn">not reached, built from restricted tables</span>' if t['built_from_secured'] else '<span class="note">not reached</span>')))
            rows.append((f'<code>{e(t["table"])}</code>' + (' <span class="chip">calculated</span>' if t['calculated'] else ''), e(kind_label(t['role'])), state))
        h.append(table(['Table', 'Kind', 'Row-level security'], rows))
        wa = sec['workspace_access']
        exempt = sum(a.get('count') or 0 for a in wa if str(a.get('role', '')).lower() in ('admin', 'member', 'contributor'))
        h.append('<p>Workspace Admins, Members and Contributors are exempt from every role. ' + (f'{e(pl(exempt, "role assignment"))} at those levels {"was" if exempt == 1 else "were"} supplied; a group counts once whatever its size.' if wa else 'Who holds those workspace roles was not supplied.') + '</p>')
        if sec['volatile']:
            h.append(f'<p class="note">A role filter uses {e(", ".join(sec["volatile"]))}: access is decided on the day of the query, in UTC.</p>')
    # 6
    h2('Where the data comes from', 'derived from Power Query')
    flows = [s for s in ln['sources'] if 'dataflow' in str(s['connector']).lower()]
    if flows:
        h.append(f'<p><span class="chip warn">boundary</span> {e(pl(len(flows), "source is a dataflow", "sources are dataflows"))}. A dataflow\'s own queries are not part of a Power BI project, so the lineage below stops where the model reads the dataflow. '
                 'What happens above that line is not described here until the dataflow exports are supplied.</p>')
    h.append(table(['Connector', 'Location', 'Tables it feeds'],
                   [(e(s['connector']), e(s['source']), e(', '.join(s['tables'][:8]) + (f' and {len(s["tables"]) - 8} more' if len(s['tables']) > 8 else '')) or '<span class="note">none traced</span>')
                    for s in ln['sources']], 'No source was identified in the supplied files.'))
    # 7
    h2('Business rules held in the model')
    h.append(slot(content, 'business_rules'))
    if d.get('written_into_code'):
        h.append('<h3>Where to look</h3><p class="note">The objects with the most classifications, thresholds, lists and dates written into their code. These are counts of places to read, not the values; the values are in the code file.</p>')
        h.append(table(['Object', 'Kind', 'Places', 'What kind', 'File'], [(f'<code>{e(x["object"])}</code>', e(x['kind']), x['places'], e(x['what']), f'<code>{e(x["file"])}</code>') for x in d['written_into_code']]))
    # 8
    h2('Refresh and build order', 'derived')
    bo = d['build_order']
    h.append(f'<p>{e(pl(bo["loaded_tables"], "table is", "tables are"))} loaded by Power Query. ' + (f'{e(pl(len(bo["calculated"]), "calculated table is", "calculated tables are"))} then computed from them, in this order, after every refresh. '
             'A calculated table is only as fresh, and only as correct, as the tables it is built from.</p>' if bo['calculated'] else 'There are no calculated tables.</p>'))
    if bo['calculated']:
        h.append(table(['Order', 'Calculated table', 'Built from', 'Note'],
                       [(x['step'] if x['step'] < 99 else 'not resolved', f'<code>{e(x["table"])}</code>', e(', '.join(x['built_from'])) or '<span class="note">no other table</span>',
                         (f'<span class="chip warn">uses {e(", ".join(x["volatile"]))}</span> rows depend on the refresh day' if x['volatile'] else '')) for x in bo['calculated']]))
    h.append(slot(content, 'operating_notes'))
    # 9
    h2('What to touch with care', 'derived')
    h.append('<p>The objects most other things depend on. The counts are measures, visuals, filters, relationships and roles that would break, judged against the supplied report only.</p>')
    h.append(table(['Object', 'Kind', 'Breaks if renamed', 'Breaks if removed'], [(f'<code>{e(t["object"])}</code>', e(t['kind']), t['breaks_if_renamed'], t['breaks_if_removed']) for t in d['touch_with_care']],
                   'Change impact was not supplied. Run derive_handover.py and pass --handover.'))
    # 10
    h2('What can be trusted', 'derived')
    tr = d['trust']['rungs']
    total = sum(tr.values())
    if total:
        described = total - tr['UNDEFINED']
        tested = tr['TESTED'] + tr['RECONCILED'] + tr['OWNED']
        h.append(f'<p>{described} of {e(pl(total, "measure"))} {"has" if described == 1 else "have"} a description. {tested} {"has" if tested == 1 else "have"} test or reconciliation evidence in the review pack'
                 + (f', from {e(pl(d["trust"]["tests_in_evidence"], "test result"))} supplied' if d['trust']['tests_in_evidence'] else '; no test results were supplied')
                 + '. A measure with no description is undocumented, not wrong. Evidence held outside the pack, such as release tests or a reconciliation file, moves measures up once it is supplied.</p>')
    else:
        h.append('<p class="note">The trust ladder was not supplied. Run derive_handover.py and pass --handover.</p>')
    # 11
    h2('Open items from the review')
    rv = d['review']
    if rv['findings']:
        h.append(table(['Ref', 'Finding', 'If true', 'Disposition', 'Test'],
                       [(f'<code>{e(f["id"])}</code>', e(f['what']), e(f['consequence']), e(str(f['disposition'] or '').replace('_', ' ').lower()), e(str(f['test_status'] or '').replace('_', ' ').lower())) for f in rv['findings']]))
    else:
        h.append('<p class="note">No reviewer findings were supplied. Rule results by tier: ' + e(', '.join(f'tier {k}: {v}' for k, v in rv['results_by_tier'].items()) or 'none') + '. They are candidates until a reviewer has read them.</p>')
    if rv['passport']:
        h.append('<h3>Model Health Passport</h3>' + table(['Element', 'Status'], [(e(p['element']), e(str(p['status']).replace('_', ' ').lower())) for p in rv['passport']]))
    h.append('<h2 id="files">Files that travel with this guide</h2><p><code>diagrams/</code> holds each diagram as its own image, with a detailed variant of each subject area that shows the key and cardinality of every relationship. '
             '<code>data/</code> holds the full lists as CSV: tables, columns, relationships, measures, calculated columns, dependencies, queries, visuals'
             + (', and the glossary, trust ladder, unused objects, change impact and rename map' if content.get('has_handover') else '') + '. <code>guide-content.json</code> holds the text of this guide; edit it and build again.</p>')
    cs = content.get('code')
    if cs:
        h.append(f'<p><code>code/</code> holds the model\'s code as built: {e(pl(cs["files"], "file"))}, one for each measure, calculated column, calculated table, role filter and Power Query query, and a <a href="code/technical-reference.html">technical reference</a> that brings them together. '
                 'It is the only part of this pack that reproduces the code, so it contains server names, addresses and any value written into a filter. This guide can be shared without it.</p>')
    h.append(f'<footer>Model definition hash {e(d["model"]["definition_hash"])}. This guide describes the supplied files, not the deployed model: check the version before acting on it. '
             'Detail and evidence locators are in the evidence pack. Purpose and business meaning are inferred until an owner confirms them.</footer>')
    h.append('</main></body></html>')
    return '\n'.join(h) + '\n'


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('core')
    ap.add_argument('checks')
    ap.add_argument('out_dir')
    ap.add_argument('--handover')
    ap.add_argument('--passport')
    ap.add_argument('--findings')
    ap.add_argument('--content', help='a guide-content.json from an earlier run, carrying the reviewer\'s text and grouping')
    ap.add_argument('--title')
    ap.add_argument('--no-code', action='store_true', help='do not write code/: the guide, diagrams and lists only')
    ap.add_argument('--zip', action='store_true', help='also write handover-pack.zip with everything in it')
    args = ap.parse_args()
    core = load(args.core)
    checks = load(args.checks) or {'results': []}
    handover = load(Path(args.handover) / 'handover.json') if args.handover else None
    passport = load(Path(args.passport) / 'passport.json') if args.passport else None
    findings = load(args.findings) if args.findings else None
    prev = load(args.content) if args.content else None
    prev = prev or {}
    out = Path(args.out_dir)
    (out / 'diagrams').mkdir(parents=True, exist_ok=True)
    m, derived = derive(core, checks, handover, passport, findings)
    name = derived['model']['name'] or 'model'
    notes = {k: v for k, v in (prev.get('tables') or {}).items() if isinstance(v, dict)}
    override = [a for a in prev.get('subject_areas') or [] if a.get('grouping') == 'REVIEWER']
    areas = derive_subject_areas(m, override)
    svgs, drawn, detail_svgs = {}, set(), {}
    for i, a in enumerate(areas, 1):
        spec = area_spec(m, a, notes, name)
        a['diagram'] = f'diagrams/subject-area-{i}.svg'
        a['caption'] = f"{pl(len(spec['facts']), 'fact table')}, {pl(len(spec['dims']), 'dimension')}, {pl(len(spec['edges']), 'relationship')}."
        a['fact_rows'] = [{'name': f['name'], 'grain': f['grain'], 'source': f.get('source'), 'security': f.get('security')} for f in spec['facts']]
        drawn.update([f['name'] for f in spec['facts']] + [x['name'] for x in spec['dims']] + [x['to'] for x in spec['outriggers']] + [x['via'] for x in spec['outriggers']])
        (out / a['diagram']).write_text(subject_area_svg(spec), encoding='utf-8')
        svgs[a['diagram']] = subject_area_svg({**spec, 'show_title': False})
        dkey = f'diagrams/subject-area-{i}-detail.svg'
        (out / dkey).write_text(subject_area_svg({**spec, 'detail': True, 'title': spec['title'] + ': keys and cardinality'}), encoding='utf-8')
        detail_svgs[dkey] = subject_area_svg({**spec, 'detail': True, 'show_title': False})
    sec = derived['security']
    if sec['roles']:
        spec = {'title': 'Security as built', 'subtitle': f"{name} · {pl(len(sec['roles']), 'role')} · derived from role filters and relationship directions, not tested",
                'roles': [{'name': r['name'], 'tables': r['tables']} for r in sec['roles']],
                'filtered': [{'name': t['table']} for t in sec['tables'] if t['filtered_by']],
                'reached': [{'name': t['table'], 'via': t['reached_from'], 'kind': kind_label(t['role'])} for t in sec['tables'] if t['reached_from'] and not t['filtered_by']],
                'open': [{'name': t['table'], 'flag': t['built_from_secured']} for t in sec['tables'] if not t['filtered_by'] and not t['reached_from']],
                'footer': [('▲ a calculated table built from restricted tables. ' if any(t['built_from_secured'] for t in sec['tables']) else '') + 'Workspace Admins, Members and Contributors are exempt from every role.']}
        (out / 'diagrams/security.svg').write_text(security_svg(spec), encoding='utf-8')
        svgs['diagrams/security.svg'] = security_svg({**spec, 'show_title': False})
    version = (Path(__file__).resolve().parent.parent / 'VERSION')
    facts = [f for a in areas for f in a['facts']]
    content = {'content_version': 1, 'title': args.title or prev.get('title') or f"{name}: how it works",
               'generated': date.today().isoformat(), 'skill_version': version.read_text(encoding='utf-8').strip() if version.exists() else 'unknown',
               'has_handover': bool(handover),
               'how_to_edit': 'Edit prose, tables, measure_notes and subject_areas, then run build_handover_guide.py again with --content pointing at this file. '
                              'Set "grouping": "REVIEWER" on a subject area you have regrouped or retitled. Everything under derived, and every caption and fact row, is rebuilt.',
               'prose': {k: (prev.get('prose') or {}).get(k, '') for k in PROSE_PROMPTS},
               'prose_prompts': PROSE_PROMPTS,
               'tables': {f: {'grain': (notes.get(f) or {}).get('grain', ''), 'purpose': (notes.get(f) or {}).get('purpose', '')} for f in facts} | {k: v for k, v in notes.items() if k not in facts},
               'subject_areas': areas, 'tables_not_drawn': [t for t in derived.pop('other_tables') if t['table'] not in drawn], 'derived': derived}
    # the measures most other things read: where a line from the reviewer is worth most
    old_notes = prev.get('measure_notes') or {}
    leading = [x['object'].strip('[]') for x in derived['touch_with_care'] if x['kind'] == 'measure']
    content['measure_notes'] = {k: old_notes.get(k, '') for k in leading} | {k: v for k, v in old_notes.items() if str(v).strip()}
    objs, code_summary = None, None
    if not args.no_code:
        from build_technical_reference import export  # here, not at the top: that module reads this one
        code_summary, objs = export(core, out, handover, content, detail_svgs, content['skill_version'])
        what = {'text_comparisons': 'text comparisons', 'list_items': 'list items', 'branches': 'branches', 'number_comparisons': 'number comparisons', 'fixed_dates': 'fixed dates',
                'replace_steps': 'replaced values', 'row_filter_steps': 'row filters', 'inline_tables': 'inline tables'}
        hot = sorted((o for o in objs if o['written_in']['total'] and o['kind'] != 'parameter'), key=lambda o: -o['written_in']['total'])[:12]
        derived['written_into_code'] = [{'object': o['name'], 'kind': o['kind'], 'places': o['written_in']['total'], 'file': 'code/' + o['file'],
                                         'what': ', '.join(f"{o['written_in'][k]} {v}" for k, v in what.items() if o['written_in'][k])} for o in hot]
        content['code'] = code_summary
    (out / 'guide-content.json').write_text(json.dumps(content, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    data_files = write_data(m, handover, out / 'data', objs)
    (out / 'handover-guide.html').write_text(render(content, svgs), encoding='utf-8')
    pack = None
    if args.zip:
        pack = out / 'handover-pack.zip'
        with zipfile.ZipFile(pack, 'w', zipfile.ZIP_DEFLATED) as z:
            for f in sorted(out.rglob('*')):
                rel = f.relative_to(out)
                if f.is_file() and f != pack and (rel.parts[0] in ('diagrams', 'data') or (rel.parts[0] == 'code' and not args.no_code) or rel.name in ('handover-guide.html', 'guide-content.json')):
                    z.write(f, str(Path('handover-pack') / rel))
    todo = [k for k in PROSE_PROMPTS if not str(content['prose'].get(k) or '').strip()]
    print(json.dumps({'output_dir': str(out), 'subject_areas': len(areas), 'diagrams': len(svgs) + len(detail_svgs), 'data_files': data_files, 'code': code_summary or 'not written',
                      'pack': str(pack) if pack else None, 'reviewer_text_still_to_write': todo}))


if __name__ == '__main__':
    main()
