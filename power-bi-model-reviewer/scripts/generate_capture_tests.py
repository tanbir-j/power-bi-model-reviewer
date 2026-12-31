#!/usr/bin/env python3
"""Generate the tests round of the capture pack from an evidence core.

    generate_capture_tests.py <evidence-core.json> <out.dax> [--model <model_id>] [--only <table>]

Emits one DAX query returning test_id, subject, kind, result, expected, status. The client runs it in
DAX query view and exports tests.csv; build_evidence_core.py --capture then records each row as
runtime_evidence, which is what lets a finding move from NOT_RUN to PASS or FAIL.

Every test returns a count or a difference, never rows, and is evaluated once. Three kinds:

  TEST       PASS when the result equals the expected value, otherwise FAIL.
  REVIEW     PASS at zero; a non-zero count is REVIEW, not FAIL. Blank keys are a question (is the
             relationship optional?) before they are a defect.
  INVENTORY  a row count. It is RECORDED. It proves nothing until it is compared with a source total.

Orphan tests count distinct key values with no row in the dimension, working on column dictionaries,
so they are cheap on a large fact. --only limits the query to one many-side table, for running in sections.
Control totals are a template the operator completes with the agreed comparator figures.
"""
from __future__ import annotations
import argparse, json
from pathlib import Path


def q(name: str) -> str:
    return "'" + name.replace("'", "''") + "'"


def col(table: str, column: str) -> str:
    return f"{q(table)}[{column}]"


def row(test_id, subject, kind, result_expr, expected='0'):
    subj = subject.replace('"', '""')
    return f'''    ROW(
        "test_id", "{test_id}",
        "subject", "{subj}",
        "kind", "{kind}",
        "result", {result_expr},
        "expected", {expected}
    )'''


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('core')
    ap.add_argument('out')
    ap.add_argument('--model')
    ap.add_argument('--only', help='limit relationship tests to this many-side table, to run a large model in sections')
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
            if args.only and args.only not in (ft, tt):
                continue
            rows.append(row(f'T-REL-{n:02d}-M2M-OVERLAP', subject, 'TEST',
                            f"COUNTROWS(EXCEPT(FILTER(ALL({col(ft, fc)}), NOT ISBLANK({col(ft, fc)})), ALL({col(tt, tc)}))) + 0"))
            continue
        one_side_keys.add((one_t, one_c))
        if args.only and args.only != many_t:
            continue
        # distinct key values on the many side with no row on the one side: set arithmetic on two columns, no row scan
        orphan = f"COUNTROWS(EXCEPT(FILTER(ALL({col(many_t, many_c)}), NOT ISBLANK({col(many_t, many_c)})), ALL({col(one_t, one_c)}))) + 0"
        rows.append(row(f'T-REL-{n:02d}-ORPHANS', subject + ', distinct keys with no dimension row', 'TEST', orphan))
        rows.append(row(f'T-REL-{n:02d}-BLANKKEYS', subject + ', rows with a blank key', 'REVIEW', f"CALCULATE(COUNTROWS({q(many_t)}), ISBLANK({col(many_t, many_c)})) + 0"))
    for i, (t, c) in enumerate(sorted(one_side_keys), 1):
        # rows minus distinct values. (Comparing a column's distinct values with themselves, as an earlier version did, can only return zero.)
        rows.append(row(f'T-KEY-{i:02d}-UNIQUE', f'{t}[{c}] rows in excess of distinct keys', 'TEST', f"COUNTROWS(ALLNOBLANKROW({q(t)})) - COUNTROWS(ALLNOBLANKROW({col(t, c)}))"))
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
        rows.append(row(f'T-DATE-{d:02d}-GAPS', f"{t['name']}[{key['name']}] contiguous days", 'TEST',
                        f"COUNTROWS(ALLNOBLANKROW({q(t['name'])})) - (INT(MAX({dc})) - INT(MIN({dc})) + 1)"))
        rows.append(row(f'T-DATE-{d:02d}-DUPDATES', f"{t['name']}[{key['name']}] rows in excess of distinct dates", 'TEST',
                        f"COUNTROWS(ALLNOBLANKROW({q(t['name'])})) - COUNTROWS(ALLNOBLANKROW({dc}))"))
    for i, t in enumerate(sorted(tables.values(), key=lambda x: x['name']), 1):
        if t.get('is_calculation_group'):
            continue
        if args.only and args.only != t['name']:
            continue
        rows.append(row(f'T-ROWS-{i:02d}', f"{t['name']} row count", 'INVENTORY', f"COUNTROWS(ALLNOBLANKROW({q(t['name'])})) + 0", expected='BLANK()'))
    template = '''
// Control totals: add one row per agreed comparator to the UNION above. The result is the difference from the
// comparator, so the expected value is zero. Replace the measure, the filter and the figure. Example:
//    ROW("test_id", "T-CTRL-01", "subject", "[Total Amount] FY2025 against the trial balance",
//        "kind", "TEST",
//        "result", ROUND(CALCULATE([Total Amount], 'DimDate'[Year] = 2025) - 12345678, 0),
//        "expected", 0)
'''
    status = ('    ADDCOLUMNS(\n        __tests,\n        "status", SWITCH(TRUE(), [kind] = "INVENTORY", "RECORDED", [result] = [expected], "PASS", [kind] = "REVIEW", "REVIEW", "FAIL")\n    )\n')
    if not rows:
        body = '    ROW("test_id", "NONE", "subject", "no testable objects", "kind", "INVENTORY", "result", 0, "expected", BLANK())'
    elif len(rows) == 1:
        body = rows[0]
    else:
        body = 'UNION(\n' + ',\n'.join(rows) + '\n)'
    counts = {k: sum(1 for r in rows if f'"kind", "{k}"' in r) for k in ('TEST', 'REVIEW', 'INVENTORY')}
    dax = ('// Capture pack tests - generated from the evidence core. Run in DAX query view; export the result as tests.csv.\n'
           '// Counts and differences only: no rows leave the model. Each test is evaluated once.\n'
           '// status: PASS or FAIL for a test; REVIEW for a non-zero count that is a question, not a failure (blank keys on a\n'
           '// relationship that may be optional); RECORDED for a row count, which proves nothing until compared with a source total.\n'
           f"// model: {model_id}   relationships: {n}   tests: {counts['TEST']}   review: {counts['REVIEW']}   inventory: {counts['INVENTORY']}"
           + (f'   limited to: {args.only}' if args.only else '') + '\n'
           'EVALUATE\nVAR __tests =\n' + body + '\nRETURN\n' + status + template)
    Path(args.out).write_text(dax, encoding='utf-8')
    print(json.dumps({'output': args.out, 'tests': len(rows), 'relationships': n}))


if __name__ == '__main__':
    main()
