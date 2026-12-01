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
| workspace_access.template.csv (filled by hand) | workspace_access.csv | counts of principals by workspace role and type, so the review can say how many are exempt from row-level security. Counts of role assignments only, aggregated before upload. A file with names or addresses is not read |

The tests query is generated from the evidence core by `scripts/generate_capture_tests.py`, so it is specific to the model: one orphan-key check and one blank-key check per relationship, one uniqueness check per one-side key, one gap check per date table, and a control-total template to complete by hand. Run it as a second round after the metadata round and export as tests.csv.

Older Desktop builds without `INFO.VIEW.*` can supply the same information from DAX Studio (`SELECT * FROM $SYSTEM.TMSCHEMA_TABLES`, `TMSCHEMA_COLUMNS`, `TMSCHEMA_MEASURES`, `TMSCHEMA_RELATIONSHIPS`) saved under the same file names; the adapter normalises column headers and maps numeric cardinality and direction codes.
