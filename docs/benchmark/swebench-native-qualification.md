# Native Vibe on one SWE-Bench task — the #143 qualification

This page documents what was actually run to qualify the native lane on SWE-Bench
(`experiments/te_harness/docker_native/swebench.py`), with the versions, the exact commands,
what the run attested, and — the part that matters most — **what it is not**.

> **The generic Vibe proof (#140 / #141 / #142) is NOT a SWE-Bench proof.**
> Those tickets prove the native plugin inside `python:3.12-slim`, on a synthetic checkout at
> `/workspace/repo`, with no `/testbed`, no instance `base_commit`, no official SWE-Bench image
> and no official grader. They attest the plugin, the Series and the four arms; they say nothing
> about a SWE-Bench task, its initial code, its test patch or `get_eval_report`. A green #140
> suite is not evidence that this lane runs, and vice versa: this page is that evidence.

## What the lane is

One task, one native conversation, in the instance's own image:

| piece | where it comes from |
|---|---|
| the task image | `swebench.image_for(instance_id)` — the **official** tag, unchanged (`te_harness/swebench.py`) |
| the layer added on top | `experiments/docker/vibe-swebench/Dockerfile`: a standalone CPython 3.12 + `mistral-vibe==<pin>` in `/opt/te`, and the plugin install in `/vibe/plugins/tokeneconomizer` |
| the container lifecycle | `_reap_exited`, `_activate_project_env`, `_start`, `_graded_diff`, `_grade`, `_stop` (inherited from `ClaudeSwebenchRunner`) |
| the plugin state | `docker_native.Series`: one `$TOKENECONOMIZER_HOME` (`/state`) and one `$VIBE_HOME` (`/vibe`) bind-mounted per Series |
| the model | `docker_native.Provider`: a scripted provider container on the run's own Docker network, no credential, no paid call |
| the fold / save / export | `docker_native.NativeSession`'s bounded completion gate (`TE_NATIVE_DEADLINE`, default 900 s) |
| the grade | the **official** grader: `make_test_spec(...).eval_script` in the container, `get_eval_report(...)` on the host |

The agent is the real CLI, reached only through `docker exec`:

```
/opt/te/bin/python3 /opt/te/bin/vibe -p "<problem statement>" --trust --auto-approve \
    --output-dir /export/session-1
```

`TE_PYTHON=/opt/te/bin/python3` is what the plugin's hooks read (the hook launcher's own escape
hatch), so `mistral-vibe` 3.2.1 (Python ≥ 3.12) and the plugin (Python ≥ 3.10) run on the pinned
interpreter while the agent's own `python3` stays the instance's conda env — the one its tests
run under.

**Why a separate interpreter at all.** `mistral-vibe` 3.2.1 requires Python ≥ 3.12 and the
official images ship 3.9–3.11 in their conda envs. Copying `python:3.12-slim`'s interpreter into
them does **not** work — it was measured on this instance and fails with
`GLIBC_2.38 not found`, the image's glibc being older. `uv` (build-time only,
`ghcr.io/astral-sh/uv:0.9.9`) installs a standalone CPython built for the older glibc, and the
CLI lands in `/opt/te`.

## Versions of this qualification

| thing | value |
|---|---|
| CLI interpreter | standalone CPython 3.12.16, installed by `uv` (`ghcr.io/astral-sh/uv:0.9.9`, a build-time tool only) into `/opt/te-runtime` |
| pins' `base_image` | `python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016` — the base of the **native** lane's image; it is *not* the SWE-Bench image's base (see `GLIBC` above) |
| Vibe CLI | `mistral-vibe==3.2.1` (pin), reported by `vibe --version` inside the container |
| plugin | built from this checkout by `python scripts/build_plugin.py --vibe` (the pins' `plugin_build`), installed at `/vibe/plugins/tokeneconomizer` |
| official grader | `TE_SWEBENCH_REPO` = the site's SWE-bench checkout/package; `swebench==3.0.0` for this qualification |
| instance | `psf__requests-2317` (SWE-bench **Verified**), image `swebench/sweb.eval.x86_64.psf_1776_requests-2317:latest` |
| instance image digest | `sha256:c6b5c8846507b5e48e307decca28dbdfa4f5ef17070c1087aacde765e8c4b178` |
| host / platform | Docker 29.5.2 on an **arm64** host; the official images are `linux/amd64`, so the task container runs under **emulation** |
| pins fingerprint | `9893e4c241d4` (see `experiments/docker/pins.json`) |

## The commands

Everything below runs from the checkout. The default suite stays offline: the SWE-Bench
qualification lives in `experiments/docker/tests/`, which `pyproject.toml`'s `testpaths` does not
name, and it is driven through the documented Docker launcher.

```bash
# 0. the official grader, in an interpreter of its own (nothing in tokeneconomizer imports it)
python3 -m venv /tmp/te143-venv
/tmp/te143-venv/bin/pip install "swebench==3.0.0" pytest

# 1. the host-only files: the grading table (gold patch, test patch, FAIL_TO_PASS) and the
#    driver's task list (instance id, repo, problem statement). NEVER committed, NEVER mounted.
/tmp/te143-venv/bin/python - <<'PY'
from datasets import load_dataset
import json
want = "psf__requests-2317"
row = next(r for r in load_dataset("princeton-nlp/SWE-bench_Verified", split="test")
           if r["instance_id"] == want)
json.dump({want: {k: row[k] for k in ("repo", "base_commit", "environment_setup_commit",
                                      "version", "test_patch", "patch", "FAIL_TO_PASS",
                                      "PASS_TO_PASS")}},
          open("/tmp/te143-swebench_grading.json", "w"))
json.dump([{"instance_id": want, "repo": row["repo"],
            "problem_statement": row["problem_statement"]}],
          open("/tmp/te143-swebench_tasks.json", "w"))
PY

# 2. the Docker suite's SWE-Bench cases (refusals + the qualification)
PYTHON=/tmp/te143-venv/bin/python \
TE_SWEBENCH_QUALIFY=1 \
TE_SWEBENCH_INSTANCE=psf__requests-2317 \
TE_SWEBENCH_REPO=/tmp/te143-venv/lib/python3.14/site-packages \
TE_SWEBENCH_GRADING=/tmp/te143-swebench_grading.json \
TOKENECONOMIZER_SWEBENCH_TASKS=/tmp/te143-swebench_tasks.json \
  bash experiments/scripts/launch/docker_native_smoke.sh -k swebench

# 3. the offline suite, unchanged and still offline
python3 -m pytest -q
```

`-k swebench` selects the two SWE-Bench modules; without `TE_SWEBENCH_QUALIFY=1` only the
refusals run and the qualification case says why it did not (it is not part of that run). With
the opt-in set, a missing prerequisite is a **failure naming the refusal**, never a skip.

## What the run attested

The row the lane produced is the attestation: every field is read from a file a component wrote,
before the container is removed.

* `initial_code` — `git rev-parse HEAD`, `git merge-base --is-ancestor <base_commit> HEAD`,
  `git diff --numstat <base_commit> HEAD` and `git status --porcelain`, **inside `/testbed`,
  before the CLI ran**. The official images carry a `SWE-bench` commit on top of `base_commit`
  (`ac2af65` on `091991be0d` for this instance, 125 files, 0 insertions, 0 deletions), so the
  rule is “base is an ancestor and no content moved” — a stricter `HEAD == base_commit` rule
  would refuse a correct image.
* `native` — `plugin_installed`, `hooks_registered` (the five declared types read from the
  *installed* `hooks.toml`), `hooks_fired` (the events the **CLI's own** session journal records
  under `$VIBE_HOME/logs/session`), `fold_completed` (`folded.json`), `saved` (a ledger row with
  usage), `exported` (the CLI's `export.json` + its session copy), the unified journal's path,
  and `series_volume` — the per-Series `$TOKENECONOMIZER_HOME`.
* `provider` — `kind: scripted`, the script's `sha256`, the run's network, `answer_key: false`,
  `paid_measurement: false`.
* `graded` / `resolved` / `eval_report` — the official grader's own answer. `resolved` is copied
  from `get_eval_report`, never inferred: `require_attested` refuses a row whose `resolved` is
  not what the report states (`invented-resolve`), and a run whose patch is empty is recorded
  `graded: false, empty_patch` — not a scored miss.
* `run_config.json` next to the row — the pins, the two images (official and derived), the
  mounts, the grading source and row (host-only), the provider script's digest, the Series and
  the timeouts.

**A resolve is not expected from a scripted provider, and none is invented.** The scripted
provider writes one marker file at the root of `/testbed` and stops; the official eval script
then applies that patch, resets the test files, runs the tests and `get_eval_report` scores them.
`resolved: false` with `patch_successfully_applied: true` is the honest answer of this lane, and
the per-test statuses are real.

## Measured outcome

Two consecutive full passes of the command in §“The commands” above, both `docker-native smoke
OK` (exit 0). The second one's evidence is on disk, git-ignored:

```
experiments/.native-runs/swebench/qualify-61339/{row.json,run_config.json,model_patch.diff,eval.log}
experiments/.native-runs/swebench/qualify-61339/native/native_series/knowledge-only-requests-s0-20261209T145338Z/
```

| what | value |
|---|---|
| instance / arm / lane | `psf__requests-2317` / `knowledge-only` / `swebench-native` |
| `initial_code` | `base_commit=091991be0da19de9108dbe5e3752917fea3d7fdc`, `head=ac2af6596a…`, `content_moved=0`, `files_in_diff=125`, `clean=true` |
| CLI | `vibe 3.2.1`, on Python `3.12.12` (`/opt/te/bin/python3`), inside the task container |
| derived image | `te-vibe-sweb.eval.x86_64.psf_1776_requests-2317:9893e4c241d4`, id `sha256:7cfafcf253d6…` |
| plugin | installed; hooks registered `session_start, pre_agent, post_tool, post_agent, session_end`; **fired** `session_start, pre_agent, post_tool, post_agent` (the CLI's own journal) |
| fold / save / export | `fold_completed=true`, `saved=true` (ledger usage `20/4`, `usage_status=complete`), `exported=true`; journal kept on the mount |
| one conversation | one `vibe -p`, one session id (`ce7bbe26-…`), one ledger row — a second record would be refused (`many-sessions`) |
| provider | scripted, 2 requests, `script_sha256=892ca618…`, `answer_key=false`, `paid_measurement=false` |
| **official grade** | `graded=true`, `patch_successfully_applied=true`, **`resolved=false`**; the eval log ends `8 failed, 135 passed in 113.89s` |
| patch | one added file `TE_NATIVE_PROBE.md` (218 bytes) — a probe, not a fix |
| wall clock | 127 s for the whole task, of which 114 s is the official eval (emulated amd64) |

`resolved: false` is the grader's answer, not a failure of the lane: the scripted provider never
attempted the fix, and 6 of the 8 FAIL_TO_PASS tests happen to pass in this environment while 5
PASS_TO_PASS tests fail (network-dependent tests under emulation). What the lane proves is that
the pipeline is real — image, CLI, plugin, hooks, fold, export, official report — not that a
scripted provider can solve the instance.

## What this qualification does NOT cover

* **One task, not a campaign.** `psf__requests-2317` is not one of the 277 tasks of
  `experiments/workloads/swebench.json` (django, matplotlib, scikit-learn, sphinx, sympy,
  xarray): it was chosen because it is the smallest official image found (~1.0 GB compressed),
  as the ticket allows. Nothing here narrows or reorders that workload; #144 owns the sequence.
* **A scripted provider, so no resolve rate.** The lane is qualified end to end — image, CLI,
  plugin, hooks, fold, export, official grade — not as a measurement of model quality.
* **Emulation.** The host is arm64 and the official images are `linux/amd64`
  (`TE_SWEBENCH_PLATFORM`, default `linux/amd64`): wall-clock is not comparable to a native
  x86_64 run.
* **No harness-side learning.** This lane deliberately has no `code_memory_after_tool` parameter:
  the native plugin is the one learner, so a harness injection is refused (`second-learner`) and
  `run_experiment.py`'s Code Memory arms refuse this runner at `require_code_memory_channel`. The
  qualified entry point is `VibeSwebenchRunner.run_task`, driven by the Docker suite.
* **One Series per task.** `#144` is what carries one Series across a curriculum; here each task
  launches its own, which is why a single task cannot reach the proposer cadence (five finished
  conversations) and no proposer tick happens.

## Refusals (no host fallback)

`NativeRefusal.code` — stable, and asserted by the tests:

| code | when |
|---|---|
| `no-grader` | `TE_SWEBENCH_REPO` unset, or it cannot supply `make_test_spec`/`get_eval_report` |
| `no-grading-table` / `no-grading-row` | the instance→grading table is missing, unreadable, or lacks the instance/fields |
| `no-official-image` | the official image is absent and pulling is off, or the pull failed |
| `no-plugin` / `unregistered-hooks` | the plugin install or one of its five hooks is missing in the container |
| `not-a-mount` | `/state` or `/vibe` is not the host's directory (a token is written and read back) |
| `not-at-base` | `/testbed` is not the instance's `base_commit` tree, or is dirty before the run |
| `no-native-trace` | the CLI wrote no unified session journal for the run |
| `many-sessions` | one task-run wrote more than one session record (this lane does not retry) |
| `second-learner` | the harness handed the lane an injection (`injected=` or `code_memory_after_tool=`) |
| `unqualified-arm` | the arm is not in the arm table, or needs a scaffold this lane cannot install |
| `open-network` | `TE_ALLOW_NETWORK_TOOLS=1` |
| `plugin-disabled` | `TE_DISABLE=1` (every plugin hook would no-op) |
| `lowered-cadence` | `TE_PROPOSE_EVERY` set (the cadence must be the configuration's own) |
| `invented-resolve` | a row claims `resolved: true` that the official report does not state |

The container is on the run's own Docker network only: it has no route to the public internet,
so the instance's GitHub PR is not a `curl` away. The grading table never enters the container.
