"""What the native Vibe plugin was validated against, and by which proof (#121).

The mother spec asks for an attestation: the Vibe version and the pins, the five hook events,
the Injected Block at start, the Relevant Code Memory after a relevant read (ADR 0002),
discovery/import without duplication, `TE_DISABLE=1`, Toolprune with the native tool names,
fold, contract, save and delivery, the native transcript, complete and partial accounting and
unknown costs, no regression on the other hosts, and no trace rebuilt from stdout.

The attestation is built from the tree, free and offline: it reads the files that state each
claim and cites the test node that exercises it. Nothing here starts Docker, a Vibe install or
a model, so the whole file runs in CI without any of them -- which is the property the spec
asks the fast contract tests to keep.

What this file refuses to let the report do is the point of it: an item whose proof has moved
or gone is `unproved` with the producer it lacks, `require_proved` refuses to publish it, and
the two things this host cannot run (the plugin inside a container, and a session against a
tested CLI) are published as unproved with what they would need -- never as a zero and never as
a claim.
"""
import ast
import json
import os
import subprocess
import sys

import pytest

_TESTS = os.path.dirname(os.path.abspath(__file__))
_EXPERIMENTS = os.path.dirname(_TESTS)
_REPO = os.path.dirname(_EXPERIMENTS)
for _p in (_REPO, _EXPERIMENTS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

MANIFEST = os.path.join(_REPO, "docs", "benchmark", "vibe-20261206", "manifest.json")
REPORT = os.path.join(_REPO, "docs", "benchmark", "vibe-plugin-validation-121", "README.md")
PINS = os.path.join(_EXPERIMENTS, "docker", "pins.json")


def _attestation():
    from te_harness.docker_native import attestation
    return attestation


def _document(**kw):
    return _attestation().attest(**kw)


# -- every claim carries a proof that this tree really holds ---------------------------------
def test_every_required_item_is_proved_by_an_artifact_this_tree_holds():
    """No item is `proved` on prose: each one names a file or a test node that is here.

    A path that moved, a test that was renamed and a page that was deleted all turn the item
    into a refusal naming what is missing, instead of a report that keeps claiming it.
    """
    document = _document()
    assert document["ticket"] == 121
    items = {item["id"]: item for item in document["items"]}
    assert list(items) == list(_attestation().ITEMS)

    for identifier, item in items.items():
        assert item["claim"], identifier
        assert item["evidence"], f"{identifier}: a claim with no proof"
        if not item["required"]:
            continue
        assert item["proved"], (identifier, item["missing_producer"])
        assert item["missing_producer"] is None, identifier
        for proof in item["evidence"]:
            path = os.path.join(_REPO, proof["path"])
            assert os.path.exists(path), (identifier, proof["path"])
            if proof["kind"] == "test":
                with open(path, encoding="utf-8") as stream:
                    source = stream.read()
                assert f"def {proof['node']}(" in source, (identifier, proof["path"],
                                                           proof["node"])


def test_the_only_unproved_items_are_the_two_this_host_cannot_run():
    """The container cycle and a session against a tested CLI are published, not smoothed over.

    Both are named with the producer they lack. Neither is a zero, and neither is counted as a
    passed item: `proved` is the count of what the tree can show.
    """
    document = _document()
    unproved = [item for item in document["items"] if not item["proved"]]
    assert {item["id"] for item in unproved} == {"native-cycle", "real-cli-session"}
    assert document["proved"] == len(document["items"]) - len(unproved)

    cycle, cli = unproved[0], unproved[1]
    assert cycle["required"] is False and cli["required"] is False
    assert "image" in cycle["missing_producer"], cycle["missing_producer"]
    assert "3.2" in cli["missing_producer"], cli["missing_producer"]
    # A declared item still cites what the stubs prove, so a reader can see how far this goes.
    assert cycle["evidence"] and cli["evidence"]


# -- the versions, reconciled -------------------------------------------------------------
def test_the_pinned_cli_version_is_one_of_the_versions_the_plugin_was_validated_on():
    """The pin set and the plugin's own page are read together, not trusted separately.

    `experiments/docker/pins.json` pins `mistral_vibe`; `plugin/vibe/README.md` names the
    versions the harness was run against. A pin that is outside that set is a version nobody
    validated, so the item refuses rather than reporting the pin as attested.
    """
    document = _document()
    item = next(i for i in document["items"] if i["id"] == "vibe-version")
    observed = item["observed"]
    from te_harness.docker_native import load_pins

    pins = load_pins(PINS)
    assert observed["pinned"] == pins.mistral_vibe
    assert observed["pinned"] in observed["tested"], observed
    assert observed["python"] == pins.python and observed["base_image"] == pins.base_image
    assert observed["fingerprint"] == pins.fingerprint()

    drifted = _document(pins=pins.with_version(mistral_vibe="9.9.9"))
    moved = next(i for i in drifted["items"] if i["id"] == "vibe-version")
    assert moved["proved"] is False
    assert "9.9.9" in moved["missing_producer"], moved["missing_producer"]
    with pytest.raises(_attestation().AttestationRefusal) as found:
        _attestation().require_proved(drifted)
    assert found.value.code == "unproved" and "vibe-version" in str(found.value)


def test_the_tested_versions_and_the_hook_types_are_parsed_from_the_files_that_state_them():
    """Two small readers, tested on text: a page that lost its versions, a manifest a hook."""
    attestation = _attestation()
    page = open(os.path.join(_REPO, "plugin", "vibe", "README.md"), encoding="utf-8").read()
    assert attestation.tested_versions(page) == ["3.2.0", "3.2.1"]
    assert attestation.tested_versions("no versions here") == []

    hooks = ("[[hooks]]\nname = \"a\"\ntype = \"session_start\"\n"
             "[[hooks]]\nname = \"b\"\ntype = \"post_tool\"\n")
    assert attestation.hook_types(hooks) == ("session_start", "post_tool")


def test_the_five_registered_hook_events_are_the_ones_the_image_requires():
    """Five hooks are registered, and the report says which the pinned CLI was seen emitting.

    The count of *registered* hooks and the count of *emitted* events are two different
    statements (`docs/benchmark/qualification-137/validation.md` records the second), and a
    report that merged them would claim a fired hook it never saw.
    """
    from te_harness.docker_native.image import HOOK_TYPES

    item = next(i for i in _document()["items"] if i["id"] == "hook-events")
    observed = item["observed"]
    assert observed["registered"] == list(HOOK_TYPES)
    assert observed["declared_by_the_image"] == list(HOOK_TYPES)
    assert observed["emitted_by_the_pinned_cli"] == 4
    assert observed["emitted_source"].endswith("qualification-137/validation.md")


# -- a tree without the artifacts claims nothing -------------------------------------------
def test_a_tree_that_does_not_hold_a_proof_yields_a_refusal_naming_what_is_missing(tmp_path):
    """The negative control: point the attestation at an empty tree and nothing is proved."""
    from te_harness.docker_native import load_pins

    document = _document(root=str(tmp_path), pins=load_pins(PINS))
    unproved = {i["id"] for i in document["items"] if not i["proved"]}
    assert "vibe-version" in unproved and "hook-events" in unproved
    assert all(i["missing_producer"] for i in document["items"] if not i["proved"])
    names = " ".join(i["missing_producer"] for i in document["items"] if not i["proved"])
    assert "pins.json" in names or "README.md" in names, names
    with pytest.raises(_attestation().AttestationRefusal) as found:
        _attestation().require_proved(document)
    assert found.value.code == "unproved"


def test_a_claim_with_no_evidence_is_refused_even_when_it_says_it_is_proved():
    """`proved: true` is not a proof: the gate reads the evidence, not the flag."""
    document = {"ticket": 121, "items": [{"id": "invented", "claim": "x", "required": True,
                                          "proved": True, "evidence": []}]}
    with pytest.raises(_attestation().AttestationRefusal) as found:
        _attestation().require_proved(document)
    assert found.value.code == "unproved" and "invented" in str(found.value)


# -- the report is the rendering, and it keeps the four Calculator terms apart --------------
def test_the_committed_report_is_the_rendering_of_the_attestation():
    """The page in `docs/` cannot say anything the tree no longer proves.

    Regenerate it with
    `PYTHONPATH=experiments:. python3 -m te_harness.docker_native.attestation --write`.
    """
    with open(REPORT, encoding="utf-8") as stream:
        committed = stream.read()
    assert committed == _attestation().render(_document())


def test_the_report_keeps_absent_traces_valid_series_total_known_spend_and_unreached_apart():
    """AC4: the Calculator corpus stays a diagnostic, and its four terms come from the manifest.

    The figures are re-derived here from the committed manifest, so the page cannot drift from
    the artifact #129 attested; and the page states that no value verdict follows from them.
    """
    document = _document()
    item = next(i for i in document["items"] if i["id"] == "calculator-diagnostic")
    observed = item["observed"]
    assert item["proved"] is True
    assert observed["value_verdict"] is False

    with open(MANIFEST, encoding="utf-8") as stream:
        runs = {run["role"]: run for run in json.load(stream)["runs"]}
    for role in ("reference", "diagnostic"):
        run, seen = runs[role], observed["runs"][role]
        assert seen["lines"] == len(run["lines"])
        assert seen["absent_traces"] == sum(1 for line in run["lines"]
                                            if line["reason"] == "unreached")
        assert seen["unreached_tasks"] == sum(cell["n_unreached"] for cell in run["summary"])
        assert seen["valid_series_usd"] == pytest.approx(
            sum(cell["valid_series_usd"]["total"] for cell in run["summary"]), abs=5e-9)
        assert seen["total_known_spend_usd"] == pytest.approx(
            sum(cell["total_known_usd"]["total"] for cell in run["summary"]), abs=5e-9)
        assert seen["proposer_ticks"] == sum(cell["proposer"]["ticks"] for cell in run["summary"])

    report = _attestation().render(document)
    for term in ("Absent Traces", "Valid Series", "Total Known Spend", "Unreached Tasks"):
        assert term in report, term
    assert "no value verdict" in report.lower(), report[-2000:]


# -- free: no process, no model, no Vibe installation --------------------------------------
def test_the_attestation_runs_no_process_and_calls_no_model(monkeypatch):
    """The contract tests stay runnable in CI without a Vibe installation (the spec's rule).

    Every way out of the process is made to fail: an attestation that shelled out to `vibe` or
    to `docker` would raise here rather than quietly depending on this workstation.
    """
    def refuse(*a, **kw):
        raise AssertionError(f"the attestation started a process: {a[:1]} {kw}")

    for name in ("run", "Popen", "check_output", "check_call", "call"):
        monkeypatch.setattr(subprocess, name, refuse)
    monkeypatch.setenv("PATH", "")

    document = _document()
    assert document["basis"]["paid_measurement"] is False
    assert document["basis"]["vibe_install"] is False
    assert document["basis"]["docker"] is False
    assert _attestation().render(document)


def test_the_native_trace_is_the_cli_journal_and_never_a_stream_rebuilt_from_stdout(tmp_path):
    """#140's rule, checked two ways: the export has no process to read, and it refuses a gap.

    `export.native_trace_path` resolves the journal the plugin recorded; a session whose
    journal is not there is a refusal (`no-native-trace`), not a trace assembled from whatever
    the CLI printed.
    """
    from te_harness.docker_native import load_pins
    from te_harness.docker_native.export import require_native_trace
    from te_harness.docker_native.pins import NativeRefusal

    source = open(os.path.join(_EXPERIMENTS, "te_harness", "docker_native", "export.py"),
                  encoding="utf-8").read()
    tree = ast.parse(source)
    imported = {alias.name.split(".")[0] for node in ast.walk(tree)
                if isinstance(node, (ast.Import, ast.ImportFrom))
                for alias in node.names}
    imported |= {node.module.split(".")[0] for node in ast.walk(tree)
                 if isinstance(node, ast.ImportFrom) and node.module}
    assert "subprocess" not in imported, sorted(imported)

    run_dir = str(tmp_path)
    pins = load_pins(PINS)
    with pytest.raises(NativeRefusal) as found:
        require_native_trace(pins, run_dir, "s-121")
    assert found.value.code == "no-native-trace"

    journal = os.path.join(run_dir, "vibe", "logs", "session", "unified", "s-121")
    home = os.path.join(run_dir, "state", "repos", "native-121", "vibe")
    os.makedirs(journal, exist_ok=True)
    os.makedirs(os.path.join(home, "sessions"), exist_ok=True)
    for name in ("meta.json", "CURRENT"):
        with open(os.path.join(journal, name), "w", encoding="utf-8") as stream:
            stream.write("{}\n")
    with open(os.path.join(home, "sessions", "s-121.json"), "w", encoding="utf-8") as stream:
        json.dump({"session_id": "s-121", "started": 1.0,
                   "transcript": "/vibe/logs/session/unified/s-121"}, stream)
    assert require_native_trace(pins, run_dir, "s-121") == journal


def test_the_product_default_of_three_finished_conversations_is_stated_and_untouched():
    """The spec keeps the product default: the attestation reports it, and changes nothing.

    `microskills_propose_every` is the product's own default; the benchmark's cadence is a
    separate number (`te_bench.mechanism_arms.PROPOSE_EVERY`) and this attestation writes no
    configuration at all.
    """
    from tokeneconomizer.plugin.config import LiveConfig

    item = next(i for i in _document()["items"] if i["id"] == "fold-save")
    assert item["observed"]["product_default_conversations"] == 3
    assert LiveConfig().microskills_propose_every == 3
    assert item["observed"]["arrivals"] == ["fold", "save", "export", "session"]


def test_the_attestation_does_not_write_anything_by_itself(tmp_path):
    """`attest` and `render` read; only `write` writes, and only where it is told."""
    before = sorted(os.listdir(_REPO))
    _attestation().render(_document())
    assert sorted(os.listdir(_REPO)) == before
    assert not os.path.exists(os.path.join(str(tmp_path), "README.md"))

    path = _attestation().write(str(tmp_path), root=_REPO)
    assert os.path.isfile(path) and path == os.path.join(str(tmp_path), "README.md")
    with open(path, encoding="utf-8") as stream:
        assert stream.read() == _attestation().render(_document())


def test_the_benchmark_index_and_the_run_book_point_at_the_report():
    """AC5: the reconciled versions and the report are reachable from the two run books."""
    for path, needle in ((os.path.join(_EXPERIMENTS, "README.md"), "vibe-plugin-validation-121"),
                         (os.path.join(_REPO, "docs", "benchmark", "README.md"),
                          "vibe-plugin-validation-121")):
        with open(path, encoding="utf-8") as stream:
            assert needle in stream.read(), path
