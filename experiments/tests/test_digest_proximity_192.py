"""The intrasession proximity variant of the digest replay (#192, parent #122).

#192's intersession half is closed in the ticket body. What is open and actionable is the local
half: inside ONE session, do reads that happened near each other name a group worth selecting
together when the 16 000-character cap is exceeded?

These tests drive the variant through the SAME seam #130 uses -- the pure selection function
`retained` that the fold installs on `digest._retain` -- so there is one replay path and no second
harness. They are written before the variant, on synthetic sessions only: no attested trace of
#192/#217/#219 is on this machine, so nothing here is validated against a real run.

What they pin, in the ticket's own list: one session with A/B/C close and D far; attached
comments; grouped reads with no artificial order; repeats and retries; separate sessions and
versions; unobserved or dropped symbols; no signal at all; and a group too large for the budget.
Plus the three invariants the ticket restates: refs, the proof check, the window and the cap are
the product's; the render never duplicates code or comments; and a presentation regrouping at
identical observations is not a selection under saturation.
"""

import json
import os
import sys

import pytest

_TESTS = os.path.dirname(os.path.abspath(__file__))
_SCRIPTS = os.path.join(os.path.dirname(_TESTS), "scripts")
_REPO = os.path.dirname(os.path.dirname(_TESTS))
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

import audit_reuse
import replay_digest_variants as variants
import replay_vibe_digest as replay
from tokeneconomizer.code_memory.digest import BUDGET, Digest, session_unit, unit_chars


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


def _reply(mid, text):
    return {"type": "assistant",
            "message": {"id": mid, "content": [{"type": "text", "text": text}]}}


def _session(tmp_path, name, steps, message="read the files", root=None):
    """A Claude-style transcript: one prompt, then the given steps in order. A step is
    `("read", rel, content)` or `("comment", text)` -- a reply the digest attaches to the reads of
    the call series before it, which is how a Code Memory Comment joins a group."""
    root = tmp_path if root is None else root
    events = [{"type": "user", "message": {"content": message}}]
    for n, step in enumerate(steps):
        if step[0] == "read":
            events += _read_call(f"r{n}", _write(root, step[1], step[2]), step[2])
        else:
            events.append(_reply(f"m{n}", step[1]))
    transcript = tmp_path / name
    transcript.write_text("\n".join(json.dumps(e) for e in events), encoding="utf-8")
    return str(transcript)


def _fold(tmp_path, name, steps):
    """One synthetic session as the digest folds it: the session, and the consolidated observations
    `session_unit` handed to `_retain` -- the same inputs every variant is compared on."""
    transcript = _session(tmp_path, name, steps)
    with replay._RetentionProbe() as probe:
        session = session_unit(transcript, str(tmp_path), "s0", host="claude")
    return session, probe.consolidated[-1]


def _filler(chars):
    """A comment-only Python file of exactly `chars` characters: it proves no declaration, so it
    consumes a read event and a budget without ever naming a symbol."""
    return "# " + "-" * (chars - 3) + "\n"


def _symbol(path, name):
    return f"def {name}():\n    return {len(name)}\n"


def _near_corpus(tmp_path):
    """One session, ten reads: X proves a symbol and stands alone; a, b and c are read one after
    the other; d is read three events after c. Two large filler reads sit before the cluster, so
    the cap cuts at a different place depending on which reads come first."""
    return _fold(tmp_path, "near.jsonl", [
        ("read", "src/x.py", _symbol("x", "exposed") + "#" + "-" * 7_940 + "\n"),
        ("read", "src/fill.py", _filler(7_000)),
        ("read", "src/a.py", _symbol("a", "alpha") + "#" + "-" * 560 + "\n"),
        ("read", "src/b.py", _symbol("b", "beta") + "#" + "-" * 561 + "\n"),
        ("read", "src/c.py", _symbol("c", "gamma") + "#" + "-" * 560 + "\n"),
        ("read", "src/gap1.py", _filler(100)),
        ("read", "src/gap2.py", _filler(100)),
        ("read", "src/d.py", _symbol("d", "delta") + "#" + "-" * 562 + "\n"),
        ("read", "src/gap3.py", _filler(100)),
        ("read", "src/gap4.py", _filler(100)),
    ])


def _score_of(units, path):
    """The proximity weight the read of `path` carries, from the variant's own measurement."""
    _pairs, scores = variants.proximity_scores(units)
    return scores[[unit["path"] for unit in units].index(path)]


def test_three_close_reads_outrank_a_far_one_in_one_session(tmp_path):
    # The ticket's first case: A/B/C close, D far. The distance is the count of read events
    # between the two reads, decayed by 1/(1+d) -- no product threshold anywhere -- so the three
    # adjacent reads carry a weight and the read three events away carries none.
    _session_, units = _near_corpus(tmp_path)
    assert [unit["path"] for unit in units] == [
        "src/x.py", "src/fill.py", "src/a.py", "src/b.py", "src/c.py", "src/gap1.py",
        "src/gap2.py", "src/d.py", "src/gap3.py", "src/gap4.py"]
    pairs, scores = variants.proximity_scores(units)
    assert variants.proximity_pairs(units) == pairs
    # The pairs the primitive reports, and only those: b is one event from a and from c, a is two
    # events from c and from x, and nothing else is near enough to be a pair.
    assert sorted(pairs) == [(0, 2), (2, 3), (2, 4), (3, 4)]
    assert pairs[2, 3] == pytest.approx(1 / 2) and pairs[0, 2] == pytest.approx(1 / 3)
    # a is paired with x at d=2, b at d=1 and c at d=2; b with a and c at d=1; c with a at d=2 and
    # b at d=1. Read positions, not list positions: the weights are computed independently here.
    assert scores[2] == pytest.approx(1 / 3 + 1 / 2 + 1 / 3)
    assert scores[3] == pytest.approx(1 / 2 + 1 / 2)
    assert scores[4] == pytest.approx(1 / 3 + 1 / 2)
    # d is three read events after c: no pair, no weight, even though it is also the only read near
    # it. A read that proves nothing earns none either.
    assert scores[7] == 0
    assert scores[5] == 0 and scores[6] == 0 and scores[8] == 0 and scores[9] == 0
    # x is two events from a: it earns 1/(1+2) and nothing else.
    assert scores[0] == pytest.approx(1 / 3)
    # Selection under saturation: the control breaks at the first read that does not fit, which
    # is b, so it keeps x, fill and a. The proximity order spends the cap on the cluster first.
    today = variants.retained(list(units), "A")
    assert [unit["path"] for unit in today] == ["src/x.py", "src/fill.py", "src/a.py"]
    kept = variants.retained(list(units), "J")
    assert [unit["path"] for unit in kept] == ["src/a.py", "src/b.py", "src/c.py", "src/x.py"]
    assert sum(unit_chars(unit) for unit in kept) <= BUDGET
    # The primitive is the one #209's audit already ships, never a second implementation.
    assert variants.proximity is audit_reuse.proximity
