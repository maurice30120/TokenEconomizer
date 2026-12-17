"""The #188 replay's own cases: one host's reader, one annotation, one citation form at a time.

`experiments/scripts/replay_symbolic_variants.py` measures a declared corpus and publishes the page
beside it. This module pins the measurement's CASES -- what each host's transcript format yields,
what the catalogue drops, which annotated symbol stays citable, which citation the engine admits and
which it refuses by name, which guard rail holds -- so a case that stops holding fails here, while
the page's figures are pinned by `test_symbolic_variants_report.py`.

The cases used to be stated per representation, A, B and C. #192 made Code Memory symbols-only, so the
script folds once and there is one set of cases; the numbers that were `C`'s are the numbers now,
because C -- symbols only, with the recovery lane always on -- is the pipeline that survived.

The seams are the script's own functions and the product's public surfaces: `materialise` (a tree
and one transcript per host), `measure` (one fold through `variants.measurement` and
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
    """Every session materialised once and measured, with the citation census."""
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
        assert row["measurement"]["coverage"] == {"reads": 4, "shown": 4, "fraction": 1.0}, host


def test_a_windowed_read_is_one_symbol_unit(measured):
    """A read of a window is proved by its capture, and the declarations it crossed are the unit:
    the enclosing class whose whole version the proof covers, and the method the window sits in."""
    for host in ("pi", "vibe"):
        row = _row(measured, "windowed-read", host)
        entries = row["measurement"]["entries"]
        assert [entry["symbols"] for entry in entries] == [["Store", "Store.find"]], host
        assert row["measurement"]["coverage"]["reads"] == 1, host


# ---- what the catalogue collects, and the one host that can ------------------------------------

def test_only_vibe_collects_what_a_shell_presented(measured):
    """The lane is Vibe's alone, and the figure says so: the same session that yields nothing on
    three hosts yields one unit on Vibe, and the other three carry the reason they cannot -- not a
    `+0` that would read as a measurement."""
    for host in ("claude", "pi", "copilot", "vibe"):
        row = _row(measured, "printed-whole", host)
        assert row["measurement"]["coverage"]["reads"] == (1 if host == "vibe" else 0), host
        assert (row["no_lane"] is None) is (host == "vibe"), host


def test_the_lane_assembles_pieces_and_refuses_the_rest_by_name(measured):
    """Every lane case the fixture declares: two complementary pieces assemble one declaration, and
    the refusals keep the reason string of the mechanism that made them."""
    rows = {row["session"]: row for row in measured["rows"] if row["host"] == "vibe"}
    assert rows["printed-pieces"]["measurement"]["coverage"]["reads"] == 1
    assert rows["printed-pieces"]["measurement"]["lane"]["assembled"] == 1
    assert rows["printed-gap"]["measurement"]["lane"]["refused"] == {"uncovered-line": 1}
    assert rows["printed-truncated"]["measurement"]["lane"]["refused"] == {"truncated-output": 1}
    assert rows["printed-unparsed"]["measurement"]["lane"]["refused"] == {"unparsed-file": 1}
    assert rows["printed-language"]["measurement"]["lane"]["refused"] == {
        "unsupported-language": 1}
    assert rows["printed-outside"]["measurement"]["lane"]["refused"] == {"unattested-path": 1}
    assert rows["printed-ambiguous"]["measurement"]["lane"]["refused"] == {
        "ambiguous-declaration": 1}


def test_the_catalogue_drops_exactly_the_declaration_free_code(measured, declared):
    """A route table, a configuration file and a language with no grammar show no code at all, while
    the module of declarations keeps its outermost declarations -- and what each entry shows is
    measured against the file the fixture declares, never against another rendering of the same
    fold."""
    row = _row(measured, "complete-reads", "claude")
    by_path = {entry["path"]: entry["code_chars"] for entry in row["measurement"]["entries"]}
    assert by_path["urls.py"] == 0 and len(declared["files"]["urls.py"]) > 0
    assert by_path["settings.py"] == 0 and len(declared["files"]["settings.py"]) > 0
    assert by_path["theme.rb"] == 0 and len(declared["files"]["theme.rb"]) > 0
    assert 0 < by_path["service.py"] < len(declared["files"]["service.py"])
    assert row["measurement"]["lost"]["lines"] > 0
    assert row["measurement"]["lost"]["imports"] > 0


# ---- the annotation: no false positive, and the covered symbols of the symbolic path ----------

def test_the_catalogue_never_proves_a_symbol_the_session_never_showed(measured):
    """Sixteen annotated "uncovered" symbols -- declarations of the tree the session did not present
    -- are asked of `Digest.evidence`, and none is ever resolved."""
    asked = 0
    for row in measured["rows"]:
        annotation = row["measurement"]["annotation"]
        assert annotation["false_positives"] == [], row["session"]
        asked += annotation["uncovered_asked"]
    assert asked == 16                            # every annotated declaration, once


def test_the_covered_symbols_of_a_complete_read_stay_citable(measured):
    """The declarations a session really showed are provable: every one the fixture annotates as
    covered resolves to a symbol proof, and none of them is a false negative."""
    row = _row(measured, "complete-reads", "claude")
    annotation = row["measurement"]["annotation"]
    assert [entry["symbol"] for entry in annotation["resolved"]] == [
        "total", "Store", "Store.__init__", "Store.find"]
    assert [entry["kind"] for entry in annotation["resolved"]] == ["symbol"] * 4
    assert annotation["false_negatives"] == []


def test_the_three_false_negatives_are_beta_on_the_hosts_whose_fold_runs_no_lane(measured):
    """The one declaration a session presents and no fold can prove is the one only the lane could
    collect, and only on a host that runs none: five sessions print it, the three non-Vibe folds
    cannot prove it."""
    missing = [(row["session"], row["host"], entry["symbol"])
               for row in measured["rows"]
               for entry in row["measurement"]["annotation"]["false_negatives"]]
    assert {symbol for _session, _host, symbol in missing} == {"beta"}
    assert sorted((session, host) for session, host, _symbol in missing) == [
        ("printed-whole", "claude"), ("printed-whole", "copilot"), ("printed-whole", "pi")]


# ---- admissions, with a fake proposer ---------------------------------------------------------

def _citation(measured, name):
    """One row of the citation census by name."""
    rows = [row for row in measured["admissions"] if row["name"] == name]
    assert len(rows) == 1, name
    return rows[0]


def test_a_file_level_citation_is_refused_by_name(measured):
    """The granularity the switch makes permanent: no source is proved as the file a complete read
    observed, so a citation naming no declaration is refused `symbol-needed` -- on a declaring file,
    on a route table, on a configuration and on a language with no grammar alike."""
    for name in ("file-on-declaring-file", "file-on-route-table", "file-on-settings",
                 "file-on-unsupported"):
        row = _citation(measured, name)
        assert row["outcome"]["reason"] == "symbol-needed", name


def test_a_declaration_no_parser_can_resolve_is_named(measured):
    """A symbol named in a file no parser can analyse is refused `symbol-unresolvable`: the
    whole-file fallback that used to stand in for it is gone."""
    for name in ("symbol-on-unsupported", "symbol-on-unparsed"):
        row = _citation(measured, name)
        assert row["outcome"]["reason"] == "symbol-unresolvable", name


def test_the_relations_the_symbols_keep_are_admitted(measured):
    """Two symbols in two files, cited from two sessions, a child declaration whose text is not
    shown, and a windowed read's crossed declaration: the relations a symbol view must keep are
    admitted."""
    for name in ("symbol-on-declaring-file", "child-symbol", "multi-source", "partial-symbol"):
        row = _citation(measured, name)
        assert row["outcome"]["admitted"] is True, name


def test_the_lane_s_admission_is_the_declaration_a_shell_printed(measured):
    """`lane-symbol` is admitted on the symbol the lane recovered from a shell's output, and
    `lane-no-symbol` of the same session is refused `partial-needs-symbol`: the lane collects, the
    granularity still decides what a citation proves."""
    assert _citation(measured, "lane-symbol")["outcome"]["admitted"] is True
    assert _citation(measured, "lane-no-symbol")["outcome"]["reason"] == "partial-needs-symbol"


def test_the_citation_census_is_five_of_sixteen(measured, declared):
    """The headline the page quotes, read from the rows the page prints: the five forms that name a
    declaration the observation holds, and eleven refusals by their own names."""
    totals = replay.aggregate(measured["rows"], measured["admissions"], [])
    assert totals["admissions"] == {
        "admitted": 5, "refused": 11,
        "reasons": {"out-of-digest": 1, "partial-needs-symbol": 2, "symbol-absent": 1,
                    "symbol-needed": 4, "symbol-not-observed": 1, "symbol-unresolvable": 2}}
    assert totals["admissions"]["admitted"] + totals["admissions"]["refused"] == 16


def test_a_missing_input_is_named_and_never_counted_as_zero(measured):
    """An unknown ref, a symbol a partial read did not cross, a partial read with no symbol and a
    citation naming a declaration the file does not hold are refused by their own names -- the
    refusals are named, never counted as zero."""
    expected = {"unknown-ref": "out-of-digest",
                "partial-needs-symbol": "partial-needs-symbol",
                "partial-unseen-symbol": "symbol-not-observed",
                "symbol-on-route-table": "symbol-absent"}
    for name, reason in expected.items():
        assert _citation(measured, name)["outcome"]["reason"] == reason, name


# ---- the rails, the corpus, the cost ----------------------------------------------------------

def test_every_guard_rail_passes_on_a_symbolic_fold(measured, declared):
    """Code Memory disabled, the unreadable host, the Micro-skills allowance, the shared proposer's
    prompt, provenance and delivery, and the shell-write boundary: each one is executed and its
    verdict is `pass`."""
    rails = replay.guardrails(measured["sessions"], declared)
    assert {row["rail"]: row["verdict"] for row in rails} == {
        "code-memory-disabled": "pass", "code-memory-host-unreadable": "pass",
        "microskills-allowance": "pass", "shared-proposer-prompt": "pass",
        "provenance-and-delivery": "pass", "shell-writes-178": "pass"}


def test_a_symbol_proof_survives_an_edit_outside_it(measured, declared):
    """The granularity's one measured gain, read from the rail's own observation: after an edit to a
    declaration the proof does not cover, the symbol card is still valid."""
    rails = {row["rail"]: row["observed"]
             for row in replay.guardrails(measured["sessions"], declared)}
    observed = rails["provenance-and-delivery"]
    assert observed["valid_then_edited_declaration_outside_the_proof"] is True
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
    assert len(diagnostic["cli"]["rows"]) == 1


def test_the_cost_counters_a_reader_can_reproduce(measured, declared):
    """The two counters that are the code's, not the machine's: a symbolic render parses each
    complete entry it shows, and the digest state the fold keeps is bytes -- both are the same on
    every run, which is what makes them publishable."""
    values = replay.cost(declared, measured["sessions"], rounds=1)
    complete = [entry for row in measured["rows"] for entry in row["measurement"]["entries"]
                if entry["observed_lines"] is None]       # a partial read parses nothing
    assert values["parses"] == len(complete) > 0
    assert values["state_bytes"] > 0
    assert set(values["measured"]) == {"wall_ms", "cpu_ms", "peak_kib"}
    assert "not_published" in values


def test_two_runs_render_the_same_document(declared):
    """The replay is a pure function of the fixture: no clock, no set iteration, no filesystem
    order, and no machine path in the text it renders."""
    first = replay.render(replay.document(_FIXTURE))
    second = replay.render(replay.document(_FIXTURE))
    assert first == second
    assert "/tmp/" not in first and "te-188-" not in first


def test_file_hashes_ignore_the_checkout_s_line_endings(tmp_path, monkeypatch):
    """A CRLF checkout attests the same fixture and code bytes as an LF checkout."""
    (tmp_path / "lf.json").write_bytes(b'{"same": true}\n')
    (tmp_path / "crlf.json").write_bytes(b'{"same": true}\r\n')
    monkeypatch.setattr(replay, "REPO", str(tmp_path))
    assert replay._digest_of("crlf.json") == replay._digest_of("lf.json")
