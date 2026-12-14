"""#156: what "nothing was delivered" can mean, and why the three cases are three numbers.

The ticket asks the parity work to distinguish three things that all look like an empty
delivery once a report is written:

* **a legitimate absence** -- the hook was armed, the agent fired it, it was asked for
  Code Memory on that call and had nothing to say: the attempt is COUNTED, the text is empty;
* **a channel that never worked** -- the agent never fired the hook at all: nothing was asked,
  so the count is zero, and reading it as "nothing to say" would hide a dead relay;
* **an unknown cost** -- the proposer's side call raised: the tick's cost is `None`, never
  `0.0` (`test_code_memory_four_arms.py::test_a_failed_shared_call_is_reported_not_recorded_as_a_free_one`
  pins that one, and this module only names it so the three stay told apart in one place).

The distinction is the whole point: a lane whose relay broke and a lane whose Code Memory
happened to be irrelevant produce the same empty block, and only the counters tell them apart.
No agent runs here and the proposer is canned.
"""
import json

import pytest

import bench_series
from bench_series import run_series


def _reply():
    """A tick that proposes nothing: the arm learns no fact, so the next call has nothing."""
    return json.dumps({"extractors": [], "facts": []})


def test_an_armed_hook_with_nothing_to_say_is_counted_as_an_attempt(tmp_path):
    """Legitimate absence: the call happened, the answer was empty, and the row says so."""
    _econ, runner, rows, _cell = run_series(tmp_path, "code-memory-only", [_reply()])

    assert runner.tasks[-1][3] == [""], "the agent was given nothing"
    assert rows[-1]["row"]["code_memory_after_tool_calls"] == 1, (
        "the relay WAS asked once: this is the count that separates it from a dead channel")
    assert rows[-1]["row"]["code_memory_injected_chars"] == 0


def test_a_hook_the_agent_never_fired_is_not_an_empty_answer(tmp_path, monkeypatch):
    """A dead channel: the transcript is there, the fold still runs, and the counter is zero.

    The relay is registered by the lane, so the harness cannot tell a silent agent from an
    irrelevant answer by the text -- both are "". It can by the count, and this test is what
    says the two must not be reported with the same number.
    """
    class _NeverFired(bench_series.SeriesRunner):
        """The agent ran and never dispatched the hook the lane had armed for it."""

        def run_task(self, task, *, arm, injected, exclude_tools, run_dir_path,
                     code_memory_after_tool=None, **run_kwargs):
            row, saved = super().run_task(
                task, arm=arm, injected=injected, exclude_tools=exclude_tools,
                run_dir_path=run_dir_path, code_memory_after_tool=None, **run_kwargs)
            row["code_memory_after_tool_calls"] = 0
            row["code_memory_injected_chars"] = 0
            return row, saved

    monkeypatch.setattr(bench_series, "SeriesRunner", _NeverFired)
    _econ, _runner, rows, _cell = run_series(tmp_path, "code-memory-only", [_reply()])

    assert rows[-1]["row"]["code_memory_after_tool_calls"] == 0, (
        "nothing was asked: this is a channel that delivered nothing, not an empty answer")
    assert rows[-1]["row"]["code_memory_injected_chars"] == 0
    assert "code_memory" in rows[-1]["srow"], (
        "the fold still runs over the task's own transcript: a silent hook is not a broken "
        "fold, and the row keeps both facts apart")


def test_the_three_cases_are_told_apart_by_the_count_and_never_by_the_text(tmp_path, monkeypatch):
    """The parity claim in one assertion: "" means two different things, the counter does not."""
    _econ, _runner, armed, _cell = run_series(tmp_path / "armed", "code-memory-only", [_reply()])
    armed_text = _runner.tasks[-1][3]

    class _NeverFired(bench_series.SeriesRunner):
        def run_task(self, task, *, arm, injected, exclude_tools, run_dir_path,
                     code_memory_after_tool=None, **run_kwargs):
            row, saved = super().run_task(
                task, arm=arm, injected=injected, exclude_tools=exclude_tools,
                run_dir_path=run_dir_path, code_memory_after_tool=None, **run_kwargs)
            row["code_memory_after_tool_calls"] = 0
            row["code_memory_injected_chars"] = 0
            return row, saved

    monkeypatch.setattr(bench_series, "SeriesRunner", _NeverFired)
    _econ, _runner, silent, _cell = run_series(tmp_path / "silent", "code-memory-only", [_reply()])

    assert armed_text == [""] and silent[-1]["row"]["code_memory_injected_chars"] == 0
    assert (armed[-1]["row"]["code_memory_after_tool_calls"],
            silent[-1]["row"]["code_memory_after_tool_calls"]) == (1, 0)
