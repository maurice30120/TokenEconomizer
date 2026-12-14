"""The new stock's own state format: `code_memory_state/`, and what the old one leaves behind.

#193 renames the product and, with it, the files it emits: the state directory, the capture
directory, the ledger's keys and the delivery event type are the new stock's own. Nothing reads,
migrates, converts or deletes what the old name wrote -- the old files keep their names and their
bytes, and a repository that holds only an old stock starts with an EMPTY new one.

What these pin is the behaviour #138 delivered, expressed at the new format: one cycle proposes,
admits, persists, reloads and delivers one entry; a forgotten entry stays forgotten across a
reload; and an old stock alone is not read, delivered from, migrated or removed.
"""
import json
import os
from pathlib import Path

import pytest

from tests.test_live_hooks import call, env, repo, run_session, store_for  # noqa: F401

# A file that declares one symbol: the unit of evidence is a declaration, so a complete read of a
# file that declares nothing could be cited by nothing.
SOURCE_CODE = "def observed(): return 1\n"
CLAIM = "Source is observed"


def claude_prompt(text, stamp="2026-11-24T10:00:00.000Z"):
    """A real user message, as Claude Code writes one."""
    return {"type": "user", "timestamp": stamp,
            "message": {"role": "user", "content": [{"type": "text", "text": text}]}}


def session_reading(path, name, source):
    """A Claude session whose one request reads `source` completely and runs `pytest`; the fold
    of it is the unit `s<i>/0.0` of its first work sequence."""
    content = Path(source).read_text()
    events = [
        claude_prompt("read " + name),
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "r", "name": "Read",
             "input": {"file_path": str(source)}},
            {"type": "tool_use", "id": "sh", "name": "Bash", "input": {"command": "pytest"}}]}},
        {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "r",
             "content": f"     1\u2192{content.splitlines()[0]}"}]},
         "toolUseResult": {"type": "text", "file": {
             "filePath": str(source), "content": content, "startLine": 1,
             "numLines": len(content.splitlines()),
             "totalLines": len(content.splitlines())}}},
        {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "sh", "content": "passed"}]}},
    ]
    path = Path(path)
    path.write_text("\n".join(map(json.dumps, events)))
    return str(path)


def enabled_for(env):
    """Code Memory on, and nothing else, so a cycle shows it alone."""
    return dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                TE_TOOLPRUNE="off")


def context_of(settings, repo_dir):
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    return LiveContext.build(ClaudeCode(), repo_dir, settings)


def stock_file(settings, repo_dir):
    """Where the new stock of this repository is filed: `code_memory_state/<key>.json`."""
    from tokeneconomizer.names import repo_filename
    return os.path.join(context_of(settings, repo_dir).mech_dir, "code_memory_state",
                        repo_filename(context_of(settings, repo_dir).repo.key) + ".json")


def name_the_file(settings, repo_dir, sid="deliver"):
    """The PostToolUse of a call that names the repository's `source.py`: what a card follows."""
    return call(settings, {"hook_event_name": "PostToolUse", "session_id": sid, "cwd": repo_dir,
                           "tool_name": "Read", "tool_input": {"file_path": "source.py"},
                           "tool_response": {"content": "observed"}})


def learn_one_entry(tmp_path, settings, repo_dir, monkeypatch, tag="one"):
    """Run the product's own cycle until it holds one admitted entry, and answer the id the
    stock filed it under.

    Two sessions: the first is the observation the proposer needs, the second is the fold that
    proposes on the shared cadence, and admission is immediate."""
    from tokeneconomizer.plugin import sidecall
    candidate = {"id": "k", "claim": CLAIM,
                 "sources": [{"ref": "s0/0.0", "symbol": "observed"}],
                 "detector": {"scope": "pytest", "confirm": "passed"}}
    monkeypatch.setattr(sidecall, "runner_for",
                        lambda *a, **kw: (lambda prompt, model:
                                          (json.dumps({"facts": [candidate]}), 0)))
    source = Path(repo_dir) / "source.py"
    source.write_text(SOURCE_CODE)
    for i in range(2):
        transcript = session_reading(tmp_path / f"{tag}{i}.jsonl", "source.py", source)
        run_session(settings, repo_dir, f"s{i}", transcript)
    from tokeneconomizer.code_memory.stage import CodeMemory
    ctx = context_of(settings, repo_dir)
    (fid,) = CodeMemory.load(ctx.repo.key, ctx.mech_dir).facts
    return fid


def test_a_cycle_at_the_new_format_proposes_admits_persists_reloads_and_delivers(
        tmp_path, env, repo, monkeypatch):  # noqa: F811
    """The whole journey, at the format this version emits: the fold proposes and admits one
    entry, the stock is written under `code_memory_state/`, a fresh load of it holds that entry,
    and a later call that names the file gets it -- logged as a `code_memory` event, with no
    `knowledge` key anywhere in the row the fold wrote."""
    settings = enabled_for(env)
    fid = learn_one_entry(tmp_path, settings, repo, monkeypatch)
    stock = stock_file(settings, repo)
    assert os.path.exists(stock), "the stock is persisted under the new state directory"
    from tokeneconomizer.code_memory.stage import CodeMemory
    ctx = context_of(settings, repo)
    reloaded = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    (fact,) = reloaded.facts.values()
    assert (fact.id, fact.claim, fact.state) == (fid, CLAIM, "ACTIVE")
    assert "Source is observed" in json.dumps(name_the_file(settings, repo))
    log = store_for(settings, repo).read_lines("events.jsonl")
    assert [(e["kind"], e["code_memory_id"]) for e in log if e.get("code_memory_id")] == [
        ("code_memory", fid)]
    row = store_for(settings, repo).read_lines("ledger.jsonl")[-1]
    assert "code_memory" in row and "knowledge" not in row


def test_a_forgotten_entry_stays_forgotten_after_a_reload(
        tmp_path, env, repo, monkeypatch, capsys):  # noqa: F811
    """`te code-memory forget` takes an entry out of the stock it is written to, not out of this
    process only: a stock loaded again holds it as forgotten, does not inject it, and would not
    learn it again under that id."""
    from tokeneconomizer.plugin import cli
    settings = enabled_for(env)
    fid = learn_one_entry(tmp_path, settings, repo, monkeypatch)
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir("/")
    assert cli.main(["--host", "claude", "--cwd", repo, "code-memory", "forget", fid]) == 0
    capsys.readouterr()
    from tokeneconomizer.code_memory.stage import CodeMemory
    ctx = context_of(settings, repo)
    reloaded = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    assert reloaded.facts == {} and fid in reloaded.forgotten
    assert not json.dumps(name_the_file(settings, repo, sid="after-forget")).count(CLAIM)


def test_an_old_stock_alone_is_not_read_and_leaves_the_new_stock_empty(
        tmp_path, env, repo, monkeypatch, capsys):  # noqa: F811
    """A repository whose only state is the one the old name wrote starts EMPTY: `te code-memory`
    says nothing is stored, an inspection creates no new directory, and a call that names the
    file the old entry covers is given nothing -- so nothing was read, migrated or delivered."""
    from tokeneconomizer.plugin import cli
    settings = enabled_for(env)
    ctx = context_of(settings, repo)
    old_dir = os.path.join(ctx.mech_dir, "knowledge_state")
    os.makedirs(old_dir)
    (Path(old_dir) / "widget--0ld.json").write_text(json.dumps({
        "now": 2, "facts": {"old": {
            "state": "ACTIVE", "claim": "An old stock entry",
            "injection": "an old stock entry", "detector": {}, "rev": 1,
            "proof": [{"path": "source.py", "kind": "symbol", "symbol": "observed"}]}}}))
    before = {n: (Path(old_dir) / n).read_bytes() for n in os.listdir(old_dir)}
    (Path(repo) / "source.py").write_text(SOURCE_CODE)
    assert name_the_file(settings, repo, sid="old") == {}
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir("/")
    assert cli.main(["--host", "claude", "--cwd", repo, "code-memory"]) == 0
    out = capsys.readouterr().out
    assert "no Code Memory learned here yet" in out and "tracked here" not in out
    assert not os.path.exists(os.path.join(ctx.mech_dir, "code_memory_state"))
    assert {n: (Path(old_dir) / n).read_bytes() for n in os.listdir(old_dir)} == before


def test_a_cycle_beside_an_old_stock_writes_the_new_one_and_leaves_the_old_files_intact(
        tmp_path, env, repo, monkeypatch):  # noqa: F811
    """The old stock is not a store this version has: a cycle beside it writes the new one under
    `code_memory_state/`, holds only what this version learned, and leaves the old directory with
    exactly the files, the names and the bytes it had -- no migration, no conversion, no
    deletion."""
    settings = enabled_for(env)
    ctx = context_of(settings, repo)
    old_dir = os.path.join(ctx.mech_dir, "knowledge_state")
    os.makedirs(old_dir)
    (Path(old_dir) / "widget--0ld.json").write_text(json.dumps({
        "now": 2, "facts": {"old": {
            "state": "ACTIVE", "claim": "An old stock entry",
            "injection": "an old stock entry", "detector": {}, "rev": 1,
            "proof": [{"path": "source.py", "kind": "symbol", "symbol": "observed"}]}}}))
    before = {n: (Path(old_dir) / n).read_bytes() for n in os.listdir(old_dir)}
    fid = learn_one_entry(tmp_path, settings, repo, monkeypatch, tag="beside")
    from tokeneconomizer.code_memory.stage import CodeMemory
    stock = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    assert sorted(stock.facts) == [fid]
    assert "old" not in stock.facts and "An old stock entry" not in json.dumps(
        name_the_file(settings, repo, sid="beside"))
    assert {n: (Path(old_dir) / n).read_bytes() for n in os.listdir(old_dir)} == before
