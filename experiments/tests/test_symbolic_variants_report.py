"""The #188 page quotes figures the replay measures, so the page cannot drift from the code.

`docs/benchmark/symbolic-variants-188/README.md` publishes the measurement of the Code Memory pipeline
produced by `experiments/scripts/replay_symbolic_variants.py` on the declared fixture
`experiments/tests/fixtures/symbolic-variants-sessions.json`. It was the A/B/C comparison that
decided the switch, and since #192 it publishes the pipeline that survived, re-measured: the page's
prose says A *was* the reference, and its tables are the symbols-only pipeline that is now the only
one. A report that quotes measurements is only worth reading while its numbers still belong to the
code, so this module re-runs the replay and compares:

  * the **generated section** of the page, byte for byte, with what the replay renders now -- the
    tables of per-session figures, coverage, refusals, admissions, rails, host limits and the
    corpus, plus the operator diagnostic it prints;
  * `report.json` beside the page, parsed and compared to the document a fresh run produces --
    every measured value exactly, and the code self-hashes against the provenance attestation in
    `_compare_documents` (the self-hashed files whose current bytes differ from the committed
    origin/main bytes are pinned to both hashes, so their committed hashes are historical
    provenance, not a reproducible measurement).

What is deliberately NOT pinned: the prose. A sentence can be rewritten without failing here, because
the declaration is the figure; a figure that moves is a fault in the replay, and a page that keeps an
old one is a fault in the page. The case-level assertions live in
`test_replay_symbolic_variants.py`, and the cost figures are absent from both by design: wall time,
CPU, peak allocation and RSS are the machine's, are printed by `--cost`, and are never committed.

If the page, the report or the fixture is not in this checkout, the whole module SKIPS with the
missing path in the reason: a pin that silently passes would be worse than no pin at all.
"""
import hashlib
import json
import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SCRIPTS = os.path.join(os.path.dirname(_HERE), "scripts")
_REPO = os.path.dirname(os.path.dirname(_HERE))
_PACKAGE = os.path.join(_REPO, "docs", "benchmark", "symbolic-variants-188")
_PAGE = os.path.join(_PACKAGE, "README.md")
_REPORT = os.path.join(_PACKAGE, "report.json")
_FIXTURE = os.path.join(_HERE, "fixtures", "symbolic-variants-sessions.json")
_INVENTORY = os.path.join(_PACKAGE, "inventory.md")
for _path in (_SCRIPTS, _REPO):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import replay_symbolic_variants as replay

_ANCHORS = ((_PAGE, "the published page"), (_REPORT, "the reference JSON"),
            (_FIXTURE, "the declared fixture"))


@pytest.fixture(autouse=True)
def _anchored():
    """Skip loudly while an artefact a pin needs is missing, naming every one of them."""
    missing = [(path, what) for path, what in _ANCHORS if not os.path.isfile(path)]
    if missing:
        pytest.skip("#188: " + "; ".join(f"{what} is not in this checkout ({path})"
                                         for path, what in missing)
                    + " — NO figure is pinned and nothing here was checked")


@pytest.fixture(scope="module")
def document():
    """The replay's whole document, measured once for the module."""
    return replay.document(_FIXTURE)


def _page():
    with open(_PAGE, encoding="utf-8") as stream:
        return stream.read()


def _section(text):
    """The generated section of the page, markers included: what `--publish` writes."""
    start, end = text.find(replay.MARK_OPEN), text.find(replay.MARK_CLOSE)
    assert start >= 0 and end > start, "the page has no measured section markers"
    return text[start:end + len(replay.MARK_CLOSE)]


def test_the_page_s_generated_section_is_what_the_replay_renders_now(document):
    """The tables the page publishes are the ones the committed fixture produces, cell for cell."""
    assert _section(_page()) == replay.render(document).rstrip("\n")


# --- code-provenance attestation ---------------------------------------------------------
# The committed report.json was measured before #247, so for every self-hashed path whose current
# bytes differ from the committed (origin/main 2cf8dd8) bytes, the committed hash is historical
# provenance, not a reproducible measurement. #247 intentionally changed digest.py, distiller.py
# and proof.py -- the engine of the single six-field contract -- and the #247 review fixes then
# moved distiller.py further (the proof_entries/proof_dicts accessor split and the shared
# whole-content serialization helper), observation.py (docstring alignment to that same
# contract, previously untouched) and proof.py (the shared resolve_in_root safe-path helper,
# with verify_proof refactored onto it -- behavior-preserving; then the round-3 standards review
# consolidated file_proof/verify_file onto that same resolve_in_root policy via a narrowly scoped
# allow_empty option, preserving the observed-version identity's empty-path behavior -- again
# behavior-preserving, proven by an A/B characterization diff). Spec #274 then added the novelty
# presentation policy: digest.py (the optional keep() filter and its text projection),
# distiller.py (the novelty integration in CodeMemoryDistiller) and fold.py (the flag threading
# and the SharedProposer hooks). Follow-up #274 correctness fixes moved distiller.py (the CM
# usability hook and failure cleanup) and fold.py (retry persistence, decline cadence and
# legacy-adapter compatibility) without changing the historical measurement. The measurement
# itself (every session, admission, rail, host and total) is unchanged and is still compared
# exactly in `_compare_documents`. What this attestation
# pins is the code map: BOTH the committed (old) hash and the current (new) hash of each changed
# path, so no path may drift to a value outside this table, and the unchanged paths may not move at
# all. The new hashes are verified against the normalized file bytes, recomputed here
# independently of the replay, never trusted from it.
_CODE_CHANGED = {
    # path: (committed old hash == origin/main 2cf8dd8, current new hash == normalized bytes)
    "tokeneconomizer/code_memory/digest.py": (
        "0a771161e08660eb74716c2e2590a76dfb2c9791744729a15e902334da2c24c0",
        "22df9223287be5c2ec05b6edfe67cf2723e5b20b25d715a71832950915eb6f19"),
    "tokeneconomizer/code_memory/distiller.py": (
        "b585e9f7e9d43ca325bc942b140fa3fa05f54828c947881149fa0127520d88fe",
        "8bdcf205f2dd8947d4e0cfc042d681b86891d4488cacc0791409ce8e11918e82"),
    "tokeneconomizer/code_memory/proof.py": (
        "972a6c36467c8e021272e0dae3517a446e211792186c13b27e18c86c0ec4c505",
        "6104edc692a3e51507fa0007e2c551ab60e2d80f32bd667585a841fdfe50b4d7"),
    "tokeneconomizer/code_memory/observation.py": (
        "b5acde45462bd2f9353076b746c70dbd0a72430c03154cd260c5123a56268873",
        "9731f6b2dd9ff25600ec84387e2c0a1427dabdc0f9ac258fdd68efdfed8fbad0"),
    "tokeneconomizer/code_memory/fold.py": (
        "097f4544c1ca52b3247166eea9f49fbfd78713b7de47f0f5a1045ce5cf53fd8a",
        "7d54161f06db4889f89d9a1db15385888e00250230ba88bb20c5f6aa62ea9af0"),
}
_CODE_UNTOUCHED = {
    # path: the single hash, identical at origin/main and in the current bytes
    "experiments/code_memory_variants.py":
        "0b49782e148f43c189723d15b5ad530e342815c5f43406cbb58b01c5d7975adb",
}


def _normalized_sha256(path):
    """The sha256 of one repo file's bytes with CRLF normalized to LF, recomputed here
    independently of the replay's own `_digest_of` so the attestation is not circular."""
    with open(os.path.join(_REPO, path), "rb") as stream:
        return hashlib.sha256(stream.read().replace(b"\r\n", b"\n")).hexdigest()


def _compare_documents(committed, fresh):
    """Assert the committed report and a fresh replay document are the same measurement.

    Every non-code value is compared exactly, as the pin always has. The code map is provenance
    rather than a measurement: the self-hashed files whose current bytes differ from the committed
    origin/main bytes are pinned to BOTH their committed old hash and their current new hash (the
    latter verified against the normalized file bytes), and every other path must not drift at all.
    """
    assert {k: v for k, v in committed.items() if k != "code"} == \
        {k: v for k, v in fresh.items() if k != "code"}, \
        "a non-code measurement drifted between the committed report and a fresh replay"
    committed_code, fresh_code = committed["code"], fresh["code"]
    attested = set(_CODE_CHANGED) | set(_CODE_UNTOUCHED)
    assert set(committed_code) == set(fresh_code) == attested, \
        "the set of self-hashed code paths drifted"
    for path, (old, new) in _CODE_CHANGED.items():
        assert old != new, f"{path}: the attestation must name two distinct hashes"
        assert committed_code[path] == old, \
            f"{path}: committed hash is not the attested old value"
        assert fresh_code[path] == new, \
            f"{path}: fresh hash is not the attested current value"
        assert _normalized_sha256(path) == new, \
            f"{path}: normalized file bytes do not reproduce the attested current hash"
    for path, same in _CODE_UNTOUCHED.items():
        assert committed_code[path] == same, f"{path}: committed hash drifted"
        assert fresh_code[path] == same, f"{path}: fresh hash drifted"
        assert _normalized_sha256(path) == same, \
            f"{path}: normalized file bytes do not reproduce the pinned hash"


def test_the_report_beside_the_page_is_the_same_document(document):
    """`report.json` is the same measurement the section renders, so a table and a JSON field
    cannot disagree: one run produced both. The code self-hashes are provenance, not a
    measurement -- the files whose current bytes differ from the committed origin/main bytes --
    so they are pinned to their attested old and new values in `_compare_documents`; every other
    value is compared exactly, as before."""
    with open(_REPORT, encoding="utf-8") as stream:
        committed = json.load(stream)
    _compare_documents(committed, json.loads(json.dumps(document)))


def test_the_page_publishes_the_admission_census_it_claims(document):
    """The one figure the prose repeats, so a reader quoting the sentence is quoting the table."""
    totals = document["totals"]
    assert totals["admissions"]["admitted"] == 5
    assert totals["admissions"]["refused"] == 11
    section = _section(_page())
    assert "5 of 16 admitted" in section
    assert "`symbol-needed` × 4" in section


def test_the_page_links_the_inventory_the_script_and_the_pin(document):
    """The report is only reproducible if the page points at the command, the inventory and the
    test that hold it; a link that rotted would leave a reader with figures and no way back."""
    text = _page()
    assert "experiments/scripts/replay_symbolic_variants.py" in text
    assert "inventory.md" in text
    assert "test_symbolic_variants_report.py" in text
    assert os.path.isfile(_INVENTORY), _INVENTORY


def test_the_page_keeps_the_absences_explicit(document):
    """An absence is published as an absence: the three hosts with no attested corpus are named,
    and a host whose fold runs no recovery lane says `no` beside its own figure instead of a zero
    for what it never attempted."""
    section = _section(_page())
    assert document["totals"]["by_host"]["claude"]["sessions"] > 0
    assert "no attested corpus: claude, pi, copilot" in section
    assert "Hosts with an attested corpus: vibe" in section
    assert document["hosts"]["claude"]["lane"] is False
    assert document["hosts"]["vibe"]["lane"] is True
    assert "| claude | 4 | 6 | no |" in section
