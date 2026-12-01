# Governance and quality smells

## Principle

Metadata carries governance and quality signal without carrying data. A Power Query step that removes error rows tells you the source produces errors and the model hides them; a Table.Distinct on a dimension tells you the source key is not unique; a hard-coded server name tells you the model cannot be promoted through environments. Each is a smell with a stated consequence. None is a data-defect claim: the reviewer has not seen the data and does not say the data is wrong.

The features that feed these smells are derived by `build_evidence_core.py` onto each query (`features`) and read by the GOV and PQ rules. The reviewer's job is disposition: which smells matter for this model's purpose, and what the falsifier is.

## Smells, consequences and falsifiers

| Smell | Where seen | Consequence | Falsifier |
|---|---|---|---|
| Error rows removed or replaced (`Table.RemoveRowsWithErrors`, `Table.ReplaceErrorValues`, `try ... otherwise`) | query features; GOV-004 | rows or values silently dropped; totals understate; the source problem is never fixed | count the error rows at source for the same period |
| De-duplication of a dimension (`Table.Distinct` on a key) | GOV-005 | the source key is not unique; whichever row survives is arbitrary; attributes may be wrong for some keys | one-side uniqueness test at source (capture-pack T-KEY) |
| Hard-coded date filter | GOV-006 | the window will not move; history silently truncates or grows | inspect the filter and compare to the stated reporting window |
| Literal server or database name | GOV-007 | cannot promote through dev/test/prod; infrastructure names in the definition | compare to the parameters list |
| IFERROR / ISERROR in DAX | DAX-002 | errors become blanks or zeros; a broken calculation looks like a quiet period | remove the guard in a test copy and look for errors |
| BLANK coalesced to zero (`+ 0`, `COALESCE(x, 0)`, `IF(ISBLANK(x), 0, x)`) | DAX-003 | sparse results become dense; averages and counts change; visuals slow | compare the visual with and without the coalescing |
| Magic numbers in DAX (rates, thresholds, dates) | contextual, reviewer-identified | assumptions nobody owns; silently stale | ask who owns the number and where it is documented |
| Unmarked date table, or auto date/time on | MOD-002, MOD-003 | time intelligence on a hidden generated calendar; fiscal calendars ignored | check the calendar used by each time-intelligence measure |
| User-identifying columns with no RLS | MOD-006 | identity data visible to every reader; may or may not be intended | confirm the audience and the workspace access model |
| Full refresh on a large fact (no incremental policy) | contextual from partitions | refresh time and capacity cost grow with history | partition count and refresh duration from the service |
| No descriptions, no folders, no format strings | GOV-001, GOV-002, GOV-003, NAV-002 | nobody can tell what a measure means without reading DAX | none needed; the fix is documentation |
| Deployed model differs from the files (capture pack shows objects the files lack) | GOV-008 | the files are not the source of truth; changes are being made in the service or in Desktop and not committed | compare `definition_sha256` with the deployed model on the next capture |
| Shared expression nothing consumes | dead objects in `handover.json` | abandoned staging logic; a future reader will assume it matters | search other models and dataflows for the name |
| Duplicate measures | DAX-001, NAV-004 | two definitions of one number; reports drift apart | confirm which is bound where (change impact) |

## Definitions that live outside the model

Three rules find numbers and components the model does not govern.

- GOV-009, a visual that aggregates a raw column. The number has no name, definition, format or owner, and stops working when a calculation group is added. Falsifier: the column is a true additive fact shown once and the client accepts that. Even then, a measure costs one line.
- GOV-010, a measure defined in the report. No other report, Excel user or reviewer of the model can see it, so the same KPI can exist twice with different definitions. Bindings to it resolve as `REPORT_MEASURE`, not as broken.
- GOV-011, custom visuals. An inventory, with the question the client must answer: is each one certified or approved under the tenant's policy, and still maintained?

## Governance posture, stated not scored

The report describes the model's governance posture in a paragraph, evidence by evidence: whether definitions are documented, whether the files are the source of truth, whether environments are parameterised, whether identity is protected, whether refresh is bounded. No score. The Passport carries condition statuses per element.

## Boundaries

- Never infer a data defect from a smell. "Error rows are removed" is observed; "the source has bad data" is a hypothesis with a falsifier.
- Never quote a count the evidence does not contain. If the capture pack ran the tests, cite the runtime evidence; otherwise the status is `NOT_RUN`.
- A smell in a query that feeds a table nobody uses (see dead objects) is lower priority than the same smell on the main fact; say which.
