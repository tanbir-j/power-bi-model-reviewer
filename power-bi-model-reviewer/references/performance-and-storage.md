# Performance and storage review

Separate static risk from measured behaviour.

## Storage modes

Capture storage mode per table where available: Import, DirectQuery, Dual, Direct Lake, or other platform-specific mode. Review mode combinations and cross-source relationships in context.

## Static risks

Examples include:

- high-cardinality text columns in fact tables;
- unnecessary calculated columns/tables;
- wide imported tables;
- complex relationship paths;
- repeated expensive iterators;
- source transformations likely to break query folding;
- excessive visual query count where PBIR permits a structural count;
- refresh dependencies and non-folding operations.

These are `STATIC_RISK` until measured.

## Measured evidence

Prefer imported outputs from:

- DAX Studio;
- VPAX / VertiPaq Analyzer;
- Performance Analyzer;
- XMLA/DMV queries;
- refresh history;
- Fabric/Power BI monitoring evidence.

Record tool version, model version and test context where supplied. Do not state a percentage performance improvement without before/after measurement under comparable conditions.
