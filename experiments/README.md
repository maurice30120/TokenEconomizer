# Reproducing the experiments

## Qualification guard (#148)

Before a benchmark, inspect the [qualification manifest and report](../docs/benchmark/qualification-137/report.md).
The matrix in `experiments/qualification.json` names the exact agent, runner and configuration;
an absent or incomplete lane is refused before its factory is imported. This includes custom
factories. Only the explicit `stub` runner is synthetic. Planning and dry runs show refusals
without qualifying a lane. No lane is authorized for a campaign: workload #136, full parity
and budget approval remain separate gates. Pi and other agents need their own proofs.

From the repository root, render or inspect the matrix without launching a model:

```bash
PYTHONPATH=experiments:. python3 -m te_bench.qualification --manifest
PYTHONPATH=experiments:. python3 -m te_bench.qualification --write docs/benchmark/qualification-137
```

## The two launch modes (#153/#157)

A launch is either a **campaign** or a **development run**, and nothing else. The mode is asked
of `te_bench/qualification.py` -- the one place that decides -- so the driver, the planner and
the launchers cannot answer differently, and neither mode is a fallback for the other.

**Campaign (the default).** The lane must be qualified for a *campaign*, and the pre-execution
plan `docs/benchmark/campaign-plan-151/plan.json` must authorize the cells about to run: a
missing, incomplete, inconsistent or refused plan stops the execution before a runner is
created or imported, and so does a cell outside the plan's `scope` or `versions`. Today no lane
is campaign-qualified, so this command exits 2 with the matrix's own reason:

```bash
PYTHONPATH=experiments:. python3 experiments/scripts/run_experiment.py \
  --arm baseline --agent claude --repo django/django --seed 0 --adapter swebench \
  --tasks-file "$TOKENECONOMIZER_SWEBENCH_TASKS" --results-root "$RESULTS" \
  --runner te_harness.swebench:make_runner
```

**Development (explicit).** `--development` exercises an unqualified combination -- including a
historical runner chosen on purpose -- and announces it *before* anything is built: the lane,
the matrix's own refusal code and reason, and the fact that the run is not a Docker
qualification. Nothing falls back to the host and no runner is substituted. The same lane, in
development mode:

```bash
PYTHONPATH=experiments:. python3 experiments/scripts/run_experiment.py \
  --arm baseline --agent claude --repo django/django --seed 0 --adapter swebench \
  --tasks-file "$TOKENECONOMIZER_SWEBENCH_TASKS" --results-root "$RESULTS" \
  --runner te_harness.swebench:make_runner --development
```

`--development` converts only the "not qualified" refusals (`unqualified-lane`, `smoke-only`,
`no-campaign`). A synthetic runner, a lane with no row in the matrix, an ambiguous lane, a
missing attestation and versions that moved are refused in both modes: those are not modes,
they are the absence of a lane.

**The marking, and the exclusion.** A development run files its rows under
`<arm>--development`, stamps `qualification: "development"` on every row and writes
`_development.json` beside them (the lane, the code, the reason, `campaign_qualified: false`).
`aggregate.py` keeps those arms out of the canonical index -- they are not campaign-qualified --
and `--include-development` writes them into an index of their own, marked in the `qualification`
column. A development result is therefore identifiable in the artefact and absent from every
official aggregate, by structure rather than by a filter a report could forget.

The launchers take the same mode, so a sweep cannot mix the two:

```bash
AGENT=claude MODEL=claude-sonnet-5 DOMAIN=swebench ARMS=baseline REPOS=symfony/symfony \
  SEEDS=0 LIMIT=1 DETACH=0 RUNNER=te_harness.swebench:make_runner \
  MODE=development bash scripts/launch/main_sweep.sh
```

`MODE=campaign` is the default and asks both gates (qualification, then the plan's scope);
`MODE=development` announces the lane, skips the plan -- a development run is not a campaign --
and passes `--development` to the planner and to every cell. `DRYRUN=1` prints both verdicts
without dying on either: a dry run must stay usable without authorizing a campaign.

Offline, free, and covering both modes against the scripted provider (no key, no model call):

```bash
PYTHONPATH=experiments:. python3 -m pytest experiments/tests/test_launch_modes.py \
  experiments/tests/test_launch_modes_provider.py experiments/tests/test_campaign_plan.py -q
```

## Comparative benchmark lane (#154/#155)

The four comparative arms (`baseline`, `inject-only`, `code-memory-only`,
`code-memory-microskills`) run on the historical harness, with **no plugin on the lane**: the
benchmark orchestrates the mechanisms through `run_experiment.py`, `facade.py` and
`code_memory_stage.py`, and the agent's carrier installs and activates nothing.

The protocol is **selected**, never inferred from the arm name -- `baseline` and
`code-memory-only` are also warm-stock and paired-run arms:

```bash
PYTHONPATH=experiments:. python3 experiments/scripts/run_experiment.py \
  --arm code-memory-only --agent claude --adapter webbench --repo expressjs \
  --tasks-file "$TOKENECONOMIZER_WEBBENCH_TASKS" --results-root "$RESULTS" \
  --runner te_harness.webbench:make_runner --benchmark-protocol historical-no-plugin
```

Without that flag nothing changes: every other arm, and every warm-stock, frozen or paired
cell, keeps the rules it had, `TE_WEBBENCH_RETRY=2` included. `main_sweep.sh` passes the same
statement through `BENCHMARK_PROTOCOL`, to the planner and to the driver, so a plan asks the
matrix about the lane the run will really use.

What the selection adds (`te_bench/comparative.py`):

- **one conversation per task.** The lane is constructed at one attempt for that run, and the
  number is read back from the runner (`retry`) rather than assumed from the flag.
- **the plugin's absence is the lane.** A runner that learns inside the container
  (`te_harness.docker_native`) is refused for these arms: two learners on one task is the
  double learning #154 removes. In the matrix, `plugin: {"absent": true, "evidence": ...}` is
  a prerequisite like any other -- not an exemption -- and a row that claims both an absent
  plugin and registered plugin hooks is refused as contradictory.
- **the trace decides, not the declaration.** After each task the driver reads the trace the
  lane writes -- `transcript.jsonl`, or for Vibe the export lines kept beside it: one CLI
  invocation (`system`/`init`) is one conversation; two invocations
  are refused (`multi-conversation`) even when the CLI reused one session id; a conversation
  that announces its start and never its end was killed or timed out, so it is filed
  `learning: "unfinished"` and folds nothing; the end is what that CLI writes when a
  conversation ends, stated per host (`result` for Claude, `turn.completed` for Codex, and for
  Vibe the `outcome` of the `export.json` a headless run leaves -- its closed `RunOutcome`
  taxonomy, copied verbatim beside the trace as `vibe-exports.jsonl`, never a marker the
  harness invents) -- an agent with no stated terminal is refused at launch
  (`no-terminal-marker`) rather than read as never
  finishing; an executed task with no trace is refused (`no-trace`) rather than silently
  filed as unexecuted; a finished but unresolved task still counts as an observation; a
  task whose container never started is filed `learned: false` and folds nothing, so
  neither the cadence nor the proposer advances.
- **a broken relay is a refusal, before the agent's CLI.** The lane registers its
  `PostToolUse` hook in the agent's own settings file and probes the registered command. On a
  bound comparative run an unarmed channel raises instead of spending a paid task on a lane
  that would deliver nothing; every other run keeps the historical log-and-flag rule.

### The frozen stock: this lane's measurement mode (#183)

A stock learned elsewhere can be measured on the historical no-plugin lane -- the one #125/#126
authorise -- by one launch, with no hand-written state in the cell:

```bash
PYTHONPATH=experiments:. python3 experiments/scripts/run_experiment.py \
  --arm code-memory-only --agent claude --adapter webbench --repo expressjs \
  --tasks-file "$TOKENECONOMIZER_WEBBENCH_TASKS" --results-root "$RESULTS" \
  --runner te_harness.webbench:make_runner \
  --benchmark-protocol historical-no-plugin --warm-stock "$STOCK_CELL"
```

`--warm-stock` beside the selection is that lane's **frozen mode**, not a second protocol: the
stock is validated (structure, admission proofs, series, and the contracts against the tree when
it is knowable), restored under the cell's OWN series key, and frozen -- the run delivers after a
tool call and never proposes, learns or saves (`code_memory.frozen: true`,
`proposer_calls: 0`, the stock's fingerprint identical before and after). The run states what it
applied, in three places a reader can compare:

- stdout: `[frozen-stock] protocol=historical-no-plugin lane=historical-no-plugin
  mode=frozen-stock` (plus the restored stock's source, fact count and contract re-verification);
- the cell's `warm_stock_manifest.json`: the same `protocol`, `lane`, `mode`, the source and its
  `sha256`, the series, and the diagnosis;
- every row and stream line: `benchmark_protocol`, `plugin`, `code_memory_frozen`, `lane`.

A frozen cell is filed under `<arm>--historical-no-plugin/` so it can never be one cell, one
series and one stock directory with a LEARNING cell of the same arm. That is a directory
identity, not a protocol name -- the row's `protocol` field stays `warm-stock-v1`'s alone (#106).
A frozen stock asked for on another lane is refused naming that lane (`frozen-lane`), and the
lane is put to the qualification matrix (#148) BEFORE the stock is restored, so a lane that may
not run leaves no restored state behind (`unqualified-lane`, naming the lane).

The pair launcher states the lane once, for both arms, which is what #125/#126 need:

```bash
python scripts/warm_pair.py --snapshot /path/to/task16-state --stock /path/to/stock-cell \
  --repo expressjs --seed 0 --adapter webbench --agent vibe --model <model> \
  --tasks-file "$TOKENECONOMIZER_WEBBENCH_TASKS" --task-range 17-20 --order AB \
  --results-root /path/to/pairs --runner te_harness.webbench:make_runner \
  --benchmark-protocol historical-no-plugin     # `--runner stub` for an offline smoke
```

Arm A (`baseline`) then runs the lane with no stock, arm B (`code-memory-only`) with the frozen
one, and `pair_manifest.json` carries `protocol`, `lane` and `mode`. Without the flag the pair
keeps the `warm-stock-v1` identity it had. Offline, this is proved by
`experiments/tests/test_frozen_stock_lane.py`.

The relay is the historical one (`te_bench/code_memory_channel.py`, the agent's own settings
file and hook shape): Code Memory is not re-implemented for the comparison. It runs over one
address, chosen by the lane rather than by preference -- a unix socket in a private directory on
a host lane, a **loopback TCP port** behind the runtime's host alias on a container lane,
because a unix socket bind-mounted into a container carries the path and not the socket, and
every call comes back `{}`.

The workspace is **attested, on both lanes**, and that is what makes a proof verifiable:
Web-Bench attests the host tree each attempt ran in, and the container lane copies the task's
`/testbed` out and attests that copy as the attempt's root. There is no guessed `/testbed`: the
fold never verifies a path this host cannot open, and a call the stage cannot bind is refused
rather than answered as "nothing applicable".

**Both lanes, and what is not done.** The comparison runs on Web-Bench
(`te_harness.webbench:make_runner`, agent on the host beside the driver) **and** on SWE-bench
(`te_harness.swebench:make_runner`, agent, repository and official grader inside the task
container). On the container lane the driver copies its own hook script in, resolves an
absolute interpreter, copies the task's tree out and attests it, registers the entry in the
file that CLI reads, and probes the registered command from inside the container.
`experiments/scripts/code_memory_docker_probe.py` is that
check end to end on a real image, including a `PostToolUse` payload answered in Claude's own
hook shape -- run it before trusting `code_memory_channel_installed` on a new image or a new CLI
build. It does **not** prove that the CLI invokes the hook: that rests on the settings file, the
key and the entry shape, and only a live agent turn settles it.

No lane is qualified for this protocol today:
`claude/te_harness.webbench:make_runner/historical-no-plugin` and
`claude/te_harness.swebench:make_runner/historical-no-plugin` each state their lane, attest the
plugin's absence, and stay `qualified: false`, `campaign: false` until a real run proves them,
so a launch is refused (`unqualified-lane`). The tests below prove the protocol's decisions;
they prove no delivery and no parity, and parity with the native plugin is #156.

The plugin's own integration proof (`te_harness/docker_native/arms.py`, `KIND =
"plugin-integration"`) stays separate: it measures the real plugin installed in a container and
is #121/#152's evidence, not the comparison.

Offline, without Docker, a model call or a key:

```bash
PYTHONPATH=experiments:. python3 -m pytest experiments/tests/test_comparative_lane.py \
  experiments/tests/test_comparative_protocol.py \
  experiments/tests/test_code_memory_docker_lane.py -q
```

### Offline suite in an isolated environment

This is an **environment check of the offline suite**, not a run of any lane: it exercises no
CLI, no container relay and no grader, and it proves nothing about delivery.

```bash
docker run --rm --network none --user 65534:65534 -v "$PWD:/repo:ro" -w /repo \
  -e HOME=/tmp/te-home -e PYTHONPATH=/repo:/repo/experiments --entrypoint python \
  te-148-offline-tests:latest -m pytest -ra -p no:cacheprovider --basetemp=/tmp/pytest
```

The skips it reports are the archive- and credential-backed lanes (paid campaigns,
dataset-heavy graders) that this command does not mount: they skip by name rather than failing,
and restoring a mount is an explicit act with a wider skip list to read. Do **not** run it as
root -- the unprivileged user is what exercises the permission refusals. `warm_stock` tests are
not to be repaired from whatever is in `~/te_data/` or `experiments/.native-runs/`: those trees
are outside git, and a test that depends on them measures the workstation, not the protocol.

### Docker inventory after the rewiring

Kept as fixtures and evidence, not as a second comparative benchmark:

- `experiments/docker/offline-tests/` -- the `te-148-offline-tests` image above.
- `experiments/docker/symbolic-variants/` -- the `te-188-symbolic` image: the pinned parser stack
  the [#188 replay](../docs/benchmark/symbolic-variants-188/README.md) runs in, so the A/B/C figures
  are also produced with `--network none` and a read-only checkout. It builds on the `python` pin of
  `experiments/docker/pins.json`; no repository or secret enters the image.
- `experiments/docker/pins.json`, `experiments/docker/scripts/`, `experiments/docker/tests/`
  -- the pins and launchers the native lanes and their proofs read.
- `experiments/docker/provider_server.py` -- the scripted OpenAI-compatible provider for local,
  free end-to-end checks.
- `experiments/docker/swebench-grader/`, `experiments/docker/webbench-eval/` -- the official
  grading and evaluation fixtures the historical harness uses.
- `experiments/docker/vibe-native/`, `experiments/docker/vibe-swebench/` -- **plugin-native
  lane images**. They build and install the plugin, so they measure nothing on the comparative
  path; they are retained as #121/#152's integration fixtures, and nothing here mounts, builds
  or references them.

What the rewiring removed is code, not evidence: the duplicate container Code Memory relay
(`te_harness/comparative/`, its hook installer, its probe and its settings merge) and the
SWE-bench `extra_mounts` seam it needed are gone. That relay bind-mounted a host **unix
socket** into the container, and a socket does not cross a VM boundary: the path arrived, the
socket did not, and every call answered `{}`. The lane now uses the existing
`CodeMemoryChannel` over a loopback TCP port, which the runtime's host alias does forward.
`experiments/scripts/code_memory_docker_probe.py` is the check, and it passes on both
`python:3.12-slim` and a real SWE-bench image.

All execution checks below use Docker. The native gate fails if Docker, the install, volumes,
hooks, traces or version parity are missing. It includes the free official Web-Bench evaluator
control; official SWE-Bench grading requires the opt-in commands in the generated report.

```bash
bash experiments/scripts/launch/docker_native_smoke.sh
# Build after the native gate has produced the pinned Vibe image:
docker build -t te-148-offline-tests experiments/docker/offline-tests
docker run --rm --user 65534:65534 --network none \
  -e HOME=/tmp -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory \
  -e GIT_CONFIG_VALUE_0=/workspace \
  -v "$PWD:/workspace:ro" -v /dev/null:/workspace/experiments/.env:ro \
  -w /workspace te-148-offline-tests \
  python -m pytest -o addopts='' -q -p no:cacheprovider
```

The read-only checkout and masked local `.env` keep workstation datasets and credentials out
of offline tests. The unprivileged user exercises permission refusals. Native image builders
always submit the current plugin, provider and Dockerfile to Docker's layer cache instead of
accepting an old image merely because its pin tag exists. A timeout during the CLI or during
completion preserves the containers and diagnostics. See the [Series sequence guide](../docs/benchmark/swebench-cl-sequence.md)
for resume checkpoints and partial-task refusals. Successful fixtures clean up their own
containers; incomplete attempts remain for inspection and explicit cleanup.

## Product and benchmark cadences — decision for #137

Latest maintainer decision in the design discussion on 9 December 2026: retain the native
plugin default of three finished conversations and the historical benchmark cadence of
five tasks. This supersedes the earlier agreement in that discussion to align both at
five finished Sessions. Issue #137 has been updated accordingly; the rationale is recorded
in [ADR-0006](../docs/adr/0006-product-and-benchmark-proposer-cadences.md).
First qualification preserves the native lifecycle on a lane that already has one
conversation per task, as detailed below; multi-conversation lanes remain unqualified.

The standard four-arm comparison already configures its three learning arms at five;
baseline does not propose. Other configuration paths still differ: `CodeMemoryConfig`
defaults to three, while the Codex `envfacts+distiller` profile specifies ten. Profiles
outside the standard comparison remain unchanged in #137; their settings must not
silently replace those of the compared arms.

Sequence qualification for #136 must allow several discovery cycles and subsequent tasks
on which reuse can be observed, with native state retained between tasks. Report tasks,
finished Sessions and proposer cycles separately, and attest the effective cadence.
Results at different cadences or counting units must not be presented as equivalent.
This criterion does not guarantee useful Code Memory or authorize a paid run; the exact
workload remains to be qualified before it is frozen.

## Docker qualification and Series lifecycle — decisions for #137

Confirmed on 9 December 2026: qualify Vibe first using its real CLI and the existing
scripted provider path inside Docker, with actual code observations and inter-container
reuse. Qualify its SWE-Bench integration separately; this first proof does not establish
SWE-Bench support or coverage for other agents.

Every independent launch starts a distinct Benchmark Series with fresh isolated native
state, even when project, agent, model, arm and seed match a previous launch. Continuing
the previous Series requires an explicit resume naming that execution. Keep the native
repository identity stable within a Series and isolate its state from other Series.
Resume must reject changes to the workload, agent, model, arm, seed, versions or
configuration. Before container deletion, wait for native fold, persistence and trace
export completion with a bounded timeout; on timeout retain state and diagnostics and
mark the execution incomplete.

Preserve the existing Micro-skills protocol as the reference for Docker parity: retain
the native shared proposer, lifecycle and triggering rules. Profiles outside the standard
comparison, including Codex `envfacts+distiller` at ten, remain unchanged in #137; attest
the standard learning arms' effective configuration and reject silent profile substitution.

The native scheduler counts folds, not benchmark tasks. A configured interval of five
can correspond to five tasks only on a qualified lane with one native conversation per
task; it does not promise calls on tasks 5, 10 and 15. Native first-trigger timing and
eligibility rules remain authoritative. First qualification is restricted to a lane that
already has one native conversation per task, without changing its retry rules. Lanes
with multiple conversations per task remain explicitly unqualified for now; do not merge
sessions, suppress hooks or add another learner to force the historical task-based
schedule. This restriction does not establish coverage for those other lanes or waive
their qualification before a campaign.

This directory is the code behind the paper's results: a harness that runs Claude Code, Codex,
the Copilot CLI, pi and Vibe (Web-Bench), the launchers, and the aggregation scripts. It
is not part of the plugin; the method is described in the [main README](../README.md).

| Path | Contents |
|---|---|
| `te_harness/` | runs an agent CLI in each SWE-Bench task's Docker image (on the host for Web-Bench) and grades it with the benchmark's own grader |
| `te_bench/` | the experiment arms, the benchmark adapters, and the evaluated task sets (`workloads.py`) |
| `scripts/` | `launch/` (the launchers), `run_experiment.py` (one arm on one task stream), `aggregate.py` and `compare_arms.py` |
| `workloads/` | the evaluated task ids: `swebench.json` (277 tasks), `webbench.json` (102), and the security sets |
| `tests/` | offline tests: no Docker, data or API keys |
| `docker/` | the Docker native lane: `pins.json`, `vibe-native/Dockerfile`, `provider_server.py`, the scripted provider scripts (`scripts/`), and Docker-only tests (#140, #141) |
| `te_harness/docker_native/` | the pinned image, the scripted provider, one native session with its completion gate, the export, and the Series that spans containers (#141) |

## The Docker native lane (#140): one real session, and what it proves

Ticket #140 originally ran the **real Vibe 3.2.1 CLI** in a container against a scripted provider;
the lane now follows the latest stable CLI and records the version each build actually installed.
It proves -- from outside the container -- that a real code read was observed by the plugin's native
path, that the session folded, that the fold saved a row with usage, and that the CLI exported its
own account before the container was removed. The fold's own **last** write must have landed too
(`sessions/<sid>.json` marked folded, #152), because `folded.json` is written before it. Nothing
here calls a paid model.

### Build: static pins plus a freshly resolved CLI

```bash
python3 -c 'import sys; sys.path[:0]=["experiments","."]
from te_harness.docker_native import build_image, load_pins
print(build_image(load_pins(), "/tmp/native-image"))'
```

`build_image` assembles a build context (this checkout's Dockerfile,
`experiments/docker/provider_server.py`, the plugin the pinned command produces) and builds
`tokeneconomizer-vibe-native:<pin fingerprint>`. A changed static pin set builds a new tag. By
default `--no-cache` resolves `mistral-vibe` again instead of reusing a stale CLI layer; the
image's own `vibe --version` is recorded as run evidence. `reuse=True` is an explicit offline or
reproducibility choice, not a latest-channel build.

### Static pins, the floating CLI, and where they live

| What | Pinned to | Where |
|---|---|---|
| Base image | `python:3.12-slim@sha256:5b5fe805...` (the multi-architecture manifest list digest) | `docker/pins.json` |
| Interpreter | `3.12`, checked at build time against the image's own `python3` | `docker/pins.json`, `Dockerfile` |
| CLI | `vibe_channel: latest`; the actual `vibe --version` is recorded in the image and run | `docker/pins.json`, `Dockerfile` |
| Plugin | `scripts/build_plugin.py --vibe` | `docker/pins.json`, `plugin_build` |

`te_harness.docker_native.load_pins()` **refuses** an incomplete set -- a floating base-image tag,
an unsupported CLI channel, a missing field, a loopback provider bind -- rather than filling one
in. `Pins.fingerprint()` names the static inputs (the attestation records it as
`pins_fingerprint`); the floating CLI's actual version is separate per-build and per-run evidence.

**Qualification status on the floating channel.** The committed `qualification.json` rows remain
historical Vibe 3.2.1 attestations and are deliberately not rewritten to say `latest`. They fail
`no-parity` against the new static fingerprint until a real run re-attests each lane on the
current channel; development mode does not convert that refusal. Qualification is channel-scoped,
and every run records its actual CLI version. The `TEST FIXTURE` rows used by offline gate tests
are wiring checks only, never qualification evidence.

### Smoke: the Docker suite

```bash
bash scripts/launch/docker_native_smoke.sh                 # all Docker tests
bash scripts/launch/docker_native_smoke.sh -k one_native   # one of them
```

The launcher **fails** -- it does not skip -- when `docker` is absent, the daemon is unreachable,
a pinned file is missing, or the plugin build rule produces no bundle. The suite needs
`TE_DOCKER_NATIVE=1` (the launcher sets it) and is never collected by `python -m pytest -q`.

| Environment | Effect |
|---|---|
| `TE_NATIVE_DEADLINE` | seconds the completion gate waits (default 900) |
| `TE_DOCKER_BIN` | the docker client to use |
| `TE_NATIVE_RUN_ROOT` | run directories (default `experiments/.native-runs`) |
| `TE_NATIVE_KEEP=1` | keep the containers after a completed run, for post-mortem |

### Volumes, and the one thing a run directory must be

Each run gets its own directory and its own user-defined network (`te-<run_id>`):

| Host | Container | Holds |
|---|---|---|
| `<run>/vibe` | `/vibe` (`VIBE_HOME`) | the plugin install, `config.toml`, the CLI's unified session journal |
| `<run>/state` | `/state` (`TOKENECONOMIZER_HOME`) | the plugin's session records, `folded.json`, `ledger.jsonl`, the read digest |
| `<repo>` | `/workspace/repo` | the checkout the session reads |
| `<run>/exports` | `/export` | `session-<n>/{export.json,session/}`, the CLI's own export |
| `<run>/evidence` | `/evidence` | `requests.jsonl` (every request the provider answered), `ready.json` |

The `$VIBE_HOME` mount **shadows** the image's `/vibe`, so the run seeds the install from the
image's layer before mounting it (`seed_plugin_install`); the preflight then proves, inside the
container, that the install is there and that all five hooks are registered.

The run root must be a host path the **daemon** carries. `<run>/state` is proved to be a mount by
writing a token on the host and reading it inside the container: on a colima host a `/tmp` run
directory is not carried, the probe fails, and the run refuses with `not-a-mount` -- which is why
the default run root is inside the checkout.

### Cleanup

`te_harness.docker_native.cleanup(run_dir)` gives the CLI's read-only plugin packages their write
bits back and removes the directory; the suite calls it after each test. Containers and the
network are removed by `NativeSession.finish()` **after** the export, unless the gate expired or
`TE_NATIVE_KEEP=1`: then everything is kept and `incomplete.json` says what did not arrive.

### The completion gate waits for the fold's last write (#152)

The barrier accepts a run as finished on four arrivals, each read from the file that carries it.
The fourth is the one the first three precede:

| arrival | record | written by |
|---|---|---|
| `fold` | `folded.json` names the session id | the detached fold |
| `save` | a `ledger.jsonl` row for that session, with usage | the same fold, just before `folded.json` |
| `export` | `exports/session-1/{export.json,session/}` | the CLI, which exits first |
| `session` | `sessions/<session_id>.json` carrying `folded: true` | the same fold, **after** `folded.json` |

`plugin/fold.py::fold_locked` appends the ledger row, writes `folded.json`, and only **then**
re-reads the session record and marks it folded -- before it returns and releases the fold lock.
A barrier that stopped at the marker could therefore remove the container with that write still
to come. `session` is that write, and it is read from the record the run's own `session_id` names,
so a Series' other conversations answer for nothing here; `arrivals()` returns all four and
`incomplete.json`/the refusal name whichever is missing, with what it means.

The proof is deliberately minimal, and it is bounded by the product it reads:

- **It is a file, not a process.** The harness does not watch the fold exit: it waits for the
  last write the fold makes today. If `fold_locked`'s order changes -- another write after the
  session record -- this arrival stops being the end of the fold and must be revisited. Nothing
  here adds a protocol, a lock or a marker to the product, and nothing reads the CLI's stdout.
- **It proves finalisation, not learning.** A folded session is not a successful proposer cycle,
  a new admission, or a correct Code Memory. Token presence, learning success and the end of the
  fold are three different statements, and `native-export.json` keeps them apart.
- **A fold that dies inside the window is a refusal, not a pass.** The session hangs there with
  `folded.json` naming it; the gate expires, keeps state and diagnostics, keeps the container and
  fails the run. Reporting that as complete is exactly the failure this arrival exists to stop.
- **A Code Memory fold that failed inside is reported, and is not learning evidence.**
  `fold_locked` keeps going when the Code Memory step raises (`code_memory.error =
  "code_memory fold failed"`), and `SharedProposer` records `counts.code_memory.error` when its own
  save failed; both leave a session that is folded anyway, and that fallback is the product's: the
  harness keeps it rather than refusing the run. `export.code_memory_fold(row)` reads those two
  records, `native-export.json` carries the result as `code_memory_fold`, the arm's document states
  it per conversation, and the arm's **verdict** carries the outcome. The report is still written —
  withholding it would hide the run that shows the error — and the verdict names which of four
  cases this arm is: `code-memory-fold-error` (a conversation failed inside, with its label and the
  error's own text), `code-memory-fold-complete-no-proposal` (folded with no error and nothing to
  propose: a legitimate silence, never an error), `code-memory-fold-complete` (a proposal or an
  admission to show), or `code-memory-fold-absent` (a baseline row, which carries no `code_memory`
  key and so gains no claim at all).

`experiments/tests/test_native_finalization.py` reproduces the window on the host (no daemon, no
model) and is collected by `python -m pytest`; `experiments/docker/tests/test_native_finalization.py`
repeats it with a real container whose last native write is held back, asserting the container is
still running when the barrier opens and is removed only after -- plus the incomplete case and the
Code Memory-error case. Both are free: the only model is the scripted provider.

### The attestation page (#121)

What the native plugin was validated against is one generated page,
[`docs/benchmark/vibe-plugin-validation-121/README.md`](../docs/benchmark/vibe-plugin-validation-121/README.md):
the CLI version and the pins, the five hook events, the Injected Block at start, the Relevant
Code Memory after a relevant read (ADR 0002), discovery/import without duplication, `TE_DISABLE=1`,
Toolprune with the native tool names, fold, contract, save and delivery, the native transcript,
complete and partial accounting with unknown costs, no regression on the other hosts, and no trace
rebuilt from stdout -- each with the artifact or the test node that proves it.
`experiments/te_harness/docker_native/attestation.py` is its only writer, and it refuses to publish
a required item it cannot prove: an artifact that moved turns that item `unproved` with the
producer it lacks. The two items this host cannot run -- the plugin in a container, and a real
session against the latest stable CLI -- are declared rather than proved, with the producer each
one lacks rather than a configured version standing in for a run. Nothing in it starts a process,
a container or a model, so the page is regenerated and
checked in CI without a Vibe installation:

```bash
PYTHONPATH=experiments:. python3 -m te_harness.docker_native.attestation --write
PYTHONPATH=experiments:. python3 -m pytest experiments/tests/test_vibe_attestation_121.py -q
```

### What it does not prove

- **One session.** Series identity and resume (#141), the four arms (#142), SWE-Bench (#143), the
  technical sequence (#144), Web-Bench (#146) and qualification (#148) are other tickets; this
  lane's public API is `pins`, `image`, `Provider`, `NativeSession`/`run_session` and `Export`.
- **The model is scripted.** `requests.jsonl` proves delivery reached a model *request*, not that
  a model was good: no tariff, quality or campaign claim follows from this lane.
- **The read-time capture is ephemeral by design.** `code_memory_captures/.../index.json` is written
  by the `post_tool` hook and **discarded by the fold** (`capture.discard`), so a completed session
  normally has none left. What the attestation keeps is the fold's digest: a unit
  `{path, proof.sha256, content}` for `pkg/alpha.py` whose sha256 equals the file's real bytes is
  the plugin's own record that the read reached the native path. `native-export.json -> captures`
  reports whatever survived.
- **The cadence is attested, not exercised.** One session never reaches the proposer's threshold,
  so this lane proves the defaults are in force (`te config show`: `microskills=off`,
  `microskills_propose_every=3`, `code_memory=true`) and proves nothing about proposals.
- **Not run in CI.** Like the `local_vibe` pilot, it needs a daemon and the real CLI.

## The Series A/B (#141): one container learns, another is given it back

Ticket #141 runs two **distinct containers of one Series** and proves, from the files they leave
outside the containers, that the first learned a Code Memory natively and that the second was given
it in a **model request**:

* **A** runs five finished native conversations of `experiments/docker/scripts/native_series.py`
  against a scripted provider. Each conversation reads the real `pkg/alpha.py` of the Series'
  checkout with Vibe's own `file_system.read_file`, the `post_tool` hook captures the read, the
  fold absorbs it into the Code Memory digest and, on its **fourth** fold, the native shared proposer
  (`code_memory.fold.SharedProposer`) makes its one paid call. The scripted model answers with a
  candidate citing `describe` and `alpha_value` under the same digest ref. The engine verifies both declarations and
  admits the entry as `ACTIVE` -- an admission the harness never writes.
* **B** is a second container of the same Series and the same native repository identity
  (`TOKENECONOMIZER_REPO`). It reads the same file, and the `post_tool` hook gives it the Relevant
  Code Memory: the block appears in the **provider's own `requests.jsonl`** for the request that
  follows the read.
* **The negative control** changes the covered code in B's checkout: the contract no longer
  verifies, so nothing is delivered -- the product's own revalidation, with no benchmark-specific
  rewrite. Putting the code back brings the delivery back.
* **Isolation**: a second launch of the same workload, agent, model, arm, seed and repository
  identity is a new Series, with its own state home, its own empty stock, and nothing from the
  first.

### Commands

```bash
# the whole Docker suite (this is the documented way; it fails, never skips)
bash scripts/launch/docker_native_smoke.sh

# just the Series contract -- run directories, resume refusals (no container)
bash scripts/launch/docker_native_smoke.sh -k "series and not a_learns and not second_launch"

# the A/B, and the isolation proof (real containers, five or six sessions each)
bash scripts/launch/docker_native_smoke.sh -k a_learns
bash scripts/launch/docker_native_smoke.sh -k second_launch
```

Environment: `TE_NATIVE_RUN_ROOT` (where Series directories live, default
`experiments/.native-runs`), `TE_NATIVE_DEADLINE` (the per-session completion gate, default 900 s),
`TE_DOCKER_BIN`, `TE_NATIVE_KEEP=1` (keep the containers of a completed run). `TE_NATIVE_SERIES_ROOT`
does the same for a Python caller that does not pass a root.

### The run directory, and where the state lives

| Host | Container | Holds |
|---|---|---|
| `<root>/native_series/<run_id>/series.json` | -- | the identity, its fingerprint, and each session in order |
| `<root>/.../<run_id>/state` | `/state` (`TOKENECONOMIZER_HOME`) | `config.json`, the plugin's session records, `folded.json`, `ledger.jsonl`, `repos/<key>/vibe/mechanisms/code_memory_state/*.json` (the stock) |
| `<root>/.../<run_id>/vibe` | `/vibe` (`VIBE_HOME`) | the one plugin install, `config.toml`, the CLI's unified journals |
| `<root>/.../<run_id>/repo` | `/workspace/repo` | the checkout every container of the Series reads |
| `<root>/.../<run_id>/sessions/<label>` | -- | that session's `evidence/requests.jsonl` and its CLI export |
| `<root>/.../<run_id>/requests.jsonl` | -- | every provider line of the Series, in session order |
| `<root>/.../<run_id>/exports/<label>` | -- | the CLI's export and the session's `native-export.json`, archived before the container went |

`<run_id>` is `<arm>-<repo-slug>-s<seed>-<UTC stamp>`, and a launch in the same second takes the
next free suffix: two launches are never one Series. `state/` and `vibe/` are the **same absolute
container paths in every container of the Series**, which is what makes B find A's stock: the fold
records `$VIBE_HOME` in the session record and re-reads it, and Code Memory files its stock under the
repository's native identity inside `$TOKENECONOMIZER_HOME`. The checkout carries no git metadata
(an export of a checkout, which is what a container mounts), so `TOKENECONOMIZER_REPO` names the
repository and every container of the Series is keyed by the same remote.

### What the evidence is

| Claim | File it is read from |
|---|---|
| the cadence in force | `te config show` inside the session, archived in `exports/<label>/native-export.json -> plugin_config` (`microskills_propose_every: 5`, `microskills: distiller`, `code_memory: true`) |
| the proposer ran at the native trigger | the proposer's own prompt (`Mine repository-specific Code Memory`) in one session's `evidence/requests.jsonl`, and only that session's |
| the proposal was grounded on a real read | the same request carries the digest: `pkg/alpha.py`, its retained ref, and the code |
| the Code Memory was admitted natively | `state/repos/<key>/vibe/mechanisms/code_memory_state/*.json`: `state: ACTIVE`, `proof[0].sha256` equal to the file's own bytes, `provenance.sources[0].session` one of A's sessions |
| delivery reached a model request | the **provider-written** `sessions/<label>/evidence/requests.jsonl`: the block opening with the product's introduction (`code_memory.stage.CODE_MEMORY_HEADER`, adopted 15/12/2026: `You're exploring this part of the code. …`) in the request after the read, and in none before it |
| the save preceded the removal | `folded.json`, one ledger row with usage per session, `exports/<label>/native-export.json`, and no container of the Series left on the daemon |
| the identity was the same in both | one `<state>/repos/<key>` for the whole Series, and the ledger row's `repo` equal to `TOKENECONOMIZER_REPO`'s own label |

Nothing above is read from a harness log or from the CLI's stdout, and nothing is pre-filled: the
stock is empty until the proposer's tick admits its first entry, and an empty proposal would leave
it empty (the engine refuses a ref the digest does not hold as `out-of-digest`).

### Resume

A resume names the run it continues and is refused, naming the field, on any divergence:

```bash
python3 -c 'import sys; sys.path[:0]=["experiments","."]
from te_harness.docker_native import Series
Series.launch("experiments/.native-runs", resume="code-memory-only-native-series-s0-20261209T101112Z",
              workload="read-the-alpha-module", agent="vibe", model="fake",
              arm="code-memory-only", seed=0,
              repo_remote="https://example.invalid/te/native-series.git")'
```

| Field | Compared as |
|---|---|
| `workload`, `agent`, `model`, `arm`, `seed` | as launched |
| `versions` | the pin set's fingerprint, base image, python, Vibe channel and plugin build rule |
| `configuration` | the native settings the Series writes to `<state>/config.json` (`code_memory`, `microskills`, `microskills_propose_every`, `vibe_sidecall`, ...) |

A fresh Series resolves the latest stable Vibe. The first native preflight records the release
in `series.json` before execution. A resume checks archived exports and requests that exact
release when rebuilding. SWE-Bench uses the first observed release for subsequent task images.
If the release is unavailable or the live CLI differs, start a fresh run to upgrade.

The refusal codes are `series-diverged` (with `.field` set to the diverging name) and `no-series`
(the run does not exist). There is no implicit resume: a launch without `resume=` is always a new
Series.

### Cleanup

`te_harness.docker_native.cleanup(<run root>)` gives the CLI's read-only plugin packages their
write bits back and removes the tree -- a plain `rm -rf` fails on them, and the test fixtures call
`cleanup` for exactly that reason. Containers and their per-session network are removed by the
session itself once fold, save and export have arrived. `experiments/.native-runs/` is ignored by
git: states, traces and exports never enter a commit.

### What it does not prove

- **No paid model.** The provider is scripted, so this proves the plugin's own proposal,
  admission and delivery path -- not that a model's proposal would be good. A model that cited a
  ref the digest did not hold would be refused, and one that cited nothing would admit nothing.
- **One file, one contract level.** The proposal stands on a whole-file proof of `pkg/alpha.py`,
  so any change to that file invalidates it. That is the product's rule for a file proof, and the
  negative control is chosen to exercise it, not to bound every change a checkout can take.
- **One Series, not a campaign.** The four-arm comparison of #142 runs four Series on ONE free
  scenario (see the next section); the SWE-Bench runner (#143), the technical sequence (#144),
  Web-Bench (#146) and qualification (#148) are other tickets.
- **The trigger is the folds'**, not the benchmark's: five conversations tick the proposer on the
  fourth fold because that is `Distiller.update`'s rule at `PROPOSE_EVERY=5`. A lane with more than
  one conversation per task would not line up with tasks, and none of that is changed here.
- **Not run in CI**, like #140's lane: it needs a daemon and the real CLI.


## The four arms (#142): what each one learns, delivers and costs

Ticket #142 runs the standard comparison of `te_bench.mechanism_arms.FOUR_ARMS` natively: the same
free scenario, once per arm, **each arm its own Series** (#141), with the same scripted provider
(`experiments/docker/scripts/native_arms.py`). The arms differ in one thing only -- the native
configuration `te_harness/docker_native/arms.py:arms.native_config()` derives from that arm's own
`EconomizerConfig`:

| arm | `microskills` | `microskills_propose_every` | `code_memory` | the delivery it exists to produce |
|---|---|---|---|---|
| `baseline` | `off` | *(not written: the product default, 3)* | `false` | none |
| `inject-only` | `distiller` | 5 | `false` | Facts, through the Injected Block at the next session's start |
| `code-memory-only` | `off` | 5 | `true` | Relevant Code Memory, after a tool call |
| `code-memory-microskills` | `distiller` | 5 | `true` | both, one prefix each, **one** proposer call |

The two cadences are deliberately different numbers and both are attested: the three learning arms
carry the benchmark's five (`te_bench/mechanism_arms.PROPOSE_EVERY`, read through the arm's own
config, never a literal here), and `baseline` writes **no** cadence at all, so the plugin's product
default of three is what its hooks read (ADR-0006, design D7). An arm whose configuration and
effective settings disagree is refused as `config-override`: `load_config` reads the environment
last, so `session.NATIVE_SETTINGS`' own `TE_CODE_MEMORY=on` would otherwise silently turn Code Memory on
in an arm that reported it off -- the "silent profile substitution" ADR-0006 forbids.

### Commands

```bash
# the whole four-arm attestation, one Series per arm (real containers, ~80 s)
python3 - <<'PY'
import sys; sys.path[:0] = ["experiments", "."]
from te_harness.docker_native.arms import Report
report = Report.run("experiments/.native-runs/arms")
print(*report.paths, sep="\n")
PY

# the same four arms as the Docker suite, with the negative cases of the attestation gate
bash scripts/launch/docker_native_smoke.sh docker/tests/test_arms.py

# the offline half: the arms come from the one source of truth, and one scenario is shared
python3 -m pytest experiments/tests/test_docker_native_arms.py -q
```

The report is written **outside git**, next to the Series it describes:
`<root>/report/report.json` and `<root>/report/report.md` (default root
`experiments/.native-runs/arms/<UTC stamp>/`, which git ignores; `Report(path).write(dir)` puts it
anywhere else). Environment: the same `TE_NATIVE_RUN_ROOT` / `TE_NATIVE_DEADLINE` / `TE_DOCKER_BIN`
as the other Docker lanes, and `TE_NATIVE_ARMS_SCRIPT` to answer with another script module.

### What each attestation means

Every field is read back from a file the plugin, the CLI or the provider wrote; nothing is taken
from the configuration that was asked for.

| Field | Read from | What it means |
|---|---|---|
| `configuration.effective` | `te config show` **inside** each container, archived per session | the settings the hooks actually read, including the cadence; `agree_across_sessions` must hold |
| `configuration.cadence` | the value above, its `source`, and `LiveConfig`'s own default | which number is in force and whether this arm wrote it or it is the product default |
| `counts.tasks` | the driver's own `TASKS` | what the arm was driven with |
| `counts.conversations` | `folded.json` | finished native conversations -- the unit the scheduler counts |
| `counts.proposer_cycles` | each session's `evidence/requests.jsonl` | one request carrying a proposer prompt is one call; cross-checked against the ledger rows that charged one (`cycle-mismatch` otherwise) |
| `counts.tick_positions` | the same two records | where the tick really landed. **Configuring five does not promise calls on tasks 5, 10 and 15**: at `PROPOSE_EVERY=5` the first tick is the fourth finished conversation, so the four arms each made one call, on conversation 4 |
| `trace.sessions` | each session's `native-export.json` and its unified journal under `$VIBE_HOME` | one native conversation, provable without the container |
| `delivery.facts` | the provider's `requests.jsonl` and the plugin's `injection.json` | the Injected Block reached a model request, and `occurrences` says how many times per request (a second prefix would show up here) |
| `delivery.code_memory` | the same request log and the ledger's `code_memory.injected_cards` | the Relevant Code Memory reached a model request, and how many cards |
| `learning_sites` | the host's own artifacts, the mechanisms' saved clocks, `distiller.PROPOSE_EVERY` | `benchmark.md` §3.4's four double-learning sites, each shown **off**: no harness task artifact, each mechanism's clock advanced once per conversation, and no host fold rebound the module global |
| `cost` | the native export (`usage`, and the ledger row it saves) plus `plugin.accounting` | agent usage and proposer overhead, cache **read** and **write** kept apart, injections counted once, `accounting.summarize` reused verbatim |

### The cost, and the two things it will not claim

- **The provider is scripted, and every cost says so** (`cost.basis.paid_measurement: false`,
  repeated in the markdown next to each total). These numbers attest the *accounting* -- agent
  tokens, the proposer's one charge, the injections -- not what a paid campaign would cost.
- **An unknown usage stays unknown.** `agent.effective_tokens` is `null` unless every session is
  priced (`priced_sessions`/`unpriced_sessions` say why), the four token fields are `null` when no
  row states them, and `total_effective_tokens` is `null` if either half is. Nothing is filled in
  with a zero: a zero means "nothing was charged", which is what `baseline`'s proposer row states
  because it made no call.

### What it does not prove

- **No paid model.** The scenario's claims are the ones a scripted provider can ground; a proposal
  citing a ref the digest does not hold is still refused as `out-of-digest`.
- **One file, one check, five tasks.** Enough for one tick at the benchmark cadence and one
  delivery; it is not a campaign, and it establishes nothing about resolve rate or a longer
  workload.
- **Only the four standard arms.** Other profiles (Codex `envfacts+distiller` at ten, the
  historical harness lanes) are untouched and unmeasured here.
- **Not run in CI**: it needs a daemon and the real CLI, like the other Docker lanes.



## The native lane on a SWE-Bench task (#143): one task, the official image, the official grade

`te_harness/docker_native/swebench.py` runs the same real CLI and the same native plugin, but in
an instance's **official SWE-Bench image**, on `/testbed` at its `base_commit`, and grades the
result with the **official** grader (`$TE_SWEBENCH_REPO`: `make_test_spec(...).eval_script` in the
container, `get_eval_report(...)` on the host). It is a port of `te_harness/swebench.py`'s
lifecycle, not a second one: `image_for`, `_reap_exited`, `_activate_project_env`,
`_graded_diff`, `_grade` and `_stop` are inherited; the provider, the Series and the completion
gate are the ones #140/#141 built.

> **The generic Vibe proof (#140/#141/#142) is NOT a SWE-Bench proof.** Those tickets attest the
> plugin, the Series and the four arms inside `python:3.12-slim` on a synthetic checkout, with no
> `/testbed`, no instance `base_commit`, no official image and no official grader. Neither result
> stands in for the other. The qualification, its versions and its measured outcome are in
> `docs/benchmark/swebench-native-qualification.md`.

```bash
# refusals only (needs a daemon; fails, never skips)
bash scripts/launch/docker_native_smoke.sh -k swebench

# the qualification itself: one task end to end, official grading included
PYTHON=<an interpreter with the pinned grader> \
TE_SWEBENCH_QUALIFY=1 TE_SWEBENCH_INSTANCE=psf__requests-2317 \
TE_SWEBENCH_REPO=<site-packages of that interpreter> \
TE_SWEBENCH_GRADING=<host-only grading table> \
TOKENECONOMIZER_SWEBENCH_TASKS=<the driver's task list> \
  bash scripts/launch/docker_native_smoke.sh -k swebench
```

Environment: `TE_SWEBENCH_PULL=0` refuses instead of pulling an absent official image,
`TE_SWEBENCH_PLATFORM` (default `linux/amd64`, the platform the official images are published
for), `TE_SWEBENCH_MAX_CPUS` (clamped to the daemon's own CPUs), `TE_SWEBENCH_NATIVE_DEADLINE`
(the completion gate) and `TE_SWEBENCH_NATIVE_SCRIPT` (another scripted provider). A resolve is
**not** expected: the scripted provider attempts no fix, and the row records what
`get_eval_report` answered -- `resolved: false`, `patch_successfully_applied: true`.


## A SWE-Bench-CL technical sequence (#144): one Series, an attested order, the official grade

`te_harness/docker_native/sequence.py` runs **seven** `psf/requests` instances of
`SWE-bench_Verified` as **one Series** (#141): each task in its **own official image** from its
**own `base_commit`**, one `vibe -p` per task, graded per task by the **official** grader (#143).
The Series' `state/` and `vibe/` persist between tasks; the container and `/testbed` are that
task's own, so no patch carries over and no conversation stands in for another.

```bash
# the free qualification only: no task, no container for a task, no model call
python -m te_harness.docker_native.sequence --qualify --json      # from experiments/

# re-measure every pin inside its official image and refuse any drift (no task runs)
python -m te_harness.docker_native.sequence --attest

# the sequence, and an explicit named resume of the Series it created
TE_SWEBENCH_REPO=<site-packages of the pinned grader> \
TE_SWEBENCH_GRADING=<host-only grading table> \
TOKENECONOMIZER_SWEBENCH_TASKS=<the driver's task list> \
  python -m te_harness.docker_native.sequence --root <run directory>
python -m te_harness.docker_native.sequence --root <run directory> --tasks 3
python -m te_harness.docker_native.sequence --root <run directory> --resume <series run id>

# the Docker suite: refusals, then the qualification (one full run per session)
TE_SWEBENCH_CL_QUALIFY=1 TE_SWEBENCH_REPO=... TE_SWEBENCH_GRADING=... \
TOKENECONOMIZER_SWEBENCH_TASKS=... PYTHON=<an interpreter with the pinned grader> \
  bash scripts/launch/docker_native_smoke.sh -k sequence
```

The curriculum is **pinned** (`workloads/swebench_cl_requests.json`): instance, `base_commit`,
official image, a digest of the instance's grading row, and the digest of the module the sequence
reads -- no test name, no test patch, no gold patch. `psf__requests-1142` is **excluded** and the
file says why: its image carries an untracked `build/`, so the initial-code rule refuses it
`not-at-base`. The rule is not reordered to make the sequence pass.

Contracts are read **on the code each task presents**: before the CLI runs, and again after the
fold, `docker/scripts/native_contract_probe.py` asks the product's own rule
(`CodeMemory.contract_valid` and `CodeMemory.selection`) what would be delivered if a tool call named
the covered file, against that container's `/testbed`. A covered file that moved with the revision
reads **masked** -- no card, nothing erased -- and a task that presents the admitting bytes again
reads **available** and delivers. The harness never decides this with a digest comparison of its
own.

> **Seven tasks give ONE proposer cycle.** `microskills.distiller.update` ticks on
> `now - last_propose >= PROPOSE_EVERY` with `last_propose` starting at -1, so at the attested
> cadence of five the first call lands on the **fourth** finished conversation, then one every
> five. Tasks, finished conversations, proposer cycles, admissions and deliveries are reported
> separately, each from its own record; several cycles need nine or more tasks in one repository,
> which `SWE-bench_Verified` does not offer for `psf/requests`. It does **not** freeze the #136
> value workload, it is **not** a budget authorization (the scripted provider answers every
> request: `paid_measurement: false`), and it promises no useful Code Memory.

Environment: `TE_SWEBENCH_CL_CURRICULUM` (another pinned curriculum), `TE_SWEBENCH_CL_SCRIPT`
(another scripted provider), `TE_SWEBENCH_CL_PROBE` (another probe), `TE_SWEBENCH_CL_TASKS` (a
prefix, for the Docker suite), plus #143's `TE_SWEBENCH_PULL`, `TE_SWEBENCH_PLATFORM`,
`TE_SWEBENCH_NATIVE_DEADLINE`. The measured run, the counts and the comparability limits are in
[docs/benchmark/swebench-cl-sequence.md](../docs/benchmark/swebench-cl-sequence.md).


## The Web-Bench control, in Docker (#146): the historical lane, containerised

> **Superseded framing (#136).** SWE-Bench-CL is the secondary documentary comparison; the principal campaign workload is the 277 TE tasks of [docs/benchmark/te-workload-136/README.md](../docs/benchmark/te-workload-136/README.md).

Web-Bench stays what it has always been here: a **historical, technical control**. It says whether
a mechanism runs at all against a real browser benchmark, and nothing about value on the
operation — that is the SWE-Bench-CL measurement and it is a different lane. What #146 changes is
where the control runs: the agent, the native plugin and the **official evaluator** are now all
inside Docker, with their traces exported before the containers go.

```bash
# the free proof + the lane's refusals (real containers, ~60 s; needs the pinned images)
bash scripts/launch/docker_native_smoke.sh docker/tests/test_webbench_lane.py

# the offline half: the retry rule, the campaign refusal, the bridge refusal, the versions
python3 -m pytest experiments/tests/test_docker_webbench_lane.py -q

# the evaluator image (Node + the Playwright the evaluator shells out to), once per pin set
python3 -m te_harness.docker_native.webbench --build-evaluator

# one bounded REAL run of the official command, in a container, for one task of one project
TE_WEBBENCH_REPO=~/te_data/web-bench \
  python3 -m te_harness.docker_native.webbench --evaluator demo
```

Driving the lane itself uses the same driver as every other lane, naming the Docker runner:
`--adapter webbench --agent vibe --runner te_harness.webbench:DockerVibeWebBenchRunner` (with
`TE_WEBBENCH_REPO` set). `make_runner("vibe")` still returns the historical HOST runner, so no
existing caller starts launching containers by surprise; the Docker lane is asked for by name.

### What is wired where

| Concern | Where it runs | Evidence it left |
|---|---|---|
| the agent | one `Series` conversation per attempt (#141), container per conversation | the CLI's own export, archived under `<series>/exports/<label>/` |
| the attempt's tree | bind-mounted at the **same absolute path** it has on the host | the plugin's `cwd` in `sessions/<sid>.json` equals the path the harness attested (Attested Roots, Read Provenance unchanged) |
| the plugin | the install in the pinned image, one `$VIBE_HOME` for the Series | its own `folded.json`, ledger row, and the digest's read units |
| the harness guard | `pre_tool` only, scripts copied into the mounted `$VIBE_HOME` | its refusal line, written **inside** the container, counted on the host |
| the official evaluator | `node apps/eval/dist/index.js --auto-run --config … --without-local-config` in its own container | the evaluator's own log and its `Started`/verdict lines, parsed by the unchanged `_EvalSession` protocol |

The evaluator container reaches the driver through `host.docker.internal`, so the benchmark's
rendezvous is untouched: `_EvalSession`'s queues, its attempt regex and its verdict rules are the
same code on both paths. Only two seams moved (`agent_endpoint`, `_spawn`), which is why the
containerised lane cannot drift from the benchmark's protocol.

### One learner, and the retry rule is not ours to bend

- **The harness Code Memory bridge is OFF and refused.** `code_memory_after_tool`, or a
  `TE_VIBE_CODE_MEMORY_SOCKET` in the environment, raises `double-learning`: the plugin's own
  `post_tool` → fold → save is the only learning path, and a second one would fold a conversation
  twice. `hooks.toml` in `$VIBE_HOME` carries `pre_tool` and no `post_tool` relay; the absence is
  checked, not commented.
- **Retry rules unchanged.** `TE_WEBBENCH_RETRY` still defaults to 2 and the lane reads it from
  the same variable; `run_task` is the inherited loop, so `resolved_p1` (first attempt) and
  `resolved_p2` (any attempt) keep their meaning. Nothing lowers the cadence: the proof runs five
  finished conversations, `PROPOSE_EVERY=5`, and the tick lands on the fourth fold because that is
  the plugin's rule.
- **A campaign over a retried lane stays refused.** Two attempts per task makes the benchmark lane
  a *multi-conversation* one, and this smoke proves **one** conversation per task. So
  `require_campaign()` / `runner.qualify_campaign()` raise `multi-conversation` unless a
  **distinct** qualification document names `webbench` and a conversation count ≥ the lane's — and
  nothing in this ticket writes one. `runner.qualified` is `False` and every row records
  `webbench_conversations: 2`, `webbench_qualified: false`.

### Versions are attested from what ran

`versions_of_run` reads `vibe --version` **inside the image** and `plugin.json` **inside the
install**, plus the pin fingerprint — never just `vibe_channel: latest` (a report that restates
the channel cannot tell a run at 3.2.1 from one at 3.2.4). An unreadable version is `no-version`,
never a configured number standing in for it. The evaluator
image is pinned by its own block (`pins.evaluator`, `Pins.eval_fingerprint`), so a browser pin
never rebuilds the plugin image.

### What was actually executed, and what it showed

On this machine (macOS, Docker 29.5.2, the pinned `tokeneconomizer-vibe-native` image reused):

- the free proof: 5 conversations, 5 containers, `folded.json` = 5, one ledger row with usage per
  conversation, the guard's refusal written in every container, and the **fifth** conversation's
  own model request carrying the admitted Code Memory exactly once (`occurrences: 1`); a second
  Series beside it held no state;
- the official evaluator, in a container, on the `demo` project's first task: it announced
  `[demo] task-1 1st Attempt Started`, asked the driver for files, ran its browser test and
  returned a verdict (`Task 29.417s Request 0.013s Test 25.936s`). The verdict was a **miss** —
  the scripted agent answered with no files — and that is reported as it happened, not repaired.

### What it does not prove

> **Superseded framing (#136).** SWE-Bench-CL is the secondary documentary comparison; the principal campaign workload is the 277 TE tasks of [docs/benchmark/te-workload-136/README.md](../docs/benchmark/te-workload-136/README.md).

- **Not a Web-Bench score.** The free proof answers from a scripted provider and a one-file
  workspace; the real evaluator run above graded a task the agent deliberately left unanswered.
  Neither is a resolve rate.
- **Not a qualification.** One conversation per task, one project, one task. A campaign needs a
  distinct attested qualification (#148), and this lane refuses without one.
- **Not a paid measurement.** No campaign and no paid model call was made; every cost in this
  lane's reports says `paid_measurement: false`.
- **Not a value measurement.** Web-Bench is the historical control; SWE-Bench-CL is the value
  measurement and this lane says nothing about it.
- **Not portable by assumption.** The evaluator container needs a **built** Web-Bench checkout
  (`apps/eval/dist/index.js`, `rush build --to @web-bench/eval`) and the evaluator image; a
  missing checkout, image or daemon is `no-evaluator` / `no-evaluator-image` / `host-fallback`,
  never a host run. A single-task subset makes the evaluator run in development mode (Playwright
  timeout 2 s, not 30 s) — stricter than a full stream, and the launcher says so.
- **Not run in CI**: like the other Docker lanes it needs a daemon and the real CLI.


## Requirements

- Linux x86_64 with Docker usable without `sudo`, and about 200 GB of disk for the SWE-Bench
  images.
- Python 3.10 or newer, git, and Node.js with npm (for Web-Bench).
- An Anthropic API key and an OpenAI API key. Claude Code and the Copilot CLI bill the first,
  Codex the second.
- The agent CLIs on the host, at the versions the paper used. The harness mounts them into
  each task container.

```bash
curl -fsSL https://claude.ai/install.sh | bash -s 2.1.170          # Claude Code
npm install -g @openai/codex@0.153.1                                 # Codex
curl -fsSL https://gh.io/copilot-install | VERSION=1.0.84-7 bash     # Copilot CLI
```

## Setup

**1. Install and check the code.** Every command after `cd experiments` runs from this directory.

```bash
git clone https://github.com/microsoft/TokenEconomizer.git && cd TokenEconomizer
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[test,baselines]'        # baselines: aider, for the RepoMap arms
cd experiments
python -m pytest tests -q
bash scripts/launch/smoke_test.sh         # every arm wired end to end, with a stub agent
```

**1b. macOS hosts.** The stock `/bin/bash` is 3.2 (2006), and the launchers use `mapfile` and
empty arrays under `set -u`, so they fail on it before planning a cell (`ARM_ARGS[@]: unbound
variable`). Run them with a bash 5, and put GNU `timeout` on PATH: macOS has neither, and the
launchers' billed preflights bound the CLI with `timeout` — its absence turns "the probe could
not run" into "the model serves", and a lane then runs on unchecked credentials
(`te_require_timeout` now refuses at launch rather than guessing).

```bash
brew install bash coreutils
export PATH="/opt/homebrew/bin:/opt/homebrew/opt/coreutils/libexec/gnubin:$PATH"
bash --version | head -1        # 5.x, not 3.2
```

`setsid` is missing there too, so a detached lane is started under `nohup` and its stop hint
names a pid rather than a process group; the lane still outlives the terminal that started it.

**2. SWE-Bench.** Pick a data directory outside the repository, and use its canonical path:
Web-Bench fails every test when reached through a symlink.

```bash
export DATA="$(readlink -f ~/te_data)"
git clone https://github.com/SWE-bench/SWE-bench.git "$DATA/SWE-bench"
pip install -e "$DATA/SWE-bench"          # the official grader, into this venv
python scripts/export_swebench_tasks.py --out-dir "$DATA/swebench"
docker login                              # anonymous pulls are rate-limited
xargs -a "$DATA/swebench/image_tags.txt" -P 4 -n 1 docker pull -q
```

The export writes the task list, the grading file and the list of the 277 task images.

**3. Web-Bench.** The five evaluated projects, built, with the Playwright browser they pin:

```bash
git clone https://github.com/bytedance/web-bench.git "$DATA/web-bench"
( cd "$DATA/web-bench" && npm install -g @microsoft/rush && rush install \
  && rush build --to @web-bench/eval --to @web-bench/calculator --to @web-bench/expressjs \
                --to @web-bench/react --to @web-bench/zustand --to @web-bench/table \
  && cd projects/calculator && npx playwright install chromium chromium-headless-shell )
export TOKENECONOMIZER_WEBBENCH_PROJECTS="$DATA/web-bench/projects"
export TOKENECONOMIZER_WEBBENCH_TASKS="$DATA/webbench_tasks.json"
python scripts/webbench_tasks_from_yaml.py --all    # zustand ships only tasks.yml
python scripts/export_webbench_tasks.py
```

Web-Bench ships `libraries/test-util/test.sh` with CRLF line endings, and the evaluator runs it
with bash: every test then fails with `\r: command not found` and `syntax error near unexpected
token 'elif'`, i.e. a zero that has nothing to do with the agent. Fix it once — the five projects
symlink to this one file:

```bash
python3 - "$DATA/web-bench/libraries/test-util/test.sh" <<'PY'
import pathlib, sys
p = pathlib.Path(sys.argv[1]); p.write_bytes(p.read_bytes().replace(b"\r\n", b"\n"))
PY
```

**3b. pi (optional lane).** `AGENT=pi` needs the managed pi (1.7.0 or newer), an authenticated
provider, and the provider named explicitly — an unprefixed model with no `TE_PI_PROVIDER` is
refused, because it would otherwise be sent to whatever provider the operator's settings prefer,
which is not a cost basis.

```bash
~/.pi/agent/bin/pi --version          # the managed install; a stale npm `pi` on PATH is refused
~/.pi/agent/bin/pi auth check --provider mistral
export TE_PI_PROVIDER=mistral        # the lane pins it into every invocation
```

**3c. Vibe on Web-Bench.** The lane requires the latest stable Vibe, a Mistral API credential
available to Vibe (`MISTRAL_API_KEY` or its system keyring), and a pinned priced model. Each run
records the actual `vibe --version`.
Initially the verified tariff is `deepseek-v4-1-flash-1017` on Mistral's global Standard API
($0.30 input, $0.007 cached input, $1.20 output per million tokens;
[source](https://docs.mistral.ai/inference/pricing), checked 2026-12-06).

```bash
AGENT=vibe MODEL=mistral/deepseek-v4-1-flash-1017 DOMAIN=webbench \
  ARMS="baseline code-memory-only" REPOS=calculator SEEDS=0 LIMIT=4 \
  RUNNER=te_harness.webbench:make_runner bash scripts/launch/main_sweep.sh
```

Remove `LIMIT=4` for the whole 21-task calculator stream. A short pilot verifies execution
and grading; it does not establish token savings. The supported arms are `baseline`,
`baseline-low`, `baseline-medium`, `inject-only`, `code-memory-only`, and
`code-memory-microskills`. SWE-Bench, spiral arms, external scaffolds and subagent exports are
refused rather than run with inactive mechanisms or missing costs.

`TE_VIBE_API_BASE` moves the one line that names the provider endpoint in each task's isolated
Vibe config, and nothing else. It is reserved for the LOCAL pilot
(`tests/drivers/webbench_vibe_local.py`): a scripted OpenAI-compatible provider on loopback
answers the real CLI there, so the lane can be proven read -> digest -> proposal -> admission ->
delivery with no key, no remote call and no spend. Unset or blank, the endpoint stays
`https://api.mistral.ai/v1`, which every benchmark row's tariff and routing are stated against;
set, it is recorded as that row's `routing.base_url` in `run_config.json`, so a row cannot claim
to have routed to Mistral while it talked to loopback.

Each task has its own Vibe home with a pinned provider/model and no operator plugins.
The native `pre_tool` hook relays the common answer-key guard, and `post_tool` relays
Code Memory through the driver's socket. Code Memory observations come from the final attempt's
native session (structured read results, never hook-added text); its workspace is retained
for proof checks. Earlier retry observations are conservatively omitted. Every task export
is retained, and `run_config.json` records the exact tariff and a fingerprint of the current
working files, including uncommitted changes. A run need not use the last commit's code.

A row is priced from the export's `usage`: `input_tokens` (fresh plus cached, so
`cached_input_tokens` is subtracted once), `output_tokens` and `total_tokens`. An optional
`cache_write_tokens` is mapped to cache writes and never subtracted from input, because Vibe
reports a write beside the input rather than inside it; such a row keeps an absent dollar
figure rather than billing the writes at nothing, since the published tariff names no
write rate.

`row.json` keeps `cost_usd_vendor: null` separate from `api_cost_estimate`. The index exposes
`api_estimated_cost_usd`, `api_estimated_overhead_usd`, `api_estimated_total_usd`, source and
verification date. Optimizer calls use the same pinned model and cache-aware curve, so their
effective-token overhead converts at that model's input rate. The summary gives the known
API subtotal and its task count, on all three bases: the compared trajectory
(`sum_api_estimated_*_usd`), the VALID SERIES (`sum_api_estimated_*_usd_valid`) and the TOTAL
KNOWN SPEND (`sum_api_estimated_*_usd_total_known`). Vibe does not use the legacy generic
dollar multiplier, and on that lane the estimate is the cost, so a cell whose trajectory holds
a killed or superseded trial reports the comparable dollars apart from what it really spent.
These are API estimates, not subscription invoices. A missing or inconsistent export stops
the lane rather than filing a zero-cost task.

**4. Keys and paths.** `cp .env.example .env`, then fill it in with absolute paths (the file
does not expand variables):

| Variable | Value |
|---|---|
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` | your keys |
| `COPILOT_PROVIDER_API_KEY` | your Anthropic key again: the Copilot CLI bills Anthropic through its own provider settings, already set in the file |
| `DATA` | the data directory |
| `TOKENECONOMIZER_RESULTS` | where results go, e.g. `$DATA/results` |
| `TOKENECONOMIZER_SWEBENCH_TASKS` | `$DATA/swebench/swebench_tasks.json` |
| `TE_SWEBENCH_REPO` | `$DATA/SWE-bench` |
| `TOKENECONOMIZER_WEBBENCH_PROJECTS`, `TOKENECONOMIZER_WEBBENCH_TASKS` | as exported in step 3 |

For Vibe on SWE-bench, use a grader compatible with the Python interpreter running
the driver. If `TE_SWEBENCH_REPO` points to another environment's `site-packages`,
check the Python minor version and CPU architecture of its native extensions.
The driver builds the first evaluation script before calling Vibe. An unavailable
grader during evaluation leaves `resolved` null. The host allows 15 seconds for
Vibe to export after `TE_TASK_TIMEOUT` expires before stopping it in Docker.

To share a budget across Vibe SWE-bench drivers on a Unix host, set
`TE_VIBE_BUDGET_FILE` to an existing writable JSON file, for example
`{"remaining_cents":355,"task_cents":18,"optimizer_cents":2}`.
Each invocation reserves its full allowance under a file lock and passes that
amount to Vibe's `--max-price`. Unused reservations stay deducted, including on
restart. Subtract earlier spending and leave a margin for in-flight requests
when choosing the initial balance. Vibe checks estimated costs between calls.

**5. One paid task.** Before a full run, check that one task produces a graded row:

```bash
AGENT=claude MODEL=claude-sonnet-5 DOMAIN=swebench ARMS=baseline REPOS=sympy/sympy SEEDS=0 \
  LIMIT=1 DETACH=0 RUNNER=te_harness.swebench:make_runner bash scripts/launch/main_sweep.sh
```

Its `row.json`, under `$TOKENECONOMIZER_RESULTS/claude_swebench_sonnet5/baseline/sympy_s0/`,
should show `num_turns` above zero, token counts, and a `resolved` value.

## Running the paper's experiments

`main_sweep.sh` runs Claude Code, the Copilot CLI and pi, `codex_ab.sh` runs Codex. Each command
below is one lane, one agent and model on one benchmark: every arm it names, on every
repository or project, with seeds 0, 1 and 2. A lane runs in the background and prints where
its log is and how to stop it, so the commands in a loop run in parallel. Run a command again
to resume a lane: a cell whose trajectory is complete and clean is skipped (`SKIP_DONE=1`,
decided on `aggregate.py`'s state line, not on a count of `row.json`), and an interrupted cell
is relaunched from the beginning with an empty series root (`RESTART=1`), its old trials
archived under `<tree>/_restarts/` — see *Reading a Web-Bench comparison honestly* below.
`DRYRUN=1` prints a lane's plan without running it, and `DETACH=0` keeps it in the foreground.

The arms, by the names the paper uses:

| Arm | In the paper |
|---|---|
| `baseline`, `baseline-medium`, `baseline-low` | default execution at high, medium and low effort |
| `rtk`, `repomap` | the fixed strategies RTK and RepoMap |
| `trimech` (`codex-trimech` on Codex) | TokenEconomizer |
| `trimech-rtk`, `trimech-repomap` (`codex-trimech-…`) | TokenEconomizer+RTK, TokenEconomizer+RepoMap |
| `inject-only`, `untool-only`, `spiral-only` | micro-skills, tool pruning and the failure-loop guard alone |
| `trimech-web` | TokenEconomizer on Web-Bench, whose streams are short |
| `code-memory-only`, `code-memory-microskills` | Code Memory alone, then Code Memory with the micro-skills arm — see below |

**SWE-Bench: Table 1, Figures 1(b) and 5, and the ablation in Table 2(a).**

```bash
SWE="baseline baseline-medium baseline-low rtk repomap trimech trimech-rtk trimech-repomap"
for MODEL in claude-sonnet-5 claude-opus-4-8; do
  AGENT=claude MODEL=$MODEL DOMAIN=swebench ARMS="$SWE inject-only untool-only spiral-only" \
    RUNNER=te_harness.swebench:make_runner bash scripts/launch/main_sweep.sh
done
AGENT=copilot MODEL=claude-sonnet-5 DOMAIN=swebench ARMS="$SWE" \
  RUNNER=te_harness.swebench:make_runner bash scripts/launch/main_sweep.sh
for MODEL in gpt-5.6-terra gpt-5.6-sol; do
  MODEL=$MODEL DOMAIN=swebench \
    ARMS="baseline baseline-medium baseline-low rtk repomap codex-trimech codex-trimech-rtk codex-trimech-repomap" \
    RUNNER=te_harness.swebench:make_runner bash scripts/launch/codex_ab.sh
done
```

**Web-Bench: Table 2(b).** The same agent–model settings as on SWE-Bench.

```bash
for MODEL in claude-sonnet-5 claude-opus-4-8; do
  AGENT=claude MODEL=$MODEL DOMAIN=webbench ARMS="baseline trimech-web" \
    RUNNER=te_harness.webbench:make_runner bash scripts/launch/main_sweep.sh
done
AGENT=copilot MODEL=claude-sonnet-5 DOMAIN=webbench ARMS="baseline trimech-web" \
  RUNNER=te_harness.webbench:make_runner bash scripts/launch/main_sweep.sh
for MODEL in gpt-5.6-terra gpt-5.6-sol; do
  MODEL=$MODEL DOMAIN=webbench ARMS="baseline codex-trimech" \
    RUNNER=te_harness.webbench:make_runner bash scripts/launch/codex_ab.sh
done
```

**Security benchmarks.** The CredData and ReposVul task sets (`workloads/creddata.json`,
`workloads/reposvul.json`) and their adapters are included, but this harness does not run or
grade them.

Every arm, the baseline included, runs behind an answer-key guard that blocks the benchmarks'
public answers on GitHub. The rtk binary is downloaded into `$DATA/scaffolds`.

### The pi lane: what it refuses, and what stops a series (ticket #71)

The pi lane (`AGENT=pi`) reports what it actually ran, and stops rather than degrade. Read a
failed cell's log for these, and filter rows on the flags below before quoting any number.

**Refused at launch, never silently substituted.**

- `PI_BIN` names the binary; when it is set it is used EXACTLY. A `PI_BIN` that does not exist
  or is not executable is an error — the lane does not fall back to the managed install or to
  `PATH`. Unset it to get the managed install (`~/.pi/agent/bin/pi`) first, then `PATH`.
- The provider is pinned, not guessed. `TE_PI_PROVIDER`, or the vendor prefix of the model id
  (`mistral/deepseek-v4-1-flash-1017`), must name it; an unprefixed id with no
  `TE_PI_PROVIDER` is an error, which is what the DeepSeek lane (`deepseek-v4-1-flash-1017`)
  hits first. A model that is a routing directive (`auto`, `agent`) is refused too: it is not a
  cost basis.
- The CLI must support `--agent-dir` (pi 1.7.0 or newer); an older `pi` is refused at
  construction with the versions named.
- A launch-level refusal inside a task's stderr (`Unknown provider`, `Model not found`, `No
  auth for provider`, authentication/401) is raised as a configuration error instead of being
  filed as `resolved: false`.

**Recorded, so the effective configuration is verifiable after the fact.** Every run directory
keeps `run_config.json`, which on this lane carries a `pi` block — `binary`, `cli_version`,
`provider`, `model`, `thinking` — next to the historical `model`, `effort`, `agent_bin` and
`routing.base_url` fields. That block is the authority for what a task was billed to; the
shared fields cannot say which provider the CLI was pinned to.

**Stops the series, with a diagnostic, before the task runs.**

| Failure | What happens |
|---|---|
| The answer-key guard cannot be armed (missing `guards/pi_hooks.mjs`, a file node cannot parse, or a guard that no longer refuses its fetch-shaped probe) | `NetGuardNotArmed` is raised before the agent is launched. An unguarded row grades an agent that could read the benchmark's own spec, so the command is never launched and the series stops. This applies to EVERY arm, the historical ones included. |
| A Code Memory arm's channel cannot be installed or answers no probe | `CodeMemoryChannelNotArmed` is raised and the series stops. This is a DELIVERY failure, not an absence of applicable Code Memory: an arm with `code_memory=off` opens no channel at all, and an armed channel that has simply injected nothing yet (`code_memory_channel_installed: true`, `code_memory_after_tool_calls: 0`, `cards_injected: 0`) is a normal empty result. |

Both surface as a non-zero `run_experiment.py` exit with the reason, so `main_sweep.sh` prints
`FAILED <arm>/<repo>/s<seed>` for that cell; re-running the same launcher command retries it.

**Accounting: a floor is labelled as a floor.**

| Row field | Meaning |
|---|---|
| `usage_incomplete` + `usage_incomplete_reason` | The token counts are a LOWER BOUND. Set when a `turn_end` stated no usage, when the segment was stopped by `TE_TASK_TIMEOUT` or the spiral guard, when pi was killed by a signal before reporting its last turn, or when no turn completed at all. `aggregate.py` counts these separately (`n_usage_incomplete`). |
| `cost_usd_vendor` | The vendor's own dollar figure (pi reports its cost per turn). `null` means NO turn reported one — unknown, never zero. |
| `cost_usd_vendor_incomplete` | `true` when only some turns reported a cost: the figure is a lower bound on dollars while the token counts are complete. |
| `net_guard_blocks`, `net_guard_installed` | On this lane `net_guard_installed` is always `true` on a row that exists (an unarmed guard stops the series instead); `net_guard_blocks: 0` is therefore a guard that never fired, not a guard that was absent. |

Three cost states stay distinct on this lane, and no absent measurement is read as zero:

- **known** — `cost_usd_vendor` is the vendor's own figure, and the token counts of a completed
  segment are exact;
- **estimated by the native rule** — a between-task side call (proposer, judge, nudge writer)
  whose stream reported no completed turn comes back as `None` to the mechanisms, which then
  price it with `pricing.runner_effective_or_approx` (prompt at x1, reply at x5) instead of
  booking a free call. That estimate is a mechanism's `optimizer_tokens`, so it is charged
  like any other overhead;
- **unknown** — `cost_usd_vendor: null` on a task that ran. `aggregate.py` reports it as
  `vendor_cost_missing` (this lane is not on its exempt list), so a cell whose dollars are
  unknown is visible as such rather than summed as $0.

The vendor's dollars are never inferred from the token counts here, and `usage_incomplete`
never lowers a figure silently: it labels the bound and `aggregate.py` counts the row in
`n_usage_incomplete`.

## Code Memory on the historical benchmark (ticket #29)

Code Memory is evaluated on this same harness, not on a benchmark of its own. FOUR arms compare
(ticket #74), all registered in `te_bench/arms.py` and selectable with `--arm` like any other —
or as one preset, `ARMS=four-arms` through the launcher:

| Arm | What it activates | `mode` |
|---|---|---|
| `baseline` | nothing (unchanged: it is the historical naive cell) | `standalone` |
| `inject-only` | micro-skills alone, at its historical parameters (unchanged) | `manual4` |
| `code-memory-only` | Code Memory alone | `standalone` |
| `code-memory-microskills` | Code Memory plus micro-skills, at `inject-only`'s own parameters | `manual4` |

Same tasks, order, agent, model, budgets and seeds in all four; tool pruning and the loop guard
are OFF in every one, so against `baseline` the only difference is which mechanism is active.
The two arms that activate Code Memory read ONE settings dict (`CODE_MEMORY` in
`te_bench/mechanism_arms.py`), so neither can retune Code Memory behind the other's back, and the
combined arm's injection parameters ARE `inject-only`'s, so the difference between the third and
fourth arms is micro-skills and nothing else.

**One cadence for the three learning arms (ticket #74).** The plugin has a single proposer
cadence, `microskills_propose_every`, and its one call proposes both kinds. The benchmark used
to run the two: micro-skills at the historical five, Code Memory at the plugin's own default of
three — two cadences inside one comparison, and, in the combined arm, two proposers. Both are
gone. `PROPOSE_EVERY = 5` in `te_bench/mechanism_arms.py` is the ONE cadence, read by both
settings dicts:

- **five is the historical benchmark cadence, and it stays configurable**: it is an ordinary
  integer of the same native knob, and a 20-21-task Web-Bench stream still fires it on the
  fourth, ninth, fourteenth and nineteenth tasks. `inject-only` is therefore unchanged.
- **the deviation this records is against the PLUGIN's default of 3** (one real session per
  tick). A Code Memory arm cell measured at 3 is NOT comparable to one measured at 5, so a
  reference measured before #74 must be RE-RUN with the common parameter rather than compared
  against the new arms. Every row records the settings it ran under in
  `row.json -> code_memory_config`.
- **the events are real, not nominal**: `cadence` only means something if a tick fires, which is
  what `tests/test_code_memory_four_arms.py` drives through the same checkout's distiller (the
  first cycle lands on the fourth task of a stream, one early, as the plugin documents).

**One proposer in the combined arm (ticket #74).** `code-memory-microskills` used to run two
proposers on the same tick — micro-skills' own and Code Memory's — and was charged for two. It
now shares the product's ONE proposer, `tokeneconomizer/code_memory/fold.py::SharedProposer`, the
same object the plugin's fold uses: one call, both contexts (native Facts and Code Memory), an
independent cap of `MAX_CANDS` per kind, each kind's own admission, and the plugin's own error
handling. The facade folds Code Memory first and publishes its stock to the shared proposer, then
the micro-skills fold makes the single call — the plugin's own fold order — so the call proposes
Code Memory on the digest the task just absorbed.

Its cost is counted ONCE, on the basis the reports sum: the task's `optimizer_tokens`, by the
fold that paid it. Nothing is split and nothing is copied — the Code Memory row states where the
money went rather than a second number:

| Where | What it says |
|---|---|
| `row.json -> optimizer_tokens` | the ONE charge for the tick (per task; `aggregate.py` sums these) |
| stream `shared_proposer` | `kind` (`shared` / `native-only` / `failed` / `none`), `called`, `failed`, `tokens`, `counts` per kind (`proposed`, `admitted`, `dropped_by_cap`, `rejected`), `charged_to: optimizer_tokens` |
| stream `code_memory.proposer_tokens` | the Code Memory stage's OWN spend: `0` in combined mode, because it makes no call — never a sum with the shared figure |
| stream `code_memory.shared_proposer` | `charged_to: optimizer_tokens`, so a zero is not read as free |

`kind: native-only` is a real outcome, not a failure: the product declines the shared path when
the Code Memory digest has no retained observation to propose on yet (the offline stub names no
checkout, so it is always `native-only`), and the micro-skills proposer then calls alone — one
call for the tick either way. `kind: failed` means the side call raised: its cost is UNKNOWN and
reported as `null`, never as a free call, and the cadence still advances so a permanently broken
proposer is not retried at every task.

**Configuration actually used.** `CodeMemoryConfig` (`tokeneconomizer/config.py`) carries the
plugin's native settings — `max_cards` 4 and `max_tokens` 300, which is the whole allowance of
ONE conversation, and a task is one conversation — plus `propose_every`, which the arms set to
the benchmark's one cadence (see above). Every row records the settings it ran under in
`row.json -> code_memory_config`; `run_config.json` is the harness's and knows nothing of a
mechanism it does not implement.

**What the arms do.** The facade builds `te_bench/code_memory_stage.py::CodeMemoryStage`, which
drives the real `tokeneconomizer/code_memory` cycle and nothing of its own:

- after each task, the finished transcript is folded into the real Code Memory state (proposer,
admission, proofs, lifecycle) and the proposer's spend is charged to that task's
`optimizer_tokens`. A Web-Bench TASK is several ATTEMPTS, each in its own physical tree
(`ws-attempt1`, `ws-attempt2`, no Git metadata), so the fold is per attempt and the cadence is
per task -- see "The attested attempt" below;
- during a task, the block is delivered by a per-tool-call hook, never as a task prefix: after
an EXECUTED tool call that names a file or a symbol a Code Memory covers, and nothing before that
(`injection_prefix` stays empty on `code-memory-only`);
- a series is repository/project × agent/model × arm × seed, and its state is the cell the
driver hands the facade, under `code_memory_state/` (`--fresh` starts it empty, and the launcher
always passes `--fresh`). Two arms, two seeds or two models cannot see each other's state, and
one series spans tasks whose containers and revisions differ;
- proofs are verified against the revision the agent actually saw, at admission and again at
delivery, so a Code Memory whose file or symbol changed under it is not given. A task whose
revision the runner does not state admits nothing, because an unverifiable proof proves
nothing. Which revision that is comes from the harness's attestation, never from the `cwd` a
hook happens to report;
- a series learns only from the tasks it folded, in stream order: no future task, and no
reference patch, is ever read.

**The attested attempt (ticket #73).** A Web-Bench workspace is not a checkout: it is the
evaluator's file map written into a plain directory, one per attempt, with no `.git` anywhere.
Two attempts of one task are therefore two physical roots, and `src/app.js` in each is a
different file. Nothing about that is derivable from a directory name, a remote or a hook's
`cwd`, so the driver ATTESTS it (`te_bench/attempt_context.py`,
`docs/adr/0005-attested-benchmark-workspaces.md`): before an attempt runs, the runner tells the
Code Memory stage its id (`<task>#attempt<N>`), the real path of its tree, its own transcript and
(on the pi lane) the store its read-time captures go to. From that:

- each attempt keeps its own transcript beside the historical aggregated transcript.jsonl,
which is unchanged (every attempt, every segment, in the order the CLIs emitted them). On the
pi lane that transcript is pi's OWN session file, `session-attempt<N>.jsonl`: the lane sets
`PI_SESSION_FILE` to it and drops `--no-session`, so the agent records the attempt itself and
the harness reads exactly what it wrote. Nothing is reconstructed from the event stream -- a
transcript built from the stream would be the harness's account of the attempt, not the
agent's, and ticket #76 forbids it. A session the agent failed to write stops the task's
learning with `native-transcript-lost` instead of folding an empty conversation; on the Claude
Code and Copilot lanes the attempt's file is its own lines, because that is already their
shape;
- an event is bound to the ACTIVE attempt. A payload naming a tree the attempt does not own is
an event of another attempt: the measurement is invalid and the series stops with a diagnostic
(`CodeMemoryMeasurementInvalid`), never filed as a verdict. A payload naming none -- the Pi relay
carries no path -- binds by attestation alone, which is exactly why the `cwd` a host reports is
never enough to say where a read happened;
- one task is one fold, however many attempts it took: one digest unit per attempt, absorbed in
the order they ran and against the tree each read happened in, then ONE native fold that
advances the cadence and ticks the proposer. Learned state does not move between the attempts of
a task, and each attempt -- a new conversation -- gets the whole 4-card / 300-token allowance,
through the same mechanism that gives it to a new task: no arbitrary reset, and a compaction is
not a new conversation;
- a whole contract is validated in ONE cited attested root -- the tree the cited observations
were read in -- and delivery is then checked against the LAST executed attempt, never a silent
fallback to an earlier one. A task with no usable final root, or whose capture store the wiring
lost, is NOT learned from: the row says which (`code_memory.skipped`), the stock is left as it
was, and the benchmark row keeps its own verdict;
- a proof that needed a capture the wiring never stored is refused and never re-read late,
while independent proofs stay evaluable;
- the digest is the product's, unchanged: one attempt is one digest session, so its own
per-session character budget and its window of newest sessions apply as they do for any plugin
session. The harness caps nothing a second time and reorders nothing -- the attempts of a task
are absorbed in the order they ran.

A runner that attests nothing keeps the historical rule: the offline stub names no checkout, so
its hook is given no revision, and it proves the channel rather than a delivery.

**Running one arm.** The offline command below needs no Docker, no dataset and no key: it
proves the channel end to end (the stub's synthetic task names a file and the arm's hook is
called for it).

```bash
python scripts/run_experiment.py --arm code-memory-only --agent claude --repo pydata/xarray \
  --seed 0 --adapter swebench --tasks-file "$TOKENECONOMIZER_SWEBENCH_TASKS" \
  --workload workloads/swebench.json --results-root /tmp/te_code_memory --runner stub --fresh
```

A PAID cell is the same command with `--runner <module:factory>`, or the same arms through
the launcher — `main_sweep.sh` plans any registered arm named in `ARMS=`
(`DRYRUN=1` prints the plan and its estimate first, and is free):

```
DRYRUN=1 AGENT=claude MODEL=claude-sonnet-5 DOMAIN=webbench LIMIT=1 SEEDS=0 REPOS=zustand
  ARMS=four-arms RUNNER=<a runner with the channel>
  bash scripts/launch/main_sweep.sh
```

`ARMS=four-arms` is the preset the ticket asks for: `sweep_plan.py` expands it to the registry's
own four arms, in comparison order, so a campaign cannot quietly run three of them. A Code Memory
arm — and therefore the preset — is refused at PLAN time on `DOMAIN=swebench`, which cannot
deliver the hook, instead of enumerating cells the driver would exit on.

`te_harness.webbench` delivers the channel, so the Code Memory arms run on Web-Bench with a real
per-call delivery; `te_harness.swebench` does not yet, and the driver refuses it there rather
than filing rows with no injection — see the limits below.

**Compatibility limits — read before planning a campaign.**

| Limit | What it means |
|---|---|
| `te_harness.swebench` does not deliver the hook yet | Its agent runs INSIDE the task container, where this repository's Code Memory is not importable and the series' state is not mounted, so the driver REFUSES a Code Memory arm on that lane instead of filing rows with no injection. `te_harness.webbench` runs its agent on the host and does deliver it (next row). |
| How Web-Bench delivers it | The lane registers a `PostToolUse` hook in the agent's own settings file (`$HOME/.claude/settings.json`, or `$COPILOT_HOME/settings.json` on the Copilot lane) which relays each executed call to the driver's Code Memory over a private unix socket; the block lands after that tool's result. The row carries `code_memory_after_tool_calls`, `code_memory_injected_chars` and `code_memory_channel_installed` — filter on the last before quoting an arm, and on `code_memory_after_tool_calls > 0` on the first task that reads a covered file. One half is now live, not assembled: `experiments/scripts/code_memory_copilot_probe.py` (Copilot 1.0.119, 2026-12-02) watched the CLI invoke the registered `postToolUse` entry on BOTH tool calls of a task (`view` and `bash`), and append its `additionalContext` to that tool's result — `Tool "view" succeeded. Additional guidance from postToolUse hooks: …` — carrying a random nonce only a delivered block can reveal. No matcher is registered, so every call type reaches it; on this lane that is now measured rather than argued. What the probe had to fix first is worth knowing before reading any earlier Copilot row: this CLI validates `timeout` as a NUMBER, and the string `"60"` Claude Code accepts made it reject the WHOLE settings document — the network guard's entry with it — so a lane whose hooks were never armed looked like one whose hooks never had to fire. The CLAUDE half still rests on the file rather than a live run: `PostToolUse` with the nested handler list is what the guard already arms there (live, 2026-09-08), and `docs/PLUGIN.md` §3 records its `additionalContext` reaching Claude Code's model (2.1.286, 2026-09-30) — but this registration was never run on that CLI: the development machine has no Claude Code subscription (the CLI is there, the credentials are not). Assembling two verified halves is not a verified whole. |
| A Code Memory task HOLDS its checkouts until its fold has run | The fold verifies each proof against the tree the read happened in, so an attempt's workspace cannot be deleted at the verdict: it is held, and released once the fold has taken it -- at the next task's start, and at `end_stream` for the last one (`WebBenchRunner.release_workspaces`). `code_memory_workspace` still names the LAST attempt. Every other arm deletes at the verdict as before, and `TE_KEEP_WORKSPACES=1` keeps the trees for all arms with nothing released. |
| Each attempt is attested and measured on its own | One attempt is one tree, one transcript and one conversation: `transcript-attempt<N>.jsonl`, `<task>#attempt<N>`, its own captures under `<cell>/code_memory_captures/`, its own Code Memory allowance, and `row.json -> code_memory_attempts` naming all of it. An event that cannot be bound to the active attempt stops the series (`CodeMemoryMeasurementInvalid`); a task whose final tree is gone, or whose captures the wiring lost, is not learned from and reports why. |
| A series' stock and captures live in its cell | `<cell>/code_memory_state/<key>.json` and `<cell>/code_memory_captures/`, so two projects, arms, seeds or models never share a stock. A fold discards a task's captures once it has taken them; the captures of a failed fold are kept, because only a read-time capture is evidence. |
| The stub is a channel check, not a measurement | It runs no agent and names no checkout, so its Code Memory counters read 1 call and 0 cards: it proves the wiring, never a delivery. |
| The workspace must be a host checkout at the agent's revision | `code_memory_workspace` on the row is where proofs are verified. A container lane must map its own paths to workspace-relative ones in the calls it reports; otherwise detection rejects the path as outside the workspace and nothing is delivered. |
| Pi lane: Web-Bench only, baseline arms today | `AGENT=pi` runs the pi coding agent on Web-Bench (`te_harness/pi.py`, `PiWebBenchRunner`), with its guard and this Code Memory channel relayed through an extension (`te_harness/guards/pi_hooks.mjs`) because pi has no settings-file hook. Three limits are deliberate and refuse rather than degrade: no SWE-bench pi runner (a `pi` request there is an error), no external scaffold (rtk registers a per-agent hook file), and no spiral arm (`te_bench.nudge_guard` has no pi stream adapter, so a `trimech`/`spiral` arm would run inert). A pi trial is at least 1.7.0 — `--agent-dir`, which isolates each task's config and auth, is rejected by older builds — and it pins the provider with `TE_PI_PROVIDER` (`pi auth` supplies the credential). Because the CLI reports its own per-turn cost, a pi row's `cost_usd_vendor` is the vendor's figure rather than an estimate. A launch refusal or an accounting flag is explained in "The pi lane: what it refuses, and what stops a series" above. One consequence for reading a `trimech` row here: the lane loads only pi's four builtin tools, all of which are protected, so the UNTOOL rung has nothing it may drop and a pi `trimech` arm is injection + spiral in practice -- `trace.catalog_sources` reads the `toolsAdded` list the stream carries, so the row's catalog is real and this shows up as an empty prune rather than as a silent no-op. |
| Codex is refused | Code Memory has no Codex delivery channel the plugin verifies, so a Codex `code-memory-*` arm raises at construction rather than passing for a Code Memory result. |
| A single-file project cannot carry Code Memory | A Code Memory is proved by the hash of the bytes its read returned, and admission re-hashes that file in the tree the task ENDED in. A task that rewrites the file it read therefore invalidates its own claims, and a project whose only source file is the one every task edits admits nothing: Web-Bench `calculator` ships one `src/index.html`, the 2026-12-07 `code-memory-only` cell submitted 16 candidates, and all 16 were refused. HTML has no declaration grammar either, so a cited `symbol` falls back to a whole-file proof and any edit to the page refuses it -- reported as `no-declaration-proof`, not as `stale-proof`, since no code change explains it. Measure on a multi-file project whose language has declarations (`table`, `react`, `zustand`, `expressjs`) and keep `calculator` as a declared negative control: 0 facts is its expected result, not a failed run. |
| One proposer ticks in `code-memory-microskills` (ticket #74) | The combined arm shares the product's own `SharedProposer`: ONE call proposes both kinds, and it is charged once, to `optimizer_tokens` (see "One proposer in the combined arm"). A cell measured BEFORE #74 paid two cadences and cannot be compared with a current one — re-run it. |
| Parity is of the COMPONENTS, not of the delivery path | The parity test (`tests/test_code_memory_parity.py`) compares prompts, learned state, proofs, injection text and costs against the same checkout's product, driven over the same saved state. What it does NOT compare, and what no benchmark claim may assume: the TRANSPORT differs (the block reaches the agent through each CLI's own hook and a private unix socket, where the plugin calls its own hook in-process), and the CADENCE is per benchmark TASK where the plugin's is per real SESSION. A benchmark row therefore measures the mechanism on the harness's clock, not the plugin's, and neither difference is corrected for. |

Vibe Code Memory attempts attest `vibe-export-attempt<N>-*/session` relative to the task run
directory and use each attempt's checkout. The native export stays after workspace cleanup and
its structured read effects supply evidence; keep workspaces with `TE_KEEP_WORKSPACES=1` when a
replay needs the original trees. From this branch on, `te_harness/swebench.py` logs the WHOLE
proposer reply in `optimizer_calls.jsonl` (the authorized #95 "log enough to replay" change, not
a protocol change): `response` in logs written from this SHA on is longer than the
4 000-character prefix stored in the historical (pre-#95 / #102) corpus, while the field names
and `response_chars` semantics are unchanged and `truncated` still means
`stop_reason == "max_tokens"`. Historical aggregate `transcript.jsonl` is still used for
grading. Missing, unreadable, or misattributed native Vibe data stops measurement before the
proposer, while a readable session can have no eligible reads. The 2026-12-06 Calculator export
at 3068d6e lacks these native artifacts and remains historical.

**Reading the result.** `row.json` carries `code_memory_config`, the paid proposer cost in
`optimizer_tokens`, and -- on a runner that attests its attempts -- `code_memory_attempts`: the
series, the task, how many attempts ran, and for each one its id, its real root, its transcript
and whether it attested a capture store. The per-task Code Memory counters (`facts`, `injectable`,
`stale_facts`, `after_tool_calls`, `cards_injected`, `proposer_tokens`, `workspace`, `attempts`,
the `ledger` and `capture` records below, and `skipped` / `invalid` when the task taught nothing)
ride the stream row
in `_streams/<repo>__<mode>__stream.jsonl`, exactly as `manual_facts` does on the historical arms.

The top-level Code Memory counters are RUNNING TOTALS of the series (`proposer_tokens` is what the
series spent so far, not what this task did), so they are read as the series' last value and
never summed down a column — `aggregate.py` says so when it reports them. Each line is flushed
as it is written, so a cell that ends before its last task keeps every finished task's line, and
the refusal reasons with it; `row.json` carries no ledger. What ONE task did is
`code_memory -> ledger -> per_task` (ticket #74):

| `ledger.per_task` key | What it counts |
|---|---|
| `proposals` | candidates this task's cycle submitted to admission |
| `admitted` | how many admission took (a new entry, or a revision of one) |
| `refusals` | the rest, by the product's own reason (`out-of-digest`, `duplicate`, `stale-proof`, `no-declaration-proof`, ...) |
| `cards` | cards actually DELIVERED to the agent's calls during this task |
| `injected_tokens` | the context those cards cost (`(len(block) + 3) // 4`, the product's own basis) |
| `proposer_tokens` | the paid figure charged to this task -- the same number as the row's `optimizer_tokens` |

`ledger.cumulative` states the same keys for the whole series, so a report never has to add the
per-task figures up to know both: the per-task ones sum EXACTLY to the cumulative ones (that is
asserted). A task whose fold proposed nothing reports zeros rather than repeating the previous
cycle, and validity (`skipped`, `invalid`) is stated only on the task it applies to.

What the READ-TIME CAPTURE and its fold actually produced is `code_memory -> capture` (ticket #174),
and it is a different question from the two above: a capture that became an observation is
evidence, never an admission and never a delivery. `unit` says what every count below is in -- one
observation, meaning one declaration of one file version covered by one stored window or by
several between them -- and `state` says which case the task is:

| `capture.state` | What the review found |
|---|---|
| `observed` | observations reached the digest (`observations` > 0, `digest.retained` > 0) |
| `not-in-digest` | observed and dropped by the session's own 16 000-character budget |
| `capture-refused` | the hook or the capture refused it, by name (`refused`, `hook_refusals`) |
| `capture-absent` | the lane weighed the result and no capture was stored (`capture-missing`) |
| `capture-lost` | the harness armed a store for the attempt and it was gone at the fold |
| `host-read` | the host's own reader answered the reads; the recovery lane weighed nothing |
| `no-eligible-read` | nothing was weighed and no read reached the digest |
| `n/a` | the task reached no fold of a capture lane (`frozen`, unattested runner, a skip) -- with the reason in `limits` |

`observations` counts both kinds apart (`whole`, `assembled`, `fragments`), `symbols` names the
declarations the session's reads stated -- counted over EVERY read, so a symbol the budget evicted
is still named -- `captures` and `hook_refusals` are what the hook left before the fold, and
`digest` is `reads`/`units`/`retained`/`evicted`/`charged` for the task's sessions. `symbols` and
`digest` are the BENCHMARK's measurement, not the product's: `te_bench/code_memory_measures.py` reads
them from the two functions the product already exports (`digest.session_unit`'s `measures` and
`observation.reads`), because #121 and #152 forbid changing the product, its cadence, its digest or
its contract for a benchmark's needs. `digest.session_unit` publishes retention and says nothing
about symbols; `Distiller.absorb` takes no `measures` argument. A second fold per attempt is what
that costs, and it is the price of measuring without bending the thing being measured. `observations`, `whole`, `assembled`,
`fragments` and `refused` are the fold's existing `code_memory.recovered` record, summed over the
task's attempts; `capture-missing` and `capture-lost` keep the absence and loss diagnostics that
were already the product's. `limits` states, on every folded task
and for the case at hand, what the counters cannot settle: a successful fold DISCARDS its capture
store and the digest keeps only its 8 newest sessions, so the record is what the fold had at the row
and nothing re-reads it later. `code_memory.capture` is a read: asking for the row twice returns the
same record.

What DELIVERY did is `code_memory -> delivery` (ticket #174), and it is the third question -- the one
`cards_injected` answers with a number and this answers by case. `unit` is `card` (one admitted
entry handed to one call after a mention), and `state` says which silence, if any, the task's calls
brought:

| `delivery.state` | What the review found |
|---|---|
| `delivered` | at least one card was handed over (`cards` > 0, `chars` > 0) |
| `no-mention` | the calls named no file or symbol the stock could cover |
| `nothing-injectable` | a mention resolved and nothing the stock holds was deliverable (a contract no longer verifies, nothing covers the name) |
| `allowance-spent` | this conversation's card or token allowance was spent before the call came |
| `unattributable` | a call named a tree no attested attempt answers to, so nothing it mentioned could be proved |
| `n/a` | no call reached the relay at all -- N/A with its limit, never a zero: a conversation that made no tool call and a channel that never carried one leave the same record |

`calls`, `mentions` (calls that named something) and `silent` (the reasons, counted) say how the
state was reached; `chars` is the delivered block's own length, which is NOT the tokens the agent's
turn cost. `delivery` and `capture` are read apart on purpose: a capture that folded into an
observation is evidence, and a card a call was given is a delivery. `row()` is a read here too.

The chain those three records are read along is proven offline, through the historical Vibe lane's
own entry point and its own relay: `te_harness.vibe_swebench:make_runner` builds the lane, the
command it registers in the Vibe home (`hooks.toml`, `post_tool`) records the read at the instant
the result is presented, the fold proves it, a hand-written proposer answer is admitted, and a LATER
task's ordinary call is answered with that entry's own text over the same socket -- with a second
candidate refused by name and never delivered (`experiments/tests/test_delivery_174.py`). No
container, no CLI, no model call.

The frozen development window of that measurement is `te_harness/window_preflight.py` (#197), and
its committed package is `docs/benchmark/xarray-window-174/`: `pydata/xarray` positions 12 to 21 of
the TE manifest, in order, baseline and Code Memory only, seed 0, on this lane in `--development`.
It plans and preflights and launches nothing (a paid series needs its own approval), and its
preflight writes under its own roots only:

    PYTHONPATH=experiments:. python -m te_harness.window_preflight

The window is named by `--positions 12-21`, which is the selector `Selection.positions` reads; the
preflight's `--dry-run` is #184's blank launch, so the plan and the execution it prepares may share
one pair of roots.

The lane that runs the agent on the host adds its delivery's own three, on the stream row too:
`code_memory_after_tool_calls` (hook payloads answered), `code_memory_injected_chars` (characters
of Code Memory delivered) and `code_memory_channel_installed` (the hook answered the installer's
probe). Read them together: a cell with 0 calls on `code_memory_channel_installed: true` was
given nothing to deliver, while `false` means the delivery never had a chance.
Cost and resolve rate are read separately (`aggregate.py`, `compare_arms.py`), paired by
project, task and repetition id, and never pooled across agents or models.

**Not a reference: the offline digest benchmark.** `experiments/scripts/code_memory_digest_measure.py`
(an offline digest harness) is DEPRECATED: it is not maintained, and it must not be used as a
reference for Code Memory. Code Memory's evaluation is the historical benchmark described here. No
conclusion may be drawn from the offline stub either.

## The warm-stock mode (ticket #106) — offline preparation, and one bounded seed-0 pilot

A distinct, opt-in benchmark mode validated on 2026-12-07: reuse of a Code Memory stock
produced natively, measured against a no-injection baseline on identical starting code.
Without its flags nothing changes — the historical cold path (arms, `--fresh`, cadence,
results layout) behaves exactly as it did, and `tests/test_warm_stock.py` asserts that; the
only addition anywhere is an always-empty `protocol` column in `scripts/aggregate.py`'s
output, present on every historical row.
**Status: offline preparation is complete and tested; a bounded seed-0 pilot ran on
2026-12-08 (16 learning tasks, then one A/B pair on tasks 17–20 measured from one
attested snapshot). Its numbers are recorded against #106 and are not reproduced here.
At that size — one seed, four tasks, a three-entry stock — no gain is claimed and none
is established.**

Everything lives in `experiments/`; the engine, prompts, proofs, admission and the cold
protocol are untouched.

**Phase 1 — learn natively on tasks 1–16 (Code Memory only, cold start, historical cadence
of five).** One series per seed, `--fresh`, no other mechanism:

```bash
cd experiments
python scripts/run_experiment.py --arm code-memory-only --agent vibe --model <model> \
  --repo expressjs --seed 0 --adapter webbench \
  --tasks-file "$TOKENECONOMIZER_WEBBENCH_TASKS" --workload workloads/webbench.json \
  --task-range 1-16 --fresh --results-root "$TOKENECONOMIZER_RESULTS/vibe_webbench_<model>" \
  --runner te_harness.webbench:make_runner
```

`--task-range 1-16` is a prefix, so the evaluator config carries only `endTask` — no
`startTask`, hence seeded from the project's `src-init`, never the solved `src`. The stock
is the cell's `code_memory_state/*.json`; the phase-3 seed tree is the project state after
task 16 (snapshot it before task 17 runs; `TE_KEEP_WORKSPACES=1` keeps the attempt roots).
An offline smoke of the same wiring (stub runner, no agent, no dataset, no model call):
add `--runner stub` and point `--results-root` at a scratch tree.

**Validating the stock (offline, no paid call).** `te_bench/warm_stock.py::validate_stock`
refuses a zero, malformed or unrelated stock (wrong series, no admission proofs) and --
whenever the evaluation tree is knowable -- one whose contracts verify against none of that
tree. On the standalone `--warm-stock` path the tree is resolved by
`warm_stock._evaluation_root`: `--seed-tree` when given (that IS the tree the agent sees),
otherwise the Web-Bench project's own `src-init` under `TOKENECONOMIZER_WEBBENCH_PROJECTS`
(the same env var the adapter and harness already read). A stock that fails there stops the
run with the diagnosis before any task and before any runner/preflight is built, and the
driver prints the manifest's `diagnosis.contracts_valid_on_root`. When no tree can be
resolved (no `--seed-tree`, a non-Web-Bench adapter, or no projects root / no `src-init`)
the run says so on stdout (`contracts not re-verified on a tree: <reason>`) instead of
skipping silently; the rest of the gate (structure, provenance, series) still runs, and
delivery-time revalidation in `after_tool` still fails closed. `scripts/warm_pair.py`
passes the pair's snapshot as the root on the paired path. `restore_stock_snapshot` copies
the stock under the measurement cell's OWN series key and writes
`warm_stock_manifest.json` (source, sha256, diagnosis, protocol). Targeted tests:

```bash
cd experiments && python -m pytest tests/test_warm_stock.py tests/test_warm_seed_boundary.py -q
```

**Phase 3 — paired measurement on tasks 17–20 (opt-in; the commands below are wired and
offline-tested, not yet executed against a real agent):**

```bash
python scripts/warm_pair.py --snapshot /path/to/task16-state --stock /path/to/learn-cell \
  --repo expressjs --seed 0 --adapter webbench --agent vibe --model <model> \
  --tasks-file "$TOKENECONOMIZER_WEBBENCH_TASKS" --workload workloads/webbench.json \
  --task-range 17-20 --order AB --results-root /path/to/pairs \
  --runner te_harness.webbench:make_runner     # `--runner stub` for an offline smoke
```

Alternate `--order AB` / `--order BA` across repetitions and repeat on seeds 0/1/2. Arm A
(`baseline`, no injection) is launched with `--protocol-tag warm-stock-v1`; arm B
(`code-memory-only`) with `--warm-stock <cell>`; both therefore file results under
`<arm>--warm-stock-v1/` and every row AND stream line carries `protocol: warm-stock-v1`
(`aggregate.py` has the column; warm rows are never aggregated with cold cells). Arm B's
Code Memory stage is frozen: `after_task` never proposes, learns or saves
(`code_memory.frozen: true`, `proposer_calls: 0` on every stream line), while `after_tool`
still delivers and revalidates contracts; `TE_OPTIMIZER_PREFLIGHT=0` for the warm arm so
not even a paid preflight runs.

**The delivery header (ticket #115) — experimental, retirable, no campaign has run.** One
wording experiment sits on the same frozen stock: `--code-memory-trust-header` delivers the
block under the header #107 validated ("The source contracts backing this Code Memory were
revalidated against this checkout before delivery. …") instead of the product's, and is
REFUSED without `--warm-stock`. It replaces the header text and nothing else — the same
stock, mention detection, proofs, admission, ranking, token cap, storage and cadence — and the
run prints `[code_memory] delivery header: trust (#115 …)` so an arm's log says which text it
delivered. The two arms of the A/B are that one flag apart, on paired copies of one snapshot
with `--order AB` / `--order BA`; `scripts/warm_avoided.py` recognises either header, so the
avoided-work counters read both. No setting, no environment variable and no default reaches
the variant (`tests/test_code_memory_delivery_header.py`), and without the flag the delivered
block is byte-identical to today's.

**The confound this A/B must state.** The variant's header is 288 characters against the
product's 132, and the cap counts the whole block, header included — so the variant spends 39
more tokens of an UNCHANGED `max_tokens` and, at the margin, one fewer card fits
(`experiments/tests/test_code_memory_delivery_header_ab.py` pins the 80-token case: two cards
under the product's header, one under the variant's). A paired result therefore measures the
header *and* any card the longer text displaced, and no report may read it as the header
alone. Every pair must carry each arm's `cards_injected`; where the two arms delivered a
different number of cards, the pair is reported as confounded rather than attributed.

**The seed boundary (risk 2 of #107).** Both arms pass `--seed-tree <their own isolated
copy of the snapshot>`. The Web-Bench evaluator derives its projects root from its own
location and seeds from `<projectDir>/src-init` — or from the solved `<projectDir>/src`
when a `startTask` is present (`tools/evaluator/src/settings/bench.ts`), with no config
override — so the harness stages a private SHADOW project under the checkout's `projects/`:
`src-init` is a content copy of the arm's tree (tracked + uncommitted + untracked), the
task list is filtered to this run's tasks (so the range IS the whole stream and no
`startTask` is emitted), `package.json` is renamed, every other entry is a symlink to the
real project, and NO `src` exists. **This requires the Web-Bench checkout's `projects/`
to be WRITABLE; the original project's files are never modified** (the evaluator writes
its `eval/` scratch inside the shadow only). Immediately before the evaluator process
starts, `attest_staged_seed` compares the staged `src-init` content map against the arm
copy on disk — not merely against a mirror of bench.ts — and records the staged seed's
identity in `seed_attestation.json` next to the evaluator config and log. Any divergence
(a changed seed, a present `src`, a `startTask`, a partial task list) blocks the launch
before the process is spawned. The pair driver additionally fingerprints each arm copy
before launch and refuses a divergent tree (`check_launch_boundary`); a post-run divergence
marks the pair invalid in `pair_manifest.json`, traces kept. The shadow directory is
removed when the session closes unless `TE_KEEP_WORKSPACES=1`, which preserves it (with
`seed_attestation.json` and the attempt roots) as evidence.

**Still gated:** the 16/17 cut has been checked offline — it covers the recurrence of
the interface the earlier tasks already required and proof stability at the cut — and
that result lives with #106. The stock now exists: 3 entries, 2 of whose contracts still
held when re-verified on the tree after task 16 (the third pointed at `index.js`,
rewritten since). What remains gated is the repetition on seeds 1/2, any paid extension
beyond this bounded pilot, and any product adoption, which is a separate maintainer
decision. The cumulative ledger against the 50 USD global cap of #107 must still be
estimated before each campaign. A zero or invalid stock is a published diagnostic, never
padded.

**Avoided work (ticket #110) — offline, from traces already recorded, no paid call.** The
warm report carries the measurement the cost and verdicts cannot: per task, seed and arm,
the run's tool calls CLASSIFIED (reads with the size of each result, searches, edits, test
runs, other) in total and per turn; the first call whose result carried a delivered block,
with that card's id and text; the reads and searches that name a source the card covers,
counted before and after the injection; and the turns the delivery itself consumed. Nothing
here records anything new: `scripts/warm_avoided.py` reads the `row.json`, the
`transcript.jsonl` beside it and the stock the pair was run against.

`scripts/aggregate.py` runs it whenever the aggregated tree holds `warm-stock-v1` rows — a
pair root aggregates as two arms — writes `warm_avoided_work.csv` beside the two historical
CSVs, and prints the counters. A cold tree writes the same two files and the same stdout as
before, byte for byte, and never imports the module.

```bash
cd experiments
python scripts/aggregate.py ~/te_data/results/_pairs_106/seed0 --out /path/to/index \
  --stock /path/to/learning-cell \
  --avoided-report /tmp/…-warm-report-avoided.md   # OUTSIDE the results tree: the
                                                   # repository keeps no run outputs
```

`--stock` (a learning cell root or its JSON; the pair root's `pair_manifest.json` names the
same one) is what turns a delivered block into a card id and a set of covered sources.
Without it both print `N/A` instead of a guess. The Markdown report states, and the counters
hold to, five rules:

* a call is **on a card's sources** only when its own ARGUMENTS name a file or a symbol the
  card names — never because it happened after the injection, and never from the text of its
  result;
* a bare file name several files share (`api.js` is three routes in this workload) is
  **ambiguous**: counted apart, attributed to nothing;
* a shell call that both reads and searches, or that probes with a script, is **other**: it
  is credited to neither;
* **`N/A`** wherever a trace cannot establish a figure — no transcript, a turn count that
  disagrees with the row, a block no stock card matches, an arm with no delivery — and never
  a zero;
* **turns consumed by the delivery is 0** because the block rides a tool result the agent had
  already asked for. That is a property of the trace, not a saving, and the report says so.

Because `turns = calls − calls that shared a turn + turns that made no call`, a turn gap at
constant calls is a BATCHING gap, not extra work; the report prints that identity per arm,
and the arm with no delivery is the control that says what the covered sources cost WITHOUT a
card. Targeted tests (`tests/test_warm_avoided_work.py`) cover the three trace shapes the
ticket names — a delivery then re-reads, a delivery then none, no delivery at all — the
ambiguous and unmatched-card `N/A`s, and the historical report being unchanged:

```bash
cd experiments && python -m pytest tests/test_warm_avoided_work.py -q
```

## The comment budget (ticket #49) — offline replay, and why nothing was changed

**Status: measured on one recorded cell, and the answer is negative. No product change.** #49's
own rule is to change nothing when the gain is not demonstrated; on the corpus available the gain
is zero, so this section records the measurement rather than a variant to adopt. That corpus is a
Web-Bench ExpressJS cell of the arm recorded before the rename — **not** the attested TE corpus of
#136/#160 — so the null is a diagnostic: the representative comparison still needs those traces,
and no #130 selection variant enters it (the 8-session window and the 16 000-character cap are
fixed).

The question is narrow. `code_memory/digest.py::unit_chars` charges a session's code, its paths and
its refs **and its comments** against the single 16 000-character `BUDGET`, and `_retain` stops at
the first unit that would cross it — so a large comment can evict code, and one oversized first
unit empties the session (#49's synthetic 14 309 + 2 407 case). `scripts/replay_comment_budget.py`
asks whether that happens on real traces. It folds a recorded cell through `replay_vibe_digest`,
reads what `session_unit` handed to `_retain` for every attempt, and compares three retention
variants on those **same** units:

| variant | what it charges |
|---|---|
| `current` | the product's own `_retain`, comments included — the control, not a re-implementation |
| `code-first` | observations first, then the whole comments the balance still holds: still one budget, no new parameter, no storage |
| `independent` | the 16 000 of observations, unchanged and never enlarged, plus the separate allowance tested against it |

A comment stays whole or is dropped; it carries only its retained refs, so a comment whose carrying
read was dropped survives on another ref of that series; identical texts are one entry with their
occurrences and provenance; a comment never proves anything and a ref is never dangling. The fold,
the cadence, the attested roots, admission and its final-state guard are the recorded run's own —
retention only ever selects from what the fold produced, and the script refuses to report if its
control is not the product's output (`control differs from the product in 0 attempts`).

```bash
cd experiments && python scripts/replay_comment_budget.py \
  --series "$TOKENECONOMIZER_RESULTS/vibe_webbench_<model>/code-memory-only/expressjs_s0" \
  --calls <a log holding THIS cell's replies> \
  --state <that cell>/code_memory_state/<series>.json --out /tmp/replay-49
```

Two things about the inputs. Filter `--calls` to the cell being folded: the log
names replies by bare task id, so a whole-run `optimizer_calls.jsonl` that holds
several cells folds this one with another's replies in silence. And a cell
recorded before the rename (stock under `knowledge_state/`, `knowledge_*` row keys)
is copied outside the repository and translated there, never read through a
fallback — the recipe is in
[`docs/benchmark/comment-budget-49.md`](../docs/benchmark/comment-budget-49.md#the-one-recorded-cell-this-machine-holds).

**Measured** on the seed-0 ExpressJS cell of 2026-12-08 (recorded as
`knowledge-only`, 16 tasks, 20 attempts, 3 proposer ticks), before any truncation:

| figure | value |
|---|---|
| attempts folded | 20 (4 absorbed no observation) |
| comments | 13, in 8 of 20 sessions; 2 327 characters, 2 327 after deduplication (0 repeats) |
| per comment | median 155, p95 492, max 492 |
| per session | median 0, p95 441, max 679 (deduplicated max 679: no comment repeats here, so dedup changes no figure) |
| proposed allowance | 1 000 characters (the largest session rounded up to the next thousand) |
| sessions over the budget | 7 — **all 7 on their observations alone, 0 only because of a comment** |
| retained today | 55 observations, 55 refs, 6 comments, 806 comment characters, 6 relations, 145 966 charged |
| any variant, at 1 000 / 4 000 / 8 000 | **+0 observations, +0 refs, +0 comments, +0 relations; 0 of 20 sessions differ** |

The truncation is observation-driven, not comment-driven: `task-15` alone hands `_retain` 56 614
characters of code and **no** comment at all, and the corpus's whole comment volume is 1.6 % of the
145 966 characters it charges. Charging comments nothing recovers nothing, and a separate allowance
recovers nothing either — at a deliberately starved cap of 50 the variant loses 5 comments and 758
comment characters and gains **0** observations, which is the same fact from the other side. 4 000
and 8 000 are the ticket's hypotheses and neither binds here: no session reaches them, so this
corpus cannot say which is generous. The proposal is a floor, not a validated value.

**The control that makes that null trustworthy.** The comparator does recover an observation where
a comment really did evict one: on #49's own 14 309 + 2 407 shape today keeps nothing at all,
`code-first` keeps the code read and drops the comment, and `independent` keeps the comment too
(its own budget) — `test_the_comparator_recovers_an_observation_a_comment_evicted` pins it. Without
that control, a zero from any corpus would be indistinguishable from an instrument that never moves.

**What this corpus cannot say — `N/A`, never a 0.** The recorded proposer replies were produced
from the digest as it stood, so what a variant would have made citable is not measurable from them:
a variant that showed more code might have been answered differently. The one thing the traces do
establish is that no recorded candidate was refused `out-of-digest` (`0`), so the 33 observations
dropped by the budget cost this run no refusal it can be shown to have had. The other refusals moved
when the digest did: of the same 12 recorded candidates the first run refused 9 and admitted 3 (the
3 facts the state holds), and the re-run on 2026-12-15 refuses all 12 — 8 `symbol-needed` and 4
`symbol-absent`, where the first run counted 4 `symbol-absent`, 3 `stale-proof` and 2
`not-in-final-root`. Admission now proves a declaration and no longer accepts a whole-file proof,
which is an admission change, not a retention one, and this measurement sits before admission.
One cell, one repository, 20 attempts and 8 sessions carrying a comment is also too thin to settle
the allowance; a corpus with genuinely long comments is what would. **Recommendation: do not
implement, and close #49 on this evidence or re-open it with such a corpus.**

```bash
cd experiments && python -m pytest tests/test_replay_comment_budget.py -q
```

## The digest selection variants A–G (ticket #130) — offline replay, and no attested corpus

The A–G comparison on identical inputs, the refusal guard, H and I, the named absence of
the corpus and a costed collection that authorises nothing are in
[`docs/benchmark/digest-variants-130/README.md`](../docs/benchmark/digest-variants-130/README.md) ;
the script is `scripts/replay_digest_variants.py` and it needs no Docker, no network and no
model.

## The small experiments of #132 and #221 — arms prepared, one hand-written probe run

The creation prompt and its two frozen additions, the separate monosymbol/multisymbol proposer
A/B, and the contextual delivery header are prepared as arms in `code_memory_creation_arms.py`
and `code_memory_header_arms.py`, with their tests beside them. Each arm's text is frozen there
and belongs to no product path; no prompt, header or proposer arm has been executed, no model has
answered one, and no stock is built. What each arm changes, what it must hold constant, and the
human steps each run still needs — a chosen task, hand-delivered texts, a ceiling agreed before
any spend — are in [`protocol-132-221.md`](protocol-132-221.md).

Separately from those arms, #132's four hand-written memory forms — no memory, a one-function
summary, a multi-symbol explanation, and a shorter form of it — were run once each on one real task
on 16 December 2026, at a spend of 0.283 USD: four sessions, hand delivery through the CLI, and the
upstream fix's own tests as the check. No arm avoided a read, the richest card is the only one that
failed, and none of it validates the product's injection. The figures, the cards verbatim, the
verified-negative control and every limit are in
[`docs/benchmark/pre-experience-132/README.md`](../docs/benchmark/pre-experience-132/README.md).

## Results

Each lane writes one results tree, `$TOKENECONOMIZER_RESULTS/<agent>_<benchmark>_<model>/`
(for example `claude_swebench_sonnet5`), with one directory per arm and cell
(`<arm>/<repository>_s<seed>/`) and a run directory per task holding `row.json`,
`transcript.jsonl` and `run_config.json`. At the end of a lane, `aggregate.py` writes
`index/all_rows.csv`, one row per task run, and `index/summary_by_cell.csv`, one row per arm,
repository and seed; run `python scripts/aggregate.py <tree>` to refresh it. A task run again
keeps both runs, and the index takes the newest.

```bash
# the four arms, paired task by task
python scripts/compare_arms.py \
  --cell baseline=<tree>/baseline/<cell> --cell inject-only=<tree>/inject-only/<cell> \
  --cell code-memory-only=<tree>/code-memory-only/<cell> \
  --cell code-memory-microskills=<tree>/code-memory-microskills/<cell>
# the two-cell form, which also prints the arm's own telemetry
python scripts/compare_arms.py --baseline <tree>/baseline/<cell> --arm <tree>/<arm>/<cell>
```

`compare_arms.py` pairs the cells on (project, task, repetition id) — `demo_s0/t3` never pairs
with `demo_s1/t3` — and refuses two agents or two models in one comparison, because effective
tokens are priced per model and a mixed table averages two units into a number that describes
neither (`--allow-mixed-basis` overrides it and says so). A task that is invalid in one arm
leaves the paired set and is listed as an exclusion, and every arm keeps its own denominators,
so a comparison resting on 2 of 20 tasks says so instead of printing a tidy delta. Cost is in
cache-aware effective tokens and includes the arm's own model calls. Web-Bench rows carry
`resolved_p2`, the Pass@2 the paper reports. Never pool two trees: the agent and the model are
both part of the cost basis.

### Reading a Web-Bench comparison honestly

Six properties of this benchmark make a naive table lie, and the reports name them instead of
averaging them away.

**The files diverge between arms as the stream advances.** A Web-Bench project is one
sequential stream of 20–21 tasks, each graded by a Playwright suite that re-checks the earlier
tasks (the project is cumulative). Two arms therefore do not work on the same files: the
project state on disk at task 12 is whatever that arm's tasks 0–11 happened to produce, and an
arm that solved task 5 differently — or failed it — hands tasks 12+ a different codebase. On
top of that every attempt runs in its own physical workspace, rebuilt from the evaluator's file
map, with no git metadata and no shared history. So a paired task is the same *task id*, not
the same *repository state*: compare arms on cost and verdict over the shared tasks, never
file by file, and never read a later task's failure as a property of that task alone.

**Unreached tasks are absences, not misses and not free.** A stream stops at the first task
whose every attempt fails. The driver still writes a row for each remaining task, carrying
`resolved: false` with `resolved_p1`/`resolved_p2: null`, `webbench_attempts: 0` and no usage.
The runner flags the last one `stream_broken`; `aggregate.py` counts all of them `unreached`
(`n_reached`/`n_unreached`). They leave `n_graded`, `resolve_rate`, Pass@1 and Pass@2 — nothing
was evaluated — and they leave the per-task means, because a task that never ran spent nothing
by not happening, which is not a zero-cost measurement. Tasks the agent *did* attempt and miss
stay in every denominator: those are results.

**A relaunch is a new series, not a longer one.** Because task i is graded on what tasks 0..i−1
built, one series' rows belong to ONE invocation. `RESTART=1` (the launcher default) therefore
moves an interrupted cell's root aside — rows, transcripts and the series' Code Memory state —
under `<tree>/_restarts/<UTC>/<arm>/<cell>/`, and re-runs the series from task 0 into an empty
one. The archive stays on disk for diagnosis, is never indexed (`aggregate.py` reads no
`_`-prefixed top-level directory as an arm) and is outside every compared trajectory.
`RESTART=0` keeps the historical in-place resume (`--fresh` in the same cell root): the new rows
of tasks 0..k then sit beside the previous invocation's rows for k+1..n, and
`aggregate.py --cell-state` reports that cell as MIXED RUNS — the trajectory does not run
forward in time, or its stream file describes fewer tasks than it holds. DUPLICATED LINES (a
task named twice in the stream file) is reported the same way. A cell is complete only when its
`compared` count reaches the expected task count *and* it has no problem; a matching count of
`row.json` is not evidence, because a superseded run inflates it.

**What was measured and what was spent are two columns.** `summary_by_cell.csv` reports the
VALID SERIES (`n_valid`, `sum_effective_tokens_valid`: reached, graded, usage-complete rows of
the compared trajectory — the only basis two arms are comparable on) apart from the TOTAL KNOWN
SPEND (`n_trials_total_known`, `sum_effective_tokens_total_known`: every `row.json` on disk,
relaunches and interrupted trials included, with `n_total_known_incomplete` counting the trials
whose usage is a LOWER BOUND). An interrupted rollout's tokens are a floor, a row whose usage
never arrived has no figure at all, and neither is ever assumed to be zero. The split holds on
the dollar basis too, which is the only one the Vibe lane has:
`sum_api_estimated_*_usd_valid` is the comparable figure and
`sum_api_estimated_*_usd_total_known` is what the cell really cost, a superseded or killed
trial's estimate included (`n_api_estimated_valid` / `n_api_estimated_total_known` count them).

**Cumulative snapshots are never summed as deltas.** A mechanism that reports a running total
(`code_memory.proposer_tokens` on a stream line counts the whole series so far: 10, 25, 40 for
tasks 0, 1, 2) would be charged once per later task by a `sum()`. The per-task figure is
`optimizer_tokens` on the row, and that is what the cost basis adds; `aggregate.py` prints the
cumulative figure once per cell, labelled as a final value.

**A seed id is not a deterministic model draw.** `s0`/`s1`/`s2` (the published trees use
lettered `A`/`B`/`C`, which this harness does not translate) name bare repetitions of a series;
they do not guarantee that the provider served the same model snapshot, sampler or temperature
on two sides, and the harness does not control a provider's router. Compare like-ranked
repetitions, never pool them, and do not present a seed as making a run reproducible without
evidence from the provider.

## Troubleshooting

| Symptom | Cause |
|---|---|
| a launch prints `RUNNER=stub -- SYNTHETIC run` | `RUNNER` was not set; the stub runs no agent |
| `ModuleNotFoundError` at grading | the SWE-Bench grader is not installed in the venv the launcher uses (step 2) |
| every Web-Bench test fails and the app never renders | a non-canonical data path; `readlink -f` it (step 2) |
| `Executable doesn't exist at …/chromium_headless_shell-…` | Playwright was installed outside a project, so its browser build differs from the one the projects pin (step 3) |
| Codex gets 401 with a valid key | a key issued for a regional endpoint; set `OPENAI_BASE_URL` in `.env` |
| a lane needs stopping | `kill -TERM -$(cat <log>.pid)`, as printed at launch; the leading `-` stops the whole process group |
