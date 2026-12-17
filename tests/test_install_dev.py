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
import os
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
    assert "te --host vibe status" in out
    assert "te doctor" in out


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
