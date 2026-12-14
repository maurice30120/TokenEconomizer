"""Code Memory alone on a Pi Web-Bench series: the attested attempt, the fold, the delivery.

Ticket #73 puts the `code-memory-only` arm on a REAL series of the historical harness: observe
what each attempt actually read, learn once at the end of the task, and deliver a relevant
Code Memory after a tool call of a later task.

What a Web-Bench series gives Code Memory is awkward on purpose, and the tests pin each part:

  * an attempt is a plain directory (`ws-attempt1`, `ws-attempt2`) with NO Git metadata, so
    the same relative path in two attempts is two different files. The driver attests which
    attempt is active and which real tree it runs in -- a hook's `cwd` is never enough -- and
    an event nobody can attribute INVALIDATES the measurement and stops the series;
  * a task is folded from its attempts, one digest unit each, against the tree that read
    happened in, then folded ONCE for the cadence: the proposer ticks per task, never per
    attempt, and the learned state does not move between the attempts of one task;
  * a whole contract is validated in ONE cited attested root, and delivery is checked against
    the LAST executed attempt -- never a silent fallback to an earlier one;
  * a proof that needed a capture the wiring lost is refused without a late re-read, and an
    independent one stays evaluable.

Nothing here runs an agent, an evaluator or node: `run_task` is driven with the evaluator's
place filled by a small stand-in, `_segment` by the pi stream lines an attempt would emit plus
the hook relays pi's own extension sends, and the paid proposer by a canned answer.
"""
import json
import os

import pytest

from te_bench.attempt_context import AttemptContext
from te_bench.facade import Economizer
from te_harness import pi, webbench as wb
from te_harness.guards import code_memory_hook
from tokeneconomizer.config import CodeMemoryConfig, EconomizerConfig
from tokeneconomizer.code_memory.observation import reads, records

CALC = '''export function add(a, b) {
  return a + b;
}

export function mul(a, b) {
  return a * b;
}
'''

MUL = '''export function add(a, b) {
  return a + b;
}

export function mul(a, b) {
  return a * b * 1;
}
'''


# ---- the harness, without the harness ------------------------------------------------------
def _runner(tmp_path, *, retry=2):
    """A PiWebBenchRunner that never probes a CLI, a node install or the network.

    Only what `run_task` reads is set: the launch surface (pinned provider/model), the attempt
    loop's knobs, and the isolated agent dir. The answer-key guard is installed by every lane
    before a task and is covered by `test_pi_webbench`; here it is stubbed armed so a task's
    Code Memory is what is under test.
    """
    r = object.__new__(wb.PiWebBenchRunner)
    r.agent = "pi"
    r.model = "deepseek-v4-1-flash-1017"
    r.provider = "mistral"
    r.effort = "high"
    r.pi = "/usr/bin/true"
    r.agent_bin = r.pi
    r.cli_version = "pi 1.7.0"
    r.routing_base = "pi:mistral"
    r.optimizer_model = r.model
    r.optimizer_transport = "cli"
    r.optimizer_max_tokens = 4096
    r.node = "node"
    r.repo = str(tmp_path / "wb")
    r.scaffold = None
    r.scaffold_name = None
    r.protected_tools = pi.PROTECTED_TOOLS
    r._guard_path = None
    r._code_memory_socket = None
    r._init_stream_state()
    r.keep_workspaces = False
    r.retry = retry
    r.task_timeout, r.verdict_timeout, r.start_timeout = 5, 30, 30
    r.max_workers = 1
    r._install_net_guard = lambda home, run_dir=None: True
    # The answer is not what this suite measures: the evaluator's grade is `verdicts` and the
    # files it collects are irrelevant to what a read observed.
    r._collect = lambda workspace, request_files, project_dir: ({}, [], [])
    return r


class _Evaluator:
    """The evaluator's place in one task-run: it announces attempts and grades them."""

    config_path = "/nowhere/evaluator_config.json"
    log_path = "/nowhere/eval.log"
    hash = "deadbeef"
    finished = False

    def __init__(self, task_id, files, verdicts):
        self.task = task_id
        self.files = dict(files)
        self.verdicts = list(verdicts)
        self.attempt = 0
        self.answers = []

    def next_event(self, kind, timeout=None):
        if kind == "started":
            return {"kind": "started", "task": self.task, "attempt": self.attempt + 1}
        ok = self.verdicts.pop(0)
        self.attempt += 1
        return {"kind": "verdict", "task": self.task, "attempt": self.attempt, "ok": ok}

    def next_request(self, timeout=None):
        return ({"type": "request", "task": self.task,
                 "problem_statement": "make the calculator add and multiply",
                 "files": dict(self.files)}, self)

    def put(self, reply):
        self.answers.append(reply)


def _window(content, offset=1, limit=2):
    """What a pi `read` returns for one line window: the lines, and pi's own footer."""
    lines = content.split("\n")
    body = "\n".join(lines[offset - 1:offset - 1 + limit])
    last = offset - 1 + limit
    if last >= len(lines):
        return body
    return body + f"\n\n[Showing lines {offset}-{last} of {len(lines)}. Use offset={last + 1} to continue.]"


class _PiAttempt:
    """One attempt's agent, without an agent: the pi stream lines it emits and the relays.

    Each step is one tool call. It is written to the transcript in pi's own JSON-stream shape
    (`tool_execution_start` / `tool_execution_end`) -- which is what the harness records -- and
    relayed to the Code Memory channel exactly as `guards/pi_hooks.mjs` relays a `tool_result`,
    on the socket the lane's own `_register_code_memory_hook` armed.
    """

    def __init__(self, socket=None):
        self.calls = []          # (attempt workspace, payload, answer text)
        self.n = 0
        self.socket = socket or (lambda: None)

    def segment(self, steps, *, usage=None):
        """The `_segment` the runner will call for one attempt."""
        def _segment(ws, prompt_text, transcript_fh, exclude_tools, max_turns, guard):
            session = _NativeSession(transcript_fh, ws, prompt_text)
            for kind, args, text in steps(ws):
                self._call(ws, transcript_fh, kind, args, text, session)
            session.close()
            usage_line = {"type": "turn_end",
                          "message": {"stopReason": "stop", "content": [],
                                      "usage": usage or {"input": 10, "output": 5,
                                                         "cost": {"total": 0.001}}}}
            transcript_fh.write(json.dumps(usage_line) + "\n")
            return pi.parse_stream([json.dumps(usage_line)])
        return _segment

    def _call(self, workspace, transcript_fh, kind, args, text, session=None):
        if kind == "compaction":
            # The conversation is compacted in place: same session, same allowance.
            transcript_fh.write(json.dumps({"type": "compaction", "reason": "threshold"}) + "\n")
            return ""
        self.n += 1
        call_id = f"call{self.n}"
        transcript_fh.write(json.dumps({"type": "tool_execution_start", "toolCallId": call_id,
                                        "toolName": kind, "args": args}) + "\n")
        transcript_fh.write(json.dumps({"type": "tool_execution_end", "toolCallId": call_id,
                                        "toolName": kind,
                                        "result": {"content": [{"type": "text",
                                                                "text": text}]}}) + "\n")
        if session is not None:
            session.call(call_id, kind, args, text)
        payload = {"tool_name": kind, "tool_use_id": call_id, "tool_input": args,
                   "tool_response": {"content": text, "isError": False}}
        # No channel means the extension is not loaded at all, which is what a
        # `code_memory=off` arm looks like on this lane: the call is written and relayed nowhere.
        path = self.socket()
        answer = code_memory_hook._request(payload, path) if path else ""
        self.calls.append((workspace, payload, answer))
        return answer


class _NativeSession:
    """The session file a real pi writes for one attempt.

    The harness names it (`PI_SESSION_FILE`) and folds it as it is: no entry here is derived by
    the harness, and this class stands for the AGENT writing its own recording -- pi's entry
    shape, on pi's id/parentId tree, with the attempt's own absolute `cwd`. Writing it is what a
    run of pi does; a harness that reconstructed it from the event stream would be inventing the
    transcript ticket #76 forbids.
    """

    def __init__(self, record, root, prompt):
        self.path = getattr(record, "session_file", None)
        self.entries = []
        if not self.path:
            return
        self.entries.append({"type": "session", "version": 3, "id": "s", "cwd": str(root)})
        if prompt:
            self.entries.append({"type": "message", "id": "p", "parentId": None,
                                 "message": {"role": "user",
                                             "content": [{"type": "text", "text": prompt}]}})

    def call(self, call_id, kind, args, text):
        """One assistant message carrying the call, and the tool result that returned it."""
        if not self.path:
            return
        parent, n = self.entries[-1]["id"], len(self.entries)
        self.entries.append({"type": "message", "id": f"a{n}", "parentId": parent,
                             "message": {"role": "assistant", "content": [
                                 {"type": "toolCall", "id": call_id, "name": kind,
                                  "arguments": args}]}})
        self.entries.append({"type": "message", "id": f"b{n}", "parentId": f"a{n}",
                             "message": {"role": "toolResult", "toolCallId": call_id,
                                         "toolName": kind, "isError": False, "details": None,
                                         "content": [{"type": "text", "text": text}]}})

    def close(self):
        if not self.path:
            return
        with open(self.path, "w", encoding="utf-8") as fh:
            for entry in self.entries:
                fh.write(json.dumps(entry) + "\n")


def _read(path, *, offset=None, limit=None, text=None):
    """One `read` step: what the tree in that attempt holds, or `text` when it is pinned."""
    def step(ws):
        args = {"path": path}
        if offset is not None:
            args["offset"] = offset
        if limit is not None:
            args["limit"] = limit
        content = text
        if content is None:
            with open(os.path.join(ws, path), encoding="utf-8") as fh:
                content = fh.read()
        if offset is not None or limit is not None:
            content = _window(content, offset or 1, limit or 2)
        return [("read", args, content)]
    return step


def _write(path, content):
    """One `write` step: the agent creates or rewrites a file in the attempt's tree."""
    def step(ws):
        target = os.path.join(ws, path)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(content)
        return [("write", {"path": path, "content": content}, "wrote " + path)]
    return step


def _compact():
    """One compaction of the conversation, in place: no new attempt, no new allowance."""
    def step(ws):
        return [("compaction", {}, "")]
    return step


def _steps(*parts):
    """The steps of one attempt, in order."""
    def steps(ws):
        out = []
        for part in parts:
            out.extend(part(ws))
        return out
    return steps


# ---- the series ---------------------------------------------------------------------------
def _economizer(cell, candidates, prompts=None):
    """A `code-memory-only` series on the pi lane, with a canned proposer."""
    def call(prompt, model="agent"):
        if prompts is not None:
            prompts.append(prompt)
        return json.dumps({"extractors": [], "facts": candidates}), 7.0

    cfg = EconomizerConfig(code_memory=CodeMemoryConfig(enabled=True, propose_every=1))
    return Economizer(cfg, agent="pi", repo="web-bench/calculator", results_root=str(cell),
                      fresh=True, runner=call)


def _run(runner, econ, task, tmp_path, steps, *, verdicts=(False, True), files=None,
         run_dir=None):
    """One task through the runner and the facade, in the driver's own order."""
    task_id = task["instance_id"]
    runner.session_for = lambda project: _Evaluator(
        task_id, files if files is not None else {"src/math.js": CALC}, verdicts)
    attempt = _PiAttempt(socket=lambda: runner._code_memory_socket)
    runner._segment = attempt.segment(steps)
    run_dir = str(run_dir or (tmp_path / "runs" / task_id))
    kwargs = econ.run_kwargs(task)
    row, saved = runner.run_task(task, arm="code-memory-only", injected="", exclude_tools=[],
                                 run_dir_path=run_dir, **kwargs)
    srow = {"resolved": row.get("resolved")}
    paid, reason = econ.after_task(task, row, saved, srow)
    row["optimizer_tokens"] = paid
    return {"row": row, "srow": srow, "paid": paid, "reason": reason, "agent": attempt,
            "run_dir": saved}


def _candidate(ref, symbol="mul", ident="mul-scales", claim="mul multiplies two numbers"):
    source = {"ref": ref}
    if symbol is not None:
        source["symbol"] = symbol
    return {"id": ident, "claim": claim, "injection": claim + " (see src/math.js)",
            "sources": [source], "detector": {"kind": "proof"}}


def _ref(task_id, attempt, sequence=0, rank=0):
    return f"{task_id}#attempt{attempt}/{sequence}.{rank}"


# ---- criterion 2: each attempt has its own id, tree, transcript, captures ------------------
def test_each_attempt_keeps_its_own_native_transcript_beside_the_aggregated_one(tmp_path):
    """The historical `transcript.jsonl` stays exactly what it was -- every attempt, in
    order -- and each attempt's OWN session, the file pi wrote while it ran, is what the fold
    reads: pi's entry shape, the attempt's id, and the real tree it ran in. The harness copies
    nothing and derives nothing, so no `transcript-attempt<N>.jsonl` exists any more: a second
    file in the session shape would be a reconstruction of the agent's own record."""
    econ = _economizer(tmp_path / "cell", [])
    result = _run(_runner(tmp_path), econ, {"instance_id": "calculator-1", "repo": "web-bench/calculator"},
                  tmp_path, _steps(_read("src/math.js")))
    run_dir = result["run_dir"]
    aggregated = (tmp_path / "runs" / "calculator-1" / "transcript.jsonl").read_text()
    assert aggregated.count('"tool_execution_start"') == 2, "both attempts, in one file"
    for n, root in ((1, "ws-attempt1"), (2, "ws-attempt2")):
        native = os.path.join(run_dir, f"session-attempt{n}.jsonl")
        assert os.path.isfile(native)
        assert not os.path.exists(os.path.join(run_dir, f"transcript-attempt{n}.jsonl")), \
            "the agent's own session is the transcript; nothing is reconstructed beside it"
        header = records(native, "pi")[0]
        assert header["type"] == "session"
        assert header["cwd"] == os.path.realpath(os.path.join(run_dir, root))
        # the attempt's own read is in it, proved against that tree
        found = reads(records(native, "pi"), header["cwd"], host="pi")
        assert [read["path"] for _pos, read in found] == ["src/math.js"]
    attested = result["row"]["code_memory_attempts"]
    assert attested["executed"] == 2 and attested["attested"] is True
    assert [a["id"] for a in attested["attempts"]] == ["calculator-1#attempt1",
                                                      "calculator-1#attempt2"]
    assert [os.path.basename(a["transcript"]) for a in attested["attempts"]] == [
        "session-attempt1.jsonl", "session-attempt2.jsonl"]


def test_a_historical_arm_writes_no_attempt_transcript_and_still_releases_its_trees(tmp_path):
    """`code_memory=off` keeps the historical artifacts and behaviour: one transcript, no
    conversion, no attestation, and the workspace deleted at the verdict."""
    runner = _runner(tmp_path)
    econ = Economizer(EconomizerConfig(), agent="pi", repo="web-bench/calculator",
                      results_root=str(tmp_path / "cell"), fresh=True, runner=None)
    task = {"instance_id": "calculator-1", "repo": "web-bench/calculator"}
    runner.session_for = lambda project: _Evaluator(
        task["instance_id"], {"src/math.js": CALC}, (True,))
    agent = _PiAttempt(socket=lambda: runner._code_memory_socket)
    runner._segment = agent.segment(_steps(_read("src/math.js")))
    run_dir = str(tmp_path / "runs" / "calculator-1")
    row, _saved = runner.run_task(task, arm="baseline", injected="", exclude_tools=[],
                                  run_dir_path=run_dir, **econ.run_kwargs(task))
    assert sorted(os.listdir(run_dir)) == ["agent_request_1.json", "run_config.json",
                                           "transcript.jsonl"]
    assert "code_memory_attempts" not in row and "code_memory_after_tool_calls" not in row


# ---- criterion 1: the attempt is attested, and a hook's cwd is never enough ---------------
def test_a_call_bound_to_another_attempt_invalidates_the_measurement(tmp_path):
    """An event that reports a tree the active attempt does not own cannot be attributed to
    any attempt: the task's Code Memory measurement is invalid, and the series stops with a
    diagnostic that names both trees rather than grading a verdict nobody can attribute."""
    econ = _economizer(tmp_path / "cell", [])
    task = {"instance_id": "calculator-1", "repo": "web-bench/calculator"}
    runner = _runner(tmp_path)
    runner.session_for = lambda project: _Evaluator(task["instance_id"],
                                                    {"src/math.js": CALC}, (True,))
    hook = econ.run_kwargs(task)["code_memory_after_tool"]
    run_dir = str(tmp_path / "runs" / "calculator-1")

    def segment(ws, prompt, transcript_fh, exclude_tools, max_turns, guard):
        transcript_fh.write("{}\n")
        # The event names ws-attempt2's sibling: this attempt runs in neither.
        hook("read", {"path": "src/math.js"}, CALC, workspace=str(tmp_path / "elsewhere"))
        return pi.parse_stream([])

    runner._segment = segment
    with pytest.raises(wb.CodeMemoryMeasurementInvalid) as e:
        runner.run_task(task, arm="code-memory-only", injected="", exclude_tools=[],
                        run_dir_path=run_dir, **econ.run_kwargs(task))
    assert "attempt 1" in str(e.value) and "ws-attempt1" in str(e.value)
    assert not (tmp_path / "runs" / "calculator-1" / "row.json").exists()


def test_an_attempt_context_binds_calls_and_refuses_a_neighbour_tree(tmp_path):
    """The context is the attestation, in one place: the active attempt is the last one
    started, a call reported inside it binds, a call outside it does not, and a nested
    checkout inside the tree is another repository's code, not this attempt's evidence."""
    root, other = tmp_path / "ws-attempt1", tmp_path / "ws-attempt2"
    (root / "src").mkdir(parents=True)
    (root / "src" / "math.js").write_text(CALC)
    other.mkdir()
    (root / "vendor").mkdir()
    (root / "vendor" / ".git").mkdir()
    (root / "vendor" / "lib.js").write_text("x\n")
    ctx = AttemptContext("cell", "calculator-1")
    assert ctx.attested is False and ctx.bound_to(str(root)) == (None, ctx.bound_to(str(root))[1])
    ctx.attest(attempt_id="calculator-1#attempt1", index=1, root=str(root), transcript="t")
    assert ctx.attested and ctx.active.id == "calculator-1#attempt1"
    assert ctx.bound_to(str(root / "src" / "math.js"))[0] is ctx.active
    assert ctx.bound_to(None)[0] is ctx.active, "a payload that names no path binds anyway"
    assert ctx.bound_to(str(other))[0] is None
    assert "ws-attempt1" in ctx.bound_to(str(other))[1]
    assert ctx.root_of(str(root / "src" / "math.js")) is ctx.active
    assert ctx.root_of(str(root / "vendor" / "lib.js")) is None, "a nested checkout is not ours"


# ---- criterion 4: one cited attested origin root, then the last executed attempt -----------
def test_a_contract_is_validated_in_the_root_its_observation_was_read_in(tmp_path):
    """Two attempts of one task are two trees. A Code Memory citing attempt 1's read is
    admitted against ATTEMPT 1's tree even though the fold runs with attempt 2's as the final
    root, and one citing attempt 2's read is admitted against attempt 2's. Neither contract is
    re-attributed to the other root.

    Both cards are admitted because both contracts also hold in the final tree (`add`'s
    declaration is untouched by attempt 2's rewrite of `mul`), which is the SECOND control:
    a card the final tree no longer holds is refused instead
    (`test_a_card_the_final_tree_no_longer_holds_is_refused_at_admission`)."""
    from tokeneconomizer.code_memory.proof import verify_proof

    cell = tmp_path / "cell"
    econ = _economizer(cell, [
        _candidate(_ref("calculator-1", 1), "add", ident="add-obs",
                   claim="add sums the two numbers it is given"),
        _candidate(_ref("calculator-1", 2), "mul", ident="mul-obs",
                   claim="mul multiplies the two numbers it is given")])
    # Attempt 1 reads the tree as materialized; attempt 2 first rewrites it, then reads it, so
    # the same path in the two trees is a different file.
    hint = _steps(_read("src/math.js"))
    second = _steps(_write("src/math.js", MUL), _read("src/math.js"))
    runner = _runner(tmp_path, retry=2)
    result = _run(runner, econ, {"instance_id": "calculator-1", "repo": "web-bench/calculator"},
                  tmp_path, _replace_second(hint, second), verdicts=(False, False))
    learned = result["srow"]["code_memory"]
    assert learned["facts"] == 2, learned
    final_root = os.path.realpath(os.path.join(result["run_dir"], "ws-attempt2"))
    assert learned["workspace"] == final_root
    facts = list(econ.code_memory.code_memory.facts.values())
    by_claim = {fact.claim: fact for fact in facts}
    first_origin = os.path.realpath(os.path.join(result["run_dir"], "ws-attempt1"))
    # The entry observed in attempt 1 keeps that tree as its origin, and proves in it.
    first = by_claim["add sums the two numbers it is given"]
    assert first.spec["provenance"]["origin"] == first_origin
    assert first.spec["provenance"]["sources"][0]["origin"] == first_origin
    assert all(verify_proof(first_origin, proof) for proof in first.spec["proof"])
    # The one observed in the final attempt is proved there, and names no other root.
    latest = by_claim["mul multiplies the two numbers it is given"]
    assert "origin" not in latest.spec["provenance"]
    assert all(verify_proof(final_root, proof) for proof in latest.spec["proof"])
    assert [proof["path"] for proof in latest.spec["proof"]] == ["src/math.js"]


def test_a_card_the_final_tree_no_longer_holds_is_refused_at_admission(tmp_path):
    """The second control: a mechanism read in attempt 1 whose declaration attempt 2 rewrote is
    refused, because the task ended in the other tree and no earlier attempt stands in for it.

    Refused, not admitted-and-masked: the refusal names the final root, and it is not a stale
    proof -- attempt 1's tree still holds exactly the bytes its read observed."""
    first = CALC
    second = CALC.replace("  return a + b;", "  return b + a + 0;")
    econ = _economizer(tmp_path / "cell", [
        _candidate(_ref("calculator-1", 1), "add", ident="add-obs",
                   claim="add sums the two numbers it is given")])
    rewritten = _steps(_write("src/math.js", second), _read("src/math.js"))
    result = _run(_runner(tmp_path, retry=2), econ,
                  {"instance_id": "calculator-1", "repo": "web-bench/calculator"}, tmp_path,
                  _replace_second(_steps(_write("src/math.js", first), _read("src/math.js")),
                                  rewritten),
                  verdicts=(False, False))
    assert result["srow"]["code_memory"]["facts"] == 0
    assert econ.code_memory.code_memory.rejected == {"not-in-final-root": 1}
    assert not econ.code_memory.code_memory.facts


@pytest.mark.parametrize("channel_installed", [True, False])
def test_vibe_retries_fold_their_own_native_session(tmp_path, monkeypatch, channel_installed):
    from pathlib import Path
    from fixtures import unified_session
    from tests.test_code_memory_vibe import read_result, read_session
    from te_harness import vibe

    model = "deepseek-v4-1-flash-1017"
    monkeypatch.setattr(vibe, "require_install", lambda: ("/usr/bin/true", "3.2.1"))
    monkeypatch.setattr(vibe, "resolve_api_key", lambda _binary: "local-fixture")
    monkeypatch.setattr(vibe, "source_identity", lambda: {})
    monkeypatch.setattr(wb, "node_bin", lambda: "node")
    runner = wb.VibeWebBenchRunner(model=model, repo=str(tmp_path / "webbench"))
    task = {"instance_id": "calculator-1", "repo": "web-bench/calculator"}
    evaluator = _Evaluator(task["instance_id"], {"source.py": "initial"}, (False, True))
    runner.session_for = lambda _project: evaluator
    runner._register_code_memory_hook = lambda _home, _run, _channel: channel_installed
    runner._install_net_guard = lambda _home, _run: True
    runner._collect = lambda _workspace, _files, _project: ({}, [], [])
    exports = []

    def invoke(_prompt, *, workspace, output_dir, **_kwargs):
        root = Path(workspace)
        # Each attempt declares its own name: a complete read is shown as the declarations it
        # holds, so a declaration named after the workspace is how "what this attempt read" is
        # distinct in the prompt.
        observed = f"def {root.name.replace('-', '_')}(): return 1\n"
        source = root / "source.py"
        source.write_text(observed)
        entries, effects = read_session(root, observed=observed,
                                        hook_text="injected content is not evidence")
        native = unified_session(Path(output_dir) / "session", entries, effects, cwd=str(root))
        exports.append(native)
        data = {"outcome": "finished", "steps": 1, "usage": {
            "input_tokens": 10, "cached_input_tokens": 0, "output_tokens": 2, "total_tokens": 12}}
        return vibe.export_usage(data, model), data

    monkeypatch.setattr(vibe, "invoke", invoke)
    prompts = []

    def propose(prompt, *_args):
        prompts.append(prompt)
        return '{"extractors": [], "facts": []}', 1.0

    cfg = EconomizerConfig(code_memory=CodeMemoryConfig(enabled=True, propose_every=1))
    econ = Economizer(cfg, agent="vibe", repo=task["repo"], results_root=str(tmp_path / "cell"),
                      fresh=True, runner=propose)
    run_dir = tmp_path / "run"
    kwargs = dict(arm="code-memory-only", run_dir_path=str(run_dir), injected="", exclude_tools=[],
                  **econ.run_kwargs(task))
    if not channel_installed:
        with pytest.raises(wb.CodeMemoryChannelNotArmed, match="Vibe|vibe"):
            runner.run_task(task, **kwargs)
        assert not exports
        return
    row, saved = runner.run_task(task, **kwargs)
    assert row["resolved"] and row["webbench_attempts"] == 2
    assert len(evaluator.answers) == 2
    assert all(answer["trajectory"] == str(run_dir / "transcript.jsonl")
               for answer in evaluator.answers)
    assert (run_dir / "transcript.jsonl").read_text()
    attempts = row["code_memory_attempts"]["attempts"]
    assert [Path(a["transcript"]).name for a in attempts] == [p.name for p in exports]
    assert [Path(a["transcript"]).parent.name for a in attempts] == [p.parent.name for p in exports]
    srow = {"resolved": True}
    econ.after_task(task, row, saved, srow)
    units = [unit for session in econ.code_memory.code_memory.digest.sessions
             for unit in session["units"]]
    assert [unit["origin"] for unit in units] == [
        os.path.realpath(run_dir / "ws-attempt1"), os.path.realpath(run_dir / "ws-attempt2")]
    assert len(prompts) == 1
    assert "def ws_attempt1" in prompts[0]
    assert "def ws_attempt2" in prompts[0]
    assert "injected content is not evidence" not in prompts[0]


def test_two_reads_of_the_same_path_in_two_trees_stay_two_observations(tmp_path):
    """The digest keeps one unit per (path, version, origin): the same path in two attempts is
    never merged, even when the bytes are identical, because each was proved in its own tree."""
    econ = _economizer(tmp_path / "cell", [])
    result = _run(_runner(tmp_path), econ, {"instance_id": "calculator-1", "repo": "web-bench/calculator"}, tmp_path,
                  _steps(_read("src/math.js")), verdicts=(False, False))
    units = [unit for session in econ.code_memory.code_memory.digest.sessions
             for unit in session["units"]]
    assert len(units) == 2
    assert [unit.get("origin") for unit in units] == [
        os.path.realpath(os.path.join(result["run_dir"], "ws-attempt1")),
        os.path.realpath(os.path.join(result["run_dir"], "ws-attempt2"))]


def test_a_task_whose_final_tree_is_gone_learns_nothing_and_says_why(tmp_path):
    """No usable final root means no learning from the task -- never a silent fallback to an
    earlier attempt -- and the row carries the cause. The stock is left as it was."""
    cell = tmp_path / "cell"
    econ = _economizer(cell, [_candidate(_ref("calculator-1", 1), "add")])
    runner = _runner(tmp_path)
    task = {"instance_id": "calculator-1", "repo": "web-bench/calculator"}
    runner.session_for = lambda project: _Evaluator(task["instance_id"],
                                                    {"src/math.js": CALC}, (False, True))
    runner._segment = _PiAttempt(socket=lambda: runner._code_memory_socket).segment(
        _steps(_read("src/math.js")))
    run_dir = str(tmp_path / "runs" / "calculator-1")
    row, saved = runner.run_task(task, arm="code-memory-only", injected="", exclude_tools=[],
                                 run_dir_path=run_dir, **econ.run_kwargs(task))
    import shutil
    shutil.rmtree(os.path.join(saved, "ws-attempt2"))     # the last attempt's tree is lost
    srow = {"resolved": row.get("resolved")}
    paid, _reason = econ.after_task(task, row, saved, srow)
    assert paid == 0
    assert srow["code_memory"]["facts"] == 0
    assert srow["code_memory"]["skipped"].startswith("no-usable-final-root")


# ---- criterion 3: one fold per task, state frozen, allowance per conversation --------------
def test_the_state_is_frozen_between_attempts_and_the_cadence_moves_once_per_task(tmp_path):
    """The proposer is paid once per EXECUTED task, never per attempt: two attempts of one
    task tick the cadence once. Between the attempts, nothing learned moves, and each attempt
    -- a new conversation -- is given the allowance of one."""
    cell = tmp_path / "cell"
    prompts = []
    econ = _economizer(cell, [], prompts=prompts)
    result = _run(_runner(tmp_path), econ, {"instance_id": "calculator-1", "repo": "web-bench/calculator"}, tmp_path,
                  _steps(_read("src/math.js")), verdicts=(False, True))
    # propose_every=1 and ONE task: exactly one paid tick, whatever the attempt count.
    assert result["row"]["webbench_attempts"] == 2
    assert len(prompts) == 1, "the proposer must not run once per attempt"
    assert result["paid"] == 7.0
    assert econ.code_memory.code_memory.now == 1
    assert len(econ.code_memory.code_memory.digest.sessions) == 2, "one unit per attempt"


def test_a_new_conversation_gets_its_own_allowance_within_one_task(tmp_path):
    """Attempt 2 is a fresh conversation: the card attempt 1 was given is available again,
    without any arbitrary reset -- the same mechanism that resets it per task resets it per
    attempt. A COMPACTION is not a new conversation: the same attempt, compacted in place,
    keeps the allowance it has already used."""
    cell = tmp_path / "cell"
    econ = _economizer(cell, [_candidate(_ref("calculator-1", 1), "add")])
    # Task 1 teaches the Code Memory; task 2's two attempts both name the covered file.
    first = _run(_runner(tmp_path), econ, {"instance_id": "calculator-1", "repo": "web-bench/calculator"}, tmp_path,
                 _steps(_read("src/math.js")), verdicts=(True,))
    assert first["srow"]["code_memory"]["facts"] == 1

    task = {"instance_id": "calculator-2", "repo": "web-bench/calculator"}
    runner = _runner(tmp_path)
    runner.session_for = lambda project: _Evaluator(task["instance_id"],
                                                    {"src/math.js": CALC}, (False, True))
    attempt = _PiAttempt(socket=lambda: runner._code_memory_socket)
    runner._segment = attempt.segment(
        _steps(_read("src/math.js"), _compact(), _read("src/math.js")))
    run_dir = str(tmp_path / "runs" / "calculator-2")
    row, saved = runner.run_task(task, arm="code-memory-only", injected="", exclude_tools=[],
                                 run_dir_path=run_dir, **econ.run_kwargs(task))
    answers = [json.loads(a) for _ws, _p, a in attempt.calls]
    texts = [((a.get("hookSpecificOutput") or {}).get("additionalContext") or "")
             for a in answers]
    assert "mul multiplies two numbers" in texts[0], "attempt 1 is given it"
    assert texts[1] == "", "one conversation, one card"
    assert "mul multiplies two numbers" in texts[2], "attempt 2 is a new conversation"
    assert texts[3] == ""
    econ.after_task(task, row, saved, {"resolved": row.get("resolved")})


def test_an_unreached_task_learns_nothing_and_does_not_move_the_cadence(tmp_path):
    """A task the series never executed is not a task it learned from: no fold, no cadence,
    and the row says which. Otherwise a broken stream would inflate the series' cadence."""
    econ = _economizer(tmp_path / "cell", [])
    runner = _runner(tmp_path)
    task = {"instance_id": "calculator-1", "repo": "web-bench/calculator"}
    runner.session_for = lambda project: _Evaluator(task["instance_id"], {"src/math.js": CALC},
                                                    (True,))
    runner._stream_broken = True
    row, saved = runner.run_task(task, arm="code-memory-only", injected="", exclude_tools=[],
                                 run_dir_path=str(tmp_path / "runs" / "calculator-1"),
                                 **econ.run_kwargs(task))
    srow = {}
    paid, _reason = econ.after_task(task, row, saved, srow)
    assert paid == 0 and econ.code_memory.code_memory.now == 0
    assert srow["code_memory"]["skipped"].startswith("no-executed-attempt")


# ---- criterion 5: a missing capture is refused, never re-read -------------------------------
def test_a_partial_read_proves_only_through_its_own_capture(tmp_path):
    """A partial read's observation comes from the capture taken when it returned -- not from
    the file as it stands at the fold: the unit keeps the captured version and the lines the
    read actually returned."""
    cell = tmp_path / "cell"
    econ = _economizer(cell, [])
    result = _run(_runner(tmp_path), econ, {"instance_id": "calculator-1", "repo": "web-bench/calculator"},
                  tmp_path, _steps(_read("src/math.js", offset=5, limit=2)), verdicts=(True,))
    attempts = result["row"]["code_memory_attempts"]["attempts"]
    assert all(a["captures"] for a in attempts), "a pi attempt attests its capture store"
    units = [unit for session in econ.code_memory.code_memory.digest.sessions
             for unit in session["units"]]
    assert len(units) == 1
    unit = units[0]
    assert unit["partial"] is True and unit["path"] == "src/math.js"
    assert unit["observed"]["reads"] == [{"offset": 5, "lines": 2}]
    assert "return a * b;" in unit["content"]


def test_a_read_without_its_capture_is_refused_and_never_re_read(tmp_path):
    """A partial read whose capture the wiring never stored yields NO observation, and the
    file still sitting in the tree is not read late to fill the gap: the fold refuses what
    depends on the missing capture instead of proving something the model may not have seen."""
    cell = tmp_path / "cell"
    econ = _economizer(cell, [])
    runner = _runner(tmp_path)
    task = {"instance_id": "calculator-1", "repo": "web-bench/calculator"}
    runner.session_for = lambda project: _Evaluator(task["instance_id"],
                                                    {"src/math.js": CALC}, (True,))
    runner._segment = _PiAttempt(socket=lambda: runner._code_memory_socket).segment(
        _steps(_read("src/math.js", offset=5, limit=2)))
    row, saved = runner.run_task(task, arm="code-memory-only", injected="", exclude_tools=[],
                                 run_dir_path=str(tmp_path / "runs" / "calculator-1"),
                                 **econ.run_kwargs(task))
    # The store is there; its index is empty, so the read has nothing to prove itself with.
    for name in os.listdir(cell / "code_memory_captures"):
        index = cell / "code_memory_captures" / name / "index.json"
        if index.is_file():
            index.write_text('{"captures": []}')
    srow = {"resolved": row.get("resolved")}
    econ.after_task(task, row, saved, srow)
    units = [unit for session in econ.code_memory.code_memory.digest.sessions
             for unit in session["units"]]
    assert units == [], "a partial read without its capture proves nothing"
    assert srow["code_memory"]["facts"] == 0
    # and the file itself was never turned into an observation
    assert srow["code_memory"]["stale_facts"] == 0


def test_a_capture_store_the_wiring_lost_invalidates_the_task(tmp_path):
    """A capture directory that existed when the attempt was attested and is gone at the fold
    was LOST by the wiring: the task's Code Memory measurement is invalid and says so, instead
    of folding reads that can no longer prove anything."""
    cell = tmp_path / "cell"
    econ = _economizer(cell, [])
    runner = _runner(tmp_path)
    task = {"instance_id": "calculator-1", "repo": "web-bench/calculator"}
    runner.session_for = lambda project: _Evaluator(task["instance_id"],
                                                    {"src/math.js": CALC}, (True,))
    runner._segment = _PiAttempt(socket=lambda: runner._code_memory_socket).segment(
        _steps(_read("src/math.js", offset=1, limit=2)))
    run_dir = str(tmp_path / "runs" / "calculator-1")
    row, saved = runner.run_task(task, arm="code-memory-only", injected="", exclude_tools=[],
                                 run_dir_path=run_dir, **econ.run_kwargs(task))
    import shutil
    for name in os.listdir(cell / "code_memory_captures"):
        if os.path.isdir(cell / "code_memory_captures" / name):
            shutil.rmtree(cell / "code_memory_captures" / name)
    srow = {"resolved": row.get("resolved")}
    paid, _reason = econ.after_task(task, row, saved, srow)
    assert paid == 0
    assert srow["code_memory"]["skipped"].startswith("capture-lost")
    assert srow["code_memory"]["facts"] == 0


def test_a_file_modified_between_read_and_fold_makes_that_proof_stale(tmp_path):
    """A complete read is proved by the bytes the read returned, so a tree that changed under
    it no longer holds the observation: the proposal citing it is refused as stale, the stock
    is NOT purged, and the row's `stale_facts` is where that shows."""
    cell = tmp_path / "cell"
    econ = _economizer(cell, [_candidate(_ref("calculator-1", 1), None)])
    # The agent reads the file, then edits it before the task ends: what it read is no longer
    # what the tree holds at the fold.
    result = _run(_runner(tmp_path), econ, {"instance_id": "calculator-1", "repo": "web-bench/calculator"},
                  tmp_path, _steps(_read("src/math.js"), _write("src/math.js", MUL)),
                  verdicts=(True,))
    assert result["srow"]["code_memory"]["facts"] == 0
    assert result["paid"] == 7.0, "the proposer still ticked: a refusal is not a free task"
    # Nothing was invented and nothing was thrown away: the digest kept the observation, the
    # contract simply does not hold against the tree it would be delivered in.
    units = [unit for session in econ.code_memory.code_memory.digest.sessions
             for unit in session["units"]]
    assert len(units) == 1 and units[0]["path"] == "src/math.js"
    assert not econ.code_memory.code_memory.facts


def test_a_multi_source_contract_holds_in_one_cited_root_and_never_across_two(tmp_path):
    """One mechanism spanning two files is admissible when both were read in the SAME attested
    root, and refused when the citations come from two attempts: no single cited root holds the
    whole contract, and it is never validated piecewise."""
    cell = tmp_path / "cell"
    econ = _economizer(cell, [
        _candidate_multi([_ref("calculator-1", 2), _ref("calculator-1", 2, rank=1)],
                         ident="both-in-2", claim="mul is used by scale",
                         symbols=("mul", "scale")),
        # `mul` is the declaration the two trees disagree on: attempt 1 read it before the edit,
        # so no single cited root -- 1 or 2 -- holds this whole contract. It is cited rather than
        # `add`, which both trees hold identically and which one root therefore does validate.
        _candidate_multi([_ref("calculator-1", 1), _ref("calculator-1", 2, rank=1)],
                         ident="split-across", claim="mul is scaled by util",
                         symbols=("mul", "scale"))])

    def steps(ws):
        return []
    runner = _runner(tmp_path, retry=2)
    result = _run(runner, econ, {"instance_id": "calculator-1", "repo": "web-bench/calculator"},
                  tmp_path,
                  _two_attempts(steps), verdicts=(False, False))
    claims = sorted(fact.claim for fact in econ.code_memory.code_memory.facts.values())
    assert claims == ["mul is used by scale"], claims
    both = econ.code_memory.code_memory.facts
    (admitted,) = list(both.values())
    assert [proof["path"] for proof in admitted.spec["proof"]] == ["src/math.js", "src/util.js"]
    assert econ.code_memory.code_memory.rejected == {"stale-proof": 1}


def test_a_gitless_workspace_under_a_parent_checkout_is_attested_not_inferred(tmp_path):
    """The run directory sits under the series' cell, which may itself sit in a checkout, and
    the attempt's own tree has no `.git` at all: the attestation is what says which tree a read
    happened in, so a `.git` ABOVE the workspace changes nothing -- and a `.git` BELOW it (a
    nested checkout) is another repository's code, not this attempt's evidence."""
    cell = tmp_path / "git-parent" / "results" / "code-memory-only" / "calculator_s0"
    (tmp_path / "git-parent" / ".git").mkdir(parents=True)
    econ = _economizer(cell, [_candidate(_ref("calculator-1", 1), "add")])
    result = _run(_runner(tmp_path), econ, {"instance_id": "calculator-1", "repo": "web-bench/calculator"},
                  tmp_path, _steps(_read("src/math.js")), verdicts=(True,))
    assert not os.path.exists(os.path.join(result["run_dir"], "ws-attempt1", ".git"))
    units = [unit for session in econ.code_memory.code_memory.digest.sessions
             for unit in session["units"]]
    assert [unit["path"] for unit in units] == ["src/math.js"]
    assert result["srow"]["code_memory"]["facts"] == 1

    nested = os.path.join(result["run_dir"], "ws-attempt1", "vendor")
    os.makedirs(os.path.join(nested, ".git"))
    with open(os.path.join(nested, "lib.js"), "w", encoding="utf-8") as fh:
        fh.write("export const x = 1;\n")
    ctx = econ.code_memory.attempts
    assert ctx.root_of(os.path.join(result["run_dir"], "ws-attempt1", "src", "math.js"))
    assert ctx.root_of(os.path.join(nested, "lib.js")) is None


# ---- criterion 6: what is NOT evidence -----------------------------------------------------
def test_an_external_read_or_an_outgoing_symlink_is_not_evidence(tmp_path):
    """A read of a path outside the attempt's tree, and a symlink whose real target leaves it,
    are not this attempt's evidence: the mention may still be delivered, but nothing is
    learned from them. A file the agent CREATED and then read is evidence -- it is in the
    tree the attempt runs in."""
    cell = tmp_path / "cell"
    econ = _economizer(cell, [])
    outside = tmp_path / "answer-key.js"
    outside.write_text("export function mul() { return 'gold'; }\n")

    def steps(ws):
        os.symlink(str(outside), os.path.join(ws, "linked.js"))
        return ([("read", {"path": str(outside)}, outside.read_text().replace(
                     "export function mul() { return 'gold'; }", "outside\n"))]
                + [("read", {"path": "linked.js"}, "outside\n")]
                + [("write", {"path": "src/mine.js", "content": MUL}, "wrote")]
                + [("read", {"path": "src/mine.js"}, MUL)])

    result = _run(_runner(tmp_path), econ, {"instance_id": "calculator-1", "repo": "web-bench/calculator"}, tmp_path,
                  steps, verdicts=(True,))
    paths = [unit["path"] for session in econ.code_memory.code_memory.digest.sessions
             for unit in session["units"]]
    assert paths == ["src/mine.js"], paths
    assert result["srow"]["code_memory"]["facts"] == 0


def test_a_read_of_a_neighbour_attempts_tree_is_not_this_attempts_evidence(tmp_path):
    """The Web-Bench workspace sits under the run directory, which sits under the series'
    cell: nothing but the attestation says which tree a read happened in. A read of the
    sibling attempt's path is outside the attested root and proves nothing."""
    cell = tmp_path / "cell"
    econ = _economizer(cell, [])
    runner = _runner(tmp_path)
    task = {"instance_id": "calculator-1", "repo": "web-bench/calculator"}
    runner.session_for = lambda project: _Evaluator(task["instance_id"],
                                                    {"src/math.js": CALC}, (True,))
    attempt = _PiAttempt(socket=lambda: runner._code_memory_socket)

    def segment(ws, prompt, transcript_fh, exclude_tools, max_turns, guard):
        sibling = os.path.join(os.path.dirname(ws), "ws-attempt2", "src", "math.js")
        os.makedirs(os.path.dirname(sibling), exist_ok=True)
        with open(sibling, "w", encoding="utf-8") as fh:
            fh.write(MUL)
        attempt._call(ws, transcript_fh, "read", {"path": sibling}, MUL)
        transcript_fh.write(json.dumps({"type": "turn_end",
                                        "message": {"usage": {"input": 1}}}) + "\n")
        return pi.parse_stream([])

    runner._segment = segment
    row, saved = runner.run_task(task, arm="code-memory-only", injected="", exclude_tools=[],
                                 run_dir_path=str(tmp_path / "runs" / "calculator-1"),
                                 **econ.run_kwargs(task))
    srow = {"resolved": row.get("resolved")}
    econ.after_task(task, row, saved, srow)
    units = [unit for session in econ.code_memory.code_memory.digest.sessions
             for unit in session["units"]]
    assert units == [], "the sibling attempt's tree is not this attempt's evidence"
    assert srow["code_memory"]["facts"] == 0


def test_two_projects_of_one_monorepo_are_two_isolated_series(tmp_path):
    """A series is project x agent/model x arm x seed, and Web-Bench's projects of one monorepo
    are separate streams with separate cells. What one learned the other is never given, and
    the two stocks are two files: nothing about a checkout path joins them."""
    learned_in = _economizer(tmp_path / "results" / "code-memory-only" / "calculator_s0",
                             [_candidate(_ref("calculator-1", 1), "add")])
    _run(_runner(tmp_path), learned_in,
         {"instance_id": "calculator-1", "repo": "web-bench/calculator"},
         tmp_path, _steps(_read("src/math.js")), verdicts=(True,))
    assert list((tmp_path / "results" / "code-memory-only" / "calculator_s0"
                 / "code_memory_state").glob("*.json"))

    other_cell = tmp_path / "results" / "code-memory-only" / "blog_s0"
    other = _economizer(other_cell, [])
    hook = other.run_kwargs({"instance_id": "blog-1", "repo": "web-bench/blog"})[
        "code_memory_after_tool"]
    assert hook("read", {"path": "src/math.js"}, CALC) == "", "another project sees nothing"
    assert not list((other_cell / "code_memory_state").glob("*.json"))


def test_the_digest_the_paid_proposer_reads_carries_no_answer_side_and_no_external_file(tmp_path):
    """The digest is what a MODEL is paid to read, so it is the leak surface: the evaluator's
    own checkout, the benchmark's reference answer and any file outside the attempt must never
    reach it, while the code the attempt actually read must."""
    cell = tmp_path / "cell"
    prompts = []
    econ = _economizer(cell, [], prompts=prompts)
    outside = tmp_path / "reference-answer.js"
    outside.write_text("export function mul() { return 'GOLD-PATCH'; }\n")

    def steps(ws):
        return ([("read", {"path": str(outside)}, "GOLD-PATCH\n")]
                + [("read", {"path": "src/math.js"}, CALC)])

    _run(_runner(tmp_path), econ, {"instance_id": "calculator-1", "repo": "web-bench/calculator"},
         tmp_path, steps, verdicts=(True,))
    assert len(prompts) == 1
    prompt = prompts[0]
    # The declaration as the digest lists it: the `export` keyword belongs to the statement
    # around the function, not to the declaration a proof is taken over.
    assert "function mul(a, b)" in prompt, "what the attempt read is shown"
    assert "GOLD-PATCH" not in prompt and "reference-answer" not in prompt
    assert str(tmp_path / "wb") not in prompt, "the evaluator's own checkout never appears"
    assert str(outside) not in prompt


# ---- criterion 7: the workspaces stay until the fold, then go ------------------------------
def test_attempt_workspaces_are_held_until_the_fold_and_released_afterwards(tmp_path):
    """A Code Memory fold verifies proofs against the tree a read happened in, so the trees must
    survive the verdict -- and must not survive the benchmark. The next task's start releases
    the previous task's, and `end_stream` releases the last one."""
    econ = _economizer(tmp_path / "cell", [])
    runner = _runner(tmp_path)
    first = _run(runner, econ, {"instance_id": "calculator-1", "repo": "web-bench/calculator"},
                 tmp_path, _steps(_read("src/math.js")), verdicts=(True,))
    held = [os.path.join(first["run_dir"], "ws-attempt1")]
    assert all(os.path.isdir(path) for path in held), "the fold still needs them"
    assert first["row"]["code_memory_workspace"] == os.path.realpath(held[0])
    _run(runner, econ, {"instance_id": "calculator-2", "repo": "web-bench/calculator"}, tmp_path,
         _steps(_read("src/math.js")), verdicts=(True,))
    assert not any(os.path.isdir(path) for path in held), "released once folded"
    runner.end_stream()
    last = str(tmp_path / "runs" / "calculator-2")
    assert not os.path.isdir(os.path.join(last, "ws-attempt1"))


def test_an_operator_asking_to_keep_the_workspaces_keeps_them(tmp_path):
    """`TE_KEEP_WORKSPACES=1` is the explicit historical retention: nothing is released."""
    econ = _economizer(tmp_path / "cell", [])
    runner = _runner(tmp_path)
    runner.keep_workspaces = True
    first = _run(runner, econ, {"instance_id": "calculator-1", "repo": "web-bench/calculator"}, tmp_path,
                 _steps(_read("src/math.js")), verdicts=(True,))
    _run(runner, econ, {"instance_id": "calculator-2", "repo": "web-bench/calculator"}, tmp_path,
         _steps(_read("src/math.js")), verdicts=(True,))
    runner.end_stream()
    assert os.path.isdir(os.path.join(first["run_dir"], "ws-attempt1"))


# ---- helpers -------------------------------------------------------------------------------
def _candidate_multi(refs, *, ident, claim, symbols):
    """A Code Memory whose mechanism spans several sources, each cited by ref.

    `symbols` pairs each ref, in order, with the declaration it is about: a complete read proves
    its declarations, so a source naming none is refused `symbol-needed`.
    """
    return {"id": ident, "claim": claim, "injection": claim,
            "sources": [{"ref": ref, "symbol": symbol}
                        for ref, symbol in zip(refs, symbols)],
            "detector": {"kind": "proof"}}


def _two_attempts(_unused):
    """Attempt 1 reads one file, attempt 2 reads that file and another: two roots, three
    observations, and a mechanism that can be cited inside one of them or across both."""
    calls = {"n": 0}

    def steps(ws):
        calls["n"] += 1
        if calls["n"] == 1:
            return _steps(_read("src/math.js"))(ws)
        with open(os.path.join(ws, "src", "math.js"), "w", encoding="utf-8") as fh:
            fh.write(MUL)
        with open(os.path.join(ws, "src", "util.js"), "w", encoding="utf-8") as fh:
            fh.write("export function scale(a, n) {\n  return a * n;\n}\n")
        return _steps(_read("src/math.js"), _read("src/util.js"))(ws)
    return steps


def _replace_second(default, second):
    """One steps factory whose SECOND attempt runs `second` instead of `default`."""
    calls = {"n": 0}

    def steps(ws):
        calls["n"] += 1
        return (second if calls["n"] == 2 else default)(ws)
    return steps


def test_a_call_no_attested_tree_answers_to_says_so_on_the_row(tmp_path):
    """A call whose tree this host cannot open proves nothing, and must say that (#174).

    Answering `{}` and nothing else is what let a measured arm report 78 hook calls, one
    injectable entry and zero delivered characters with no reason anywhere on the row: silence
    there reads exactly like "no Code Memory covers this call", which is a finding, not a fault.
    """
    from te_bench.arms import ARMS
    from te_bench.code_memory_stage import CodeMemoryStage

    stage = CodeMemoryStage(ARMS["code-memory-only"].cfg().code_memory, "django/django",
                           str(tmp_path / "cell"), fresh=True, runner=None,
                           optimizer_model="agent", agent="vibe")
    assert stage.after_tool("bash", {"command": "cat nope.py"}, "", workspace="/nowhere",
                            ok=True) == ""
    assert "the call reports '/nowhere'" in stage.invalid
    assert "not a directory" in stage.invalid
