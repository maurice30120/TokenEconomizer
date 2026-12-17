"""`scripts/install-dev.sh` and the one thing it may do for Rex: prepare a launcher, and stop.

Rex is not a TokenEconomizer host (#238): it is not in `SUPPORTED`, `--hosts` never names it, and
the installer only ever touches it after the normal install, when Vibe was chosen, when `rex` is on
PATH and when `integrations/rex/` is still there. It never starts a server, never opens a pane and
never edits `~/.config/rex` -- a stopped server is reported, not started.

Every run here is redirected into a temp directory (HOME, TE_BIN_DIR, VIBE_HOME, VIBE_PLUGIN_DIR,
TOKENECONOMIZER_HOME) and drives the real installer; see `conftest.Sandbox`.
"""
import os
import shutil
import stat
import subprocess

import pytest

from conftest import REX, ROOT, Sandbox, in_launcher

needs_bash = pytest.mark.skipif(not os.path.exists("/bin/sh"), reason="needs a POSIX sh")


@pytest.fixture
def sandbox(tmp_path):
    return Sandbox(tmp_path)


# ---- Rex is absent, or the integration was deleted ---------------------------------------

@needs_bash
def test_without_rex_on_path_the_step_is_skipped_and_the_install_succeeds(tmp_path):
    box = Sandbox(tmp_path, with_rex=False)
    done = box.run("--hosts", "vibe")

    assert done.returncode == 0, done.stderr
    assert "Rex" in done.stdout and "not detected" in done.stdout
    assert not box.launcher.exists()
    assert "TokenEconomizer dev install ready" in done.stdout


@needs_bash
def test_a_removed_integration_is_ignored_even_with_rex_installed(tmp_path):
    """The decisive removability property at the installer: the folder is the whole feature."""
    box = Sandbox(tmp_path, with_rex=True, with_integration=False)
    done = box.run("--hosts", "vibe")

    assert done.returncode == 0, done.stderr
    assert "integrations/rex/" in done.stdout
    assert not box.launcher.exists()
    assert box.calls() == [], "nothing about Rex is asked of a Rex the integration no longer has"
    assert "TokenEconomizer dev install ready" in done.stdout


# ---- Rex is there: an idempotent launcher, and no daemon --------------------------------

@needs_bash
def test_rex_present_installs_a_launcher_and_says_how_to_open_the_pane(sandbox):
    done = sandbox.run("--hosts", "vibe")

    assert done.returncode == 0, done.stderr
    assert sandbox.launcher.exists()
    mode = stat.S_IMODE(os.stat(sandbox.launcher).st_mode)
    assert mode & stat.S_IXUSR
    body = in_launcher(sandbox.launcher)
    assert "install-dev.sh" in body
    assert "integrations/rex/te-rex" in body
    assert "te-rex open" in done.stdout
    assert "te-rex watch" in done.stdout
    # The server is only ever asked, never started, and never started by accident either.
    assert sandbox.calls() == ["server status --autostart=false"], sandbox.calls()


@needs_bash
def test_the_launcher_the_installer_writes_runs_the_observer(sandbox):
    """The launcher is not decoration: it runs the observer of THIS checkout."""
    sandbox.run("--hosts", "vibe")
    done = sandbox.subprocess.run([str(sandbox.launcher), "--help"], capture_output=True,
                                  text=True, env=sandbox.env, timeout=60)

    assert done.returncode == 0, done.stderr
    assert "te-rex" in done.stdout and "watch" in done.stdout


def test_the_shipped_launcher_keeps_lf_endings():
    """`sh` reads the CR of a CRLF shebang as part of the interpreter's own path.

    The checkout's `core.autocrlf` decides what lands here, not the bytes it was written with:
    `.gitattributes` pins this file the way it pins `plugin/scripts/te`, because a CRLF copy fails
    with `/bin/sh^M: bad interpreter` on the developer's machine and nowhere else. The check
    above runs the launcher, and needs a POSIX shell to do it; this one runs anywhere.
    """
    with open(os.path.join(REX, "te-rex"), "rb") as fh:
        assert b"\r" not in fh.read(), "integrations/rex/te-rex must keep LF endings"


def test_the_launcher_is_pinned_to_lf_by_git_attributes():
    """The ending above has to be the checkout's rule, not a fact about this working copy.

    Read through git, on the path, so it fails where the pin is missing even though the file
    happens to be LF here -- and skips where there is no git to ask (an export, a tarball).
    """
    git = shutil.which("git")
    if not git:
        pytest.skip("no git to read the attributes with")
    done = subprocess.run([git, "-C", ROOT, "check-attr", "text", "eol", "--",
                           os.path.join("integrations", "rex", "te-rex")],
                          capture_output=True, text=True)
    if done.returncode != 0:
        pytest.skip(f"git could not read the attributes: {done.stderr.strip()}")
    lines = done.stdout.splitlines()
    assert any(line.endswith(": text: set") for line in lines), lines
    assert any(line.endswith(": eol: lf") for line in lines), lines


@needs_bash
def test_running_the_installer_again_changes_nothing(tmp_path):
    box = Sandbox(tmp_path)
    first = box.run("--hosts", "vibe")
    before = in_launcher(box.launcher)
    second = box.run("--hosts", "vibe")

    assert first.returncode == 0 and second.returncode == 0
    assert in_launcher(box.launcher) == before
    assert "already" in second.stdout.lower()


# ---- a stopped server, and a Rex that misbehaves ----------------------------------------

@needs_bash
def test_a_stopped_server_still_gets_the_launcher_and_a_pointer(tmp_path):
    box = Sandbox(tmp_path, rex_status=3)          # `rex server status` says nothing runs
    done = box.run("--hosts", "vibe")

    assert done.returncode == 0, done.stderr
    assert box.launcher.exists()
    assert "not running" in done.stdout
    assert "TokenEconomizer dev install ready" in done.stdout


@needs_bash
def test_a_rex_that_errors_keeps_the_main_install_status(tmp_path):
    """A broken Rex must not make the TokenEconomizer install look failed -- or successful."""
    box = Sandbox(tmp_path, rex_status=127)
    done = box.run("--hosts", "vibe")

    assert done.returncode == 0, done.stderr
    assert "not running" in done.stdout
    assert box.launcher.exists()
    assert "TokenEconomizer dev install ready" in done.stdout


# ---- --dry-run, --hosts none, and a host list without Vibe ------------------------------

@needs_bash
def test_dry_run_changes_nothing_and_prints_the_rex_step(sandbox):
    done = sandbox.run("--hosts", "vibe", "--dry-run")

    assert done.returncode == 0, done.stderr
    assert not sandbox.launcher.exists()
    assert not sandbox.bin_dir.exists()
    assert "te-rex" in done.stdout
    assert sandbox.calls() == []


@needs_bash
def test_the_destructive_vibe_preset_still_prepares_the_observer(tmp_path):
    """#237's one-off mode is a Vibe install like any other: the Rex step is still reached."""
    box = Sandbox(tmp_path)
    done = box.run("--fresh-vibe")

    assert done.returncode == 0, done.stderr
    assert box.launcher.exists()
    assert "te-rex open" in done.stdout
    assert "TokenEconomizer dev install ready" in done.stdout


@needs_bash
def test_hosts_none_installs_no_rex_launcher(sandbox):
    done = sandbox.run("--hosts", "none")

    assert done.returncode == 0, done.stderr
    assert not sandbox.launcher.exists()
    assert sandbox.calls() == []


@needs_bash
def test_a_selection_without_vibe_installs_no_rex_launcher(tmp_path):
    """Rex follows Vibe: with no Vibe in the selection, the observer has nothing to watch."""
    box = Sandbox(tmp_path)
    done = box.run("--hosts", "claude")

    assert done.returncode == 0, done.stderr
    assert not box.launcher.exists()
    assert box.calls() == []


# ---- someone else's launcher at the same path -------------------------------------------

@needs_bash
def test_a_launcher_this_script_did_not_write_is_left_alone(tmp_path):
    mine = "#!/bin/sh\necho mine\n"
    box = Sandbox(tmp_path, user_file=mine)
    done = box.run("--hosts", "vibe")

    assert done.returncode == 0, done.stderr
    assert in_launcher(box.launcher) == mine
    assert "--force" in done.stdout or "--force" in done.stderr


@needs_bash
def test_force_replaces_a_launcher_this_script_did_not_write(tmp_path):
    box = Sandbox(tmp_path, user_file="#!/bin/sh\necho mine\n")
    done = box.run("--hosts", "vibe", "--force")

    assert done.returncode == 0, done.stderr
    assert "integrations/rex/te-rex" in in_launcher(box.launcher)


# ---- the installer's own vocabulary does not grow --------------------------------------

@needs_bash
def test_rex_is_not_a_host_the_installer_accepts(sandbox):
    """`--hosts` names agents; Rex is not one, and asking for it is refused as unknown."""
    done = sandbox.run("--hosts", "rex")

    assert done.returncode == 1
    assert "unknown host" in done.stderr


@needs_bash
def test_hosts_all_installs_the_launcher_when_vibe_is_found(tmp_path):
    """The ticket's other trigger: `--hosts all`, with Vibe among the agents on PATH."""
    box = Sandbox(tmp_path)
    vibe = tmp_path / "fakebin" / "vibe"
    vibe.write_text("#!/bin/sh\nexit 0\n")
    vibe.chmod(0o755)
    done = box.run("--hosts", "all")

    assert done.returncode == 0, done.stderr
    assert box.launcher.exists()
    assert "te-rex open" in done.stdout
