"""Offline companion to #196 for one ordered historical Vibe stream (#209)."""
import argparse
import json
import re
from collections import Counter
from pathlib import Path

from tokeneconomizer.code_memory.digest import Digest
from tokeneconomizer.code_memory.distiller import digest_sections, proposal_instructions
from tokeneconomizer.code_memory.stage import CODE_MEMORY_HEADER


def ratio(n, d):
    return n / d if n is not None and d else None


def decide(base, variant):
    if variant.get("invalid"):
        return "reject"
    keys = ("relevant", "off_topic", "cost", "invalid", "coverage", "precision")
    if any(row.get(k) is None for row in (base, variant) for k in keys):
        return "unknown"
    if (variant["relevant"] > base["relevant"] and variant["off_topic"] <= base["off_topic"]
            and variant["cost"] <= base["cost"]):
        return "discuss"
    if (variant["cost"] < base["cost"] and variant["coverage"] >= base["coverage"]
            and variant["precision"] >= base["precision"]):
        return "discuss"
    return "reject"


def identity(proof):
    return proof["path"], proof["symbol"], proof["sha256"]


def navigation(text, expected, destinations):
    """Score explicit qualified entry points against a pre-annotated route."""
    seen = [name for name in destinations
            if re.search(rf"(?<![\w.]){re.escape(name)}(?!\w|\.\w)", text)]
    return dict(correct=sorted(set(seen) & set(expected)),
                wrong=sorted(set(seen) - set(expected)),
                missing=sorted(set(expected) - set(seen)))


def pair(fact, calls, native, responses, symbols):
    spec = fact["spec"]
    hits = {}
    for proof in spec["proof"]:
        path, name, _ = identity(proof)
        for key, args in calls.items():
            for kind, token in (("path", path), ("qualified", name),
                                ("leaf", name.split(".")[-1]), ("basename", Path(path).name)):
                if token.casefold() in args.casefold():
                    hits.setdefault(kind, []).append(key)
    marker = CODE_MEMORY_HEADER
    delivered = [key for key, body in native.items()
                 if key in calls and spec["injection"] in body.partition(marker)[2]]
    stale = any(any(s[:2] == p[:2] and s != p for s in symbols)
                for p in map(identity, spec["proof"]))
    return dict(card=spec["id"], mentions=hits, native=delivered,
                response_mentions=[key for key, body in responses.items()
                                   if any(p["symbol"] in body.partition(marker)[0]
                                          for p in spec["proof"])],
                version_conflict=stale, valid_at_delivery=True if delivered else None,
                usage=None, relevant=None)


def blocks(path):
    for line in path.read_text().splitlines():
        content = json.loads(line)["message"]["content"]
        if isinstance(content, list):
            yield from content


def results(path):
    return {b["tool_use_id"]: str(b["content"]) for b in blocks(path)
            if b["type"] == "tool_result"}


def proximity(history):
    """Minimum distance per unordered pair per session. Never count retries twice."""
    counts = Counter()
    for session in history:
        close = set()
        for i, symbol in enumerate(session):
            for other in session[i + 1:i + 3]:
                if other != symbol:
                    close.add(tuple(sorted((symbol, other))))
        counts.update(close)
    return counts


def simulate(history, reference, current):
    groups = proximity(history)
    ranked = sorted(groups, key=lambda g: -groups[g])
    alternate = list(reference)
    for left, right in ranked:
        if groups[left, right] < 2:
            continue
        if right in alternate:
            left, right = right, left
        if left in alternate and right not in alternate and len(alternate) > 1:
            alternate.remove(next(x for x in reversed(alternate) if x != left))
            alternate.append(right)
            break
    gained = set(alternate) - set(reference)
    lost = set(reference) - set(alternate)
    return dict(groups=sum(v >= 2 for v in groups.values()), budget=len(reference),
                gained=sorted(gained & current), lost=sorted(lost & current),
                unmatched=sorted(gained - current), off_topic=None if gained else 0)


def resolve(digest, ref, symbol):
    proof, _, _, error = digest.evidence({"ref": ref, "symbol": symbol}, None)
    # A contract proof carries no `kind` discriminant (#247): it is the six-field contract of
    # the declaration it names, so symbol-ness is read from the `symbol` field's shape, never
    # from a retired discriminant.
    if error or not proof or not proof.get("symbol"):
        raise ValueError("invalid or ambiguous source")
    return identity(proof)


def prompts(state):
    digest = Digest(state["digest"]["sessions"])
    view = digest.view()
    prefix = proposal_instructions(state["repo"], [
        dict(id=f["spec"]["id"], claim=f["spec"]["claim"]) for f in state["facts"].values()])
    body = digest_sections(view)
    compact = body
    for value in (view["sessions"], view["excerpts"], view["comments"], {"counts": view["counts"]}):
        pretty = json.dumps(value, indent=1, ensure_ascii=False)
        packed = json.dumps(value, separators=(",", ":"), ensure_ascii=False)
        if json.loads(packed) != value or pretty not in compact:
            raise ValueError("digest changed")
        compact = compact.replace(pretty, packed, 1)
    refs = {ref for e in view["excerpts"] for ref in e["refs"]}
    sources = [resolve(digest, ref, name) for e in view["excerpts"]
               for f in e["fragments"] for ref in f["refs"] for name in f["symbols"]]
    return dict(reference_chars=len(prefix + body), compact_chars=len(prefix + compact),
                refs=len(refs), citations=len(sources), symbols=len(set(sources)), output_tokens=None)


def audit(root):
    stream, = (root / "_streams").glob("*.jsonl")
    snapshot, = (root / "code_memory_state").glob("*.json")
    state = json.loads(snapshot.read_text())
    facts = list(state["facts"].values())
    sessions = {s["session"]: s for s in state["digest"]["sessions"]}
    attempts = {}
    for path in root.glob("*/row.json"):
        task = json.loads(path.read_text())["instance"]
        if task in attempts:
            raise ValueError("duplicate attempt")
        attempts[task] = path.parent
    rows, history, stock = [], [], []
    selection_history = []
    known = True
    totals = Counter()
    for position, line in enumerate(stream.read_text().splitlines(), 1):
        row = json.loads(line)
        task, cm = row["instance"], row["code_memory"]
        if cm["series"] != state["repo"]:
            raise ValueError("mixed series")
        attempt = attempts.pop(task)
        transcript = attempt / "transcript.jsonl"
        calls = {b["id"]: json.dumps(b["input"]) for b in blocks(transcript)
                 if b["type"] == "tool_use"}
        responses, native = results(transcript), results(attempt / "vibe-trace.jsonl")
        capture = cm["capture"]
        session = sessions.get(cm["attempts"]["attempts"][0]["id"])
        units = session["units"] if session else []
        symbols = [identity(p) for u in units for p in u["symbols"].values()]
        if session and session["seq"] != position - 1:
            raise ValueError("stream order disagrees with digest")
        complete = len(symbols) == capture.get("observations") and (
            session is not None or not capture.get("observations"))
        known &= complete
        available = [f for f in facts if f["life"]["promoted_at"] < position]
        pairs = [pair(f, calls, native, responses, symbols) for f in available]
        previous = {s for h in history for s in h}
        recurring = set(symbols) & previous
        ledger = cm["ledger"]["per_task"]
        delivery = cm["delivery"]
        counts = dict(proposals=ledger["proposals"], admitted=ledger["admitted"],
                      refused=sum(ledger["refusals"].values()), cards=ledger["cards"],
                      native=sum(len(p["native"]) for p in pairs), pairs=len(pairs),
                      agent=row["tokens_total"], proposer=ledger["proposer_tokens"],
                      mentions=delivery["mentions"], calls=delivery["calls"])
        totals.update(counts)
        rows.append(dict(task=task, counts=counts, capture=capture, fold=cm["recovered"],
                         observations=symbols, distinct=len(set(symbols)) if complete else None,
                         covered=[s for s in recurring if s in stock] if known else None,
                         delivery=delivery, ledger=ledger, pairs=pairs,
                         residual=counts["proposals"]-counts["admitted"]-counts["refused"],
                         native_gap=counts["cards"]-counts["native"],
                         recurring=sorted(recurring) if known else None,
                         simulation=simulate(selection_history, stock, set(symbols)) if known else None))
        history.append(symbols)
        if ledger["proposals"]:
            selection_history = history.copy()
        stock.extend(identity(p) for f in facts if f["life"]["promoted_at"] == position
                     for p in f["spec"]["proof"])
    if attempts or len(rows) != state["now"] or totals["admitted"] != len(facts):
        raise ValueError("incomplete series or stock turnover")
    return dict(rows=rows, totals=dict(totals), snapshot=prompts(state),
                proposer_per={k: ratio(totals["proposer"], totals.get(k))
                              for k in ("proposals", "admitted", "relevant_reuse")})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("series", type=Path)
    print(json.dumps(audit(parser.parse_args().series), indent=2))
