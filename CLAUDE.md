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
    after a tool call names a covered file or symbol (symbol or file contracts). Production
    code only: `testcode.is_test_path` is the one rule that drops test code from the digest
    and from delivery, with no option (#220)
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
- `integrations/` — optional, personal integrations that are **not** part of the package and are
  not a host: `rex/` is a read-only view of Code Memory for the Rex terminal multiplexer (#238),
  with its own `te-rex` command line and its own tests (`PYTHONPATH=. python -m pytest
  integrations/rex/tests`). Deleting the directory is what removes the feature, so nothing here
  may be required by the package — see the third boundary in *Conventions*
- `package.json` — the repository as a Pi package (`pi install git:github.com/…`); it names
  the same extension as `plugin/package.json`, which a test pins
- `scripts/build_plugin.py` — a self-contained plugin bundle for marketplace installs
- `tests/` — offline tests for the package and the plugin

## Conventions
- The mechanisms (`microskills`, `toolprune`, `loopguard`, `code_memory`, `trace`) never import
  `tokeneconomizer.plugin`, and nothing under `tokeneconomizer/` imports `experiments/`; both
  are pinned by `tests/test_plugin_package.py`.
- A third boundary is a convention rather than a pinned test, because the directory it covers
  can be deleted: nothing under `tokeneconomizer/` imports, references or knows about
  `integrations/`, and a module there reads package state only through the package's public
  paths (`tokeneconomizer.plugin.paths`, `tokeneconomizer.code_memory.paths`) instead of
  restating the layout. No code outside the directory may name it either — `plugin/`,
  `experiments/` and `scripts/` included — with one exception: `scripts/install-dev.sh`'s guarded
  `install_rex`, which returns at once when the directory is gone. Write that exception down
  rather than adding a second one. Documentation is not code: `docs/`, `CLAUDE.md` and a run book
  may name the directory and its commands, because a reader has to be able to find them, and the
  observer's tests scan the code for the other direction.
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
  has five entries: the paper's headline results, the run outputs of `docs/benchmark/refusals-113/`
  and `experiments/tests/fixtures/` named below, the qualification pair, the preflight pair, and
  `docs/benchmark/digest-variants-130/report.json`. Regenerate that report only with the
  documented offline Docker `--publish` command, including its measured environment. The first is the
  paper's headline results in `README.md` (the line under the badges, the Results section, and
  also draws `results_overview.*`, which the README no longer shows): quoted from the paper's
  Table 1 and attributed to it. Change them only with the paper, and redraw both figures with
  `python docs/assets/results_overview.py` and `python docs/assets/teaser.py --plex FONTS`
  (its docstring says where to get IBM Plex). The teaser's middle act is a schematic with
  made-up sessions and no numbers. The three run outputs are the ones re-included by name, each
  with its reason beside the `!` line (`.gitignore`'s other `!` lines are asset wildcards and
  `.env.example`, not run outputs). The first is
  `experiments/tests/fixtures/vibe-20261206-rows.jsonl`: the 42 `row.json` files and the two
  stream files of the December 6 2026 Vibe replay, recorded from commit `3068d6e` (outside this
  branch's lineage), frozen as the evidence the report tests reconcile against. It is
  committed rather than regenerated because those tests pin the figures that campaign published
  (`0.477627`/`0.485642 USD`): re-running it would cost a paid campaign and move the very numbers
  it exists to check. The other two are the `docs/benchmark/refusals-113/` streams, run outputs
  the maintainer asked for: that pair lives in its own `docs/benchmark/` package with a README
  that says why it is in the tree and how to revert (delete the directory), and the fixture's
  provenance is in the README beside it.
- The third exception is `docs/benchmark/qualification-159/qualification-run.json` and its
  `report.json` — the one committed **qualification** pair, never a row, a transcript or a stream.
  It is committed because #159's answer IS the data, and the run in it really executed: **4 cells**
  and **40 task-cells** (`totals.cells`, `totals.task_cells`) over the ten first Django tasks of
  the frozen order, **40 conversations** one per task with no retry, `cells_executed: 0` because
  no grader scored a single one of them (`grading: 40 read, 0 graded`), the preflight's
  `10 present / 10 required / 0 missing`, the proposer's two observed cycles per learning arm, the
  later delivery that never happened, the **23** holes published as `not_measured`, each with the
  producer it lacks, and the **second verdict** #159's last checkbox asks for (parity with
  the native plugin, `offline-only`, its container-level gap named as not measured). Quoting that
  in prose would be a summary nobody can check. Both files are generated, byte-stable and
  regenerable: the [page beside them](docs/benchmark/qualification-159/README.md) carries the two
  commands, and `experiments/tests/test_qualification_report.py` re-derives `report.json` from the
  committed `qualification-run.json` and asserts the bytes are identical. Editing them by hand is
  the same error as editing a generated table; delete the directory to revert the exception. Two
  readers outside the package read them, and the pair is checkable precisely because they do:
  that same `test_qualification_report.py`, and
  `experiments/te_harness/corpus_qualification.py`, which re-reads figures from both into
  `docs/benchmark/te-workload-136/consolidation.json` (its `sources` map names the two paths) and
  is itself re-derived byte-for-byte by `experiments/tests/test_corpus_qualification.py`.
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
  and the first of the two artifacts this repository versions as **references and
  derived tables instead of content** — the **run-derived** one, since it is read off the run's own
  rows. For each run's 42 rows and its attempts it records a relative path, a
  `sha256` and a byte count, and the counters and tables a reader needs to check a figure
  without the tree: `verdicts`, `usage`, `cost`, `tokens`, the mechanism `ledger` and the paid
  proposer ticks, and each export's own accounting. Never a transcript, a prompt or a model
  reply. It exists because those traces are gitignored by design and a reader still has to be
  able to verify which one belongs to which line, and what it cost (#129). Nothing is
  re-included for it -- `*.json` was never excluded, and a `!` line would suggest otherwise --
  which is why it is not one of the five exceptions. Regenerate it with
  `experiments/scripts/manifest_vibe_corpus.py` (the only writer, timestamp-free so the
  committed file stays byte-identical), and read `docs/benchmark/vibe-20261206/README.md` before
  changing its schema. The runs it describes are historical smoke/diagnostic runs on
  `calculator`, explicitly not representative of Code Memory's value (#136).
  Five pages may quote these attested counters and tables, with their provenance and limitations:
  the companion `docs/benchmark/vibe-20261206-reconciliation.md` report, the directory's README,
  the generated `docs/benchmark/vibe-plugin-validation-121/README.md` (whose
  `calculator-diagnostic` item recomputes the same counters -- `0.417707908` and
  `0.417707908 USD` -- and the same Valid Series table from this manifest, never from a run), and
  the two pages that quote one attested figure with its date: `docs/benchmark/README.md`
  (`0.963268988 USD`) and `docs/benchmark/digest-variants-130/README.md` (`0.477627292 USD` for
  21 mono-file tasks).
- The second artifact of that kind is
  `docs/benchmark/te-workload-136/consolidation.json`: what each of #136's three remaining
  criteria is settled by, an artefact per claim, and every figure it cannot derive with the
  producer that figure lacks. It is the **document-derived** one -- every value is read off a
  document in this tree, never off a run -- and it holds no row, no transcript and no stream. Each
  value is either re-read from a committed document that its own `sources` map names, or recomputed
  from them (the freeze fingerprint, the 229/49/1 provenance split, the per-repository ranks), so it
  never restates a figure that lives only in a run output -- it publishes the hole instead.
  Regenerate it from `experiments/` with
  `python -m te_harness.corpus_qualification --out ../docs/benchmark/te-workload-136/consolidation.json`;
  `experiments/tests/test_corpus_qualification.py` re-derives the bytes from the committed
  documents and asserts they are identical, and the page beside it carries the same command.
  Editing it by hand is the same error as editing a generated table, and nothing outside that test
  reads it.
- A `docs/benchmark/` page is a report, not a run output: it may quote a figure whose producer is
  a script in this tree and whose input is a run output that stays outside git, provided it names
  where the figure was read and what it does not establish. Three pages do:
  `docs/benchmark/swebench-historical-vibe-paid-run-166.md` (the record of #166's paid ten-task run
  and of the re-run that diagnosed it, whose own "Run outputs" section states that it adds no
  transcript, row or stream), `docs/benchmark/readtime-captures-190/README.md` (whose producer,
  `experiments/scripts/replay_readtime_captures.py`, "writes a `report.json` under `--out` and
  commits nothing"), and the generated `docs/benchmark/vibe-plugin-validation-121/README.md` above.
  What a run produced never enters git this way: a page names the hole instead of presenting as
  measured a figure nothing in the tree produces.
- The plugin's own text (`plugin/`, its manifests, slash commands and skills, and what the
  hooks print) makes no claims of effect.
- Tests: `python -m pytest tests experiments/tests`, and
  `PYTHONPATH=. python -m pytest integrations/rex/tests` for the Rex observer's own tests (#238).
  That second command is a command and not a test path on purpose: `integrations/rex/` is an
  optional, personal integration, and deleting it has to leave the first command -- and a bare
  `pytest` -- exactly as they were; CI runs the second in its own job, which skips when the
  directory is gone. A change to what the plugin learns or decides should be checked against
  recorded sessions, not only the unit tests.
- Every model-backed test goes through the agent's own CLI on a provider you control
  (OpenRouter in development); never hard-code a key.
