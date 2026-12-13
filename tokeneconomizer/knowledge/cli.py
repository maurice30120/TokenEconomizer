"""Knowledge's own commands: `te knowledge`, its `forget` / `unforget`, and `variants`.

The package owns what the three commands do; the native CLI keeps the registration, the
mechanisms lock and the exit codes, and hands in the repository's identity and the mechanisms'
state directory -- never the plugin's runtime objects, which this package never imports. The
native `te microskills` shows the Facts alone: Knowledge's entries are inspected and forgotten
here. `te status` keeps Knowledge's summary row (`status_row`), which an install without
Knowledge shows too, with `enabled` false.

An inspection reads a state Knowledge already has; it creates nothing, and it works with
Knowledge off, as `te status` does.
"""
import json
import os

from ..microskills.lifecycle import NO_RECORD
from .paths import stock_path
from .proof import available_languages
from .stage import Knowledge, proofs_of


def state_file(key, mechanism_dir):
    """Where Knowledge keeps the stock of the repository `key` names (see `paths.stock_path`)."""
    return stock_path(mechanism_dir, key)


def state_summary(key, mechanism_dir):
    """What Knowledge keeps for this repository: the sessions it folded, and the entries it
    holds.

    Knowledge has no session-start block -- an entry follows a tool call that names the file
    or symbol it covers -- so its state file is the only place these live; what the sessions
    were given comes from their ledger records (see `accounting.summarize`)."""
    try:
        with open(state_file(key, mechanism_dir), encoding="utf-8") as fh:
            state = json.load(fh)
    except (OSError, ValueError):
        return {"sessions_folded": 0, "stored": 0, "active": 0}
    state = state if isinstance(state, dict) else {}
    facts = state.get("facts")
    facts = facts if isinstance(facts, dict) else {}
    return {"sessions_folded": int(state.get("now") or 0),
            "stored": len(facts),
            "active": sum(1 for f in facts.values()
                          if isinstance(f, dict) and f.get("state") == "ACTIVE")}


def has_state(key, mechanism_dir):
    """Whether Knowledge ever learned here: nothing is stored for this repository until a
    session of one of its checkouts was folded into its stock."""
    return os.path.exists(state_file(key, mechanism_dir))


def status_row(enabled, ledger, key, mechanism_dir):
    """The `knowledge` row of `te status`, the shape its JSON form prints: entries delivered
    follow a tool call, never a session start, so what the sessions were given comes from
    their ledger records and what is stored from Knowledge's own state."""
    known = state_summary(key, mechanism_dir)
    imported = ledger["knowledge_imported_sessions"]
    return {"enabled": bool(enabled),
            "injected_cards": ledger["knowledge_cards"],
            "sessions_folded": max(0, known["sessions_folded"] - imported),
            "imported_sessions": imported,
            "stored": known["stored"], "active": known["active"]}


def status_line(row):
    """The knowledge row of `te status`'s text form, from the same row."""
    return (f"{row['injected_cards']} Knowledge entry(s) injected after a tool call "
            f"({row['sessions_folded']} sessions learned from"
            + (f", +{row['imported_sessions']} from earlier history"
               if row["imported_sessions"] else "") + ")")


def show(key, workspace, mechanism_dir):
    """`te knowledge`: the entries this repository's stock holds, and the diagnostics of what was
    learned -- the symbol grammars, and every tracked or forgotten entry with its proof validity
    in this checkout, its provenance and the range a partial read really returned. Nothing is
    printed that would claim a state exists, and no directory is created."""
    if not has_state(key, mechanism_dir):
        print("no Knowledge learned here yet: nothing is stored for this repository "
              "(`config set knowledge=on` learns some from each finished session)")
        return 0
    stage = Knowledge.load(key, mechanism_dir)
    stage.workspace = workspace           # proofs are checked against this checkout
    print("symbol grammars: " + (", ".join(
        f"{ext}={lang}" for ext, lang in sorted(available_languages().items())) or "none"))
    if not (stage.facts or stage.forgotten):
        return 0
    entries = [(fid, fact, False) for fid, fact in stage.facts.items()]
    for fid, record in stage.forgotten.items():
        try:
            entries.append((fid, stage.FACT_CLS.from_dict(record["record"]), True))
        except (KeyError, TypeError, ValueError):
            continue
    print(f"\n{len(stage.facts)} Knowledge entr{'y' if len(stage.facts) == 1 else 'ies'} "
          f"tracked here"
          + (f", {len(stage.forgotten)} forgotten" if stage.forgotten else "")
          + " (`knowledge forget ID` stops one being injected, `knowledge unforget ID` brings "
            "it back):")
    for fid, fact, forgotten in sorted(entries, key=lambda item: item[0]):
        valid = stage.contract_valid(fact)
        for proof in proofs_of(fact.spec):
            if proof.get("fallback"):
                print(f"  fallback {fid}: {proof['fallback']}")
        provenance = fact.spec.get("provenance") or {}
        sources = [s for s in provenance.get("sources") or [] if isinstance(s, dict)]
        print(f"  {fact.state:9s} rev={fact.spec.get('rev', 1)} "
              f"proof={'valid' if valid else 'invalid'} "
              f"{'forgotten ' if forgotten else ''}{fid}  {_short(fact.claim)}")
        print("    sources=" + (", ".join(s.get("path", "?") for s in sources) or "?"))
        for source in sources:
            print(f"    evidence={source.get('path', '?')} "
                  f"session={source.get('session', '?')}"
                  + (f" symbol={source['symbol']}" if source.get("symbol") else "")
                  # The checkout the read was made in, when it is not this one: a proof is
                  # relative to its own root, so a source of another checkout says which.
                  + (f" origin={source['origin']}" if source.get("origin") else ""))
        # A partial read's real scope: which lines it returned, out of how many.
        if isinstance(provenance.get("observed"), dict):
            print("    observed=" + json.dumps(provenance["observed"], sort_keys=True))
    return 0


def variants(transcript, workspace, host="claude", sid="s0", repo=""):
    """`te knowledge variants`: A, B and C of one recorded session, measured side by side.

    It reads a session already on disk and renders the three representations of it (`variants`
    module) with no model call, so an operator can see what a strictly symbolic digest would send
    -- its prompt, its code, comment and ref volume, the budget it saturated and the context
    outside every declaration it drops -- beside the reference that would be sent instead. Nothing
    is created and no state is written: it is an inspection, like `te knowledge` itself.
    """
    from .variants import representations, summary
    if not os.path.isfile(transcript):
        print(f"not measured: no session at {transcript}; pass the transcript of a finished "
              f"session, as the fold reads it")
        return 2
    report = representations(transcript, workspace, sid, host=host, repo=repo)
    print(f"A, B and C of one session -- {report['session']['transcript']} "
          f"(host {host}, root {workspace}):")
    print("A is the native pipeline; B is the same observations, symbols only; C is B with the "
          "recovery lane. No model call, and no state read or written.")
    for line in summary(report):
        print("  " + line)
    lost = report["variants"]["B"]["lost"]
    if lost["files"]:
        print("\nWhat B and C no longer show, per file (the context outside every declaration):")
        for entry in lost["files"]:
            print(f"  {entry['path']}: {entry['lines']} line(s), {entry['chars']} character(s), "
                  f"{entry['imports']} import(s)")
    else:
        print("\nNothing outside a declaration was read here: B and C drop no context.")
    refused = report["variants"]["C"]["refusals"]
    print("\nThe recovery lane attempted nothing in this session." if not refused else
          f"\nWhat the recovery lane refused: {json.dumps(refused, sort_keys=True)}")
    return 0


def forget(key, mechanism_dir, ids, undo=False):
    """`te knowledge forget` (`unforget` with `undo`): forget the entries `ids`, or bring them
    back as they were, and say what changed.

    A forgotten entry leaves the state's facts for its forgotten records: it is no longer
    injected, and a later fold does not learn it again under that id. Only Knowledge's own
    state is read and written -- no native Fact is touched, and the Facts' Injected Block is
    not rebuilt. An id no entry has changes nothing at all, and the exit code says so; the
    caller holds the mechanisms lock and saves what this leaves behind atomically."""
    stage = (Knowledge.load(key, mechanism_dir) if has_state(key, mechanism_dir) else None)
    unknown = [fid for fid in ids if stage is None or fid not in stage.known_ids()]
    if unknown:
        print(f"not changed: no Knowledge entry here has the id {', '.join(unknown)} "
              f"(`knowledge` lists the ids)")
        return 1
    done, changed = [], False
    for fid in dict.fromkeys(ids):
        claim = stage.claim_of(fid)
        did = stage.unforget(fid) if undo else stage.forget(fid)
        changed = changed or bool(did)
        done.append((fid, did, claim))
    if changed:
        stage.save(mechanism_dir)
    for fid, did, claim in done:
        if did == NO_RECORD:
            print(f"no longer forgotten, but nothing to bring back: {fid} had no saved record; "
                  f"a later fold may learn it again")
            continue
        what = (("brought back" if did else "not forgotten, nothing to bring back") if undo
                else ("forgotten" if did else "already forgotten"))
        print(f"{what}: {fid}" + (f"  ({_short(claim)})" if claim else ""))
    if any(did for _fid, did, _claim in done):
        print("from now on, " + (
            "these entries are injected under the same rules as any other Knowledge" if undo
            else "these entries are not injected, and are not learned again under the same id "
                 "(`knowledge unforget ID` undoes this)"))
    return 0


def _short(text, n=80):
    """A claim as one line: whitespace collapsed, cut with an ellipsis past `n` characters."""
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n - 1] + "\u2026"
