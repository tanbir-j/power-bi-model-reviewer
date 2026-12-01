# Fixtures and what they seed

## tests/fixtures/pbip (TMDL + PBIR, the flagship path)

A Finance project: FactGL (Import, SQL), FactBudget (DirectQuery, SharePoint Excel), DimDate (calculated, marked as date table, Calendar hierarchy), DimAccount, DimUser (hidden), BridgeSecurity (hidden), a Time Intelligence calculation group, an RLS role, two parameters and a shared staging expression, and a report with a Management Overview page, a hidden tooltip page, a theme and a bookmark. Shell files (`.pbip`, `.pbism`, `.platform`, `.gitignore`, `cache.abf`, `localSettings.json`, a PNG) are present so intake policy is exercised.

Seeded risks and the rule each must trigger:

| Seed | Rule |
|---|---|
| FactGL -> DimDate bidirectional | REL-001; REL-005 ambiguity DimAccount -> FactBudget |
| FactGL.PostingDateKey -> DimDate inactive, no USERELATIONSHIP | REL-003, REL-009 |
| BridgeSecurity <-> DimAccount many-to-many bidirectional | REL-001, REL-002 |
| BridgeSecurity <-> DimUser security filtering both directions | REL-008 |
| Total Amount Copy duplicates Total Amount | DAX-001, NAV-004 |
| Variance % uses IFERROR and the / operator | DAX-002, DAX-005 |
| Amount Band calculated column on FactGL | MOD-001, PERF-003 |
| PostingDateKey summarises by sum and is visible | MOD-004, MOD-005 |
| Import and DirectQuery mixed | PERF-001 |
| Table.Buffer in FactGL partition | PQ-001 |
| RemoveRowsWithErrors and a hard-coded date in GL Staging | GOV-004, GOV-006 |
| Table.Distinct on DimAccount | GOV-005 |
| pie chart, line axis starting at 500000, background and border, explicit red, overlapping visuals, missing alt text | REP-001, REP-002, REP-003, REP-006, REP-005, REP-007 |
| budgetTable bound to FactGL.Does Not Exist | REP-008 (tier 1) and one UNRESOLVED binding in the core |
| Variance %, Total Amount Copy, DimUser[Name], FactGL[JournalId], FactGL[Amount Band] unused; GL Staging consumed by nothing; tooltip page targeted by no bookmark | dead objects in handover.json |
| Only Total Amount has a description | trust ladder: 1 DEFINED, 7 UNDEFINED (RECONCILED with the capture pack's T-CTRL-01) |

Expected core: 7 tables, 25 columns, 7 relationships all RESOLVED, 8 measures, 1 calculated column, 1 calculated table, 1 calculation group with 3 items, 1 hierarchy with 2 levels, 1 role, 7 partitions, 9 queries, 3 sources, 2 pages, 6 visuals, 12 bindings (1 unresolved), 3 filters, 1 bookmark, 1 theme, 0 diagnostics. Shape TANGLED with 3 ambiguous pairs.

## tests/fixtures/capture (capture-pack CSVs)

INFO.VIEW-style headers. Adds ArchivedNotes (table, column, measure, relationship) that is not in the files, so the drift diagnostic and GOV-008 fire; supplies FactGL row count 2,450,000 and JournalId cardinality 2,450,000 (PERF-002); six test rows including T-REL-03-ORPHANS = FAIL (417 orphans) and a passed control total T-CTRL-01 for [Total Amount].

## tests/fixtures/synthetic-model.bim

TMSL model with the same shape, no report. Exercises the `tmsl` adapter end to end.

## tests/fixtures/legacy-report

Single-file `report.json` with a stringified visual `config`, a column chart with a truncated axis (REP-002 at high severity) and two bindings that stay unresolved because no model accompanies it.

## templates/requirements.example.json

Six client requirements extracted from a notional information strategy document, and two benchmarks. Against the fixture: Total spend YTD and Spend vs prior year match Amount YTD and Amount PY as candidates; Variance vs budget is an exact match and covered; Variance % is defined but not surfaced; Headcount is not feasible (no Employee dimension); Ledger control total is absent as a measure and annotated with the passed T-CTRL-01 when the capture pack is merged. Benchmark B-001 (Spend by supplier, web research) is unconfirmed, so it is classified but not firm and never a gap; the suite confirms it in a copy and checks that it then counts and that the target design proposes DimSupplier. Benchmark B-002 (Days payable outstanding) is out of scope and is listed, not classified.

## Variants built by the suite

- Families: a copy of the PBIP fixture with FactGL cloned as FactGL_B and three budget measures that differ only by an account name. MOD-008 and DAX-007 must each fire once, and the check report must then ask for a performance baseline.
- Change of ownership: the example requirements with a private equity context and four added requirements for the sponsor and the lender. Adjusted EBITDA and leverage must read as needing sourcing (cost postings, payroll, debt facility) although their dimensions exist; cost postings must rank first because it unlocks two requirements; with `required_data` removed, EBITDA must read as buildable, which is the trap the field closes.

## Silent risks

The PBIP fixture carries a second report filter (`rf2`, hidden, one hard-coded year), a bookmark (`bm2`, "FY24 board view") that restores that year and filters on `DimAccount[Region]`, which the model does not have, one report-level measure in `reportExtensions.json`, and one declared custom visual that no visual uses. Expected: REP-013 once; REP-014 twice (one observed stale, one candidate); MOD-009 once, as a question without the capture pack and as an observed count of 7 with it; GOV-009, GOV-010 and GOV-011 once each; PQ-004 not at all. Neither `2024` nor `EMEA` appears anywhere in the core's filter or bookmark records. Variants built by the suite cover a binding to the report-level measure, custom visuals in use, files on a drive and a share, and a locked filter in a legacy report.

## Visual focus

Against the PBIP fixture, with the example requirements: two sketches, the trend line first (cut axis, background, border, explicit red, no title) and the pie second. The table, the card and the slicer are not sketched, and the hidden tooltip page is left out. Proposed titles are "Amount YTD and Amount PY by Month" and "Total Amount by Account Name". Management Overview serves R-001, R-002 and R-004. The limit of three holds whatever `--limit` is given, and a model with no report returns `NO_REPORT`.

## Previous version (built by the suite)

The diff case derives a plausible earlier version of the PBIP fixture: single-direction date relationship, no Amount PY measure, Variance % named Variance Pct, trend axis at zero. The diff must report one added measure, one probable rename, one relationship change, one visual formatting change, ambiguous pairs 0 -> 3, and a rule delta of new REL-001, three REL-005 and REP-002 with REP-008 resolved, with the rename absorbed rather than shown as new and resolved DAX findings.

## Running

`python3 tests/run_regression.py` runs intake cases (policy exclusions, four secret shapes, symlink, zip, incomplete, empty, missing), the core assertions above, capture merge, test generation, maps including an unresolved-relationship case, rules with expected counts, the .bim and legacy fixtures, and validator positive and negative cases. 50 cases; all must pass before the scripts are used on a client file.
