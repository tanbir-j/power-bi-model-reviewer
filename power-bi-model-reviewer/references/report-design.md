# Report design

## Two passes

1. REP rules on PBIR structure (`run_structural_checks.py`): visual types that are candidates for review, axes not at zero, background and border clutter, missing titles, overlap, explicit colours, alt text, unresolved bindings, visuals and slicers per page, theme contrast, small fonts. These are `OBSERVED` or `CANDIDATE` with the design principle cited.
2. Commentary by page type, written by the reviewer, anchored to visual ids and page ids so the client can find each remark.

## Page classification

Classify each page from its visuals, bindings and name, stating the basis (`INFERRED`):

| Type | Signals | Principles applied |
|---|---|---|
| operational / management / control / diagnostic | many measures, tables and matrices, slicers, drill, thresholds, refresh-sensitive | Few, *Information Dashboard Design*: single screen, no scrolling, scannable, exceptions salient, no decoration, sparklines and bullet graphs over gauges, consistent palette, alignment on a grid |
| executive / commentary | few visuals, cards, one message per page, narrative titles | Knaflic, *Storytelling with Data*: one takeaway per chart in the title, declutter, focus attention with one colour, annotate the point, order the pages as a story |
| reference / lookup | tables, search slicers | usability: sort, search, column width, row density |
| tooltip / drillthrough | hidden, small | consistency with the parent page; no independent messages |

Where a page mixes types, say which principle governs which region.

## What the commentary covers

- Message: does each visual have a title that states what the reader should conclude? (Knaflic) Titles are in evidence; the conclusion is not, so the remark is "no takeaway title", never "the chart is unclear".
- Encoding: is the chart type matched to the comparison? Part-to-whole in a pie, ranked comparison in a bar, change over time in a line, distribution in a histogram. (Few) The type is in evidence; the fitness is a judgement and the falsifier is a render.
- Scale: axis start, dual axes, log scales. (Tufte, Few) In evidence.
- Clutter: backgrounds, borders, gridlines, data labels on every point, legends where direct labelling would do. (Knaflic, Tufte's data-ink) In evidence as flags.
- Colour: theme palette size and contrast, explicit overrides, red used for non-alerts, colour as the only encoding. (Knaflic, WCAG) Partly in evidence.
- Layout: alignment, overlap, reading order, density per page. Position rectangles are in evidence; visual weight is not.
- Interaction: slicer count, cross-filter defaults (`drillFilterOtherVisuals`), bookmarks, drillthrough wiring, hidden pages reached by nothing.
- Accessibility: alt text, tab order, font floors, contrast. (WCAG 2.1, Microsoft accessibility guidance)

## What it does not do

No redesign. No mock-ups. No "I would put the card here". The output is a commentary the builder can act on, with the principle named so the client can weigh it, and a falsifier ("supply a render of this page") wherever the judgement needs the picture. Renders, when supplied, upgrade the relevant remarks from `INFERRED` to `OBSERVED` and are cited by file.

## Report inventory

Always produced: pages (visible and hidden, type, size), visuals per page with type and bindings, filters at each level, slicers, bookmarks, drillthrough and tooltip pages where detectable, theme, unresolved bindings. The inventory is `OBSERVED`; the commentary is `INFERRED` unless a render says otherwise.
