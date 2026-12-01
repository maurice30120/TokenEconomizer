"""What the `te` CLI shows of Knowledge: its row in `te status`, and its diagnostics in
`te microskills`.

The native CLI keeps the command registration and one delegation call per view; these
functions take the repository's identity and the mechanisms' state directory, never the
plugin's runtime objects, which this package never imports.
"""
import json
import os

from ..names import repo_filename
from .proof import available_languages
from .stage import Knowledge, proofs_of, workspace_id


def state_path(repo, workspace, mechanism_dir):
    """Where Knowledge keeps this repository's state: `knowledge_state/<repo--hash>.json`
    under the mechanisms' state directory."""
    return os.path.join(mechanism_dir, "knowledge_state",
                        repo_filename(workspace_id(repo, workspace)) + ".json")


def state_summary(repo, workspace, mechanism_dir):
    """What Knowledge keeps for this repository: the sessions it folded, and the cards it
    holds.

    Knowledge has no session-start block -- a card follows a tool call that names the file or
    symbol it covers -- so its state file is the only place these live; what the sessions were
    given comes from their ledger records (see `accounting.summarize`)."""
    try:
        with open(state_path(repo, workspace, mechanism_dir), encoding="utf-8") as fh:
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


def has_state(repo, workspace, mechanism_dir):
    """Whether Knowledge ever learned here: `te microskills` stays silent about micro-skills
    being off only when neither mechanism has anything saved."""
    return os.path.exists(state_path(repo, workspace, mechanism_dir))


def status_row(enabled, ledger, repo, workspace, mechanism_dir):
    """The `knowledge` row of `te status`, the shape its JSON form prints: cards delivered
    follow a tool call, never a session start, so what the sessions were given comes from
    their ledger records and what is stored from Knowledge's own state."""
    known = state_summary(repo, workspace, mechanism_dir)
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


def print_diagnostics(repo, workspace, mechanism_dir):
    """Knowledge's sections of `te microskills`: the symbol grammars, and every tracked or
    forgotten card with its proof validity, its provenance and the range a partial read
    really returned. Nothing is printed when Knowledge never learned here."""
    if not has_state(repo, workspace, mechanism_dir):
        return
    stage = Knowledge.load(workspace_id(repo, workspace), mechanism_dir)
    stage.workspace = workspace           # proofs are checked against this checkout
    print("\nknowledge symbol grammars: " + (", ".join(
        f"{ext}={lang}" for ext, lang in sorted(available_languages().items())) or "none"))
    if not (stage.facts or stage.forgotten):
        return
    print("\nknowledge tracked:")
    entries = [(fid, fact, False) for fid, fact in stage.facts.items()]
    for fid, record in stage.forgotten.items():
        try:
            entries.append((fid, stage.FACT_CLS.from_dict(record["record"]), True))
        except (KeyError, TypeError, ValueError):
            continue
    for fid, fact, forgotten in sorted(entries, key=lambda item: item[0]):
        valid = stage._contract_valid(fact)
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
                  + (f" symbol={source['symbol']}" if source.get("symbol") else ""))
        # A partial read's real scope: which lines it returned, out of how many.
        if isinstance(provenance.get("observed"), dict):
            print("    observed=" + json.dumps(provenance["observed"], sort_keys=True))


def _short(text, n=80):
    """A claim as one line: whitespace collapsed, cut with an ellipsis past `n` characters
    (the same rendering `te microskills forget` gives a claim it names)."""
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[:n - 1] + "\u2026"
