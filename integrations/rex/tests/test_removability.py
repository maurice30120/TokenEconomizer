"""The decisive removability test (#238): delete `integrations/rex/`, and TokenEconomizer is whole.

The ticket's architecture decision is that 100% of the Rex code lives under `integrations/rex/`,
with ONE small conditional call from `scripts/install-dev.sh`. So this file checks the two halves of
that promise, against the tree as it really is:

  * no *code* outside the directory refers to it, except that one guarded call in the installer;
  * with the directory gone, the installer still installs (and skips Rex without an error), and the
    plugin's own command line still works.

A documentation mention is not a dependency -- the ticket's rule is about code ("seule modification
hors `integrations/rex/` : appel conditionnel ... de `scripts/install-dev.sh`"), so `.md` is not
scanned: `docs/ARCHITECTURE.md`, a run book or a future ADR may name the directory and its
commands, and a reader has to be able to find out where they are. A `.py`, `.sh`, `.ts` or a
config that names it is a dependency, and fails here.

A test cannot survive the deletion it tests, so the deletion is simulated: a copy of the checkout
without `integrations/rex/` runs the real installer, and the core is exercised in place.
"""
import os
import re
import shutil
import subprocess
import sys

import pytest

from conftest import REX, ROOT, Sandbox

needs_bash = pytest.mark.skipif(not os.path.exists("/bin/sh"), reason="needs a POSIX sh")

# Where a reference to the integration would be a dependency rather than documentation.
SCANNED = ("tokeneconomizer", "plugin", "tests", "experiments", "docs", "scripts")
# Code and the config that runs it. Not `.md`: see the module docstring.
SUFFIXES = (".py", ".sh", ".ts", ".json", ".toml", ".txt", ".yml", ".yaml", ".cfg", ".ini")
TOKENS = ("integrations/rex", "rex_observer", "te-rex")
# The one file outside the directory allowed to name it at all.
ALLOWED = os.path.join("scripts", "install-dev.sh")


def _references(root=ROOT):
    """Every line outside `integrations/rex/` that names the integration."""
    hits = []
    for top in SCANNED:
        for base, dirs, names in os.walk(os.path.join(root, top)):
            dirs[:] = [d for d in dirs if d not in ("__pycache__", "node_modules", ".git")]
            for name in names:
                if not name.endswith(SUFFIXES):
                    continue
                path = os.path.join(base, name)
                rel = os.path.relpath(path, root)
                if rel == ALLOWED:
                    continue
                try:
                    with open(path, encoding="utf-8", errors="replace") as fh:
                        text = fh.read()
                except OSError:
                    continue
                for number, line in enumerate(text.splitlines(), 1):
                    if any(token in line for token in TOKENS):
                        hits.append(f"{rel}:{number}: {line.strip()}")
    return hits


def test_nothing_outside_the_directory_depends_on_it():
    """The one contact is the installer's guarded call; every other *code* path is Rex-free."""
    hits = _references()
    assert hits == [], "\n".join(hits)


def test_a_code_reference_fails_the_guard_where_a_doc_mention_does_not(tmp_path):
    """The guard's own rule, on a tree built for it: code may not name the integration, docs may.

    Without this, narrowing the scan to the code suffixes would be an assertion nobody checks --
    and a run book that cannot name `te-rex` is a run book that sends a reader looking for it.
    """
    (tmp_path / "tokeneconomizer").mkdir()
    (tmp_path / "tokeneconomizer" / "leak.py").write_text(
        'OBSERVER = "integrations/rex/rex_observer.py"\n', encoding="utf-8")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "leak.sh").write_text("exec integrations/rex/te-rex\n", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "ARCHITECTURE.md").write_text("See `integrations/rex/` and `te-rex`.\n",
                                                       encoding="utf-8")

    hits = "\n".join(_references(str(tmp_path)))

    assert "leak.py" in hits, hits
    assert "leak.sh" in hits, hits
    assert "ARCHITECTURE.md" not in hits, hits


def test_the_core_package_never_imports_it():
    """The plugin package must not be able to reach Rex even by accident."""
    for base, dirs, names in os.walk(os.path.join(ROOT, "tokeneconomizer")):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in names:
            if not name.endswith(".py"):
                continue
            with open(os.path.join(base, name), encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            modules = re.findall(r"^\s*(?:from|import)\s+([\w.]+)", text, re.MULTILINE)
            assert not [m for m in modules if "rex" in m.lower()], name


# ---- with the directory gone, the installer and the plugin still work --------------------

@needs_bash
def test_the_installer_still_installs_with_the_directory_deleted(tmp_path):
    box = Sandbox(tmp_path, with_rex=True, with_integration=False)
    done = box.run("--hosts", "vibe")

    assert done.returncode == 0, done.stderr
    assert "the Rex observer is skipped" in done.stdout
    assert not box.launcher.exists()
    assert box.calls() == []
    assert "TokenEconomizer dev install ready" in done.stdout


def test_the_command_line_still_works_with_the_directory_deleted(tmp_path, monkeypatch):
    """`te status` and `te code-memory` are the core's own; Rex contributes nothing to them."""
    from tokeneconomizer.plugin import cli

    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (repo / ".git" / "config").write_text('[remote "origin"]\n\turl = '
                                          'https://github.com/acme/widget.git\n')
    monkeypatch.setenv("TOKENECONOMIZER_HOME", str(tmp_path / "te-home"))
    monkeypatch.chdir(tmp_path)

    assert cli.main(["--host", "vibe", "--cwd", str(repo), "status"]) == 0
    assert cli.main(["--host", "vibe", "--cwd", str(repo), "code-memory"]) == 0


def test_the_integration_is_not_part_of_the_distributed_package():
    """Neither the wheel nor the Vibe bundle may carry it: it is personal, not shipped."""
    with open(os.path.join(ROOT, "pyproject.toml"), encoding="utf-8") as fh:
        pyproject = fh.read()
    assert 'include = ["tokeneconomizer*"]' in pyproject
    assert "integrations" not in pyproject


def test_the_rex_directory_is_the_only_rex_code_in_the_tree():
    """The claim, stated positively: everything Rex is, is here."""
    for name in ("README.md", "rex_observer.py", "te-rex"):
        assert os.path.exists(os.path.join(REX, name)), name
