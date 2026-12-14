"""The read-time lane the benchmark stage feeds: which hosts it pins, and what it stores (#190).

A read is evidence only as the bytes the tool returned, pinned at the instant they returned: a
window is proved against the file's own version by `code_memory.capture`, and the fold that reads
the capture back is the fold of the attempt that made the read. The benchmark stage is where a
benchmark run's reads return, so it feeds that lane -- and WHICH hosts have one is
`code_memory.capture.captures`' to say, never a host name the harness spells out a second time.

These tests drive the stage the way the smoke runs do: the facade's own `run_kwargs` hands out
the hook, the hook attests the attempt the runner is about to run, and the payload it is given is
the one a host's `PostToolUse` really sends (built by the plugin's own host adapter, so the test
cannot drift from the shape the plugin reads). What is asserted is the store, which is what the
fold reads: an `index.json` entry for the call, with the file, its version and the window, and
nothing at all for a host the capture module does not measure.
"""
import hashlib
import os

import pytest

from te_bench.arms import ARMS
from te_bench.facade import Economizer
from tests.test_code_memory_capture import vibe_payload
from tokeneconomizer.code_memory import capture
from tokeneconomizer.plugin.store import Store

SOURCE = ("import os\n"
          "\n"
          "\n"
          "def alpha(value):\n"
          "    return value + 1\n"
          "\n"
          "\n"
          "def beta(value):\n"
          "    total = value * 2\n"
          "    return total\n")


def _propose(*_args, **_kwargs):
    """A canned proposer: these tests make no fold and must not make a paid call."""
    return '{"extractors": [], "facts": []}', 0


def _stage(cell, agent="vibe"):
    """One `code-memory-only` series' Code Memory stage, with no proposer to charge."""
    econ = Economizer(ARMS["code-memory-only"].cfg(), agent=agent, repo="web-bench/calculator",
                      results_root=str(cell), fresh=True, runner=_propose)
    task = {"instance_id": "calculator-1", "repo": "web-bench/calculator"}
    econ.injection_prefix(task)
    return econ, econ.run_kwargs(task)["code_memory_after_tool"]


def _attested(hook, root, transcript):
    """Attest the attempt the runner is about to run, before it runs."""
    hook.attests_attempts()
    hook.attest_attempt(attempt_id="calculator-1#attempt1", index=1, root=str(root),
                        transcript=str(transcript))


def test_a_vibe_post_tool_result_is_pinned_at_read_time(tmp_path):
    """The Vibe lane's tracer: the payload a Vibe `read` sends is captured, keyed by the attempt
    and the call, with the window its own counts describe and the version of the bytes on disk.

    Nothing here is re-read at fold time: the window, the file's version and the result's
    fingerprint are what the store holds, which is what makes a partial read provable later.
    """
    cell, workspace = tmp_path / "series", tmp_path / "ws-attempt1"
    workspace.mkdir()
    (workspace / "source.py").write_text(SOURCE)
    _econ, hook = _stage(cell)
    _attested(hook, workspace, tmp_path / "native")
    payload = vibe_payload(workspace, offset=7, lines=2, call_id="call_1")
    assert hook.record_capture(payload) is not None

    directory = capture.session_dir(Store(str(cell)), "calculator-1#attempt1")
    assert os.path.isfile(os.path.join(directory, "index.json"))
    (entry,) = capture.load(directory).values()
    data = (workspace / "source.py").read_bytes()
    assert entry["tool_use_id"] == "call_1"
    assert entry["path"] == "source.py"
    assert entry["version"] == hashlib.sha256(data).hexdigest()
    assert (entry["offset"], entry["lines"], entry["total_lines"]) == (8, 2, 10)
    assert entry["result"] == hashlib.sha256(
        payload["tool_response"]["content"].encode("utf-8")).hexdigest()


@pytest.mark.parametrize("host", ["codex", "grok"])
def test_a_host_the_capture_module_does_not_measure_records_nothing(tmp_path, host):
    """A host with no measured read shape keeps the historical rule, and no capture arises: it
    is the capture module's answer that decides, so a harness cannot start pinning reads on a
    lane nobody measured, and the read it belongs to is simply not evidence."""
    assert capture.captures(host) is False
    cell, workspace = tmp_path / "series", tmp_path / "ws-attempt1"
    workspace.mkdir()
    (workspace / "source.py").write_text(SOURCE)
    _econ, hook = _stage(cell)
    hook.stage.agent = host                # a lane this stage would refuse to be BUILT for
    _attested(hook, workspace, tmp_path / "native")
    assert hook.record_capture(vibe_payload(workspace, offset=7, lines=2)) is None
    assert not os.path.isdir(os.path.join(str(cell), "code_memory_captures"))
