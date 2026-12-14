# TokenEconomizer

A plugin for Claude Code, Codex, the Copilot CLI and Pi (experimentally opencode, Cursor, Grok Build,
Hermes Agent, the Antigravity CLI and Factory Droid) that reads finished sessions and changes what
later sessions in the same repository pay for: micro-skills, tool pruning, and a loop guard.
See `README.md` for the overview and the method, `docs/PLUGIN.md` for the design and the verified
agent behavior, and `docs/ARCHITECTURE.md` for how the package fits together.

## Layout
- `tokeneconomizer/` — the one Python package (Tree-sitter supports Code Memory symbol proofs)
  - `microskills/` — learn repository facts from finished sessions; render the injected block
  - `toolprune/` — unused-tool evidence and the deny-list proposal; Codex capability packages
  - `loopguard/` — the per-call failure-loop guard and its per-repository envelope
  - `code_memory/` — Code Memory (experimental, off by default): what sessions verifiably read,
    the evidence-backed entries proposed from it, and the injection of Relevant Code Memory
    after a tool call names a covered file or symbol (symbol or file contracts)
  - `trace/` — each agent's session-log format (Claude Code, Codex, Copilot CLI, Pi, opencode,
    Cursor, Grok Build, Hermes Agent, Antigravity CLI, Factory Droid)
  - `plugin/` — the runtime: hook dispatch, per-repository state, settings, the `te` CLI
  - `config.py`, `ledger.py`, `pricing.py`, `domain.py`, `stage.py` — shared by all the
    mechanisms
- `plugin/` — the installable plugin directory: manifests per agent, hook files, launchers
  (`scripts/te`, `scripts/te-hook`), slash commands (`slash-commands/`, named in the Claude Code
  and Copilot manifests, since Codex would turn a `commands/` folder into duplicate skills), Codex
  skills (`codex-skills/`, Codex having no plugin slash commands), the Pi extension, the opencode
  plugin (`opencode/`, one file whose default export serves 1.x via `server` and 2.x via
  `setup`), the Hermes plugin, and the Droid manifest (`plugin/.factory-plugin/`, with
  `plugin/hooks/droid-hooks.json`); `lib/` links the package
- `experiments/` — benchmark-only: `te_bench/` (adapters, arms, facade, benchmark-only
  controllers), `te_harness/` (Docker runners), `scripts/`, `workloads/`, its own `tests/`;
  its `README.md` is the run book
- `package.json` — the repository as a Pi package (`pi install git:github.com/…`); it names
  the same extension as `plugin/package.json`, which a test pins
- `scripts/build_plugin.py` — a self-contained plugin bundle for marketplace installs
- `tests/` — offline tests for the package and the plugin

## Conventions
- The mechanisms (`microskills`, `toolprune`, `loopguard`, `code_memory`, `trace`) never import
  `tokeneconomizer.plugin`, and nothing under `tokeneconomizer/` imports `experiments/`; both
  are pinned by `tests/test_plugin_package.py`.
- Python >= 3.10; standard library only except the Tree-sitter dependencies used for Code Memory symbol proofs; proof falls back to file-level when the parser is unavailable. A hook must start fast and fail open: any exception in
  a hook becomes `{}` and a line in `~/.tokeneconomizer/errors.log`.
- On-disk state names (`injection.json`, `untool.json`, `envelope.json`, event kinds) are a
  compatibility surface; renaming them strands what users have learned. Code Memory is the one
  exception, because spec #189 chose the break: its state directories (`code_memory_state/`,
  `code_memory_captures/`), its ledger keys (`code_memory_*`) and its delivery event type
  (`code_memory`) carry no alias and no migration. The old names are retired, the old files stay
  on disk untouched, and nothing reads them: a new stock starts empty.
- Settings keep their earlier names as aliases (`inject`, `untool`, `spiral`, ...; see
  `tokeneconomizer/plugin/config.py`); write new code against the current names. Code Memory's
  settings are the exception for the same reason: `code_memory`, `code_memory_max_cards`,
  `code_memory_max_tokens` and their `TE_CODE_MEMORY*` variables replaced the old names outright,
  so an old file's key is reported as unknown and turns nothing on.
- No run outputs in the repository: transcripts, rows, streams, figures rendered from runs and
  tables derived from them stay out of git (`.gitignore`). The exception list is exhaustive and
  has four entries: the paper's headline results, the run outputs of `docs/benchmark/refusals-113/`
  and `experiments/tests/fixtures/` named below, the qualification pair named below, and the
  preflight pair named below. The first is the paper's
  headline results in `README.md` (the line under the badges, the Results section, and the
  teaser's closing results, which read `docs/assets/results_overview.py`'s `ROWS`; that script
  also draws `results_overview.*`, which the README no longer shows): quoted from the paper's
  Table 1 and attributed to it. Change them only with the paper, and redraw both figures with
  `python docs/assets/results_overview.py` and `python docs/assets/teaser.py --plex FONTS`
  (its docstring says where to get IBM Plex). The teaser's middle act is a schematic with
  made-up sessions and no numbers. The only other exception is
  `experiments/tests/fixtures/vibe-20261206-rows.jsonl`: the 42 `row.json` files and the two
  stream files of the December 6 2026 Vibe replay, recorded from commit `3068d6e` (outside this
  branch's lineage), frozen as the evidence the report tests reconcile against. It is committed
  rather than regenerated because those tests pin the figures that campaign published
  (`0.477627`/`0.485642 USD`): re-running it would cost a paid campaign and move the very
  numbers it exists to check. `.gitignore` re-includes three RUN OUTPUTS by name: that fixture
  and the two `docs/benchmark/refusals-113/` streams, each with its reason beside the `!` line
  (its other `!` lines are asset wildcards and `.env.example`, not run outputs). They are run
  outputs the maintainer asked for: the refusals pair lives in its own `docs/benchmark/` package
  with a README that says why it is in the tree and how to revert (delete the directory), and the
  fixture's provenance is in the README beside it.
- The third exception is `docs/benchmark/qualification-159/qualification-run.json` and its
  `report.json` — the one committed **qualification** pair, never a row, a transcript or a stream.
  It is committed because #159's answer is a refusal whose content IS the data: the task ids the
  preflight found absent, the 72 cells and 3 324 task-cells that were therefore not attempted, and
  the figures published as `measured: false` with the producer each one lacks. Quoting that in
  prose would be a summary nobody can check. Both files are generated, byte-stable and regenerable:
  the [page beside them](docs/benchmark/qualification-159/README.md) carries the two commands, and
  `experiments/tests/test_qualification_report.py` re-derives `report.json` from the committed
  `qualification-run.json` and asserts the bytes are identical. Editing them by hand is the same
  error as editing a generated table; delete the directory to revert the exception, and nothing
  outside it reads them.
- The fourth exception is `docs/benchmark/xarray-window-174/selection.json` and its
  `preflight.json` — the frozen window and the free preflight of spec #174's short series, never a
  row, a transcript or a stream (nothing ran: every task is `pending`, `spent` is 0). It is
  committed because the maintainer approves the paid series from that package, and a window nobody
  can check byte for byte is a window a reader has to trust. The two documents are not the same kind
  of thing, and the package says which is which: `selection.json` is a **regeneration target** —
  generated from the frozen manifest alone, timestamp-free, and
  `experiments/tests/test_xarray_window_preflight.py` re-derives it and asserts the bytes are
  identical — while `preflight.json` is a **dated record of one host**, because it embeds the Docker
  version the probe asked, which of the ten task images that host holds, and the roots the
  preflight wrote under; what is pinned about it is its window, its structure and its figures, never
  its bytes on another host. Editing either by hand is the same error as editing a generated table;
  delete the directory to revert the exception, and nothing outside it reads them.
- `docs/benchmark/vibe-20261206/manifest.json` is a documented exception of a different kind,
  and the only run-derived artifact this repository versions as **references and derived tables
  instead of content**. For each run's 42 rows and its attempts it records a relative path, a
  `sha256` and a byte count, and the counters and tables a reader needs to check a figure
  without the tree: `verdicts`, `usage`, `cost`, `tokens`, the mechanism `ledger` and the paid
  proposer ticks, and each export's own accounting. Never a transcript, a prompt or a model
  reply. It exists because those traces are gitignored by design and a reader still has to be
  able to verify which one belongs to which line, and what it cost (#129). Nothing is
  re-included for it -- `*.json` was never excluded, and a `!` line would suggest otherwise --
  which is why it is not one of the four above. Regenerate it with
  `experiments/scripts/manifest_vibe_corpus.py` (the only writer, timestamp-free so the
  committed file stays byte-identical), and read `docs/benchmark/vibe-20261206/README.md` before
  changing its schema. The runs it describes are historical smoke/diagnostic runs on
  `calculator`, explicitly not representative of Code Memory's value (#136).
  The companion `docs/benchmark/vibe-20261206-reconciliation.md` report and the directory's
  README may quote these attested counters and tables, with their provenance and limitations.
- The plugin's own text (`plugin/`, its manifests, slash commands and skills, and what the
  hooks print) makes no claims of effect.
- Tests: `python -m pytest tests experiments/tests`. A change to what the plugin learns or
  decides should be checked against recorded sessions, not only the unit tests.
- Every model-backed test goes through the agent's own CLI on a provider you control
  (OpenRouter in development); never hard-code a key.
