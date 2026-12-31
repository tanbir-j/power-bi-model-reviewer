# Capture pack

Queries the client runs against their own model, in DAX query view in Power BI Desktop (November 2024 release or later for the `INFO.VIEW.*` functions) or through an XMLA endpoint. Each query returns metadata or aggregate counts, never rows of business data. Export each result as CSV with the file name shown in the query header and put them in one folder; pass that folder to `build_evidence_core.py --capture <folder>`.

| Query | CSV | What it gives the review |
|---|---|---|
| 01_tables | tables.csv | table inventory, hidden flags, data categories, descriptions |
| 02_columns | columns.csv | column inventory with types, keys, summarisation, sort-by, format strings, display folders |
| 03_measures | measures.csv | every measure with its expression, format string, folder, description |
| 04_relationships | relationships.csv | endpoints, cardinality, direction, active state, security filtering |
| 05_partitions | partitions.csv | storage mode and source type per partition |
| 06 / 06b | roles.csv, table_permissions.csv | RLS roles and filter expressions |
| 07 | storage_tables.csv | row counts per table, cardinality per column (Import only) |
| 08 | storage_columns.csv | dictionary size and encoding per column |
| 09 | storage_segments.csv | used size per column (optional) |
| tests (generated) | tests.csv | orphan keys, duplicate keys, date gaps, control totals with PASS/FAIL |

The tests query is generated from the evidence core by `scripts/generate_capture_tests.py`, so it is specific to the model: one orphan-key check and one blank-key check per relationship, one uniqueness check per one-side key, one gap check per date table, and a control-total template to complete by hand. Run it as a second round after the metadata round and export as tests.csv.

The query is one evaluation that returns one row per test with `test_id`, `subject`, `kind`, `result`, `expected` and `status`. `kind` is `TEST` (the result must equal the expected value: PASS or FAIL), `REVIEW` (a non-zero result needs a person to read it, such as blank keys on a fact) or `INVENTORY` (a count recorded for the file, such as rows per table, with no pass or fail). Orphan checks compare distinct keys, so they do not scan the fact row by row. `--only <table>` limits the query to the tests that touch one table, for a model too large to test in one run.

Older Desktop builds without `INFO.VIEW.*` can supply the same information from DAX Studio (`SELECT * FROM $SYSTEM.TMSCHEMA_TABLES`, `TMSCHEMA_COLUMNS`, `TMSCHEMA_MEASURES`, `TMSCHEMA_RELATIONSHIPS`) saved under the same file names; the adapter normalises column headers and maps numeric cardinality and direction codes.

## Workspace access (optional)

Row-level security does not apply to workspace Admins, Members or Contributors, and workspace roles are not in any project file. `workspace_access.csv` closes that gap with three columns: `role`, `principal_type` (user, group, service_principal) and `count`. A template is in `scripts/capture-pack/`. The client fills it from the workspace's Manage access pane.

Counts only, aggregated before the file leaves the client. A file with any column beyond `role`, `principal_type`, `count` and `workspace` is not read: the adapter records a diagnostic and the reviewer deletes the copy. Discarding a name on arrival does not undo it having been sent.

The counts are role assignments, not people. A group is one assignment and can hold hundreds; a person can hold several. The review states the assignments and leaves the number of people unknown unless the client supplies it. The file must describe the workspace that hosts the semantic model, which the review cannot verify and asks the client to confirm.

## What it is preferred for, and what it does not replace

The capture pack is preferred for authoritative semantic-model metadata, cardinality, storage and executable tests. It needs nothing but Power BI Desktop, holds no credentials, works whatever format the model is kept in (PBIX, PBIP, deployed only), gives statistics the files cannot (row counts, cardinality, dictionary sizes), and turns `NOT_RUN` into `PASS` or `FAIL`. The client keeps control of what leaves their environment: every query returns metadata or aggregate counts, and they can read each one before running it.

It does not replace the definition files. PBIP, TMDL and PBIR remain preferred for definition-level lineage, Power Query analysis, and report structure and bindings, none of which the capture queries return. A review built from a capture pack alone covers the semantic model only: the Passport reports evidence coverage as a concern and report binding as insufficient evidence, and no adapter's `FULL_BY_ADAPTER` status extends beyond that adapter's scope.

## What the merge does

Objects in the capture pack that match a file-derived object by name gain a second evidence reference and any statistics. Objects present only in the capture pack are added with `OBSERVED` basis, and the difference is recorded as a diagnostic (rule GOV-008): the deployed model and the files differ, and the review covers the union and says so. Test rows become `runtime_evidence` records; a finding may cite one as its `runtime_evidence_ref`, which is the only way `PASS` or `FAIL` passes validation.

## Adapter tolerance

Headers are normalised (`[Name]`, `Table[Name]`, `NAME` all read as `name`), numeric cardinality and direction codes from the id-based INFO functions and DMVs are mapped to words, and `TableID` columns are resolved through `tables.csv`. Storage rows whose id starts with `H$` supply column cardinality; `R$` and `U$` rows are ignored.
