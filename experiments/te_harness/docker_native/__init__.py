"""The Docker native lane (#140): one real Vibe session in a container, attested.

This package is the **base** the other Docker tickets build on (#141 Series and resume, #142
arms, #143 SWE-Bench, #144 sequence, #146 Web-Bench, #148 qualification), so its public surface
is deliberately small: the validated inputs, the image, the provider, one session with its
completion gate, and the export. Everything else is a keyword argument or stays private.

What a caller needs:

    from te_harness.docker_native import Pins, load_pins, run_session

    pins = load_pins()                       # refuses an incomplete pin set
    export = run_session(pins, run_dir, repo)  # refuses every missing prerequisite
    document = export.write()                # <run>/native-export.json

and, for the same steps one at a time:

* `load_pins(path=None)` / `Pins` / `PinError` -- the pinned base image (by digest), python, the
  `latest` Vibe channel, plugin build rule and container paths, with a `fingerprint()` a report
  can state; the actual CLI version is read from the binary as separate run evidence;
* `require_docker(binary)` -- design D5's first refusal;
* `build_image(pins, run_dir)` / `IMAGE_NAME` -- the image built from this checkout, resolving
  the floating CLI afresh by default;
* `Provider` -- the scripted provider container of one run: `start()`, `requests()`, `stop()`;
* `NativeSession` / `run_session(...)` -- one session container, the bounded completion gate
  (`TE_NATIVE_DEADLINE`), and the export before removal;
* `Export` -- what the run attests (`cli`, `requests`, `session`, `fold`, `save`, `reads`,
  `export`, and `code_memory_fold` when the row states one), and `native_trace` /
  `require_native_trace` for
  the CLI's own journal. `fold.session_folded` is the fold's own last write, the fourth arrival
  of the completion gate (#152); `code_memory_fold` is the Code Memory step's own outcome, so an
  errored fold is never read as a Code Memory that learned;
* `NativeRefusal` -- every refusal, with a stable `code`: `no-docker`, `no-plugin`,
  `unregistered-hooks`, `not-a-mount`, `no-native-trace`, `incomplete`, `cli-failed`, ...
  No refusal falls back to running on the host, and none returns a zero.

#141 adds the Series, and it is a caller of all of the above rather than a second lane:

    from te_harness.docker_native import Series

    series = Series.launch("experiments/.native-runs", workload="read-the-alpha-module",
                           repo_remote="https://example.invalid/te/native-series.git")
    series.prepare()                          # the image, and the one plugin install
    series.run_session("Read pkg/alpha.py", script=".../native_series.py")
    series.stock()                            # what the native engine admitted

* `Series` -- one identity, one run directory, one state home, however many containers
  (`launch(...)` is always a fresh Series; `launch(..., resume=<run_id>)` continues that one);
* `SeriesRefusal` -- `series-diverged` (with `.field` naming what moved) and `no-series`;
* `IDENTITY_FIELDS` / `versions_of(pins)` -- the seven fields a resume compares.

#142 adds the standard comparison, and it is a caller of the Series rather than a second lane:

    from te_harness.docker_native.arms import Report

    report = Report.run("experiments/.native-runs/arms")   # four arms, four Series, attested
    report.paths                                          # (report.json, report.md)

* `arms` -- the four descriptions of `te_bench.mechanism_arms.FOUR_ARMS`, each derived from
  that arm's own configuration: its native settings, its three counts (tasks, conversations and
  proposer cycles), its trace, the delivery it is supposed to produce, the four host-side
  double-learning sites shown off, and its cost.

#144 runs a SWE-Bench-CL technical sequence, and it is a caller of the Series and of #143:

    from te_harness.docker_native import sequence

    run = sequence.Sequence.launch("experiments/.native-runs/swebench-cl/run1")
    run.qualification_document()             # the free pre-flight, before task 0
    document = run.run()                     # the pinned order, one Series, one grade per task

* `sequence` -- the pinned curriculum (`experiments/workloads/swebench_cl_requests.json`), one
  container and one `vibe -p` per task, the official grade of each task, the product's own
  contract rule read on the code each task presents, and five counts reported separately;
* `sequence.Curriculum` / `sequence.Sequence` / `sequence.SequenceTask` -- the pin, the driver and
  the task session; `sequence.counts(...)` is the accounting, `sequence.render(...)` the page;
* `sequence.CurriculumRefusal` / `sequence.SequenceRefusal` -- `no-curriculum`, `bad-curriculum`,
  `no-grader-pin`, `grader-drift`, `covered-drift`, `bad-order`, `duplicate-task`,
  `multi-conversation-lane`, `one-conversation`, `no-contract-probe`, `no-trace`, ...

#121 adds the attestation page, and it is a reader of all of the above rather than a lane:

    from te_harness.docker_native import attestation

    document = attestation.attest()          # every claim, with its artifact or its test node
    attestation.write()                      # docs/benchmark/vibe-plugin-validation-121

* `attestation` -- the items #121 lists, each proved by a path this tree holds or refused with
  the producer it lacks (`AttestationRefusal`); `write` runs `require_proved` first, so a
  required item it cannot prove publishes nothing. Two items are declared rather than omitted --
  the A/B container cycle and a session against the latest stable CLI -- and nothing in it starts a
  process, a container or a model, which is what keeps these contract tests runnable in CI
  without a Vibe installation.

Deliberate non-goals (other tickets own them): Web-Bench (#146), qualification (#148). The plugin
itself is untouched: no product rule, counter or proposer is added here, and
`tokeneconomizer/` never imports this package.
"""
from . import arms
from . import webbench
from .export import (
                    Export,
                    captures,
                    cleanup,
                    native_trace_path,
                    read_observations,
                    repo_state,
                    require_native_trace,
                    session_ids,
)
from .image import (
                    IMAGE_NAME,
                    build_image,
                    hook_types,
                    image_tag,
                    require_docker,
                    require_hooks,
                    require_plugin_install,
                    seed_plugin_install,
)
from .pins import NativeRefusal, PinError, Pins, load_pins, pins_from
from .provider import Provider, read_requests
from .series import (
                    IDENTITY_FIELDS,
                    PRODUCT_DEFAULT,
                    SERIES_DIR,
                    Series,
                    SeriesRefusal,
                    versions_of,
)
from .session import (
                    DEADLINE_ENV,
                    NativeSession,
                    deadline_from_env,
                    require_mount,
                    run_session,
)

def __getattr__(name):
    """`docker_native.sequence` on first use, so `python -m ...sequence` is not a re-import.

    The other modules are imported eagerly; this one is imported when it is asked for because
    the ticket's own command line runs it as `-m`, and an eager import makes `runpy` warn that
    it found the module in `sys.modules` before executing it.
    """
    if name == "sequence":
        import importlib

        return importlib.import_module(f"{__name__}.sequence")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    # pins
    "Pins", "PinError", "NativeRefusal", "load_pins", "pins_from",
    # image
    "IMAGE_NAME", "build_image", "image_tag", "require_docker", "require_plugin_install",
    "require_hooks", "hook_types", "seed_plugin_install",
    # provider
    "Provider", "read_requests",
    # series
    "Series", "SeriesRefusal", "IDENTITY_FIELDS", "SERIES_DIR", "PRODUCT_DEFAULT", "versions_of",
    # arms (#142)
    "arms",
    # the SWE-Bench-CL technical sequence (#144)
    "sequence",
    # Web-Bench, containerised (#146)
    "webbench",
    # session
    "NativeSession", "run_session", "deadline_from_env", "require_mount", "DEADLINE_ENV",
    # export
    "Export", "captures", "cleanup", "native_trace_path", "read_observations", "repo_state",
    "require_native_trace", "session_ids",
]
