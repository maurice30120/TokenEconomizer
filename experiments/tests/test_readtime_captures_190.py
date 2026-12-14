"""The #190 measurement script's machinery, pinned on inputs a checkout can produce.

The corpus the page measures is archived outside git, so the figures there cannot be regenerated
here. What can be pinned is the machinery around them: a recorded series of one attempt whose
session printed a declaration is captured and folded into one observation, a text the tree does not
hold is refused by name, and a capture taken on a real checkout is admitted and delivered with a
hand-written candidate standing in for the proposer.
"""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import replay_readtime_captures as replay  # noqa: E402

SOURCE = ("import os\n"
          "\n"
          "\n"
          "def alpha(value):\n"
          "    \"\"\"First.\"\"\"\n"
          "    return value + 1\n"
          "\n"
          "\n"
          "def beta(value):\n"
          "    \"\"\"Second, and the one this lane learns.\"\"\"\n"
          "    total = value * 2\n"
          "    return total\n")

ALPHA = ("def alpha(value):\n"
         "    \"\"\"First.\"\"\"\n"
         "    return value + 1")

BETA = ("def beta(value):\n"
        "    \"\"\"Second, and the one this lane learns.\"\"\"\n"
        "    total = value * 2\n"
        "    return total\n")


def recorded_attempt(tmp_path, prints):
    """One attempt directory as the harness leaves it: a `tree`, and one Vibe session whose single
    shell result printed `prints`."""
    attempt = tmp_path / "series" / "20261212T203640Z__000__vibe__task__code-memory-only__s0"
    (attempt / "tree").mkdir(parents=True)
    (attempt / "tree" / "source.py").write_text(SOURCE)
    session = attempt / "vibe-home" / "logs" / "session" / "unified" / "s1"
    replay._write_session(str(session), "what does beta do?", "sed -n '9,12p' source.py", prints)
    return str(attempt)


def test_a_recorded_session_that_printed_a_declaration_is_captured_and_folded(tmp_path):
    """The hook half, on a series a checkout can produce: the window locates in the tree the
    attempt archived, its declaration is captured with the proof over its own tokens, and the fold
    turns it into one observation -- the absence of a capture is what the archived sessions of #166
    show, and this is the shape they would have had."""
    attempt = recorded_attempt(tmp_path, BETA)
    report = replay.series_measurement([os.path.dirname(attempt)], str(tmp_path / "work"))
    assert report["alias"] is None
    (row,) = report["sessions"]
    assert (row["results"], row["captures"], row["declarations"]) == (1, 1, 1)
    assert row["folded"]["observations"] == 1 and row["folded"]["units"] == 1
    assert row["refused"] == {}
    assert report["totals"]["declarations"] == 1 and report["refused"] == {}


def test_a_recorded_result_the_final_tree_does_not_hold_is_refused_by_name(tmp_path):
    """The figure's limit, asserted: a printed text the archived tree no longer holds locates
    nowhere, so it is refused `text-not-in-file` here however well it may have located at the
    instant it was returned -- which is why the page calls the replay an indication and never a
    production result."""
    attempt = recorded_attempt(tmp_path, BETA.replace("value * 2", "value * 3"))
    report = replay.series_measurement([os.path.dirname(attempt)], str(tmp_path / "work"))
    (row,) = report["sessions"]
    assert (row["captures"], row["declarations"], row["folded"]["observations"]) == (0, 0, 0)
    assert row["refused"] == {"text-not-in-file": 1}
    assert report["refused"] == {"text-not-in-file": 1}
    assert "END state" in report["limit"]


def test_a_capture_taken_on_a_real_checkout_is_admitted_and_delivered(tmp_path):
    """The other half: a declaration of a real checkout, printed the way a shell result carries it,
    captured by the product's hook, folded in C, cited by a hand-written candidate and delivered
    after a mention -- with no model call anywhere."""
    (tmp_path / "checkout" / "pkg").mkdir(parents=True)
    (tmp_path / "checkout" / "pkg" / "source.py").write_text(SOURCE)
    report = replay.checkout_measurement(str(tmp_path / "checkout"), str(tmp_path / "work"))
    assert (report["path"], report["symbol"]) == (os.path.join("pkg", "source.py"), "alpha")
    assert report["captured"] is True and report["capture"]["offset"] == 4
    assert report["capture"]["declarations"] == {"alpha": {"offset": 4, "lines": 3}}
    assert report["catalogue"] == [{"path": os.path.join("pkg", "source.py"),
                                    "symbols": ["alpha"], "refs": ["readtime/0.0"],
                                    "chars": len(ALPHA)}]
    assert (report["admitted"], report["reason"]) == (True, None)
    assert report["delivered"] is True and report["delivered_chars"] > 0


def test_a_checkout_where_nothing_declares_anything_is_refused_not_invented(tmp_path):
    """The measurement refuses to publish a figure over an empty input: a checkout whose files
    declare nothing raises instead of reporting a zero that reads as work done."""
    (tmp_path / "checkout").mkdir()
    (tmp_path / "checkout" / "source.py").write_text("VALUE = 1\nOTHER = VALUE + 1\n")
    with pytest.raises(SystemExit):
        replay.checkout_measurement(str(tmp_path / "checkout"), str(tmp_path / "work"))


def test_the_report_is_json_and_carries_both_halves(tmp_path):
    """The document the page's figures come from: one shape, two halves, and the limit stated in
    the half it applies to -- so a figure can never be read off it without its caveat."""
    (tmp_path / "checkout").mkdir()
    (tmp_path / "checkout" / "source.py").write_text(SOURCE)
    attempt = recorded_attempt(tmp_path, BETA)
    out = tmp_path / "out"
    report = replay.main(["--series", os.path.dirname(attempt), "--checkout",
                          str(tmp_path / "checkout"), "--out", str(out)])
    assert report["schema"] == "readtime-captures/1"
    stored = json.loads((out / "report.json").read_text())
    assert sorted(stored) == ["checkout", "hook_replay", "schema"]
    assert stored["schema"] == report["schema"]
