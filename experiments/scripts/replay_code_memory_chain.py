"""The Code Memory chain replayed offline, one entry at a time, with no model call (#196).

Order: read-time capture -> fold -> admission into the stock -> delivery after a mention. Every
rung has a name in the product already (`capture.refusals`, `observation._recovered`,
`distiller.rejected`, `stage.selection`); what this script adds is one report that follows them in
that order for a recorded series, and says per task where the chain stopped and why.

It extends the offline replay family rather than restating the chain: the hook is replayed by
`replay_readtime_captures.post_tool` on the attempt's archived tree, the retention pressure is
measured by `replay_vibe_digest._RetentionProbe`, the recorded proposer is
`replay_vibe_digest.RecordedProposer`, and the per-task ledger and the row are
`te_bench.code_memory_stage.CodeMemoryStage`'s own. What this module writes is the report.

Nothing here is a measurement of value: the proposer's answer is RECORDED, one reply per task, so
no model is called and no figure below says what a model would write. The trace it reads is one
recorded series -- the shape `replay_readtime_captures.py` and `replay_vibe_digest.py` already
read, one directory per attempt holding a `tree` and a native Vibe session.

Usage:
    python experiments/scripts/replay_code_memory_chain.py \
        --series CORPUS/results/<bench>/code-memory-only--development/calculator_s0 \
        --calls CORPUS/results/logs/optimizer_calls.jsonl --out /tmp/chain-196

Writes `report.json` under `--out` and commits nothing.
"""
import argparse
import json
import os
import sys
import tempfile
from collections import Counter

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
REPO = os.path.dirname(os.path.dirname(SCRIPTS))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from replay_readtime_captures import (_aliased, attempts, post_tool,   # noqa: E402
                                      unified_sessions)
from replay_vibe_digest import _RetentionProbe, RecordedProposer, recorded_replies  # noqa: E402
from tokeneconomizer.code_memory import capture as _capture           # noqa: E402
from tokeneconomizer.code_memory import mentions                      # noqa: E402
from tokeneconomizer.code_memory.digest import citable                # noqa: E402
from tokeneconomizer.code_memory.distiller import proof_dicts         # noqa: E402
from tokeneconomizer.config import CodeMemoryConfig                   # noqa: E402
from tokeneconomizer.trace import vibe as vibe_trace                  # noqa: E402

from te_bench.code_memory_stage import CodeMemoryStage, HarnessCall   # noqa: E402

# The series key the stage files its stock under. A replay has no row to read a repository from,
# so it is stated here -- and it never reaches the report, which names tasks and ties no figure to
# a repository the trace does not attest.
REPO_SLUG = "web-bench/replay"

# The rungs, in the order the chain visits them. A task's line names the last one that produced
# anything and the reason the next one produced nothing.
STAGES = ("read", "capture", "fold", "digest", "admission", "delivery")

# The unit each column counts, stated once for the whole report so no figure is read as another
# column's. Nothing here is summed across units.
COLUMNS = {
    "read.results": "one settled tool result the session recorded",
    "read.presented": "one settled tool result that put text in front of the model",
    "read.reader": "one settled tool result a host's own read reader answers for, whatever it "
                   "answered",
    "capture.captures": "one tool result whose window the read-time hook pinned",
    "capture.declarations": "one (path, symbol, version) a capture states",
    "fold.observations": "one code observation the fold built from this task's results",
    "fold.whole": "one observation one result already covered alone (a whole read included)",
    "fold.assembled": "one observation several results of one session assembled",
    "fold.fragments": "one window the additive lane weighed as a piece (`observation._recovered`)",
    "recovery.observations": "one observation the additive lane added to this task's fold",
    "recovery.assembled": "one observation the lane assembled from several windows of one version",
    "recovery.refused": "one tool result the lane refused, counted under its named reason",
    "digest.retained": "one digest unit (one declaration) the session's budget kept",
    "digest.dropped": "one consolidated observation the session's budget dropped",
    "admission.proposals": "one candidate the recorded reply submitted to admission",
    "admission.admitted": "one entry admission wrote into the stock",
    "admission.ticked": "one proposer call this task's fold made (0 or 1: the cadence is the "
                        "product's)",
    "delivery.injectable": "one injectable entry the stock held when this task's calls ran",
    "delivery.cards": "one Code Memory card delivered after a naming tool call",
}


def task_of(attempt):
    """The task an attempt directory belongs to, from the name the harness gave it.

    `<stamp>__<slot>__<agent>__<instance>__<arm>__s<seed>__<mode>`, which is how
    `replay_vibe_digest.task_dirs` and the harness's own run directories spell it.
    """
    parts = os.path.basename(os.path.normpath(attempt)).split("__")
    return parts[3] if len(parts) > 3 else os.path.basename(os.path.normpath(attempt))


def slot_of(attempt):
    """Where the attempt sits in the stream: the driver numbers it, so the order is the run's."""
    parts = os.path.basename(os.path.normpath(attempt)).split("__")
    try:
        return int(parts[1])
    except (IndexError, ValueError):
        return 0


def settled(session):
    """The session's settled tool results, oldest first: the ones the capture lane reads."""
    return [effect for effect in vibe_trace.tool_effects(session)
            if isinstance(effect.get("structured"), dict)]


def declarations_of_capture(captured):
    """What one task's read-time captures state, as the declarations the fold can cite.

    `captured` is `capture.load`'s answer -- one entry per call, with the window's range, the
    file's version at that instant and the proof over each declaration's own tokens. A read
    lane's entry (`_record_read`) says what it covered in `symbols`; a presented result's entry
    (`_record_presented`) says it in `declarations`. Both are read here, and neither is guessed.
    """
    declared = []
    for call_id in sorted(captured):
        entry = captured[call_id]
        names = entry.get("declarations")
        if not isinstance(names, dict):
            names = {name: {"offset": entry.get("offset"), "lines": entry.get("lines")}
                     for name in (entry.get("symbols") or {})}
        for name in sorted(names):
            where = names[name] if isinstance(names[name], dict) else {}
            proof = (entry.get("symbols") or {}).get(name) or {}
            declared.append({"path": entry.get("path"), "symbol": name,
                             "offset": where.get("offset"), "lines": where.get("lines"),
                             "version": entry.get("version"), "proof": proof.get("sha256"),
                             "call": call_id})
    return declared


def captured_counts(declared):
    """How many distinct declarations these captures state.

    A window can state several declarations and the same declaration seen twice in one session is
    one, so the count is over `(path, symbol, version)` triples -- the same unit
    `replay_readtime_captures.series_measurement` counts in its `declarations` column.
    """
    return len({(item["path"], item["symbol"], item["version"]) for item in declared})


def chain(series, replies, workdir, alias=None, propose_every=1):
    """The whole series' chain, one task at a time, in the order the stream ran them.

    A series is folded ONCE, chronologically, exactly as `CodeMemoryStage` folds one: the stock is
    the series' own and persists between tasks, so the entry a task admits is what a LATER task's
    mention can be given. The proposer is the recorded reply of the task being folded, and the
    stage's own `optimizer_call` is never anything else -- there is no path from here to a model.
    """
    runner = RecordedProposer(replies)
    stage = CodeMemoryStage(CodeMemoryConfig(enabled=True, max_cards=4, max_tokens=300,
                                             propose_every=propose_every,
                                             # Novelty off (spec #274): this replay reproduces
                                             # the committed report, which was measured before
                                             # the novelty default existed. A replay WITH
                                             # novelty is a different measurement.
                                             novelty=False),
                            REPO_SLUG, workdir, fresh=True, runner=runner, agent="vibe")
    tasks, entries = [], {}
    for order, attempt in enumerate(sorted(_attempts(series), key=slot_of), 1):
        tasks.append(_task(stage, runner, attempt, order, workdir, alias, entries))
    followed = _followed(entries)
    # A tick the log cannot answer is not an answered tick. Which ones those are is on the row
    # (`proposer_failure`, the product's own last_propose_failure), and the product records it as
    # TEXT -- `f"{type(exc).__name__}: {exc}"` -- so the exception's name is parsed out of it.
    unanswered = sum(1 for task in tasks
                     if _failure_name(task.get("admission", {}).get("proposer_failure"))
                     == "LookupError")
    return {"tasks": judged(tasks, followed, propose_every), "entries": followed,
            "proposer": {"ticks": len(runner.prompts),
                         "answered_from_record": len(runner.prompts) - unanswered,
                         # There is no path from this module to a model: the only runner the
                         # stage is given is the recorded log, and a tick it cannot answer
                         # raises inside the product's own call (`proposer_failure`).
                         "paid_model_calls": 0}}


def _failure_name(text):
    """The exception NAME a proposer failure records, out of the text the product writes.

    `microskills.distiller` records a failed tick as `f"{type(exc).__name__}: {exc}"`
    (`last_propose_failure`, surfaced on the row as `proposer_failure`). There is no structured
    field for the exception -- the product reports it as text -- so the name is read from the
    text: everything before the first colon, unqualified if it is dotted. Anything else (an empty
    row, a message with no name) yields "" and is counted as answered, because a failure this
    cannot recognise is not evidence that a reply was missing.
    """
    head = str(text or "").split(":", 1)[0].strip()
    return head.rsplit(".", 1)[-1] if head else ""


def _attempts(series):
    """Every attempt of every recorded series given, in path order."""
    return [attempt for path in ([series] if isinstance(series, str) else series)
            for attempt in attempts(path)]


def _task(stage, runner, attempt, order, workdir, alias, entries):
    """One task, rung by rung: the results, the captures, the fold, admission and delivery."""
    task = task_of(attempt)
    tree = os.path.join(attempt, "tree")
    sessions = unified_sessions(attempt)
    if len(sessions) != 1:
        raise SystemExit(f"{attempt}: {len(sessions)} native sessions recorded, "
                         "and this replay reads one conversation per task")
    session = sessions[0]
    sid = os.path.basename(session)
    attempt_id = f"{task}#attempt1"
    line = {"task": task, "order": order, "attempt": os.path.basename(os.path.normpath(attempt)),
            "attempt_id": attempt_id, "capture": {}, "delivery": {},
            # Seeded, so a column the task has no figure for is still stated as 0 and never
            # goes missing from the line: absence of a key reads as "not measured".
            "read": Counter(results=0, presented=0, reader=0)}

    hook = stage.run_kwargs({"instance_id": task, "repo": REPO_SLUG})["code_memory_after_tool"]
    hook.attests_attempts()
    hook.attest_attempt(attempt_id=attempt_id, index=1, root=tree, transcript=session)
    effects = settled(session)
    line["read"]["results"] = len(effects)
    # What a mention COULD have been given when this task's calls ran: an empty stock is not the
    # same fact as a stock nothing named, and only this figure tells them apart.
    line["delivery"]["injectable"] = sum(1 for fact in stage.code_memory.facts.values()
                                         if fact.injectable())
    blocks = []
    for effect in effects:
        # The hook, then the gate: the order a session runs them in, so a capture is pinned at
        # the instant its result returned and the delivery reads the stock as it stood.
        hook.record_capture(post_tool(dict(effect, input=_aliased(effect.get("input"), alias,
                                                                 tree)), sid))
        shown = _capture.presented_text(effect.get("structured"))
        if shown is not None:
            line["read"]["presented"] += 1
        if _capture.read_shape(effect.get("structured")):
            # A window names its file and shows its text, so the host's read reader answers for
            # it however it answers -- and it is evidence only through a capture.
            line["read"]["reader"] += 1
        given = len(stage._given)
        text = hook(effect.get("name"), effect.get("input") or "", shown or "",
                    workspace=tree, ok=effect.get("status") == "completed")
        block = {"tool": effect.get("name"), "delivered": []}
        if text:
            # What the gate was given, and by whom: the cards this call added to the
            # conversation, and the mentions the SAME seam (`mentions.named_files`) answers with
            # on this same call. Read AFTER the gate, on a stock the gate did not change.
            call = HarnessCall(effect.get("name"), effect.get("input") or {}, shown or "",
                               effect.get("status") == "completed")
            named = mentions.named_files(call, call.payload, stage.code_memory.nameable(),
                                         cwd=tree, root=tree)
            block["mentions"] = [{"signal": signal, "path": path, "strength": strength,
                                  "kind": kind} for signal, path, strength, kind in named]
            block["delivered"] = [identity(stage.code_memory.facts[fid])
                                  for fid in stage._given[given:]]
        blocks.append(block)
    return _close(stage, runner, line, blocks, session, tree, attempt_id, workdir, entries)


def _close(stage, runner, line, blocks, session, tree, attempt_id, workdir, entries):
    """The rest of one task's rungs, once its calls have returned.

    The capture store is read HERE, before the fold: `CodeMemoryStage` discards an attempt's
    captures once its fold has taken what it can, which is right for the product and impossible
    to report afterwards. What is read is the hook's own record -- which calls it captured, and
    the named reason each result that proved nothing was kept as -- never a second capture.
    """
    directory = _capture.session_dir(stage.store, attempt_id)
    captured, refused = _capture.load(directory), _capture.refusals(directory)
    declared = declarations_of_capture(captured)
    line["capture"].update({"captures": len(captured), "declarations": declared,
                            "declaration_count": captured_counts(declared),
                            "refused": dict(sorted(Counter(refused.values()).items()))})
    for block in blocks:
        for item in block["delivered"]:
            entries.setdefault(_key(item), {"entry": item, "admitted_in": line["task"],
                                            "delivered_in": []})["delivered_in"].append(
                {"task": line["task"], "tool": block.get("tool"),
                 "mentions": block.get("mentions") or []})
    line["delivery"].update(
        {"calls": sum(1 for block in blocks if block["delivered"]),
         "delivered": [item for block in blocks for item in block["delivered"]],
         "calls_naming": [block for block in blocks if block.get("mentions")]})
    return _fold(stage, runner, line, session, attempt_id, workdir, entries)


def _fold(stage, runner, line, session, attempt_id, workdir, entries):
    """The fold, admission into the stock, and the ledger the harness's own row states."""
    task = line["task"]
    # The Claude-shaped trace the fold's native window reads, converted by the harness's own
    # converter from the recording the CLI wrote (never reconstructed by hand).
    task_dir = os.path.join(workdir, f"task{line['order']:03d}")
    os.makedirs(task_dir, exist_ok=True)
    vibe_trace.to_claude(session, os.path.join(task_dir, "transcript.jsonl"))
    before = {fid: fact.spec.get("rev", 1) for fid, fact in stage.code_memory.facts.items()}
    srow = {}
    runner.task = task
    asked = len(runner.prompts)
    try:
        with _RetentionProbe() as probe:
            stage.after_task({"instance_id": task, "repo": REPO_SLUG}, {}, task_dir, srow)
    except RuntimeError as exc:
        # A task the stage refuses to learn from is a FINDING, not a crash: the series' stock is
        # left exactly as it was and the line says which rung refused it. Every column after it
        # is stated as None -- the fold was never reached, so no observation was built, dropped or
        # retained, and a 0 would read as a fold that found nothing.
        line["fold"] = {"unit": "observations", "error": str(exc), "observations": None,
                        "whole": None, "assembled": None, "fragments": None,
                        "assembled_declarations": None}
        line["recovery"] = None
        line["digest"] = {"unit": "digest units", "retained": None, "dropped": None,
                          "citable": None}
        line["admission"] = {"unit": "proposals", "refused_to_fold": str(exc), "admitted": None,
                             "proposals": None, "refusals": {}, "ticked": None}
        line["delivery"]["cards"] = None
        return line
    after = {fid: fact.spec.get("rev", 1) for fid, fact in stage.code_memory.facts.items()}
    admitted = [fid for fid, rev in after.items() if fid not in before or rev > before[fid]]
    row = srow.get("code_memory") or stage.row()
    line.update(_digest_line(stage, probe, attempt_id))
    # The additive lane's own record, as the harness row now carries it (#196): how many
    # observations it added, how many one window covered alone and how many several covered
    # between them, how many windows it weighed as pieces, and what it refused by name. The
    # digest's `assembled` above is a second record of the same assembly, taken from the units
    # the session's budget read; the two are printed apart so neither is read as the other.
    line["recovery"] = _lane_record(row.get("recovered"))
    line["fold"]["fragments"] = line["recovery"]["fragments"] if line["recovery"] else None
    ledger = row["ledger"]["per_task"]
    line["admission"] = {"unit": "proposals", "proposals": ledger["proposals"],
                         "admitted": ledger["admitted"],
                         "refusals": dict(sorted((ledger["refusals"] or {}).items())),
                         # Whether the proposer was ASKED at all: the ledger's own shape cannot
                         # tell "proposed nothing" from "never asked", and the two mean opposite
                         # things to a maintainer reading a short series.
                         "ticked": len(runner.prompts) > asked,
                         "stock": row["facts"], "injectable": row["injectable"]}
    if row.get("proposer_failure"):
        # A tick whose recorded answer is missing is a proposer failure on the row, never a cycle
        # that proposed nothing (issue #170): the reason names it and nothing was admitted.
        line["admission"]["proposer_failure"] = row["proposer_failure"]
    if row.get("skipped"):
        line["admission"]["skipped"] = row["skipped"]
    if row.get("invalid"):
        line["admission"]["invalid"] = row["invalid"]
    for fid in admitted:
        fact = stage.code_memory.facts[fid]
        entries.setdefault(_key(identity(fact)),
                           {"entry": identity(fact), "admitted_in": task,
                            "delivered_in": []})
    line["delivery"]["cards"] = ledger["cards"]
    line["delivery"]["injected_tokens"] = ledger["injected_tokens"]
    line["delivery"]["proposer_tokens"] = ledger["proposer_tokens"]
    return line


def _digest_line(stage, probe, attempt_id):
    """What the digest retained from this task's session, out of what the fold built.

    `probe.consolidated` is what `session_unit` handed to `_retain` (the #95 replay's own
    measurement seam): the observations BEFORE the session's budget dropped what did not fit, so
    a dropped observation is counted rather than invisible. An observation several results
    assembled is the one whose `observed.reads` lists more than one range -- the digest's own
    record of the assembly, taken from the capture's stored windows and from nothing else.
    """
    built = list(probe.consolidated[-1]) if probe.consolidated else []
    session = next((s for s in stage.code_memory.digest.sessions
                    if s.get("session") == attempt_id), {})
    kept = list(session.get("units") or ())
    assembled = [unit for unit in built if len(_reads_of(unit)) > 1]
    return {"fold": {"unit": "observations", "observations": len(built) if probe.consolidated
                     else None,
                     "whole": sum(1 for unit in built if len(_reads_of(unit)) < 2),
                     "assembled": len(assembled),
                     "assembled_declarations": [_assembled(unit) for unit in assembled]},
            "digest": {"unit": "digest units", "retained": len(kept),
                       "dropped": (len(built) - len(kept)) if probe.consolidated else None,
                       "citable": sum(1 for unit in kept if citable(unit))}}


def _lane_record(record):
    """The additive lane's record as the row carries it, or None when it carries none.

    The five keys are the product's own, summed over the task's attempts by the stage, and nothing
    here recomputes them: `observation._recovered` weighs the windows and names each refusal, and
    the row is where the harness keeps its answer. A row without the key is not a lane that found
    nothing -- `_recovered` returns no record at all when no settled result was a candidate for it
    -- so the report says which, instead of printing a 0 (`None`, and the reason beside it).
    """
    if not isinstance(record, dict) or not record:
        return None
    return {"observations": record.get("observations"), "whole": record.get("whole"),
            "assembled": record.get("assembled"), "fragments": record.get("fragments"),
            "refused": dict(sorted((record.get("refused") or {}).items()))}


def _reads_of(unit):
    """The ranges one observation was assembled from, or none for a whole-file read."""
    observed = unit.get("observed") if isinstance(unit, dict) else None
    return list((observed or {}).get("reads") or ())


def _assembled(unit):
    """One assembled observation as the line states it: what it is, and the ranges it came from."""
    return {"path": unit.get("path"), "symbols": sorted(unit.get("symbols") or {}),
            "refs": list(unit.get("refs") or ()), "reads": _reads_of(unit)}


def identity(fact):
    """What an entry IS, without the id admission minted for it.

    The stock's own id is a `uuid4` minted at admission, so it differs between two replays of one
    trace and could never be a reproducible identity. What identifies an entry across the chain
    is what the product itself judges a duplicate by: its claim, the injection it delivers, and
    the contracts its proofs stand on (`distiller.description`/`proof_set`).
    """
    contracts = sorted(({"path": proof.get("path"), "symbol": proof.get("symbol"),
                         "version": proof.get("sha256")}
                        for proof in proof_dicts(fact.spec)),
                       key=lambda item: (item["path"] or "", item["symbol"] or ""))
    return {"claim": fact.claim, "injection": fact.injection, "contract": contracts}


def _key(item):
    return (item["claim"], item["injection"],
            tuple(sorted((one["path"] or "", one["symbol"] or "", one["version"] or "")
                         for one in item["contract"])))


def _followed(entries):
    """Every entry the trace followed, in a stable order: by what it is, never by its id.

    The stock's id is minted per run, so a report ordered by it would not reproduce; the order
    here is the entry's own claim and contracts, which is what the entry is.
    """
    return [entries[key] for key in sorted(entries)]


# The four losses the ticket asks to tell apart, in the chain's own order -- plus the rungs that
# follow, so a verdict is always one name and never a bare zero. Each is a different fact, and a
# maintainer reading the next paid series has to be able to tell them apart:
CASES = ("no-eligible-read", "capture-absent-or-lost", "capture-refused",
         "observation-dropped-from-digest")
VERDICTS = CASES + ("fold-empty", "observation-not-citable", "no-proposer-tick",
                    "admission-refused", "admitted", "admitted-not-delivered", "delivered",
                    "refused-to-fold")

# The names a line can carry, stated with the report so a reader of another series does not have to
# read this module to know what `case`, `verdict` and `stopped_at` are allowed to say.
VOCABULARY = {"stages": list(STAGES), "cases": list(CASES), "verdicts": list(VERDICTS)}


def judged(tasks, entries, propose_every):
    """Give every task one verdict: where its chain got to, and why it went no further.

    The four cases are decided in the order the chain visits them, from the columns alone; the
    later names say which rung followed. `reason` is only ever something the traces establish -- a
    refusal string the product recorded, the row's own proposer failure, or a count that is zero
    -- and `stopped_at` is the rung that produced nothing. A task that admitted an entry whose
    delivery a LATER task performed did not stop: its chain continued, and `entries` says where.

    A task the traces cannot decide gets `None` in the column and a sentence in `not_established`,
    never a zero standing in for "we did not measure".
    """
    delivered_later = {}
    for item in entries:
        for where in item["delivered_in"]:
            if where["task"] != item["admitted_in"]:
                delivered_later.setdefault(item["admitted_in"], []).append(
                    item["entry"]["claim"])
    for line in tasks:
        line.update(_verdict(line, delivered_later.get(line["task"]), propose_every))
        line["not_established"] = _not_established(line)
    return tasks


def _reached(line):
    """The last rung that produced anything, and the one after it: the chain's position, once.

    The rungs are visited in ONE order (`STAGES`), so walking it lives here and nowhere else:
    `_verdict` asks for the position and `_why` asks for the rung that follows it, and neither
    re-states the walk a second time. The rung after the last one is None -- the chain completed.
    """
    produced = {"read": line["read"].get("results"),
                "capture": line["capture"].get("declaration_count"),
                "fold": line["fold"].get("observations"),
                "digest": line["digest"].get("retained"),
                "admission": line["admission"].get("admitted"),
                "delivery": line["delivery"].get("cards")}
    reached = None
    for rung in STAGES:
        if produced.get(rung):
            reached = rung
    if reached is None:
        return None, STAGES[0]
    following = STAGES[STAGES.index(reached) + 1:]
    return reached, (following[0] if following else None)


def _verdict(line, delivered_here, propose_every):
    """This task's two answers: the case its own evidence fell into, and where its chain ended.

    They are separate facts and the report states both, because a task can lose its own evidence
    AND still be given a card an earlier task earned -- masking either behind the other would
    hide exactly what a maintainer is reading for. `case` is one of the four pre-admission cases
    the ticket asks to tell apart, or None when this task's own evidence got past the digest.
    `verdict` is the end state in one word, `stopped_at` the rung that produced nothing (None
    when the chain completed, or continued into a later task), and `reason` why it produced
    nothing -- only ever something the traces establish.

    `reason_source` names WHOSE string `reason` is, because the column carries three kinds and a
    reader must not read one as another: `product` (a refusal `capture`/`observation`/`admission`
    recorded, or the row's own `proposer_failure`), `harness` (the benchmark stage's own sentence
    on the row: `skipped`, `invalid`, or why the fold refused the task), and `report` (a sentence
    THIS script writes, out of the columns). Without it "one of the product's own strings" would
    be a claim the column does not keep.
    """
    read, captured = line["read"], line["capture"]
    fold, digest = line["fold"], line["digest"]
    admission, delivery = line["admission"], line["delivery"]
    reached, following = _reached(line)
    if fold.get("error"):
        # The fold ran and refused: the position is DERIVED like every other one, because a task
        # whose capture held reached further than one whose session recorded nothing at all.
        return {"case": None, "verdict": "refused-to-fold", "stage_reached": reached,
                "stopped_at": "fold", "reason": fold["error"], "reason_source": "harness"}
    stopped, reason, source = None, None, None
    if reached == "delivery" or (reached == "admission" and delivered_here):
        reason = None
    else:
        stopped = following
        reason, source = _why(line, following, propose_every)
    case = _case(line)
    if reached == "delivery":
        verdict = "delivered"
    elif reached == "admission":
        verdict = "admitted" if delivered_here else "admitted-not-delivered"
    elif case:
        verdict = case
    elif reached == "digest" and admission.get("ticked") is False:
        # The evidence reached the digest and the proposer was never asked: nothing could have
        # been admitted, whether the capture had held or not.
        verdict = "no-proposer-tick"
    else:
        verdict = "admission-refused"
    return {"case": case, "verdict": verdict, "stage_reached": reached,
            "stopped_at": stopped, "reason": reason, "reason_source": source}


def _case(line):
    """Which of the four pre-admission cases this task's own evidence fell into, or None.

    Decided in the order the chain visits the rungs, from the columns alone: nothing read,
    nothing captured and nothing refused is a capture that is absent; a named refusal is a
    refusal; an observation the session's budget dropped is the fourth. A task whose evidence got
    past all four has no case, and its losses -- if any -- are named after admission.
    """
    read, captured = line["read"], line["capture"]
    fold, digest = line["fold"], line["digest"]
    if _lost(line["admission"]):
        # The captures were read and then the store went missing before the fold: the evidence
        # existed and was lost, which is this case's own second name -- not a fold that found
        # nothing in evidence it had.
        return "capture-absent-or-lost"
    if not captured.get("declaration_count"):
        if captured.get("refused"):
            return "capture-refused"
        return "capture-absent-or-lost" if read.get("presented") else "no-eligible-read"
    if not fold.get("observations"):
        return "fold-empty"
    if digest.get("dropped"):
        return "observation-dropped-from-digest"
    if not digest.get("citable"):
        return "observation-not-citable"
    return None


def _why(line, following, propose_every):
    """Why the rung `following` produced nothing, and whose string says so.

    Returns `(reason, source)`, the source being `_verdict`'s `reason_source`: the product's own
    refusal, the benchmark stage's own sentence on the row, or a sentence this report writes out
    of the columns. A reader has to be able to tell those three apart -- a product refusal is a
    fact about the mechanism, a report sentence is a reading of the counters.
    """
    read, captured = line["read"], line["capture"]
    fold, digest = line["fold"], line["digest"]
    admission = line["admission"]
    if following == "read":
        return "the session recorded no settled tool result at all", "report"
    lost = _lost(admission)
    if lost:
        # Ahead of every per-rung sentence: the row states WHY no rung after the capture produced
        # anything, and a capture that was never taken and one that was taken and lost are
        # different failures -- only the first is about the hook.
        return lost, "harness"
    if following == "capture":
        if captured.get("refused"):
            return _named(captured["refused"]), "product"
        if read.get("presented"):
            reason = (f"{read['presented']} result(s) presented text and the capture store "
                      "answered for none of them: no capture and no named refusal")
            if read.get("reader"):
                reason += (f"; {read['reader']} of them name their file, so the host's own read "
                            "reader answers for it -- and a window is evidence only through a "
                            "capture taken when the read returned")
            return reason, "report"
        return "the session recorded no settled result that presented text", "report"
    if following == "fold":
        return (f"{captured.get('declaration_count')} declaration(s) captured and the fold "
                "built no observation from them"), "report"
    if following == "digest":
        return (f"{digest.get('dropped')} of {fold.get('observations')} consolidated "
                "observation(s) did not fit this session's budget"), "report"
    if following == "admission":
        if admission.get("ticked") is False:
            return (f"the fold made no proposer call: this task did not reach the cadence it "
                    f"replayed at ({propose_every})"), "report"
        if admission.get("proposer_failure"):
            return admission["proposer_failure"], "product"
        for key in ("skipped", "invalid"):
            if admission.get(key):
                return admission[key], "harness"
        if not digest.get("citable"):
            return ("the digest retained observations and no declaration any of them crossed "
                    "could be proved, so the proposer was shown none"), "report"
        named = _named(admission.get("refusals") or {})
        if named:
            return named, "product"
        reason = "the recorded reply proposed nothing that was admitted"
        if digest.get("dropped"):
            # A drop this task also suffered would otherwise be missing from the one sentence a
            # maintainer reads: admission refused, AND part of the evidence never reached it.
            reason += (f"; {digest['dropped']} of {fold.get('observations')} consolidated "
                       "observation(s) never reached it, the session's budget dropped them")
        return reason, "report"
    return "no later task of this series named it", "report"


def _named(reasons):
    """The named reasons one rung refused with, as one string: the reason itself when it is one."""
    return ", ".join(sorted(reasons))


def _lost(admission):
    """The row's own sentence when the wiring LOST the capture store before the fold, else "".

    `CodeMemoryStage.attest_attempt` creates the capture directory before the agent runs, so a
    store that is gone at fold time was lost -- deleted, redirected, unmounted -- rather than
    never written. The stage says which attempt's and where, on the row (`skipped`), and that
    sentence is the only place those two cases can be told apart: `_recovered` never sees either.
    """
    skipped = str(admission.get("skipped") or "")
    return skipped if skipped.startswith("capture-lost") else ""


def _not_established(line):
    """The columns THIS task's trace cannot decide, and what would decide them.

    A figure is `None` only when the trace does not carry the fact. Saying WHICH fact is missing
    is the difference between an honest N/A and a zero that reads as a measurement.
    """
    out = {}
    if line["fold"].get("observations") is None:
        skipped = str(line["admission"].get("skipped") or "")
        out["fold.observations"] = (
            f"no observation was built or dropped, and the row says why: {skipped}" if skipped
            else "the fold never reached a session of this task, so no observation was built "
                 "or dropped")
    if line["digest"].get("dropped") is None:
        out["digest.dropped"] = out.get("fold.observations", "no session was measured")
    if line["fold"].get("fragments") is None:
        out["fold.fragments"] = (
            "this task's row carries no recovery record: no settled result of its session was a "
            "candidate for the additive lane -- the host's own reader answered for it, or it "
            "presented no text -- or the lane raised, which the product reports by yielding no "
            "record at all rather than an empty one")
    return out



def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--series", action="append",
                        help="a recorded series of attempts to replay; repeatable")
    parser.add_argument("--calls", help="the run's optimizer_calls.jsonl: the recorded replies")
    parser.add_argument("--alias",
                        help="the checkout path a recorded session used, read as each attempt's "
                             "archived tree: only the call is rewritten, never the result's text")
    parser.add_argument("--propose-every", type=int, default=1,
                        help="the recorded cadence to replay at (default 1, so every task reaches "
                             "admission; the paid series runs at its own)")
    parser.add_argument("--out", help="where to write report.json (nothing is committed)")
    args = parser.parse_args(argv)
    if not args.series:
        parser.error("give --series, at least once")
    if not args.calls:
        parser.error("give --calls: this replay answers the proposer from the run's own log")
    replies = recorded_replies(args.calls)
    with tempfile.TemporaryDirectory(prefix="te-196-") as workdir:
        folded = chain(args.series, replies, os.path.join(workdir, "series"),
                       alias=args.alias, propose_every=args.propose_every)
    report = {"schema": "code-memory-chain/1",
              "series": [os.path.abspath(path) for path in args.series],
              "alias": args.alias, "propose_every": args.propose_every,
              "columns": COLUMNS, "vocabulary": VOCABULARY,
              "proposer": folded["proposer"],
              "tasks": [_jsonable(task) for task in folded["tasks"]],
              "entries": folded["entries"], "not_established": NOT_ESTABLISHED,
              "limits": LIMITS}
    if args.out:
        os.makedirs(args.out, exist_ok=True)
        with open(os.path.join(args.out, "report.json"), "w", encoding="utf-8") as stream:
            json.dump(report, stream, indent=1, sort_keys=True)
            stream.write("\n")
    print("\n".join(render(report)))
    return report


def render(report):
    """The report as a maintainer reads it: one line per task, and the unit of every column.

    A column the trace cannot decide prints `N/A` and its reason follows the table, never a 0:
    telling a lost rung from a rung that found nothing is the whole point of the document. The
    figures are the report's own, in the order the chain visits them, so a line reads left to
    right as that task's chain did.
    """
    lines = [f"series {', '.join(report['series'])} at cadence {report['propose_every']}, "
             f"{report['proposer']['paid_model_calls']} paid model call(s), "
             f"{report['proposer']['answered_from_record']} of "
             f"{report['proposer']['ticks']} tick(s) answered from the recorded log",
             f"chain {report['vocabulary']['stages'][0]} -> "
             + " -> ".join(report["vocabulary"]["stages"][1:]),
             "unit of each column:"]
    lines += [f"  {name:<22} {unit}" for name, unit in sorted(report["columns"].items())]
    head = ["task", "case", "verdict", "reached", "stopped", "read", "capt", "decl", "obs",
            "asm", "frag", "kept", "drop", "prop", "adm", "cards", "reason"]
    rows = []
    for line in report["tasks"]:
        rows.append([line["task"], line.get("case") or "-", line["verdict"],
                     line.get("stage_reached") or "-", line.get("stopped_at") or "-",
                     _figure(line["read"].get("results")),
                     _figure(line["capture"].get("captures")),
                     _figure(line["capture"].get("declaration_count")),
                     _figure(line["fold"].get("observations")),
                     _figure(line["fold"].get("assembled")),
                     _figure(line["fold"].get("fragments")),
                     _figure(line["digest"].get("retained")),
                     _figure(line["digest"].get("dropped")),
                     _figure(line["admission"].get("proposals")),
                     _figure(line["admission"].get("admitted")),
                     _figure(line["delivery"].get("cards")),
                     line.get("reason") or "-"])
    widths = [max(len(head[column]), *(len(row[column]) for row in rows))
              if rows else len(head[column]) for column in range(len(head))]
    lines.append("")
    lines.append(" ".join(cell.ljust(widths[column])
                          for column, cell in enumerate(head)).rstrip())
    for row in rows:
        lines.append(" ".join(cell.ljust(widths[column])
                              for column, cell in enumerate(row)).rstrip())
    for line in report["tasks"]:
        for column, why in sorted((line.get("not_established") or {}).items()):
            lines.append(f"N/A {line['task']} {column}: {why}")
    for line in report["tasks"]:
        # The lane's refusals, by the name the product gave them: what the fold never got to see
        # of a task's own code, which no count of observations can state on its own.
        refused = (line.get("recovery") or {}).get("refused") or {}
        if refused:
            lines.append(f"lane {line['task']}: what the additive lane refused, by name: "
                         + ", ".join(f"{reason} x{count}"
                                     for reason, count in sorted(refused.items())))
    lines.append("followed entries:")
    for entry in report["entries"]:
        where = ", ".join(f"{one['task']} on a {one['tool']} call"
                          for one in entry["delivered_in"]) or "never delivered"
        contract = ", ".join(f"{one['path']} {one['symbol'] or 'file'}"
                             f"@{one['version'] or '?'}"
                             for one in entry["entry"]["contract"])
        lines.append(f"  {entry['entry']['claim']!r} on {contract}: admitted in "
                     f"{entry['admitted_in']}, delivered in {where}")
    for column, why in sorted(report["not_established"].items()):
        lines.append(f"N/A {column}: {why}")
    lines += ["", report["limits"]]
    return lines


def _figure(value):
    """One column as the table prints it: the number, or N/A when the trace cannot decide it."""
    return "N/A" if value is None else str(value)


# The columns no trace can decide, because the fact lives somewhere the harness's row does not
# carry. Empty since #196's fix: `fold.fragments` was the one figure with no producer, and the
# stage now keeps the lane's record on its row. It stays a mapping so that a column which turns
# out to have no record has somewhere honest to go, rather than a 0 standing in for it.
NOT_ESTABLISHED = {}

# What this replay cannot establish, stated once and printed with every report.
LIMITS = (
    "This is not a measurement of value and not a paid series: the proposer's answer is the "
    "reply the run logged, one per task, so no model is called. The columns are the product's "
    "own records -- the capture store before the fold discards it, the digest's pre-retention "
    "units, the harness's per-task ledger -- and a column the trace cannot decide prints N/A "
    "with its reason rather than a 0. An entry is identified by its claim and its contracts: "
    "the stock's own id is a uuid4 minted at admission, so it is never printed and never "
    "ordered by. A task whose own evidence was lost can still have been given a card an earlier "
    "task earned, which is why `case` and `verdict` are separate columns."
)


def _jsonable(line):
    """One task's line as the document carries it: Counters become their own names, sorted."""
    out = {}
    for key, value in line.items():
        out[key] = dict(sorted(value.items())) if isinstance(value, Counter) else value
    return out


if __name__ == "__main__":
    main()
