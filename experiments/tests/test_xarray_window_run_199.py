"""The #199 report's own consistency, pinned where a documentation edit could rot it.

`docs/benchmark/xarray-window-174/run-199.md` publishes the paid xarray series: twenty task-runs,
two arms, and a chain that stopped at its last observable stage. Nothing regenerates that page and
no figure on it is reproducible from this tree -- the rows, transcripts and streams it reports are
out of git by design -- so what this module pins is what a later edit can break without noticing:

* the page is present, and every relative link it carries resolves on disk, because a reader who
  loses the way back has figures and no way to check them;
* the package README links it, so the preflight page no longer says "nothing has run" with nothing
  beside it;
* the page's own three tables agree with each other: the per-arm totals are the sums of the twenty
  per-task rows, the resolved counts are the same wherever the page states them, and the refusal
  table's ten lines sum to the total line the page prints. That is what a table parsed from the
  page can check, and it is exactly what an edited or lost row breaks.

What is deliberately NOT pinned: the measured figures themselves. They are read here as the page's
own claims and cross-checked against each other, never restated as a second copy that an edit would
have to keep in step. The window's ten instance ids come from the committed `selection.json` for the
same reason: the page may not describe a window this package did not freeze.

If the page is not in this checkout the module FAILS rather than skips: the page and this pin land
together, and a pin that silently passes would be worse than no pin at all.
"""
import json
import os
import re

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(os.path.dirname(_HERE))
_PACKAGE = os.path.join(_REPO, "docs", "benchmark", "xarray-window-174")
_PAGE = os.path.join(_PACKAGE, "run-199.md")
_README = os.path.join(_PACKAGE, "README.md")

# Every relative target the page must carry: the package it belongs to, the plan it answers, the
# page whose tick sentence it settles, the diagnostics' own page, and the three ADRs whose rules
# its figures are read under.
_NEIGHBOURS = (
    "README.md",
    "launch-plan.md",
    "selection.json",
    "preflight.json",
    "../swebench-historical-vibe-paid-run-166.md",
    "../code-memory-chain-196/README.md",
    "../../adr/0006-product-and-benchmark-proposer-cadences.md",
    "../../adr/0007-derived-grading-profile-for-one-instance.md",
    "../../adr/0008-container-recorded-session-origin.md",
)

_LINK = re.compile(r"\]\(([^)\s]+)\)")
# A home directory in a committed command is one operator's tree written into everybody's: the
# command is meant to be run from wherever a reader checked the repository out (`<home>`, as the
# page spells the corpus root), and it names a person besides.
_HOME_PATH = re.compile(r"/(?:Users|home|private)/[\w.-]+")
_NUMBER = re.compile(r"^-?\d+$")
_DECIMAL = re.compile(r"^-?\d+([.,]\d+)?$")


def _page():
    assert os.path.isfile(_PAGE), f"#199: the published report is not in this checkout ({_PAGE})"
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


def _tables(text):
    """Every pipe table of the page, as `[[header cells], [row cells], ...]`, in page order."""
    tables, current = [], []
    for line in _prose(text).splitlines():
        stripped = line.strip()
        if stripped.startswith("|"):
            cells = [cell.strip() for cell in stripped.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", cell) for cell in cells):
                continue                                    # the header's rule
            current.append(cells)
        elif current:
            tables.append(current)
            current = []
    if current:
        tables.append(current)
    return tables


def _table(text, *headers):
    """The one table whose header names every string in `headers`."""
    found = [table for table in _tables(text)
             if all(any(header in cell for cell in table[0]) for header in headers)]
    assert len(found) == 1, f"expected exactly one table with {headers}, found {len(found)}"
    return found[0]


def _column(table, header):
    """One column's body cells, by a substring of its header -- the tables are hand-written."""
    index = [position for position, cell in enumerate(table[0]) if header in cell]
    assert len(index) == 1, f"column {header!r} is not exactly one column of {table[0]}"
    return [row[index[0]] for row in table[1:]]


def _code(cell):
    """A cell's plain text: the pages write an identifier as `code` and a total as **bold**."""
    return cell.strip().strip("*").strip().strip("`").strip()


def _int(cell):
    value = _code(cell).replace(" ", "")
    assert _NUMBER.match(value), f"not a count: {cell!r}"
    return int(value)


def _usd(cell):
    value = _code(cell).replace(" ", "")
    assert _DECIMAL.match(value), f"not an amount: {cell!r}"
    return float(value.replace(",", "."))


def _resolved(cell):
    value = _code(cell)
    assert value in ("oui", "non"), f"a resolved cell is 'oui' or 'non', not {cell!r}"
    return value == "oui"


def _frozen_window():
    """The ten ids the page may describe: the package's frozen window, never a second copy."""
    with open(os.path.join(_PACKAGE, "selection.json"), encoding="utf-8") as stream:
        return json.load(stream)["order"]


# --- the page, its links, and the page above it ----------------------------------------------

def test_the_report_exists_and_the_package_readme_links_it():
    """The README's status line was 'nothing has run'; a reader must get from it to the run."""
    assert os.path.isfile(_PAGE)
    with open(_README, encoding="utf-8") as stream:
        readme = stream.read()
    assert "](run-199.md)" in readme, "the package README does not link the report"
    assert os.path.isfile(os.path.join(_PACKAGE, "run-199.md"))


def test_the_report_links_the_package_the_plan_the_166_page_and_the_adrs():
    """The chain's evidence is on other pages: unnamed, a reader has figures and no way back."""
    text = _page()
    for target in _NEIGHBOURS:
        assert f"]({target})" in text, f"the page does not link {target}"
        assert os.path.isfile(_resolve(target)), target


def test_every_relative_link_the_page_carries_resolves():
    """A relative target that moved is a dead end; the page's own targets are checked on disk."""
    broken = []
    for target in _LINK.findall(_prose(_page())):
        if target.startswith(("http://", "https://", "mailto:", "#")):
            continue
        if not os.path.exists(_resolve(target)):
            broken.append(target)
    assert broken == []


def test_the_reproduction_command_names_no_home_directory():
    """The one command a reader copies may not carry somebody's home path or a username in it."""
    assert _HOME_PATH.findall(_page()) == []


def test_the_page_names_the_tickets_it_answers_to():
    text = _page()
    for number in (174, 199):
        assert f"/issues/{number})" in text, f"the page does not link #{number}"


# --- the three tables, against each other -----------------------------------------------------

def test_the_per_task_table_has_one_row_per_task_run_in_the_frozen_order():
    """Twenty task-runs: ten per arm, positions 1..10, the window this package froze."""
    table = _table(_page(), "Instance", "Bras", "Tokens")
    instances = [_code(cell) for cell in _column(table, "Instance")]
    arms = [_code(cell) for cell in _column(table, "Bras")]
    assert len(instances) == 20, f"the per-task table lost a row: {len(instances)} of 20"
    window = _frozen_window()
    for arm in ("baseline", "code-memory-only"):
        mine = [instance for instance, named in zip(instances, arms) if named == arm]
        assert mine == window, f"the {arm} rows are not the frozen window, in its order"
    assert set(arms) == {"baseline", "code-memory-only"}
    assert [_int(cell) for cell in _column(table, "Position")] == list(range(1, 11)) * 2


def test_the_resolved_counts_are_the_same_wherever_the_page_states_them():
    """The per-task rows are the source; the per-arm table and the prose may not disagree."""
    per_task = _table(_page(), "Instance", "Bras", "Résolu")
    arms = [_code(cell) for cell in _column(per_task, "Bras")]
    resolved = [_resolved(cell) for cell in _column(per_task, "Résolu")]
    counted = {arm: sum(flag for flag, named in zip(resolved, arms) if named == arm)
               for arm in ("baseline", "code-memory-only")}

    totals = _table(_page(), "Bras", "Tâches", "Résolues")
    stated = {_code(row[0]): (_int(row[1]), _int(row[2]))
              for row in totals[1:] if _code(row[0]) in counted}
    assert stated == {arm: (10, counted[arm]) for arm in counted}

    everything = [row for row in totals[1:] if _code(row[0]) == "total"]
    assert len(everything) == 1, "the per-arm table has no single total line"
    total = everything[0]
    assert _int(total[1]) == 20 and _int(total[2]) == sum(counted.values())


def test_the_per_arm_totals_are_the_sums_of_the_per_task_rows():
    """A row edited or dropped moves a total: the page may not publish two arithmetics."""
    per_task = _table(_page(), "Instance", "Bras", "Tokens")
    arms = [_code(cell) for cell in _column(per_task, "Bras")]
    tokens = [_int(cell) for cell in _column(per_task, "Tokens")]
    dollars = [_usd(cell) for cell in _column(per_task, "USD")]

    totals = _table(_page(), "Bras", "Tâches", "Résolues")
    rows = {_code(row[0]): row for row in totals[1:]}
    for arm in ("baseline", "code-memory-only"):
        mine = [value for value, named in zip(tokens, arms) if named == arm]
        assert _int(rows[arm][4]) == sum(mine), f"the {arm} token total is not its rows' sum"
        # The table rounds each row to four decimals; the total is the sum of the unrounded rows,
        # so the two may differ by rounding and not by a lost row (the gap here is < 0.001 USD).
        assert abs(_usd(rows[arm][5]) - sum(value for value, named in zip(dollars, arms)
                                            if named == arm)) < 0.002
    total = [row for row in totals[1:] if _code(row[0]) == "total"]
    assert len(total) == 1
    total = total[0]
    assert _int(total[4]) == sum(tokens), "the grand total is not the sum of the twenty rows"
    assert abs(_usd(total[5]) - sum(dollars)) < 0.002


def test_the_refusal_table_has_one_row_per_task_and_sums_to_its_own_total():
    """The refusals are this report's centre: ten named lines, and one total to compare them to."""
    table = _table(_page(), "Instance", "capture-missing")
    body = [row for row in table[1:] if _code(row[0]) != "total"]
    total = [row for row in table[1:] if _code(row[0]) == "total"]
    assert len(body) == 10, f"the refusal table has {len(body)} task lines, not 10"
    assert len(total) == 1, "the refusal table publishes no total line"
    assert [_code(row[1]) for row in body] == _frozen_window(), \
        "the refusal rows are not the window"

    # A dash is "no refusal of that name", which is what an absent key means in the record.
    def cells_of(row):
        return [0 if cell.strip() in ("—", "-", "") else _int(cell) for cell in row[2:]]

    for column in range(len(body[0]) - 2):
        assert sum(cells_of(row)[column] for row in body) == cells_of(total[0])[column], \
            f"refusal column {column} does not sum to the total the page prints"
    # And the prose states the same sum, in its own words.
    assert f"{sum(cells_of(total[0]))} refus" in re.sub(r"\s+", " ", _page())


def test_the_report_keeps_the_numbers_its_argument_rests_on():
    """The page's own claims about the chain, pinned as text only because nothing regenerates it."""
    text = re.sub(r"\s+", " ", _page())
    for claim in ("observations 0", "whole 0", "assembled 0", "fragments 0",
                  "18 513,307", "last_propose: 9"):
        assert claim in text, f"the report no longer states {claim!r}"
    for name in ("proposals", "admitted", "cards", "injected_tokens"):
        assert name in text, f"the report no longer names the ledger's {name!r}"


def test_the_report_does_not_claim_a_qualification_or_an_effect():
    """The two sentences that keep a paid development run from reading as a result."""
    text = re.sub(r"\s+", " ", _page())
    assert "n'est pas une qualification" in text
    assert "aucun effet de Code Memory" in text
    assert "insufficient_evidence" in text, \
        "the report no longer says the run document declares itself insufficient_evidence"


if __name__ == "__main__":                                          # pragma: no cover
    raise SystemExit(pytest.main([__file__, "-q"]))
