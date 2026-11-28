#!/usr/bin/env python3
"""Generate the tests round of the capture pack from an evidence core.

    generate_capture_tests.py <evidence-core.json> <out.dax> [--model <model_id>]

Emits one DAX query returning test_id, subject, result, expected, status. The client runs it in
DAX query view and exports tests.csv; build_evidence_core.py --capture then records each row as
runtime_evidence, which is what lets a finding move from NOT_RUN to PASS or FAIL.

Every test returns a count or a difference, never rows. Control totals are emitted as a template
the operator completes with the agreed comparator figures before the client runs the query.
"""
from __future__ import annotations
import argparse, json
from pathlib import Path


def q(name: str) -> str:
    return "'" + name.replace("'", "''") + "'"


def col(table: str, column: str) -> str:
    return f"{q(table)}[{column}]"


def row(test_id, subject, result_expr, expected='0', comparison='='):
    subj = subject.replace('"', '""')
    status = f'IF(__r {comparison} {expected}, "PASS", "FAIL")'
    return f'''    ROW(
        "test_id", "{test_id}",
        "subject", "{subj}",
        "result", VAR __r = {result_expr} RETURN __r,
        "expected", {expected},
        "status", VAR __r = {result_expr} RETURN {status}
    )'''


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('core')
    ap.add_argument('out')
    ap.add_argument('--model')
    args = ap.parse_args()
    core = json.loads(Path(args.core).read_text(encoding='utf-8'))
    model_id = args.model or (core['models'][0]['id'] if core['models'] else None)
    tables = {t['id']: t for t in core['tables'] if t['model_id'] == model_id}
    cols = {c['id']: c for c in core['columns'] if c['model_id'] == model_id}
    rows = []
    n = 0
    one_side_keys = set()
    for r in core['relationships']:
        if r['model_id'] != model_id or r.get('resolution') != 'RESOLVED':
            continue
        n += 1
        ft, fc, tt, tc = r['from_table'], r['from_column'], r['to_table'], r['to_column']
        fcard, tcard = str(r.get('from_cardinality')).lower(), str(r.get('to_cardinality')).lower()
        subject = f"{ft}[{fc}] -> {tt}[{tc}] ({r['name']})"
        if fcard == 'many' and tcard == 'one':
            many_t, many_c, one_t, one_c = ft, fc, tt, tc
        elif fcard == 'one' and tcard == 'many':
            many_t, many_c, one_t, one_c = tt, tc, ft, fc
        else:
            rows.append(row(f'T-REL-{n:02d}-M2M-OVERLAP', subject,
                            f"COUNTROWS(FILTER(ALL({col(ft, fc)}), NOT ISBLANK({col(ft, fc)}) && ISBLANK(LOOKUPVALUE({col(tt, tc)}, {col(tt, tc)}, {col(ft, fc)}))))"))
            continue
        orphan = (f"COUNTROWS(FILTER(ALL({q(many_t)}), NOT ISBLANK({col(many_t, many_c)}) && "
                  f"ISBLANK(LOOKUPVALUE({col(one_t, one_c)}, {col(one_t, one_c)}, {col(many_t, many_c)}))))")
        rows.append(row(f'T-REL-{n:02d}-ORPHANS', subject, orphan))
        rows.append(row(f'T-REL-{n:02d}-BLANKKEYS', subject, f"COUNTROWS(FILTER(ALL({q(many_t)}), ISBLANK({col(many_t, many_c)})))"))
        one_side_keys.add((one_t, one_c))
    for i, (t, c) in enumerate(sorted(one_side_keys), 1):
        rows.append(row(f'T-KEY-{i:02d}-UNIQUE', f'{t}[{c}] uniqueness', f"COUNTROWS(ALL({col(t, c)})) - COUNTROWS(DISTINCT(ALL({col(t, c)})))"))
    d = 0
    for t in tables.values():
        if str(t.get('data_category') or '').lower() != 'time':
            continue
        date_cols = [c for c in cols.values() if c['table_id'] == t['id'] and str(c.get('data_type') or '').lower() == 'datetime' and (c.get('is_key') or True)]
        key = next((c for c in date_cols if c.get('is_key')), date_cols[0] if date_cols else None)
        if not key:
            continue
        d += 1
        dc = col(t['name'], key['name'])
        rows.append(row(f'T-DATE-{d:02d}-GAPS', f"{t['name']}[{key['name']}] contiguous days",
                        f"COUNTROWS(ALL({q(t['name'])})) - (INT(MAX({dc})) - INT(MIN({dc})) + 1)"))
        rows.append(row(f'T-DATE-{d:02d}-DUPDATES', f"{t['name']}[{key['name']}] unique dates",
                        f"COUNTROWS(ALL({dc})) - COUNTROWS(DISTINCT(ALL({dc})))"))
    for i, t in enumerate(sorted(tables.values(), key=lambda x: x['name']), 1):
        if t.get('is_calculation_group'):
            continue
        rows.append(row(f'T-ROWS-{i:02d}', f"{t['name']} row count", f"COUNTROWS(ALL({q(t['name'])}))", expected='0', comparison='>='))
    template = '''
// Control totals: complete before running. One row per agreed comparator. Replace the measure, filter and expected value.
// Example:
//    ROW("test_id", "T-CTRL-01", "subject", "[Total Amount] FY2025 vs trial balance",
//        "result", VAR __r = CALCULATE([Total Amount], 'DimDate'[Year] = 2025) RETURN __r,
//        "expected", 12345678,
//        "status", VAR __r = CALCULATE([Total Amount], 'DimDate'[Year] = 2025) RETURN IF(ABS(__r - 12345678) <= 1, "PASS", "FAIL"))
'''
    body = ',\n'.join(rows) if rows else '    ROW("test_id", "NONE", "subject", "no testable objects", "result", 0, "expected", 0, "status", "NOT_APPLICABLE")'
    dax = ('// Capture pack tests - generated from the evidence core. Run in DAX query view; export as tests.csv.\n'
           '// Returns counts and differences only. Add control-total rows to the UNION using the template at the end.\n'
           f'// model: {model_id}   relationships tested: {n}   rows: {len(rows)}\n'
           'EVALUATE\nUNION(\n' + body + '\n)\n' + template)
    Path(args.out).write_text(dax, encoding='utf-8')
    print(json.dumps({'output': args.out, 'tests': len(rows), 'relationships': n}))


if __name__ == '__main__':
    main()
