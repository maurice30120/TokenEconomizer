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
  * `report.json` beside the page, parsed and compared to the document a fresh run produces.

What is deliberately NOT pinned: the prose. A sentence can be rewritten without failing here, because
the declaration is the figure; a figure that moves is a fault in the replay, and a page that keeps an
old one is a fault in the page. The case-level assertions live in
`test_replay_symbolic_variants.py`, and the cost figures are absent from both by design: wall time,
CPU, peak allocation and RSS are the machine's, are printed by `--cost`, and are never committed.

If the page, the report or the fixture is not in this checkout, the whole module SKIPS with the
missing path in the reason: a pin that silently passes would be worse than no pin at all.
"""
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


def test_the_report_beside_the_page_is_the_same_document(document):
    """`report.json` is the same measurement the section renders, so a table and a JSON field
    cannot disagree: one run produced both."""
    with open(_REPORT, encoding="utf-8") as stream:
        assert json.load(stream) == json.loads(json.dumps(document))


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
