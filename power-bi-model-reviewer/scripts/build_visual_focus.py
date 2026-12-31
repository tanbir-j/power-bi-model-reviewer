#!/usr/bin/env python3
"""Where to focus in the report: what each page is for, and up to three before-and-after sketches.

Reads the evidence core and the rule results. Optionally reads coverage, to say which stated
requirements each page serves.

The sketches are pointers, not a redesign. The left panel is drawn from settings read out of the
report definition (visual type, title, axis start, background, border, gridlines, labels, colours).
The right panel is a proposal drawn with the same placeholder shapes. Neither panel contains client
data and neither is a Power BI render. Everything here is PROPOSED.

Titles: the proposed title says what the reader is looking at (measure, breakdown, and a slot for unit
and period). It never states a conclusion, because a title in a live report is static text while the
data changes on every refresh and every slicer selection.

Outputs: visual-focus.json, visual-focus.md, focus-<n>.svg
"""
from __future__ import annotations

import argparse
import json
import math
import re
from collections import defaultdict
from pathlib import Path
from xml.sax.saxutils import escape

MAX_SKETCHES = 3
WEIGHTS = {'REP-001': 3, 'REP-002': 3, 'REP-003': 2, 'REP-006': 2, 'REP-004': 1, 'REP-005': 1, 'REP-012': 1}
DRAWN = {'REP-001', 'REP-002', 'REP-003', 'REP-004', 'REP-006'}  # a sketch needs at least one change that can be drawn
GENERIC_FIELD = {'name', 'code', 'key', 'id', 'description', 'desc', 'number', 'no', 'type', 'label'}
TITLE_STANDARD = ('A title says what the reader is looking at: the measure, the breakdown and, where they are fixed, the unit and period. '
                  'It does not state a conclusion. A title in a live report is static text, while the data changes on every refresh and every slicer selection, '
                  'so a conclusion in a title goes stale. A title that states the finding needs a measure-driven title or generated commentary, and is a later step.')
NOTE = ('Pointers, not a redesign. Up to three visuals are sketched to show where attention pays back first. The left panel is drawn from settings read out of the '
        'report definition; the right panel is a proposal. Shapes are placeholders: no client data is used and neither panel is a Power BI render.')
FALLBACK_PALETTE = ['#3B6FB6', '#C8553D', '#6A994E', '#8E6BBF', '#D9A441', '#4BA3A3']
NEUTRAL, NEUTRAL_2, INK, MUTED, FAINT = '#44546A', '#A7B1BC', '#1F2933', '#6B7785', '#E3E7EB'
COLS = [72, 78, 75, 83, 88]
PARTS = [42, 27, 16, 9, 6]
LINE_1 = [62, 64, 63, 67, 70, 69, 73, 76, 75, 79, 82, 85]
LINE_2 = [58, 59, 61, 60, 63, 65, 64, 67, 69, 70, 72, 74]


def load(p):
    p = Path(p)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None


def family(vtype):
    t = (vtype or '').lower()
    if 'combo' in t or ('line' in t and 'column' in t):
        return None
    if 'pie' in t or 'donut' in t:
        return 'part'
    if 'treemap' in t:
        return 'treemap'
    if 'column' in t:
        return 'column'
    if 'bar' in t:
        return 'bar'
    if 'line' in t or 'area' in t:
        return 'line'
    return None


def strip_prefix(entity):
    return re.sub(r'^(dim|fact|bridge)[\s_]*', '', str(entity or ''), flags=re.I).replace('_', ' ').strip() or str(entity or '')


def field_label(b):
    if b.get('display_name'):
        return str(b['display_name'])
    prop = b.get('property') or b.get('level') or b.get('hierarchy')
    ent = strip_prefix(b.get('entity'))
    if not prop:
        return ent
    return f'{ent} {prop}' if str(prop).lower() in GENERIC_FIELD and ent.lower() not in str(prop).lower() else str(prop)


def join_names(names, cap=3):
    names = list(dict.fromkeys(n for n in names if n))
    if len(names) > cap:
        names = names[:cap - 1] + [f'{len(names) - (cap - 1)} more']
    if len(names) <= 1:
        return ''.join(names)
    return ', '.join(names[:-1]) + ' and ' + names[-1]


def is_red(colour):
    m = re.fullmatch(r'#?([0-9a-fA-F]{6})', str(colour or '').strip())
    if not m:
        return False
    r, g, b = (int(m.group(1)[i:i + 2], 16) for i in (0, 2, 4))
    return r >= 180 and g <= 90 and b <= 90


def fmt_num(x):
    return f'{x:,.0f}' if isinstance(x, (int, float)) and float(x).is_integer() else str(x)


def clip(text, n):
    text = str(text)
    return text if len(text) <= n else text[:n - 1].rstrip() + '…'


# --------------------------------------------------------------------------- page purpose

def page_purpose(core, cov):
    rows = (cov or {}).get('rows') or []
    by_measure = defaultdict(list)
    for r in rows:
        if r.get('matched_measure_id'):
            by_measure[r['matched_measure_id']].append(r)
    out = []
    for p in sorted(core.get('report_pages') or [], key=lambda x: (x.get('order') is None, x.get('order') or 0)):
        mids, mnames = [], []
        for b in core.get('report_bindings') or []:
            if b.get('page_id') == p['id'] and b.get('kind') == 'measure' and b.get('resolved_object_id') and b['resolved_object_id'] not in mids:
                mids.append(b['resolved_object_id'])
                mnames.append(b.get('property'))
        serves, seen = [], set()
        for mid in mids:
            for r in by_measure.get(mid, []):
                if r['ref'] not in seen:
                    seen.add(r['ref'])
                    serves.append({'ref': r['ref'], 'kpi': r.get('kpi'), 'record': r.get('record'), 'firm': bool(r.get('firm')), 'audience': r.get('audience'),
                                   'decision': r.get('decision'), 'match_confidence': r.get('match_confidence')})
        if cov is None:
            remark = 'Requirements were not supplied, so what the page is for was not assessed.'
        elif serves:
            remark = None
        elif p.get('hidden'):
            remark = 'Hidden supporting page (tooltip or drillthrough). It is judged with the page that calls it.'
        elif mids:
            remark = 'No stated requirement matches a measure on this page. Ask which decision it supports.'
        else:
            remark = 'No measures are bound on this page.'
        out.append({'page_id': p['id'], 'page': p.get('display_name') or p.get('name'), 'hidden': bool(p.get('hidden')), 'page_type': p.get('page_type'),
                    'measures': mnames, 'serves': serves, 'audiences': sorted({s['audience'] for s in serves if s.get('audience')}), 'remark': remark, 'basis': 'DERIVED'})
    return out


# --------------------------------------------------------------------------- selection and specification

def describe(core, v, fired):
    f = v.get('formatting') or {}
    binds = [b for b in core.get('report_bindings') or [] if b.get('visual_id') == v['id']]
    values = [field_label(b) for b in binds if b.get('kind') in ('measure', 'aggregation')]
    cats = [field_label(b) for b in binds if b.get('kind') not in ('measure', 'aggregation')]
    fam = family(v.get('visual_type'))
    start = f.get('value_axis_start')
    truncated = isinstance(start, (int, float)) and start != 0
    colours = [str(c.get('colour')) for c in f.get('explicit_colours') or [] if c.get('colour')]
    multi = len(dict.fromkeys(values)) > 1
    before = {'type': v.get('visual_type'), 'title': f.get('title_text'), 'title_shown': f.get('title_shown'), 'value_axis_start': start,
              'background': bool(f.get('background_shown')), 'border': bool(f.get('border_shown')), 'gridlines': f.get('value_axis_gridlines'),
              'data_labels': bool(f.get('data_labels_shown')), 'legend': f.get('legend_shown'), 'explicit_colours': colours, 'alt_text': bool(f.get('alt_text')),
              'values': values, 'breakdown': cats, 'basis': 'OBSERVED'}
    proposed = f.get('title_text') or ((join_names(values) or 'Measure') + (' by ' + join_names(cats, 2) if cats else ''))
    after_type = 'sorted bar' if fam in ('part', 'treemap') else {'column': 'column', 'bar': 'bar', 'line': 'line'}[fam]
    after = {'type': after_type, 'title': proposed, 'title_is_proposed': not f.get('title_text'), 'subtitle_slot': 'unit · period · basis',
             'value_axis_start': 0 if truncated else start, 'background': False, 'border': False, 'gridlines': 'none' if after_type != 'line' else 'faint',
             'labels': 'direct', 'legend': False, 'colour': 'one neutral colour; a second, lighter one for a comparison series; an accent only for an exception',
             'basis': 'PROPOSED'}
    changes = []

    def add(change, principle, rule=None, drawn=True):
        changes.append({'change': change, 'principle': principle, 'rule_id': rule, 'drawn': drawn})

    if fam in ('part', 'treemap'):
        add('Part-to-whole chart to a bar chart sorted by size', 'Few: lengths on a common baseline are compared accurately; angles and areas are not', 'REP-001')
    if truncated:
        if fam == 'line':
            add(f'Value axis from {fmt_num(start)} to zero, or keep the range and say so under the title', 'Few, Tufte: a cut axis enlarges small movements', 'REP-002')
        else:
            add(f'Value axis from {fmt_num(start)} to zero', 'Few, Tufte: a bar is read by its length, so it must start at zero', 'REP-002')
    if before['background'] or before['border']:
        add('Remove the ' + ' and '.join(k for k, on in (('background', before['background']), ('border', before['border'])) if on), 'Knaflic: declutter. Few: remove ink that carries no data', 'REP-003')
    if before['gridlines'] is True:
        add('Lighten or remove the gridlines', 'Tufte: data-ink. Gridlines support the data and should not compete with it')
    if before['data_labels'] and fam == 'line':
        add('Label the end of each line, not every point', 'Knaflic: declutter and label directly')
    elif fam in ('part', 'treemap', 'bar'):
        if fam == 'bar':
            add('Sort the bars by size, unless the categories have an order of their own', 'Few: a ranked bar chart is read at a glance')
        add('Label each bar directly and drop the value axis', 'Knaflic: label directly so the reader does not look back and forth')
    if (multi and fam == 'line') or fam in ('part', 'treemap'):
        add('Replace the legend with direct labels', 'Knaflic: label directly. Few: a legend makes the reader match colours')
    if colours:
        add('Explicit ' + ('colours ' if len(colours) > 1 else 'colour ') + ', '.join(colours) + ' to the theme palette'
            + ('. Keep red for exceptions' if any(is_red(c) for c in colours) else ''), 'Knaflic: use colour sparingly and on purpose. Few: one consistent palette', 'REP-006')
    elif fam in ('part', 'treemap'):
        add('One colour for all bars; an accent only for an exception', 'Knaflic: use colour sparingly and on purpose')
    if not f.get('title_text'):
        add(f'Give it a descriptive title: "{proposed}"', 'Few: label clearly so the reader knows what is shown. The wording is the owner\'s', 'REP-004')
    if not f.get('alt_text') and 'REP-007' in fired:
        add('Add alt text', 'WCAG 2.1 SC 1.1.1', 'REP-007', drawn=False)
    if 'REP-005' in fired:
        add('Resolve the overlap with a neighbouring visual', 'Few: align to a grid', 'REP-005', drawn=False)
    if any(b.get('resolution') == 'UNRESOLVED' for b in binds):
        add('Fix the binding to a field that is not in the model before anything else', 'A visual that cannot resolve its field shows nothing', 'REP-008', drawn=False)
    return fam, before, after, changes


def select(core, checks, limit):
    pages = {p['id']: p for p in core.get('report_pages') or []}
    fired = defaultdict(set)
    for r in (checks or {}).get('results') or []:
        if r.get('family') == 'REP':
            for oid in r.get('affected_object_ids') or []:
                fired[oid].add(r['rule_id'])
    nbind = defaultdict(int)
    for b in core.get('report_bindings') or []:
        if b.get('kind') in ('measure', 'aggregation'):
            nbind[b.get('visual_id')] += 1
    cands, skipped = [], defaultdict(int)
    for v in core.get('report_visuals') or []:
        rules = fired.get(v['id'], set())
        if not rules:
            continue
        page = pages.get(v.get('page_id')) or {}
        if page.get('hidden') or v.get('hidden'):
            skipped['on a hidden page or hidden'] += 1
            continue
        if family(v.get('visual_type')) is None:
            skipped['a visual type that is not sketched (tables, cards, slicers, combination charts and others)'] += 1
            continue
        if not rules & DRAWN:
            skipped['nothing to draw: the candidates are about alt text, overlap or font size'] += 1
            continue
        score = sum(WEIGHTS.get(r, 0) for r in rules) + (1 if 'REP-002' in rules and family(v.get('visual_type')) in ('column', 'bar') else 0)
        pos = v.get('position') or {}
        area = (pos.get('width') or 0) * (pos.get('height') or 0)
        cands.append((-score, -nbind.get(v['id'], 0), -area, str(v.get('name')), v, rules, score))
    cands.sort(key=lambda c: c[:4])
    picked, seen_sig = [], set()
    for c in cands:  # first pass: one of each kind of problem, so three sketches teach three lessons
        sig = (family(c[4].get('visual_type')), frozenset(c[5] & DRAWN))
        if sig not in seen_sig and len(picked) < limit:
            seen_sig.add(sig)
            picked.append(c)
    for c in cands:
        if c not in picked and len(picked) < limit:
            picked.append(c)
    picked.sort(key=lambda c: c[:4])
    left = len(cands) - len(picked)
    if left > 0:
        skipped[f'beyond the limit of {limit}'] += left
    return picked, pages, dict(skipped)


# --------------------------------------------------------------------------- drawing

W, H, PW, PH, PX = 760, 348, 365, 268, (10, 385)


def T(x, y, s, size=11, fill=INK, weight='normal', anchor='start', style='normal'):
    return f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" font-weight="{weight}" font-style="{style}" text-anchor="{anchor}">{escape(str(s))}</text>'


def R(x, y, w, h, fill, stroke='none', sw=0, rx=0):
    return f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(w, 0):.1f}" height="{max(h, 0):.1f}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" rx="{rx}"/>'


def L(x1, y1, x2, y2, stroke, sw=1):
    return f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{stroke}" stroke-width="{sw}"/>'


def slice_path(cx, cy, r, a0, a1, hole=0.0):
    def pt(a, rad):
        return cx + rad * math.sin(a), cy - rad * math.cos(a)
    large = 1 if a1 - a0 > math.pi else 0
    x0, y0 = pt(a0, r)
    x1, y1 = pt(a1, r)
    if hole:
        xi1, yi1 = pt(a1, r * hole)
        xi0, yi0 = pt(a0, r * hole)
        return f'M{x0:.1f},{y0:.1f} A{r},{r} 0 {large} 1 {x1:.1f},{y1:.1f} L{xi1:.1f},{yi1:.1f} A{r * hole:.1f},{r * hole:.1f} 0 {large} 0 {xi0:.1f},{yi0:.1f} Z'
    return f'M{cx},{cy} L{x0:.1f},{y0:.1f} A{r},{r} 0 {large} 1 {x1:.1f},{y1:.1f} Z'


def draw_part(x, y, w, h, palette, donut, legend=True):
    out, cx, cy, r = [], x + (w * 0.36 if legend else w / 2), y + h / 2, min(w * 0.3, h * 0.44)
    a, tot = 0.0, sum(PARTS)
    for i, p in enumerate(PARTS):
        b = a + 2 * math.pi * p / tot
        out.append(f'<path d="{slice_path(cx, cy, r, a, b, 0.55 if donut else 0)}" fill="{palette[i % len(palette)]}" stroke="#FFFFFF" stroke-width="1"/>')
        a = b
    if legend:
        for i in range(len(PARTS)):
            ly = y + h / 2 - 40 + i * 18
            out.append(R(x + w * 0.74, ly - 8, 9, 9, palette[i % len(palette)]))
            out.append(T(x + w * 0.74 + 14, ly, 'ABCDE'[i], 10, MUTED))
    return out


def draw_treemap(x, y, w, h, palette):
    boxes = [(0, 0, .42, 1), (.42, 0, .58, .47), (.42, .47, .34, .53), (.76, .47, .24, .31), (.76, .78, .24, .22)]
    out = []
    for i, (bx, by, bw, bh) in enumerate(boxes):
        out.append(R(x + bx * w, y + by * h, bw * w, bh * h, palette[i % len(palette)], '#FFFFFF', 2))
        out.append(T(x + bx * w + 6, y + by * h + 14, 'ABCDE'[i], 10, '#FFFFFF'))
    return out


def draw_hbars(x, y, w, h, colours, label, values=PARTS, slots=True):
    out, n, mx = [], len(values), max(values)
    step = h / n
    for i, p in enumerate(values):
        by = y + i * step + step * 0.18
        bw = (w - 60) * p / mx
        out.append(T(x + 14, by + step * 0.42, 'ABCDE'[i], 10, MUTED, anchor='end'))
        out.append(R(x + 22, by, bw, step * 0.64, colours[i % len(colours)]))
        if slots:
            out.append(R(x + 22 + bw + 5, by + step * 0.2, 16, step * 0.24, FAINT, rx=2))  # the place for a value label
    out.append(T(x + 22, y + h + 13, label, 9, MUTED))
    return out


def grid(x, y, w, h, n, stroke, sw):
    return [L(x, y + h * i / n, x + w, y + h * i / n, stroke, sw) for i in range(n)]


def draw_columns(x, y, w, h, base, top, colour, labels, start_label, gridlines):
    out = []
    px, pw = x + 34, w - 40
    if gridlines:
        out += grid(px, y, pw, h, 4, gridlines[0], gridlines[1])
    step = pw / len(COLS)
    for i, v in enumerate(COLS):
        bh = h * (v - base) / (top - base)
        out.append(R(px + i * step + step * 0.2, y + h - bh, step * 0.6, bh, colour))
        if labels:
            out.append(T(px + i * step + step / 2, y + h - bh - 4, '###', 8, MUTED, anchor='middle'))
    out.append(L(px, y + h, px + pw, y + h, MUTED, 1))
    out.append(T(px - 5, y + h + 3, start_label, 9, INK if start_label != '0' else MUTED, 'bold' if start_label != '0' else 'normal', 'end'))
    return out


def draw_lines(x, y, w, h, base, top, colours, names, every_label, legend, direct, start_label, gridlines):
    out = []
    px = x + 44
    pw = w - 52 - (78 if direct else 0)
    if gridlines:
        out += grid(px, y, pw, h, 4, gridlines[0], gridlines[1])
    series = [LINE_1, LINE_2][:max(1, min(2, len(names)))]
    for si, s in enumerate(series):
        pts = [(px + pw * i / (len(s) - 1), y + h - h * (v - base) / (top - base)) for i, v in enumerate(s)]
        out.append(f'<polyline fill="none" stroke="{colours[si % len(colours)]}" stroke-width="2.2" points="' + ' '.join(f'{a:.1f},{b:.1f}' for a, b in pts) + '"/>')
        if every_label:
            out += [T(a, b - 5, '###', 7, MUTED, anchor='middle') for a, b in pts]
        if direct:
            out.append(T(pts[-1][0] + 6, pts[-1][1] + 3, clip(names[si], 14), 9, colours[si % len(colours)], 'bold'))
    if legend:
        lx = px
        for si in range(len(series)):
            out.append(R(lx, y - 13, 9, 9, colours[si % len(colours)]))
            out.append(T(lx + 13, y - 5, clip(names[si], 16), 9, MUTED))
            lx += 26 + 5.2 * len(clip(names[si], 16))
    out.append(L(px, y + h, px + pw, y + h, MUTED, 1))
    out.append(T(px - 5, y + h + 3, start_label, 9, INK if start_label != '0' else MUTED, 'bold' if start_label != '0' else 'normal', 'end'))
    return out


def panel(x, heading, title, title_fill, title_style, subtitle, card_fill, card_stroke, card_sw):
    out = [T(x, 30, heading, 10, MUTED, 'bold'), R(x, 40, PW, PH, card_fill, card_stroke, card_sw, 3),
           T(x + 12, 62, clip(title, 52), 12.5, title_fill, 'bold' if title_style == 'normal' else 'normal', style=title_style)]
    if subtitle:
        out.append(T(x + 12, 77, subtitle, 9.5, MUTED, style='italic'))
    return out


def sketch(fam, before, after, theme_colours):
    palette = (before['explicit_colours'] + [c for c in theme_colours if c not in before['explicit_colours']] + FALLBACK_PALETTE)[:6]
    names = before['values'] or ['Measure']
    start = before['value_axis_start']
    truncated = isinstance(start, (int, float)) and start != 0
    start_label = fmt_num(start) if truncated else '0'
    heavy = ('#8A8F96', 1.2) if before['gridlines'] is True else (('#E1E4E8', 0.8) if before['gridlines'] is None else None)
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" font-family="Segoe UI, Helvetica, Arial, sans-serif" role="img">',
         '<title>Before and after sketch of one report visual, with placeholder shapes</title>', R(0, 0, W, H, '#FFFFFF')]
    # ---- before
    if before['title']:
        bt, bfill, bstyle = before['title'], INK, 'normal'
    else:
        bt, bfill, bstyle = ('(title switched off)' if before['title_shown'] is False else '(no title set)'), MUTED, 'italic'
    o += panel(PX[0], 'BEFORE · settings read from the report', bt, bfill, bstyle, None, '#E4E4E4' if before['background'] else '#FFFFFF',
               '#2B2B2B' if before['border'] else FAINT, 2 if before['border'] else 1)
    bx, by, bw, bh = PX[0] + 12, 100, PW - 24, PH - 84
    if fam == 'part':
        o += draw_part(bx, by - 12, bw, bh + 20, palette, 'donut' in (before['type'] or '').lower(), legend=before['legend'] is not False)
    elif fam == 'treemap':
        o += draw_treemap(bx, by - 8, bw, bh + 10, palette)
    elif fam == 'column':
        base = 65 if truncated else 0
        o += draw_columns(bx, by, bw, bh, base, 92, palette[0], before['data_labels'], start_label, heavy)
    elif fam == 'bar':
        o += draw_hbars(bx, by - 8, bw, bh, before['explicit_colours'] or palette[:1], 'axis starts at ' + start_label, [16, 42, 9, 27, 6], before['data_labels'])
    else:
        base, top = (56, 87) if truncated else (0, 98)
        o += draw_lines(bx, by + 6, bw, bh - 6, base, top, palette, names, before['data_labels'], len(dict.fromkeys(names)) > 1 and before['legend'] is not False, False, start_label, heavy)
    # ---- after
    ax = PX[1]
    o += panel(ax, 'AFTER · proposed', after['title'], INK, 'normal', after['subtitle_slot'], '#FFFFFF', FAINT, 1)
    cx, cy, cw, ch = ax + 12, 100, PW - 24, PH - 84
    if after['type'] in ('sorted bar', 'bar'):
        o += draw_hbars(cx, cy - 6, cw, ch - 6, [NEUTRAL], 'sorted by size · axis starts at 0')
    elif after['type'] == 'column':
        o += draw_columns(cx, cy, cw, ch, 0, 92, NEUTRAL, False, '0', None)
    else:
        base, top = (56, 87) if (truncated and after['value_axis_start'] != 0) else (0, 98)
        o += draw_lines(cx, cy + 6, cw, ch - 6, base, top, [NEUTRAL, NEUTRAL_2], names, False, False, True, '0', ('#EEF0F2', 0.8))
    o.append(T(10, H - 22, 'Sketch with placeholder shapes. It contains no client data and is not a Power BI render.', 9.5, MUTED))
    o.append(T(10, H - 9, 'Left: settings read from the report definition. Right: a proposal, to show where to look first.', 9.5, MUTED))
    o.append('</svg>')
    return '\n'.join(o) + '\n'


# --------------------------------------------------------------------------- main

def build(core, checks, cov, limit):
    limit = max(0, min(int(limit), MAX_SKETCHES))
    if not core.get('report_pages'):
        return {'status': 'NO_REPORT', 'basis': 'PROPOSED', 'note': 'No report in the pack, so there is nothing to sketch.', 'limit': limit, 'title_standard': TITLE_STANDARD,
                'pages': [], 'focus': [], 'not_sketched': {}}, []
    picked, pages, skipped = select(core, checks, limit)
    theme = (core.get('report_themes') or [{}])[0]
    theme_colours = [c for c in (theme.get('data_colors') or []) if isinstance(c, str)]
    fired_all = defaultdict(set)
    for r in (checks or {}).get('results') or []:
        if r.get('family') == 'REP':
            for oid in r.get('affected_object_ids') or []:
                fired_all[oid].add(r['rule_id'])
    focus, svgs = [], []
    for n, c in enumerate(picked, 1):
        v, rules, score = c[4], c[5], c[6]
        fam, before, after, changes = describe(core, v, fired_all.get(v['id'], set()))
        page = pages.get(v.get('page_id')) or {}
        focus.append({'rank': n, 'visual_id': v['id'], 'page_id': v.get('page_id'), 'page': page.get('display_name') or v.get('page'), 'visual': v.get('name'), 'label': v.get('label') or v.get('name'),
                      'visual_type': v.get('visual_type'), 'selected_for': sorted(rules), 'score': score, 'before': before, 'after': after, 'changes': changes,
                      'sketch': f'focus-{n}.svg', 'evidence_refs': v.get('evidence') or [], 'basis': 'PROPOSED'})
        svgs.append((f'focus-{n}.svg', sketch(fam, before, after, theme_colours)))
    return {'status': 'OK', 'basis': 'PROPOSED', 'note': NOTE, 'limit': limit, 'title_standard': TITLE_STANDARD, 'pages': page_purpose(core, cov),
            'focus': focus, 'not_sketched': skipped}, svgs


def to_md(d):
    md = ['# Where to focus in the report (PROPOSED)\n']
    if d['status'] == 'NO_REPORT':
        return '\n'.join(md + [d['note']]) + '\n'
    md.append(d['note'] + '\n')
    md.append('## What each page is for (DERIVED)\n')
    md.append('| Page | Measures bound | Serves | Audience |\n|---|---|---|---|')
    for p in d['pages']:
        if p['serves']:
            serves = '; '.join(f"{s['ref']} {s['kpi']}" + ('' if s['firm'] else ' (benchmark, unconfirmed)') + (' (candidate match)' if s.get('match_confidence') == 'CANDIDATE' else '') for s in p['serves'])
        else:
            serves = p['remark']
        md.append(f"| {p['page']}{' (hidden)' if p['hidden'] else ''} | {len(p['measures'])} | {serves} | {', '.join(p['audiences']) or '-'} |")
    md.append('\nA page that serves no stated requirement is a question for the owner, not a defect.\n')
    md.append('## Titles\n')
    md.append(d['title_standard'] + '\n')
    md.append(f"## Sketches ({len(d['focus'])} of at most {MAX_SKETCHES})\n")
    if not d['focus']:
        md.append('No visual met the bar for a sketch.')
    for f in d['focus']:
        md.append(f"### {f['rank']}. {f['page']} / {f.get('label') or f['visual']} ({f['visual_type']})\n")
        md.append(f"![Before and after sketch of {f.get('label') or f['visual']}]({f['sketch']})\n")
        md.append('| Change | Why | Rule | In the sketch |\n|---|---|---|---|')
        for c in f['changes']:
            md.append(f"| {c['change']} | {c['principle']} | {c['rule_id'] or '-'} | {'yes' if c['drawn'] else 'no'} |")
        md.append('')
    if d['not_sketched']:
        md.append('Not sketched: ' + '; '.join(f'{n} {reason}' for reason, n in d['not_sketched'].items()) + '. They remain in the rule results.')
    return '\n'.join(md) + '\n'


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('core')
    ap.add_argument('checks')
    ap.add_argument('output_dir')
    ap.add_argument('--coverage', help='coverage directory from match_coverage.py, to say which requirements each page serves')
    ap.add_argument('--limit', type=int, default=MAX_SKETCHES, help=f'number of sketches, at most {MAX_SKETCHES}')
    args = ap.parse_args()
    core = load(args.core)
    checks = load(args.checks) or {'results': []}
    cov = load(Path(args.coverage) / 'coverage.json') if args.coverage else None
    d, svgs = build(core, checks, cov, args.limit)
    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / 'visual-focus.json').write_text(json.dumps(d, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    (out / 'visual-focus.md').write_text(to_md(d), encoding='utf-8')
    for name, svg in svgs:
        (out / name).write_text(svg, encoding='utf-8')
    print(json.dumps({'status': d['status'], 'sketches': len(d['focus']), 'pages': len(d['pages']), 'not_sketched': d['not_sketched'], 'output_dir': str(out)}))


if __name__ == '__main__':
    main()
