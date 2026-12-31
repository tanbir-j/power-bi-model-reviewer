#!/usr/bin/env python3
"""Run the declarative rule families against the evidence core.

    run_structural_checks.py <evidence-core.json> <rules-dir> <output.json> [--families REL,DAX,...]

Every result is CANDIDATE (needs contextual judgement) or OBSERVED (a fact about the definition).
No rule emits PASS or FAIL: that requires runtime evidence, which is the reviewer's step. Each
result carries the rule's tier, authority citation, affected object ids and evidence references
so the finding the reviewer writes can be validated against the core.
"""
from __future__ import annotations
import argparse, json, re, sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_evidence_core import dax_code, security_reach  # noqa: E402
from derive_handover import build_references  # noqa: E402

DECORATIVE = {'textbox', 'shape', 'image', 'actionButton', 'basicShape', 'slicer', 'advancedSlicerVisual'}
KEY_NAME = re.compile(r'(?<=[a-z0-9])(?:Key|ID|Id|SK|Ordinal)$|(?<=[_ ])(?:[Kk]ey|[Ii][Dd]|SK|sk|[Oo]rdinal|[Ss]ort(?:[Oo]rder)?)$|^(?:ID|Id|id|Key|key|Ordinal|ordinal|Sort ?Order|sort ?order)$')
USER_COL = re.compile(r'(?:^|[_ ])(upn|email|userprincipalname|user ?name|login|employee ?id)$', re.I)
MONTHISH = re.compile(r'(month|day ?name|weekday|quarter|period)(?: ?name)?$', re.I)


def hexrgb(h):
    h = (h or '').strip().lstrip('#')
    if len(h) == 3:
        h = ''.join(c * 2 for c in h)
    if len(h) not in (6, 8):
        return None
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def luminance(rgb):
    def ch(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast(a, b):
    ra, rb = hexrgb(a), hexrgb(b)
    if not ra or not rb:
        return None
    la, lb = luminance(ra), luminance(rb)
    hi, lo = max(la, lb), min(la, lb)
    return round((hi + 0.05) / (lo + 0.05), 2)


class Ctx:
    def __init__(self, core):
        self.core = core
        self.tables = {t['id']: t for t in core['tables']}
        self.cols = {c['id']: c for c in core['columns']}
        self.cols_by_name = {(c['table'], c['name']): c for c in core['columns']}
        self.measures = core['measures']
        self.rels = core['relationships']
        self.queries = core['queries']
        self.visuals = core['report_visuals']
        self.pages = {p['id']: p for p in core['report_pages']}
        self.fk_col_ids = set()
        for r in self.rels:
            fc, tc = str(r.get('from_cardinality')).lower(), str(r.get('to_cardinality')).lower()
            if fc == 'many' and r.get('from_column_id'):
                self.fk_col_ids.add(r['from_column_id'])
            if tc == 'many' and r.get('to_column_id'):
                self.fk_col_ids.add(r['to_column_id'])

    def role(self, tid):
        return ((self.tables.get(tid) or {}).get('role_by_topology') or {}).get('value')

    def tname(self, tid):
        return (self.tables.get(tid) or {}).get('name', tid)


def res(rule, objs, evidence, message, extra=None):
    d = {'rule_id': rule['id'], 'rule_name': rule['name'], 'family': rule['family'], 'tier': rule.get('tier'), 'result_type': rule['result_type'],
         'severity': rule['default_severity'], 'affected_object_ids': [o for o in objs if o], 'evidence_refs': evidence, 'message': message,
         'authority': rule['authority'], 'interpretation': rule['interpretation']}
    if extra:
        d.update(extra)
    return d


# --------------------------------------------------------------------------- handlers
def h_bidirectional_relationship(ctx, rule):
    return [res(rule, [r['id'], r.get('from_table_id'), r.get('to_table_id')], r['evidence'], f"{r['from_table']}[{r['from_column']}] <-> {r['to_table']}[{r['to_column']}] filters both directions")
            for r in ctx.rels if str(r.get('cross_filtering_behavior') or '').lower() in ('bothdirections', 'both', 'bidirectional')]


def h_many_to_many_relationship(ctx, rule):
    return [res(rule, [r['id'], r.get('from_table_id'), r.get('to_table_id')], r['evidence'], f"{r['from_table']}[{r['from_column']}] many-to-many {r['to_table']}[{r['to_column']}]")
            for r in ctx.rels if str(r.get('from_cardinality')).lower() == 'many' and str(r.get('to_cardinality')).lower() == 'many']


def h_inactive_relationship(ctx, rule):
    return [res(rule, [r['id']], r['evidence'], f"{r['from_table']}[{r['from_column']}] -> {r['to_table']}[{r['to_column']}] is inactive") for r in ctx.rels if not r.get('is_active', True)]


def h_inactive_not_activated(ctx, rule):
    out = []
    exprs = '\n'.join((m.get('expression') or '') for m in ctx.measures) + '\n'.join(it.get('expression') or '' for g in ctx.core['calculation_groups'] for it in g['items'])
    for r in ctx.rels:
        if r.get('is_active', True):
            continue
        pat = re.compile(r'USERELATIONSHIP\s*\(\s*\'?' + re.escape(r['from_table'] or '') + r"'?\s*\[\s*" + re.escape(r['from_column'] or '') + r'\s*\]\s*,\s*\'?' + re.escape(r['to_table'] or '') + r"'?\s*\[\s*" + re.escape(r['to_column'] or '') + r'\s*\]', re.I)
        pat2 = re.compile(r'USERELATIONSHIP\s*\(\s*\'?' + re.escape(r['to_table'] or '') + r"'?\s*\[\s*" + re.escape(r['to_column'] or '') + r'\s*\]\s*,\s*\'?' + re.escape(r['from_table'] or '') + r"'?\s*\[\s*" + re.escape(r['from_column'] or '') + r'\s*\]', re.I)
        if not (pat.search(exprs) or pat2.search(exprs)):
            out.append(res(rule, [r['id']], r['evidence'], f"no USERELATIONSHIP in evidence activates {r['from_table']}[{r['from_column']}] -> {r['to_table']}[{r['to_column']}]"))
    return out


def h_fact_to_fact_candidate(ctx, rule):
    return [res(rule, [r['id'], r['from_table_id'], r['to_table_id']], r['evidence'], f"{r['from_table']} and {r['to_table']} are both fact-like and directly related")
            for r in ctx.rels if r.get('resolution') == 'RESOLVED' and ctx.role(r['from_table_id']) == 'fact' and ctx.role(r['to_table_id']) == 'fact']


def h_ambiguous_filter_paths(ctx, rule):
    out = []
    for p in (ctx.core.get('filter_analysis') or {}).get('ambiguous_pairs', []):
        rel_ids = sorted({rid for path in p['paths'] for rid in path})
        evs = [e for r in ctx.rels if r['id'] in rel_ids for e in r['evidence']]
        out.append(res(rule, [p['from_table_id'], p['to_table_id'], *rel_ids], evs, f"{p['from_table']} reaches {p['to_table']} by {p['path_count']} active filter paths", {'paths': p['paths']}))
    return out


def h_unresolved_relationship(ctx, rule):
    return [res(rule, [r['id']], r['evidence'], f"relationship {r['name']} references {r.get('from_table')} / {r.get('to_table')}; one or both tables are not in the supplied definition")
            for r in ctx.rels if r.get('resolution') != 'RESOLVED']


def h_relationship_type_mismatch(ctx, rule):
    out = []
    for r in ctx.rels:
        a, b = ctx.cols.get(r.get('from_column_id')), ctx.cols.get(r.get('to_column_id'))
        if a and b and a.get('data_type') and b.get('data_type') and str(a['data_type']).lower() != str(b['data_type']).lower():
            out.append(res(rule, [r['id'], a['id'], b['id']], r['evidence'], f"{r['from_table']}[{r['from_column']}] is {a['data_type']} but {r['to_table']}[{r['to_column']}] is {b['data_type']}"))
    return out


def h_security_filtering_both(ctx, rule):
    return [res(rule, [r['id']], r['evidence'], f"{r['from_table']} <-> {r['to_table']} applies security filters in both directions")
            for r in ctx.rels if str(r.get('security_filtering_behavior') or '').lower() == 'bothdirections']


def h_duplicate_measure_expression(ctx, rule):
    groups = defaultdict(list)
    for m in ctx.measures:
        key = re.sub(r'\s+', ' ', (m.get('expression') or '').strip().lower())
        if key:
            groups[key].append(m)
    return [res(rule, [m['id'] for m in ms], [e for m in ms for e in m['evidence']], 'identical expression: ' + ', '.join(f"[{m['name']}]" for m in ms)) for ms in groups.values() if len(ms) > 1]


LITERAL = re.compile(r'"(?:[^"]|"")*"|(?<![\w.])\d+(?:\.\d+)?(?![\w.])')


def h_measure_family_by_literal(ctx, rule):
    """Measures whose expressions are identical once string and number literals are masked."""
    groups = defaultdict(list)
    for m in ctx.measures:
        expr = re.sub(r'\s+', ' ', (m.get('expression') or '').strip())
        if not expr or not LITERAL.search(expr):
            continue
        groups[LITERAL.sub('\u00a7', expr).lower()].append((m, expr.lower()))
    out = []
    for ms in groups.values():
        if len({e for _, e in ms}) >= rule.get('threshold', 3):
            members = [m for m, _ in ms]
            out.append(res(rule, [m['id'] for m in members], [e for m in members for e in m['evidence']],
                           f"{len(members)} measures share one expression and differ only by a literal: " + ', '.join(f"[{m['name']}]" for m in members)))
    return out


def h_parallel_tables(ctx, rule):
    """Tables that share most of their column names: one thing held once per source system."""
    cand = [t for t in ctx.core['tables'] if not t.get('is_calculation_group')]
    cols = {t['id']: {re.sub(r'[^a-z0-9]', '', (c['name'] or '').lower()) for c in ctx.core['columns'] if c['table_id'] == t['id']} for t in cand}
    seen, out = set(), []
    for i, a in enumerate(cand):
        if a['id'] in seen or len(cols[a['id']]) < 3:
            continue
        grp = [a]
        for b in cand[i + 1:]:
            if b['id'] in seen or len(cols[b['id']]) < 3:
                continue
            union = cols[a['id']] | cols[b['id']]
            if len(cols[a['id']] & cols[b['id']]) / len(union) >= rule.get('threshold', 0.8):
                grp.append(b)
        if len(grp) > 1:
            seen |= {t['id'] for t in grp}
            shared = set.intersection(*[cols[t['id']] for t in grp])
            kinds = {ctx.role(t['id']) for t in grp}
            what = 'candidates for one conformed dimension' if kinds <= {'dimension', 'snowflake_or_mixed'} else 'candidates to append into one table with a source attribute'
            out.append(res(rule, [t['id'] for t in grp], [e for t in grp for e in t['evidence']],
                           f"{', '.join(t['name'] for t in grp)} share {len(shared)} column names; {what}", {'shared_columns': len(shared)}))
    return out


def h_measure_iferror(ctx, rule):
    return [res(rule, [m['id']], m['evidence'], f"[{m['name']}] uses IFERROR/ISERROR") for m in ctx.measures if re.search(r'\b(IFERROR|ISERROR)\s*\(', dax_code(m.get('expression')), re.I)]


def h_blank_to_value(ctx, rule):
    pat = re.compile(r'\+\s*0\b|COALESCE\s*\([^)]*,\s*0\s*\)|IF\s*\(\s*ISBLANK\s*\([^)]*\)\s*,\s*0', re.I)
    return [res(rule, [m['id']], m['evidence'], f"[{m['name']}] converts BLANK to a value") for m in ctx.measures if pat.search(dax_code(m.get('expression')))]


def h_unresolved_dax_reference(ctx, rule):
    out = []
    for m in ctx.measures:
        if m.get('unresolved_references'):
            out.append(res(rule, [m['id']], m['evidence'], f"[{m['name']}] references {', '.join(m['unresolved_references'])} which is not in the supplied definition"))
    for c in ctx.core['calculated_columns']:
        if c.get('unresolved_references'):
            out.append(res(rule, [c['id']], c['evidence'], f"{c['table']}[{c['name']}] references {', '.join(c['unresolved_references'])} which is not in the supplied definition"))
    return out


def h_division_operator(ctx, rule):
    out = []
    for m in ctx.measures:
        e = dax_code(m.get('expression'))  # a slash in a comment or a string is not a division
        if '/' in e and not re.search(r'\bDIVIDE\s*\(', e, re.I):
            out.append(res(rule, [m['id']], m['evidence'], f"[{m['name']}] divides with the / operator"))
    return out


def h_filter_whole_table(ctx, rule):
    pat = re.compile(r"CALCULATE(?:TABLE)?\s*\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*?\bFILTER\s*\(\s*(?:ALL\s*\(\s*)?'?[A-Za-z_][^'\[\]()]*'?\s*\)?\s*,", re.I | re.S)
    return [res(rule, [m['id']], m['evidence'], f"[{m['name']}] filters a whole table inside CALCULATE") for m in ctx.measures if pat.search(dax_code(m.get('expression')))]


def h_calculated_columns_present(ctx, rule):
    cs = ctx.core['calculated_columns']
    return [res(rule, [c['id'] for c in cs], [e for c in cs for e in c['evidence']], f"{len(cs)} calculated column(s): " + ', '.join(f"{c['table']}[{c['name']}]" for c in cs))] if cs else []


def h_no_marked_date_table(ctx, rule):
    marked = [t for t in ctx.core['tables'] if str(t.get('data_category') or '').lower() == 'time']
    uses_ti = any(re.search(r'\b(DATESYTD|TOTALYTD|SAMEPERIODLASTYEAR|DATEADD|DATESINPERIOD|PREVIOUSMONTH|PARALLELPERIOD|DATESMTD|DATESQTD)\s*\(', m.get('expression') or '', re.I) for m in ctx.measures)
    if marked or not ctx.core['tables']:
        return []
    cols = {c['id']: c for c in ctx.core['columns']}
    date_keys = [r for r in ctx.core['relationships'] if any(str((cols.get(r.get(k)) or {}).get('data_type') or '').lower() in ('datetime', 'date') for k in ('from_column_id', 'to_column_id'))]
    if not uses_ti and not date_keys:
        return []  # a period-grain model with no date relationship and no time intelligence has nothing for a date table to do
    return [res(rule, [], [e for t in ctx.core['tables'][:1] for e in t['evidence']], 'no table has dataCategory Time' + ('; time-intelligence functions are in use' if uses_ti else '')
                + (f'; {len(date_keys)} relationship(s) join on a date column' if date_keys else ''))]


def h_auto_date_time(ctx, rule):
    out = []
    for m in ctx.core['models']:
        v = (m.get('annotations') or {}).get('__PBI_TimeIntelligenceEnabled')
        if str(v).strip() in ('1', 'true', 'True'):
            out.append(res(rule, [m['id']], m['evidence'], 'auto date/time is enabled for the model'))
    return out


def h_summarised_key_column(ctx, rule):
    out = []
    for c in ctx.core['columns']:
        sb = str(c.get('summarize_by') or 'default').lower()
        numeric = str(c.get('data_type') or '').lower() in ('int64', 'decimal', 'double', 'int', 'whole number', 'decimal number')
        if numeric and sb not in ('none',) and not c.get('is_hidden') and (c['id'] in ctx.fk_col_ids or KEY_NAME.search(c['name'] or '')):
            out.append(res(rule, [c['id']], c['evidence'], f"{c['table']}[{c['name']}] summarises by {sb if sb != 'default' else 'default (sum)'}"))
    return out


def h_visible_foreign_key(ctx, rule):
    return [res(rule, [c['id']], c['evidence'], f"{c['table']}[{c['name']}] is a relationship key and is visible") for cid in ctx.fk_col_ids if (c := ctx.cols.get(cid)) and not c.get('is_hidden')]


def h_user_columns_without_rls(ctx, rule):
    if ctx.core['roles']:
        return []
    cs = [c for c in ctx.core['columns'] if USER_COL.search(c['name'] or '')]
    return [res(rule, [c['id'] for c in cs], [e for c in cs for e in c['evidence']], 'user-identifying columns present and no RLS role defined: ' + ', '.join(f"{c['table']}[{c['name']}]" for c in cs))] if cs else []


def h_missing_sort_by(ctx, rule):
    out = []
    for c in ctx.core['columns']:
        if str(c.get('data_type') or '').lower() == 'string' and MONTHISH.search(c['name'] or '') and not c.get('sort_by_column'):
            siblings = [s for s in ctx.core['columns'] if s['table_id'] == c['table_id'] and s['id'] != c['id'] and re.search(re.escape(c['name'].split()[0]) + r'.*(no|num|number|key|ordinal|sort)', s['name'], re.I)]
            if siblings:
                out.append(res(rule, [c['id'], siblings[0]['id']], c['evidence'], f"{c['table']}[{c['name']}] has no sort-by column; {siblings[0]['name']} looks like its ordinal"))
    return out


def h_mixed_storage_modes(ctx, rule):
    modes = defaultdict(list)
    for p in ctx.core['partitions']:
        modes[str(p.get('mode') or 'unknown').lower()].append(p)
    modes.pop('unknown', None)
    if len(modes) > 1:
        return [res(rule, [p['id'] for ps in modes.values() for p in ps], [e for ps in modes.values() for p in ps for e in p['evidence']], 'storage modes in use: ' + ', '.join(f"{k} ({len(v)})" for k, v in modes.items()))]
    return []


def h_high_cardinality_column(ctx, rule):
    out = []
    for c in ctx.core['columns']:
        card = (c.get('statistics') or {}).get('cardinality')
        if isinstance(card, (int, float)) and card >= 1_000_000:
            out.append(res(rule, [c['id']], c['evidence'], f"{c['table']}[{c['name']}] cardinality {int(card):,}", {'cardinality': card}))
    return out


def h_calculated_column_on_fact(ctx, rule):
    return [res(rule, [c['id']], c['evidence'], f"{c['table']}[{c['name']}] is calculated on a fact-role table") for c in ctx.core['calculated_columns'] if ctx.role(c['table_id']) == 'fact']


def h_bidirectional_high_cardinality(ctx, rule):
    out = []
    for r in ctx.rels:
        if str(r.get('cross_filtering_behavior') or '').lower() not in ('bothdirections', 'both', 'bidirectional'):
            continue
        for cid in (r.get('from_column_id'), r.get('to_column_id')):
            card = ((ctx.cols.get(cid) or {}).get('statistics') or {}).get('cardinality')
            if isinstance(card, (int, float)) and card >= 100_000:
                out.append(res(rule, [r['id'], cid], r['evidence'], f"bidirectional relationship on a column with cardinality {int(card):,}"))
    return out


def h_query_feature(ctx, rule):
    feat = rule['feature']
    return [res(rule, [q['id'], q.get('destination_table_id')], q['evidence'], f"query {q['name']} uses {feat.replace('_', ' ')}") for q in ctx.queries if feat in (q.get('features') or [])]


def h_query_feature_any(ctx, rule):
    feats = set(rule['features'])
    return [res(rule, [q['id'], q.get('destination_table_id')], q['evidence'], f"query {q['name']} uses " + ', '.join(sorted(feats & set(q.get('features') or []))).replace('_', ' '))
            for q in ctx.queries if feats & set(q.get('features') or [])]


def h_distinct_on_dimension(ctx, rule):
    return [res(rule, [q['id'], q.get('destination_table_id')], q['evidence'], f"query {q['name']} de-duplicates a {ctx.role(q.get('destination_table_id'))}-role table")
            for q in ctx.queries if 'table_distinct' in (q.get('features') or []) and ctx.role(q.get('destination_table_id')) in ('dimension', 'snowflake_or_mixed')]


def h_literal_connection(ctx, rule):
    out = []
    for s in ctx.core['sources']:
        fa = s.get('first_argument')
        if fa and fa.startswith('"') and s.get('connector', '').split('.')[0] in ('Sql', 'Odbc', 'OleDb', 'Oracle', 'PostgreSQL', 'MySql', 'Snowflake', 'Databricks', 'AnalysisServices'):
            out.append(res(rule, [s['id'], *s.get('used_by_query_ids', [])], s['evidence'], f"{s['connector']} is called with a server name written into the query, not a parameter"))
    return out


def h_capture_drift(ctx, rule):
    out = []
    for d in ctx.core.get('diagnostics', []):
        if d.get('objects') and 'capture' in (d.get('file') or ''):
            out.append(res(rule, [], [{'file': d['file']}], d['issue'] + ': ' + ', '.join(d['objects'])))
    return out


def h_table_missing_description(ctx, rule):
    return [res(rule, [t['id']], t['evidence'], f"table {t['name']} has no description") for t in ctx.core['tables'] if not t.get('description') and not t.get('is_calculation_group')]


def h_measure_missing_description(ctx, rule):
    return [res(rule, [m['id']], m['evidence'], f"[{m['name']}] has no description") for m in ctx.measures if not m.get('description')]


def h_measure_missing_format(ctx, rule):
    return [res(rule, [m['id']], m['evidence'], f"[{m['name']}] has no format string") for m in ctx.measures if not m.get('format_string')]


def h_table_naming_consistency(ctx, rule):
    conv = defaultdict(list)
    for t in ctx.core['tables']:
        if t.get('is_calculation_group'):
            continue
        n = t['name']
        if re.match(r'^(Dim|Fact|Bridge)[A-Z]', n):
            conv['PascalPrefix'].append(t)
        elif re.match(r'^[a-z][a-z0-9]{0,9}_', n):
            conv['snake_prefix'].append(t)
        elif ' ' in n:
            conv['spaced'].append(t)
        else:
            conv['plain'].append(t)
    holders = {m['table_id'] for m in ctx.measures}
    for k in list(conv):  # a table that exists only to hold measures is named for people, not for the convention
        conv[k] = [t for t in conv[k] if not (t['id'] in holders and sum(1 for c in ctx.core['columns'] if c['table_id'] == t['id']) <= 1)]
        if not conv[k]:
            del conv[k]
    if len(conv) <= 1:
        return []
    dominant = max(conv, key=lambda k: len(conv[k]))
    others = [t for k, ts in conv.items() if k != dominant for t in ts]
    return [res(rule, [t['id'] for t in others], [e for t in others for e in t['evidence']], f"dominant convention {dominant} ({len(conv[dominant])} tables); breaking it: " + ', '.join(t['name'] for t in others))]


def h_measure_folder_consistency(ctx, rule):
    if not ctx.measures:
        return []
    with_f = [m for m in ctx.measures if m.get('display_folder')]
    without = [m for m in ctx.measures if not m.get('display_folder') and not m.get('is_hidden')]
    if with_f and without and len(with_f) / len(ctx.measures) >= 0.4:
        return [res(rule, [m['id'] for m in without], [e for m in without for e in m['evidence']], f"{len(with_f)} measures in folders, {len(without)} not: " + ', '.join(f"[{m['name']}]" for m in without))]
    return []


def h_visible_technical_column(ctx, rule):
    return [res(rule, [c['id']], c['evidence'], f"{c['table']}[{c['name']}] looks technical and is visible") for c in ctx.core['columns']
            if not c.get('is_hidden') and KEY_NAME.search(c['name'] or '') and ctx.role(c['table_id']) in ('dimension', 'snowflake_or_mixed') and c['id'] not in ctx.fk_col_ids]


def h_similar_measure_names(ctx, rule):
    out = []
    names = {m['name']: m for m in ctx.measures}
    for n, m in names.items():
        base = re.sub(r'\s*(copy|\d+|new|old|v\d+|\(\d+\)|test|tmp|temp)$', '', n, flags=re.I).strip()
        if base and base != n and base in names:
            out.append(res(rule, [m['id'], names[base]['id']], m['evidence'] + names[base]['evidence'], f"[{n}] looks like a variant of [{base}]"))
    return out


def _page_name(ctx, v):
    p = ctx.pages.get(v.get('page_id')) or {}
    return p.get('display_name') or v.get('page')


def h_visual_type_in(ctx, rule):
    return [res(rule, [v['id']], v['evidence'], f"{_page_name(ctx, v)} / {v.get('label') or v['name']} is a {v['visual_type']}") for v in ctx.visuals if v.get('visual_type') in rule['types']]


def h_axis_not_zero(ctx, rule):
    out = []
    for v in ctx.visuals:
        start = (v.get('formatting') or {}).get('value_axis_start')
        if isinstance(start, (int, float)) and start != 0:
            sev = 'high' if 'bar' in (v.get('visual_type') or '').lower() or 'column' in (v.get('visual_type') or '').lower() else rule['default_severity']
            out.append(res(rule, [v['id']], v['evidence'], f"{_page_name(ctx, v)} / {v.get('label') or v['name']} ({v['visual_type']}) value axis starts at {start}", {'severity': sev}))
    return out


def h_background_or_border(ctx, rule):
    return [res(rule, [v['id']], v['evidence'], f"{_page_name(ctx, v)} / {v.get('label') or v['name']} has " + ' and '.join(k for k, on in (('background', (v.get('formatting') or {}).get('background_shown')), ('border', (v.get('formatting') or {}).get('border_shown'))) if on))
            for v in ctx.visuals if (v.get('formatting') or {}).get('background_shown') or (v.get('formatting') or {}).get('border_shown')]


def h_missing_title(ctx, rule):
    return [res(rule, [v['id']], v['evidence'], f"{_page_name(ctx, v)} / {v.get('label') or v['name']} ({v['visual_type']}) has no explicit title")
            for v in ctx.visuals if v.get('visual_type') not in DECORATIVE | {'card', 'cardVisual', 'kpi'} and not (v.get('formatting') or {}).get('title_text')]


def h_overlapping_visuals(ctx, rule):
    out = []
    by_page = defaultdict(list)
    for v in ctx.visuals:
        pos = v.get('position') or {}
        if all(isinstance(pos.get(k), (int, float)) for k in ('x', 'y', 'width', 'height')) and not v.get('is_group'):
            by_page[v.get('page_id')].append(v)
    for vs in by_page.values():
        for i in range(len(vs)):
            for j in range(i + 1, len(vs)):
                a, b = vs[i]['position'], vs[j]['position']
                ox = min(a['x'] + a['width'], b['x'] + b['width']) - max(a['x'], b['x'])
                oy = min(a['y'] + a['height'], b['y'] + b['height']) - max(a['y'], b['y'])
                if ox > 0 and oy > 0:
                    out.append(res(rule, [vs[i]['id'], vs[j]['id']], vs[i]['evidence'] + vs[j]['evidence'], f"{_page_name(ctx, vs[i])}: {vs[i]['name']} and {vs[j]['name']} overlap by {ox:.0f}x{oy:.0f}px"))
    return out


def h_explicit_colours(ctx, rule):
    return [res(rule, [v['id']], v['evidence'], f"{_page_name(ctx, v)} / {v.get('label') or v['name']} sets explicit colours: " + ', '.join(str(c['colour']) for c in (v.get('formatting') or {}).get('explicit_colours', [])))
            for v in ctx.visuals if (v.get('formatting') or {}).get('explicit_colours')]


def h_missing_alt_text(ctx, rule):
    return [res(rule, [v['id']], v['evidence'], f"{_page_name(ctx, v)} / {v.get('label') or v['name']} ({v['visual_type']}) has no alt text")
            for v in ctx.visuals if v.get('visual_type') not in DECORATIVE and not (v.get('formatting') or {}).get('alt_text')]


def h_unresolved_binding(ctx, rule):
    return [res(rule, [b['id'], b.get('visual_id')], b['evidence'], f"{b.get('page')} / {b.get('visual')} binds {b.get('entity')}.{b.get('property') or b.get('hierarchy')} ({b.get('kind')}) which is not in the model")
            for b in ctx.core['report_bindings'] if b.get('resolution') == 'UNRESOLVED']


def h_visuals_per_page(ctx, rule):
    out = []
    for pid, p in ctx.pages.items():
        n = sum(1 for v in ctx.visuals if v.get('page_id') == pid and v.get('visual_type') not in DECORATIVE and not v.get('is_group'))
        if n > rule['threshold']:
            out.append(res(rule, [pid], p['evidence'], f"{p.get('display_name')} has {n} data visuals"))
    return out


def h_slicers_per_page(ctx, rule):
    out = []
    for pid, p in ctx.pages.items():
        n = sum(1 for v in ctx.visuals if v.get('page_id') == pid and 'slicer' in (v.get('visual_type') or '').lower())
        if n > rule['threshold']:
            out.append(res(rule, [pid], p['evidence'], f"{p.get('display_name')} has {n} slicers"))
    return out


def h_theme_contrast(ctx, rule):
    out = []
    for t in ctx.core['report_themes']:
        c = contrast(t.get('foreground'), t.get('background'))
        if c is not None and c < 4.5:
            out.append(res(rule, [t['id']], t['evidence'], f"theme {t.get('name')} foreground/background contrast {c}:1"))
    return out


def h_small_font(ctx, rule):
    out = []
    thr = rule['threshold']
    for v in ctx.visuals:
        small = [f for f in (v.get('formatting') or {}).get('font_sizes', []) if f < thr]
        if small:
            out.append(res(rule, [v['id']], v['evidence'], f"{_page_name(ctx, v)} / {v.get('label') or v['name']} uses font size {min(small)}"))
    for t in ctx.core['report_themes']:
        for cls, spec in (t.get('text_classes') or {}).items():
            fs = (spec or {}).get('fontSize')
            if isinstance(fs, (int, float)) and fs < thr:
                out.append(res(rule, [t['id']], t['evidence'], f"theme text class {cls} is {fs}pt"))
    return out


# ---- silent risks: what the reader is not shown
AGG_FUNCTION = {0: 'Sum', 1: 'Average', 2: 'Distinct count', 3: 'Min', 4: 'Max', 5: 'Count', 6: 'Median', 7: 'Standard deviation', 8: 'Variance'}
CORE_VISUALS = {'barChart', 'clusteredBarChart', 'hundredPercentStackedBarChart', 'columnChart', 'clusteredColumnChart', 'hundredPercentStackedColumnChart', 'lineChart', 'areaChart',
                'stackedAreaChart', 'hundredPercentStackedAreaChart', 'lineStackedColumnComboChart', 'lineClusteredColumnComboChart', 'ribbonChart', 'waterfallChart', 'funnel',
                'scatterChart', 'pieChart', 'donutChart', 'treemap', 'map', 'filledMap', 'shapeMap', 'azureMap', 'gauge', 'card', 'cardVisual', 'multiRowCard', 'kpi', 'slicer',
                'advancedSlicerVisual', 'listSlicer', 'textSlicer', 'tableEx', 'pivotTable', 'matrix', 'decompositionTreeVisual', 'keyDriversVisual', 'qnaVisual', 'scriptVisual',
                'pythonVisual', 'aiNarratives', 'rdlVisual', 'textbox', 'image', 'shape', 'basicShape', 'actionButton', 'bookmarkNavigator', 'pageNavigator', 'group'}


def _field_label(fr):
    fr = fr or {}
    ent, prop = fr.get('entity'), fr.get('property') or fr.get('level') or fr.get('hierarchy')
    return f'{ent}[{prop}]' if ent and prop else (ent or prop or 'a field')


def h_hidden_filter_literal(ctx, rule):
    """A filter the reader cannot see or cannot change, holding a hard-coded value. The value is not echoed: it can be client data."""
    out = []
    for f in ctx.core.get('report_filters') or []:
        n = f.get('literal_count') or 0
        if n and (f.get('hidden') or f.get('locked')):
            state = ' and '.join(s for s, on in (('hidden', f.get('hidden')), ('locked', f.get('locked'))) if on)
            kinds = ', '.join(k for k in f.get('literal_kinds') or [] if k != 'null') or 'value'
            where = '' if f['level'] == 'report' else f" on {f['owner']}"
            out.append(res(rule, [f['id'], f.get('resolved_object_id')], f['evidence'],
                           f"{f['level']} filter{where} on {_field_label(f.get('field'))} is {state} in view mode and holds {n} hard-coded {kinds} value(s). The reader cannot "
                           + ('see it' if f.get('hidden') else 'change it')))
    return out


def h_bookmark_filters(ctx, rule):
    out = []
    for b in ctx.core.get('report_bookmarks') or []:
        fl = b.get('filters') or []
        label = b.get('display_name') or b.get('name')
        missing = sorted({_field_label(f.get('field')) for f in fl if f.get('resolution') == 'UNRESOLVED'})
        if missing:
            out.append(res(rule, [b['id']], b['evidence'], f'bookmark "{label}" restores a filter on {", ".join(missing)}, which the model does not have. The bookmark is stale',
                           {'result_type': 'OBSERVED', 'severity': 'review'}))
        live = [f for f in fl if (f.get('literal_count') or 0) and f.get('resolution') != 'UNRESOLVED']
        if live and not b.get('suppress_data'):
            n = sum(f['literal_count'] for f in live)
            fields = sorted({_field_label(f.get('field')) for f in live})
            out.append(res(rule, [b['id'], *sorted({f['resolved_object_id'] for f in live if f.get('resolved_object_id')})], b['evidence'],
                           f'bookmark "{label}" reapplies {n} hard-coded filter value(s) on {", ".join(fields)} when selected, replacing the reader\'s own selection'))
    return out


def h_rls_workspace_bypass(ctx, rule):
    roles = ctx.core.get('roles') or []
    if not roles:
        return []
    ids, evidence = [r['id'] for r in roles], list(roles[0].get('evidence') or [])
    acc = ctx.core.get('workspace_access') or []
    if not acc:
        return [res(rule, ids, evidence, f"{len(roles)} security role(s) defined ({', '.join(r['name'] for r in roles[:4])}). Workspace access was not supplied, so who is "
                    'exempt from them is unknown. Anyone holding Admin, Member or Contributor in the workspace sees every row')]
    by, viewers = defaultdict(int), 0
    for a in acc:
        if str(a.get('role', '')).lower() in ('admin', 'member', 'contributor'):
            by[a.get('principal_type') or 'unknown'] += a.get('count') or 0
        elif str(a.get('role', '')).lower() == 'viewer':
            viewers += a.get('count') or 0
    total = sum(by.values())
    if not total:
        return []
    groups = by.get('group', 0)
    split = ', '.join(f"{n} to {t.replace('_', ' ')}s" for t, n in sorted(by.items()))
    people = ('A group can hold any number of people, so how many people are exempt is not known' if groups
              else 'A person can hold more than one assignment, so this is an upper bound on people')
    return [res(rule, ids + [a['id'] for a in acc], evidence + [e for a in acc for e in a.get('evidence', [])][:1],
                f"{total} workspace role assignment(s) at Admin, Member or Contributor ({split}) are exempt from the {len(roles)} security role(s). {people}. "
                f"{viewers} assignment(s) at Viewer. Developers and deployment identities are expected here; report readers are not. "
                'The counts are as supplied: confirm they are for the workspace that hosts this semantic model',
                {'result_type': 'OBSERVED', 'assignments': total, 'group_assignments': groups})]


def h_implicit_measure(ctx, rule):
    vis = {v['id']: v for v in ctx.visuals}
    by = defaultdict(list)
    for b in ctx.core.get('report_bindings') or []:
        if b.get('kind') == 'aggregation' and b.get('aggregated_kind') == 'column':
            by[b.get('visual_id')].append(b)
    out = []
    for vid, bs in by.items():
        v = vis.get(vid) or {}
        what = ', '.join(sorted({f"{AGG_FUNCTION.get(b.get('function'), 'aggregate')} of {b.get('entity')}[{b.get('property')}]" for b in bs}))
        out.append(res(rule, [vid, *sorted({b['resolved_object_id'] for b in bs if b.get('resolved_object_id')})], v.get('evidence') or bs[0].get('evidence') or [],
                       f"{_page_name(ctx, v)} / {v.get('label') or v.get('name')} shows {what} with no measure behind it"))
    return out


def h_report_level_measure(ctx, rule):
    reports = {r['id']: r for r in ctx.core.get('reports') or []}
    squash = lambda e: re.sub(r'\s+', '', str(e or '')).lower()
    by_expr, by_name = {}, {}
    for m in ctx.measures:
        by_expr.setdefault(squash(m.get('expression')), m)
        by_name.setdefault(str(m.get('name')).lower(), m)
    out = []
    for m in ctx.core.get('report_measures') or []:
        twin, namesake = by_expr.get(squash(m.get('expression'))), by_name.get(str(m.get('name')).lower())
        note = ''
        if twin and m.get('expression'):
            note = f". Its expression is the same as the model measure [{twin['name']}]: a duplicate to remove, not a competing definition"
        elif namesake:
            note = f". The model has a measure of the same name with a different expression: one name, two definitions"
        out.append(res(rule, [m['id'], *([twin['id']] if twin and m.get('expression') else [])], m['evidence'],
                       f"[{m.get('name')}] is defined in the report {(reports.get(m.get('report_id')) or {}).get('name')} on {m.get('entity')}, outside the model{note}"))
    return out


def h_custom_visual(ctx, rule):
    out = []
    for rep in ctx.core.get('reports') or []:
        mine = [v for v in ctx.visuals if v.get('report_id') == rep['id'] and v.get('visual_type')]
        declared = set(rep.get('custom_visuals_declared') or [])
        for t in sorted(declared):
            used = [v for v in mine if v['visual_type'] == t]
            out.append(res(rule, [rep['id'], *[v['id'] for v in used]], rep.get('evidence') or [], f"custom visual {t} is declared in {rep.get('name')} and used by {len(used)} visual(s)"))
        for t in sorted({v['visual_type'] for v in mine} - declared - CORE_VISUALS):
            if re.search(r'[0-9A-Fa-f]{12,}$', t):
                used = [v for v in mine if v['visual_type'] == t]
                out.append(res(rule, [rep['id'], *[v['id'] for v in used]], used[0].get('evidence') or [], f"{t} is used by {len(used)} visual(s) in {rep.get('name')} and is not a core visual type",
                               {'result_type': 'CANDIDATE'}))
    return out


def h_local_file_source(ctx, rule):
    """A file read from a drive letter or a network share. The core holds the kind of path and a short hash, never the path."""
    qn = {q['id']: q['name'] for q in ctx.queries}
    out = []
    for s in ctx.core.get('sources') or []:
        fa = s.get('first_argument') or ''
        if s.get('connector', '').split('.')[0] not in ('File', 'Folder') or not fa.startswith('"'):
            continue
        if fa.startswith('"<drive-letter path'):
            kind, extra = 'a drive-letter path', {}
        elif fa.startswith('"<network share'):
            kind, extra = 'a network share', {'severity': 'info'}
        else:
            continue
        used = ', '.join(qn.get(q, q) for q in s.get('used_by_query_ids', [])[:4])
        out.append(res(rule, [s['id'], *s.get('used_by_query_ids', [])], s['evidence'], f"{s['connector']} reads {kind} in {used or 'a query'}", extra))
    return out


# ---- found by reading a real model
def h_unsecured_table_from_secured(ctx, rule):
    """A calculated table is filled at refresh, without the reader's role. If it is built from tables a row filter
    restricts, and no row filter is on it or reaches it, it shows every reader what those filters were meant to restrict."""
    reach = security_reach(ctx.core)
    if not reach:
        return []
    tables = {t['id']: t for t in ctx.core['tables']}
    col_table = {c['id']: c['table_id'] for c in ctx.core['columns']}
    out = []
    for ct in ctx.core.get('calculated_tables') or []:
        if ct['table_id'] in reach:
            continue
        srcs = set(ct.get('table_dependencies') or []) | {col_table.get(c) for c in ct.get('column_dependencies') or []}
        hit = sorted(s for s in srcs if s in reach and s in tables)
        if hit:
            names = ', '.join(tables[s]['name'] for s in hit)
            out.append(res(rule, [ct['table_id'], *hit], ct['evidence'],
                           f"{ct['table']} is a calculated table that no row filter is on or reaches, built from {names}, which {'is' if len(hit) == 1 else 'are'} restricted. "
                           'Every reader in the role can list its rows'))
    return out


def h_volatile_outside_measure(ctx, rule):
    """TODAY() or NOW() in a calculated table or column is fixed at refresh, so the same source gives different results on different days."""
    out = []
    for ct in ctx.core.get('calculated_tables') or []:
        if ct.get('volatile_functions'):
            out.append(res(rule, [ct['table_id']], ct['evidence'], f"calculated table {ct['table']} uses {', '.join(ct['volatile_functions'])}: its rows depend on the day it was refreshed"))
    for c in ctx.core.get('calculated_columns') or []:
        if c.get('volatile_functions'):
            out.append(res(rule, [c['id']], c['evidence'], f"calculated column {c['table']}[{c['name']}] uses {', '.join(c['volatile_functions'])}: its values depend on the day it was refreshed"))
    for r in ctx.core.get('roles') or []:
        tps = [tp for tp in r.get('table_permissions') or [] if tp.get('volatile_functions')]
        if tps:
            fns = sorted({f for tp in tps for f in tp['volatile_functions']})
            out.append(res(rule, [r['id']], r['evidence'], f"role {r['name']} uses {', '.join(fns)} in {len(tps)} table filter(s): access is decided on the query day, in UTC",
                           {'severity': 'info', 'result_type': 'CANDIDATE'}))
    return out


def h_deprecated_with_dependants(ctx, rule):
    """An object labelled deprecated, legacy or obsolete that other objects are still built on."""
    label = re.compile(r'\b(deprecated|legacy|obsolete|retired|do not use|to be removed|superseded)\b', re.I)
    refs, _ = build_references(ctx.core)
    col_ids = defaultdict(list)
    for c in ctx.core['columns']:
        col_ids[c['table_id']].append(c['id'])
    out = []

    def dependants(ids):
        by = defaultdict(set)
        for i in ids:
            for r in refs.get(i, []):
                if r['kind'] in ('calculated_table', 'calculated_column', 'measure', 'calculation_item', 'role') and r['by'] not in ids and r.get('via') != 'rls_filter':
                    by[r['kind']].add(r['name'])
        return by

    for t in ctx.core['tables']:
        if label.search(str(t.get('description') or '')) or label.search(t['name']):
            by = dependants([t['id'], *col_ids[t['id']]])
            if by:
                what = '; '.join(f"{len(v)} {k.replace('_', ' ')}(s): {', '.join(sorted(v)[:3])}{' and more' if len(v) > 3 else ''}" for k, v in sorted(by.items()))
                out.append(res(rule, [t['id']], t['evidence'], f"{t['name']} is labelled {label.search(str(t.get('description') or '') + ' ' + t['name']).group(1).lower()} and is still used by {what}"))
    for m in ctx.measures:
        if label.search(str(m.get('description') or '')):
            by = dependants([m['id']])
            if by:
                what = '; '.join(f"{len(v)} {k.replace('_', ' ')}(s)" for k, v in sorted(by.items()))
                out.append(res(rule, [m['id']], m['evidence'], f"[{m['name']}] is labelled {label.search(m['description']).group(1).lower()} and is still used by {what}"))
    return out


HANDLERS = {k[2:]: v for k, v in globals().items() if k.startswith('h_')}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('evidence_core')
    ap.add_argument('rules_dir')
    ap.add_argument('output')
    ap.add_argument('--families', help='comma-separated subset, e.g. REL,DAX')
    args = ap.parse_args()
    core = json.loads(Path(args.evidence_core).read_text(encoding='utf-8'))
    ctx = Ctx(core)
    want = set(args.families.split(',')) if args.families else None
    results, rules_run, skipped = [], [], []
    for f in sorted(Path(args.rules_dir).glob('*.json')):
        fam = json.loads(f.read_text(encoding='utf-8'))
        if want and fam['family'] not in want:
            continue
        for rule in fam['rules']:
            rule = {**rule, 'family': fam['family'], 'tier': rule.get('tier', fam['tier'])}
            h = HANDLERS.get(rule['handler'])
            if not h:
                skipped.append({'rule_id': rule['id'], 'reason': 'no handler'})
                continue
            try:
                out = h(ctx, rule)
            except Exception as e:  # a rule must never take the run down
                skipped.append({'rule_id': rule['id'], 'reason': f'{type(e).__name__}: {e}'})
                continue
            rules_run.append({'rule_id': rule['id'], 'family': fam['family'], 'tier': rule['tier'], 'results': len(out)})
            results.extend(out)
    for i, r in enumerate(results, 1):
        r['result_id'] = f"{r['rule_id']}-{i:02d}"
    by_tier = defaultdict(int)
    for r in results:
        by_tier[str(r.get('tier'))] += 1
    payload = {'checker_version': '2.0.0', 'core_version': core.get('core_version'), 'rules_run': rules_run, 'skipped': skipped, 'results': results,
               'summary': {'results': len(results), 'by_tier': dict(by_tier), 'candidates': sum(1 for r in results if r['result_type'] == 'CANDIDATE'),
                           'observed': sum(1 for r in results if r['result_type'] == 'OBSERVED')},
               'note': 'CANDIDATE and OBSERVED only. PASS/FAIL requires runtime evidence and is assigned in findings, not here.'}
    Path(args.output).write_text(json.dumps(payload, indent=2), encoding='utf-8')
    print(json.dumps({'output': args.output, **payload['summary'], 'skipped': len(skipped)}))


if __name__ == '__main__':
    main()
