"""#156: the native plugin's lifecycle against the historical harness, on the same inputs.

The harness drives Code Memory from a task loop (`te_bench.facade` through `bench_series`); the
plugin drives the same stage from its own hooks (`plugin.hook.run`) and its own fold
(`plugin.fold.fold_session`). #74's `test_code_memory_parity.py` compares the harness against the
components it reuses, one at a time. This module compares the two LIFECYCLES end to end, on one
transcript, one proposer answer and one tool call:

  * the fact each side learns is the same mechanism on the same contract, and its proof
    verifies in the tree the read happened in;
  * the block each side delivers after the same read is the same text;
  * a call that names nothing is answered with nothing, and counted, on both sides;
  * two plugin state roots share nothing, so one experiment cannot contaminate another.

Both sides run offline: no agent, no model call, no network. Each side's one paid proposer call
is canned -- the plugin's through `sidecall.runner_for`, the harness's through
`SeriesRunner.optimizer_call` -- and the plugin's state is a temporary `TOKENECONOMIZER_HOME`.

What this module cannot compare, and why:

  * the stored `id`. Admission mints a fresh uuid4 per admission
    (`code_memory.distiller._admit_code_memory`), so two sides admitting the SAME proposal keep
    different ids by construction. The identity that is comparable -- and the one a reader of a
    stock actually has -- is the claim plus its contract: same proofs, same provenance.
  * the cadence as a NUMBER. The plugin counts finished sessions (its shipped default is
    three), the arm counts tasks (five), and ADR 0006 keeps both and says they are not
    equivalent. Each side is therefore set to reach exactly ONE tick on the stream this module
    folds, and what is compared is that tick's product, never its position.
  * the transport. The harness hands the block back through `code_memory_after_tool`; the plugin
    answers a Claude Code `PostToolUse` payload under `hookSpecificOutput.additionalContext`.
    The text is compared, not the wire.
  * the attempt counter. `code_memory_after_tool_calls` is a harness ROW field;
    `CodeMemoryController.on_tool` returns before touching the session when a call names
    nothing, so the plugin commits no such counter and a report cannot read the plugin's
    attempts off its state. The count compared here is taken at the seam both sides share --
    the product's own mention detection -- and says so where it is used.
"""
import json
import os
from pathlib import Path

import pytest

from bench_series import MATH, code_memory_candidate, run_series, write_task_transcript
from tokeneconomizer.code_memory import mentions
from tokeneconomizer.code_memory.proof import verify_proof
from tokeneconomizer.code_memory.stage import CodeMemory, workspace_id
from tokeneconomizer.microskills import distiller
from tokeneconomizer.plugin import fold, hook, hosts, sidecall
from tokeneconomizer.plugin.config import write_config
from tokeneconomizer.plugin.context import LiveContext

REPO = "web-bench/calculator"   # the arm's repository label, which names its own stock
SID = "calculator-1"            # the task the harness folds, and the session the plugin folds
TICK_S = 1                      # the plugin's cadence, set so ONE fold reaches the tick
TASKS = 5                       # the arm's cadence, so five tasks reach the same tick
CANDIDATE = code_memory_candidate(f"{SID}/0.0")
REPLY = json.dumps({"extractors": [], "facts": [CANDIDATE]})


def _settings(root):
    """Write the plugin's settings for the arm this module compares against.

    They live in `<root>/config.json`, one flat JSON object, and NOT in a TOML file, not in a
    `LiveContext` argument: `plugin.config.load_config` merges that file between the defaults
    and the `TE_*` variables, and it is where an installed plugin keeps `code_memory`,
    `microskills` and `microskills_propose_every`. A settings file the plugin does not read
    would leave the fold with no tick and nothing learned, and every comparison below with
    nothing to compare -- which is why the first test reads the settings back off the context.

    The values mirror `code-memory-only`: Code Memory on, micro-skills off (the arm prefixes no
    manual), tool pruning and the loop guard inert. The cadence is one finished session, so
    this module's single fold reaches the tick that five tasks reach on the arm's own five.
    """
    write_config(str(Path(root) / "config.json"),
                 {"code_memory": True, "microskills": "off", "microskills_propose_every": TICK_S,
                  "toolprune": "off", "loopguard": "off"})


def _checkout(root):
    """The tree both sides read: the harness's own `MATH`, as a checkout Claude Code runs in."""
    root = Path(root)
    (root / "src").mkdir(parents=True, exist_ok=True)
    (root / "src" / "math.js").write_text(MATH, encoding="utf-8")
    return root


class _Proposer:
    """The one paid side call, canned: it answers the same reply and keeps what it was asked."""

    def __init__(self, reply):
        self.reply, self.prompts = reply, []

    def __call__(self, prompt, model="agent"):
        self.prompts.append(prompt)
        return self.reply, 7.0


class _Plugin:
    """One plugin installation: a state root, a checkout, and the hook environment of both.

    Two installations over the same checkout differ only by `TOKENECONOMIZER_HOME`, which is
    the isolation the last test relies on: nothing else could make them share a state.
    """

    def __init__(self, tmp_path, name, repo=None):
        self.state = Path(tmp_path) / name
        _settings(self.state)
        self.repo = Path(repo) if repo is not None else _checkout(Path(tmp_path) / f"{name}-tree")
        self.run_dir = Path(tmp_path) / "runs" / name
        # The ceiling stops git walking above the temporary tree, as the plugin's own tests do.
        self.env = {"TOKENECONOMIZER_HOME": str(self.state), "PATH": os.environ.get("PATH", ""),
                    "GIT_CEILING_DIRECTORIES": str(tmp_path)}

    @property
    def ctx(self):
        """A context for this installation, built as the hook builds one for every call."""
        return LiveContext.build(hosts.detect({}, self.env, hint="claude"), str(self.repo),
                                 self.env)

    def fold(self, session_id=SID):
        """Fold one finished session with the plugin's own fold.

        `fold.fold_session` is what the SessionEnd hook spawns as a detached `te fold`
        (`fold.spawn_fold`); calling it in process is the only difference, and it is the seam
        that hook itself uses.
        """
        write_task_transcript(self.run_dir, self.repo)
        return fold.fold_session(self.ctx, session_id, str(self.run_dir / "transcript.jsonl"))

    @property
    def stock(self):
        """The stock the fold published, through the product's own loader."""
        stage = CodeMemory.load(self.ctx.repo.key, self.ctx.mech_dir)
        stage.workspace = str(self.repo)
        return stage

    def read(self, session_id="inject", tool="Read", args=None, content=None):
        """One Claude Code `PostToolUse`, as the agent fires it after that tool call."""
        write_task_transcript(self.run_dir, self.repo)
        payload = {
            "session_id": session_id, "cwd": str(self.repo),
            "hook_event_name": "PostToolUse", "tool_name": tool,
            "tool_input": (args if args is not None
                           else {"file_path": str(self.repo / "src" / "math.js")}),
            "tool_response": {"content": MATH if content is None else content},
            "transcript_path": str(self.run_dir / "transcript.jsonl")}
        return hook.run(payload, self.env, host_hint="claude")


def _arm_series(tmp_path, name="harness"):
    """One `code-memory-only` series: `TASKS` tasks, one reply, one tick, at most one block."""
    return run_series(Path(tmp_path) / name, "code-memory-only", [REPLY], tasks=TASKS)


def _arm_stock(cell, workspace):
    """The arm's stock, read the way the reports read it (`workspace_id` names a series)."""
    stage = CodeMemory.load(workspace_id(REPO, str(cell)), str(cell))
    stage.workspace = str(workspace)
    return stage


@pytest.fixture(autouse=True)
def cadence():
    """Put the distiller's cadence global back after a fold rewrites it.

    `code_memory.fold.fold_code_memory` sets `microskills.distiller.PROPOSE_EVERY` from the
    install's settings on every fold and leaves it there, which is the product's behaviour.
    This module folds at a cadence of one, so without this the next test module in the same
    process would inherit a plugin cadence where it expects the default.
    """
    saved = distiller.PROPOSE_EVERY
    yield
    distiller.PROPOSE_EVERY = saved


@pytest.fixture()
def proposer(monkeypatch):
    """The plugin's one paid call, canned where the plugin resolves its runner.

    Patching `sidecall.runner_for` is what keeps this module offline: the fold builds its
    runner through that one function, so no agent CLI is looked up and no subprocess runs.
    """
    canned = _Proposer(REPLY)
    monkeypatch.setattr(sidecall, "runner_for", lambda *args, **kwargs: canned)
    return canned


def test_the_native_fold_admits_the_code_memory_the_arm_admits(tmp_path, proposer):
    """Same transcript, same proposer answer: the two sides learn the same mechanism.

    The contract is what is compared, not the entry's id (see the module docstring). A proof
    that verifies in one tree and not in the other would mean the two sides read different
    bytes, which is the failure this test exists to catch.
    """
    native = _Plugin(tmp_path, "native")
    record = native.fold()
    _econ, runner, rows, cell = _arm_series(tmp_path)

    # The settings were read from the file, and the fold therefore reached its tick: without
    # this, "both learned nothing" would pass every comparison below.
    cfg = native.ctx.config
    assert (cfg.code_memory, cfg.microskills, cfg.microskills_propose_every) == (True, "off", 1)
    assert len(proposer.prompts) == len(runner.calls) == 1, (
        "one paid call each: a cadence of one finished session here, of five tasks there")
    assert record["code_memory"]["optimizer_tokens"] == 7.0
    assert sum(row["paid"] or 0 for row in rows) == 7.0

    (native_fact,) = native.stock.facts.values()
    (arm_fact,) = _arm_stock(cell, runner.tasks[-1][1]).facts.values()
    assert native_fact.claim == arm_fact.claim == CANDIDATE["claim"]
    assert (native_fact.state, arm_fact.state) == ("ACTIVE", "ACTIVE"), (
        "a Code Memory enters ACTIVE on admission, so the cycle that learns it can deliver it")
    assert native_fact.spec["proof"] == arm_fact.spec["proof"], "the same contract"
    assert native_fact.spec["provenance"] == arm_fact.spec["provenance"]
    for fact, tree in ((native_fact, native.repo), (arm_fact, runner.tasks[-1][1])):
        assert all(verify_proof(str(tree), proof) for proof in fact.spec["proof"]), str(tree)
    assert CANDIDATE["id"] not in (native_fact.id, arm_fact.id), (
        "admission mints the entry's id: the id a proposal names is kept by neither side")


def test_the_same_read_is_delivered_the_same_block_after_learning(tmp_path, proposer):
    """One Read of `src/math.js` after learning: the same text reaches the model on both sides.

    The texts are equal because both open the block with the product's own header
    (`code_memory.stage.CODE_MEMORY_HEADER`) and render a card the same way. The arm can name
    another header (`delivery_header`, ticket #115's warm-stock A/B); this module leaves it on
    the product's own, so what is compared is one text and not two variants of one.
    """
    native = _Plugin(tmp_path, "native")
    native.fold()
    _econ, runner, _rows, _cell = _arm_series(tmp_path)

    delivered = native.read()["hookSpecificOutput"]["additionalContext"]
    assert delivered == runner.tasks[-1][3][0]
    assert CANDIDATE["injection"] in delivered
    assert [task[3] for task in runner.tasks[:-1]] == [[""]] * (TASKS - 1), (
        "the arm had nothing to give before the task that follows its tick")


def test_a_call_that_names_nothing_is_asked_once_and_delivers_nothing(tmp_path, proposer,
                                                                     monkeypatch):
    """A tool call that names no covered file or symbol gets no context, and is still counted.

    Neither side may treat this call as a call that never happened: the count is what tells an
    irrelevant answer apart from a relay that never fired (`test_parity_156.py`). The plugin
    stores no count of its own, so the two counts are taken where both sides really count the
    call -- the product's mention detection, once per event on each.
    """
    asked = []
    real = mentions.named_files

    def counted(*args, **kwargs):
        asked.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(mentions, "named_files", counted)
    native = _Plugin(tmp_path, "native")
    native.fold()
    assert native.stock.facts, "there WAS something to say: this is an absence, not a silence"

    assert native.read(session_id="names-nothing", tool="Bash", args={"command": "ls"},
                       content="ok") == {}, "a call that names nothing carries no context"
    assert len(asked) == 1, "the call was asked once, not skipped and not asked twice"

    econ, runner, rows, _cell = _arm_series(tmp_path)
    asked.clear()
    after_tool = econ.run_kwargs(rows[-1]["task"])["code_memory_after_tool"]
    before = econ.code_memory.calls
    block = after_tool("Bash", {"command": "ls"}, "ok",
                       workspace=str(runner.tasks[-1][1]), ok=True)

    assert block == ""
    assert econ.code_memory.calls == before + 1, "the lane counts the call it answered with nothing"
    assert len(asked) == 1


def test_two_plugin_state_roots_share_nothing(tmp_path, proposer):
    """Learning in one state root changes nothing in another over the SAME checkout.

    `TOKENECONOMIZER_HOME` is the whole of a plugin's state, so this is what keeps two
    experiments, or two seeds of one, from reading each other's stock. Both installations key
    the same repository -- only the state root differs -- so anything shared would show here.
    """
    repo = _checkout(tmp_path / "shared-tree")
    first = _Plugin(tmp_path, "first", repo=repo)
    second = _Plugin(tmp_path, "second", repo=repo)

    first.fold()
    assert first.ctx.repo.key == second.ctx.repo.key, (
        "one repository identity: the state root is the only thing that could separate them")

    assert CANDIDATE["injection"] in first.read()["hookSpecificOutput"]["additionalContext"]
    assert second.read() == {}, "the second state root never learned this mechanism"
    assert second.stock.facts == {}
    assert not list((Path(second.ctx.mech_dir) / "code_memory_state").glob("*.json")), (
        "reading a stock a state never learned in writes nothing there")
