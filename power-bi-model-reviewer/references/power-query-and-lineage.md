# Power Query and lineage

## Catalogue

For each query capture, where evidence permits:

- query name;
- load enabled/disabled;
- source connector and source object;
- referenced queries;
- parameters;
- merges/joins and join types;
- filters;
- grouping/aggregation;
- custom/calculated columns;
- type conversions;
- error handling;
- buffering/native query use;
- destination model table;
- dynamic or opaque logic requiring manual review.

## Lineage

Represent lineage edges with provenance and confidence. Distinguish:

- explicit query references;
- parsed source references;
- inferred source-field mappings;
- proposed target mappings.

Target trace:

`Decision -> Report visual -> Measure -> Model field -> Query -> Source field`

Leave unresolved links unresolved.

## Parsing

Prefer a syntax-aware Power Query parser in the local preparation utility. The portable reviewer may catalogue M text and simple references, but must mark reduced coverage when native parsing was not used.
