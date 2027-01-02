# Power BI Model Reviewer

A cross-platform skill for GPT and Claude that reviews Power BI semantic models and reports from sanitised project artefacts and a capture pack the client runs in Power BI Desktop. It is read-only and evidence-led: every statement carries its evidence basis, and nothing is reported as passed, scanned or reconciled without a test that ran.

Three jobs from one evidence core:

- `check`: is the model built well, will it work, what should be fixed.
- `understand`: for an inherited model. What it is, what can be trusted, what breaks if it is changed, what is missing.
- `target-design`: the target model design, as a separate commission after `understand`. It designs and does not build.

## Security warning

> **DO NOT USE THIS SKILL IF THE FILES CONTAIN API CREDENTIALS, CLIENT SECRETS, PASSWORDS, ACCESS TOKENS, BEARER TOKENS, CERTIFICATES, SIGNED URLS OR OTHER LIVE SECRETS. REMOVE OR REDACT THEM BEFORE CONTINUING.**

Use only in an organisation-approved commercial AI environment. Do not treat incognito mode, temporary chat or disabled history as substitutes for organisational approval.

## What it reviews

- Data sources, Power Query lineage and refresh smells
- Model structure: bus matrix, shape, grain, relationships and ambiguous filter paths
- Dimensions, hierarchies and date roles
- Semantic layer and DAX measures, with dependencies
- Naming and navigation, with a rename map and blast radius
- Governance and quality smells read from metadata
- Report pages, visuals, bindings and design, with what each page is for and up to three before-and-after sketches
- Handover: trust ladder, dead objects, change impact
- Handover pack: a guide with a diagram per subject area and security as built, a technical reference with the model's code as built (one file per object, with a hash), and the full lists as CSV
- Decision coverage against supplied requirements or a researched benchmark, with provenance on every row
- Build or source: what can be built from the model now, and which missing data unlocks the most
- Executive assessment for the person who signs off the numbers
- Model Health Passport: condition statuses per element, no score

## Repository structure

```text
power-bi-model-reviewer/
├── SKILL.md
├── agents/
├── references/
├── rules/
├── schemas/
├── scripts/
├── templates/
└── tests/
skill.zip
```

`power-bi-model-reviewer/` is the editable source. `skill.zip` is the packaged upload artefact.

## Supported evidence routes

1. Capture pack: DAX `INFO` queries and generated tests run by the client in Power BI Desktop. Preferred for semantic-model metadata, cardinality, storage and executable tests.
2. PBIP, TMDL, PBIR or BIM artefacts. Preferred for definition-level lineage, Power Query analysis and report structure.
3. Exports from other tools (Best Practice Analyzer, PBI Inspector, VertiPaq Analyzer, DAX Studio, Semantic Link Labs), registered with provenance.
4. Rendered screenshots or PDF as presentation evidence only.

PBIX and PBIT files are not required. Claude should normally consume sanitised TMDL, PBIR, JSON, CSV and rendered evidence rather than a PBIX file.

## Installation

### ChatGPT

Upload `skill.zip` through the Skills interface. The skill is explicit-invocation only: summon it with `$power-bi-model-reviewer`. It does not start on its own when a conversation mentions Power BI. To change that, set `policy.allow_implicit_invocation` to `true` in `agents/openai.yaml` and repackage.

### Claude

Add the `power-bi-model-reviewer` folder to the approved working directory or skill/plugin workflow used by your Claude environment. Follow `references/runtime-claude.md`.

## Development workflow

1. Create a feature branch.
2. Edit files inside `power-bi-model-reviewer/`.
3. Run the regression suite: `python3 power-bi-model-reviewer/tests/run_regression.py`. Every case must pass.
4. Validate the skill packaging (frontmatter is `name` and `description` only).
5. Rebuild `skill.zip` with `python build_skill_zip.py`. The package leaves out `tests/`: Claude's skill upload refuses paths more than ten folders deep, which a Power BI project fixture is, and refuses nested archives. An installed copy checks itself with `python3 scripts/self_check.py`.
6. Submit a pull request describing the change and test evidence.

Do not commit client Power BI extracts, screenshots, data, credentials or generated review outputs.

## Acknowledgement

The hidden-filter, bookmark and workspace-role checks follow ideas in Rien Scheerlinck's pbi-doc-generator (MIT). The implementation here is independent and shares no code with it.

## Status

Version 0.9.0. The pipeline passes its regression suite on synthetic fixtures. 0.8.0 and 0.9.0 carry the corrections from the first run on a real model; expect further real runs to surface TMDL constructs and report patterns the fixtures do not cover.

### Known limits in 0.9.0

- Unused objects are candidates, never instructions. References are read from measures, calculated columns, calculated tables, calculation items, role filters, the fields placed on visuals, filters and bookmark filters. They are not yet read from conditional formatting rules, dynamic titles, dynamic format strings, KPI definitions or detail rows expressions, so a measure used only in one of those is listed as unused. Fields offered only through a field parameter may not be counted, a visual reachable only through a bookmark is not traced, and perspectives are not read. Reports that were not supplied are invisible. Confirm before removing anything.
- Object-level security is not read. Row-level security is: where each filter sits, what it reaches through relationships, and which workspace roles bypass it.
- The capture tests do not record whose identity they ran under. A control total that passes for a workspace admin is not one a restricted reader can reproduce.
- In the handover guide, the source shown for a fact table can be a query the script reads for enrichment, not the query it starts from. Check it against the table's script in the code companion.
- Power Query functions and parameters can be counted as staging queries in the guide's overview. The code is all present; the labels are wrong.
- The detailed diagrams shorten long key names.
- Dataflow definitions are not read. Lineage stops where the model reads the dataflow.
- The rewritten capture tests and the equivalence tests have had little use against live models. Read the first results with care.
