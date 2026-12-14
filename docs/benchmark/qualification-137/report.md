# What the Docker perimeter qualifies, and what it does not (#148)

Rendered from `experiments/qualification.json` by `python -m te_bench.qualification --report`. Do not edit this page: edit the row.

Read this **before** any campaign. A lane absent from the table below is refused (`no-qualification`); a lane whose row says NO is refused (`unqualified-lane`, or `smoke-only` for a campaign); a lane qualified for a run but not for a campaign is refused with `no-campaign`. Nothing here falls back to the host.

## The verdicts

| lane | qualified | proof | conversations | campaign | exact command |
|---|---|---|---|---|---|
| `claude/te_harness.swebench:make_runner/historical-host` | **NO** (none) | none | 1 | **no** | `python3 -m te_bench.qualification --require --agent claude --runner te_harness.swebench:make_runner` |
| `claude/te_harness.swebench:make_runner/historical-no-plugin` | **NO** (none) | none | 1 | **no** | `python3 -m te_bench.qualification --require --agent claude --runner te_harness.swebench:make_runner --configuration historical-no-plugin` |
| `claude/te_harness.webbench:make_runner/historical-no-plugin` | **NO** (none) | none | 1 | **no** | `python3 -m te_bench.qualification --require --agent claude --runner te_harness.webbench:make_runner --configuration historical-no-plugin` |
| `codex/te_harness.swebench:make_runner/historical-host` | **NO** (none) | none | 1 | **no** | `python3 -m te_bench.qualification --require --agent codex --runner te_harness.swebench:make_runner` |
| `copilot/te_harness.swebench:make_runner/historical-host` | **NO** (none) | none | 1 | **no** | `python3 -m te_bench.qualification --require --agent copilot --runner te_harness.swebench:make_runner` |
| `pi/te_harness.swebench:make_runner/historical-host` | **NO** (none) | none | 1 | **no** | `python3 -m te_bench.qualification --require --agent pi --runner te_harness.swebench:make_runner` |
| `vibe/te_harness.docker_native.sequence/swebench-cl-sequence` | YES (session) | #144 | 1 | **no** | `PYTHON=<python-with-swebench-3.0.0> TE_SWEBENCH_CL_QUALIFY=1 TE_SWEBENCH_REPO=<site-packages> TE_SWEBENCH_GRADING=<grading.json> TOKENECONOMIZER_SWEBENCH_TASKS=<tasks.json> bash experiments/scripts/launch/docker_native_smoke.sh -k sequence` |
| `vibe/te_harness.docker_native.swebench/swebench-single-task` | YES (session) | #143 | 1 | **no** | `PYTHON=<python with swebench==3.0.0> TE_SWEBENCH_QUALIFY=1 TE_SWEBENCH_INSTANCE=psf__requests-2317 TE_SWEBENCH_REPO=<site-packages> TE_SWEBENCH_GRADING=<grading.json> TOKENECONOMIZER_SWEBENCH_TASKS=<tasks.json> bash experiments/scripts/launch/docker_native_smoke.sh -k swebench` |
| `vibe/te_harness.docker_native.webbench/webbench-single-conversation` | **NO** (smoke) | #146 | 1 | **no** | `bash experiments/scripts/launch/docker_native_smoke.sh -k webbench` |
| `vibe/te_harness.docker_native/native-session` | YES (session) | #140, #141, #142 | 1 | **no** | `TE_DOCKER_NATIVE=1 bash experiments/scripts/launch/docker_native_smoke.sh -k "native or series or arms"` |
| `vibe/te_harness.vibe_swebench:make_runner/historical-no-plugin` | **NO** (none) | none | 1 | **no** | `python3 -m te_bench.qualification --require --agent vibe --runner te_harness.vibe_swebench:make_runner --configuration historical-no-plugin` |
| `vibe/te_harness.webbench:make_runner/historical-host` | **NO** (none) | none | 1 | **no** | `python3 -m te_bench.qualification --require --agent vibe --runner te_harness.webbench:make_runner` |
| `vibe/te_harness.webbench:make_runner/historical-no-plugin` | YES (session) | #155 | 1 | **no** | `python3 -m te_bench.qualification --require --agent vibe --runner te_harness.webbench:make_runner --configuration historical-no-plugin` |

Qualified for a run: 4 lane(s). Explicitly unqualified: 9 lane(s). No lane is qualified for a **campaign**: #136's workload, full parity of the Docker perimeter and the budget are separate gates (#148 opens none of them).

## `claude/te_harness.swebench:make_runner/historical-host`

- **verdict**: UNQUALIFIED (none proof, 1 conversation(s) per task, campaign: no)
- **agent / runner / configuration**: `claude` / `te_harness.swebench:make_runner` / `historical-host`
- **docker**: **nothing**
- **plugin**: **nothing**
- **volume**: **nothing**
- **hooks**: **nothing**
- **trace**: **nothing**
- **parity**: **nothing**
- **proof**: none
  - does **not** attest: no Docker perimeter: the CLI is on the host and the plugin is not in the container; no native trace from the plugin's own hooks, and no parity with a native row
  - documents: `experiments/README.md (Running the paper's experiments)`
- **note**: UNQUALIFIED. The historical host lane: the Claude Code CLI runs on the host, the task runs in the instance's image, and this repository's plugin is not in that container at all. The trees it produced stay readable and comparable among themselves, but it is outside the #137 perimeter and a launch through the guarded commands is refused.
- **exact command**: `python3 -m te_bench.qualification --require --agent claude --runner te_harness.swebench:make_runner`

## `claude/te_harness.swebench:make_runner/historical-no-plugin`

- **verdict**: UNQUALIFIED (none proof, 1 conversation(s) per task, campaign: no)
- **agent / runner / configuration**: `claude` / `te_harness.swebench:make_runner` / `historical-no-plugin`
- **registered hooks**: none -- the plugin is not installed on this lane (#154), so it registers nothing
- **effective configuration**: `{"benchmark_cadence_tasks": 5, "conversations_per_task": 1, "plugin": "absent"}`
- **docker**: the agent, the repository and the official grader all run in the task container; the driver stays on the host
- **plugin**: **absent** (no install): no bundle build, no TE_CODE_MEMORY, no plugin hook on this configuration: te_bench/comparative.py refuses a plugin-native lane by module, and nothing on the path installs one
- **volume**: the task container is the isolation boundary; the harness copies /testbed out before the agent runs and attests that copy as the attempt's root, so a proof is verified against the bytes the agent read rather than against the container path
- **hooks**: the driver copies its own PostToolUse relay into the container, registers it in the file this CLI reads and probes the registered command from inside the container; the plugin registers nothing here
- **trace**: transcript.jsonl per task, read after the run: one system/init marker per CLI invocation AND the terminal event that CLI writes (result for Claude, turn.completed for Codex) are what count as one finished conversation; a host whose terminal event is not stated is refused before the first task
- **parity**: one conversation per task on both sides (ADR-0006 revision); the component parity is #156's measurement, not a claim of this row
- **proof**: none
  - does **not** attest: no real CLI run on this configuration: the protocol, the container relay and the trace attestation are covered by offline tests, and a mocked test proves no delivery; the relay probe (experiments/scripts/code_memory_docker_probe.py) proves the registered hook reaches the driver from inside a container; it does NOT prove that the CLI invokes the hook, which needs a live agent turn; no parity between the historical harness and the native plugin: that is #156; no campaign: no workload, full-parity or budget gate is opened by this row
  - documents: `experiments/README.md (The comparative benchmark lane, #154/#155)`, `docs/adr/0006-product-and-benchmark-proposer-cadences.md (Revision of 11 December 2026)`
  - where it is asserted: `experiments/tests/test_comparative_protocol.py`, `experiments/tests/test_comparative_lane.py`, `experiments/tests/test_code_memory_docker_lane.py`
- **tracker**: #155
- **note**: UNQUALIFIED, and stated so it cannot read as an omission. This is the comparative benchmark's CONTAINER lane (#154/#155): the historical SWE-bench harness, the real CLI in the task container, the official grader, the plugin absent rather than installed and silenced. Code Memory reaches the driver over a loopback TCP port behind the runtime's host alias (a unix socket bind-mounted into a container answers {} on every call), and the task's tree is copied out and attested as the attempt's root so a proof can be verified against it. What exists today is the wiring, its offline tests and an end-to-end relay probe on a real SWE-bench image (experiments/scripts/code_memory_docker_probe.py); no real CLI run has been made on this configuration, so nothing here is attested and a launch is refused (unqualified-lane). #156 owns the parity measurement that would produce the proof.
- **exact command**: `python3 -m te_bench.qualification --require --agent claude --runner te_harness.swebench:make_runner --configuration historical-no-plugin`

## `claude/te_harness.webbench:make_runner/historical-no-plugin`

- **verdict**: UNQUALIFIED (none proof, 1 conversation(s) per task, campaign: no)
- **agent / runner / configuration**: `claude` / `te_harness.webbench:make_runner` / `historical-no-plugin`
- **registered hooks**: none -- the plugin is not installed on this lane (#154), so it registers nothing
- **effective configuration**: `{"benchmark_cadence_tasks": 5, "conversations_per_task": 1, "plugin": "absent"}`
- **docker**: the Web-Bench evaluator is the official one, run in its own container (experiments/docker/webbench-eval); the agent's CLI runs on the host in this lane, as it always has
- **plugin**: **absent** (no install): no bundle build, no TE_CODE_MEMORY, no plugin hook on this configuration: te_bench/comparative.py refuses a plugin-native lane by module, and nothing on the path installs one
- **volume**: each attempt gets its own host tree (ws-attempt<N>), attested to the Code Memory stage before the agent runs, so a capture is verified against the bytes the agent read
- **hooks**: the driver registers its own PostToolUse relay in the agent's settings file and probes the registered command; the plugin registers nothing here
- **trace**: transcript.jsonl per task, read after the run: one system/init marker per CLI invocation AND its terminal event (result for Claude, turn.completed for Codex) are what count as one finished conversation
- **parity**: one conversation per task on both sides (ADR-0006 revision); the component parity is #156's measurement, not a claim of this row
- **proof**: none
  - does **not** attest: no real CLI run on this configuration: the protocol, the relay refusal and the trace attestation are covered by offline tests only, and a mocked test proves no delivery; no parity between the historical harness and the native plugin: that is #156, and it is not opened here; no campaign: no workload, full-parity or budget gate is opened by this row
  - documents: `experiments/README.md (The comparative benchmark lane, #154/#155)`, `docs/adr/0006-product-and-benchmark-proposer-cadences.md (Revision of 11 December 2026)`
  - where it is asserted: `experiments/tests/test_comparative_protocol.py`, `experiments/tests/test_comparative_lane.py`
- **tracker**: #155
- **note**: UNQUALIFIED, and stated so it cannot read as an omission. This is the comparative benchmark's lane (#154/#155) on a DIFFERENT configuration from `historical-host`: the same Web-Bench harness, but selected with --benchmark-protocol historical-no-plugin, one conversation per task, and the plugin absent rather than installed and silenced. What exists today is the wiring and its offline tests; no real CLI run has been made on this configuration, so its prerequisites are described but nothing is attested, and a launch is refused (unqualified-lane). #156 owns the parity measurement that would produce the proof this row needs.
- **exact command**: `python3 -m te_bench.qualification --require --agent claude --runner te_harness.webbench:make_runner --configuration historical-no-plugin`

## `codex/te_harness.swebench:make_runner/historical-host`

- **verdict**: UNQUALIFIED (none proof, 1 conversation(s) per task, campaign: no)
- **agent / runner / configuration**: `codex` / `te_harness.swebench:make_runner` / `historical-host`
- **docker**: **nothing**
- **plugin**: **nothing**
- **volume**: **nothing**
- **hooks**: **nothing**
- **trace**: **nothing**
- **parity**: **nothing**
- **proof**: none
  - does **not** attest: no Docker perimeter: the CLI is on the host and the plugin is not in the container; no native trace from the plugin's own hooks, and no parity with a native row; the `envfacts+distiller` profile stays at ten: this matrix changes no profile
  - documents: `experiments/README.md (Running the paper's experiments)`, `docs/adr/0006-product-and-benchmark-proposer-cadences.md`
- **note**: UNQUALIFIED. The historical host lane for the Codex CLI and its own `envfacts+distiller` profile at cadence ten, unchanged by #137 (ADR-0006). Outside the perimeter: no plugin in the task container, no native trace.
- **exact command**: `python3 -m te_bench.qualification --require --agent codex --runner te_harness.swebench:make_runner`

## `copilot/te_harness.swebench:make_runner/historical-host`

- **verdict**: UNQUALIFIED (none proof, 1 conversation(s) per task, campaign: no)
- **agent / runner / configuration**: `copilot` / `te_harness.swebench:make_runner` / `historical-host`
- **docker**: **nothing**
- **plugin**: **nothing**
- **volume**: **nothing**
- **hooks**: **nothing**
- **trace**: **nothing**
- **parity**: **nothing**
- **proof**: none
  - does **not** attest: no Docker perimeter: the CLI is on the host and the plugin is not in the container; no native trace from the plugin's own hooks, and no parity with a native row
  - documents: `experiments/README.md (Running the paper's experiments)`
- **note**: UNQUALIFIED. The historical host lane for the Copilot CLI: on the host, no plugin in the task container, no native trace. Readable as a historical tree, outside the #137 perimeter.
- **exact command**: `python3 -m te_bench.qualification --require --agent copilot --runner te_harness.swebench:make_runner`

## `pi/te_harness.swebench:make_runner/historical-host`

- **verdict**: UNQUALIFIED (none proof, 1 conversation(s) per task, campaign: no)
- **agent / runner / configuration**: `pi` / `te_harness.swebench:make_runner` / `historical-host`
- **docker**: **nothing**
- **plugin**: **nothing**
- **volume**: **nothing**
- **hooks**: **nothing**
- **trace**: **nothing**
- **parity**: **nothing**
- **proof**: none
  - does **not** attest: no Docker perimeter: no pinned image, no plugin install, no state volume, no registered hooks, no native trace; no parity with the native Vibe lane, and no qualification of any kind; no campaign, no paid measurement, no value claim
  - documents: `experiments/README.md (The pi lane, ticket #71)`
- **tracker**: #123 (the Pi qualification is separate and deferred; a Vibe validation does not close it)
- **note**: UNQUALIFIED. The Pi lane has no Docker proof at all: it runs the pi CLI on the host, in the instance's container for the task, with none of the perimeter's refusals in front of it. #148 refuses every Pi launch, and a Vibe result closes nothing here -- the Pi qualification is #123's own work.
- **exact command**: `python3 -m te_bench.qualification --require --agent pi --runner te_harness.swebench:make_runner`

## `vibe/te_harness.docker_native.sequence/swebench-cl-sequence`

- **verdict**: qualified for a run (session proof, 1 conversation(s) per task, campaign: no)
- **agent / runner / configuration**: `vibe` / `te_harness.docker_native.sequence` / `swebench-cl-sequence`
- **versions**: {"base_image": "python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016", "mistral_vibe": "3.2.1", "pins_fingerprint": "9893e4c241d492977877c8d46e18f81cae6b162df1840b9ed87dca846f75430e", "plugin_build": "scripts/build_plugin.py --vibe", "python": "3.12"}
- **registered hooks**: `session_start`, `pre_agent`, `post_tool`, `post_agent`, `session_end`
- **effective configuration**: `{"arm": "code-memory-only", "cadence": {"first_tick": "the fourth finished conversation (last_propose starts at -1): seven tasks give one proposer cycle and three tasks after it", "product_default": 3, "propose_every": 5, "source": "te_bench.mechanism_arms.PROPOSE_EVERY", "unit": "finished conversations, never tasks"}, "curriculum": "experiments/workloads/swebench_cl_requests.json (seven psf/requests instances, no test name, no test patch, no gold patch)", "deadline": "TE_SWEBENCH_NATIVE_DEADLINE (the completion gate)", "grade": "get_eval_report per task (the official grader)", "homes": {"state_home": "/state", "vibe_home": "/vibe"}, "model": "scripted", "paid_measurement": false, "provider": "scripted (experiments/docker/provider_server.py)", "tasks": 7}`
- **Series identity**: fields workload, agent, model, arm, seed, versions, configuration; homes `/state` / `/vibe`; resume refused as `series-diverged`
- **docker**: image.require_docker (code no-docker) and swebench.require_official_image per task (code no-official-image)
- **plugin**: image.require_plugin_install (code no-plugin); the install is seeded once for the Series
- **volume**: session.require_mount (code not-a-mount) per task container: the same host state directory, the same absolute paths
- **hooks**: image.require_hooks (code unregistered-hooks); the fired events come from each task's own journal
- **trace**: export.require_native_trace (code no-native-trace) per task, plus the sequence's own no-trace refusal
- **parity**: series.versions_of(pins) is this row's `versions`; the curriculum pins each grader row by digest (grader-drift, covered-drift)
- **proof**: #144
  - attests: one Series over seven tasks: state and vibe persist, the workspace and the container are per task; per-task official grade, with the initial-code rule refused rather than reordered; the covered-file contract read on the code each task presents: masked, restored, empty; five counts reported separately (tasks, finished conversations, proposer cycles, admissions, deliveries)
  - does **not** attest: not a value measurement: the provider is scripted, so no resolved rate and no model claim; no comparability with the historical paid SWE-Bench rows (other workload, other cadence accounting); no campaign: seven tasks give one proposer cycle, which is a limit of this qualification and a decision #136's workload has to make
  - documents: `docs/benchmark/swebench-cl-sequence.md`, `experiments/README.md (A SWE-Bench-CL technical sequence, #144)`, `experiments/workloads/swebench_cl_requests.json`
  - where it is asserted: `experiments/docker/tests/test_swebench_sequence.py`
- **note**: A SWE-Bench-CL technical sequence: seven pinned psf/requests instances in an attested order, one Series, one conversation per task, each task in its own official image from its own base_commit and graded by the official grader. The covered-file contract is read by the product's own rule on the code each task presents, so a mask and a restore are observed rather than asserted.
- **exact command**: `PYTHON=<python-with-swebench-3.0.0> TE_SWEBENCH_CL_QUALIFY=1 TE_SWEBENCH_REPO=<site-packages> TE_SWEBENCH_GRADING=<grading.json> TOKENECONOMIZER_SWEBENCH_TASKS=<tasks.json> bash experiments/scripts/launch/docker_native_smoke.sh -k sequence`

## `vibe/te_harness.docker_native.swebench/swebench-single-task`

- **verdict**: qualified for a run (session proof, 1 conversation(s) per task, campaign: no)
- **agent / runner / configuration**: `vibe` / `te_harness.docker_native.swebench` / `swebench-single-task`
- **versions**: {"base_image": "python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016", "mistral_vibe": "3.2.1", "pins_fingerprint": "9893e4c241d492977877c8d46e18f81cae6b162df1840b9ed87dca846f75430e", "plugin_build": "scripts/build_plugin.py --vibe", "python": "3.12"}
- **registered hooks**: `session_start`, `pre_agent`, `post_tool`, `post_agent`, `session_end`
- **effective configuration**: `{"arm": "code-memory-only", "cadence": {"first_tick": "the fourth finished conversation (last_propose starts at -1)", "product_default": 3, "propose_every": 5, "source": "te_bench.mechanism_arms.PROPOSE_EVERY", "unit": "finished conversations, never tasks"}, "deadline": "TE_SWEBENCH_NATIVE_DEADLINE (the completion gate)", "grade": "get_eval_report (the official grader), never a resolve of our own", "homes": {"state_home": "/state", "vibe_home": "/vibe"}, "model": "scripted", "paid_measurement": false, "provider": "scripted (experiments/docker/provider_server.py)", "sandbox": "the instance's own official image, /testbed at base_commit; pinned CLI under /opt/te (standalone CPython 3.12.16 from uv, glibc-compatible with the image)"}`
- **Series identity**: fields workload, agent, model, arm, seed, versions, configuration; homes `/state` / `/vibe`; resume refused as `series-diverged`
- **docker**: image.require_docker (code no-docker) and swebench.require_official_image (code no-official-image, no substitution, no pull when TE_SWEBENCH_PULL=0)
- **plugin**: image.require_plugin_install (code no-plugin) over the bundle the pins' build rule produces
- **volume**: session.require_mount (code not-a-mount): the Series' state is the host's directory or the run refuses
- **hooks**: image.require_hooks (code unregistered-hooks); the events that fired come from the CLI's journal under $VIBE_HOME/logs/session
- **trace**: export.require_native_trace (code no-native-trace) and swebench's no-native-evidence refusal: an export with no native trace is a host run wearing the lane's name
- **parity**: series.versions_of(pins) is this row's `versions`; the grader itself is pinned by TE_SWEBENCH_REPO and reported with the row
- **proof**: #143
  - attests: the CLI and the plugin run inside the official image and their hooks fire there; the initial code is the instance's: base_commit is an ancestor and no content moved; the row carries the official grader's own answer (resolved, patch_successfully_applied, FAIL_TO_PASS/PASS_TO_PASS status); the fold, the save and the export are read off the mount before the container is removed
  - does **not** attest: no resolved rate and no leaderboard claim: the provider is scripted and attempts no fix; no comparability with a paid vendor row; not the generic native proof of #140 either: the two do not stand in for each other
  - documents: `docs/benchmark/swebench-native-qualification.md`, `experiments/README.md (The native lane on a SWE-Bench task, #143)`
  - where it is asserted: `experiments/docker/tests/test_vibe_swebench.py`
- **note**: One real SWE-Bench Verified instance, in its own OFFICIAL image, from its own base_commit, graded by the OFFICIAL grader. The layer on top is the same pinned CLI and plugin; the answer key (gold patch, test patch, FAIL_TO_PASS) stays on the host and is never mounted. A resolve is not expected: the scripted provider attempts no fix.
- **exact command**: `PYTHON=<python with swebench==3.0.0> TE_SWEBENCH_QUALIFY=1 TE_SWEBENCH_INSTANCE=psf__requests-2317 TE_SWEBENCH_REPO=<site-packages> TE_SWEBENCH_GRADING=<grading.json> TOKENECONOMIZER_SWEBENCH_TASKS=<tasks.json> bash experiments/scripts/launch/docker_native_smoke.sh -k swebench`

## `vibe/te_harness.docker_native.webbench/webbench-single-conversation`

- **verdict**: UNQUALIFIED (smoke proof, 1 conversation(s) per task, campaign: no)
- **agent / runner / configuration**: `vibe` / `te_harness.docker_native.webbench` / `webbench-single-conversation`
- **versions**: {"base_image": "python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016", "mistral_vibe": "3.2.1", "pins_fingerprint": "9893e4c241d492977877c8d46e18f81cae6b162df1840b9ed87dca846f75430e", "plugin_build": "scripts/build_plugin.py --vibe", "python": "3.12"}
- **registered hooks**: `session_start`, `pre_agent`, `post_tool`, `post_agent`, `session_end`
- **effective configuration**: `{"arm": "code-memory-only", "benchmark_retry_rule": "TE_WEBBENCH_RETRY, default 2: the lane a campaign runs is multi-conversation, which is NOT the configuration this proof ran", "cadence": {"first_tick": "the fourth finished conversation (last_propose starts at -1)", "product_default": 3, "propose_every": 5, "source": "te_bench.mechanism_arms.PROPOSE_EVERY", "unit": "finished conversations, never tasks"}, "evaluator": "apps/eval/dist/index.js --auto-run --config <config> --without-local-config, in its own Node+Playwright container", "homes": {"state_home": "/state", "vibe_home": "/vibe"}, "model": "scripted", "paid_measurement": false, "provider": "scripted (experiments/docker/provider_server.py)", "qualified_conversations": 1, "tasks": 5}`
- **Series identity**: fields workload, agent, model, arm, seed, versions, configuration; homes `/state` / `/vibe`; resume refused as `series-diverged`
- **docker**: image.require_docker (code no-docker); the evaluator image is its own refusal (no-evaluator-image)
- **plugin**: image.require_plugin_install (code no-plugin) over the bundle the pins' build rule produces
- **volume**: session.require_mount (code not-a-mount): the attempt tree a proof is filed against is the tree the agent edited, at the same absolute path
- **hooks**: image.require_hooks (code unregistered-hooks); the plugin's own post_tool is what fires, and the harness bridge is refused
- **trace**: export.require_native_trace (code no-native-trace) and webbench's own no-trace refusal
- **parity**: webbench.versions_of_run compares the versions read from what ran against the row; a missing one is no-version
- **proof**: #146
  - attests: the historical lane's agent, plugin and official evaluator all run in containers; five conversations at the benchmark cadence, each in the tree it was attested against; the plugin is the only learner: the harness Code Memory bridge is refused (double-learning); no evaluator, no evaluator image and no daemon are named refusals, never a host run
  - does **not** attest: no multi-conversation qualification: the proof ran one conversation per task and the benchmark lane retries twice; no Web-Bench score: the free proof answers from a scripted provider and the graded attempt was a deliberate miss; no campaign, no paid measurement, no value claim
  - documents: `experiments/README.md (The Web-Bench control, in Docker, #146)`
  - where it is asserted: `experiments/docker/tests/test_webbench_lane.py`
- **tracker**: #148 (a multi-conversation qualification is not written yet)
- **note**: SMOKE-PROVEN ONLY. The Web-Bench control runs off the host (the agent, the plugin and the official evaluator in containers), and the free proof ran five conversations, one per task, on a scripted provider. The benchmark lane retries each task twice by its own rule (TE_WEBBENCH_RETRY, default 2), so the lane a campaign would run is MULTI-CONVERSATION and this proof does not cover it: webbench.require_campaign refuses a campaign without a distinct qualification that names it, and ADR-0006 keeps the first Docker qualification on a one-conversation lane. Nothing here lowers the retry rule to make the two fit.
- **exact command**: `bash experiments/scripts/launch/docker_native_smoke.sh -k webbench`

## `vibe/te_harness.docker_native/native-session`

- **verdict**: qualified for a run (session proof, 1 conversation(s) per task, campaign: no)
- **agent / runner / configuration**: `vibe` / `te_harness.docker_native` / `native-session`
- **versions**: {"base_image": "python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016", "mistral_vibe": "3.2.1", "pins_fingerprint": "9893e4c241d492977877c8d46e18f81cae6b162df1840b9ed87dca846f75430e", "plugin_build": "scripts/build_plugin.py --vibe", "python": "3.12"}
- **registered hooks**: `session_start`, `pre_agent`, `post_tool`, `post_agent`, `session_end`
- **effective configuration**: `{"arms": ["baseline", "inject-only", "code-memory-only", "code-memory-microskills"], "cadence": {"first_tick": "the fourth finished conversation (last_propose starts at -1)", "product_default": 3, "propose_every": 5, "source": "te_bench.mechanism_arms.PROPOSE_EVERY", "unit": "finished conversations, never tasks"}, "deadline": "TE_NATIVE_DEADLINE (default 900 s, the bounded completion gate)", "homes": {"state_home": "/state", "vibe_home": "/vibe"}, "model": "scripted", "paid_measurement": false, "provider": "scripted (experiments/docker/provider_server.py, one container per run on te-<run_id>)"}`
- **Series identity**: fields workload, agent, model, arm, seed, versions, configuration; homes `/state` / `/vibe`; resume refused as `series-diverged`
- **docker**: image.require_docker (code no-docker), re-measured by te_bench.qualification.preflight
- **plugin**: image.require_plugin_install (code no-plugin) over the bundle `scripts/build_plugin.py --vibe` produces; preflight rebuilds that bundle from scratch
- **volume**: session.require_mount (code not-a-mount): a token written into <run>/state is read back at /state inside the container
- **hooks**: image.require_hooks (code unregistered-hooks) over the types hooks.toml registers; the ones that FIRED are read from $VIBE_HOME/logs/session
- **trace**: export.require_native_trace (code no-native-trace): the CLI's own journal plus the export taken before removal
- **parity**: series.versions_of(pins) is this row's `versions`, compared by fingerprint; a moved pin is no-parity
- **proof**: #140, #141, #142
  - attests: the plugin loads inside the container and four required hooks fire; session_end is registered but not emitted by this CLI, read from the CLI's own session journal; the fold, the save and the export land before the container is removed; one state home survives containers, and a second Series shares neither identity nor state; the four arms run at the benchmark cadence, each as its own Series, with deliveries counted from the provider's requests.jsonl
  - does **not** attest: no SWE-Bench task, no official image, no official grader, no resolved rate; no paid model measurement: the provider is scripted; no campaign and no value measurement: #136's workload is a separate gate
  - documents: `experiments/README.md (The Docker native lane, #140)`, `experiments/README.md (The Series A/B, #141)`, `experiments/README.md (The four arms, #142)`
  - where it is asserted: `experiments/docker/tests/test_native_session.py`, `experiments/docker/tests/test_series.py`, `experiments/docker/tests/test_arms.py`, `experiments/docker/tests/test_native_refusals.py`
- **note**: The base proof of the perimeter: the real pinned Vibe CLI and the real plugin in python:3.12-slim, on a synthetic checkout, answered by a scripted provider on the run's own network. One Series, up to four arms, one conversation per session. It is a proof of the PATH, not of a benchmark: no task, no official image, no official grader, no paid call.
- **exact command**: `TE_DOCKER_NATIVE=1 bash experiments/scripts/launch/docker_native_smoke.sh -k "native or series or arms"`

## `vibe/te_harness.vibe_swebench:make_runner/historical-no-plugin`

- **verdict**: UNQUALIFIED (none proof, 1 conversation(s) per task, campaign: no)
- **agent / runner / configuration**: `vibe` / `te_harness.vibe_swebench:make_runner` / `historical-no-plugin`
- **registered hooks**: none -- the plugin is not installed on this lane (#154), so it registers nothing
- **effective configuration**: `{"benchmark_cadence_tasks": 5, "conversations_per_task": 1, "isolated_home": "one config.toml per task under the run directory, mounted at /tmp/vibe-home", "plugin": "absent", "transport": "vibe-cli (--output streaming, --output-dir)"}`
- **docker**: the agent runs inside the task container, the instance's official image, one container per task; the harness mounts its CLI install tree read-only and the task's own home and export directory from the run directory
- **plugin**: **absent** (no install): no bundle build and no plugin install: the home is one config.toml that disables every plugin, `require_no_plugin_install` refuses a home that carries one, and te_bench/comparative.py refuses a plugin-native lane by module
- **volume**: the task container is the isolation boundary; the harness copies /testbed out and attests that copy as the attempt's root when an arm arms Code Memory
- **hooks**: the benchmark registers its own pre_tool guard and post_tool relay in the isolated home's hooks.toml and probes the registered command inside the container; the plugin registers nothing here
- **trace**: vibe-exports.jsonl per task, one line per invocation copied verbatim from the CLI's own export.json, whose `outcome` (Vibe's closed RunOutcome taxonomy) is the terminal this host states
- **parity**: one conversation per task on both sides (ADR-0006 revision); the component parity is #156's measurement, not a claim of this row
- **proof**: none
  - does **not** attest: no Docker run: the factory, the refusals, the isolated home, the argv and the export arithmetic are covered by offline tests only, and the CLI is faked in them; no real CLI and no paid call: nothing here says what a Vibe task costs or whether it resolves; no parity between the historical harness and the native plugin: that is #156, and it is not opened here; no campaign: no workload, full-parity or budget gate is opened by this row
  - documents: `experiments/te_harness/vibe_swebench.py (the lane's own statement)`, `experiments/README.md (The comparative benchmark lane, #154/#155)`
  - where it is asserted: `experiments/tests/test_vibe_swebench.py`
- **tracker**: #166
- **note**: UNQUALIFIED, and stated so it cannot read as an omission. This is the historical SWE-bench lane on Vibe (#166, the free half): the real CLI inside the instance's official image, the official grader, the plugin ABSENT rather than installed and silenced, and no scaffold. Wiring is now proven in a container: Vibe 3.2.1 ran on django__django-7530, made one tool call, left a real diff, and the official grader applied and scored it (patch_successfully_applied: true). That session attempted no fix, and the resolved:true it produced is the pinned row's known defect -- it scores a test that already passes (ADR-0007) -- not a fix. Ten paid Django tasks have since run in two arms (seed 0, --development): 9 of 10 resolved in each, 20 conversations, 0.65 USD, graded through the derived profile of ADR-0007 -- and the Code Memory arm delivered no card at all, so its cost difference is variance, not effect (docs/benchmark/swebench-historical-vibe-paid-run-166.md). A development run is still not a qualification: nothing here is attested and a launch is refused (unqualified-lane). What would qualify it is a run outside development mode over the whole frozen selection.
- **exact command**: `python3 -m te_bench.qualification --require --agent vibe --runner te_harness.vibe_swebench:make_runner --configuration historical-no-plugin`

## `vibe/te_harness.webbench:make_runner/historical-host`

- **verdict**: UNQUALIFIED (none proof, 1 conversation(s) per task, campaign: no)
- **agent / runner / configuration**: `vibe` / `te_harness.webbench:make_runner` / `historical-host`
- **docker**: **nothing**
- **plugin**: **nothing**
- **volume**: **nothing**
- **hooks**: **nothing**
- **trace**: **nothing**
- **parity**: **nothing**
- **proof**: none
  - does **not** attest: no Docker perimeter: this is the host path #146 replaced; no native trace from the plugin's own hooks in a container, and no parity with the containerised row
  - documents: `experiments/README.md (The Web-Bench control, in Docker, #146)`
- **note**: UNQUALIFIED. The historical Web-Bench Vibe lane, which ran the CLI and the plugin on the HOST; #146 moved that lane into containers and its smoke proof is the row above, not this one. The host lane is kept apart on purpose: a containerised lane and a host lane are different configurations, and one never stands in for the other.
- **exact command**: `python3 -m te_bench.qualification --require --agent vibe --runner te_harness.webbench:make_runner`

## `vibe/te_harness.webbench:make_runner/historical-no-plugin`

- **verdict**: qualified for a run (session proof, 1 conversation(s) per task, campaign: no)
- **agent / runner / configuration**: `vibe` / `te_harness.webbench:make_runner` / `historical-no-plugin`
- **versions**: {"base_image": "python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016", "mistral_vibe": "3.2.1", "pins_fingerprint": "9893e4c241d492977877c8d46e18f81cae6b162df1840b9ed87dca846f75430e", "plugin_build": "scripts/build_plugin.py --vibe", "python": "3.12"}
- **registered hooks**: none -- the plugin is not installed on this lane (#154), so it registers nothing
- **effective configuration**: `{"agent_transport": "vibe-cli (--output streaming, --output-dir)", "api_pricing": "tokeneconomizer/api_pricing.py MISTRAL_RATES; dollars are API estimates, never vendor charges", "benchmark_cadence_tasks": 5, "conversations_per_task": 1, "evaluator_mode": "development: a 5-task subset of the 20-task stream grades at a 2s Playwright timeout, stricter than a full stream", "model": "deepseek-v4-1-flash-1017", "observed_cost_usd_api_estimate": 0.0723, "plugin": "absent", "retry": 1, "tasks_run": 5}`
- **Series identity**: fields workload, agent, model, arm, seed, versions, configuration; homes `code-memory-only/react_s0/code_memory_state` / `isolated per task under the task's run directory (VIBE_HOME and HOME both isolated)`; resume refused as `series-diverged`
- **docker**: the Web-Bench evaluator is the official one, run in its own container (experiments/docker/webbench-eval); the Vibe CLI runs on the host in this lane
- **plugin**: **absent** (no install): no bundle build, no TE_CODE_MEMORY, no plugin hook on this configuration: te_bench/comparative.py refuses a plugin-native lane by module, and nothing on the path installs one
- **volume**: each attempt gets its own host tree (ws-attempt<N>), attested to the Code Memory stage before the agent runs, so a capture is verified against the bytes the agent read
- **hooks**: the driver registers its own PostToolUse relay in the isolated Vibe config and probes the registered command before the series starts; the plugin registers nothing here
- **trace**: vibe-exports.jsonl beside transcript.jsonl, read after each task: one line per CLI invocation, copied from the export.json Vibe writes when the run ends, and its `outcome` (closed RunOutcome taxonomy) is the terminal that makes the conversation finished. A killed run leaves no line.
- **parity**: one conversation per task on both sides (ADR-0006 revision); the component parity is #156's measurement, not a claim of this row
- **proof**: #155
  - attests: five Web-Bench tasks (react task-1..task-5, seed 0) ran on the host through Vibe CLI 3.2.1 with the plugin absent, and each attested exactly one CLI invocation, one terminal event and learned: true; the terminal is Vibe's own statement, not the harness's: every task's export.json carried outcome `finished` (exit 0) and the harness copied it verbatim into vibe-exports.jsonl; the Code Memory relay was armed and used: 11, 20, 19, 20 and 18 after-tool calls across the five tasks, so a delivery of zero would have been visible; the official Web-Bench evaluator graded all five tasks resolved=true on one attempt each, at the protocol's one-conversation retry of 1
  - does **not** attest: no campaign: `campaign` stays false, and the driver asks the matrix for a campaign, so a launch still needs either a campaign-qualified row with its own proof or a reviewed gate; no full-stream grading: five tasks of a twenty-task stream puts the evaluator in development mode (2s Playwright timeout), so these grades are stricter than a full stream's; no parity with the native plugin, and no multi-seed measurement: #156 owns both; no value claim: one arm (code-memory-only), one project, one seed, five tasks
  - documents: `experiments/README.md (The comparative benchmark lane, #154/#155)`, `docs/adr/0006-product-and-benchmark-proposer-cadences.md (Revision of 11 December 2026)`
  - where it is asserted: `experiments/tests/test_comparative_protocol.py`, `experiments/tests/test_comparative_lane.py`
- **tracker**: #155
- **note**: ATTESTED 11 December 2026 by one bounded run, artifacts outside the repository (/private/tmp/te-spec154/proof-results): Web-Bench project `react`, tasks task-1..task-5, seed 0, TE_WEBBENCH_RETRY=1 so the protocol's one conversation per task is the lane's own retry rule. Every task attested one CLI invocation and one terminal event (learned: true, learning: one-conversation), Vibe's export.json reported outcome `finished` and exit 0 in all five, the Code Memory relay delivered 11/20/19/20/18 after-tool calls, and the official evaluator graded all five resolved=true on one attempt each (API estimate $0.0723 total). The lane is HOST: the Vibe CLI runs on the host as it always has and only the evaluator is containerised. `campaign` stays false -- a campaign is a bigger claim than five tasks on one seed, and #156's parity is still its own measurement. Its `versions` are this checkout's pins, the ones the proof was made against; the lane's own runtime facts -- Vibe 3.2.1 on the host -- are in `effective`.
- **exact command**: `python3 -m te_bench.qualification --require --agent vibe --runner te_harness.webbench:make_runner --configuration historical-no-plugin`

## What this matrix does not claim

- It does not claim the **#136 workload**, the **full parity** of the Docker perimeter, or the **budget**: they are separate gates, and a qualified row is qualified for a run, not for a campaign.
- It does not claim any lane it has no row for, including the historical host lanes of claude / copilot / codex / pi: those stay UNQUALIFIED until their own proof exists (Pi is tracked by #123).
- It does not qualify a **multi-conversation** lane. The Web-Bench benchmark retries each task twice by its own rule (`TE_WEBBENCH_RETRY`, default 2); the smoke proof ran one conversation per task and a passing single-conversation test does not authorize a retried lane (ADR-0006).
- It does not change any protocol, cadence or profile. The benchmark cadence and the product default are read from the code they live in and reported apart; nothing here sets one.
