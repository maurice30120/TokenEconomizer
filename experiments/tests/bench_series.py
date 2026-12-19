"""A benchmark series without a benchmark: the harness the four-arm tests drive.

Two test modules need the same thing -- `baseline`, `inject-only`, `code-memory-only` and
`code-memory-microskills` run over a short deterministic series, with no agent, no node, no
evaluator and no model call -- so the stand-ins live here rather than twice.

`SeriesRunner` is the `AgentRunner` seam the driver uses, filled in: `run_task` writes the
transcript the mechanisms fold, in Claude Code's own schema, and calls the
`code_memory_after_tool` hook the facade hands it after the executed call; `optimizer_call` is
the paid proposer every mechanism shares and answers from `replies`. A task's tree is a plain
directory with one readable file in it, which is all a read-time observation needs.

Nothing here is a measurement: it is the wiring, the order and the text.
"""
import json
import os
import pathlib

from te_bench.arms import ARMS
from te_bench.facade import Economizer


MATH = '''export function add(a, b) {
  return a + b;
}

export function mul(a, b) {
  return a * b;
}
'''


def as_path(value):
    """A path as a `pathlib.Path`, whichever form a caller hands in."""
    return value if hasattr(value, "write_text") else pathlib.Path(str(value))


def write_task_transcript(run_dir, checkout, name="src/math.js"):
    """One finished task as Claude Code logs one: a read of `name`, then a test run.

    The read carries the `toolUseResult.file` block the product's own reader needs to see a
    COMPLETE observation, so the Code Memory proofs are built from what the agent really read.
    """
    content = (checkout / name).read_text(encoding="utf-8")
    path = str(checkout / name)
    lines = len(content.splitlines())
    events = [
        {"type": "user", "timestamp": "2026-12-03T10:00:00.000Z",
         "message": {"role": "user", "content": [{"type": "text", "text": f"fix {name}"}]}},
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
             "input": {"command": "pytest -q"}}]}},
        {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "sh", "content": "1 passed"}]}},
    ]
    run_dir = as_path(run_dir)
    os.makedirs(str(run_dir), exist_ok=True)
    (run_dir / "transcript.jsonl").write_text(
        "\n".join(json.dumps(event) for event in events), encoding="utf-8")


class SeriesRunner:
    """One benchmark series without a benchmark: N tasks, one conversation each.

    It is the `AgentRunner` seam the driver uses -- `run_task` writes the transcript the
    mechanisms fold and calls the hook the runner is handed, `optimizer_call` is the paid
    proposer every mechanism shares -- so what the test measures is the facade's wiring, not
    a second harness. No agent runs, no model is called, and `replies` is canned.
    """

    def __init__(self, root, replies):
        self.root = root
        self.replies = list(replies)
        self.calls = []             # (prompt) per paid proposer call, in order
        self.tasks = []             # (task id, workspace, injected prefix, blocks delivered)

    def optimizer_call(self, prompt, model="agent"):
        self.calls.append(prompt)
        return self.replies[min(len(self.calls) - 1, len(self.replies) - 1)], 7.0

    def run_task(self, task, *, arm, injected, exclude_tools, run_dir_path,
                 code_memory_after_tool=None, **run_kwargs):
        task_id = task["instance_id"]
        checkout = pathlib.Path(str(self.root)) / "trees" / task_id
        (checkout / "src").mkdir(parents=True, exist_ok=True)
        (checkout / "src" / "math.js").write_text(MATH, encoding="utf-8")
        write_task_transcript(run_dir_path, checkout)
        blocks = []
        if code_memory_after_tool is not None:
            blocks.append(code_memory_after_tool(
                "Read", {"file_path": str(checkout / "src" / "math.js")}, MATH,
                workspace=str(checkout), ok=True))
        self.tasks.append((task_id, checkout, injected, blocks))
        row = {"resolved": True, "num_turns": 4, "tokens_total": 100, "input_tokens": 10,
               "output_tokens": 10, "cache_read_input_tokens": 0,
               "cache_creation_input_tokens": 0, "instance": task_id}
        if code_memory_after_tool is not None:
            row["code_memory_after_tool_calls"] = len(blocks)
            row["code_memory_injected_chars"] = sum(len(b or "") for b in blocks)
            # What every real lane reports: the revision the task ended in, which is where a
            # task that attests nothing is folded against (see `CodeMemoryStage.after_task`).
            row["code_memory_workspace"] = str(checkout)
        return row, str(run_dir_path)


def native_candidate(cite):
    """A native Fact: no `sources` key, which is what makes it the micro-skills kind.
    `cite` and a confirming detector are the product's own admission requirements."""
    return {"id": "pytest-first", "claim": "the suite runs before an edit",
            "injection": "run `pytest -q` before editing a module",
            "detector": {"scope": "pytest", "confirm": "passed"}, "cite": list(cite)}


def code_memory_candidate(ref, symbol="mul"):
    """A Code Memory: any `sources`/`source`/`dependencies` key makes it that kind."""
    return {"id": "mul-scales", "claim": "mul multiplies two numbers",
            "injection": "mul() multiplies the two numbers it is given",
            "sources": [{"ref": ref, "symbol": symbol}],
            "detector": {"kind": "proof"}}


def run_series(tmp_path, arm, replies, tasks=4, before_task=None, novelty=False):
    """Run `tasks` tasks of one arm through the facade, in the driver's own order.

    `before_task(index, cell)` is called before each task with the series root as it stands:
    it is how a test takes a snapshot of the state a task STARTS from.

    `novelty` (spec #274) sets `CodeMemoryConfig.novelty` on the arm's config. It defaults to
    False: the existing tests pin the pre-novelty behavior (a proposer tick on every cadence
    boundary), and a test that means to exercise the novelty filter passes novelty=True.
    """
    cfg = ARMS[arm].cfg()
    cfg.code_memory.novelty = novelty
    cell = tmp_path / arm / "calculator_s0"
    runner = SeriesRunner(tmp_path, replies)
    econ = Economizer(cfg, agent="claude", repo="web-bench/calculator",
                      results_root=str(cell), fresh=True, runner=runner)
    rows = []
    for i in range(tasks):
        if before_task is not None:
            before_task(i, str(cell))
        task = {"instance_id": f"calculator-{i + 1}", "_index": i,
                "repo": "web-bench/calculator"}
        injected = econ.injection_prefix(task)
        kwargs = econ.run_kwargs(task)
        run_dir = str(tmp_path / "runs" / arm / task["instance_id"])
        row, saved = runner.run_task(task, arm=arm, injected=injected, exclude_tools=[],
                                     run_dir_path=run_dir, **kwargs)
        srow = {"resolved": row.get("resolved"), "instance": task["instance_id"]}
        paid, reason = econ.after_task(task, row, saved, srow)
        row["optimizer_tokens"] = (row.get("optimizer_tokens") or 0) + (paid or 0)
        rows.append({"row": row, "srow": srow, "paid": paid, "reason": reason,
                     "injected": injected, "run_dir": saved, "task": task})
    return econ, runner, rows, cell


