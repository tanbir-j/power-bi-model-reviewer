# Changelog

## Unreleased

- Prepare private GitHub repository structure.
- Add repository security and contribution guidance.

## 0.7.3

Packaging only. No change to what the skill does.

- `skill.zip` no longer carries `tests/`. Claude's skill upload refuses nested archives as well as deep paths, so the 0.7.2 package was refused too. The regression suite and fixtures stay in the repository.
- `scripts/self_check.py`: a smoke test for an installed copy. It runs the pipeline on one small synthetic model and prints the version.
- Regression suite: 55 cases.

## 0.7.2

Packaging only. No change to what the skill does.

- `skill.zip` is built by `build_skill_zip.py`. The test fixtures travel as `tests/fixtures.zip`, which the regression suite unpacks when it runs. Claude's skill upload refused the previous archive because a Power BI project fixture is nested ten folders deep.
- `VERSION` inside the skill folder, so an installed copy can say which version it is.

## 0.7.1

Corrections from an external review of 0.7.0.

- A hidden or locked filter whose value changes is now detected, from a fingerprint of the condition. Its removal and a change of field are reported too. No value is kept or shown.
- A changed definition is reported as changed, with numerical equivalence not established. The diff no longer says the number is different. It writes `equivalence-tests.dax` so the client can settle it.
- Reach is followed through dependent measures at any depth and report-level measures. What is not followed is stated.
- Workspace access is described as role assignments, not people, with group size unknown. A file carrying names or addresses is refused, not trimmed.
- The diff reports a changed Power Query expression by length and hash and does not reprint it. A regression case checks the whole output chain for paths, filter values and names.
- GOV-010 says when a report-level measure duplicates a model measure and when it shares a name with a different definition.
- Regression suite: 54 cases.

## 0.7.0

What the reader is not shown, and what changed underneath them.

- REP-013: a filter hidden or locked in view mode that holds a hard-coded value. Tier 1. Legacy single-file reports included.
- REP-014: a bookmark that restores a saved selection, or filters on a field the model no longer has. Tier 1.
- MOD-009: security roles that workspace Admins, Members and Contributors are exempt from. A question from the files alone; a count by principal type when the optional `workspace_access.csv` is supplied.
- GOV-009 (visual aggregating a column with no measure), GOV-010 (measure defined in the report; its bindings now resolve as `REPORT_MEASURE`, not as broken), GOV-011 (custom visuals inventory), PQ-004 (file read from a drive letter or a network share).
- The re-run diff leads with changes that alter numbers or break reports. A definition changed under the same name comes first.
- Filter values, file paths and principal names are never copied into derived fields, rule results or findings.
- The executive assessment gains a line on what is not shown to the reader. Dead objects are retired in two steps: hide, then remove.
- 62 rules. Regression suite: 50 cases.
- The filter, bookmark and workspace-role checks follow ideas in pbi-doc-generator (MIT). Independent implementation, no shared code.

## 0.6.0

- What each page is for: the stated requirements whose measures are bound on it, with their audience. A page that serves none is a question for the owner.
- Focus sketches: up to three visuals per report drawn before and after, with placeholder shapes, to show where to look first. Proposed, no client data, not a redesign. `build_visual_focus.py`, passed to either renderer with `--focus`.
- Titles are judged on whether they say what the reader is looking at, not on whether they state a conclusion. A title in a live report is static and the data is not. REP-004 and the report-design reference now say so.
- The executive assessment gains a line on the report.
- Regression suite: 47 cases.

## 0.5.0

- Executive assessment at the top of the `understand` report: a proposed model-level disposition, what to keep, what to fix first, what cannot yet be said, and what is missing for the decisions. Derived from the sections below it; the reviewer confirms it.
- Context and audiences: the requirements file states the context (ownership, sector, stage) and each row an audience, so coverage is reported for management, investor and lender separately.
- Required data: a KPI can state the data it needs beyond its dimensions. A KPI such as EBITDA no longer reads as buildable because a Date table exists.
- Build-or-source view: what can be built from the model as it stands, what only needs a page, and which missing sources unlock the most requirements, ranked.
- Optional stages, to show coverage along the client's value chain.
- Two rules, 55 in all: MOD-008 parallel tables with the same shape, DAX-007 measure family that differs only by a literal.
- Performance baseline: where a remodel is likely, the reports list what to time before anything changes.
- Findings may carry a before and after illustration, always proposed and never applied, with a required equivalence test.
- A wrong candidate match can be rejected by setting `matched_measure` to `NONE`.
- Regression suite: 46 cases.

## 0.4.0

Rebuilt evidence engine. One evidence core, three jobs: `check`, `understand`, `target-design`.

- Intake: policy exclusions so a standard PBIP folder reaches `READY`; `BLOCKED` reserved for suspected secrets and unsafe paths; per-file SHA-256 and pattern-set hash in the manifest. `prepare_review_pack.py` replaces `scan_secrets.py`.
- Parsers: indentation-aware TMDL parser; PBIR adapter with bindings, positions, formatting summary, filters, bookmarks and theme; legacy `report.json`; TMSL/.bim.
- Capture pack: DAX `INFO` and `INFO.VIEW` queries the client runs in Power BI Desktop, plus generated tests (orphan keys, key uniqueness, date gaps, control totals). `PASS` and `FAIL` come only from tests that ran.
- Rules: 53 declarative rules in eight families and four tiers, each citing its authority; results are `CANDIDATE` or `OBSERVED`.
- Maps: bus matrix with shape classification, filter propagation with ambiguous-path detection, lineage, DAX dependencies, report bindings.
- Handover: dead objects, change impact with blast radius, trust ladder, glossary stubs, rename map.
- Requirements and coverage: one file with two lists that are never merged. `requirements` is what the client asked for; `benchmarks` is what research suggests, each with an applicability of `UNCONFIRMED`, `IN_SCOPE` or `OUT_OF_SCOPE`. A benchmark counts towards coverage and gaps only once the client has confirmed it applies. Coverage matrix: `COVERED`, `DEFINED_NOT_SURFACED`, `ABSENT`, `NOT_FEASIBLE`. Ownership is role-first: `accountable_role` and optional `named_owner` on requirements, `typical_owner_role` on benchmarks.
- Standalone: the skill needs no other skill and exchanges no format with one. The shared-reference contract is removed.
- Art of the possible: three ladders placed by evidence, next rung only, every suggestion with its trigger.
- Model Health Passport: eleven condition statuses with a delta against the previous review; no score.
- Renderers for the `check` and `understand` reports; re-run diff between two reviews of the same model.
- `target-design` (previously drafted as `rebuild`): target bus matrix, conformed dimensions, measure catalogue and TMDL stubs. It designs and does not build.
- Validator: schema, evidence-reference resolution against the core, runtime-evidence requirement for `PASS`/`FAIL`.
- Regression suite: 43 cases on synthetic fixtures (`python3 power-bi-model-reviewer/tests/run_regression.py`).
- ChatGPT: explicit invocation only (`policy.allow_implicit_invocation: false`); `SKILL.md` frontmatter reduced to `name` and `description`, description within 1,024 characters; `short_description` within 64.
- Capture pack wording tightened: preferred for semantic-model metadata, statistics and tests; definition files remain preferred for lineage, Power Query and report structure. The Passport no longer reports evidence coverage as supported from a capture pack alone.

Not yet run on a client model.

## 0.2.0

- Combine GPT and Claude runtime routes.
- Add Power BI Service acquisition workflow.
- Add mandatory commercial-workspace and secret-free attestation.
- Add local redacted secret scanner.
- Extend documentation of data sources, Power Query, model and DAX.
- Add hierarchy, dimension, grain and filter-path visualisation contracts.
- Preserve best-practice semantic-model critique.

## 0.1.0

- Initial artefact-first semantic-model and DAX reviewer.
