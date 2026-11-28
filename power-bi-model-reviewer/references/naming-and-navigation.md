# Naming and navigation

## Principle

Detect the convention in use and test consistency against it. Do not impose a house style: a model whose tables are all `DimX`/`FactX` and one whose tables are all `Customer`/`Sales` are both consistent. `scripts/derive_handover.py` writes the detected conventions and a rename map to `handover.json`; NAV rules report the inconsistencies as `OBSERVED` or `CANDIDATE`.

## Naming problem or conformance problem

Two similarly named dimensions (`DimCustomer` and `Customer Dim`, `Date` and `DimDate2`) are usually not a naming problem. They are an unconformed dimension: two tables with overlapping grain feeding different facts. The disposition is remodel (one conformed dimension, one key) and the finding belongs to REL/MOD, not NAV. Test before proposing a rename: if the two tables share a key column and both sit on the one side of relationships to different facts, treat it as conformance.

Two similarly named measures (`Total Amount` and `Total Amount Copy`, `Revenue` and `Revenue 2`) are a definition problem: an unresolved canonical measure. The rename map lists them for retirement or for a name that states the difference; DAX-001 and NAV-004 carry the finding.

## Rename map

Each entry has the current name, a proposed name (or none, meaning retire or hide), the rationale in terms of the detected convention, and the blast radius: the count of DAX references, relationships, sort-by settings, hierarchies, RLS filters, visual bindings and filters that would break or need updating. Renaming a measure bound in twenty visuals across three reports is a project; renaming a hidden key column is a keystroke. The map makes the difference visible before anyone commits.

Where the problem is discoverability rather than correctness, prefer the cheaper fixes in this order:

1. A description on the object (shows as a tooltip in the field list; no downstream breakage).
2. A display folder for measures and columns (no downstream breakage).
3. Hiding technical columns (keys, ids, ordinals, sort columns) that users should never pick.
4. A rename, with the blast radius stated and the report bindings listed.

Power BI does propagate simple renames to visuals within the same PBIX or PBIP, but not to thin reports, Excel connections, composite models or DAX in other models; the blast radius from the supplied evidence is therefore a lower bound and the caveat in `handover.json` must be carried into the finding.

## Navigation

Beyond names: hidden versus visible tables, display folders, sort-by columns on period names, format strings, key columns hidden, hierarchies that match how users drill, and a field list a new user can read without the builder. NAV-002 and NAV-003 report folder inconsistency and visible technical columns; MOD-007 reports period-name columns without a sort column.

## What the reviewer writes

A short assessment: the convention detected, whether it is consistent, the two or three renames that would change a user's experience, and the rest of the map as an appendix. Not a lecture on naming standards.
