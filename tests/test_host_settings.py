"""Settings one agent owns: `<state root>/hosts/<agent>/config.json`.

The per-repository `config.json` is shared by every agent, and `--host` does not make it any less
shared: `te --host vibe config set microskills=on` writes the file Claude Code, Codex and Pi read
too. So the Vibe-only activation #237 asks for needs a layer that names an agent, and the one
that already exists for the same purpose is `<root>/hosts/<host>/` (the tool catalog, the
"model calls paused" marker). This is that layer as settings:

    defaults < <root>/config.json < <root>/repos/<key>/config.json
             < <root>/hosts/<host>/config.json < environment

An agent's own file wins over the shared repository file -- otherwise it could never turn
something on for one agent in a repository whose file says otherwise -- and the environment still
wins over both, for one run.
"""
import json
import os

from tokeneconomizer.plugin import cli, hosts
from tokeneconomizer.plugin.config import load_config
from tokeneconomizer.plugin.context import LiveContext
from tokeneconomizer.plugin.paths import host_config_path, repo_identity

VIBE_ON = {"microskills": "envfacts+distiller", "code_memory": True, "shadow": False,
           "enabled": True}


def git_repo(root, remote="https://github.com/owner/repo.git"):
    os.makedirs(os.path.join(root, ".git"), exist_ok=True)
    with open(os.path.join(root, ".git", "HEAD"), "w") as fh:
        fh.write("ref: refs/heads/main\n")
    with open(os.path.join(root, ".git", "config"), "w") as fh:
        fh.write('[core]\n\trepositoryformatversion = 0\n'
                 f'[remote "origin"]\n\turl = {remote}\n')
    return root


def write_json(path, document):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(document, fh)
    return path


def repo_dir_for(root, checkout):
    """The per-repository settings directory `te config set` writes to."""
    from tokeneconomizer.plugin.paths import repo_state_dir
    base = repo_state_dir(repo_identity(checkout, {}), "claude", {"TOKENECONOMIZER_HOME": root})
    return os.path.dirname(base)


# ---- the layer itself --------------------------------------------------------------------

def test_a_setting_written_for_one_agent_is_read_by_that_agent_only(tmp_path):
    root = str(tmp_path / "state")
    write_json(host_config_path(root, "vibe"), VIBE_ON)

    vibe = load_config(root, env={}, host="vibe")

    assert vibe.microskills == "envfacts+distiller"
    assert vibe.code_memory is True
    for other in ("claude", "codex", "copilot", "pi"):
        cfg = load_config(root, env={}, host=other)
        assert cfg.microskills == "off", other
        assert cfg.code_memory is False, other


def test_without_a_host_nothing_from_the_agents_file_applies(tmp_path):
    """A caller that names no agent -- a test, a benchmark, a task -- reads the shared layers."""
    root = str(tmp_path / "state")
    write_json(host_config_path(root, "vibe"), VIBE_ON)

    assert load_config(root, env={}).code_memory is False


def test_the_agents_own_file_wins_over_the_shared_repository_file(tmp_path):
    root = str(tmp_path / "state")
    repo_dir = str(tmp_path / "repo-config")
    write_json(os.path.join(repo_dir, "config.json"),
               {"microskills": "off", "code_memory": False, "loopguard": "stop"})
    write_json(host_config_path(root, "vibe"), VIBE_ON)

    cfg = load_config(root, repo_dir=repo_dir, env={}, host="vibe")

    assert cfg.microskills == "envfacts+distiller"
    assert cfg.code_memory is True
    # ... and only what the agent's file names: the repository's other settings still apply.
    assert cfg.loopguard == "stop"


def test_the_environment_still_wins_over_the_agents_own_file(tmp_path):
    root = str(tmp_path / "state")
    write_json(host_config_path(root, "vibe"), VIBE_ON)

    cfg = load_config(root, env={"TE_CODE_MEMORY": "off"}, host="vibe")

    assert cfg.code_memory is False
    assert cfg.microskills == "envfacts+distiller", "one variable does not undo the others"


def test_a_value_the_agents_file_gets_wrong_is_a_warning_not_a_crash(tmp_path):
    root = str(tmp_path / "state")
    write_json(host_config_path(root, "vibe"), {"microskills": "sometimes"})

    cfg = load_config(root, env={}, host="vibe")

    assert cfg.microskills == "off"
    assert any("host" in w for w in cfg.warnings), cfg.warnings


# ---- `te config set --for-host` ----------------------------------------------------------

def test_te_config_set_for_host_writes_that_file_and_no_other(tmp_path, monkeypatch, capsys):
    root = tmp_path / "state"
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(root))
    repo = git_repo(str(tmp_path / "checkout"))

    code = cli.main(["--host", "vibe", "--cwd", repo, "config", "set", "--for-host",
                     "microskills=on", "code_memory=on", "shadow=off", "enabled=on"])

    assert code == 0, capsys.readouterr()
    written = json.loads((root / "hosts" / "vibe" / "config.json").read_text())
    assert written["microskills"] == "envfacts+distiller"
    assert written["code_memory"] is True
    assert written["shadow"] is False
    assert written["enabled"] is True
    assert not (root / "config.json").exists(), "the global file is not written"
    assert not (root / "repos").exists(), "no repository's shared file is written"


def test_te_config_show_for_host_shows_what_was_written(tmp_path, monkeypatch, capsys):
    root = tmp_path / "state"
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(root))
    repo = git_repo(str(tmp_path / "checkout"))
    os.makedirs(str(root / "hosts" / "vibe"), exist_ok=True)
    write_json(str(root / "hosts" / "vibe" / "config.json"), {"code_memory": True})

    assert cli.main(["--host", "vibe", "--cwd", repo, "config", "show", "--for-host"]) == 0
    shown = json.loads(capsys.readouterr().out)

    assert shown == {"code_memory": True}


def test_te_config_show_for_host_says_so_when_the_agent_has_no_file(tmp_path, monkeypatch,
                                                                   capsys):
    root = tmp_path / "state"
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(root))
    repo = git_repo(str(tmp_path / "checkout"))

    assert cli.main(["--host", "claude", "--cwd", repo, "config", "show", "--for-host"]) == 0

    captured = capsys.readouterr()
    assert json.loads(captured.out) == {}, "nothing to show, and valid JSON all the same"
    assert "no settings of its own" in captured.err


def test_te_config_unset_for_host_removes_only_that_key(tmp_path, monkeypatch, capsys):
    root = tmp_path / "state"
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(root))
    repo = git_repo(str(tmp_path / "checkout"))
    os.makedirs(str(root / "hosts" / "vibe"), exist_ok=True)
    write_json(str(root / "hosts" / "vibe" / "config.json"),
               {"microskills": "envfacts+distiller", "code_memory": True})

    assert cli.main(["--host", "vibe", "--cwd", repo, "config", "unset", "--for-host",
                     "code_memory"]) == 0

    left = json.loads((root / "hosts" / "vibe" / "config.json").read_text())
    assert left == {"microskills": "envfacts+distiller"}


def test_the_two_scopes_are_not_the_same_switch(tmp_path, monkeypatch, capsys):
    """`--global` and `--for-host` name two files; using both is a mistake, not a merge."""
    root = tmp_path / "state"
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(root))
    repo = git_repo(str(tmp_path / "checkout"))

    code = cli.main(["--host", "vibe", "--cwd", repo, "config", "set", "--global", "--for-host",
                     "code_memory=on"])

    assert code != 0
    assert "rejected" in capsys.readouterr().out.lower()
    assert not (root / "hosts").exists() and not (root / "config.json").exists()


# ---- the whole point: the same repository, five agents ------------------------------------

def test_one_repository_resolves_the_memories_on_only_under_vibe(tmp_path, monkeypatch):
    """What #237 needs: every Vibe repository has both memories on, and no other agent moves."""
    root = tmp_path / "state"
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(root))
    repo = git_repo(str(tmp_path / "checkout"))
    os.makedirs(str(root / "hosts" / "vibe"), exist_ok=True)
    write_json(str(root / "hosts" / "vibe" / "config.json"), VIBE_ON)

    resolved = {}
    for name in ("vibe", "claude", "codex", "copilot", "pi"):
        ctx = LiveContext.build(hosts.HOSTS[name](), repo, env=dict(os.environ))
        resolved[name] = (ctx.config.microskills, ctx.config.code_memory, ctx.config.shadow,
                          ctx.config.enabled)

    assert resolved["vibe"] == ("envfacts+distiller", True, False, True)
    for other in ("claude", "codex", "copilot", "pi"):
        assert resolved[other] == ("off", False, False, True), other


def test_a_repository_vibe_has_never_seen_is_covered_too(tmp_path, monkeypatch):
    """The file names an agent, not a repository: a future Vibe repository reads it as well."""
    root = tmp_path / "state"
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(root))
    os.makedirs(str(root / "hosts" / "vibe"), exist_ok=True)
    write_json(str(root / "hosts" / "vibe" / "config.json"), VIBE_ON)
    fresh = git_repo(str(tmp_path / "another"), remote="https://github.com/owner/other.git")

    ctx = LiveContext.build(hosts.HOSTS["vibe"](), fresh, env=dict(os.environ))

    assert ctx.config.microskills == "envfacts+distiller"
    assert ctx.config.code_memory is True
    assert not (root / "repos").exists(), "reading settings creates no repository state"


def test_the_proposer_stays_off_until_someone_checks_the_subscription(tmp_path, monkeypatch):
    """`vibe_sidecall` is not part of the activation: a paid call needs a human's yes (#237)."""
    root = tmp_path / "state"
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(root))
    monkeypatch.delenv("TE_VIBE_SIDECALL", raising=False)
    repo = git_repo(str(tmp_path / "checkout"))
    os.makedirs(str(root / "hosts" / "vibe"), exist_ok=True)
    write_json(str(root / "hosts" / "vibe" / "config.json"), VIBE_ON)

    ctx = LiveContext.build(hosts.HOSTS["vibe"](), repo, env=dict(os.environ))

    assert ctx.config.vibe_sidecall is False
