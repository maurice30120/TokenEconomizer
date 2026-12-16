# The native fold's last write, run under Docker (#121)

Ticket [#121](https://github.com/maurice30120/TokenEconomizer/issues/121), last lot (absorbed from
#152): finish the plugin's native finalization test under Docker with a scripted provider, reusing
the tests that already exist, and publish the commands, the SHA, the results and the limits. No new
infrastructure, no product change, no paid model call.

## What was run

From the repository root, on branch `integration/122-cod-memory-quality`, at commit
`1a081b8e39c992d2bfad23334df342e68dd80b7b`:

```bash
PYTHON=.venv/bin/python bash experiments/scripts/launch/docker_native_smoke.sh \
    -k "delayed_last_write or never_makes_its_last_write or code_memory_fold_error \
        or one_native_session_reads_code_folds_saves_and_exports or expired_deadline_keeps_state"
```

The launcher is the documented entry point for this lane (`experiments/scripts/launch/docker_native_smoke.sh`):
it refuses to run when a prerequisite is missing rather than skipping, sets `TE_DOCKER_NATIVE=1`,
puts the repository on `PYTHONPATH`, and runs `pytest experiments/docker/tests`. The image is built
from this checkout by the suite's own fixture (`te_harness/docker_native/image.py`), tagged from the
pin fingerprint — `tokeneconomizer-vibe-native:9893e4c241d4` for `experiments/docker/pins.json`, whose
`mistral_vibe` pin is 3.2.1 and whose base is a `python:3.12-slim` digest. The model answers come from
the scripted provider on the run's own network (`experiments/docker/provider_server.py`): nothing here
is paid, and no credential exists in the image.

Environment: Docker `29.10.2`, Python `3.12` (the checkout's `.venv`), same host and daemon
throughout.

## Result

```text
docker-native smoke: docker 29.10.2,  python 3.12
.....                                                                      [100%]
5 passed, 74 deselected in 40.61s
docker-native smoke OK
```

Exit code 0. The five tests, and the acceptance criterion each one settles:

| criterion (#121) | test | what it establishes |
| --- | --- | --- |
| regression: ledger and `folded.json` visible, the native last write delayed, the container not removed early | `test_native_finalization.py::test_a_delayed_last_write_keeps_the_container_until_the_fold_has_finished` | the session's container is still running after the fold's marker is visible, and the gate waits for the write that follows it |
| nominal: finalization attested, normal cleanup | `test_native_session.py::test_one_native_session_reads_code_folds_saves_and_exports` | a real CLI session reads code, folds, saves its stock and exports; the gate then releases and the container goes |
| incomplete: explicit failure, state and diagnostics kept | `test_native_finalization.py::test_a_fold_that_never_makes_its_last_write_is_refused_and_everything_is_kept`, `test_native_refusals.py::test_an_expired_deadline_keeps_state_and_writes_incomplete` | a fold that never finishes its last write is refused `incomplete`, with `incomplete.json` and the run directory kept; an expired deadline does the same |
| a Knowledge fold in error is not a successful learning, and a complete fold with nothing new is not an error | `test_native_finalization.py::test_a_code_memory_fold_error_is_reported_on_a_session_that_folded` | the error row is reported on a session that did fold, `proposed: 0` stays what it is, and the baseline's export carries no error key at all |

The order the first row asserts is the product's own, read from `tokeneconomizer/plugin/fold.py`
(`fold_locked`): the ledger row is appended, then `folded.json` is written, then
`sessions/<session_id>.json` is re-read and marked `folded: true`. The gate's three arrivals are the
session id in `folded.json`, its ledger row with positive usage, and the CLI export; the delayed-write
case is what makes the third write, not the marker, the end of the fold.

## No product change

The run reproduces the behavior the tree already had: this work adds no code to
`tokeneconomizer/plugin/fold.py`, no protocol, no lock, no cadence, no proposer, no digest rule and no
contract change. What it adds is this page and the ticket's evidence.

## Limits, stated rather than smoothed over

- **One host, one daemon.** The figures above are one run on Docker `29.10.2` with the pinned image;
  the suite starts real containers, so a slower host changes the durations, never the verdicts.
- **The fold-related subset, not the whole lane.** Five of the seventy-nine Docker tests were selected,
  because those are the four cases #121 names; the rest of the lane (`test_arms`, `test_series`,
  `test_webbench_lane`, ...) was not re-run by this page.
- **The model is scripted.** (design D2) The provider answers from a script: a passing session proves
  the plugin's plumbing, never a model's behaviour.
- **A fold that finalises is not a Code Memory that learned.** The nominal test proves the session
  finalized and its stock was saved; it does not prove a useful memory was admitted, and nothing here
  measures value or cost.
- **`docs/benchmark/vibe-plugin-validation-121/README.md` still publishes `native-cycle` as unproved.**
  That page's attestation reads the tree's artifacts without starting anything, and it cannot see a
  run made on this host. This page is the run's record; the attestation page's item keeps its own
  meaning — it names the producer it lacks on the tree it reads, and it is not a zero.
- **The image is built from the working tree**, so the evidence is only replayable at the commit named
  above.
