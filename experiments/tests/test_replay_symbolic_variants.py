"""The #188 replay's own cases: one host's reader, one annotation, one citation form at a time.

`experiments/scripts/replay_symbolic_variants.py` measures A, B and C of a declared corpus and
publishes the page beside it. This module pins the measurement's CASES -- what each host's
transcript format yields, what a symbolic view drops, which annotated symbol stays citable, which
citation the engine admits and which it refuses by name, which guard rail holds -- so a case that
stops holding fails here, while the page's figures are pinned by
`test_symbolic_variants_report.py`.

The seams are the script's own functions and the product's public surfaces: `materialise` (a tree
and one transcript per host), `measure` (A, B and C through `variants.representations` and
`Digest.evidence`), `admissions` (through the engine's own `_admit`), `guardrails`, `cost` and
`diagnostics`. Nothing here asserts a matcher's internals, and nothing here reads a clock into an
assertion: the document the replay renders is a pure function of the committed fixture, which
`test_two_runs_render_the_same_document` states directly.
"""
import json
import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SCRIPTS = os.path.join(os.path.dirname(_HERE), "scripts")
_REPO = os.path.dirname(os.path.dirname(_HERE))
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)

import replay_symbolic_variants as replay

_FIXTURE = os.path.join(_HERE, "fixtures", "symbolic-variants-sessions.json")


@pytest.fixture(scope="module")
def declared():
    """The committed fixture, as the replay reads it."""
    if not os.path.isfile(_FIXTURE):
        pytest.skip(f"#188: the declared sessions are not in this checkout ({_FIXTURE})")
    return replay.load_document(_FIXTURE)


@pytest.fixture(scope="module")
def measured(declared, tmp_path_factory):
    """Every session materialised once and measured in A, B and C, with the citation census."""
    workdir = tmp_path_factory.mktemp("te-188-cases")
    sessions = replay.materialise(declared, str(workdir))
    return {"sessions": sessions, "rows": replay.measure(sessions, declared),
            "admissions": replay.admissions(sessions), "workdir": str(workdir)}


def _row(measured, session, host):
    """One measured session by its fixture name and host."""
    rows = [row for row in measured["rows"]
            if row["session"] == session and row["host"] == host]
    assert len(rows) == 1, f"{session}/{host} is not one measured session"
    return rows[0]


# ---- one host's own format, one read ----------------------------------------------------------

def test_every_host_reads_the_complete_reads_its_own_format_returns(measured):
    """The four declared complete reads are four observations on every host, though each host's
    transcript says it differently (`toolUseResult.file`, Pi's branch entries, Copilot's telemetry,
    Vibe's structured result). A fixture whose reader refused its own format would measure nothing,
    so this is the tracer for every figure below."""
    for host in ("claude", "pi", "copilot", "vibe"):
        row = _row(measured, "complete-reads", host)
        assert row["variants"]["A"]["coverage"] == {"reads": 4, "shown": 4, "fraction": 1.0}, host


def test_a_windowed_read_is_one_symbol_unit_in_every_representation(measured):
    """A read of a window is proved by its capture, and the declarations it crossed are the unit in
    all three representations: the enclosing class whose whole version the proof covers, and the
    method the window sits in. Nothing here separates A, B and C -- it is the control."""
    for host in ("pi", "vibe"):
        row = _row(measured, "windowed-read", host)
        for variant in replay.STATES:
            entries = row["variants"][variant]["entries"]
            assert [entry["symbols"] for entry in entries] == [["Store", "Store.find"]], (host,
                                                                                         variant)
            assert row["variants"][variant]["coverage"]["reads"] == 1


# ---- presentation, collection, and the one host that collects ---------------------------------

def test_only_vibe_collects_what_a_shell_presented(measured):
    """The lane is Vibe's alone, and the figure says so: the same session that yields nothing under
    A and B on four hosts yields one unit under C on Vibe, and A and B, not `+0`, for the rest."""
    for host in ("claude", "pi", "copilot", "vibe"):
        row = _row(measured, "printed-whole", host)
        assert row["variants"]["A"]["coverage"]["reads"] == 0, host
        assert row["variants"]["B"]["coverage"]["reads"] == 0, host
        assert row["variants"]["C"]["coverage"]["reads"] == (1 if host == "vibe" else 0), host
        assert (row["collection"] is None) is (host != "vibe"), host


def test_the_lane_assembles_pieces_and_refuses_the_rest_by_name(measured):
    """Every lane case the fixture declares: two complementary pieces assemble one declaration, and
    the refusals keep the reason string of the mechanism that made them."""
    rows = {row["session"]: row for row in measured["rows"] if row["host"] == "vibe"}
    assert rows["printed-pieces"]["collection"]["reads"] == 1
    assert rows["printed-pieces"]["collection"]["refusals"]["assembled"] == 1
    assert rows["printed-gap"]["collection"]["refusals"]["refused"] == {"uncovered-line": 1}
    assert rows["printed-truncated"]["collection"]["refusals"]["refused"] == {"truncated-output": 1}
    assert rows["printed-unparsed"]["collection"]["refusals"]["refused"] == {"unparsed-file": 1}
    assert rows["printed-language"]["collection"]["refusals"]["refused"] == {
        "unsupported-language": 1}
    assert rows["printed-outside"]["collection"]["refusals"]["refused"] == {"unattested-path": 1}
    assert rows["printed-ambiguous"]["collection"]["refusals"]["refused"] == {
        "ambiguous-declaration": 1}


def test_a_symbolic_view_drops_exactly_the_declaration_free_code(measured):
    """A route table, a configuration file and a language with no grammar show code under A and none
    under B, while the module of declarations keeps its outermost declarations."""
    row = _row(measured, "complete-reads", "claude")
    by_path = {variant: {entry["path"]: entry["code_chars"]
                         for entry in row["variants"][variant]["entries"]}
               for variant in replay.STATES}
    assert by_path["A"]["urls.py"] > 0 and by_path["B"]["urls.py"] == 0
    assert by_path["A"]["settings.py"] > 0 and by_path["B"]["settings.py"] == 0
    assert by_path["A"]["theme.rb"] > 0 and by_path["B"]["theme.rb"] == 0
    assert 0 < by_path["B"]["service.py"] < by_path["A"]["service.py"]
    assert row["variants"]["B"]["lost"]["lines"] > 0
    assert row["variants"]["B"]["lost"]["imports"] > 0
    assert row["variants"]["A"]["lost"] == {"lines": 0, "chars": 0, "imports": 0, "files": []}


# ---- the annotation: no false positive, and the covered symbols of the symbolic path ----------

def test_no_representation_proves_a_symbol_the_session_never_showed(measured):
    """Sixteen annotated "uncovered" symbols -- declarations of the tree the session did not present
    -- are asked of `Digest.evidence` in every representation, and none is ever resolved."""
    asked = 0
    for row in measured["rows"]:
        for variant in replay.STATES:
            annotation = row["variants"][variant]["annotation"]
            assert annotation["false_positives"] == [], (row["session"], variant)
            asked += annotation["uncovered_asked"]
    assert asked == 16 * len(replay.STATES)       # every annotated declaration, three times


def test_the_covered_symbols_of_a_complete_read_stay_citable_in_all_three(measured):
    """The declarations a session really showed are provable three times: the symbol proof is the
    same contract under A, B and C, and a file view does not make it less true."""
    row = _row(measured, "complete-reads", "claude")
    for variant in replay.STATES:
        annotation = row["variants"][variant]["annotation"]
        assert [entry["symbol"] for entry in annotation["resolved"]] == [
            "total", "Store", "Store.__init__", "Store.find"], variant
        assert annotation["false_negatives"] == [], variant


def test_the_five_false_negatives_are_beta_on_the_hosts_whose_fold_runs_no_lane(measured):
    """The one declaration a symbolic session cannot prove is the one only the lane could collect,
    and only on a host that runs none: five folds under A and B, three under C."""
    annotation = {"A": 0, "B": 0, "C": 0}
    for row in measured["rows"]:
        for variant in replay.STATES:
            annotation[variant] += len(row["variants"][variant]["annotation"]["false_negatives"])
    assert annotation == {"A": 5, "B": 5, "C": 3}


# ---- admissions, with a fake proposer ---------------------------------------------------------

def _citation(measured, name):
    """One row of the citation census by name."""
    rows = [row for row in measured["admissions"] if row["name"] == name]
    assert len(rows) == 1, name
    return rows[0]


def test_a_file_level_citation_is_admitted_under_a_and_refused_by_name_under_b_and_c(measured):
    """The loss the switch decides: `A` proves the file a complete read observed, `B` and `C` refuse
    the source as `symbol-needed` -- on a declaring file, on a route table, on a configuration and
    on a language with no grammar alike."""
    for name in ("file-on-declaring-file", "file-on-route-table", "file-on-settings",
                 "file-on-unsupported"):
        row = _citation(measured, name)
        assert row["variants"]["A"]["admitted"] is True, name
        assert row["variants"]["B"]["reason"] == "symbol-needed", name
        assert row["variants"]["C"]["reason"] == "symbol-needed", name


def test_the_whole_file_fallback_is_admitted_under_a_and_named_under_b_and_c(measured):
    """A symbol named in a file no parser can analyse: A stands the whole file in for it (the ADR
    0004 fallback), and B and C refuse it with its own reason."""
    for name in ("symbol-on-unsupported", "symbol-on-unparsed"):
        row = _citation(measured, name)
        assert row["variants"]["A"]["admitted"] is True, name
        assert row["variants"]["B"]["reason"] == "symbol-unresolvable", name
        assert row["variants"]["C"]["reason"] == "symbol-unresolvable", name


def test_the_relations_the_symbols_keep_are_admitted_three_times(measured):
    """Two symbols in two files, cited from two sessions, a child declaration whose text is not
    shown, and a windowed read's crossed declaration: the relation a symbol view must keep keeps
    being admitted, by every representation."""
    for name in ("symbol-on-declaring-file", "child-symbol", "multi-source", "partial-symbol"):
        row = _citation(measured, name)
        assert all(row["variants"][variant]["admitted"] is True for variant in replay.STATES), name


def test_the_one_admission_the_lane_adds_is_the_declaration_a_shell_printed(measured):
    """`lane-symbol` is refused `out-of-digest` under A and B -- no unit exists to cite -- and
    admitted under C, on the symbol the lane recovered. It is the only citation whose outcome C
    changes in the direction of admitting."""
    row = _citation(measured, "lane-symbol")
    assert row["variants"]["A"]["reason"] == "out-of-digest"
    assert row["variants"]["B"]["reason"] == "out-of-digest"
    assert row["variants"]["C"]["admitted"] is True
    added = [row["name"] for row in measured["admissions"]
             if row["variants"]["C"]["admitted"] and not row["variants"]["B"]["admitted"]]
    assert added == ["lane-symbol"]


def test_the_citation_census_is_ten_four_and_five_of_sixteen(measured, declared):
    """The headline the page quotes, read from the rows the page prints."""
    totals = replay.aggregate(measured["rows"], measured["admissions"], [])
    assert {variant: totals["admissions"][variant]["admitted"] for variant in replay.STATES} == {
        "A": 10, "B": 4, "C": 5}
    assert totals["admissions"]["A"]["admitted"] + totals["admissions"]["A"]["refused"] == 16


def test_a_missing_input_is_named_and_never_counted_as_zero(measured):
    """An unknown ref, a symbol a partial read did not cross, a partial read with no symbol and a
    citation naming a declaration the file does not hold are refused by their own names in every
    representation -- and the ref an evicted unit would carry is the same `out-of-digest`."""
    expected = {"unknown-ref": "out-of-digest",
                "partial-needs-symbol": "partial-needs-symbol",
                "partial-unseen-symbol": "symbol-not-observed",
                "symbol-on-route-table": "symbol-absent"}
    for name, reason in expected.items():
        row = _citation(measured, name)
        assert all(row["variants"][variant]["reason"] == reason
                   for variant in replay.STATES), name


# ---- the rails, the corpus, the cost ----------------------------------------------------------

def test_every_guard_rail_passes_on_a_symbolic_fold(measured, declared):
    """Knowledge disabled, the unreadable host, the Micro-skills allowance, the shared proposer's
    prompt, provenance and delivery, and the shell-write boundary: each one is executed and its
    verdict is `pass`."""
    rails = replay.guardrails(measured["sessions"], declared)
    assert {row["rail"]: row["verdict"] for row in rails} == {
        "knowledge-disabled": "pass", "knowledge-host-unreadable": "pass",
        "microskills-allowance": "pass", "shared-proposer-prompt": "pass",
        "provenance-and-delivery": "pass", "shell-writes-178": "pass"}


def test_a_symbol_proof_survives_an_edit_outside_it_and_a_file_proof_does_not(measured, declared):
    """The granularity's one measured gain, read from the rail's own observation: after the edit, the
    symbol card is still valid and the file card of the same read is withheld."""
    rails = {row["rail"]: row["observed"]
             for row in replay.guardrails(measured["sessions"], declared)}
    observed = rails["provenance-and-delivery"]
    assert observed["valid_then_edited_declaration_outside_the_proof"] is True
    assert observed["file_proof_of_the_same_read_survives"] is False
    assert observed["proof_kind"] == ["symbol"]


def test_the_corpus_this_checkout_holds_is_counted_and_the_three_hosts_are_named(measured):
    """The manifest's cells are counted against the disk, and every host with no attested corpus is
    named as missing: an absent input never becomes a zero figure."""
    diagnostic = replay.diagnostics(measured["sessions"])
    corpus = diagnostic["corpus"]
    assert corpus["declared"] >= 0
    assert corpus["streams_present"] + corpus["streams_missing"] == corpus["declared"]
    assert corpus["hosts_missing"] == ["claude", "pi", "copilot"]
    assert corpus["hosts"] == ["vibe"]
    assert diagnostic["cli"]["exit"] == 0
    assert len(diagnostic["cli"]["rows"]) == 3


def test_the_cost_counters_a_reader_can_reproduce(measured, declared):
    """The two counters that are the code's, not the machine's: a file view parses nothing, a
    symbolic render parses each complete entry, and the lane is the only thing that grows the
    stored digest -- presentation changes no retained byte."""
    values = replay.cost(declared, measured["sessions"], rounds=1)
    assert values["parses"]["A"] == 0 < values["parses"]["B"]
    assert values["parses"]["B"] == values["parses"]["C"]
    assert values["state_bytes"]["A"] == values["state_bytes"]["B"]
    assert values["state_bytes"]["C"] > values["state_bytes"]["B"]
    assert "not_published" in values


def test_two_runs_render_the_same_document(declared):
    """The replay is a pure function of the fixture: no clock, no set iteration, no filesystem
    order, and no machine path in the text it renders."""
    first = replay.render(replay.document(_FIXTURE))
    second = replay.render(replay.document(_FIXTURE))
    assert first == second
    assert "/tmp/" not in first and "te-188-" not in first
