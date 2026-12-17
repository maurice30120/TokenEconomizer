"""`scripts/install-dev.sh`: the Vibe bundle it installs, and what it does when that fails.

The installer had no test at all before this file. What it is trusted with now: a staging
directory inside the plugin directory, a validated tree before anything is switched, the
previous package kept aside and put back if the build, the copy or the verification after the
switch fails, a non-zero exit with a real message instead of a cheerful "dev install ready", a
`--dry-run` that changes nothing, paths with a space in them, and a normal reinstall that never
touches what the person has learned.

Every run happens in a throwaway checkout with HOME, TE_BIN_DIR, VIBE_HOME, VIBE_PLUGIN_DIR,
TOKENECONOMIZER_HOME and TMPDIR redirected into `tmp_path`; see `tests/drivers/install_sandbox.py`.
"""
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from drivers.install_sandbox import HOOK_TYPES, InstallSandbox  # noqa: E402
from drivers.learning_state import seed_learning_state  # noqa: E402

needs_bash = pytest.mark.skipif(not os.path.exists("/bin/sh"), reason="needs a POSIX sh")


@pytest.fixture
def box(tmp_path):
    return InstallSandbox(tmp_path)


def hooks_toml(sandbox):
    return sandbox.read(os.path.join("ai.mistral.vibe", "hooks.toml"))


# ---- a valid install ---------------------------------------------------------------------

@needs_bash
def test_a_vibe_install_lands_a_validated_package_where_vibe_loads_it(box):
    done = box.run("--hosts", "vibe")

    assert done.returncode == 0, done.stderr
    assert box.package.is_dir()
    assert (box.package / "plugin.json").is_file()
    assert (box.package / "scripts" / "te-hook").is_file()
    assert (box.package / "lib" / "tokeneconomizer" / "plugin" / "hook.py").is_file()
    registered = [line for line in hooks_toml(box).splitlines() if line.startswith("type = ")]
    assert len(registered) == len(HOOK_TYPES), registered
    # Nothing but the package is left in the plugin directory: no staging, no backup.
    assert box.entries() == ["tokeneconomizer"], box.entries()


@needs_bash
def test_the_install_summarises_each_component_and_the_commands_that_verify_it(box):
    done = box.run("--hosts", "vibe")

    assert done.returncode == 0, done.stderr
    out = done.stdout
    assert "TokenEconomizer dev install ready" in out
    assert "checkout" in out and str(box.root) in out
    assert "vibe" in out
    assert str(box.package) in out, "the summary says where the Vibe package went"
    assert "5 hooks" in out, "and what the bundle registers"
    assert "0.0.0" in out, "and the version Vibe will see"
    assert "te --host vibe status" in out
    assert "te doctor" in out


@needs_bash
def test_five_copies_of_one_hook_event_are_not_five_hooks(tmp_path):
    """The check means "all five events", not "five lines".

    A bundle that registers `session_start` five times starts sessions and never folds: it
    loads, it never learns. Counting `[[hooks]]` happened to catch the single-hook bundle and
    missed this one entirely.
    """
    box = InstallSandbox(tmp_path)
    assert box.run("--hosts", "vibe").returncode == 0
    before = box.tree()

    done = box.run("--hosts", "vibe", env={"STUB_BUILD": "duplicate-hooks"})

    assert done.returncode != 0, done.stdout
    assert "pre_agent" in done.stderr, "the event that is missing is named"
    assert "dev install ready" not in done.stdout
    assert box.tree() == before, "the previous package is untouched and still whole"
    assert box.entries() == ["tokeneconomizer"], box.entries()


def test_the_hook_events_the_installer_requires_are_the_ones_the_bundle_ships():
    """The five names live in the script; the bundle's five live in its manifest.

    If they drift, the check refuses a correct bundle -- so the list is compared with what
    `plugin/vibe/ai.mistral.vibe/hooks.toml` registers, which `build_plugin.py --vibe` copies
    verbatim into the bundle.
    """
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(here, "plugin", "vibe", "ai.mistral.vibe", "hooks.toml"),
              encoding="utf-8") as fh:
        shipped = sorted(set(re.findall(r'^type = "([a-zA-Z_]+)"', fh.read(), re.MULTILINE)))
    with open(os.path.join(here, "scripts", "install-dev.sh"), encoding="utf-8") as fh:
        script = fh.read()
    required = re.search(r'^VIBE_HOOK_EVENTS="([^"]*)"', script, re.MULTILINE).group(1).split()

    assert len(shipped) == 5, f"the bundle registers {shipped}"
    assert sorted(required) == shipped, (
        f"the installer requires {sorted(required)}, the bundle ships {shipped}")


@needs_bash
def test_a_bundle_registering_the_wrong_number_of_hooks_is_refused(tmp_path):
    """#237 asks the installer to check the five hook events, not to count them out loud.

    A bundle that registers one hook loads as a plugin with one hook: the session start happens,
    the tool calls and the fold do not, and the run still said \"dev install ready\".
    """
    box = InstallSandbox(tmp_path)
    assert box.run("--hosts", "vibe").returncode == 0
    before = box.tree()

    done = box.run("--hosts", "vibe", env={"STUB_BUILD": "wrong-hooks"})

    assert done.returncode != 0, done.stdout
    assert "hook" in done.stderr.lower() and "5" in done.stderr, done.stderr
    assert "dev install ready" not in done.stdout
    assert box.tree() == before, "the previous package is untouched and still whole"
    assert box.entries() == ["tokeneconomizer"], box.entries()


@needs_bash
def test_a_second_copy_of_the_plugin_is_pointed_out(box):
    """Two `tokeneconomizer*` directories in the plugin directory is a conflict to report -- and
    to report only: this script did not write the other one, so it neither fixes nor fails it."""
    (box.plugins / "tokeneconomizer-old").mkdir(parents=True)

    done = box.run("--hosts", "vibe")

    assert done.returncode == 0, done.stderr
    assert "tokeneconomizer-old" in done.stderr
    assert "reported, not enforced" in done.stderr, "the run says the warning is a warning"
    assert (box.plugins / "tokeneconomizer-old").is_dir(), "and left alone, not deleted"


@needs_bash
def test_a_te_that_is_not_on_path_is_said_out_loud(box):
    done = box.run("--hosts", "vibe")

    assert done.returncode == 0, done.stderr
    assert "not on PATH" in done.stderr
    assert str(box.bin_dir) in done.stderr


# ---- a build that fails ------------------------------------------------------------------

@needs_bash
def test_a_failed_build_exits_non_zero_and_says_so(tmp_path):
    box = InstallSandbox(tmp_path, build="fail")
    done = box.run("--hosts", "vibe")

    assert done.returncode != 0
    assert "dev install ready" not in done.stdout
    assert "build" in done.stderr.lower()
    assert box.entries() == [], box.entries()


@needs_bash
def test_a_failed_build_leaves_the_previous_package_exactly_as_it_was(tmp_path):
    box = InstallSandbox(tmp_path)
    assert box.run("--hosts", "vibe").returncode == 0
    before = box.tree()
    assert box.build_marker() == "stamp"

    again = box.run("--hosts", "vibe", env={"STUB_BUILD": "fail"})

    assert again.returncode != 0
    assert box.tree() == before, "the package the person had is still there, byte for byte"
    assert box.entries() == ["tokeneconomizer"], box.entries()


@needs_bash
@pytest.mark.parametrize("mode,missing", [
    ("no-hooks", "hooks.toml"),
    ("no-hook-script", "te-hook"),
    ("no-lib", "hook.py"),
])
def test_a_bundle_that_would_not_work_is_refused_before_it_replaces_anything(tmp_path, mode,
                                                                            missing):
    box = InstallSandbox(tmp_path)
    assert box.run("--hosts", "vibe").returncode == 0
    before = box.tree()

    done = box.run("--hosts", "vibe", env={"STUB_BUILD": mode})

    assert done.returncode != 0
    assert missing in done.stderr, done.stderr
    assert box.tree() == before, "the previous package is untouched and still whole"
    assert box.entries() == ["tokeneconomizer"], box.entries()


# ---- --dry-run, --hosts none, a second run -----------------------------------------------

@needs_bash
def test_dry_run_previews_the_switch_and_changes_nothing(box):
    done = box.run("--hosts", "vibe", "--dry-run")

    assert done.returncode == 0, done.stderr
    assert not box.plugins.exists()
    assert not box.vibe_home.exists()
    assert not box.bin_dir.exists()
    assert "build_plugin.py --vibe" in done.stdout
    assert "validated" in done.stdout or "validate" in done.stdout
    assert "(dry run: nothing changed)" in done.stdout


@needs_bash
def test_hosts_none_installs_no_package_and_no_setting(box):
    done = box.run("--hosts", "none")

    assert done.returncode == 0, done.stderr
    assert not box.plugins.exists()
    assert not box.te_home.exists()


@needs_bash
def test_a_second_install_converges_and_touches_no_learning_state(box):
    seeded = seed_learning_state(box.te_home)
    first = box.run("--hosts", "vibe")
    after_first = box.tree()
    second = box.run("--hosts", "vibe")

    assert first.returncode == 0 and second.returncode == 0, first.stderr + second.stderr
    assert box.tree() == after_first, "re-running it installs the same package"
    for name, path in seeded["gone"].items():
        assert os.path.exists(path), f"a reinstall does not touch what was learned ({name})"
    for name, path in seeded["kept"].items():
        assert os.path.exists(path), name
    assert not (box.te_home / "hosts" / "vibe" / "config.json").exists(), (
        "a normal reinstall forces no setting on")


# ---- paths with a space in them ----------------------------------------------------------

@needs_bash
def test_a_destination_with_a_space_in_it_works(tmp_path):
    box = InstallSandbox(tmp_path)
    spaced = tmp_path / "a plugin dir"
    box.plugins = spaced
    box.package = spaced / "tokeneconomizer"
    box.env["VIBE_PLUGIN_DIR"] = str(spaced)

    done = box.run("--hosts", "vibe")

    assert done.returncode == 0, done.stderr
    assert (spaced / "tokeneconomizer" / "plugin.json").is_file()
    assert sorted(os.listdir(str(spaced))) == ["tokeneconomizer"], os.listdir(str(spaced))


@needs_bash
def test_a_source_checkout_with_a_space_in_it_works(tmp_path):
    box = InstallSandbox(tmp_path)
    moved = tmp_path / "my checkout"
    os.rename(str(box.root), str(moved))
    box.root = moved

    done = box.run("--hosts", "vibe")

    assert done.returncode == 0, done.stderr
    assert box.build_marker() == "stamp"


# ---- Rex stays peripheral (#238) ---------------------------------------------------------

@needs_bash
def test_without_the_observer_in_the_checkout_the_vibe_install_still_succeeds(box):
    done = box.run("--hosts", "vibe")

    assert done.returncode == 0, done.stderr
    assert "Rex" in done.stdout and "skipped" in done.stdout


# ---- --fresh-vibe: the one destructive preset (#237) -------------------------------------

def previewed(path, out, root):
    """Does the preview name this seeded file, or the directory that takes it?"""
    parts = os.path.relpath(path, str(root)).split(os.sep)
    return any(os.sep.join(parts[:i]) in out for i in range(len(parts), 3, -1))


def saved_settings(box):
    path = box.te_home / "hosts" / "vibe" / "config.json"
    with open(str(path), encoding="utf-8") as fh:
        return json.load(fh)


@needs_bash
def test_fresh_vibe_is_named_as_destructive_in_its_help(box):
    done = box.run("--help")

    assert done.returncode == 0
    assert "--fresh-vibe" in done.stdout
    assert "destroy" in done.stdout.lower() or "delete" in done.stdout.lower()
    assert "--dry-run" in done.stdout


@needs_bash
def test_fresh_vibe_clears_every_known_vibe_repository_and_installs(box):
    first = seed_learning_state(box.te_home, key="one-aaaaaaaaaa", label="owner/one")
    second = seed_learning_state(box.te_home, key="two-bbbbbbbbbb", label="owner/two")

    done = box.run("--fresh-vibe")

    assert done.returncode == 0, done.stderr
    for seed in (first, second):
        assert [name for name, path in seed["gone"].items() if os.path.exists(path)] == []
        for name, path in seed["kept"].items():
            assert os.path.exists(path), name
    assert box.package.is_dir(), "and the package is installed in the same run"


@needs_bash
def test_fresh_vibe_turns_both_memories_on_for_vibe_only(box):
    done = box.run("--fresh-vibe")

    assert done.returncode == 0, done.stderr
    assert saved_settings(box) == {"enabled": True, "shadow": False, "code_memory": True,
                                  "microskills": "envfacts+distiller"}
    assert not (box.te_home / "config.json").exists(), "the global file is not written"
    assert not (box.te_home / "repos").exists(), "no repository's shared settings are forced"
    assert "vibe_sidecall" not in saved_settings(box), "a paid call waits for a person's check"
    assert "vibe_sidecall" in done.stdout, "and the run says which step is left"
    assert ("microskills=envfacts+distiller code_memory=true shadow=false enabled=true"
            in done.stdout), "the run prints what the plugin resolved, not what it asked for"


@needs_bash
def test_fresh_vibe_reports_what_vibe_resolves_instead_of_the_claim(box):
    """#237 asks to \"vérifier `shadow=off`, `enabled=true` et l'état effectif\".

    A line that repeats what the preset asked for hides the one case worth catching: an
    environment variable outranks the file it just wrote, so the memories are not on at all.
    """
    done = box.run("--fresh-vibe", env={"TE_CODE_MEMORY": "off"})

    assert done.returncode != 0, done.stdout
    said = done.stdout + done.stderr
    assert "code_memory=false" in said, "the value Vibe resolves is printed"
    assert "code_memory=on" not in done.stdout, "and the claim it contradicts is not"
    assert "TE_CODE_MEMORY" in said, "with the reason it differs"


@needs_bash
def test_fresh_vibe_dry_run_previews_and_changes_nothing(box):
    seed = seed_learning_state(box.te_home)

    done = box.run("--fresh-vibe", "--dry-run")

    assert done.returncode == 0, done.stderr
    assert [name for name, path in seed["gone"].items() if os.path.exists(path)] == \
        list(seed["gone"]), "a dry run deletes nothing"
    assert not box.plugins.exists()
    assert not (box.te_home / "hosts" / "vibe" / "config.json").exists()
    for path in seed["gone"].values():
        assert previewed(path, done.stdout, box.te_home), path
    assert "dry run" in done.stdout


@needs_bash
def test_the_dry_run_previews_the_reset_on_a_checkout_with_no_venv_yet(tmp_path):
    """The first run on a clean machine: `--dry-run` creates no environment, so the preview may
    not need the interpreter that environment would hold. It still has to name the paths and the
    settings, which is the whole point of asking for one."""
    box = InstallSandbox(tmp_path, venv=False)
    seed = seed_learning_state(box.te_home)

    done = box.run("--fresh-vibe", "--dry-run")

    assert done.returncode == 0, done.stdout + done.stderr
    assert not (box.root / ".venv").exists(), "a dry run creates no environment"
    for path in seed["gone"].values():
        assert previewed(path, done.stdout, box.te_home), path
    assert "config set --for-host microskills=on code_memory=on shadow=off enabled=on" in done.stdout
    assert not box.plugins.exists()
    assert not (box.te_home / "hosts" / "vibe" / "config.json").exists(), \
        "and it writes no setting"


@needs_bash
def test_fresh_vibe_on_a_machine_that_has_never_learned_anything_installs(box):
    """No state root is not a scope to reset, and it is not a failure either: the preset says
    what it found and installs. The reset itself refuses that same state (see
    `test_reset_learning`), because a mistyped `TOKENECONOMIZER_HOME` looks exactly like it."""
    assert not box.te_home.exists()

    done = box.run("--fresh-vibe")

    assert done.returncode == 0, done.stderr
    assert "nothing to reset" in done.stdout
    assert box.package.is_dir(), "and the package is installed"
    assert saved_settings(box)["code_memory"] is True


@needs_bash
def test_fresh_vibe_refuses_a_selection_that_names_another_agent(box):
    done = box.run("--fresh-vibe", "--hosts", "claude")

    assert done.returncode != 0
    assert "Vibe only" in done.stderr
    assert not box.plugins.exists()


@needs_bash
def test_a_refused_blank_slate_installs_nothing(box):
    """A fold is running: the preset stops before it changes anything, the plugin included.

    "Nothing" means the learning state and the Vibe package: the environment and the `te`
    command line run before the reset, so a refusal leaves those refreshed, and the message says
    so instead of claiming the machine is untouched.
    """
    seed = seed_learning_state(box.te_home)
    from tokeneconomizer.plugin.store import Store

    with Store(seed["store"]).locked("fold", timeout=0):
        done = box.run("--fresh-vibe")

    assert done.returncode != 0
    assert "fold" in done.stdout
    assert "nothing was installed" not in done.stderr, "that claim was never true"
    assert "was refused" in done.stderr, done.stderr
    assert "nothing was learned or deleted" in done.stderr, done.stderr
    assert "environment" in done.stderr and "command line" in done.stderr, done.stderr
    assert [name for name, path in seed["gone"].items() if os.path.exists(path)] == \
        list(seed["gone"]), "a refusal deletes nothing"
    assert not box.plugins.exists(), "and the package is not switched in either"
    assert not (box.te_home / "hosts" / "vibe" / "config.json").exists()


@needs_bash
def test_a_blank_slate_that_stopped_half_way_is_not_called_a_refusal(box):
    """The other outcome (#2): the deletion started and did not finish.

    The first repository is cleared and the second's `sessions/` cannot be emptied, so learning
    *was* deleted -- the message may not say otherwise, and it may not pretend the run refused.
    It has to name the rerun that finishes the job, which the same preset then does.
    """
    if getattr(os, "geteuid", lambda: 1)() == 0:
        pytest.skip("this account writes every directory")
    first = seed_learning_state(box.te_home, key="one-aaaaaaaaaa", label="owner/one")
    second = seed_learning_state(box.te_home, key="two-bbbbbbbbbb", label="owner/two")
    sessions = os.path.dirname(second["gone"]["session"])
    os.chmod(sessions, 0o500)
    try:
        done = box.run("--fresh-vibe")
    finally:
        os.chmod(sessions, 0o700)

    assert done.returncode != 0
    assert "stopped part-way" in done.stderr, done.stderr
    assert "refused" not in done.stderr.lower(), done.stderr
    assert "nothing was learned or deleted" not in done.stderr, done.stderr
    assert [name for name, path in first["gone"].items() if os.path.exists(path)] == [], \
        "the first repository really was cleared"
    assert os.path.exists(second["gone"]["session"]), "and the second stopped half way"
    assert not box.plugins.exists(), "no agent was installed"

    again = box.run("--fresh-vibe")

    assert again.returncode == 0, again.stderr
    for seed in (first, second):
        assert [name for name, path in seed["gone"].items() if os.path.exists(path)] == [], \
            "the preset finishes the deletion that stopped"
    assert box.package.is_dir(), "and installs"
