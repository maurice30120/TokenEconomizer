"""#156 (a): the two paths' captures, compared on the SAME events, reads and attested versions.

The ticket's first criterion of the 11 December arbitration asks to compare the captures of the
two paths *directly*, on the same events, reads and attested versions, **including the
observations actually retained and their references**. The published parity page called this
"partial": the harness attests an attempt tree (`te_bench.attempt_context`, ADR-0005) and the
plugin attests a checkout, and nothing folded both stores' bytes on one read.

This module does. One tool result -- a PARTIAL read of one file, which is the case a capture
exists for (`observation._claude_reads`: a window is evidence only through the capture taken
when it returned) -- is handed to both paths through the seam each one really uses:

  * the plugin's hook (`plugin.controller.handle` -> `code_memory.capture.record`, at the instant
    the result returns);
  * the harness's channel (`te_bench.code_memory_stage.CodeMemoryStage.record_capture`, keyed by the
    attested attempt, which is what `te_harness` calls from its tool-call relay).

Then each side folds that one conversation, and what the fold RETAINED is compared: the version
it attests, the window it observed, the declarations it proved, and the refs a proposer is shown
and may cite. A negative control runs the same read with the capture store armed but never
written, so "both learned nothing" cannot pass as parity.

What is deliberately NOT compared here, because it is not a fact about the mechanism:

  * the absolute root each side records. The harness attests one tree per benchmark attempt and
    names it on every observation (`Scope(None, (attempt.root,))`); the plugin's session has one
    primary checkout (`plugin.fold.read_scope`), so a read in it is named by no `origin` key at
    all. Both are the same tree in the same role; the test asserts each side's stored root IS
    the tree its read happened in, and compares the rest.
  * the state-file key. The arm names its series `workspace_id(repo, cell)`, the plugin names its
    checkout `repo.key`; `Repo:` in the proposer's prompt is the only place it surfaces, and the
    sequence test (b) normalizes exactly that line.

Free and deterministic: no agent, no model, no Docker. The proposer is never reached -- one
conversation cannot reach a cadence of five.
"""
import hashlib
import json
import os
from pathlib import Path

import pytest

from bench_series import MATH, write_task_transcript
from te_bench.arms import ARMS
from te_bench.code_memory_stage import CodeMemoryStage
from tokeneconomizer.code_memory import capture
from tokeneconomizer.code_memory.stage import CodeMemory, workspace_id
from tokeneconomizer.plugin import fold, hook, hosts
from tokeneconomizer.plugin.config import write_config
from tokeneconomizer.plugin.context import LiveContext

REPO = "calculator"          # the label both paths file their state under, so nothing else differs
SID = "calculator-1"         # the session, and the attested attempt, of the one conversation
FILE = "src/math.js"         # the file both sides read, at the window below
WINDOW = (1, 3)              # Claude Code's `startLine`/`numLines`: `add`'s declaration, whole
SYMBOL = "add"               # the one declaration that window crosses


def _window_texts(checkout):
    """The body Claude Code returns for `WINDOW`, and the counts it states beside it."""
    content = (checkout / FILE).read_text(encoding="utf-8")
    lines = content.split("\n")
    start, count = WINDOW
    body = "\n".join(lines[start - 1:start - 1 + count])
    return content, body, len(lines)


def _payload(checkout, call_id="r0"):
    """One Claude Code `PostToolUse` for a partial `Read`, as the host really fires it."""
    _content, body, total = _window_texts(checkout)
    path = str(checkout / FILE)
    return {"session_id": SID, "cwd": str(checkout), "hook_event_name": "PostToolUse",
            "tool_use_id": call_id, "tool_name": "Read",
            "tool_input": {"file_path": path, "offset": WINDOW[0], "limit": WINDOW[1]},
            "tool_response": {"type": "text", "file": {
                "filePath": path, "content": body, "startLine": WINDOW[0],
                "numLines": WINDOW[1], "totalLines": total}}}


def write_window_transcript(run_dir, checkout, call_id="r0"):
    """The finished conversation of that read, as Claude Code logs it.

    A partial read is logged with the `toolUseResult.file` block the product's own reader needs
    to recover the window, and the rendered `tool_result` the model was shown. Nothing else: the
    read IS the session, which is all an observation needs.
    """
    _content, body, total = _window_texts(checkout)
    path = str(checkout / FILE)
    events = [
        {"type": "user", "timestamp": "2026-12-03T10:00:00.000Z",
         "message": {"role": "user", "content": [{"type": "text", "text": f"fix {FILE}"}]}},
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": call_id, "name": "Read",
             "input": {"file_path": path, "offset": WINDOW[0], "limit": WINDOW[1]}}]}},
        {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": call_id, "content": body}]},
         "toolUseResult": {"type": "text", "file": {
             "filePath": path, "content": body, "startLine": WINDOW[0],
             "numLines": WINDOW[1], "totalLines": total}}},
    ]
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    path_out = run_dir / "transcript.jsonl"
    path_out.write_text("\n".join(json.dumps(event) for event in events), encoding="utf-8")
    return path_out


def _settings(root):
    """The plugin's own settings for this arm: Code Memory on, nothing else learning."""
    write_config(str(Path(root) / "config.json"),
                 {"code_memory": True, "microskills": "off", "microskills_propose_every": 5,
                  "toolprune": "off", "loopguard": "off"})


class PluginPath:
    """One plugin installation: a state root and the checkout its sessions run in."""

    def __init__(self, tmp_path, name="plugin"):
        self.state = Path(tmp_path) / name
        _settings(self.state)
        self.repo = Path(tmp_path) / f"{name}-tree" / REPO
        (self.repo / "src").mkdir(parents=True, exist_ok=True)
        (self.repo / FILE).write_text(MATH, encoding="utf-8")
        self.run_dir = Path(tmp_path) / "runs" / name
        self.env = {"TOKENECONOMIZER_HOME": str(self.state),
                    "PATH": os.environ.get("PATH", ""),
                    "GIT_CEILING_DIRECTORIES": str(tmp_path)}

    @property
    def ctx(self):
        return LiveContext.build(hosts.detect({}, self.env, hint="claude"), str(self.repo),
                                 self.env)

    def read(self, call_id="r0"):
        """The hook call the agent makes when the read returns, and nothing else."""
        return hook.run(_payload(self.repo, call_id), self.env, host_hint="claude")

    def captures(self):
        return capture.load(capture.session_dir(self.ctx.store, SID))

    def fold(self, call_id="r0"):
        transcript = write_window_transcript(self.run_dir, self.repo, call_id)
        return fold.fold_session(self.ctx, SID, str(transcript))

    def stock(self):
        stage = CodeMemory.load(self.ctx.repo.key, self.ctx.mech_dir)
        stage.workspace = str(self.repo)
        stage.host = "claude"
        return stage


class HarnessPath:
    """The benchmark's channel: one attested attempt, its store, and the stage's own fold."""

    def __init__(self, tmp_path, name="harness"):
        self.cell = Path(tmp_path) / name / "calculator_s0"
        self.tree = Path(tmp_path) / f"{name}-attempt"
        (self.tree / "src").mkdir(parents=True, exist_ok=True)
        (self.tree / FILE).write_text(MATH, encoding="utf-8")
        self.run_dir = Path(tmp_path) / "runs" / name
        self.stage = CodeMemoryStage(ARMS["code-memory-only"].cfg().code_memory, REPO, str(self.cell),
                                    fresh=True, agent="claude")
        self.task = {"instance_id": SID, "_index": 0, "repo": REPO}
        self.stage.run_kwargs(self.task)

    def attest(self, call_id="r0"):
        """What the harness's runner does BEFORE the attempt runs (ADR-0005)."""
        transcript = write_window_transcript(self.run_dir, self.tree, call_id)
        return self.stage.attest_attempt(attempt_id=SID, index=0, root=str(self.tree),
                                         transcript=str(transcript))

    def read(self, call_id="r0"):
        """What the relay does when the result returns: pin it, at that instant."""
        return self.stage.record_capture(_payload(self.tree, call_id))

    def captures(self):
        return capture.load(capture.session_dir(self.stage.store, SID))

    def fold(self):
        row = {"code_memory_after_tool_calls": 0, "code_memory_injected_chars": 0,
               "code_memory_workspace": str(self.tree)}
        srow = {"resolved": True, "instance": SID}
        paid, reason = self.stage.after_task(self.task, row, str(self.run_dir), srow)
        return paid, reason, srow

    def stock(self):
        stage = CodeMemory.load(workspace_id(REPO, str(self.cell)), str(self.cell))
        stage.workspace = str(self.tree)
        stage.host = "claude"
        return stage


def _without_origin(entry):
    """One stored entry, less the root each path names it by (see the module docstring)."""
    return {key: value for key, value in entry.items() if key != "origin"}


def _units(stage):
    """Every retained observation of a stock, by the ref a proposer is shown and may cite."""
    return {ref: unit for session in stage.digest.sessions for unit in session["units"]
            for ref in unit["refs"]}


def test_the_same_read_is_captured_to_the_same_entry(tmp_path):
    """Same event, same bytes: the two stores hold the same metadata and the same versions.

    The version is compared to the sha256 computed here, from the file as it stood, so the
    assertion is about the fact and not about one path agreeing with the other.
    """
    plugin = PluginPath(tmp_path)
    harness = HarnessPath(tmp_path)
    harness.attest()

    plugin.read()   # the hook call the agent makes when the result returns
    harness.read()

    (mine,) = plugin.captures().values()
    (theirs,) = harness.captures().values()
    source = (plugin.repo / FILE).read_bytes()
    assert mine["version"] == theirs["version"] == hashlib.sha256(source).hexdigest(), (
        "the attested version is the file's, at the instant the read returned")
    assert (mine["path"], mine["offset"], mine["lines"], mine["total_lines"]) == \
           (theirs["path"], theirs["offset"], theirs["lines"], theirs["total_lines"]) == \
           (FILE, WINDOW[0], WINDOW[1], len(MATH.split("\n"))), "the same window of the same file"
    assert mine["result"] == theirs["result"], "the same result text was pinned"
    assert mine["symbols"] == theirs["symbols"] != {}, (
        "a partial read is proved per declaration, and the same declaration sits in the window")
    assert list(mine["symbols"]) == [SYMBOL]
    (symbol,) = mine["symbols"].values()
    assert set(symbol) == {"path", "symbol", "language", "grammar_version",
                           "runtime_version", "sha256"} and symbol["symbol"] == SYMBOL
    assert symbol["sha256"] != mine["version"], (
        "a declaration's proof fingerprints its own tokens, never the whole file")
    assert _without_origin(mine) == _without_origin(theirs), (
        "the only field that differs is the root each path attests the read to")


def test_each_store_names_the_tree_its_read_really_happened_in(tmp_path):
    """The one structural difference, checked rather than waved through.

    The harness attests an attempt's root and names it on the observation; the plugin's session
    has one primary checkout, so its observation names none. Both must be the tree the read was
    made in, or a proof would be validated against code the model never saw.
    """
    plugin = PluginPath(tmp_path)
    harness = HarnessPath(tmp_path)
    harness.attest()
    plugin.read()
    harness.read()

    (mine,) = plugin.captures().values()
    (theirs,) = harness.captures().values()
    assert "origin" not in mine, (
        "a read in the session's own checkout needs no origin: it IS the primary root")
    assert theirs["origin"] == os.path.realpath(harness.tree)
    assert os.path.realpath(plugin.repo) == os.path.realpath(plugin.ctx.repo.root)


def test_both_folds_retain_the_same_observation_under_the_same_ref(tmp_path):
    """The retained observations and their references, which is what the criterion asks for.

    A ref is what the proposer is shown and what admission resolves a citation through
    (`Digest.evidence`), so two paths that retain different refs cite different code even when
    their claims agree.
    """
    plugin = PluginPath(tmp_path)
    harness = HarnessPath(tmp_path)
    harness.attest()
    plugin.read()
    harness.read()
    assert plugin.fold()["code_memory"]["optimizer_tokens"] == 0.0
    _paid, reason, srow = harness.fold()
    assert reason == "code_memory"

    mine, theirs = _units(plugin.stock()), _units(harness.stock())
    assert list(mine) == list(theirs) == [f"{SID}/0.0"], (
        "one read, one work sequence, one ref: the same reference on both sides")
    unit, other = mine[f"{SID}/0.0"], theirs[f"{SID}/0.0"]
    for key in ("path", "partial", "version", "observed", "symbols"):
        assert unit[key] == other[key], key
    assert unit["path"] == FILE and unit["partial"] is True
    assert unit["observed"]["reads"] == [{"offset": WINDOW[0], "lines": WINDOW[1]}]
    assert _without_origin(unit) == _without_origin(other), (
        "the retained observations agree on everything but the attested root")


def test_a_read_with_no_capture_is_retained_by_neither_path(tmp_path):
    """The negative control: the store is armed, nothing is pinned, and both folds keep nothing.

    This is what makes the comparisons above a claim. A partial read is not evidence on its own
    -- the transcript states a window, not a version -- so a path that "learned" here would be
    proving a file it never saw.
    """
    plugin = PluginPath(tmp_path)
    harness = HarnessPath(tmp_path)
    harness.attest()          # the store exists, as the plugin's does on any PostToolUse
    plugin.fold()
    harness.fold()

    assert plugin.captures() == {} and harness.captures() == {}
    assert _units(plugin.stock()) == _units(harness.stock()) == {}, (
        "no capture, no observation: neither path invents one from the transcript")
    # On the Claude Code shape neither path can name the absence: the recovery lane that
    # records `capture-missing` is Vibe's (`observation._recovered`), so an uncaptured window is
    # silent on both sides. The harness row states which silence it is, and which it is not.
    row = harness.stage.capture_row()
    assert (row["state"], row["observations"], row["digest"]["reads"]) == \
        ("no-eligible-read", 0, 0)
    assert any("no result of this task was weighed" in limit for limit in row["limits"])


def test_the_same_capture_answers_a_replayed_hook_once(tmp_path):
    """A hook replay must not store a second capture, or a resumed process would count it twice.

    The capture is bounded by the call it answers for (`_store_capture`), and both paths pass the
    same `tool_use_id`, so the rule is one rule and is checked on both.
    """
    plugin = PluginPath(tmp_path)
    harness = HarnessPath(tmp_path)
    harness.attest()
    plugin.read()
    plugin.read()
    harness.read()
    harness.read()

    assert len(plugin.captures()) == len(harness.captures()) == 1
