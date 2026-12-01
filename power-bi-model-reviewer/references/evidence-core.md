# Evidence core

## Principle

Everything the reviewer says about a model is derived from one versioned `evidence-core.json`. Two outputs that reinterpret the same file will disagree; one core cannot. `scripts/build_evidence_core.py` builds it from a `READY` pack, optionally merged with a capture pack (`--capture`) and external tool exports (`--import tool=file`).

## Identity

The core carries `intake.inputs_sha256` from the manifest, and per model a name (from the `.SemanticModel` folder where present), compatibility level and `definition_sha256` over the definition files; per report a `definition_sha256` likewise. Two reviews of the same model can therefore be compared, and the Passport can report a delta.

## Record sections

`models`, `reports`, `adapters`, `diagnostics`, `sources`, `queries`, `tables`, `columns`, `relationships`, `hierarchies`, `measures`, `calculated_columns`, `calculated_tables`, `calculation_groups`, `roles`, `partitions`, `report_pages`, `report_visuals`, `report_bindings`, `report_filters`, `report_bookmarks`, `report_themes`, `runtime_evidence`, `external_findings`, `requirements`, `control_evidence`, `source_capabilities`, `filter_analysis`, `summary`. The schema is `schemas/evidence-core.schema.json`.

Every record has an `id` (stable hash of kind and qualified name), a `basis` and at least one `evidence` reference `{file, locator}` where the locator is a TMDL line, a JSON path, or a CSV row. Records that also appear in a capture pack gain a second evidence reference; that is how a file-derived fact becomes corroborated by the deployed model.

## Adapters and what they capture

- `tmdl`: tables, columns (data type, hidden, key, summarisation, sort-by, format, folder, category, description, source column, calculated expression, annotations), measures (multi-line expressions, folder, format, description), hierarchies with ordered levels, partitions with mode and source expression, relationships with endpoints, cardinality, direction, active state, security filtering, roles with table permissions, shared expressions and parameters, model annotations, cultures. `///` description comments are captured. Unparsed lines are kept as diagnostics rather than dropped; a file with any diagnostic is declared `PARTIAL`.
- `tmsl`: `.bim` including `dataSources`, `expressions`, calculated tables, calculation groups.
- `pbir`: pages (order, hidden, type, size), visuals (type, position, group, formatting summary: title, alt text, background, border, axis start and gridlines, labels, legend, explicit colours, font sizes, objects present), bindings from `queryState` projections (measure, column, hierarchy level, aggregation), report/page/visual filters (hidden and locked flags; the count, kinds, operators and a fingerprint of hard-coded values, never the values), bookmarks (whether data state is captured, and the filters restored, resolved against the model), report-level measures from `reportExtensions.json`, declared custom visuals, the registered theme. Legacy single-file `report.json` is parsed from its stringified `config` and declared `PARTIAL`.
- `m-text`: loose `.m`/`.pq` as `loose_query` records with `RAW_TEXT_ONLY` coverage.
- `capture-pack`: see `capture-pack.md`. Authoritative for semantic-model metadata, statistics and test results, and silent on Power Query and report structure; adds objects present in the deployed model but absent from the files and records that drift as a diagnostic (GOV-008 reads it).
- `external`: registered with tool name and file hash, `interpreted: false`. The reviewer reads the results; the core only records provenance.

## Derivations (all `DERIVED`)

- `sources`: connector calls found in M text (`Sql.Database`, `SharePoint.Files`, `Excel.Workbook`, and others), with the first argument classed as literal, parameter or nested call, and the queries that use each.
- `queries[].features`: `native_query`, `table_buffer`, `remove_errors`, `replace_errors`, `try_otherwise`, `table_distinct`, `hardcoded_date`, `custom_function`, `merge`, `group_by`, `type_change`, `filter_rows`, `added_custom_column`, `literal_server`. These feed PQ and GOV rules.
- `queries[].referenced_query_ids`: parameters and shared expressions a query uses.
- `measures[].measure_dependencies`, `column_dependencies`, `table_dependencies`, `unresolved_references`: from `[Measure]`, `Table[Column]` and bare table references. The same is done for calculated columns, calculation items and RLS filters.
- `tables[].type_hint` (`INFERRED`, from the name) and `tables[].role_by_topology` (`DERIVED`: fact, dimension, bridge, snowflake_or_mixed, isolated, calculation_group from which side of relationships the table sits on; many-to-many counted separately).
- `filter_analysis`: a directed filter-propagation graph over active resolved relationships (one side to many side, both ways for bidirectional). Reports directed cycles and table pairs joined by more than one active path. These are ambiguity candidates for REL-005, not defects: the engine may refuse or weight some paths.
- `report_bindings[].resolved_object_id` and `resolution`: bindings matched to measures, columns and hierarchies by entity and property; `UNRESOLVED` when the field is not in the model.

## Evidence basis

- `OBSERVED`: directly present in supplied evidence.
- `DERIVED`: computed deterministically from observed evidence.
- `INFERRED`: plausible interpretation that requires confirmation.
- `PROPOSED`: target-state or remediation design.
- `VALIDATED`: confirmed against an execution result, control source or named owner.

An inferred grain does not become observed because the table is called FactSales.

## Coverage

Every adapter record declares `coverage_status`: `FULL_BY_ADAPTER`, `PARTIAL`, `RAW_TEXT_ONLY`, `UNKNOWN`. `FULL_BY_ADAPTER` is complete for that adapter's documented scope, not proof that the supplied project was complete. The validator refuses a finding that claims a coverage stronger than the adapters that produced its evidence declared.
