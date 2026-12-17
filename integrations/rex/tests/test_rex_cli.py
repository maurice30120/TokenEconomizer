"""The commands a person actually runs: `te-rex watch`, `status`, `open`, `demo`.

`watch` is the standalone console mode (no Rex at all); `open` is the only thing that ever asks Rex
for a pane, and it asks for a pane without focus, without taking the window's label and without
letting Rex start a server behind the person's back.
"""
import json
import os
import subprocess
import sys
import time

import pytest

import rex_observer
from conftest import REX, append_events, fact, injection, stock, write_stock

LABEL = rex_observer.REX_LABEL


def run(capsys, *argv):
    """The command line, in process: (exit code, the text it printed)."""
    code = rex_observer.main(list(argv))
    return code, capsys.readouterr().out


def fake_checkout(tmp_path, remote="git@github.com:owner/repo.git"):
    """A checkout enough for the repository identity: a `.git` with a HEAD and a remote."""
    root = tmp_path / "repo"
    (root / ".git").mkdir(parents=True)
    (root / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (root / ".git" / "config").write_text(f'[remote "origin"]\n\turl = {remote}\n')
    return str(root)


def fake_rex(tmp_path, status=0, record=True):
    """A `rex` on PATH that records its arguments and answers `server status` as told."""
    binary = tmp_path / "fakebin"
    binary.mkdir(exist_ok=True)
    log = tmp_path / "rex-calls.log"
    script = binary / "rex"
    script.write_text("#!/bin/sh\n"
                      + (f'printf "%s\\n" "$*" >> "{log}"\n' if record else "")
                      + f'case "$1 $2" in "server status") exit {status} ;; esac\n'
                      + "exit 0\n")
    script.chmod(0o755)
    return str(binary), log


def calls(log):
    try:
        return [line for line in log.read_text().splitlines() if line.strip()]
    except FileNotFoundError:
        return []


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(tmp_path / "te-home"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return tmp_path


# ---- watch: the standalone console mode ---------------------------------------------------

def test_watch_once_prints_the_view_and_exits_zero(paths, capsys):
    write_stock(paths["stock"], stock(alpha=fact("alpha")))
    append_events(paths["events"], injection("alpha", at=1000.0))
    code, out = run(capsys, "watch", "--stock", paths["stock"], "--events", paths["events"],
                    "--from-start", "--label", "owner/repo", "--once")

    assert code == 0
    assert "baseline" in out
    assert "INJECTION" in out and "id=alpha" in out


def test_watch_reads_one_repository_of_the_vibe_host(env, capsys):
    """The ticket's identity: the logical repository's stock, for host `vibe`, under TE home."""
    root = fake_checkout(env)
    code, out = run(capsys, "status", "--repo", root)

    assert code == 0
    assert str(env / "te-home") in out
    assert "/repos/" in out
    assert "/vibe/" in out
    assert "owner/repo" in out
    assert "code_memory_state" in out
    assert "events.jsonl" in out


def test_status_reports_what_is_stored_and_never_starts_a_server(env, capsys, monkeypatch):
    root = fake_checkout(env)
    identity = rex_observer.resolve_paths(root)
    write_stock(identity["stock"], stock(alpha=fact("alpha"), beta=fact("beta")))
    binary, log = fake_rex(env, status=3)          # the server is NOT running
    monkeypatch.setenv("PATH", binary + os.pathsep + os.environ["PATH"])

    code, out = run(capsys, "status", "--repo", root)

    assert code == 0
    assert "2 entries" in out
    assert "not running" in out
    assert calls(log) == ["server status --autostart=false"], calls(log)


# ---- open: the one place a pane is asked for ----------------------------------------------

def test_open_asks_for_a_pane_without_focus_and_without_a_server(env, capsys, monkeypatch):
    root = fake_checkout(env)
    binary, log = fake_rex(env)
    monkeypatch.setenv("PATH", binary + os.pathsep + os.environ["PATH"])

    code, out = run(capsys, "open", "--repo", root)

    assert code == 0
    asked = calls(log)
    assert len(asked) == 1, asked
    assert asked[0].startswith("split ")
    assert "--focus=false" in asked[0]
    assert f"--label {LABEL}" in asked[0]
    assert "--autostart=false" in asked[0]
    assert "rex_observer.py watch" in asked[0]
    assert "server start" not in asked[0]
    assert "te-rex watch" in out            # the console mode is always named too


def test_open_dry_run_prints_the_command_and_runs_nothing(env, capsys, monkeypatch):
    root = fake_checkout(env)
    binary, log = fake_rex(env)
    monkeypatch.setenv("PATH", binary + os.pathsep + os.environ["PATH"])

    code, out = run(capsys, "open", "--repo", root, "--dry-run")

    assert code == 0
    assert calls(log) == []
    assert "--focus=false" in out and LABEL in out


def test_without_rex_open_points_at_the_console_mode(env, capsys, monkeypatch):
    root = fake_checkout(env)
    empty = env / "nothing-on-path"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))

    code, out = run(capsys, "open", "--repo", root)

    assert code == 1
    assert "not detected" in out
    assert "te-rex watch" in out


# ---- demo: the simulation mode -----------------------------------------------------------

def test_demo_writes_the_fixtures_a_person_can_watch(env, capsys):
    where = env / "demo"
    code, out = run(capsys, "demo", "--dir", str(where))

    assert code == 0
    assert (where / "stock.json").exists() and (where / "events.jsonl").exists()
    assert "watch" in out

    code, out = run(capsys, "watch", "--stock", str(where / "stock.json"),
                    "--events", str(where / "events.jsonl"), "--from-start", "--once")
    assert code == 0
    assert "CREATED" in out and "INJECTION" in out


# ---- the loop, and stopping it ------------------------------------------------------------

def test_the_loop_polls_until_it_is_stopped(paths, capsys):
    write_stock(paths["stock"], stock(alpha=fact("alpha")))
    watch = rex_observer.Observer(events_path=paths["events"], stock_path=paths["stock"],
                                  repo_label="owner/repo")
    polls = []

    def sleep(_seconds):
        polls.append(1)
        write_stock(paths["stock"], stock(alpha=fact("alpha"),
                                          beta=fact("beta", rev=3)))
        if len(polls) > 2:
            watch.stop()

    code = rex_observer.run_forever(watch, 0.01, sleep=sleep)

    assert code == 0
    out = capsys.readouterr().out
    assert "watching" in out
    assert "CREATED" in out and "id=beta" in out
    assert "stopped" in out


def test_the_interrupt_handlers_only_stop_the_loop(paths, monkeypatch):
    watch = rex_observer.Observer(events_path=paths["events"], stock_path=paths["stock"])
    installed = {}

    def fake_signal(number, handler):
        installed[number] = handler

    monkeypatch.setattr(rex_observer.signal, "signal", fake_signal)
    rex_observer.install_signal_handlers(watch)

    assert set(installed) >= {rex_observer.signal.SIGINT, rex_observer.signal.SIGTERM}
    assert not watch.stopped
    installed[rex_observer.signal.SIGINT](rex_observer.signal.SIGINT, None)
    assert watch.stopped


@pytest.mark.skipif(os.name == "nt", reason="delivers no SIGINT to a child this way")
def test_watch_stops_cleanly_on_an_interrupt(env, tmp_path):
    """The pane's Ctrl-C path, end to end: the process ends at 0 and says it stopped."""
    root = fake_checkout(env)
    script = os.path.join(REX, "rex_observer.py")
    log = tmp_path / "child.log"
    env_vars = dict(os.environ, PYTHONPATH=os.path.dirname(REX))
    with open(log, "w", encoding="utf-8") as fh:
        child = subprocess.Popen([sys.executable, script, "watch", "--repo", root,
                                  "--interval", "30"], stdout=fh, stderr=subprocess.STDOUT,
                                 text=True, env=env_vars, start_new_session=True)
        try:
            deadline = time.time() + 30
            while time.time() < deadline:
                if "watching" in log.read_text(encoding="utf-8"):
                    break
                time.sleep(0.05)
            child.send_signal(2)                 # SIGINT: what Ctrl-C in the pane sends
            child.wait(timeout=30)
        finally:
            if child.poll() is None:
                child.kill()

    out = log.read_text(encoding="utf-8")
    assert child.returncode == 0, out
    assert "stopped" in out


# ---- the one thing that must not drift: which file the view reads -------------------------

def test_the_view_reads_the_state_directory_the_plugin_writes(env, monkeypatch):
    """The observer's two paths are the plugin's own, for the `vibe` host of that repository.

    Built from the plugin's `LiveContext` -- the object a hook actually writes through -- so a
    wrong host name, a wrong repository key or a wrong subdirectory fails here rather than in a
    pane nobody is watching.
    """
    from tokeneconomizer.names import repo_filename
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import HOSTS

    root = fake_checkout(env)
    ctx = LiveContext.build(HOSTS["vibe"](), root, env=dict(os.environ), settle=False)
    expected_stock = os.path.join(ctx.store.base, "mechanisms", "code_memory_state",
                                  repo_filename(ctx.repo.key) + ".json")
    if os.path.exists(ctx.store.base):
        # `LiveContext.build` settles nothing here; make sure it created nothing either.
        assert not os.listdir(ctx.store.base)

    resolved = rex_observer.resolve_paths(root)

    assert resolved["stock"] == expected_stock
    assert resolved["events"] == os.path.join(ctx.store.base, "events.jsonl")
    assert resolved["label"] == ctx.repo.label
