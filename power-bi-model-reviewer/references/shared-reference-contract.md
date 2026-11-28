# Shared reference contract

## Purpose

Let the reviewer compose with the operator's other assets (an information strategy diagnostic, a finance operations health check, a canonical model) without copying their content. The contract sits on small intermediate records the reviewer produces, not on what the client supplies: inputs stay flexible, the intermediate is fixed.

## Requirements record

`schemas/requirements.schema.json`; worked example `templates/requirements.example.json`; consumed by `scripts/match_coverage.py`. Source provenance (`SUPPLIED`, `WEB_RESEARCH`, `MODEL_KNOWLEDGE`), documents or searches with dates, scope, then rows of decision, question, KPI, definition, required grain and dimensions, cadence, threshold or action, accountable role (named owner optional; typical owner role on researched rows only), source tier, provenance, basis, locator. Any upstream tool that can emit this shape plugs in directly; any that cannot is read by the reviewer and extracted.

## Other records (shape only; adopted as the corresponding steps are built)

- **Canonical entity**: entity ID, version, definition, native grain, attributes, business keys, relationships, temporal policy, canonical/source mappings, owner, evidence references. Used by `target-design` to name conformed dimensions.
- **Measure definition**: measure ID, version, definition, population, calculation, grain, unit/currency/sign, recognition basis, calendar/date role, additivity, owner, control requirement, evidence references. The glossary row in the handover pack is a subset of this.
- **Control requirement**: control ID, population, comparator, timing, tolerance, test method, mandatory gate, accountable owner, evidence references. A capture-pack `T-CTRL` test is one executed instance.
- **Source capability**: capability ID, system, object, available fields, keys, grain, history, effective dates, freshness, extraction limits, owner, evidence references. A data lineage document usually supplies most of this in prose.

## Finding and target gap

Findings use `schemas/finding.schema.json`. Target gaps are the gap register rows in `benchmark-and-coverage.md`.

## Rule

The reviewer proposes changes to an upstream canonical definition with evidence and acceptance criteria; it never rewrites one.
