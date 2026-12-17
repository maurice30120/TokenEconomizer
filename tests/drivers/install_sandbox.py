"""A throwaway checkout, and the environment `scripts/install-dev.sh` runs in.

`scripts/install-dev.sh` writes to the person's machine: their `.venv`, `~/.local/bin/te`, the
Vibe plugin directory and, with `--fresh-vibe`, their learning state. A test for it therefore
runs the real script -- copied into a temporary "checkout" -- with every one of those
destinations redirected into `tmp_path`, and with two stand-ins so that nothing slow, networked
or destructive happens:

  * `.venv/bin/python` is a shell script that answers the two probes the installer makes (`pip
    install`, the dependency import), runs the checkout's own `scripts/build_plugin.py` for the
    Vibe bundle, and hands anything else to the interpreter running the tests;
  * `scripts/build_plugin.py` is ours, not the repository's: it writes a minimal but *valid*
    Vibe bundle, or the malformed one a given test asked for, without Tree-sitter, a copy of the
    package or a build of the other hosts' bundles.

What is under test is the installer's own behaviour: where it stages, what it validates, what it
switches, what it restores, what it refuses and what it prints. `STUB_BUILD` selects the bundle
the fake build writes (`ok`, `fail`, `wrong-hooks`, `duplicate-hooks`, `no-hooks`,
`no-hook-script`, `no-lib`).

`InstallSandbox(tmp_path, venv=False)` models the other machine: a checkout with no `.venv` yet,
where `--dry-run` must still preview the reset instead of needing an interpreter it has not
created. The checkout then holds a link to this repository's package, because that is the code
under test.
"""
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))

# The five hook events a native Vibe package registers (`plugin/vibe/ai.mistral.vibe/hooks.toml`).
HOOK_TYPES = ("session_start", "pre_agent", "post_tool", "post_agent", "session_end")

_FAKE_BUILD = '''\
"""A stand-in for `scripts/build_plugin.py`: a minimal Vibe bundle, or a broken one."""
import json
import os
import sys

args = sys.argv[1:]
if "--vibe" not in args or "--out" not in args:
    sys.stderr.write("stub build: expected --vibe --out DIR, got %r\\n" % (args,))
    raise SystemExit(3)
out = args[args.index("--out") + 1]
mode = os.environ.get("STUB_BUILD", "ok")
if mode == "fail":
    sys.stderr.write("stub build: refusing to build\\n")
    raise SystemExit(1)
plugin = os.path.join(out, "tokeneconomizer")
os.makedirs(os.path.join(plugin, "ai.mistral.vibe"), exist_ok=True)
os.makedirs(os.path.join(plugin, "scripts"), exist_ok=True)
os.makedirs(os.path.join(plugin, "lib", "tokeneconomizer", "plugin"), exist_ok=True)
with open(os.path.join(plugin, "plugin.json"), "w", encoding="utf-8") as fh:
    json.dump({"name": "tokeneconomizer", "version": "0.0.0",
               "extensions": {"ai.mistral.vibe": {"schemaVersion": 1}}}, fh, indent=2)
if mode != "no-hooks":
    with open(os.path.join(plugin, "ai.mistral.vibe", "hooks.toml"), "w", encoding="utf-8") as fh:
        names = ["session_start", "pre_agent", "post_tool", "post_agent", "session_end"]
        if mode == "wrong-hooks":
            names = names[:1]
        elif mode == "duplicate-hooks":
            names = ["session_start"] * len(names)
        for name in names:
            fh.write('[[hooks]]\\ntype = "%s"\\ncommand = \\'sh "${PLUGIN_ROOT}/scripts/te-hook" '
                     "--host vibe'\\n\\n" % name)
if mode != "no-hook-script":
    hook = os.path.join(plugin, "scripts", "te-hook")
    with open(hook, "w", encoding="utf-8") as fh:
        fh.write("#!/bin/sh\\nexit 0\\n")
    os.chmod(hook, 0o755)
if mode != "no-lib":
    with open(os.path.join(plugin, "lib", "tokeneconomizer", "plugin", "hook.py"), "w",
              encoding="utf-8") as fh:
        fh.write("# stand-in\\n")
with open(os.path.join(plugin, "BUILD"), "w", encoding="utf-8") as fh:
    fh.write(os.environ.get("STUB_BUILD_STAMP", "stamp") + "\\n")
'''


def _quote(text):
    import shlex
    return shlex.quote(str(text))


class InstallSandbox:
    """One throwaway checkout, and the environment `scripts/install-dev.sh` runs in."""

    def __init__(self, tmp_path, *, build="ok", venv=True):
        self.tmp_path = tmp_path
        self.root = tmp_path / "checkout"
        (self.root / "scripts").mkdir(parents=True)
        (self.root / "plugin" / "scripts").mkdir(parents=True)
        shutil.copy2(os.path.join(REPO, "scripts", "install-dev.sh"),
                     self.root / "scripts" / "install-dev.sh")
        (self.root / "scripts" / "build_plugin.py").write_text(_FAKE_BUILD, encoding="utf-8")
        (self.root / "pyproject.toml").write_text(
            '[project]\nname = "tokeneconomizer"\nversion = "0.0.0"\n', encoding="utf-8")
        te = self.root / "plugin" / "scripts" / "te"
        te.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        te.chmod(0o755)
        self.build = build
        self.real_python = sys.executable

        venv_bin = self.root / ".venv" / "bin"
        if venv:
            venv_bin.mkdir(parents=True)
            stub = venv_bin / "python"
            stub.write_text(
                "#!/bin/sh\n"
                f"real={_quote(self.real_python)}\n"
                f"core={_quote(REPO)}\n"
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
                'exec "$real" "$@"\n', encoding="utf-8")
            stub.chmod(0o755)
        else:
            # A clean machine: no environment yet, so nothing may depend on one. The checkout
            # still has to reach the code under test, which is what an editable install does
            # for a real one.
            (self.root / "tokeneconomizer").symlink_to(os.path.join(REPO, "tokeneconomizer"),
                                                       target_is_directory=True)

        self.home = tmp_path / "home"
        self.home.mkdir(exist_ok=True)
        self.bin_dir = tmp_path / "bin"
        self.vibe_home = tmp_path / "vibe home"          # a space: paths must survive one
        self.plugins = self.vibe_home / "plugins"
        self.package = self.plugins / "tokeneconomizer"
        self.te_home = tmp_path / "te home"

        # The installer asks PATH for a Python 3.10+ candidate before it looks at the venv; the
        # tests' own interpreter stands in for the machine's, so a host without `python3` still
        # runs the script.
        sysbin = tmp_path / "sysbin"
        sysbin.mkdir(exist_ok=True)
        (sysbin / "python3").symlink_to(self.real_python)

        self.env = dict(os.environ)
        self.env.update({
            "HOME": str(self.home),
            "TE_BIN_DIR": str(self.bin_dir),
            "VIBE_HOME": str(self.vibe_home),
            "VIBE_PLUGIN_DIR": str(self.plugins),
            "TOKENECONOMIZER_HOME": str(self.te_home),
            "TMPDIR": str(tmp_path),
            "STUB_BUILD": build,
            "PATH": os.pathsep.join([str(sysbin), "/usr/bin", "/bin",
                                     "/usr/sbin", "/sbin"]),
        })
        for leftover in ("TE_PYTHON", "TE_HOST", "TE_DISABLE", "PYTHONPATH",
                         "VIBE_MARKETPLACE", "STUB_BUILD_STAMP", "TE_VIBE_SIDECALL"):
            self.env.pop(leftover, None)

    # ---- running it --------------------------------------------------------------------
    def run(self, *args, timeout=180, env=None):
        """Run the checkout's installer with these arguments."""
        full = dict(self.env)
        full.update(env or {})
        return subprocess.run([str(self.root / "scripts" / "install-dev.sh"), *args],
                              capture_output=True, text=True, env=full, timeout=timeout,
                              cwd=str(self.root))

    # ---- looking at what it left -------------------------------------------------------
    def tree(self, path=None):
        """Every file under `path` (default: the plugin directory), with its size."""
        base = self.plugins if path is None else path
        out = {}
        for dirpath, _dirnames, filenames in os.walk(str(base)):
            for name in filenames:
                full = os.path.join(dirpath, name)
                out[os.path.relpath(full, str(base))] = os.path.getsize(full)
        return out

    def entries(self, path=None):
        """The directory's own entries, sorted: staging and backups would show up here."""
        base = self.plugins if path is None else path
        try:
            return sorted(os.listdir(str(base)))
        except FileNotFoundError:
            return []

    def read(self, relative, path=None):
        base = self.package if path is None else path
        with open(os.path.join(str(base), relative), encoding="utf-8") as fh:
            return fh.read()

    def build_marker(self):
        """The stamp the fake build wrote, when the installed package has one."""
        try:
            return self.read("BUILD").strip()
        except FileNotFoundError:
            return None
