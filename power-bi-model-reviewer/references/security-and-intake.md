# Security and intake

## Purpose

Create a local security boundary before any Power BI artefact is sent to an AI host. The output is a sanitised, versioned review pack plus an intake manifest that distinguishes examined files from files excluded by policy and files that could not be examined. The script is `scripts/prepare_review_pack.py`; it runs on the user's machine and never modifies the source.

## Posture

- `own-model`: the secret scan is mandatory; the organisational-approval attestation is not required.
- `client-engagement`: both attestations in SKILL.md are required before any artefact is read.

Intake is a client-side step. When raw artefacts arrive without a manifest, run the script host-side as verification and, if it returns `BLOCKED` on a suspected secret, tell the user that the value has already reached the host and must be rotated rather than merely removed from the files. Do not auto-redact and continue.

## Hard rules

- Never treat `not scanned` as `clean`; a file that was not examined is `UNEXAMINED` and the pack is `INCOMPLETE`.
- Never print a suspected credential value. The manifest carries a redacted preview and a line number only.
- Never follow a symlink; a symlink anywhere in the input makes the pack `BLOCKED`.
- Bound archive recursion, file count and extracted size; reject archive paths that escape the root.
- Never mutate the original artefacts.
- Never copy a filter value, a file path or a principal's name into the evidence core's derived fields, a rule result or a finding. Report filters and bookmarks keep the count and kind of their values; file sources are described as a drive-letter path or a network share; workspace access is counts by role and type. The locator says where the client can read the detail. Power Query text is kept as supplied, so a path remains in the query expression and nowhere else; the diff reports that a query changed by length and hash and does not reprint it. A regression case runs the whole pipeline on a model seeded with a path, filter values and a named access list, and fails if any of them appears in any generated file.

## Where the client's code may appear

The review reads DAX, M and role filters in order to review them, but it reproduces them in one place only: the code companion (`code/`), which `build_handover_guide.py` writes for the client as a copy of their own code. Two generated files also carry DAX because the client runs or builds from them: `equivalence-tests.dax` on a repeat review, which holds the previous definition of each changed measure, and the TMDL stubs of a target design. Handle them as part of the code companion. Reports, maps, findings, rule results, the handover guide and the lists in `data/` name objects and cite files. They do not carry addresses, parameter values, filter values or filter text. A source is named by its connector and the kind of argument ("parameter ServerName", "a fixed address written in the query"). The reviewer does not paste the contents of `code/` into the chat. The folder is delivered to the client with the same care as the Power BI project, and is never committed to a repository that is not theirs.

## File statuses

| Status | Meaning | Effect on the pack |
|---|---|---|
| `EXAMINED` | text decoded (UTF-8, UTF-8 BOM, UTF-16, or text-like cp1252) and scanned, nothing suspected | copied to `sanitised/` |
| `EXCLUDED_BY_POLICY` | a known shell, local-settings, cache, binary or asset file | not copied; does not block |
| `UNEXAMINED` | unsupported type, or binary content under a text extension | pack is `INCOMPLETE` until resolved |
| `BLOCKED` | suspected secret or unsafe path | pack is `BLOCKED` |

Policy exclusions exist so that a standard PBIP folder reaches `READY` without the operator hand-deleting files: `.pbip`, `.pbism`, `.platform`, `.gitignore`, `.pbi/cache.abf`, `.pbi/localSettings.json`, `.pbi/editorSettings.json`, `unappliedChanges.json`, images, fonts, PDFs, and binary `.pbix`/`.pbit`/`.abf`. Each exclusion records its reason. `unappliedChanges.json` is excluded because it describes Power Query changes not part of the applied model; review it separately only with explicit approval. A `.pbix` is excluded, not blocked, so a folder that happens to contain one still yields a review of its text definitions; the binary itself never leaves the machine.

## Pack statuses

- `READY`: every file was examined or excluded by policy, nothing suspected, no unresolved problem.
- `BLOCKED`: a suspected secret or unsafe path exists.
- `INCOMPLETE`: one or more files could not be examined, or nothing examinable was found.
- `ERROR`: the intake process itself failed.

Only `READY` permits analysis. `build_evidence_core.py` refuses any other status.

## Manifest

`manifest.json` records the script version, the hash of the secret-pattern set, per-file status, reason, encoding, byte size and SHA-256, the Gitleaks status if it ran, and `inputs_sha256` over all file hashes. The evidence core embeds `inputs_sha256`, and the validator rejects a core built from a different intake than the manifest presented with it.

## Secret detection

Built-in patterns cover private-key blocks, bearer tokens, credential-shaped assignments and JSON properties (including backslash-escaped quotes inside `.bim` annotation strings), connection-string passwords, GitHub and AWS key shapes, Azure SAS signatures and JWTs. A parameter whose name is Password and whose value is a placeholder still blocks: a parameter holding a credential is exactly what must not be uploaded.

Gitleaks is used in addition when installed (`gitleaks dir`, falling back to `detect --no-git`). Do not download or install a scanner during a client review; use a pinned, organisation-approved version. The built-in patterns are a safety net, not equivalent coverage to a maintained scanner, and the manifest says which ran.
