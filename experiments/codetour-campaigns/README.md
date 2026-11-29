# CodeTour campaign evidence (2026-11-27)

This directory holds the runs, states and measurements of the CodeTour + TokenEconomizer
campaigns run in November 2026, moved here from the root of the CodeTour working tree when the
two projects were separated (see `maurice30120/codetour#356`). Those campaigns ran this
repository as a submodule of a CodeTour checkout, which is why their evidence was recorded
there rather than here.

The material is evidence, not regenerable output: the agent sessions, the injected Knowledge
blocks and the generated Tours it captured are what the campaign reports describe. That is why
`../../.gitignore` re-includes it against the general rules that drop `runs/`, `*.jsonl` and
figures.

| Path | Contents |
|---|---|
| `benchmark-20261127/` | the original arm benchmark: prompts, configs, per-slot evaluations, TE state and the Tours it produced |
| `benchmark-20261127-injection/` | the knowledge-injection benchmark (`startup`, `tools`, `both`), with `PROTOCOL.md` |
| `benchmark-20261127-reuse/` | the reuse experiment (`PROTOCOL.md`, `bench.py`, `tasks.json`) |
| `campaigns-20261127/` | the two live campaigns: `knowledge-pi-20261127/` (Pi, four memory settings) and `tours20-20261127/` (twenty Tours), with their drivers, homes, sessions and run records |

The reports those campaigns produced live in `docs/campagne-341/`, `docs/campagne-313/` and
`docs/campagne-pi-copilot-2026-11-25/`.

Paths recorded inside the runs are absolute (`/Users/dhuyet/Documents/POC/CodeTOUR+Economiser/...`)
and name the workspace those runs used, where this repository was a submodule of the CodeTour
checkout. Re-running a campaign needs those paths updated; reading the evidence does not.
