# Benchmark and coverage (understand job)

## Principle

The skill ships the shape, never the content. There is no KPI library in this package, by design: a shipped list goes stale, claims domain coverage it does not have, and gives away the operator's judgement. What is shipped is one file shape (`schemas/requirements.schema.json`, worked example in `templates/requirements.example.json`) and a matcher (`scripts/match_coverage.py`) that classifies the model's coverage of it.

The skill is standalone. It needs no other skill and exchanges no format with one. Requirements arrive as whatever document the client has, and the reviewer reads it.

## Two lists, kept apart

The file holds two lists because they are two different things.

- `requirements`: what the client asked for. The reviewer extracts these from the client's own document, typically an information strategy and data lineage document; also a KPI list, a board pack, a management-reporting deck or a spreadsheet. Each row carries a locator (section, page, slide, sheet/row) and a basis: `OBSERVED` where the document states the KPI, `INFERRED` where the reviewer derived it from narrative. Do not run these documents through `prepare_review_pack.py`; they are not Power BI artefacts and the reviewer reads them directly.
- `benchmarks`: what research or model knowledge suggests a function of this kind reports. Used when nothing was supplied, or when the client source is silent on an area within scope. Provenance is `WEB_RESEARCH` (a source reference and a checked date are required), `MODEL_KNOWLEDGE` (when there is no web access; the report says so), or `SUPPLIED` for a third-party framework the client handed over, which is still a benchmark and not their requirement. Prefer statutory and professional-body sources over vendor and consultancy pages.

A benchmark is not a requirement. That is the reason for two lists and not one list with a label: a researched KPI cannot be read as something the client asked for, because it is not in the list of things the client asked for.

## The rows

Both lists share `decision`, `question`, `kpi`, `definition`, `required_grain`, `required_dimensions` and `threshold_or_action`. Only the KPI is mandatory, so a thin source still yields a usable row, and the empty fields are themselves findings: a KPI with no decision behind it, a threshold nobody stated.

A requirement adds `cadence`, `accountable_role`, `named_owner`, `basis` and `locator`, and may carry `version`, `horizon`, `timeliness`, `control_level` and `acceptance_criteria` where the client source states them. These are optional and most documents will not fill them.

A benchmark adds `applicability`, `applicability_note`, `provenance`, `source_tier` (statutory, professional practice, common management reporting, vendor, speculative), `source_reference`, `checked_date` and `typical_owner_role`.

## Applicability

Every benchmark starts `UNCONFIRMED`.

| Applicability | Meaning | Effect |
|---|---|---|
| `UNCONFIRMED` | nobody has said whether it applies | classified, but never a gap: reported as "not found; benchmark unconfirmed" and listed as a question for the client |
| `IN_SCOPE` | the client has confirmed it applies | counts towards coverage and gaps exactly as a requirement does |
| `OUT_OF_SCOPE` | it falls outside the model's declared purpose | listed as noted, not classified |

`IN_SCOPE` and `OUT_OF_SCOPE` both need an `applicability_note`: who confirmed it and when, or why it is outside scope. The matcher refuses the file otherwise, so a reviewer cannot turn research into a gap by assertion.

A row is firm when it is a requirement or an `IN_SCOPE` benchmark. Only firm rows count in the coverage ratio, the gap register, the Passport's decision coverage, the functional ladder and the target design.

## Ownership

Role-first. A requirement states `accountable_role`: the client role accountable for the KPI, as the client source states it. A role survives restructuring, is what most clients can supply, and carries no personal information. `named_owner` is optional and only for a person the source names. A benchmark may state `typical_owner_role`, the role that commonly owns the KPI elsewhere; it is never evidence that the client's role of that name owns it, and the matcher refuses a benchmark that states an accountable role. An accountable role is enough for the trust ladder's `OWNED` rung when the role is real and current.

## Scope

Scope requirements and benchmarks to the model's declared purpose and record the scope on the source. A finance spend model is not benchmarked against a sales pipeline; a benchmark outside scope is marked `OUT_OF_SCOPE` with the reason.

## Context and audiences

State the context on the source before researching anything: ownership, sector, stage. It decides who the reporting is for. A privately owned firm may report to management alone. The same firm after a buyout also reports to a sponsor and usually a lender, and each asks for things management never needed.

Give every row an `audience`: `management`, `board_investor`, `lender`, `regulator`, or the client's own term. The matrix then reports coverage per audience, which is how a model that serves management well shows up as serving a new owner badly.

Research benchmarks per audience and keep the discipline: a researched investor KPI is still a benchmark until the client confirms it. But the sponsor's reporting standard and the credit agreement are client documents. What they state is a requirement, with a locator, and counts from the first day.

## What a KPI needs: required data

`required_dimensions` says how the KPI must be cut. `required_data` says what it is made of, named by its distinguishing noun: "cost postings", "debtors ledger", "budget", "opportunities". The matcher looks for a fact-type table carrying that noun. Dimensions do not count: a Cost Centre dimension is not evidence that cost postings are in the model.

State it wherever the KPI needs data beyond its dimensions. Without it the matcher only checks dimensions, so EBITDA reads as buildable in any model with a Date table. Where the name check gets it wrong, set `feasibility_override` to `BUILDABLE` or `NEEDS_SOURCING`; the row is then marked as reviewer-confirmed.

## Build or source

The matcher writes this view from the classification.

- Build from the model as it stands: `ABSENT` rows. The dimensions and data are there; only the measure is missing.
- Already defined, needs a page: `DEFINED_NOT_SURFACED` rows.
- Needs sourcing: each missing dimension or data source, with the requirements it unlocks, the benchmarks it would unlock if confirmed, and the audiences waiting on it. Sources are ranked by the client requirements and confirmed benchmarks they unlock, so the first row is the first conversation to have.

It is derived from names and is only as good as the rows. It says what is missing, not where to get it: naming the system that holds the data is the reviewer's and the client's job.

## Stages

Optionally list the stages of the value chain on the source (`stages`, in order) and give rows a `stage`. The matrix then shows coverage along the chain, which is how "we report what has been delivered and nothing about what is coming" becomes a line of evidence and not an impression. Stages come from the client's business, never from a shipped list.

## Matching and classification

`match_coverage.py` matches each row to a measure by, in order: the reviewer's `matched_measure` (`REVIEWER_CONFIRMED`), exact normalised name (`EXACT_NAME`), weighted token overlap between KPI and measure names with period and arithmetic qualifiers weighted double (`TOKEN_OVERLAP`, a `CANDIDATE` the reviewer confirms by setting `matched_measure`). Required dimensions are checked against table and column names. Token matching is generous on purpose and will sometimes pair a KPI with a measure that merely shares a word: "LTM revenue" with a plain revenue measure. Read every `CANDIDATE`. Confirm a right one by setting `matched_measure` to the measure's name, and reject a wrong one by setting it to `NONE`, after which the row is classified as if no measure existed.

| Status | Meaning |
|---|---|
| `COVERED` | a matching measure exists and is bound in a supplied report visual or filter |
| `DEFINED_NOT_SURFACED` | the measure exists; no supplied visual uses it |
| `ABSENT` | no measure; the required dimensions are in the model, so it could be built |
| `NOT_FEASIBLE` | no measure and at least one required dimension has no candidate table or column |

With no report supplied, `COVERED` cannot be established and the matrix says so. Control-type requirements (control totals, reconciliations) are annotated with any `T-CTRL` runtime evidence whose subject overlaps the KPI; they are usually `ABSENT` as measures and satisfied as tests, which is the right answer.

## The rule that protects the client

A KPI the model lacks against an unconfirmed benchmark is reported as "not found; benchmark unconfirmed", never as a defect. Only a firm row that is `ABSENT` or `NOT_FEASIBLE` is a gap. Everything else is a question for the client.

## Gap register

The `ABSENT` and `NOT_FEASIBLE` firm rows, plus `DEFINED_NOT_SURFACED` firm rows where the decision is material, plus trust-ladder shortfalls on `COVERED` rows (a covered KPI on an `UNDEFINED` measure is covered by something nobody has defined). Unconfirmed benchmarks the model lacks are listed separately as questions. Each entry states what would close it: a measure, a table, a source, a test, an accountable role, or the client's confirmation.
