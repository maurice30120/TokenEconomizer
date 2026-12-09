"""The Docker native lane (#140): one real Vibe session in a container, attested.

This package is the **base** the other Docker tickets build on (#141 Series and resume, #142
arms, #143 SWE-Bench, #144 sequence, #146 Web-Bench, #148 qualification), so its public surface
is deliberately small: the pinned inputs, the image, the provider, one session with its
completion gate, and the export. Everything else is a keyword argument or stays private.

What a caller needs:

    from te_harness.docker_native import Pins, load_pins, run_session

    pins = load_pins()                       # refuses an incomplete pin set
    export = run_session(pins, run_dir, repo)  # refuses every missing prerequisite
    document = export.write()                # <run>/native-export.json

and, for the same steps one at a time:

* `load_pins(path=None)` / `Pins` / `PinError` -- the pinned base image (by digest), python,
  `mistral-vibe` version, plugin build rule and container paths, with a `fingerprint()` a
  report can state;
* `require_docker(binary)` -- design D5's first refusal;
* `build_image(pins, run_dir)` / `IMAGE_NAME` -- the pinned image, built from this checkout;
* `Provider` -- the scripted provider container of one run: `start()`, `requests()`, `stop()`;
* `NativeSession` / `run_session(...)` -- one session container, the bounded completion gate
  (`TE_NATIVE_DEADLINE`), and the export before removal;
* `Export` -- what the run attests (`requests`, `session`, `fold`, `save`, `reads`, `export`),
  and `native_trace` / `require_native_trace` for the CLI's own journal;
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

Deliberate non-goals (other tickets own them): the SWE-Bench runner
(#143), the technical sequence (#144), Web-Bench (#146), qualification (#148). The plugin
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
    # Web-Bench, containerised (#146)
    "webbench",
    # session
    "NativeSession", "run_session", "deadline_from_env", "require_mount", "DEADLINE_ENV",
    # export
    "Export", "captures", "cleanup", "native_trace_path", "read_observations", "repo_state",
    "require_native_trace", "session_ids",
]
