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
from tokeneconomizer.code_memory.digest import BUDGET, session_unit, unit_chars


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


def test_a_repeated_read_is_one_read(tmp_path):
    # A read repeated on the SAME version consolidates into one unit carrying both refs: one read
    # event, so it can neither pair with itself nor be counted twice.
    _session_, units = _fold(tmp_path, "repeat.jsonl", [
        ("read", "src/a.py", _symbol("a", "alpha")),
        ("read", "src/a.py", _symbol("a", "alpha")),
        ("read", "src/b.py", _symbol("b", "beta"))])
    assert [unit["path"] for unit in units] == ["src/a.py", "src/b.py"]
    assert units[0]["refs"] == ["s0/0.0", "s0/0.1"]
    assert sorted(variants.proximity_pairs(units)) == [(0, 1)]
    assert variants.proximity_pairs(units)[0, 1] == pytest.approx(1 / 2)


def test_a_reread_at_a_new_fingerprint_is_another_identity_and_pairs(tmp_path):
    # The ticket's own rule: a repeat of the same version counts once per event, and a different
    # fingerprint starts another identity. A re-read of one path after an edit is therefore a
    # SECOND identity near the first, and the two pair; only a repeat of the same version is one
    # file explored once and earns nothing.
    _session_, reread = _fold(tmp_path, "reread.jsonl", [
        ("read", "src/a.py", _symbol("a", "alpha")),
        ("read", "src/a.py", _symbol("r", "renamed")),
        ("read", "src/b.py", _symbol("b", "beta"))])
    assert len(reread) == 3
    versions = [{declaration[1] for declaration in variants._symbols(unit)} for unit in reread[:2]]
    assert versions[0] and versions[1] and versions[0] != versions[1]
    pairs = variants.proximity_pairs(reread)
    assert (0, 1) in pairs, "a re-read at a new fingerprint is another identity, so it pairs"
    assert pairs[0, 1] == pytest.approx(1 / 2)
    # And the same fingerprint never pairs: two reads of one version are one unit, one read event,
    # which is the case the previous test pins.
    _session_, same = _fold(tmp_path, "same.jsonl", [
        ("read", "src/a.py", _symbol("a", "alpha")),
        ("read", "src/a.py", _symbol("a", "alpha")),
        ("read", "src/b.py", _symbol("b", "beta"))])
    assert len(same) == 2 and same[0]["refs"] == ["s0/0.0", "s0/0.1"]
    assert sorted(variants.proximity_pairs(same)) == [(0, 1)]


def test_a_reread_of_one_version_keeps_the_chronology_it_happened_in(tmp_path):
    # The ticket's own case, and the one the consolidated order used to lose: A B C A D, where the
    # second A is the same version. Consolidation de-duplicates A's text, which is wanted, and it
    # keeps both of A's refs, which is what lets the distance stay a count of READS. A and D are one
    # read apart, not three units apart, so they pair at 1/(1+1).
    _session_, units = _fold(tmp_path, "abca.jsonl", [
        ("read", "src/a.py", _symbol("a", "alpha")),
        ("read", "src/b.py", _symbol("b", "beta")),
        ("read", "src/c.py", _symbol("c", "gamma")),
        ("read", "src/a.py", _symbol("a", "alpha")),
        ("read", "src/d.py", _symbol("d", "delta"))])
    assert [unit["path"] for unit in units] == [
        "src/a.py", "src/b.py", "src/c.py", "src/d.py"]
    assert units[0]["refs"] == ["s0/0.0", "s0/0.3"]        # both reads, one unit, one text
    pairs = variants.proximity_pairs(units)
    assert pairs[0, 3] == pytest.approx(1 / 2)
    # Every pair is the closest two events that made it, once: a is one event from b, b from c, the
    # second a from c and from d, and c is two events from d.
    assert sorted(pairs) == [(0, 1), (0, 2), (0, 3), (1, 2), (2, 3)]
    assert pairs[0, 1] == pytest.approx(1 / 2) and pairs[2, 3] == pytest.approx(1 / 3)
    assert len(set(pairs)) == len(pairs) == 5
    # No false neighbour: consolidation neither duplicates the text nor adds a pair of its own, and
    # the selection still charges A once.
    kept = variants.retained(list(units), "J")
    assert sorted(unit["path"] for unit in kept) == [
        "src/a.py", "src/b.py", "src/c.py", "src/d.py"]
    assert sum(1 for unit in kept if unit["path"] == "src/a.py") == 1
    refs = [ref for unit in kept for ref in unit["refs"]]
    assert len(refs) == len(set(refs))


def _corpus(tmp_path, cycles):
    """A synthetic corpus in the shape the fold reads: one directory per cycle (a task), one
    transcript per session (an attempt). `cycles` is `[(name, [(iid, steps), ...]), ...]` -- the
    sibling replay's `lines` shape, so the fold here is the loop an attested corpus goes through."""
    lines = []
    for name, sessions in cycles:
        run_dir = tmp_path / name
        run_dir.mkdir(parents=True, exist_ok=True)
        attempts = []
        for iid, steps in sessions:
            transcript = _session(run_dir, f"{iid}.jsonl", steps, root=tmp_path)
            attempts.append({"id": iid, "index": len(attempts), "root": str(tmp_path),
                             "transcript": os.path.basename(transcript)})
        lines.append({"task": name, "run_dir": str(run_dir), "attempts": attempts,
                      "resolved": None, "reply": None})
    return lines


def test_one_result_never_gives_its_symbols_an_order(tmp_path):
    # A single result returns three declarations. They share ONE read position, so the distance
    # between any two of them is 0 and no figure here may order them or split them: the unit is
    # what the budget charges and what a proposal cites, so it stays whole.
    grouped = ("def alpha():\n    return 1\ndef beta():\n    return 2\ndef gamma():\n    return 3\n"
               + "#" + "-" * 8_000 + "\n")
    _session_, units = _fold(tmp_path, "grouped.jsonl", [
        ("read", "src/many.py", grouped),
        ("read", "src/next.py", _symbol("n", "next") + "#" + "-" * 8_000 + "\n")])
    assert len(units) == 2
    assert len(variants._symbols(units[0])) == 3
    pairs, scores = variants.proximity_scores(units)
    # Three declarations in one result is ONE pair's worth of neighbourhood, never three: the pair
    # is between reads, so nothing here says alpha is nearer beta than it is gamma.
    assert sorted(pairs) == [(0, 1)] and pairs[0, 1] == pytest.approx(1 / 2)
    assert scores == [pytest.approx(1 / 2), pytest.approx(1 / 2)]
    # Selection honours the read as the group: the second read does not fit, and the first one is
    # kept with every declaration it returned and with its ref.
    kept = variants.retained(list(units), "J")
    assert [unit["path"] for unit in kept] == ["src/many.py"]
    assert variants._symbols(kept[0]) == variants._symbols(units[0])
    assert kept[0]["refs"] == ["s0/0.0"]


def test_two_sessions_are_two_read_orders_and_never_pool(tmp_path):
    # A neighbourhood is one session's read order. A read that closes one session never pairs with
    # the read that opens the next, whatever their declarations: pooling them would invent a
    # proximity the logs do not attest.
    lines = _corpus(tmp_path, [("cold", [("s0", [("read", "src/a.py", _symbol("a", "alpha"))]),
                                         ("s1", [("read", "src/b.py", _symbol("b", "beta"))])])])
    fold = variants.fold_cycles(lines, "J")
    per_session = fold["inputs_by_session"]
    assert [len(units) for units in per_session] == [1, 1]
    assert [variants.proximity_pairs(units) for units in per_session] == [{}, {}]
    # And the fold's own guard still holds: the variant saw exactly the inputs the product
    # consolidated, cycle by cycle.
    compared = variants.compare(lines, names=("A", "J"))
    assert compared["inputs_differing"] == 0
    assert compared["control_differs"] == 0


def test_a_session_with_no_signal_keeps_the_product_order(tmp_path):
    # Two declarations three read events apart, with reads that prove nothing between them:
    # nothing is near anything, so every score is 0 and the variant must return the product's own
    # order rather than invent one. The cap is exceeded, so this is a selection and not a render.
    _session_, units = _fold(tmp_path, "silent.jsonl", [
        ("read", "src/a.py", _symbol("a", "alpha") + "#" + "-" * 8_900 + "\n"),
        ("read", "src/g1.py", _filler(100)),
        ("read", "src/g2.py", _filler(100)),
        ("read", "src/b.py", _symbol("b", "beta") + "#" + "-" * 8_900 + "\n")])
    assert sum(unit_chars(unit) for unit in units) > BUDGET
    _pairs, scores = variants.proximity_scores(units)
    assert scores == [0, 0, 0, 0]
    today = variants.retained(list(units), "A")
    kept = variants.retained(list(units), "J")
    assert [unit["path"] for unit in kept] == [unit["path"] for unit in today]
    assert [unit["refs"] for unit in kept] == [unit["refs"] for unit in today]


def _near_lines(tmp_path, comment=None):
    """The ten-read session of the first test, as a corpus the fold reads -- optionally with a Code
    Memory Comment written just after the read of `src/a.py`, which is what joins reads into a
    group for the existing C variant."""
    steps = [("read", "src/x.py", _symbol("x", "exposed") + "#" + "-" * 7_940 + "\n"),
             ("read", "src/fill.py", _filler(7_000)),
             ("read", "src/a.py", _symbol("a", "alpha") + "#" + "-" * 560 + "\n")]
    if comment:
        steps.append(("comment", comment))
    steps += [("read", "src/b.py", _symbol("b", "beta") + "#" + "-" * 561 + "\n"),
              ("read", "src/c.py", _symbol("c", "gamma") + "#" + "-" * 560 + "\n"),
              ("read", "src/gap1.py", _filler(100)),
              ("read", "src/gap2.py", _filler(100)),
              ("read", "src/d.py", _symbol("d", "delta") + "#" + "-" * 562 + "\n"),
              ("read", "src/gap3.py", _filler(100)),
              ("read", "src/gap4.py", _filler(100))]
    return _corpus(tmp_path, [("cold", [("s0", steps)])])


def test_an_attached_comment_travels_with_its_read_and_is_rendered_once(tmp_path):
    # The comment the agent wrote after reading a.py rides on that read (the product's own rule).
    # Moving the read must move what was said about it, and must never render it twice: the render
    # is the product's, and the variant only decides which reads reach it.
    lines = _near_lines(tmp_path, comment="the alpha read")
    folds = {name: variants.fold_cycles(lines, name) for name in ("A", "J")}
    for name in ("A", "J"):
        cycle = folds[name]["cycles"][0]
        kept, consolidated = folds[name]["kept"][0], folds[name]["inputs"][0]
        refs = [ref for unit in kept for ref in unit["refs"]]
        assert len(refs) == len(set(refs)), name
        assert set(refs) <= {ref for unit in consolidated for ref in unit["refs"]}, name
        assert cycle["prompt"].count("the alpha read") == 1, name
        assert cycle["prompt"].count("def alpha") == 1, name
        assert sum(unit_chars(unit) for unit in kept) <= BUDGET, name
    # The comment is on a read of the cluster, so the selection that keeps the cluster keeps it,
    # once: a comment rides on a read, it is never detached from one nor rendered twice.
    carried = [unit for unit in folds["J"]["kept"][0]
               if [comment["text"] for comment in unit.get("comments") or ()] == ["the alpha read"]]
    assert [unit["path"] for unit in carried] == ["src/a.py"]
    assert "the alpha read" in folds["J"]["cycles"][0]["prompt"]


def test_a_session_that_fits_is_not_regrouped_for_the_render(tmp_path):
    # Every read fits the cap. Selection has nothing to select, so a variant that only reorders in
    # order to select must leave the render exactly as the control renders it: a presentation
    # regrouping at identical observations is not this variant's business (the ticket's line).
    lines = _corpus(tmp_path, [("cold", [("s0", [
        ("read", "src/a.py", _symbol("a", "alpha")),
        ("read", "src/b.py", _symbol("b", "beta")),
        ("read", "src/c.py", _symbol("c", "gamma")),
        ("read", "src/far.py", _symbol("f", "far")),
        ("read", "src/gap.py", _filler(100)),
        ("read", "src/gap2.py", _filler(100))])])])
    control = variants.fold_cycles(lines, "A")
    proximity = variants.fold_cycles(lines, "J")
    assert sum(unit_chars(unit) for unit in control["inputs"][0]) <= BUDGET
    assert [unit["path"] for unit in proximity["kept"][0]] == \
        [unit["path"] for unit in control["kept"][0]]
    assert proximity["cycles"][0]["prompt"] == control["cycles"][0]["prompt"]
    assert proximity["cycles"][0]["lost"] == control["cycles"][0]["lost"] == \
        {field: 0 for field in control["cycles"][0]["lost"]}


def test_a_group_too_large_for_the_cap_stops_at_a_read_and_never_splits_it(tmp_path):
    # Three reads: a pair near each other, each larger than the room the other leaves, and a third
    # read too far away to be in their neighbourhood. The cap is the product's, so a group the cap
    # cannot hold is cut BETWEEN reads, never inside one, and the small read after the break is not
    # slipped in ahead of it.
    _session_, units = _fold(tmp_path, "toobig.jsonl", [
        ("read", "src/a.py", _symbol("a", "alpha") + "#" + "-" * 10_000 + "\n"),
        ("read", "src/b.py", _symbol("b", "beta") + "#" + "-" * 10_000 + "\n"),
        ("read", "src/gap1.py", _filler(100)),
        ("read", "src/gap2.py", _filler(100)),
        ("read", "src/c.py", _symbol("c", "gamma"))])
    assert [unit["path"] for unit in units] == [
        "src/a.py", "src/b.py", "src/gap1.py", "src/gap2.py", "src/c.py"]
    assert variants.proximity_scores(units)[1] == [
        pytest.approx(1 / 2), pytest.approx(1 / 2), 0, 0, 0]
    assert unit_chars(units[0]) + unit_chars(units[1]) > BUDGET
    kept = variants.retained(list(units), "J")
    # The cap cuts the group between its two reads and keeps the first one whole: same content,
    # its own ref, and neither the second read nor the small one after the break is rescued.
    assert [unit["path"] for unit in kept] == ["src/a.py"]
    assert kept[0]["content"] == units[0]["content"]
    assert {ref for unit in kept for ref in unit["refs"]} == {"s0/0.0"}
    assert sum(unit_chars(unit) for unit in kept) <= BUDGET


def test_the_report_measures_the_proximity_variant_apart_from_the_a_g_table(tmp_path):
    # #130 owns the A-G comparison and its published document. J is measured beside it, with the
    # same guard the table runs, and it must not become an eighth row.
    lines = _near_lines(tmp_path)
    document = variants.report(lines)
    assert variants.VARIANTS == ("A", "B", "C", "D", "E", "F", "G")
    assert variants.SEPARATE == ("H", "I")
    assert variants.PROXIMITY == ("J",)
    assert set(document["totals"]) == set(variants.VARIANTS)
    for cycle in document["cycles"]:
        assert set(cycle["variants"]) == set(variants.VARIANTS)
    near = document["proximity"]
    assert near["variant"] == "J" and near["name"] == variants.NAMES["J"]
    cycle = near["cycles"][0]
    # Four local pairs in this session, all between reads: two adjacent and two two events apart.
    assert cycle["pairs"] == 4
    assert cycle["weights"] == {"1/(1+1)": 2, "1/(1+2)": 2}
    assert cycle["reads_in_a_pair"] == 4
    # What the variant keeps that the control does not: b and c, with their symbols; and it loses
    # nothing the control kept. Both sides render, so the prompt volume is a measurement.
    assert cycle["gained"]["observations"] == 2 and cycle["gained"]["symbols"] == 2
    # What it costs: the control kept one read of a file that declares nothing, and J drops it.
    # The observation is lost, and no symbol goes with it -- which is the whole of the trade.
    assert cycle["lost"]["observations"] == 1 and cycle["lost"]["symbols"] == 0
    assert [row["path"] for row in cycle["before"]] == ["src/x.py", "src/fill.py", "src/a.py"]
    assert cycle["control"]["prompt_chars"] > 0 and cycle["proximity"]["prompt_chars"] > 0
    assert [row["path"] for row in cycle["after"]] == ["src/a.py", "src/b.py", "src/c.py",
                                                       "src/x.py"]
    # The same proof check the table runs: nothing J dropped is citable, and it resolves no symbol
    # the digest would not.
    assert near["guard"]["violations"] == []
    assert near["guard"]["dropped_refs_resolving"] == 0
    assert near["guard"]["resolved_more_than_the_digest_would"] == 0
    assert near["examples"] and near["examples"][0]["cycle"] == cycle["cycle"]
    # No merit claim travels with the figures.
    assert "not a better Code Memory" in near["limits"]
    assert "no token was measured" in near["limits"]


def test_comment_groups_are_measured_against_proximity_on_the_same_observations(tmp_path):
    # #192 asks for chronology, comment groups and local proximity on the SAME observations, and
    # for the comments' contribution measured apart rather than asserted. C is folded here beside A
    # and J: what comment grouping alone recovers, what proximity recovers, and which refs the two
    # share -- so a reader can see whether proximity is picking up what the comments already named.
    document, measured, _lines = _published_measurement(tmp_path)
    near = measured["proximity"]
    block = near["comment_groups"]
    assert block["variant"] == "C" and block["name"] == variants.NAMES["C"]
    assert block["against"] == {"variant": "J", "name": variants.NAMES["J"]}
    # The four cycles that carry no comment joining two reads: C is the control there, so the
    # comment grouping recovers nothing and keeps the chronology's own refs. Whether C and J
    # agree is a different question, and the block answers it per cycle.
    for cycle in block["cycles"][:4]:
        assert cycle["groups"] == 0 and cycle["largest_group"] == 0
        assert cycle["comment_groups"]["kept"] == cycle["control"]["kept"]
    assert [cycle["same_refs"] for cycle in block["cycles"]] == [False, False, True,
                                                                True, False]
    assert block["totals"]["cycles_differing"] == 3
    # The cycle where a comment does join two reads of one call series: C keeps the group the
    # comment names (a and c), J keeps the group proximity finds (`c`, `a`, and `b`, which no
    # comment mentions), and the two are not the same selection.
    grouped = block["cycles"][4]
    assert grouped["groups"] == 1 and grouped["largest_group"] == 2
    assert grouped["comment_groups"]["kept"]["observations"] == 2
    assert grouped["comment_groups"]["kept"]["symbols"] == 2
    assert grouped["proximity"]["kept"]["observations"] == 3
    assert grouped["same_refs"] is False
    assert grouped["recovered"] == {
        "comment_groups": ["s0/0.2"], "proximity": ["s0/0.2", "s0/0.3"],
        "shared": ["s0/0.2"], "comment_groups_only": [], "proximity_only": ["s0/0.3"]}
    # Totalled, the two contributions stay apart: the comments recover one observation here, and
    # proximity five more that no comment names -- which is the measurement, not a claim of merit.
    totals = block["totals"]
    assert totals["cycles"] == 5 and totals["groups"] == 1
    assert totals["reads_with_a_comment"] == 2
    assert totals["recovered"] == {"comment_groups": 1, "proximity": 6, "shared": 1,
                                  "comment_groups_only": 0, "proximity_only": 5}
    # C's own cost, in the product's own render: what the group costs the prompt.
    assert totals["control"]["prompt_chars"] == 29_778
    assert totals["comment_groups"]["prompt_chars"] == 30_017
    assert totals["proximity"]["prompt_chars"] == 30_878
    assert totals["prompt_chars"] == {"comment_groups": 239, "proximity": 1_100}
    # And the comment section itself, measured on each arm's render: the cost of the comments a
    # selection carries, which is the half a comment measurement can settle without a model.
    assert totals["comment_section_chars"] == {"control": 874, "comment_groups": 1_076,
                                              "proximity": 1_076}
    assert "not a claim" in block["limits"]


def test_the_published_a_g_document_projects_no_proximity_figure(tmp_path):
    # The committed report.json is #130's, and a reader of it must not find J there: the published
    # shape projects A-G explicitly, so adding J to the diagnostic document adds no byte to it.
    lines = _near_lines(tmp_path)
    measured = variants.report(lines, source={"kind": "fixtures", "synthetic": True,
                                              "cycles": 1, "sessions": 1})
    presence = {"attempts": 0, "transcripts_present": 0, "transcripts_missing": 0,
                "roots_present": 0, "roots_missing": 0}
    fixture = os.path.join(_TESTS, "fixtures", "digest-variants-cycles.json")
    manifest = os.path.join(_REPO, "docs", "benchmark", "vibe-20261206", "manifest.json")
    published = variants.published(measured, presence, fixture, manifest)
    assert "proximity" not in published
    assert set(published["totals"]) == set(variants.VARIANTS)
    assert published["separate"] == ["H", "I"]


_FIXTURES_192 = os.path.join(_TESTS, "fixtures", "digest-proximity-192-cycles.json")


def _published_measurement(tmp_path):
    """The four declared cycles of #192, folded through the one replay path and reported."""
    document = variants.load_fixtures(_FIXTURES_192)
    lines = variants.materialise(document, tmp_path / "corpus")
    measured = variants.report(lines, source={"kind": "fixtures", "synthetic": True,
                                             "cycles": len(document["cycles"]),
                                             "sessions": sum(len(cycle["sessions"])
                                                             for cycle in document["cycles"])})
    return document, measured, lines


def test_the_committed_fixture_reproduces_the_page_s_before_after(tmp_path):
    # The page docs/benchmark/digest-proximity-192/README.md quotes these figures, and this test is
    # what makes them a measurement rather than a claim. A figure that moves means the harness or
    # the render changed, and the page has to move with it.
    document, measured, lines = _published_measurement(tmp_path)
    assert set(document["cases"]) == {
        "A/B/C read one after the other, D read far from them, and a comment on A",
        "one result exposing three declarations, moved as one read",
        "two declaring reads three events apart: no signal, no reordering",
        "a session that fits the cap: no selection, no regrouped render",
        "a comment joins two reads of one call series: the grouping #130 already measures, "
        "contrasted with proximity on the same observations"}
    near = measured["proximity"]
    assert near["totals"]["cycles"] == 5 and near["totals"]["pairs"] == 12
    assert near["totals"]["reads_in_a_pair"] == 12
    assert near["totals"]["control"]["symbols"] == 8
    assert near["totals"]["proximity"]["symbols"] == 16
    assert near["totals"]["gained"] == {"observations": 6, "refs": 6, "symbols": 8,
                                       "extract_chars": 202}
    assert near["totals"]["lost"] == {"observations": 3, "refs": 3, "symbols": 0,
                                     "extract_chars": 47_740}
    # Every prompt volume here is measured on the prompt the product renders TODAY, #221's adopted
    # delivery header and #220's qualified-symbol instruction included: the two arms shift by the
    # same amount, so the difference this variant is about is the difference below and nothing else.
    assert near["totals"]["control"]["prompt_chars"] == 29_778
    assert near["totals"]["proximity"]["prompt_chars"] == 30_878
    assert [(cycle["control"]["prompt_chars"], cycle["proximity"]["prompt_chars"])
            for cycle in near["cycles"]] == [(5_875, 6_146), (5_464, 5_820), (6_140, 6_140),
                                             (6_593, 6_593), (5_706, 6_179)]
    # The proof contract, unchanged: nine refs J dropped, none of them citable, and not one
    # symbol resolved that the digest would refuse.
    assert near["guard"]["violations"] == []
    assert near["guard"]["dropped_refs"] == 9
    assert near["guard"]["dropped_refs_resolving"] == 0
    assert near["guard"]["resolved_more_than_the_digest_would"] == 0
    first = near["cycles"][0]
    assert [row["path"] for row in first["before"]] == ["src/bulk.py", "src/a.py"]
    assert [row["path"] for row in first["after"]] == ["src/b.py", "src/a.py", "src/c.py"]
    # The two cycles with a signal select; the two without one are the control byte for byte,
    # render included -- a regrouping at identical observations is not what this variant does.
    for index in (2, 3):
        cycle = near["cycles"][index]
        assert cycle["control"] == cycle["proximity"]
        assert cycle["gained"]["observations"] == 0 and cycle["lost"]["observations"] == 0
    # The comment the reader wrote rides the read it was attached to, all the way into the render,
    # and the render still shows it once: the variant moves reads, it never re-renders them.
    fold = variants.fold_cycles(lines, "J")
    kept = fold["kept"][0]
    assert [(unit["path"], [comment["text"] for comment in unit.get("comments") or ()])
            for unit in kept] == [("src/b.py", []), ("src/a.py", ["the alpha read"]),
                                  ("src/c.py", [])]
    assert fold["cycles"][0]["prompt"].count("the alpha read") == 1
