"""Code Memory follows one delivery rule: a tool call that names a covered file or symbol.

No host injects it at startup, at resume or after a prompt, and the settings that used to
choose a delivery point are removed while their names stay known as obsolete.
"""
import json
from pathlib import Path

import pytest

from tokeneconomizer.code_memory.stage import CodeMemory
from tokeneconomizer.plugin.config import load_config, unset_config, write_config
from tokeneconomizer.plugin.context import LiveContext
from tokeneconomizer.plugin.hosts import HOSTS, ClaudeCode, Copilot, Pi
from tests.test_code_memory_workflow import learn_code_memory
from tests.test_live_hooks import call, env, repo  # noqa: F401

DELIVERY_HOSTS = ["claude", "pi", "copilot", "hermes", "droid"]


@pytest.fixture
def cards(tmp_path, env, repo, monkeypatch):
    names = ["a.py", "b.py", "c.py", "d.py"]
    enabled = learn_code_memory(
        tmp_path, env, repo, monkeypatch,
        {name: f"def {name[0]}_card(): return 1\n" for name in names},
        [{"id": name[0], "claim": f"card for {name}", "source": name} for name in names])
    enabled.update(TE_CODE_MEMORY_MAX_CARDS="3", TE_CODE_MEMORY_MAX_TOKENS="1000")
    source = LiveContext.build(ClaudeCode(), repo, enabled)
    stage = CodeMemory.load(source.repo.key, source.mech_dir)
    for name in DELIVERY_HOSTS:
        stage.save(LiveContext.build(HOSTS[name](), repo, enabled).mech_dir)
    return enabled


def _host(name):
    return None if name == "claude" else name


@pytest.mark.parametrize("host", DELIVERY_HOSTS)
@pytest.mark.parametrize("source", ["startup", "new", "resume", "clear", "compact"])
def test_no_host_injects_code_memory_at_a_session_start_or_a_resume(cards, repo, host, source):
    out = json.dumps(call(cards, {"hook_event_name": "SessionStart", "source": source,
                                  "session_id": "start", "cwd": repo}, _host(host)))
    assert "card for" not in out


@pytest.mark.parametrize("host", DELIVERY_HOSTS)
def test_no_host_injects_code_memory_after_a_prompt(cards, repo, host):
    out = json.dumps(call(cards, {"hook_event_name": "UserPromptSubmit", "session_id": "prompt",
                                  "cwd": repo, "prompt": "explain a.py"}, _host(host)))
    assert "card for" not in out


@pytest.mark.parametrize("host,tool,key", [("pi", "read", "path"), ("copilot", "view", "path"),
                                           ("claude", "Read", "file_path")])
def test_a_tool_call_that_names_a_covered_file_still_brings_it(cards, repo, host, tool, key):
    out = json.dumps(call(cards, {
        "hook_event_name": "PostToolUse", "session_id": "tool", "cwd": repo,
        "tool_name": tool, "tool_input": {key: str(f"{repo}/b.py")},
        "tool_response": {"content": "observed"}}, _host(host)))
    assert "card for b.py" in out


@pytest.mark.parametrize("host", ["hermes", "droid"])
def test_a_host_without_a_post_tool_channel_gets_no_code_memory_at_all(cards, repo, host):
    """Hermes and Droid keep no delivery point until they have a post-tool channel."""
    read = json.dumps(call(cards, {
        "hook_event_name": "PostToolUse", "session_id": "read", "cwd": repo,
        "tool_name": "Read", "tool_input": {"file_path": str(f"{repo}/b.py")},
        "tool_response": {"content": "observed"}}, host))
    assert "card for" not in read


def test_the_retired_delivery_settings_stay_known_as_obsolete_names(tmp_path, capsys):
    from tokeneconomizer.plugin import cli
    path = str(tmp_path / "config.json")
    # A file that still holds them is read without complaint, and they change nothing.
    (tmp_path / "config.json").write_text(json.dumps({
        "code_memory": True, "code_memory_injection": "startup", "code_memory_startup_share": 0.25}))
    cfg = load_config(str(tmp_path), env={})
    assert cfg.code_memory is True and cfg.warnings == []
    assert not hasattr(cfg, "code_memory_injection") and not hasattr(cfg, "code_memory_startup_share")
    # Their environment variables are ignored too.
    env_cfg = load_config(str(tmp_path), env={"TE_CODE_MEMORY_INJECTION": "tools",
                                              "TE_CODE_MEMORY_STARTUP_SHARE": "0.5"})
    assert env_cfg.warnings == [] and not hasattr(env_cfg, "code_memory_injection")
    # `set` refuses each with where its behaviour went.
    for name in ("code_memory_injection", "code_memory_startup_share"):
        with pytest.raises(ValueError, match=f"{name}` no longer exists"):
            write_config(path, {name: "tools"})
    # `unset` accepts them and removes the key, so a development install can be cleaned.
    unset_config(path, ["code_memory_injection"])
    assert "code_memory_injection" not in json.loads((tmp_path / "config.json").read_text())
    unset_config(path, ["code_memory_startup_share"])
    assert json.loads((tmp_path / "config.json").read_text()) == {"code_memory": True}
    # `config show` no longer advertises them.
    shown = json.dumps(cli._config_view(load_config(str(tmp_path), env={})))
    assert "code_memory_injection" not in shown and "code_memory_startup_share" not in shown
    assert "code_memory_max_cards" in shown and "code_memory_max_tokens" in shown


def _start(settings, repo, host, sid, source="startup"):
    return call(settings, {"hook_event_name": "SessionStart", "source": source,
                           "session_id": sid, "cwd": repo}, host)


def _context(out):
    return (out.get("hookSpecificOutput") or out).get("additionalContext")


def test_the_micro_skills_block_is_delivered_verbatim_on_a_replayed_pi_session(
        cards, repo, tmp_path):
    """The native block a replayed Pi session produces is delivered byte for byte, and
    Code Memory adds nothing to it at session start."""
    from tests.test_live_hooks import pi_trap_session, run_session, store_for
    native = dict(cards, TE_MICROSKILLS="envfacts", TE_CODE_MEMORY="off")
    for i in range(5):
        run_session(native, repo, f"native{i}",
                    pi_trap_session(str(tmp_path / f"n{i}.jsonl"), repo, i), host="pi")
    rendered = store_for(native, repo, "pi").read("injection.json")["rendered"]
    assert rendered
    with_code_memory = _start(dict(cards, TE_MICROSKILLS="envfacts"), repo, "pi", "with")
    without = _start(native, repo, "pi", "without")
    assert _context(with_code_memory) == _context(without) == rendered
    assert "card for" not in json.dumps(with_code_memory)


def test_a_named_card_is_delivered_while_a_fold_holds_the_mechanisms_lock(cards, repo):
    """#6: a fold holds `mechanisms` for a whole session, and the selection used to wait on it --
    the card the call named was lost, and arrived on the call after. The selection now reads the
    last PUBLISHED stock, so the same call delivers at once, no contention error is recorded, and
    selecting writes no state of its own.

    The lock is taken exactly as `Store.locked("mechanisms")` takes it, and `flock` is per open
    file description, so the holder in this process is a real holder.
    """
    import time
    from tokeneconomizer.code_memory.paths import stock_path
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    from tokeneconomizer.plugin.paths import state_root
    from tokeneconomizer.plugin.store import _try_lock, _unlock
    ctx = LiveContext.build(ClaudeCode(), repo, cards)
    stock = Path(stock_path(ctx.mech_dir, ctx.repo.key)).read_bytes()
    payload = {"hook_event_name": "PostToolUse", "session_id": "locked", "cwd": repo,
               "tool_name": "Read", "tool_input": {"file_path": str(f"{repo}/b.py")},
               "tool_use_id": "tu-locked", "tool_response": {"content": "observed"}}
    holder = open(ctx.store.path(".mechanisms.lock"), "a+")
    _try_lock(holder)
    try:
        started = time.time()
        out = json.dumps(call(cards, payload))
        took = time.time() - started
    finally:
        _unlock(holder)
        holder.close()
    assert "card for b.py" in out, "the call that named the card is given it"
    assert took < 5.0, f"nothing waited on the fold's lock ({took:.2f}s, the wait is 10s)"
    assert Path(stock_path(ctx.mech_dir, ctx.repo.key)).read_bytes() == stock
    errors = Path(state_root(cards)) / "errors.log"
    assert not errors.exists() or "holds its state" not in errors.read_text(encoding="utf-8")


def test_the_micro_skills_block_is_delivered_verbatim_on_a_replayed_copilot_session(
        cards, repo, tmp_path, monkeypatch):
    from tests.test_live_hooks import COPILOT_TRAP, copilot_session, store_for
    native = dict(cards, TE_MICROSKILLS="envfacts", TE_CODE_MEMORY="off")
    for i in range(5):
        copilot_session(native, repo, tmp_path, f"native{i}", COPILOT_TRAP, monkeypatch)
    rendered = store_for(native, repo, "copilot").read("injection.json")["rendered"]
    assert rendered
    with_code_memory = _start(dict(cards, TE_MICROSKILLS="envfacts"), repo, "copilot",
                              "with", source="new")
    without = _start(native, repo, "copilot", "without", source="new")
    assert _context(with_code_memory) == _context(without) == rendered
    assert "card for" not in json.dumps(with_code_memory)
