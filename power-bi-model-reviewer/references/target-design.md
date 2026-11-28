# Target design (separate commission, after understand)

## Gate

`target-design` never runs without `understand` having completed: the target is derived from evidenced gaps, the coverage matrix and the handover derivations, not from preference. It is a separate, explicit commission because it produces design, and design without the client's owners in the room is guesswork with a nicer file format.

## What is produced

`scripts/build_target_design.py <core> <handover-dir> <out-dir> --coverage <dir>` writes:

- `target-bus-matrix.md`: facts by conformed dimensions, every cell a single-direction many-to-one relationship. Bidirectional and many-to-many edges from the current model are replaced by a bridge with single-direction edges or a measure-level CROSSFILTER, and the replacement is noted per relationship.
- `conformed-dimensions.json`: current dimensions with their keys and the facts they serve, snowflaked ones marked for flattening, and proposed dimensions for every required dimension a client requirement or a client-confirmed benchmark needs and the model lacks, with the ids that need them. An unconfirmed benchmark never drives the design.
- `measure-catalogue.json`: every measure with a disposition: `RETAIN`, `RETIRE` (duplicate or variant), `RETIRE_OR_CONFIRM` (unused in evidence), `PROPOSED` (an absent supplied KPI), with a definition taken from a confirmed requirement match, the existing description, or the derived meaning, and an accountable role where the requirement names one.
- `tmdl-stubs/`: one table file per fact, dimension and bridge, and `relationships.tmdl`. Columns keep their names and types; keys are hidden with summarisation off; retained measures carry their expression and a description; proposed measures carry their stated definition and `BLANK()`; partition sources are `#table({}, {})` placeholders; every object carries `annotation PBI_ReviewerBasis = PROPOSED`. The stubs parse through the skill's own TMDL parser and open in Tabular Editor or a PBIP project.

## What is not produced

The job is named for what it does: it designs the target and stops. Implementation belongs to a developer or to an authoring tool working from this specification.

Deployment, migration scripts, source queries, report redesign, or a definition the owner has not confirmed. A proposed measure body is `BLANK()` precisely so nobody mistakes the stub for a build.

## Sequence into the backlog

The target-design items land in the Extend column of the backlog with the gap ids that justify them. Where the current model can be refined rather than rebuilt (a relationship direction, a hidden key), the finding's disposition is `refine` and it stays in Stabilise or Standardise; the `rebuild` disposition is reserved for grain, conformance and missing-dimension work.
