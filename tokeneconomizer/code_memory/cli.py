"""Code Memory's own commands: `te code-memory`, and its `forget` / `unforget`.

The package owns what the commands do; the native CLI keeps the registration, the mechanisms
lock and the exit codes, and hands in the repository's identity and the mechanisms'
state directory -- never the plugin's runtime objects, which this package never imports. The
native `te microskills` shows the Facts alone: Code Memory's entries are inspected and forgotten
here. `te status` keeps Code Memory's summary row (`status_row`), which an install without
Code Memory shows too, with `enabled` false.

The A/B/C measurement that used to be the third command is an experiment now
(`experiments/code_memory_variants.py`): the product has one representation, so a command whose
subject is the comparison of three has nothing left to compare (#192).

An inspection reads a state Code Memory already has; it creates nothing, and it works with
Code Memory off, as `te status` does.
"""
import json
import os

from ..microskills.lifecycle import NO_RECORD
from .paths import stock_path
from .proof import available_languages
from .stage import CodeMemory


def state_file(key, mechanism_dir):
    """The stock file an inspection opens for the repository `key` names -- this install's own
    and the only one there is (see `paths.stock_path`). Read only: an inspection creates
    nothing."""
    return stock_path(mechanism_dir, key)


def state_summary(key, mechanism_dir):
    """What Code Memory keeps for this repository: the sessions it folded, and the entries it
    holds.

    Code Memory has no session-start block -- an entry follows a tool call that names the file
    or symbol it covers, so the count a session start names is a notice and never context --
    and its state file is the only place these live; what the sessions were given comes from
    their ledger records (see `accounting.summarize`).

    An entry's state is its lifecycle's, where `Fact.to_dict` writes it: under the fact's
    `life`. `stored` counts the facts still tracked, and `active` those whose lifecycle is
    ACTIVE -- a forgotten entry has left `facts` for `forgotten`, and a retired one is still
    tracked without being ACTIVE."""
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
                          if isinstance(f, dict) and isinstance(f.get("life"), dict)
                          and f["life"].get("state") == "ACTIVE")}


def novelty_summary(key, mechanism_dir):
    """The persisted novelty policy state shown by `te status`, read without creating anything."""
    try:
        with open(state_file(key, mechanism_dir), encoding="utf-8") as fh:
            state = json.load(fh)
    except (OSError, ValueError):
        state = {}
    state = state if isinstance(state, dict) else {}
    novelty = state.get("novelty") if isinstance(state.get("novelty"), dict) else {}
    history = novelty.get("history") if isinstance(novelty.get("history"), dict) else {}
    retries = novelty.get("retries") if isinstance(novelty.get("retries"), dict) else {}
    declarations = history.get("declarations")
    pending = retries.get("pending")
    return {"novelty_history_declarations": len(declarations) if isinstance(declarations, dict) else 0,
            "novelty_pending_retries": len(pending) if isinstance(pending, dict) else 0,
            "novelty_last_failure": state.get("last_propose_failure") or ""}


def has_state(key, mechanism_dir):
    """Whether Code Memory ever learned here: nothing is stored for this repository until a
    session of one of its checkouts was folded into its stock."""
    return os.path.exists(state_file(key, mechanism_dir))


def status_row(enabled, ledger, key, mechanism_dir, novelty="off"):
    """The `code_memory` row of `te status`, including the configured and applied novelty policy."""
    known = state_summary(key, mechanism_dir)
    imported = ledger["code_memory_imported_sessions"]
    row = {"enabled": bool(enabled),
           "injected_cards": ledger["code_memory_cards"],
           "sessions_folded": max(0, known["sessions_folded"] - imported),
           "imported_sessions": imported,
           "stored": known["stored"], "active": known["active"],
           "novelty": novelty, "novelty_active": bool(enabled and novelty == "on")}
    row.update(novelty_summary(key, mechanism_dir))
    return row


def status_line(row):
    """The code_memory row of `te status`'s text form, from the same row."""
    line = (f"{row['injected_cards']} Code Memory entry(s) injected after a tool call "
            f"({row['sessions_folded']} sessions learned from"
            + (f", +{row['imported_sessions']} from earlier history"
               if row["imported_sessions"] else "") + ")")
    line += (f"; novelty={row.get('novelty', 'off')} "
             f"{'active' if row.get('novelty_active') else 'inactive'} "
             f"history={row.get('novelty_history_declarations', 0)} "
             f"retries={row.get('novelty_pending_retries', 0)}")
    if row.get("novelty_last_failure"):
        line += f" last_failure={_short(row['novelty_last_failure'], 120)}"
    return line


def show(key, workspace, mechanism_dir):
    """`te code-memory`: the entries this repository's stock holds, and the diagnostics of what was
    learned -- the symbol grammars, and every tracked or forgotten entry with its proof validity
    in this checkout, its provenance and the range a partial read really returned. Nothing is
    printed that would claim a state exists, and no directory is created."""
    if not has_state(key, mechanism_dir):
        print("no Code Memory learned here yet: nothing is stored for this repository "
              "(`config set code_memory=on` learns some from each finished session)")
        return 0
    stage = CodeMemory.load(key, mechanism_dir)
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
    print(f"\n{len(stage.facts)} Code Memory entr{'y' if len(stage.facts) == 1 else 'ies'} "
          f"tracked here"
          + (f", {len(stage.forgotten)} forgotten" if stage.forgotten else "")
          + " (`code-memory forget ID` stops one being injected, `code-memory unforget ID` brings "
            "it back):")
    for fid, fact, forgotten in sorted(entries, key=lambda item: item[0]):
        valid = stage.contract_valid(fact)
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


def forget(key, mechanism_dir, ids, undo=False):
    """`te code-memory forget` (`unforget` with `undo`): forget the entries `ids`, or bring them
    back as they were, and say what changed.

    A forgotten entry leaves the state's facts for its forgotten records: it is no longer
    injected, and a later fold does not learn it again under that id. Only Code Memory's own
    state is read and written -- no native Fact is touched, and the Facts' Injected Block is
    not rebuilt. An id no entry has changes nothing at all, and the exit code says so; the
    caller holds the mechanisms lock and saves what this leaves behind atomically."""
    stage = (CodeMemory.load(key, mechanism_dir) if has_state(key, mechanism_dir) else None)
    unknown = [fid for fid in ids if stage is None or fid not in stage.known_ids()]
    if unknown:
        print(f"not changed: no Code Memory entry here has the id {', '.join(unknown)} "
              f"(`code-memory` lists the ids)")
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
            "these entries are injected under the same rules as any other Code Memory entry"
            if undo
            else "these entries are not injected, and are not learned again under the same id "
                 "(`code-memory unforget ID` undoes this)"))
    return 0


def _short(text, n=80):
    """A claim as one line: whitespace collapsed, cut with an ellipsis past `n` characters."""
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n - 1] + "\u2026"
