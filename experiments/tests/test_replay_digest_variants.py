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
from tokeneconomizer.knowledge.stage import Knowledge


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


def _session(tmp_path, name, steps, message="read the files", root=None):
    """A Claude-style transcript: one prompt, then the given steps in order. A step is
    `("read", rel, content)`, `("reads", [(rel, content), ...])` for one parallel series, or
    `("comment", text)` for a reply the digest attaches as a Knowledge Comment. `root` is the
    checkout the reads are written into, `tmp_path` the directory holding the transcript."""
    root = tmp_path if root is None else root
    events = [{"type": "user", "message": {"content": message}}]
    for n, step in enumerate(steps):
        if step[0] == "read":
            events += _read_call(f"r{n}", _write(root, step[1], step[2]), step[2])
        elif step[0] == "reads":
            events += _parallel_call([(_write(root, rel, content), content)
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


def _corpus(tmp_path, cycles, root=None):
    """A synthetic corpus in the shape the fold reads: one directory per cycle (a task), one
    transcript per session (an attempt). `cycles` is `[(name, [(iid, steps), ...]), ...]`.

    This is the sibling replay's `lines` shape on purpose -- `task_line`/`attempt_ref` call it the
    same five facts whichever source produced them -- so a fixture fold and a corpus fold are one
    code path, not two.
    """
    root = str(root if root is not None else tmp_path)
    lines = []
    for name, sessions in cycles:
        run_dir = tmp_path / name
        run_dir.mkdir(parents=True, exist_ok=True)
        attempts = []
        for iid, steps in sessions:
            transcript = _session(run_dir, f"{iid}.jsonl", steps, root=root)
            attempts.append({"id": iid, "index": len(attempts), "root": root,
                             "transcript": os.path.basename(transcript)})
        lines.append({"task": name, "run_dir": str(run_dir), "attempts": attempts,
                      "resolved": None, "reply": None})
    return lines


def test_a_cycle_that_fits_drops_nothing_under_any_variant(tmp_path):
    lines = _corpus(tmp_path, [("cold", [("s0", [("read", "src/a.py", "a" * 400),
                                                ("read", "src/b.py", "b" * 400)])]),
                               ("warm", [("s1", [("read", "src/c.py", "c" * 400)])])])
    folds = variants.compare(lines)["folds"]
    for name in variants.VARIANTS:
        assert [cycle["lost"]["observations"] for cycle in folds[name]["cycles"]] == [0, 0], name
        assert folds[name]["cycles"][0]["kept"]["observations"] == 2
    # Nothing dropped means nothing to recover: every variant is today's digest, cycle by cycle.
    for name in variants.VARIANTS[1:]:
        assert [cycle["kept"] for cycle in folds[name]["cycles"]] == \
            [cycle["kept"] for cycle in folds["A"]["cycles"]]


def test_every_variant_reconciles_kept_lost_and_recovered(tmp_path):
    lines = _corpus(tmp_path, [("cold", [("s0", [("read", "src/big.py", "x" * 15_900),
                                                ("read", "src/small.py", "y" * 900)])]),
                               ("warm", [("s1", [("read", "src/small.py", "y" * 900),
                                                 ("read", "src/big.py", "x" * 15_900)])])])
    folds = variants.compare(lines)["folds"]
    for name in variants.VARIANTS:
        for cycle in folds[name]["cycles"]:
            for field in ("observations", "refs", "symbols", "extract_chars"):
                assert cycle["kept"][field] + cycle["lost"][field] == \
                    cycle["consolidated"][field], (name, field)
            # Recovered is what this variant kept that the control did not: never negative, and
            # always part of what it kept.
            for field in ("observations", "refs", "symbols", "extract_chars"):
                assert 0 <= cycle["recovered"][field] <= cycle["kept"][field], (name, field)
    assert folds["A"]["cycles"][0]["recovered"] == {field: 0 for field in variants.RECOVERED}


def test_the_prompt_is_re_rendered_by_the_product_and_deduplicates_the_catalogue(tmp_path):
    # Two sessions read the SAME version of one file: the catalogue shows that code once and
    # keeps both refs, so the rendered prompt is smaller than the retained volume it speaks for
    # (trap 5) -- and it is the product's render, since every section header it defines is there.
    code = "def read(self):\n    return 1\n"
    lines = _corpus(tmp_path, [("cold", [("s0", [("read", "src/store.py", code)])]),
                               ("warm", [("s1", [("read", "src/store.py", code)])])])
    fold = variants.fold_cycles(lines, "A")
    last = fold["cycles"][-1]
    assert last["digest_chars"] > 0 and last["prompt_chars"] > 0
    assert "def read" in last["prompt"]
    assert [name for name, _header in variants.SECTIONS
            if _header in last["prompt"]] == ["sessions", "excerpts", "comments", "signals"]
    read_entry = json.loads(last["prompt"].split(variants.EXCERPTS_HEADER)[1].split(
        variants.COMMENTS_HEADER)[0])
    assert len(read_entry) == 1 and read_entry[0]["counts"] == {"reads": 2, "sessions": 2}
    assert len(read_entry[0]["refs"]) == 2
    # The two sessions retained the same code twice; the prompt shows it once.
    assert last["digest_chars"] > len(read_entry[0]["text"])


def test_the_cold_start_is_the_first_cycle_and_later_cycles_are_named(tmp_path):
    lines = _corpus(tmp_path, [("cold", [("s0", [("read", "src/a.py", "a" * 400)])]),
                               ("warm", [("s1", [("read", "src/b.py", "b" * 400)])]),
                               ("late", [("s2", [("read", "src/c.py", "c" * 400)])])])
    fold = variants.fold_cycles(lines, "A")
    assert [cycle["cold_start"] for cycle in fold["cycles"]] == [True, False, False]
    assert [cycle["window"] for cycle in fold["cycles"]] == [1, 2, 3]
    report = variants.report(lines)
    assert report["cold_start"]["cycles"] == 1 and report["later"]["cycles"] == 2
    assert report["cold_start"]["prompt_chars"] > 0
    assert report["later"]["prompt_chars"] > report["cold_start"]["prompt_chars"]


def test_no_variant_makes_a_dropped_ref_citable(tmp_path):
    # The refusal guard (#130, AC bullet 7): whatever a variant drops must be out of ITS digest,
    # because `Digest.evidence` -- not `_shown` -- is what decides whether a proposal may cite it.
    lines = _corpus(tmp_path, [("cold", [("s0", [("read", "src/big.py", "x" * 15_900),
                                                ("read", "src/small.py", "y" * 900)])])])
    folds = variants.compare(lines)["folds"]
    for name in variants.VARIANTS:
        guard = variants.refusal_guard(lines, folds, name)
        assert guard["dropped_refs"] == 1, name            # one of the two reads was dropped
        assert guard["dropped_refs_resolving"] == 0, name
        assert guard["violations"] == [], name
        assert guard["symbols_checked"] > 0, name


def test_no_variant_resolves_a_symbol_the_digest_would_not(tmp_path):
    # Recovery may change WHICH units a proposal can cite, never whether a given unit proves what
    # it did not: a symbol the full material refuses stays refused under every variant.
    code = "def read(self):\n    return 1\ndef write(self):\n    return 2\n"
    lines = _corpus(tmp_path, [("cold", [("s0", [("read", "src/store.py", code)])])])
    folds = variants.compare(lines)["folds"]
    for name in variants.VARIANTS:
        guard = variants.refusal_guard(lines, folds, name)
        assert guard["resolved_more_than_the_digest_would"] == 0, name
        # Two declarations, their short forms (the same here) and one name nothing declares:
        # the refusal side has to be asked, or the check only ever confirms what resolves.
        assert guard["symbols_checked"] == 3 * 1, name
    digest = folds["A"]["digest"]
    stage = Knowledge("store", runner=None, model="replay")
    stage.digest = digest
    stage.workspace = str(tmp_path)
    ref = digest.sessions[0]["units"][0]["refs"][0]
    assert stage._admit({"id": "m", "claim": "the store reads",
                         "sources": [{"ref": ref, "symbol": "read"}]})[0] is True


def test_a_stale_proof_stays_unadmittable_under_every_variant(tmp_path):
    # A variant can keep a unit today's retention would drop, so it can put more proofs in front of
    # admission -- and admission must still refuse every one whose code moved after the read. The
    # file read in both cycles recurs, so B and F rank it first in the saturating one.
    code = "def read(self):\n    return 1\n"
    lines = _corpus(tmp_path, [("cold", [("s0", [("read", "src/store.py", code)])]),
                               ("warm", [("s1", [("read", "src/big.py", "x" * 15_960),
                                                 ("read", "src/store.py", code)])])])
    folds = variants.compare(lines)["folds"]
    _write(tmp_path, "src/store.py", code + "# moved after the read\n")
    verdicts = {}
    for name in variants.VARIANTS:
        digest = folds[name]["digest"]
        stage = Knowledge("store", runner=None, model="replay")
        stage.digest = digest
        stage.workspace = str(tmp_path)
        verdicts[name] = []
        for session in digest.sessions:
            for unit in session["units"]:
                for ref in unit["refs"]:
                    admitted, reason = stage._admit(
                        {"id": f"m-{name}-{ref}", "claim": "the store reads",
                         "sources": [{"ref": ref}]})
                    verdicts[name].append((unit["path"], admitted, reason))
    for name in variants.VARIANTS:
        moved = [result for result in verdicts[name] if result[0] == "src/store.py"]
        assert moved, name
        assert all(result[1:] == (False, "stale-proof") for result in moved), name
    # The guard counts what a variant kept that no longer verifies; it is a measurement, and the
    # admission above is what enforces it.
    assert variants.refusal_guard(lines, folds, "A")["stale_kept"] == 1
    # Keeping a proof is not proving it: the variant that ranks the moved file first keeps it and
    # still cannot admit it, while the untouched file it dropped is admitted by the control.
    assert [result for result in verdicts["A"] if result[0] == "src/big.py"] == \
        [("src/big.py", True, "admitted")]
    assert any(result[0] == "src/store.py" for result in verdicts["B"])
