# Output contracts

## Finding register

The definition is `schemas/finding.schema.json`; this file describes it and does not redefine it. `scripts/validate_review_outputs.py` enforces it together with evidence-ref resolution against the core. Fields:

- `finding_id`
- `family` (REL, DAX, MOD, PERF, PQ, GOV, NAV, REP, CTX) and `tier` (1 to 4)
- `severity`
- `hypothesis`
- `affected_object_ids`
- `affected_requirement_ids`
- `supporting_evidence_refs`
- `contradicting_evidence_refs`
- `evidence_basis`
- `coverage_status`
- `falsifier`
- `test_status`
- `test_result`
- `runtime_evidence_ref` (required when `test_status` is `PASS` or `FAIL`; must resolve to a `runtime_evidence` record in the core)
- `authority`
- `consequence`
- `recommendation`
- `dependency`
- `disposition` (`retain`, `refine`, `remodel`, `rebuild`, `retire`, `investigate`)

Allowed test statuses: `PASS`, `FAIL`, `NOT_RUN`, `INCONCLUSIVE`, `NOT_APPLICABLE`. The falsifier is a concrete test; `n/a` is rejected. `VALIDATED` basis requires an executed test.

## Reconciliation record

Require measure/metric, report result, comparator/source, comparator result, variance/tolerance, test context and result. No comparator means reconciliation status is `NOT_RUN`.

## Target gap

Require requirement/capability ID, current capability, target capability, gap type, design options, blockers, dependencies, acceptance criteria and evidence references.

## Model Health Passport

Use evidence-linked statuses only:

- `SUPPORTED`
- `CONCERN`
- `MATERIAL_CONCERN`
- `NOT_TESTED`
- `INSUFFICIENT_EVIDENCE`

Suggested dimensions: evidence coverage, grain, relationships, dimensions, DAX, storage/performance, refresh/Power Query, security/RLS, report binding, decision coverage and open gaps.

Do not create an overall numeric score.
