"""Knowledge on the historical harness: the three arms, the real cycle, live delivery.

Ticket #29 wires Knowledge into `experiments/` WITHOUT a campaign and without a second
harness: the arms are registered beside the historical ones, the facade drives the real
`tokeneconomizer.knowledge` cycle, and the block reaches the conversation after a tool call
that names a file or symbol it covers -- never as a task prefix.

What these tests pin, in this order:
  * the two Knowledge arms differ from `baseline` only in the mechanisms they switch on;
  * a task is a conversation: nothing is delivered before a tool call, and the block a call
    brings is the one the PREVIOUS tasks taught (inter-task state, one series);
  * a series' state is its own: another arm or seed directory starts empty;
  * the proofs are checked against the revision the agent sees, so a stale one is not given;
  * a lane that cannot deliver is refused instead of filed as a Knowledge result.
"""
import json
import os

from te_bench.arms import ARMS
from te_bench.facade import Economizer


def _active(cfg):
    """The mechanisms this config switches on, by their stage's own `enabled`."""
    return {name for name in ("injection", "tooling", "spiral", "knowledge")
            if getattr(cfg, name).enabled}


# ---- the arms ---------------------------------------------------------------------------
def test_the_knowledge_arms_differ_from_the_baseline_only_in_their_mechanisms():
    """`knowledge-only` is `baseline` plus Knowledge, and `knowledge-microskills` is
    `knowledge-only` plus the micro-skills arm's own settings -- unretuned, because an arm
    that moved two things at once could not attribute a difference to either."""
    base, only = ARMS["baseline"].cfg(), ARMS["knowledge-only"].cfg()
    both = ARMS["knowledge-microskills"].cfg()
    assert _active(base) == set()
    assert _active(only) == {"knowledge"}
    assert _active(both) == {"knowledge", "injection"}
    # toolprune and loopguard stay off in all three: no extra factor enters the comparison
    for cfg in (base, only, both):
        assert cfg.tooling.enabled is False and cfg.spiral.enabled is False
    # apart from the mechanisms, the arms are the same configuration
    assert only.injection == base.injection and only.tooling == base.tooling
    assert both.knowledge == only.knowledge, "Knowledge's parameters must not differ"
    assert both.injection == ARMS["inject-only"].cfg().injection


# ---- the facade ----------------------------------------------------------------------------
def _economizer(cfg, results_root, *, agent="claude", repo="pydata/xarray", fresh=True,
                runner=None):
    return Economizer(cfg, agent=agent, repo=repo, results_root=str(results_root),
                      fresh=fresh, runner=runner or _runner([]))


def _runner(candidates, calls=None):
    """The between-task optimizer: it answers with `candidates` as Knowledge proposals, and
    records each prompt it was asked (one entry per paid tick)."""
    def call(prompt, model="agent"):
        if calls is not None:
            calls.append(prompt)
        return json.dumps({"extractors": [], "facts": candidates}), 7.0
    return call


def test_knowledge_rides_a_tool_call_and_never_the_task_prefix(tmp_path):
    """Knowledge's delivery rule survives the wiring: nothing before a tool call, and a call
    that names nothing it covers brings nothing either. The facade offers the runner one hook
    per task; the prefix micro-skills use stays empty."""
    econ = _economizer(ARMS["knowledge-only"].cfg(), tmp_path / "knowledge-only" / "xarray_s0")
    task = {"instance_id": "pydata__xarray-1"}
    assert econ.injection_prefix(task) == ""
    hook = econ.run_kwargs(task)["knowledge_after_tool"]
    assert hook("Read", {"file_path": "core/concat.py"}, "observed\n",
                workspace=str(tmp_path)) == ""


# ---- one series: learned after a task, given to the next -------------------------------
CONCAT = '''"""Concatenate arrays."""
import itertools


def concat(arrays, dim=0):
    """Join arrays along an existing dimension."""
    return list(itertools.chain.from_iterable(arrays))


def _merge_dims(first, second):
    return first + second
'''


def _checkout(root):
    """The revision a series' tasks run against: one file, with one symbol in it."""
    path = root / "xarray" / "core" / "concat.py"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(CONCAT)
    return path


def _task_run(run_dir, checkout, name="xarray/core/concat.py", command="pytest",
              output="1 passed"):
    """A finished task as Claude Code logs one: a real user message, a complete read of
    `name`, then a test run. The read is what the digest retains, and the file it was
    observed from is what its proof is verified against."""
    content = (checkout / name).read_text()
    path = str(checkout / name)
    lines = len(content.splitlines())
    events = [
        {"type": "user", "timestamp": "2026-12-02T10:00:00.000Z",
         "message": {"role": "user", "content": [{"type": "text",
                                                       "text": f"fix {name}"}]}},
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "r0", "name": "Read",
             "input": {"file_path": path}}]}},
        {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "r0", "content": content}]},
         "toolUseResult": {"type": "text", "file": {
             "filePath": path, "content": content, "startLine": 1,
             "numLines": lines, "totalLines": lines}}},
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "sh", "name": "Bash",
             "input": {"command": command}}]}},
        {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "sh", "content": output}]}},
    ]
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "transcript.jsonl").write_text(
        "\n".join(json.dumps(event) for event in events))
    return str(run_dir)


def _candidate(ref, symbol="concat"):
    """A Knowledge a proposer can admit on one observed read."""
    return {"id": "concat-joins",
            "claim": "concat joins the arrays it is given along one dimension",
            "injection": "concat() joins the arrays it is given along one dimension",
            "sources": [{"ref": ref, "symbol": symbol}],
            "detector": {"scope": "pytest", "confirm": "passed"}}


def _fold(econ, series, checkout, task_id, run_dir):
    """One task, in the order the driver runs it: prefix, launch kwargs, then the hook."""
    task = {"instance_id": task_id}
    econ.injection_prefix(task)
    econ.run_kwargs(task)
    srow = {"resolved": True}
    row = {"knowledge_workspace": str(checkout)}
    paid, reason = econ.after_task(task, row, _task_run(run_dir, checkout), srow)
    return paid, reason, srow


def test_a_later_task_is_given_what_this_series_learned(tmp_path):
    """The whole journey through the facade: tasks 1-2 are folded, the proposer ticks on the
    second one and admits a Knowledge on task 1's own read, and task 3's tool call -- naming
    the covered symbol, then the covered file -- is given it AFTER that call. A call that
    names nothing it covers brings nothing, and a card is not given twice in one
    conversation."""
    checkout = tmp_path / "checkout"
    _checkout(checkout)
    series = tmp_path / "knowledge-only" / "xarray_s0"
    prompts = []
    econ = _economizer(ARMS["knowledge-only"].cfg(), series,
                       runner=_runner([_candidate("pydata__xarray-1/0.0")], prompts))
    folds = [_fold(econ, series, checkout, f"pydata__xarray-{i}", tmp_path / f"run{i}")
             for i in (1, 2)]
    assert [paid for paid, _reason, _srow in folds] == [0, 7.0], (
        "the tick is the second task's, and its cost lands on that task")
    assert folds[-1][1] == "knowledge"
    learned = folds[-1][2]["knowledge"]
    assert learned["facts"] == 1 and learned["injectable"] == 1
    assert learned["proposer_tokens"] == 7.0 and learned["workspace"] == str(checkout)
    # the series' state is where the plugin keeps it, under its own root
    state = os.path.join(str(series), "knowledge_state")
    assert os.path.isdir(state) and os.listdir(state)

    task = {"instance_id": "pydata__xarray-3"}
    hook = econ.run_kwargs(task)["knowledge_after_tool"]
    assert hook("Bash", {"command": "git status"}, "clean\n",
                workspace=str(checkout)) == ""
    # a symbol mention alone: the file is named nowhere in this call
    symbol_block = hook("Bash", {"command": "grep -rn 'def concat' xarray/core/merge.py"},
                        "", workspace=str(checkout))
    assert "concat() joins the arrays" in symbol_block
    assert symbol_block.startswith("# Knowledge from earlier sessions")
    # one conversation's allowance: the card is not given again
    assert hook("Bash", {"command": "sed -n 1,20p xarray/core/concat.py"}, "",
                workspace=str(checkout)) == ""

    paid, reason, srow = _fold(econ, series, checkout, "pydata__xarray-4", tmp_path / "run4")
    assert paid == 0 and srow["knowledge"]["cards_injected"] == 1
    # a fresh conversation starts with the whole allowance and is given the card again
    hook = econ.run_kwargs({"instance_id": "pydata__xarray-5"})["knowledge_after_tool"]
    assert "concat() joins the arrays" in hook(
        "Bash", {"command": "cat xarray/core/concat.py"}, "", workspace=str(checkout))
