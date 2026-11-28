# Visualisation contract

Generate visualisations from `evidence-core.json`, never by independently re-reading and reinterpreting the raw artefacts.

## Required views where evidence exists

1. Model topology: facts, dimensions, bridges, helper tables and relationship metadata.
2. Filter propagation: direction, active state, many-to-many and candidate ambiguous routes.
3. Hierarchy trees: explicit, inferred and proposed shown as different types.
4. Date-role map: date dimensions and active/inactive role relationships.
5. Query lineage: source -> query -> model object.
6. DAX dependencies: measure -> measure/column dependencies where captured.
7. Report bindings: report visual -> measure/field.

## Rules

- Carry object IDs and evidence references into graph JSON.
- Label inferred edges as inferred.
- Label unresolved edges as unresolved.
- Do not draw an inferred hierarchy as implemented.
- Do not imply filter propagation through DAX-only logic as a physical relationship.
- Keep RLS propagation visually distinguishable from ordinary report filtering.
- Prefer editable Mermaid/Graphviz source plus a neutral graph JSON representation.

## Bus matrix and shape

`generate_maps.py` writes `bus-matrix.md` and `bus-matrix.json`: facts by dimensions with each cell listing the relationship kinds that join them (`active`, `inactive`, `/bidi`, `/m2m`, `via <bridge>`), dimensions marked conformed when shared by more than one fact, and a shape classification (`STAR`, `CONSTELLATION`, `SNOWFLAKE`, `FLAT`, `TANGLED`, `UNCLASSIFIED`) from table roles and the filter analysis. `TANGLED` means a fact-to-fact edge, a directed filter cycle, or a table pair with more than one active filter path. All of it is `DERIVED`; table roles come from topology, so a bus matrix of a model with unresolved relationships is partial and says so.

## Unresolved edges

Relationships and bindings whose endpoints are not in the core are drawn to a dashed placeholder node labelled `UNRESOLVED`, never dropped. A reader of the topology map must be able to see that the model reaches outside the supplied evidence.
