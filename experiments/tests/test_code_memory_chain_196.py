"""The Code Memory chain replayed end to end, offline, on one recorded trace (#196).

Ticket #196 asks the question the paid series of #199 cannot answer cheaply: when a task learns
nothing, WHICH rung of the chain produced nothing? The order is fixed -- read-time capture, the
fold, admission into the stock, delivery after a mention -- and every rung already has a name in
the product (`capture.refusals`, `observation._recovered`, `distiller.rejected`,
`stage.selection`). What did not exist is a report that follows ONE entry along them and says,
per task, where the chain stopped and why.

The trace these tests build is the smallest one that reaches the end: tasks of one series, the
first printing a declaration (`sed -n '9,12p' source.py`) with the tree it ran in archived, a
later one naming that declaration in an ordinary call (`grep -n 'def beta' source.py`). The
proposer's answer is RECORDED, one reply per task, so no model is called anywhere: every figure
below is what the engine does with a capture and a reply, never what a model would write.

What these tests deliberately do not do: measure a saving, grade a task, or replay a corpus that
is not in git. The Vibe sessions are written by the shared `fixtures.unified_session` and the
trees are copies of one file, which is all the chain reads.
"""
import hashlib
import http.client
import json
import os
import re
import shutil
import socket
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import replay_code_memory_chain as replay  # noqa: E402
from fixtures import unified_session  # noqa: E402
from te_bench.code_memory_stage import CodeMemoryStage  # noqa: E402
from tokeneconomizer.config import CodeMemoryConfig  # noqa: E402
from tokeneconomizer.trace import vibe as vibe_trace  # noqa: E402

SOURCE = ("import os\n"
          "\n"
          "\n"
          "def alpha(value):\n"
          "    \"\"\"First.\"\"\"\n"
          "    return value + 1\n"
          "\n"
          "\n"
          "def beta(value):\n"
          "    \"\"\"Second, and the one this chain learns.\"\"\"\n"
          "    total = value * 2\n"
          "    return total\n")

# Lines 9-12 of `SOURCE`, which is what `sed -n '9,12p' source.py` prints.
BETA = ("def beta(value):\n"
        "    \"\"\"Second, and the one this chain learns.\"\"\"\n"
        "    total = value * 2\n"
        "    return total\n")

CLAIM = "beta doubles the number it is given"
INJECTION = "beta() doubles the number it is given"
VERSION = hashlib.sha256(SOURCE.encode("utf-8")).hexdigest()

# One task's session, as the chain reads it: the effects the CLI recorded, and the messages that
# returned them. A builder takes the call id and the tree the task ran in, so a `read` can name
# the file it opened.


def shell(command, stdout):
    """A settled shell result, and the tool message that returned it."""
    def build(call_id, tree):
        return ({"type": "effect", "toolCallId": call_id,
                 "detail": {"kind": "tool", "toolName": "file_system.bash",
                            "input": {"command": command}},
                 "state": {"status": "completed",
                           "output": {"type": "success", "content": [],
                                      "structured_content": {
                                          "command": command, "returncode": 0, "stderr": "",
                                          "stdout": stdout, "timed_out": False,
                                          "was_truncated": False}}}},
                {"role": "tool", "content": [{"type": "text", "text": ""}],
                 "tool_call_id": call_id, "outcome": "success"})
    return build


def window(offset, lines, name="source.py"):
    """A Vibe `read` that returned lines `offset+1..offset+lines` of `source.py`.

    It names the file and shows its text, so the host's own read reader answers for it -- and a
    window is evidence only through a capture taken when it returned. Nothing captures it here,
    which is the shape of a session recorded before that hook existed (the #166 case).
    """
    def build(call_id, tree):
        text = "\n".join(SOURCE.splitlines()[offset:offset + lines])
        data = {"path": str(tree / name), "content": text, "offset": offset,
                "lines_read": lines, "total_lines": len(SOURCE.splitlines()),
                "was_truncated": False, "next_offset": offset + lines,
                "file_size_bytes": len(SOURCE.encode("utf-8"))}
        return ({"type": "effect", "toolCallId": call_id,
                 "detail": {"kind": "tool", "toolName": "file_system.read",
                            "input": {"path": str(tree / name), "offset": offset,
                                      "limit": lines}},
                 "state": {"status": "completed",
                           "output": {"type": "success", "content": [],
                                      "structured_content": data}}},
                {"role": "tool", "content": [{"type": "text", "text": ""}],
                 "tool_call_id": call_id, "outcome": "success"})
    return build


def _session(attempt, tree, prompt, calls):
    """The Vibe session one task recorded: its prompt, and each call's effect and tool message."""
    sid = f"session-{os.path.basename(str(attempt))}"
    messages = [{"message": {"role": "user", "content": [{"type": "text", "text": prompt}]}}]
    effects = []
    for index, build in enumerate(calls):
        call_id = f"c{index}"
        effect, message = build(call_id, tree)
        messages.append({"message": {"role": "assistant", "content": [
            {"type": "tool_call", "id": call_id, "name": "tool",
             "arguments": {"value": effect["detail"].get("input") or {}}}]}})
        messages.append({"message": message})
        effects.append(effect)
    return unified_session(attempt / "vibe-home" / "logs" / "session" / "unified" / sid,
                           messages, effects=effects, sid=sid, cwd=str(tree))


def _attempt(series, stamp, slot, task, calls, name, source):
    """One task of a recorded series: the tree it ran in, and the session it wrote."""
    attempt = series / f"{stamp}__{slot:03d}__vibe__{task}__code-memory-only__s0"
    tree = attempt / "tree"
    tree.mkdir(parents=True)
    (tree / name).write_text(source, encoding="utf-8")
    _session(attempt, tree, f"task {task}", calls)
    return attempt


def recorded_series(tmp_path, calls_of=None, files=None):
    """The trace: tasks of one series, and the proposer's answers as the run logged them.

    `calls_of` maps a task id to the calls its session made, so one series can hold a task that
    read a window, one that read nothing and one that printed text no file holds -- which is what
    makes the four cases comparable at last. The default is the two-task trace: the first task
    reads the declaration with a shell result, the second names it in a grep.
    """
    files = files or {}
    calls_of = calls_of or {
        "calculator-1": [shell("sed -n '9,12p' source.py", BETA)],
        "calculator-2": [shell("grep -n 'def beta' source.py", "9:def beta(value):\n")],
    }
    series = tmp_path / "series" / "code-memory-only" / "calculator_s0"
    order = list(calls_of)
    for index, task in enumerate(order):
        name, source = files.get(task, ("source.py", SOURCE))
        _attempt(series, f"20261212T10{index:02d}00Z", index, task, calls_of[task],
                 name, source)
    replies = {order[0]: json.dumps({"extractors": [], "facts": [
        {"id": "beta-doubles", "claim": CLAIM, "injection": INJECTION,
         "sources": [{"ref": f"{order[0]}#attempt1/0.0", "symbol": "beta"}],
         "detector": {"kind": "proof"}}]})}
    for task in order[1:]:
        replies[task] = json.dumps({"extractors": [], "facts": []})
    calls = tmp_path / "logs" / "optimizer_calls.jsonl"
    calls.parent.mkdir(parents=True)
    with open(calls, "w", encoding="utf-8") as stream:
        for task, reply in replies.items():
            stream.write(json.dumps({"instance_id": task, "arm": "code-memory-only",
                                     "response": reply}) + "\n")
    return str(series), str(calls)


def replayed(tmp_path, calls_of=None, files=None, out="out"):
    """The report, from the script's own entry point."""
    series, calls = recorded_series(tmp_path, calls_of, files)
    return replay.main(["--series", series, "--calls", calls, "--out", str(tmp_path / out)])


def test_a_task_line_states_the_declaration_its_capture_attested(tmp_path):
    """The first rung, as the line must show it: the declaration the read-time capture proved,
    with the file's version at that instant and the proof over the declaration's own tokens.

    Nothing here is re-derived at fold time. The version is the sha256 of the bytes the file
    holds, which is what ties the declaration to the tree the task ran in.
    """
    report = replayed(tmp_path)
    assert [task["task"] for task in report["tasks"]] == ["calculator-1", "calculator-2"]
    first = report["tasks"][0]
    (declared,) = first["capture"]["declarations"]
    assert declared["path"] == "source.py"
    assert (declared["symbol"], declared["offset"], declared["lines"]) == ("beta", 9, 4)
    assert declared["version"] == VERSION
    assert re.fullmatch(r"[0-9a-f]{64}", declared["proof"])
    assert first["read"]["results"] == 1 and first["read"]["presented"] == 1


def wide_source():
    """A source whose two declarations cannot both fit one session's digest budget.

    `digest.BUDGET` is 16 000 characters of observations per session, and `_retain` stops at the
    first unit that would cross it. Each declaration here is a little under 10 000 characters, so
    the second is dropped -- the fourth case, built from the product's own budget rather than
    from a patched constant.
    """
    def body(number):
        return "".join(f"    step_{number}_{n} = value + {n}\n" for n in range(320))

    blocks = [("wide", body(1)), ("wider", body(2))]
    text = SOURCE
    firsts = {}
    for name, lines in blocks:
        firsts[name] = len(text.splitlines()) + 2
        text += f"\n\ndef {name}(value):\n    \"\"\"A wide declaration.\"\"\"\n" + lines
    return text, firsts, {name: f"def {name}(value):\n    \"\"\"A wide declaration.\"\"\"\n" + body
                          for name, body in ((blocks[0][0], blocks[0][1]),
                                             (blocks[1][0], blocks[1][1]))}


def test_one_entry_is_followed_from_admission_to_delivery_on_a_later_mention(tmp_path):
    """AC3: the entry's identity, from the admission that wrote it to the call that was given it.

    Task 1 prints `beta` and its reply proposes a Code Memory on that observation; task 2 makes an
    ordinary `grep` that names `beta`. The report follows the SAME entry across the two, states
    the contract it stands on, the task that admitted it, the later task that was given it, and
    the mention that earned the delivery. Its identity is the claim and the contract, never the
    `uuid4` admission minted -- which is what lets the same trace replay to the same document.
    """
    report = replayed(tmp_path)
    first, second = report["tasks"]
    (entry,) = report["entries"]
    assert entry["entry"]["claim"] == CLAIM
    assert entry["entry"]["injection"] == INJECTION
    (contract,) = entry["entry"]["contract"]
    assert (contract["path"], contract["symbol"]) == ("source.py", "beta")
    # The proof's own sha256: the contract the entry stands on, and never the id the stock gave it.
    assert re.fullmatch(r"[0-9a-f]{64}", contract["version"])
    assert "id" not in entry["entry"]
    assert entry["admitted_in"] == "calculator-1"
    assert [where["task"] for where in entry["delivered_in"]] == ["calculator-2"]
    assert second["order"] > first["order"]
    delivery = entry["delivered_in"][0]
    assert delivery["tool"] == "file_system.bash"
    # The mention is the gate's own answer, on the same call: the symbol named as a whole name,
    # stronger than the file it belongs to.
    assert {"signal": "beta", "path": "source.py", "strength": 3, "kind": "symbol"} in \
        delivery["mentions"]
    assert first["admission"]["admitted"] == 1 and second["delivery"]["cards"] == 1
    assert first["verdict"] == "admitted" and first["stopped_at"] is None
    assert second["verdict"] == "delivered" and second["stopped_at"] is None


def test_the_report_tells_the_four_cases_apart_and_states_each_columns_unit(tmp_path):
    """The distinction the ticket exists for: a task that read nothing eligible, one whose
    capture is absent, one whose capture was refused by name, and one whose observation the
    digest dropped -- four different losses a bare zero makes indistinguishable.

    Each is asserted on its own task of ONE series, because that is how a maintainer reads the
    report: the same columns, the same units, four different verdicts. The unit of each column is
    stated once, so `capture.declarations` (declarations), `fold.observations` (observations) and
    `digest.retained` (digest units) are never read as each other.
    """
    source, firsts, texts = wide_source()
    report = replayed(tmp_path, {
        "calculator-1": [shell("sed -n '9,12p' source.py", BETA)],
        "calculator-2": [shell("grep -n 'def beta' source.py", "9:def beta(value):\n")],
        "calculator-3": [],
        # `notes.py`, not `source.py`: a call naming the file the first task's entry covers is
        # given that card, and the case this task is here to show would be masked by a delivery
        # that worked. Reading another file keeps the two facts separate -- which is the whole
        # point of reporting `case` beside `verdict`.
        "calculator-4": [window(8, 4, name="notes.py")],
        "calculator-5": [shell("sed -n '1,2p' notes.py", "printed by another build\n")],
        # Another file, so this task's chain is the one being read: a call naming `source.py`
        # would be given the card the first task earned, and the drop would hide behind a
        # delivery that worked.
        "calculator-6": [shell(f"sed -n '{firsts['wide']},+321p' other.py", texts["wide"]),
                         shell(f"sed -n '{firsts['wider']},+321p' other.py", texts["wider"])],
    }, files={"calculator-4": ("notes.py", SOURCE),
              "calculator-5": ("notes.py", SOURCE),
              "calculator-6": ("other.py", source)})
    assert report["columns"]["capture.declarations"] == \
        "one (path, symbol, version) a capture states"
    assert report["columns"]["fold.observations"] == \
        "one code observation the fold built from this task's results"
    # The four cases the ticket names, in the chain's own order: a reader of another series does
    # not have to read the module to know what a line is allowed to say.
    assert report["vocabulary"]["cases"] == ["no-eligible-read", "capture-absent-or-lost",
                                             "capture-refused", "observation-dropped-from-digest"]
    assert report["columns"]["digest.retained"] == \
        "one digest unit (one declaration) the session's budget kept"
    lines = {task["task"]: task for task in report["tasks"]}
    assert lines["calculator-3"]["case"] == "no-eligible-read"
    assert lines["calculator-3"]["stopped_at"] == "read"
    assert lines["calculator-4"]["case"] == "capture-absent-or-lost"
    assert lines["calculator-4"]["stopped_at"] == "capture"
    # A window and a printed result are two ways to have shown code: the report says which, since
    # a window is evidence only through a capture and a printed result is evidence without one.
    assert (lines["calculator-4"]["read"]["reader"],
            lines["calculator-4"]["read"]["presented"]) == (1, 1)
    assert lines["calculator-5"]["read"]["reader"] == 0
    assert "read reader answers for" in lines["calculator-4"]["reason"]
    assert lines["calculator-5"]["case"] == "capture-refused"
    assert lines["calculator-5"]["reason"] == "text-not-in-file"
    # `reason` carries three kinds of string, and the line says whose each one is: a refusal the
    # PRODUCT recorded (`text-not-in-file`), the harness stage's own row sentence, or a sentence
    # this report writes out of the columns. A reader cannot tell them apart from the text alone.
    assert lines["calculator-5"]["reason_source"] == "product"
    assert lines["calculator-4"]["reason_source"] == "report"
    assert lines["calculator-3"]["reason_source"] == "report"
    # The lane's refusal is on the row by name, so the report publishes it by name rather than
    # leaving the reader to infer it from a zero (`fold.fragments` was N/A before this).
    assert lines["calculator-5"]["recovery"]["refused"] == {"text-not-in-file": 1}
    assert any(line.startswith("lane calculator-5:") and "text-not-in-file x1" in line
               for line in replay.render(report))
    # Two whole reads of two declarations: the lane weighed nothing as a piece.
    assert lines["calculator-6"]["recovery"] == {"observations": 2, "whole": 2, "assembled": 0,
                                                 "fragments": 0, "refused": {}}
    assert lines["calculator-6"]["fold"]["observations"] == 2
    assert lines["calculator-6"]["digest"]["retained"] == 1
    assert lines["calculator-6"]["case"] == "observation-dropped-from-digest"
    assert lines["calculator-6"]["stopped_at"] == "admission"
    # The one sentence a maintainer reads names both facts of that line: admission refused, and
    # the evidence the budget had already taken away before it.
    assert "1 of 2 consolidated observation(s) never reached it" in \
        lines["calculator-6"]["reason"]
    # The two facts a task can carry at once: the first task's own chain continued (its entry
    # was given to the second), and the second's own capture was refused while it delivered.
    assert lines["calculator-1"]["verdict"] == "admitted"
    assert lines["calculator-1"]["stopped_at"] is None
    assert lines["calculator-2"]["verdict"] == "delivered"
    assert lines["calculator-2"]["case"] == "capture-refused"


BETA_HEAD = ("def beta(value):\n"
             "    \"\"\"Second, and the one this chain learns.\"\"\"\n")

BETA_TAIL = ("    total = value * 2\n"
             "    return total")


def test_one_observation_assembled_from_two_results_of_one_session(tmp_path):
    """AC1's third clause: where the traces establish it, the line shows the observations a
    session's results were assembled into.

    Two shell results each printed part of `beta`; together they cover all of it, so the fold
    makes ONE observation from two fragments, and the digest's own record of that observation
    names the ranges it came from. This is not a diagnostic curiosity: it is the evidence the
    entry is admitted on and the later task is given, which the last two assertions state.
    """
    report = replayed(tmp_path, {
        "calculator-1": [shell("sed -n '9,10p' source.py", BETA_HEAD),
                         shell("sed -n '11,12p' source.py", BETA_TAIL)],
        "calculator-2": [shell("grep -n 'def beta' source.py", "9:def beta(value):\n")],
    })
    first = report["tasks"][0]
    assert (first["fold"]["observations"], first["fold"]["whole"],
            first["fold"]["assembled"]) == (1, 0, 1)
    # The lane weighed two windows as pieces and assembled the one declaration they cover; the
    # figure is the product's record through the harness row, not a second computation here.
    assert first["fold"]["fragments"] == 2
    assert first["recovery"] == {"observations": 1, "whole": 0, "assembled": 1,
                                 "fragments": 2, "refused": {}}
    (assembled,) = first["fold"]["assembled_declarations"]
    assert assembled["symbols"] == ["beta"]
    assert assembled["reads"] == [{"offset": 9, "lines": 2}, {"offset": 11, "lines": 2}]
    assert assembled["refs"] == ["calculator-1#attempt1/0.0"]
    assert first["admission"]["admitted"] == 1
    assert report["tasks"][1]["delivery"]["cards"] == 1


def test_a_capture_store_lost_before_the_fold_is_not_a_capture_never_taken(tmp_path, monkeypatch):
    """The fourth case's two shapes, on one series: absent, and lost.

    `CodeMemoryStage.attest_attempt` creates the capture directory before the agent runs, so at
    fold time a missing directory is a store the WIRING lost, not one the hook never wrote. The
    product cannot see the difference -- `_recovered` finds no captures either way -- but the
    harness stage can, and says so on the row (`skipped: capture-lost: attempt 1's captures are
    gone from ...`). The report keeps the case (the evidence existed and did not survive), and
    puts the difference in `reason`, whose `reason_source` is the harness, not the product.
    """
    series, calls = recorded_series(tmp_path, {
        # A window nobody captured: the absent shape.
        "calculator-1": [window(8, 4)],
        # A declaration the hook DID capture, whose store is deleted before the fold.
        "calculator-2": [shell("sed -n '9,12p' source.py", BETA)],
    })
    original = CodeMemoryStage.after_task

    def losing(self, task, row, run_dir_path, srow):
        """One task's capture store, deleted by the wiring before the fold reads it."""
        if task.get("instance_id") == "calculator-2":
            for attempt in self.attempts.attempts:
                if attempt.captures and os.path.isdir(attempt.captures):
                    shutil.rmtree(attempt.captures)
        return original(self, task, row, run_dir_path, srow)

    monkeypatch.setattr(CodeMemoryStage, "after_task", losing)
    report = replay.main(["--series", series, "--calls", calls, "--out", str(tmp_path / "out")])
    absent, lost = report["tasks"]
    # Read before the fold, so the captures are on the line even though they are gone: what was
    # lost is the fold's chance to use them, and the case is the same one -- named for both.
    assert (absent["case"], lost["case"]) == ("capture-absent-or-lost",
                                              "capture-absent-or-lost")
    assert lost["capture"]["declaration_count"] == 1
    assert lost["verdict"] == "capture-absent-or-lost" and lost["stopped_at"] == "fold"
    assert "no capture and no named refusal" in absent["reason"]
    assert lost["reason"].startswith("capture-lost: ")
    assert lost["reason_source"] == "harness" and absent["reason_source"] == "report"
    # The fold was reached and refused to learn from a store that was gone: the columns are N/A
    # with the row's own sentence beside them, never a 0 that reads as a fold finding nothing.
    assert lost["fold"]["observations"] is None
    assert "capture-lost" in lost["not_established"]["fold.observations"]
    # A series whose evidence was lost learns nothing: no entry follows it.
    assert report["entries"] == []


def test_a_refused_fold_says_which_rung_it_reached(tmp_path):
    """`stage_reached` is derived, not assumed: the refused-to-fold branch once said "read".

    A fold can refuse a task whose capture DID hold -- here the recording's own origin names
    another checkout (ADR-0008) -- and then the chain reaches the capture, not the read. The
    verdict is one word either way; the position has to be the trace's.
    """
    series, calls = recorded_series(tmp_path, {
        "calculator-1": [shell("sed -n '9,12p' source.py", BETA)],
        "calculator-2": [shell("grep -n 'def beta' source.py", "9:def beta(value):\n")],
    })
    session = os.path.join(series, sorted(os.listdir(series))[0], "vibe-home", "logs",
                           "session", "unified")
    (sid,) = os.listdir(session)
    meta = os.path.join(session, sid, "meta.json")
    with open(meta, encoding="utf-8") as stream:
        document = json.load(stream)
    document["origin_directory"] = os.path.join(str(tmp_path), "another-checkout")
    with open(meta, "w", encoding="utf-8") as stream:
        json.dump(document, stream)
    report = replay.main(["--series", series, "--calls", calls, "--out", str(tmp_path / "out")])
    refused = report["tasks"][0]
    assert refused["verdict"] == "refused-to-fold"
    assert refused["capture"]["declaration_count"] == 1
    assert refused["stage_reached"] == "capture", "the fold ran, and the capture before it held"
    assert refused["stopped_at"] == "fold"
    assert refused["reason"].startswith("calculator-1#attempt1: Vibe session origin")
    assert refused["reason_source"] == "harness"
    # The chain stopped at the fold whatever the task's evidence was; the position says how far
    # the evidence itself got, which is the fact a maintainer reads it for.
    assert refused["fold"]["observations"] is None


def test_the_harness_row_carries_the_lane_s_own_record(tmp_path):
    """#196 asks for "les observations assemblées": the record exists, and the harness dropped it.

    `observation.reads` always runs the recovery lane and writes its record into the `recovery`
    dict its caller passes; `CodeMemoryStage` passed none, so the record was produced and thrown
    away, and the report had to print `fold.fragments` as N/A. The stage now keeps it -- summed
    over the task's attempts, one attempt at a time -- on the row the harness writes, under the
    same `recovered` key the plugin's own fold uses for the same record.

    The trace is two shell results that each printed part of `beta`: the lane weighs two windows
    as pieces, assembles the one declaration they cover between them, and refuses nothing.
    """
    series, _calls = recorded_series(tmp_path, {
        "calculator-1": [shell("sed -n '9,10p' source.py", BETA_HEAD),
                         shell("sed -n '11,12p' source.py", BETA_TAIL)],
    })
    (attempt,) = replay.attempts(series)
    (session,) = replay.unified_sessions(attempt)
    tree = os.path.join(attempt, "tree")
    workdir = tmp_path / "work"
    workdir.mkdir()
    stage = CodeMemoryStage(CodeMemoryConfig(enabled=True, max_cards=4, max_tokens=300,
                                             propose_every=1,
                                             # spec #274: pin the pre-novelty behavior this
                                             # test states
                                             novelty=False),
                            replay.REPO_SLUG, str(workdir), fresh=True, agent="vibe",
                            runner=replay.RecordedProposer(
                                {"calculator-1": json.dumps({"extractors": [], "facts": []})}))
    hook = stage.run_kwargs({"instance_id": "calculator-1",
                             "repo": replay.REPO_SLUG})["code_memory_after_tool"]
    hook.attests_attempts()
    hook.attest_attempt(attempt_id="calculator-1#attempt1", index=1, root=tree,
                        transcript=session)
    for effect in replay.settled(session):
        hook.record_capture(replay.post_tool(dict(effect, input=effect.get("input")),
                                            os.path.basename(session)))
    run_dir = tmp_path / "run" / "task001"
    run_dir.mkdir(parents=True)
    vibe_trace.to_claude(session, str(run_dir / "transcript.jsonl"))
    srow = {}
    stage.after_task({"instance_id": "calculator-1", "repo": replay.REPO_SLUG}, {},
                     str(run_dir), srow)
    assert srow["code_memory"]["recovered"] == {"observations": 1, "whole": 0, "assembled": 1,
                                                "fragments": 2, "refused": {}}


def test_a_rung_the_traces_cannot_decide_is_marked_not_established(tmp_path):
    """AC2: what the trace cannot decide is N/A, never a zero -- and what it can, it states.

    Two N/A's, both per task. A recording whose session names a checkout it did not run in is
    refused by the fold, so no observation was ever built and no window was ever weighed; `None`
    with the reason beats a 0 that reads as a fold which found nothing. And where nothing in a
    session was a candidate for the additive lane, the row carries no recovery record at all --
    which is not the same fact as a lane that weighed windows and found none, so the report names
    the missing record instead of printing a zero. Nothing is N/A for the whole document any more:
    `fold.fragments` has a producer now (the harness row), so it is a column like any other.
    """
    series, calls = recorded_series(tmp_path, {
        "calculator-1": [shell("sed -n '9,12p' source.py", BETA)],
        "calculator-2": [shell("grep -n 'def beta' source.py", "9:def beta(value):\n")],
    })
    # Rewrite the second task's session so its recorded origin is not the tree it ran in: the
    # stage refuses to fold an attribution it cannot establish (ADR-0008).
    session = os.path.join(series, sorted(os.listdir(series))[1], "vibe-home", "logs",
                           "session", "unified")
    (sid,) = os.listdir(session)
    meta = os.path.join(session, sid, "meta.json")
    with open(meta, encoding="utf-8") as stream:
        document = json.load(stream)
    document["origin_directory"] = os.path.join(str(tmp_path), "another-checkout")
    with open(meta, "w", encoding="utf-8") as stream:
        json.dump(document, stream)
    report = replay.main(["--series", series, "--calls", calls,
                          "--out", str(tmp_path / "out")])
    first, second = report["tasks"]
    assert report["not_established"] == {}, "no column is N/A for the whole document"
    # The task that folded states the lane's own count; the task that did not has no record.
    assert first["recovery"] == {"observations": 1, "whole": 1, "assembled": 0, "fragments": 0,
                                 "refused": {}}
    assert first["fold"]["fragments"] == 0
    assert second["recovery"] is None and second["fold"]["fragments"] is None
    assert second["verdict"] == "refused-to-fold"
    assert second["stopped_at"] == "fold"
    assert "does not match" in second["reason"]
    assert second["fold"]["observations"] is None
    assert "fold.observations" in second["not_established"]
    assert "no recovery record" in second["not_established"]["fold.fragments"]
    rendered = replay.render(report)
    assert any(f"N/A {second['task']} fold.observations" in line for line in rendered)
    assert any(f"N/A {second['task']} fold.fragments" in line for line in rendered)


def _refuse_the_network(monkeypatch):
    """Make every way out of this process raise, so "no paid call" is checked and not asserted."""
    def refuse(*args, **kwargs):
        raise AssertionError("this path constructed a network client")

    for module, name in ((socket, "socket"), (socket, "create_connection"),
                         (http.client, "HTTPConnection"), (http.client, "HTTPSConnection"),
                         (urllib.request, "urlopen")):
        monkeypatch.setattr(module, name, refuse)


def test_the_replay_cannot_reach_a_model_even_when_it_tries_to(tmp_path, monkeypatch):
    """AC4's `paid_model_calls: 0` is a literal, so a test that only reads it can never fail.

    Here the process cannot open a socket at all, and the stage the replay builds is inspected:
    its proposer is the run's own log, and the report still says 0 calls, 2 ticks and 2 ticks
    answered from the record. A live client smuggled into the fold, or a tick that went to a
    provider, would either raise or leave a different runner on the stage.
    """
    series, calls = recorded_series(tmp_path)
    _refuse_the_network(monkeypatch)
    built = []
    original = replay.CodeMemoryStage.__init__

    def recording(self, *args, **kwargs):
        original(self, *args, **kwargs)
        built.append(self)

    monkeypatch.setattr(replay.CodeMemoryStage, "__init__", recording)
    report = replay.main(["--series", series, "--calls", calls, "--out", str(tmp_path / "out")])
    (stage,) = built
    assert isinstance(stage.code_memory.runner, replay.RecordedProposer)
    assert report["proposer"] == {"ticks": 2, "answered_from_record": 2, "paid_model_calls": 0}


def test_replaying_one_trace_twice_writes_the_same_bytes_with_no_model_call(tmp_path):
    """AC4: the report is a function of the trace, and nothing else -- no clock, no minted id, no
    model.

    The two runs write different output directories from the same trace, and the bytes are
    identical: an entry is identified by its claim and its contracts, never by the `uuid4` that
    admission minted for it, and no temporary path reaches the document. The proposer is the
    run's own log and nothing else, so `paid_model_calls` is 0 and every tick is answered from
    the record.
    """
    series, calls = recorded_series(tmp_path)
    first = replay.main(["--series", series, "--calls", calls, "--out", str(tmp_path / "a")])
    second = replay.main(["--series", series, "--calls", calls, "--out", str(tmp_path / "b")])
    assert (tmp_path / "a" / "report.json").read_bytes() == \
        (tmp_path / "b" / "report.json").read_bytes()
    assert first["tasks"] == second["tasks"]
    assert first["proposer"] == {"ticks": 2, "answered_from_record": 2, "paid_model_calls": 0}
    assert second["proposer"]["paid_model_calls"] == 0


def test_a_proposer_failure_is_read_by_its_exception_name_not_by_a_prefix():
    """The product reports a failed tick as TEXT, so the report parses the name out of it.

    `last_propose_failure` is `f"{type(exc).__name__}: {exc}"`: there is no structured field for
    the exception. A prefix test (`startswith("LookupError")`) would have counted a failure whose
    message merely began that way, and would have missed a qualified name -- the two things this
    asserts. A row with no failure, or a message with no name, is not evidence that a reply was
    missing, so it is not subtracted.
    """
    assert replay._failure_name("LookupError: no recorded proposer reply for 'calculator-1'") \
        == "LookupError"
    assert replay._failure_name("builtins.LookupError: gone") == "LookupError"
    assert replay._failure_name("TimeoutError") == "TimeoutError"
    assert replay._failure_name("LookupError-ish: not a name") == "LookupError-ish"
    assert replay._failure_name("") == "" and replay._failure_name(None) == ""


def test_a_tick_the_log_has_no_reply_for_fails_on_the_row_instead_of_calling_a_model(tmp_path):
    """The other half of AC4: there is no path from this replay to a paid call.

    The proposer is the run's own log, so a task whose reply the log lacks raises inside the
    product's tick -- which records it on the row (`proposer_failure`, the #170 fingerprint)
    rather than proposing nothing. The line then says admission refused and why, and the report
    still spent nothing.
    """
    series, calls = recorded_series(tmp_path)
    lines = [json.loads(line) for line in open(calls, encoding="utf-8") if line.strip()]
    with open(calls, "w", encoding="utf-8") as stream:
        stream.write(json.dumps(lines[0]) + "\n")
    report = replay.main(["--series", series, "--calls", calls,
                          "--out", str(tmp_path / "out")])
    second = report["tasks"][1]
    assert second["verdict"] == "delivered"      # it was given the first task's card
    assert second["admission"]["proposer_failure"].startswith("LookupError")
    assert report["proposer"]["paid_model_calls"] == 0
    assert report["proposer"]["answered_from_record"] == 1


def test_a_fold_that_made_no_tick_says_so_instead_of_claiming_a_refusal(tmp_path):
    """The cadence the paid series runs at, on a trace too short to reach it.

    The product ticks when `now - last_propose` reaches the cadence, and `last_propose` starts at
    -1: at cadence 3 a two-task trace ticks once, at cadence 4 it never does. On such a trace
    "nothing was admitted" would be a false reason -- the proposer was never asked -- so the line
    says the tick did not happen, and `delivery.injectable` says there was nothing to deliver.
    """
    series, calls = recorded_series(tmp_path)
    report = replay.main(["--series", series, "--calls", calls, "--propose-every", "4",
                          "--out", str(tmp_path / "out")])
    assert report["propose_every"] == 4
    assert report["proposer"] == {"ticks": 0, "answered_from_record": 0, "paid_model_calls": 0}
    first, second = report["tasks"]
    for line in report["tasks"]:
        assert line["admission"]["ticked"] is False
        assert line["delivery"]["injectable"] == 0 and line["delivery"]["cards"] == 0
    # The first task's evidence reached the digest and only the proposer was missing.
    assert first["verdict"] == "no-proposer-tick"
    assert first["stopped_at"] == "admission"
    assert "did not reach the cadence it replayed at (4)" in first["reason"]
    # The second task's own capture was refused, so ITS chain ended there: the missing tick is on
    # its line too, but it is not what stopped that task.
    assert second["case"] == "capture-refused" and second["stopped_at"] == "capture"
    # At the cadence the paid series actually runs the same trace DOES tick, once: the arithmetic
    # is the product's, not this script's.
    again = replay.main(["--series", series, "--calls", calls, "--propose-every", "3",
                         "--out", str(tmp_path / "third")])
    assert again["proposer"]["ticks"] == 1
