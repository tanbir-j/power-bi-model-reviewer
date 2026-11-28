#!/usr/bin/env python3
"""Emit the target model design (target-design job, after understand).

    build_target_design.py <core.json> <handover-dir> <output-dir> [--coverage <dir>]

Writes target-bus-matrix.md, conformed-dimensions.json, measure-catalogue.json and tmdl-stubs/
(tables/*.tmdl, relationships.tmdl) that Tabular Editor or Desktop can open. Everything is PROPOSED
and derived from evidenced gaps: dimensions the coverage matrix found missing become proposed
tables with a key column; absent KPIs become proposed measures with their stated definition as the
description and BLANK() as the body; duplicate, variant and dead measures are marked RETIRE; every
relationship is single-direction many-to-one; bidirectional and many-to-many edges are replaced by
a bridge or a CROSSFILTER note. Nothing is deployed.
"""
from __future__ import annotations
import argparse, json, re
from pathlib import Path


def load(p):
    return json.loads(Path(p).read_text(encoding='utf-8')) if p and Path(p).exists() else None


def q(name):
    return name if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name or '') else "'" + (name or '').replace("'", "''") + "'"


def pascal(s):
    return ''.join(w[:1].upper() + w[1:] for w in re.split(r'[\s_]+', s) if w)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('core')
    ap.add_argument('handover')
    ap.add_argument('output_dir')
    ap.add_argument('--coverage')
    args = ap.parse_args()
    core = load(args.core)
    hand = load(Path(args.handover) / 'handover.json') or {}
    cov = load(Path(args.coverage) / 'coverage.json') if args.coverage else None
    out = Path(args.output_dir)
    stubs = out / 'tmdl-stubs' / 'tables'
    stubs.mkdir(parents=True, exist_ok=True)
    roles = {t['id']: (t.get('role_by_topology') or {}).get('value') for t in core['tables']}
    tname = {t['id']: t['name'] for t in core['tables']}
    cols_by_table = {}
    for c in core['columns']:
        cols_by_table.setdefault(c['table_id'], []).append(c)
    dead = {d['name'] for d in hand.get('dead_objects', [])}
    variants = {r['current'] for r in hand.get('rename_map', []) if r['kind'] == 'measure' and r['proposed'] is None}
    facts = [t for t in core['tables'] if roles[t['id']] == 'fact' and t['name'] not in dead]
    dims = [t for t in core['tables'] if roles[t['id']] in ('dimension', 'snowflake_or_mixed')]
    bridges = [t for t in core['tables'] if roles[t['id']] == 'bridge']
    rels = [r for r in core['relationships'] if r.get('resolution') == 'RESOLVED']

    # ---- conformed dimensions: current plus proposed from missing required dimensions
    conformed = []
    for t in dims:
        one_side = [r for r in rels if r.get('to_table_id') == t['id'] and str(r.get('to_cardinality')).lower() == 'one']
        key = one_side[0]['to_column'] if one_side else next((c['name'] for c in cols_by_table.get(t['id'], []) if c.get('is_key')), None)
        change = 'flatten into a single conformed dimension (currently both on the one and many side)' if roles[t['id']] == 'snowflake_or_mixed' else None
        conformed.append({'name': t['name'], 'key': key, 'used_by_facts': sorted({tname.get(r['from_table_id']) for r in one_side if roles.get(r['from_table_id']) == 'fact'}), 'basis': 'OBSERVED', 'change': change, 'evidence': t['evidence'][:1]})
    proposed_dims = {}
    if cov:
        for r in cov['rows']:
            if r['provenance'] == 'SUPPLIED':
                for d in r.get('missing_dimensions', []):
                    proposed_dims.setdefault(d, []).append(r['requirement_id'])
    for d, reqs in proposed_dims.items():
        conformed.append({'name': f'Dim{pascal(d)}', 'key': f'{pascal(d)}Key', 'used_by_facts': [], 'basis': 'PROPOSED', 'change': f"new dimension required by {', '.join(reqs)}; source to be identified", 'evidence': []})

    # ---- measure catalogue
    catalogue = []
    gl = {g['name']: g for g in hand.get('glossary_stubs', [])}
    req_by_measure = {}
    if cov:
        for r in cov['rows']:
            if r.get('matched_measure') and r.get('match_confidence') == 'CONFIRMED':
                req_by_measure.setdefault(r['matched_measure'].strip('[]'), []).append(r)
    dup_ids = set()
    seen_expr = {}
    for m in core['measures']:
        key = re.sub(r'\s+', ' ', (m.get('expression') or '').strip().lower())
        if key in seen_expr:
            dup_ids.add(m['id'])
        else:
            seen_expr[key] = m['id']
    for m in core['measures']:
        label = f"[{m['name']}]"
        reqs = req_by_measure.get(m['name'], [])
        if label in variants or m['id'] in dup_ids:
            disp = 'RETIRE'
            reason = 'duplicate or variant of another measure'
        elif label in dead:
            disp = 'RETIRE_OR_CONFIRM'
            reason = 'unused in supplied evidence; confirm lineage before retiring'
        else:
            disp = 'RETAIN'
            reason = 'in use' if not reqs else 'serves ' + ', '.join(r['requirement_id'] for r in reqs)
        catalogue.append({'name': m['name'], 'table': m['table'], 'disposition': disp, 'reason': reason, 'definition': (reqs[0].get('definition') if reqs else None) or m.get('description') or (gl.get(m['name']) or {}).get('derived_meaning'),
                          'accountable_role': (reqs[0].get('accountable_role') if reqs else None), 'format_string': m.get('format_string'), 'display_folder': m.get('display_folder'), 'basis': 'OBSERVED' if m.get('description') else 'INFERRED', 'expression': m.get('expression')})
    main_fact = max(facts, key=lambda t: sum(1 for m in core['measures'] if m['table_id'] == t['id']), default=None)
    if cov:
        for r in cov['rows']:
            if r['provenance'] == 'SUPPLIED' and r['status'] in ('ABSENT', 'NOT_FEASIBLE') and not r.get('control_evidence'):
                catalogue.append({'name': r['kpi'], 'table': main_fact['name'] if main_fact else 'FactProposed', 'disposition': 'PROPOSED', 'reason': f"{r['requirement_id']} {r['status']}", 'definition': r.get('definition'), 'accountable_role': r.get('accountable_role'),
                                  'format_string': None, 'display_folder': 'Proposed', 'basis': 'PROPOSED', 'expression': None, 'requires': r.get('missing_dimensions', [])})

    # ---- target bus matrix
    dim_names = [d['name'] for d in conformed]
    md = ['# Target bus matrix (PROPOSED)\n', 'Every cell is a single-direction many-to-one relationship from the fact to the conformed dimension. Bidirectional and many-to-many edges in the current model are replaced by a bridge (kept single direction) or a measure-level CROSSFILTER.\n']
    md.append('| Fact \\ Dimension | ' + ' | '.join(d['name'] + (' (PROPOSED)' if d['basis'] == 'PROPOSED' else '') for d in conformed) + ' |')
    md.append('|---|' + '---|' * len(conformed))
    for f in facts:
        cells = []
        for d in conformed:
            if d['basis'] == 'PROPOSED':
                cells.append('to decide')
            else:
                r = next((r for r in rels if r.get('from_table_id') == f['id'] and tname.get(r.get('to_table_id')) == d['name']), None)
                cells.append(('x' + ('' if r.get('is_active', True) else ' (+role)')) if r else '')
        md.append(f"| {f['name']} | " + ' | '.join(cells) + ' |')
    if bridges:
        md.append('\nBridges retained, single direction: ' + ', '.join(b['name'] for b in bridges) + '. Where a bridge exists for RLS, keep securityFilteringBehavior as required and document it.')
    changes = [f"{d['name']}: {d['change']}" for d in conformed if d.get('change')]
    if changes:
        md.append('\nDimension changes:\n' + '\n'.join(f'- {c}' for c in changes))
    md.append('\nMeasure dispositions: ' + ', '.join(f"{c['disposition']} {sum(1 for x in catalogue if x['disposition'] == c['disposition'])}" for c in {x['disposition']: x for x in catalogue}.values()) + '.')
    (out / 'target-bus-matrix.md').write_text('\n'.join(md) + '\n', encoding='utf-8')
    (out / 'conformed-dimensions.json').write_text(json.dumps({'basis': 'PROPOSED', 'dimensions': conformed}, indent=2), encoding='utf-8')
    (out / 'measure-catalogue.json').write_text(json.dumps({'basis': 'PROPOSED', 'measures': catalogue}, indent=2), encoding='utf-8')

    # ---- TMDL stubs
    def col_lines(c, hide_key=False):
        lines = [f"\tcolumn {q(c['name'])}", f"\t\tdataType: {c.get('data_type') or 'string'}"]
        if c.get('is_hidden') or hide_key:
            lines.append('\t\tisHidden')
        if c.get('is_key'):
            lines.append('\t\tisKey')
        lines.append(f"\t\tsummarizeBy: {'none' if (hide_key or c.get('is_key') or str(c.get('data_type') or '').lower() not in ('int64', 'decimal', 'double')) else (c.get('summarize_by') or 'sum')}")
        if c.get('sort_by_column'):
            lines.append(f"\t\tsortByColumn: {c['sort_by_column']}")
        if c.get('format_string'):
            lines.append(f"\t\tformatString: {c['format_string']}")
        if c.get('source_column'):
            lines.append(f"\t\tsourceColumn: {c['source_column']}")
        return lines
    fk_cols = {r.get('from_column_id') for r in rels if str(r.get('from_cardinality')).lower() == 'many'}
    key_cols = {r.get('to_column_id') for r in rels if str(r.get('to_cardinality')).lower() == 'one'}
    for t in facts + dims + bridges:
        lines = [f"/// {t['description']}" if t.get('description') else f"/// PROPOSED: describe the grain of {t['name']}", f"table {q(t['name'])}"]
        if t.get('is_hidden'):
            lines.append('\tisHidden')
        if str(t.get('data_category') or '').lower() == 'time':
            lines.append('\tdataCategory: Time')
        lines.append('')
        for m in [c for c in catalogue if c['table'] == t['name'] and c['disposition'] in ('RETAIN', 'PROPOSED')]:
            desc = m.get('definition') or 'PROPOSED: definition to be confirmed by the owner'
            lines.append(f"\t/// {desc}")
            if m['expression']:
                expr = m['expression']
                if '\n' in expr:
                    lines.append(f"\tmeasure {q(m['name'])} = ```")
                    lines += ['\t\t\t' + l for l in expr.splitlines()]
                    lines.append('\t\t\t```')
                else:
                    lines.append(f"\tmeasure {q(m['name'])} = {expr}")
            else:
                lines.append(f"\tmeasure {q(m['name'])} = BLANK() // PROPOSED: {m.get('reason')}")
            if m.get('format_string'):
                lines.append(f"\t\tformatString: {m['format_string']}")
            lines.append(f"\t\tdisplayFolder: {m.get('display_folder') or 'Proposed'}")
            lines.append('')
        for c in cols_by_table.get(t['id'], []):
            if c.get('expression'):
                continue
            lines += col_lines(c, hide_key=(c['id'] in fk_cols or c['id'] in key_cols))
            lines.append('')
        lines.append(f"\tpartition {q(t['name'])} = m")
        lines.append('\t\tmode: import')
        lines.append('\t\tsource = #table({}, {}) // PROPOSED: replace with the query against the agreed source')
        lines.append('')
        lines.append('\tannotation PBI_ReviewerBasis = PROPOSED')
        (stubs / f"{t['name']}.tmdl").write_text('\n'.join(lines) + '\n', encoding='utf-8')
    for d in conformed:
        if d['basis'] == 'PROPOSED':
            lines = [f"/// PROPOSED: {d['change']}", f"table {q(d['name'])}", '', f"\tcolumn {q(d['key'])}", '\t\tdataType: int64', '\t\tisHidden', '\t\tisKey', '\t\tsummarizeBy: none', '',
                     f"\tcolumn {q(d['name'][3:])}", '\t\tdataType: string', '\t\tsummarizeBy: none', '', f"\tpartition {q(d['name'])} = m", '\t\tmode: import', '\t\tsource = #table({}, {}) // PROPOSED: source to be identified', '', '\tannotation PBI_ReviewerBasis = PROPOSED']
            (stubs / f"{d['name']}.tmdl").write_text('\n'.join(lines) + '\n', encoding='utf-8')
    rl = []
    i = 0
    notes = []
    for r in rels:
        fc, tc = str(r.get('from_cardinality')).lower(), str(r.get('to_cardinality')).lower()
        bidi = str(r.get('cross_filtering_behavior') or '').lower() in ('bothdirections', 'both', 'bidirectional')
        if fc == 'many' and tc == 'many':
            notes.append(f"// many-to-many {r['from_table']}[{r['from_column']}] <-> {r['to_table']}[{r['to_column']}] kept as a bridge pattern; give the bridge single-direction edges to both sides")
            continue
        many_t, many_c, one_t, one_c = (r['from_table'], r['from_column'], r['to_table'], r['to_column']) if fc == 'many' else (r['to_table'], r['to_column'], r['from_table'], r['from_column'])
        i += 1
        rl.append(f"relationship proposed-{i:02d}")
        if not r.get('is_active', True):
            rl.append('\tisActive: false')
        rl.append(f"\tfromColumn: {q(many_t)}.{q(many_c)}")
        rl.append(f"\ttoColumn: {q(one_t)}.{q(one_c)}")
        if bidi:
            rl.append("\tannotation ReviewerNote = was bothDirections; if a slicer or bridge effect is needed, use CROSSFILTER in the measure or a bridge with single-direction edges")
        rl.append('\tannotation PBI_ReviewerBasis = PROPOSED')
        rl.append('')
    (out / 'tmdl-stubs' / 'relationships.tmdl').write_text('\n'.join(rl) + '\n', encoding='utf-8')
    readme = ['# TMDL stubs (PROPOSED)', '', 'Open in Tabular Editor or a Power BI Desktop PBIP project as a starting point. Every object carries `annotation PBI_ReviewerBasis = PROPOSED`. Sources, proposed measure bodies and proposed dimension attributes are placeholders to be written against the agreed source. Every relationship is single direction, many-to-one. Nothing here is deployed by the reviewer.', '']
    if notes:
        readme.append('Not carried into relationships.tmdl:')
        readme += [f"- {n[3:]}" for n in notes]
    (out / 'tmdl-stubs' / 'README.md').write_text('\n'.join(readme) + '\n', encoding='utf-8')
    print(json.dumps({'output_dir': str(out), 'facts': len(facts), 'conformed_dimensions': len(conformed), 'proposed_dimensions': sum(1 for d in conformed if d['basis'] == 'PROPOSED'), 'measures': {d: sum(1 for c in catalogue if c['disposition'] == d) for d in ('RETAIN', 'RETIRE', 'RETIRE_OR_CONFIRM', 'PROPOSED')}, 'stub_files': len(list(stubs.iterdir())) + 1}))


if __name__ == '__main__':
    main()
