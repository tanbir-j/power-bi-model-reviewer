#!/usr/bin/env python3
"""Indentation-aware TMDL parser.

Not a full TMDL grammar implementation, but a faithful reading of the serialisation Power BI
Desktop, Fabric git integration and Tabular Editor produce:

- object declarations   `table 'Fact GL'`, `measure X = <expr>`, `column Y`, `partition P = m`,
                        `relationship <name>`, `role R`, `tablePermission T = <expr>`, `expression E = <expr>`,
                        `hierarchy H` / `level L`, `calculationGroup` / `calculationItem I = <expr>`,
                        `annotation A = <value>`, `ref table T`, `model M`, `database D`, `cultureInfo C`
- description comments  `/// text` lines immediately before an object
- scalar properties     `key: value`, or a bare word meaning true
- expression properties `key = <expr>` (for example `source =` on a partition)
- expressions           inline, fenced with ``` on their own lines, or an indented block

Every object records the 1-based line it was declared on, so evidence references can point at it.
Anything the parser does not understand is kept as an `unparsed` line on the nearest object rather
than dropped, so reduced coverage is visible.
"""
from __future__ import annotations
import re
from typing import Optional

OBJECT_KEYWORDS = {
    'model', 'database', 'table', 'column', 'measure', 'hierarchy', 'level', 'partition', 'relationship',
    'role', 'tablePermission', 'expression', 'annotation', 'calculationGroup', 'calculationItem',
    'perspective', 'perspectiveTable', 'perspectiveColumn', 'perspectiveMeasure', 'perspectiveHierarchy',
    'cultureInfo', 'extendedProperty', 'changedProperty', 'ref', 'queryGroup', 'variation', 'namedExpression',
    'dataSource', 'modelRole', 'roleMembership', 'function',
}
# Declarations whose `= value` after the name is a type, not an expression.
TYPE_AFTER_EQUALS = {'partition'}
# Declarations that carry no name.
NAMELESS = {'calculationGroup'}


class TmdlObject(dict):
    """A parsed object. Keys: kind, name, line, description, expression, type, properties,
    annotations, children, parent_kind, unparsed."""


def _indent(line: str) -> int:
    m = re.match(r'^(\t*)( *)', line)
    tabs, spaces = len(m.group(1)), len(m.group(2))
    return tabs + (spaces + 3) // 4


def _read_quoted(s: str):
    """s starts with a single quote. Return (name, remainder) honouring '' escapes."""
    assert s[0] == "'"
    i = 1
    out = []
    while i < len(s):
        c = s[i]
        if c == "'":
            if i + 1 < len(s) and s[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            return ''.join(out), s[i + 1:]
        out.append(c)
        i += 1
    return ''.join(out), ''


def parse_name(rest: str):
    rest = rest.lstrip()
    if not rest:
        return None, ''
    if rest[0] == "'":
        name, rem = _read_quoted(rest)
        return name, rem.lstrip()
    m = re.match(r'^(.*?)(?=\s+=|\s*$)', rest)
    if m and m.group(1):
        name = m.group(1)
        return name, rest[len(name):].lstrip()
    tok = rest.split()[0]
    return tok, rest[len(tok):].lstrip()


def qualified_ref(value: str):
    """'Fact GL'.'Date Key' | FactGL.DateKey | 'Fact GL'.DateKey -> (table, column). Unparseable -> (None, value)."""
    v = (value or '').strip()
    if not v:
        return None, None
    if v[0] == "'":
        table, rem = _read_quoted(v)
        rem = rem.lstrip()
        if rem.startswith('.'):
            col = rem[1:].strip()
            if col.startswith("'"):
                col, _ = _read_quoted(col)
            return table, col
        return None, v
    if '.' in v:
        table, col = v.split('.', 1)
        col = col.strip()
        if col.startswith("'"):
            col, _ = _read_quoted(col)
        return table.strip(), col
    return None, v


def _dedent(lines):
    body = [l for l in lines if l.strip()]
    if not body:
        return ''
    common = min(len(re.match(r'^[\t ]*', l).group(0)) for l in body)
    return '\n'.join(l[common:] if len(l) >= common else l.strip() for l in lines).strip('\n')


def parse_tmdl(text: str):
    """Return (objects, file_annotations, diagnostics)."""
    lines = text.splitlines()
    n = len(lines)
    objects: list[TmdlObject] = []
    file_annotations: dict = {}
    diagnostics: list = []
    stack: list[tuple[int, TmdlObject]] = []
    pending_desc: list[str] = []

    def parent_for(indent: int) -> Optional[TmdlObject]:
        while stack and stack[-1][0] >= indent:
            stack.pop()
        return stack[-1][1] if stack else None

    def read_expression(i: int, rest: str, own_indent: int, is_declaration: bool):
        """rest is the text after '='. Returns (expression, next_index)."""
        r = rest.strip()
        if r == '```':
            buf = []
            j = i + 1
            while j < n and lines[j].strip() != '```':
                buf.append(lines[j])
                j += 1
            return _dedent(buf), j + 1
        if r.startswith('```'):
            # fence opened on the same line with content: ``` expr ... ```
            buf = [r[3:]]
            j = i + 1
            if buf[0].strip().endswith('```'):
                return buf[0].strip()[:-3].strip(), j
            while j < n and lines[j].strip() != '```':
                buf.append(lines[j])
                j += 1
            return _dedent(buf), j + 1
        if r == '':
            threshold = own_indent + (1 if is_declaration else 0)
            buf = []
            j = i + 1
            while j < n:
                l = lines[j]
                if l.strip() == '':
                    buf.append(l)
                    j += 1
                    continue
                if _indent(l) > threshold:
                    buf.append(l)
                    j += 1
                    continue
                break
            while buf and buf[-1].strip() == '':
                buf.pop()
            return _dedent(buf), j
        return r, i + 1

    i = 0
    while i < n:
        raw = lines[i]
        stripped = raw.strip()
        if stripped == '':
            i += 1
            continue
        if stripped.startswith('///'):
            pending_desc.append(stripped[3:].strip())
            i += 1
            continue
        if stripped.startswith('//'):
            i += 1
            continue
        indent = _indent(raw)
        m = re.match(r'^([A-Za-z][A-Za-z0-9]*)(?:\s+(.*))?$', stripped)
        kw = m.group(1) if m else None
        rest = (m.group(2) or '') if m else ''
        is_object = kw in OBJECT_KEYWORDS and (m is not None) and not stripped.startswith(kw + ':')

        if is_object:
            parent = parent_for(indent)
            obj = TmdlObject(kind=kw, name=None, line=i + 1, description='\n'.join(pending_desc) if pending_desc else None,
                             expression=None, type=None, properties={}, annotations={}, children=[], unparsed=[],
                             parent_kind=parent['kind'] if parent else None)
            pending_desc = []
            if kw == 'ref':
                obj['name'] = rest.strip()
                i += 1
                (parent['children'] if parent else objects).append(obj)
                continue
            if kw in NAMELESS:
                name, rem = None, rest
            else:
                name, rem = parse_name(rest)
            obj['name'] = name
            next_i = i + 1
            if rem.startswith('='):
                after = rem[1:]
                if kw in TYPE_AFTER_EQUALS:
                    obj['type'] = after.strip()
                elif kw == 'annotation':
                    val, next_i = read_expression(i, after, indent, True)
                    obj['expression'] = val
                else:
                    obj['expression'], next_i = read_expression(i, after, indent, True)
            elif rem:
                obj['unparsed'].append(rem)
            if kw == 'annotation':
                target = parent if parent else None
                if target is None:
                    file_annotations[name] = obj['expression']
                else:
                    target['annotations'][name] = obj['expression']
                i = next_i
                continue
            (parent['children'] if parent else objects).append(obj)
            stack.append((indent, obj))
            i = next_i
            continue

        # Property line: attach to nearest object shallower than this line.
        target = None
        for ind, o in reversed(stack):
            if ind < indent:
                target = o
                break
        pending_desc = []
        if target is None:
            diagnostics.append({'line': i + 1, 'issue': 'property outside any object', 'text': stripped[:80]})
            i += 1
            continue
        pm = re.match(r'^([A-Za-z_][A-Za-z0-9_.]*)\s*(:|=)\s*(.*)$', stripped)
        if pm:
            key, sep, val = pm.group(1), pm.group(2), pm.group(3)
            if sep == ':':
                target['properties'][key] = _scalar(val)
                i += 1
            else:
                expr, i = read_expression(i, val, indent, False)
                target['properties'][key] = expr
            continue
        if re.match(r'^[A-Za-z_][A-Za-z0-9_]*$', stripped):
            target['properties'][stripped] = True
            i += 1
            continue
        target['unparsed'].append(stripped)
        diagnostics.append({'line': i + 1, 'issue': 'unparsed line', 'text': stripped[:80]})
        i += 1
    return objects, file_annotations, diagnostics


def _scalar(val: str):
    v = val.strip()
    if v.lower() == 'true':
        return True
    if v.lower() == 'false':
        return False
    if re.fullmatch(r'-?\d+', v):
        return int(v)
    return v


def walk(objects, kind=None):
    """Depth-first generator over objects (optionally filtered by kind)."""
    for o in objects:
        if kind is None or o['kind'] == kind:
            yield o
        yield from walk(o['children'], kind)


if __name__ == '__main__':
    import json, sys
    objs, ann, diag = parse_tmdl(open(sys.argv[1], encoding='utf-8-sig').read())
    print(json.dumps({'objects': objs, 'file_annotations': ann, 'diagnostics': diag}, indent=2))
