#!/usr/bin/env python3
"""PBIR (Power BI enhanced report format) adapter.

Reads the files of one report folder and returns pages, visuals, bindings, filters, bookmarks and
theme records with evidence locators. Handles:

- PBIR v2 folders: definition/report.json, definition/pages/pages.json, pages/<p>/page.json,
  pages/<p>/visuals/<v>/visual.json, definition/bookmarks/*.bookmark.json,
  StaticResources/RegisteredResources/<theme>.json
- legacy single-file definition/report.json with `sections[].visualContainers[].config` as a JSON string

Formatting is summarised, not fully interpreted: the adapter extracts the literal properties the
report-design rules need (title, alt text, axis start, gridlines, labels, background, border,
explicit colours, font sizes) and records which formatting objects are present.
"""
from __future__ import annotations
import hashlib
import json
import re
from typing import Any

CONNECTOR_KINDS = ('Measure', 'Column', 'HierarchyLevel', 'Aggregation')


def lit(node: Any):
    """Extract a literal from {"expr": {"Literal": {"Value": "..."}}} style nodes."""
    if not isinstance(node, dict):
        return None
    expr = node.get('expr', node)
    if isinstance(expr, dict) and 'Literal' in expr:
        v = expr['Literal'].get('Value')
        if isinstance(v, str):
            if len(v) >= 2 and v[0] == "'" and v[-1] == "'":
                return v[1:-1]
            if v in ('true', 'false'):
                return v == 'true'
            m = re.fullmatch(r'(-?\d+(?:\.\d+)?)[DdLl]?', v)
            if m:
                num = m.group(1)
                return float(num) if '.' in num else int(num)
        return v
    if isinstance(expr, dict) and 'solid' in expr:
        return lit(expr['solid'].get('color'))
    if isinstance(expr, dict) and 'ThemeDataColor' in expr:
        return {'theme_colour': expr['ThemeDataColor']}
    return None


def field_ref(field: dict):
    """Normalise a PBIR field reference into kind/entity/property(/hierarchy/level/function)."""
    if not isinstance(field, dict):
        return {'kind': 'unknown', 'raw': field}
    if 'Measure' in field:
        m = field['Measure']
        return {'kind': 'measure', 'entity': _entity(m.get('Expression')), 'property': m.get('Property')}
    if 'Column' in field:
        c = field['Column']
        return {'kind': 'column', 'entity': _entity(c.get('Expression')), 'property': c.get('Property')}
    if 'HierarchyLevel' in field:
        h = field['HierarchyLevel']
        hexpr = (h.get('Expression') or {}).get('Hierarchy') or {}
        return {'kind': 'hierarchy_level', 'entity': _entity(hexpr.get('Expression')), 'hierarchy': hexpr.get('Hierarchy'), 'level': h.get('Level')}
    if 'Aggregation' in field:
        a = field['Aggregation']
        inner = field_ref(a.get('Expression') or {})
        inner.update({'kind': 'aggregation', 'aggregated_kind': inner.get('kind'), 'function': a.get('Function')})
        return inner
    if 'Arithmetic' in field or 'ScopedEval' in field or 'Subquery' in field:
        return {'kind': 'expression', 'raw': json.dumps(field)[:200]}
    return {'kind': 'unknown', 'raw': json.dumps(field)[:200]}


def _entity(expr):
    if isinstance(expr, dict):
        src = expr.get('SourceRef') or {}
        return src.get('Entity') or src.get('Source')
    return None


def _collect_font_sizes(obj, out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == 'fontSize':
                val = lit(v)
                if isinstance(val, (int, float)):
                    out.append(val)
            else:
                _collect_font_sizes(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _collect_font_sizes(v, out)


def _first_prop(objs: dict, obj_name: str, prop: str):
    arr = objs.get(obj_name) if isinstance(objs, dict) else None
    if isinstance(arr, list):
        for entry in arr:
            props = (entry or {}).get('properties') or {}
            if prop in props:
                return lit(props[prop])
    return None


def formatting_summary(visual: dict, container: dict):
    objs = visual.get('objects') or {}
    vco = visual.get('visualContainerObjects') or container.get('visualContainerObjects') or {}
    colours = []
    for entry in (objs.get('dataPoint') or []):
        fill = ((entry or {}).get('properties') or {}).get('fill')
        c = lit(fill)
        if c:
            colours.append({'colour': c, 'selector': (entry or {}).get('selector')})
    fonts = []
    _collect_font_sizes(objs, fonts)
    _collect_font_sizes(vco, fonts)
    return {
        'title_shown': _first_prop(vco, 'title', 'show'),
        'title_text': _first_prop(vco, 'title', 'text'),
        'subtitle_text': _first_prop(vco, 'subTitle', 'text'),
        'alt_text': _first_prop(vco, 'general', 'altText'),
        'background_shown': _first_prop(vco, 'background', 'show'),
        'border_shown': _first_prop(vco, 'border', 'show'),
        'value_axis_start': _first_prop(objs, 'valueAxis', 'start'),
        'value_axis_end': _first_prop(objs, 'valueAxis', 'end'),
        'value_axis_gridlines': _first_prop(objs, 'valueAxis', 'gridlineShow'),
        'value_axis_log': _first_prop(objs, 'valueAxis', 'axisScale'),
        'secondary_axis_shown': _first_prop(objs, 'y2Axis', 'show') if 'y2Axis' in objs else None,
        'data_labels_shown': _first_prop(objs, 'labels', 'show'),
        'legend_shown': _first_prop(objs, 'legend', 'show'),
        'legend_position': _first_prop(objs, 'legend', 'position'),
        'explicit_colours': colours,
        'font_sizes': sorted(set(fonts)),
        'objects_present': sorted(objs.keys()) if isinstance(objs, dict) else [],
        'container_objects_present': sorted(vco.keys()) if isinstance(vco, dict) else [],
    }


def _literal_kinds(node, out):
    """Kinds of the literal values inside a filter condition. The values themselves are never kept: a
    filter value can be client data (a customer, a cost centre), and the finding does not need it."""
    if isinstance(node, dict):
        ln = node.get('Literal')
        if isinstance(ln, dict) and 'Value' in ln:
            s = str(ln.get('Value'))
            if s == 'null':
                out.append('null')
            elif s in ('true', 'false'):
                out.append('boolean')
            elif s.startswith("datetime'"):
                out.append('date')
            elif len(s) >= 2 and s[0] == "'" and s[-1] == "'":
                out.append('text')
            elif re.fullmatch(r'-?\d+(?:\.\d+)?[DdLlMm]?', s):
                out.append('number')
            else:
                out.append('other')
        for v in node.values():
            _literal_kinds(v, out)
    elif isinstance(node, list):
        for v in node:
            _literal_kinds(v, out)
    return out


def _operators(cond, out):
    if isinstance(cond, dict):
        for k, v in cond.items():
            if k in ('Not', 'And', 'Or'):
                if k == 'Not':
                    out.append('Not')
                for inner in (v.values() if isinstance(v, dict) else []):
                    _operators(inner, out)
            else:
                out.append(k)
    return out


def _canonical(node, aliases):
    """The condition with source aliases replaced by table names, so the same filter always serialises the same way."""
    if isinstance(node, dict):
        if set(node) == {'Source'} and node['Source'] in aliases:
            return {'Entity': aliases[node['Source']]}
        return {k: _canonical(v, aliases) for k, v in node.items()}
    if isinstance(node, list):
        return [_canonical(v, aliases) for v in node]
    return node


def filter_shape(flt, context=''):
    """What a filter condition does, without its values: how many hard-coded values, of what kind, under which operators.

    The fingerprint is a truncated hash of the whole condition, values included. It exists so that a change of
    value (one year for another) is detected by the diff when the count and kind stay the same. It is a change
    detector, not protection: someone holding the core could test guesses against it for a small set of values."""
    if not isinstance(flt, dict):
        return {'literal_count': 0, 'literal_kinds': [], 'operators': [], 'fingerprint': None}
    ops = []
    for w in flt.get('Where') or []:
        _operators((w or {}).get('Condition') or {}, ops)
    kinds = _literal_kinds(flt, [])
    fp = None
    if flt.get('Where'):
        aliases = {f.get('Name'): f.get('Entity') for f in flt.get('From') or [] if isinstance(f, dict) and f.get('Name')}
        canon = json.dumps(_canonical(flt['Where'], aliases), sort_keys=True, separators=(',', ':'))
        fp = hashlib.sha256((context + '|' + canon).encode('utf-8')).hexdigest()[:10]
    return {'literal_count': sum(1 for k in kinds if k != 'null'), 'literal_kinds': sorted(set(kinds)), 'operators': ops, 'fingerprint': fp}


def _ctx(fr):
    return f"{(fr or {}).get('entity')}.{(fr or {}).get('property') or (fr or {}).get('level')}"


def _filters(cfg: dict, level: str, owner: str, file=None):
    out = []
    for i, f in enumerate(((cfg or {}).get('filters') or [])):
        fr = field_ref(f.get('field') or {})
        out.append({'name': f.get('name'), 'level': level, 'owner': owner, 'type': f.get('type'),
                    'field': fr, 'locked': f.get('isLockedInViewMode'), 'hidden': f.get('isHiddenInViewMode'),
                    **filter_shape(f.get('filter'), _ctx(fr)), 'how_created': f.get('howCreated'), '_file': file, '_locator': f'$.filterConfig.filters[{i}]'})
    return out


def _legacy_filters(raw, level: str, owner: str, file=None, locator='$'):
    """Filters in a legacy report.json are a JSON string holding a list."""
    try:
        items = json.loads(raw) if isinstance(raw, str) else (raw or [])
    except Exception:
        return []
    out = []
    for i, f in enumerate(items if isinstance(items, list) else []):
        if not isinstance(f, dict):
            continue
        fr = field_ref(f.get('expression') or {})
        out.append({'name': f.get('name'), 'level': level, 'owner': owner, 'type': f.get('type'),
                    'field': fr, 'locked': f.get('isLockedInViewMode'), 'hidden': f.get('isHiddenInViewMode'),
                    **filter_shape(f.get('filter'), _ctx(fr)), 'how_created': f.get('howCreated'), '_file': file, '_locator': f'{locator}.filters[{i}]'})
    return out


def _bookmark_filters(es: dict):
    """The filter state a bookmark restores, at report, page and visual scope."""
    out = []

    def take(container, scope, owner):
        for f in ((((container or {}).get('filters')) or {}).get('byExpr')) or []:
            if isinstance(f, dict):
                fr = field_ref(f.get('expression') or f.get('field') or {})
                out.append({'scope': scope, 'owner': owner, 'field': fr, **filter_shape(f.get('filter'), _ctx(fr))})

    take(es, 'report', None)
    for sec, sv in ((es or {}).get('sections') or {}).items():
        take(sv, 'page', sec)
        for vc, vv in (((sv or {}).get('visualContainers')) or {}).items():
            take(vv, 'visual', vc)
    return out


def parse_pbir(files: dict[str, str]):
    """files: relative path (posix) -> text, for one report folder. Returns dict of record lists."""
    out = {'report': {}, 'pages': [], 'visuals': [], 'bindings': [], 'filters': [], 'bookmarks': [], 'report_measures': [], 'theme': None,
           'adapters': [], 'diagnostics': []}
    # ---- report.json (v2 or legacy) ----
    report_path = next((p for p in files if p.endswith('definition/report.json') or p == 'report.json'), None)
    report = {}
    if report_path:
        try:
            report = json.loads(files[report_path])
        except Exception as e:
            out['diagnostics'].append({'file': report_path, 'issue': f'report.json unreadable: {e}'})
    theme_name = None
    if isinstance(report, dict):
        tc = report.get('themeCollection') or {}
        theme_name = ((tc.get('customTheme') or {}).get('name')) or None
        declared = [v for v in (report.get('publicCustomVisuals') or []) if isinstance(v, str)]
        declared += [rp.get('name') for rp in (report.get('resourcePackages') or []) if isinstance(rp, dict) and rp.get('type') == 'CustomVisual' and rp.get('name')]
        out['report'] = {'base_theme': (tc.get('baseTheme') or {}).get('name'), 'custom_theme': theme_name,
                         'settings': report.get('settings'), 'custom_visuals_declared': sorted(set(declared)), 'evidence': [{'file': report_path, 'locator': '$'}]}
        out['filters'] += _filters(report.get('filterConfig'), 'report', report_path, report_path)
        if 'sections' in report:
            out['filters'] += _legacy_filters(report.get('filters'), 'report', report_path, report_path)
            _parse_legacy(report, report_path, out)
            out['adapters'].append({'file': report_path, 'adapter': 'pbir-legacy-report-json', 'coverage_status': 'PARTIAL',
                                    'warning': 'legacy single-file report; visual config parsed from stringified JSON'})
    # ---- theme ----
    for p, t in files.items():
        if '/RegisteredResources/' in p and p.endswith('.json'):
            try:
                th = json.loads(t)
            except Exception:
                continue
            if isinstance(th, dict) and ('dataColors' in th or th.get('name') == theme_name):
                out['theme'] = {'name': th.get('name'), 'data_colors': th.get('dataColors'), 'background': th.get('background'),
                                'foreground': th.get('foreground'), 'table_accent': th.get('tableAccent'),
                                'text_classes': th.get('textClasses'), 'evidence': [{'file': p, 'locator': '$'}]}
                break
    # ---- v2 pages ----
    pages_meta = {}
    pm_path = next((p for p in files if p.endswith('definition/pages/pages.json')), None)
    if pm_path:
        try:
            pages_meta = json.loads(files[pm_path])
        except Exception as e:
            out['diagnostics'].append({'file': pm_path, 'issue': f'pages.json unreadable: {e}'})
    order = pages_meta.get('pageOrder') or []
    page_paths = sorted(p for p in files if re.search(r'definition/pages/[^/]+/page\.json$', p))
    for pp in page_paths:
        try:
            pg = json.loads(files[pp])
        except Exception as e:
            out['diagnostics'].append({'file': pp, 'issue': f'page.json unreadable: {e}'})
            continue
        name = pg.get('name') or pp.split('/')[-2]
        rec = {'name': name, 'display_name': pg.get('displayName'), 'display_option': pg.get('displayOption'),
               'width': pg.get('width'), 'height': pg.get('height'),
               'hidden': pg.get('visibility') == 'HiddenInViewMode', 'page_type': pg.get('type') or 'Standard',
               'order': order.index(name) if name in order else None, 'is_active': pages_meta.get('activePageName') == name,
               'visual_count': 0, 'evidence': [{'file': pp, 'locator': '$'}]}
        out['pages'].append(rec)
        out['filters'] += _filters(pg.get('filterConfig'), 'page', name, pp)
        out['adapters'].append({'file': pp, 'adapter': 'pbir-page', 'coverage_status': 'FULL_BY_ADAPTER'})
    page_names = {p['name'] for p in out['pages']}
    visual_paths = sorted(p for p in files if re.search(r'definition/pages/[^/]+/visuals/[^/]+/visual\.json$', p))
    for vp in visual_paths:
        page_name = vp.split('/')[-4]
        try:
            vj = json.loads(files[vp])
        except Exception as e:
            out['diagnostics'].append({'file': vp, 'issue': f'visual.json unreadable: {e}'})
            continue
        _add_visual(out, vj, page_name, vp)
        if page_name in page_names:
            for p in out['pages']:
                if p['name'] == page_name:
                    p['visual_count'] += 1
        else:
            out['diagnostics'].append({'file': vp, 'issue': f'visual belongs to unknown page {page_name}'})
        out['adapters'].append({'file': vp, 'adapter': 'pbir-visual', 'coverage_status': 'PARTIAL',
                                'note': 'bindings, position and formatting summary captured; full formatting semantics not interpreted'})
    # ---- bookmarks ----
    for bp in sorted(p for p in files if p.endswith('.bookmark.json')):
        try:
            bj = json.loads(files[bp])
        except Exception:
            continue
        es = bj.get('explorationState') or {}
        opts = bj.get('options') or {}
        out['bookmarks'].append({'name': bj.get('name'), 'display_name': bj.get('displayName'), 'target_page': es.get('activeSection'),
                                 'suppress_data': bool(opts.get('suppressData')), 'target_visual_count': len(opts.get('targetVisualNames') or []),
                                 'filters': _bookmark_filters(es), 'evidence': [{'file': bp, 'locator': '$'}]})
    # ---- report-level measures (defined in the report, outside the model) ----
    for xp in sorted(p for p in files if p.endswith('definition/reportExtensions.json')):
        try:
            xj = json.loads(files[xp])
        except Exception as e:
            out['diagnostics'].append({'file': xp, 'issue': f'reportExtensions.json unreadable: {e}'})
            continue
        for ei, ent in enumerate((xj.get('entities') or []) if isinstance(xj, dict) else []):
            for mi, m in enumerate((ent or {}).get('measures') or []):
                out['report_measures'].append({'entity': ent.get('name'), 'name': m.get('name'), 'expression': m.get('expression'), 'data_type': m.get('dataType'),
                                               'format_string': m.get('formatString'), 'evidence': [{'file': xp, 'locator': f'$.entities[{ei}].measures[{mi}]'}]})
        out['adapters'].append({'file': xp, 'adapter': 'pbir-report-extensions', 'coverage_status': 'FULL_BY_ADAPTER'})
    return out


def _add_visual(out, vj: dict, page_name: str, path: str, position=None, legacy=None):
    visual = vj.get('visual') or {}
    vtype = visual.get('visualType') or (legacy or {}).get('visualType')
    name = vj.get('name') or (legacy or {}).get('name')
    pos = position or vj.get('position') or {}
    fmt = formatting_summary(visual if visual else (legacy or {}), vj)
    rec = {'name': name, 'page': page_name, 'visual_type': vtype, 'is_group': 'visualGroup' in vj,
           'parent_group': vj.get('parentGroupName'), 'hidden': bool(vj.get('isHidden')),
           'position': {k: pos.get(k) for k in ('x', 'y', 'z', 'width', 'height', 'tabOrder')},
           'drill_filter_other_visuals': visual.get('drillFilterOtherVisuals'), 'formatting': fmt,
           'evidence': [{'file': path, 'locator': '$'}]}
    out['visuals'].append(rec)
    qs = ((visual.get('query') or {}).get('queryState') or {}) if visual else {}
    for role, spec in qs.items():
        for i, proj in enumerate((spec or {}).get('projections') or []):
            fr = field_ref(proj.get('field') or {})
            out['bindings'].append({'visual': name, 'page': page_name, 'role': role, 'index': i, **fr,
                                    'query_ref': proj.get('queryRef'), 'native_query_ref': proj.get('nativeQueryRef'),
                                    'display_name': proj.get('displayName'), 'active': proj.get('active'),
                                    'evidence': [{'file': path, 'locator': f'$.visual.query.queryState.{role}.projections[{i}]'}]})
    if legacy and legacy.get('bindings'):
        for b in legacy['bindings']:
            b.update({'visual': name, 'page': page_name, 'evidence': [{'file': path, 'locator': legacy.get('locator', '$')}]})
            out['bindings'].append(b)
    out['filters'] += _filters(vj.get('filterConfig'), 'visual', name, path)


def _parse_legacy(report: dict, path: str, out: dict):
    for si, sec in enumerate(report.get('sections') or []):
        name = sec.get('name') or f'section{si}'
        out['pages'].append({'name': name, 'display_name': sec.get('displayName'), 'display_option': sec.get('displayOption'),
                             'width': sec.get('width'), 'height': sec.get('height'), 'hidden': False, 'page_type': 'Standard',
                             'order': si, 'is_active': False, 'visual_count': len(sec.get('visualContainers') or []),
                             'evidence': [{'file': path, 'locator': f'$.sections[{si}]'}]})
        out['filters'] += _legacy_filters(sec.get('filters'), 'page', name, path, f'$.sections[{si}]')
        for vi, vc in enumerate(sec.get('visualContainers') or []):
            cfg = vc.get('config')
            try:
                cfg = json.loads(cfg) if isinstance(cfg, str) else (cfg or {})
            except Exception:
                cfg = {}
            sv = cfg.get('singleVisual') or {}
            aliases = {f.get('Name'): f.get('Entity') for f in ((sv.get('prototypeQuery') or {}).get('From') or [])}
            select = {}
            for s in ((sv.get('prototypeQuery') or {}).get('Select') or []):
                fr = field_ref({k: v for k, v in s.items() if k in CONNECTOR_KINDS})
                if fr.get('entity') in aliases:
                    fr['entity'] = aliases[fr['entity']]
                select[s.get('Name')] = fr
            bindings = []
            for role, projs in (sv.get('projections') or {}).items():
                for i, pr in enumerate(projs or []):
                    fr = dict(select.get(pr.get('queryRef')) or {'kind': 'unknown'})
                    fr.update({'role': role, 'index': i, 'query_ref': pr.get('queryRef')})
                    bindings.append(fr)
            legacy = {'visualType': sv.get('visualType'), 'name': cfg.get('name') or f'{name}-visual{vi}', 'objects': sv.get('objects') or {},
                      'visualContainerObjects': sv.get('vcObjects') or {}, 'bindings': bindings, 'locator': f'$.sections[{si}].visualContainers[{vi}]'}
            pos = {k: vc.get(k) for k in ('x', 'y', 'z', 'width', 'height', 'tabOrder')}
            _add_visual(out, {'name': legacy['name'], 'visualContainerObjects': legacy['visualContainerObjects']}, name, path, position=pos, legacy=legacy)
            out['filters'] += _legacy_filters(vc.get('filters'), 'visual', legacy['name'], path, legacy['locator'])


if __name__ == '__main__':
    import sys
    from pathlib import Path
    root = Path(sys.argv[1])
    files = {p.relative_to(root).as_posix(): p.read_text(encoding='utf-8-sig') for p in root.rglob('*') if p.is_file() and p.suffix in ('.json', '.pbir')}
    print(json.dumps(parse_pbir(files), indent=2)[:6000])
