# Handover guide (understand job)

## Purpose

The evidence pack answers "what did the review find". The handover guide answers "how does this model work", for whoever picks it up next: the reviewer taking a model on, or the person the reviewer is handing it to. It is the document a person reads first. The evidence pack sits behind it as the appendix.

`scripts/build_handover_guide.py <core> <checks> <dir> --handover <dir> [--passport <dir>] [--findings <file>] [--content <guide-content.json>] [--title <text>]` writes:

| File | What it is |
|---|---|
| `handover-guide.html` | The guide: one self-contained page with the diagrams inline. Opens in any browser, prints to PDF. |
| `guide-content.json` | The content of the guide, held once: derived facts plus the reviewer's text. |
| `diagrams/*.svg` | Each diagram as its own image, for a slide or a document. Each subject area also has a `-detail` variant that shows the key, the cardinality and the state of every relationship. |
| `data/*.csv` | The full lists: tables, columns, relationships, measures, calculated columns, dependencies, queries, visuals, where values are written into the code, glossary, trust ladder, unused objects, change impact, rename map. |
| `code/` | The code companion: the model's code as built, one file per object, `index.csv` and `technical-reference.html`. Left out with `--no-code`. |
| `handover-pack.zip` | Everything above in one file, with `--zip`. |

## What is derived and what is written

Derived from the evidence core, and rebuilt on every run: counts, the subject-area diagrams, the security view, source lineage, the order calculated tables are built in, report pages, change impact, the trust summary and open items.

Written by the reviewer, in `guide-content.json`:

| Key | What to write |
|---|---|
| `prose.purpose` | What the model is for, who reads its reports and which decisions they take from them. One paragraph. |
| `prose.judgement` | The two or three things the next owner most needs to know. |
| `prose.conventions` | How the numbers are built: sign convention, period and year-to-date logic, currency, what each headline measure includes and leaves out. |
| `prose.business_rules` | Rules held in the model that belong to the business: classifications, mappings, thresholds, hard-coded lists, and who owns each. |
| `prose.operating_notes` | How it is run: refresh schedule, what fails and how to tell, what to check after a release. |
| `tables.<name>.grain`, `.purpose` | The grain of a fact table and one line on what it records. |
| `subject_areas` | Regroup or retitle the diagrams. Set `"grouping": "REVIEWER"` on any area you change, or the next run derives it again. |
| `measure_notes.<measure>` | One line on a measure that many others read: what it includes, what it leaves out, what to test after changing it. The file lists those measures; add others by name. Shown in the technical reference. |

Run the script once, write the text, then run it again with `--content <dir>/guide-content.json`. An empty slot shows on the page as a dashed box saying what is still to be written, and is left out when the page is printed. Lines that start with `- ` become a list.

Write from the evidence. A purpose or a business rule read off names and expressions is `INFERRED`: say so in the sentence ("appears to", "from the measure names") until an owner confirms it. Do not paste data values, filter values, file paths or people's names into the text.

## The diagrams

One diagram per subject area, never the whole model on one page. Facts sit in the centre, the dimensions they share on either side, and tables reached through a bridge on the outside. A subject area is the facts that share at least half their dimensions, three facts at most. A line is marked only when it filters both ways or is many-to-many; a dashed line is an inactive relationship. A padlock means a row filter is on the table.

Grain is shown only where the table description states it or the reviewer has written it. The diagram does not guess a grain from the keys: a ledger table keyed by date and account is not one row per date and account.

## Security as built

The security view shows each role, the tables its row filters are on, the tables those filters reach through active relationships, and the tables nothing reaches. A filter travels from the one side of a relationship to the many side, and the other way only where the relationship applies the security filter in both directions. This is `DERIVED` from the definition: it says what the relationships allow. Viewing the report as a member of each role is the test.

A calculated table that no row filter reaches, built from tables that are restricted, is marked (MOD-010). It is filled at refresh without the reader's role, so every reader can list its rows.

## Three documents, kept apart

| Document | Question it answers | Reader |
|---|---|---|
| Handover guide (`handover-guide.html`) | How does this model work? | Finance, systems, whoever owns it next |
| Code companion and technical reference (`code/`) | What exactly is built? | The developer who maintains it |
| Review report (Markdown) | What did the review find, and what should change? | The solution owner |

What is built and what should change are different documents on purpose. A recommendation does not belong in the reference, and the reference should still be true if no recommendation is ever acted on.

## The code companion and its boundary

`code/` holds one file for each measure, calculated column, calculated table, calculation item, role filter, report-level measure and Power Query query. Each file is the expression as it stands in the model definition, under a short comment that names the object, where it was read from and a hash of its text. `index.csv` lists every object with its file and hash, so the next release can show which objects changed. `technical-reference.html` brings the same code together with the data dictionary, relationships, sources, security, tests and dependencies. All of it is written by `scripts/build_technical_reference.py`. Nothing is reconstructed, reformatted or summarised by the reviewer.

This folder is where the client's code is reproduced. Two generated files also carry DAX because the client runs or builds from them: `equivalence-tests.dax` on a repeat review, which holds the previous definition of each changed measure, and the TMDL stubs of a target design. Handle them as part of the code companion. It contains server names, site addresses, parameter values and any value or name written into a filter. Everything else, including the guide, the lists in `data/`, the diagrams, the Markdown reports, the maps, findings and rule results, names the object and points at the file. So:

- Do not paste the contents of `code/` into the chat, a finding or the guide text. Cite the file.
- The guide can be shared without `code/`. Use `--no-code` when the guide is going to people who would not be given the Power BI project.
- The code is copied from the evidence core, which exists only after the intake scan has found no secret. The script refuses a core whose intake is not `READY`.
- Section I of the reference and `data/hard-coded-values.csv` count the places where a classification, a threshold, a list or a date is written into the code. They are counts of places to read, not the values. Use them to write the business-rule register: name the rule, say where it lives, name its owner.

Where a source is a dataflow, the reference and the guide say that lineage stops at the dataflow boundary. A dataflow's queries are not part of a Power BI project; they need the dataflow's own export.

## Export

The page is HTML because it is the cheapest format to produce and to revise. To hand it over as Word or PDF, convert the finished page on request: the headings, tables and SVG diagrams carry across, and the diagrams are also available one by one in `diagrams/`. Convert once the text is settled, not on every revision.

## Long lists

`render_check_report.py` and `render_understand_report.py` show the first 25 rows of each long list (inventories, glossary, trust ladder, unused objects, visuals) and point at the CSV file for the rest. `--max-rows 0` prints everything.
