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

## Files on a drive or a share

PQ-004 reports `File.Contents` or `Folder.Files` called with a literal path. A drive-letter path exists on one person's machine: refresh in the service fails without a gateway there, and the source leaves with the person. A network share is reported at a lower severity: it needs a gateway and a named owner. A parameterised path is not reported, because the files do not say where it points. The source record keeps the kind of path and a short hash, so two files stay distinct; the path itself is not repeated anywhere outside the query text, since it often carries a person's name.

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
