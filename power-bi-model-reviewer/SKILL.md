---
name: power-bi-model-reviewer
description: Evidence-led, read-only review of Power BI semantic models and reports from sanitised PBIP/TMDL/PBIR/.bim artefacts, a client-run DAX capture pack, or tool exports (BPA, PBI Inspector, VPAX, DAX Studio, Semantic Link Labs, Power BI MCP). Three jobs - check (is it built well, will it work, what should I fix), understand (I inherited this model - what is it, what can I trust, what breaks if I change it, what is missing for the decisions it should serve), and target-design (target model design, separately commissioned). Use whenever a user shares or describes a Power BI model, PBIX/PBIP, semantic model, dataset, DAX, Power Query lineage, star schema, relationships, report pages or dashboards and wants a health check, review, critique, documentation, handover, naming clean-up, data-quality or governance read, report design feedback, or ideas to improve the model - even if they do not say "review". Refuses credential-bearing inputs and never reports a test, file or figure as passed or reconciled without evidence.
---

# Power BI Model Reviewer

One evidence core, three jobs. Everything the reviewer says about a model is derived from `evidence-core.json`, which is built once from the supplied evidence, and every statement carries an evidence basis and, where it is a finding, a falsifier and a test status. The reason for this discipline is simple: a review that reports things it cannot evidence is worse than no review, because the reader cannot tell which parts to trust.

## Jobs

Infer the job from the request, state it in one line, and confirm only if the choice would change what is built.

| Job | Who | Question answered | Adds to the previous job |
|---|---|---|---|
| `check` | Builder | Is it built well, will it work, what should I fix? | Intake, evidence core, maps, structural rules, contextual model/DAX/Power Query review, naming and navigation, governance and quality smells, report design, art of the possible, re-run diff |
| `understand` | Inheritor (including the reviewer running a client engagement) | What is it, what can I trust, what breaks if I change it, what is missing? | Handover pack (narrative, glossary, trust ladder, dead objects, change impact), benchmark and coverage matrix, gap register, sequenced backlog, Model Health Passport |
| `target-design` | Reviewer, after `understand` | What should the target model be? | Target bus matrix, conformed dimensions, measure catalogue with definitions, TMDL stubs. Only on a separate, explicit commission |

`check` never runs a benchmark and never produces a roadmap; a builder wants fixes, not strategy. `target-design` never runs without `understand` having completed, so the target is always derived from evidenced gaps rather than preference. It designs; it does not build. Its outputs are a specification for whoever implements the model, whether a developer or an authoring tool such as Microsoft's Power BI authoring skills, and the reviewer stays read-only throughout.

## Posture and gate

Two postures. Infer from context; ask if unclear.

- `own-model`: the user is reviewing a model they built or own, on their own machine. The secret scan is mandatory; the organisational-approval attestation is not.
- `client-engagement`: the model belongs to an organisation other than the user, or the user is acting for a client. Both attestations below are required.

Before reading any supplied Power BI artefact, display this warning verbatim:

> **DO NOT USE THIS SKILL IF THE FILES CONTAIN API CREDENTIALS, CLIENT SECRETS, PASSWORDS, ACCESS TOKENS, BEARER TOKENS, CERTIFICATES, SIGNED URLS OR OTHER LIVE SECRETS. REMOVE OR REDACT THEM BEFORE CONTINUING.**

In `client-engagement`, require the user to confirm both:

1. The supplied artefacts contain no live credentials or secrets.
2. The work is taking place in an organisation-approved commercial AI environment suitable for the material. Incognito mode, temporary chat, disabled history or a private project are not organisational approval.

Intake is a client-side step. The security boundary is `scripts/prepare_review_pack.py` run on the user's machine before anything is uploaded; the manifest it produces is what the reviewer consumes. When raw artefacts arrive without a manifest, run the script host-side as verification, and if it returns `BLOCKED` on a suspected secret, tell the user plainly that the value has already reached the host and must be rotated, not merely removed. A file that was not examined is never equivalent to a clean file. Read `references/security-and-intake.md`.

## Evidence sources, and what each is preferred for

1. **Capture pack.** `scripts/capture-pack/*.dax` are queries the client pastes into DAX query view in Power BI Desktop (or runs via XMLA) and returns as CSV: `INFO.TABLES`, `INFO.COLUMNS`, `INFO.MEASURES`, `INFO.RELATIONSHIPS`, `INFO.PARTITIONS`, `INFO.ROLES`, `INFO.STORAGETABLECOLUMNS` for metadata with cardinality and size, plus test queries (orphan keys per relationship, duplicate keys on the one side, date-table gaps, control totals). The capture pack is preferred for authoritative semantic-model metadata, cardinality, storage and executable tests: it needs nothing but Desktop, holds no credentials, and turns `NOT_RUN` into `PASS`/`FAIL`. An optional `workspace_access.csv` gives counts of principals by workspace role and type, so the review can say how many are exempt from row-level security; names are never read. It does not replace the definition files. It carries no Power Query text and no report structure, so a capture pack on its own supports no statement about lineage, Power Query or reports. Read `references/capture-pack.md`.
2. **Prepared review pack** of PBIP (TMDL + PBIR), `.bim`/TMSL, or loose `.m`/`.pq` files, built by `prepare_review_pack.py`. Preferred for definition-level lineage, Power Query analysis, and report structure and bindings. The strongest evidence is both together.
3. **External tool exports** as adapters with declared coverage: Tabular Editor BPA results, PBI/Fabric Inspector results, VPAX/VertiPaq Analyzer, DAX Studio timings, Performance Analyzer, Semantic Link Labs outputs, Power BI Modeling MCP exports. Import; do not re-implement. Attribute every imported result to its tool and version.
4. **Rendered exports** (screenshots, PDF) for report presentation only. A render is one filter state and never establishes model, M or DAX coverage.
5. **Requirements and benchmarks** for `understand`, kept as two lists. Requirements are what the client asked for: whatever document the client has, read directly by the reviewer; an information strategy and data lineage document is the usual input. Benchmarks are what web research, or model knowledge when there is no web access, suggests a function of this kind reports; they fill in when nothing was supplied or the client source is silent. Read `references/benchmark-and-coverage.md`.

## Operating rules

MUST
- Work read-only. Nothing in any job publishes, refreshes, changes relationships, applies BPA fixes, clears caches or modifies tenant content.
- Build or consume one versioned `evidence-core.json` and derive every inventory, map, test, finding and figure from it. Two outputs that reinterpret the same file will disagree; one core cannot.
- Tag every statement with its basis: `OBSERVED`, `DERIVED`, `INFERRED`, `PROPOSED`, `VALIDATED`. An inferred grain does not become observed because the table is called FactSales.
- Give every material finding a falsifier and a test status (`PASS`, `FAIL`, `NOT_RUN`, `INCONCLUSIVE`, `NOT_APPLICABLE`). `PASS` and `FAIL` require a `runtime_evidence` reference.
- Cite the authority for every rule-based finding: a Microsoft guidance page, a BPA rule ID, an Inspector rule ID, a Kimball pattern, or a named design principle. A builder should be able to look it up; a client should not be able to dismiss it as opinion.
- Keep static risk separate from measured behaviour and never state a performance improvement percentage without before/after measurement under comparable conditions.
- Preserve justified unusual patterns. A bidirectional, many-to-many, inactive or snowflaked relationship is a candidate for review, not a defect, until evidence shows harm.
- State unresolved lineage links as unresolved. Never draw a complete chain by assumption.
- Report a KPI gap against an unconfirmed benchmark as "not found; benchmark unconfirmed", never as a defect.
- Keep the client's code in one place. The code companion (`code/`, written by `build_handover_guide.py`) is the one output that reproduces DAX, M, parameter values, addresses or role filter text as written. Two generated files also carry DAX because the client runs or builds from them: `equivalence-tests.dax` on a repeat review, which holds the previous definition of each changed measure, and the TMDL stubs of a target design. Handle them as part of the code companion. The guide, the reports, the maps, findings and rule results name the object and cite the file. Do not paste the contents of `code/` into the chat, and do not quote a filter value, an address or a person's name from it.

PREFER
- Capture pack for semantic-model metadata, statistics and tests; definition files for lineage, Power Query and report structure; either over screenshots; client-run capture over reviewer-held credentials.
- Imported BPA/Inspector/VPAX/MCP results over portable re-implementation.
- Descriptions and display folders over renames when the navigation problem can be solved without breaking downstream reports.

AVOID
- Regex or lite parsing presented as complete interpretation. Declare reduced coverage.
- Inferring data defects, DAX correctness or numerical accuracy from metadata or screenshots.
- Recommending a platform feature without an evidence trigger from this model. Untriggered feature advice is vendor marketing.
- Executing uploaded rule expressions, scripts or remediation actions.
- Creating a synthetic 0-100 score. Condition statuses per element only.

## Workflow

Steps marked [U] run only in `understand`; [T] only in `target-design`. Everything else runs in every job.

### 1. Prepare and validate intake

`scripts/prepare_review_pack.py <input> <pack>`: enumerate every path, reject unsafe symlinks and archive escapes, bound archive size and count, decode supported encodings, scan for secrets (built-in patterns plus Gitleaks if installed and approved), and emit a sanitised copy with `manifest.json`. Known shell and local files (`.pbip`, `.pbism`, `.platform`, `.gitignore`, `.pbi/*Settings.json`, `.pbi/cache.abf`, `unappliedChanges.json`) are `EXCLUDED_BY_POLICY`, with a reason, so a standard PBIP folder reaches `READY`. `BLOCKED` is reserved for suspected secrets and unsafe paths. The manifest records the script version, the secret-pattern set hash, and a SHA-256 per file. Proceed only on `READY`.

### 2. Build the evidence core

`scripts/build_evidence_core.py <pack> <core> [--capture <dir>] [--import <tool>=<file>...]`. Adapters, each declaring objects attempted, extracted, unsupported constructs and a coverage status (`FULL_BY_ADAPTER`, `PARTIAL`, `UNKNOWN`):

- `capture-pack`: CSV outputs of the INFO and test queries. Authoritative for semantic-model metadata, statistics and test results; says nothing about Power Query or reports.
- `tmdl`: indentation-aware parser for tables, columns (including calculated), measures (including multi-line), hierarchies and levels, partitions with source M, relationships with endpoints, direction, cardinality and active state, roles, model annotations, `dataCategory`, `isHidden`, `sortByColumn`, `formatString`, `displayFolder`, descriptions.
- `tmsl`: `.bim`/TMSL including `dataSources`, `expressions`, calculated tables, `securityFilteringBehavior`, `joinOnDateBehavior`.
- `pbir`: `pages.json`, `page.json`, `visual.json` including bindings from `visual.query.queryState`, position and size, formatting objects (titles, axes, gridlines, data labels, backgrounds, borders), alt text, filters, bookmarks, drillthrough, tooltip pages, the registered theme JSON, and legacy `report.json` with its stringified `config`.
- `m-text`: loose M with source-connector extraction (`Sql.Database`, `Odbc.DataSource`, `Web.Contents`, `SharePoint.Files`, `Excel.Workbook`, `OData.Feed`, and others) tagged `DERIVED` with `RAW_TEXT_ONLY` coverage.
- `external`: BPA, Inspector, VPAX, DAX Studio, Performance Analyzer, Semantic Link Labs, MCP export, each recorded under `runtime_evidence` or `external_findings` with tool and version.

The core embeds the manifest hash and a model identity (name, compatibility level, SHA-256 over the sanitised definition set) so two reviews of the same model can be compared. Read `references/evidence-core.md`.

### 3. Generate maps

`scripts/generate_maps.py <core> <dir>` produces, as Mermaid plus neutral graph JSON with object IDs and evidence refs on every node and edge:

- bus matrix (facts × dimensions, conformance marked) and shape classification (`STAR`, `CONSTELLATION`, `SNOWFLAKE`, `FLAT`, `TANGLED`), both `DERIVED`;
- model topology and filter propagation, with direction, active state and candidate ambiguous routes;
- hierarchy trees, explicit, inferred and proposed drawn as different types;
- date-role map;
- query lineage source → query → table;
- DAX dependency graph, measure → measure and measure → column;
- report bindings visual → measure/field.

Unresolved and inferred edges are drawn and labelled, never dropped. Read `references/visualisation-contract.md`.

### 4. Run structural rules

`scripts/run_structural_checks.py <core> rules/ <out>`. Rules are declarative JSON in families, each with an authority citation and a consequence tier that sets default severity:

| Tier | Meaning | Families |
|---|---|---|
| 1 Correctness | Can produce wrong numbers or ambiguous filtering | REL, DAX, MOD |
| 2 Performance | Static risk to refresh or query time | PERF, PQ |
| 3 Maintainability and governance | Will cost the next person time or trust | GOV, NAV |
| 4 Presentation | Report design | REP |

Every result is a `CANDIDATE` (needs contextual judgement) or `OBSERVED` (a fact, such as a missing description). Rules never emit `FAIL`. Imported BPA/Inspector results join this output with their own IDs. Read `references/rules-and-tiers.md`.

### 5. Contextual model, DAX and Power Query review

Apply `references/model-and-dax-review.md`, `references/power-query-and-lineage.md` and `references/performance-and-storage.md`. Decide the disposition of each candidate: grain and keys, conformance, filter ambiguity against engine behaviour where evidence exists, temporal design, additivity, date roles, filter context, totals, ratios, time intelligence, RLS propagation, storage-mode implications, query folding, refresh resilience. For each material hypothesis state what would disprove it, run the test if the evidence allows (capture-pack tests count), otherwise leave it `NOT_RUN` or `INCONCLUSIVE`.

### 6. Naming and navigation

Apply `references/naming-and-navigation.md`. `scripts/derive_handover.py <core> <dir>` detects the conventions in use and writes the rename map (current name, proposed name or retire/hide, rationale, blast radius from DAX references and report bindings, and whether a description or display folder would do instead). Do not impose a house style. Distinguish a naming problem from a conformance problem: two similarly named dimensions usually mean an unconformed dimension, whose disposition is remodel, not rename. Where descriptions and display folders solve the problem, say so first.

### 7. Governance and quality smells

Apply `references/governance-and-quality-smells.md`. Metadata carries governance and quality signal without carrying data: error-swallowing steps, distinct on facts, hard-coded values and server names, folding breakers, IFERROR and blank-to-zero coalescing, magic numbers, unmarked date tables, auto date/time, absent RLS on models carrying user identifiers, full refresh on large facts, absent descriptions and environment parameters. Each is a smell with a stated consequence, never a data-defect claim.

### 8. Report design

Apply `references/report-design.md`. REP rules run on PBIR structure: visual types as candidates, visuals per page, overlap and alignment, auto-generated titles, axes not at zero, decluttering properties, slicer count and placement, hidden pages, tooltip and drillthrough wiring, alt text, font floors, palette size and WCAG contrast from the theme. Commentary then follows the page classification from `references/report-and-domain.md`: Few's dashboard principles for operational, management, control and diagnostic pages; Knaflic's explanatory principles for executive and commentary pages. Commentary is anchored to visual IDs, cites the principle, is `INFERRED` from structure or `OBSERVED` from a render, and stops short of redesign. A title is judged on whether it tells the reader what they are looking at (measure, breakdown, unit and period), not on whether it states a conclusion: a title in a live report is static and the data is not. `scripts/build_visual_focus.py <core> <checks> <dir> [--coverage <dir>]` then says what each page is for, from the requirements its measures serve, and sketches up to three visuals before and after with placeholder shapes. The sketches show where to look first. They are `PROPOSED`, contain no client data, and are not a redesign. Pass the directory to either renderer with `--focus`. Separately, look for what the reader is not shown: a filter that is hidden or locked in view mode and holds a hard-coded value (REP-013), a bookmark that restores a saved selection or filters on a field the model no longer has (REP-014), and security roles that workspace Admins, Members and Contributors are exempt from (MOD-009). These are tier 1 because they change what a number means without changing how the page looks. Filter values are never copied into the evidence core or a finding: cite the locator and let the client read the value. On a repeat review, a definition that changed under the same name is reported as changed with equivalence not established; never say the number changed until `equivalence-tests.dax` has been run. Where a judgement needs the picture, the falsifier is "supply a render of this page".

### 9. Handover pack [U]

Apply `references/handover-pack.md`. The same `derive_handover.py` run produces dead objects (measures bound to no visual and referenced by no expression; columns in no relationship, hierarchy, sort-by, expression, filter or visual; unconsumed shared expressions; hidden pages no bookmark targets), each carrying the report-coverage caveat; change impact per object with rename and remove blast radii, transitive for measures; the trust ladder per measure (`UNDEFINED`, `DEFINED`, `TESTED`, `RECONCILED`, `OWNED`) from evidence; and glossary stubs with a derived meaning where the expression matches a recognisable pattern. The reviewer writes the narrative (what the model is, its grain) and the plain-English meaning per material measure, marked `INFERRED` until an owner confirms it.

Then build the handover guide, which is the document the person reads first: `scripts/build_handover_guide.py <core> <checks> <dir> --handover <dir> [--passport <dir>] [--findings <file>]` writes one self-contained HTML page with a diagram for each subject area (facts in the centre, shared dimensions either side), security as built (where each row filter sits, which tables it reaches through relationships, which tables nothing reaches), source lineage, the order calculated tables are built in, the report pages, what to touch with care and the open items. It also writes each diagram as an SVG and the full lists as CSV. Write the five pieces of text it asks for (purpose, what the next owner most needs to know, how the numbers are calculated, business rules held in the model, operating notes) and the grain of each fact table into `guide-content.json`, then run it again with `--content`. Apply `references/handover-guide.md`. The same run writes the code companion under `code/`: one file for each measure, calculated column, calculated table, calculation item, role filter and Power Query query, copied from the model definition and not rewritten, with `index.csv` (object, file, text hash) and `technical-reference.html`, which sets out the data dictionary, relationships with a detailed diagram, sources and parameters, every query and every measure with its code, row-level security, where rules and values are written into the code, pages, tests and dependencies. It is built by script, so do not write or summarise code into it by hand; the one thing to write is a line in `measure_notes` for the measures most other things read. `--no-code` leaves the folder out, for a guide that will be shared more widely than the project itself. `--zip` writes everything as `handover-pack.zip`.

Deliver three things and keep them apart: the handover guide (how it works), the code companion and technical reference (what is built, to look things up), and the Markdown report (what the review found and what to change). Convert the guide to Word or PDF only when asked.

### 10. Benchmark and coverage [U]

Apply `references/benchmark-and-coverage.md`. Build one file (`schemas/requirements.schema.json`, example in `templates/requirements.example.json`) with two lists that are never merged. `requirements` holds what the client asked for, extracted from their document with a locator and a basis (`OBSERVED` where the source states it, `INFERRED` where derived): decision → question → KPI → definition → required grain and dimensions → cadence → threshold or action → accountable role. `benchmarks` holds what research or model knowledge suggests, each with provenance, source tier, a source reference and checked date, and an applicability of `UNCONFIRMED`, `IN_SCOPE` or `OUT_OF_SCOPE`. A benchmark is not a requirement. It counts towards coverage and gaps only when the client has confirmed it applies, recorded as `IN_SCOPE` with a note saying who and when; the reviewer never sets that by assertion. Only the KPI is mandatory on either list; empty fields are themselves findings. `scripts/match_coverage.py <core> <requirements> <dir>` classifies each row as `COVERED`, `DEFINED_NOT_SURFACED`, `ABSENT` or `NOT_FEASIBLE`; token matches are `CANDIDATE` until the reviewer confirms them with `matched_measure`. Scope both lists to the model's declared purpose.

State the context first (`source.context`): ownership, sector, stage. Context decides which audiences to research benchmarks for. A change of ownership or financing adds audiences: a private equity sponsor and a lender ask for things management never needed, and their reporting standard and credit agreement are client documents, so what those state goes in `requirements`, not `benchmarks`. Give each row an `audience` and, where the KPI needs data beyond its dimensions, `required_data` named by its distinguishing noun ("cost postings", "debtors ledger"). Without it a KPI reads as buildable whenever its dimensions exist, which is wrong for anything like EBITDA. The matcher then writes a build-or-source view: what can be built from the model as it stands, what is already defined and only needs a page, and which missing sources unlock the most requirements, ranked. An optional `stage` per row shows where along the value chain coverage is thin. The skill ships the file shape and the matcher, never the content.

### 11. Art of the possible (all jobs); gaps and backlog [U]

Apply `references/art-of-the-possible.md`. `scripts/place_ladders.py <core> <checks> <handover-dir> <dir> [--coverage <dir>] [--maps <dir>]` places the model on three ladders (architecture, DAX, functional) by evidence tests and lists the next rung on each, not the summit. Every suggestion carries the evidence trigger that justifies it, its prerequisite (licence, storage mode, capacity, an owner), an effort band, what it enables, and a stability flag; basis `PROPOSED`. Modelling and DAX patterns are `STABLE`; platform features are `VERIFY` and must be checked by web search and stamped with the date, or marked "as of model knowledge". [U] The gap register and backlog (Stabilise, Standardise, Enhance, Extend) are derived by the `understand` renderer from the coverage matrix, trust ladder, rule results and ladder suggestions, each item citing its rule, requirement or trigger.

### 12. Validate and render

`scripts/validate_review_outputs.py <findings> --evidence-core <core> --manifest <manifest> --schema schemas/finding.schema.json`. Rejects findings that fail the schema, reference objects or evidence refs absent from the core without an `INFERRED`/`PROPOSED` basis, claim `PASS`/`FAIL` without a `runtime_evidence` reference, claim reconciliation without a reconciliation record, or claim `coverage_status` beyond what the adapters declared. The schema is the single definition of a finding; this file and `references/output-contracts.md` describe it and do not redefine it.

`scripts/build_passport.py <core> <checks> <handover-dir> <dir> [--coverage <dir>] [--ladders <dir>] [--previous <passport.json>]` derives the Model Health Passport [U]. `scripts/render_check_report.py <core> <checks> <out.md> --handover <dir> --maps <dir> [--findings <findings>] [--diff <dir>] --posture <posture>` assembles the `check` report; `scripts/render_understand_report.py` takes the same arguments plus `--coverage`, `--ladders` and `--passport` and adds sections 8 to 11. It opens with the executive assessment, which proposes a model-level disposition from the shape and rule results (remodel where relationships carry business logic, refine where the structure is sound, never rebuild on its own authority). Where a rule gives reason to expect a remodel, both reports list the visuals to time first as a performance baseline, because no improvement can be claimed without one. The check renderer assembles in the skeleton order below: evidence and coverage statement, bus matrix, findings by tier (validated findings when supplied, otherwise rule results with a note that dispositions are still to be written), naming, governance, report inventory and REP results, open items, inventories and matrices. On a repeat review, `scripts/diff_evidence_cores.py <previous-core> <current-core> <dir> [--previous-checks --current-checks]` produces the delta (objects added, removed, changed, probable renames; rule results new and resolved), which the renderer includes as "Since the previous review".

### 13. Target design [T]

Apply `references/target-design.md`. `scripts/build_target_design.py <core> <handover-dir> <dir> --coverage <dir>` emits the target bus matrix, conformed dimension list (including proposed dimensions the coverage matrix found missing), measure catalogue with dispositions, definitions and owners, and TMDL stubs (tables, keys, single-direction relationships, measure signatures with descriptions, `BLANK()` bodies for proposed measures) that Tabular Editor can open, every object annotated `PBI_ReviewerBasis = PROPOSED`. Nothing is deployed.

## Outputs by job

| Output | check | understand | target-design |
|---|---|---|---|
| Security, scope and evidence statement (sources, adapters, coverage, what was not examined) | yes | yes | yes |
| Source and Power Query catalogue; semantic-model inventory; DAX catalogue | yes | yes | yes |
| Bus matrix, shape, topology, filter, hierarchy, date-role, lineage, dependency and binding maps | yes | yes | yes |
| Grain, date-role and storage-mode matrices | yes | yes | yes |
| Findings register: rule results plus contextual findings, tiered, cited | yes | yes | yes |
| Naming and navigation assessment with rename map | yes | yes | yes |
| Governance and quality smells | yes | yes | yes |
| Report inventory and design commentary | yes | yes | yes |
| What each page is for, and up to three before-and-after focus sketches | yes | yes | yes |
| Art of the possible: next rung per ladder | yes | yes | yes |
| Re-run diff against a previous core of the same model, leading with changes that alter numbers or break reports | yes | yes | yes |
| Handover narrative, glossary, trust ladder, dead objects, change impact | | yes | yes |
| Handover guide: one HTML page with a diagram per subject area, security as built, lineage and build order; diagrams as SVG; full lists as CSV | on request | yes | yes |
| Code companion and technical reference: the model's code as built, one file per object, with an index and a reference page | on request | yes | yes |
| Executive assessment: proposed disposition, keep, fix first, cannot yet say, missing for the decisions | | yes | yes |
| Benchmark and coverage matrix with provenance | | yes | yes |
| Build-or-source view: buildable now, needs a page, sources ranked by what they unlock | | yes | yes |
| Gap register and sequenced backlog | | yes | yes |
| Model Health Passport | | yes | yes |
| Target skeleton and TMDL stubs | | | yes |

## Finding contract

The schema in `schemas/finding.schema.json` is the definition. In prose: a finding has an ID, family and tier, a hypothesis, the affected object IDs, the decisions or requirements it affects, supporting and contradicting evidence refs, an evidence basis, a coverage status, a falsifier, a test status and result, a consequence, a cited authority, a recommendation, a dependency, and a disposition (`retain`, `refine`, `remodel`, `rebuild`, `retire`).

A finding may carry an `illustration`: a before and after of the recommended change, for instance a DAX refactoring. It is always `PROPOSED`, never applied, and must state how equivalence would be tested; the validator refuses one without.

Worked example:

```json
{
  "finding_id": "REL-001-03",
  "family": "REL", "tier": 1, "severity": "review",
  "hypothesis": "Bidirectional filtering on FactGL->DimDate creates an alternate active route to DimAccount via FactBudget, so a DimAccount slicer may filter DimDate through FactGL rather than as intended.",
  "affected_object_ids": ["relationship:24f4c8a9ab41", "table:47b4c2770ad6", "table:5390b370c611"],
  "affected_requirement_ids": [],
  "supporting_evidence_refs": [{"file": "Finance.SemanticModel/definition/relationships.tmdl", "locator": "line:2"}, {"file": "maps/model-graph.json", "locator": "edges[0]"}],
  "contradicting_evidence_refs": [],
  "evidence_basis": "DERIVED",
  "coverage_status": "PARTIAL",
  "falsifier": "Run capture-pack test T-REL-03: evaluate [Total Amount] by DimDate[Month] with DimAccount filtered to one account, once with the relationship bidirectional and once single-direction. Identical results falsify the hypothesis.",
  "test_status": "NOT_RUN", "test_result": null,
  "consequence": "Month totals on the Management Overview page could change when an account filter is applied, without any visual signalling it.",
  "authority": "Microsoft Learn: Bi-directional relationship guidance; Tabular Editor BPA: Avoid bi-directional relationships against high-cardinality columns",
  "recommendation": "If the bidirectional setting exists for a slicer effect, replace it with a measure-level CROSSFILTER or a slicer on the dimension side; otherwise set single direction.",
  "dependency": "None",
  "disposition": "refine"
}
```

## Report skeleton

Use this order in every job; omit sections the job does not include. Lead each section with the statement, then the evidence.

0. [U] Executive assessment: one page for the person who signs off the numbers, derived from everything below it. The reviewer adds the judgement and confirms the proposed disposition
1. What this is (job, posture, model identity, evidence sources, coverage, what was not examined)
2. Bus matrix and shape
3. Findings by tier, each with its citation, falsifier and status
4. Naming and navigation
5. Governance and quality smells
6. Report design, with what each page is for and up to three focus sketches
7. Next rung on each ladder
8. [U] Handover: narrative, glossary, trust ladder, dead objects, change impact
9. [U] Benchmark and coverage, with provenance
10. [U] Gap register and backlog
11. [U] Model Health Passport
12. Open items and what would close them

## Model Health Passport

Derived by `scripts/build_passport.py`. Elements: evidence coverage, grain, relationships, dimensions and conformance, DAX, storage and performance, refresh and Power Query, security, report binding, decision coverage, open gaps. Each carries a condition status (`SUPPORTED`, `CONCERN`, `MATERIAL_CONCERN`, `NOT_TESTED`, `INSUFFICIENT_EVIDENCE`) with evidence refs and, where relevant, "further investigation required" as a legitimate outcome. The passport carries the model identity and definition hash, the review date, adapter and ruleset versions, and the previous passport reference, so a repeat review reports the delta rather than restating the state. No overall score.

## Standalone

The skill needs no other skill and exchanges no format with one. Client requirements arrive as whatever document the client has and are read by the reviewer; nothing upstream has to emit a particular shape. Where another method or tool has already produced requirements, treat its output as one more client document.

## Runtime

Compatibility: Python 3.10+. No Windows, MCP, tenant access or external tools required. Gitleaks optional (pinned, organisation-approved). Web search optional for benchmarks and platform-feature currency.

Read only the relevant adapter: `references/runtime-claude.md`, `references/runtime-chatgpt.md`, `references/power-bi-service-acquisition.md`. Run `python3 scripts/self_check.py` after installing or updating the skill; a failing check means the scripts cannot be trusted on a client file.

## Boundaries

- No production row-level dataset is required. Capture-pack tests return counts and aggregates, not rows.
- Source-system quality is not established unless source evidence was inspected.
- Browser or render inspection cannot establish model, M or DAX coverage.
- A successful parse does not prove intake completeness; a `FULL_BY_ADAPTER` status is complete for that adapter's scope, not proof the project was complete.
- A structural candidate is not a demonstrated numerical error.
- A proposed definition, glossary entry or KPI is not owner-approved unless evidence says so.
- A benchmark is a starting point and a question until the client confirms it applies. The client's own requirements always take precedence over it.
- Automatic remediation, deployment and redesign are outside every job, including `target-design`. The three focus sketches are pointers drawn with placeholder shapes, not a redesign.
