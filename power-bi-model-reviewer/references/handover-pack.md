# Handover pack (understand job)

## Purpose

Answer the inheritor's four questions with evidence: what is this, what can I trust, what breaks if I change it, what is missing. `scripts/derive_handover.py` produces the derivable parts (`handover.json`, `handover.md`); the reviewer writes the narrative and glossary meanings and carries the caveats into every claim.

## Handover guide

The derivations below feed two documents. The handover guide (`references/handover-guide.md`) is the one a person reads: a page with diagrams that explains how the model works. The Markdown report is the evidence pack behind it.

## Executive assessment

The report opens with one page for the person who signs off the numbers. The renderer derives it; the reviewer adds two or three sentences of judgement and confirms the proposed disposition.

- Proposed disposition for the model as a whole: `Remodel` where relationships are carrying business logic (fact-to-fact joins, ambiguous filter paths, parallel tables per source system, a tangled shape), `Refine` where the structure is sound and correctness candidates sit within it, `Retain` where none was raised, `Investigate` where the pack is incomplete. It never proposes a rebuild on its own authority.
- Keep: what the evidence shows is working. Bindings that resolve, requirements already served, measures reconciled.
- Fix first: the three leading correctness items, stated as candidates until tested.
- Cannot yet say: the Passport elements that are untested or lack evidence, and what would close them.
- Missing for the decisions: what can be built now, which missing sources unlock the most, and how many benchmarks are questions for the client.
- Next step on each ladder.

Nothing on the page is new information. Every line points at a section below it, which is what lets a finance director read one page and a developer check it.

## Narrative

One page in plain English: what the model is for, what each fact table records and at what grain (state the basis: `OBSERVED` from a description, `INFERRED` from columns and names), which dimensions are conformed, how time works (date table, roles, fiscal calendar), how security works, where the data comes from and how it is refreshed, and what the supplied report shows. Lead with the statement, follow with the evidence reference.

## Glossary

One row per visible measure: name, table, folder, format, the description if present, a derived meaning where the expression matches a recognisable pattern (`Sum of FactGL[Amount]`, `[Total Amount] year to date`, `[A] less [B]`), a plain-English meaning the reviewer writes, and an owner. Every meaning is `INFERRED` until a named owner confirms it; the pack says so on every row rather than in a footnote. Measures with no derivable meaning and no description are the first questions for the owner.

## Trust ladder

Per measure, from evidence only:

| Rung | Evidence required |
|---|---|
| `UNDEFINED` | no description |
| `DEFINED` | a description exists |
| `TESTED` | a capture-pack test references the measure (orphan checks on its base table count once the reviewer links them) |
| `RECONCILED` | a control-total test (`T-CTRL-*`) for the measure passed against a stated comparator |
| `OWNED` | a supplied requirement names an accountable role (or a named owner) for the measure |

The ladder is the honest answer to "what can I trust": most models arrive with everything on the bottom two rungs. The backlog is the plan for moving the material measures up.

## Dead objects

Measures bound to no visual and referenced by no expression; columns in no relationship, hierarchy, sort-by, expression, filter or visual; tables with none of those; hierarchies bound nowhere; shared expressions nothing consumes; hidden pages no bookmark targets. Every entry carries the report-coverage caveat: usage is judged against the supplied reports only. Thin reports, Excel connections, composite models and Analyze-in-Excel users are not in evidence, so "unused" means "unused in what was supplied", and the recommendation is to confirm with the workspace's lineage view before retiring anything. With no report supplied, the list is limited to objects unreferenced within the model and says so. Retirement is in two steps: hide the object, leave it for a full reporting cycle so that anything outside the evidence has time to break and be noticed, then remove it. The skill recommends the sequence and does not generate a script for it.

## What changed since last time

`diff_evidence_cores.py` leads with the changes that alter numbers or break reports, in this order: a measure or calculated column whose definition changed under the same name; a security role added, removed or changed; a hidden or locked filter added or changed; an object removed while a visual or measure used it; a relationship added, removed or changed; a column's data type changed; an object renamed while in use. The first leads because nothing breaks and nothing warns. A changed expression is not proof of a changed number, so the diff says the definition changed and that numerical equivalence is `NOT_ESTABLISHED`. It writes `equivalence-tests.dax`: each previous definition restated as a query-scoped measure and compared with the current one, at the grand total and across up to three columns the measure is shown against. The client runs it in the current model and returns counts as `tests.csv`. A PASS covers the contexts tested, not every context. Reach is followed through dependent measures at any depth and through report-level measures that name the object; calculation items, calculated columns, thin reports, Excel and composite models are not followed, and the output says so. A hidden or locked filter is reported when it is added, removed, points at a different field, or changes value. A change of value is detected from a fingerprint, so one year replaced by another is seen although neither is kept. An object removed with no known use is counted and not listed as breaking, with the usual caveat about consumers outside the evidence.

## Change impact

Per object: what references it directly (DAX, relationships, sort-by, hierarchies, RLS, bindings, filters) and, for measures and the columns they use, the transitive set of dependent measures. Two blast-radius numbers: rename and remove. The table sorted by remove radius is the answer to "what breaks if I change it" and the input to the rename map. Same caveat: a lower bound from the supplied evidence.

## Coverage matrix and gap register

From `benchmark-and-coverage.md`: per KPI, `COVERED`, `DEFINED_NOT_SURFACED`, `ABSENT` or `NOT_FEASIBLE`, with client requirements and benchmarks kept as separate records. The gap register is the `ABSENT` and `NOT_FEASIBLE` rows among requirements and client-confirmed benchmarks, plus the trust-ladder shortfalls, each with what would close it. Unconfirmed benchmarks the model lacks are listed as questions, not gaps.

## Backlog

Sequence: Stabilise (tier 1 findings, broken bindings, drift), Standardise (descriptions, folders, naming, tests and control totals), Enhance (next rung on each ladder), Extend (gap register). Each item cites its finding or gap id. No dates unless the client supplies capacity.

## Passport

The Model Health Passport (SKILL.md) closes the pack: condition status per element with evidence refs, model identity and hash, adapter and ruleset versions, and the previous passport reference for the delta.
