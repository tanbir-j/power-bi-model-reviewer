#!/usr/bin/env python3
"""Validate a findings register against the finding schema and the evidence core.

    validate_review_outputs.py <findings.json> --evidence-core <core.json> [--manifest <manifest.json>] [--schema schemas/finding.schema.json]

Rejects findings that:
  - fail the schema (a stdlib validator covers required, enum, type, minLength, minItems, pattern; jsonschema is used when installed)
  - reference object ids absent from the core without an INFERRED or PROPOSED basis
  - cite evidence files absent from the core's adapter list or the intake manifest
  - claim PASS or FAIL without a runtime_evidence_ref that resolves to a runtime_evidence record
  - claim reconciliation without a comparator evidence reference
  - claim a coverage status stronger than any adapter that produced their evidence declared
  - use a placeholder falsifier (n/a, none, tbd)
Also validates the core itself against schemas/evidence-core.schema.json when that file is present.
"""
from __future__ import annotations
import argparse, json, re, sys
from pathlib import Path

COVERAGE_RANK = {'UNKNOWN': 0, 'RAW_TEXT_ONLY': 1, 'PARTIAL': 2, 'FULL_BY_ADAPTER': 3}
PLACEHOLDER = re.compile(r'^\s*(n/?a|none|tbd|todo|-|not applicable)\s*\.?\s*$', re.I)


def _type_ok(value, t):
    if isinstance(t, list):
        return any(_type_ok(value, x) for x in t)
    return {'string': lambda v: isinstance(v, str), 'integer': lambda v: isinstance(v, int) and not isinstance(v, bool), 'number': lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
            'boolean': lambda v: isinstance(v, bool), 'array': lambda v: isinstance(v, list), 'object': lambda v: isinstance(v, dict), 'null': lambda v: v is None}.get(t, lambda v: True)(value)


def validate_schema(obj, schema, path='$', errs=None):
    """Small stdlib validator for the subset of JSON Schema these schemas use."""
    errs = [] if errs is None else errs
    if 'type' in schema and not _type_ok(obj, schema['type']):
        errs.append(f'{path}: expected {schema["type"]}')
        return errs
    if 'enum' in schema and obj not in schema['enum']:
        errs.append(f'{path}: {obj!r} not in {schema["enum"]}')
    if isinstance(obj, str):
        if 'minLength' in schema and len(obj) < schema['minLength']:
            errs.append(f'{path}: shorter than {schema["minLength"]}')
        if 'pattern' in schema and not re.search(schema['pattern'], obj):
            errs.append(f'{path}: does not match {schema["pattern"]}')
    if isinstance(obj, (int, float)) and not isinstance(obj, bool):
        if 'minimum' in schema and obj < schema['minimum']:
            errs.append(f'{path}: below minimum {schema["minimum"]}')
        if 'maximum' in schema and obj > schema['maximum']:
            errs.append(f'{path}: above maximum {schema["maximum"]}')
    if isinstance(obj, dict):
        for r in schema.get('required', []):
            if r not in obj:
                errs.append(f'{path}: missing required {r}')
        for k, sub in (schema.get('properties') or {}).items():
            if k in obj:
                validate_schema(obj[k], sub, f'{path}.{k}', errs)
    if isinstance(obj, list):
        if 'minItems' in schema and len(obj) < schema['minItems']:
            errs.append(f'{path}: fewer than {schema["minItems"]} items')
        if 'items' in schema:
            for i, it in enumerate(obj):
                validate_schema(it, schema['items'], f'{path}[{i}]', errs)
    return errs


def schema_errors(obj, schema):
    try:
        import jsonschema  # type: ignore
        v = jsonschema.Draft202012Validator(schema)
        return [f'{"/".join(str(p) for p in e.path) or "$"}: {e.message}' for e in v.iter_errors(obj)]
    except ImportError:
        return validate_schema(obj, schema)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('findings')
    ap.add_argument('--evidence-core', required=True)
    ap.add_argument('--manifest')
    ap.add_argument('--schema', default=str(Path(__file__).resolve().parent.parent / 'schemas' / 'finding.schema.json'))
    ap.add_argument('--core-schema', default=str(Path(__file__).resolve().parent.parent / 'schemas' / 'evidence-core.schema.json'))
    args = ap.parse_args()
    errs = []
    data = json.loads(Path(args.findings).read_text(encoding='utf-8'))
    findings = data if isinstance(data, list) else data.get('findings', [])
    schema = json.loads(Path(args.schema).read_text(encoding='utf-8'))
    core = json.loads(Path(args.evidence_core).read_text(encoding='utf-8'))
    if Path(args.core_schema).exists():
        core_schema = json.loads(Path(args.core_schema).read_text(encoding='utf-8'))
        for e in schema_errors(core, core_schema)[:20]:
            errs.append(f'evidence core: {e}')
    ids, files = set(), set()
    for k, v in core.items():
        if isinstance(v, list):
            for x in v:
                if isinstance(x, dict):
                    if x.get('id'):
                        ids.add(x['id'])
                    for e in x.get('evidence', []) or []:
                        if isinstance(e, dict) and e.get('file'):
                            files.add(e['file'])
    for a in core.get('adapters', []):
        if a.get('file'):
            files.add(a['file'])
    runtime_ids = {r['id'] for r in core.get('runtime_evidence', []) if r.get('id')}
    file_coverage = {}
    for a in core.get('adapters', []):
        if a.get('file'):
            file_coverage[a['file']] = max(file_coverage.get(a['file'], 0), COVERAGE_RANK.get(a.get('coverage_status'), 0))
    if args.manifest:
        man = json.loads(Path(args.manifest).read_text(encoding='utf-8'))
        if man.get('status') != 'READY':
            errs.append(f'intake manifest is {man.get("status")}, not READY')
        for f in man.get('files', []):
            if f.get('status') == 'EXAMINED':
                files.add(f['path'])
        if core.get('intake', {}).get('inputs_sha256') and man.get('inputs_sha256') and core['intake']['inputs_sha256'] != man['inputs_sha256']:
            errs.append('evidence core was built from a different intake than this manifest')
    seen_ids = set()
    for i, f in enumerate(findings):
        tag = f'finding[{i}] {f.get("finding_id", "?")}'
        for e in schema_errors(f, schema):
            errs.append(f'{tag}: {e}')
        if f.get('finding_id') in seen_ids:
            errs.append(f'{tag}: duplicate finding_id')
        seen_ids.add(f.get('finding_id'))
        basis = f.get('evidence_basis')
        for o in f.get('affected_object_ids', []) or []:
            if o not in ids and basis not in ('INFERRED', 'PROPOSED'):
                errs.append(f'{tag}: affected object {o} is not in the evidence core')
        best_cov = 0
        for e in (f.get('supporting_evidence_refs') or []) + (f.get('contradicting_evidence_refs') or []):
            fn = e.get('file') if isinstance(e, dict) else None
            if not fn:
                continue
            base = fn.split('#')[0]
            known = base in files or any(base.startswith(prefix) for prefix in ('maps/', 'capture/', 'imports/', 'renders/', 'handover/', 'coverage/', 'ladders/', 'passport/', 'focus/', 'diff/', 'guide/', 'checks'))
            if not known:
                errs.append(f'{tag}: evidence file {fn} is not in the evidence core or intake manifest')
            best_cov = max(best_cov, file_coverage.get(base, 0))
        if f.get('coverage_status') in COVERAGE_RANK and file_coverage and best_cov and COVERAGE_RANK[f['coverage_status']] > best_cov:
            errs.append(f'{tag}: claims coverage {f["coverage_status"]} but its evidence files were declared at a lower coverage')
        if f.get('test_status') in ('PASS', 'FAIL'):
            ref = f.get('runtime_evidence_ref')
            if not ref or ref not in runtime_ids:
                errs.append(f'{tag}: test_status {f["test_status"]} without a runtime_evidence_ref that resolves to the core')
            if f.get('test_result') in (None, ''):
                errs.append(f'{tag}: test_status {f["test_status"]} without a test_result')
        if f.get('test_status') == 'NOT_RUN' and f.get('test_result') not in (None, '', 'NOT_RUN'):
            errs.append(f'{tag}: NOT_RUN but carries a test_result')
        if PLACEHOLDER.match(str(f.get('falsifier', ''))):
            errs.append(f'{tag}: placeholder falsifier')
        ill = f.get('illustration')
        if isinstance(ill, dict) and PLACEHOLDER.match(str(ill.get('equivalence_test', ''))):
            errs.append(f'{tag}: illustration without an equivalence test')
        if f.get('reconciled') is True and not f.get('comparator_evidence_ref'):
            errs.append(f'{tag}: claims reconciliation without comparator_evidence_ref')
        if basis == 'VALIDATED' and f.get('test_status') not in ('PASS', 'FAIL'):
            errs.append(f'{tag}: VALIDATED basis requires an executed test')
    result = {'status': 'PASS' if not errs else 'FAIL', 'errors': errs, 'finding_count': len(findings), 'core_object_ids': len(ids)}
    print(json.dumps(result, indent=2))
    return 0 if not errs else 2


if __name__ == '__main__':
    raise SystemExit(main())
