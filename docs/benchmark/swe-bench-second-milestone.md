# SWE-Bench is Code Memory's second milestone

Status: framing study, decision pending. This is ticket #81, under the benchmark parent #29 and
the single specification #76. It records what the SWE-Bench lane can and cannot do today, then
proposes. It authorises nothing: no code change, no paid call, no campaign.

> **Replaced on 11 December 2026 (#155) — the status line only.** "Decision pending" described
> 8 December, before the workload was chosen. The decision was taken on 10 December and is not
> pending: the main scenario is **the 277 TE tasks**, in their existing order, instead of the
> 232-task CL curriculum ([`swebench-cl-136`](swebench-cl-136/README.md)), with the TE manifest
> and its Docker qualification published separately
> ([`te-workload-136`](te-workload-136/README.md)). This does not mean the milestone is reached:
> the grader's negative control still fails on `django-7530`, the v2 stock is not finished and
> no campaign ran, which the body below still states. The rest of this study is dated evidence;
> the active criteria belong to #136/#158 (qualification and grading), #133/#160/#161 (campaign)
> and #154 (benchmark architecture).

Web-Bench/Pi is the first milestone (#73, #74, #75). SWE-Bench stays in #29's objective as a
second workload, evaluated on the same historical harness, with an agent that harness already
has -- explicitly **not** with a new Pi SWE-Bench runner (#29, "Arbitrages transversaux",
3 December 2026). A Web-Bench result never covers SWE-Bench, and nothing in this document may be
quoted as if it did.

Vocabulary is `GLOSSARY.md`'s: a **Benchmark Series** is project × agent/model × arm × seed
(`GLOSSARY.md:11`), a **Benchmark Attempt** is one conversation on one task (`:14`), a
**Benchmark Workspace** is the working files of one attempt (`:17`).

Every statement below is either a fact at a cited line of this repository, or a proposal marked as
one. Citations are `path:line` from the repository root; a bare `:NNN` continues the file named in
the same row or paragraph. Two basenames are ambiguous here, so they are abbreviated rather than
repeated in full: `swebench.py` and `webbench.py` always mean the harness files
`experiments/te_harness/swebench.py` and `experiments/te_harness/webbench.py` -- never the workload
adapters of the same name under `experiments/te_bench/adapters/`. Likewise `code_memory_stage.py`,
`code_memory_channel.py` and `facade.py` are the ones in `experiments/te_bench/`, and
`observation.py`, `proof.py`, `distiller.py`, `stage.py`, `paths.py` and `fold.py` are the ones
under `tokeneconomizer/code_memory/` unless `plugin/` is named. Where a fact needs a paid run to
establish, it is stated as a gate in §9 rather than assumed.

## 1. The refusal, and why it is a refusal

A Code Memory arm on the SWE-Bench lane does not silently under-deliver: it is refused before the
first paid task.

- The driver checks the runner as soon as the arm activates Code Memory:
  `experiments/scripts/run_experiment.py:441-444`.
- `require_code_memory_channel` (`experiments/scripts/run_experiment.py:236-258`) refuses a runner
  whose `run_task` does not **name** `code_memory_after_tool` in its signature (`:250`), because a
  runner that takes the hook in `**run_kwargs` and drops it would run exactly like a baseline
  while its rows are filed under a Code Memory arm's name (`:243-249`, message `:251-258`).
- Every SWE-Bench runner has exactly that signature -- `run_task(self, task, *, arm, injected,
  exclude_tools, run_dir_path, **run_kwargs)` at `swebench.py:1296`, `:2277` (Copilot) and `:2721`
  (Codex) -- so the lane exits with `runner ... does not accept a 'code_memory_after_tool'
  parameter`.
- The refusal is pinned by test: `experiments/tests/test_code_memory_channel.py:306-316`
  (`test_the_driver_accepts_the_webbench_lane_and_still_refuses_swebench`), and by
  `experiments/tests/test_code_memory_wiring.py:297` on the wiring side.
- It is documented as a compatibility limit: `experiments/README.md:261` (the table) and `:265`
  (the SWE-Bench row -- the agent runs INSIDE the task container, where this repository's
  Code Memory is not importable and the series' state is not mounted).

Keeping the refusal is the right default, and the reason is the same class of error `load_runner`
already refuses (`experiments/scripts/run_experiment.py:182-232`): plausible numbers attributed to
a configuration that never ran. So this milestone does not start by relaxing the check. It starts
by giving the lane something true to name.

## 2. The lane as it stands

| | Fact | Citation |
|---|---|---|
| Agents | `claude`, `copilot`, `codex`; a label with no runner raises instead of falling back | `experiments/te_harness/swebench.py:2760-2764`, `swebench.py:2779-2782` |
| Where the agent runs | inside the instance's official image (`swebench/sweb.eval.x86_64.<instance>:latest`), working dir `/testbed`, `HOME=/tmp/agent-home` (claude, codex) or `/home/agent` (copilot) | `swebench.py:375-377`, `:740-761`, `:2083-2107`, `:2464-2491` |
| Container lifetime | one container per task, started in `run_task`, removed in the `finally` | `swebench.py:1329`, `:1057-1083` |
| Questions per task | one agent segment plus spiral continuation segments **in the same container**; there is no retry loop, unlike Web-Bench's `ws-attemptN` | `swebench.py:1355-1367` |
| Grading | the agent's `git -C /testbed diff`, then the official eval script run in the same container and scored by `get_eval_report` | `swebench.py:1029-1047`, `:1482-1508`, `:460-497` |
| The agent's revision | a real Git checkout of the repository at the instance's `base_commit` | `swebench.py:1-23`, `:1041` |
| Workload | 6 repositories, 229 recorded instances, seeds 0/1/2; `SWEBENCH_ADDED` minus `SWEBENCH_EXCLUDED` gives 277 runnable | `experiments/te_bench/workloads.py:140`, `workloads.py:325`, `:381-424` |
| Cost basis | per-row tokens from the stream's terminal `result` event (`pricing.effective_tokens` reads them); Claude also carries the CLI's own `total_cost_usd`, while Copilot and Codex carry `null` and are exempt from `vendor_cost_missing` | `swebench.py:1902-1932` (`cost_usd_vendor` at `:1917`), `:2261`, `:2706`; `experiments/scripts/aggregate.py:187`, `:207` |
| Planning cost | the launcher's estimate uses the measured $0.34 per task-run | `experiments/scripts/sweep_plan.py:103-107` |
| Anti-leak, hook layer | a stdlib guard `docker cp`'d into the container, registered in the agent's own settings file, and **proved to refuse** its probe | `swebench.py:788-836`, `:918-934`, `:941-965` |
| Anti-leak, DNS layer | the answer-key hosts blackholed in the container's `/etc/hosts`, proved by resolution | `swebench.py:838-890` |
| Anti-leak, trace side | `answer_key_attempts` counted from the transcript afterwards -- the agent-independent number | `swebench.py:110-145`, `:1407` |
| Row provenance | `net_guard_installed`, `net_guard_blocks`, `answer_key_hosts_blocked`, `answer_key_attempts` | `swebench.py:1402-1407` |
| Code Memory anywhere in the file | none: the string does not appear outside a comment about the proposer prompt | `experiments/te_harness/swebench.py` (grep) |

Three consequences shape everything below.

1. **The container already carries a hook contract this lane has proven.** The guard is a Python
   file copied in (`swebench.py:810-811`), an interpreter resolved inside the image and written
   absolute (`:819-822`), an entry merged into the agent's own settings file (`:918-929`), and a
   probe that proves the entry refuses (`:941-965`). A post-tool entry is the same four steps on
   the same files.
2. **The series state a Code Memory arm needs already exists.** `CodeMemoryStage` keys the real stock
   on the series' cell, not on a task's checkout
   (`experiments/te_bench/code_memory_stage.py:91-95`), which is exactly the SWE-Bench situation:
   one series, a different container and a different revision per task.
3. **Nothing on this lane is host-readable.** `/testbed` lives inside a container that `_stop`
   removes (`swebench.py:1057-1083`), and no row field names a root the driver can open
   (`:1396-1415`).

## 3. What each SWE-Bench agent can actually do

Code Memory's hosts are `("claude", "pi", "copilot")` (`tokeneconomizer/code_memory/fold.py:17`), and
delivering into one additionally needs that agent's payload/answer adapter
(`tokeneconomizer/plugin/hosts.py:1373-1375`). The intersection with this lane:

| | `claude` | `copilot` | `codex` |
|---|---|---|---|
| A Code Memory host | yes | yes | **no** -- refused twice, at the stage (`code_memory_stage.py:82-86`) and at the channel (`code_memory_channel.py:53-58`); documented at `experiments/README.md:272` |
| Settings file that can carry a hook | `$HOME/.claude/settings.json` (`swebench.py:931-934`) | `$COPILOT_HOME/settings.json`, flat entry, matcher `bash` (`swebench.py:2109-2158`) | `$CODEX_HOME/hooks.json` (`swebench.py:2533-2552`, `experiments/te_harness/codex.py:89`) |
| Post-tool entry registered today | **none**: only `PreToolUse`, matcher `Bash` (`swebench.py:920-921`, `:931-934`) | **none**: only `preToolUse` (`swebench.py:2135-2155`) | **none**: `PreToolUse` only (`swebench.py:2550`) |
| Post-tool delivery evidence for this CLI | the model-side half is verified: `PostToolUse` `additionalContext` is followed in the same turn on 2.1.286, through the plugin (`docs/PLUGIN.md:110-116`); the **settings-file** entry this lane would write has never been watched firing (`experiments/README.md:266`) | **live on CLI 1.0.119**, but on the Web-Bench host lane, not in a container (`experiments/scripts/code_memory_copilot_probe.py:106`, `:198-206`, `:238`; `experiments/README.md:266`) | n/a |
| Observation reader | `observation.py:78-116`: complete `Read` results from a recording, lenient reader, **no version gate** | `observation.py:218-260`: reads only when `session.start.context.copilotVersion` is exactly `1.0.105` (`:226-227`) **and** the result carries full truncation telemetry (`:237-256`) | — |
| What the reader needs on disk | a `toolUseResult.file` block with `content`, `startLine`, `totalLines`, `numLines`, no `truncatedByTokenCap` and no `originalSize` (`observation.py:94-112`) | the CLI's own `session-state/<id>/events.jsonl` | — |
| Path/proof correspondence | admission needs only a root string plus the observed bytes (`proof.py:7-17`); delivery re-reads `root/path` **on the host filesystem** and fails closed (`:20-28`) | same | — |

The README records the settings-file half as unverified in its own words: the entry was never run
on that CLI, because the development machine has the CLI but no subscription
(`experiments/README.md:266`). Assembling two verified halves is not a verified whole, and that
sentence is the README's own.

Two independent measurements, not one, decide the agent: **delivery** and **observation**.

- **Claude Code** has the observation half with no version gate, and its hook file is the very
  file this lane already writes and probes. What is missing is one live proof that the registered
  entry fires and its block reaches the model *from a settings entry*.
- **Copilot** has the only delivery observed live, but its learning half is pinned to one CLI
  build (`observation.py:226-227`, restated in
  `tokeneconomizer/code_memory/README.md:270-290`) and the build the probe used is 1.0.119
  (`experiments/README.md:266`). #70's arbitration is explicit that a working injection channel is
  not proof that the plugin learns (spec #70, "Apprentissage réel Copilot"), so this is a version
  decision before it is a transport one.

One asymmetry cuts across both, and it is the most useful finding of this study.

> **Admission can work from a recording; delivery-time revalidation cannot.** `file_proof` resolves
> a root and a path and hashes the bytes it was handed (`proof.py:7-17`) -- no file on disk is
> needed, and a container path such as `/testbed/pkg/mod.py` relativizes against a `/testbed` root.
> `verify_file` opens the file on the host (`:20-28` of the same file) and returns `False` on any
> error, so a proof whose tree the driver cannot see is refused at delivery, not at admission.
> Relaxing either half is out of scope: #68 and ADR 0005 forbid inventing evidence.

## 4. The four gaps

### 4.1 Delivery: the hook runs where the driver is not

The channel is one unix socket served by the driver's own process
(`code_memory_channel.py:40-108`), spoken by a 76-line stdlib script
(`experiments/te_harness/guards/code_memory_hook.py`, `TIMEOUT_S = 2.0` at `:29`) whose answer is
formatted by the agent's own adapter (`code_memory_channel.py:152-179`). On Web-Bench the agent runs
on the host, so both ends of the socket are on the host (`webbench.py:1016-1035`, `:1055-1080`).
Inside a SWE-Bench container neither end is.

Proposals, in preference order:

- **T1 -- bind-mount the socket's directory.** `docker run -v` is an existing seam on this lane:
  `_start` already mounts the agent binary and every scaffold path (`swebench.py:743-748`,
  `:2470-2475`; a scaffold's mounts come from `experiments/te_bench/baselines/base.py:185`). The
  script is copied in exactly as the guard is (`swebench.py:810-811`), the interpreter is resolved
  in the image (`:819-822`), and the registered command names the socket by the path the container
  can see -- today `hook_command` composes `<python> <code_memory_hook.py> <socket>` from host-side
  parts (`code_memory_channel.py:140-150`). Two costs to settle before relying on it: the `AF_UNIX`
  path limit this module already reasons about (`code_memory_channel.py:211-219`), and the plan's own
  assumption of a Linux Docker host (`experiments/README.md:17`). Both must be **probed**, not
  assumed.
- **T2 -- loopback TCP to the host gateway.** Portable where a mounted socket is not, but it needs
  a listening endpoint the container may reach, a client the hook does not have, and a rule for
  what that endpoint may answer. It trades a filesystem assumption for a network one on a lane
  whose whole point is an anti-leak guard.
- **T3 -- no live delivery, fold only.** Rejected. ADR 0002 makes delivery after a naming tool call
  the single delivery rule, and an arm without it is the baseline wearing another name.

T1 is the proposal. Whichever is chosen, `run_task` must name `code_memory_after_tool`
(`swebench.py:1296`) and the row must carry the same three counters the Web-Bench lane writes
(`webbench.py:1520-1522`), for the same reason: a channel that never answered must not read like an
arm that was given nothing to deliver.

### 4.2 Proofs: the tree the agent saw is not on this host

`verify_file` opens `root / proof["path"]` on the host (`proof.py:20-28`), and the container's
`/testbed` is unreachable. `experiments/README.md:270` already states the requirement in the
harness's own words: a container lane must map its own paths to workspace-relative ones in the
calls it reports. Two of the three candidate answers are not answers:

- **R2 -- relay the observed bytes.** The product already folds read captures
  (`tokeneconomizer/code_memory/distiller.py:140-155` takes `captures=`), but those exist for
  *partial* reads: a complete read is still revalidated against the root. Relaying bytes would need
  a remote-verification seam in the product -- a product change made to serve a measurement.
- **R3 -- copy the tree after the task.** The agent may edit a file after reading it, so post-hoc
  bytes legitimately fail `verify_file` and the Code Memory is refused as stale; and nothing is
  deliverable *during* the task anyway.

The proposal is **R1 -- a host-visible mirror of the attempt's revision**:

- materialise a pristine copy of `/testbed` **once per instance** (a `docker cp` from a throwaway
  container, cached by `instance_id`, which never changes), then copy it per task into the run
  directory and start the task container with `-v <run>/testbed:/testbed`;
- the row then states `code_memory_workspace` exactly as the Web-Bench lane does
  (`webbench.py:1038-1053`), and `CodeMemoryStage.after_task`
  (`experiments/te_bench/code_memory_stage.py:140-169`) verifies the fold against the bytes the agent
  worked on;
- the channel adapter rewrites the payload's cwd and the call's paths from container `/testbed` to
  the host mirror before handing them to `after_tool` (`code_memory_stage.py:112-137`), rejecting
  anything outside the mount as an external read -- #68's rule, not a new one.

What must be measured before R1 is adopted rather than asserted: the per-task copy cost for the
largest repository in the workload, ownership (`git` refuses a tree owned by another user, so
`safe.directory` must be set, not hoped for), and that `git diff -- .` and the official eval script
behave identically over a bind mount -- both operate on `/testbed` and its `.git`
(`swebench.py:1041`, `:1502`). R1 also changes container start-up for the Code Memory arms only, so
baseline and inject-only keep their exact behaviour. That is the constraint a reviewer should
check first.

### 4.3 Observation: which recording carries the reads

`_claude_reads` reads a `toolUseResult.file` block (`observation.py:94-112`). No code in this
repository *produces* that block: it appears in `observation.py` and in fixtures
(`tests/test_code_memory_workflow.py:43`, `experiments/tests/test_code_memory_wiring.py:124`), and
nowhere else. Both lanes write the CLI's own streamed JSON into `transcript.jsonl`
(`swebench.py:1152`, `webbench.py:1169-1170`) and fold that same file. So "does `claude -p
--output-format stream-json` carry `toolUseResult`?" is an open measurement, and it is **shared
with the first milestone**: if it does not, #73/#75 face it on Web-Bench too. This study flags it
and does not settle it (see M2.4 in §8, and §11).

The lane already has the honest fallback: `_session_log_text` reads Claude Code's own session log
out of the container (`swebench.py:1191-1214`, `cat $HOME/.claude/projects/*/*.jsonl`), which is
the format `tokeneconomizer/trace/claude.py:191-199` describes. #70 already ordered the native
transcript for Pi, so harvesting the native log here is the same decision, not a new one.

### 4.4 Series identity across per-task revisions

This gap is smaller than Web-Bench's, and that is the finding:

- SWE-Bench workspaces **are** Git checkouts at a known revision, so ADR 0005's attested git-less
  workspace does not apply here, and #80's multi-worktree provenance is not a prerequisite either.
- The series stock is already keyed on the cell (`code_memory_stage.py:91-95`), and a task has
  exactly one root, so the "last root wins" hazard of a multi-attempt stream does not arise.
- What *is* needed is that the stock survives across tasks while each task's proofs are verified
  against **that** task's revision: a Code Memory learned at `base_commit` N is revalidated in task
  N+1's tree at a different revision and refused if the code moved (`proof.py:20-28`). That is the
  existing stale-proof rule -- a behaviour to pin with a test, not a mechanism to add.
- One identity question is deliberately left open: whether the series key should move to the
  product's native repository identity (`tokeneconomizer/plugin/paths.py:272-300`, keyed on the
  normalized `origin` remote) instead of the cell root that `paths.py:17-22` derives from a path.
  The native key is what #68 wants for ordinary repositories, and each image is a checkout of a
  real repository; but whether the images' `.git/config` carry an `origin` -- and which one -- is a
  per-image fact to verify before relying on it. Until then the cell key stays, and it is correct:
  the cell *is* the series.

## 5. What is reused, and what is not needed

The milestone reuses #68's production primitives unchanged. Nothing here duplicates a rule.

| Primitive | Where it is reused | What the harness adds |
|---|---|---|
| Fold of one finished session | `tokeneconomizer/code_memory/distiller.py:140-155` (`captures=`) | the root, through `code_memory_workspace` |
| Observation readers | `observation.py:53-116` (claude), `:218-260` (copilot) | which recording is written where |
| Proofs | `proof.py:7-17`, `:20-28` | a host-visible mirror to verify against (§4.2) |
| Selection, allowance, dedup, stale rule | `stage.py:110-181` via `CodeMemoryStage` (`code_memory_stage.py:71-181`) | nothing |
| Delivery rule | ADR 0002, `CodeMemoryChannel` (`code_memory_channel.py:40-219`) | the transport into the container (§4.1) |
| Cadence and proposer | `CodeMemoryConfig`, `code_memory_stage.py:158-166` | nothing |

Not needed for this lane, and deliberately not invented:

- **No new engine, and no second Code Memory.** The channel stays the driver's hook
  (`code_memory_channel.py:1-31`); the fold stays the product's.
- **No new Pi SWE-Bench runner.** Pi is not in this lane's `RUNNERS` (`swebench.py:2760-2764`) and
  `make_runner` refuses it (`:2779-2782`); `experiments/README.md:271` states it as a deliberate
  limit. #29's arbitration repeats it.
- **No fabricated remote or repository.** ADR 0005: attestation establishes provenance, not
  correctness.

## 6. Constraints this framing respects

- **Isolation.** Arms, seeds and models already live in the tree path above the cell
  (`experiments/scripts/run_experiment.py:450-451`); a series starts empty with `--fresh` (`:456`,
  `code_memory_stage.py:93-95`). Nothing here may create a second stock.
- **No invented proof.** A root the harness merely declared is not evidence (ADR 0005). Every proof
  stays built from observed bytes and revalidated against real bytes.
- **Anti-leak.** Every arm keeps both guard layers (`swebench.py:788-836`, `:838-890`) and the
  trace-side count (`:110-145`). A mirror must contain the repository at `base_commit` and nothing
  else -- no gold patch, no evaluator checkout -- and must be removed with the run directory. The
  hook that delivers Code Memory must not become a second route into the network: the guard is the
  only seam the agent's shell has (`:807`, `:859`).
- **Cost.** One full four-arm comparison is 72 cells and 3,324 task-runs
  (`python3 experiments/scripts/sweep_plan.py --domain swebench --show-cost`), about $1,130 at the
  measured mean before any proposer spend. One repository, four arms, three seeds is 468 task-runs
  and about $159; the same repository with two arms is 234 task-runs and about $80. These are
  heavy-tailed means, not quotes (`experiments/scripts/sweep_plan.py:103-107`). Budget validation
  stays separate and precedes any launch (#29, #70).
- **Historical compatibility.** Baseline and inject-only keep their exact behaviour; the Code Memory
  arms may differ only in what they activate. `row.json`, `transcript.jsonl`, `run_config.json`, the
  run-dir naming and the aggregator's inputs stay as they are -- `aggregate.py` reads only
  `row.json` (`experiments/scripts/aggregate.py:222`).

## 7. Proposed agent

**Claude Code**, for three reasons that are checks on the lane rather than preferences:

1. It is the lane the historical SWE-Bench rows were produced on (`swebench.py:537-553`,
   `experiments/README.md:154-170`), so a series on it can reuse references instead of re-running
   them -- #29's condition for reusing historical results.
2. It is the only Code Memory host here whose observation path carries no version gate and needs no
   capture directory: `_claude_reads` (`observation.py:78-116`) reads complete `Read` results from a
   recording, while Copilot's reader refuses any build but `1.0.105` (`:226-227`,
   `tokeneconomizer/code_memory/README.md:270-290`).
3. Its hook registration is the same settings-file merge this lane already performs and proves
   (`swebench.py:918-929`, `:931-934`, `:941-965`), so the delivery adaptation is one more entry in
   a file the lane already writes and probes -- and the model-side half of that entry is verified
   behaviour on Claude Code 2.1.286 (`docs/PLUGIN.md:110-116`).

What that choice costs, stated plainly: the settings-file `PostToolUse` entry has never been
watched firing on this CLI (`experiments/README.md:266`). That makes a live delivery probe the
**first** deliverable, not a conclusion -- see M2.1. Copilot stays the second, separately validated
lane, exactly as #76 orders it, and its blocker is a version decision, not a transport one.

## 8. Testable breakdown

Ordered; each step names what it proves, what it does not, and what it depends on. None of them
spends money.

- **M2.1 -- delivery probe on the container lane** (no arm, one task, no fold). Register a
  `PostToolUse` entry in the container's settings file next to the guard's, relay it over the T1
  socket, and watch a real tool call arrive and its block reach the model, carrying a nonce only a
  delivered block can reveal. Modelled on `experiments/scripts/code_memory_copilot_probe.py`
  (`:106` register, `:198-206` nonce, `:238` real run, `:148-174` evidence from the CLI's own log).
  Depends on T1 (§4.1). *Proves*: the channel exists end to end on this lane, from a settings
  entry. *Does not prove*: that Code Memory is learned.
- **M2.2 -- the runner names the hook.** `run_task` accepts `code_memory_after_tool`
  (`swebench.py:1296`), calls it after each executed tool call, and writes
  `code_memory_after_tool_calls` / `code_memory_injected_chars` / `code_memory_channel_installed` on the
  row (`webbench.py:1520-1522`). Depends on M2.1. *Proves*: the driver's gate
  (`experiments/scripts/run_experiment.py:250`) is satisfied truthfully, and a dead channel is
  filterable.
- **M2.3 -- host-visible revision root.** R1 (§4.2): a per-instance pristine mirror, a per-task copy
  into the run directory, the mount, the container→host path mapping in the channel adapter, and
  `code_memory_workspace` on the row. Depends on nothing but the runner. *Proves*: `verify_file` can
  hold, and a proof whose file moved is refused rather than accepted.
- **M2.4 -- observation from a real recording.** Settle which recording yields a complete read
  through `observation.reads` with `host="claude"`: the streamed `transcript.jsonl`
  (`swebench.py:1152`) or the native session log `_session_log_text` already harvests
  (`:1191-1214`, format at `tokeneconomizer/trace/claude.py:191-199`). Depends on nothing. *Proves*:
  Code Memory has something to learn from on this lane -- the difference between "no Code Memory was
  applicable" and "this lane cannot learn", which #29 requires to be distinguishable. A negative
  result here is a finding for #73/#75 too (§4.3).
- **M2.5 -- one series, deterministic.** With events and transcripts fixed in tests, run a
  multi-task series through the existing facade and prove: the stock persists across tasks, each
  task's proofs are verified against its own root, a revision change invalidates a Code Memory only
  where the code moved, one cadence step per task, and the proposer's cost charged once
  (`code_memory_stage.py:140-169`, `experiments/te_bench/facade.py:111-124`). Depends on M2.2 + M2.3
  + M2.4.
- **M2.6 -- reports.** The four arms' rows reach `aggregate.py` / `compare_arms.py` unchanged, with
  Pass@1/Pass@2 intact -- the aggregator already treats this lane as a single-attempt domain, so
  both fall back to `resolved` (`experiments/scripts/aggregate.py:326-343`) -- the Code Memory
  counters visible per task, and the cumulative `proposer_tokens` never summed as deltas
  (`:219-299`; the hazard is documented for Web-Bench and is identical here). Depends on M2.5.

Dependencies in one line: M2.1 → M2.2 → M2.5 → M2.6, with M2.3 and M2.4 independent of each other
and of M2.1 (M2.5 needs all three). Nothing in M2.1–M2.6 depends on #80, and nothing depends on new
#68 primitives -- which is why the framing can be settled before those land. If #68 changes the fold
signature (`tokeneconomizer/code_memory/distiller.py:140`), M2.5 is re-run against it.

## 9. End-to-end tests and validation conditions

Offline and deterministic, at the entry points the repo already uses. No test here spends money.

| Test | Point of entry | What it locks |
|---|---|---|
| A Code Memory arm on the SWE-Bench lane is still refused while the runner drops the hook | `run_experiment.require_code_memory_channel` (`experiments/tests/test_code_memory_channel.py:306-316`) | the gate is not widened by accident |
| The registered entry is invoked and its answer delivered | the channel + a scripted agent, as in `code_memory_copilot_probe.py` with its paid half replaced by a fake CLI | delivery, not registration |
| A dead channel is not a Code Memory result | the three row counters (`webbench.py:1520-1522` shape) | `installed: false` vs `calls: 0` |
| Path mapping accepts the mount and rejects an external read | `mentions.named_files` (`tokeneconomizer/code_memory/mentions.py:20`) through `CodeMemoryStage.after_tool` (`experiments/tests/test_code_memory_wiring.py:72`, `:235`) | #68's external-read rule |
| A proof whose file moved is refused at delivery; a valid one is delivered | `verify_file` through `Code Memory.selection` (`proof.py:20-28`) | the stale-proof rule |
| The stock persists across tasks and starts empty per series | facade + `code_memory_state/` under the cell (`code_memory_stage.py:91-95`) | isolation |
| Rows are unchanged for baseline and inject-only | `aggregate.py` on synthetic trees (`experiments/tests/test_aggregate_index.py`) | historical compatibility |
| A task that never reached grading is not a zero-cost evaluation | `aggregate.py` de-dup and denominators (`:219-299`) | report honesty, as #72 requires |

A real, paid validation is a **separate decision** with its own budget approval. Its minimum shape:
one repository, one seed, the four arms, official grading, and the Code Memory counters visible --
the analogue of #29's "petite série payante". Until it runs, nothing may be claimed: not that
Code Memory helps on SWE-Bench, not that it is measured on SWE-Bench, and not that the Web-Bench
first milestone covers this workload.

## 10. Decisions for the maintainer

1. **Transport.** Bind-mounted unix socket (T1) or host-gateway TCP (T2)? T1 needs confirmation on
   the campaign host that a bind-mounted `AF_UNIX` socket is reachable from a container, and that
   the container-side path stays inside the limit the channel already respects
   (`code_memory_channel.py:211-219`). If it is not reachable, T2 reopens the anti-leak question of a
   reachable endpoint.
2. **The mirror (R1).** Accept a per-instance pristine copy plus a per-task copy into the run
   directory, mounted over `/testbed`, **for the Code Memory arms only**? It is the only option found
   that keeps `verify_file` honest without a product change, and it has a measurable cost and a
   `git` ownership caveat.
3. **Agent order.** Claude Code first, Copilot second and gated on a version decision
   (`observation.py:226-227`)? Or Copilot first because its delivery is the only one observed live,
   accepting that its learning half may be inert until that build question is settled?
4. **Transcript source.** Fold the lane's streamed transcript, or harvest the native session log
   (`swebench.py:1191-1214`, format at `tokeneconomizer/trace/claude.py:191-199`) as #70 ordered for
   Pi? The second is more faithful and adds a container→host copy; M2.4 settles which one carries
   reads.
5. **Series identity.** Keep the cell-derived key (`paths.py:17-22`) or move to the native
   `origin`-based identity (`tokeneconomizer/plugin/paths.py:272-300`) once the images' remotes are
   verified? The first is what the harness already does; the second is what #68 wants for ordinary
   repositories.
6. **Scope of the first paid run.** One repository, four arms, three seeds (468 task-runs, about
   $160) or a smaller `--limit` pilot? #29 requires budget validation before any campaign, and a
   paid series still requires one after this framing.

## 11. What this study leaves untouched, and to whom

No file under `tokeneconomizer/` or `experiments/` is touched by this framing, and this document is
the ticket's only deliverable. The refusal stands until a lane can deliver Code Memory and prove what
it learned.

- `experiments/README.md:265` remains accurate as written today: the SWE-Bench row is the line to
  update when M2.2 lands, not before. Updating it now would claim a capability the lane does not
  have, and would collide with the concurrent README work of #71, #72, #73 and #75 -- so the pointer
  lives here rather than there.
- The shared `toolUseResult` question (§4.3) belongs to the first milestone's gates (#73's fold,
  #75's validation); this study records it so the second milestone does not rediscover it.
- Report-side honesty for unreached or ungraded tasks is #72's, not this ticket's; the row shape it
  needs is already the one listed in §9.
- Nothing here authorises a paid run, a campaign, or a code change: those need the decisions in §10
  and the separate budget validation #29 and #70 require.
