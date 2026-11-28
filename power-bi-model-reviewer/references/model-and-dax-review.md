# Model and DAX review

## Model review

Assess dimensional design contextually. Structural checks create hypotheses; they do not determine disposition on their own.

### Relationships

Review:

- cardinality and key uniqueness assumptions;
- cross-filter direction;
- active/inactive state;
- many-to-many and bridge usage;
- fact-to-fact and dimension-to-dimension edges;
- ambiguous or multiple filter routes;
- RLS propagation implications;
- date-role design.

A bidirectional relationship is a candidate for review, not an automatic defect. A harmful ambiguity finding requires evidence of conflicting paths or documented engine behaviour relevant to the model.

### Grain

For each fact-like table, state the grain as `OBSERVED`, `DERIVED` or `INFERRED`. Test candidate business keys with row-level evidence only when supplied. Mixed-grain risk can be identified structurally but duplicate data cannot be claimed without data evidence.

### Temporal design

Review effective dating, snapshot facts, slowly changing dimensions, period-end logic and role-playing dates. Preserve valid inactive date relationships where they are the intended design.

### Additivity

Classify material measures as additive, semi-additive or non-additive where evidence supports it. Pay particular attention to balances, headcount, inventory, utilisation ratios and distinct counts.

## DAX review

For each material measure capture:

- business meaning: approved or proposed;
- expression;
- dependencies;
- filter-context behaviour;
- date role;
- blank/zero handling;
- total behaviour;
- unit and format;
- execution evidence if any;
- duplicated or conflicting definitions.

Review common risk areas:

- `CALCULATE` filter replacement versus addition;
- `FILTER` over unnecessarily wide tables;
- context transition;
- iterators at high cardinality;
- `ALL`, `REMOVEFILTERS`, `ALLSELECTED` semantics;
- `USERELATIONSHIP` and date-role intent;
- ratios and denominator context;
- distinct-count population definitions;
- semi-additive measures across time;
- total-row logic that differs from row logic;
- YTD/MTD logic and fiscal calendars;
- use of calculated columns where a measure or source transformation is more appropriate.

Static review may identify a risk. Numerical correctness requires an expected result and execution evidence.
