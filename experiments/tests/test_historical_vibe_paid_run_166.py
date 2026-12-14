"""The #166 page's pointer to its neighbours, pinned where a documentation edit can rot it.

`docs/benchmark/swebench-historical-vibe-paid-run-166.md` publishes the only account of the first
paid run of the historical Vibe lane. Nothing regenerates that page and no figure on it is
reproducible from this tree -- the corpus it ran on is archived outside git -- so what this module
pins is deliberately small: the pages, records and ADRs the report has to keep reachable for a
reader to follow the chain afterwards (#198), and the fact that every relative link it carries
resolves on disk.

What is deliberately NOT pinned: the measured table, its totals, the USD figures and the prose. A
sentence can be rewritten and a section added without failing here; a link that rotted would leave
a reader with figures and no way back, which is the one fault a documentation edit can introduce
silently.

If the page is not in this checkout the whole module SKIPS with the path in the reason: a pin that
silently passes would be worse than no pin at all.
"""
import os
import re

import pytest

from tokeneconomizer.code_memory import observation

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(os.path.dirname(_HERE))
_PAGE = os.path.join(_REPO, "docs", "benchmark", "swebench-historical-vibe-paid-run-166.md")

# Every relative target the page must carry, as the neighbouring pages write them, so a reader can
# leave it and come back: the replay that says what its archives can still show, the architecture
# that states the recovery lane's diagnostics, and the four ADRs whose rules the run is read under.
_NEIGHBOURS = (
    "readtime-captures-190/README.md",
    "../ARCHITECTURE.md",
    "../adr/0004-qualified-code-memory-signal.md",
    "../adr/0006-product-and-benchmark-proposer-cadences.md",
    "../adr/0007-derived-grading-profile-for-one-instance.md",
    "../adr/0008-container-recorded-session-origin.md",
)

# The issues the page attributes each stage of the chain to, by their canonical address.
_ISSUES = (138, 172, 173, 189, 190)

_LINK = re.compile(r"\]\(([^)\s]+)\)")

# A home directory in a committed command is one operator's tree written into everybody's: the
# command is meant to be run from wherever a reader checked the repository out (`<this checkout>`,
# as `te_harness.window_preflight.launch_plan` spells it), and it names a person besides.
_HOME_PATH = re.compile(r"/(?:Users|home|private)/[\w.-]+")


@pytest.fixture(autouse=True)
def _anchored():
    if not os.path.isfile(_PAGE):
        pytest.skip(f"#198: the published page is not in this checkout ({_PAGE}) "
                    "— nothing here was checked")


def _page():
    with open(_PAGE, encoding="utf-8") as stream:
        return stream.read()


def _prose(text):
    """The page without its fenced blocks: a command is not a link."""
    out, fenced = [], False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if not fenced:
            out.append(line)
    return "\n".join(out)


def _resolve(target):
    """A link's target on disk, from the page's own directory: the page's links are relative."""
    return os.path.normpath(os.path.join(os.path.dirname(_PAGE), target.split("#")[0]))


def test_the_page_links_the_replay_the_architecture_and_the_adrs_it_cites():
    """The chain's evidence is on other pages: unnamed, a reader has figures and no way back."""
    text = _page()
    for target in _NEIGHBOURS:
        assert f"]({target})" in text, f"the page does not link {target}"
        assert os.path.isfile(_resolve(target)), target


def test_the_page_names_the_issues_it_attributes_the_chain_to():
    """#172's diagnosis, #173's fix, #190's replay, #189's rename and #138's series, by address."""
    text = _page()
    for number in _ISSUES:
        url = f"https://github.com/maurice30120/TokenEconomizer/issues/{number}"
        assert url in text, f"the page does not link #{number}"


def test_the_page_states_the_record_of_a_composed_read_it_cites():
    """The lane's record is named by its own keys, and its reasons are the product's.

    Word presence was the whole of this test once ("capture-missing" in the text, "assembled" in
    the text), which no page can fail: a passing mention satisfied it, and so would an invented
    fifth key or a reason the product does not have. What the page is checked on now is the
    record's SHAPE -- `observation._recovered` documents it as `observations`, `whole`,
    `assembled`, `fragments` and one named reason per refusal, and the product keeps that
    vocabulary in prose rather than as a constant, so that docstring is the source read here --
    and the reasons the page lists must be a subset of it.
    """
    text = _page()
    for key in ("observations", "whole", "assembled", "fragments"):
        assert f"`{key}`" in text, f"the page does not name the lane's `{key}`"
    documented = set(re.findall(r"`([a-z][a-z-]+)`", observation._recovered.__doc__ or ""))
    assert {"capture-missing", "cross-root", "uncovered-line"} <= documented, \
        "the product's own docstring no longer documents the vocabulary this page cites"
    # The sentence wraps, so it is matched on the page with its line breaks folded away.
    listed = re.search(r"one named refusal per loss \(([^)]*)\)", re.sub(r"\s+", " ", text))
    assert listed, "the page does not list the lane's refusal reasons"
    reasons = set(re.findall(r"`([a-z][a-z-]+)`", listed.group(1)))
    assert reasons, "the page lists no reason"
    assert reasons <= documented, f"the page names reasons the product does not: {sorted(reasons - documented)}"
    assert {"capture-missing", "text-not-in-file"} <= reasons


def test_every_relative_link_the_page_carries_resolves():
    """A relative target that moved is a dead end; the page's own targets are checked on disk."""
    broken = []
    for target in _LINK.findall(_prose(_page())):
        if target.startswith(("http://", "https://", "mailto:", "#")):
            continue
        path = _resolve(target)
        if not os.path.exists(path):
            broken.append(target)
    assert broken == []


def test_the_reproduction_command_names_no_home_directory():
    """The one command a reader copies may not carry somebody's home path or a username in it."""
    assert _HOME_PATH.findall(_page()) == []
def test_the_reproduction_command_names_no_home_directory():
    """The one command a reader copies may not carry somebody's home path or a username in it."""
    assert _HOME_PATH.findall(_page()) == []
