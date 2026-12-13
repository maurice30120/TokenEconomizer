"""Knowledge off is an install without Knowledge: the guardrail for every refactor in #38.

With Knowledge disabled, a whole repository life driven by REAL hook events -- sessions
starting, prompt-turns with tool calls and failures, sessions ending -- followed by each
session's fold (inline: TE_FOLD_SYNC) must leave exactly what an install without Knowledge
leaves: the same hook outputs, the same persisted state, the same Injected Block, the same
ledger rows and the same proposer-call count. The tests #32-#37 and #42-#45 refactor the
Knowledge code and the native seams it touches; these tests are what their "no behaviour
change" claim is checked against, so they assert external behaviour only (hook stdout,
state files, ledger rows, model-call counts) and no helper or module-internal name.

The instrumentation half: with Knowledge disabled, no Knowledge module may be imported, no
Knowledge state opened and no mention search run -- on the hook path and on the fold path
alike (the fold runs inside the SessionEnd hook call here, so one watched process covers
both). A mention search cannot happen without importing `tokeneconomizer.knowledge` (its
match code lives there), so the module watch covers it.

The expected reports are NOT recomputed with the code under test: each is a literal
captured from native behaviour, by running tests/drivers/knowledge_off_session.py against
an install without Knowledge (origin/main, commit 747b801, extracted with `git archive`).
Recapture the same way -- never from this branch -- when native behaviour itself
legitimately changes; the golden diff is then the review of that change.
"""
import json
import os
import subprocess
import sys

import pytest

from tests.test_knowledge_injection import cards  # noqa: F401  (a Knowledge-on environment)
from tests.test_live_hooks import call, env, repo  # noqa: F401  (fixtures, and helpers)
from tests.test_live_hooks import store_for, write_session

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DRIVER = os.path.join(REPO, "tests", "drivers", "knowledge_off_session.py")
GOLDEN = {"on": os.path.join(REPO, "tests", "golden", "knowledge_off_microskills_on.json"),
          "off": os.path.join(REPO, "tests", "golden", "knowledge_off_microskills_off.json")}
# What the learned fact says; the sessions that ran the working form see it injected.
CLAIM = "`pytest …` fails here with command not found; `python -m pytest …` works."


def _driven_report(mode, tmp_path):
    """The driver's report for one full run: 6 trap sessions, then 2 that run the working
    form, micro-skills in `mode` throughout, Knowledge off."""
    work = tmp_path / mode
    work.mkdir()
    run = subprocess.run([sys.executable, DRIVER, REPO, str(work), mode],
                         capture_output=True, text=True, timeout=600)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def _golden(mode):
    with open(GOLDEN[mode], encoding="utf-8") as fh:
        return json.load(fh)


def _differences(actual, expected, limit=6, width=600):
    """What differs between a report and its golden, named: a bare `!=` on a dict of forty
    state files says nothing about which file, and the answer is usually one of them."""
    def shorten(value):
        text = value if isinstance(value, str) else repr(value)
        return text if len(text) <= width else text[:width] + "…"

    if isinstance(actual, dict) and isinstance(expected, dict):
        names = [n for n in sorted(set(actual) | set(expected))
                 if actual.get(n) != expected.get(n)]
        return [f"{n}: {shorten(actual.get(n))} != {shorten(expected.get(n))}"
                for n in names[:limit]] + (["…"] if len(names) > limit else [])
    if isinstance(actual, list) and isinstance(expected, list) and len(actual) == len(expected):
        return [f"[{i}]: {shorten(a)} != {shorten(e)}"
                for i, (a, e) in enumerate(zip(actual, expected)) if a != e][:limit]
    return [f"{shorten(actual)} != {shorten(expected)}"]


@pytest.mark.parametrize("mode", ["on", "off"])
def test_a_full_session_with_knowledge_off_is_an_install_without_knowledge(mode, tmp_path):
    """Micro-skills enabled (`on`: learning and the proposer), then disabled. Everything a
    host or a person can see -- hook outputs, persisted state, Injected Block, ledger,
    proposer calls -- matches the literal captured from an install without Knowledge."""
    report = _driven_report(mode, tmp_path)
    golden = _golden(mode)
    for key in ("hook_outputs", "state", "ledger", "model_calls"):
        assert report[key] == golden[key], (
            f"micro-skills {mode}: {key} differ from an install without Knowledge -- "
            + "\n".join(_differences(report[key], golden[key])))

    # The ticket's named properties, spelled out so a failure reads like the spec.
    injected = [o for o in report["hook_outputs"]
                if CLAIM in (o.get("hookSpecificOutput") or {}).get("additionalContext", "")]
    assert len(injected) == (4 if mode == "on" else 0)      # s4, s5, p0, p1: after the gate
    assert report["model_calls"] == ({"claude_call": 3} if mode == "on" else {})
    # And Knowledge never woke: no module loaded (mention search needs one), no state read.
    assert report["knowledge_modules"] == []
    assert report["knowledge_state_reads"] == []


def test_the_golden_reports_carry_nothing_of_the_machine_that_captured_them():
    """A golden that leaked a path or a clock would compare unequal on every other run, so
    it would guard nothing; and a golden that itself woke Knowledge was not captured from
    an install without it."""
    for mode, path in GOLDEN.items():
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        assert "/tmp" not in text and "/private" not in text and "/Users" not in text, mode
        report = json.loads(text)
        assert report["knowledge_modules"] == [] and report["knowledge_state_reads"] == []


def test_a_session_that_was_given_cards_folds_with_knowledge_off(cards, repo, tmp_path):
    """A session that delivered Knowledge cards while Knowledge was on keeps them in its
    ledger row once Knowledge is off at the fold -- the fold must not crash on the row it
    left keyless -- and a session that got no cards leaves no Knowledge key at all."""
    tp = write_session(str(tmp_path / "k.jsonl"), [("read b", [
        ("Read", {"file_path": f"{repo}/b.py"}, "observed", False)])])
    base = {"session_id": "k", "transcript_path": tp, "cwd": repo}
    call(cards, dict(base, hook_event_name="SessionStart", source="startup"))
    given = call(cards, dict(base, hook_event_name="PostToolUse", tool_name="Read",
                             tool_input={"file_path": f"{repo}/b.py"},
                             tool_response={"content": "def b_card(): return 1\n"}))
    assert "card for b.py" in given["hookSpecificOutput"]["additionalContext"]
    # Knowledge is off when the session ends: the fold carries the cards over regardless.
    off = {k: v for k, v in cards.items() if k != "TE_KNOWLEDGE"}
    call(off, dict(base, hook_event_name="SessionEnd", reason="other"))

    tp2 = write_session(str(tmp_path / "plain.jsonl"), [("read b", [
        ("Read", {"file_path": f"{repo}/b.py"}, "observed", False)])])
    base2 = {"session_id": "plain", "transcript_path": tp2, "cwd": repo}
    call(off, dict(base2, hook_event_name="SessionStart", source="startup"))
    call(off, dict(base2, hook_event_name="SessionEnd", reason="other"))

    rows = {r["session_id"]: r for r in store_for(off, repo).read_lines("ledger.jsonl")}
    assert set(rows["k"]["knowledge"]) == {"injected_cards", "injected_tokens"}
    assert rows["k"]["knowledge"]["injected_cards"]
    assert "knowledge" not in rows["plain"]
