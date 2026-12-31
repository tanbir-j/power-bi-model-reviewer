#!/usr/bin/env python3
"""Subject-area data model diagrams, drawn as SVG with no dependencies.

One diagram per subject area, never one diagram of the whole model: a 47-table model on one page is
unreadable, and a handover reader needs to see one star at a time. Facts sit in the centre column,
the dimensions they share sit either side, and anything reached through a bridge sits on the outside.

    subject_area_svg(spec) -> str

spec = {
  'title': str, 'subtitle': str,
  'facts':  [{'name', 'grain', 'source', 'notes': [str], 'secured': bool, 'calculated': bool}],
  'dims':   [{'name', 'calculated': bool, 'secured': bool, 'note': str}],
  'edges':  [{'fact', 'dim', 'fact_col', 'dim_col', 'active': bool, 'bidirectional': bool, 'many_to_many': bool}],
  'outriggers': [{'dim', 'to', 'via', 'bidirectional': bool, 'note': str}],
  'footer': [str],
}

Everything drawn is read from the model definition. Grain and purpose are INFERRED until an owner confirms them,
and the diagram says so.
"""
from __future__ import annotations

from xml.sax.saxutils import escape

W = 1200
COL = {'out_l': (24, 150), 'dim_l': (214, 204), 'fact': (478, 244), 'dim_r': (782, 204), 'out_r': (1026, 150)}
INK, MUTED, RULE, PAPER, CARD = '#1B2733', '#64748B', '#D8DEE6', '#F6F8FA', '#FFFFFF'
FACT_COLOURS = ['#1F5FA8', '#B8651B', '#2E7D5B', '#7B4BA8', '#A8324A']
DIM_H, DIM_GAP, FACT_GAP = 46, 12, 34
FONT = "'Segoe UI', Inter, Helvetica, Arial, sans-serif"


def T(x, y, s, size=11, fill=INK, weight='normal', anchor='start', style='normal'):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" font-weight="{weight}" font-style="{style}" '
            f'text-anchor="{anchor}">{escape(str(s))}</text>')


def R(x, y, w, h, fill, stroke='none', sw=1, rx=8):
    return f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>'


def clip(s, n):
    s = str(s)
    return s if len(s) <= n else s[:n - 1].rstrip() + '…'


def tag(x, y, label, fill='#EEF2F6', ink=MUTED):
    w = 7 + 5.6 * len(label)
    return R(x - w, y, w, 15, fill, rx=7) + T(x - w / 2, y + 10.8, label, 8.5, ink, 'bold', 'middle'), w


def lock(x, y, colour):
    """A small padlock: the table carries a row-level security filter."""
    return (f'<g transform="translate({x:.1f},{y:.1f})"><rect x="0" y="5" width="10" height="8" rx="1.6" fill="{colour}"/>'
            f'<path d="M2.2,5 V3.4 a2.8,2.8 0 0 1 5.6,0 V5" fill="none" stroke="{colour}" stroke-width="1.5"/></g>')


def wrap(text, n):
    words, lines, cur = str(text).split(), [], ''
    for w in words:
        if len(cur) + len(w) + 1 > n and cur:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + ' ' + w).strip()
    return lines + ([cur] if cur else [])


def subject_area_svg(spec):
    facts, dims, edges = spec['facts'], spec['dims'], spec['edges']
    fidx = {f['name']: i for i, f in enumerate(facts)}
    colour = {f['name']: FACT_COLOURS[i % len(FACT_COLOURS)] for i, f in enumerate(facts)}
    by_dim = {}
    for e in edges:
        by_dim.setdefault(e['dim'], []).append(e)
    outs = {o['dim']: o for o in spec.get('outriggers') or []}

    # order dimensions by the facts they serve, so lines fan out without crossing; then deal them left and right
    def bary(d):
        es = by_dim.get(d['name']) or []
        return sum(fidx[e['fact']] for e in es) / max(len(es), 1)
    ordered = sorted(dims, key=lambda d: (bary(d), d['name']))
    side = {'dim_l': [], 'dim_r': []}
    for i, d in enumerate(ordered):
        side['dim_l' if i % 2 == 0 else 'dim_r'].append(d)

    # fact cards: height from their text
    fact_h = []
    for f in facts:
        body = wrap('Grain: ' + (f.get('grain') or 'not stated'), 38)[:2] + ([f"Source: {clip(f['source'], 30)}"] if f.get('source') else []) + [clip(n, 40) for n in (f.get('notes') or [])[:2]]
        f['_body'] = body
        fact_h.append(38 + 15 * len(body) + 10)
    titled = spec.get('show_title', True)
    top = 96 if titled else 28
    detail = bool(spec.get('detail'))  # one row per relationship inside each dimension card: key column, cardinality, state

    def dim_h(d):
        return DIM_H if not detail else 42 + 15 * max(len(by_dim.get(d['name']) or []), 1) + 4
    col_h = {k: sum(dim_h(d) for d in v) + max(len(v) - 1, 0) * DIM_GAP for k, v in side.items()}
    facts_h = sum(fact_h) + FACT_GAP * (len(facts) - 1)
    body_h = max(max(col_h.values()), facts_h)
    pos = {}
    for k, ds in side.items():
        y = top + (body_h - col_h[k]) / 2
        for d in ds:
            pos[d['name']] = (COL[k][0], y, k)
            y += dim_h(d) + DIM_GAP
    fpos, y = {}, top + (body_h - facts_h) / 2
    for f, h in zip(facts, fact_h):
        fpos[f['name']] = (COL['fact'][0], y, h)
        y += h + FACT_GAP

    footer = spec.get('footer') or []
    legend_y = top + body_h + 34
    H = legend_y + 36 + 16 * len(footer) + 8
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H:.0f}" width="{W}" height="{H:.0f}" font-family="{FONT}" role="img">',
         f'<title>{escape(spec["title"])}</title>', R(0, 0, W, H, PAPER, rx=0)]
    if titled:
        o += [T(24, 40, spec['title'], 21, INK, '600'), T(24, 62, spec.get('subtitle') or '', 12.5, MUTED)]

    # ---- lines first, so cards sit on top of them
    for k in ('dim_l', 'dim_r'):
        left = k == 'dim_l'
        per_fact = {}
        for d in side[k]:
            for e in by_dim.get(d['name']) or []:
                per_fact.setdefault(e['fact'], []).append((pos[d['name']][1], d['name'], e))
        for fname, items in per_fact.items():
            items.sort(key=lambda x: x[0])
            fx, fy, fh = fpos[fname]
            n = len(items)
            for j, (dy, dname, e) in enumerate(items):
                dx = pos[dname][0]
                es = sorted(by_dim[dname], key=lambda q: fidx[q['fact']])
                off = (es.index(e) - (len(es) - 1) / 2) * 9
                ya = dy + 44 + 15 * es.index(e) if detail else dy + DIM_H / 2 + off
                x1, y1 = (dx + COL[k][1], ya) if left else (dx, ya)
                x2, y2 = (fx, fy + 16 + (fh - 32) * (j + 0.5) / n) if left else (fx + COL['fact'][1], fy + 16 + (fh - 32) * (j + 0.5) / n)
                mx = (x1 + x2) / 2
                dash = '' if e.get('active', True) else ' stroke-dasharray="5 4"'
                o.append(f'<path d="M{x1:.1f},{y1:.1f} C{mx:.1f},{y1:.1f} {mx:.1f},{y2:.1f} {x2:.1f},{y2:.1f}" fill="none" stroke="{colour[fname]}" stroke-width="1.7" stroke-opacity="0.78"{dash}>'
                         f'<title>{escape(fname)}[{escape(str(e.get("fact_col")))}] to {escape(dname)}[{escape(str(e.get("dim_col")))}]</title></path>')
                o.append(f'<circle cx="{x2:.1f}" cy="{y2:.1f}" r="2.6" fill="{colour[fname]}"/>')
                if (e.get('bidirectional') or e.get('many_to_many')) and not detail:
                    lab = ('both ways' if e.get('bidirectional') else '') + (' many-to-many' if e.get('many_to_many') else '')
                    o.append(R(mx - 34, (y1 + y2) / 2 - 8, 68, 15, '#FFF4E0', '#E5B567', 1, 7) + T(mx, (y1 + y2) / 2 + 3, lab.strip(), 8.5, '#8A5A00', 'bold', 'middle'))

    # ---- outriggers: what sits behind a dimension, reached through a bridge
    for dname, og in outs.items():
        if dname not in pos:
            continue
        dx, dy, k = pos[dname]
        ok = 'out_l' if k == 'dim_l' else 'out_r'
        ox, ow = COL[ok]
        x1, x2 = (ox + ow, dx) if k == 'dim_l' else (dx + COL[k][1], ox)
        yy = dy + DIM_H / 2
        o.append(f'<line x1="{x1:.1f}" y1="{yy:.1f}" x2="{x2:.1f}" y2="{yy:.1f}" stroke="{MUTED}" stroke-width="1.5" stroke-dasharray="1 0"/>')
        if og.get('bidirectional'):
            o.append(f'<circle cx="{(x1 + x2) / 2:.1f}" cy="{yy:.1f}" r="8.5" fill="#FFF4E0" stroke="#E5B567"/>' + T((x1 + x2) / 2, yy + 3.6, '⇄', 10.5, '#8A5A00', 'bold', 'middle'))
        o.append(R(ox, dy, ow, DIM_H, '#EEF2F6', RULE))
        o.append(T(ox + 10, dy + 19, clip(og['to'], 22), 11.5, INK, '600'))
        o.append(T(ox + 10, dy + 34, clip('via ' + og['via'], 27), 9, MUTED))
        if og.get('secured'):
            o.append(lock(ox + ow - 18, dy + 6, '#475569'))
        if og.get('note'):
            for li, line in enumerate(wrap(og['note'], 27)[:3]):
                o.append(T(ox + 10, dy + DIM_H + 15 + 12 * li, line, 9.5, MUTED, style='italic'))

    # ---- dimension cards
    for k in ('dim_l', 'dim_r'):
        for d in side[k]:
            x, y, _ = pos[d['name']]
            w, hh = COL[k][1], dim_h(d)
            o.append(R(x, y, w, hh, CARD, RULE))
            o.append(R(x, y + 8, 3.5, hh - 16, '#9FB1C4', rx=1.5))
            o.append(T(x + 14, y + 19.5, clip(d['name'], 25), 12, INK, '600'))
            es = sorted(by_dim.get(d['name']) or [], key=lambda q: fidx[q['fact']])
            cols = list(dict.fromkeys(e.get('fact_col') for e in es if e.get('fact_col')))
            dcol = next((e.get('dim_col') for e in es if e.get('dim_col')), '')
            if detail:
                o.append(T(x + 14, y + 33, clip('key ' + str(dcol), 21 if d.get('calculated') else 34), 9.5, MUTED))
                for ri, e in enumerate(es):
                    ry = y + 48 + 15 * ri
                    o.append(f'<circle cx="{x + 17:.1f}" cy="{ry - 3.5:.1f}" r="3" fill="{colour[e["fact"]]}"/>')
                    o.append(T(x + 26, ry, clip(e.get('fact_col') or dcol, 22), 9.5, INK))
                    state = ' '.join(x_ for x_ in (e.get('cardinality') or '*:1', 'inactive' if not e.get('active', True) else '', 'both ways' if e.get('bidirectional') else '') if x_)
                    o.append(T(x + w - 10, ry, state, 9, '#8A5A00' if (e.get('bidirectional') or not e.get('active', True)) else MUTED, 'bold' if e.get('bidirectional') else 'normal', 'end'))
            else:
                sub = d.get('note') or (dcol if cols == [dcol] or not cols else f"{dcol} ← {', '.join(cols)}")
                o.append(T(x + 14, y + 35, clip(sub, 21 if d.get('calculated') else 34), 9.5, MUTED))
            if d.get('calculated'):
                o.append(tag(x + w - 8, y + 24, 'CALCULATED')[0])
            if d.get('secured'):
                o.append(lock(x + w - 20, y + 6, '#475569'))

    # ---- fact cards
    for f in facts:
        x, y, h = fpos[f['name']]
        w, c = COL['fact'][1], colour[f['name']]
        o.append(R(x, y, w, h, CARD, c, 1.4))
        o.append(f'<path d="M{x:.1f},{y + 30:.1f} V{y + 8:.1f} a8,8 0 0 1 8,-8 H{x + w - 8:.1f} a8,8 0 0 1 8,8 V{y + 30:.1f} Z" fill="{c}"/>')
        o.append(T(x + 12, y + 20, clip(f['name'], 26), 12.5, '#FFFFFF', '600'))
        o.append(T(x + w - 12, y + 20, 'CALCULATED FACT' if f.get('calculated') else 'FACT', 8.5, '#FFFFFF', 'bold', 'end'))
        for li, line in enumerate(f['_body']):
            o.append(T(x + 12, y + 48 + 15 * li, line, 10.5, INK if li == 0 or not line.startswith(('Source', 'Grain')) else MUTED))
        if f.get('secured'):
            o.append(lock(x + w - 22, y + h - 20, c))

    # ---- legend and footer
    lx = 24
    o.append(f'<line x1="24" y1="{legend_y - 16:.1f}" x2="{W - 24}" y2="{legend_y - 16:.1f}" stroke="{RULE}"/>')
    for f in facts:
        o.append(f'<line x1="{lx}" y1="{legend_y:.1f}" x2="{lx + 26}" y2="{legend_y:.1f}" stroke="{colour[f["name"]]}" stroke-width="2.2"/>')
        o.append(T(lx + 32, legend_y + 3.8, f['name'], 10.5, INK))
        lx += 44 + 6.2 * len(f['name'])
    o.append(lock(lx + 6, legend_y - 9, '#475569') + T(lx + 22, legend_y + 3.8, 'row-level security filter on the table', 10.5, INK))
    if any(not e.get('active', True) for e in edges):
        lx += 22 + 6.0 * len('row-level security filter on the table') + 24
        o.append(f'<line x1="{lx}" y1="{legend_y:.1f}" x2="{lx + 26}" y2="{legend_y:.1f}" stroke="{MUTED}" stroke-width="1.8" stroke-dasharray="5 4"/>')
        o.append(T(lx + 32, legend_y + 3.8, 'inactive relationship, used only where a measure asks for it', 10.5, INK))
    o.append(T(24, legend_y + 24, ('Each row in a dimension card is one relationship: the fact column that joins to the key, the cardinality (*:1 is many fact rows to one dimension row) and its state.' if detail else
                                   'Each line is a relationship: one row in the dimension to many rows in the fact, filtering from dimension to fact, unless the line is marked.'), 10.5, MUTED))
    for i, line in enumerate(footer):
        o.append(T(24, legend_y + 42 + 16 * i, line, 10.5, MUTED))
    o.append('</svg>')
    return '\n'.join(o) + '\n'


def security_svg(spec):
    """Who is restricted, where the restriction sits, and how far it travels.

    spec = {'title', 'subtitle', 'roles': [{'name', 'tables': [names]}], 'filtered': [{'name'}],
            'reached': [{'name', 'via': [names], 'kind'}], 'open': [{'name', 'flag': bool}], 'footer': [str]}
    """
    CAP = 12
    cols = {'roles': (24, 250), 'filtered': (400, 270), 'reached': (796, 380)}
    roles, filtered, reached, open_ = spec['roles'], spec['filtered'], spec['reached'], spec.get('open') or []
    titled = spec.get('show_title', True)
    CH, GAP, top = 40, 10, (128 if titled else 50)

    def column(items):
        shown = items[:CAP]
        return shown, len(items) - len(shown)
    r_s, r_more = column(roles)
    f_s, f_more = column(filtered)
    x_s, x_more = column(reached)
    rows = max(len(r_s) + bool(r_more), len(f_s) + bool(f_more), len(x_s) + bool(x_more), 1)
    body_h = rows * CH + (rows - 1) * GAP

    def ys(n, more):
        k = n + bool(more)
        y0 = top + (body_h - (k * CH + max(k - 1, 0) * GAP)) / 2
        return [y0 + i * (CH + GAP) for i in range(k)]
    ry, fy, xy = ys(len(r_s), r_more), ys(len(f_s), f_more), ys(len(x_s), x_more)
    # the strip of tables nothing reaches
    chips, cx, cy, strip_top = [], 24 + 14, 0, top + body_h + 58
    for t in open_:
        w = 18 + 6.4 * len(clip(t['name'], 34)) + (16 if t.get('flag') else 0)
        if cx + w > W - 38:
            cx, cy = 24 + 14, cy + 26
        chips.append((cx, cy, w, t))
        cx += w + 8
    strip_h = (cy + 26 + 44) if open_ else 0
    footer = spec.get('footer') or []
    H = strip_top + strip_h - 6 + 16 * len(footer) + (4 if footer else -14)
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H:.0f}" width="{W}" height="{H:.0f}" font-family="{FONT}" role="img">',
         f'<title>{escape(spec["title"])}</title>', R(0, 0, W, H, PAPER, rx=0)]
    if titled:
        o += [T(24, 40, spec['title'], 21, INK, '600'), T(24, 62, spec.get('subtitle') or '', 12.5, MUTED)]
    for key, head in (('roles', 'SECURITY ROLE'), ('filtered', 'ROW FILTER ON THE TABLE'), ('reached', 'REACHED THROUGH RELATIONSHIPS')):
        o.append(T(cols[key][0], top - 16, head, 10, MUTED, 'bold'))
    fpos = {f['name']: y for f, y in zip(f_s, fy)}
    SEC = '#2E7D5B'
    for r, y in zip(r_s, ry):
        for tn in r.get('tables') or []:
            if tn in fpos:
                x1, y1, x2, y2 = cols['roles'][0] + cols['roles'][1], y + CH / 2, cols['filtered'][0], fpos[tn] + CH / 2
                mx = (x1 + x2) / 2
                o.append(f'<path d="M{x1:.1f},{y1:.1f} C{mx:.1f},{y1:.1f} {mx:.1f},{y2:.1f} {x2:.1f},{y2:.1f}" fill="none" stroke="{MUTED}" stroke-width="1.4" stroke-opacity="0.7"/>')
    for x, y in zip(x_s, xy):
        for vn in x.get('via') or []:
            if vn in fpos:
                x1, y1, x2, y2 = cols['filtered'][0] + cols['filtered'][1], fpos[vn] + CH / 2, cols['reached'][0], y + CH / 2
                mx = (x1 + x2) / 2
                o.append(f'<path d="M{x1:.1f},{y1:.1f} C{mx:.1f},{y1:.1f} {mx:.1f},{y2:.1f} {x2:.1f},{y2:.1f}" fill="none" stroke="{SEC}" stroke-width="1.5" stroke-opacity="0.6"/>')
    for r, y in zip(r_s, ry):
        x, w = cols['roles']
        o.append(R(x, y, w, CH, CARD, RULE) + T(x + 12, y + 17, clip(r['name'], 34), 12, INK, '600')
                 + T(x + 12, y + 31, f"filters {len(r.get('tables') or [])} table{'' if len(r.get('tables') or []) == 1 else 's'}", 9.5, MUTED))
    for f, y in zip(f_s, fy):
        x, w = cols['filtered']
        o.append(R(x, y, w, CH, '#E6F4EC', SEC, 1.3) + lock(x + 12, y + 13, SEC) + T(x + 30, y + 24.5, clip(f['name'], 34), 12, INK, '600'))
    for t, y in zip(x_s, xy):
        x, w = cols['reached']
        o.append(R(x, y, w, CH, CARD, SEC, 1.1) + T(x + 12, y + 17, clip(t['name'], 44), 12, INK, '600')
                 + T(x + 12, y + 31, clip((t.get('kind') or 'table') + ', filtered through ' + ', '.join(t.get('via') or []), 66), 9.5, MUTED))
    for key, more, yy in (('roles', r_more, ry), ('filtered', f_more, fy), ('reached', x_more, xy)):
        if more:
            x, w = cols[key]
            o.append(R(x, yy[-1], w, CH, '#EEF2F6', RULE) + T(x + 12, yy[-1] + 24.5, f'and {more} more, listed in the table below', 11, MUTED))
    if not reached:
        x, w = cols['reached']
        o.append(R(x, top, w, CH, '#FFF4E0', '#E5B567') + T(x + 12, top + 24.5, 'No other table is reached by a row filter', 11.5, '#8A5A00', '600'))
    if open_:
        o.append(R(24, strip_top - 30, W - 48, strip_h, '#FBFCFD', '#B9C4D0', 1.2))
        o.append(T(38, strip_top - 10, f'NOT REACHED BY ANY ROW FILTER: EVERY MEMBER OF EVERY ROLE READS THESE IN FULL ({len(open_)})', 10, MUTED, 'bold'))
        for x, y, w, t in chips:
            warn = bool(t.get('flag'))
            o.append(R(x, strip_top + y, w, 20, '#FFF4E0' if warn else '#EEF2F6', '#E5B567' if warn else 'none', 1, 10)
                     + T(x + 9, strip_top + y + 13.8, clip(t['name'], 34) + (' ▲' if warn else ''), 10.5, '#8A5A00' if warn else INK, '600' if warn else 'normal'))
    for i, line in enumerate(footer):
        o.append(T(24, strip_top + strip_h - 6 + 16 * i, line, 10.5, MUTED))
    o.append('</svg>')
    return '\n'.join(o) + '\n'
