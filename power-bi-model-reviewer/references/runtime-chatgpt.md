# GPT runtime

Use the same prepared review pack, evidence core, rules and schemas as the Claude route.

- Invocation is explicit only. `agents/openai.yaml` sets `policy.allow_implicit_invocation: false`, so the skill stays out of the model's context until it is summoned by name with `$power-bi-model-reviewer`. It does not start because a conversation happens to mention Power BI. To let it trigger on its own, set the flag to `true`.

- Intake runs on the client's machine with `scripts/prepare_review_pack.py`; upload only the `READY` pack. If raw artefacts are uploaded instead, run the script in the sandbox as verification and apply the rotate-not-resubmit rule.
- Execute the bundled scripts only on the sanitised copy, in the order given in `runtime-claude.md`. All scripts are stdlib Python 3.10+; `jsonschema` is optional.
- Use web research only for benchmark content (`benchmark-and-coverage.md`) and platform-feature currency (`art-of-the-possible.md`), and stamp what was checked and when.
- Do not assume access to Power BI Service, XMLA endpoints, Fabric APIs, MCP servers or local desktop tools unless explicitly available; the capture pack exists so none is needed.
- If only raw TMDL is supplied and intake was not run, declare the reduced coverage and do not report the pack as scanned.
