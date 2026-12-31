#!/usr/bin/env python3
"""Regression suite for the Power BI Model Reviewer scripts.

    python3 tests/run_regression.py

Runs the whole pipeline on the fixtures and asserts what each stage must produce. A failure here
means the scripts cannot be trusted on a client file. No network, no external tools.
"""
from __future__ import annotations
import json, os, shutil, subprocess, sys, tempfile, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
S = ROOT / 'scripts'
FX = ROOT / 'tests' / 'fixtures'
PY = sys.executable
results = []


def run(*args, check=True):
    p = subprocess.run([PY, *[str(a) for a in args]], capture_output=True, text=True, cwd=str(ROOT))
    if check and p.returncode not in (0, 2, 3):
        raise RuntimeError(f'{args[0]} crashed rc={p.returncode}\n{p.stderr}')
    return p


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def case(name):
    def deco(fn):
        def wrapper():
            try:
                fn()
                results.append((name, 'PASS', ''))
            except AssertionError as e:
                results.append((name, 'FAIL', str(e) or 'assertion'))
            except Exception as e:
                results.append((name, 'ERROR', f'{type(e).__name__}: {e}'))
        wrapper.__name__ = fn.__name__
        CASES.append(wrapper)
        return wrapper
    return deco


CASES = []
TMP = Path(tempfile.mkdtemp(prefix='pbi-review-regression-'))
PK = TMP / 'pack'
CORE = TMP / 'core.json'
CORE_CAP = TMP / 'core-capture.json'
CHECKS = TMP / 'checks.json'
MAPS = TMP / 'maps'


# --------------------------------------------------------------------------- intake
@case('intake: PBIP folder with shell, cache, settings and image files reaches READY')
def t_intake_ready():
    p = run(S / 'prepare_review_pack.py', FX / 'pbip', PK, '--no-gitleaks')
    m = load(PK / 'manifest.json')
    assert m['status'] == 'READY', m['status']
    assert m['counts'].get('EXCLUDED_BY_POLICY') == 9, m['counts']
    assert m['counts'].get('EXAMINED') == 30, m['counts']
    assert 'BLOCKED' not in m['counts'] and 'UNEXAMINED' not in m['counts']
    excluded = {f['path'] for f in m['files'] if f['status'] == 'EXCLUDED_BY_POLICY'}
    for want in ('Finance.pbip', 'Finance.SemanticModel/definition.pbism', 'Finance.SemanticModel/.platform', 'Finance.SemanticModel/.pbi/cache.abf',
                 'Finance.SemanticModel/.pbi/localSettings.json', '.gitignore', 'Finance.Report/StaticResources/RegisteredResources/logo.png'):
        assert want in excluded, f'{want} not excluded by policy'
    assert m['prepare_script_version'] and m['secret_pattern_set_hash'] and m['inputs_sha256']
    assert all(f.get('sha256') for f in m['files'])
    assert (PK / 'sanitised' / 'Finance.SemanticModel' / 'definition' / 'tables' / 'FactGL.tmdl').exists()
    assert not (PK / 'sanitised' / 'Finance.SemanticModel' / '.pbi').exists()


def _secret_case(name, content: bytes):
    d = TMP / f'secret-{name}'
    d.mkdir(exist_ok=True)
    (d / 'definition').mkdir(exist_ok=True)
    (d / 'definition' / 'expressions.tmdl').write_bytes(content)
    out = TMP / f'secret-{name}-pack'
    run(S / 'prepare_review_pack.py', d, out, '--no-gitleaks')
    m = load(out / 'manifest.json')
    return m


@case('intake: connection-string password blocks the pack and the preview is redacted')
def t_secret_conn():
    m = _secret_case('conn', b'expression Src = "Server=finance-sql;Database=ERPx;User Id=svc;Password=Hunter2Hunter2;"\n')
    assert m['status'] == 'BLOCKED', m['status']
    assert m['findings'] and 'Hunter2' not in json.dumps(m)


@case('intake: private key blocks the pack')
def t_secret_key():
    m = _secret_case('key', b'expression Cert = "-----BEGIN RSA PRIVATE KEY-----\nMIIE...\n-----END RSA PRIVATE KEY-----"\n')
    assert m['status'] == 'BLOCKED'


@case('intake: UTF-16 file with an api key is decoded and blocked')
def t_secret_utf16():
    m = _secret_case('utf16', 'expression K = "api_key=abcdefghij1234567890"\n'.encode('utf-16'))
    assert m['status'] == 'BLOCKED', m['status']
    assert any(f.get('encoding', '').startswith('utf-16') for f in m['files'])


@case('intake: JSON client_secret property blocks the pack')
def t_secret_json():
    d = TMP / 'secret-json'
    d.mkdir(exist_ok=True)
    (d / 'model.bim').write_text('{"model": {"annotations": [{"name": "x", "value": "{\\"client_secret\\": \\"s3cr3tvalue1234\\"}"}]}}', encoding='utf-8')
    out = TMP / 'secret-json-pack'
    run(S / 'prepare_review_pack.py', d, out, '--no-gitleaks')
    assert load(out / 'manifest.json')['status'] == 'BLOCKED'


@case('intake: symlink inside the input is BLOCKED')
def t_symlink():
    d = TMP / 'symlink'
    if d.exists():
        shutil.rmtree(d)
    shutil.copytree(FX / 'pbip', d)
    try:
        os.symlink('/etc/hostname', d / 'link.tmdl')
    except OSError:
        return
    out = TMP / 'symlink-pack'
    run(S / 'prepare_review_pack.py', d, out, '--no-gitleaks')
    m = load(out / 'manifest.json')
    assert m['status'] == 'BLOCKED' and any(f['status'] == 'BLOCKED' and 'symlink' in f['reason'] for f in m['files'])


@case('intake: zip of the PBIP folder reaches READY with the same file set')
def t_zip():
    z = TMP / 'fixture.zip'
    with zipfile.ZipFile(z, 'w') as zf:
        for p in (FX / 'pbip').rglob('*'):
            if p.is_file():
                zf.write(p, p.relative_to(FX / 'pbip').as_posix())
    out = TMP / 'zip-pack'
    run(S / 'prepare_review_pack.py', z, out, '--no-gitleaks')
    m = load(out / 'manifest.json')
    assert m['status'] == 'READY' and m['counts'].get('EXAMINED') == 30, m['counts']


@case('intake: unsupported and binary-under-text files make the pack INCOMPLETE, not READY')
def t_incomplete():
    d = TMP / 'incomplete'
    d.mkdir(exist_ok=True)
    (d / 'notes.xlsx').write_bytes(b'PK\x03\x04binary')
    (d / 'model.tmdl').write_bytes(b'\x00\x01\x02\xff\xfe\x00garbage\x00\x00')
    out = TMP / 'incomplete-pack'
    run(S / 'prepare_review_pack.py', d, out, '--no-gitleaks')
    m = load(out / 'manifest.json')
    assert m['status'] == 'INCOMPLETE', m['status']
    assert m['counts'].get('UNEXAMINED') == 2, m['counts']
    assert len(m['warnings']) >= 2


@case('intake: empty folder and missing path do not report READY')
def t_empty_missing():
    d = TMP / 'empty'
    d.mkdir(exist_ok=True)
    run(S / 'prepare_review_pack.py', d, TMP / 'empty-pack', '--no-gitleaks')
    assert load(TMP / 'empty-pack' / 'manifest.json')['status'] == 'INCOMPLETE'
    run(S / 'prepare_review_pack.py', TMP / 'does-not-exist', TMP / 'missing-pack', '--no-gitleaks')
    assert load(TMP / 'missing-pack' / 'manifest.json')['status'] == 'ERROR'


# --------------------------------------------------------------------------- evidence core (TMDL + PBIR)
@case('core: builder refuses a pack that is not READY')
def t_core_refuses():
    p = run(S / 'build_evidence_core.py', TMP / 'incomplete-pack', TMP / 'never.json', check=False)
    assert p.returncode != 0 and 'refusing' in p.stderr and not (TMP / 'never.json').exists()


@case('core: TMDL model identity, tables, descriptions and annotations')
def t_core_model():
    run(S / 'build_evidence_core.py', PK, CORE)
    c = load(CORE)
    m = c['models'][0]
    assert m['name'] == 'Finance' and m['compatibility_level'] == 1601 and m['definition_sha256'], m
    assert m['annotations'].get('__PBI_TimeIntelligenceEnabled') == '0'
    names = {t['name'] for t in c['tables']}
    assert names == {'FactGL', 'FactBudget', 'DimDate', 'DimAccount', 'DimUser', 'BridgeSecurity', 'Time Intelligence'}, names
    fact = next(t for t in c['tables'] if t['name'] == 'FactGL')
    assert fact['description'].startswith('General ledger'), fact['description']
    assert next(t for t in c['tables'] if t['name'] == 'DimDate')['data_category'] == 'Time'
    assert next(t for t in c['tables'] if t['name'] == 'DimUser')['is_hidden'] is True
    roles = {t['name']: t['role_by_topology']['value'] for t in c['tables']}
    assert roles['FactGL'] == 'fact' and roles['DimAccount'] == 'dimension' and roles['BridgeSecurity'] == 'bridge' and roles['Time Intelligence'] == 'calculation_group', roles
    assert c['diagnostics'] == [], c['diagnostics']
    assert c['intake']['inputs_sha256'] == load(PK / 'manifest.json')['inputs_sha256']


@case('core: relationships carry endpoints, cardinality, direction, active state, security filtering, ids')
def t_core_relationships():
    c = load(CORE)
    rels = c['relationships']
    assert len(rels) == 7 and all(r['resolution'] == 'RESOLVED' for r in rels)
    by = {(r['from_table'], r['from_column'], r['to_table'], r['to_column']): r for r in rels}
    r = by[('FactGL', 'DateKey', 'DimDate', 'DateKey')]
    assert r['cross_filtering_behavior'] == 'bothDirections' and r['is_active'] is True and r['from_cardinality'] == 'many' and r['to_cardinality'] == 'one'
    assert r['from_table_id'] and r['to_table_id'] and r['from_column_id'] and r['to_column_id']
    assert by[('FactGL', 'PostingDateKey', 'DimDate', 'DateKey')]['is_active'] is False
    m2m = by[('BridgeSecurity', 'AccountKey', 'DimAccount', 'AccountKey')]
    assert m2m['from_cardinality'] == 'many' and m2m['to_cardinality'] == 'many'
    assert by[('BridgeSecurity', 'UserKey', 'DimUser', 'UserKey')]['security_filtering_behavior'] == 'bothDirections'
    fa = c['filter_analysis']
    assert fa['directed_cycle'] is False
    pairs = {(p['from_table'], p['to_table']) for p in fa['ambiguous_pairs']}
    assert ('DimAccount', 'FactBudget') in pairs, pairs


@case('core: measures with multi-line expressions, dependencies, folders and descriptions')
def t_core_measures():
    c = load(CORE)
    ms = {m['name']: m for m in c['measures']}
    assert set(ms) == {'Total Amount', 'Amount YTD', 'Amount PY', 'Total Amount Copy', 'Variance vs Budget', 'Variance %', 'Line Count', 'Budget Amount'}, set(ms)
    assert 'DATESYTD' in ms['Amount YTD']['expression'] and '\n' in ms['Amount YTD']['expression'] and '```' not in ms['Amount YTD']['expression']
    assert 'SAMEPERIODLASTYEAR' in ms['Amount PY']['expression'] and ms['Amount PY']['expression'].startswith('CALCULATE(')
    assert ms['Total Amount']['description'].startswith('Sum of signed') and ms['Total Amount']['display_folder'] == 'Finance\\Base'
    dep_names = {x['name'] for x in c['measures'] if x['id'] in ms['Variance vs Budget']['measure_dependencies']}
    assert dep_names == {'Total Amount', 'Budget Amount'}, dep_names
    assert len(ms['Total Amount']['column_dependencies']) == 1 and ms['Total Amount']['unresolved_references'] == []
    assert len(ms['Line Count']['table_dependencies']) == 1
    assert all(m['table_id'] for m in c['measures'])


@case('core: calculated column, calculated table, calculation group, hierarchy, partitions, roles, cultures')
def t_core_objects():
    c = load(CORE)
    cc = c['calculated_columns']
    assert len(cc) == 1 and cc[0]['name'] == 'Amount Band' and cc[0]['expression'].startswith('IF([Amount]') and cc[0]['data_type'] == 'string'
    assert len(c['calculated_tables']) == 1 and c['calculated_tables'][0]['table'] == 'DimDate' and 'CALENDAR' in c['calculated_tables'][0]['expression']
    cg = c['calculation_groups'][0]
    assert cg['table'] == 'Time Intelligence' and [i['name'] for i in cg['items']] == ['Current', 'YTD', 'PY'] and cg['precedence'] == 1
    assert 'SAMEPERIODLASTYEAR' in cg['items'][2]['expression']
    h = c['hierarchies'][0]
    assert h['table'] == 'DimDate' and h['name'] == 'Calendar' and [l['column'] for l in h['levels']] == ['Year', 'Month'] and h['kind'] == 'EXPLICIT'
    parts = {p['table']: p for p in c['partitions']}
    assert len(parts) == 7 and parts['DimDate']['source_type'] == 'calculated' and parts['FactBudget']['mode'] == 'directQuery'
    assert 'Table.Buffer' in parts['FactGL']['expression'] and '```' not in parts['DimDate']['expression']
    role = c['roles'][0]
    assert role['name'] == 'Account security' and role['model_permission'] == 'read' and role['table_permissions'][0]['table'] == 'DimUser'
    assert 'USERPRINCIPALNAME' in role['table_permissions'][0]['filter_expression'] and len(role['table_permissions'][0]['column_dependencies']) == 1
    assert c['models'][0].get('cultures') and c['models'][0]['cultures'][0]['has_linguistic_metadata']
    cols = {(x['table'], x['name']): x for x in c['columns']}
    assert len(cols) == 25
    assert cols[('DimDate', 'Month')]['sort_by_column'] == 'MonthNumber' and cols[('DimDate', 'Date')]['is_key'] is True
    assert cols[('FactGL', 'DateKey')]['is_hidden'] is True and cols[('FactGL', 'PostingDateKey')]['summarize_by'] == 'sum'
    assert cols[('FactGL', 'Amount')]['annotations'].get('SummarizationSetBy') == 'Automatic'


@case('core: queries, features and derived sources')
def t_core_queries():
    c = load(CORE)
    qs = {q['name']: q for q in c['queries']}
    assert qs['ServerName']['kind'] == 'parameter' and qs['GL Staging']['kind'] == 'shared_expression' and qs['FactGL/FactGL']['kind'] == 'partition_source'
    assert qs['DimDate/DimDate']['language'] == 'DAX' and qs['FactGL/FactGL']['language'] == 'M'
    assert set(qs['GL Staging']['features']) >= {'remove_errors', 'hardcoded_date'}
    assert 'table_buffer' in qs['FactGL/FactGL']['features'] and 'table_distinct' in qs['DimAccount/DimAccount']['features']
    assert len(qs['FactGL/FactGL']['referenced_query_ids']) == 2
    src = {s['connector']: s for s in c['sources']}
    assert set(src) == {'Sql.Database', 'Excel.Workbook', 'SharePoint.Files'}, set(src)
    assert src['Sql.Database']['argument_is_parameter'] is True and src['Sql.Database']['first_argument'] == 'ServerName' and len(src['Sql.Database']['used_by_query_ids']) == 5
    assert src['SharePoint.Files']['argument_is_parameter'] is False
    assert all(s['basis'] == 'DERIVED' for s in c['sources'])


@case('core: PBIR pages, visuals, positions, formatting, bindings, filters, bookmarks, theme')
def t_core_pbir():
    c = load(CORE)
    pages = {p['name']: p for p in c['report_pages']}
    assert set(pages) == {'overview', 'tooltipPage'}
    assert pages['overview']['display_name'] == 'Management Overview' and pages['overview']['visual_count'] == 5 and pages['overview']['order'] == 0
    assert pages['tooltipPage']['hidden'] is True and pages['tooltipPage']['page_type'] == 'Tooltip'
    vs = {v['name']: v for v in c['report_visuals']}
    assert len(vs) == 6 and vs['trendLine']['visual_type'] == 'lineChart' and vs['trendLine']['position']['width'] == 880
    f = vs['trendLine']['formatting']
    assert f['value_axis_start'] == 500000 and f['background_shown'] is True and f['border_shown'] is True and f['data_labels_shown'] is True
    assert f['explicit_colours'][0]['colour'] == '#FF0000'
    assert vs['cardTotal']['formatting']['alt_text'].startswith('Card showing') and vs['cardTotal']['formatting']['title_text'] == 'Total spend, YTD'
    assert vs['cardTotal']['formatting']['font_sizes'] == [28]
    bs = c['report_bindings']
    assert len(bs) == 12 and sum(1 for b in bs if b['resolution'] == 'UNRESOLVED') == 1
    un = next(b for b in bs if b['resolution'] == 'UNRESOLVED')
    assert un['property'] == 'Does Not Exist' and un['visual'] == 'budgetTable'
    hl = next(b for b in bs if b['kind'] == 'hierarchy_level')
    assert hl['hierarchy'] == 'Calendar' and hl['level'] == 'Month' and hl['resolved_object_id'] == c['hierarchies'][0]['id']
    agg = next(b for b in bs if b['kind'] == 'aggregation')
    assert agg['function'] == 0 and agg['resolution'] == 'RESOLVED'
    measure_ids = {m['id'] for m in c['measures']}
    assert all(b['resolved_object_id'] in measure_ids for b in bs if b['kind'] == 'measure' and b['resolution'] == 'RESOLVED')
    assert {fl['level'] for fl in c['report_filters']} == {'report', 'page', 'visual'} and all(fl['resolution'] == 'RESOLVED' for fl in c['report_filters'])
    assert c['report_bookmarks'][0]['target_page'] == 'overview'
    assert len(c['report_themes'][0]['data_colors']) == 8 and c['reports'][0]['custom_theme'] == 'ContosoFinance'
    assert c['reports'][0]['dataset_reference']['byPath']['path'].endswith('Finance.SemanticModel')


@case('core: evidence refs point at real files and lines')
def t_core_evidence():
    c = load(CORE)
    san = PK / 'sanitised'
    for section in ('tables', 'columns', 'measures', 'relationships', 'report_visuals', 'report_bindings'):
        for rec in c[section]:
            assert rec['evidence'], f'{section} record without evidence'
            for e in rec['evidence']:
                assert (san / e['file']).exists(), e['file']
    m = next(x for x in c['measures'] if x['name'] == 'Amount YTD')
    line = int(m['evidence'][0]['locator'].split(':')[1])
    text = (san / m['evidence'][0]['file']).read_text(encoding='utf-8').splitlines()[line - 1]
    assert "measure 'Amount YTD'" in text, text


@case('core: capture pack merges statistics, adds deployed-only objects and records drift')
def t_core_capture():
    run(S / 'build_evidence_core.py', PK, CORE_CAP, '--capture', FX / 'capture')
    c = load(CORE_CAP)
    assert len(c['tables']) == 8 and 'ArchivedNotes' in {t['name'] for t in c['tables']}
    assert len(c['measures']) == 9 and len(c['relationships']) == 8
    fact = next(t for t in c['tables'] if t['name'] == 'FactGL')
    assert fact['statistics']['row_count'] == 2450000 and fact['capture']['storagemode'] == 'Import'
    jid = next(x for x in c['columns'] if x['name'] == 'JournalId')
    assert jid['statistics']['cardinality'] == 2450000 and jid['statistics']['dictionary_size'] == 61000000
    rt = {r['test_id']: r for r in c['runtime_evidence']}
    assert rt['T-REL-03-ORPHANS']['status'] == 'FAIL' and rt['T-REL-03-ORPHANS']['result'] == '417'
    assert any('capture' in (d.get('file') or '') and 'ArchivedNotes' in json.dumps(d) for d in c['diagnostics'])
    ta = next(m for m in c['measures'] if m['name'] == 'Total Amount')
    assert len(ta['evidence']) == 2 and 'measures.csv' in ta['evidence'][1]['file']
    cap = next(a for a in c['adapters'] if a['adapter'] == 'capture-pack')
    assert cap['coverage_status'] == 'FULL_BY_ADAPTER' and cap['added']['tables'] == 1


@case('capture tests: generator emits one orphan and one blank-key test per relationship plus key and date tests')
def t_tests_generator():
    out = TMP / 'tests.dax'
    run(S / 'generate_capture_tests.py', CORE, out)
    dax = out.read_text(encoding='utf-8')
    assert dax.count('"test_id", "T-REL-') == 13 and 'T-REL-07-M2M-OVERLAP' in dax
    assert 'T-KEY-01-UNIQUE' in dax and 'T-DATE-01-GAPS' in dax and 'T-DATE-01-DUPDATES' in dax
    assert 'EVALUATE\nVAR __tests =\nUNION(' in dax and dax.count('EVALUATE') == 1 and 'T-CTRL-01' in dax
    # each expression appears once: the status is derived from the result column, not by evaluating the test again
    orphan = "COUNTROWS(EXCEPT(FILTER(ALL('FactGL'[DateKey]), NOT ISBLANK('FactGL'[DateKey])), ALL('DimDate'[DateKey]))) + 0"
    assert dax.count(orphan) == 1 and 'LOOKUPVALUE' not in dax and '__r' not in dax
    assert '"status", SWITCH(TRUE(), [kind] = "INVENTORY", "RECORDED", [result] = [expected], "PASS", [kind] = "REVIEW", "REVIEW", "FAIL")' in dax
    # blank keys are a question, row counts are inventory, and neither can report PASS by construction
    assert dax.count('"kind", "REVIEW"') == 6 and dax.count('"kind", "INVENTORY"') == dax.count('"test_id", "T-ROWS-') and '>= 0' not in dax
    # uniqueness compares rows with distinct values; comparing a column's distinct values with themselves can only be zero
    assert "COUNTROWS(ALLNOBLANKROW('DimDate')) - COUNTROWS(ALLNOBLANKROW('DimDate'[DateKey]))" in dax and 'DISTINCT(ALL(' not in dax
    one = TMP / 'tests-factgl.dax'
    run(S / 'generate_capture_tests.py', CORE, one, '--only', 'FactGL')
    od = one.read_text(encoding='utf-8')
    assert 'limited to: FactGL' in od and 'FactBudget[' not in od.split('// Control totals')[0].replace('-> ', '') and 'T-ROWS' in od and od.count('"test_id", "T-ROWS-') == 1


# --------------------------------------------------------------------------- handover
@case('handover: dead objects, change impact, trust ladder, glossary meanings and rename map derive from the core')
def t_handover():
    out = TMP / 'handover'
    run(S / 'derive_handover.py', CORE, out)
    h = load(out / 'handover.json')
    assert h['report_coverage'] == 'SUPPLIED'
    dead = {(d['kind'], d['name']) for d in h['dead_objects']}
    assert dead >= {('measure', '[Total Amount Copy]'), ('measure', '[Variance %]'), ('column', 'DimUser[Name]'), ('column', 'FactGL[JournalId]'), ('column', 'FactGL[Amount Band]'),
                    ('query', 'GL Staging'), ('page', 'Account tooltip')}, dead
    assert ('measure', '[Total Amount]') not in dead and ('measure', '[Budget Amount]') not in dead and ('column', 'DimDate[Date]') not in dead
    assert all(d['caveat'] for d in h['dead_objects'])
    imp = h['change_impact']
    assert imp[0]['kind'] == 'table' and imp[0]['name'] == 'FactGL'
    ta = next(x for x in imp if x['name'] == '[Total Amount]')
    assert set(ta['transitive_measures']) == {'[Amount YTD]', '[Amount PY]', '[Variance vs Budget]', '[Variance %]'}, ta['transitive_measures']
    assert any(r['kind'] == 'visual' for r in ta['direct_references']) and any(r['via'] == 'filter' for r in ta['direct_references'])
    amt = next(x for x in imp if x['name'] == 'FactGL[Amount]')
    assert '[Amount YTD]' in amt['transitive_measures'] and amt['blast_radius']['remove'] >= 6
    ladder = {l['name']: l['rung'] for l in h['trust_ladder']}
    assert ladder['[Total Amount]'] == 'DEFINED' and ladder['[Amount YTD]'] == 'UNDEFINED'
    gl = {g['name']: g for g in h['glossary_stubs']}
    assert gl['Amount YTD']['derived_meaning'] == '[Total Amount] year to date' and gl['Variance vs Budget']['derived_meaning'] == '[Total Amount] less [Budget Amount]'
    assert gl['Total Amount']['derived_meaning'] == 'Sum of FactGL[Amount]' and gl['Variance %']['derived_meaning'] is None and gl['Line Count']['derived_meaning'] == 'Row count of FactGL'
    assert 'Management Overview / cardTotal' in gl['Total Amount']['used_in'] and gl['Total Amount']['plain_english'] is None and gl['Total Amount']['status'] == 'INFERRED'
    rm = {(r['kind'], r['current']): r for r in h['rename_map']}
    assert rm[('measure', '[Total Amount Copy]')]['proposed'] is None
    assert rm[('column', 'FactGL[PostingDateKey]')]['prefer_description_or_folder'] is True
    assert (out / 'handover.md').read_text(encoding='utf-8').count('## ') == 5


@case('handover: capture merge moves a control-tested measure to RECONCILED and proposes a prefix for the drifted table')
def t_handover_capture():
    out = TMP / 'handover-capture'
    run(S / 'derive_handover.py', CORE_CAP, out)
    h = load(out / 'handover.json')
    ladder = {l['name']: l for l in h['trust_ladder']}
    assert ladder['[Total Amount]']['rung'] == 'RECONCILED' and ladder['[Total Amount]']['control_totals_passed'] == ['T-CTRL-01']
    assert any(r['current'] == 'ArchivedNotes' and r['proposed'] == 'FactArchivedNotes' for r in h['rename_map'])
    assert ('measure', '[Orphan Measure]') in {(d['kind'], d['name']) for d in h['dead_objects']}


@case('handover: with no report supplied, coverage is NONE and dead-object reasons do not mention visuals')
def t_handover_no_report():
    out = TMP / 'handover-bim'
    if not (TMP / 'bim-core.json').exists():
        src = TMP / 'bim-src'
        src.mkdir(exist_ok=True)
        shutil.copy(FX / 'synthetic-model.bim', src / 'model.bim')
        run(S / 'prepare_review_pack.py', src, TMP / 'bim-pack', '--no-gitleaks')
        run(S / 'build_evidence_core.py', TMP / 'bim-pack', TMP / 'bim-core.json')
    run(S / 'derive_handover.py', TMP / 'bim-core.json', out)
    h = load(out / 'handover.json')
    assert h['report_coverage'] == 'NONE' and 'no report was supplied' in h['caveat']
    assert all('visual' not in d['reason'] for d in h['dead_objects'] if d['kind'] == 'measure')


# --------------------------------------------------------------------------- maps
@case('maps: all outputs written; bus matrix, shape, unresolved binding and filter directions rendered')
def t_maps():
    run(S / 'generate_maps.py', CORE, MAPS)
    files = {p.name for p in MAPS.iterdir()}
    assert files >= {'bus-matrix.md', 'bus-matrix.json', 'model-topology.mmd', 'filter-propagation.mmd', 'hierarchies.mmd', 'date-roles.mmd', 'query-lineage.mmd', 'dax-dependencies.mmd', 'report-bindings.mmd', 'model-graph.json'}, files
    bm = load(MAPS / 'bus-matrix.json')
    assert bm['shape']['value'] == 'TANGLED' and bm['shape']['ambiguous_pairs'] == 3 and bm['shape']['fact_count'] == 2
    conformed = {d['name']: d['conformed_across'] for d in bm['dimensions']}
    assert conformed['DimDate'] == 2 and conformed['DimAccount'] == 2
    md = (MAPS / 'bus-matrix.md').read_text(encoding='utf-8')
    assert '| FactGL |' in md and 'active/bidi, inactive' in md and 'Bridges: BridgeSecurity' in md
    topo = (MAPS / 'model-topology.mmd').read_text(encoding='utf-8')
    assert '<-->' in topo and '-.->' in topo and '<br/>' in topo and 'many:many' in topo
    flow = (MAPS / 'filter-propagation.mmd').read_text(encoding='utf-8')
    assert 'both directions' in flow and 'inactive' in flow and 'RLS both' in flow
    rb = (MAPS / 'report-bindings.mmd').read_text(encoding='utf-8')
    assert 'UNRESOLVED' in rb and 'Does_Not_Exist' in rb
    graph = load(MAPS / 'model-graph.json')
    assert all(n.get('evidence') is not None for n in graph['nodes'] if n['kind'] in ('table', 'measure', 'visual'))
    assert 'date table' in (MAPS / 'date-roles.mmd').read_text(encoding='utf-8')
    assert 'parameter' in (MAPS / 'query-lineage.mmd').read_text(encoding='utf-8')


@case('maps and core: missing table renders as unresolved placeholder, REL-006 fires, never dropped')
def t_unresolved():
    d = TMP / 'missing-dim'
    if d.exists():
        shutil.rmtree(d)
    shutil.copytree(FX / 'pbip', d)
    (d / 'Finance.SemanticModel' / 'definition' / 'tables' / 'DimAccount.tmdl').unlink()
    pk = TMP / 'missing-dim-pack'
    run(S / 'prepare_review_pack.py', d, pk, '--no-gitleaks')
    core = TMP / 'missing-dim-core.json'
    run(S / 'build_evidence_core.py', pk, core)
    c = load(core)
    assert c['summary']['unresolved_relationships'] == 3 and len(c['relationships']) == 7
    maps = TMP / 'missing-dim-maps'
    run(S / 'generate_maps.py', core, maps)
    topo = (maps / 'model-topology.mmd').read_text(encoding='utf-8')
    assert 'UNRESOLVED' in topo and topo.count('unresolved_DimAccount') >= 3
    chk = TMP / 'missing-dim-checks.json'
    run(S / 'run_structural_checks.py', core, ROOT / 'rules', chk)
    ids = [r['rule_id'] for r in load(chk)['results']]
    assert ids.count('REL-006') == 3 and ids.count('REP-008') >= 3, ids


# --------------------------------------------------------------------------- rules
@case('rules: seeded risks produce the expected CANDIDATE/OBSERVED results with tier and authority')
def t_rules():
    run(S / 'run_structural_checks.py', CORE, ROOT / 'rules', CHECKS)
    d = load(CHECKS)
    assert d['skipped'] == [], d['skipped']
    rs = d['results']
    assert all(r['result_type'] in ('CANDIDATE', 'OBSERVED') for r in rs)
    assert all(r['authority'] and r['tier'] in (1, 2, 3, 4) and r['evidence_refs'] for r in rs)
    ids = [r['rule_id'] for r in rs]
    expect = {'REL-001': 3, 'REL-002': 1, 'REL-003': 1, 'REL-005': 3, 'REL-008': 1, 'REL-009': 1, 'DAX-001': 1, 'DAX-002': 1, 'DAX-005': 1, 'MOD-001': 1,
              'MOD-004': 1, 'MOD-005': 2, 'PERF-001': 1, 'PERF-003': 1, 'PQ-001': 1, 'GOV-004': 1, 'GOV-005': 1, 'GOV-006': 1, 'NAV-002': 1, 'NAV-004': 1,
              'REP-001': 1, 'REP-002': 1, 'REP-003': 1, 'REP-005': 2, 'REP-006': 1, 'REP-008': 1}
    for k, n in expect.items():
        assert ids.count(k) == n, f'{k}: expected {n}, got {ids.count(k)}'
    for absent in ('REL-004', 'REL-006', 'REL-007', 'MOD-002', 'MOD-003', 'MOD-006', 'MOD-008', 'DAX-004', 'DAX-007', 'PERF-002', 'GOV-008', 'REP-010', 'REP-011'):
        assert absent not in ids, absent
    mod4 = [r for r in rs if r['rule_id'] == 'MOD-004']
    assert any('PostingDateKey' in r['message'] for r in mod4)
    rep8 = next(r for r in rs if r['rule_id'] == 'REP-008')
    assert rep8['tier'] == 1 and rep8['severity'] == 'high'
    rel5 = [r for r in rs if r['rule_id'] == 'REL-005']
    assert all(r.get('paths') for r in rel5)
    ta = next(r for r in rs if r['rule_id'] == 'DAX-001')
    assert len(ta['affected_object_ids']) == 2


@case('rules: parallel tables and a measure family that differs only by a literal are found; a performance baseline is then asked for')
def t_rules_families():
    d = TMP / 'families'
    if d.exists():
        shutil.rmtree(d)
    shutil.copytree(FX / 'pbip', d)
    tables = d / 'Finance.SemanticModel' / 'definition' / 'tables'
    gl = (tables / 'FactGL.tmdl').read_text(encoding='utf-8')
    cols = gl[gl.index('\tcolumn Amount\n'):gl.index('\tpartition FactGL = m')]
    (tables / 'FactGL_B.tmdl').write_text('table FactGL_B\n\tlineageTag: t-factgl-b\n\n' + cols + '\tpartition FactGL_B = m\n\t\tmode: import\n\t\tsource = #table({}, {})\n', encoding='utf-8')
    fb = tables / 'FactBudget.tmdl'
    fam = ''.join(f"\tmeasure 'Budget - {n}' = CALCULATE([Budget Amount], DimAccount[Name] = \"{n}\")\n\t\tformatString: #,0\n\n" for n in ('Travel', 'Payroll', 'Rent'))
    fb.write_text(fb.read_text(encoding='utf-8').replace('\tlineageTag: t-factbudget\n\n', '\tlineageTag: t-factbudget\n\n' + fam, 1), encoding='utf-8')
    pk = TMP / 'families-pack'
    run(S / 'prepare_review_pack.py', d, pk, '--no-gitleaks')
    core = TMP / 'families-core.json'
    run(S / 'build_evidence_core.py', pk, core)
    c = load(core)
    assert c['diagnostics'] == [] and len(c['tables']) == 8 and len(c['measures']) == 11, (c['diagnostics'], len(c['tables']), len(c['measures']))
    chk = TMP / 'families-checks.json'
    run(S / 'run_structural_checks.py', core, ROOT / 'rules', chk)
    rs = load(chk)['results']
    par = [r for r in rs if r['rule_id'] == 'MOD-008']
    assert len(par) == 1 and 'FactGL, FactGL_B' in par[0]['message'] and 'append into one table' in par[0]['message'] and par[0]['tier'] == 3 and par[0]['result_type'] == 'CANDIDATE', par
    fam_r = [r for r in rs if r['rule_id'] == 'DAX-007']
    assert len(fam_r) == 1 and len(fam_r[0]['affected_object_ids']) == 3 and '[Budget - Travel]' in fam_r[0]['message'], fam_r
    assert not [r for r in rs if r['rule_id'] == 'DAX-001' and 'Budget -' in r['message']], 'a literal family is not a set of exact duplicates'
    rep = TMP / 'families-check.md'
    run(S / 'render_check_report.py', core, chk, rep)
    md = rep.read_text(encoding='utf-8')
    assert 'No performance baseline. Before any remodel' in md and 'full refresh duration' in md and 'MOD-008' in md and 'DAX-007' in md


@case('rules: capture statistics enable PERF-002, PERF-004 and GOV-008')
def t_rules_capture():
    out = TMP / 'checks-capture.json'
    run(S / 'run_structural_checks.py', CORE_CAP, ROOT / 'rules', out)
    ids = [r['rule_id'] for r in load(out)['results']]
    assert 'PERF-002' in ids and 'GOV-008' in ids and 'DAX-004' not in ids, ids


@case('rules: family subset runs only those families')
def t_rules_subset():
    out = TMP / 'checks-rel.json'
    run(S / 'run_structural_checks.py', CORE, ROOT / 'rules', out, '--families', 'REL')
    assert {r['family'] for r in load(out)['results']} == {'REL'}


# --------------------------------------------------------------------------- other fixtures
@case('bim: TMSL fixture runs end to end')
def t_bim():
    src = TMP / 'bim-src'
    src.mkdir(exist_ok=True)
    shutil.copy(FX / 'synthetic-model.bim', src / 'model.bim')
    pk = TMP / 'bim-pack'
    run(S / 'prepare_review_pack.py', src, pk, '--no-gitleaks')
    core = TMP / 'bim-core.json'
    run(S / 'build_evidence_core.py', pk, core)
    c = load(core)
    assert c['models'][0]['format'] == 'tmsl' and len(c['tables']) == 6 and len(c['relationships']) == 7 and all(r['resolution'] == 'RESOLVED' for r in c['relationships'])
    assert c['measures'] and c['roles'] and c['hierarchies'] and c['partitions']
    chk = TMP / 'bim-checks.json'
    run(S / 'run_structural_checks.py', core, ROOT / 'rules', chk)
    assert load(chk)['skipped'] == []
    run(S / 'generate_maps.py', core, TMP / 'bim-maps')


@case('legacy report: single-file report.json with stringified config yields pages, visuals, bindings and formatting')
def t_legacy():
    pk = TMP / 'legacy-pack'
    run(S / 'prepare_review_pack.py', FX / 'legacy-report', pk, '--no-gitleaks')
    core = TMP / 'legacy-core.json'
    run(S / 'build_evidence_core.py', pk, core)
    c = load(core)
    assert len(c['report_pages']) == 1 and c['report_pages'][0]['display_name'] == 'Legacy page'
    v = c['report_visuals'][0]
    assert v['visual_type'] == 'columnChart' and v['position']['width'] == 400 and v['formatting']['title_text'] == 'Spend by account' and v['formatting']['value_axis_start'] == 100
    assert {(b['kind'], b['entity'], b['property']) for b in c['report_bindings']} == {('column', 'DimAccount', 'Name'), ('measure', 'FactGL', 'Total Amount')}
    assert any(a['adapter'] == 'pbir-legacy-report-json' and a['coverage_status'] == 'PARTIAL' for a in c['adapters'])
    chk = TMP / 'legacy-checks.json'
    run(S / 'run_structural_checks.py', core, ROOT / 'rules', chk)
    rep2 = [r for r in load(chk)['results'] if r['rule_id'] == 'REP-002']
    assert rep2 and rep2[0]['severity'] == 'high'


# --------------------------------------------------------------------------- coverage
@case('coverage: client requirements and benchmarks classify separately; only requirements and confirmed benchmarks are firm')
def t_coverage():
    out = TMP / 'coverage'
    run(S / 'match_coverage.py', CORE_CAP, ROOT / 'templates' / 'requirements.example.json', out)
    c = load(out / 'coverage.json')
    assert c['status'] == 'OK' and c['report_coverage'] == 'SUPPLIED'
    assert c['summary'] == {'requirements': 6, 'benchmarks_in_scope': 0, 'benchmarks_unconfirmed': 1, 'benchmarks_out_of_scope': 1}, c['summary']
    rows = {r['ref']: r for r in c['rows']}
    assert rows['R-001']['status'] == 'COVERED' and rows['R-001']['matched_measure'] == '[Amount YTD]' and rows['R-001']['match_confidence'] == 'CANDIDATE'
    assert rows['R-002']['status'] == 'COVERED' and rows['R-002']['match_basis'] == 'EXACT_NAME' and 'overview / budgetTable' in rows['R-002']['surfaced_in']
    assert rows['R-003']['status'] == 'DEFINED_NOT_SURFACED'
    assert rows['R-004']['matched_measure'] == '[Amount PY]' and rows['R-004']['match_score'] == 1.0
    assert rows['R-005']['status'] == 'NOT_FEASIBLE' and rows['R-005']['missing_dimensions'] == ['Employee']
    assert rows['R-006']['status'] == 'ABSENT' and rows['R-006']['control_evidence'][0]['test_id'] == 'T-CTRL-01'
    b = rows['B-001']
    assert b['record'] == 'benchmark' and b['firm'] is False and b['applicability'] == 'UNCONFIRMED' and b['status'] == 'NOT_FEASIBLE'
    assert b['provenance'] == 'WEB_RESEARCH' and b['basis'] == 'PROPOSED' and b['checked_date'] == '2026-09-17' and b['source_reference']
    assert b['typical_owner_role'] == 'Procurement lead' and b['accountable_role'] is None
    assert 'B-002' not in rows and c['out_of_scope'][0]['ref'] == 'B-002' and 'payables subledger' in c['out_of_scope'][0]['applicability_note']
    reqs = [r for r in c['rows'] if r['record'] == 'requirement']
    assert len(reqs) == 6 and all(r['firm'] and r['provenance'] == 'SUPPLIED' and r['accountable_role'] and not r['typical_owner_role'] for r in reqs)
    assert rows['R-006']['control_level'] and rows['R-006']['acceptance_criteria']
    assert c['counts'] == {'COVERED': 3, 'DEFINED_NOT_SURFACED': 1, 'ABSENT': 1, 'NOT_FEASIBLE': 2} and c['firm_counts']['NOT_FEASIBLE'] == 1, (c['counts'], c['firm_counts'])
    assert set(c['unconfirmed_matches']) == {'R-001', 'R-004'}
    assert rows['R-005']['missing_data'] == ['payroll'] and rows['R-002']['required_data'] == {'budget': ['FactBudget']} and rows['R-001']['audience'] == 'management'
    assert c['context'].startswith('Privately owned') and list(c['by_stage']) == ['Plan', 'Spend', 'Control'] and c['by_audience']['management'] == {'firm': 6, 'firm_covered': 3, 'unconfirmed': 1}
    bos = c['build_or_source']
    assert [b['ref'] for b in bos['build_now']] == ['R-006'] and [b['ref'] for b in bos['surface_now']] == ['R-003'] and bos['unexplained'] == []
    assert [(n['item'], n['kind'], len(n['unlocks_firm']), len(n['unlocks_if_confirmed'])) for n in bos['needs_sourcing']] == [('Employee', 'dimension', 1, 0), ('payroll', 'data', 1, 0), ('Supplier', 'dimension', 0, 1)], bos['needs_sourcing']
    md = (out / 'coverage.md').read_text(encoding='utf-8')
    assert 'Client requirements: **6**' in md and 'Benchmarks: **2** (0 confirmed in scope, 1 unconfirmed, 1 out of scope)' in md
    assert 'Information Strategy and Data Lineage' in md and 'benchmark unconfirmed' in md and '| B-001 | benchmark, unconfirmed |' in md and 'typical: Procurement lead' in md
    assert 'Out of scope, noted and not classified: B-002 Days payable outstanding' in md and 'checked 2026-09-17' in md
    assert '## Build or source' in md and 'By stage: Plan 1/3 covered -> Spend 2/2 covered, 1 unconfirmed benchmark(s) -> Control 0/1 covered' in md and 'payroll (data)' in md, md[:1500]


@case('coverage: reviewer-confirmed match overrides the matcher; no report means COVERED cannot be claimed; bad file is rejected')
def t_coverage_edges():
    req = load(ROOT / 'templates' / 'requirements.example.json')
    req['requirements'][0]['matched_measure'] = 'Total Amount'
    p = TMP / 'req-confirmed.json'
    p.write_text(json.dumps(req), encoding='utf-8')
    run(S / 'match_coverage.py', CORE, p, TMP / 'coverage-confirmed')
    r = {x['ref']: x for x in load(TMP / 'coverage-confirmed' / 'coverage.json')['rows']}
    assert r['R-001']['matched_measure'] == '[Total Amount]' and r['R-001']['match_basis'] == 'REVIEWER_CONFIRMED' and r['R-001']['match_confidence'] == 'CONFIRMED'
    req['requirements'][0]['matched_measure'] = 'NONE'
    pn = TMP / 'req-rejected.json'
    pn.write_text(json.dumps(req), encoding='utf-8')
    run(S / 'match_coverage.py', CORE, pn, TMP / 'coverage-rejected')
    cr = load(TMP / 'coverage-rejected' / 'coverage.json')
    rj = {x['ref']: x for x in cr['rows']}['R-001']
    assert rj['status'] == 'ABSENT' and rj['matched_measure'] is None and rj['match_basis'] == 'REVIEWER_REJECTED' and 'R-001' not in cr['unconfirmed_matches'], rj
    run(S / 'match_coverage.py', TMP / 'bim-core.json', ROOT / 'templates' / 'requirements.example.json', TMP / 'coverage-bim')
    cb = load(TMP / 'coverage-bim' / 'coverage.json')
    assert cb['report_coverage'] == 'NONE' and cb['counts']['COVERED'] == 0 and any(x['note'] for x in cb['rows'] if x['matched_measure'])
    bad = {'requirements_version': '2.0.0', 'source': {}, 'requirements': [{'requirement_id': 'R-1', 'kpi': 'x', 'basis': 'OBSERVED'}], 'benchmarks': [{'benchmark_id': 'B-001', 'kpi': 'y', 'applicability': 'MAYBE', 'provenance': 'GUESS'}]}
    pb = TMP / 'req-bad.json'
    pb.write_text(json.dumps(bad), encoding='utf-8')
    res = run(S / 'match_coverage.py', CORE, pb, TMP / 'coverage-bad')
    assert res.returncode == 2 and 'INVALID_REQUIREMENTS' in res.stdout
    inferred = load(ROOT / 'templates' / 'requirements.example.json')
    inferred['benchmarks'][0]['accountable_role'] = 'Head of Procurement'
    pi = TMP / 'req-inferred-owner.json'
    pi.write_text(json.dumps(inferred), encoding='utf-8')
    res2 = run(S / 'match_coverage.py', CORE, pi, TMP / 'coverage-inferred-owner')
    assert res2.returncode == 2 and 'never accountable_role' in res2.stdout, 'a benchmark must not assign ownership at the client'
    legacy = {'requirements_version': '1.1.0', 'source': {}, 'rows': [{'requirement_id': 'R-001', 'kpi': 'x', 'provenance': 'SUPPLIED', 'basis': 'OBSERVED'}]}
    pl = TMP / 'req-legacy.json'
    pl.write_text(json.dumps(legacy), encoding='utf-8')
    res3 = run(S / 'match_coverage.py', CORE, pl, TMP / 'coverage-legacy')
    assert res3.returncode == 2 and 'earlier single-list format' in res3.stdout


# --------------------------------------------------------------------------- diff and renderer
def _previous_fixture():
    d = TMP / 'previous'
    if d.exists():
        return d
    shutil.copytree(FX / 'pbip', d)
    rel = d / 'Finance.SemanticModel' / 'definition' / 'relationships.tmdl'
    rel.write_text(rel.read_text(encoding='utf-8').replace('relationship 1a2b3c4d-0000-0000-0000-000000000001\n\tcrossFilteringBehavior: bothDirections\n', 'relationship 1a2b3c4d-0000-0000-0000-000000000001\n'), encoding='utf-8')
    fg = d / 'Finance.SemanticModel' / 'definition' / 'tables' / 'FactGL.tmdl'
    t = fg.read_text(encoding='utf-8')
    start, end = t.index("\tmeasure 'Amount PY' ="), t.index("\tmeasure 'Total Amount Copy'")
    t = t[:start] + t[end:]
    t = t.replace("measure 'Variance %' =", "measure 'Variance Pct' =")
    fg.write_text(t, encoding='utf-8')
    vis = d / 'Finance.Report' / 'definition' / 'pages' / 'overview' / 'visuals' / 'trendLine' / 'visual.json'
    vis.write_text(vis.read_text(encoding='utf-8').replace('"start":{"expr":{"Literal":{"Value":"500000L"}}},', ''), encoding='utf-8')
    return d


@case('diff: a previous version of the model yields added, changed and renamed objects and a rule delta')
def t_diff():
    d = _previous_fixture()
    pk = TMP / 'previous-pack'
    run(S / 'prepare_review_pack.py', d, pk, '--no-gitleaks')
    pcore = TMP / 'previous-core.json'
    run(S / 'build_evidence_core.py', pk, pcore)
    pchecks = TMP / 'previous-checks.json'
    run(S / 'run_structural_checks.py', pcore, ROOT / 'rules', pchecks)
    out = TMP / 'diff'
    run(S / 'diff_evidence_cores.py', pcore, CORE, out, '--previous-checks', pchecks, '--current-checks', CHECKS)
    dj = load(out / 'diff.json')
    assert dj['identity']['same_model_name'] and dj['identity']['definition_changed']
    m = dj['sections']['measures']
    assert [a['label'] for a in m['added']] == ['[Amount PY]'] and m['removed'] == []
    assert m['probable_renames'] and m['probable_renames'][0]['from'] == '[Variance Pct]' and m['probable_renames'][0]['to'] == '[Variance %]'
    r = dj['sections']['relationships']['changed']
    assert len(r) == 1 and r[0]['changes']['cross_filtering_behavior'] == {'before': 'oneDirection', 'after': 'bothDirections'}
    v = dj['sections']['report_visuals']['changed']
    assert len(v) == 1 and v[0]['changes'].get('formatting.value_axis_start') == {'before': None, 'after': 500000}
    assert dj['filter_analysis']['ambiguous_pairs_before'] == 0 and dj['filter_analysis']['ambiguous_pairs_after'] == 3
    new_ids = [x['rule_id'] for x in dj['checks']['new']]
    res_ids = [x['rule_id'] for x in dj['checks']['resolved']]
    assert 'REL-001' in new_ids and new_ids.count('REL-005') == 3 and 'REP-002' in new_ids and 'DAX-002' not in new_ids, new_ids
    assert res_ids == ['REP-008'], res_ids
    md = (out / 'diff.md').read_text(encoding='utf-8')
    assert 'probable rename: [Variance Pct] -> [Variance %]' in md and 'ambiguous table pairs: 0 -> 3' in md
    classes = [b['class'] for b in dj['breaking']]
    assert 'FILTER_PATH_CHANGED' in classes and 'DEFINITION_CHANGED' not in classes and 'REMOVED_IN_USE' not in classes, classes
    assert '## Changes that can alter numbers or break reports' in md and '**Filter path changed**' in md and 'changed in cross_filtering_behavior' in md


@case('renderer: check report carries every skeleton section, rule results by tier, inventories and the diff')
def t_render():
    out = TMP / 'handover'
    if not (out / 'handover.json').exists():
        run(S / 'derive_handover.py', CORE, out)
    rep = TMP / 'check-report.md'
    run(S / 'render_check_report.py', CORE, CHECKS, rep, '--handover', out, '--maps', MAPS, '--diff', TMP / 'diff', '--posture', 'client-engagement')
    md = rep.read_text(encoding='utf-8')
    for h in ('## 1. What this is', '## 2. Bus matrix and shape', '## 3. Findings by tier', '## 4. Naming and navigation', '## 5. Governance and quality smells', '## 6. Report design',
              '## 7. Next rung on each ladder', '## Since the previous review', '## 12. Open items and what would close them', '## Appendix A. Inventories', '## Appendix B. Matrices'):
        assert h in md, h
    assert 'Posture: **client-engagement**' in md and 'Capture pack: not supplied' in md and 'NOT_RUN' in md
    assert '### Tier 1 - correctness' in md and '### Tier 4 - presentation' in md and 'No reviewer findings supplied yet' in md
    assert '| Fact \\ Dimension |' in md and 'Shape: **TANGLED**' in md
    assert '| FactGL | fact |' in md and '### Date roles' in md and 'inactive role (needs USERELATIONSHIP)' in md
    assert 'one row per combination of Date, PostingDate, Account' in md
    assert '\n### measures' in md and '\n## measures' not in md
    assert 'budgetTable -> FactGL.Does Not Exist' in md
    rep2 = TMP / 'check-report-findings.md'
    good = TMP / 'good.json'
    if not good.exists():
        good.write_text(json.dumps({'findings': [_finding(load(CORE))]}), encoding='utf-8')
    run(S / 'render_check_report.py', CORE, CHECKS, rep2, '--handover', out, '--maps', MAPS, '--findings', good)
    md2 = rep2.read_text(encoding='utf-8')
    assert '**REL-001-03** (review, DERIVED, test NOT_RUN)' in md2 and 'No reviewer findings supplied yet' not in md2 and '1 finding(s) untested: REL-001-03' in md2


# --------------------------------------------------------------------------- ladders, passport, understand, target-design
@case('ladders: placement is the highest contiguous satisfied rung; suggestions are triggered and VERIFY items flagged')
def t_ladders():
    hc = TMP / 'handover-capture'
    if not (hc / 'handover.json').exists():
        run(S / 'derive_handover.py', CORE_CAP, hc)
    cc = TMP / 'checks-capture.json'
    if not cc.exists():
        run(S / 'run_structural_checks.py', CORE_CAP, ROOT / 'rules', cc)
    out = TMP / 'ladders'
    run(S / 'place_ladders.py', CORE_CAP, cc, hc, out, '--coverage', TMP / 'coverage', '--maps', MAPS)
    l = load(out / 'ladders.json')
    assert l['ladders']['architecture']['current'] == 0 and l['ladders']['architecture']['next'].startswith('A1')
    assert l['ladders']['dax']['current'] == 0 and l['ladders']['dax']['rungs'][1]['satisfied'] and l['ladders']['dax']['rungs'][2]['satisfied']
    assert l['ladders']['functional']['current'] == 2 and l['ladders']['functional']['next'].startswith('F3')
    titles = [s_['title'] for s_ in l['suggestions']]
    assert any('Single-direction star' in t for t in titles) and any('Incremental refresh' in t for t in titles) and any('DIVIDE' in t for t in titles)
    assert not any('Calculation group' in t for t in titles), 'calc group already present; must not be suggested'
    assert all(s_['trigger'] and s_['prerequisite'] and s_['effort'] in ('S', 'M', 'L') for s_ in l['suggestions'])
    verify = [s_ for s_ in l['suggestions'] if s_['stability'] == 'VERIFY']
    assert verify and all(s_['currency'] for s_ in verify) and any('Direct Lake' in s_['title'] for s_ in verify)
    # without capture and coverage: no incremental-refresh trigger, functional F4 unplaceable
    run(S / 'place_ladders.py', CORE, CHECKS, TMP / 'handover', TMP / 'ladders-plain', '--maps', MAPS)
    lp = load(TMP / 'ladders-plain' / 'ladders.json')
    assert not any('Incremental refresh' in s_['title'] for s_ in lp['suggestions']) and lp['ladders']['functional']['rungs'][3]['note']


@case('passport: statuses derive from evidence; a capture pack changes them and the delta says how')
def t_passport():
    p1 = TMP / 'passport-plain'
    run(S / 'build_passport.py', CORE, CHECKS, TMP / 'handover', p1)
    a = load(p1 / 'passport.json')
    st = {e['element']: e['status'] for e in a['elements']}
    assert st['Grain'] == 'NOT_TESTED' and st['Storage and performance'] == 'INSUFFICIENT_EVIDENCE' and st['Decision coverage'] == 'INSUFFICIENT_EVIDENCE' and st['Report binding'] == 'MATERIAL_CONCERN'
    assert a['delta'] is None and a['identity']['definition_sha256'] and a['identity']['capture_pack'] is False and 'score' not in json.dumps(a['elements']).lower()
    p2 = TMP / 'passport-capture'
    run(S / 'build_passport.py', CORE_CAP, TMP / 'checks-capture.json', TMP / 'handover-capture', p2, '--coverage', TMP / 'coverage', '--ladders', TMP / 'ladders', '--previous', p1 / 'passport.json')
    b = load(p2 / 'passport.json')
    st2 = {e['element']: e['status'] for e in b['elements']}
    assert st2['Grain'] == 'SUPPORTED' and st2['Relationships'] == 'MATERIAL_CONCERN' and st2['Evidence coverage'] == 'SUPPORTED' and st2['Decision coverage'] == 'CONCERN'
    changes = {c['element']: (c['before'], c['after']) for c in b['delta']['changes']}
    assert changes['Relationships'] == ('CONCERN', 'MATERIAL_CONCERN') and changes['Grain'] == ('NOT_TESTED', 'SUPPORTED') and b['delta']['definition_changed'] is False
    md = (p2 / 'passport.md').read_text(encoding='utf-8')
    assert '| Previous |' in md and 'Relationships CONCERN -> MATERIAL_CONCERN' in md


@case('passport: a capture pack with no definition files never reports evidence coverage as supported')
def t_passport_capture_only():
    pk = TMP / 'capture-only-pack'
    run(S / 'prepare_review_pack.py', FX / 'capture', pk, '--no-gitleaks')
    assert load(pk / 'manifest.json')['status'] == 'READY'
    core = TMP / 'capture-only-core.json'
    run(S / 'build_evidence_core.py', pk, core, '--capture', FX / 'capture')
    c = load(core)
    assert c['models'][0]['format'] == 'capture-pack' and len(c['tables']) == 8 and not c['reports'] and not c['queries']
    chk = TMP / 'capture-only-checks.json'
    run(S / 'run_structural_checks.py', core, ROOT / 'rules', chk)
    ho = TMP / 'capture-only-handover'
    run(S / 'derive_handover.py', core, ho)
    pp = TMP / 'capture-only-passport'
    run(S / 'build_passport.py', core, chk, ho, pp)
    st = {e['element']: e for e in load(pp / 'passport.json')['elements']}
    assert st['Evidence coverage']['status'] != 'SUPPORTED', st['Evidence coverage']
    assert 'no definition files' in st['Evidence coverage']['rationale'] or st['Evidence coverage']['status'] == 'INSUFFICIENT_EVIDENCE', st['Evidence coverage']
    assert st['Report binding']['status'] == 'INSUFFICIENT_EVIDENCE'


@case('understand renderer: sections 8-11 with handover frame, coverage, gap register, backlog and passport; diff after the passport')
def t_understand():
    rep = TMP / 'understand.md'
    run(S / 'render_understand_report.py', CORE_CAP, TMP / 'checks-capture.json', rep, '--handover', TMP / 'handover-capture', '--maps', MAPS, '--coverage', TMP / 'coverage',
        '--ladders', TMP / 'ladders', '--passport', TMP / 'passport-capture', '--diff', TMP / 'diff')
    md = rep.read_text(encoding='utf-8')
    order = [md.index(h) for h in ('## 7. Next rung', '## 8. Handover', '## 9. Benchmark and coverage', '## 10. Gap register and backlog', '## 11. Model Health Passport', '## Since the previous review', '## 12. Open items')]
    assert order == sorted(order), order
    assert md.index('## Executive assessment') < md.index('## 1. What this is') and '**Proposed disposition for Finance: Remodel.**' in md and 'the reviewer confirms it' in md
    assert '**Keep.**' in md and '**Fix first.**' in md and '**Cannot yet say.**' in md and '**Missing for the decisions.**' in md and '**Next step on each ladder.**' in md
    assert '### Build or source' in md and 'Performance baseline before any remodel' in md
    assert 'Job: **understand** (inheritor)' in md and 'Grain INFERRED as one row per Date, PostingDate, Account' in md and '(conformed)' in md
    assert '### Glossary' in md and '_to write_' in md and '### Trust ladder' in md and 'RECONCILED 1' in md and '### Dead objects' in md and '### Change impact' in md
    assert '| R-005 | Headcount' in md and 'NOT_FEASIBLE' in md and 'benchmark unconfirmed (WEB_RESEARCH)' in md and 'which is UNDEFINED | TRUST' in md
    assert '**Stabilise**' in md and 'REP-008:' in md and '**Standardise**' in md and 'GOV-002 x' in md and '**Enhance**' in md and '(trigger: REL-001 / REL-005 results' in md and '**Extend**' in md and 'Direct Lake' in md
    assert '### Architecture ladder' in md and '| Evidence coverage | SUPPORTED |' in md


@case('visual focus: page purpose from coverage, at most three sketches, descriptive titles, placeholder shapes only, both renderers')
def t_visual_focus():
    import xml.etree.ElementTree as ET
    out = TMP / 'focus'
    r = run(S / 'build_visual_focus.py', CORE, CHECKS, out, '--coverage', TMP / 'coverage', '--limit', '9')
    assert r.returncode == 0, r.stderr
    d = load(out / 'visual-focus.json')
    assert d['status'] == 'OK' and d['basis'] == 'PROPOSED' and d['limit'] == 3 and len(d['focus']) == 2, (d['status'], d['limit'], len(d['focus']))
    a, b = d['focus']
    assert (a['visual'], a['visual_type'], b['visual'], b['visual_type']) == ('trendLine', 'lineChart', 'acctBar', 'pieChart'), (a['visual'], b['visual'])
    assert a['before']['value_axis_start'] == 500000 and a['after']['value_axis_start'] == 0 and a['before']['background'] and not a['after']['background']
    assert a['after']['title'] == 'Amount YTD and Amount PY by Month' and a['after']['title_is_proposed'] and b['after']['title'] == 'Total Amount by Account Name', (a['after']['title'], b['after']['title'])
    assert b['after']['type'] == 'sorted bar' and {'REP-001', 'REP-004'} <= {c['rule_id'] for c in b['changes']} and {'REP-002', 'REP-003', 'REP-006'} <= {c['rule_id'] for c in a['changes']}
    assert any(c['rule_id'] == 'REP-007' and not c['drawn'] for c in a['changes'])
    pages = {p['page']: p for p in d['pages']}
    assert {s['ref'] for s in pages['Management Overview']['serves']} == {'R-001', 'R-002', 'R-004'} and pages['Management Overview']['audiences'] == ['management']
    assert pages['Account tooltip']['hidden'] and not pages['Account tooltip']['serves'] and 'Hidden supporting page' in pages['Account tooltip']['remark']
    assert not any(f['page'] == 'Account tooltip' for f in d['focus'])
    for f in d['focus']:
        svg = (out / f['sketch']).read_text(encoding='utf-8')
        ET.fromstring(svg)
        assert 'no client data' in svg and 'not a Power BI render' in svg and 'BEFORE' in svg and 'AFTER' in svg
    assert not (out / 'focus-3.svg').exists()
    assert '#FF0000' in (out / 'focus-1.svg').read_text(encoding='utf-8') and '500,000' in (out / 'focus-1.svg').read_text(encoding='utf-8')
    md = (out / 'visual-focus.md').read_text(encoding='utf-8')
    assert 'does not state a conclusion' in md and '| Management Overview | 4 |' in md and 'Not sketched:' in md
    # without requirements nothing is said about purpose; with no report there is nothing to sketch
    run(S / 'build_visual_focus.py', CORE, CHECKS, TMP / 'focus-noreq')
    assert all('not assessed' in p['remark'] for p in load(TMP / 'focus-noreq' / 'visual-focus.json')['pages'])
    core_nr = load(CORE)
    for k in ('reports', 'report_pages', 'report_visuals', 'report_bindings', 'report_filters', 'report_bookmarks', 'report_themes'):
        core_nr[k] = []
    (TMP / 'core-noreport.json').write_text(json.dumps(core_nr), encoding='utf-8')
    run(S / 'build_visual_focus.py', TMP / 'core-noreport.json', CHECKS, TMP / 'focus-noreport')
    nr = load(TMP / 'focus-noreport' / 'visual-focus.json')
    assert nr['status'] == 'NO_REPORT' and not nr['focus'] and not list((TMP / 'focus-noreport').glob('*.svg'))
    # both renderers
    hand = TMP / 'handover'
    if not (hand / 'handover.json').exists():
        run(S / 'derive_handover.py', CORE, hand)
    rep = TMP / 'reports' / 'check-focus.md'
    rep.parent.mkdir(exist_ok=True)
    run(S / 'render_check_report.py', CORE, CHECKS, rep, '--handover', hand, '--maps', MAPS, '--focus', out)
    cm = rep.read_text(encoding='utf-8')
    assert '### Where to focus (PROPOSED)' in cm and '](../focus/focus-1.svg)' in cm and '#### Sketches (2 of at most 3)' in cm and '##### 1. Management Overview / trendLine' in cm
    assert cm.index('### Where to focus') > cm.index('## 6. Report design') and cm.index('### Where to focus') < cm.index('## 7. Next rung')
    plain = TMP / 'check-nofocus.md'
    run(S / 'render_check_report.py', CORE, CHECKS, plain, '--handover', hand, '--maps', MAPS)
    assert 'Run `build_visual_focus.py`' in plain.read_text(encoding='utf-8')
    und = TMP / 'understand-focus.md'
    r = run(S / 'render_understand_report.py', CORE, CHECKS, und, '--handover', hand, '--maps', MAPS, '--coverage', TMP / 'coverage', '--focus', out)
    assert r.returncode == 0, r.stderr
    um = und.read_text(encoding='utf-8')
    assert '**Report.** 1 of 1 visible page(s) carry a measure matched to a stated requirement; look first at trendLine on Management Overview, acctBar on Management Overview (sketched in section 6).' in um, um[:1800]
    assert '](focus/focus-2.svg)' in um
    rules = {x['id']: x for x in load(ROOT / 'rules' / 'REP.json')['rules']}
    assert rules['REP-004']['name'] == 'Visual without a descriptive title' and 'takeaway' not in rules['REP-004']['authority']


@case('target-design: skeleton derives dispositions, proposed dimensions and TMDL stubs that parse back through the parser')
def t_target_design():
    out = TMP / 'target-design'
    run(S / 'build_target_design.py', CORE_CAP, TMP / 'handover-capture', out, '--coverage', TMP / 'coverage')
    cd = load(out / 'conformed-dimensions.json')['dimensions']
    assert any(d['name'] == 'DimEmployee' and d['basis'] == 'PROPOSED' and 'R-005' in d['change'] for d in cd)
    assert next(d for d in cd if d['name'] == 'DimDate')['used_by_facts'] == ['FactBudget', 'FactGL'] and next(d for d in cd if d['name'] == 'DimDate')['key'] == 'DateKey'
    cat = {m['name']: m for m in load(out / 'measure-catalogue.json')['measures']}
    assert cat['Total Amount Copy']['disposition'] == 'RETIRE' and cat['Variance %']['disposition'] == 'RETIRE_OR_CONFIRM' and cat['Total Amount']['disposition'] == 'RETAIN'
    assert cat['Headcount']['disposition'] == 'PROPOSED' and cat['Headcount']['requires'] == ['Employee'] and 'Ledger control total' not in cat
    assert cat['Variance vs Budget']['definition'].startswith('Actual spend less budget') and cat['Amount YTD']['definition'] == '[Total Amount] year to date', 'candidate matches must not import requirement definitions'
    bm = (out / 'target-bus-matrix.md').read_text(encoding='utf-8')
    assert 'DimEmployee (PROPOSED)' in bm and '| FactGL | x | x |' in bm and 'BridgeSecurity' in bm
    sys.path.insert(0, str(S))
    from tmdl_parser import parse_tmdl
    for f in sorted((out / 'tmdl-stubs').rglob('*.tmdl')):
        objs, _, diag = parse_tmdl(f.read_text(encoding='utf-8'))
        assert objs and not diag, f'{f.name}: {diag}'
    rel = (out / 'tmdl-stubs' / 'relationships.tmdl').read_text(encoding='utf-8')
    assert 'bothDirections' not in rel.replace('was bothDirections', '') and rel.count('relationship proposed-') == 7 and 'PBI_ReviewerBasis' in rel
    fg = (out / 'tmdl-stubs' / 'tables' / 'FactGL.tmdl').read_text(encoding='utf-8')
    assert 'measure Headcount = BLANK()' in fg and 'Total Amount Copy' not in fg and '#table({}, {})' in fg and '/// Sum of signed ledger amount in GBP' in fg


@case('benchmarks: a benchmark becomes a gap only when the client confirms it applies, with a note; research needs a source and a date')
def t_benchmark_applicability():
    base = load(ROOT / 'templates' / 'requirements.example.json')
    # 1. IN_SCOPE by fiat, with no note, is refused
    fiat = json.loads(json.dumps(base))
    fiat['benchmarks'][0]['applicability'] = 'IN_SCOPE'
    p1 = TMP / 'req-fiat.json'
    p1.write_text(json.dumps(fiat), encoding='utf-8')
    r1 = run(S / 'match_coverage.py', CORE_CAP, p1, TMP / 'coverage-fiat')
    assert r1.returncode == 2 and 'needs applicability_note' in r1.stdout
    # 2. confirmed with a note: it is firm, it counts, and the target design proposes the missing dimension
    conf = json.loads(json.dumps(base))
    conf['benchmarks'][0].update(applicability='IN_SCOPE', applicability_note='Confirmed by the Head of FP&A in the scoping call, 2026-09-18')
    p2 = TMP / 'req-confirmed-benchmark.json'
    p2.write_text(json.dumps(conf), encoding='utf-8')
    run(S / 'match_coverage.py', CORE_CAP, p2, TMP / 'coverage-confirmed-benchmark')
    c = load(TMP / 'coverage-confirmed-benchmark' / 'coverage.json')
    b = next(x for x in c['rows'] if x['ref'] == 'B-001')
    assert b['firm'] is True and c['summary']['benchmarks_in_scope'] == 1 and c['firm_counts']['NOT_FEASIBLE'] == 2
    assert '| B-001 | benchmark, confirmed in scope |' in (TMP / 'coverage-confirmed-benchmark' / 'coverage.md').read_text(encoding='utf-8')
    td = TMP / 'target-design-confirmed-benchmark'
    run(S / 'build_target_design.py', CORE_CAP, TMP / 'handover-capture', td, '--coverage', TMP / 'coverage-confirmed-benchmark')
    dims = {d['name']: d for d in load(td / 'conformed-dimensions.json')['dimensions']}
    assert 'DimSupplier' in dims and 'B-001' in dims['DimSupplier']['change']
    plain = {d['name'] for d in load(TMP / 'target-design' / 'conformed-dimensions.json')['dimensions']}
    assert 'DimSupplier' not in plain, 'an unconfirmed benchmark must not drive the target design'
    rep = TMP / 'understand-confirmed-benchmark.md'
    run(S / 'render_understand_report.py', CORE_CAP, TMP / 'checks-capture.json', rep, '--handover', TMP / 'handover-capture', '--coverage', TMP / 'coverage-confirmed-benchmark')
    md = rep.read_text(encoding='utf-8')
    assert '| B-001 | Spend by supplier' in md and 'benchmark unconfirmed' not in md.split('### Backlog')[0].split('### Gap register')[1]
    # 3. web research with no checked date is refused
    stale = json.loads(json.dumps(base))
    stale['benchmarks'][0]['checked_date'] = None
    p3 = TMP / 'req-undated.json'
    p3.write_text(json.dumps(stale), encoding='utf-8')
    r3 = run(S / 'match_coverage.py', CORE_CAP, p3, TMP / 'coverage-undated')
    assert r3.returncode == 2 and 'source_reference and checked_date' in r3.stdout
    # 4. benchmarks alone are allowed, and nothing in them is firm
    only = {'requirements_version': '2.0.0', 'source': base['source'], 'benchmarks': base['benchmarks']}
    p4 = TMP / 'req-benchmarks-only.json'
    p4.write_text(json.dumps(only), encoding='utf-8')
    run(S / 'match_coverage.py', CORE_CAP, p4, TMP / 'coverage-benchmarks-only')
    co = load(TMP / 'coverage-benchmarks-only' / 'coverage.json')
    assert co['summary']['requirements'] == 0 and not any(x['firm'] for x in co['rows'])
    pp = TMP / 'passport-benchmarks-only'
    run(S / 'build_passport.py', CORE_CAP, TMP / 'checks-capture.json', TMP / 'handover-capture', pp, '--coverage', TMP / 'coverage-benchmarks-only')
    st = {e['element']: e['status'] for e in load(pp / 'passport.json')['elements']}
    assert st['Decision coverage'] == 'NOT_TESTED' and st['Open gaps'] != 'MATERIAL_CONCERN', st


@case('build or source: a change of ownership adds investor and lender requirements; data the model lacks is named, ranked, and never read as buildable')
def t_build_or_source():
    base = load(ROOT / 'templates' / 'requirements.example.json')
    pe = json.loads(json.dumps(base))
    pe['source']['context'] = 'Acquired by a private equity sponsor in 2026; leveraged; reporting to the sponsor monthly and to the lender quarterly'
    mk = lambda i, kpi, aud, dims, data, **kw: {'requirement_id': f'R-{i:03d}', 'kpi': kpi, 'basis': 'OBSERVED', 'audience': aud, 'required_dimensions': dims, 'required_data': data, 'locator': 'reporting standard, schedule 2', **kw}
    pe['requirements'] += [mk(7, 'Adjusted EBITDA', 'board_investor', ['Date'], ['cost postings', 'payroll']),
                           mk(8, 'Net debt to EBITDA', 'lender', ['Date'], ['debt facility', 'cost postings']),
                           mk(9, 'Budget phasing by account', 'board_investor', ['Date', 'Account'], ['budget']),
                           mk(10, 'Manual journal share', 'board_investor', ['Date'], ['journal'], feasibility_override='BUILDABLE')]
    p = TMP / 'req-pe.json'
    p.write_text(json.dumps(pe), encoding='utf-8')
    out = TMP / 'coverage-pe'
    run(S / 'match_coverage.py', CORE_CAP, p, out)
    c = load(out / 'coverage.json')
    rows = {r['ref']: r for r in c['rows']}
    assert rows['R-007']['status'] == 'NOT_FEASIBLE' and rows['R-007']['missing_dimensions'] == [] and rows['R-007']['missing_data'] == ['cost postings', 'payroll']
    assert rows['R-008']['status'] == 'NOT_FEASIBLE' and rows['R-009']['status'] == 'ABSENT' and rows['R-009']['required_data'] == {'budget': ['FactBudget']}
    assert rows['R-010']['status'] == 'ABSENT' and rows['R-010']['feasibility_basis'] == 'REVIEWER_CONFIRMED'
    src = c['build_or_source']['needs_sourcing']
    assert src[0]['item'] == 'cost postings' and len(src[0]['unlocks_firm']) == 2 and src[0]['audiences'] == ['board_investor', 'lender'], src[0]
    assert src[1]['item'] == 'payroll' and len(src[1]['unlocks_firm']) == 2, src[1]
    assert {b['ref'] for b in c['build_or_source']['build_now']} == {'R-006', 'R-009', 'R-010'}
    assert c['by_audience']['lender'] == {'firm': 1, 'firm_covered': 0, 'unconfirmed': 0} and c['by_audience']['board_investor']['firm'] == 3
    # the trap this closes: with no required data stated, EBITDA reads as buildable because Date exists
    trap = json.loads(json.dumps(pe))
    trap['requirements'][6]['required_data'] = []
    pt = TMP / 'req-pe-trap.json'
    pt.write_text(json.dumps(trap), encoding='utf-8')
    run(S / 'match_coverage.py', CORE_CAP, pt, TMP / 'coverage-pe-trap')
    assert {r['ref']: r for r in load(TMP / 'coverage-pe-trap' / 'coverage.json')['rows']}['R-007']['status'] == 'ABSENT'
    rep = TMP / 'understand-pe.md'
    run(S / 'render_understand_report.py', CORE_CAP, TMP / 'checks-capture.json', rep, '--handover', TMP / 'handover-capture', '--maps', MAPS, '--coverage', out, '--ladders', TMP / 'ladders', '--passport', TMP / 'passport-capture')
    md = rep.read_text(encoding='utf-8')
    ex = md[md.index('## Executive assessment'):md.index('## 1. What this is')]
    assert 'Context: Acquired by a private equity sponsor' in ex and 'cost postings (2)' in ex and '3 requirement(s) can be built from the data already in the model' in ex, ex
    assert '| cost postings | data | R-007 Adjusted EBITDA; R-008 Net debt to EBITDA |' in md and 'By audience: ' in md and 'lender 0/1 covered' in md


# --------------------------------------------------------------------------- validator
def _finding(core, **over):
    rel = next(r for r in core['relationships'] if r['from_column'] == 'DateKey' and r['from_table'] == 'FactGL')
    f = {'finding_id': 'REL-001-03', 'family': 'REL', 'tier': 1, 'severity': 'review',
         'hypothesis': 'Bidirectional filtering on FactGL->DimDate creates an alternate active route to DimAccount via FactBudget.',
         'affected_object_ids': [rel['id'], rel['from_table_id'], rel['to_table_id']], 'affected_requirement_ids': [],
         'supporting_evidence_refs': rel['evidence'], 'contradicting_evidence_refs': [], 'evidence_basis': 'DERIVED', 'coverage_status': 'FULL_BY_ADAPTER',
         'falsifier': 'Run capture-pack test with the relationship set to single direction and compare month totals.', 'test_status': 'NOT_RUN', 'test_result': None,
         'consequence': 'Month totals could change when an account filter is applied.', 'authority': 'Microsoft Learn: Bi-directional relationship guidance',
         'recommendation': 'Set single direction or use CROSSFILTER in the measure.', 'dependency': 'None', 'disposition': 'refine'}
    f.update(over)
    return f


@case('validator: a well-formed finding passes against core and manifest')
def t_validator_pass():
    c = load(CORE)
    p = TMP / 'good.json'
    p.write_text(json.dumps({'findings': [_finding(c)]}), encoding='utf-8')
    r = run(S / 'validate_review_outputs.py', p, '--evidence-core', CORE, '--manifest', PK / 'manifest.json')
    assert r.returncode == 0, r.stdout


@case('validator: PASS with a resolving runtime_evidence_ref is accepted; without one it is rejected')
def t_validator_runtime():
    c = load(CORE_CAP)
    rt = next(r for r in c['runtime_evidence'] if r['test_id'] == 'T-REL-01-ORPHANS')
    ok = _finding(c, test_status='PASS', test_result='0 orphans', runtime_evidence_ref=rt['id'])
    bad = _finding(c, finding_id='REL-001-04', test_status='PASS', test_result='passed')
    p = TMP / 'runtime.json'
    p.write_text(json.dumps({'findings': [ok, bad]}), encoding='utf-8')
    r = run(S / 'validate_review_outputs.py', p, '--evidence-core', CORE_CAP)
    out = json.loads(r.stdout)
    assert r.returncode == 2 and len(out['errors']) == 1 and 'REL-001-04' in out['errors'][0], out


@case('validator: placeholder falsifier, unknown object, unknown evidence file, over-claimed coverage, bad id and duplicate id are rejected')
def t_validator_negative():
    c = load(CORE)
    bad = [_finding(c, finding_id='REL-001-04', falsifier='n/a'),
           _finding(c, finding_id='REL-001-05', affected_object_ids=['table:doesnotexist'], evidence_basis='OBSERVED'),
           _finding(c, finding_id='REL-001-06', supporting_evidence_refs=[{'file': 'nowhere.tmdl'}]),
           _finding(c, finding_id='REL-001-07', supporting_evidence_refs=[{'file': 'Finance.Report/definition/pages/overview/visuals/trendLine/visual.json'}], coverage_status='FULL_BY_ADAPTER'),
           _finding(c, finding_id='bad id'),
           _finding(c, finding_id='REL-001-08', reconciled=True),
           _finding(c, finding_id='REL-001-08')]
    p = TMP / 'bad.json'
    p.write_text(json.dumps({'findings': bad}), encoding='utf-8')
    r = run(S / 'validate_review_outputs.py', p, '--evidence-core', CORE, '--manifest', PK / 'manifest.json')
    errs = json.loads(r.stdout)['errors']
    assert r.returncode == 2
    joined = '\n'.join(errs)
    for want in ('placeholder falsifier', 'not in the evidence core', 'nowhere.tmdl', 'lower coverage', 'does not match', 'comparator_evidence_ref', 'duplicate finding_id'):
        assert want in joined, f'missing error: {want}\n{joined}'


@case('findings: a before/after illustration is accepted only with an equivalence test, and renders as proposed')
def t_illustration():
    c = load(CORE)
    ill = {'language': 'dax', 'before': 'Variance % = IFERROR(([Total Amount] - [Budget Amount]) / [Budget Amount], 0)', 'after': 'Variance % = DIVIDE([Total Amount] - [Budget Amount], [Budget Amount])',
           'equivalence_test': 'Evaluate both by DimDate[Month] and DimAccount[Account]; results must match wherever [Budget Amount] is not blank or zero.'}
    good = TMP / 'ill-good.json'
    good.write_text(json.dumps({'findings': [_finding(c, illustration=ill)]}), encoding='utf-8')
    assert run(S / 'validate_review_outputs.py', good, '--evidence-core', CORE).returncode == 0
    bad = TMP / 'ill-bad.json'
    bad.write_text(json.dumps({'findings': [_finding(c, illustration={k: v for k, v in ill.items() if k != 'equivalence_test'})]}), encoding='utf-8')
    r = run(S / 'validate_review_outputs.py', bad, '--evidence-core', CORE)
    assert r.returncode == 2 and 'equivalence_test' in r.stdout
    rep = TMP / 'ill-report.md'
    run(S / 'render_check_report.py', CORE, CHECKS, rep, '--findings', good)
    md = rep.read_text(encoding='utf-8')
    assert 'Illustration (PROPOSED, not applied). Equivalence test:' in md and '```dax\nVariance % = DIVIDE(' in md


@case('validator: a core from a different intake than the manifest is rejected')
def t_validator_intake_mismatch():
    c = load(CORE)
    p = TMP / 'good2.json'
    p.write_text(json.dumps({'findings': [_finding(c)]}), encoding='utf-8')
    r = run(S / 'validate_review_outputs.py', p, '--evidence-core', CORE, '--manifest', TMP / 'zip-pack' / 'manifest.json')
    # the zip pack has identical file hashes, so this passes; a genuinely different pack must fail
    r2 = run(S / 'validate_review_outputs.py', p, '--evidence-core', CORE, '--manifest', TMP / 'legacy-pack' / 'manifest.json')
    assert r.returncode == 0 and r2.returncode == 2 and 'different intake' in r2.stdout


# --------------------------------------------------------------------------- silent risks
def _results(checks_path):
    by = {}
    for r in load(checks_path)['results']:
        by.setdefault(r['rule_id'], []).append(r)
    return by


@case('silent risks: hidden filter, stale bookmark, workspace roles, implicit and report-level measures, custom visuals; no filter value reaches the core')
def t_silent_risks():
    c = load(CORE)
    by = _results(CHECKS)
    rf2 = next(f for f in c['report_filters'] if f['name'] == 'rf2')
    assert rf2['hidden'] is True and rf2['literal_count'] == 1 and rf2['literal_kinds'] == ['number'] and rf2['operators'] == ['In'], rf2
    assert rf2['evidence'][0]['file'] == 'Finance.Report/definition/report.json' and rf2['evidence'][0]['locator'] == '$.filterConfig.filters[1]'
    rf1 = next(f for f in c['report_filters'] if f['name'] == 'rf1')
    assert rf1['literal_count'] == 0 and not rf1['hidden']
    dumped = json.dumps(c['report_filters']) + json.dumps(c['report_bookmarks'])
    assert '2024' not in dumped and 'EMEA' not in dumped and 'EMEA' not in json.dumps(c), 'a filter value reached the core'
    assert rf2['fingerprint'] and len(rf2['fingerprint']) == 10 and rf1['fingerprint'] is None
    r13 = by['REP-013']
    assert len(r13) == 1 and r13[0]['tier'] == 1 and r13[0]['result_type'] == 'OBSERVED' and 'DimDate[Year] is hidden in view mode and holds 1 hard-coded number value(s)' in r13[0]['message'], r13
    bm = {b['name']: b for b in c['report_bookmarks']}
    assert bm['bm1']['filters'] == [] and [f['resolution'] for f in bm['bm2']['filters']] == ['RESOLVED', 'UNRESOLVED'] and not bm['bm2']['suppress_data']
    r14 = by['REP-014']
    assert len(r14) == 2 and all('FY24 board view' in r['message'] for r in r14), r14
    stale = next(r for r in r14 if r['result_type'] == 'OBSERVED')
    live = next(r for r in r14 if r['result_type'] == 'CANDIDATE')
    assert 'DimAccount[Region], which the model does not have' in stale['message'] and stale['severity'] == 'review'
    assert 'reapplies 1 hard-coded filter value(s) on DimDate[Year]' in live['message']
    m9 = by['MOD-009']
    assert len(m9) == 1 and m9[0]['result_type'] == 'CANDIDATE' and 'Workspace access was not supplied' in m9[0]['message'] and m9[0]['tier'] == 1
    cc = load(CORE_CAP)
    assert {(a['role'], a['principal_type'], a['count']) for a in cc['workspace_access']} == {('Admin', 'group', 1), ('Member', 'user', 2), ('Contributor', 'user', 3),
                                                                                                 ('Contributor', 'service_principal', 1), ('Viewer', 'group', 4)}
    assert all(set(a) == {'id', 'model_id', 'role', 'principal_type', 'count', 'basis', 'evidence'} for a in cc['workspace_access'])
    m9c = _results(TMP / 'checks-capture.json')['MOD-009']
    assert len(m9c) == 1 and m9c[0]['result_type'] == 'OBSERVED' and '7 workspace role assignment(s) at Admin, Member or Contributor (1 to groups, 1 to service principals, 5 to users)' in m9c[0]['message'], m9c
    assert '4 assignment(s) at Viewer' in m9c[0]['message'] and 'how many people are exempt is not known' in m9c[0]['message'] and 'principal(s) hold' not in m9c[0]['message']
    assert 'confirm they are for the workspace that hosts this semantic model' in m9c[0]['message'] and m9c[0]['assignments'] == 7 and m9c[0]['group_assignments'] == 1
    g9 = by['GOV-009']
    assert len(g9) == 1 and 'Sum of ' in g9[0]['message'] and 'with no measure behind it' in g9[0]['message'], g9
    assert len(c['report_measures']) == 1 and by['GOV-010'][0]['message'] == '[Spend in thousands] is defined in the report Finance on FactGL, outside the model'
    g11 = by['GOV-011']
    assert len(g11) == 1 and 'custom visual Gantt1448688115699 is declared in Finance and used by 0 visual(s)' in g11[0]['message']
    assert 'PQ-004' not in by


@case('silent risks: a report-level measure resolves, a custom visual is counted, local files are flagged without their path, legacy filters are read')
def t_silent_risks_variants():
    d = TMP / 'silent'
    if d.exists():
        shutil.rmtree(d)
    shutil.copytree(FX / 'pbip', d)
    vis = d / 'Finance.Report' / 'definition' / 'pages' / 'overview' / 'visuals'
    card = vis / 'cardTotal' / 'visual.json'
    card.write_text(card.read_text(encoding='utf-8').replace('"Property":"Total Amount"}},"queryRef":"FactGL.Total Amount","nativeQueryRef":"Total Amount"',
                                                             '"Property":"Spend in thousands"}},"queryRef":"FactGL.Spend in thousands","nativeQueryRef":"Spend in thousands"'), encoding='utf-8')
    pie = vis / 'acctBar' / 'visual.json'
    pie.write_text(pie.read_text(encoding='utf-8').replace('"visualType":"pieChart"', '"visualType":"Gantt1448688115699"'), encoding='utf-8')
    line = vis / 'trendLine' / 'visual.json'
    line.write_text(line.read_text(encoding='utf-8').replace('"visualType":"lineChart"', '"visualType":"deneb7E15AEF80B9E4D4F8E12924291ECE89A"'), encoding='utf-8')
    ex = d / 'Finance.SemanticModel' / 'definition' / 'expressions.tmdl'
    ex.write_text(ex.read_text(encoding='utf-8') + "\nexpression 'Budget File' =\n\t\tlet\n\t\t\tSource = Excel.Workbook(File.Contents(\"C:\\Users\\jsmith\\Budget.xlsx\"), null, true)\n\t\tin\n\t\t\tSource\n\tlineageTag: p-9\n"
                  "\nexpression 'Rates Share' =\n\t\tlet\n\t\t\tSource = Folder.Files(\"\\\\fileserver\\finance\\rates\")\n\t\tin\n\t\t\tSource\n\tlineageTag: p-10\n", encoding='utf-8')
    pk, core, checks = TMP / 'silent-pack', TMP / 'silent-core.json', TMP / 'silent-checks.json'
    run(S / 'prepare_review_pack.py', d, pk, '--no-gitleaks')
    assert load(pk / 'manifest.json')['status'] == 'READY'
    run(S / 'build_evidence_core.py', pk, core)
    run(S / 'run_structural_checks.py', core, ROOT / 'rules', checks)
    c, by = load(core), _results(checks)
    assert not c['diagnostics'], c['diagnostics']
    b = next(x for x in c['report_bindings'] if x['visual'] == 'cardTotal')
    assert b['resolution'] == 'REPORT_MEASURE' and b['resolved_object_id'] == c['report_measures'][0]['id']
    assert not any('cardTotal' in r['message'] for r in by.get('REP-008', [])) and c['summary']['unresolved_bindings'] == 1
    g11 = {r['message']: r for r in by['GOV-011']}
    assert any('Gantt1448688115699 is declared in Finance and used by 1 visual(s)' in m and r['result_type'] == 'OBSERVED' for m, r in g11.items()), list(g11)
    assert any('deneb7E15AEF80B9E4D4F8E12924291ECE89A is used by 1 visual(s) in Finance and is not a core visual type' in m and r['result_type'] == 'CANDIDATE' for m, r in g11.items()), list(g11)
    pq = by['PQ-004']
    assert len(pq) == 2 and not any('jsmith' in r['message'] or 'fileserver' in r['message'] for r in pq), pq
    assert 'jsmith' not in json.dumps(c['sources']) and 'fileserver' not in json.dumps(c['sources']) and sum(1 for s in c['sources'] if '<drive-letter path ' in (s.get('first_argument') or '')) == 1
    drive = next(r for r in pq if 'a drive-letter path' in r['message'])
    share = next(r for r in pq if 'a network share' in r['message'])
    assert drive['severity'] == 'review' and 'File.Contents' in drive['message'] and 'Budget File' in drive['message'] and share['severity'] == 'info' and 'Folder.Files' in share['message']
    # legacy single-file report: filters are a JSON string
    lg = TMP / 'legacy-filters'
    if lg.exists():
        shutil.rmtree(lg)
    shutil.copytree(FX / 'legacy-report', lg)
    rp = lg / 'definition' / 'report.json'
    rj = json.loads(rp.read_text(encoding='utf-8'))
    cond = {'Version': 2, 'From': [{'Name': 'f', 'Entity': 'FactGL', 'Type': 0}],
            'Where': [{'Condition': {'Not': {'Expression': {'In': {'Expressions': [{'Column': {'Expression': {'SourceRef': {'Source': 'f'}}, 'Property': 'Entity'}}],
                                                               'Values': [[{'Literal': {'Value': "'Test Co'"}}], [{'Literal': {'Value': "'Dormant Ltd'"}}]]}}}}}]}
    rj['filters'] = json.dumps([{'name': 'lf1', 'type': 'Categorical', 'isLockedInViewMode': True, 'filter': cond,
                                 'expression': {'Column': {'Expression': {'SourceRef': {'Entity': 'FactGL'}}, 'Property': 'Entity'}}}])
    rp.write_text(json.dumps(rj), encoding='utf-8')
    lpk, lcore, lchecks = TMP / 'legacy-filters-pack', TMP / 'legacy-filters-core.json', TMP / 'legacy-filters-checks.json'
    run(S / 'prepare_review_pack.py', lg, lpk, '--no-gitleaks')
    run(S / 'build_evidence_core.py', lpk, lcore)
    run(S / 'run_structural_checks.py', lcore, ROOT / 'rules', lchecks)
    lf = next(f for f in load(lcore)['report_filters'] if f['name'] == 'lf1')
    assert lf['locked'] is True and lf['literal_count'] == 2 and lf['literal_kinds'] == ['text'] and lf['operators'] == ['Not', 'In'], lf
    assert 'Test Co' not in json.dumps(load(lcore)['report_filters'])
    l13 = _results(lchecks)['REP-013']
    assert len(l13) == 1 and 'is locked in view mode and holds 2 hard-coded text value(s). The reader cannot change it' in l13[0]['message'], l13


@case('diff: a definition changed under the same name leads; security, hidden filters and objects removed in use follow; unused removals stay quiet')
def t_diff_breaking():
    d = TMP / 'next'
    if d.exists():
        shutil.rmtree(d)
    shutil.copytree(FX / 'pbip', d)
    fg = d / 'Finance.SemanticModel' / 'definition' / 'tables' / 'FactGL.tmdl'
    t = fg.read_text(encoding='utf-8')
    assert "measure 'Total Amount' = SUM(FactGL[Amount])" in t
    t = t.replace("measure 'Total Amount' = SUM(FactGL[Amount])", "measure 'Total Amount' = SUMX(FILTER(FactGL, FactGL[Amount] > 0), FactGL[Amount])")
    start, end = t.index("\tmeasure 'Amount PY' ="), t.index("\tmeasure 'Total Amount Copy'")
    t = t[:start] + t[end:]
    cs, ce = t.index("\tmeasure 'Total Amount Copy'"), t.index('\n\n', t.index("\tmeasure 'Total Amount Copy'")) + 2
    t = t[:cs] + t[ce:]
    fg.write_text(t, encoding='utf-8')
    (d / 'Finance.SemanticModel' / 'definition' / 'roles' / 'Account security.tmdl').unlink()
    mt = d / 'Finance.SemanticModel' / 'definition' / 'model.tmdl'
    mt.write_text(mt.read_text(encoding='utf-8').replace("ref role 'Account security'\n", ''), encoding='utf-8')
    rj = d / 'Finance.Report' / 'definition' / 'report.json'
    rj.write_text(rj.read_text(encoding='utf-8').replace('"Values":[[{"Literal":{"Value":"2024L"}}]]', '"Values":[[{"Literal":{"Value":"2024L"}}],[{"Literal":{"Value":"2025L"}}]]'), encoding='utf-8')
    pk, ncore, out = TMP / 'next-pack', TMP / 'next-core.json', TMP / 'diff-next'
    run(S / 'prepare_review_pack.py', d, pk, '--no-gitleaks')
    run(S / 'build_evidence_core.py', pk, ncore)
    r = run(S / 'diff_evidence_cores.py', CORE, ncore, out)
    assert r.returncode == 0, r.stderr
    dj = load(out / 'diff.json')
    br = dj['breaking']
    classes = [b['class'] for b in br]
    assert classes == sorted(classes, key=['DEFINITION_CHANGED', 'SECURITY_CHANGED', 'HIDDEN_FILTER_CHANGED', 'REMOVED_IN_USE', 'FILTER_PATH_CHANGED', 'TYPE_CHANGED', 'RENAMED_IN_USE'].index), classes
    first = br[0]
    assert first['class'] == 'DEFINITION_CHANGED' and first['label'] == '[Total Amount]' and first['visuals_direct'] >= 2 and first['numerical_equivalence'] == 'NOT_ESTABLISHED', first
    # indirect reach: [Variance %] is built on [Total Amount] through other measures, and the report-level measure names it
    assert '[Amount YTD]' in first['dependent_measures'] and '[Variance %]' in first['dependent_measures'] and '[Spend in thousands] (report-level)' in first['dependent_measures'], first['dependent_measures']
    assert first['visuals_indirect'] >= 1 and 'which feed' in first['detail']
    assert 'Whether its result changed has not been established' in first['detail'] and 'different number' not in json.dumps(dj) and first['equivalence_tests'][0] == 'T-EQV-01-01'
    eq = (out / 'equivalence-tests.dax').read_text(encoding='utf-8')
    assert "MEASURE 'FactGL'[__previous Total Amount] =" in eq and 'SUM(FactGL[Amount])' in eq and 'NOT ([Total Amount] == [__previous Total Amount])' in eq and 'T-EQV-01-02' in eq
    assert eq.count('EVALUATE') == 1 and 'UNION(' in eq and 'COUNTROWS(FILTER(VALUES(' in eq and dj['equivalence_tests'][0]['context'] == 'at the grand total'
    assert 'Not followed: calculation items' in dj['usage_coverage']
    assert any(b['class'] == 'SECURITY_CHANGED' and 'Account security was removed' in b['detail'] for b in br)
    assert any(b['class'] == 'HIDDEN_FILTER_CHANGED' and b['detail'] == 'The report filter rf2 changed in the number of hard-coded values' for b in br), br
    gone = [b for b in br if b['class'] == 'REMOVED_IN_USE']
    assert [b['label'] for b in gone] == ['[Amount PY]'] and gone[0]['visuals_direct'] >= 1, gone
    assert dj['removed_without_known_use'] == 1 and not any('Total Amount Copy' in b['label'] for b in br)
    md = (out / 'diff.md').read_text(encoding='utf-8')
    assert md.index('**Same name, different definition**') < md.index('**Security changed**') < md.index('**Removed while in use**')
    assert '1 removed object(s) had no use in the supplied report(s) or measures' in md
    same = TMP / 'diff-same'
    run(S / 'diff_evidence_cores.py', CORE, CORE, same)
    assert load(same / 'diff.json')['breaking'] == [] and 'None. No definition, security role, hidden filter' in (same / 'diff.md').read_text(encoding='utf-8')
    assert not (same / 'equivalence-tests.dax').exists()


def _variant(name, edit):
    """A copy of the PBIP fixture with one edit, built to a core. Returns the core path."""
    d = TMP / name
    if d.exists():
        shutil.rmtree(d)
    shutil.copytree(FX / 'pbip', d)
    edit(d)
    pk, core = TMP / f'{name}-pack', TMP / f'{name}-core.json'
    run(S / 'prepare_review_pack.py', d, pk, '--no-gitleaks')
    assert load(pk / 'manifest.json')['status'] == 'READY'
    run(S / 'build_evidence_core.py', pk, core)
    return core


def _edit_file(rel, old, new):
    def edit(d):
        p = d / rel
        t = p.read_text(encoding='utf-8')
        assert old in t, f'{old[:50]} not in {rel}'
        p.write_text(t.replace(old, new), encoding='utf-8')
    return edit


@case('diff: a hidden filter that changes value, field or disappears is reported, and neither value is disclosed')
def t_diff_hidden_filter():
    rj = 'Finance.Report/definition/report.json'
    value = _variant('hf-value', _edit_file(rj, '"Values":[[{"Literal":{"Value":"2024L"}}]]', '"Values":[[{"Literal":{"Value":"2031L"}}]]'))
    out = TMP / 'diff-hf-value'
    run(S / 'diff_evidence_cores.py', CORE, value, out)
    dj = load(out / 'diff.json')
    assert [b['detail'] for b in dj['breaking']] == ['The report filter rf2 changed in its hard-coded value(s), which are not shown here'], dj['breaking']
    both = (out / 'diff.json').read_text(encoding='utf-8') + (out / 'diff.md').read_text(encoding='utf-8')
    assert '2024' not in both.replace(load(out / 'diff.json')['identity']['current']['created_at_utc'], '') .replace(dj['identity']['previous']['created_at_utc'], '') and '2031' not in both
    a, b = load(CORE), load(value)
    fa = next(f for f in a['report_filters'] if f['name'] == 'rf2')
    fb = next(f for f in b['report_filters'] if f['name'] == 'rf2')
    assert fa['fingerprint'] != fb['fingerprint'] and (fa['literal_count'], fa['literal_kinds'], fa['operators']) == (fb['literal_count'], fb['literal_kinds'], fb['operators'])
    # the alias used inside the condition is not part of its meaning
    alias = _variant('hf-alias', _edit_file(rj, '{"Name":"d","Entity":"DimDate","Type":0}],"Where":[{"Condition":{"In":{"Expressions":[{"Column":{"Expression":{"SourceRef":{"Source":"d"}}',
                                            '{"Name":"x","Entity":"DimDate","Type":0}],"Where":[{"Condition":{"In":{"Expressions":[{"Column":{"Expression":{"SourceRef":{"Source":"x"}}'))
    run(S / 'diff_evidence_cores.py', CORE, alias, TMP / 'diff-hf-alias')
    assert load(TMP / 'diff-hf-alias' / 'diff.json')['breaking'] == []

    def drop(d):
        p = d / rj
        t = p.read_text(encoding='utf-8')
        s, e = t.index(',\n   {"name":"rf2"'), t.index('}]},\n "publicCustomVisuals"')
        p.write_text(t[:s] + t[e:], encoding='utf-8')
    gone = _variant('hf-gone', drop)
    run(S / 'diff_evidence_cores.py', CORE, gone, TMP / 'diff-hf-gone')
    det = [b['detail'] for b in load(TMP / 'diff-hf-gone' / 'diff.json')['breaking']]
    assert det == ['A hidden or locked report filter rf2 with a hard-coded value was removed. The population the report shows may have widened'], det
    field = _variant('hf-field', _edit_file(rj, '{"name":"rf2","field":{"Column":{"Expression":{"SourceRef":{"Entity":"DimDate"}},"Property":"Year"}}',
                                            '{"name":"rf2","field":{"Column":{"Expression":{"SourceRef":{"Entity":"DimDate"}},"Property":"MonthNumber"}}'))
    run(S / 'diff_evidence_cores.py', CORE, field, TMP / 'diff-hf-field')
    det = [b['detail'] for b in load(TMP / 'diff-hf-field' / 'diff.json')['breaking']]
    assert len(det) == 1 and 'the field it filters' in det[0], det
    # a visible filter with no hard-coded value is not this class of change
    vis = _variant('hf-visible', _edit_file('Finance.Report/definition/pages/overview/page.json', '"Property":"Cost Centre"', '"Property":"Name"'))
    run(S / 'diff_evidence_cores.py', CORE, vis, TMP / 'diff-hf-visible')
    assert not any(b['class'] == 'HIDDEN_FILTER_CHANGED' for b in load(TMP / 'diff-hf-visible' / 'diff.json')['breaking'])


@case('diff: a refactored measure is a changed definition with equivalence unproven, never a changed number; one test still evaluates')
def t_diff_refactor():
    ref = _variant('refactor', _edit_file('Finance.SemanticModel/definition/tables/FactGL.tmdl', "measure 'Total Amount Copy' = SUM(FactGL[Amount])",
                                          "measure 'Total Amount Copy' = SUMX(FactGL, FactGL[Amount])"))
    out = TMP / 'diff-refactor'
    run(S / 'diff_evidence_cores.py', CORE, ref, out)
    dj = load(out / 'diff.json')
    assert len(dj['breaking']) == 1 and dj['breaking'][0]['class'] == 'DEFINITION_CHANGED' and dj['breaking'][0]['numerical_equivalence'] == 'NOT_ESTABLISHED'
    assert dj['breaking'][0]['detail'].startswith('Measure [Total Amount Copy] keeps its name and has a new definition. Whether its result changed has not been established. Run T-EQV-01-01 in equivalence-tests.dax')
    assert 'It feeds nothing in the supplied report(s)' in dj['breaking'][0]['detail']
    eq = (out / 'equivalence-tests.dax').read_text(encoding='utf-8')
    assert 'UNION(' not in eq and eq.count('ROW(') == 1 and 'It does not prove equivalence everywhere' in eq
    md = (out / 'diff.md').read_text(encoding='utf-8')
    assert 'A changed expression is not proof of a changed number' in md and 'different number' not in md and 'now show' not in md


@case('privacy: file paths, filter values and principal names stay out of every generated output; a changed path is seen and not printed')
def t_privacy_chain():
    def edit(d):
        ex = d / 'Finance.SemanticModel' / 'definition' / 'expressions.tmdl'
        ex.write_text(ex.read_text(encoding='utf-8') + "\nexpression 'Budget File' =\n\t\tlet\n\t\t\tSource = Excel.Workbook(File.Contents(\"C:\\Users\\jsmith\\Budget.xlsx\"), null, true)\n\t\tin\n\t\t\tSource\n\tlineageTag: p-9\n", encoding='utf-8')
    one = _variant('priv-one', edit)
    two = _variant('priv-two', lambda d: (edit(d), _edit_file('Finance.SemanticModel/definition/expressions.tmdl', 'jsmith', 'adavies')(d)))
    cap = TMP / 'priv-capture'
    if cap.exists():
        shutil.rmtree(cap)
    shutil.copytree(FX / 'capture', cap)
    (cap / 'workspace_access.csv').write_text('role,principal_type,display_name,email\nAdmin,user,Priya Raman,priya.raman@example.com\nViewer,user,Tom Okafor,tom.okafor@example.com\n', encoding='utf-8')
    core = TMP / 'priv-core.json'
    run(S / 'build_evidence_core.py', TMP / 'priv-one-pack', core, '--capture', cap)
    c = load(core)
    assert c['workspace_access'] == [] and any('workspace access was not read' in d['issue'] for d in c['diagnostics']), c['diagnostics']
    o = TMP / 'priv-out'
    o.mkdir(exist_ok=True)
    run(S / 'run_structural_checks.py', core, ROOT / 'rules', o / 'checks.json')
    run(S / 'generate_maps.py', core, o / 'maps')
    run(S / 'derive_handover.py', core, o / 'handover')
    run(S / 'match_coverage.py', core, ROOT / 'templates' / 'requirements.example.json', o / 'coverage')
    run(S / 'place_ladders.py', core, o / 'checks.json', o / 'handover', o / 'ladders', '--coverage', o / 'coverage', '--maps', o / 'maps')
    run(S / 'build_passport.py', core, o / 'checks.json', o / 'handover', o / 'passport', '--coverage', o / 'coverage', '--ladders', o / 'ladders')
    run(S / 'build_visual_focus.py', core, o / 'checks.json', o / 'focus', '--coverage', o / 'coverage')
    run(S / 'diff_evidence_cores.py', one, two, o / 'diff')
    run(S / 'generate_capture_tests.py', core, o / 'tests.dax')
    run(S / 'render_check_report.py', core, o / 'checks.json', o / 'check.md', '--handover', o / 'handover', '--maps', o / 'maps', '--diff', o / 'diff', '--focus', o / 'focus')
    run(S / 'render_understand_report.py', core, o / 'checks.json', o / 'understand.md', '--handover', o / 'handover', '--maps', o / 'maps', '--coverage', o / 'coverage',
        '--ladders', o / 'ladders', '--passport', o / 'passport', '--diff', o / 'diff', '--focus', o / 'focus')
    banned = ('jsmith', 'adavies', 'Budget.xlsx', '2024L', 'EMEA', 'Priya', 'Okafor', 'example.com')
    files = [p for p in o.rglob('*') if p.is_file()]
    assert len(files) > 15, len(files)
    for p in files:
        text = p.read_text(encoding='utf-8', errors='replace')
        for word in banned:
            assert word not in text, f'{word} found in {p.relative_to(o)}'
    # the core keeps Power Query text as supplied and nothing else of these
    held = {w for w in banned if w in json.dumps(c)}
    assert held == {'jsmith', 'Budget.xlsx'}, held
    assert all('jsmith' not in json.dumps(c[k]) for k in c if k != 'queries'), [k for k in c if k != 'queries' and 'jsmith' in json.dumps(c[k])]
    dj = load(o / 'diff' / 'diff.json')
    q = [ch for ch in dj['sections']['queries']['changed'] if 'expression' in ch['changes']]
    assert len(q) == 1 and q[0]['changes']['expression']['before'].startswith('<') and 'characters' in q[0]['changes']['expression']['after']
    assert dj['sections']['sources']['added'] and dj['sections']['sources']['removed']


@case('negative cases: a navigation bookmark is not reported; a report-level copy of a model measure is a duplicate, not a competing definition')
def t_negative_cases():
    def edit(d):
        r = d / 'Finance.Report' / 'definition'
        bm = (r / 'bookmarks' / 'bm2.bookmark.json').read_text(encoding='utf-8')
        nav = bm.replace('"name":"bm2","displayName":"FY24 board view",', '"name":"bm3","displayName":"Go to overview","options":{"suppressData":true},')
        nav = nav[:nav.index(',\n   {"name":"bf2"')] + nav[nav.index(']},\n  "sections"'):]
        json.loads(nav)
        (r / 'bookmarks' / 'bm3.bookmark.json').write_text(nav, encoding='utf-8')
        x = r / 'reportExtensions.json'
        x.write_text(x.read_text(encoding='utf-8').replace('"measures":[', '"measures":[{"name":"Spend","dataType":"Double","expression":"sum( FactGL[Amount] )"},'
                                                                                '{"name":"Amount YTD","dataType":"Double","expression":"[Total Amount] * 2"},'), encoding='utf-8')
    core = _variant('negative', edit)
    checks = TMP / 'negative-checks.json'
    run(S / 'run_structural_checks.py', core, ROOT / 'rules', checks)
    c, by = load(core), _results(checks)
    bm3 = next(b for b in c['report_bookmarks'] if b['name'] == 'bm3')
    assert bm3['suppress_data'] and bm3['filters'] and bm3['filters'][0]['literal_count'] == 1
    assert not any('Go to overview' in r['message'] for r in by['REP-014']) and len(by['REP-014']) == 2
    g = {r['message'] for r in by['GOV-010']}
    assert any(m.startswith('[Spend] is defined in the report Finance on FactGL, outside the model. Its expression is the same as the model measure [Total Amount]: a duplicate to remove, not a competing definition') for m in g), g
    assert any(m.startswith('[Amount YTD]') and 'one name, two definitions' in m for m in g), g
    assert any(m == '[Spend in thousands] is defined in the report Finance on FactGL, outside the model' for m in g), g


# --------------------------------------------------------------------------- 0.8.0: fixes from the first real run, and the handover guide
def _v08_edit(d):
    defn = d / 'Finance.SemanticModel' / 'definition'
    role = defn / 'roles' / 'Account security.tmdl'
    role.write_text(role.read_text(encoding='utf-8') + '\n\ttablePermission DimAccount = DimAccount[AccountKey] > 0 && TODAY() >= DATE(2020,1,1)\n', encoding='utf-8')
    fg = defn / 'tables' / 'FactGL.tmdl'
    t = fg.read_text(encoding='utf-8')
    anchor = "\tmeasure 'Line Count' = COUNTROWS(FactGL)\n"
    assert anchor in t
    fg.write_text(t.replace(anchor, "\tmeasure 'Net Check' =\n"
                                    "\t\t\t// the ratio a/b is not used here\n"
                                    "\t\t\tVAR t = ADDCOLUMNS(VALUES(DimAccount[AccountKey]), \"Flag\", 1)\n"
                                    "\t\t\tRETURN IF(NOT [Total Amount] > 0, \"n/a [Missing Thing]\", COUNTROWS(FILTER(t, [Flag] = 1)))\n"
                                    "\t\tformatString: 0\n"
                                    "\t\tlineageTag: m-80\n\n" + anchor), encoding='utf-8')
    tables = defn / 'tables'
    (tables / 'GL Summary.tmdl').write_text("table 'GL Summary'\n\tlineageTag: t-glsum\n\n\tcolumn AccountKey\n\t\tdataType: int64\n\t\tsourceColumn: [AccountKey]\n\t\tlineageTag: c-80\n\n"
                                            "\tpartition 'GL Summary' = calculated\n\t\tmode: import\n\t\tsource = SUMMARIZE(FactGL, FactGL[AccountKey], \"Total\", SUM(FactGL[Amount]))\n", encoding='utf-8')
    (tables / 'Open Periods.tmdl').write_text("table 'Open Periods'\n\tlineageTag: t-open\n\n\tcolumn Date\n\t\tdataType: dateTime\n\t\tsourceColumn: [Date]\n\t\tlineageTag: c-81\n\n"
                                              "\tpartition 'Open Periods' = calculated\n\t\tmode: import\n\t\tsource = FILTER(VALUES(DimDate[Date]), DimDate[Date] <= TODAY())\n", encoding='utf-8')
    (tables / 'Legacy Mapping.tmdl').write_text("/// Deprecated: replaced by DimAccount\ntable 'Legacy Mapping'\n\tlineageTag: t-legacy\n\n\tcolumn Code\n\t\tdataType: string\n\t\tsourceColumn: Code\n\t\tlineageTag: c-82\n\n"
                                                "\tpartition 'Legacy Mapping' = m\n\t\tmode: import\n\t\tsource = #table({\"Code\"}, {})\n", encoding='utf-8')
    (tables / 'Account Lookup.tmdl').write_text("table 'Account Lookup'\n\tlineageTag: t-lookup\n\n\tcolumn Code\n\t\tdataType: string\n\t\tsourceColumn: [Code]\n\t\tlineageTag: c-83\n\n"
                                                "\tpartition 'Account Lookup' = calculated\n\t\tmode: import\n\t\tsource = SELECTCOLUMNS('Legacy Mapping', \"Code\", 'Legacy Mapping'[Code])\n", encoding='utf-8')
    m = defn / 'model.tmdl'
    m.write_text(m.read_text(encoding='utf-8').replace("ref table 'Time Intelligence'\n", "ref table 'Time Intelligence'\nref table 'GL Summary'\nref table 'Open Periods'\nref table 'Legacy Mapping'\nref table 'Account Lookup'\n"), encoding='utf-8')


V08 = {}


def _v08():
    if not V08:
        core = _variant('v08', _v08_edit)
        checks, hand = TMP / 'v08-checks.json', TMP / 'v08-handover'
        run(S / 'run_structural_checks.py', core, ROOT / 'rules', checks)
        run(S / 'derive_handover.py', core, hand)
        V08.update(core=core, checks=checks, hand=hand)
    return V08


@case('dax reading: comments and strings are not code; NOT and RETURN are not references; a column made in ADDCOLUMNS is not a missing measure')
def t_v08_dax_code():
    sys.path.insert(0, str(S))
    from build_evidence_core import dax_code
    src = 'VAR a = 1 // a/b here\nRETURN "x [Y] / z" & [M] /* 1/0 */'
    code = dax_code(src)
    assert len(code) == len(src) and code.count('\n') == 1 and '/' not in code and '[Y]' not in code and '[M]' in code, code
    v = _v08()
    c = load(v['core'])
    m = next(x for x in c['measures'] if x['name'] == 'Net Check')
    total = next(x for x in c['measures'] if x['name'] == 'Total Amount')
    assert m['format_string'] == '0', repr(m['format_string'])
    assert m['unresolved_references'] == [], m['unresolved_references']
    assert m['measure_dependencies'] == [total['id']], m['measure_dependencies']
    by = _results(v['checks'])
    assert not any(m['id'] in r['affected_object_ids'] for r in by.get('DAX-005', [])), 'a slash in a comment was read as a division'
    assert not any(m['id'] in r['affected_object_ids'] for r in by.get('DAX-004', [])), 'NOT, RETURN or a virtual column was read as a missing measure'
    assert any(next(x for x in c['measures'] if x['name'] == 'Variance %')['id'] in r['affected_object_ids'] for r in by.get('DAX-005', []) + by.get('DAX-002', [])), 'the real division is no longer found'


@case('security reach: a row filter restricts what it reaches through relationships; a calculated table built from restricted tables is flagged')
def t_v08_security():
    from build_evidence_core import security_reach
    base = load(CORE)
    name = {t['id']: t['name'] for t in base['tables']}
    r0 = {name[k]: v for k, v in security_reach(base).items()}
    assert set(r0) == {'DimUser', 'BridgeSecurity'} and r0['DimUser']['direct'] == ['Account security'] and not r0['BridgeSecurity']['direct'], r0
    v = _v08()
    c = load(v['core'])
    name = {t['id']: t['name'] for t in c['tables']}
    r1 = {name[k]: v for k, v in security_reach(c).items()}
    assert {'DimAccount', 'FactGL', 'FactBudget'} <= set(r1) and 'GL Summary' not in r1 and 'DimDate' not in r1, sorted(r1)
    by = _results(v['checks'])
    msgs = [r['message'] for r in by.get('MOD-010', [])]
    assert len(msgs) == 1 and msgs[0].startswith('GL Summary is a calculated table that no row filter is on or reaches, built from FactGL'), msgs
    assert not _results(CHECKS).get('MOD-010'), 'MOD-010 fired on a model whose calculated table reads no restricted table'
    vol = ' | '.join(r['message'] for r in by.get('MOD-011', []))
    assert 'Open Periods' in vol and 'Account security' in vol and 'DimDate' not in vol.replace('DimDate[Date]', ''), vol


@case('dependants: a deprecated table a calculated table still reads is reported, and is not listed as unused')
def t_v08_dependants():
    v = _v08()
    by = _results(v['checks'])
    g = [r['message'] for r in by.get('GOV-012', [])]
    assert len(g) == 1 and 'Legacy Mapping' in g[0] and 'Account Lookup' in g[0], g
    dead = {d['name'] for d in load(v['hand'] / 'handover.json')['dead_objects']}
    assert not any('Legacy Mapping' in d for d in dead), dead
    assert not any(d in ('DimUser', 'DimUser[UPN]', 'DimAccount[AccountKey]') for d in dead), dead
    for name in (CHECKS, v['checks'], TMP / 'bim-checks.json'):
        assert load(name)['skipped'] == [], f"a rule stopped with an error on {Path(name).name}: {load(name)['skipped']}"
    broken = load(v['checks'])
    broken['skipped'] = [{'rule_id': 'GOV-012', 'reason': 'AttributeError: example'}]
    (TMP / 'v08-broken-checks.json').write_text(json.dumps(broken), encoding='utf-8')
    run(S / 'render_check_report.py', v['core'], TMP / 'v08-broken-checks.json', TMP / 'v08-broken.md')
    assert '1 rule(s) stopped with an error and gave no result: GOV-012. Their absence from this report is not a pass' in (TMP / 'v08-broken.md').read_text(encoding='utf-8')


@case('false positives from the first real run: prefixes are one convention, no date-table demand without time intelligence, bridges need two parents')
def t_v08_false_positives():
    def edit(d):
        defn = d / 'Finance.SemanticModel' / 'definition'
        for p in (defn / 'tables').glob('*.tmdl'):
            t = p.read_text(encoding='utf-8')
            for fn in ('DATESYTD(DimDate[Date])', 'SAMEPERIODLASTYEAR(DimDate[Date])'):
                t = t.replace(fn, 'ALL(DimDate)')
            p.write_text(t, encoding='utf-8')
        dd = defn / 'tables' / 'DimDate.tmdl'
        dd.write_text(dd.read_text(encoding='utf-8').replace('\tdataCategory: Time\n', ''), encoding='utf-8')
        cg = defn / 'tables' / 'Time Intelligence.tmdl'
        if cg.exists():
            cg.unlink()
            m = defn / 'model.tmdl'
            m.write_text(m.read_text(encoding='utf-8').replace("ref table 'Time Intelligence'\n", ''), encoding='utf-8')
        rel = defn / 'relationships.tmdl'
        t = rel.read_text(encoding='utf-8')
        for a, b in (('FactGL.DateKey', 'FactGL.PeriodKey'), ('FactGL.PostingDateKey', 'FactGL.PostingPeriodKey'), ('FactBudget.DateKey', 'FactBudget.PeriodKey'), ('DimDate.DateKey', 'DimDate.PeriodKey')):
            t = t.replace(a, b)
        rel.write_text(t, encoding='utf-8')
        for f, cols in (('FactGL.tmdl', ('DateKey', 'PostingDateKey')), ('FactBudget.tmdl', ('DateKey',)), ('DimDate.tmdl', ('DateKey',))):
            p = defn / 'tables' / f
            t = p.read_text(encoding='utf-8')
            for col in cols:
                t = t.replace(f'column {col}\n', f"column {col.replace('DateKey', 'PeriodKey')}\n").replace(f'sourceColumn: {col}\n', f"sourceColumn: {col.replace('DateKey', 'PeriodKey')}\n").replace(f'"{col}"', f"\"{col.replace('DateKey', 'PeriodKey')}\"")
            p.write_text(t, encoding='utf-8')
    core = _variant('v08-plain', edit)
    checks = TMP / 'v08-plain-checks.json'
    run(S / 'run_structural_checks.py', core, ROOT / 'rules', checks)
    c, by = load(core), _results(checks)
    assert c['summary']['unresolved_relationships'] == 0, 'the edited fixture no longer resolves'
    assert not by.get('MOD-002'), [r['message'] for r in by['MOD-002']]
    unmarked = _variant('v08-unmarked', _edit_file('Finance.SemanticModel/definition/tables/DimDate.tmdl', '\tdataCategory: Time\n', ''))
    run(S / 'run_structural_checks.py', unmarked, ROOT / 'rules', TMP / 'v08-unmarked-checks.json')
    assert _results(TMP / 'v08-unmarked-checks.json').get('MOD-002'), 'MOD-002 no longer fires where time intelligence is used and no date table is marked'
    roles = {t['name']: t['role_by_topology']['value'] for t in load(CORE)['tables']}
    assert roles['BridgeSecurity'] == 'bridge' and roles['FactBudget'] == 'fact' and roles['FactGL'] == 'fact', roles
    sys.path.insert(0, str(S))
    import run_structural_checks as rsc
    names = ['fct_Sales', 'fct_Budget', 'dim_Date', 'dim_Account', 'ctl_Totals', 'bridge_Org', 'hr_People', '_Measures']
    fake = {'tables': [{'id': f't{i}', 'name': n, 'is_hidden': False, 'evidence': []} for i, n in enumerate(names)], 'columns': [], 'measures': [{'id': 'm1', 'table_id': 't7', 'name': 'Total'}]}
    ctx = type('Ctx', (), {'core': fake, 'measures': fake['measures']})()
    rule = {'id': 'NAV-001', 'name': 'n', 'default_severity': 'info', 'severity': 'info', 'result_type': 'OBSERVED', 'authority': 'a', 'interpretation': 'i', 'family': 'NAV', 'tier': 3}
    assert rsc.h_table_naming_consistency(ctx, rule) == [], 'fct_, dim_, ctl_ and bridge_ are one convention, and a measure table is outside it'
    fake['tables'].append({'id': 't9', 'name': 'DimCustomer', 'is_hidden': False, 'evidence': []})
    mixed = rsc.h_table_naming_consistency(ctx, rule)
    assert len(mixed) == 1 and mixed[0]['message'].endswith('breaking it: DimCustomer'), mixed


@case('validator and renderers: a findings file that is a bare list is read; evidence under handover/ and guide/ is accepted')
def t_v08_findings_list():
    c = load(CORE)
    p = TMP / 'list.json'
    f = _finding(c)
    p.write_text(json.dumps([f]), encoding='utf-8')
    r = run(S / 'validate_review_outputs.py', p, '--evidence-core', CORE, '--manifest', PK / 'manifest.json')
    assert r.returncode == 0, r.stdout + r.stderr
    p2 = TMP / 'list2.json'
    p2.write_text(json.dumps([_finding(c, evidence_basis='INFERRED', supporting_evidence_refs=[{'file': 'handover/handover.json', 'locator': 'dead_objects'}, {'file': 'guide/guide-content.json', 'locator': 'security'}])]), encoding='utf-8')
    r = run(S / 'validate_review_outputs.py', p2, '--evidence-core', CORE, '--manifest', PK / 'manifest.json')
    assert r.returncode == 0, r.stdout + r.stderr
    out = TMP / 'check-list.md'
    r = run(S / 'render_check_report.py', CORE, CHECKS, out, '--handover', TMP / 'handover', '--maps', MAPS, '--findings', p)
    assert r.returncode == 0 and 'REL-001-03' in out.read_text(encoding='utf-8'), r.stderr


@case('long lists: reports show the first rows and name the CSV; --max-rows 0 prints everything')
def t_v08_capped():
    a, b = TMP / 'capped.md', TMP / 'uncapped.md'
    run(S / 'render_understand_report.py', CORE, CHECKS, a, '--handover', TMP / 'handover', '--maps', MAPS, '--max-rows', '3')
    run(S / 'render_understand_report.py', CORE, CHECKS, b, '--handover', TMP / 'handover', '--maps', MAPS, '--max-rows', '0')
    ta, tb = a.read_text(encoding='utf-8'), b.read_text(encoding='utf-8')
    assert '_Showing 3 of 8. The full list is `data/measures.csv`' in ta and '`data/trust-ladder.csv`' in ta and '`data/glossary.csv`' in ta, [l for l in ta.splitlines() if 'Showing' in l]
    assert 'Showing' not in tb and len(tb.splitlines()) > len(ta.splitlines())
    assert 'UNDEFINED means the measure has no description and no test in this pack. It does not mean the number is wrong' in tb


@case('handover guide: one page with a diagram per subject area and a security view, text kept across runs, lists as CSV, no values or paths')
def t_v08_guide():
    import csv as _csv
    v = _v08()
    out = TMP / 'v08-guide'
    r = run(S / 'build_handover_guide.py', v['core'], v['checks'], out, '--handover', v['hand'])
    assert r.returncode == 0, r.stderr
    info = json.loads(r.stdout.strip().splitlines()[-1])
    assert info['subject_areas'] == 1 and info['diagrams'] == 3 and set(info['reviewer_text_still_to_write']) == {'purpose', 'conventions', 'business_rules', 'operating_notes', 'judgement'}, info
    page = (out / 'handover-guide.html').read_text(encoding='utf-8')
    assert page.count('<svg') == 2 and 'http://' not in page.replace('http://www.w3.org/2000/svg', '') and '<script' not in page and 'src=' not in page, 'the page must stand alone'
    for needle in ('The solution at a glance', 'The data model', 'How the numbers are calculated', 'The report pages', 'Security as built', 'Where the data comes from', 'Business rules held in the model',
                   'Refresh and build order', 'What to touch with care', 'What can be trusted', 'Open items from the review', 'To be written by the reviewer'):
        assert needle in page, needle
    area = (out / 'diagrams' / 'subject-area-1.svg').read_text(encoding='utf-8')
    assert area.startswith('<svg') and all(n in area for n in ('FactGL', 'FactBudget', 'DimAccount', 'DimDate', 'via BridgeSecurity', 'journal-line (from the', 'both ways', 'inactive relationship')), 'subject-area diagram is missing a table or a mark'
    assert 'one row per' not in area, 'the diagram must not guess a grain from the keys'
    sec = (out / 'diagrams' / 'security.svg').read_text(encoding='utf-8')
    assert all(n in sec for n in ('Account security', 'ROW FILTER ON THE TABLE', 'REACHED THROUGH RELATIONSHIPS', 'NOT REACHED BY ANY ROW FILTER', 'GL Summary ▲')), 'security view is incomplete'
    content = load(out / 'guide-content.json')
    s = content['derived']['security']
    st = {t['table']: t for t in s['tables']}
    assert st['DimAccount']['filtered_by'] == ['Account security'] and st['FactGL']['reached_from'] == ['DimAccount'] and st['GL Summary']['built_from_secured'] and not st['DimDate']['reached_from'], st
    assert 'Time Intelligence' not in st and s['facts_unreached'] == [] and s['volatile'] == ['TODAY'], (s['facts_unreached'], s['volatile'])
    assert 'not reached, built from restricted tables' in page and 'access is decided on the day of the query' in page
    order = {x['table']: x for x in content['derived']['build_order']['calculated']}
    assert order['Account Lookup']['built_from'] == ['Legacy Mapping'] and order['Open Periods']['volatile'] == ['TODAY'] and order['GL Summary']['step'] == 1, order
    assert {t['table'] for t in content['tables_not_drawn']} >= {'Time Intelligence', 'GL Summary', 'Legacy Mapping'} and 'FactGL' not in {t['table'] for t in content['tables_not_drawn']}
    # the reviewer's text and grouping survive a rebuild; derived facts are rebuilt
    content['prose']['purpose'] = 'Monthly management accounts for the finance team.\n\n- Actuals against budget\n- By account'
    content['tables']['FactBudget']['grain'] = 'one row per account per month'
    content['subject_areas'] = [{'title': 'Ledger only', 'facts': ['FactGL'], 'grouping': 'REVIEWER'}]
    content['derived']['counts']['tables'] = 999
    (out / 'guide-content.json').write_text(json.dumps(content), encoding='utf-8')
    r = run(S / 'build_handover_guide.py', v['core'], v['checks'], out, '--handover', v['hand'], '--content', out / 'guide-content.json', '--title', 'Finance handover')
    info = json.loads(r.stdout.strip().splitlines()[-1])
    page = (out / 'handover-guide.html').read_text(encoding='utf-8')
    again = load(out / 'guide-content.json')
    assert info['subject_areas'] == 2 and 'purpose' not in info['reviewer_text_still_to_write'], info
    assert [a['title'] for a in again['subject_areas']][0] == 'Ledger only' and again['subject_areas'][0]['grouping'] == 'REVIEWER' and again['subject_areas'][1]['facts'] == ['FactBudget']
    assert '<h1>Finance handover</h1>' in page and '<li>Actuals against budget</li>' in page and 'grouped by the reviewer' in page and 'one row per account per month' in page
    assert again['derived']['counts']['tables'] != 999 and '<b>999</b>' not in page
    # the lists
    files = {p.name for p in (out / 'data').glob('*.csv')}
    assert files == {'tables.csv', 'columns.csv', 'relationships.csv', 'measures.csv', 'calculated-columns.csv', 'dependencies.csv', 'queries.csv', 'visuals.csv', 'hard-coded-values.csv', 'glossary.csv',
                     'trust-ladder.csv', 'dead-objects.csv', 'change-impact.csv', 'rename-map.csv'}, files
    with (out / 'data' / 'measures.csv').open(encoding='utf-8-sig', newline='') as fh:
        rows = list(_csv.DictReader(fh))
    assert len(rows) == 9 and next(x for x in rows if x['measure'] == 'Total Amount')['trust_rung'] == 'DEFINED'
    with (out / 'data' / 'tables.csv').open(encoding='utf-8-sig', newline='') as fh:
        trows = {x['table']: x for x in _csv.DictReader(fh)}
    assert trows['FactGL']['row_level_security'] == 'filtered through DimAccount' and trows['GL Summary']['row_level_security'] == 'no row filter reaches it' and trows['GL Summary']['calculated'] == 'yes'
    # nothing the reader is not meant to see
    everything = page + json.dumps(again) + ''.join(p.read_text(encoding='utf-8') for p in (out / 'diagrams').glob('*.svg'))
    for secret in ('FY24', 'C:\\\\', '@example.com'):
        assert secret not in everything, secret


@case('handover guide: works from a .bim with no report, no roles and no handover run, and a cell that starts like a formula is kept as text')
def t_v08_guide_minimal():
    import csv as _csv
    out = TMP / 'v08-guide-bim'
    c = load(TMP / 'bim-core.json')
    c['roles'] = []
    c['measures'][0]['description'] = '=HYPERLINK("http://example.invalid","x")'
    p = TMP / 'v08-bim-core.json'
    p.write_text(json.dumps(c), encoding='utf-8')
    r = run(S / 'build_handover_guide.py', p, TMP / 'bim-checks.json', out)
    assert r.returncode == 0, r.stderr
    page = (out / 'handover-guide.html').read_text(encoding='utf-8')
    assert 'No security role is defined. Every reader of the model sees every row.' in page and 'No report was supplied.' in page and 'Change impact was not supplied' in page
    assert not (out / 'diagrams' / 'security.svg').exists() and page.count('<svg') == len([p for p in (out / 'diagrams').glob('*.svg') if not p.name.endswith('-detail.svg')]) >= 1
    with (out / 'data' / 'measures.csv').open(encoding='utf-8-sig', newline='') as fh:
        rows = list(_csv.DictReader(fh))
    assert any(x['description'].startswith("'=HYPERLINK") for x in rows), [x['description'] for x in rows][:3]
    assert not (out / 'data' / 'glossary.csv').exists()


VERBATIM_ONLY = ('finance-sql.internal', 'contoso.sharepoint.com', 'USERPRINCIPALNAME', 'SUMMARIZE(FactGL', 'Table.SelectRows', '"Positive"')


@case('code companion: every object is a file copied as written, indexed with a hash, and brought together on one page')
def t_v09_code():
    import csv as _csv, hashlib, zipfile
    v = _v08()
    out = TMP / 'v09-guide'
    r = run(S / 'build_handover_guide.py', v['core'], v['checks'], out, '--handover', v['hand'], '--zip')
    assert r.returncode == 0, r.stderr
    info = json.loads(r.stdout.strip().splitlines()[-1])
    c = load(v['core'])
    code = out / 'code'
    files = sorted(p for p in code.rglob('*') if p.suffix in ('.dax', '.m'))
    assert info['code']['files'] == len(files) == 29 and info['code']['by_kind']['measure'] == 9 and info['code']['by_kind']['role filter'] == 2, info['code']
    for m in c['measures']:
        hit = [p for p in files if p.parent.parent.name == 'measures' and p.stem == m['name']]
        assert len(hit) == 1, m['name']
        text = hit[0].read_text(encoding='utf-8')
        assert text.startswith(f"// Measure: {m['name']}") and text.endswith('\n\n' + m['expression'].rstrip() + '\n'), hit[0]
    assert '"finance-sql.internal" meta' in (code / 'power-query' / 'parameters' / 'ServerName.m').read_text(encoding='utf-8')
    assert 'DimUser[UPN] = USERPRINCIPALNAME()' in (code / 'roles' / 'Account security.DimUser.dax').read_text(encoding='utf-8')
    assert (code / 'calculated-columns' / 'FactGL.Amount Band.dax').exists() and (code / 'power-query' / 'staging' / 'GL Staging.m').exists() and (code / 'report-measures' / 'Spend in thousands.dax').exists()
    with (code / 'index.csv').open(encoding='utf-8-sig', newline='') as fh:
        idx = list(_csv.DictReader(fh))
    assert len(idx) == len(files) and {x['file'] for x in idx} == {str(p.relative_to(code)).replace('\\', '/') for p in files}
    total = next(x for x in idx if x['kind'] == 'measure' and x['object'] == 'Total Amount')
    assert total['text_hash'] == hashlib.sha256(b'SUM(FactGL[Amount])').hexdigest()[:12] and total['as_built_at'].endswith('FactGL.tmdl line 6'), total
    page = (code / 'technical-reference.html').read_text(encoding='utf-8')
    assert all(f'id="{x}"' in page for x in 'abcdefghijkl') and '<script' not in page and page.count('<svg') == 1
    for needle in ('Treat this page as you treat the Power BI project', 'SUM(FactGL[Amount])', 'Sql.Database(ServerName, DatabaseName)', 'DimUser[UPN] = USERPRINCIPALNAME()', 'Sum of FactGL[Amount]',
                   'described, not tested', '5: Amount PY, Amount YTD, Net Check, Variance %, Variance vs Budget', 'Removed Errors', 'Chart of accounts', 'key DateKey'):
        assert needle in page, needle
    assert 'README.txt' in {p.name for p in code.iterdir()} and 'Do not paste these files into a chat' in (code / 'README.txt').read_text(encoding='utf-8')
    with zipfile.ZipFile(out / 'handover-pack.zip') as z:
        names = set(z.namelist())
    assert {'handover-pack/handover-guide.html', 'handover-pack/code/index.csv', 'handover-pack/data/measures.csv', 'handover-pack/diagrams/security.svg'} <= names and not any(n.endswith('.zip') for n in names)
    detail = (out / 'diagrams' / 'subject-area-1-detail.svg').read_text(encoding='utf-8')
    assert all(n in detail for n in ('keys and cardinality', 'key DateKey', 'PostingDateKey', '*:1 inactive', '*:1 both ways')), 'detailed diagram is missing a key, a cardinality or a state'


@case('the boundary: code is reproduced under code/ and nowhere else; guide, lists, diagrams, reports, maps and rule messages carry no address or filter text')
def t_v09_boundary():
    import csv as _csv
    v = _v08()
    out = TMP / 'v09-guide'
    guide = (out / 'handover-guide.html').read_text(encoding='utf-8')
    assert 'code/technical-reference.html' in guide and 'This guide can be shared without it' in guide and 'a fixed address written in the query' in guide
    outside = {'guide': guide, 'content': (out / 'guide-content.json').read_text(encoding='utf-8')}
    outside.update({p.name: p.read_text(encoding='utf-8') for p in list((out / 'data').glob('*.csv')) + list((out / 'diagrams').glob('*.svg'))})
    rep, und, maps = TMP / 'v09-check.md', TMP / 'v09-understand.md', TMP / 'v09-maps'
    run(S / 'generate_maps.py', v['core'], maps)
    run(S / 'render_check_report.py', v['core'], v['checks'], rep, '--handover', v['hand'], '--maps', maps)
    run(S / 'render_understand_report.py', v['core'], v['checks'], und, '--handover', v['hand'], '--maps', maps)
    outside.update({'check report': rep.read_text(encoding='utf-8'), 'understand report': und.read_text(encoding='utf-8'), 'rule results': v['checks'].read_text(encoding='utf-8'),
                    'handover.md': (v['hand'] / 'handover.md').read_text(encoding='utf-8')})
    outside.update({p.name: p.read_text(encoding='utf-8') for p in maps.iterdir() if p.is_file()})
    for where, text in outside.items():
        for token in VERBATIM_ONLY:
            assert token not in text, f'{token} is reproduced in {where}'
    assert 'SharePoint.Files (a fixed address written in the query)' in outside['check report'] and '| Account security | read | DimUser, DimAccount | `code/roles/` |' in outside['check report']
    assert 'Sql.Database (parameter ServerName)' in outside['query-lineage.mmd']
    import run_structural_checks as rsc
    ctx = type('Ctx', (), {'core': {'sources': [{'id': 's1', 'connector': 'Sql.Database', 'first_argument': '"srv-prod-01"', 'evidence': [], 'used_by_query_ids': []}]}})()
    msg = rsc.h_literal_connection(ctx, {'id': 'GOV-00X', 'name': 'n', 'default_severity': 'review', 'severity': 'review', 'result_type': 'OBSERVED', 'authority': 'a', 'interpretation': 'i', 'family': 'GOV', 'tier': 3})
    assert len(msg) == 1 and 'srv-prod-01' not in json.dumps(msg) and 'a server name written into the query' in msg[0]['message'], msg
    # where rules are written into the code: counts and files, never the values
    with (out / 'data' / 'hard-coded-values.csv').open(encoding='utf-8-sig', newline='') as fh:
        hc = {x['object']: x for x in _csv.DictReader(fh)}
    assert hc['FactGL[Amount Band]']['branches'] == '1' and hc['FactGL[Amount Band]']['code_file'] == 'code/calculated-columns/FactGL.Amount Band.dax', hc.get('FactGL[Amount Band]')
    assert hc['GL Staging']['row_filter_steps'] == '1' and int(hc['Account security on DimAccount']['fixed_dates']) == 1
    with (out / 'data' / 'dependencies.csv').open(encoding='utf-8-sig', newline='') as fh:
        deps = {(x['object_kind'], x['object'], x['depends_on']) for x in _csv.DictReader(fh)}
    assert ('measure', 'Amount YTD', '[Total Amount]') in deps and ('calculated table', 'GL Summary', 'FactGL') in deps and ('role', 'Account security', 'DimUser[UPN]') in deps, sorted(deps)[:8]
    with (out / 'data' / 'measures.csv').open(encoding='utf-8-sig', newline='') as fh:
        rows = list(_csv.DictReader(fh))
    assert 'expression' not in rows[0] and next(x for x in rows if x['measure'] == 'Total Amount')['code_file'] == 'code/measures/Finance/Total Amount.dax'
    # --no-code: the guide, diagrams and lists alone
    bare = TMP / 'v09-guide-bare'
    r = run(S / 'build_handover_guide.py', v['core'], v['checks'], bare, '--handover', v['hand'], '--no-code', '--zip')
    info = json.loads(r.stdout.strip().splitlines()[-1])
    assert info['code'] == 'not written' and not (bare / 'code').exists() and not (bare / 'data' / 'hard-coded-values.csv').exists()
    assert 'technical-reference' not in (bare / 'handover-guide.html').read_text(encoding='utf-8')
    import zipfile
    with zipfile.ZipFile(bare / 'handover-pack.zip') as z:
        assert not any('/code/' in n for n in z.namelist())


@case('code companion: object names cannot escape the folder, colliding names get their own files, and counts read code not comments')
def t_v09_units():
    import build_technical_reference as tr
    for bad in ('..\\..\\evil', '../../etc/passwd', 'a/b:c*?"<>|', '...', '', 'CON\x00'):
        s = tr.safe(bad)
        assert s and '/' not in s and '\\' not in s and not s.startswith('.') and '\x00' not in s, repr(s)
    core = {'tables': [], 'measures': [{'id': 'm1', 'name': 'Sales', 'table': 'T', 'expression': 'SUM(T[A])', 'display_folder': None, 'evidence': []},
                                       {'id': 'm2', 'name': 'sales', 'table': 'T', 'expression': 'SUM(T[B])', 'display_folder': None, 'evidence': []},
                                       {'id': 'm3', 'name': 'Empty', 'table': 'T', 'expression': '  ', 'display_folder': '..\\up', 'evidence': []}]}
    objs = tr.collect(core)
    assert len(objs) == 2 and len({o['file'].lower() for o in objs}) == 2 and all(o['file'].startswith('measures/') and '..' not in o['file'] for o in objs), [o['file'] for o in objs]
    w = tr.written_in('IF([Region] = "North", "High", "Low") // IF([x] = "y", 1, 2)', 'DAX')
    assert w['text_comparisons'] == 1 and w['branches'] == 1, w
    assert tr.written_in('CALCULATE([M], T[Code] IN {"a", "b", "c"}, T[Amount] > 10000, T[Flag] = 1)', 'DAX') | {'total': 0} == {'text_comparisons': 0, 'list_items': 3, 'branches': 0, 'number_comparisons': 1, 'fixed_dates': 0, 'replace_steps': 0, 'row_filter_steps': 0, 'inline_tables': 0, 'total': 0}
    m = tr.written_in('let\n  Source = Sql.Database(S, D),\n  T = Source{[Schema="dbo",Item="GL"]}[Data],\n  #"Kept Rows" = Table.SelectRows(T, each [Status] = "Open" and [Posted] >= #date(2024, 4, 1))\nin\n  #"Kept Rows"', 'M')
    assert m['text_comparisons'] == 1 and m['row_filter_steps'] == 1 and m['fixed_dates'] == 1, m
    assert tr.step_names('let\n  Source = Sql.Database(S, D),\n  #"Kept Rows" = Table.SelectRows(Source, each [A] = "x"),\n  Final = #"Kept Rows"\nin\n  Final') == ['Source', 'Kept Rows', 'Final']
    core = load(_v08()['core'])
    core['intake'] = {**(core.get('intake') or {}), 'status': 'BLOCKED'}
    p = TMP / 'v09-blocked-core.json'
    p.write_text(json.dumps(core), encoding='utf-8')
    r = run(S / 'build_technical_reference.py', p, TMP / 'v09-blocked', check=False)
    assert r.returncode != 0 and 'Refusing to copy code' in (r.stderr + r.stdout) and not list((TMP / 'v09-blocked').rglob('*.dax')), r.stderr[-300:]
    core['intake']['status'] = 'READY'
    core['sources'].append({'id': 'source:df', 'model_id': core['models'][0]['id'], 'name': 'PowerPlatform.Dataflows(null)', 'connector': 'PowerPlatform.Dataflows', 'first_argument': 'null', 'argument_is_parameter': False,
                            'used_by_query_ids': [], 'basis': 'DERIVED', 'evidence': []})
    p.write_text(json.dumps(core), encoding='utf-8')
    out = TMP / 'v09-dataflow'
    run(S / 'build_handover_guide.py', p, _v08()['checks'], out)
    assert '1 source is a dataflow' in (out / 'handover-guide.html').read_text(encoding='utf-8') and '1 source is a dataflow' in (out / 'code' / 'technical-reference.html').read_text(encoding='utf-8')


@case('self-check: the smoke test shipped in the installed package passes and names the version')
def t_self_check():
    r = run(S / 'self_check.py')
    assert r.returncode == 0, r.stdout + r.stderr
    assert 'Self-check passed.' in r.stdout and r.stdout.count('PASS  ') == 10 and 'FAIL' not in r.stdout, r.stdout
    assert (ROOT / 'VERSION').read_text(encoding='utf-8').strip() in r.stdout.splitlines()[0]


# --------------------------------------------------------------------------- main
def main():
    for fn in CASES:
        fn()
    width = max(len(n) for n, _, _ in results)
    for name, status, msg in results:
        print(f'{status:5} {name:<{width}}' + (f'  -- {msg}' if msg else ''))
    failed = [r for r in results if r[1] != 'PASS']
    print(f'\n{len(results) - len(failed)}/{len(results)} passed  (scratch: {TMP})')
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
