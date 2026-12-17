"""Fixtures for the Rex observer's own tests.

Everything under `integrations/rex/` is peripheral: the repository's normal suite (`pytest tests`)
never imports this directory, and these tests never write outside `tmp_path`. They are run
explicitly, from the checkout root:

    PYTHONPATH=. python -m pytest integrations/rex/tests -q
"""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REX = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(REX))
for path in (ROOT, REX):
    if path not in sys.path:
        sys.path.insert(0, path)


def fact(fid, claim="A mechanism.", rev=1, path="tokeneconomizer/plugin/store.py",
         symbol="Store.read", state="ACTIVE"):
    """One Code Memory as the stock file holds it, in the shape `te` writes.

    Only what the observer reads is filled in: the spec's id, claim, revision and proofs (the
    files and symbols it covers), and the lifecycle state. The proofs' hashes are opaque here --
    the observer never shows or compares them.
    """
    return {"spec": {"id": fid, "claim": claim, "injection": claim, "rev": rev,
                     "proof": [{"kind": "symbol", "path": path, "symbol": symbol,
                                "sha256": "0" * 64}],
                     "provenance": {"sources": [{"path": path, "session": "s0",
                                                 "symbol": symbol}]}},
            "life": {"state": state}}


def stock(**facts):
    """A stock document holding the given `id=fact(...)` entries."""
    return {"repo": "owner/repo", "now": len(facts), "facts": dict(facts)}


def write_stock(path, document):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        json.dump(document, fh, indent=2, sort_keys=True)
    return path


def append_events(path, *events):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="") as fh:
        for event in events:
            fh.write(json.dumps(event, sort_keys=True) + "\n")
    return path


def injection(fid, at=1000.0, signal="Store.read", trigger="tool", session="sess-1", **extra):
    """A `code_memory` event exactly as `LiveController._log` writes it (see the core)."""
    event = dict(kind="code_memory", code_memory_id=fid, signal=signal, trigger=trigger,
                 when="after_call", read_before=False, tool="Read", at=at, session_id=session,
                 shadow=False)
    event.update(extra)      # a caller may state any field differently, shadow included
    return event


@pytest.fixture
def paths(tmp_path):
    """The two files the observer watches, in a temporary state directory."""
    return {"events": str(tmp_path / "events.jsonl"),
            "stock": str(tmp_path / "mechanisms" / "code_memory_state" / "owner__repo.json")}


# ---- a throwaway install, for the installer tests ------------------------------------------
#
# `scripts/install-dev.sh` is the one file outside this directory that #238 touches, so its Rex
# step is exercised against a real run of it -- with every directory it could write to redirected
# into a temp dir, a fake `rex` on PATH recording its arguments, and a stand-in for the checkout's
# venv Python so no pip install and no plugin build happen here.


class Sandbox:
    """One throwaway checkout, and the environment `scripts/install-dev.sh` runs in."""

    def __init__(self, tmp_path, *, with_rex=True, with_integration=True, rex_status=0,
                 user_launcher=None, user_file=None):
        import shutil
        import subprocess
        import sys as _sys

        self.subprocess = subprocess
        self.root = tmp_path / "checkout"
        (self.root / "scripts").mkdir(parents=True)
        (self.root / "plugin" / "scripts").mkdir(parents=True)
        shutil.copy2(os.path.join(ROOT, "scripts", "install-dev.sh"),
                     self.root / "scripts" / "install-dev.sh")
        (self.root / "pyproject.toml").write_text('[project]\nname = "tokeneconomizer"\n'
                                                  'version = "0.0.0"\n')
        te = self.root / "plugin" / "scripts" / "te"
        te.write_text("#!/bin/sh\nexit 0\n")
        te.chmod(0o755)
        self.real_python = _sys.executable

        # A stand-in for `scripts/build_plugin.py` that writes a valid Vibe bundle: since #237 a
        # build that fails is an error, and these tests are about Rex, not about the bundle.
        (self.root / "scripts" / "build_plugin.py").write_text(_FAKE_BUILD)

        venv_bin = self.root / ".venv" / "bin"
        venv_bin.mkdir(parents=True)
        stub = venv_bin / "python"
        stub.write_text(
            "#!/bin/sh\n"
            f"real={shlex_quote(self.real_python)}\n"
            f"core={shlex_quote(ROOT)}\n"
            # The environment is this checkout's, as an editable install makes it: every
            # invocation reaches the code under test, not whichever copy is installed.
            'PYTHONPATH="$core${PYTHONPATH:+:$PYTHONPATH}"\n'
            'export PYTHONPATH\n'
            'case "$*" in\n'
            '  *"pip install"*) exit 0 ;;\n'          # installing the package is not this test
            'esac\n'
            'case "$1" in\n'
            '  -c) exit 0 ;;\n'                       # the dependency probe
            'esac\n'
            'exec "$real" "$@"\n')
        stub.chmod(0o755)

        if with_integration:
            shutil.copytree(REX, self.root / "integrations" / "rex",
                            ignore=shutil.ignore_patterns("__pycache__", "tests"))

        self.home = tmp_path / "home"
        self.home.mkdir(exist_ok=True)
        self.bin_dir = tmp_path / "bin"
        self.vibe_home = tmp_path / "vibe-home"
        self.te_home = tmp_path / "te-home"
        self.launcher = self.bin_dir / "te-rex"
        if user_file is not None:
            self.bin_dir.mkdir(parents=True, exist_ok=True)
            self.launcher.write_text(user_file)
            self.launcher.chmod(0o755)

        sysbin = tmp_path / "sysbin"
        sysbin.mkdir(exist_ok=True)
        (sysbin / "python3").symlink_to(self.real_python)
        fakebin = tmp_path / "fakebin"
        fakebin.mkdir(exist_ok=True)
        self.rex_log = tmp_path / "rex-calls.log"
        if with_rex:
            rex = fakebin / "rex"
            rex.write_text("#!/bin/sh\n"
                           f'printf "%s\\n" "$*" >> {shlex_quote(str(self.rex_log))}\n'
                           f'case "$1 $2" in "server status") exit {rex_status} ;; esac\n'
                           "exit 0\n")
            rex.chmod(0o755)

        self.env = dict(os.environ)
        self.env.update({
            "HOME": str(self.home),
            "TE_BIN_DIR": str(self.bin_dir),
            "VIBE_HOME": str(self.vibe_home),
            "VIBE_PLUGIN_DIR": str(self.vibe_home / "plugins"),
            "TOKENECONOMIZER_HOME": str(self.te_home),
            "TMPDIR": str(tmp_path),
            "PATH": os.pathsep.join([str(sysbin), str(fakebin), "/usr/bin", "/bin",
                                     "/usr/sbin", "/sbin"]),
        })
        for leftover in ("TE_PYTHON", "TE_LOCAL_VIBE"):
            self.env.pop(leftover, None)

    def run(self, *args, timeout=120):
        """Run the checkout's installer with these arguments."""
        return self.subprocess.run([str(self.root / "scripts" / "install-dev.sh"), *args],
                                   capture_output=True, text=True, env=self.env, timeout=timeout,
                                   cwd=str(self.root))

    def calls(self):
        """Every `rex` invocation the installer made, in order."""
        try:
            return [line for line in self.rex_log.read_text().splitlines() if line.strip()]
        except FileNotFoundError:
            return []


def shlex_quote(text):
    import shlex
    return shlex.quote(str(text))


def in_launcher(text):
    """Read a file the installer wrote, without creating it."""
    with open(text, encoding="utf-8") as fh:
        return fh.read()


_FAKE_BUILD = '''\
"""A stand-in for `scripts/build_plugin.py`: a minimal, valid Vibe bundle, no build of anything."""
import json
import os
import sys

args = sys.argv[1:]
out = args[args.index("--out") + 1] if "--out" in args else "."
plugin = os.path.join(out, "tokeneconomizer")
os.makedirs(os.path.join(plugin, "ai.mistral.vibe"), exist_ok=True)
os.makedirs(os.path.join(plugin, "scripts"), exist_ok=True)
os.makedirs(os.path.join(plugin, "lib", "tokeneconomizer", "plugin"), exist_ok=True)
with open(os.path.join(plugin, "plugin.json"), "w", encoding="utf-8") as fh:
    json.dump({"name": "tokeneconomizer", "version": "0.0.0"}, fh)
with open(os.path.join(plugin, "ai.mistral.vibe", "hooks.toml"), "w", encoding="utf-8") as fh:
    for name in ("session_start", "pre_agent", "post_tool", "post_agent", "session_end"):
        fh.write('[[hooks]]\\ntype = "%s"\\ncommand = \\'sh "${PLUGIN_ROOT}/scripts/te-hook" '
                 "--host vibe'\\n\\n" % name)
hook = os.path.join(plugin, "scripts", "te-hook")
with open(hook, "w", encoding="utf-8") as fh:
    fh.write("#!/bin/sh\\nexit 0\\n")
os.chmod(hook, 0o755)
with open(os.path.join(plugin, "lib", "tokeneconomizer", "plugin", "hook.py"), "w",
          encoding="utf-8") as fh:
    fh.write("# stand-in\\n")
'''
