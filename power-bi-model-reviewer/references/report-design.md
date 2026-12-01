# Report design

## Two passes

1. REP rules on PBIR structure (`run_structural_checks.py`): visual types that are candidates for review, axes not at zero, background and border clutter, missing descriptive titles, overlap, explicit colours, alt text, unresolved bindings, visuals and slicers per page, theme contrast, small fonts. These are `OBSERVED` or `CANDIDATE` with the design principle cited.
2. Commentary by page type, written by the reviewer, anchored to visual ids and page ids so the client can find each remark.

## Page classification

Classify each page from its visuals, bindings and name, stating the basis (`INFERRED`):

| Type | Signals | Principles applied |
|---|---|---|
| operational / management / control / diagnostic | many measures, tables and matrices, slicers, drill, thresholds, refresh-sensitive | Few, *Information Dashboard Design*: single screen, no scrolling, scannable, exceptions salient, no decoration, sparklines and bullet graphs over gauges, consistent palette, alignment on a grid |
| executive / commentary | few visuals, cards, one message per page | Knaflic, *Storytelling with Data*: one subject per chart, declutter, focus attention with one colour, order the pages as a story. Her takeaway title is adapted for a live report: see Titles below |
| reference / lookup | tables, search slicers | usability: sort, search, column width, row density |
| tooltip / drillthrough | hidden, small | consistency with the parent page; no independent messages |

Where a page mixes types, say which principle governs which region.

## What the commentary covers

- Message: does each visual have a title that tells the reader what they are looking at? (Few) Titles are in evidence, so the remark is "no descriptive title", never "the chart is unclear".
- Encoding: is the chart type matched to the comparison? Part-to-whole in a pie, ranked comparison in a bar, change over time in a line, distribution in a histogram. (Few) The type is in evidence; the fitness is a judgement and the falsifier is a render.
- Scale: axis start, dual axes, log scales. (Tufte, Few) In evidence.
- Clutter: backgrounds, borders, gridlines, data labels on every point, legends where direct labelling would do. (Knaflic, Tufte's data-ink) In evidence as flags.
- Colour: theme palette size and contrast, explicit overrides, red used for non-alerts, colour as the only encoding. (Knaflic, WCAG) Partly in evidence.
- Layout: alignment, overlap, reading order, density per page. Position rectangles are in evidence; visual weight is not.
- Interaction: slicer count, cross-filter defaults (`drillFilterOtherVisuals`), bookmarks, drillthrough wiring, hidden pages reached by nothing.
- What the reader is not shown: see the section below.
- Accessibility: alt text, tab order, font floors, contrast. (WCAG 2.1, Microsoft accessibility guidance)

## Titles

A title in a live report says what the reader is looking at, not what the data says. It names the measure, the breakdown and, where they are fixed, the unit and period: "Recognised revenue by service line", with "£k, financial year to date" beneath it.

The reason is mechanical. A Power BI title is static text. The data under it changes on every refresh and every slicer selection, so a title that states a conclusion ("Advisory drove the growth") is wrong the first time someone picks another year. A title that carries the finding needs either a measure-driven title or generated commentary. Treat both as a later step in the art of the possible, never as a default, and never mark a report down for lacking them.

Knaflic's takeaway title still holds for anything static made from the report: a board pack, a slide, a written commentary. Say so when the client exports pages into one.

Proposed titles are built from the names of the bound fields. They are a starting point; the wording belongs to the owner.

## What the reader is not shown

Three things change what a number means without changing how the page looks. They are tier 1, ahead of every presentation rule.

- A filter that is hidden or locked in view mode and holds a hard-coded value (REP-013). The figures are restricted and the reader cannot see it, or can see it and cannot undo it. Many are deliberate: one entity, no test companies. The risk is a value that has gone stale, a fixed year above all. Ask whether the page says what it is restricted to.
- A bookmark that restores filters (REP-014). A bookmark saved with data state replaces the reader's selection with the one captured when it was made. A bookmark used only for navigation should have Data cleared. A bookmark that filters on a field the model no longer has is stale and is reported as observed.
- Security roles and workspace roles (MOD-009). Row-level security restricts Viewers only. Whoever holds Admin, Member or Contributor sees every row. The project files do not say who that is, so without `workspace_access.csv` this is a question; with it, the count is split into users, groups and service principals, because developers and deployment identities belong there and report readers do not.

The value of a filter is never copied into the evidence core, a rule result or a finding. It can be a customer, a cost centre or a person. The core keeps how many values, of what kind, under which operator, a short fingerprint of the condition, and the locator where the client can read them. The fingerprint lets a repeat review see that a value changed. It is a change detector and not protection: it is truncated, and someone holding the core could test guesses against it where the possible values are few.

## What each page is for

`build_visual_focus.py` lists, for every page, the stated requirements whose matched measure is bound on it, with their audience. This is the link between design and need: a tidy page that serves no stated requirement is a question for the owner ("which decision does this support?"), and a requirement that is covered on no page is already reported as `DEFINED_NOT_SURFACED`. It is `DERIVED` from coverage and bindings, and says nothing when no requirements were supplied. Candidate matches are marked as such.

## Focus sketches

Up to three visuals per report are sketched before and after, to show where attention pays back first. Three is a hard limit. The purpose is to point, not to do the work: the client redesigns later, with their own tools and prompts.

- Selection: visible pages only; visuals with report-rule candidates that can be drawn (chart type, axis start, background and border, title, explicit colour). The highest weight goes first, and one of each kind of problem is preferred so that three sketches teach three lessons. Tables, cards, slicers and combination charts are not sketched and stay in the rule results.
- Before: drawn from settings read out of the report definition. `OBSERVED` settings, schematic drawing.
- After: `PROPOSED`. A sorted bar for a part-to-whole chart, a zero baseline, no background or border, direct labels in place of a legend, one neutral colour with an accent kept for exceptions, and a descriptive title with a slot for unit and period.
- Shapes are placeholders. No client data is used and neither panel is a Power BI render. Each sketch says so on its face.
- Each change is listed with its principle and rule, and whether the sketch shows it. Alt text and overlap are listed and not drawn.

## What it does not do

No redesign beyond the three sketches. No page mock-ups. No "I would put the card here". The output is a commentary the builder can act on, with the principle named so the client can weigh it, and a falsifier ("supply a render of this page") wherever the judgement needs the picture. Renders, when supplied, upgrade the relevant remarks from `INFERRED` to `OBSERVED` and are cited by file.

## Report inventory

Always produced: pages (visible and hidden, type, size), visuals per page with type and bindings, filters at each level, slicers, bookmarks, drillthrough and tooltip pages where detectable, theme, unresolved bindings. The inventory is `OBSERVED`; the commentary is `INFERRED` unless a render says otherwise.
