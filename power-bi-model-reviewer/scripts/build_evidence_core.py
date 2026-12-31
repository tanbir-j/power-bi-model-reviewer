#!/usr/bin/env python3
"""Build the evidence core from a prepared (READY) review pack, optionally merged with a capture pack
and external tool exports.

    build_evidence_core.py <pack> <core.json> [--capture <dir>] [--import <tool>=<file> ...]

Adapters and what they declare:
  tmdl           definition folders (model, database, tables, relationships, roles, expressions, cultures)
  tmsl           .bim / .tmsl JSON models
  pbir           report definition folders (v2 and legacy report.json)
  m-text         loose .m / .pq files
  capture-pack   CSV outputs of scripts/capture-pack/*.dax (INFO / INFO.VIEW queries and tests)
  external       tool exports registered with provenance, not interpreted here

Every record carries an id, an evidence basis and at least one evidence reference.
"""
from __future__ import annotations
import argparse, csv, hashlib, io, json, re, sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tmdl_parser import parse_tmdl, qualified_ref, walk  # noqa: E402
from pbir_adapter import parse_pbir  # noqa: E402

CORE_VERSION = '2.0.0'
BUILDER_VERSION = '2.0.0'

CONNECTOR_NAMESPACES = {
    'Sql', 'Odbc', 'OleDb', 'Excel', 'Csv', 'Web', 'SharePoint', 'OData', 'Oracle', 'PostgreSQL', 'MySql', 'Snowflake',
    'Databricks', 'AzureStorage', 'Lakehouse', 'Fabric', 'Salesforce', 'Dynamics', 'CommonDataService', 'Json', 'Xml',
    'Folder', 'File', 'Access', 'Teradata', 'AnalysisServices', 'GoogleBigQuery', 'AmazonRedshift', 'PowerPlatform',
    'PowerBI', 'Dataflows', 'AzureDataExplorer', 'Kusto', 'Sap', 'SapHana', 'SapBusinessWarehouse', 'Hdfs', 'AdoDotNet',
    'ActiveDirectory', 'Exchange', 'Informix', 'Db2', 'Sybase', 'Spark', 'AzureDataLake', 'DataLake', 'Warehouse',
    'Value',
}
CONNECTOR_CALL = re.compile(r'\b([A-Z][A-Za-z0-9]*)\.([A-Z][A-Za-z0-9]*)\s*\(')
QUERY_FEATURES = [
    ('native_query', re.compile(r'\bValue\.NativeQuery\s*\(|\[Query\s*=\s*"', re.I)),
    ('table_buffer', re.compile(r'\bTable\.Buffer\s*\(')),
    ('remove_errors', re.compile(r'\bTable\.RemoveRowsWithErrors\s*\(')),
    ('replace_errors', re.compile(r'\bTable\.ReplaceErrorValues\s*\(')),
    ('try_otherwise', re.compile(r'\btry\b.*\botherwise\b', re.S)),
    ('table_distinct', re.compile(r'\bTable\.Distinct\s*\(')),
    ('hardcoded_date', re.compile(r'#date(?:time)?\s*\(\s*\d{4}\s*,')),
    ('custom_function', re.compile(r'\(\s*[A-Za-z_][A-Za-z0-9_]*\s+as\s+\w+\s*\)\s*=>|\bas\s+function\b')),
    ('merge', re.compile(r'\bTable\.(?:NestedJoin|Join)\s*\(')),
    ('group_by', re.compile(r'\bTable\.Group\s*\(')),
    ('type_change', re.compile(r'\bTable\.TransformColumnTypes\s*\(')),
    ('filter_rows', re.compile(r'\bTable\.SelectRows\s*\(')),
    ('added_custom_column', re.compile(r'\bTable\.AddColumn\s*\(')),
    ('literal_server', re.compile(r'(?:Sql|Odbc|OleDb|Oracle|PostgreSQL|MySql)\.\w+\s*\(\s*"[^"]+"')),
]
MEASURE_REF = re.compile(r"(?:(?:'([^']+)'|([A-Za-z_][A-Za-z0-9_]*))\s*)?\[([^\]]+)\]")


def _s(v):
    """A TMDL property that is text by definition. The parser reads a bare 0 as a number; a format string of 0 is still a string."""
    return None if v is None or isinstance(v, bool) else str(v)


DAX_RESERVED = {'not', 'in', 'and', 'or', 'return', 'var', 'define', 'evaluate', 'measure', 'column', 'table', 'order', 'by', 'asc', 'desc', 'start', 'at', 'true', 'false'}
VOLATILE = re.compile(r'\b(TODAY|NOW|UTCNOW|UTCTODAY|RAND|RANDBETWEEN)\s*\(', re.I)


def source_display(s):
    """How a source is named in anything a person reads outside code/: the connector and the kind of argument,
    never the address. The address itself is in the code companion."""
    arg, conn = str(s.get('first_argument') or ''), s.get('connector') or 'source'
    if s.get('argument_is_parameter'):
        what = f'parameter {arg}'
    elif arg.startswith('<'):
        what = 'the contents of another source'
    elif arg.startswith('"<'):
        what = arg.strip('"<>')  # already a placeholder, such as a kind of path and a short hash
    elif arg.startswith('"'):
        what = 'a fixed address written in the query'
    else:
        what = 'an expression' if arg else ''
    return f'{conn} ({what})' if what else conn


def security_reach(core):
    """Which tables a row filter reaches, from the definition alone.

    A row filter on a table also filters every table it can reach through active relationships: always from the
    'to' end to the 'from' end, and the other way only where the relationship applies the security filter in both
    directions. Returns {table_id: {'direct': [role names], 'via': [ids of the filtered tables that reach it]}}.
    Tables missing from the result are read in full by every member of every role. DERIVED: it says what the
    relationships allow, not what a test as a member of the role would show.
    """
    direct = {}
    for r in core.get('roles') or []:
        for tp in r.get('table_permissions') or []:
            if tp.get('filter_expression') and tp.get('table_id'):
                direct.setdefault(tp['table_id'], set()).add(r['name'])
    nxt = {}
    for r in core.get('relationships') or []:
        if r.get('resolution') != 'RESOLVED' or r.get('is_active') is False:
            continue
        a, b = r.get('from_table_id'), r.get('to_table_id')
        nxt.setdefault(b, set()).add(a)
        one_to_one = str(r.get('from_cardinality')).lower() == 'one' and str(r.get('to_cardinality')).lower() == 'one'
        if one_to_one or str(r.get('security_filtering_behavior') or '').lower().startswith('both'):
            nxt.setdefault(a, set()).add(b)
    out = {t: {'direct': sorted(roles), 'via': []} for t, roles in direct.items()}
    for origin in sorted(direct):
        seen, stack = {origin}, [origin]
        while stack:
            for y in nxt.get(stack.pop(), ()):
                if y not in seen:
                    seen.add(y)
                    stack.append(y)
                    out.setdefault(y, {'direct': [], 'via': []})['via'].append(origin)
    return out


def dax_code(expr):
    """DAX with comments and string literals blanked out, so a slash in a comment is not a division and a
    bracket in a string is not a reference. Lengths and line breaks are kept, so offsets still line up."""
    s, out, i, n = expr or '', [], 0, len(expr or '')
    while i < n:
        c, nx = s[i], s[i + 1] if i + 1 < n else ''
        if c == '"':
            j = i + 1
            while j < n:
                if s[j] == '"':
                    if j + 1 < n and s[j + 1] == '"':
                        j += 2
                        continue
                    break
                j += 1
            out.append('"' + ' ' * max(j - i - 1, 0) + '"')
            i = j + 1
        elif (c == '/' and nx == '/') or (c == '-' and nx == '-'):
            j = s.find('\n', i)
            j = n if j < 0 else j
            out.append(' ' * (j - i))
            i = j
        elif c == '/' and nx == '*':
            j = s.find('*/', i + 2)
            j = n if j < 0 else j + 2
            out.append(''.join(ch if ch == '\n' else ' ' for ch in s[i:j]))
            i = j
        else:
            out.append(c)
            i += 1
    return ''.join(out)


def oid(kind, *parts):
    raw = '|'.join([kind, *[str(x) for x in parts]])
    return f'{kind}:{hashlib.sha1(raw.encode()).hexdigest()[:12]}'


def ev(path, locator=None):
    d = {'file': path}
    if locator:
        d['locator'] = locator
    return d


def type_hint_by_name(name: str):
    n = (name or '').lower()
    if n.startswith(('dim', 'd_', 'dimension')):
        return {'value': 'dimension', 'basis': 'INFERRED', 'method': 'name prefix'}
    if n.startswith(('fact', 'f_', 'fct')):
        return {'value': 'fact', 'basis': 'INFERRED', 'method': 'name prefix'}
    if 'bridge' in n or n.startswith('brg'):
        return {'value': 'bridge', 'basis': 'INFERRED', 'method': 'name substring'}
    if n in ('date', 'calendar', 'dates', 'dimdate', 'dim date', 'time'):
        return {'value': 'dimension', 'basis': 'INFERRED', 'method': 'date-like name'}
    return {'value': 'unknown', 'basis': 'INFERRED', 'method': 'no naming signal'}


def new_core():
    return {
        'core_version': CORE_VERSION, 'builder_version': BUILDER_VERSION,
        'created_at_utc': datetime.now(timezone.utc).isoformat(),
        'intake': {}, 'models': [], 'reports': [], 'adapters': [], 'diagnostics': [],
        'sources': [], 'queries': [], 'tables': [], 'columns': [], 'relationships': [], 'hierarchies': [],
        'measures': [], 'calculated_columns': [], 'calculated_tables': [], 'calculation_groups': [], 'roles': [],
        'partitions': [], 'report_pages': [], 'report_visuals': [], 'report_bindings': [], 'report_filters': [],
        'report_bookmarks': [], 'report_themes': [], 'report_measures': [], 'workspace_access': [], 'runtime_evidence': [], 'external_findings': [],
        'requirements': [], 'control_evidence': [], 'source_capabilities': [],
    }


# --------------------------------------------------------------------------- TMDL
def find_model_roots(paths):
    roots = set()
    for p in paths:
        if p.endswith('.tmdl'):
            parts = p.split('/')
            if 'definition' in parts:
                roots.add('/'.join(parts[:parts.index('definition') + 1]))
            else:
                roots.add('/'.join(parts[:-1]) if len(parts) > 1 else '')
    return sorted(roots)


def load_tmdl_model(core, root, files, manifest_sha):
    model_id = oid('model', root)
    model = {'id': model_id, 'root': root, 'format': 'tmdl', 'name': None, 'compatibility_level': None, 'properties': {},
             'annotations': {}, 'definition_sha256': None, 'evidence': []}
    file_shas = []
    tables_by_name = {}
    measures_by_name = {}
    columns_by_table = {}
    pending_relationships = []
    for rel in sorted(p for p in files if p.startswith(root + '/') and p.endswith('.tmdl')):
        text = files[rel]
        file_shas.append(manifest_sha.get(rel, hashlib.sha256(text.encode()).hexdigest()))
        objs, file_ann, diag = parse_tmdl(text)
        for d in diag:
            core['diagnostics'].append({'file': rel, **d})
        core['adapters'].append({'file': rel, 'adapter': 'tmdl', 'version': BUILDER_VERSION, 'coverage_status': 'FULL_BY_ADAPTER' if not diag else 'PARTIAL',
                                 'unparsed_lines': len(diag)})
        for o in objs:
            k = o['kind']
            if k == 'model':
                model['name'] = o['name']
                model['properties'].update(o['properties'])
                model['annotations'].update(o['annotations'])
                model['annotations'].update(file_ann)
                model['evidence'].append(ev(rel, f"line:{o['line']}"))
            elif k == 'database':
                model['compatibility_level'] = o['properties'].get('compatibilityLevel')
                if o['name']:
                    model['name'] = model['name'] or o['name']
                model['evidence'].append(ev(rel, f"line:{o['line']}"))
            elif k == 'table':
                _add_tmdl_table(core, model_id, o, rel, tables_by_name, measures_by_name, columns_by_table)
            elif k == 'relationship':
                pending_relationships.append((o, rel))
            elif k == 'role':
                perms = [{'table': c['name'], 'filter_expression': c.get('expression'), 'evidence': [ev(rel, f"line:{c['line']}")]}
                         for c in o['children'] if c['kind'] == 'tablePermission']
                core['roles'].append({'id': oid('role', model_id, o['name']), 'model_id': model_id, 'name': o['name'],
                                      'model_permission': o['properties'].get('modelPermission'), 'description': o.get('description'),
                                      'table_permissions': perms, 'basis': 'OBSERVED', 'evidence': [ev(rel, f"line:{o['line']}")]})
            elif k == 'expression':
                expr = o.get('expression') or ''
                is_param = 'IsParameterQuery=true' in expr
                core['queries'].append({'id': oid('query', model_id, 'expression', o['name']), 'model_id': model_id, 'name': o['name'],
                                        'kind': 'parameter' if is_param else 'shared_expression', 'language': 'M', 'expression': expr,
                                        'description': o.get('description'), 'query_group': o['properties'].get('queryGroup'),
                                        'load_enabled': False, 'destination_table_id': None, 'basis': 'OBSERVED',
                                        'evidence': [ev(rel, f"line:{o['line']}")]})
            elif k == 'cultureInfo':
                model.setdefault('cultures', []).append({'name': o['name'], 'has_linguistic_metadata': 'linguisticMetadata' in o['properties']})
            elif k == 'ref':
                pass
            else:
                core['diagnostics'].append({'file': rel, 'line': o['line'], 'issue': f"top-level {k} not mapped"})
    for o, rel in pending_relationships:
        p = o['properties']
        ft, fc = qualified_ref(str(p.get('fromColumn', '')))
        tt, tc = qualified_ref(str(p.get('toColumn', '')))
        cfb = p.get('crossFilteringBehavior', 'oneDirection')
        core['relationships'].append({
            'id': oid('relationship', model_id, o['name']), 'model_id': model_id, 'name': o['name'],
            'from_table': ft, 'from_column': fc, 'to_table': tt, 'to_column': tc,
            'from_table_id': tables_by_name.get(ft), 'to_table_id': tables_by_name.get(tt),
            'from_column_id': (columns_by_table.get(ft) or {}).get(fc), 'to_column_id': (columns_by_table.get(tt) or {}).get(tc),
            'from_cardinality': p.get('fromCardinality', 'many'), 'to_cardinality': p.get('toCardinality', 'one'),
            'cross_filtering_behavior': cfb, 'is_active': p.get('isActive', True),
            'security_filtering_behavior': p.get('securityFilteringBehavior', 'oneDirection'),
            'join_on_date_behavior': p.get('joinOnDateBehavior'), 'rely_on_referential_integrity': p.get('relyOnReferentialIntegrity'),
            'resolution': 'RESOLVED' if (tables_by_name.get(ft) and tables_by_name.get(tt)) else 'UNRESOLVED',
            'basis': 'OBSERVED', 'evidence': [ev(rel, f"line:{o['line']}")]})
    model['definition_sha256'] = hashlib.sha256(''.join(sorted(file_shas)).encode()).hexdigest()
    model['tmdl_model_name'] = model['name']
    folder = next((part for part in reversed(Path(root).parts) if part.endswith('.SemanticModel')), None)
    if folder:
        model['name'] = folder.replace('.SemanticModel', '')
    elif not model['name'] or model['name'] == 'Model':
        model['name'] = Path(root).parts[-2] if len(Path(root).parts) > 1 else (model['name'] or 'model')
    core['models'].append(model)
    return model_id


def _add_tmdl_table(core, model_id, o, rel, tables_by_name, measures_by_name, columns_by_table):
    tname = o['name']
    tid = oid('table', model_id, tname)
    tables_by_name[tname] = tid
    columns_by_table.setdefault(tname, {})
    trec = {'id': tid, 'model_id': model_id, 'name': tname, 'description': o.get('description'),
            'is_hidden': bool(o['properties'].get('isHidden')), 'data_category': o['properties'].get('dataCategory'),
            'type_hint': type_hint_by_name(tname), 'is_calculation_group': any(c['kind'] == 'calculationGroup' for c in o['children']),
            'annotations': o['annotations'], 'basis': 'OBSERVED', 'evidence': [ev(rel, f"line:{o['line']}")]}
    core['tables'].append(trec)
    for c in o['children']:
        k = c['kind']
        p = c['properties']
        evs = [ev(rel, f"line:{c['line']}")]
        if k == 'column':
            cid = oid('column', tid, c['name'])
            columns_by_table[tname][c['name']] = cid
            crec = {'id': cid, 'model_id': model_id, 'table_id': tid, 'table': tname, 'name': c['name'],
                    'data_type': p.get('dataType'), 'is_hidden': bool(p.get('isHidden')), 'is_key': bool(p.get('isKey')),
                    'summarize_by': p.get('summarizeBy'), 'sort_by_column': _s(p.get('sortByColumn')), 'format_string': _s(p.get('formatString')),
                    'display_folder': _s(p.get('displayFolder')), 'data_category': p.get('dataCategory'), 'description': c.get('description'),
                    'source_column': p.get('sourceColumn'), 'expression': c.get('expression') or None,
                    'is_available_in_mdx': p.get('isAvailableInMdx', True), 'annotations': c['annotations'], 'basis': 'OBSERVED', 'evidence': evs}
            core['columns'].append(crec)
            if crec['expression']:
                core['calculated_columns'].append(dict(crec))
        elif k == 'measure':
            mid = oid('measure', model_id, c['name'])
            measures_by_name[c['name']] = mid
            core['measures'].append({'id': mid, 'model_id': model_id, 'table_id': tid, 'table': tname, 'name': c['name'],
                                     'expression': c.get('expression'), 'description': c.get('description'), 'format_string': _s(p.get('formatString')),
                                     'display_folder': _s(p.get('displayFolder')), 'is_hidden': bool(p.get('isHidden')),
                                     'data_type': p.get('dataType'), 'annotations': c['annotations'], 'basis': 'OBSERVED', 'evidence': evs})
        elif k == 'hierarchy':
            levels = [{'name': l['name'], 'column': l['properties'].get('column'), 'ordinal': l['properties'].get('ordinal', i)}
                      for i, l in enumerate(c['children']) if l['kind'] == 'level']
            core['hierarchies'].append({'id': oid('hierarchy', tid, c['name']), 'model_id': model_id, 'table_id': tid, 'table': tname, 'name': c['name'],
                                        'levels': levels, 'kind': 'EXPLICIT', 'is_hidden': bool(p.get('isHidden')), 'description': c.get('description'),
                                        'basis': 'OBSERVED', 'evidence': evs})
        elif k == 'partition':
            src = p.get('source')
            ptype = (c.get('type') or '').strip()
            prec = {'id': oid('partition', tid, c['name']), 'model_id': model_id, 'table_id': tid, 'table': tname, 'name': c['name'],
                    'mode': p.get('mode'), 'source_type': ptype, 'expression': src, 'basis': 'OBSERVED', 'evidence': evs}
            core['partitions'].append(prec)
            if src:
                lang = 'DAX' if ptype == 'calculated' else ('M' if ptype in ('m', '') else ptype)
                qrec = {'id': oid('query', prec['id']), 'model_id': model_id, 'name': f'{tname}/{c["name"]}', 'kind': 'partition_source',
                        'language': lang, 'expression': src, 'load_enabled': True, 'destination_table_id': tid, 'basis': 'OBSERVED', 'evidence': evs}
                core['queries'].append(qrec)
                if ptype == 'calculated':
                    core['calculated_tables'].append({'id': oid('calculated_table', tid), 'model_id': model_id, 'table_id': tid, 'table': tname,
                                                      'expression': src, 'basis': 'OBSERVED', 'evidence': evs})
        elif k == 'calculationGroup':
            items = [{'name': it['name'], 'expression': it.get('expression'), 'format_string_expression': it['properties'].get('formatStringDefinition'),
                      'ordinal': it['properties'].get('ordinal', i), 'evidence': [ev(rel, f"line:{it['line']}")]}
                     for i, it in enumerate(c['children']) if it['kind'] == 'calculationItem']
            core['calculation_groups'].append({'id': oid('calculation_group', tid), 'model_id': model_id, 'table_id': tid, 'table': tname,
                                               'precedence': p.get('precedence'), 'items': items, 'basis': 'OBSERVED', 'evidence': evs})
        else:
            core['diagnostics'].append({'file': rel, 'line': c['line'], 'issue': f'table child {k} not mapped'})


# --------------------------------------------------------------------------- TMSL / BIM
def load_bim_model(core, rel, obj, manifest_sha):
    model = obj.get('model') or {}
    model_id = oid('model', rel)
    mrec = {'id': model_id, 'root': rel, 'format': 'tmsl', 'name': obj.get('name'), 'compatibility_level': obj.get('compatibilityLevel'),
            'properties': {k: v for k, v in model.items() if not isinstance(v, (list, dict))}, 'annotations': {a.get('name'): a.get('value') for a in model.get('annotations', [])},
            'definition_sha256': manifest_sha.get(rel), 'evidence': [ev(rel, '$.model')]}
    core['models'].append(mrec)
    tables_by_name = {}
    columns_by_table = {}
    for di, ds in enumerate(model.get('dataSources', []) or []):
        core['sources'].append({'id': oid('source', model_id, ds.get('name', di)), 'model_id': model_id, 'name': ds.get('name'), 'connector': ds.get('type') or 'provider',
                                'provider': ds.get('provider'), 'connection_details': _redact_conn(ds.get('connectionString') or ds.get('connectionDetails')),
                                'impersonation_mode': ds.get('impersonationMode'), 'basis': 'OBSERVED', 'evidence': [ev(rel, f'$.model.dataSources[{di}]')]})
    for ei, ex in enumerate(model.get('expressions', []) or []):
        expr = ex.get('expression')
        expr = '\n'.join(expr) if isinstance(expr, list) else expr
        core['queries'].append({'id': oid('query', model_id, 'expression', ex.get('name', ei)), 'model_id': model_id, 'name': ex.get('name'),
                                'kind': 'parameter' if 'IsParameterQuery=true' in (expr or '') else 'shared_expression', 'language': ex.get('kind', 'M').upper() if ex.get('kind') else 'M',
                                'expression': expr, 'description': ex.get('description'), 'query_group': (ex.get('queryGroup') or {}).get('folder') if isinstance(ex.get('queryGroup'), dict) else ex.get('queryGroup'),
                                'load_enabled': False, 'destination_table_id': None, 'basis': 'OBSERVED', 'evidence': [ev(rel, f'$.model.expressions[{ei}]')]})
    for ti, t in enumerate(model.get('tables', []) or []):
        tname = t.get('name', f'<unnamed-{ti}>')
        tid = oid('table', model_id, tname)
        tables_by_name[tname] = tid
        columns_by_table[tname] = {}
        loc = f'$.model.tables[{ti}]'
        core['tables'].append({'id': tid, 'model_id': model_id, 'name': tname, 'description': t.get('description'), 'is_hidden': bool(t.get('isHidden')),
                               'data_category': t.get('dataCategory'), 'type_hint': type_hint_by_name(tname), 'is_calculation_group': 'calculationGroup' in t,
                               'annotations': {a.get('name'): a.get('value') for a in t.get('annotations', [])}, 'basis': 'OBSERVED', 'evidence': [ev(rel, loc)]})
        for ci, c in enumerate(t.get('columns', []) or []):
            cname = c.get('name', f'<unnamed-{ci}>')
            cid = oid('column', tid, cname)
            columns_by_table[tname][cname] = cid
            expr = c.get('expression')
            expr = '\n'.join(expr) if isinstance(expr, list) else expr
            crec = {'id': cid, 'model_id': model_id, 'table_id': tid, 'table': tname, 'name': cname, 'data_type': c.get('dataType'), 'is_hidden': bool(c.get('isHidden')),
                    'is_key': bool(c.get('isKey')), 'summarize_by': c.get('summarizeBy'), 'sort_by_column': c.get('sortByColumn'), 'format_string': c.get('formatString'),
                    'display_folder': c.get('displayFolder'), 'data_category': c.get('dataCategory'), 'description': c.get('description'), 'source_column': c.get('sourceColumn'),
                    'expression': expr or None, 'is_available_in_mdx': c.get('isAvailableInMdx', True), 'annotations': {}, 'basis': 'OBSERVED', 'evidence': [ev(rel, f'{loc}.columns[{ci}]')]}
            core['columns'].append(crec)
            if crec['expression']:
                core['calculated_columns'].append(dict(crec))
        for mi, m in enumerate(t.get('measures', []) or []):
            expr = m.get('expression')
            expr = '\n'.join(expr) if isinstance(expr, list) else expr
            core['measures'].append({'id': oid('measure', model_id, m.get('name', mi)), 'model_id': model_id, 'table_id': tid, 'table': tname, 'name': m.get('name', f'<unnamed-{mi}>'),
                                     'expression': expr, 'description': m.get('description'), 'format_string': m.get('formatString'), 'display_folder': m.get('displayFolder'),
                                     'is_hidden': bool(m.get('isHidden')), 'data_type': m.get('dataType'), 'annotations': {}, 'basis': 'OBSERVED', 'evidence': [ev(rel, f'{loc}.measures[{mi}]')]})
        for hi, h in enumerate(t.get('hierarchies', []) or []):
            levels = [{'name': l.get('name'), 'column': l.get('column'), 'ordinal': l.get('ordinal', li)} for li, l in enumerate(h.get('levels', []) or [])]
            core['hierarchies'].append({'id': oid('hierarchy', tid, h.get('name', hi)), 'model_id': model_id, 'table_id': tid, 'table': tname, 'name': h.get('name'), 'levels': levels,
                                        'kind': 'EXPLICIT', 'is_hidden': bool(h.get('isHidden')), 'description': h.get('description'), 'basis': 'OBSERVED', 'evidence': [ev(rel, f'{loc}.hierarchies[{hi}]')]})
        for pi, p in enumerate(t.get('partitions', []) or []):
            src = p.get('source', {}) or {}
            expr = src.get('expression')
            expr = '\n'.join(expr) if isinstance(expr, list) else expr
            prec = {'id': oid('partition', tid, p.get('name', pi)), 'model_id': model_id, 'table_id': tid, 'table': tname, 'name': p.get('name'), 'mode': p.get('mode') or src.get('mode'),
                    'source_type': src.get('type'), 'expression': expr, 'basis': 'OBSERVED', 'evidence': [ev(rel, f'{loc}.partitions[{pi}]')]}
            core['partitions'].append(prec)
            if expr:
                lang = 'DAX' if src.get('type') == 'calculated' else ('M' if src.get('type') in ('m', None) else src.get('type'))
                core['queries'].append({'id': oid('query', prec['id']), 'model_id': model_id, 'name': f"{tname}/{p.get('name')}", 'kind': 'partition_source', 'language': lang,
                                        'expression': expr, 'load_enabled': True, 'destination_table_id': tid, 'basis': 'OBSERVED', 'evidence': prec['evidence']})
                if src.get('type') == 'calculated':
                    core['calculated_tables'].append({'id': oid('calculated_table', tid), 'model_id': model_id, 'table_id': tid, 'table': tname, 'expression': expr, 'basis': 'OBSERVED', 'evidence': prec['evidence']})
        if 'calculationGroup' in t:
            cg = t['calculationGroup'] or {}
            items = [{'name': it.get('name'), 'expression': '\n'.join(it['expression']) if isinstance(it.get('expression'), list) else it.get('expression'), 'ordinal': it.get('ordinal', i),
                      'evidence': [ev(rel, f'{loc}.calculationGroup.calculationItems[{i}]')]} for i, it in enumerate(cg.get('calculationItems', []) or [])]
            core['calculation_groups'].append({'id': oid('calculation_group', tid), 'model_id': model_id, 'table_id': tid, 'table': tname, 'precedence': cg.get('precedence'), 'items': items,
                                               'basis': 'OBSERVED', 'evidence': [ev(rel, f'{loc}.calculationGroup')]})
    for ri, r in enumerate(model.get('relationships', []) or []):
        ft, tt = r.get('fromTable'), r.get('toTable')
        core['relationships'].append({'id': oid('relationship', model_id, r.get('name', ri)), 'model_id': model_id, 'name': r.get('name', f'relationship-{ri}'),
                                      'from_table': ft, 'from_column': r.get('fromColumn'), 'to_table': tt, 'to_column': r.get('toColumn'),
                                      'from_table_id': tables_by_name.get(ft), 'to_table_id': tables_by_name.get(tt),
                                      'from_column_id': (columns_by_table.get(ft) or {}).get(r.get('fromColumn')), 'to_column_id': (columns_by_table.get(tt) or {}).get(r.get('toColumn')),
                                      'from_cardinality': r.get('fromCardinality', 'many'), 'to_cardinality': r.get('toCardinality', 'one'),
                                      'cross_filtering_behavior': r.get('crossFilteringBehavior') or r.get('crossFilterDirection') or 'oneDirection', 'is_active': r.get('isActive', True),
                                      'security_filtering_behavior': r.get('securityFilteringBehavior', 'oneDirection'), 'join_on_date_behavior': r.get('joinOnDateBehavior'),
                                      'rely_on_referential_integrity': r.get('relyOnReferentialIntegrity'),
                                      'resolution': 'RESOLVED' if (tables_by_name.get(ft) and tables_by_name.get(tt)) else 'UNRESOLVED',
                                      'basis': 'OBSERVED', 'evidence': [ev(rel, f'$.model.relationships[{ri}]')]})
    for ri, r in enumerate(model.get('roles', []) or []):
        perms = [{'table': tp.get('name'), 'filter_expression': tp.get('filterExpression'), 'evidence': [ev(rel, f'$.model.roles[{ri}].tablePermissions[{i}]')]} for i, tp in enumerate(r.get('tablePermissions', []) or [])]
        core['roles'].append({'id': oid('role', model_id, r.get('name', ri)), 'model_id': model_id, 'name': r.get('name'), 'model_permission': r.get('modelPermission'), 'description': r.get('description'),
                              'table_permissions': perms, 'basis': 'OBSERVED', 'evidence': [ev(rel, f'$.model.roles[{ri}]')]})
    core['adapters'].append({'file': rel, 'adapter': 'tmsl', 'version': BUILDER_VERSION, 'coverage_status': 'FULL_BY_ADAPTER'})
    return model_id


def _redact_conn(value):
    if not value:
        return None
    s = json.dumps(value) if not isinstance(value, str) else value
    s = re.sub(r'(?i)(password|pwd|secret|token)\s*=\s*[^;]+', r'\1=[REDACTED]', s)
    return s[:300]


# --------------------------------------------------------------------------- PBIR
def find_report_roots(paths):
    roots = set()
    for p in paths:
        if p.endswith('definition.pbir') or p.endswith('definition/report.json') or '/definition/pages/' in p:
            parts = p.split('/')
            if 'definition' in parts:
                roots.add('/'.join(parts[:parts.index('definition')]))
            elif p.endswith('definition.pbir'):
                roots.add('/'.join(parts[:-1]))
    return sorted(roots)


def load_report(core, root, files, manifest_sha):
    prefix = root + '/' if root else ''
    subset = {p[len(prefix):]: t for p, t in files.items() if p.startswith(prefix) and (p.endswith('.json') or p.endswith('.pbir'))}
    r = parse_pbir(subset)
    report_id = oid('report', root)
    dataset_ref = None
    pbir = subset.get('definition.pbir')
    if pbir:
        try:
            dataset_ref = json.loads(pbir).get('datasetReference')
        except Exception:
            pass
    core['reports'].append({'id': report_id, 'root': root, 'name': Path(root).name.replace('.Report', '') if root else 'report', 'dataset_reference': dataset_ref,
                            'base_theme': r['report'].get('base_theme'), 'custom_theme': r['report'].get('custom_theme'),
                            'custom_visuals_declared': r['report'].get('custom_visuals_declared') or [],
                            'definition_sha256': hashlib.sha256(''.join(sorted(manifest_sha.get(prefix + p, '') for p in subset)).encode()).hexdigest(),
                            'evidence': [ev(prefix + e['file'], e.get('locator')) for e in r['report'].get('evidence', [])]})
    for a in r['adapters']:
        core['adapters'].append({**a, 'file': prefix + a['file'], 'version': BUILDER_VERSION})
    for d in r['diagnostics']:
        core['diagnostics'].append({**d, 'file': prefix + d['file']})
    page_ids = {}
    for p in r['pages']:
        pid = oid('page', report_id, p['name'])
        page_ids[p['name']] = pid
        core['report_pages'].append({'id': pid, 'report_id': report_id, **{k: v for k, v in p.items() if k != 'evidence'}, 'basis': 'OBSERVED',
                                     'evidence': [ev(prefix + e['file'], e.get('locator')) for e in p['evidence']]})
    visual_ids = {}
    for v in r['visuals']:
        vid = oid('visual', report_id, v['page'], v['name'])
        visual_ids[(v['page'], v['name'])] = vid
        core['report_visuals'].append({'id': vid, 'report_id': report_id, 'page_id': page_ids.get(v['page']), **{k: val for k, val in v.items() if k != 'evidence'},
                                       'basis': 'OBSERVED', 'evidence': [ev(prefix + e['file'], e.get('locator')) for e in v['evidence']]})
    for b in r['bindings']:
        core['report_bindings'].append({'id': oid('binding', report_id, b.get('page'), b.get('visual'), b.get('role'), b.get('index')), 'report_id': report_id,
                                        'visual_id': visual_ids.get((b.get('page'), b.get('visual'))), 'page_id': page_ids.get(b.get('page')),
                                        **{k: val for k, val in b.items() if k != 'evidence'}, 'resolved_object_id': None, 'resolution': 'UNRESOLVED', 'basis': 'OBSERVED',
                                        'evidence': [ev(prefix + e['file'], e.get('locator')) for e in b.get('evidence', [])]})
    for i, f in enumerate(r['filters']):
        core['report_filters'].append({'id': oid('filter', report_id, f['level'], f['owner'], f.get('name'), i), 'report_id': report_id,
                                       **{k: v for k, v in f.items() if not k.startswith('_')}, 'resolved_object_id': None, 'basis': 'OBSERVED',
                                       'evidence': [ev(prefix + f['_file'], f.get('_locator')) if f.get('_file') else
                                                    ev(prefix + 'definition/report.json' if f['level'] == 'report' else prefix + 'definition/pages')]})
    for b in r['bookmarks']:
        core['report_bookmarks'].append({'id': oid('bookmark', report_id, b['name']), 'report_id': report_id, **{k: v for k, v in b.items() if k != 'evidence'}, 'basis': 'OBSERVED',
                                         'evidence': [ev(prefix + e['file'], e.get('locator')) for e in b['evidence']]})
    for m in r.get('report_measures') or []:
        core['report_measures'].append({'id': oid('report_measure', report_id, m.get('entity'), m.get('name')), 'report_id': report_id,
                                        **{k: v for k, v in m.items() if k != 'evidence'}, 'basis': 'OBSERVED',
                                        'evidence': [ev(prefix + e['file'], e.get('locator')) for e in m['evidence']]})
    if r['theme']:
        t = r['theme']
        core['report_themes'].append({'id': oid('theme', report_id, t.get('name')), 'report_id': report_id, **{k: v for k, v in t.items() if k != 'evidence'}, 'basis': 'OBSERVED',
                                      'evidence': [ev(prefix + e['file'], e.get('locator')) for e in t['evidence']]})


# --------------------------------------------------------------------------- capture pack
CAPTURE_FILES = {'tables': 'tables', 'columns': 'columns', 'measures': 'measures', 'relationships': 'relationships', 'partitions': 'partitions',
                 'roles': 'roles', 'table_permissions': 'table_permissions', 'hierarchies': 'hierarchies', 'storage_tables': 'storage_tables',
                 'storage_columns': 'storage_columns', 'storage_segments': 'storage_segments', 'tests': 'tests', 'workspace_access': 'workspace_access'}
STORAGE_HIER = re.compile(r'^H\$(?P<table>.+?) \(\d+\)\$(?P<column>.+?) \(\d+\)$')


def _norm_header(h: str):
    h = h.strip().strip('"')
    h = re.sub(r'^.*\[(.+)\]$', r'\1', h)
    return re.sub(r'[^a-z0-9]+', '_', h.lower()).strip('_')


def read_capture_csv(text: str):
    rdr = csv.reader(io.StringIO(text))
    rows = list(rdr)
    if not rows:
        return []
    heads = [_norm_header(h) for h in rows[0]]
    return [dict(zip(heads, r)) for r in rows[1:] if any(x.strip() for x in r)]


def load_capture_pack(core, cap_dir: Path, pack_rel='capture'):
    model_ids = [m['id'] for m in core['models']]
    model_id = model_ids[0] if len(model_ids) == 1 else None
    if model_id is None:
        model_id = oid('model', 'capture-pack')
        core['models'].append({'id': model_id, 'root': str(cap_dir), 'format': 'capture-pack', 'name': None, 'compatibility_level': None, 'properties': {}, 'annotations': {},
                               'definition_sha256': None, 'evidence': []})
    tables_by_name = {t['name']: t for t in core['tables'] if t['model_id'] == model_id}
    columns_by = {(c['table'], c['name']): c for c in core['columns'] if c['model_id'] == model_id}
    measures_by = {m['name']: m for m in core['measures'] if m['model_id'] == model_id}
    rels_by = {(r['from_table'], r['from_column'], r['to_table'], r['to_column']): r for r in core['relationships'] if r['model_id'] == model_id}
    loaded = {}
    for key, stem in CAPTURE_FILES.items():
        f = next((p for p in cap_dir.glob('*.csv') if p.stem.lower().replace('-', '_') in (stem, f'{stem}_view', f'info_{stem}', f'info_view_{stem}')), None)
        if f:
            loaded[key] = (f, read_capture_csv(f.read_text(encoding='utf-8-sig')))
    added = {'tables': 0, 'columns': 0, 'measures': 0, 'relationships': 0, 'runtime_evidence': 0}
    drift = []
    for f, rows in [loaded.get('tables', (None, []))]:
        for i, r in enumerate(rows):
            name = r.get('name')
            if not name:
                continue
            evs = [ev(f'{pack_rel}/{f.name}', f'row:{i + 2}')]
            t = tables_by_name.get(name)
            if t:
                t['evidence'] += evs
                t.setdefault('capture', {}).update({k: r.get(k) for k in ('ishidden', 'datacategory', 'description', 'storagemode', 'rowcount') if k in r})
            else:
                t = {'id': oid('table', model_id, name), 'model_id': model_id, 'name': name, 'description': r.get('description') or None, 'is_hidden': _b(r.get('ishidden')),
                     'data_category': r.get('datacategory') or None, 'type_hint': type_hint_by_name(name), 'is_calculation_group': False, 'annotations': {}, 'basis': 'OBSERVED',
                     'evidence': evs, 'capture': {k: r.get(k) for k in ('storagemode', 'rowcount') if k in r}}
                core['tables'].append(t)
                tables_by_name[name] = t
                added['tables'] += 1
                drift.append(f'table {name}')
    for f, rows in [loaded.get('columns', (None, []))]:
        for i, r in enumerate(rows):
            tname, cname = r.get('table'), r.get('name')
            if not (tname and cname):
                continue
            evs = [ev(f'{pack_rel}/{f.name}', f'row:{i + 2}')]
            c = columns_by.get((tname, cname))
            if c:
                c['evidence'] += evs
                c.setdefault('capture', {}).update({k: r.get(k) for k in r if k not in ('table', 'name')})
            else:
                t = tables_by_name.get(tname)
                tid = t['id'] if t else oid('table', model_id, tname)
                c = {'id': oid('column', tid, cname), 'model_id': model_id, 'table_id': tid, 'table': tname, 'name': cname, 'data_type': r.get('datatype'), 'is_hidden': _b(r.get('ishidden')),
                     'is_key': _b(r.get('iskey')), 'summarize_by': r.get('summarizeby'), 'sort_by_column': r.get('sortbycolumn'), 'format_string': r.get('formatstring'),
                     'display_folder': r.get('displayfolder'), 'data_category': r.get('datacategory'), 'description': r.get('description'), 'source_column': r.get('sourcecolumn'),
                     'expression': r.get('expression') or None, 'annotations': {}, 'basis': 'OBSERVED', 'evidence': evs, 'capture': {k: r.get(k) for k in r if k not in ('table', 'name')}}
                core['columns'].append(c)
                columns_by[(tname, cname)] = c
                if c['expression']:
                    core['calculated_columns'].append(dict(c))
                added['columns'] += 1
                drift.append(f'column {tname}[{cname}]')
    for f, rows in [loaded.get('measures', (None, []))]:
        for i, r in enumerate(rows):
            name = r.get('name')
            if not name:
                continue
            evs = [ev(f'{pack_rel}/{f.name}', f'row:{i + 2}')]
            m = measures_by.get(name)
            if m:
                m['evidence'] += evs
                if not m.get('expression') and r.get('expression'):
                    m['expression'] = r['expression']
            else:
                tname = r.get('table')
                t = tables_by_name.get(tname)
                m = {'id': oid('measure', model_id, name), 'model_id': model_id, 'table_id': t['id'] if t else None, 'table': tname, 'name': name, 'expression': r.get('expression'),
                     'description': r.get('description') or None, 'format_string': r.get('formatstring'), 'display_folder': r.get('displayfolder'), 'is_hidden': _b(r.get('ishidden')),
                     'data_type': r.get('datatype'), 'annotations': {}, 'basis': 'OBSERVED', 'evidence': evs}
                core['measures'].append(m)
                measures_by[name] = m
                added['measures'] += 1
                drift.append(f'measure [{name}]')
    for f, rows in [loaded.get('relationships', (None, []))]:
        for i, r in enumerate(rows):
            key = (r.get('fromtable'), r.get('fromcolumn'), r.get('totable'), r.get('tocolumn'))
            if not all(key):
                continue
            evs = [ev(f'{pack_rel}/{f.name}', f'row:{i + 2}')]
            rr = rels_by.get(key)
            if rr:
                rr['evidence'] += evs
                rr.setdefault('capture', {}).update({k: r.get(k) for k in r})
            else:
                ft, tt = tables_by_name.get(key[0]), tables_by_name.get(key[2])
                rr = {'id': oid('relationship', model_id, r.get('name') or f'{key[0]}.{key[1]}->{key[2]}.{key[3]}'), 'model_id': model_id, 'name': r.get('name') or f'{key[0]}->{key[2]}',
                      'from_table': key[0], 'from_column': key[1], 'to_table': key[2], 'to_column': key[3], 'from_table_id': ft['id'] if ft else None, 'to_table_id': tt['id'] if tt else None,
                      'from_column_id': (columns_by.get((key[0], key[1])) or {}).get('id'), 'to_column_id': (columns_by.get((key[2], key[3])) or {}).get('id'),
                      'from_cardinality': _card(r.get('fromcardinality')), 'to_cardinality': _card(r.get('tocardinality')), 'cross_filtering_behavior': _cfb(r.get('crossfilteringbehavior')),
                      'is_active': _b(r.get('isactive'), True), 'security_filtering_behavior': _cfb(r.get('securityfilteringbehavior')), 'join_on_date_behavior': r.get('joinondatebehavior'),
                      'rely_on_referential_integrity': _b(r.get('relyonreferentialintegrity')), 'resolution': 'RESOLVED' if ft and tt else 'UNRESOLVED', 'basis': 'OBSERVED', 'evidence': evs}
                core['relationships'].append(rr)
                rels_by[key] = rr
                added['relationships'] += 1
                drift.append(f'relationship {key[0]}[{key[1]}] -> {key[2]}[{key[3]}]')
    table_ids = {}
    for f, rows in [loaded.get('tables', (None, []))]:
        for r in rows:
            if r.get('id') and r.get('name'):
                table_ids[r['id']] = r['name']
    for f, rows in [loaded.get('partitions', (None, []))]:
        for i, r in enumerate(rows):
            tname = r.get('table') or table_ids.get(r.get('tableid'))
            t = tables_by_name.get(tname)
            if not t:
                continue
            t.setdefault('capture', {}).setdefault('partitions', []).append({k: r.get(k) for k in ('name', 'mode', 'type', 'sourcetype', 'refreshedtime', 'state') if k in r})
            t['evidence'].append(ev(f'{pack_rel}/{f.name}', f'row:{i + 2}'))
    for f, rows in [loaded.get('storage_tables', (None, []))]:
        for i, r in enumerate(rows):
            tid_name = r.get('table_id') or r.get('tableid') or ''
            count = _num(r.get('rows_count') or r.get('rowscount'))
            m = STORAGE_HIER.match(tid_name)
            if m:
                c = columns_by.get((m.group('table'), m.group('column')))
                if c:
                    c.setdefault('statistics', {})['cardinality'] = count
                    c['evidence'].append(ev(f'{pack_rel}/{f.name}', f'row:{i + 2}'))
            elif tid_name and not tid_name.startswith(('R$', 'U$')):
                tname = re.sub(r' \(\d+\)$', '', tid_name)
                t = tables_by_name.get(tname)
                if t:
                    t.setdefault('statistics', {})['row_count'] = count
                    t['evidence'].append(ev(f'{pack_rel}/{f.name}', f'row:{i + 2}'))
    for f, rows in [loaded.get('storage_columns', (None, []))]:
        for i, r in enumerate(rows):
            tname = r.get('table') or r.get('dimension_name')
            cname = r.get('name') or r.get('attribute_name') or r.get('column')
            tname = re.sub(r' \(\d+\)$', '', tname or '')
            c = columns_by.get((tname, cname))
            if c:
                c.setdefault('statistics', {}).update({k: _num(r.get(k)) for k in ('cardinality', 'dictionary_size', 'column_encoding', 'column_type', 'datatype') if k in r})
                c['evidence'].append(ev(f'{pack_rel}/{f.name}', f'row:{i + 2}'))
    for f, rows in [loaded.get('storage_segments', (None, []))]:
        for r in rows:
            tname = re.sub(r' \(\d+\)$', '', r.get('dimension_name') or r.get('table_id') or '')
            cname = r.get('column_id') or r.get('attribute_name')
            cname = re.sub(r' \(\d+\)$', '', cname or '')
            c = columns_by.get((tname, cname))
            if c:
                st = c.setdefault('statistics', {})
                st['used_size'] = (st.get('used_size') or 0) + (_num(r.get('used_size')) or 0)
    for f, rows in [loaded.get('table_permissions', (None, []))]:
        role_ids = {}
        for rf, rrows in [loaded.get('roles', (None, []))]:
            for rr in rrows:
                if rr.get('id') and rr.get('name'):
                    role_ids[rr['id']] = rr['name']
        roles_by = {r['name']: r for r in core['roles'] if r['model_id'] == model_id}
        for i, r in enumerate(rows):
            rname = r.get('role') or role_ids.get(r.get('roleid'))
            tname = r.get('table') or table_ids.get(r.get('tableid'))
            role = roles_by.get(rname)
            if role is None and rname:
                role = {'id': oid('role', model_id, rname), 'model_id': model_id, 'name': rname, 'model_permission': None, 'description': None, 'table_permissions': [], 'basis': 'OBSERVED', 'evidence': []}
                core['roles'].append(role)
                roles_by[rname] = role
            if role is not None:
                existing = next((tp for tp in role['table_permissions'] if tp['table'] == tname), None)
                evs = [ev(f'{pack_rel}/{f.name}', f'row:{i + 2}')]
                if existing:
                    existing['evidence'] += evs
                else:
                    role['table_permissions'].append({'table': tname, 'filter_expression': r.get('filterexpression'), 'evidence': evs})
    for f, rows in [loaded.get('workspace_access', (None, []))]:
        # Counts of role assignments by workspace role and principal type. The file must arrive aggregated: a file that
        # carries anything else (a name, an address, an identifier) is not read, because discarding a name here does
        # not undo it having been sent.
        extra = sorted({k for r in rows for k in r} - {'role', 'principal_type', 'count', 'workspace'}) if f else []
        if extra:
            core['diagnostics'].append({'file': f'{pack_rel}/{f.name}', 'issue': f'workspace access was not read: the file has {len(extra)} column(s) beyond role, principal_type and count. '
                                        'Aggregate it to counts before it leaves the client, resupply it, and delete this copy'})
            rows = []
        agg = {}
        for r in rows:
            role = (r.get('role') or '').strip().title()
            ptype = (r.get('principal_type') or 'unknown').strip().lower().replace(' ', '_') or 'unknown'
            if not role:
                continue
            agg[(role, ptype)] = agg.get((role, ptype), 0) + int(_num(r.get('count')) or 1)
        for (role, ptype), n in sorted(agg.items()):
            core['workspace_access'].append({'id': oid('workspace_access', model_id, role, ptype), 'model_id': model_id, 'role': role, 'principal_type': ptype, 'count': n,
                                             'basis': 'OBSERVED', 'evidence': [ev(f'{pack_rel}/{f.name}')]})
    for f, rows in [loaded.get('tests', (None, []))]:
        for i, r in enumerate(rows):
            core['runtime_evidence'].append({'id': oid('runtime', 'capture-test', r.get('test_id'), i), 'model_id': model_id, 'kind': 'capture_test', 'test_id': r.get('test_id'),
                                             'subject': r.get('subject'), 'test_kind': r.get('kind') or None, 'result': r.get('result'), 'expected': r.get('expected'), 'status': r.get('status') or None,
                                             'tool': 'capture-pack', 'captured_at': r.get('captured_at'), 'basis': 'OBSERVED', 'evidence': [ev(f'{pack_rel}/{f.name}', f'row:{i + 2}')]})
            added['runtime_evidence'] += 1
    if drift and any(a['adapter'] in ('tmdl', 'tmsl') for a in core['adapters']):
        core['diagnostics'].append({'file': pack_rel, 'issue': 'objects present in the capture pack but absent from the supplied definition files; the deployed model and the files differ',
                                    'objects': drift})
    core['adapters'].append({'file': pack_rel, 'adapter': 'capture-pack', 'version': BUILDER_VERSION, 'files': sorted(f.name for f, _ in loaded.values()),
                             'coverage_status': 'FULL_BY_ADAPTER' if loaded else 'UNKNOWN', 'added': added})


def _b(v, default=False):
    if v is None or v == '':
        return default
    return str(v).strip().lower() in ('true', '1', 'yes')


def _num(v):
    try:
        return int(v)
    except Exception:
        try:
            return float(v)
        except Exception:
            return v


def _card(v):
    s = str(v or '').strip().lower()
    return {'1': 'one', 'one': 'one', '2': 'many', 'many': 'many', 'none': 'none', '0': 'none'}.get(s, s or None)


def _cfb(v):
    s = str(v or '').strip().lower()
    return {'1': 'oneDirection', 'onedirection': 'oneDirection', '2': 'bothDirections', 'bothdirections': 'bothDirections', 'both': 'bothDirections', 'none': 'none'}.get(s, s or 'oneDirection')


# --------------------------------------------------------------------------- derivations
def derive_sources(core):
    seen = {}
    for q in core['queries']:
        if q.get('language') != 'M' or not q.get('expression'):
            continue
        feats = [name for name, pat in QUERY_FEATURES if pat.search(q['expression'])]
        q['features'] = feats
        for m in CONNECTOR_CALL.finditer(q['expression']):
            ns, fn = m.group(1), m.group(2)
            if ns not in CONNECTOR_NAMESPACES or (ns == 'Value' and fn != 'NativeQuery'):
                continue
            tail = q['expression'][m.end():m.end() + 200]
            arg = re.match(r'\s*("[^"]*"|[A-Za-z_][A-Za-z0-9_]*(?![A-Za-z0-9_.])|#"[^"]+")', tail)
            first_arg = arg.group(1) if arg else ('<nested-call>' if re.match(r'\s*[A-Za-z_][A-Za-z0-9_]*\.', tail) else None)
            if ns in ('File', 'Folder') and first_arg and first_arg.startswith('"'):
                # a file path often carries a person's name: keep its kind and a short hash so sources stay distinct, never the path
                path = first_arg.strip('"')
                kind = 'drive-letter path' if re.match(r'[A-Za-z]:[\\/]', path) else ('network share' if path.startswith(('\\\\', '//')) else 'file path')
                first_arg = f'"<{kind} {hashlib.sha256(path.encode()).hexdigest()[:6]}>"'
            key = (q['model_id'], f'{ns}.{fn}', first_arg)
            if key not in seen:
                sid = oid('source', q['model_id'], f'{ns}.{fn}', first_arg or '')
                seen[key] = {'id': sid, 'model_id': q['model_id'], 'name': f'{ns}.{fn}({first_arg or ""})', 'connector': f'{ns}.{fn}',
                             'first_argument': first_arg, 'argument_is_parameter': bool(first_arg and not first_arg.startswith('"') and first_arg != '<nested-call>'),
                             'used_by_query_ids': [], 'basis': 'DERIVED', 'coverage': 'RAW_TEXT_ONLY', 'evidence': list(q['evidence'])}
                core['sources'].append(seen[key])
            if q['id'] not in seen[key]['used_by_query_ids']:
                seen[key]['used_by_query_ids'].append(q['id'])
    # query-to-query references (parameters and shared expressions)
    by_model = {}
    for q in core['queries']:
        by_model.setdefault(q['model_id'], []).append(q)
    for mid, qs in by_model.items():
        names = {q['name']: q['id'] for q in qs if q.get('kind') in ('parameter', 'shared_expression')}
        for q in qs:
            refs = []
            expr = q.get('expression') or ''
            for name, qid in names.items():
                if qid == q['id']:
                    continue
                pat = re.compile(r'#"' + re.escape(name) + r'"' if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name) else r'\b' + re.escape(name) + r'\b')
                if pat.search(expr):
                    refs.append(qid)
            q['referenced_query_ids'] = refs


def derive_dependencies(core):
    measures_by_model = {}
    for m in core['measures']:
        measures_by_model.setdefault(m['model_id'], {})[m['name']] = m['id']
    cols_by_model = {}
    for c in core['columns']:
        cols_by_model.setdefault(c['model_id'], {}).setdefault(c['table'], {})[c['name']] = c['id']

    tables_by_model = {}
    for t in core['tables']:
        tables_by_model.setdefault(t['model_id'], {})[t['name']] = t['id']

    def table_refs(expr, model_id):
        found = set()
        code = dax_code(expr)
        for name, tid in (tables_by_model.get(model_id) or {}).items():
            pats = [r"'" + re.escape(name) + r"'"]
            if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', name):
                pats.append(r'(?<![\w\'])' + re.escape(name) + r'(?![\w\'])')
            if any(re.search(p, code) for p in pats):  # a table named with or without a column after it is a table in use
                found.add(tid)
        return sorted(found)

    def resolve(expr, model_id, own_table):
        mdeps, cdeps, unresolved = set(), set(), []
        code = dax_code(expr)
        variables = {v.lower() for v in re.findall(r'\bVAR\s+([A-Za-z_][A-Za-z0-9_]*)', code, re.I)}
        # names given to columns of a virtual table: ADDCOLUMNS(..., "Name", ...), SUMMARIZE, SELECTCOLUMNS, ROW
        virtual = {v.lower() for v in re.findall(r'"([^"\n]{1,80})"\s*,', expr or '')}
        for m in MEASURE_REF.finditer(code):
            table = m.group(1) or m.group(2)
            name = m.group(3)
            if table and not m.group(1) and table.lower() in DAX_RESERVED:
                table = None  # NOT [Measure], RETURN [Measure]: a keyword, not a table
            if table and not m.group(1) and table.lower() in variables:
                continue  # a column of a table held in a variable
            if table:
                cid = ((cols_by_model.get(model_id) or {}).get(table) or {}).get(name)
                if cid:
                    cdeps.add(cid)
                else:
                    unresolved.append(f'{table}[{name}]')
            else:
                mid = (measures_by_model.get(model_id) or {}).get(name)
                if mid:
                    mdeps.add(mid)
                else:
                    cid = ((cols_by_model.get(model_id) or {}).get(own_table) or {}).get(name)
                    if cid:
                        cdeps.add(cid)
                    elif name.lower() not in virtual:
                        unresolved.append(f'[{name}]')
        return sorted(mdeps), sorted(cdeps), unresolved

    for m in core['measures']:
        md, cd, un = resolve(m.get('expression'), m['model_id'], m.get('table'))
        m['measure_dependencies'] = [x for x in md if x != m['id']]
        m['column_dependencies'] = cd
        m['table_dependencies'] = table_refs(m.get('expression'), m['model_id'])
        m['unresolved_references'] = un
    for c in core['calculated_columns']:
        md, cd, un = resolve(c.get('expression'), c['model_id'], c.get('table'))
        c['measure_dependencies'], c['column_dependencies'], c['unresolved_references'] = md, cd, un
        c['table_dependencies'] = [t for t in table_refs(c.get('expression'), c['model_id']) if t != c.get('table_id')]
        c['volatile_functions'] = sorted({v.upper() for v in VOLATILE.findall(dax_code(c.get('expression')))})
    for t in core['calculated_tables']:
        # a calculated table is built from other tables at refresh: those tables and columns are in use, and its security is its own
        md, cd, un = resolve(t.get('expression'), t['model_id'], t.get('table'))
        t['measure_dependencies'], t['column_dependencies'], t['unresolved_references'] = md, cd, un
        t['table_dependencies'] = [x for x in table_refs(t.get('expression'), t['model_id']) if x != t.get('table_id')]
        t['volatile_functions'] = sorted({v.upper() for v in VOLATILE.findall(dax_code(t.get('expression')))})
    for m in core['measures']:
        m['volatile_functions'] = sorted({v.upper() for v in VOLATILE.findall(dax_code(m.get('expression')))})
    for g in core['calculation_groups']:
        for it in g['items']:
            md, cd, un = resolve(it.get('expression'), g['model_id'], g.get('table'))
            it['measure_dependencies'], it['column_dependencies'], it['unresolved_references'] = md, cd, un
    for r in core['roles']:
        for tp in r['table_permissions']:
            md, cd, un = resolve(tp.get('filter_expression'), r['model_id'], tp.get('table'))
            tp['column_dependencies'], tp['unresolved_references'] = cd, un
            tp['measure_dependencies'] = md
            tp['table_id'] = tp.get('table_id') or (tables_by_model.get(r['model_id']) or {}).get(tp.get('table'))
            tp['table_dependencies'] = table_refs(tp.get('filter_expression'), r['model_id'])
            code = dax_code(tp.get('filter_expression'))
            tp['volatile_functions'] = sorted({v.upper() for v in VOLATILE.findall(code)})
            tp['lookup_calls'] = len(re.findall(r'\bLOOKUPVALUE\s*\(', code, re.I))


def derive_table_roles(core):
    """DERIVED classification from relationship topology, kept separate from the name-based hint."""
    many_side, one_side, m2m = {}, {}, {}
    for r in core['relationships']:
        if r.get('resolution') != 'RESOLVED':
            continue
        fc, tc = str(r.get('from_cardinality')).lower(), str(r.get('to_cardinality')).lower()
        if fc == 'many' and tc == 'many':
            m2m[r['from_table_id']] = m2m.get(r['from_table_id'], 0) + 1
            m2m[r['to_table_id']] = m2m.get(r['to_table_id'], 0) + 1
            continue
        for tid, card in ((r['from_table_id'], fc), (r['to_table_id'], tc)):
            if card == 'many':
                many_side[tid] = many_side.get(tid, 0) + 1
            else:
                one_side[tid] = one_side.get(tid, 0) + 1
    rel_cols = set()
    for r in core['relationships']:
        rel_cols.update(c for c in (r.get('from_column_id'), r.get('to_column_id')) if c)
    for t in core['tables']:
        m, o, mm = many_side.get(t['id'], 0), one_side.get(t['id'], 0), m2m.get(t['id'], 0)
        has_measures = any(x['table_id'] == t['id'] for x in core['measures'])
        cols = [c for c in core['columns'] if c['table_id'] == t['id']]
        payload = [c for c in cols if c['id'] not in rel_cols]
        if t.get('is_calculation_group'):
            role = 'calculation_group'
        elif (m or mm) and not o:
            # a bridge joins two or more tables and carries at most one column of its own (a weight or a flag)
            role = 'bridge' if ((m + mm) >= 2 and not has_measures and len(payload) <= 1) else 'fact'
        elif o and not m:
            role = 'dimension'
        elif m and o:
            role = 'snowflake_or_mixed'
        else:
            role = 'isolated'
        t['role_by_topology'] = {'value': role, 'many_side_count': m, 'one_side_count': o, 'many_to_many_count': mm, 'basis': 'DERIVED'}


def derive_filter_analysis(core):
    """Directed filter-propagation graph over active, resolved relationships. Filters flow from the one side
    to the many side; bidirectional relationships add the reverse edge. Records directed cycles and pairs of
    tables joined by more than one distinct active path (ambiguity candidates). DERIVED."""
    edges = {}
    for r in core['relationships']:
        if r.get('resolution') != 'RESOLVED' or not r.get('is_active', True):
            continue
        a, b = r['from_table_id'], r['to_table_id']
        fc, tc = str(r.get('from_cardinality')).lower(), str(r.get('to_cardinality')).lower()
        bidi = str(r.get('cross_filtering_behavior') or '').lower() in ('bothdirections', 'both', 'bidirectional')
        if fc == 'many' and tc == 'one':
            edges.setdefault(b, set()).add((a, r['id']))
            if bidi:
                edges.setdefault(a, set()).add((b, r['id']))
        elif fc == 'one' and tc == 'many':
            edges.setdefault(a, set()).add((b, r['id']))
            if bidi:
                edges.setdefault(b, set()).add((a, r['id']))
        else:  # many-to-many or one-to-one: direction follows the cross-filter setting
            edges.setdefault(a, set()).add((b, r['id']))
            edges.setdefault(b, set()).add((a, r['id']))
    nodes = {t['id'] for t in core['tables']}
    # directed cycle detection, ignoring the trivial two-node cycle a bidirectional relationship makes with itself
    WHITE, GREY, BLACK = 0, 1, 2
    colour = {n: WHITE for n in nodes}
    cycle = False

    def dfs(u, via):
        nonlocal cycle
        colour[u] = GREY
        for v, rid in edges.get(u, ()):
            if rid == via:
                continue
            if colour.get(v) == GREY:
                cycle = True
            elif colour.get(v) == WHITE:
                dfs(v, rid)
        colour[u] = BLACK
    for n in list(nodes):
        if colour[n] == WHITE:
            dfs(n, None)
    # distinct simple paths per ordered pair, capped
    ambiguous = []
    names = {t['id']: t['name'] for t in core['tables']}
    for src in nodes:
        for dst in nodes:
            if src == dst:
                continue
            paths = []
            stack = [(src, [src], [])]
            while stack and len(paths) < 3:
                node, path, rels = stack.pop()
                for v, rid in edges.get(node, ()):
                    if v in path or (rels and rid == rels[-1]):
                        continue
                    if v == dst:
                        paths.append(rels + [rid])
                    else:
                        stack.append((v, path + [v], rels + [rid]))
            if len(paths) > 1:
                ambiguous.append({'from_table_id': src, 'to_table_id': dst, 'from_table': names.get(src), 'to_table': names.get(dst), 'path_count': len(paths), 'paths': paths})
    core['filter_analysis'] = {'basis': 'DERIVED', 'directed_cycle': cycle, 'ambiguous_pairs': ambiguous,
                               'note': 'paths counted over active relationships following filter direction; the engine may refuse or disambiguate some of these at design time, so each pair is a candidate for review, not a defect'}


def resolve_bindings(core):
    measures = {}
    for m in core['measures']:
        measures.setdefault(m['name'], []).append(m)
    columns = {(c['table'], c['name']): c for c in core['columns']}
    hier = {(h['table'], h['name']): h for h in core['hierarchies']}
    for b in core['report_bindings'] + core['report_filters']:
        fr = b if 'kind' in b else b.get('field', {})
        kind, ent, prop = fr.get('kind'), fr.get('entity'), fr.get('property')
        target = None
        if kind == 'measure' or (kind == 'aggregation' and fr.get('aggregated_kind') == 'measure'):
            cands = measures.get(prop) or []
            target = next((m for m in cands if m.get('table') == ent), cands[0] if cands else None)
        elif kind in ('column', 'aggregation'):
            target = columns.get((ent, prop))
        elif kind == 'hierarchy_level':
            target = hier.get((ent, fr.get('hierarchy')))
        if target is None and kind == 'measure':
            # a measure defined in the report itself, outside the model: real, and reported by its own rule
            rm = next((m for m in core.get('report_measures', []) if m['report_id'] == b.get('report_id') and m.get('name') == prop), None)
            if rm:
                b['resolved_object_id'], b['resolution'] = rm['id'], 'REPORT_MEASURE'
                continue
        b['resolved_object_id'] = target['id'] if target else None
        b['resolution'] = 'RESOLVED' if target else ('UNRESOLVED' if kind in ('measure', 'column', 'aggregation', 'hierarchy_level') else 'NOT_APPLICABLE')
    by_visual = {}
    for b in core['report_bindings']:
        by_visual.setdefault(b.get('visual_id'), []).append(b)
    for v in core['report_visuals']:
        name = str(v.get('name') or '')
        if not re.fullmatch(r'[0-9a-fA-F-]{12,}', name):
            v['label'] = name
            continue
        title = (v.get('formatting') or {}).get('title_text')
        bs = by_visual.get(v['id'], [])
        vals = list(dict.fromkeys(str(b.get('property')) for b in bs if b.get('kind') in ('measure', 'aggregation') and b.get('property')))
        cats = list(dict.fromkeys(str(b.get('property') or b.get('level') or b.get('entity')) for b in bs if b.get('kind') in ('column', 'hierarchy_level')))
        what = (', '.join(vals[:2]) + (' and more' if len(vals) > 2 else '')) + (' by ' + cats[0] if cats and vals else (cats[0] if cats else ''))
        v['label'] = f"{v.get('visual_type') or 'visual'}" + (f' "{title}"' if title else (f' of {what}' if what else ''))
    for bm in core['report_bookmarks']:
        for f in bm.get('filters') or []:
            fr = f.get('field') or {}
            kind, ent, prop = fr.get('kind'), fr.get('entity'), fr.get('property')
            if kind == 'measure' or (kind == 'aggregation' and fr.get('aggregated_kind') == 'measure'):
                cands = measures.get(prop) or []
                target = next((m for m in cands if m.get('table') == ent), cands[0] if cands else None)
            elif kind in ('column', 'aggregation'):
                target = columns.get((ent, prop))
            elif kind == 'hierarchy_level':
                target = hier.get((ent, fr.get('hierarchy')))
            else:
                target = None
            f['resolved_object_id'] = target['id'] if target else None
            f['resolution'] = 'RESOLVED' if target else ('UNRESOLVED' if kind in ('measure', 'column', 'aggregation', 'hierarchy_level') else 'NOT_APPLICABLE')


# --------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('prepared_pack')
    ap.add_argument('output')
    ap.add_argument('--capture', help='folder of capture-pack CSV outputs')
    ap.add_argument('--import', dest='imports', action='append', default=[], help='tool=file external export to register (repeatable)')
    args = ap.parse_args()
    pack = Path(args.prepared_pack)
    out = Path(args.output)
    manifest_path = pack / 'manifest.json'
    if not manifest_path.exists():
        raise SystemExit('manifest.json missing: run prepare_review_pack.py first')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    if manifest.get('status') != 'READY':
        raise SystemExit(f"intake status is {manifest.get('status')}; refusing evidence build")
    manifest_sha = {f['path']: f.get('sha256') for f in manifest.get('files', [])}
    src = pack / 'sanitised'
    core = new_core()
    core['intake'] = {'manifest': 'manifest.json', 'manifest_version': manifest.get('manifest_version'), 'prepare_script_version': manifest.get('prepare_script_version'),
                      'inputs_sha256': manifest.get('inputs_sha256'), 'counts': manifest.get('counts'), 'excluded_by_policy': [f['path'] for f in manifest.get('files', []) if f.get('status') == 'EXCLUDED_BY_POLICY']}
    files = {}
    for p in sorted(src.rglob('*')):
        if p.is_file():
            files[p.relative_to(src).as_posix()] = p.read_text(encoding='utf-8-sig', errors='replace')
    report_roots = find_report_roots(files)
    model_roots = find_model_roots(files)
    consumed = set()
    for root in model_roots:
        load_tmdl_model(core, root, files, manifest_sha)
        consumed.update(p for p in files if p.startswith(root + '/') and p.endswith('.tmdl'))
    for root in report_roots:
        load_report(core, root, files, manifest_sha)
        consumed.update(p for p in files if p.startswith((root + '/') if root else '') and (p.endswith('.json') or p.endswith('.pbir')))
    for rel, text in files.items():
        if rel in consumed:
            continue
        ext = Path(rel).suffix.lower()
        if ext in ('.bim', '.tmsl') or (ext == '.json' and '"compatibilityLevel"' in text and '"model"' in text):
            try:
                obj = json.loads(text)
            except Exception as e:
                core['adapters'].append({'file': rel, 'adapter': 'tmsl', 'coverage_status': 'UNKNOWN', 'error': str(e)})
                continue
            if isinstance(obj, dict) and isinstance(obj.get('model'), dict):
                load_bim_model(core, rel, obj, manifest_sha)
            else:
                core['adapters'].append({'file': rel, 'adapter': 'tmsl', 'coverage_status': 'UNKNOWN', 'error': 'no model object'})
        elif ext in ('.m', '.pq'):
            mid = core['models'][0]['id'] if len(core['models']) == 1 else oid('model', 'loose-m')
            if not any(m['id'] == mid for m in core['models']):
                core['models'].append({'id': mid, 'root': '', 'format': 'm-text', 'name': None, 'compatibility_level': None, 'properties': {}, 'annotations': {}, 'definition_sha256': None, 'evidence': []})
            core['queries'].append({'id': oid('query', mid, 'loose', rel), 'model_id': mid, 'name': Path(rel).stem, 'kind': 'loose_query', 'language': 'M', 'expression': text,
                                    'load_enabled': None, 'destination_table_id': None, 'basis': 'OBSERVED', 'coverage': 'RAW_TEXT_ONLY', 'evidence': [ev(rel)]})
            core['adapters'].append({'file': rel, 'adapter': 'm-text', 'version': BUILDER_VERSION, 'coverage_status': 'PARTIAL'})
        elif ext == '.tmdl':
            pass
        else:
            core['adapters'].append({'file': rel, 'adapter': 'none', 'coverage_status': 'UNKNOWN', 'note': 'examined at intake but not interpreted by any adapter'})
    if args.capture:
        load_capture_pack(core, Path(args.capture))
    for imp in args.imports:
        tool, _, path = imp.partition('=')
        p = Path(path)
        core['external_findings'].append({'id': oid('external', tool, p.name), 'tool': tool, 'file': str(p), 'sha256': hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None,
                                          'interpreted': False, 'basis': 'OBSERVED', 'evidence': [ev(str(p))]})
        core['adapters'].append({'file': str(p), 'adapter': f'external:{tool}', 'coverage_status': 'UNKNOWN', 'note': 'registered with provenance; results are read by the reviewer, not interpreted here'})
    derive_sources(core)
    derive_dependencies(core)
    derive_table_roles(core)
    derive_filter_analysis(core)
    resolve_bindings(core)
    core['summary'] = {k: len(core[k]) for k in ('models', 'reports', 'sources', 'queries', 'tables', 'columns', 'relationships', 'hierarchies', 'measures', 'calculated_columns',
                                                  'calculated_tables', 'calculation_groups', 'roles', 'partitions', 'report_pages', 'report_visuals', 'report_bindings', 'runtime_evidence')}
    core['summary']['unresolved_relationships'] = sum(1 for r in core['relationships'] if r.get('resolution') != 'RESOLVED')
    core['summary']['unresolved_bindings'] = sum(1 for b in core['report_bindings'] if b.get('resolution') == 'UNRESOLVED')
    core['summary']['diagnostics'] = len(core['diagnostics'])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(core, indent=2), encoding='utf-8')
    print(json.dumps({'output': str(out), **core['summary']}))


if __name__ == '__main__':
    main()
