# Art of the possible

## Principle

Trigger-led. A suggestion goes in the report only when something in the evidence core gives a reason for it, and the report names that trigger. A feature the evidence gives no reason for is vendor marketing, not review. `scripts/place_ladders.py` places the model on three ladders and lists the next rung on each; the reviewer edits, never pads.

## Three ladders

Placement is the highest contiguous rung whose evidence test passes, so a model with a calculation group but duplicate measures sits at D0: the base is not clean, whatever is built on it.

**Architecture**: A1 star or constellation with no ambiguous filter paths → A2 governed star (marked date table, hidden keys, described tables, parameterised sources, RLS where identity is present) → A3 refresh-engineered (incremental refresh or partitioning where facts are large) → A4 shared and certified (not determinable from artefacts; ask for the workspace lineage view).

**DAX**: D1 clean base measures (no duplicates, no IFERROR, no unresolved references, formatted) → D2 time intelligence on a marked date table → D3 variant logic centralised (calculation groups where there are many variants) → D4 documented and tested (descriptions on most measures; test or control-total evidence on some).

**Functional**: F1 variance to plan → F2 trend and prior period, bound to visuals → F3 exceptions and thresholds (measures that state what needs action) → F4 decision coverage (most supplied requirements covered).

## The next rung, not the summit

Each suggestion states: the trigger (rule id or evidence count), the prerequisite (licence, capacity, compatibility level, an owner), an effort band (S, M, L), what it enables, and its stability. Show the next rung. A model at A0 does not get a Direct Lake recommendation; it gets a single-direction star.

## Stable versus verify

Modelling and DAX patterns are stable and shipped here: single-direction stars, conformed dimensions, marked date tables, hidden keys, DIVIDE, calculation groups, incremental refresh, parameterised sources, RLS through a bridge, control totals. Platform features change: Direct Lake, Fabric git integration, deployment pipelines, semantic-model CI tooling, Copilot features. These are emitted with `stability: VERIFY` and must be checked by web search before they go in a report, with the date checked stamped on the line; with no web access, the line says "as of model knowledge" and the date of that knowledge.

## Performance claims

No percentage without measurement. "Incremental refresh will shorten refresh" is allowed; "by 70%" is not, unless before-and-after timings under comparable conditions are in evidence.

## Performance baseline

Where a rule gives reason to expect a remodel, the reports list what to time before anything changes: the visuals carrying the most measures on visible pages, the full refresh, and the model size. Timings are taken with Performance Analyzer or DAX Studio under the same filters and cache state, and brought in as external evidence. An improvement in query time is not the same as an improvement in page load; record them separately.

## Driver decomposition

Where the model holds the components of a headline measure (a volume, a rate, a mix), a bridge that separates them explains performance better than the headline does. Suggest it only when the components are in evidence, name the measures that supply them, and state the condition under which the arithmetic holds: the same population and the same periods on each side. A decomposition that needs data the model lacks is a sourcing item, not a suggestion.

## What the reviewer adds

Judgement about which next rung matters for this client's decisions, sequencing against the backlog, and any suggestion whose trigger is in the requirements source rather than the model (a decision the client states that the model cannot serve). Those are written with the requirement id as the trigger.
