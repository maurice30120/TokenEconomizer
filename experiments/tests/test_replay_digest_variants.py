"""Focused tests for the digest selection variant comparison (#130).

`replay_digest_variants` asks one question of a session's consolidated observations: if the
Code Memory Digest ordered them another way -- by recurrence, by group, by comprehension signal, by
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

import pytest

_TESTS = os.path.dirname(os.path.abspath(__file__))
_SCRIPTS = os.path.join(os.path.dirname(_TESTS), "scripts")
_FIXTURES = os.path.join(_TESTS, "fixtures", "digest-variants-cycles.json")
_REPO = os.path.dirname(os.path.dirname(_TESTS))
_MANIFEST = os.path.join(_REPO, "docs", "benchmark", "vibe-20261206", "manifest.json")
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

import replay_digest_variants as variants
import replay_vibe_digest as replay
from tokeneconomizer.code_memory.digest import BUDGET, Digest, session_unit, unit_chars
from tokeneconomizer.code_memory.stage import CodeMemory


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
    returns several reads, which is the shape a Code Memory Comment can join into a group."""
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


def _session(tmp_path, name, steps, message="read the files", root=None, at=None):
    """A Claude-style transcript: one prompt, then the given steps in order. A step is
    `("read", rel, content)`, `("reads", [(rel, content), ...])` for one parallel series, or
    `("comment", text)` for a reply the digest attaches as a Code Memory Comment. `root` is the
    checkout the reads are written into, `tmp_path` the directory holding the transcript, and
    `at` the ISO time the prompt was emitted -- the ONE thing that decides where a session
    lands in the eight-session window, which is why a case about the window has to set it."""
    root = tmp_path if root is None else root
    prompt = {"type": "user", "message": {"content": message}}
    if at is not None:
        prompt["timestamp"] = at
    events = [prompt]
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
        for entry in sessions:
            iid, steps = entry[0], entry[1]
            at = entry[2] if len(entry) > 2 else None
            transcript = _session(run_dir, f"{iid}.jsonl", steps, root=root, at=at)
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
    stage = CodeMemory("store", runner=None, model="replay")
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
    # A comment would not move a symbol proof: the declaration's own tokens are what it hashes,
    # so the change that stales it has to be code the declaration holds.
    _write(tmp_path, "src/store.py", code.replace("return 1", "return 2"))
    verdicts = {}
    for name in variants.VARIANTS:
        digest = folds[name]["digest"]
        stage = CodeMemory("store", runner=None, model="replay")
        stage.digest = digest
        stage.workspace = str(tmp_path)
        verdicts[name] = []
        for session in digest.sessions:
            for unit in session["units"]:
                for ref in unit["refs"]:
                    # `src/big.py` declares nothing -- it is filler that fills the cap -- so only
                    # the module can be cited by declaration; it is the one that moves.
                    source = {"ref": ref}
                    if unit["path"] == "src/store.py":
                        source["symbol"] = "read"
                    admitted, reason = stage._admit(
                        {"id": f"m-{name}-{ref}", "claim": "the store reads",
                         "sources": [source]})
                    verdicts[name].append((unit["path"], admitted, reason))
    for name in variants.VARIANTS:
        moved = [result for result in verdicts[name] if result[0] == "src/store.py"]
        assert moved, name
        assert all(result[1:] == (False, "stale-proof") for result in moved), name
    # The guard counts what a variant kept that no longer verifies; it is a measurement, and the
    # admission above is what enforces it.
    assert variants.refusal_guard(lines, folds, "A")["stale_kept"] == 1
    # Keeping a proof is not proving it: the variant that ranks the moved module first keeps it
    # and still cannot admit it. The filler beside it is never admittable -- it declares nothing,
    # so there is no declaration for a citation to name -- and that refusal is its own (#192).
    assert [result for result in verdicts["A"] if result[0] == "src/big.py"] == \
        [("src/big.py", False, "symbol-needed")]
    assert any(result[0] == "src/store.py" for result in verdicts["B"])


def test_H_and_I_are_reported_apart_from_the_A_G_table(tmp_path):
    # H changes the render and I needs a product change, so neither is an eighth row: the report
    # keeps them under their own keys and the comparison keeps seven variants (#130).
    code = "def read(self):\n    return 1\ndef write(self):\n    return 2\n"
    lines = _corpus(tmp_path, [("cold", [("s0", [("reads", [("src/store.py", code),
                                                            ("src/other.py", "def go():\n"
                                                                            "    return 0\n")]),
                                                ("comment", "the store reads and writes")])]),
                               ("warm", [("s1", [("read", "src/big.py", "x" * 15_960),
                                                 ("read", "src/store.py", code)])])])
    document = variants.report(lines)
    assert document["separate"] == ["H", "I"]
    assert set(document["totals"]) == set(variants.VARIANTS)
    for cycle in document["cycles"]:
        assert set(cycle["variants"]) == set(variants.VARIANTS)
    assert set(document["slimming"]) == {"what", "cycles", "total"}
    assert document["slimming"]["total"]["prompt_chars"] == document["totals"]["A"]["prompt_chars"]
    # The one slimming this harness can render is the comments section: the product's own renderer
    # on a digest whose units carry none, measured, not estimated.
    assert document["slimming"]["total"]["comments_not_rendered"] > 0
    assert document["slimming"]["total"]["sections"]["comments"] > 0
    # `indent_chars` is a published counter and stays one, and it measures ZERO today: the product's
    # proposal render is compact JSON, so there is no `json.dumps(..., indent=1)` indentation left
    # to remove -- H has no indentation saving to report on this render. Pinned as the measured
    # value rather than as a threshold: a non-zero figure here would mean the render went back to an
    # indented form, and the page's H section would be describing a saving that no longer exists.
    assert document["slimming"]["total"]["indent_chars"] == 0
    assert document["symbolic_split"]["status"] == "projection"
    assert document["symbolic_split"]["total"]["recoverable_extract_chars"] >= 0
    assert document["symbolic_split"]["total"]["dropped_declarations"] >= 1


def test_materialise_builds_a_foldable_corpus_from_the_committed_fixtures(tmp_path):
    # The committed fixture is the spec's edge cases, declared, not recorded: a run output would
    # never be committed here. What is pinned is that the adapter turns it into a corpus the
    # product folds, and that the four cases the ticket names are in it.
    document = variants.load_fixtures(_FIXTURES)
    assert set(document["cases"]) >= {"short sessions", "a single-session cold start",
                                      "a session that saturates the cap",
                                      "a cycle where nothing is dropped"}
    lines = variants.materialise(document, tmp_path / "corpus")
    assert len(lines) == len(document["cycles"])
    assert all(line["attempts"] for line in lines)
    assert all(os.path.isfile(os.path.join(line["run_dir"], attempt["transcript"]))
               for line in lines for attempt in line["attempts"])
    folds = variants.compare(lines)["folds"]
    # The fixture really does exercise both sides of #122 story 12: a cycle that fits and one that
    # saturates, and a saturating one where a variant recovers what the product drops.
    assert any(cycle["lost"]["observations"] == 0 for cycle in folds["A"]["cycles"])
    assert any(cycle["lost"]["observations"] > 0 for cycle in folds["A"]["cycles"])
    assert any(cycle["recovered"]["observations"] > 0
               for cycle in folds["F"]["cycles"]), "no variant recovers anything"
    assert any(cycle["consolidated"]["observations"] > 2 for cycle in folds["A"]["cycles"])


def test_the_command_line_publishes_one_document_on_the_committed_fixtures(tmp_path):
    out = tmp_path / "out"
    assert variants.main(["--fixtures", _FIXTURES, "--workdir", str(tmp_path / "corpus"),
                          "--out", str(out)]) == 0
    text = (out / "report.json").read_text(encoding="utf-8")
    document = json.loads(text)
    assert document["absence"] is None and document["source"]["synthetic"] is True
    assert set(document["totals"]) == set(variants.VARIANTS)
    assert document["inputs"]["differing"] == 0
    assert document["control_differs_from_the_product"] == 0
    # Counters and examples only: the document carries paths, refs and characters, never the code
    # or the messages the sessions held.
    assert "return 1" not in text and "read the files" not in text
    assert document["examples"]


def test_a_corpus_without_its_traces_is_a_named_absence_never_a_zero(tmp_path):
    # The attested manifest is in git and its traces are not (#129 AC4), so a clean checkout can
    # name exactly what is missing -- and must not publish an A-G table over nothing, where every
    # counter would read as work a variant avoided.
    out = tmp_path / "out"
    with pytest.raises(SystemExit) as exit_info:
        variants.main(["--manifest", _MANIFEST, "--root", str(tmp_path / "absent"),
                       "--out", str(out)])
    document = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert document["absence"]["missing_transcripts"] == 28
    assert document["absence"]["missing_roots"] == 28
    assert document["cycles"] == [] and document["totals"] == {}
    assert document["slimming"] is None and document["symbolic_split"] is None
    message = str(exit_info.value)
    assert "28 of 28 attested transcripts" in message
    assert "TE_KEEP_WORKSPACES=1" in message


def test_the_prompt_volume_says_what_it_leaves_out(tmp_path):
    # The fold runs no proposer, so it admits nothing and the catalogue section is empty in every
    # variant: the volume published is the digest's cost, and the report has to say so rather than
    # let a reader take it for a prompt a paid tick ever sent.
    lines = _corpus(tmp_path, [("cold", [("s0", [("read", "src/a.py", "a" * 400)])])])
    document = variants.report(lines)
    assert document["prompt_volume"]["catalogue_entries"] == 0
    assert "catalogue" in document["prompt_volume"]["excludes"]
    assert "tokens" in document["prompt_volume"]["read_as"]


def test_a_window_that_overflows_says_what_it_dropped_and_what_it_still_holds(tmp_path):
    # #130's other selection, the one no variant touches: `Digest.absorb` keeps the eight newest
    # sessions by the emission time of their newest real user message. A corpus whose window
    # overflows is the only place that shows, and this one shows the two things a table of totals
    # would hide: what left, and the fact that the session which left need not be the one folded
    # first -- a session dated older than the rest leaves on arrival, however late it was folded.
    sessions = [(f"s{n}", [("read", f"src/f{n}.py", f"# {n}\n" * 8)], f"2026-12-10T09:0{n}:00Z")
                for n in range(8)]
    sessions.append(("late", [("read", "src/late.py", "# late\n" * 8)],
                     "2026-12-10T08:59:00Z"))
    lines = _corpus(tmp_path, [("nine", sessions)])
    fold = variants.fold_cycles(lines, "A")
    cycle = fold["cycles"][0]
    assert cycle["window"] == 8, "the fixture did not overflow the window"
    assert cycle["window_dropped"]["sessions"] == ["late"], (
        "the window dropped the wrong session: it keeps the newest by message time, and a session "
        "folded last with older messages is the one that goes")
    dropped = cycle["window_dropped"]["material"]
    assert dropped["observations"] == 1 and dropped["extract_chars"] > 0
    # `kept` is retention's answer over all nine sessions; `in_window` is what the prompt could
    # cite, and the two differ by exactly what the window dropped.
    assert cycle["kept"]["observations"] == cycle["in_window"]["observations"] + 1
    assert cycle["kept"]["chars"] == cycle["in_window"]["chars"] + dropped["chars"]


def test_the_committed_fixture_overflows_the_window_and_names_what_it_drops(tmp_path):
    # The published case: a fixture cycle long enough to force an eviction, so the page measures
    # the window instead of stating that it is never reached.
    document = variants.load_fixtures(_FIXTURES)
    assert "a cycle whose sessions overflow the eight-session window" in document["cases"]
    lines = variants.materialise(document, tmp_path / "corpus")
    fold = variants.fold_cycles(lines, "A")
    overflowing = [cycle for cycle in fold["cycles"] if cycle["window_dropped"]["sessions"]]
    assert overflowing, "no cycle of the committed fixture drops a session"
    cycle = overflowing[-1]
    assert cycle["window"] == 8
    assert len(cycle["sessions"]) >= 9, "the overflowing cycle must fold at least nine sessions"
    assert cycle["window_dropped"]["material"]["observations"] > 0
    assert cycle["in_window"]["observations"] < cycle["kept"]["observations"]


def test_novelty_remembers_the_entire_previous_prompt(tmp_path):
    old = "x" * 15_900
    lines = _corpus(tmp_path, [
        ("cold", [("s0", [("read", "src/old.py", old)])]),
        ("middle", [("s1", [("read", "src/middle.py", "middle")])]),
        ("saturated", [("s2", [("read", "src/old.py", old),
                                 ("read", "src/new.py", "y" * 900)])]),
    ])
    fold = variants.fold_cycles(lines, "E")
    assert "src/old.py" in fold["cycles"][1]["prompt"]
    # The latest proposal already carried old.py, though the middle cycle did not read it.
    # When the next session overflows, the genuinely new observation gets the budget first.
    assert _names(fold["kept"][2]) == ["src/new.py"]


def test_a_valid_dropped_proof_is_measured_but_not_citable(tmp_path):
    lines = _corpus(tmp_path, [("cold", [("s0", [
        ("read", "src/big.py", "x" * 15_900),
        ("read", "src/small.py", "y" * 900),
    ])])])
    folds = variants.compare(lines)["folds"]
    guard = variants.refusal_guard(lines, folds, "A")
    assert guard["dropped_refs"] == 1
    assert guard["dropped_refs_resolving"] == 0
    assert guard["dropped_refs_valid"] == 1
    assert guard["dropped_refs_valid_fraction"] == 1.0
    assert guard["dropped_validity"][0]["valid"] == 1
    _write(tmp_path, "src/small.py", "changed after the read")
    guard = variants.refusal_guard(lines, folds, "A")
    assert guard["dropped_refs_valid"] == 0
    assert guard["dropped_refs_valid_fraction"] == 0.0


def test_a_missing_checkout_does_not_make_dropped_proofs_invalid(tmp_path):
    root = tmp_path / "checkout"
    lines = _corpus(tmp_path / "traces", [("cold", [("s0", [
        ("read", "src/big.py", "x" * 15_900),
        ("read", "src/small.py", "y" * 900),
    ])])], root=root)
    lines += _corpus(tmp_path / "more-traces", [("warm", [("s1", [
        ("read", "src/big.py", "x" * 15_900),
        ("read", "src/small.py", "y" * 900),
    ])])], root=tmp_path / "available")
    folds = variants.compare(lines)["folds"]
    root.rename(tmp_path / "unavailable")
    guard = variants.refusal_guard(lines, folds, "A")
    assert guard["dropped_refs"] == 2
    assert guard["dropped_refs_unverifiable"] == 1
    assert guard["dropped_refs_valid"] == 1
    assert guard["stale_kept"] is None
    assert guard["dropped_refs_valid_fraction"] is None
    assert guard["dropped_validity"][0]["valid_fraction"] is None
    assert guard["dropped_validity"][0]["unavailable_reason"]


@pytest.mark.parametrize("variant", "EFG")
def test_last_render_distinguishes_declarations_on_one_version(tmp_path, variant):
    import replay_symbolic_variants as fixture
    code = "def first():\n    return '" + "a"*8200 + "'\n\n" + \
           "def second():\n    return '" + "b"*8200 + "'\n"
    def attempt(name, offsets):
        return {"name": name, "hosts": ["pi"], "calls": [
            {"kind": "read", "path": "pair.py", "window": [offset, 2]}
            for offset in offsets]}
    sessions = fixture.materialise({"files": {"pair.py": code}, "sessions": [
        attempt("first", [1]), attempt("middle", []), attempt("both", [1, 4]),
        *[attempt(f"empty{i}", []) for i in range(8)], attempt("reset", [1, 4])
    ]}, tmp_path)
    lines = [{"task": s["name"], "attempts": [s], "run_dir": str(tmp_path)}
             for s in sessions]
    fold = variants.fold_cycles(lines, variant, host="pi")
    assert "def first" in fold["cycles"][1]["prompt"]
    assert "def second" not in fold["cycles"][1]["prompt"]
    assert list(fold["kept"][2][0]["symbols"]) == ["second"]
    assert list(fold["kept"][-1][0]["symbols"]) == ["first"]


def test_dropped_declaration_still_valid_when_only_its_neighbour_changes(tmp_path):
    late = "def later(): return 1\ndef other(): return 2\n"
    lines = _corpus(tmp_path, [("cold", [("s0", [
        ("read", "src/big.py", "x" * 15960), ("read", "src/late.py", late)
    ])])])
    folds = variants.compare(lines)["folds"]
    _write(tmp_path, "src/late.py", late.replace("return 2", "return 3"))
    for name in variants.VARIANTS:
        guard = variants.refusal_guard(lines, folds, name)
        assert guard["dropped_symbols"] == 2
        assert guard["dropped_symbols_valid"] == 1
        assert guard["dropped_symbols_resolving"] == 0
        assert folds[name]["digest"].evidence(
            {"ref": "s0/0.1", "symbol": "later"}, str(tmp_path))[-1] == "out-of-digest"


def test_a_test_read_no_longer_saturates_the_session_or_reaches_the_render(tmp_path):
    """#220 excludes test code from the digest, and this is the case #130 measured: a test read and
    the comment that followed it standing past the whole budget, with a production read after them
    that retention then dropped.

    It is now the exclusion's own test. Neither the test read nor its comment is an observation, so
    the session does not saturate, charges nothing for them, keeps the production read, and renders
    no test symbol. What the corpus held of test code can no longer be derived from the units: it
    is REPORTED by the fold as `excluded_test_reads` / `excluded_test_chars` in the product's
    measures (`tokeneconomizer.code_memory.digest.session_unit`), which is where a report that
    still wants that figure has to read it.
    """
    lines = _corpus(tmp_path, [("cold", [("s0", [
        ("read", "tests/test_store.py", "def test_store(): return 1\n"),
        ("comment", "c" * 15900),
        ("read", "src/store.py", "def store(): return '" + "x"*100 + "'\n")
    ])])])
    report = variants.report(lines)
    for name in variants.VARIANTS:
        stats = report["saturation"][name]
        assert stats["saturated_fraction"] == 0
        cycle = stats["cycles"][0]
        assert cycle["pool"]["symbols"] == 1
        assert cycle["pool"]["charged"] <= variants.BUDGET
        assert cycle["kept"]["comment_chars"] == 0
        assert cycle["kept"]["test_symbols"] == cycle["render"]["test_symbols"] == 0
        assert cycle["render"]["symbols"] == 1
        assert cycle["sessions"][0]["dropped"]["symbols"] == 0
        assert cycle["sessions"][0]["reason"] is None


def test_I_keeps_a_closed_observed_pair_and_refuses_an_oversize_pair(tmp_path):
    pair = "def a(): return b()\ndef b(): return 1\n"
    huge = "def huge(): return '" + "x"*16000 + "'\n"
    lines = _corpus(tmp_path, [("group", [
        ("ok", [("read", "a.py", huge + pair)]),
        ("none", [("read", "b.py", huge + "def c(): return huge()\n")]),
    ])])
    split = variants.report(lines)["symbolic_split"]
    ok, none = split["cycles"][0]["groups"]
    assert ok["simple"] == [["ok/0.0", "a"]]
    assert ok["whole"] == []
    assert ok["selected"] == [["ok/0.0", "a"], ["ok/0.0", "b"]]
    assert ok["direct_dependencies"] == 1
    assert none["selected"] == [] and none["lost_dependencies"] == 1
    assert split["total"]["no_coherent_fit"] == 1


def test_D_prefers_the_commented_read_followed_by_a_successful_edit(tmp_path):
    body = "def read(): return '" + "x"*8100 + "'\n"
    lines = _corpus(tmp_path, [("cold", [("s", [
        ("read", "a.py", body), ("comment", "one"),
        ("read", "b.py", body), ("comment", "two")
    ])])])
    with (tmp_path/"cold"/"s.jsonl").open("a") as out:
        for event in [
            {"type": "assistant", "message": {"content": [{"type": "tool_use",
             "name": "Edit", "id": "edit", "input": {"file_path": str(tmp_path/"b.py")}}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result",
             "tool_use_id": "edit", "is_error": False, "content": "ok"}]}}
        ]:
            out.write("\n" + json.dumps(event))
    assert _names(variants.fold_cycles(lines, "D")["kept"][0]) == ["b.py"]


def test_private_archive_keeps_exact_inputs_and_separates_cost(tmp_path):
    lines = _corpus(tmp_path, [("cold", [("s", [("read", "a.py", "def a(): pass")])])])
    private = tmp_path / "private"
    report = variants.report(lines, archive=private)
    for name in variants.VARIANTS:
        record = json.loads((private/f"{name}.json").read_bytes())[0]
        assert len(record["prompt"]) == report["totals"][name]["prompt_chars"]
        assert record["digest"]["sessions"][0]["units"][0]["content"] == "def a(): pass"
        assert record["proposal"] is None
        costs = json.loads((private/"costs.json").read_bytes())[name]
        assert costs["cpu_ns"] > 0 and costs["peak_digest_bytes"] > 0


def test_overlapping_groups_keep_both_contexts_and_deduplicate_the_shared_read(tmp_path):
    a, b, c = [(f"{n}.py", f"def {n}(): pass\n") for n in "abc"]
    lines = _corpus(tmp_path, [("group", [("s", [
        ("reads", [a, b]), ("comment", "left relation"),
        ("reads", [b, c]), ("comment", "right relation"),
        ("read", "large.py", "x"*16000)])])])
    fold = variants.fold_cycles(lines, "C")
    prompt = fold["cycles"][0]["prompt"]
    assert prompt.count("def b") == 1
    assert "left relation" in prompt and "right relation" in prompt
    assert fold["cycles"][0]["kept"]["refs"] == 4


def test_new_relation_can_keep_old_code_with_its_new_context(tmp_path):
    old = ("a.py", "def a(): pass\n")
    lines = _corpus(tmp_path, [("old", [("s", [("read", *old)])]),
        ("relation", [("t", [("reads", [old, ("b.py", "def b(): return a()")]),
                              ("comment", "the new relation"),
                              ("read", "big.py", "x"*16000)])])])
    for name in "EFG":
        fold = variants.fold_cycles(lines, name)
        assert _names(fold["kept"][1]) == ["a.py", "b.py"]
        assert "the new relation" in fold["cycles"][1]["prompt"]


def test_each_batch_verifies_its_own_version_without_a_future_checkout(tmp_path):
    lines = variants.materialise({"cycles": [
        {"name": str(i), "sessions": [{"id": f"s{i}", "reads": [
            {"path": "pair.py", "content": f"class A:\n    def go(self): return {i}\n"
                                           "class B:\n    def go(self): return 3\n"}
        ]}]} for i in [1, 2]]}, tmp_path)
    folds = variants.compare(lines)["folds"]
    for name in variants.VARIANTS:
        assert variants.refusal_guard(lines, folds, name)["stale_kept"] == 0
        assert "return 2" not in folds[name]["cycles"][0]["prompt"]
        for i, line in enumerate(lines, start=1):
            root = line["attempts"][0]["root"]
            digest = folds[name]["digest"]
            ref = f"s{i}/0.0"
            assert digest.evidence({"ref": ref, "symbol": "go"}, root)[-1] == "symbol-ambiguous"
            assert digest.evidence({"ref": ref, "symbol": "A.go"}, root)[0]


def test_novelty_changes_only_after_a_proposal_tick(tmp_path):
    old = ("read", "src/old.py", "x" * 15900)
    overflow = [old, ("read", "src/new.py", "y" * 900)]
    lines = _corpus(tmp_path, [
        (str(i), [(f"s{i}", overflow if i in (2, 5) else [old])])
        for i in range(1, 10)])
    report = variants.report(lines, source={"every": 5})
    cycles = report["cycles"]
    assert cycles[1]["variants"]["E"]["kept"]["extract_chars"] > 15000
    assert cycles[4]["variants"]["E"]["kept"]["extract_chars"] < 1000
    assert [c["name"] for c in cycles if c["proposal_tick"]] == ["4", "9"]
