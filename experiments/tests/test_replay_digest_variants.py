"""Focused tests for the digest selection variant comparison (#130).

`replay_digest_variants` asks one question of a session's consolidated observations: if the
Knowledge Digest ordered them another way -- by recurrence, by group, by comprehension signal, by
novelty, or by a combination -- on the SAME inputs, at the same 8-session window and the same
16 000-character per-session cap, what would the proposer keep, lose and recover, and what would
the prompt it is sent cost?

These tests drive its seams on synthetic sessions, never on a recorded corpus: the pure selection
function (`retained`) the fold installs on `digest._retain`, the per-cycle fold (`fold_cycles`)
that re-renders each cycle through the product's own `_proposal_prompt`, the counters the report
publishes, and the refusal guard.

The tests pin what #130 obliges and what the notes' traps warn about: selection only applies when
the cap is exceeded, so a session that fits is the same under every variant; the control (A) IS the
product's `_retain`, never a copy of it; F is not G where recurrence would matter; no variant makes
a dropped ref citable or resolves a symbol the digest would not; and H and I are reported apart,
never in the A-G table.
"""

import json
import os
import sys

_TESTS = os.path.dirname(os.path.abspath(__file__))
_SCRIPTS = os.path.join(os.path.dirname(_TESTS), "scripts")
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

import replay_digest_variants as variants
import replay_vibe_digest as replay
from tokeneconomizer.knowledge.digest import BUDGET, Digest, session_unit, unit_chars


def _write(root, rel, content):
    path = os.path.join(str(root), rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)
    return path


def _read_call(rid, path, content):
    lines = len(content.split("\n"))
    return [
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": rid, "name": "Read", "input": {"file_path": path}}]}},
        {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": rid, "content": content}]},
         "toolUseResult": {"type": "text", "file": {
             "filePath": path, "content": content, "startLine": 1,
             "numLines": lines, "totalLines": lines}}},
    ]


def _parallel_call(paths):
    """One assistant message carrying SEVERAL reads, then their results: one call series that
    returns several reads, which is the shape a Knowledge Comment can join into a group."""
    events = [{"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": f"p{n}", "name": "Read", "input": {"file_path": path}}
        for n, (path, _content) in enumerate(paths)]}}]
    for n, (path, content) in enumerate(paths):
        events.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"p{n}", "content": content}]},
            "toolUseResult": {"type": "text", "file": {
                "filePath": path, "content": content, "startLine": 1,
                "numLines": len(content.split("\n")),
                "totalLines": len(content.split("\n"))}}})
    return events


def _reply(mid, text):
    return {"type": "assistant",
            "message": {"id": mid, "content": [{"type": "text", "text": text}]}}


def _session(tmp_path, name, steps, message="read the files"):
    """A Claude-style transcript: one prompt, then the given steps in order. A step is
    `("read", rel, content)`, `("reads", [(rel, content), ...])` for one parallel series, or
    `("comment", text)` for a reply the digest attaches as a Knowledge Comment."""
    events = [{"type": "user", "message": {"content": message}}]
    for n, step in enumerate(steps):
        if step[0] == "read":
            events += _read_call(f"r{n}", _write(tmp_path, step[1], step[2]), step[2])
        elif step[0] == "reads":
            events += _parallel_call([(_write(tmp_path, rel, content), content)
                                      for rel, content in step[1]])
        else:
            events.append(_reply(f"m{n}", step[1]))
    transcript = tmp_path / name
    transcript.write_text("\n".join(json.dumps(e) for e in events), encoding="utf-8")
    return str(transcript)


def _fold(tmp_path, name, steps, iid="s0"):
    """One synthetic session as the digest folds it: the unit `session_unit` returns, and the
    consolidated observations it handed to `_retain`, captured where the product calls it."""
    transcript = _session(tmp_path, name, steps)
    with replay._RetentionProbe() as probe:
        session = session_unit(transcript, str(tmp_path), iid, host="claude")
    return session, (probe.consolidated[-1] if probe.consolidated else [])


def _names(units):
    return sorted(unit["path"] for unit in units)


def test_a_session_that_fits_the_cap_is_the_same_under_every_variant(tmp_path):
    # Short reads: 2 x ~500 characters, nowhere near the 16 000-character cap. Selection has
    # nothing to select, so a variant that reorders must still keep everything (#122 story 12).
    _session_, consolidated = _fold(tmp_path, "fits.jsonl",
                                    [("read", "src/a.py", "a" * 500),
                                     ("read", "src/b.py", "b" * 500)])
    assert sum(unit_chars(unit) for unit in consolidated) < BUDGET
    today = variants.retained(consolidated, "A")
    assert [unit["path"] for unit in today] == ["src/a.py", "src/b.py"]
    for variant in variants.VARIANTS:
        kept = variants.retained(consolidated, variant)
        assert kept == today, variant            # identical members, identical order
        assert sum(unit_chars(unit) for unit in kept) == sum(unit_chars(u) for u in consolidated)
    assert variants.SEPARATE == ("H", "I")


def test_the_control_is_the_products_own_retention(tmp_path):
    # Over the cap, with an overflow the product's break-at-first-overflow rule decides: A must be
    # `digest._retain` itself, or the comparison is between two experiment-side functions.
    session, consolidated = _fold(tmp_path, "saturates.jsonl",
                                  [("read", "src/big.py", "x" * 15_000),
                                   ("read", "src/small.py", "y" * 1_500)])
    assert sum(unit_chars(unit) for unit in consolidated) > BUDGET
    assert variants.retained(consolidated, "A") == session["units"]
    assert _names(variants.retained(consolidated, "A")) == ["src/big.py"]


def test_the_combination_is_not_the_combination_without_recurrence(tmp_path):
    # A file read in two sessions recurs; a big file read once does not. The last session reads
    # the big one FIRST and the recurrent one second, so the product's read order drops the
    # recurrent read while a recurrence-first selection keeps it -- and G, which has no recurrence
    # term, stays where A is.
    store = 'def read(self):\n    """' + "s" * 230 + '"""\n    return 1\n'
    first, _units_first = _fold(tmp_path, "s1.jsonl", [("read", "src/store.py", store)], iid="s1")
    second, _units_second = _fold(tmp_path, "s2.jsonl", [("read", "src/store.py", store)], iid="s2")
    _third, consolidated = _fold(tmp_path, "s3.jsonl",
                                 [("read", "src/big.py", "x" * 15_900),
                                  ("read", "src/store.py", store)], iid="s3")
    digest = Digest()
    digest.absorb(first)
    digest.absorb(second)
    context = variants.selection_context(digest, consolidated)
    assert variants.retained(consolidated, "A", context)[0]["path"] == "src/big.py"
    recurrence = variants.retained(consolidated, "B", context)
    assert [unit["path"] for unit in recurrence] == ["src/store.py"]
    combination = variants.retained(consolidated, "F", context)
    without = variants.retained(consolidated, "G", context)
    assert combination != without
    assert combination[0]["path"] == "src/store.py"
    assert without[0]["path"] == "src/big.py"
    # Recurrence is a signal, never proof: a context that says nothing changes nothing.
    assert variants.retained(consolidated, "F", {}) == variants.retained(consolidated, "G", {})


def test_a_variant_only_ever_reorders_what_the_product_consolidated(tmp_path):
    # Selection redistributes the one 16 000-character budget; it never invents a unit, never
    # edits one, and never passes the cap (the consolidation stays the product's, trap 16).
    _session_, consolidated = _fold(tmp_path, "order.jsonl",
                                    [("read", "src/big.py", "x" * 15_000),
                                     ("read", "src/small.py", "y" * 1_500),
                                     ("read", "src/tiny.py", "z" * 100)])
    assert len(consolidated) == 3
    for variant in variants.VARIANTS:
        kept = variants.retained(consolidated, variant)
        assert all(unit in consolidated for unit in kept), variant
        assert sum(unit_chars(unit) for unit in kept) <= BUDGET, variant
        # Never a renamed, retitled or extended unit: the same objects, a different order.
        assert {ref for unit in kept for ref in unit["refs"]} <= {
            ref for unit in consolidated for ref in unit["refs"]}
