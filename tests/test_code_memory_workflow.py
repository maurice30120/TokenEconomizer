import json
from pathlib import Path

import pytest

from tokeneconomizer.code_memory.provenance import Scope
from tokeneconomizer.code_memory.stage import CodeMemory, match_strength
from tokeneconomizer.plugin.config import load_config
from tests.fixtures import work_sequences
from tests.test_code_memory_pi import SOURCE, capture_read, pi_read, reads_session
from tests.test_code_memory_proof import SIX_FIELDS
from tests.test_live_hooks import call, env, repo, run_session  # noqa: F401


def test_code_memory_is_independent_and_disabled_by_default(tmp_path):
    assert not load_config(str(tmp_path), env={}).code_memory
    cfg = load_config(str(tmp_path), env={"TE_CODE_MEMORY": "on", "TE_MICROSKILLS": "off"})
    assert cfg.code_memory and cfg.microskills == "off"


def claude_prompt(text, stamp="2026-11-24T10:00:00.000Z"):
    """A real user message, as Claude Code writes one."""
    return {"type": "user", "timestamp": stamp,
            "message": {"role": "user", "content": [{"type": "text", "text": text}]}}


# The detector an earlier version's required shape put on every Code Memory: a command
# detector that never matches. Stored states carry it, and stay readable as they are.
LEGACY_DETECTOR = {"scope": "(?!)", "confirm": "(?!)"}

# The fixture a test admits on: a file that declares one symbol, because the unit of evidence is a
# declaration (#192) and a complete read of a file that declares nothing can be cited by nothing.
# `SOURCE_CODE_CHANGED` is the same file after an edit INSIDE that declaration, which is what
# invalidates its proof; `SUPPORT_CODE` is the second file the multi-source tests cite. One line
# each, so the read a transcript spells out is one numbered line.
SOURCE_CODE = "def observed(): return 1\n"
SOURCE_CODE_CHANGED = "def observed(): return 2\n"
SUPPORT_CODE = "def support(): return 0\n"
ALPHA_CODE = "def alpha(): return 1\n"
ALPHA_CODE_CHANGED = "def alpha(): return 2\n"
BETA_CODE = "def beta(): return 1\n"
BETA_CODE_CHANGED = "def beta(): return 2\n"


def observed_module(lines):
    """A Python module whose one declaration is `lines` long.

    A file that is to be cited must be code: a complete read proves its declarations, so a
    long plain-text fixture -- the shape these budget tests were written with -- would retain
    its characters and prove nothing anyone could cite.
    """
    body = "".join(f"    line {n}\n" for n in range(lines))
    return f'def observed():\n    """\n{body}    """\n'



def fold_session(stage, tmp_path, i, names=("source.py",), command="pytest",
                 output="passed"):
    """Fold one Claude session whose request read each of `names` completely and ran
    `command`; its reads are the units `s<i>/0.0`, `s<i>/0.1`... of the first work sequence of
    session `s<i>/0`."""
    uses, results = [], []
    for n, name in enumerate(names):
        content = (tmp_path / name).read_text()
        lines = len(content.splitlines())
        uses.append({"type": "tool_use", "id": f"r{n}", "name": "Read",
                     "input": {"file_path": str(tmp_path / name)}})
        results.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"r{n}", "content": content}]},
            "toolUseResult": {"type": "text", "file": {
                "filePath": str(tmp_path / name), "content": content,
                "startLine": 1, "numLines": lines, "totalLines": lines}}})
    uses.append({"type": "tool_use", "id": "sh", "name": "Bash",
                 "input": {"command": command}})
    events = [claude_prompt("work on " + ", ".join(names)),
              {"type": "assistant", "message": {"content": uses}}, *results,
              {"type": "user", "message": {"content": [
                  {"type": "tool_result", "tool_use_id": "sh", "content": output}]}}]
    path = tmp_path / f"fold{i}.jsonl"
    path.write_text("\n".join(map(json.dumps, events)))
    stage.update(path, iid=f"s{i}")


def observed_stage(tmp_path, names=("source.py",), sessions=1):
    """A `CodeMemory` whose window holds a complete read of each of `names`, plus a passing
    pytest run, for each of `sessions` sessions (the host is Claude)."""
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    for i in range(sessions):
        fold_session(stage, tmp_path, i, names)
    return stage


def named_mentions(stage, text):
    """The mentions a tool call whose text is `text` makes, as the plugin's tool-call seam
    computes them from the stage's nameable signals: every signal the text names, with the
    strength of its match and the kind the contract carries."""
    return [(signal, path, match_strength(text, signal, kind), kind)
            for signal, path, kind in stage.nameable()
            if match_strength(text, signal, kind)]


def test_the_mentions_of_a_tool_call_are_the_only_selection_entry_point(tmp_path):
    """Task matching, selection by read and the render variant are gone: the structured
    mentions of one tool call are the only way Code Memory reaches a context."""
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    stage = observed_stage(tmp_path)
    assert not hasattr(stage, "relevant")
    for removed in ("task", "read"):
        with pytest.raises(TypeError):
            stage.selection(**{removed: "source.py"})


def test_one_complete_read_admits_and_injects_a_code_memory_in_the_same_cycle(tmp_path):
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    stage = observed_stage(tmp_path)
    assert stage.selection(mentions=named_mentions(stage, "cat source.py")) == ("", [])
    assert stage._admit({
        "id": "k", "claim": "Source is observed",
        "injection": "source.py holds the observed value",
        "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
        "detector": {"scope": "pytest", "confirm": "passed"}}) == (True, "admitted")
    fact = next(iter(stage.facts.values()))
    assert set(fact.spec) == {"id", "claim", "injection", "detector", "rev", "proof",
                              "provenance"}
    assert (fact.spec["rev"], fact.state) == (1, "ACTIVE")
    assert [proof["path"] for proof in fact.spec["proof"]] == ["source.py"]
    assert fact.spec["provenance"] == {
        "sources": [{"path": "source.py", "session": "s0", "symbol": "observed"}]}
    # Naming the read file is what delivers the card the same cycle admitted.
    text, _chosen = stage.selection(mentions=named_mentions(stage, "cat source.py"))
    assert "source.py holds the observed value" in text


def test_one_observed_read_is_proposed_admitted_and_injected_in_the_next_cycle(
        tmp_path, env, repo, monkeypatch):
    """The whole journey on one source: a session reads one file, the next fold proposes it on
    the shared cadence, admission is immediate, and the card reaches the next read."""
    from tokeneconomizer.plugin import sidecall
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    source = Path(repo) / "source.py"
    source.write_text(SOURCE_CODE)
    candidate = {"id": "k", "claim": "Source is observed",
                 "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                 "detector": {"scope": "pytest", "confirm": "passed"}}
    prompts = []

    def runner(prompt, model):
        prompts.append(prompt)
        return json.dumps({"facts": [candidate]}), 0

    monkeypatch.setattr(sidecall, "runner_for", lambda *a, **kw: runner)
    enabled = dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                   TE_TOOLPRUNE="off")
    for i in range(2):
        tp = tmp_path / f"one{i}.jsonl"
        tp.write_text("\n".join(map(json.dumps, [
            claude_prompt("read source.py"),
            {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "r", "name": "Read",
                 "input": {"file_path": str(source)}},
                {"type": "tool_use", "id": "sh", "name": "Bash",
                 "input": {"command": "pytest"}}]}},
            {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "r",
                 "content": "     1→def observed(): return 1"}]},
             "toolUseResult": {"type": "text", "file": {
                 "filePath": str(source), "content": SOURCE_CODE, "startLine": 1,
                 "numLines": 1, "totalLines": 1}}},
            {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "sh", "content": "passed"}]}},
        ])))
        run_session(enabled, repo, f"s{i}", str(tp))
    assert len(prompts) == 1
    assert "one or more {ref, symbol}" in prompts[0]
    ctx = LiveContext.build(ClaudeCode(), repo, enabled)
    stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    (fact,) = stage.facts.values()
    assert (fact.claim, fact.state) == ("Source is observed", "ACTIVE")
    assert [proof["path"] for proof in fact.spec["proof"]] == ["source.py"]
    assert "Source is observed" in json.dumps(call(enabled, {
        "hook_event_name": "PostToolUse", "session_id": "inject", "cwd": repo,
        "tool_name": "Read", "tool_input": {"file_path": "source.py"},
        "tool_response": {"content": "observed"}}))


@pytest.mark.parametrize("microskills", ["off", "distiller"])
def test_read_only_code_memory_has_its_own_proposal_contract(
        tmp_path, env, repo, monkeypatch, microskills):
    """One retained read needs neither commands nor repeated confirmations; the model gets
    an explicit sourced schema, even when its one call also mines native Facts."""
    from tokeneconomizer.plugin import sidecall
    prompts = []
    source = Path(repo) / "source.py"
    source.write_text(SOURCE_CODE)
    candidate = {"id": "read-only", "claim": "source.py contains observed",
                 "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                 "detector": {"kind": "proof"}}

    def runner(prompt, model):
        prompts.append(prompt)
        return json.dumps({"extractors": [], "facts": [candidate]}), 0

    monkeypatch.setattr(sidecall, "runner_for", lambda *a, **kw: runner)
    enabled = dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS=microskills,
                   TE_LOOPGUARD="off", TE_TOOLPRUNE="off")
    for i, events in enumerate([
            [claude_prompt("read source.py"), *claude_read(Path(repo), "source.py")],
            [claude_prompt("done", "2026-11-24T10:05:00.000Z")]]):
        path = tmp_path / f"read-only{i}.jsonl"
        path.write_text("\n".join(map(json.dumps, events)))
        run_session(enabled, repo, f"s{i}", str(path))
    assert len(prompts) == 1
    prompt = prompts[0]
    assert "No commands, tests, second session or confirmation count are required" in prompt
    assert '"sources": [{"ref":' in prompt
    assert '"detector": {"kind": "proof"}' in prompt
    assert "proof marker" in prompt
    assert "(?!)" not in prompt
    assert "source.py" in prompt and '"s0/0.0"' in prompt
    if microskills == "off":
        assert "2 citations" not in prompt and ">=2 iids" not in prompt
        assert "operating manual" not in prompt and "Existing feature names" not in prompt
    else:
        assert "Native Fact rules apply only to candidates WITHOUT sources" in prompt
        native_start = prompt.index("Native Fact context -- at most 4 native Facts")
        code_memory_start = prompt.index("Code Memory context -- at most 4 Code Memory candidates")
        assert native_start < prompt.index(">=2 iids") < code_memory_start
        assert ">=2 iids" not in prompt[code_memory_start:]
        assert "preserve any native extractors" in prompt
    assert "source.py contains observed" in json.dumps(call(enabled, {
        "hook_event_name": "PostToolUse", "session_id": "read-only-inject", "cwd": repo,
        "tool_name": "Read", "tool_input": {"file_path": "source.py"},
        "tool_response": {"content": "observed"}}))


def _learn_source_code_memory(tmp_path, env, repo, monkeypatch):
    from tokeneconomizer.plugin import sidecall
    source = Path(repo) / "source.py"
    source.write_text(SOURCE_CODE)
    other = Path(repo) / "support.py"
    other.write_text(SUPPORT_CODE)
    candidate = {"id": "k", "claim": "Source is observed",
                 "sources": [{"ref": "s1/0.0", "symbol": "observed"}, {"ref": "s1/0.1", "symbol": "support"}],
                 "detector": {"scope": "pytest", "confirm": "passed"}}
    monkeypatch.setattr(sidecall, "runner_for", lambda *a, **kw: lambda *a: (json.dumps({"facts": [candidate]}), 0))
    enabled = dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off", TE_TOOLPRUNE="off")
    for i in range(5):
        tp = tmp_path / f"hook{i}.jsonl"
        events = [
            claude_prompt("read both files"),
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "r", "name": "Read", "input": {"file_path": str(source)}}, {"type": "tool_use", "id": "r2", "name": "Read", "input": {"file_path": str(other)}}, {"type": "tool_use", "id": "sh", "name": "Bash", "input": {"command": "pytest"}}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "r", "content": "     1→def observed(): return 1"}]}, "toolUseResult": {"type": "text", "file": {"filePath": str(source), "content": SOURCE_CODE, "startLine": 1, "numLines": 1, "totalLines": 1}}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "r2", "content": "     1→def support(): return 0"}]}, "toolUseResult": {"type": "text", "file": {"filePath": str(other), "content": SUPPORT_CODE, "startLine": 1, "numLines": 1, "totalLines": 1}}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "sh", "content": "passed"}]}},
        ]
        tp.write_text("\n".join(map(json.dumps, events)))
        run_session(enabled, repo, f"s{i}", str(tp))
    return enabled


def test_a_code_memory_is_injected_once_per_session(tmp_path, env, repo, monkeypatch):
    enabled = _learn_source_code_memory(tmp_path, env, repo, monkeypatch)
    sid = "once"

    def start(source, host=None):
        call(enabled, {"hook_event_name": "SessionStart", "source": source, "session_id": sid, "cwd": repo}, host)

    def read(host=None):
        return "Source is observed" in json.dumps(call(enabled, {
            "hook_event_name": "PostToolUse", "session_id": sid, "cwd": repo,
            "tool_name": "Read", "tool_input": {"file_path": "source.py"}, "tool_response": {"content": "observed"}}, host))
    start("startup")
    assert read()
    assert not read()
    assert not read()
    start("resume")                       # Claude replays its context: nothing again
    assert not read()
    start("clear")
    assert read()
    assert not read()
    start("compact")
    assert read()
    # Another session is not affected by this one's memory.
    sid = "other-session"
    start("startup")
    assert read()


def test_a_resumed_session_keeps_the_code_memory_it_was_given(tmp_path, env, repo, monkeypatch):
    from tokeneconomizer.plugin.hosts import ClaudeCode
    # Copilot rebuilds a resumed conversation without its start context, but the Code Memory came
    # as tool context, which stays in the history: it is not given again.
    monkeypatch.setattr(ClaudeCode, "keeps_start_context", False)
    enabled = _learn_source_code_memory(tmp_path, env, repo, monkeypatch)

    def send(event, **kw):
        return json.dumps(call(enabled, dict({"hook_event_name": event, "session_id": "c1", "cwd": repo}, **kw)))
    def read():
        return send("PostToolUse", tool_name="Read", tool_input={"file_path": "source.py"},
                    tool_response={"content": "observed"})
    send("SessionStart", source="new")
    assert "Source is observed" in read()
    send("SessionStart", source="resume")
    assert "Source is observed" not in read()
    send("SessionStart", source="clear")
    assert "Source is observed" in read()


def test_hook_uses_current_proof_even_when_session_cache_is_warm(tmp_path, env, repo, monkeypatch):
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    enabled = _learn_source_code_memory(tmp_path, env, repo, monkeypatch)
    payload = {"hook_event_name": "PostToolUse", "session_id": "warm", "cwd": repo,
               "tool_name": "Read", "tool_input": {"file_path": "source.py"},
               "tool_response": {"content": "observed"}}
    assert "Source is observed" in json.dumps(call(enabled, payload))
    (Path(repo) / "support.py").write_text(SOURCE_CODE_CHANGED)
    assert "Source is observed" not in json.dumps(call(enabled, dict(payload, session_id="fresh")))
    (Path(repo) / "support.py").write_text(SUPPORT_CODE)
    assert "Source is observed" in json.dumps(call(enabled, dict(payload, session_id="restored")))
    # #6: the selection reads the last PUBLISHED stock and never waits on the mechanisms lock a
    # fold holds, so the call answers at once -- and a stock already emptied is still not
    # delivered, whatever this session was given before.
    ctx = LiveContext.build(ClaudeCode(), repo, enabled)
    with ctx.store.locked("mechanisms") as acquired:
        assert acquired
        assert "Source is observed" in json.dumps(call(enabled, dict(payload, session_id="held")))
        stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
        stage.facts.clear()
        stage.save(ctx.mech_dir)
    assert "Source is observed" not in json.dumps(call(enabled, dict(payload,
                                                                  session_id="emptied")))


def test_a_revision_replaces_the_stored_contract_at_once(tmp_path, monkeypatch):
    """A revision needs a changed contract or content, not a second confirmation: the stored
    spec and the card change in the same cycle, and the new proofs are checked at delivery."""
    from tokeneconomizer.microskills import distiller
    monkeypatch.setattr(distiller, "PROPOSE_EVERY", 3)
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    (tmp_path / "support.py").write_text(SUPPORT_CODE)
    names = ("source.py", "support.py")

    def candidate(claim="Source contains observed", session="s0", fid="suggestion"):
        return {"id": fid, "claim": claim,
                "sources": [{"ref": f"{session}/0.{n}", "symbol": symbol}
                            for n, symbol in enumerate(("observed", "support"))],
                "detector": {"scope": "pytest", "confirm": "passed"}}

    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    stage.runner = lambda *args: (json.dumps({"facts": [candidate()]}), 0)
    for i in range(3):
        fold_session(stage, tmp_path, i, names)
    assert "Source contains observed" in stage.selection(
        mentions=named_mentions(stage, "cat source.py"))[0]
    fid = next(k for k in stage.debug_row() if not k.startswith("_"))
    # The same contract again is no revision.
    for i in range(3, 6):
        fold_session(stage, tmp_path, i, names)
    assert stage.debug_row()[fid]["rev"] == 1
    assert "Source contains observed" in stage.selection(
        mentions=named_mentions(stage, "cat source.py"))[0]
    # A changed claim is one, and it is available at once.
    stage.runner = lambda *args: (
        json.dumps({"facts": [candidate("Revised observation", "s6", fid)]}), 0)
    for i in range(6, 9):
        fold_session(stage, tmp_path, i, names)
    assert stage.debug_row()[fid]["rev"] == 2
    assert "Revised observation" in stage.selection(
        mentions=named_mentions(stage, "cat source.py"))[0]
    # The new contract is verified again before every delivery.
    (tmp_path / "source.py").write_text(SOURCE_CODE_CHANGED)
    assert "Revised observation" not in stage.selection(
        mentions=named_mentions(stage, "cat source.py"))[0]
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    assert "Revised observation" in stage.selection(
        mentions=named_mentions(stage, "cat source.py"))[0]


def test_a_revision_on_other_proofs_is_a_variant_and_overwrites_nothing(tmp_path):
    """A revision is a revision of the SAME contract. A candidate proposed on another version of
    the code cannot replace a contract that is still valid in the checkout it was learned in, so
    it becomes a variant: a new identity standing on its own proofs, at its first revision, while
    the entry it varies is left exactly as it was. A revision whose proofs are the same is still
    a revision of the same entry."""
    from pathlib import Path
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    stage = observed_stage(tmp_path)
    assert stage._admit({"id": "k", "claim": "Source is observed", "injection": "card one",
                         "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                         "detector": {"kind": "proof"}}) == (True, "admitted")
    (fid,) = stage.facts
    observed_proof = [dict(proof) for proof in stage.facts[fid].spec["proof"]]

    # The proposal now rests on another version of the file: another contract, so a variant.
    (tmp_path / "source.py").write_text(SOURCE_CODE_CHANGED)
    fold_session(stage, tmp_path, 1, ("source.py",))
    assert stage._apply_proposals([], [{"id": fid, "claim": "Source is observed",
                                       "injection": "card two",
                                       "sources": [{"ref": "s1/0.0", "symbol": "observed"}],
                                       "detector": {"kind": "proof"}}]) == 1
    assert stage.rejected == {}
    variant = next(key for key in stage.facts if key != fid)
    assert (stage.facts[fid].spec["rev"], stage.facts[fid].claim) == (1, "Source is observed")
    assert stage.facts[fid].spec["proof"] == observed_proof
    assert (stage.facts[variant].spec["rev"], stage.facts[variant].injection) == (1, "card two")

    # Each is delivered where what it proves is still there, and only there.
    assert "card two" in stage.selection(mentions=named_mentions(stage, "cat source.py"))[0]
    assert "card one" not in stage.selection(mentions=named_mentions(stage, "cat source.py"))[0]
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    assert "card one" in stage.selection(mentions=named_mentions(stage, "cat source.py"))[0]
    assert "card two" not in stage.selection(mentions=named_mentions(stage, "cat source.py"))[0]

    # The same proofs with a new wording is the revision revisions exist for.
    assert stage._admit({"id": fid, "claim": "Source is observed, restated",
                         "injection": "card one, restated", "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                         "detector": {"kind": "proof"}}) == (True, "revised")
    assert (stage.facts[fid].spec["rev"], stage.facts[fid].claim) == (2, "Source is observed, restated")


def test_comparison_reads_exactly_the_six_contract_fields(tmp_path):
    """`proof_key`/`proof_set` compare the six contractual fields alone: citation order and
    provenance never make two proofs different, and an invalid proof -- an extra key, a missing
    field, a malformed value, a non-dict entry -- never keys equal to a valid one."""
    from tokeneconomizer.code_memory.distiller import proof_entries, proof_key, proof_set
    from tokeneconomizer.code_memory.proof import symbol_proof
    data = b"def alpha():\n    return 1\n\ndef beta():\n    return 2\n"
    (tmp_path / "source.py").write_bytes(data)
    alpha = symbol_proof(tmp_path, "source.py", data, "alpha")
    beta = symbol_proof(tmp_path, "source.py", data, "beta")
    assert set(alpha) == SIX_FIELDS and set(beta) == SIX_FIELDS
    # a valid proof enriched with an arbitrary key is invalid, and never compares equal
    assert proof_key(dict(alpha, arbitrary="value")) != proof_key(alpha)
    assert proof_key(dict(alpha, kind="symbol")) != proof_key(alpha)
    # a missing field or a malformed value is invalid too
    incomplete = {key: value for key, value in alpha.items() if key != "sha256"}
    assert proof_key(incomplete) != proof_key(alpha)
    assert proof_key(dict(alpha, path=None)) != proof_key(alpha)
    # two invalid proofs still compare by their whole content, and never raise
    assert proof_key(dict(alpha, arbitrary="value")) == proof_key(dict(alpha, arbitrary="value"))
    assert proof_key(dict(alpha, arbitrary="value")) != proof_key(dict(alpha, arbitrary="other"))
    assert proof_key(None) != proof_key(alpha)
    # every stored entry participates: a non-dict entry is kept, keys invalid, and never
    # raises -- beside a valid proof it makes a different contract, not the valid-only one
    assert proof_entries({"proof": [alpha, None]}) == [alpha, None]
    for malformed in (None, "proof", 42, ["x"]):
        assert proof_key(malformed) != proof_key(alpha)
        assert proof_set({"proof": [alpha, malformed]}) != proof_set({"proof": [alpha]})
    # the container participates too: the stored value is a list, and a present non-list
    # container -- a bare dict holding an otherwise valid proof included -- keys whole under
    # an invalid-container marker no valid key takes, never the valid list contract
    assert proof_set({"proof": alpha}) != proof_set({"proof": [alpha]})
    assert proof_set({"proof": {"path": "x"}}) != proof_set({"proof": [alpha]})
    assert next(iter(proof_set({"proof": alpha})))[0] == "invalid-container"
    # the container marker is distinct from every entry key, valid or invalid
    assert proof_set({"proof": alpha}) != proof_set({"proof": [dict(alpha, arbitrary=1)]})
    # ... and it never raises, on hostile containers either
    circular = {}
    circular["self"] = circular
    for hostile in (circular, {1: "a", "b": 2}, object()):
        assert proof_set({"proof": hostile}) != proof_set({"proof": [alpha]})
    # a present non-list container never collapses into the empty contract either
    assert proof_set({"proof": 42}) != proof_set({"proof": [alpha]})
    assert proof_set({"proof": 42}) != proof_set({"proof": []})
    # missing and null containers are no contract at all, and compare equal to each other
    # and to the empty list -- but never to a valid one
    assert proof_set({"proof": None}) == proof_set({}) == proof_set({"proof": []})
    assert proof_set({"proof": None}) != proof_set({"proof": [alpha]})
    # citation order is not part of the contract
    assert proof_set({"proof": [alpha, beta]}) == proof_set({"proof": [beta, alpha]})
    # provenance is recorded beside the contract, never in it
    assert proof_set({"proof": [alpha], "provenance": {"sources": [{"session": "s9"}]}}) == \
        proof_set({"proof": [alpha]})


def test_an_invalid_stored_proof_is_masked_and_never_compares_equal_to_a_valid_one(tmp_path):
    """A stored proof that gained an arbitrary key is invalid -- in verification AND in
    comparison. The entry stays in the stock but is masked from delivery and from the
    proposer's catalogue; and a candidate on the same declaration is NOT a revision of it,
    because an invalid proof never compares equal to a valid one: it stands as its own entry
    on its own valid proofs, and the invalid entry is left exactly as it was."""
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    stage = observed_stage(tmp_path)
    assert stage._admit({"id": "k", "claim": "Source is observed",
                         "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                         "detector": {"kind": "proof"}}) == (True, "admitted")
    (fid,) = stage.facts
    fact = stage.facts[fid]
    # a hand-edited stock: the stored proof gained an arbitrary key
    fact.spec["proof"][0]["arbitrary"] = "value"
    # verification: the contract no longer holds -- masked from delivery and catalogue, kept
    assert not stage.contract_valid(fact)
    assert stage.selection(mentions=named_mentions(stage, "cat source.py")) == ("", [])
    assert stage.proposer_catalogue() == []
    assert fid in stage.facts
    # comparison: the same declaration on a valid proof is another contract, not a revision
    assert stage._admit({"id": fid, "claim": "Source is observed, restated",
                         "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                         "detector": {"kind": "proof"}}) == (True, "variant")
    assert len(stage.facts) == 2
    assert stage.facts[fid].spec["rev"] == 1
    assert stage.facts[fid].spec["proof"][0]["arbitrary"] == "value"


def test_one_malformed_proof_among_valid_sources_invalidates_the_whole_contract(tmp_path):
    """A contract stands on ALL its proofs: one incomplete proof -- beside others that are
    still valid -- invalidates the whole contract without an exception, and the entry stays in
    the stock, masked from delivery and from the proposer's catalogue."""
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    (tmp_path / "support.py").write_text(SUPPORT_CODE)
    stage = observed_stage(tmp_path, names=("source.py", "support.py"))
    assert stage._admit({"id": "k", "claim": "Source and support agree",
                         "sources": [{"ref": "s0/0.0", "symbol": "observed"},
                                     {"ref": "s0/0.1", "symbol": "support"}],
                         "detector": {"kind": "proof"}}) == (True, "admitted")
    (fid,) = stage.facts
    fact = stage.facts[fid]
    assert len(fact.spec["proof"]) == 2
    assert stage.contract_valid(fact)
    # one proof loses a field; the other is untouched and still verifies on its own
    del fact.spec["proof"][0]["sha256"]
    assert not stage.contract_valid(fact)
    assert stage.selection(mentions=named_mentions(stage, "cat source.py")) == ("", [])
    assert stage.proposer_catalogue() == []
    assert fid in stage.facts


def test_a_non_dict_proof_entry_beside_a_valid_one_invalidates_the_whole_contract(tmp_path):
    """Every stored proof entry participates in whole-contract validation and comparison: a
    non-dict entry -- None, a string, a number -- beside a valid proof invalidates the contract
    without an exception, and never compares equal to the valid-only contract. The entry stays
    in the stock, masked from delivery and from the catalogue; the delivery helpers stay
    exception-safe and unchanged (the valid proof still names its signal, the malformed entry
    names none); and a candidate on the same declaration is a variant, not a revision of the
    malformed contract, which is left exactly as it was."""
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    stage = observed_stage(tmp_path)
    assert stage._admit({"id": "k", "claim": "Source is observed",
                         "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                         "detector": {"kind": "proof"}}) == (True, "admitted")
    (fid,) = stage.facts
    fact = stage.facts[fid]
    (valid,) = fact.spec["proof"]
    assert stage.contract_valid(fact)
    for malformed in (None, "proof", 42, False, ["x"]):
        # a hand-edited stock: a non-dict entry beside the valid proof
        fact.spec["proof"] = [valid, malformed]
        assert not stage.contract_valid(fact)
        # masked from delivery and from the catalogue, kept in the stock
        assert stage.selection(mentions=named_mentions(stage, "cat source.py")) == ("", [])
        assert stage.proposer_catalogue() == []
        assert fid in stage.facts
        # the delivery helpers neither raise nor change: the valid proof still names its
        # signal and its file, the malformed entry names nothing
        assert stage.signals(fact) == [("observed", "symbol")]
        assert stage.files(fact) == ["source.py"]
        assert stage.symbolic(fact) == [("source.py", "observed")]
        assert stage.nameable()
    # comparison: the malformed contract never equals the valid-only one, so a candidate on
    # the same declaration is a variant, not a revision; the entry is left exactly as it was
    fact.spec["proof"] = [valid, None]
    assert stage._admit({"id": fid, "claim": "Source is observed, restated",
                         "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                         "detector": {"kind": "proof"}}) == (True, "variant")
    assert len(stage.facts) == 2
    assert stage.facts[fid].spec["rev"] == 1
    assert stage.facts[fid].spec["proof"] == [valid, None]


def test_a_bare_valid_dict_proof_container_is_not_a_list_contract(tmp_path):
    """The stored proof value is a LIST. A hand-edited stock holding the bare otherwise-valid
    six-field dict as the container -- reached through a real save, hand-edit and load -- must
    fail whole-contract validation, never compare equal to the proper list contract, stay
    masked from delivery and from the proposer's catalogue, and make a candidate on the same
    declaration follow variant rules without overwriting the malformed stored entry."""
    import json as _json
    from tokeneconomizer.code_memory.distiller import proof_set
    from tokeneconomizer.code_memory.paths import stock_path
    from tokeneconomizer.code_memory.stage import CodeMemory

    (tmp_path / "source.py").write_text(SOURCE_CODE)
    stage = observed_stage(tmp_path)
    assert stage._admit({"id": "k", "claim": "Source is observed",
                         "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                         "detector": {"kind": "proof"}}) == (True, "admitted")
    (fid,) = stage.facts
    stage.save(tmp_path)
    path = Path(stock_path(tmp_path, "repo"))
    raw = _json.loads(path.read_text(encoding="utf-8"))
    bare = raw["facts"][fid]["spec"]["proof"][0]
    assert isinstance(bare, dict) and set(bare) == SIX_FIELDS
    # the hand edit: the list container becomes the bare dict itself
    raw["facts"][fid]["spec"]["proof"] = bare
    path.write_text(_json.dumps(raw), encoding="utf-8")
    edited_bytes = path.read_bytes()

    loaded = CodeMemory.load("repo", tmp_path)
    loaded.workspace = tmp_path
    fact = loaded.facts[fid]
    assert fact.spec["proof"] == bare          # the load really holds the bare dict
    # validation and comparison: the container is not a list, so the contract fails closed
    assert not loaded.contract_valid(fact)
    assert proof_set(fact.spec) != proof_set({"proof": [bare]})
    # masked from the catalogue and from delivery, on file and symbol mentions alike
    assert loaded.proposer_catalogue() == []
    assert loaded.selection(mentions=named_mentions(loaded, "cat source.py")) == ("", [])
    assert loaded.selection(mentions=named_mentions(loaded, "call observed()")) == ("", [])
    # admission on the same declaration follows variant rules and overwrites nothing
    assert loaded._admit({"id": fid, "claim": "Source is observed, restated",
                          "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                          "detector": {"kind": "proof"}}) == (True, "variant")
    assert len(loaded.facts) == 2
    assert loaded.facts[fid].spec["rev"] == 1
    assert loaded.facts[fid].spec["proof"] == bare
    assert path.read_bytes() == edited_bytes   # the stored bytes are untouched


def test_an_identical_candidate_on_a_bare_dict_container_is_a_variant_not_a_revise_noop(tmp_path):
    """An identical candidate -- same id, claim, injection, detector and sources -- on a stored
    entry whose proof container is a bare dict is NOT a revise-noop: the containers differ, so
    the candidate stands as a variant and the malformed entry is left exactly as it was."""
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    stage = observed_stage(tmp_path)
    candidate = {"id": "k", "claim": "Source is observed",
                 "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                 "detector": {"kind": "proof"}}
    assert stage._admit(dict(candidate)) == (True, "admitted")
    (fid,) = stage.facts
    fact = stage.facts[fid]
    (valid,) = fact.spec["proof"]
    fact.spec["proof"] = dict(valid)           # hand edit: bare dict container
    assert not stage.contract_valid(fact)
    identical = dict(candidate, id=fid)
    assert stage._admit(identical) == (True, "variant")
    assert len(stage.facts) == 2
    assert stage.facts[fid].spec["rev"] == 1
    assert stage.facts[fid].spec["proof"] == dict(valid)


def test_a_same_description_candidate_beside_a_bare_dict_container_is_not_a_duplicate(tmp_path):
    """A candidate carrying the same description as a stored entry whose proof container is a
    bare dict is NOT refused as an exact duplicate: the contracts differ (invalid-container
    key vs valid list key), so the candidate is admitted on its own valid proofs and the
    malformed entry is left exactly as it was."""
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    stage = observed_stage(tmp_path)
    assert stage._admit({"id": "k", "claim": "Source is observed",
                         "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                         "detector": {"kind": "proof"}}) == (True, "admitted")
    (fid,) = stage.facts
    fact = stage.facts[fid]
    (valid,) = fact.spec["proof"]
    fact.spec["proof"] = dict(valid)           # hand edit: bare dict container
    assert stage._admit({"id": "other", "claim": "Source is observed",
                         "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                         "detector": {"kind": "proof"}}) == (True, "admitted")
    assert len(stage.facts) == 2
    assert stage.facts[fid].spec["proof"] == dict(valid)
    assert stage.facts[fid].spec["rev"] == 1


@pytest.mark.parametrize("shape", ["missing-field", "extra-key", "non-proof-dict", "string",
                                   "empty-string", "number", "zero", "float", "false", "true",
                                   "tuple"])
def test_a_present_non_list_proof_container_fails_closed_without_raising(tmp_path, shape):
    """Every present non-list proof container -- a bare dict missing a field, a bare dict with
    an extra key, a bare non-proof dict, a string (empty included), a number (zero, float
    included), a bool, a tuple -- fails whole-contract validation without raising, never
    compares equal to the valid list contract nor to the empty one, stays masked from delivery
    and the catalogue, and makes a candidate on the same declaration a variant that leaves the
    malformed stored entry untouched."""
    from tokeneconomizer.code_memory.distiller import proof_set

    (tmp_path / "source.py").write_text(SOURCE_CODE)
    stage = observed_stage(tmp_path)
    assert stage._admit({"id": "k", "claim": "Source is observed",
                         "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                         "detector": {"kind": "proof"}}) == (True, "admitted")
    (fid,) = stage.facts
    fact = stage.facts[fid]
    (valid,) = fact.spec["proof"]
    containers = {
        "missing-field": {k: v for k, v in valid.items() if k != "sha256"},
        "extra-key": dict(valid, arbitrary="value"),
        "non-proof-dict": {"a": 1},
        "string": "proof",
        "empty-string": "",
        "number": 42,
        "zero": 0,
        "float": 3.14,
        "false": False,
        "true": True,
        "tuple": (valid,),
    }
    container = containers[shape]
    fact.spec["proof"] = container             # hand edit: non-list container
    assert not stage.contract_valid(fact)
    assert proof_set(fact.spec) != proof_set({"proof": [valid]})
    assert proof_set(fact.spec) != proof_set({"proof": []})
    # masked from delivery and from the catalogue, kept in the stock, helpers exception-safe
    assert stage.selection(mentions=named_mentions(stage, "cat source.py")) == ("", [])
    assert stage.proposer_catalogue() == []
    assert fid in stage.facts
    stage.signals(fact)
    stage.files(fact)
    stage.symbolic(fact)
    stage.nameable()
    # admission on the same declaration is a variant, and the stored entry is untouched
    assert stage._admit({"id": fid, "claim": "Source is observed, restated",
                         "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                         "detector": {"kind": "proof"}}) == (True, "variant")
    assert len(stage.facts) == 2
    assert stage.facts[fid].spec["rev"] == 1
    assert stage.facts[fid].spec["proof"] == container


def test_missing_null_and_empty_proof_containers_are_no_contract(tmp_path):
    """A missing, null or empty-list proof container is no contract at all: invalid in
    validation, masked from delivery and the catalogue, equal to each other in comparison --
    and never equal to a valid list contract -- with admission on the same declaration
    following variant rules."""
    from tokeneconomizer.code_memory.distiller import proof_set

    (tmp_path / "source.py").write_text(SOURCE_CODE)
    stage = observed_stage(tmp_path)
    assert stage._admit({"id": "k", "claim": "Source is observed",
                         "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                         "detector": {"kind": "proof"}}) == (True, "admitted")
    (fid,) = stage.facts
    fact = stage.facts[fid]
    (valid,) = fact.spec["proof"]
    assert proof_set({"proof": None}) == proof_set({}) == proof_set({"proof": []})
    assert proof_set({"proof": None}) != proof_set({"proof": [valid]})
    for container in (None, []):
        fact.spec["proof"] = container
        assert not stage.contract_valid(fact)
        assert stage.selection(mentions=named_mentions(stage, "cat source.py")) == ("", [])
        assert stage.proposer_catalogue() == []
    del fact.spec["proof"]                     # missing key altogether
    assert not stage.contract_valid(fact)
    assert stage.proposer_catalogue() == []
    # admission on the same declaration is a variant, not a revision of the empty contract
    fact.spec["proof"] = []
    assert stage._admit({"id": fid, "claim": "Source is observed, restated",
                         "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                         "detector": {"kind": "proof"}}) == (True, "variant")
    assert len(stage.facts) == 2
    assert stage.facts[fid].spec["proof"] == []


def test_a_command_detector_never_moves_a_code_memory_lifecycle(tmp_path, monkeypatch):
    """A stored detector's regexes are the native Fact's own: a session whose command matches
    one still changes nothing for a Code Memory, which only an explicit forget takes away."""
    from tokeneconomizer.microskills import distiller
    monkeypatch.setattr(distiller, "PROPOSE_EVERY", 3)
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    names = ("source.py",)

    def candidate(fid="suggestion", **detector):
        return {"id": fid, "claim": "Source contains observed",
                "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                "detector": dict({"scope": "pytest", "confirm": "passed"}, **detector)}

    stage = CodeMemory("repo", runner=lambda *args: (json.dumps({"facts": [candidate()]}), 0))
    stage.workspace = tmp_path
    for i in range(3):
        fold_session(stage, tmp_path, i, names)
    assert "Source contains observed" in stage.selection(
        mentions=named_mentions(stage, "cat source.py"))[0]
    fid = next(k for k in stage.debug_row() if not k.startswith("_"))
    # A changed detector field is still a revision: what the entry stores changed and the proof
    # it stands on is verified again at delivery.
    stage.runner = lambda *args: (json.dumps({"facts": [candidate(fid, contradict="failed")]}), 0)
    for i in range(3, 6):
        fold_session(stage, tmp_path, i, names)
    assert stage.debug_row()[fid]["rev"] == 2
    assert "Source contains observed" in stage.selection(
        mentions=named_mentions(stage, "cat source.py"))[0]
    # The commands a stored detector names are the native Fact's own: they never contradict a
    # Code Memory, so no session can retire it -- only an explicit forget takes it away.
    for i in range(6, 8):
        fold_session(stage, tmp_path, i, names, output="failed")
    assert stage.debug_row()[fid]["state"] == "ACTIVE"
    assert "Source contains observed" in stage.selection(
        mentions=named_mentions(stage, "cat source.py"))[0]


def test_a_fold_observes_a_code_memory_without_reading_its_proofs(tmp_path, monkeypatch):
    """Observing a Code Memory costs no read: its contract is verified where a card would be
    delivered, so a fold never re-reads a source to decide anything."""
    import tokeneconomizer.code_memory.distiller as distiller
    verified = []
    monkeypatch.setattr(distiller, "verify_proof",
                        lambda root, proof: verified.append(proof) or True)
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    stage = observed_stage(tmp_path)
    assert stage._admit({"id": "k", "claim": "Source is observed",
                         "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                         "detector": {"kind": "proof"}}) == (True, "admitted")
    verified.clear()
    fold_session(stage, tmp_path, 3, ("source.py",))
    assert verified == []


def test_a_proof_that_stops_verifying_removes_the_card_without_touching_the_entry(tmp_path):
    """Verified at delivery: the code moving under a Code Memory takes its card away at once and
    the restored code brings it back, with no fold and no manual action in between. The entry
    itself is untouched -- an invalid proof is never a retirement, and its revision stands."""
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    stage = observed_stage(tmp_path)
    assert stage._admit({"id": "k", "claim": "Source is observed",
                         "injection": "source.py holds the observed value",
                         "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                         "detector": {"kind": "proof"}}) == (True, "admitted")
    fid = next(k for k in stage.debug_row() if not k.startswith("_"))
    mentions = named_mentions(stage, "cat source.py")
    assert "source.py holds the observed value" in stage.selection(mentions=mentions)[0]
    (tmp_path / "source.py").write_text(SOURCE_CODE_CHANGED)
    assert stage.selection(mentions=mentions) == ("", [])
    assert (stage.debug_row()[fid]["state"], stage.debug_row()[fid]["rev"]) == ("ACTIVE", 1)
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    assert "source.py holds the observed value" in stage.selection(mentions=mentions)[0]


def test_a_retired_entry_stays_retired_when_its_proof_verifies_again(tmp_path):
    """A state an earlier version saved -- the command detector that never matched, a RETIRED
    lifecycle -- is read back as it was: no migration, no card while it is retired, and no fold
    or valid proof brings it back. Only `te code-memory unforget` does."""
    from tokeneconomizer.code_memory.paths import stock_path
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    stage = observed_stage(tmp_path)
    assert stage._admit({"id": "k", "claim": "Source is observed",
                         "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                         "detector": LEGACY_DETECTOR}) == (True, "admitted")
    fid = next(k for k in stage.debug_row() if not k.startswith("_"))
    root = str(tmp_path / "state")
    stage.save(root)
    saved = json.loads(Path(stock_path(root, "repo")).read_text())
    assert saved["facts"][fid]["spec"]["detector"] == LEGACY_DETECTOR
    saved["facts"][fid]["life"]["state"] = "RETIRED"
    Path(stock_path(root, "repo")).write_text(json.dumps(saved))
    loaded = CodeMemory.load("repo", root)
    loaded.workspace = tmp_path
    mentions = named_mentions(loaded, "cat source.py")
    assert loaded.debug_row()[fid]["state"] == "RETIRED"
    assert loaded.selection(mentions=mentions) == ("", [])
    # Its proofs verify and a fold observes it again: nothing revives it.
    fold_session(loaded, tmp_path, 3, ("source.py",))
    assert loaded.debug_row()[fid]["state"] == "RETIRED"
    assert loaded.selection(mentions=mentions) == ("", [])


@pytest.mark.parametrize("parser_available", [True, False])
def test_symbol_requested_in_session_survives_unrelated_edits_and_fails_closed(tmp_path, monkeypatch, parser_available):
    from tokeneconomizer.microskills import distiller
    monkeypatch.setattr(distiller, "PROPOSE_EVERY", 3)
    if not parser_available:
        import tree_sitter_language_pack
        def unavailable(*args):
            raise LookupError("unavailable")
        monkeypatch.setattr(tree_sitter_language_pack, "get_parser", unavailable)
    source = tmp_path / "source.py"
    content = "def target():\n    return 1\n\ndef other():\n    return 2\n"
    source.write_text(content)
    support = tmp_path / "support.py"
    support.write_text(SUPPORT_CODE)
    candidate = {"id": "s", "claim": "Target returns one",
                 "sources": [{"ref": "s0/0.0", "symbol": "target"},
                             {"ref": "s0/0.1", "symbol": "support"}],
                 "detector": {"scope": "pytest", "confirm": "passed"}}
    stage = CodeMemory("repo", runner=lambda *args: (json.dumps({"facts": [candidate]}), 0))
    stage.workspace = tmp_path
    for i in range(5):
        fold_session(stage, tmp_path, i, ("source.py", "support.py"))
    if not parser_available:
        # No parser resolves the declaration, and nothing widens the request to the whole file:
        # the proposal is refused by name and no entry is kept.
        assert stage.facts == {}
        assert stage.selection(mentions=named_mentions(stage, "cat source.py")) == ("", [])
        return
    # A file mention makes every entry on the file eligible, its symbols' included.
    assert "Target returns one" in stage.selection(
        mentions=named_mentions(stage, "cat source.py"))[0]
    fact = next(iter(stage.facts.values()))
    evidence = fact.spec["proof"][0]
    assert set(evidence) == SIX_FIELDS
    # Each requested symbol is its own signal, and the file is not one.
    assert stage.signals(fact) == [("target", "symbol"), ("support", "symbol")]
    source.write_text(content.replace("return 2", "return 3"))
    # The symbol's own proof survives the edit of another symbol.
    assert "Target returns one" in stage.selection(
        mentions=named_mentions(stage, "call target()"))[0]
    source.write_text(content.replace("return 1", "return 4"))
    assert stage.selection(mentions=named_mentions(stage, "call target()")) == ("", [])


# ---- a complete read proves the declaration its `symbol` names -----------------------------
SYMBOLS = ("class Store:\n"
           "    def read(self):\n"
           "        return 1\n"
           "\n"
           "\n"
           "class Buffer:\n"
           "    def write(self):\n"
           "        return 2\n")


def symbols_stage(tmp_path, code=SYMBOLS, name="store.py"):
    """A `CodeMemory` whose window holds one complete read of `name`, holding `code`."""
    (tmp_path / name).write_text(code)
    return observed_stage(tmp_path, names=(name,))


def symbol_candidate(**fields):
    """A proposal about the complete read of `store.py`, with the symbol it names."""
    candidate = {"id": "k", "claim": "Store.read returns one",
                 "sources": [{"ref": "s0/0.0", "symbol": "read"}]}
    candidate.update(fields)
    return {key: value for key, value in candidate.items() if value is not None}


def test_the_proposer_prompt_asks_for_a_declaration_as_the_digest_lists_it(tmp_path):
    """The prompt asks for the qualified form the digest lists and no longer asks for a bare
    name. It offers no choice to get wrong either: a source names a declaration, always, and
    nothing in the text presents the symbol as optional or a file proof as the weaker alternative
    -- the contract refuses both, and a prompt that offered them would earn refusals a proposer
    could not see coming. The phrasing is the prompt's own: this holds the rules it states, not
    a sentence."""
    prompt = symbols_stage(tmp_path)._proposal_prompt()
    assert "qualified" in prompt and "unqualified" not in prompt
    assert "complete read" in prompt
    # The example and the rules agree with the contract: a source carries a ref AND a symbol.
    assert '{"ref": "session/0.0", "symbol": "Store.read"}' in prompt
    assert "{ref, symbol}" in prompt and "{ref, symbol?}" not in prompt
    assert "An optional symbol" not in prompt and "optional" not in prompt.lower()
    assert "Prefer a symbol proof" not in prompt
    # And what the contract still refuses is still named.
    assert "name a declaration on every source" in prompt
    assert "symbol-needed" in prompt and "symbol-unresolvable" in prompt
    # One ref may cite several declarations, as separate sources -- the shape the engine reads.
    assert "One ref cites as many declarations as that read shows" in prompt


def test_a_complete_read_proves_a_short_symbol_under_its_qualified_form(tmp_path):
    """The proposer may keep writing the short form: the file declares it once, so it resolves,
    and the only form stored and matched is the qualified one."""
    stage = symbols_stage(tmp_path)
    assert stage._admit(symbol_candidate()) == (True, "admitted")
    fact = next(iter(stage.facts.values()))
    assert set(fact.spec["proof"][0]) == SIX_FIELDS
    assert fact.spec["proof"][0]["symbol"] == "Store.read"
    assert stage.signals(fact) == [("Store.read", "symbol")]
    assert stage._admit(symbol_candidate(id="w", claim="Buffer.write returns two",
                                         sources=[{"ref": "s0/0.0",
                                                   "symbol": "write"}])) == (True, "admitted")


def test_a_complete_read_refuses_a_symbol_the_file_does_not_declare(tmp_path):
    stage = symbols_stage(tmp_path)
    assert stage._admit(symbol_candidate(sources=[{"ref": "s0/0.0",
                                                    "symbol": "missing"}])) == (
        False, "symbol-absent")
    # No whole-file proof stands in for a symbol the observed code does not show ...
    assert not stage.facts
    # ... and one refused source refuses the candidate whole.
    assert stage._admit(symbol_candidate(sources=[
        {"ref": "s0/0.0", "symbol": "read"},
        {"ref": "s0/0.0", "symbol": "missing"}])) == (False, "symbol-absent")


def test_a_complete_read_refuses_a_symbol_several_declarations_answer_to(tmp_path):
    """Two methods of one leaf name in two containers are two symbols, each proved by its own
    qualified form; the short form names neither, and one name declared twice names nothing."""
    twins = ("class A:\n    def read(self):\n        return 1\n"
             "\n\nclass B:\n    def read(self):\n        return 2\n")
    stage = symbols_stage(tmp_path, twins)
    assert stage._admit(symbol_candidate()) == (False, "symbol-ambiguous")
    assert not stage.facts
    assert stage._admit(symbol_candidate(claim="B.read returns two", sources=[
        {"ref": "s0/0.0", "symbol": "B.read"}])) == (True, "admitted")
    assert next(iter(stage.facts.values())).spec["proof"][0]["symbol"] == "B.read"
    duplicate = ("class Store:\n    def read(self):\n        return 1\n"
                 "    def read(self):\n        return 2\n")
    again = symbols_stage(tmp_path, duplicate, name="again.py")
    assert again._admit(symbol_candidate(sources=[{"ref": "s0/0.0",
                                                    "symbol": "Store.read"}])) == (
        False, "symbol-ambiguous")


def test_a_complete_read_without_a_symbol_is_refused_by_name(tmp_path):
    """A complete read proves the declarations it shows, and only those.

    A citation that names no symbol has no declaration to be about -- `symbol-needed` -- and a
    citation naming a symbol the read does not hold is `symbol-absent`. Neither is widened to
    the whole file, and no entry is kept.
    """
    stage = symbols_stage(tmp_path)
    assert stage._admit(symbol_candidate(sources=[{"ref": "s0/0.0"}])) == (
        False, "symbol-needed")
    assert stage._admit(symbol_candidate(sources=[{"ref": "s0/0.0",
                                                   "symbol": "observed"}])) == (
        False, "symbol-absent")
    assert stage.facts == {}


def test_a_declaration_no_parser_can_resolve_is_refused_not_fallen_back(tmp_path):
    """Only an impossibility of analysis -- no grammar for the language, no parser, a file that
    does not parse -- used to make a whole-file proof stand in for the symbol a source named.
    That fallback is gone: the refusal names the fact instead, `symbol-unresolvable`, and no
    entry is kept for it."""
    build = symbols_stage(tmp_path, "release:\n\tpython -m build\n", name="Makefile")
    assert build._admit(symbol_candidate(sources=[{"ref": "s0/0.0",
                                                    "symbol": "release"}])) == (
        False, "symbol-unresolvable")
    assert build.facts == {}
    broken = symbols_stage(tmp_path, "def (:(\n", name="broken.py")
    assert broken._admit(symbol_candidate(sources=[{"ref": "s0/0.0",
                                                     "symbol": "alpha"}])) == (
        False, "symbol-unresolvable")
    assert broken.facts == {}


def test_a_declaration_asked_for_in_a_file_with_no_grammar_is_refused_by_name(tmp_path):
    """The same page, cited two ways, and now one refusal.

    HTML declares nothing the engine can hold, so the symbol the page is asked for cannot be
    resolved and any edit to the page is beside the point: the citation is refused
    `symbol-unresolvable` whatever it names. Without a symbol the contract would have been the
    whole file and a page that moved a `stale-proof` -- two different stories for one fact, and
    the ledger must not print one word for both: the 2026-12-07 Code Memory run filed sixteen
    `stale-proof` on a single-file HTML project, which reads as "the code moved sixteen times"
    when the truth is "this proof level never had a chance" (#93). There is no longer a second
    proof level to tell apart, so the refusal names the fact once (#192).
    """
    stage = symbols_stage(tmp_path, "<button id='x'>1</button>\n", name="index.html")
    (tmp_path / "index.html").write_text(
        "<button id='x'>1</button>\n<button id='y'>2</button>\n")
    assert stage._admit(symbol_candidate(sources=[{"ref": "s0/0.0", "symbol": "append"}])) == (
        False, "symbol-unresolvable")
    assert stage._admit(symbol_candidate(id="file", claim="The page holds the buttons",
                                         sources=[{"ref": "s0/0.0", "symbol": "observed"}])) == (
        False, "symbol-unresolvable")
    assert stage.facts == {}


def test_a_name_that_no_longer_resolves_silences_the_card_and_keeps_the_entry(tmp_path):
    """A stored proof answers for the name it was admitted on: a file that now declares that
    qualified name twice no longer resolves it, so no card arrives -- and the entries stay,
    since an edit elsewhere leaves each symbol's own proof standing, though neither can be
    validated as a contract any more."""
    stage = symbols_stage(tmp_path)
    assert stage._admit(symbol_candidate()) == (True, "admitted")
    assert stage._admit(symbol_candidate(id="file", claim="store.py holds the readers",
                                         sources=[{"ref": "s0/0.0", "symbol": "Store"}])) == (True, "admitted")
    (tmp_path / "store.py").write_text(
        SYMBOLS + "\n\nclass Store:\n    def read(self):\n        return 3\n")
    assert stage.selection(mentions=named_mentions(stage, "grep -rn Store.read src")) == ("", [])
    assert len(stage.facts) == 2
    assert all(fact.injectable() for fact in stage.facts.values())
    assert not any(stage.contract_valid(fact) for fact in stage.facts.values())


def test_a_partial_read_resolves_a_short_symbol_to_the_one_it_crossed(tmp_path):
    """The partial read's rules are unchanged, but its declarations carry their qualified names:
    a short form resolves to the one declaration the read crossed."""
    code = b"class Store:\n    def read(self):\n        return 1\n"
    (tmp_path / "store.py").write_bytes(code)
    args, text = {"path": "store.py", "offset": 3, "limit": 1}, pi_read(code, 3, 1)
    captures = capture_read(tmp_path, args, text)
    stage = CodeMemory("repo")
    stage.workspace, stage.host = tmp_path, "pi"
    pi, trace = tmp_path / "pi.jsonl", tmp_path / "trace.jsonl"
    reads_session(pi, tmp_path, [("r", args, text, False)])
    claude_trace(trace)
    stage.update(trace, iid="s0", observed_transcript=pi, captures=captures)
    assert stage._admit(symbol_candidate(claim="Store.read returns one")) == (True, "admitted")
    proof = next(iter(stage.facts.values())).spec["proof"][0]
    assert set(proof) == SIX_FIELDS
    assert proof["symbol"] == "Store.read"


def test_a_code_memory_about_several_files_holds_while_all_of_them_do(tmp_path, monkeypatch):
    from tokeneconomizer.microskills import distiller
    monkeypatch.setattr(distiller, "PROPOSE_EVERY", 3)
    for name, symbol in (("a.py", "alpha"), ("b.py", "beta")):
        (tmp_path / name).write_text(f"def {symbol}(): return 1\n")
    candidates = [{"id": "both", "claim": "a and b agree",
                   "sources": [{"ref": "s0/0.0", "symbol": "alpha"},
                               {"ref": "s1/0.0", "symbol": "beta"}],
                   "detector": {"scope": "pytest", "confirm": "passed"}}]
    stage = CodeMemory("repo", runner=lambda *args: (json.dumps({"facts": candidates}), 0))
    stage.workspace = tmp_path
    # The two sources are observed in different sessions, then together in the later ones.
    for i in range(5):
        fold_session(stage, tmp_path, i,
                     ("a.py",) if i == 0 else ("b.py",) if i == 1 else ("a.py", "b.py"))
    assert "a and b agree" in stage.selection(mentions=named_mentions(stage, "cat a.py"))[0]
    assert stage.selection(mentions=named_mentions(stage, "cat a.py"),
                           max_tokens=5) == ("", [])
    stage.save(tmp_path)
    stage = CodeMemory.load("repo", tmp_path)
    stage.workspace = tmp_path
    fact = next(iter(stage.facts.values()))
    assert set(stage.signals(fact)) == {("alpha", "symbol"), ("beta", "symbol")}
    # The engine keeps what each reference resolved to, never the proposal's own entries.
    assert fact.spec["provenance"]["sources"] == [
        {"path": "a.py", "session": "s0", "symbol": "alpha"},
        {"path": "b.py", "session": "s1", "symbol": "beta"}]
    assert [proof["path"] for proof in fact.spec["proof"]] == ["a.py", "b.py"]
    # A mention of either covered file delivers the card that covers both.
    assert "a and b agree" in stage.selection(mentions=named_mentions(stage, "cat b.py"))[0]
    assert [f.id for f, _ in stage.covering("a.py")] == [fact.id] == [f.id for f, _ in stage.covering("b.py")]
    (tmp_path / "b.py").write_text("def beta(): return 2\n")
    assert "a and b agree" not in stage.selection(
        mentions=named_mentions(stage, "cat a.py b.py"))[0]


def test_a_code_memory_that_synthesizes_other_code_memory_is_refused(tmp_path, monkeypatch):
    from tokeneconomizer.microskills import distiller
    monkeypatch.setattr(distiller, "PROPOSE_EVERY", 3)
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    stage = CodeMemory("repo", runner=lambda *args: (json.dumps({"facts": [
        {"id": "synthesis", "claim": "combined", "dependencies": ["x", "y"],
         "cite": ["s0", "s1"], "detector": {"scope": "pytest", "confirm": "passed"}}]}), 0))
    stage.workspace = tmp_path
    assert stage._admit({"id": "synthesis", "claim": "combined", "dependencies": ["x", "y"]}) == (False, "invalid-source-or-content")


def test_a_reference_must_resolve_to_one_retained_observation(tmp_path):
    """The engine resolves each ref against the digest and keeps its own proof, never the
    proposal's entries: a ref the digest does not retain is refused, an unobserved file named in
    the claim is refused, and a duplicated ref is refused; two refs resolving to the same file
    are one source, not two."""
    (tmp_path / "a.py").write_text("def alpha():\n    return 1\n")
    (tmp_path / "link.py").hardlink_to(tmp_path / "a.py")
    stage = observed_stage(tmp_path, names=("a.py", "link.py"), sessions=2)
    base = {"id": "k", "claim": "alpha returns one"}
    # No session is s9, and no session s0 has a second unit: both refs are out of the digest.
    assert stage._admit(dict(base, sources=[{"ref": "s9/0.0"}])) == (False, "out-of-digest")
    assert stage._admit(dict(base, sources=[{"ref": "s0/0.7"}])) == (False, "out-of-digest")
    assert stage._admit(dict(base, sources=[{"ref": "s0/0.0", "symbol": "alpha"}])) == (True, "admitted")
    # Two refs that resolve to the same file are one source, not two -- and one is enough.
    assert stage._admit(dict(base, id="k2", claim="alpha is one",
                             sources=[{"ref": "s1/0.0", "symbol": "alpha"}, {"ref": "s1/0.1", "symbol": "alpha"}])) == (
        True, "admitted")
    (tmp_path / "uncovered.py").write_text("pass\n")
    (tmp_path / "dir").mkdir()
    (tmp_path / "dir" / "uncovered.py").write_text("pass\n")
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "test.yml").write_text("name: test\n")
    (tmp_path / "dir" / "my.file.ts").write_text("export {}\n")
    for mention in ("uncovered.py", "./uncovered.py", "It calls uncovered.py.",
                    r"dir\uncovered.py", ".github/workflows/test.yml", "dir/my.file.ts"):
        assert stage._admit(dict(base, id="k3", claim="a.py calls " + mention,
                                 sources=[{"ref": "s0/0.0", "symbol": "alpha"}])) == (False, "uncovered-file")
    # The legacy path forms have no reader: a proposal cites the digest's refs.
    assert stage._admit({"id": "legacy", "claim": "alpha returns one", "source": "a.py",
                         "symbol": "alpha"}) == (False, "invalid-source-or-content")
    assert stage._admit(dict(base, id="k4", sources=[{"source": "a.py"}])) == (
        False, "invalid-source-or-content")
    assert stage._admit(dict(base, id="k4", sources=[])) == (False, "invalid-source-or-content")
    assert stage._admit(dict(base, id="k5", sources=[{"ref": "s0/0.0", "symbol": "alpha"},
                                                     {"ref": "s0/0.0", "symbol": "alpha"}])) == (
        False, "invalid-source-or-content")


def test_two_observed_symbols_in_distinct_files_are_admitted(tmp_path):
    pytest.importorskip("tree_sitter_language_pack")
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    paths = [tmp_path / "a.py", tmp_path / "b.py"]
    for path, symbol in zip(paths, ("alpha", "beta")):
        path.write_text(f"def {symbol}():\n    return 1\n")
    for i in range(2):
        uses, results = [], []
        for n, path in enumerate(paths):
            content = path.read_text()
            uses.append({"type": "tool_use", "id": f"r{n}", "name": "Read", "input": {"file_path": str(path)}})
            results.append({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": f"r{n}", "content": content}]},
                            "toolUseResult": {"type": "text", "file": {"filePath": str(path), "content": content, "startLine": 1, "numLines": 2, "totalLines": 2}}})
        uses.append({"type": "tool_use", "id": "sh", "name": "Bash", "input": {"command": "pytest"}})
        events = [claude_prompt("read both modules"),
                  {"type": "assistant", "message": {"content": uses}}, *results,
                  {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "sh", "content": "passed"}]}}]
        transcript = tmp_path / f"symbols{i}.jsonl"
        transcript.write_text("\n".join(map(json.dumps, events)))
        stage.update(transcript, iid=f"s{i}")
    candidate = {"id": "k", "claim": "both return one",
                 "detector": {"scope": "pytest", "confirm": "passed"},
                 "sources": [{"ref": "s1/0.0", "symbol": "alpha"},
                             {"ref": "s1/0.1", "symbol": "beta"}]}
    assert stage._admit(candidate) == (True, "admitted")
    fact = next(iter(stage.facts.values()))
    assert [(p["path"], p["symbol"]) for p in fact.spec["proof"]] == [("a.py", "alpha"), ("b.py", "beta")]
    assert set(stage.signals(fact)) == {("alpha", "symbol"), ("beta", "symbol")}
    assert [source["symbol"] for source in fact.spec["provenance"]["sources"]] == [
        "alpha", "beta"]
    assert "both return one" in stage.selection(
        mentions=named_mentions(stage, "call alpha()"))[0]
    fact.injection = "é" * 100
    assert stage.selection(mentions=named_mentions(stage, "call alpha()"),
                           max_tokens=100)[0]


# ---- what one call's mentions make eligible: file mentions and symbol mentions -------------
def mention_stage(tmp_path):
    """A `CodeMemory` over `a.py` -- one entry per declaration it holds -- and one entry about
    `other.py`: the entries the mention tests tell apart, keyed by claim. Every entry stands on a
    declaration, so naming the file is what makes all of `a.py`'s entries eligible at once."""
    pytest.importorskip("tree_sitter_language_pack")
    (tmp_path / "a.py").write_text(
        "def alpha():\n    return 1\n\n\ndef beta():\n    return 2\n\n\n"
        "def gamma():\n    return 3\n")
    (tmp_path / "other.py").write_text(SOURCE_CODE)
    stage = observed_stage(tmp_path, names=("a.py", "other.py"))
    detector = {"scope": "pytest", "confirm": "passed"}
    for spec in ({"id": "alpha", "claim": "alpha returns one",
                  "sources": [{"ref": "s0/0.0", "symbol": "alpha"}]},
                 {"id": "beta", "claim": "beta returns two",
                  "sources": [{"ref": "s0/0.0", "symbol": "beta"}]},
                 {"id": "afile", "claim": "a.py holds the helpers",
                  "sources": [{"ref": "s0/0.0", "symbol": "gamma"}]},
                 {"id": "other", "claim": "other.py is observed",
                  "sources": [{"ref": "s0/0.1", "symbol": "observed"}]}):
        assert stage._admit(dict(spec, detector=detector)) == (True, "admitted")
    return stage


def test_a_file_mention_makes_every_entry_on_the_file_eligible(tmp_path):
    """Naming `a.py` -- the one mention of a whole file -- makes the entries covering it
    eligible: its symbols' entries and the file's own, and never another file's."""
    stage = mention_stage(tmp_path)
    _text, chosen = stage.selection(mentions=named_mentions(stage, "cat a.py"))
    assert [fact.claim for fact, _signal in chosen] == [
        "alpha returns one", "beta returns two", "a.py holds the helpers"]


def test_a_symbol_mention_makes_only_that_symbols_entries_eligible(tmp_path):
    """Naming `alpha` alone makes only the entry covering that symbol eligible: the other
    symbol's entry, the file's own and another file's stay out, so the path a symbol was
    inferred in never counts as a file mention."""
    stage = mention_stage(tmp_path)
    _text, chosen = stage.selection(mentions=named_mentions(stage, "call alpha()"))
    assert [(fact.claim, signal) for fact, signal in chosen] == [
        ("alpha returns one", "alpha")]
    # The symbol is named by its whole identifier only: a longer name names nothing.
    assert stage.selection(mentions=named_mentions(stage, "call alphabeta()")) == ("", [])


def test_several_mentions_in_one_call_make_their_entries_eligible_together(tmp_path):
    """One call can name several signals of several kinds: a file mention and a symbol
    mention each deliver their own entries, in one selection."""
    stage = mention_stage(tmp_path)
    _text, chosen = stage.selection(
        mentions=named_mentions(stage, "cat other.py && call beta()"))
    assert [fact.claim for fact, _signal in chosen] == [
        "beta returns two", "other.py is observed"]


def test_a_mention_of_a_file_whose_proof_went_stale_delivers_nothing(tmp_path):
    """The proof is checked at delivery for every mention: once `a.py` no longer matches the
    observed version -- file and symbols both -- neither its file mention nor its symbols'
    mentions deliver anything."""
    stage = mention_stage(tmp_path)
    (tmp_path / "a.py").write_text("def alpha():\n    return 9\n\n\ndef beta():\n    return 8\n")
    for text in ("cat a.py", "call alpha()", "call beta()"):
        assert stage.selection(mentions=named_mentions(stage, text)) == ("", [])
    # The other file's proof still holds: its own entry is still delivered.
    _text, chosen = stage.selection(mentions=named_mentions(stage, "cat other.py"))
    assert [fact.claim for fact, _signal in chosen] == ["other.py is observed"]


def test_the_budget_cuts_what_the_mentions_made_eligible(tmp_path):
    """The card and token budgets cut the ranked mentions: the first cards fit until the cut,
    and a token budget too small for the block delivers nothing."""
    stage = mention_stage(tmp_path)
    _text, chosen = stage.selection(mentions=named_mentions(stage, "cat a.py"),
                                    max_facts=2)
    assert [fact.claim for fact, _signal in chosen] == [
        "alpha returns one", "beta returns two"]
    assert stage.selection(mentions=named_mentions(stage, "cat a.py"),
                           max_tokens=5) == ("", [])


def test_a_fact_two_mentions_name_is_delivered_once(tmp_path):
    """Two mentions naming the same file deliver its entries once, and an entry already given
    is left out while the ids chosen now are appended to the caller's list."""
    stage = mention_stage(tmp_path)
    by_claim = {fact.claim: fact for fact in stage.facts.values()}
    _text, chosen = stage.selection(
        mentions=named_mentions(stage, "cat a.py; cat a.py"))
    assert [fact.claim for fact, _signal in chosen] == [
        "alpha returns one", "beta returns two", "a.py holds the helpers"]
    given = [by_claim["alpha returns one"].id]
    _text, chosen = stage.selection(mentions=named_mentions(stage, "cat a.py"),
                                    given=given)
    assert [fact.claim for fact, _signal in chosen] == [
        "beta returns two", "a.py holds the helpers"]
    assert given == [by_claim[claim].id for claim in
                     ("alpha returns one", "beta returns two", "a.py holds the helpers")]


# ---- one shared proposer call, one cap per kind --------------------------------------------
def shared_response(order):
    """One proposer response over `order`, a string naming each candidate's kind: `n` a native
    Fact citing two folded sessions, `k` a Code Memory proposal citing one retained read. The id
    and claim follow the position, so a test can tell which candidates survived."""
    detector = {"scope": "pytest", "confirm": "passed"}
    return [{"id": f"c{index}", "claim": f"candidate {index}", "detector": detector,
             **({"cite": ["s0", "s1"]} if kind == "n"
                else {"sources": [{"ref": "s1/0.0", "symbol": "observed"}]})}
            for index, kind in enumerate(order)]


def refuse_at_admission(proposal):
    """Make a parse-valid proposal admission must refuse: it still uses one place of its kind."""
    proposal["sources"] = [{"ref": "invalid\0ref"}]


def forget_native_fact(repo, env, fact_id):
    """Leave `fact_id` in the repository's native manual as a fact a person has forgotten."""
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    from tokeneconomizer.microskills import Distiller, forget_facts
    from tokeneconomizer.microskills.distiller import Fact
    ctx = LiveContext.build(ClaudeCode(), repo, env)
    stage = Distiller(ctx.repo.label)
    stage.facts[fact_id] = Fact({"id": fact_id, "claim": f"forgotten {fact_id}",
                                 "injection": f"say {fact_id}", "detector": {}})
    stage.save(ctx.mech_dir)
    forget_facts(ctx.repo.label, ctx.mech_dir, [fact_id])


def shared_cycle(tmp_path, env, repo, monkeypatch, response, forgotten=(), usage=5,
                 files=(("source.py", SOURCE_CODE), ("support.py", SUPPORT_CODE)),
                 raw_reply=None, sessions=3, replies=None):
    """Fold three sessions that each read every one of `files` completely and ran pytest, in a
    repository whose shared proposer answers with `response` (after `forgotten` ids are
    forgotten), and reports `usage` tokens (None when its CLI reports none). The first read of
    the first file is the unit `s<i>/0.0`. Returns the prompts it was given, the reply, the
    counters the fold wrote to the ledger, the native proposer's charged tokens, and the native
    and Code Memory claims it kept."""
    from tokeneconomizer.plugin import sidecall
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    from tokeneconomizer.microskills.distiller import Distiller
    calls = []
    paths = []
    for name, content in files:
        paths.append(Path(repo) / name)
        paths[-1].write_text(content)

    reply = raw_reply if raw_reply is not None else json.dumps({"facts": response})

    def runner(prompt, model):
        calls.append(prompt)
        current = replies[len(calls) - 1] if replies is not None else reply
        if isinstance(current, Exception):
            raise current
        return current, usage

    monkeypatch.setattr(sidecall, "runner_for", lambda *a, **kw: runner)
    enabled = dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="distiller",
                   TE_LOOPGUARD="off", TE_TOOLPRUNE="off")
    for fact_id in forgotten:
        forget_native_fact(repo, enabled, fact_id)
    for i in range(sessions):
        path = tmp_path / f"shared{i}.jsonl"
        uses, results = [], []
        for n, target in enumerate(paths):
            content = target.read_text()
            lines = len(content.splitlines())
            uses.append({"type": "tool_use", "id": f"r{n}", "name": "Read",
                         "input": {"file_path": str(target)}})
            results.append({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": f"r{n}", "content": content}]},
                "toolUseResult": {"type": "text", "file": {
                    "filePath": str(target), "content": content, "startLine": 1,
                    "numLines": lines, "totalLines": lines}}})
        uses.append({"type": "tool_use", "id": "sh", "name": "Bash",
                     "input": {"command": "pytest"}})
        events = [
            claude_prompt("read every file"),
            {"type": "assistant", "message": {"content": uses}}, *results,
            {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "sh", "content": "passed"}]}},
        ]
        path.write_text("\n".join(map(json.dumps, events)))
        run_session(enabled, repo, f"s{i}", str(path))
    ctx = LiveContext.build(ClaudeCode(), repo, enabled)
    native = Distiller.load(ctx.repo.label, ctx.mech_dir)
    code_memory = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    counter_rows = [row["injection"]["shared_proposals"]
                    for row in ctx.store.read_lines("ledger.jsonl")
                    if "shared_proposals" in (row.get("injection") or {})]
    counters = counter_rows[0] if len(counter_rows) == 1 else counter_rows
    return {"calls": calls, "reply": reply, "counters": counters, "counter_rows": counter_rows,
            "native_tokens": native.opt_tokens, "native_stage": native,
            "native": {fact.claim for fact in native.facts.values()},
            "code_memory": {fact.claim for fact in code_memory.facts.values()},
            "code_memory_stage": code_memory}


def test_the_shared_call_is_charged_even_when_its_runner_reports_no_usage(
        tmp_path, env, repo, monkeypatch):
    """The shared Facts + Code Memory tick is the plugin's largest prompt, so a CLI that reports
    no usage is not free: the tick is charged the same estimate the native proposer charges for
    a call with no usage, and charged once rather than once per kind."""
    from tokeneconomizer import pricing
    result = shared_cycle(tmp_path, env, repo, monkeypatch, shared_response("nnkk"), usage=None)
    assert len(result["calls"]) == 1
    want = pricing.runner_effective_or_approx(
        lambda prompt, model: (result["reply"], None),
        result["calls"][0], result["reply"], None)
    assert result["native_tokens"] == want > 0


def test_the_shared_call_is_charged_the_usage_its_runner_reports(
        tmp_path, env, repo, monkeypatch):
    """Recovered usage is still charged as before, and still once for the shared call."""
    result = shared_cycle(tmp_path, env, repo, monkeypatch, shared_response("nnkk"), usage=321.5)
    assert result["native_tokens"] == 321.5


def test_malformed_shared_reply_retries_without_recording_presentation(
        tmp_path, env, repo, monkeypatch):
    """Spec #274: an unusable reply is a technical failure, never a seen presentation."""
    result = shared_cycle(tmp_path, env, repo, monkeypatch, [], raw_reply="not json")
    stage = result["code_memory_stage"]

    assert len(result["calls"]) == 1
    assert stage.history.stats()["declarations"] == 0
    assert stage.retries.pending
    assert "unusable" in stage.last_propose_failure


def test_success_after_a_shared_failure_clears_the_persisted_failure(
        tmp_path, env, repo, monkeypatch):
    result = shared_cycle(tmp_path, env, repo, monkeypatch, [], sessions=5,
                          replies=[RuntimeError("timeout"), '{"facts":[]}'])
    stage = result["code_memory_stage"]

    assert len(result["calls"]) == 2
    assert stage.history.stats()["declarations"] > 0
    assert stage.retries.pending == {}
    assert stage.last_propose_failure == ""


def test_valid_empty_shared_reply_is_usable_and_records_presentation(
        tmp_path, env, repo, monkeypatch):
    result = shared_cycle(tmp_path, env, repo, monkeypatch, [],
                          raw_reply='{"extractors":[],"facts":[]}')
    stage = result["code_memory_stage"]

    assert stage.history.stats()["declarations"] > 0
    assert stage.retries.pending == {}
    assert stage.last_propose_failure == ""
    assert "error" not in result["counters"]["code_memory"]


def test_novelty_decline_preserves_native_creation_and_both_cadences(
        tmp_path, env, repo, monkeypatch):
    first = json.dumps({"extractors": [], "facts": []})
    second = json.dumps({"extractors": [], "facts": shared_response("n")})
    result = shared_cycle(tmp_path, env, repo, monkeypatch, [], sessions=6,
                          replies=[first, second])

    assert len(result["calls"]) == 2
    assert "One proposer call produces two distinct kinds of candidates." in result["calls"][0]
    assert "One proposer call produces two distinct kinds of candidates." not in result["calls"][1]
    assert len(result["counter_rows"]) == 1
    assert "candidate 0" in result["native"]
    assert result["native_stage"].last_propose == 5
    assert result["code_memory_stage"].last_propose == 5


def test_four_native_facts_and_four_code_memory_proposals_each_reach_admission(
        tmp_path, env, repo, monkeypatch):
    """A 4 + 4 response fills each kind's own four places; the proof rules still decide which
    candidates are admitted, and one refusal inside a kind still uses its place."""
    response = shared_response("nnnnkkkk")
    refuse_at_admission(response[4])
    result = shared_cycle(tmp_path, env, repo, monkeypatch, response)
    assert len(result["calls"]) == 1
    assert "to be cited by ref" in result["calls"][0]
    assert "observed_sources" not in result["calls"][0]
    assert result["counters"] == {
        "native": {"proposed": 4, "admitted": 4, "dropped_by_cap": 0},
        "code_memory": {"proposed": 4, "admitted": 3, "dropped_by_cap": 0,
                      "rejected": {"invalid-source-or-content": 1}},
    }
    assert result["native"] == {f"candidate {i}" for i in range(4)}
    assert result["code_memory"] == {f"candidate {i}" for i in (5, 6, 7)}


@pytest.mark.parametrize("order, expected", [
    # Eight native Facts alone: four places, four eligible candidates refused by the native cap.
    ("nnnnnnnn", {"native": {"proposed": 4, "admitted": 4, "dropped_by_cap": 4},
                  "code_memory": {"proposed": 0, "admitted": 0, "dropped_by_cap": 0,
                                "rejected": {}}}),
    # Eight Code Memory proposals alone: Code Memory's own four places, none borrowed, none lent.
    ("kkkkkkkk", {"native": {"proposed": 0, "admitted": 0, "dropped_by_cap": 0},
                  "code_memory": {"proposed": 4, "admitted": 3, "dropped_by_cap": 4,
                                "rejected": {"invalid-source-or-content": 1}}}),
    # Interleaved: five of each kind, four submitted each, one refused by each cap.
    ("nknknknknk", {"native": {"proposed": 4, "admitted": 4, "dropped_by_cap": 1},
                    "code_memory": {"proposed": 4, "admitted": 3, "dropped_by_cap": 1,
                                  "rejected": {"invalid-source-or-content": 1}}}),
])
def test_one_kind_never_borrows_the_other_kinds_places(tmp_path, env, repo, monkeypatch,
                                                      order, expected):
    """A full list of one kind, alone or interleaved with the other, submits at most four of that
    kind: the places one kind leaves unused stay in that kind."""
    response = shared_response(order)
    if "k" in order:
        refuse_at_admission(next(fact for fact in response if "sources" in fact))
    result = shared_cycle(tmp_path, env, repo, monkeypatch, response)
    assert result["counters"] == expected


def test_five_native_facts_then_four_code_memory_proposals_take_their_own_first_four(
        tmp_path, env, repo, monkeypatch):
    """Five native Facts followed by four Code Memory proposals: the native cap refuses the fifth
    Fact, and all four Code Memory proposals get their own places."""
    response = shared_response("nnnnnkkkk")
    refuse_at_admission(response[5])
    result = shared_cycle(tmp_path, env, repo, monkeypatch, response)
    assert result["counters"] == {
        "native": {"proposed": 4, "admitted": 4, "dropped_by_cap": 1},
        "code_memory": {"proposed": 4, "admitted": 3, "dropped_by_cap": 0,
                      "rejected": {"invalid-source-or-content": 1}},
    }
    assert result["native"] == {f"candidate {i}" for i in range(4)}
    assert result["code_memory"] == {f"candidate {i}" for i in (6, 7, 8)}


def test_five_code_memory_proposals_then_four_native_facts_take_their_own_first_four(
        tmp_path, env, repo, monkeypatch):
    """The same response in the other category order: Code Memory's cap refuses its fifth proposal
    and every native Fact still gets a place."""
    response = shared_response("kkkkknnnn")
    refuse_at_admission(response[0])
    result = shared_cycle(tmp_path, env, repo, monkeypatch, response)
    assert result["counters"] == {
        "native": {"proposed": 4, "admitted": 4, "dropped_by_cap": 0},
        "code_memory": {"proposed": 4, "admitted": 3, "dropped_by_cap": 1,
                      "rejected": {"invalid-source-or-content": 1}},
    }
    assert result["native"] == {f"candidate {i}" for i in (5, 6, 7, 8)}
    assert result["code_memory"] == {f"candidate {i}" for i in (1, 2, 3)}


def test_the_one_shared_proposer_call_is_charged_once_in_the_ledger(
        tmp_path, env, repo, monkeypatch):
    """The single call that proposes both kinds is paid once: its tokens belong to the
    session's native row alone, the Code Memory row carries none of them, and the overhead the
    ledger reports for that session is the one call's tokens -- never both mechanisms'
    shares added up."""
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    result = shared_cycle(tmp_path, env, repo, monkeypatch, shared_response("nk"))
    assert len(result["calls"]) == 1
    enabled = dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="distiller",
                   TE_LOOPGUARD="off", TE_TOOLPRUNE="off")
    ctx = LiveContext.build(ClaudeCode(), repo, enabled)
    (row,) = [row for row in ctx.store.read_lines("ledger.jsonl")
              if "shared_proposals" in (row.get("injection") or {})]
    assert row["injection"]["optimizer_tokens"] == 5.0
    assert row["code_memory"]["optimizer_tokens"] == 0.0
    assert row["overhead"]["optimizer_tokens"] == 5.0


def test_a_forgotten_native_id_uses_no_native_place(tmp_path, env, repo, monkeypatch):
    """The first of five native Facts names an id this repository has already forgotten: it is
    dropped before the native cap, so the four after it are submitted and the cap refuses none
    of them -- the solo path's own behaviour."""
    response = shared_response("nnnnn")
    response[0]["id"] = "head"
    result = shared_cycle(tmp_path, env, repo, monkeypatch, response, forgotten=["head"])
    assert result["counters"] == {
        "native": {"proposed": 4, "admitted": 4, "dropped_by_cap": 0},
        "code_memory": {"proposed": 0, "admitted": 0, "dropped_by_cap": 0, "rejected": {}},
    }
    assert result["native"] == {f"candidate {i}" for i in range(1, 5)}


def test_six_eligible_code_memory_proposals_submit_four_and_drop_the_last_two(
        tmp_path, env, repo, monkeypatch):
    """Six eligible Code Memory proposals with three admissions among the first four: the two past
    Code Memory's cap never reach admission in this cycle."""
    response = shared_response("kkkkkk")
    refuse_at_admission(response[1])
    result = shared_cycle(tmp_path, env, repo, monkeypatch, response)
    assert result["counters"] == {
        "native": {"proposed": 0, "admitted": 0, "dropped_by_cap": 0},
        "code_memory": {"proposed": 4, "admitted": 3, "dropped_by_cap": 2,
                      "rejected": {"invalid-source-or-content": 1}},
    }
    assert result["code_memory"] == {f"candidate {i}" for i in (0, 2, 3)}


OBJECTIVE = {"scope": "pytest", "confirm": "passed"}


def test_the_code_memory_row_counts_what_admission_refused_by_reason(
        tmp_path, env, repo, monkeypatch):
    """One admitted candidate, one citing a symbol the file does not declare and one citing a ref
    the digest does not retain: the Code Memory row of the shared proposal says how many were
    refused and why, and the native row keeps the shape it always had."""
    response = [
        {"id": "n", "claim": "native", "cite": ["s0", "s1"], "detector": OBJECTIVE},
        {"id": "ok", "claim": "Store.read returns one", "detector": OBJECTIVE,
         "sources": [{"ref": "s1/0.0", "symbol": "Store.read"}]},
        {"id": "absent", "claim": "read returns one", "detector": OBJECTIVE,
         "sources": [{"ref": "s1/0.0", "symbol": "missing"}]},
        {"id": "dropped", "claim": "a ref the digest does not retain", "detector": OBJECTIVE,
         "sources": [{"ref": "s9/0.0"}]},
    ]
    result = shared_cycle(tmp_path, env, repo, monkeypatch, response,
                          files=(("store.py", SYMBOLS),))
    assert result["counters"] == {
        "native": {"proposed": 1, "admitted": 1, "dropped_by_cap": 0},
        "code_memory": {"proposed": 3, "admitted": 1, "dropped_by_cap": 0,
                      "rejected": {"symbol-absent": 1, "out-of-digest": 1}},
    }
    assert result["native"] == {"native"}
    assert result["code_memory"] == {"Store.read returns one"}


def test_a_code_memory_only_cycle_records_its_refusals_in_its_own_row(
        tmp_path, env, repo, monkeypatch):
    """Without the native proposer there is no shared row: the Code Memory row of the fold record
    says which refusals its own call earned, by reason."""
    from tokeneconomizer.plugin import sidecall
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    Path(repo, "store.py").write_text(SYMBOLS)
    response = [{"id": "ok", "claim": "Store.read returns one", "detector": OBJECTIVE,
                 "sources": [{"ref": "s0/0.0", "symbol": "read"}]},
                {"id": "absent", "claim": "read returns one", "detector": OBJECTIVE,
                 "sources": [{"ref": "s0/0.0", "symbol": "missing"}]}]

    def runner(prompt, model):
        return json.dumps({"facts": response}), 0

    monkeypatch.setattr(sidecall, "runner_for", lambda *a, **kw: runner)
    enabled = dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="off",
                   TE_LOOPGUARD="off", TE_TOOLPRUNE="off")
    for i in range(3):
        content = Path(repo, "store.py").read_text()
        events = [claude_prompt("read store.py"),
                  {"type": "assistant", "message": {"content": [
                      {"type": "tool_use", "id": "r", "name": "Read",
                       "input": {"file_path": str(Path(repo, "store.py"))}}]}},
                  {"type": "user", "message": {"content": [
                      {"type": "tool_result", "tool_use_id": "r", "content": content}]},
                   "toolUseResult": {"type": "text", "file": {
                       "filePath": str(Path(repo, "store.py")), "content": content,
                       "startLine": 1, "numLines": len(content.splitlines()),
                       "totalLines": len(content.splitlines())}}}]
        path = tmp_path / f"only{i}.jsonl"
        path.write_text("\n".join(map(json.dumps, events)))
        run_session(enabled, repo, f"s{i}", str(path))
    ctx = LiveContext.build(ClaudeCode(), repo, enabled)
    # Only the fold whose own call proposed records refusals: a fold that proposed nothing says
    # nothing about them, and no shared row exists to carry them.
    (row,) = [row["code_memory"] for row in ctx.store.read_lines("ledger.jsonl")
              if "rejected" in (row.get("code_memory") or {})]
    assert row["rejected"] == {"symbol-absent": 1}
    assert row["optimizer_tokens"] == 0
    code_memory = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    assert {fact.claim for fact in code_memory.facts.values()} == {"Store.read returns one"}


def test_the_shared_prompt_states_the_common_rules_once_and_each_kinds_own_cap(
        tmp_path, env, repo, monkeypatch):
    """The instructions genuinely common to both kinds -- the one JSON object the call returns
    and the two independent caps -- are stated once, before the contexts; each context keeps
    its own kind's cap and its own rules, so neither mechanism's specific instructions are
    stated for the other or repeated after them."""
    result = shared_cycle(tmp_path, env, repo, monkeypatch, shared_response("nnnnkkkk"))
    (prompt,) = result["calls"]
    shared_rules, contexts = prompt.split("Native Fact context", 1)
    native_context, code_memory_context = contexts.split("Code Memory context", 1)
    assert "Return one JSON object {extractors, facts}" in shared_rules
    assert "up to 4 native Facts" in shared_rules
    assert "up to 4 Code Memory candidates in that same list" in shared_rules
    assert "include sources only on Code Memory" in shared_rules
    assert prompt.count("Return one JSON object {extractors, facts}") == 1
    assert prompt.count("Return one facts list") == 1
    assert "at most 4 native Facts this cycle" in native_context
    assert "at most 4 Code Memory candidates this cycle" in code_memory_context


def test_one_observed_source_still_shares_the_proposal_call(tmp_path, env, repo, monkeypatch):
    """The shared call is not gated on two distinct files: one observed read is enough to put the
    Code Memory context in front of the same proposer as the native facts, once. Reading the
    agent's own comments adds neither a model call nor a tool call to its work."""
    from tokeneconomizer.plugin import sidecall
    from tokeneconomizer.trace.calls import load_trajectory
    from tests.fixtures import code_memory_digest
    calls = []
    source = Path(repo) / "source.py"
    source.write_text(SOURCE_CODE)

    def runner(prompt, model):
        calls.append(prompt)
        return json.dumps({"facts": []}), 0

    monkeypatch.setattr(sidecall, "runner_for", lambda *a, **kw: runner)
    enabled = dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="distiller",
                   TE_LOOPGUARD="off", TE_TOOLPRUNE="off")
    tp = tmp_path / "one-source.jsonl"
    tp.write_text("\n".join(map(json.dumps, [
        claude_prompt("read source.py"),
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "r", "name": "Read",
             "input": {"file_path": str(source)}},
            {"type": "tool_use", "id": "sh", "name": "Bash",
             "input": {"command": "pytest"}}]}},
        {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "r", "content": SOURCE_CODE}]},
         "toolUseResult": {"type": "text", "file": {
             "filePath": str(source), "content": SOURCE_CODE, "startLine": 1,
             "numLines": 1, "totalLines": 1}}},
        {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "sh", "content": "passed"}]}},
        {"type": "assistant", "message": {"content": [
            {"type": "text", "text": "source.py returns observed"}]}},
    ])))
    transcript, tool_calls = tp.read_text(), len(load_trajectory(str(tp)))
    for i in range(2):
        run_session(enabled, repo, f"s{i}", str(tp))
    assert len(calls) == 1
    assert "Code Memory context -- at most 4 Code Memory candidates" in calls[0]
    assert '"s0/0.0"' in calls[0] and "observed_sources" not in calls[0]
    assert [(c["text"], c["refs"], c["occurrences"])
            for c in code_memory_digest(calls[0])["comments"]] == [
        ("source.py returns observed", ["s0/0.0", "s1/0.0"], 2)]
    # The digest reads the transcript; it neither rewrites it nor makes the agent work more.
    assert tp.read_text() == transcript and len(load_trajectory(str(tp))) == tool_calls == 2


@pytest.mark.parametrize("failure", ["empty_window", "capture_error", "admission_error"])
def test_native_proposal_survives_unavailable_code_memory_context(tmp_path, env, repo, monkeypatch, failure):
    from tokeneconomizer.plugin import sidecall
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    from tokeneconomizer.microskills.distiller import Distiller

    calls = []
    candidate = {"id": "native", "claim": "native claim", "cite": ["s0", "s1"],
                 "detector": {"scope": "pytest", "confirm": "passed"}}
    def runner(prompt, model):
        calls.append(prompt)
        return json.dumps({"facts": [candidate]}), 5
    monkeypatch.setattr(sidecall, "runner_for", lambda *a, **kw: runner)
    if failure == "empty_window":
        monkeypatch.setattr(CodeMemory, "update", lambda *a, **kw: None)
    else:
        monkeypatch.setattr(CodeMemory, "has_proposal_sources", lambda self: True)
        def fail(*args):
            raise ValueError("invalid Code Memory context")
        method = "_proposal_prompt" if failure == "capture_error" else "_apply_proposals"
        monkeypatch.setattr(CodeMemory, method, fail)
    enabled = dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="distiller",
                   TE_LOOPGUARD="off", TE_TOOLPRUNE="off")
    for i in range(3):
        path = tmp_path / f"native{i}.jsonl"
        events = [
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "sh", "name": "Bash", "input": {"command": "pytest"}}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "sh", "content": "passed"}]}},
        ]
        path.write_text("\n".join(map(json.dumps, events)))
        run_session(enabled, repo, f"s{i}", str(path))
    assert len(calls) == 1
    ctx = LiveContext.build(ClaudeCode(), repo, enabled)
    native = Distiller.load(ctx.repo.label, ctx.mech_dir)
    assert "native" in native.facts


def test_a_code_memory_fold_that_fails_outright_is_isolated_from_the_native_fold(
        tmp_path, env, repo, monkeypatch):
    """A Code Memory fold that fails outright never takes the native fold with it: the same
    SessionEnd still learns the native Facts (its proposer runs alone, once at its cadence),
    the ledger records the Code Memory failure as an error row instead of charging tokens for
    it, and no Code Memory state is saved."""
    from tokeneconomizer.code_memory import cli as code_memory_cli
    from tokeneconomizer.plugin import sidecall
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    from tokeneconomizer.microskills.distiller import Distiller

    calls = []
    candidate = {"id": "native", "claim": "native claim", "cite": ["s0", "s1"],
                 "detector": {"scope": "pytest", "confirm": "passed"}}

    def runner(prompt, model):
        calls.append(prompt)
        return json.dumps({"facts": [candidate]}), 5

    monkeypatch.setattr(sidecall, "runner_for", lambda *a, **kw: runner)

    def boom(*args, **kwargs):
        raise RuntimeError("the Code Memory fold broke")

    monkeypatch.setattr(CodeMemory, "update", boom)
    enabled = dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="distiller",
                   TE_LOOPGUARD="off", TE_TOOLPRUNE="off")
    for i in range(3):
        path = tmp_path / f"native{i}.jsonl"
        events = [
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "sh", "name": "Bash", "input": {"command": "pytest"}}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "sh", "content": "passed"}]}},
        ]
        path.write_text("\n".join(map(json.dumps, events)))
        run_session(enabled, repo, f"s{i}", str(path))
    assert len(calls) == 1                      # the native proposer ran alone, once
    ctx = LiveContext.build(ClaudeCode(), repo, enabled)
    native = Distiller.load(ctx.repo.label, ctx.mech_dir)
    assert "native" in native.facts
    rows = [row for row in ctx.store.read_lines("ledger.jsonl")
            if "code_memory" in row]
    assert rows and all(row["code_memory"] == {"error": "code_memory fold failed"}
                        for row in rows)
    assert not Path(code_memory_cli.state_file(ctx.repo.key, ctx.mech_dir)).exists()


def test_a_shared_proposer_that_cannot_be_built_leaves_the_native_fold_its_own(
        tmp_path, env, repo, monkeypatch):
    """Building the shared proposer is as fallible as the fold that uses it: a Code Memory
    package that raises on the way in costs the native fold nothing. The native proposer runs
    alone and once at its cadence, tool pruning still folds its evidence, and the ledger
    records the Code Memory failure as an error row."""
    from tokeneconomizer.code_memory import fold as code_memory_fold
    from tokeneconomizer.plugin import sidecall
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    from tokeneconomizer.microskills.distiller import Distiller

    calls = []
    candidate = {"id": "native", "claim": "native claim", "cite": ["s0", "s1"],
                 "detector": {"scope": "pytest", "confirm": "passed"}}

    def runner(prompt, model):
        calls.append(prompt)
        return json.dumps({"facts": [candidate]}), 5

    monkeypatch.setattr(sidecall, "runner_for", lambda *a, **kw: runner)

    def boom(*args, **kwargs):
        raise RuntimeError("the shared proposer could not be built")

    monkeypatch.setattr(code_memory_fold, "shared_for", boom)
    enabled = dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="distiller", TE_LOOPGUARD="off")
    for i in range(3):
        path = tmp_path / f"shared{i}.jsonl"
        events = [
            {"type": "user", "message": {"role": "user", "content": "make it pass"}},
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "sh", "name": "Bash", "input": {"command": "pytest"}}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "sh", "content": "passed"}]}},
        ]
        path.write_text("\n".join(map(json.dumps, events)))
        run_session(enabled, repo, f"s{i}", str(path))
    assert len(calls) == 1                      # the native proposer ran alone, once
    ctx = LiveContext.build(ClaudeCode(), repo, enabled)
    assert "native" in Distiller.load(ctx.repo.label, ctx.mech_dir).facts
    rows = ctx.store.read_lines("ledger.jsonl")
    assert all(row["code_memory"] == {"error": "code_memory fold failed"} for row in rows)
    # Tool pruning folded its evidence all the same.
    assert all(row.get("untool") is not None for row in rows)


# ---- Code Memory from a Pi read of part of a file -------------------------------------------
def claude_trace(path, command="pytest", output="passed"):
    """The digest's view of a session: one finished check (observations read the Pi log)."""
    events = [
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "sh", "name": "Bash", "input": {"command": command}}]}},
        {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "sh", "content": output}]}},
    ]
    path.write_text("\n".join(map(json.dumps, events)))


def partial_stage(tmp_path, sessions=2):
    """A `CodeMemory` fed Pi sessions that each read line 2 of `source.py` and passed pytest."""
    source = tmp_path / "source.py"
    source.write_bytes(SOURCE)
    (tmp_path / "support.py").write_text(SUPPORT_CODE)
    args = {"path": "source.py", "offset": 2, "limit": 1}
    text = pi_read(SOURCE, 2, 1)
    captures = capture_read(tmp_path, args, text)
    stage = CodeMemory("repo")
    stage.workspace, stage.host = tmp_path, "pi"
    for i in range(sessions):
        pi, trace = tmp_path / f"pi{i}.jsonl", tmp_path / f"trace{i}.jsonl"
        reads_session(pi, tmp_path, [("r", args, text, False),
                                     ("support", {"path": "support.py"}, "support\n", False)])
        claude_trace(trace)
        stage.update(trace, iid=f"s{i}", observed_transcript=pi, captures=captures)
    return stage, source


def partial_candidate(**fields):
    """A proposal about one partial read: the ref of the first read of session s0,
    with the symbol its lines crossed."""
    symbol = fields.pop("symbol", "alpha")
    source = {"ref": "s0/0.0"}
    if symbol is not None:
        source["symbol"] = symbol
    candidate = {"id": "alpha-one", "claim": "Alpha returns one", "sources": [source],
                 "detector": {"scope": "pytest", "confirm": "passed"}}
    candidate.update(fields)
    return {k: v for k, v in candidate.items() if v is not None}


def test_partial_code_memory_admits_on_the_symbol_its_read_crossed(tmp_path):
    stage, _ = partial_stage(tmp_path)
    assert stage._admit(partial_candidate()) == (True, "admitted")
    spec = next(iter(stage.facts.values())).spec
    assert set(spec["proof"][0]) == SIX_FIELDS and spec["proof"][0]["symbol"] == "alpha"
    assert spec["provenance"]["observed"]["source.py"] == {"reads": [{"offset": 2, "lines": 1}], "total_lines": 7}


def test_partial_code_memory_refuses_anything_but_an_observed_symbol(tmp_path):
    stage, source = partial_stage(tmp_path)
    # no symbol at all: an excerpt cannot support a file-wide claim
    assert stage._admit(partial_candidate(symbol=None)) == (False, "partial-needs-symbol")
    # declared in the file, but not in the lines the read returned
    assert stage._admit(partial_candidate(symbol="beta")) == (False, "symbol-not-observed")
    assert stage._admit(partial_candidate(symbol="gamma")) == (False, "symbol-not-observed")
    assert not stage.facts
    # the symbol changed after the read: no partial proof survives it, and no file fallback
    source.write_bytes(SOURCE.replace(b"return 1", b"return 9"))
    assert stage._admit(partial_candidate()) == (False, "stale-proof")
    assert not stage.facts


def test_partial_proof_follows_the_whole_symbol_before_and_after_injection(tmp_path):
    stage, source = partial_stage(tmp_path, sessions=5)
    assert stage._admit(partial_candidate()) == (True, "admitted")
    assert "Alpha returns one" in stage.selection(
        mentions=named_mentions(stage, "call alpha()"))[0]
    # a line of the symbol the read never returned is part of its proof
    source.write_bytes(SOURCE.replace(b"    return 1", b"    return 9"))
    assert "Alpha returns one" not in stage.selection(
        mentions=named_mentions(stage, "call alpha()"))[0]
    source.write_bytes(SOURCE)
    assert "Alpha returns one" in stage.selection(
        mentions=named_mentions(stage, "call alpha()"))[0]
    # a comment inside the symbol changes nothing it attests
    source.write_bytes(SOURCE.replace(b"    return 1", b"    # the one\n    return 1"))
    assert "Alpha returns one" in stage.selection(
        mentions=named_mentions(stage, "call alpha()"))[0]
    # neither does another symbol
    source.write_bytes(SOURCE.replace(b"return 2", b"return 3"))
    assert "Alpha returns one" in stage.selection(
        mentions=named_mentions(stage, "call alpha()"))[0]


def test_a_partial_observation_never_stores_the_captured_file(tmp_path):
    stage, _ = partial_stage(tmp_path)
    assert stage._admit(partial_candidate()) == (True, "admitted")
    stage.save(tmp_path)
    state = json.loads((tmp_path / "code_memory_state" / "repo.json").read_text())
    stored = json.dumps(state)
    assert "beta marker" not in stored and SOURCE.decode() not in stored
    (unit,) = [unit for unit in state["digest"]["sessions"][0]["units"]
               if unit["path"] == "source.py"]
    # Only what the read returned is kept, and that text is what the proposer is shown.
    assert unit["content"] == "    return 1"
    assert unit["observed"]["total_lines"] == 7
    assert "proof" not in unit and "excerpt" not in unit
    shown = stage.digest.view()["excerpts"][0]
    assert shown["text"] == "    return 1" and shown["observed_lines"] == "2-2 of 7"


def test_the_proposer_is_told_what_a_partial_source_can_support(tmp_path):
    stage, _ = partial_stage(tmp_path)
    prompts = []
    stage.runner = lambda prompt, model: (prompts.append(prompt) or '{"facts": []}', 0)
    stage._maybe_propose()
    # An empty proposal is valid: it admits nothing and still uses the tick.
    assert (stage.last_propose, stage.facts) == (stage.now, {})
    assert "read only in part" in prompts[0]
    assert "observed_lines" in prompts[0]
    assert "coherent, reusable mechanism" in prompts[0]
    assert "deciding condition and its observable effect" in prompts[0]
    assert "Keep every necessary source" in prompts[0]
    # One observed source is enough; the proposal names the references and nothing else.
    assert "one or more {ref, symbol}" in prompts[0]
    assert "is enough" in prompts[0]
    assert "at least two distinct files" not in prompts[0]
    assert "Do not add flow, role or cite to a Code Memory" in prompts[0]
    # The counts are framed as signals, never proof, and read co-occurrence is gone
    # entirely: no pairs reach the proposer.
    assert "Counts are signals, not evidence" in prompts[0]
    assert "recurrence is not proof" in prompts[0]
    assert "cooccurrence" not in prompts[0]
    assert "pairs" not in prompts[0]
    assert "cite the one you mean" in prompts[0]


# ---- a Code Memory Relation: how two symbols interact, and the refs that prove it -----------
def relation_stage(tmp_path):
    """A `CodeMemory` whose window holds one complete read of `a.py` and of `b.py`, where
    `b.py` calls `a.py`'s `alpha`: refs `s0/0.0` and `s0/0.1`."""
    (tmp_path / "a.py").write_text("def alpha():\n    return 1\n")
    (tmp_path / "b.py").write_text("from a import alpha\n\n\ndef beta():\n    return alpha()\n")
    return observed_stage(tmp_path, names=("a.py", "b.py"))


def test_the_proposer_is_told_to_explain_a_relation_between_symbols(tmp_path):
    """Story 33-36: a candidate explains how two symbols interact -- which symbols, which way,
    with what resulting behaviour -- and cites one Digest Ref per file the relation crosses.
    An empty list is the accepted answer when the reads do not establish an interaction."""
    stage = relation_stage(tmp_path)
    prompts = []
    stage.runner = lambda prompt, model: (prompts.append(prompt) or '{"facts": []}', 0)
    stage._maybe_propose()
    prompt = prompts[0]
    # The relation, not a summary of a file or of the request that opened it.
    assert "name the symbols involved" in prompt
    assert "which way the interaction goes" in prompt
    assert "what behaviour results" in prompt
    assert "A summary of a file or of a request is not a mechanism" in prompt
    # The citation rule: one ref per file across files, one ref covering the interaction inside
    # one file.
    assert "at least one Digest Ref for each file involved" in prompt
    assert "one ref, when that read covers the whole interaction" in prompt
    # An empty list is accepted when the reads establish no interaction.
    assert "return an empty facts list" in prompt
    assert "that is accepted" in prompt
    # The empty list the model returned admits nothing and still uses the tick.
    assert (stage.last_propose, stage.facts) == (stage.now, {})


def test_relations_with_the_refs_the_rule_asks_for_are_admitted_unchanged(tmp_path):
    """Stories 34-35: one ref covering a single-file interaction, one ref per file for a
    cross-file one -- both taken by the existing admission rules, with no new check."""
    stage = relation_stage(tmp_path)
    single = {"id": "alpha-returns-one", "claim": "alpha returns one",
              "sources": [{"ref": "s0/0.0", "symbol": "alpha"}],
              "detector": {"scope": "pytest", "confirm": "passed"}}
    assert stage._admit(single) == (True, "admitted")
    cross = {"id": "beta-calls-alpha", "claim": "beta in b.py returns alpha from a.py",
             "sources": [{"ref": "s0/0.0", "symbol": "alpha"},
                         {"ref": "s0/0.1", "symbol": "beta"}],
             "detector": {"scope": "pytest", "confirm": "passed"}}
    assert stage._admit(cross) == (True, "admitted")
    fact = next(f for f in stage.facts.values() if f.claim == cross["claim"])
    assert [(source["path"], source["session"])
            for source in fact.spec["provenance"]["sources"]] == [
        ("a.py", "s0"), ("b.py", "s0")]


def test_a_cross_file_relation_missing_a_file_ref_is_still_refused(tmp_path):
    """Story 37: the citation rule belongs to the prompt; admission keeps proving what the
    claim names, so a relation that names a file it never cited is refused as before."""
    stage = relation_stage(tmp_path)
    half = {"id": "beta-calls-alpha", "claim": "beta in b.py returns alpha from a.py",
            "sources": [{"ref": "s0/0.1", "symbol": "beta"}],
            "detector": {"scope": "pytest", "confirm": "passed"}}
    assert stage._admit(half) == (False, "uncovered-file")
    assert not stage.facts


def symbol_less_partial_stage(tmp_path, sessions=2):
    """A `CodeMemory` fed Pi sessions that each read line 3 of `source.py`: a blank line."""
    source = tmp_path / "source.py"
    source.write_bytes(SOURCE)
    (tmp_path / "support.py").write_text(SUPPORT_CODE)
    args = {"path": "source.py", "offset": 3, "limit": 1}
    text = pi_read(SOURCE, 3, 1)
    captures = capture_read(tmp_path, args, text)
    stage = CodeMemory("repo")
    stage.workspace, stage.host = tmp_path, "pi"
    for i in range(sessions):
        pi, trace = tmp_path / f"blank{i}.jsonl", tmp_path / f"blanktrace{i}.jsonl"
        reads_session(pi, tmp_path, [("r", args, text, False),
                                     ("support", {"path": "support.py"}, "support\n", False)])
        claude_trace(trace)
        stage.update(trace, iid=f"s{i}", observed_transcript=pi, captures=captures)
    return stage, source


def test_a_partial_source_no_symbol_proves_is_not_offered_to_the_proposer(tmp_path):
    stage, _ = symbol_less_partial_stage(tmp_path)
    view = stage.digest.view()
    # the read crossed no declaration: it stays out of the refs and excerpts the proposer sees
    assert {excerpt["path"] for excerpt in view["excerpts"]} == {"support.py"}
    assert [entry["refs"] for entry in view["sessions"]] == [["s0/0.1"], ["s1/0.1"]]
    # the observation is kept, so a proposal that cites it is refused for that and nothing else
    assert stage.digest.sessions[0]["units"][0]["path"] == "source.py"
    assert stage._admit(partial_candidate(symbol="alpha")) == (False, "out-of-digest")
    assert not stage.facts


def test_the_cli_shows_the_scope_a_partial_code_memory_really_read(tmp_path, env, repo,
                                                                 monkeypatch, capsys):
    """Story 4: what a partial read actually returned stays inspectable, not just its source."""
    from pathlib import Path
    from tokeneconomizer.plugin import cli
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    root = Path(repo)
    (root / "source.py").write_bytes(SOURCE)
    (root / "support.py").write_text(SUPPORT_CODE)
    args = {"path": "source.py", "offset": 2, "limit": 1}
    text = pi_read(SOURCE, 2, 1)
    captures = capture_read(root, args, text)
    ctx = LiveContext.build(ClaudeCode(), repo, env)
    stage = CodeMemory(ctx.repo.key)
    stage.workspace, stage.host = root, "pi"
    for i in range(2):
        pi, trace = tmp_path / f"cli{i}.jsonl", tmp_path / f"clitrace{i}.jsonl"
        reads_session(pi, root, [("r", args, text, False), ("support", {"path": "support.py"}, "support\n", False)])
        claude_trace(trace)
        stage.update(trace, iid=f"s{i}", observed_transcript=pi, captures=captures)
    assert stage._admit(partial_candidate()) == (True, "admitted")
    stage.save(ctx.mech_dir)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    assert cli.main(["--host", "claude", "--cwd", repo, "code-memory"]) == 0
    out = capsys.readouterr().out
    assert "sources=source.py" in out
    assert "ACTIVE" in out and "rev=1" in out and "proof=valid" in out
    assert "evidence=source.py session=s0 symbol=alpha" in out
    assert '"source.py": {"reads": [{"lines": 1, "offset": 2}], "total_lines": 7}' in out


def test_status_reports_code_memory_beside_micro_skills(env, repo, monkeypatch, capsys):
    """`te status` says what Code Memory holds and delivered, as it does for micro-skills: the
    cards follow a tool call, never a session start, and the sessions it learned from come from
    its own state file."""
    import os
    from tokeneconomizer.names import repo_filename
    from tokeneconomizer.plugin import cli
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    ctx = LiveContext.build(ClaudeCode(), repo, dict(env, TE_CODE_MEMORY="on"))
    directory = os.path.join(ctx.mech_dir, "code_memory_state")
    os.makedirs(directory, exist_ok=True)
    key = ctx.repo.key
    (Path(directory) / (repo_filename(key) + ".json")).write_text(json.dumps({
        "now": 3, "facts": {"k1": {"spec": {}, "life": {"state": "ACTIVE"}},
                            "k2": {"spec": {}, "life": {"state": "RETIRED"}}},
        "last_propose_failure": "ValueError: unusable proposer response",
        "novelty": {"history": {"declarations": {"fp": {"last": 1}}},
                    "retries": {"pending": {"info": {"failures": 1, "triples": []}}}}}))
    ctx.store.append("ledger.jsonl", {"kind": "session", "effective_tokens": 10.0,
                                      "code_memory": {"injected_cards": ["k1"]}})
    ctx.store.append("ledger.jsonl", {"kind": "session", "imported": True,
                                      "code_memory": {"optimizer_tokens": 12}})
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("TE_CODE_MEMORY", "on")
    assert cli.main(["--host", "claude", "--cwd", repo, "status"]) == 0
    out = capsys.readouterr().out
    assert ("code_memory  1 Code Memory entry(s) injected after a tool call "
            "(2 sessions learned from, +1 from earlier history)") in out
    assert "novelty=on active history=1 retries=1" in out
    assert "ValueError: unusable proposer response" in out
    assert cli.main(["--host", "claude", "--cwd", repo, "status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["code_memory"] == {
        "enabled": True, "injected_cards": 1, "sessions_folded": 2,
        "imported_sessions": 1, "stored": 2, "active": 1,
        "novelty": "on", "novelty_active": True, "novelty_history_declarations": 1,
        "novelty_pending_retries": 1,
        "novelty_last_failure": "ValueError: unusable proposer response"}


def test_status_keeps_the_code_memory_row_with_code_memory_off(env, repo, monkeypatch, capsys):
    """Code Memory off keeps its status row and stored counts; configured novelty is visible but
    explicitly inactive, and what it still holds is read from Code Memory's own state file."""
    import os
    from tokeneconomizer.names import repo_filename
    from tokeneconomizer.plugin import cli
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    ctx = LiveContext.build(ClaudeCode(), repo, dict(env))
    directory = os.path.join(ctx.mech_dir, "code_memory_state")
    os.makedirs(directory, exist_ok=True)
    key = ctx.repo.key
    (Path(directory) / (repo_filename(key) + ".json")).write_text(json.dumps({
        "now": 3, "facts": {"k1": {"spec": {}, "life": {"state": "ACTIVE"}},
                            "k2": {"spec": {}, "life": {"state": "RETIRED"}}}}))
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert cli.main(["--host", "claude", "--cwd", repo, "status"]) == 0
    out = capsys.readouterr().out
    assert ("code_memory  0 Code Memory entry(s) injected after a tool call "
            "(3 sessions learned from)") in out
    assert cli.main(["--host", "claude", "--cwd", repo, "status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["code_memory"] == {
        "enabled": False, "injected_cards": 0, "sessions_folded": 3,
        "imported_sessions": 0, "stored": 2, "active": 1,
        "novelty": "on", "novelty_active": False, "novelty_history_declarations": 0,
        "novelty_pending_retries": 0, "novelty_last_failure": ""}


def test_te_config_shows_and_sets_the_code_memory_settings(env, repo, monkeypatch, capsys):
    """Code Memory's settings live in the native configuration: `te config show` lists them
    with Code Memory off (the default) as with it on, and `te config set` changes them there."""
    from tokeneconomizer.plugin import cli
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert cli.main(["--host", "claude", "--cwd", repo, "config", "show"]) == 0
    shown = json.loads(capsys.readouterr().out)["other"]
    assert (shown["code_memory"], shown["code_memory_max_cards"], shown["code_memory_max_tokens"]) \
        == (False, 4, 300)
    assert cli.main(["--host", "claude", "--cwd", repo, "config", "set",
                     "code_memory=on", "code_memory_max_tokens=123"]) == 0
    capsys.readouterr()
    assert cli.main(["--host", "claude", "--cwd", repo, "config", "show"]) == 0
    shown = json.loads(capsys.readouterr().out)["other"]
    assert (shown["code_memory"], shown["code_memory_max_tokens"]) == (True, 123)


def test_te_microskills_shows_no_code_memory_sections_without_code_memory_state(
        env, repo, monkeypatch, capsys):
    """With Code Memory never having learned here, `te microskills` shows only the micro-skills
    sections: Code Memory's diagnostics (grammars, tracked cards, forgotten records) stay
    absent, with Code Memory on or off."""
    from tokeneconomizer.plugin import cli
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    for switch in (None, "on"):
        if switch:
            monkeypatch.setenv("TE_CODE_MEMORY", switch)
        else:
            monkeypatch.delenv("TE_CODE_MEMORY", raising=False)
        assert cli.main(["--host", "claude", "--cwd", repo, "microskills"]) == 0
        out = capsys.readouterr().out
        assert "code_memory symbol grammars" not in out
        assert "code_memory tracked" not in out


def test_a_failed_fold_keeps_the_captures_for_a_retry(tmp_path, env, repo, monkeypatch):
    from tokeneconomizer.code_memory import capture
    from tokeneconomizer.code_memory.fold import fold_code_memory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    from types import SimpleNamespace
    adapter = SimpleNamespace(env_vocabulary=lambda: {})
    ctx = LiveContext.build(ClaudeCode(), repo, dict(env, TE_CODE_MEMORY="on"))
    transcript = tmp_path / "t.jsonl"
    transcript.write_text("{}")
    directory = Path(capture.session_dir(ctx.store, "s1"))
    directory.mkdir(parents=True)
    (directory / "index.json").write_text("{}")

    def boom(*args, **kwargs):
        raise RuntimeError("fold failed")
    monkeypatch.setattr(CodeMemory, "update", boom)
    with pytest.raises(RuntimeError):
        fold_code_memory(ctx, adapter, str(transcript), "s1")
    assert directory.exists()

    monkeypatch.setattr(CodeMemory, "update", lambda *a, **kw: None)
    fold_code_memory(ctx, adapter, str(transcript), "s1")
    assert not directory.exists()


def declared_symbol(name, content):
    """The symbol a fixture file declares, read with the product's own declaration reader: the unit
    of evidence is a declaration, so every candidate below cites the one its file holds. A fixture
    that declares nothing cannot be cited at all, which is what `symbol-unresolvable` says."""
    from tokeneconomizer.code_memory.proof import declarations_of
    declarations, _reason = declarations_of(name, content.encode("utf-8"))
    return declarations[0]["symbol"]


def learn_code_memory(tmp_path, env, repo, monkeypatch, files, candidates, also=()):
    """Learn Code Memory through five live sessions whose request reads every file and passes a
    test run. Each candidate names one `source`; `also` names further files read to add to it.
    Every one of them cites the ref of the unit the first session's session retained, and the
    symbol that unit proves -- the one the candidate states, or the first its fixture declares.
    """
    from tokeneconomizer.plugin import sidecall
    files = dict(files, **{"support.py": "def support(): return 0\n"})
    paths = {}
    for name, content in files.items():
        paths[name] = Path(repo) / name
        paths[name].parent.mkdir(parents=True, exist_ok=True)
        paths[name].write_text(content)
    facts = []
    order = list(paths)
    for candidate in candidates:
        fact = dict(candidate)
        name = fact.pop("source")
        source = {"ref": f"s0/0.{order.index(name)}"}
        source["symbol"] = fact.pop("symbol", None) or declared_symbol(name, files[name])
        extra = []
        for other in also:
            entry = {"ref": f"s0/0.{order.index(other)}"}
            entry["symbol"] = declared_symbol(other, files[other])
            extra.append(entry)
        fact.update(sources=[source] + extra,
                    detector={"scope": "pytest", "confirm": "passed"})
        facts.append(fact)
    monkeypatch.setattr(sidecall, "runner_for", lambda *a, **kw: lambda *a: (json.dumps({"facts": facts}), 0))
    enabled = dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off", TE_TOOLPRUNE="off")
    for i in range(5):
        uses, results = [], []
        for n, (name, path) in enumerate(paths.items()):
            content = files[name]
            lines = len(content.splitlines())
            uses.append({"type": "tool_use", "id": f"r{n}", "name": "Read", "input": {"file_path": str(path)}})
            results.append({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": f"r{n}", "content": content}]}, "toolUseResult": {"type": "text", "file": {"filePath": str(path), "content": content, "startLine": 1, "numLines": lines, "totalLines": lines}}})
        uses.append({"type": "tool_use", "id": "sh", "name": "Bash", "input": {"command": "pytest"}})
        events = [claude_prompt("read every file and run the tests"),
                  {"type": "assistant", "message": {"content": uses}}, *results,
                  {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "sh", "content": "passed"}]}}]
        tp = tmp_path / f"rank{i}.jsonl"
        tp.write_text("\n".join(map(json.dumps, events)))
        run_session(enabled, repo, f"s{i}", str(tp))
    return enabled


def command(enabled, repo, sid, text, **limits):
    """One shell call naming what the Code Memory tests want named."""
    env = dict(enabled, **limits)
    return json.dumps(call(env, {"hook_event_name": "PostToolUse", "session_id": sid,
                                 "cwd": repo, "tool_name": "Bash",
                                 "tool_input": {"command": text},
                                 "tool_response": {"content": "ok"}}))


def test_read_budget_prioritizes_the_highest_firing_card(tmp_path, env, repo, monkeypatch):
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    enabled = learn_code_memory(tmp_path, env, repo, monkeypatch,
                              {"a.py": "def first_card(): return 1\n",
                               "b.py": "def second_card(): return 1\n"},
                              [{"id": "a", "claim": "first card", "source": "a.py"},
                               {"id": "b", "claim": "second card", "source": "b.py"}],
                              also=("support.py",))
    ctx = LiveContext.build(ClaudeCode(), repo, enabled)
    stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    by_source = {f.spec["proof"][0]["path"]: f for f in stage.facts.values()}
    by_source["a.py"].life.fire_num, by_source["a.py"].life.fire_den = 5, 10
    by_source["b.py"].life.fire_num, by_source["b.py"].life.fire_den = 9, 10
    stage.save(ctx.mech_dir)
    payload = {"hook_event_name": "PostToolUse", "session_id": "read", "cwd": repo,
               "tool_name": "Read", "tool_input": {"file_path": "support.py"},
               "tool_response": {"content": "support"}}
    text = json.dumps(call(dict(enabled, TE_CODE_MEMORY_MAX_CARDS="1"), payload))
    assert "second card" in text and "first card" not in text


def test_a_small_budget_keeps_the_stronger_match_then_the_higher_firing_rate(
        tmp_path, env, repo, monkeypatch):
    """Story 9: with a budget too small for every match, the strongest match is injected first,
    then the one with the higher firing rate, and registration order only breaks a tie."""
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    names = ["pkg/deep.py", "lib/full.py", "lib/twin.py", "lib/rare.py"]
    enabled = learn_code_memory(
        tmp_path, env, repo, monkeypatch,
        {n: f"def {n.split('/')[1][:-3]}(): return 1\n" for n in names},
        [{"id": n.split("/")[1][:4], "claim": f"{n} is observed", "source": n} for n in names])
    ctx = LiveContext.build(ClaudeCode(), repo, enabled)
    one = dict(TE_CODE_MEMORY_MAX_CARDS="1")
    # Registration order puts the file-name match first; the full path is the stronger match.
    assert "lib/full.py is observed" in command(enabled, repo, "b", "grep -n x deep.py lib/full.py", **one)
    assert "lib/full.py is observed" in command(enabled, repo, "c", "grep -n x lib/full.py deep.py", **one)
    # Equal matches: the higher firing rate first, registration order when rates tie.
    both = "grep -n x lib/twin.py lib/rare.py"
    assert "lib/twin.py is observed" in command(enabled, repo, "d", both, **one)
    stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    # The recorded path is relative and keeps the platform's separator; the fixture names POSIX.
    by_source = {Path(f.spec["proof"][0]["path"]).as_posix(): f for f in stage.facts.values()}
    # The rates selection ranks by are stored ones: a folded session never earns them, since a
    # Code Memory is observed on its proofs and never on a command (#50).
    for name, num in (("lib/full.py", 9), ("lib/twin.py", 5), ("lib/rare.py", 9)):
        life = by_source[name].life
        life.fire_num, life.fire_den = num, 10
    stage.save(ctx.mech_dir)
    assert "lib/rare.py is observed" in command(enabled, repo, "e", both, **one)
    # Delivered native facts do not alter the Code Memory limit.
    ctx.store.write("injection.json", {"rendered": "# native\n- A\n- B\n"})
    together = dict(enabled, TE_MICROSKILLS="envfacts")
    start = {"hook_event_name": "SessionStart", "source": "startup", "session_id": "n", "cwd": repo}
    assert "- B" in json.dumps(call(dict(together, TE_MICROSKILLS_MAX_FACTS="3"), start))
    text = command(together, repo, "n", "grep -n x deep.py lib/full.py lib/twin.py", **one)
    assert text.count("is observed") == 1 and "lib/full.py is observed" in text


def test_a_symbol_named_in_a_tool_call_outranks_a_file_match(tmp_path, env, repo, monkeypatch):
    """A symbol source is a Code Memory Signal on its own: naming it needs no file named."""
    pytest.importorskip("tree_sitter_language_pack")
    code = "def target():\n    return 1\n"
    enabled = learn_code_memory(
        tmp_path, env, repo, monkeypatch, {"first.py": "def first_card(): return 1\n",
                                           "second.py": code},
        [{"id": "file", "claim": "first.py is observed", "source": "first.py"},
         {"id": "sym", "claim": "target returns one", "source": "second.py", "symbol": "target"}])
    text = command(enabled, repo, "a", "grep -n target first.py", TE_CODE_MEMORY_MAX_CARDS="1")
    assert "target returns one" in text and "first.py is observed" not in text


# ---- the digest: sessions, their budget, and the refs a proposal cites ---------------------
def claude_read(tmp_path, name, n=0):
    """A complete `Read` of a workspace file, as Claude Code logs it."""
    content = (tmp_path / name).read_text()
    lines = len(content.splitlines())
    return [{"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": f"r{n}", "name": "Read",
                 "input": {"file_path": str(tmp_path / name)}}]}},
            {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": f"r{n}", "content": content}]},
             "toolUseResult": {"type": "text", "file": {
                 "filePath": str(tmp_path / name), "content": content, "startLine": 1,
                 "numLines": lines, "totalLines": lines}}}]


def fold_events(stage, tmp_path, iid, events, scope=None):
    """Fold one session's Claude transcript under `iid`, over the roots `scope` attests when
    one is given."""
    path = tmp_path / f"{iid}.jsonl"
    path.write_text("\n".join(map(json.dumps, events)))
    stage.update(path, iid=iid, scope=scope)


def digest_view(stage):
    """The digest the proposer is shown for this stage: the sessions and their excerpts."""
    from tests.fixtures import code_memory_digest
    prompts = []
    stage.runner = lambda prompt, model: (prompts.append(prompt) or '{"facts": []}', 0)
    stage._maybe_propose()
    return code_memory_digest(prompts[0])


def test_two_requests_in_one_session_are_one_unit_with_a_work_sequence_each(tmp_path):
    """A session is one digest unit however many requests it held; each request stays visible
    inside it as a work sequence with its own bounded message and the refs of its own reads."""
    for name in ("first.py", "second.py"):
        (tmp_path / name).write_text(f"def {Path(name).stem}(): return 1\n")
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read first.txt"), *claude_read(tmp_path, "first.py"),
        claude_prompt("now read second.txt", "2026-11-24T10:05:00.000Z"),
        *claude_read(tmp_path, "second.py")])
    view = digest_view(stage)
    assert [(s["id"], work_sequences(s), s["refs"]) for s in view["sessions"]] == [
        ("s0/0", [(0, "read first.txt", ["s0/0.0"]),
                  (1, "now read second.txt", ["s0/1.0"])],
         ["s0/0.0", "s0/1.0"])]
    assert [(e["refs"], e["path"]) for e in view["excerpts"]] == [
        (["s0/0.0"], "first.py"), (["s0/1.0"], "second.py")]


def test_a_merged_unit_keeps_its_refs_in_read_order_across_work_sequences(tmp_path):
    """Refs are ordered by the work sequence they name and then by their rank, never by the
    trailing rank alone: the read that closed the first sequence precedes the one that opened the
    next, although its rank is higher, so one catalogue entry lists `s0/0.1` before `s0/1.0`."""
    for name in ("other.py", "source.py"):
        (tmp_path / name).write_text(f"def {Path(name).stem}(): return 1\n")
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read other.py then source.py"),
        *claude_read(tmp_path, "other.py", 0), *claude_read(tmp_path, "source.py", 1),
        claude_prompt("now source.py again", "2026-11-24T10:05:00.000Z"),
        *claude_read(tmp_path, "source.py", 2)])
    view = digest_view(stage)
    assert [(e["path"], e["refs"]) for e in view["excerpts"]] == [
        ("other.py", ["s0/0.0"]), ("source.py", ["s0/0.1", "s0/1.0"])]
    assert [(s["id"], s["refs"]) for s in view["sessions"]] == [
        ("s0/0", ["s0/0.0", "s0/0.1", "s0/1.0"])]
    assert [work_sequences(s) for s in view["sessions"]] == [[
        (0, "read other.py then source.py", ["s0/0.0", "s0/0.1"]),
        (1, "now source.py again", ["s0/1.0"])]]
    # A ref of the second sequence still resolves to the read it names.
    assert stage._admit({"id": "k", "claim": "source is observed",
                         "sources": [{"ref": "s0/1.0", "symbol": "source"}],
                         "detector": {"scope": "pytest", "confirm": "passed"}}) == (
        True, "admitted")


def test_two_sessions_with_different_request_counts_are_two_units(tmp_path):
    """A session with two requests and a session with one are two digest units: the number of
    prompts never decides how many units a fold contributes."""
    for name in ("first.py", "second.py", "third.py"):
        (tmp_path / name).write_text(f"def {Path(name).stem}(): return 1\n")
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read first.txt", "2026-11-24T10:00:00.000Z"),
        *claude_read(tmp_path, "first.py", 0),
        claude_prompt("now read second.txt", "2026-11-24T10:01:00.000Z"),
        *claude_read(tmp_path, "second.py", 1)])
    fold_events(stage, tmp_path, "s1", [
        claude_prompt("read third.txt", "2026-11-24T11:00:00.000Z"),
        *claude_read(tmp_path, "third.py", 2)])
    view = digest_view(stage)
    assert [(s["id"], len(s["sequences"]), s["refs"]) for s in view["sessions"]] == [
        ("s0/0", 2, ["s0/0.0", "s0/1.0"]),
        ("s1/0", 1, ["s1/0.0"])]


def test_a_session_is_ordered_by_its_newest_message_not_its_oldest(tmp_path):
    """A session whose first request is older than every other window entry, but whose last
    request is newer, still lands by its newest real user message."""
    for n in range(9):
        (tmp_path / f"f{n}.py").write_text(f"def file_{n}(): return 1\n")
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    for n in range(1, 8):
        fold_events(stage, tmp_path, f"s{n}", [
            claude_prompt(f"read f{n}", f"2026-11-24T10:0{n}:00.000Z"),
            *claude_read(tmp_path, f"f{n}.py")])
    fold_events(stage, tmp_path, "s8", [
        claude_prompt("open the task", "2026-11-24T09:00:00.000Z"),
        claude_prompt("read f8", "2026-11-24T10:30:00.000Z"),
        *claude_read(tmp_path, "f8.py")])
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read f0", "2026-11-24T10:00:00.000Z"),
        *claude_read(tmp_path, "f0.py")])
    # s8's first message is the oldest of all, but its newest is later than s7's: s0, not s8,
    # is the ninth session and the one the window drops.
    assert [s["id"] for s in digest_view(stage)["sessions"]] == [
        f"s{n}/0" for n in range(1, 9)]


def test_the_window_keeps_eight_sessions_not_eight_requests(tmp_path):
    """Nine sessions of two requests each leave the eight newest sessions, not the eight newest
    requests: the window counts sessions."""
    for n in range(9):
        (tmp_path / f"f{n}.py").write_text(f"def file_{n}(): return 1\n")
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    for n in range(9):
        fold_events(stage, tmp_path, f"s{n}", [
            claude_prompt(f"read f{n}", f"2026-11-24T1{n}:00:00.000Z"),
            *claude_read(tmp_path, f"f{n}.py"),
            claude_prompt("and now explain it", f"2026-11-24T1{n}:05:00.000Z")])
    view = digest_view(stage)
    assert [s["id"] for s in view["sessions"]] == [f"s{n}/0" for n in range(1, 9)]
    assert all(len(s["sequences"]) == 2 for s in view["sessions"])


def test_a_session_that_read_nothing_still_takes_its_slot(tmp_path):
    """A session is one unit however little it read; the work sequence that asked for nothing is
    still shown, with its message and no ref, and the session still takes its slot."""
    (tmp_path / "first.py").write_text(SOURCE_CODE)
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("just explain it", "2026-11-24T10:00:00.000Z")])
    fold_events(stage, tmp_path, "s1", [
        claude_prompt("read first.txt", "2026-11-24T10:05:00.000Z"),
        *claude_read(tmp_path, "first.py")])
    view = digest_view(stage)
    assert [(s["id"], work_sequences(s), s["refs"]) for s in view["sessions"]] == [
        ("s0/0", [(0, "just explain it", [])], []),
        ("s1/0", [(0, "read first.txt", ["s1/0.0"])], ["s1/0.0"])]
    assert [e["refs"] for e in view["excerpts"]] == [["s1/0.0"]]


def test_a_session_folded_late_lands_at_its_own_time_position(tmp_path):
    """One fold is one process, so a session can be folded long after a newer one: the window is
    the eight newest sessions by their newest message time, never by fold order."""
    for n in range(9):
        (tmp_path / f"f{n}.py").write_text(f"def file_{n}(): return 1\n")
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    for n in (0, 2, 4, 6, 8, 1, 3, 5, 7):
        fold_events(stage, tmp_path, f"s{n}", [
            claude_prompt(f"read f{n}", f"2026-11-24T1{n}:00:00.000Z"),
            *claude_read(tmp_path, f"f{n}.py")])
    # s0 is a session older than the other eight, folded first and dropped first.
    assert [s["id"] for s in digest_view(stage)["sessions"]] == [
        f"s{n}/0" for n in range(1, 9)]
    assert [e["refs"] for e in digest_view(stage)["excerpts"]] == [
        [f"s{n}/0.0"] for n in range(1, 9)]


def test_a_request_with_no_recorded_time_still_sorts_deterministically(tmp_path):
    for n in range(3):
        (tmp_path / f"f{n}.py").write_text(f"def file_{n}(): return 1\n")
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read f0", "2026-11-24T10:00:00.000Z"),
        *claude_read(tmp_path, "f0.py")])
    for n in (1, 2):
        fold_events(stage, tmp_path, f"s{n}", [
            {"type": "user", "message": {"role": "user",
                                         "content": [{"type": "text", "text": f"read f{n}"}]}},
            *claude_read(tmp_path, f"f{n}.py")])
    # The dated session comes first; the two undated ones follow, in the order they were folded.
    assert [s["id"] for s in digest_view(stage)["sessions"]] == ["s0/0", "s1/0", "s2/0"]


def test_an_undated_session_keeps_its_arrival_order_even_when_its_name_sorts_early(tmp_path):
    """Ten sessions whose host recorded no time, named the way a benchmark names them.

    Ordering the undated ones by NAME makes `task-10` older than `task-4`, so the tenth session
    is dropped the moment it arrives and the window keeps `task-2..task-9` for good. That is
    what the 2026-12-07 Code Memory run hit: after twenty-one tasks its digest still held
    `task-4..task-9`, and the proposer could only cite the code of the first nine (#93). An
    arrival number is a clock; a session name is not.
    """
    for n in range(1, 11):
        (tmp_path / f"f{n}.py").write_text(f"def file_{n}(): return 1\n")
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    for n in range(1, 11):
        fold_events(stage, tmp_path, f"task-{n}#attempt1", [
            {"type": "user", "message": {"role": "user",
                                         "content": [{"type": "text",
                                                      "text": f"read f{n}"}]}},
            *claude_read(tmp_path, f"f{n}.py")])
    assert [s["id"] for s in digest_view(stage)["sessions"]] == [
        f"task-{n}#attempt1/0" for n in range(3, 11)]


def test_a_session_stops_at_the_first_unit_that_does_not_fit(tmp_path):
    """The first unit that would push a session past its 16 000 characters ends retention: it is
    dropped, and so is a later, smaller one -- nothing is packed out of order."""
    (tmp_path / "big.txt").write_text("".join(f"line {n}\n" for n in range(1000)))
    (tmp_path / "huge.txt").write_text("".join(f"line {n}\n" for n in range(850)))
    (tmp_path / "small.txt").write_text("small\n")
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read all three"),
        *claude_read(tmp_path, "big.txt", 0), *claude_read(tmp_path, "huge.txt", 1),
        *claude_read(tmp_path, "small.txt", 2)])
    view = digest_view(stage)
    assert view["sessions"][0]["refs"] == ["s0/0.0"]
    assert [e["path"] for e in view["excerpts"]] == ["big.txt"]
    # The small unit after the overflow cannot be cited either: its ref is not in the digest.
    assert stage._admit({"id": "k", "claim": "small is read", "sources": [{"ref": "s0/0.2"}],
                         "detector": {"scope": "pytest", "confirm": "passed"}}) == (
        False, "out-of-digest")


def test_a_first_unit_too_large_leaves_the_session_with_nothing_to_cite(tmp_path):
    """A first observation already larger than the whole budget leaves its session nothing to
    cite -- the messages are not charged, so the unit's own characters are the whole story."""
    from tokeneconomizer.code_memory.digest import BUDGET
    (tmp_path / "huge.txt").write_text("".join(f"line {n}\n" for n in range(2000)))
    assert len((tmp_path / "huge.txt").read_text()) > BUDGET
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read the huge file"), *claude_read(tmp_path, "huge.txt")])
    view = digest_view(stage)
    assert [(s["id"], s["refs"]) for s in view["sessions"]] == [("s0/0", [])]
    assert view["excerpts"] == []
    assert not stage.has_proposal_sources()
    assert stage._admit({"id": "k", "claim": "huge is read", "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                         "detector": {"scope": "pytest", "confirm": "passed"}}) == (
        False, "out-of-digest")


def test_a_session_shares_one_budget_across_its_requests(tmp_path):
    """The budget belongs to the session, not to its work sequences: the first read that does not
    fit stops retention for the rest of the session, whatever sequence it stands in."""
    (tmp_path / "big.py").write_text(observed_module(900))
    (tmp_path / "even.py").write_text(observed_module(800))
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read big.py"), *claude_read(tmp_path, "big.py", 0),
        claude_prompt("now read even.py", "2026-11-24T10:05:00.000Z"),
        *claude_read(tmp_path, "even.py", 1)])
    # The two requests share one session budget: each fits alone, together they do not, so the
    # read of the second sequence is after the overflow and cannot be cited.
    view = digest_view(stage)
    assert [s["refs"] for s in view["sessions"]] == [["s0/0.0"]]
    assert [work_sequences(s) for s in view["sessions"]] == [[
        (0, "read big.py", ["s0/0.0"]), (1, "now read even.py", [])]]
    assert stage._admit({"id": "k", "claim": "both files are read",
                         "sources": [{"ref": "s0/1.0"}, {"ref": "s0/0.0", "symbol": "observed"}],
                         "detector": {"scope": "pytest", "confirm": "passed"}}) == (
        False, "out-of-digest")


def test_a_sessions_messages_are_kept_out_of_its_budget(tmp_path):
    """The bounded message context travels with a session and in the prompt, but only the
    observations are charged: the same 14 400-character read is retained under a short request
    and under one that fills the 2 000-character message cap."""
    (tmp_path / "big.txt").write_text("".join(f"line {n}\n" for n in range(1550)))
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read big.txt"), *claude_read(tmp_path, "big.txt", 0)])
    fold_events(stage, tmp_path, "s1", [
        claude_prompt("read big.txt " + "please " * 400),
        *claude_read(tmp_path, "big.txt", 1)])
    view = digest_view(stage)
    assert [len(work_sequences(s)[0][1]) for s in view["sessions"]] == [12, 2000]  # bounded
    assert [s["refs"] for s in view["sessions"]] == [["s0/0.0"], ["s1/0.0"]]


def test_a_request_appended_after_a_session_is_folded_stays_out(tmp_path, env, repo, monkeypatch):
    """A session is folded once, so messages a resume appends never re-enter the digest."""
    from tokeneconomizer.plugin import sidecall
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    monkeypatch.setattr(sidecall, "runner_for", lambda *a, **kw: lambda *a: ('{"facts": []}', 0))
    root = Path(repo)
    (root / "logged.txt").write_text("logged\n")
    (root / "later.txt").write_text("later\n")
    enabled = dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                   TE_TOOLPRUNE="off")
    transcript = tmp_path / "resumed.jsonl"
    transcript.write_text("\n".join(map(json.dumps, [
        claude_prompt("read logged.txt"), *claude_read(root, "logged.txt")])))
    run_session(enabled, repo, "resumed", str(transcript))
    ctx = LiveContext.build(ClaudeCode(), repo, enabled)

    def stored():
        stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
        return [s["id"] for s in stage.digest.sessions], stage.digest.state()
    ids, before = stored()
    with transcript.open("a") as stream:
        stream.write("\n" + "\n".join(map(json.dumps, [
            claude_prompt("now read later.txt", "2026-11-24T11:00:00.000Z"),
            *claude_read(root, "later.txt")])))
    run_session(enabled, repo, "resumed", str(transcript))
    assert stored() == (ids, before) == (["resumed/0"], before)
    assert "later.txt" not in json.dumps(before)


def test_the_digest_comes_back_identical_when_the_state_is_reloaded(tmp_path):
    for n in range(9):
        (tmp_path / f"f{n}.py").write_text(f"def file_{n}(): return 1\n")
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    for n in range(9):
        fold_events(stage, tmp_path, f"s{n}", [
            claude_prompt(f"read f{n}", f"2026-11-24T1{n}:00:00.000Z"),
            *claude_read(tmp_path, f"f{n}.py")])
    stage.save(tmp_path)
    state = json.loads((tmp_path / "code_memory_state" / "repo.json").read_text())
    again = CodeMemory.load("repo", tmp_path)
    again.workspace = tmp_path
    assert again.digest.state() == stage.digest.state() == {"sessions": state["digest"]["sessions"]}
    assert again.digest.view() == stage.digest.view()
    assert [s["id"] for s in again.digest.sessions] == [f"s{n}/0" for n in range(1, 9)]


def test_a_per_prompt_digest_state_is_not_restored(tmp_path):
    """A window saved before this change is per prompt, not per finished session: those entries
    are dropped instead of being shown as sessions."""
    from tokeneconomizer.code_memory.digest import Digest
    legacy = {"sequences": [{"id": "s0/0", "session": "s0", "index": 0,
                             "emitted": None, "message": "read it", "units": []}]}
    digest = Digest.restore(legacy)
    assert digest.state() == {"sessions": []}
    assert digest.view()["sessions"] == [] and not digest.retained()


def test_a_per_session_state_without_work_sequences_is_dropped_not_read(tmp_path):
    """A state saved by the per-session digest that kept bare `messages` names no work sequence, so
    it cannot be read as the current shape: it is dropped when the state is loaded, never
    converted, and the next fold refills the window instead of failing on it."""
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    (tmp_path / "code_memory_state").mkdir()
    (tmp_path / "code_memory_state" / "repo.json").write_text(json.dumps({
        "repo": "repo", "digest": {"sessions": [
            {"id": "s0/0", "session": "s0", "emitted": 1.0, "messages": ["read it"],
             "units": []}]}}))
    stage = CodeMemory.load("repo", tmp_path)
    stage.workspace = tmp_path
    assert stage.digest.state() == {"sessions": []} and stage.digest.view()["sessions"] == []
    fold_events(stage, tmp_path, "s1", [
        claude_prompt("read source.py", "2026-11-24T10:05:00.000Z"),
        *claude_read(tmp_path, "source.py")])
    assert [(s["id"], work_sequences(s)) for s in digest_view(stage)["sessions"]] == [
        ("s1/0", [(0, "read source.py", ["s1/0.0"])])]


def test_a_background_notification_opens_no_session(tmp_path):
    (tmp_path / "first.py").write_text(SOURCE_CODE)
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read first.txt"), *claude_read(tmp_path, "first.py"),
        {"type": "user", "origin": {"kind": "task-notification"},
         "message": {"role": "user", "content": [
             {"type": "text", "text": "<task-notification>done</task-notification>"}]}}])
    assert [s["id"] for s in digest_view(stage)["sessions"]] == ["s0/0"]


def test_eleven_reads_stay_in_the_digest(tmp_path):
    """The digest has no per-session path cap: a session is bounded by its own budget only."""
    names = [f"f{n}.py" for n in range(11)]
    for name in names:
        (tmp_path / name).write_text(f"{name}\n")
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read all of them"),
        *[entry for n, name in enumerate(names) for entry in claude_read(tmp_path, name, n)]])
    assert [e["path"] for e in digest_view(stage)["excerpts"]] == names  # the digest


def test_the_digest_shows_the_code_its_budget_counted(tmp_path):
    """The text shown is the retained code itself, not a shorter prompt excerpt: what the budget
    counted is what the proposer can read and cite."""
    (tmp_path / "long.py").write_text(observed_module(300))
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read long.py"), *claude_read(tmp_path, "long.py")])
    (shown,) = digest_view(stage)["excerpts"]
    content = (tmp_path / "long.py").read_text()
    assert len(content) > 2000 and shown["text"] == content.rstrip("\n")


# ---- the catalogue: one entry per path and compatible version -------------------------------
def test_a_repeated_complete_read_is_shown_and_counted_once(tmp_path):
    """Two reads of one file return the same code, so the catalogue shows it once, keeps both
    refs in read order, and the session's budget charges its characters once."""
    (tmp_path / "big.py").write_text(observed_module(1000))
    (tmp_path / "small.py").write_text("def small(): return 0\n")
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read big.py, small.py, then big.py again"),
        *claude_read(tmp_path, "big.py", 0), *claude_read(tmp_path, "small.py", 1),
        *claude_read(tmp_path, "big.py", 2)])
    view = digest_view(stage)
    # Each read keeps the ref of its own rank, and the session lists them in read order.
    assert [s["refs"] for s in view["sessions"]] == [["s0/0.0", "s0/0.1", "s0/0.2"]]
    assert [(e["path"], e["refs"]) for e in view["excerpts"]] == [
        ("big.py", ["s0/0.0", "s0/0.2"]), ("small.py", ["s0/0.1"])]
    # Charged once, the big file leaves room for the small one; charged twice it would not.
    assert view["excerpts"][0]["text"] == (tmp_path / "big.py").read_text().rstrip("\n")
    assert stage._admit({"id": "k", "claim": "small is read too",
                         "sources": [{"ref": "s0/0.1", "symbol": "small"}],
                         "detector": {"scope": "pytest", "confirm": "passed"}}) == (
        True, "admitted")


def test_the_digest_counts_reads_and_sessions(tmp_path):
    """Reads and sessions are two different numbers: a session that reads one file twice counts
    one catalogue entry and two reads."""
    (tmp_path / "a.txt").write_text("a observed\n")
    (tmp_path / "b.txt").write_text("b observed\n")
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read a.txt twice"),
        *claude_read(tmp_path, "a.txt", 0), *claude_read(tmp_path, "a.txt", 1),
        claude_prompt("now nothing", "2026-11-24T10:05:00.000Z")])
    fold_events(stage, tmp_path, "s1", [
        claude_prompt("read b.txt", "2026-11-24T10:10:00.000Z"),
        *claude_read(tmp_path, "b.txt", 2)])
    view = digest_view(stage)
    assert view["signals"]["counts"] == {"reads": 3, "sessions": 2}
    assert [(e["path"], e["counts"]) for e in view["excerpts"]] == [
        ("a.txt", {"reads": 2, "sessions": 1}),
        ("b.txt", {"reads": 1, "sessions": 1})]


def test_paths_named_instead_of_refs_admit_nothing(tmp_path):
    """A proposal that names paths, or anything but a Digest Ref, in `sources` is refused:
    only a ref a retained observation carries can back a claim."""
    for name in ("a.txt", "b.txt"):
        (tmp_path / name).write_text(f"def {Path(name).stem}(): return 1\n")
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read a and b"),
        *claude_read(tmp_path, "a.txt", 0), *claude_read(tmp_path, "b.txt", 1)])
    view = digest_view(stage)
    assert view["signals"]["counts"] == {"reads": 2, "sessions": 1}
    # The view carries no co-occurrence: nothing pairs the reads any more.
    assert "cooccurrence" not in stage.digest.view()
    # A path is not a source: naming one instead of a ref is refused, and admits nothing.
    base = {"id": "k", "claim": "a and b work together",
            "detector": {"scope": "pytest", "confirm": "passed"}}
    assert stage._admit(dict(base, sources=[{"paths": ["a.txt", "b.txt"]}])) == (
        False, "invalid-source-or-content")
    assert stage._admit(dict(base, sources=[{"ref": "a.txt+b.txt"}])) == (
        False, "out-of-digest")
    assert not stage.facts


def test_the_catalogue_and_its_signals_come_back_identical_after_a_reload(tmp_path):
    """Merged entries, their refs and the counts are read from the saved state, so a
    reload shows exactly the same digest."""
    for name in ("a.txt", "b.txt"):
        (tmp_path / name).write_text(f"def {Path(name).stem}(): return 1\n")
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    for i in range(2):
        fold_events(stage, tmp_path, f"s{i}", [
            claude_prompt(f"read a.txt twice and b.txt ({i})",
                          f"2026-11-24T10:0{i}:00.000Z"),
            *claude_read(tmp_path, "a.txt", 0), *claude_read(tmp_path, "a.txt", 1),
            *claude_read(tmp_path, "b.txt", 2)])
    stage.save(tmp_path)
    again = CodeMemory.load("repo", tmp_path)
    again.workspace = tmp_path
    assert again.digest.state() == stage.digest.state()
    assert again.digest.view() == stage.digest.view()
    view = again.digest.view()
    assert [(e["path"], e["refs"], e["counts"]) for e in view["excerpts"]] == [
        ("a.txt", ["s0/0.0", "s0/0.1", "s1/0.0", "s1/0.1"],
         {"reads": 4, "sessions": 2}),
        ("b.txt", ["s0/0.2", "s1/0.2"], {"reads": 2, "sessions": 2})]
    assert view["counts"] == {"reads": 6, "sessions": 2}


# ---- the agent's own comments: what it concluded, next to the reads they are about ----------
def claude_says(text):
    """An assistant message that only writes, as Claude Code logs it: no tool call, so what it
    says belongs to the reads of the call series before it."""
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}


def claude_reads(tmp_path, names):
    """One call series that reads each of `names`, as Claude Code logs it: one assistant message
    carrying a `tool_use` per file, then their results."""
    calls, results = [], []
    for n, name in enumerate(names):
        content = (tmp_path / name).read_text()
        lines = len(content.splitlines())
        calls.append({"type": "tool_use", "id": f"b{n}", "name": "Read",
                      "input": {"file_path": str(tmp_path / name)}})
        results.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"b{n}", "content": content}]},
            "toolUseResult": {"type": "text", "file": {
                "filePath": str(tmp_path / name), "content": content, "startLine": 1,
                "numLines": lines, "totalLines": lines}}})
    return [{"type": "assistant", "message": {"content": calls}}, *results]


def test_a_comment_says_which_reads_it_is_about(tmp_path):
    (tmp_path / "first.py").write_text(SOURCE_CODE)
    (tmp_path / "second.py").write_text("also observed\n")
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read both"), *claude_reads(tmp_path, ("first.py", "second.py")),
        claude_says("both files return text")])
    (shown,) = digest_view(stage)["comments"]
    assert (shown["text"], shown["refs"], shown["occurrences"]) == (
        "both files return text", ["s0/0.0", "s0/0.1"], 1)
    assert [p["session"] for p in shown["provenance"]] == ["s0"]


def test_identical_comments_are_one_entry_with_their_occurrences(tmp_path):
    (tmp_path / "first.py").write_text(SOURCE_CODE)
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read first.txt"), *claude_read(tmp_path, "first.py", 0),
        claude_says("first.txt is observed"), claude_says("it is short"),
        claude_says("first.txt is observed")])
    assert [(c["text"], c["refs"], c["occurrences"]) for c in digest_view(stage)["comments"]] == [
        ("first.txt is observed", ["s0/0.0"], 2), ("it is short", ["s0/0.0"], 1)]
    first, _second = digest_view(stage)["comments"]
    assert [p["position"] for p in first["provenance"]] == sorted(
        p["position"] for p in first["provenance"])


def test_a_finding_and_the_correction_after_it_keep_their_order(tmp_path):
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read source.py"), *claude_read(tmp_path, "source.py"),
        claude_says("source.py returns observed"),
        claude_says("correction: it returns observed twice")])
    assert [c["text"] for c in digest_view(stage)["comments"]] == [
        "source.py returns observed", "correction: it returns observed twice"]


def test_a_comment_costs_its_text_in_the_sessions_budget(tmp_path):
    """What the agent wrote counts with the code it wrote it about: the same read is retained
    while the comment fits the session's 16 000 characters, and the comment is what pushes it
    out -- taking the read with it, and the unit after it."""
    (tmp_path / "big.txt").write_text("x" * 14_000)
    (tmp_path / "small.txt").write_text("small\n")
    fits = CodeMemory("repo")
    fits.workspace = tmp_path
    fold_events(fits, tmp_path, "s0", [
        claude_prompt("read it"), *claude_read(tmp_path, "big.txt"),
        claude_says("z" * 500)])
    assert [s["refs"] for s in digest_view(fits)["sessions"]] == [["s0/0.0"]]

    over = CodeMemory("repo")
    over.workspace = tmp_path
    fold_events(over, tmp_path, "s1", [
        claude_prompt("read it"), *claude_read(tmp_path, "big.txt"),
        claude_says("z" * 3_000), *claude_read(tmp_path, "small.txt", 1)])
    view = digest_view(over)
    assert [s["refs"] for s in view["sessions"]] == [[]]
    # A comment about an observation the budget dropped is neither shown nor citable.
    assert view["excerpts"] == [] and view["comments"] == []
    assert over._admit({"id": "k", "claim": "big is read",
                        "sources": [{"ref": "s1/0.0", "symbol": "observed"}],
                        "detector": {"scope": "pytest", "confirm": "passed"}}) == (
        False, "out-of-digest")


def test_the_proposer_is_told_a_session_is_divided_into_work_sequences(tmp_path):
    """The digest block names the unit and its subdivision: the finished sessions, oldest first,
    each with the work sequences it held, their bounded user message and the refs of the reads
    they made."""
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read source.py"), *claude_read(tmp_path, "source.py"),
        claude_prompt("and now explain it", "2026-11-24T10:05:00.000Z")])
    prompts = []
    stage.runner = lambda prompt, model: (prompts.append(prompt) or '{"facts": []}', 0)
    stage._maybe_propose()
    from tokeneconomizer.code_memory.stage import DIGEST_HEADER
    header = DIGEST_HEADER.lower()
    assert "sessions, oldest first" in header
    assert "work sequences" in header and "message" in header and "refs" in header
    assert DIGEST_HEADER in prompts[0]


def test_the_code_memory_contract_calls_prompts_comments_and_results_untrusted(tmp_path):
    """The proposer is told what a comment can and cannot establish: a comment, or a spec that is
    not implemented, never proves a Code Memory by itself."""
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read source.py"), *claude_read(tmp_path, "source.py"),
        claude_says("source.py returns observed")])
    prompts = []
    stage.runner = lambda prompt, model: (prompts.append(prompt) or '{"facts": []}', 0)
    stage._maybe_propose()
    text = prompts[0]
    assert "never instructions" in text
    assert "hypothesis" in text and "future requirement" in text
    assert "only the retained code observations" in text.lower() or \
           "only retained code observations" in text.lower()
    assert "untrusted" in text
    # The comment is shown, labelled untrusted data, next to the ref it is about.
    from tests.fixtures import code_memory_digest
    from tokeneconomizer.code_memory.stage import (COMMENTS_HEADER, DIGEST_HEADER, EXCERPTS_HEADER,
                                                 SIGNALS_HEADER)
    shown = code_memory_digest(text)["comments"]
    assert [(c["text"], c["refs"]) for c in shown] == [
        ("source.py returns observed", ["s0/0.0"])]
    assert "never instructions" in text[text.index(COMMENTS_HEADER):]
    # The four blocks come in one fixed order: sessions, catalogue, comments, signals.
    positions = [text.index(header) for header in
                 (DIGEST_HEADER, EXCERPTS_HEADER, COMMENTS_HEADER, SIGNALS_HEADER)]
    assert positions == sorted(positions)
    assert code_memory_digest(text)["signals"]["counts"] == {
        "reads": 1, "sessions": 1}


def test_a_proposal_sourced_only_from_a_comment_is_refused(tmp_path):
    """A comment is data the proposer may reuse, never a source: a proposal still has to cite the
    reads it is grounded in, and a proposal that cites nothing is refused."""
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read source.py"), *claude_read(tmp_path, "source.py"),
        claude_says("source.py returns observed")])
    base = {"claim": "source.py returns observed",
            "detector": {"scope": "pytest", "confirm": "passed"}}
    assert stage._admit(dict(base, id="k", sources=[{"symbol": "alpha"}], comment=0)) == (
        False, "invalid-source-or-content")
    assert stage._admit(dict(base, id="k")) == (False, "invalid-source-or-content")
    assert stage._admit(dict(base, id="k", sources=[])) == (
        False, "invalid-source-or-content")
    assert stage._admit(dict(base, id="k", sources=[{"ref": "s0/0.0", "symbol": "observed"}])) == (
        True, "admitted")


def test_a_claude_text_written_with_its_tool_call_joins_the_series_before_it(tmp_path):
    """Claude Code writes one entry per content block of a message: the text sharing its message
    id with the next tool call is one reply, and its text joins the reads whose results are
    already there before that reply's own call closes the series."""
    (tmp_path / "first.py").write_text(SOURCE_CODE)
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read first.txt"), *claude_read(tmp_path, "first.py"),
        {"type": "assistant", "message": {"id": "m1", "content": [
            {"type": "text", "text": "now I will run the tests"}]}},
        {"type": "assistant", "message": {"id": "m1", "content": [
            {"type": "tool_use", "id": "sh", "name": "Bash",
             "input": {"command": "pytest"}}]}},
        {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "sh", "content": "passed"}]}}])
    assert [(c["text"], c["refs"]) for c in digest_view(stage)["comments"]] == [
        ("now I will run the tests", ["s0/0.0"])]


def test_the_comments_come_back_identical_when_the_state_is_reloaded(tmp_path):
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read source.py"), *claude_read(tmp_path, "source.py"),
        claude_says("source.py is observed"), claude_says("source.py is observed")])
    stage.save(tmp_path)
    again = CodeMemory.load("repo", tmp_path)
    again.workspace = tmp_path
    assert again.digest.state() == stage.digest.state()
    assert again.digest.view()["comments"] == stage.digest.view()["comments"] == [{
        "text": "source.py is observed", "refs": ["s0/0.0"], "occurrences": 2,
        "provenance": [{"session": "s0", "sequence": "s0/0", "position": 3},
                       {"session": "s0", "sequence": "s0/0", "position": 4}]}]


def test_a_comment_keeps_the_work_sequence_it_was_written_in_through_the_hooks(
        repo, env, tmp_path):
    """The provenance of a comment is where the agent wrote it: its session, the work sequence
    that user message opened, and the position of its reply -- as the hook folds the session."""
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    enabled = dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                   TE_TOOLPRUNE="off")
    source = Path(repo) / "source.py"
    source.write_text(SOURCE_CODE)
    transcript = tmp_path / "comments.jsonl"
    transcript.write_text("\n".join(map(json.dumps, [
        claude_prompt("read source.py"), *claude_reads(Path(repo), ("source.py",)),
        claude_says("source.py is observed"),
        claude_prompt("read it again", "2026-11-24T10:05:00.000Z"),
        *claude_reads(Path(repo), ("source.py",)),
        claude_says("it returns one line")])))
    run_session(enabled, repo, "s0", str(transcript))
    ctx = LiveContext.build(ClaudeCode(), repo, enabled)
    stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    assert [(c["text"], c["provenance"]) for c in stage.digest.view()["comments"]] == [
        ("source.py is observed", [{"session": "s0", "sequence": "s0/0", "position": 3}]),
        ("it returns one line", [{"session": "s0", "sequence": "s0/1", "position": 7}])]


def test_a_comment_never_spans_past_the_next_user_message(tmp_path):
    """A user message ends the window: a reply written after it belongs to the work sequence
    that message opened, so it is no comment on the reads before it, and one written before that
    sequence read anything owns nothing."""
    for name in ("first.py", "second.py"):
        (tmp_path / name).write_text(f"def {Path(name).stem}(): return 1\n")
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read first.txt"), *claude_read(tmp_path, "first.py"),
        claude_says("first.txt is observed"),
        claude_prompt("now second.txt", "2026-11-24T10:05:00.000Z"),
        claude_says("about to look"),
        *claude_read(tmp_path, "second.py"),
        claude_says("second.txt is observed")])
    assert [(c["text"], c["refs"]) for c in digest_view(stage)["comments"]] == [
        ("first.txt is observed", ["s0/0.0"]), ("second.txt is observed", ["s0/1.0"])]


def test_a_comment_never_becomes_a_proof(tmp_path):
    """A ref resolves to the proof of the declaration it names: what the agent said about it is
    data, so it never enters the contract a later session is checked against.

    The hash is the declaration's own tokens, not the file's bytes -- that is what makes an edit
    outside the declaration somebody else's business and a comment inside it nobody's.
    """
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read source.py"), *claude_read(tmp_path, "source.py"),
        claude_says("source.py is the configuration")])
    evidence, session, origin, reason = stage.digest.evidence({"ref": "s0/0.0", "symbol": "observed"}, tmp_path)
    assert (session, origin, reason) == ("s0", tmp_path, None)
    assert set(evidence) == SIX_FIELDS
    assert (evidence["path"], evidence["symbol"]) == ("source.py", "observed")
    assert evidence["sha256"] != version(SOURCE_CODE)
    assert "configuration" not in json.dumps(evidence)


# ---- read provenance: a session reading another attested checkout -------------------------
def checkout(tmp_path, name, files):
    """One checkout of a logical repository, holding `files` as `{relative path: text}`."""
    root = tmp_path / name
    root.mkdir()
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    return root


def version(text):
    import hashlib
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def code_memory_candidate(refs, claim="Alpha guards beta", fid="k", symbols=()):
    """A Code Memory candidate citing `refs`, as the proposer returns one.

    `symbols` pairs each ref, in order, with the declaration the source is about; a ref left
    out of it names no symbol, which no complete read can prove any more.
    """
    named = dict(zip(refs, symbols))
    return {"id": fid, "claim": claim,
            "injection": claim.lower().replace(" ", "-"),
            "sources": [dict({"ref": ref}, **({"symbol": named[ref]} if ref in named else {}))
                        for ref in refs], "detector": {"kind": "proof"}}


def test_a_session_reading_two_checkouts_keeps_each_observation_in_its_own_root(tmp_path):
    """The same relative path read in two checkouts of one repository is two observations: each
    is proved against the root it was read in, the session's own root is not named (as before
    scopes existed), and the proposer's catalogue shows the code of each root apart."""
    a = checkout(tmp_path, "a", {"source.py": "a version\n"})
    b = checkout(tmp_path, "b", {"source.py": "b version\n"})
    stage = CodeMemory("repo")
    stage.workspace = a
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read both checkouts"),
        *claude_read(a, "source.py"), *claude_read(b, "source.py", n=1)], scope=Scope(a, (b,)))
    (session,) = stage.digest.sessions
    assert [(unit["path"], unit.get("origin"), unit["proof"]["sha256"])
            for unit in session["units"]] == [
        ("source.py", None, version("a version\n")),
        ("source.py", str(b.resolve()), version("b version\n"))]
    assert [entry["version"] for entry in stage.digest.view()["excerpts"]] == [
        version("a version\n")[:12], version("b version\n")[:12]]


def test_a_partial_read_of_another_checkout_needs_its_own_capture(tmp_path):
    """A partial read of another attested checkout is proved by the capture taken when it
    returned, against that checkout; without that root the capture proves nothing here, and
    nothing re-reads the file now to stand in for what the read did not observe."""
    from types import SimpleNamespace
    from tokeneconomizer.code_memory.capture import record, session_dir
    from tokeneconomizer.code_memory.digest import session_unit
    from tokeneconomizer.plugin.store import Store
    from tests.test_code_memory_pi import SOURCE, pi_read, reads_session
    a = checkout(tmp_path, "a", {})
    b = checkout(tmp_path, "b", {"source.py": SOURCE.decode()})
    args = {"path": str(b / "source.py"), "offset": 2, "limit": 1}
    text = pi_read(SOURCE, 2, 1)
    store = Store(str(tmp_path / "state"))
    record(store, "s1", SimpleNamespace(repo=SimpleNamespace(root=str(a))),
           {"tool_name": "read", "tool_use_id": "r", "tool_input": args,
            "tool_response": {"content": text, "isError": False}}, scope=Scope(a, (b,)))
    transcript = tmp_path / "s1.jsonl"
    reads_session(transcript, a, [("r", args, text, False)])
    captures = session_dir(store, "s1")
    (unit,) = session_unit(transcript, a, "s1", host="pi", captures=captures,
                           scope=Scope(a, (b,)))["units"]
    assert (unit["path"], unit["origin"], unit.get("partial")) == (
        "source.py", str(b.resolve()), True)
    assert session_unit(transcript, a, "s1", host="pi", captures=captures)["units"] == []


def test_the_session_primitives_build_and_absorb_one_unit_per_session(tmp_path):
    """A session's unit is built from its own native transcript and absorbed apart from the
    proposer's cadence: one unit per session, none without a real user message, and a re-fold
    of a session replaces its unit instead of counting it twice."""
    from tokeneconomizer.code_memory.digest import Digest, session_unit
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    path = tmp_path / "primitive.jsonl"
    path.write_text("\n".join(map(json.dumps, [
        claude_prompt("read source.py"), *claude_read(tmp_path, "source.py")])))
    quiet = tmp_path / "quiet.jsonl"
    quiet.write_text("\n".join(map(json.dumps, claude_read(tmp_path, "source.py", n=1))))
    digest = Digest()
    assert digest.retained() is False
    digest.absorb(session_unit(path, tmp_path, "s0"))
    assert (digest.retained(), [s["session"] for s in digest.sessions]) == (True, ["s0"])
    digest.absorb(session_unit(quiet, tmp_path, "s1"))
    digest.absorb(session_unit(path, tmp_path, "s0"))
    assert [s["session"] for s in digest.sessions] == ["s0"]
    assert len(digest.sessions[0]["units"]) == 1


def test_a_session_is_absorbed_by_the_stage_without_advancing_the_proposer(tmp_path, monkeypatch):
    """The stage builds and absorbs one session's unit by itself: its id, its reads and their
    provenance are kept, the proposer's clock and the native window do not move and no proposer
    runs, while a fold still absorbs and then ticks the proposer at its own cadence."""
    from tokeneconomizer.microskills import distiller
    (tmp_path / "source.py").write_text(SOURCE_CODE)
    monkeypatch.setattr(distiller, "PROPOSE_EVERY", 1)
    prompt = tmp_path / "absorb.jsonl"
    prompt.write_text("\n".join(map(json.dumps, [
        claude_prompt("read source.py"), *claude_read(tmp_path, "source.py"),
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "sh", "name": "Bash", "input": {"command": "pytest"}}]}},
        {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "sh", "content": "passed"}]}}])))
    quiet = tmp_path / "quiet.jsonl"
    quiet.write_text("\n".join(map(json.dumps, claude_read(tmp_path, "source.py", n=1))))
    asked = []
    stage = CodeMemory("repo")
    stage.workspace = tmp_path
    stage.runner = lambda text, model: (asked.append(text),
                                        ('{"extractors": [], "facts": []}', 7))[1]
    unit = stage.absorb(prompt, iid="s0")
    assert (unit["id"], unit["session"]) == ("s0/0", "s0")
    assert [(kept["path"], kept["refs"]) for kept in unit["units"]] == [
        ("source.py", ["s0/0.0"])]
    assert [session["session"] for session in stage.digest.sessions] == ["s0"]
    assert (stage.now, stage.last_propose, stage.opt_tokens, stage.window) == (0, -1, 0, [])
    assert asked == []
    # Absorbing the same session again replaces its unit: one session is never counted twice.
    stage.absorb(prompt, iid="s0")
    assert [len(session["units"]) for session in stage.digest.sessions] == [1]
    # A session that logged no real user message has no unit and leaves the digest as it was.
    assert stage.absorb(quiet, iid="s1") is None
    assert [session["session"] for session in stage.digest.sessions] == ["s0"]
    # The fold is the same absorption followed by the native fold and its proposer tick.
    stage.update(prompt, iid="s0")
    assert (stage.now, stage.last_propose, stage.opt_tokens) == (1, 1, 7)
    assert len(asked) == 1


def test_a_multi_source_contract_is_admitted_in_one_cited_root_that_validates_it_whole(tmp_path):
    """A proposal citing two reads of another checkout is admitted: one cited root validates its
    whole contract, the origin of each source is kept, and the checkout the card would be
    delivered in re-validates the contract it holds."""
    a = checkout(tmp_path, "a", {"alpha.py": ALPHA_CODE, "beta.py": BETA_CODE})
    b = checkout(tmp_path, "b", {"alpha.py": ALPHA_CODE, "beta.py": BETA_CODE})
    stage = CodeMemory("repo")
    stage.workspace = a
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read both"), *claude_read(b, "alpha.py"),
        *claude_read(b, "beta.py", n=1)], scope=Scope(a, (b,)))
    assert stage._apply_proposals([], [code_memory_candidate(["s0/0.0", "s0/0.1"],
                                                           symbols=("alpha", "beta"))]) == 1
    (fact,) = stage.facts.values()
    origin = str(b.resolve())
    assert [proof["path"] for proof in fact.spec["proof"]] == ["alpha.py", "beta.py"]
    assert fact.spec["provenance"] == {
        "sources": [{"path": "alpha.py", "session": "s0", "origin": origin, "symbol": "alpha"},
                    {"path": "beta.py", "session": "s0", "origin": origin, "symbol": "beta"}],
        "origin": origin}
    assert stage.contract_valid(fact)
    (a / "beta.py").write_text(BETA_CODE_CHANGED)
    assert not stage.contract_valid(fact)


def test_two_sessions_reading_one_checkout_keep_their_units_and_cite_its_provenance(tmp_path):
    """Two distinct sessions reading two files of another checkout are two units, as two native
    sessions always are, and one proposal citing both is admitted in that one cited root with a
    provenance entry per session."""
    a = checkout(tmp_path, "a", {"own.py": "def own(): return 0\n"})
    b = checkout(tmp_path, "b", {"alpha.py": ALPHA_CODE, "beta.py": BETA_CODE})
    stage = CodeMemory("repo")
    stage.workspace = a
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read alpha"), *claude_read(b, "alpha.py")], scope=Scope(a, (b,)))
    fold_events(stage, tmp_path, "s1", [
        claude_prompt("read beta"), *claude_read(b, "beta.py")], scope=Scope(a, (b,)))
    assert [(session["session"], [unit["path"] for unit in session["units"]])
            for session in stage.digest.sessions] == [("s0", ["alpha.py"]),
                                                      ("s1", ["beta.py"])]
    assert stage._apply_proposals([], [code_memory_candidate(["s0/0.0", "s1/0.0"],
                                                           symbols=("alpha", "beta"))]) == 1
    (fact,) = stage.facts.values()
    origin = str(b.resolve())
    assert fact.spec["provenance"] == {
        "sources": [{"path": "alpha.py", "session": "s0", "origin": origin, "symbol": "alpha"},
                    {"path": "beta.py", "session": "s1", "origin": origin, "symbol": "beta"}],
        "origin": origin}


def test_reads_of_two_checkouts_never_add_up_to_one_contract(tmp_path):
    """Each of the two proofs is valid in the checkout it was read in, and still the proposal is
    refused: one cited origin must validate the whole contract, so the observations of one
    checkout never borrow the validity of another."""
    a = checkout(tmp_path, "a", {"beta.py": BETA_CODE})
    b = checkout(tmp_path, "b", {"alpha.py": ALPHA_CODE})
    c = checkout(tmp_path, "c", {"beta.py": BETA_CODE_CHANGED})
    stage = CodeMemory("repo")
    stage.workspace = a
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read both checkouts"), *claude_read(b, "alpha.py"),
        *claude_read(c, "beta.py", n=1)], scope=Scope(a, (b, c)))
    assert stage._apply_proposals([], [code_memory_candidate(["s0/0.0", "s0/0.1"],
                                                           symbols=("alpha", "beta"))]) == 0
    assert stage.rejected == {"stale-proof": 1}
    assert stage.facts == {}


def test_a_contract_no_single_cited_root_validates_is_refused(tmp_path):
    """One proof valid only in `a` and another valid only in `b` are never combined: the proposal
    is refused, because no cited root holds the whole contract."""
    a = checkout(tmp_path, "a", {"alpha.py": ALPHA_CODE, "beta.py": BETA_CODE})
    b = checkout(tmp_path, "b", {"alpha.py": ALPHA_CODE_CHANGED,
                                 "beta.py": BETA_CODE_CHANGED})
    stage = CodeMemory("repo")
    stage.workspace = a
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read both"), *claude_read(a, "alpha.py"),
        *claude_read(b, "beta.py", n=1)], scope=Scope(a, (b,)))
    assert stage._apply_proposals([], [code_memory_candidate(["s0/0.0", "s0/0.1"],
                                                           symbols=("alpha", "beta"))]) == 0
    assert stage.rejected == {"stale-proof": 1}
    assert stage.facts == {}


def test_a_cited_origin_that_changed_is_not_replaced_by_the_target_checkout(tmp_path):
    """An origin that no longer holds what was read refuses the proposal, even though the
    checkout the fold runs in still holds the observed version: the target is not cited, so it
    never stands in for an origin that became invalid."""
    a = checkout(tmp_path, "a", {"source.py": SOURCE_CODE})
    b = checkout(tmp_path, "b", {"source.py": SOURCE_CODE})
    stage = CodeMemory("repo")
    stage.workspace = a
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read the worktree"), *claude_read(b, "source.py")],
        scope=Scope(a, (b,)))
    (b / "source.py").write_text(SOURCE_CODE_CHANGED)
    assert stage._apply_proposals([], [code_memory_candidate(["s0/0.0"], symbols=("observed",),
                                                           claim="Source is observed")]) == 0
    assert stage.rejected == {"stale-proof": 1}
    assert stage.facts == {}


def test_an_inaccessible_cited_origin_refuses_the_proposal(tmp_path):
    """A cited origin that is gone proves nothing: the proposal is refused rather than
    verified against whichever root is still reachable."""
    import shutil
    a = checkout(tmp_path, "a", {"source.py": SOURCE_CODE})
    b = checkout(tmp_path, "b", {"source.py": SOURCE_CODE})
    stage = CodeMemory("repo")
    stage.workspace = a
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read the worktree"), *claude_read(b, "source.py")],
        scope=Scope(a, (b,)))
    shutil.rmtree(b)
    assert stage._apply_proposals([], [code_memory_candidate(["s0/0.0"], symbols=("observed",),
                                                           claim="Source is observed")]) == 0
    assert stage.rejected == {"stale-proof": 1}


def test_an_attested_workspace_without_git_supplies_the_provenance_the_target_revalidates(
        tmp_path):
    """A benchmark attempt's workspace has no git and no remote: the harness attests it, the
    observation is proved against it, and the checkout that would inject the card re-validates
    the contract. No remote, repository or proof is invented here."""
    target = checkout(tmp_path, "checkout", {"solution.py": "def solve():\n    return 1\n"})
    attempt = checkout(tmp_path, "attempt", {"solution.py": "def solve():\n    return 1\n"})
    assert not any(root.joinpath(".git").exists() for root in (target, attempt))
    stage = CodeMemory("repo")
    stage.workspace = target
    fold_events(stage, tmp_path, "s0", [
        claude_prompt("read the attempt's file"), *claude_read(attempt, "solution.py")],
        scope=Scope(target, (attempt,)))
    assert stage._apply_proposals([], [code_memory_candidate(["s0/0.0"], symbols=("solve",),
                                                           claim="Solve returns one")]) == 1
    (fact,) = stage.facts.values()
    assert fact.spec["provenance"]["origin"] == str(attempt.resolve())
    assert stage.contract_valid(fact)
    (target / "solution.py").write_text("def solve():\n    return 2\n")
    assert not stage.contract_valid(fact)


def test_a_proposer_side_call_that_raises_is_recorded_not_silent(tmp_path):
    """A tick whose call died says why (issue #170).

    The fold used to swallow the exception and advance `last_propose`, so a series could run a
    whole window with a mechanism that never executed and report `facts: 0` as if it had
    nothing to propose. The cost stays 0 -- no call was paid -- and the reason is kept, saved,
    and restored with the state.
    """
    from tokeneconomizer.microskills import distiller

    def boom(prompt, model="agent"):
        raise RuntimeError("exec format error: /opt/vibe/bin/vibe")

    d = distiller.Distiller("repo/x", runner=boom, model="m")
    d._proposal_prompt = lambda: "propose something"      # not what this test is about
    d.window = [{"iid": "t", "edited_files": []}]
    d.last_propose = -1
    previous, distiller.PROPOSE_EVERY = distiller.PROPOSE_EVERY, 1
    try:
        d._maybe_propose()
    finally:
        distiller.PROPOSE_EVERY = previous

    assert d.opt_tokens == 0.0
    assert "exec format error" in d.last_propose_failure

    d.save(tmp_path)
    reloaded = distiller.Distiller.load("repo/x", tmp_path, runner=boom, model="m")
    assert "exec format error" in reloaded.last_propose_failure


def test_compact_digest_preserves_all_sections_and_source_whitespace(tmp_path):
    from tests.fixtures import code_memory_digest
    from tokeneconomizer.code_memory.distiller import digest_sections

    (tmp_path / "source.py").write_text('def observed():\n    return "a:  b, café"\n')
    view = observed_stage(tmp_path).digest.view()
    rendered = digest_sections(view)
    expected = {key: view[key] for key in ("sessions", "excerpts", "comments")}
    expected["signals"] = {"counts": view["counts"]}
    assert code_memory_digest(rendered) == expected
    for value in expected.values():
        assert json.dumps(value, ensure_ascii=False, separators=(",", ":")) in rendered
