# AGENTS.md — pointer file

**`CLAUDE.md` is the single authoritative spec for this project.** Read it first.

This file exists only because some agent tools look for an `AGENTS.md` by
convention. It intentionally does **not** duplicate the spec, to avoid the two
files drifting out of sync (an earlier copy here wrongly named the LLM provider
and contradicted `CLAUDE.md`). If anything here ever disagrees with `CLAUDE.md`,
`CLAUDE.md` wins.

## The few rules an agent must not get wrong
- **Numbers are deterministic (pandas only). LLMs/ML never compute a business
  number.** The ratio engine and the `packs/` detection layer contain no ML.
  (The `predictive/` layer is the one sanctioned exception — Phase-2 forecasts,
  kept separate and read-only; it never feeds the deterministic figures.)
- **Claude (`claude-sonnet-4-6`) is the only approved LLM provider**, for
  narrative/report prose only. No other provider without IT-Lead sign-off.
- **No autonomous external actions.** Every agent action (email/WhatsApp/PO)
  needs a human approval step.
- **No client data in commits, logs, or error messages. No PII in logs.**
- **Additive changes only** to validated code: keep the existing tests green and
  never change a number the manufacturing engine already produces.

For everything else — architecture, scope boundaries, sprint plan, dataset spec,
code standards — see `CLAUDE.md`.
