#!/usr/bin/env bash
# TokenEconomizer -- install this checkout for local development.
#
#   scripts/install-dev.sh [--hosts pi,copilot|none] [--source DIR] [--force] [--help]
#
# Re-runnable. Run it from the checkout you want to test -- the clone or a worktree --
# then start a new Pi or Copilot session:
#
#   1. creates or refreshes `.venv` beside the checkout, with the package installed
#      editable (dependencies included);
#   2. writes the `te` command line to ~/.local/bin/te, pointing at this checkout and
#      running under that environment (TE_BIN_DIR overrides the directory);
#   3. re-points the Pi package and the Copilot CLI plugin at this checkout, replacing
#      the ones that point at another checkout.
#
# The other agents (Claude Code, Codex, opencode, Hermes, ...) keep the steps in
# README.md: they copy the plugin on install, so this script does not manage them.
#
# `te doctor` checks the result from a repository.
set -euo pipefail

usage() {
  cat <<'HELP'
Usage: scripts/install-dev.sh [--hosts pi,copilot|none] [--source DIR] [--force]

Install the checkout this script belongs to for local development:
  - .venv beside the checkout, package installed editable;
  - `te` in ~/.local/bin (override: TE_BIN_DIR), under that environment;
  - the Pi package and the Copilot CLI plugin re-pointed at the checkout.

Options:
  --hosts LIST   hosts to update: pi, copilot, or none (default: pi,copilot)
  --source DIR   checkout to install (default: the one this script belongs to)
  --force        replace a ~/.local/bin/te this script did not write
  -h, --help     show this help

Re-run after switching branches or pulling; it only changes what differs.
HELP
}

die() { printf 'install-dev: %s\n' "$*" >&2; exit 1; }
say() { printf '%s\n' "$*"; }
warn() { printf 'install-dev: %s\n' "$*" >&2; }

hosts="pi,copilot"
source_root=""
force=0
while [ $# -gt 0 ]; do
  case "$1" in
    --hosts) [ $# -ge 2 ] || die "--hosts needs a value"; hosts="$2"; shift 2 ;;
    --hosts=*) hosts="${1#*=}"; shift ;;
    --source) [ $# -ge 2 ] || die "--source needs a value"; source_root="$2"; shift 2 ;;
    --source=*) source_root="${1#*=}"; shift ;;
    --force) force=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown argument: $1 (try --help)" ;;
  esac
done

if [ -z "$source_root" ]; then
  script_dir=$(cd -- "$(dirname -- "$0")" && pwd -P)
  source_root=$(cd -- "$script_dir/.." && pwd -P)
else
  [ -d "$source_root" ] || die "no such directory: $source_root"
  source_root=$(cd -- "$source_root" && pwd -P)
fi
[ -f "$source_root/pyproject.toml" ] || die "$source_root is not a TokenEconomizer checkout (no pyproject.toml)"
grep -q '^name = "tokeneconomizer"' "$source_root/pyproject.toml" \
  || die "$source_root is not a TokenEconomizer checkout (pyproject.toml names another package)"
[ -x "$source_root/plugin/scripts/te" ] || die "$source_root has no executable plugin/scripts/te"

for host in ${hosts//,/ }; do
  case "$host" in
    pi|copilot|none) ;;
    *) die "unknown host: $host (supported: pi, copilot, none)" ;;
  esac
done

# --- Python and environment -------------------------------------------------

python=""
for candidate in "${TE_PYTHON:-}" python3 python3.15 python3.14 python3.13 python3.12 python3.11 python3.10 python; do
  [ -n "$candidate" ] || continue
  command -v "$candidate" >/dev/null 2>&1 || continue
  "$candidate" -E -S -c 'import sys; sys.exit(sys.version_info < (3, 10))' </dev/null >/dev/null 2>&1 || continue
  python="$candidate"
  break
done
[ -n "$python" ] || die "Python 3.10 or newer is required on PATH (or set TE_PYTHON)"

venv="$source_root/.venv"
if [ ! -x "$venv/bin/python" ]; then
  say "Creating $venv"
  "$python" -m venv "$venv" || die "could not create $venv (is the venv module installed?)"
fi
say "Installing $source_root in $venv"
"$venv/bin/python" -m pip install --quiet --disable-pip-version-check --no-input -e "$source_root" \
  || die "pip install failed"
"$venv/bin/python" -c 'import tree_sitter_language_pack' 2>/dev/null \
  || die "tree-sitter-language-pack is missing from $venv"

# --- The `te` command line, globally ---------------------------------------

bin_dir="${TE_BIN_DIR:-$HOME/.local/bin}"
target="$bin_dir/te"
if [ -e "$target" ] || [ -L "$target" ]; then
  if ! grep -q 'install-dev.sh' "$target" 2>/dev/null && [ "$force" -ne 1 ]; then
    die "$target already exists and this script did not write it; rerun with --force to replace it"
  fi
fi
mkdir -p "$bin_dir"
"$venv/bin/python" - "$venv/bin/python" "$source_root/plugin/scripts/te" "$target" <<'PY'
import shlex
import sys

python, command, target = sys.argv[1:4]
with open(target + ".tmp", "w", encoding="utf-8") as fh:
    fh.write("#!/bin/sh\n")
    fh.write("# Written by TokenEconomizer scripts/install-dev.sh: the te command line for this checkout.\n")
    fh.write("TE_PYTHON=%s\n" % shlex.quote(python))
    fh.write("export TE_PYTHON\n")
    fh.write('exec %s "$@"\n' % shlex.quote(command))
PY
chmod +x "$target.tmp"
mv -f "$target.tmp" "$target"
say "Command line: $target"
case ":$PATH:" in
  *":$bin_dir:"*) ;;
  *) warn "$bin_dir is not on PATH; add it to your shell profile to run \`te\` everywhere." ;;
esac

# --- Pi ---------------------------------------------------------------------

installed_in_pi() {
  "$venv/bin/python" - "$source_root" "$HOME/.pi/agent/settings.json" check <<'PY'
import json
import os
import sys

source, settings = os.path.realpath(sys.argv[1]), os.path.expanduser(sys.argv[2])
try:
    data = json.load(open(settings, encoding="utf-8"))
except (OSError, ValueError):
    data = {}


def resolve(entry):
    if entry.startswith(("npm:", "git:")):
        return None
    path = os.path.expanduser(entry)
    if not os.path.isabs(path):
        path = os.path.join(os.path.dirname(settings), path)
    return os.path.realpath(path)


entries = [entry for entry in data.get("packages", []) if isinstance(entry, str)]
sys.exit(0 if any(resolve(entry) == source for entry in entries) else 1)
PY
}

stale_in_pi() {
  "$venv/bin/python" - "$source_root" "$HOME/.pi/agent/settings.json" stale <<'PY'
import json
import os
import sys

source, settings = os.path.realpath(sys.argv[1]), os.path.expanduser(sys.argv[2])
try:
    data = json.load(open(settings, encoding="utf-8"))
except (OSError, ValueError):
    data = {}


def resolve(entry):
    if entry.startswith(("npm:", "git:")):
        return None
    path = os.path.expanduser(entry)
    if not os.path.isabs(path):
        path = os.path.join(os.path.dirname(settings), path)
    return os.path.realpath(path)


def token_economizer(path):
    if not path:
        return False
    try:
        text = open(os.path.join(path, "pyproject.toml"), encoding="utf-8").read()
    except OSError:
        return False
    return 'name = "tokeneconomizer"' in text


entries = [entry for entry in data.get("packages", []) if isinstance(entry, str)]
for entry in entries:
    path = resolve(entry)
    if path and path != source and token_economizer(path):
        print(entry)
PY
}

install_pi() {
  if ! command -v pi >/dev/null 2>&1; then
    warn "pi is not on PATH; skipping the Pi package"
    return 0
  fi
  local entry
  while IFS= read -r entry; do
    [ -n "$entry" ] || continue
    say "Pi: removing $entry (points at another checkout)"
    pi remove "$entry" >/dev/null || die "could not remove the Pi package $entry"
  done < <(stale_in_pi)
  if installed_in_pi; then
    say "Pi: package already points at $source_root"
  else
    pi install "$source_root" >/dev/null || die "pi install failed"
    say "Pi: package -> $source_root"
  fi
}

# --- Copilot CLI ------------------------------------------------------------

install_copilot() {
  if ! command -v copilot >/dev/null 2>&1; then
    warn "copilot is not on PATH; skipping the Copilot CLI plugin"
    return 0
  fi
  local market state plugins
  market=$(copilot plugin marketplace list --json 2>/dev/null) || die "could not list Copilot marketplaces"
  state=$(TE_JSON="$market" "$venv/bin/python" - "$source_root" <<'PY'
import json
import os
import sys

source = os.path.realpath(sys.argv[1])
try:
    items = json.loads(os.environ["TE_JSON"])
except ValueError:
    print("unknown")
    raise SystemExit
market = next((item for item in items if item.get("name") == "tokeneconomizer"), None)
if not market:
    print("missing")
    raise SystemExit
origin = market.get("source", "")
path = origin[len("Local: "):] if origin.startswith("Local: ") else ""
print("local" if path and os.path.realpath(path) == source else "other")
PY
)
  case "$state" in
    local) ;;
    missing)
      copilot plugin marketplace add "$source_root" >/dev/null || die "could not add the Copilot marketplace"
      say "Copilot: marketplace -> $source_root"
      ;;
    other)
      say "Copilot: re-pointing the marketplace at $source_root"
      copilot plugin uninstall tokeneconomizer@tokeneconomizer >/dev/null 2>&1 || true
      copilot plugin marketplace remove tokeneconomizer >/dev/null 2>&1 || true
      copilot plugin marketplace add "$source_root" >/dev/null || die "could not add the Copilot marketplace"
      ;;
    *) die "could not read the Copilot marketplace state ($state)" ;;
  esac

  plugins=$(copilot plugin list --json 2>/dev/null) || die "could not list Copilot plugins"
  state=$(TE_JSON="$plugins" "$venv/bin/python" - "$source_root" <<'PY'
import json
import os
import sys

source = os.path.realpath(sys.argv[1])
try:
    items = json.loads(os.environ["TE_JSON"])
except ValueError:
    print("unknown")
    raise SystemExit
plugin = next((item for item in items
               if item.get("name") == "tokeneconomizer" and item.get("marketplace") == "tokeneconomizer"), None)
if not plugin:
    print("missing")
elif not plugin.get("enabled"):
    print("disabled")
elif not plugin.get("installedFrom") or os.path.realpath(plugin["installedFrom"]) != source:
    print("other")
else:
    print("ok")
PY
)
  case "$state" in
    ok) say "Copilot: plugin already points at $source_root" ;;
    disabled) copilot plugin enable tokeneconomizer@tokeneconomizer >/dev/null || die "could not enable the Copilot plugin" ;;
    missing) copilot plugin install tokeneconomizer@tokeneconomizer >/dev/null || die "could not install the Copilot plugin" ;;
    other)
      copilot plugin uninstall tokeneconomizer@tokeneconomizer >/dev/null 2>&1 || true
      copilot plugin install tokeneconomizer@tokeneconomizer >/dev/null || die "could not install the Copilot plugin"
      ;;
    *) die "could not read the Copilot plugin state ($state)" ;;
  esac
}

if [ -n "${hosts//none/}" ]; then
  case ",$hosts," in
    *,pi,*) install_pi ;;
  esac
  case ",$hosts," in
    *,copilot,*) install_copilot ;;
  esac
fi

# --- Summary ----------------------------------------------------------------

say ""
say "TokenEconomizer dev install ready"
say "  checkout  $source_root"
if git -C "$source_root" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  say "  revision  $(git -C "$source_root" rev-parse --abbrev-ref HEAD) @ $(git -C "$source_root" rev-parse --short HEAD)"
fi
say "  python    $venv/bin/python"
say "  command   $target"
say ""
say "Start a new session in a repository: /te status (Pi), /tokeneconomizer:status (Copilot)."
say "Run \`te doctor\` from the same repository to check the installation."
