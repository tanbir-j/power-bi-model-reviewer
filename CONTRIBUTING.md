# Contributing

Power BI Model Reviewer is a public, open-source project released under the [MIT License](LICENSE). You are welcome to use, modify, fork and redistribute the skill under the terms of that licence. Contributions are welcome and are licensed under the same terms.

The aim is to make the skill genuinely useful to the Power BI community. Feedback from real-world use is particularly valuable, including where the review fails, misses a problem, raises a false positive or produces an output that is difficult to act on.

## Feedback and bug reports

Open a GitHub issue to report a problem, suggest an improvement or describe a useful additional check. Where possible, include the skill version, AI environment, input format (for example PBIP, TMDL, PBIR or BIM), expected behaviour and actual behaviour. A small synthetic reproduction is particularly helpful, but you do not need to submit model files to provide feedback.

Do not post client data, confidential model definitions, credentials, tokens or unredacted review outputs in issues, pull requests or attachments. Use synthetic examples or appropriately sanitised material that you have permission to share. Follow [SECURITY.md](SECURITY.md) for security-related guidance. The MIT licence applies to the software, not to third-party or client material.

## Branching

- `main`: validated release-ready source
- `feature/<short-description>`: enhancements
- `fix/<short-description>`: corrections

## Pull request requirements

Include:

- purpose of the change;
- files changed;
- expected behaviour;
- evidence used for testing;
- confirmation that no secrets or client data are included;
- whether `skill.zip` was rebuilt (`python build_skill_zip.py`; do not zip the folder by hand, because the upload limits are checked there).

## Design principles

- Keep the core methodology platform-neutral.
- Keep GPT- and Claude-specific instructions in runtime adapters.
- Prefer deterministic extraction for inventories.
- Separate extracted facts from AI interpretation.
- State evidence limitations.
- Preserve model critique, falsification tests and domain benchmarking.
- Do not duplicate canonical reference models where exchange packs can be used.
