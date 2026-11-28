# Benchmark and coverage (understand job)

## Principle

The skill ships the shape, never the content. There is no KPI library in this package, by design: a shipped list goes stale, claims domain coverage it does not have, and gives away the operator's judgement. What is shipped is one intermediate record shape (`schemas/requirements.schema.json`, worked example in `templates/requirements.example.json`) that every requirements source is extracted into, and a matcher (`scripts/match_coverage.py`) that classifies the model's coverage of it.

## Sources, in order

1. **Supplied documents** (`SUPPLIED`). Typically an information strategy and data lineage document; also a KPI list, a board pack, a management-reporting deck, a client spreadsheet, or a structured requirements pack if one exists. The reviewer reads the document and extracts rows; each row carries a locator (section, page, slide, sheet/row) and a basis: `OBSERVED` where the document states the KPI, `INFERRED` where the reviewer derived it from narrative. Do not run these documents through `prepare_review_pack.py`; they are not Power BI artefacts and the reviewer reads them directly.
2. **Web research** (`WEB_RESEARCH`), only when nothing was supplied or the supplied source is silent on an area within scope. Each row records the query, the URL and the retrieval date, and its basis is `PROPOSED`. Prefer statutory and professional-body sources over vendor and consultancy pages.
3. **Model knowledge** (`MODEL_KNOWLEDGE`), when web access is unavailable. Basis `PROPOSED`; the report says so.

The provenance is recorded once on the source and once on every row, and the coverage matrix carries it on every line, so a `WEB_RESEARCH` row can never be read as a client requirement.

## The row

`decision -> question -> kpi -> definition -> required grain and dimensions -> cadence -> threshold or action -> accountable role`, plus `source_tier` (statutory, professional practice, common management reporting, vendor, speculative), provenance, basis, locator. Only `kpi`, provenance and basis are required: a thin source still yields a usable row, and the empty fields are themselves findings (a KPI with no decision behind it, a threshold nobody stated).

Ownership is role-first. `accountable_role` is the client role accountable for the KPI, as the client source states it; a role survives restructuring, is what most clients can supply, and carries no personal information. `named_owner` is optional and only for a person the source names. Both are for `SUPPLIED` rows only. A researched row may carry `typical_owner_role`, the role that commonly owns the KPI elsewhere; it is never evidence that the client's role of that name owns it, and `match_coverage.py` rejects a researched row that states an accountable role. An accountable role is enough for the trust ladder's `OWNED` rung when the role is real and current.

## Scope

Scope the benchmark to the model's declared purpose and record the scope on the source. A finance spend model is not benchmarked against a sales pipeline; a requirement outside scope is listed under "out of scope, noted" and not classified.

## Matching and classification

`match_coverage.py` matches each row to a measure by, in order: the reviewer's `matched_measure` (`REVIEWER_CONFIRMED`), exact normalised name (`EXACT_NAME`), weighted token overlap between KPI and measure names with period and arithmetic qualifiers weighted double (`TOKEN_OVERLAP`, a `CANDIDATE` the reviewer confirms by setting `matched_measure`). Required dimensions are checked against table and column names.

| Status | Meaning |
|---|---|
| `COVERED` | a matching measure exists and is bound in a supplied report visual or filter |
| `DEFINED_NOT_SURFACED` | the measure exists; no supplied visual uses it |
| `ABSENT` | no measure; the required dimensions are in the model, so it could be built |
| `NOT_FEASIBLE` | no measure and at least one required dimension has no candidate table or column |

With no report supplied, `COVERED` cannot be established and the matrix says so. Control-type requirements (control totals, reconciliations) are annotated with any `T-CTRL` runtime evidence whose subject overlaps the KPI; they are usually `ABSENT` as measures and satisfied as tests, which is the right answer.

## The rule that protects the client

A KPI absent from the model against an unconfirmed benchmark (`WEB_RESEARCH` or `MODEL_KNOWLEDGE`) is reported as "not found; benchmark unconfirmed", never as a defect. Only a `SUPPLIED`, `OBSERVED` requirement that is `ABSENT` or `NOT_FEASIBLE` is a gap. Everything else is a question for the owner.

## Gap register

The `ABSENT` and `NOT_FEASIBLE` rows from `SUPPLIED` sources, plus `DEFINED_NOT_SURFACED` rows where the decision is material, plus trust-ladder shortfalls on `COVERED` rows (a covered KPI on an `UNDEFINED` measure is covered by something nobody has defined). Each entry states what would close it: a measure, a table, a source, a test, an owner.
