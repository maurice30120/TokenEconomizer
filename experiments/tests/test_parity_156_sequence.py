"""#156 (b) and (c): one common sequence of finished conversations, and one resume across it.

The 11 December arbitration asks for a sequence of several FINISHED conversations -- one
conversation per task on the benchmark side -- with a cadence set **only in the test** (five),
several effective cycles and a later delivery, comparing triggers, proposer inputs,
admissions/refusals, contracts, proofs, state and delivered text, and checking that nothing is
learned or charged twice. Then it asks for a resume after an interruption at a relevant boundary:
no conversation replayed, no fold, proposal or accounting doubled, no state lost, compared on
observable results rather than internal formats.

Both are here, over the same twelve conversations and the same canned proposer answer, driven
through the seam each path really uses:

  * the plugin: `plugin.fold.fold_session` (what the SessionEnd hook spawns as a `te fold`) and
    `plugin.hook.run` for the call that follows each session;
  * the harness: `te_bench.facade.Economizer` over `bench_series.SeriesRunner`, the arm the
    benchmark runs (`code-memory-microskills`), which shares ONE proposer between Code Memory and
    the native Facts exactly as the plugin does.

Nothing here changes the product: the cadence is `LiveContext`'s own settings file on one side
and `InjectionConfig`/`CodeMemoryConfig` on the other, both written from `CADENCE` below, and the
two shipped numbers are asserted unchanged at the end of the first test.

What the comparison cannot make equal, and why it is not a gap:

  * `Repo:` in the proposer's prompt. The arm names a series `workspace_id(repo, cell)`; the
    plugin names a checkout `repo.key`. Two naming schemes for the same log -- the sequence test
    normalizes exactly that string.
  * the id of an admitted entry. Admission mints a fresh uuid4 (`distiller._admit_code_memory`), so
    the catalogue line of the SECOND cycle names a different id on each side while the claim is
    the same one. The test replaces every minted id by a placeholder and asserts the rest is
    byte-identical.
  * the absolute root each observation is proved against: the harness attests one tree per
    attempt (ADR-0005), the plugin one checkout per session. Both proofs are relative paths over
    a version, so they compare equal; each is also verified in its OWN tree.
  * the transport, and the resume structure. The plugin keeps `folded.json` because its fold is
    event-triggered (`pending_sessions` finds what ended unfolded); the arm's driver knows which
    task it is on, so its resume is `fresh=False` over the same cell. Both are asserted to reach
    the same observable result, which is the claim.
"""
import json
import os
from pathlib import Path

import pytest

from bench_series import MATH, write_task_transcript, SeriesRunner
from te_bench.arms import ARMS, PROPOSE_EVERY
from te_bench.facade import Economizer
from tokeneconomizer.config import InjectionConfig, CodeMemoryConfig
from tokeneconomizer.code_memory.proof import verify_proof
from tokeneconomizer.code_memory.stage import (CODE_MEMORY_HEADER, CodeMemory,
                                                workspace_id)
from tokeneconomizer.microskills import distiller
from tokeneconomizer.plugin import fold, hook, hosts, sidecall
from tokeneconomizer.plugin.config import write_config
from tokeneconomizer.plugin.context import LiveContext

LABEL = "calculator"        # one repository label on both sides, so no prompt differs by name
N = 12                      # twelve finished conversations: two effective cycles, 8 deliveries
CADENCE = 5                 # set HERE and only here: three would be the product's, and is not
SIDS = [f"calculator-{i}" for i in range(1, N + 1)]
REF = f"{SIDS[0]}/0.0"      # the first conversation's whole-file read, which both paths retain
CANDIDATE = {"id": "mul-scales", "claim": "mul multiplies two numbers",
             "injection": "mul() multiplies the two numbers it is given",
             "sources": [{"ref": REF, "symbol": "mul"}], "detector": {"kind": "proof"}}
REPLY = json.dumps({"extractors": [], "facts": [CANDIDATE]})
CODE_MEMORY_MARK = "Code Memory context -- at most 4 Code Memory candidates this cycle:\n"


@pytest.fixture(autouse=True)
def cadence_global():
    """Put the distiller's cadence back after a fold rewrites it (it is the product's).

    `code_memory.fold.fold_code_memory` sets `microskills.distiller.PROPOSE_EVERY` from the
    install's settings on every fold and leaves it there, which is the product's behaviour;
    without this the next test module would inherit a cadence of five where it expects its own.
    """
    saved = distiller.PROPOSE_EVERY
    yield
    distiller.PROPOSE_EVERY = saved


@pytest.fixture(autouse=True)
def proposer(monkeypatch):
    """The ONE paid call of a tick, canned where the plugin resolves its runner.

    `sidecall.runner_for` is the single function the fold builds its runner through, so patching
    it is what keeps this module offline: no agent CLI is looked up and no subprocess runs. It is
    autouse because a test that folded a fifth conversation without it would make a real call.
    """
    canned = Proposer()
    monkeypatch.setattr(sidecall, "runner_for", lambda *args, **kwargs: canned)
    return canned


class Proposer:
    """The one paid side call, canned: it answers the same reply and keeps what it was asked."""

    def __init__(self, reply=REPLY):
        self.reply, self.prompts = reply, []

    def __call__(self, prompt, model="agent"):
        self.prompts.append(prompt)
        return self.reply, 7.0


def _plugin_read(env, repo, sid):
    """One Claude Code `PostToolUse` for the read each conversation makes."""
    payload = {"session_id": sid, "cwd": str(repo), "hook_event_name": "PostToolUse",
               "tool_name": "Read", "tool_use_id": "r0",
               "tool_input": {"file_path": str(repo / "src" / "math.js")},
               "tool_response": {"content": MATH}, "transcript_path": ""}
    return hook.run(payload, env, host_hint="claude")


class PluginPath:
    """One plugin installation over one checkout, folding the same conversations the arm runs."""

    def __init__(self, tmp_path, name="plugin"):
        self.state = Path(tmp_path) / name
        write_config(str(self.state / "config.json"),
                     {"code_memory": True, "microskills": "distiller",
                      "microskills_propose_every": CADENCE, "toolprune": "off",
                      "loopguard": "off",
                      # Novelty off (spec #274): this test pins the PRE-novelty parity --
                      # a shared call on every effective cycle, the same prompt bytes on
                      # both paths. Under the novelty default the second cycle's identical
                      # reread correctly declines the shared call on BOTH paths, which is
                      # itself a parity result but not the one this test states.
                      "code_memory_novelty": "off"})
        self.repo = Path(tmp_path) / f"{name}-tree" / LABEL
        (self.repo / "src").mkdir(parents=True, exist_ok=True)
        (self.repo / "src" / "math.js").write_text(MATH, encoding="utf-8")
        self.env = {"TOKENECONOMIZER_HOME": str(self.state),
                    "PATH": os.environ.get("PATH", ""),
                    "GIT_CEILING_DIRECTORIES": str(tmp_path),
                    # The detached `te fold` runs inline, which is the only difference: the
                    # seam `fold.spawn_fold` uses is the same one the hook spawns.
                    "TE_FOLD_SYNC": "1"}
        self.records = []           # (session id, fold record) in the order they folded
        self.blocks = {}            # session id -> what its read was given

    @property
    def ctx(self):
        return LiveContext.build(hosts.detect({}, self.env, hint="claude"), str(self.repo),
                                 self.env)

    def transcript(self, sid):
        """The conversation this session ran, written where the fold expects to find it."""
        run_dir = Path(self.state) / "runs" / sid
        write_task_transcript(run_dir, self.repo)
        return run_dir / "transcript.jsonl"

    def read(self, sid):
        """The call the conversation makes AFTER the previous one folded."""
        answer = _plugin_read(self.env, self.repo, sid)
        self.blocks[sid] = (answer.get("hookSpecificOutput") or {}).get("additionalContext", "")
        return answer

    def ended(self, sid):
        """What the SessionEnd hook leaves behind: a recorded session, not yet folded."""
        path = self.transcript(sid)
        self.ctx.store.write(f"sessions/{sid}.json", {
            "session_id": sid, "host": "claude", "started": float(SIDS.index(sid)),
            "ended": float(SIDS.index(sid)), "transcript": str(path), "cwd": str(self.repo),
            "turns": [], "nudges": 0, "aborts": 0})

    def fold_now(self, sid):
        return self._note(sid, fold.fold_session(self.ctx, sid, str(self.transcript(sid))))

    def fold_session_again(self, sid):
        """A duplicated session end: the same call, on a session already folded."""
        return fold.fold_session(self.ctx, sid, str(self.transcript(sid)))

    def resume(self):
        """The next SessionStart: fold whatever ended and was never folded, as the product does.

        `pending_sessions` is the product's own list of them and `spawn_fold` the product's own
        call (`inline` here because the environment says `TE_FOLD_SYNC=1`), so a conversation
        whose fold was interrupted is neither lost nor replayed, and one already folded is not in
        the list at all. Returns the sessions this resume really folded, in order.
        """
        pending = fold.pending_sessions(self.ctx)
        produced = fold.spawn_fold(self.ctx, pending) or []
        for sid, record in zip(pending, produced):
            self._note(sid, record)
        return [sid for sid, record in zip(pending, produced) if record is not None]

    def _note(self, sid, record):
        if record is not None:
            self.records.append((sid, record))
        return record

    @property
    def ledger(self):
        return self.ctx.store.read_lines("ledger.jsonl")

    def ticks(self):
        """The conversations whose fold paid the proposer, and what it charged, in order."""
        return [(sid, record["injection"]["optimizer_tokens"],
                 record["code_memory"]["optimizer_tokens"])
                for sid, record in self.records
                if (record.get("injection") or {}).get("optimizer_tokens")]

    def counts(self):
        """The shared proposer's per-kind counts, one per tick, in order."""
        return [record["injection"]["shared_proposals"] for _sid, record in self.records
                if (record.get("injection") or {}).get("shared_proposals")]

    def stock(self):
        stage = CodeMemory.load(self.ctx.repo.key, self.ctx.mech_dir)
        stage.workspace = str(self.repo)
        stage.host = "claude"
        return stage

    def facts(self):
        return {fact.claim: {"proof": fact.spec["proof"],
                             "provenance": fact.spec["provenance"], "state": fact.state}
                for fact in self.stock().facts.values()}

    def refs(self):
        return sorted({ref for session in self.stock().digest.sessions
                       for unit in session["units"] for ref in unit["refs"]})


class ArmPath:
    """One benchmark arm over one cell: the same conversations, one task each."""

    def __init__(self, tmp_path, name="arm", arm="code-memory-microskills"):
        self.root = Path(tmp_path) / name
        self.arm = arm
        self.cell = self.root / f"{arm}_s0"
        self.runner = SeriesRunner(tmp_path, [REPLY])
        self.econ = None
        self.rows = []

    def start(self, fresh=True):
        config = ARMS[self.arm].cfg()
        # Novelty off (spec #274), matching the plugin path's config above: the parity this
        # test states is the pre-novelty one -- a shared call on every effective cycle.
        config.code_memory.novelty = False
        self.econ = Economizer(config, agent="claude", repo=LABEL,
                               results_root=str(self.cell), fresh=fresh, runner=self.runner)
        return self.econ

    def task(self, index):
        """One task: the conversation, the call after it, and the fold the driver runs."""
        sid = SIDS[index]
        task = {"instance_id": sid, "_index": index, "repo": LABEL}
        kwargs = self.econ.run_kwargs(task)
        run_dir = str(self.root / "runs" / sid)
        row, saved = self.runner.run_task(task, arm=self.arm, injected="", exclude_tools=[],
                                         run_dir_path=run_dir, **kwargs)
        srow = {"resolved": True, "instance": sid}
        paid, reason = self.econ.after_task(task, row, saved, srow)
        self.rows.append({"sid": sid, "paid": paid, "reason": reason, "srow": srow,
                          "blocks": self.runner.tasks[-1][3]})
        return self.rows[-1]

    def resume(self):
        """A new process over the same cell: the state is loaded, never rebuilt."""
        return self.start(fresh=False)

    def ticks(self):
        return [(row["sid"], row["paid"]) for row in self.rows if row["paid"]]

    def counts(self):
        return [(row["srow"].get("shared_proposer") or {}).get("counts") for row in self.rows
                if (row["srow"].get("shared_proposer") or {}).get("counts")]

    def blocks(self):
        return [blocks[0] if blocks else "" for blocks in (row["blocks"] for row in self.rows)]

    def stock(self):
        stage = CodeMemory.load(workspace_id(LABEL, str(self.cell)), str(self.cell))
        stage.workspace = str(self.runner.tasks[-1][1])
        stage.host = "claude"
        return stage

    def facts(self):
        return {fact.claim: {"proof": fact.spec["proof"],
                             "provenance": fact.spec["provenance"], "state": fact.state}
                for fact in self.stock().facts.values()}


def _both(tmp_path, name="run"):
    """One uninterrupted run of the twelve conversations on both paths."""
    plugin, arm = PluginPath(tmp_path / "p", name), ArmPath(tmp_path / "a", name)
    arm.start()
    for index, sid in enumerate(SIDS):
        plugin.read(sid)
        plugin.fold_now(sid)
        arm.task(index)
    return plugin, arm


def _observable(plugin, arm):
    """What both paths must agree on, as one comparable record: results, never storage."""
    return {"ticks": [sid for sid, _i, _k in plugin.ticks()],
            "arm_ticks": [sid for sid, _paid in arm.ticks()],
            "paid": [charged for _sid, charged, _k in plugin.ticks()],
            "arm_paid": [paid for _sid, paid in arm.ticks()],
            "counts": plugin.counts(), "arm_counts": arm.counts(),
            "facts": plugin.facts(), "arm_facts": arm.facts(),
            "refs": plugin.refs(),
            "delivered": [plugin.blocks[sid] for sid in SIDS], "arm_delivered": arm.blocks()}


def _code_memory_half(prompt):
    """The part of a shared proposer prompt this mechanism contributes."""
    assert CODE_MEMORY_MARK in prompt, "both paths run the product's one shared proposer"
    return prompt.split(CODE_MEMORY_MARK, 1)[1]


def _normalized(half, series, ids):
    """That half with the two by-construction identifiers replaced, and nothing else.

    `series` is how each path names its own state (a series key there, a checkout key here) and
    `ids` are the ids admission minted, which a catalogue line names and which no two admissions
    share.
    """
    out = half.replace(series, "<series>")
    for identifier in ids:
        out = out.replace(identifier, "<id>")
    assert out.count("<series>") == 1, "each prompt names its own series, exactly once"
    assert out.count("<id>") == sum(1 for identifier in ids if identifier in half)
    return out


def test_the_two_paths_reach_the_same_conversation_with_the_same_tick(tmp_path):
    """The trigger, on one common sequence: same conversations, no forced first cycle.

    The product's own rule is `now - last_propose >= cadence` with `last_propose` starting at
    -1 (`microskills.distiller`), so a cadence of five ticks on the FOURTH finished conversation
    and every fifth after that. That is asserted as the observed position, not imposed: a test
    that forced a cycle on the first conversation would measure nothing about either path.
    """
    plugin, arm = _both(tmp_path)

    assert [sid for sid, _i, _k in plugin.ticks()] == [sid for sid, _p in arm.ticks()]
    assert [sid for sid, _i, _k in plugin.ticks()] == [SIDS[3], SIDS[8]], (
        "two effective cycles, where a cadence of five puts them by the product's own rule")
    assert SIDS[0] not in [sid for sid, _i, _k in plugin.ticks()], "the first cycle is not forced"
    assert [charged for _sid, charged, _k in plugin.ticks()] == [7.0, 7.0]
    assert [paid for _sid, paid in arm.ticks()] == [7.0, 7.0]

    # The cadence was set HERE, and the two shipped numbers are what they were.
    assert (plugin.ctx.config.microskills_propose_every, arm.econ.config.injection.propose_every,
            arm.econ.config.code_memory.propose_every) == (5, 5, 5)
    assert (InjectionConfig().propose_every, CodeMemoryConfig().propose_every) == (5, 3), (
        "the benchmark's reference is five and the product's default is three")
    assert PROPOSE_EVERY == 5


def test_the_proposer_is_asked_what_the_same_observations_support(tmp_path, proposer):
    """The proposer's input: the same retained observations, under the same references.

    The Code Memory half of the shared prompt is the catalogue of the stock plus the digest view,
    and it is compared byte for byte once each path's own series name and the ids admission
    minted are replaced. Nothing else may differ: a different ref, a different version or a
    different retention would change this text.
    """
    plugin, arm = _both(tmp_path)
    assert len(proposer.prompts) == len(arm.runner.calls) == 2, (
        "two effective cycles on both paths, one shared call each")

    for index, (asked, other) in enumerate(zip(proposer.prompts, arm.runner.calls)):
        mine = _normalized(_code_memory_half(asked), plugin.ctx.repo.key,
                           sorted(plugin.stock().facts))
        theirs = _normalized(_code_memory_half(other), _series(arm), sorted(arm.stock().facts))
        assert mine == theirs, f"tick {index + 1}'s Code Memory context"

    first, second = (_code_memory_half(prompt) for prompt in (proposer.prompts[0],
                                                           proposer.prompts[1]))
    assert REF in first, "the first cycle is shown the observation it may cite"
    assert REF not in second and f"{SIDS[4]}/0.0" in second, (
        "by the second cycle the digest keeps its eight newest sessions, so conversation one is "
        "no longer shown -- which is exactly why the same candidate is refused `out-of-digest`")

    # The SECOND cycle sees the first cycle's stock, and only the minted id tells them apart.
    assert "Existing Code Memory" in second and CANDIDATE["claim"] in second


def _series(arm):
    """The key the arm files one series' state under -- its `Repo:` line."""
    return workspace_id(LABEL, str(arm.cell))


def test_both_paths_admit_the_same_contract_and_refuse_the_next_one_the_same_way(tmp_path):
    """Admissions, refusals, contracts and proofs: one fact, one refusal, the same reasons.

    Cycle two proposes the same candidate again. By then the digest retains only its eight newest
    sessions (`digest.SESSIONS`), so the ref the candidate cites is gone and admission refuses it
    `out-of-digest` on both sides -- a refusal the two paths must also agree on, not only an
    admission. No entry is learned twice: the stock holds one fact after twelve conversations.
    """
    plugin, arm = _both(tmp_path)

    assert plugin.facts() == arm.facts(), "same claim, same proof, same provenance, same state"
    ((claim, fact),) = plugin.facts().items()
    assert claim == CANDIDATE["claim"] and fact["state"] == "ACTIVE"
    assert fact["provenance"]["sources"] == [{"path": "src/math.js", "session": SIDS[0],
                                              "symbol": "mul"}]

    # The contracts verify in the tree each side read the code in, and only there.
    for proof in fact["proof"]:
        assert verify_proof(str(plugin.repo), proof)
        assert verify_proof(str(arm.runner.tasks[0][1]), proof)
        assert not verify_proof(str(plugin.state), proof), "a proof names one checkout's code"

    assert plugin.counts() == arm.counts()
    assert [count["code_memory"]["admitted"] for count in plugin.counts()] == [1, 0]
    assert [count["code_memory"]["rejected"] for count in plugin.counts()] == [
        {}, {"out-of-digest": 1}]
    assert [count["native"] for count in plugin.counts()] == [
        {"proposed": 0, "admitted": 0, "dropped_by_cap": 0}] * 2, (
        "the same one call carries both kinds, and neither kind proposed a native Fact here")


def test_the_state_both_paths_hold_is_the_same_eight_observations(tmp_path):
    """No lost state and no double learning: the digest, by the refs a citation resolves through.

    The digest keeps its eight newest sessions (`digest.SESSIONS`), which is why conversations one
    to four are no longer citable and five to twelve are -- the same eight refs on both sides, one
    unit per finished conversation and never two for one.
    """
    plugin, arm = _both(tmp_path)

    assert plugin.refs() == sorted(f"{sid}/0.0" for sid in SIDS[4:]), (
        "eight retained observations, one per finished conversation")
    assert arm.stock().digest.sessions and len(plugin.stock().digest.sessions) == len(
        arm.stock().digest.sessions) == 8
    assert [session["session"] for session in plugin.stock().digest.sessions] == [
        session["session"] for session in arm.stock().digest.sessions] == SIDS[4:]
    assert len(plugin.ledger) == len(arm.rows) == N, (
        "one fold record per finished conversation, on both sides")


def test_the_same_text_is_delivered_after_the_same_cycle(tmp_path):
    """Effective delivery: the four conversations before the cycle give nothing, then all eight do.

    The text is the product's own block (`code_memory.stage.CODE_MEMORY_HEADER` plus one card), and
    it is compared as a string: the transport differs (a `PostToolUse` answer there, the arm's
    `code_memory_after_tool` return here) and the text does not.
    """
    plugin, arm = _both(tmp_path)

    delivered = [plugin.blocks[sid] for sid in SIDS]
    assert delivered == arm.blocks()
    assert delivered[:4] == [""] * 4, "nothing was learned before the fourth conversation"
    assert len(set(delivered[4:])) == 1 and delivered[4], "the card, unchanged, eight times"
    assert CANDIDATE["injection"] in delivered[4]
    assert delivered[4].startswith(CODE_MEMORY_HEADER)
    assert len(delivered[4]) == 167, "the card the report quotes, on both paths"


def test_the_shared_tick_is_charged_once_and_the_code_memory_fold_charges_nothing(tmp_path):
    """The shared proposer's accounting: one call, one charge, in the fold that paid it.

    The plugin's fold charges the tick to the micro-skills row (`injection.optimizer_tokens`)
    and Code Memory's own row reports `0.0`; the arm charges it to the task's `optimizer_tokens`
    and its Code Memory stage reports `proposer_tokens == 0`. Fourteen tokens for two cycles, not
    twenty-eight, and never a free tick.
    """
    plugin, arm = _both(tmp_path)

    assert [(charged, code_memory) for _sid, charged, code_memory in plugin.ticks()] == [
        (7.0, 0.0), (7.0, 0.0)]
    assert sum(row["paid"] for row in arm.rows) == 14.0
    assert [row["srow"]["code_memory"]["proposer_tokens"] for row in arm.rows] == [0.0] * N
    assert [plugin.records[i][1]["overhead"]["optimizer_tokens"] for i in range(N)] == \
        [row["paid"] for row in arm.rows], (
            "the fold's own overhead row charges the tick once, on both sides")
    charged = [row["srow"]["shared_proposer"] for row in arm.rows if row["paid"]]
    assert [row["kind"] for row in charged] == ["shared", "shared"]
    assert [row["tokens"] for row in charged] == [7.0, 7.0]


def test_a_resume_after_an_interruption_reaches_the_same_observable_result(tmp_path):
    """Interruption between conversations eight and nine, and a resume: nothing twice, none lost.

    The boundary is the one that matters: cycle one has been paid, cycle two is due on the NEXT
    conversation. The arm resumes as a new process over the same cell (`fresh=False`); the plugin
    resumes as the next SessionStart folds what ended unfolded (`pending_sessions`). Both must
    reach the uninterrupted run's result, including the tick on conversation nine.
    """
    control_plugin, control_arm = _both(tmp_path / "control", "control")
    expected = _observable(control_plugin, control_arm)

    plugin = PluginPath(tmp_path / "p", "resumed")
    arm = ArmPath(tmp_path / "a", "resumed")
    arm.start()
    for index in range(8):
        plugin.read(SIDS[index])
        plugin.fold_now(SIDS[index])
        arm.task(index)
    # The interruption: conversation nine ended, and the process died before its fold ran.
    plugin.ended(SIDS[8])
    arm.resume()

    assert plugin.resume() == [SIDS[8]], "the pending conversation is folded, and only that one"
    plugin.read(SIDS[8])
    arm.task(8)
    for index in range(9, N):
        plugin.read(SIDS[index])
        plugin.fold_now(SIDS[index])
        arm.task(index)

    resumed = _observable(plugin, arm)
    assert resumed == expected, "a resume reaches the observable result of an unbroken stream"


def test_a_conversation_already_folded_is_never_folded_proposed_or_charged_twice(tmp_path,
                                                                                proposer):
    """The plugin's guard, and the arm's invariant, on the same finished conversation.

    `plugin.fold_locked` answers None for a session already in `folded.json`, and the resume finds
    nothing pending for it: a duplicated SessionEnd can neither re-fold nor re-propose. The arm
    keeps the same fact structurally -- one fold record per task, one charge per tick -- which is
    what a driver that knows its task boundary buys instead of a folded ledger.
    """
    plugin = PluginPath(tmp_path / "p", "twice")
    for sid in SIDS[:3]:                       # three folds: a cadence of five is not reached
        plugin.read(sid)
        plugin.fold_now(sid)
    assert len(proposer.prompts) == 0, "three conversations propose nothing at a cadence of five"

    # The fourth conversation ended, and the process died before its fold ran.
    plugin.ended(SIDS[3])
    assert plugin.resume() == [SIDS[3]], "the pending conversation is folded by the resume"
    assert len(proposer.prompts) == 1, "its fold is the fourth, and it reaches the tick"
    # The shared call is the micro-skills fold's, so Code Memory's own row stays at zero and the
    # charge lands on the fold that paid it -- once.
    charged = plugin.records[-1][1]["injection"]["optimizer_tokens"]
    folded = len(plugin.ledger)
    assert (charged, plugin.stock().opt_tokens, folded) == (7.0, 0.0, 4)

    # The duplicated SessionEnd: the session is in `folded.json`, so the fold answers None.
    assert plugin.fold_session_again(SIDS[3]) is None, "a session already folded folds once"
    assert plugin.resume() == [], "and the resume finds nothing pending for it"
    assert (plugin.records[-1][1]["injection"]["optimizer_tokens"], len(plugin.ledger),
            len(proposer.prompts)) == (charged, folded, 1), (
        "no second proposal, no second charge, no second record")

    # The arm's half of the same fact: twelve conversations, twelve folds, two charges.
    unit = PluginPath(tmp_path / "p2", "unit")
    arm = ArmPath(tmp_path / "a", "unit")
    arm.start()
    for index in range(N):
        unit.read(SIDS[index])
        unit.fold_now(SIDS[index])
        arm.task(index)
    assert len(unit.ledger) == len(arm.rows) == N
    assert sum(row["paid"] for row in arm.rows) == 14.0
    assert len([row for row in arm.rows if row["reason"] == "manual-distill"]) == N, (
        "every task folded, once, and nothing was skipped")
