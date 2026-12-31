# Rules and tiers

Rules are declarative JSON in `rules/<FAMILY>.json`, run by `scripts/run_structural_checks.py`. Each rule carries an id, a handler, a default severity, a result type, an authority citation and an interpretation note. Tiers set the default severity ordering in the report and the sequence of the backlog; a rule may override its family's tier (REP-008, a broken binding, is tier 1 because it is a correctness fault that happens to live in the report).

| Tier | Meaning | Families | Examples |
|---|---|---|---|
| 1 Correctness | can produce wrong numbers or ambiguous filtering | REL, DAX, MOD | bidirectional relationship, ambiguous filter paths, IFERROR, summarised key column, unmarked date table |
| 2 Performance | static risk to refresh or query time | PERF, PQ | mixed storage modes, high-cardinality column, Table.Buffer, native query |
| 3 Maintainability and governance | will cost the next person time or trust | GOV, NAV | error-swallowing steps, de-duplicated dimension, literal server names, naming inconsistency |
| 4 Presentation | report design | REP | part-to-whole charts, truncated axes, overlap, explicit colours, alt text, contrast |

Two rules look for structure repeated where a dimension should carry it. MOD-008 finds tables that share most of their column names, which usually means one thing held once per source system. DAX-007 finds measures that share an expression and differ only by a hard-coded value, which means part of the organisation chart has been written into the measure list. Both are tier 3 candidates on their own; where the parallel tables are also joined to each other, the tier 1 relationship rules fire as well.

Three rules sit at tier 1 although they concern the report or the workspace, because they change what a number means: REP-013 (hidden or locked filter with a hard-coded value), REP-014 (bookmark that restores filters) and MOD-009 (security roles bypassed by workspace role). GOV-009 to GOV-011 cover definitions and components outside the model, and PQ-004 covers files read from a drive or a share.

Three rules read what calculated tables and roles depend on. MOD-010 finds a calculated table that no row filter is on or reaches, built from tables that are restricted: it is filled at refresh without the reader's role, so it shows every reader what the filters were meant to restrict. MOD-011 finds `TODAY()`, `NOW()` and their UTC forms in a calculated table, a calculated column or a role, where the result depends on the day of the refresh or the query. GOV-012 finds an object labelled deprecated, legacy or old that a measure, calculated table, calculated column or role still depends on.

Rules that read DAX read it with comments and string literals blanked out, so a slash in a comment is not a division and a name inside a string is not a reference. MOD-002 (no marked date table) fires only where the model uses time intelligence or joins on a date column.

## Result types

- `CANDIDATE`: needs contextual judgement. A bidirectional relationship, a many-to-many, an inactive relationship and a pie chart are all candidates: justified in some models, harmful in others.
- `OBSERVED`: a fact about the definition. A missing description, a duplicated expression, an unresolved binding.

No rule emits `PASS` or `FAIL`. Those require runtime evidence and are assigned in findings, not by the checker.

## Authority

Every rule cites where the guidance comes from: a Microsoft Learn page (given by path so it can be found when the URL moves), a Tabular Editor Best Practice Analyzer rule name, a PBI Inspector rule, a Kimball pattern, or a named design principle (Few, Knaflic, Tufte, WCAG). A builder should be able to look it up; a client should not be able to dismiss it as opinion. When a rule is disputed, the citation is the thing to argue with.

## Imported results

BPA, PBI Inspector, VPAX and MCP exports are registered in the core under `external_findings` with provenance and are not re-implemented. The reviewer reads them alongside the checker output; where an imported result and a rule overlap, the finding cites both.

## Adding a rule

Add the JSON entry with all fields, add a handler `h_<name>` in the checker returning `res(...)` records with object ids and evidence refs from the core, add the expected count to `tests/run_regression.py`, and run the suite. A rule that cannot cite an authority does not go in.
