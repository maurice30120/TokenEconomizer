"""The #130 page quotes figures the harness measures, so the page cannot drift from the code.

`docs/benchmark/digest-variants-130/README.md` publishes a comparison of the Code Memory Digest
selection variants A–G measured by `experiments/scripts/replay_digest_variants.py` on the declared
fixture `fixtures/digest-variants-cycles.json`. A report that quotes measurements is only worth
reading while its numbers still belong to the code: this module re-folds the committed fixture and
compares, cell by cell, every number the page prints.

What is pinned, and what deliberately is not:

  * the **numbers** of each table of the page (totals, per cycle, cold start versus later, F
    against G, the refusal guard, H, I) and of `report.json` beside it;
  * **not** their labels. A variant can be renamed in the page without failing here, because the
    declaration is the figure; a figure that moves is a fault in the harness, and a page that keeps
    an old one is a fault in the page;
  * **not** the fixture. Nothing here rewrites it to make a test pass, and the case-level tests
    live in `test_replay_digest_variants.py`.

The two absences are pinned as absences, because they are the page's claim: no counter is published
for the attested corpus (28 of 28 transcripts and 28 of 28 attempt roots missing, `cycles: []`,
`totals: {}`), and no paid cost is inferred.

The third pin is the run's own attestation: `report.json` must carry an `environment` block showing
that `--publish` ran inside a container under `--network none`, and the block must be a projection of
what that process could observe about itself -- the marker it found, its interpreter version, its
route table -- never a flag anyone asserted. The block spends one sentence on itself, saying what it
is a projection of; what it proves, and what it cannot (the image, the corpus), is the page's to
argue, and a test here keeps that argument readable where prose belongs. That splits the
reproduction test in two lanes: inside the container the regenerated file must equal the committed
one byte for byte, and on a host the `environment` region is CUT out of both files and the remaining
bytes compared, so a host is a byte comparison too -- nothing is re-serialised, and a drift in the
writer's `indent=`, `separators`, `ensure_ascii` or trailing newline fails on either lane. A host
attests a host, so the split is what stops this module from demanding that a workstation forge a
container run, or from accepting one it could not have made.

If the page or the fixture is not in this checkout the whole module SKIPS with the missing path in
the reason: a pin that silently passes would be worse than no pin at all.
"""
import hashlib
import json
import os
import platform
import re
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SCRIPTS = os.path.join(os.path.dirname(_HERE), "scripts")
_REPO = os.path.dirname(os.path.dirname(_HERE))
_PACKAGE = os.path.join(_REPO, "docs", "benchmark", "digest-variants-130")
_PAGE = os.path.join(_PACKAGE, "README.md")
_REPORT = os.path.join(_PACKAGE, "report.json")
_FIXTURE = os.path.join(_HERE, "fixtures", "digest-variants-cycles.json")
_MANIFEST = os.path.join(_REPO, "docs", "benchmark", "vibe-20261206", "manifest.json")
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

import replay_digest_variants as variants

VARIANTS = "ABCDEFG"
# The two groups whose figures the page states identically, and why: on this fixture only the
# recurrence-aware orders separate, so the page groups the rest. A test that hard-coded the group
# would hide the day one of them stops coinciding.
COINCIDES_WITH_A = "CDEG"
COINCIDES_WITH_B = "F"
DIGITS = re.compile(r"[^0-9+-]")


# The artefacts a pin needs. Every test of this module skips while one is missing: a module that
# pinned the fold while its page was gone would still print "passed", and a reader would take that
# for "the page still says what the code measures".
_ANCHORS = ((_PAGE, "the published page"), (_REPORT, "the reference-counting JSON"),
            (_FIXTURE, "the declared fixture"))


@pytest.fixture(autouse=True)
def _anchored():
    missing = [(path, what) for path, what in _ANCHORS if not os.path.isfile(path)]
    if missing:
        pytest.skip("#130: " + "; ".join(f"{what} is not in this checkout ({path})"
                                         for path, what in missing)
                    + " — NO figure is pinned and nothing here was checked")


def _require(path, what):
    """The file this pin reads, or a loud skip: an absent input pins nothing and must say so."""
    if not os.path.isfile(path):
        pytest.skip(f"#130: {what} is not in this checkout ({path}) — no figure is pinned, the "
                    f"page and the fixture must both be present for this module to mean anything")
    return path


def _page():
    with open(_require(_PAGE, "the published page"), encoding="utf-8") as fh:
        return fh.read()


def _report():
    with open(_require(_REPORT, "the reference-counting JSON"), encoding="utf-8") as fh:
        return json.load(fh)


_FOLD = {}


def _digest_bytes(raw):
    """The digest rule the report records: `sha256` of the bytes with CRLF folded to LF.

    A working tree is not the artefact. With `core.autocrlf=true` (this clone's setting) a file's
    line endings are a property of HOW it reached the disk -- a file written in place keeps LF, the
    same file checked out gets CRLF -- so hashing raw bytes pins the checkout, not the content, and
    a reader on another clone cannot reproduce it. This rule is the bytes git stores: it equals
    `git cat-file blob HEAD:<path>` for both files below, and it is computable from the file alone,
    with no git, no `.gitattributes` and no `core.autocrlf` -- which is what
    `docs/benchmark/README.md`'s offline-reproduction promise needs.
    """
    return hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()


def _digest(path):
    with open(_require(path, "a digested input"), "rb") as fh:
        return _digest_bytes(fh.read())


def _fold():
    """The harness's own report over the committed fixture, folded once per session.

    Nothing is re-implemented: `load_corpus` materialises the fixture exactly as the command line
    does, and `report` is the function the CLI prints from.
    """
    if "document" not in _FOLD:
        _require(_FIXTURE, "the declared fixture")
        from types import SimpleNamespace
        lines, source, host = variants.load_corpus(SimpleNamespace(
            fixtures=_FIXTURE, manifest=None, root=None, run=None, workdir=None))
        _FOLD["document"] = variants.report(lines, host=host, key="replay", source=source)
    return _FOLD["document"]


def _cells(line):
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _tables(text):
    """Every Markdown table of the page, as `(header, rows)`; a separator line starts one."""
    lines = text.splitlines()
    tables, index = [], 0
    while index < len(lines):
        if (lines[index].lstrip().startswith("|") and index + 1 < len(lines)
                and set(lines[index + 1].replace("|", "").replace(" ", "")) <= set("-:")
                and "-" in lines[index + 1]):
            header, rows, cursor = _cells(lines[index]), [], index + 2
            while cursor < len(lines) and lines[cursor].lstrip().startswith("|"):
                rows.append(_cells(lines[cursor]))
                cursor += 1
            tables.append((header, rows))
            index = cursor
        else:
            index += 1
    return tables


def _table(text, *needles):
    """The one table whose header carries every needle, and its rows. Two matches is an error:
    a duplicate table would make "the figure the page quotes" ambiguous."""
    found = [rows for header, rows in _tables(text)
             if all(needle in " | ".join(header) for needle in needles)]
    assert len(found) == 1, (f"the page needs exactly one table whose header carries {needles}, "
                             f"found {len(found)}")
    return found[0]


def _number(cell):
    """A cell as an integer: thousands separated by spaces (plain, narrow or no-break), a French
    decimal comma in prose cells, a sign either ASCII or typographic."""
    cleaned = DIGITS.sub("", cell.replace("\u2212", "-").replace("\u00a0", "")
                         .replace("\u202f", "").replace(",", "").replace("**", ""))
    return int(cleaned)


def _triple(cell):
    """`1 / 1 / 1` as three integers; three cells, so a missing one fails here rather than
    silently comparing a shorter tuple."""
    parts = [part.strip() for part in cell.split("/")]
    assert len(parts) == 3, f"expected three counters in {cell!r}, got {len(parts)}"
    return tuple(_number(part) for part in parts)


def _variant_rows(rows, first=0):
    """The rows of a table keyed by the variant letter they name in cell `first`."""
    keyed = {}
    for row in rows:
        match = re.match(r"^([A-G])\b", row[first])
        if match:
            assert match.group(1) not in keyed, f"variant {match.group(1)} appears twice"
            keyed[match.group(1)] = row
    return keyed


def _measured():
    """What the page must say, derived from the harness alone: totals, per cycle, the two blocks,
    the marginal, the guard, H and I."""
    document = _fold()
    totals = {}
    for name in VARIANTS:
        entry = document["totals"][name]
        totals[name] = {
            "kept": tuple(entry[field] for field in
                          ("observations", "refs", "symbols", "extract_chars", "chars")),
            # Printed as three counters; the extract volume lost is stated in the prose, so it
            # is compared there rather than invented as a fourth cell.
            "lost": tuple(entry["lost"][field] for field in
                          ("observations", "refs", "symbols")),
            "recovered": tuple(entry["recovered"][field] for field in
                               ("observations", "refs", "symbols", "extract_chars"))[:3],
            "prompt_chars": entry["prompt_chars"],
        }
    cycles = {}
    for cycle in document["cycles"]:
        for name in VARIANTS:
            entry = cycle["variants"][name]
            cycles[(cycle["cycle"], name)] = {
                "kept": tuple(entry["kept"][field] for field in
                              ("observations", "refs", "symbols", "extract_chars", "chars")),
                "lost": tuple(entry["lost"][field] for field in
                              ("observations", "refs", "symbols")),
                "recovered": tuple(entry["recovered"][field] for field in
                                   ("observations", "refs", "symbols")),
                "prompt_chars": entry["prompt_chars"],
            }
    return document, totals, cycles


def test_the_page_is_present_with_the_seven_tables_it_quotes():
    # A pin over an absent or half-written page is a pin over nothing: the tables the page
    # promises are named here, so deleting one is a failure rather than a quieter pin.
    text = _page()
    for needles in (("variante", "charge du plafond"), ("cycle", "variante", "charge (car.)"),
                    ("période", "variantes"), ("refs écartés", "violations"),
                    ("sessions déposées par la fenêtre",), ("mesure (H)",), ("mesure (I)",)):
        _table(text, *needles)
    assert text.count("(#130)") >= 1, "the page no longer names the ticket it answers"
    assert "16 000" in text and "8 sessions" in text, "the window and the cap are not restated"


def test_every_total_the_page_quotes_is_the_one_the_harness_measured():
    _document, totals, _cycles = _measured()
    rows = _variant_rows(_table(_page(), "variante", "charge du plafond", "récupérés"))
    assert set(rows) == set(VARIANTS), f"the totals table names {sorted(rows)}, not A-G"
    for name, row in rows.items():
        measured = totals[name]
        # obs. | refs | sym. | extraits | charge du plafond | perdus | récupérés | prompt
        assert _number(row[1]) == measured["kept"][0]
        assert _number(row[2]) == measured["kept"][1]
        assert _number(row[3]) == measured["kept"][2]
        assert _number(row[4]) == measured["kept"][3]
        assert _number(row[5]) == measured["kept"][4]
        assert _triple(row[6]) == measured["lost"]
        assert _triple(row[7]) == measured["recovered"]
        assert _number(row[8]) == measured["prompt_chars"]


def test_the_groups_the_page_says_coincide_really_do():
    # The page states that C, D, E and G coincide with A and that F coincides with B. That claim is
    # a table of coincidences, not a rounding: it is checked against the fold, so the day one of
    # them separates the page stops being true.
    _document, totals, _cycles = _measured()
    for name in COINCIDES_WITH_A:
        assert totals[name] == totals["A"], f"{name} no longer coincides with A"
    for name in COINCIDES_WITH_B:
        assert totals[name] == totals["B"], f"{name} no longer coincides with B"


def test_every_cycle_row_the_page_quotes_is_the_one_the_harness_measured():
    text = _page()
    _document, _totals, cycles = _measured()
    rows = _table(text, "cycle", "variante", "charge (car.)")
    assert len(rows) == len(cycles), (f"the per-cycle table has {len(rows)} rows, the fold "
                                     f"{len(cycles)}")
    seen = set()
    for row in rows:
        key = (_number(row[0]), row[1])
        assert key in cycles, f"the page names a cycle/variant the fold does not have: {key}"
        assert key not in seen, f"{key} appears twice"
        seen.add(key)
        measured = cycles[key]
        assert _number(row[2]) == measured["kept"][0]
        assert _number(row[3]) == measured["kept"][1]
        assert _number(row[4]) == measured["kept"][2]
        assert _number(row[5]) == measured["kept"][3]
        assert _number(row[6]) == measured["kept"][4]
        assert _number(row[7]) == measured["prompt_chars"]
        assert _triple(row[8]) == measured["lost"]
        assert _triple(row[9]) == measured["recovered"]
    assert seen == set(cycles)


def test_the_cold_start_split_is_the_one_the_harness_measured():
    document = _fold()
    rows = _table(_page(), "période", "variantes")
    assert len(rows) == 3, "the split is one cold-start line and the two later groups"
    cold = rows[0]
    assert "froid" in cold[0]
    assert _number(cold[1]) == document["cold_start"]["cycles"]
    assert [int(_number(cold[index])) for index in (3, 4, 5, 6, 7)] == [
        document["cold_start"]["variants"]["A"][field] for field in
        ("observations", "refs", "symbols", "extract_chars", "prompt_chars")]
    for row, names in zip(rows[1:], (COINCIDES_WITH_A, COINCIDES_WITH_B)):
        assert [int(_number(row[index])) for index in (3, 4, 5, 6, 7)] == [
            document["later"]["variants"][names[0]][field] for field in
            ("observations", "refs", "symbols", "extract_chars", "prompt_chars")]
        assert _number(row[1]) == document["later"]["cycles"]
        # Every variant the line names must really have those figures.
        for name in names:
            assert document["later"]["variants"][name]["prompt_chars"] == _number(row[7])


def test_the_recurrence_marginal_is_the_one_the_harness_measured():
    document = _fold()
    marginal = document["recurrence_marginal"]
    rows = _table(_page(), "cycle 0", "cycle 1", "total")
    by_label = {row[0]: row for row in rows}
    same = by_label["refs retenus identiques (F = G)"]
    # One column per cycle, then the total: the page and the fold agree on how many there are.
    total_column = 1 + len(marginal["per_cycle"])
    assert len(same) == total_column + 1, "the page's marginal table has the wrong number of cycles"
    for index, cycle in enumerate(marginal["per_cycle"]):
        assert (same[1 + index].strip("*") == "oui") == cycle["same_refs"], cycle["cycle"]
    assert same[total_column].startswith(str(marginal["cycles_differing"]))
    for label, field in (("Δ observations", "observations"), ("Δ refs", "refs"),
                         ("Δ symboles", "symbols"), ("Δ extraits (car.)", "extract_chars")):
        row = by_label[label]
        for index, cycle in enumerate(marginal["per_cycle"]):
            assert _number(row[1 + index]) == cycle["kept"][field], (label, cycle["cycle"])
        assert _number(row[total_column]) == marginal["total"][field]
    row = by_label["Δ prompt (car.)"]
    for index, cycle in enumerate(marginal["per_cycle"]):
        assert _number(row[1 + index]) == cycle["prompt_chars"]
    assert _number(row[total_column]) == marginal["total"]["prompt_chars"]
    assert marginal["cycles_differing"] == 1, "the page says one cycle out of four"


def test_the_refusal_guard_the_page_publishes_is_the_one_the_harness_measured():
    document = _fold()
    rows = _variant_rows(_table(_page(), "refs écartés", "violations"))
    assert set(rows) == set(VARIANTS)
    for name, row in rows.items():
        measured = document["guard"][name]
        assert _number(row[1]) == measured["dropped_refs"]
        assert _number(row[2]) == measured["dropped_refs_resolving"] == 0
        assert _number(row[3]) == measured["symbols_checked"]
        assert _number(row[4]) == measured["resolved_more_than_the_digest_would"] == 0
        assert _number(row[5]) == measured["stale_kept"] == 0
        assert _number(row[6]) == len(measured["violations"]) == 0
        assert _number(row[7]) == measured["dropped_refs_valid"] == 2
        assert measured["dropped_refs_valid_fraction"] == 1.0
        assert measured["dropped_refs_unverifiable"] == 0
        # The guard is a measurement only where the corpus tree is on disk: say so per variant.
        assert measured["roots_present"] == measured["cycles"]
    # The line of the page that states the SUM of the seven variants, so a reader cannot take it
    # for a per-variant figure: the test checks both readings.
    text = _page()
    assert sum(document["guard"][n]["dropped_refs"] for n in VARIANTS) == 14
    assert sum(document["guard"][n]["symbols_checked"] for n in VARIANTS) == 205
    assert "14 dropped refs, 205 symbols asked" in text
    assert "somme des sept variantes" in text


def test_the_window_eviction_the_page_publishes_is_the_one_the_harness_measured():
    # #130 is about digest SELECTION, and the eight-session window is the half of it no variant
    # touches. A page that says the window is never reached measures only retention, so the fixture
    # forces an overflow and this pins what the page prints about it: which sessions the window
    # dropped, what they carried, and what it still holds.
    document = _fold()
    overflowing = [cycle for cycle in document["cycles"]
                   if cycle["window_dropped"]["sessions"]]
    assert overflowing, "no cycle of the fixture overflows the window: the page's case is gone"
    rows = {row[0]: row for row in _table(_page(), "sessions déposées par la fenêtre")}
    for cycle in document["cycles"]:
        if cycle["window_dropped"]["sessions"]:
            continue
        assert str(cycle["cycle"]) not in rows, (
            f"the page gives cycle {cycle['cycle']} an eviction row, and the fold dropped nothing")
    for cycle in overflowing:
        row = rows[str(cycle["cycle"])]
        dropped = cycle["window_dropped"]
        assert str(len(dropped["sessions"])) in row[1]
        for name in dropped["sessions"]:
            assert f"`{name}`" in row[1], f"the page does not name the session {name} the window dropped"
        carried = [part.strip() for part in row[2].split("/")]
        assert len(carried) == 5, f"expected five counters in {row[2]!r}"
        assert [_number(part) for part in carried] == [
            dropped["material"][field] for field in
            ("observations", "refs", "symbols", "extract_chars", "chars")]
        held = [part.strip() for part in row[3].split("/")]
        assert len(held) == 2, f"expected two counters in {row[3]!r}"
        assert [_number(part) for part in held] == [
            cycle["in_window"]["observations"], cycle["in_window"]["chars"]]


def test_H_and_I_are_reported_apart_and_never_as_eighth_and_ninth_rows():
    document = _fold()
    text = _page()
    assert document["separate"] == ["H", "I"]
    totals = _variant_rows(_table(text, "variante", "charge du plafond", "récupérés"))
    assert set(totals) == set(VARIANTS), "H or I has been folded into the A-G table"
    slimming = document["slimming"]["total"]
    h_rows = {row[0]: row for row in _table(text, "mesure (H)")}
    assert _number(h_rows["prompt rendu par A"][1]) == slimming["prompt_chars"]
    for section, label in (("instructions", "section `instructions`"),
                           ("sessions", "section `sessions`"),
                           ("excerpts", "section `excerpts`"),
                           ("comments", "section `comments`"),
                           ("signals", "section `signals`")):
        assert _number(h_rows[label][1]) == slimming["sections"][section]
    assert _number(h_rows["indentation du rendu (espaces de tête)"][1]) == slimming["indent_chars"]
    assert _number(h_rows["prompt re-rendu **sans** la section des commentaires"][1]) == \
        slimming["comments_not_rendered"]
    assert _number(h_rows["économisé par le non-rendu des commentaires"][1]) == \
        slimming["saved_by_dropping_comments"]
    split = document["symbolic_split"]
    i_rows = {row[0]: row for row in _table(text, "mesure (I)")}
    assert split["status"] == "projection" and "projection" in i_rows["statut"][1]
    assert _number(i_rows["observations écartées par le plafond (A)"][1]) == \
        split["total"]["dropped_units"]
    assert _number(i_rows["dont lectures complètes"][1]) == split["total"]["dropped_complete_units"]
    assert _number(i_rows["déclarations qu'elles portent"][1]) == \
        split["total"]["dropped_declarations"]
    assert _number(i_rows["extraits écartés (car.)"][1]) == split["total"]["dropped_extract_chars"]
    assert _number(i_rows["volume récupérable"][1]) == split["total"]["recoverable_extract_chars"]


def _pair(units):
    """One side of a before/after pair as the page writes it: path, refs and charge, joined by the
    French conjunction, so the figures are compared and the wording is not."""
    parts = []
    for unit in units:
        chars = f"{unit['chars']:,}".replace(",", " ")
        parts.append(f"`{unit['path']}` (`{'`, `'.join(unit['refs'])}`, {chars} car.)")
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " et " + parts[-1]


def test_the_before_after_pairs_are_the_ones_the_harness_kept():
    document = _fold()
    rows = _table(_page(), "avant", "après")
    assert len(rows) == len(document["examples"]), (f"the page shows {len(rows)} pairs, the fold "
                                                   f"{len(document['examples'])}")
    for row, example in zip(rows, document["examples"]):
        assert _number(row[0]) == example["cycle"]
        assert row[1] == example["variant"]
        # The pair names paths, refs and characters -- never the code, which no page may print.
        assert _pair(example["before"]) in row[2]
        assert _pair(example["after"]) in row[3]


def test_the_missing_corpus_is_named_with_the_figures_the_command_prints(tmp_path):
    # The page's absence is a measurement too: it must be the manifest's own 28 of 28, and the
    # command it prints must be the one the harness answers with exit 1.
    _page_text = _page()
    out = tmp_path / "out"
    with pytest.raises(SystemExit) as exit_info:
        variants.main(["--manifest", _require(_MANIFEST, "the attested manifest"),
                       "--root", str(tmp_path / "absent"), "--out", str(out)])
    document = json.loads((out / "report.json").read_text(encoding="utf-8"))
    presence = document["presence"]
    assert presence["transcripts_missing"] == presence["attempts"] == 28
    assert presence["roots_missing"] == presence["attempts"] == 28
    assert document["cycles"] == [] and document["totals"] == {}
    assert "28 of 28 attested transcripts" in str(exit_info.value)
    assert "28 of 28 attested transcripts and 28 of 28 attempt roots are missing" in _page_text
    assert "--manifest docs/benchmark/vibe-20261206/manifest.json" in _page_text
    assert "code de sortie" in _page_text and "**1**" in _page_text
    for key in ("cycles: []", "totals: {}", "cold_start: null", "recurrence_marginal: null",
                "guard: {}", "examples: []", "slimming: null", "symbolic_split: null"):
        assert key in _page_text, f"the page does not state {key}"


def test_report_json_is_the_harness_output_and_carries_no_content():
    document = _fold()
    report = _report()
    assert report["schema"] == "digest-variants-report/2"
    assert report["page"] == "docs/benchmark/digest-variants-130/README.md"
    assert report["window"] == document["window"] == 8
    assert report["budget"] == document["budget"] == 16_000
    assert report["inputs"] == document["inputs"]
    assert report["control_differs_from_the_product"] == 0
    for name in VARIANTS:
        entry, measured = report["totals"][name], document["totals"][name]
        assert entry["kept"] == {field: measured[field] for field in
                                 ("observations", "refs", "symbols", "extract_chars", "chars")}
        assert entry["lost"]["extract_chars"] == measured["lost"]["extract_chars"]
        assert entry["recovered"] == measured["recovered"]
        assert entry["prompt_chars"] == measured["prompt_chars"]
    assert [cycle["cycle"] for cycle in report["cycles"]] == \
        [cycle["cycle"] for cycle in document["cycles"]]
    for entry, measured in zip(report["cycles"], document["cycles"]):
        for name in VARIANTS:
            assert entry["variants"][name]["prompt_chars"] == \
                measured["variants"][name]["prompt_chars"]
            assert entry["variants"][name]["kept"] == {
                field: measured["variants"][name]["kept"][field] for field in
                ("observations", "refs", "symbols", "extract_chars", "chars")}
    # The cold-start split is published, so it is pinned too -- but only the counters the page's
    # split table prints, because every other one there is a sum over `cycles`.
    for block in ("cold_start", "later"):
        assert report[block]["cycles"] == document[block]["cycles"]
        for name in VARIANTS:
            assert report[block]["variants"][name]["kept"] == {
                field: document[block]["variants"][name][field] for field in
                ("observations", "refs", "symbols", "extract_chars", "chars")}
            assert report[block]["variants"][name]["prompt_chars"] == \
                document[block]["variants"][name]["prompt_chars"]
    assert report["guard"] == document["guard"]
    assert report["recurrence_marginal"]["total"] == document["recurrence_marginal"]["total"]
    assert report["slimming"]["total"] == document["slimming"]["total"]
    # I's block carries one key the harness does not: the reason beside its null counter.
    assert {key: report["symbolic_split"]["total"][key]
            for key in document["symbolic_split"]["total"]} == document["symbolic_split"]["total"]
    # The digests are the inputs whose drift would move every figure, and they still match -- under
    # the recorded rule, which the document has to state, or nobody can re-derive them.
    assert "sha256" in report["digests"]["rule"] and "LF" in report["digests"]["rule"]
    assert report["digests"]["fixture"] == _digest(_FIXTURE)
    assert report["digests"]["manifest"] == _digest(_MANIFEST)
    # The page quotes the same two digests beside the rule, so a reader can check them by eye.
    page = _page()
    assert report["digests"]["fixture"] in page and report["digests"]["manifest"] in page
    # Counters, digests and paths only: never a transcript, an extract or a prompt. The fixture's
    # code and the sessions' messages are the two things that would leak first.
    text = json.dumps(report, ensure_ascii=False)
    for leaked in ("return 1", "return str(value)", "read the files", "the store read and its "
                   "neighbour form one mechanism"):
        assert leaked not in text, f"the JSON carries content: {leaked!r}"


def test_the_recorded_digest_survives_the_checkout_it_lands_in(tmp_path):
    # Why this test exists: the first version of the report hashed the fixture's RAW bytes, so its
    # digest was true only in the worktree that wrote it -- the fixture sat there LF-encoded (written
    # in place) while the same file arrived CRLF in every other clone. This test writes the same
    # JSON twice, once per line ending, and demands ONE recorded digest for both: the old rule dies
    # on the first assertion, the recorded rule holds on the second.
    report = _report()
    for key, path in (("fixture", _FIXTURE), ("manifest", _MANIFEST)):
        raw = open(_require(path, f"the {key}"), "rb").read().replace(b"\r\n", b"\n")
        lf, crlf = tmp_path / f"{key}-lf.json", tmp_path / f"{key}-crlf.json"
        lf.write_bytes(raw)
        crlf.write_bytes(raw.replace(b"\n", b"\r\n"))
        assert hashlib.sha256(lf.read_bytes()).hexdigest() != \
            hashlib.sha256(crlf.read_bytes()).hexdigest(), \
            "the two checkouts must differ in bytes, or this test proves nothing"
        assert _digest(lf) == _digest(crlf), "the rule still depends on the checkout"
        assert _digest(lf) == report["digests"][key], "the recorded digest is not the normalised one"


def test_every_counter_report_json_could_not_measure_is_null_with_its_reason():
    # A zero would read as "measured, and nothing", which is the one thing these four are not.
    report = _report()
    for key in ("tokens", "cost_usd_per_variant"):
        assert report[key] is None, f"{key} is not measured and must be null"
        assert report[f"{key}_reason"].strip(), f"{key} is null without a reason beside it"
    split_total = report["symbolic_split"]["total"]
    assert split_total["recoverable_extract_chars"] == 0
    assert split_total["no_coherent_fit"] == 1
    assert report["absence"]["a_g_figures"] is None
    assert report["absence"]["a_g_figures_reason"].strip()
    assert report["collection"]["authorises"] is None
    assert report["collection"]["authorises_reason"].strip()
    assert report["collection"]["cost_usd_floor"] is None
    assert report["collection"]["cost_usd_floor_reason"].strip()
    assert report["collection"]["status"] == "proposal_only"
    # And the page never states an A-G figure for the attested corpus: the only numbers it gives
    # there are the presence counters of the manifest.
    text = _page()
    assert "28 of 28" in text
    assert "cycles: []" in text


def _published(tmp_path):
    """One `--publish` invocation's bytes, with this clone's CRLF folded to LF."""
    out = tmp_path / "published"
    variants.main(["--publish", str(out),
                   "--fixtures", _require(_FIXTURE, "the declared fixture"),
                   "--manifest", _require(_MANIFEST, "the attested manifest")])
    return (out / "report.json").read_bytes().replace(b"\r\n", b"\n")


# The one region a host cannot reproduce, bounded by the two lines `write_published` emits around
# it: the key that opens the block, and the next top-level key. The patterns tolerate indentation
# on purpose -- an indent drift must be *compared*, not mistaken for a file this writer did not
# write -- and each must bound the block exactly once.
_ENVIRONMENT_OPEN = re.compile(rb'\n +"environment":')
_ENVIRONMENT_SHUT = re.compile(rb'\n +"protocol":')


def _outside_environment(raw):
    """`raw` with the run's own `environment` region cut out: every byte a host must reproduce.

    The cut is textual because the writer's output is: one top-level key per line. Both boundaries
    must appear exactly once -- a file they cannot bound is not this writer's output, and a lane
    that guessed where the block ended would compare the wrong bytes.
    """
    opened, shut = _ENVIRONMENT_OPEN.findall(raw), _ENVIRONMENT_SHUT.findall(raw)
    assert len(opened) == 1 and len(shut) == 1, (
        f"the published file does not bound exactly one top-level `environment` block "
        f"({len(opened)} openings, {len(shut)} follow-up `protocol` keys): the writer's shape moved")
    start = _ENVIRONMENT_OPEN.search(raw).start()
    return raw[:start] + raw[_ENVIRONMENT_SHUT.search(raw, start).start():]


def test_the_host_lane_compares_the_bytes_and_not_a_re_serialisation():
    # Why this test exists: the host lane used to splice `environment` out of both files with
    # `json.loads` and re-dump both through one `json.dumps(document, indent=1)`. That normalises
    # every serialisation choice the writer made -- `indent=`, `separators`, `ensure_ascii`, the
    # trailing newline -- so a host would pass a `report.json` no container would ever write, and
    # only the container lane could catch the drift. The cut keeps bytes: the same document in
    # another serialisation must compare UNEQUAL outside the attestation.
    committed = open(_REPORT, "rb").read().replace(b"\r\n", b"\n")
    outside = _outside_environment(committed)
    assert b'"environment"' not in outside, "the cut left the attestation in the compared bytes"
    assert b'"harness_schema"' in outside and b'"protocol"' in outside, (
        "the cut took more than the attestation: its neighbours are what a host reproduces")
    document = json.loads(committed)
    for drift, why in ((json.dumps(document, indent=4).encode("utf-8") + b"\n", "indent=4"),
                       (committed.rstrip(b"\n"), "no trailing newline"),
                       (json.dumps(document, indent=1, ensure_ascii=False,
                                   separators=(",", ":")).encode("utf-8") + b"\n", "compact")):
        assert _outside_environment(drift) != outside, (
            f"a re-serialisation ({why}) of the same document compares equal outside the "
            f"attestation, so this lane is not a byte comparison")


def test_the_committed_report_is_what_one_invocation_writes(tmp_path):
    # The point of the whole writer: `report.json` beside the page is a COMMAND's output, not a
    # document assembled by hand from two runs. Regenerating it here and comparing the bytes is
    # what keeps it one: a field the writer stops emitting, a key order that drifts, a timestamp
    # that creeps in, or an absence block gathered by a second invocation all fail on the next run.
    # The comparison folds CRLF (this clone's `core.autocrlf=true`); the bytes git stores are LF.
    #
    # One block cannot be reproduced everywhere, and it is the run's own attestation: inside the
    # container this test demands the WHOLE file byte for byte, because the container is where the
    # committed document was produced; on a host every OTHER byte must match -- cut out of both,
    # byte for byte, never re-serialised -- and the container attestation is pinned by
    # `test_the_committed_report_attests_the_docker_run`. A host cannot reproduce a container's
    # `environment` block, and the split is what stops this pin from either demanding the
    # impossible or accepting a host-acquired attestation.
    written = _published(tmp_path)
    committed = open(_REPORT, "rb").read().replace(b"\r\n", b"\n")
    if variants.observed_environment()["lane"] == "container":
        assert written == committed, (
            "the committed report.json is not what the harness publishes: regenerate it with\n"
            "  python experiments/scripts/replay_digest_variants.py --publish "
            "docs/benchmark/digest-variants-130 --fixtures "
            "experiments/tests/fixtures/digest-variants-cycles.json --manifest "
            "docs/benchmark/vibe-20261206/manifest.json\n"
            "inside te-188-symbolic under --network none")
        return
    assert "environment" in json.loads(committed), (
        "the committed report.json carries no `environment` block, so it attests no Docker run: "
        "regenerate it inside te-188-symbolic under --network none")
    assert json.loads(written)["environment"]["lane"] == "host", (
        "a host run must attest the host: it may never claim the container lane")
    assert _outside_environment(written) == _outside_environment(committed), (
        "the committed report.json is not what the harness publishes outside its run attestation: "
        "regenerate it with\n"
        "  python experiments/scripts/replay_digest_variants.py --publish "
        "docs/benchmark/digest-variants-130 --fixtures "
        "experiments/tests/fixtures/digest-variants-cycles.json --manifest "
        "docs/benchmark/vibe-20261206/manifest.json\n"
        "inside te-188-symbolic under --network none")


def test_the_attestation_states_what_it_projects_and_the_page_carries_the_argument():
    # A machine document attests; it does not plead. ONE string says what the block is a
    # projection of, and the argument -- what that establishes, and notably that no image id is
    # observable from inside and nothing about the corpus is -- lives on the page, where prose
    # belongs. Both halves are pinned here, because moving the argument out of the JSON may not
    # make it unstated: the caveats have to be readable somewhere.
    block = _report()["environment"]
    # Five keys are measurements or a lane derived from one; `state` is the single sentence the
    # block spends on itself. An argument about what the run proves has no key here at all.
    assert set(block) == {"lane", "container", "system", "interpreter", "network", "state"}, (
        f"the block carries {sorted(block)}: an attestation states what it is a projection of and "
        f"nothing else")
    assert "proves" not in block and "does_not_prove" not in block
    assert block["state"] == variants.ATTESTED_STATE
    assert "projection" in block["state"], (
        "the one prose field no longer says the block is a projection of its own observations")
    # Prose wraps, so the page is read flattened: a caveat that moved a line still has to exist.
    flat = " ".join(_page().split())
    for caveat in ("Ce que le bloc prouve", "Ce qu'il ne prouve pas",
                   "aucun identifiant d'image n'est observable", "rien du corpus"):
        assert caveat in flat, (
            f"the page does not carry {caveat!r}: the argument left the JSON and landed nowhere")


def test_the_published_schema_version_names_what_it_added():
    # /2 is the version that carries the run's own `environment` block: the published shape
    # gained a top-level key, so the version says so, in the constant, in the committed file AND
    # in the writer's docstring -- a bump explained in no prose is a reader's silent break.
    assert variants.PUBLISHED == "digest-variants-report/2"
    assert _report()["schema"] == variants.PUBLISHED
    assert "digest-variants-report/2" in (variants.__doc__ or ""), (
        "the version is bumped in one constant and explained nowhere: the writer's own docstring "
        "should say what /2 adds to the shape")


def test_the_page_states_the_build_the_run_and_the_validations_it_attests():
    # P1 and P2 of the review: the offline lane has two halves and the page must not blur them.
    # The build installs the pinned parser stack, so it MAY use the network; the replay runs under
    # `--network none` and cannot. And the criterion asks the validations to be replayed under
    # Docker too, so the in-container test command is on the page with the three modules it runs --
    # never a self-graded "tests passed" field inside report.json, which attests a publishing
    # process, not an outcome.
    flat = " ".join(_page().split())
    for needed in ("une seule a le droit de toucher au réseau",
                   "docker build -t te-188-symbolic experiments/docker/symbolic-variants",
                   "python -m pytest -p no:cacheprovider -o addopts='' -q",
                   "experiments/tests/test_replay_digest_variants.py",
                   "experiments/tests/test_digest_variants_report.py",
                   "experiments/tests/test_replay_comment_budget.py",
                   "Les trois y passent"):
        assert needed in flat, f"the page no longer states {needed!r}"
    assert re.search(r"sha256:[0-9a-f]{64}", flat), (
        "the page names no image: the id is the one thing the document cannot attest")
    assert "tests passed" not in json.dumps(_report()), (
        "the document grades itself: it attests the publishing process, never a test outcome")


def test_the_committed_report_attests_the_docker_run_it_was_produced_by():
    # #130's last criterion is that the report attest its Docker execution, and prose is not an
    # attestation. These are the four facts the committed block must carry, each one something a
    # container can observe about itself and a host cannot claim: the marker that showed it was in
    # one, the interpreter the run used, and the route table under `--network none` -- which lists
    # a header and no route. A missing block, a null one, or one measured on a host fails here.
    block = _report().get("environment")
    assert block, "report.json attests no run: its `environment` block is absent"
    assert block["lane"] == "container", (
        f"the committed document attests the {block['lane']} lane, not a container run")
    assert block["container"]["detected"] is True
    # The marker and the interpreter are pinned to the digits the pinned image reports, not merely
    # to a shape: `experiments/docker/symbolic-variants/Dockerfile` pins `python:3.12-slim` by
    # digest and Docker writes `/.dockerenv`, so another value means either the image moved or the
    # block was written by hand. Both are a regeneration of this document, which is what the
    # criterion asks for -- a host states 3.12.13 and no marker at all.
    assert block["container"]["marker"] == "/.dockerenv"
    assert block["container"]["markers_checked"] == list(variants.CONTAINER_MARKERS)
    assert block["network"]["route_table"] == variants.ROUTE_TABLE
    assert block["network"]["rows"] == 0, (
        "the attested run must be the `--network none` one: `rows` counts the routes "
        "`/proc/net/route` lists, so a non-zero count names a container with at least one route "
        "configured, which is not the lane this document attests")
    assert block["network"]["rows_reason"] is None
    assert block["interpreter"]["version"] == "3.12.16", (
        "the pinned image reports 3.12.16 (3.12.13 on this checkout's host venv): another version "
        "is a moved pin or a hand-written attestation")
    assert block["interpreter"]["implementation"] == "CPython"
    page = _page()
    for fact in (block["container"]["marker"], variants.ROUTE_TABLE,
                 block["interpreter"]["version"]):
        assert fact in page, f"the page does not state {fact!r}, so a reader cannot check it"


def test_the_attestation_is_one_projection_of_the_observation_it_records():
    # The reproduction a host can run: the block is a PROJECTION of the observation it records, so
    # re-projecting the recorded observation has to give the block back byte for byte. Every field
    # a hand edit could touch -- the marker, the lane that follows from it, the interpreter, the
    # route count -- moves the projection, so an edited attestation is not the one this run wrote.
    block = _report()["environment"]
    observation = {"marker": block["container"]["marker"], "system": block["system"],
                   "implementation": block["interpreter"]["implementation"],
                   "version": block["interpreter"]["version"],
                   "rows": block["network"]["rows"],
                   "rows_reason": block["network"]["rows_reason"]}
    assert variants.environment_block(observation) == block
    for field, edited in (("marker", None), ("version", "0.0.0"), ("rows", 3),
                          ("system", "Darwin")):
        try:
            produced = variants.environment_block(dict(observation, **{field: edited}))
        except ValueError:
            continue
        assert produced != block, f"editing {field} leaves the attestation unchanged"
    # And the projection refuses the one observation a container lane cannot make: a marker with no
    # network evidence beside it is not the attestation this document publishes.
    with pytest.raises(ValueError):
        variants.environment_block(dict(observation, rows=None))


def test_a_host_run_attests_the_host_and_has_no_option_to_claim_the_container(tmp_path):
    # C3: the block is measured, never asserted. On a host it must say host, and it must say WHY a
    # field it cannot measure is null rather than publish a zero -- the convention the page already
    # uses for `tokens` and `cost_usd_per_variant`. On this workstation that field is the route
    # count: macOS has no /proc.
    block = variants.observed_environment()
    # The harness's own probe, never a second copy of it: what decides the lane is one function,
    # and a test that re-derived the marker could pass while `--publish` decided otherwise.
    marker = variants._container_marker()
    assert block["container"]["marker"] == marker
    assert block["container"]["detected"] is (marker is not None)
    assert block["lane"] == ("container" if marker else "host")
    assert block["interpreter"]["version"] == platform.python_version()
    if os.path.exists(variants.ROUTE_TABLE):
        assert isinstance(block["network"]["rows"], int)
        assert block["network"]["rows_reason"] is None
    else:
        assert block["network"]["rows"] is None, (
            "no route table is readable here, so the row count is not a measurement")
        assert block["network"]["rows_reason"].strip(), (
            "an unmeasurable route count is null WITH its reason")
    # And no option can claim the lane an operator did not run in: the flags that would make this
    # forgeable do not exist, so argparse refuses them before a byte is written.
    for flag in ("--docker", "--container", "--lane", "--environment"):
        with pytest.raises(SystemExit) as exit_info:
            variants.main(["--publish", str(tmp_path / flag.strip("-")),
                           "--fixtures", _require(_FIXTURE, "the declared fixture"),
                           "--manifest", _require(_MANIFEST, "the attested manifest"),
                           flag, "container"])
        assert exit_info.value.code == 2, f"{flag} is an option the harness accepts"
        assert not (tmp_path / flag.strip("-") / "report.json").exists()


def test_publish_refuses_to_invent_the_absence_it_did_not_gather(tmp_path):
    # The absence block is a measurement of the attested corpus, so it is gathered by the same
    # invocation. A publish run that was not given the manifest has no presence counters, and it
    # exits rather than publishing an absence nobody looked at.
    with pytest.raises(SystemExit) as exit_info:
        variants.main(["--publish", str(tmp_path / "published"),
                       "--fixtures", _require(_FIXTURE, "the declared fixture")])
    assert "absence" in str(exit_info.value)
    assert not (tmp_path / "published" / "report.json").exists()
