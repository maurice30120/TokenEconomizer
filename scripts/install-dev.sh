#!/usr/bin/env bash
# TokenEconomizer -- install this checkout for local development, on every agent it finds.
#
#   scripts/install-dev.sh [--hosts all|LIST|none] [--source DIR] [--force] [--dry-run] [--help]
#
# Re-runnable. Run it from the checkout you want to test -- the clone or a worktree -- then
# start a new session in the agent you want to try:
#
#   1. creates or refreshes `.venv` beside the checkout, with the package installed editable;
#   2. writes the `te` command line to ~/.local/bin/te, pointing at this checkout and running
#      under that environment (TE_BIN_DIR overrides the directory);
#   3. points each agent you name -- by default every one this script finds on PATH -- at this
#      checkout: Claude Code, Codex, the Copilot CLI, Pi, Vibe, opencode, Cursor, Grok, Droid
#      and Antigravity.
#
# `all` means every supported agent present on PATH. `--hosts none` does only steps 1 and 2,
# for `te` alone. `te doctor` checks the result from a repository.
set -euo pipefail

usage() {
  cat <<'HELP'
Usage: scripts/install-dev.sh [--hosts all|LIST|none] [--source DIR] [--force] [--dry-run]

Install the checkout this script belongs to, for local development:
  - .venv beside the checkout, package installed editable;
  - `te` in ~/.local/bin (override: TE_BIN_DIR), under that environment;
  - each named agent pointed at the checkout.

Options:
  --hosts LIST   agents to update: all, none, or a comma-separated list of
                 claude, codex, copilot, pi, vibe, opencode, cursor, grok, droid, agy
                 (default: all -- every supported agent found on PATH)
  --source DIR   checkout to install (default: the one this script belongs to)
  --force        replace a ~/.local/bin/te this script did not write
  --dry-run      print what would run, change nothing
  -h, --help     show this help

Environment: TE_BIN_DIR (where `te` goes), VIBE_HOME (Vibe's home, default ~/.vibe),
VIBE_PLUGIN_DIR (where the Vibe package goes).

Re-run after switching branches or pulling; it only changes what differs.
HELP
}

die() { printf 'install-dev: %s\n' "$*" >&2; exit 1; }
say() { printf '%s\n' "$*"; }
warn() { printf 'install-dev: %s\n' "$*" >&2; }

SUPPORTED="claude codex copilot pi vibe opencode cursor grok droid agy"
hosts="all"
source_root=""
force=0
dry=0
while [ $# -gt 0 ]; do
  case "$1" in
    --hosts) [ $# -ge 2 ] || die "--hosts needs a value"; hosts="$2"; shift 2 ;;
    --hosts=*) hosts="${1#*=}"; shift ;;
    --source) [ $# -ge 2 ] || die "--source needs a value"; source_root="$2"; shift 2 ;;
    --source=*) source_root="${1#*=}"; shift ;;
    --force) force=1; shift ;;
    --dry-run) dry=1; shift ;;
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

# What each agent's command line is called, for the on-PATH check.
command_for() {
  case "$1" in
    cursor) echo cursor-agent ;;
    *) echo "$1" ;;
  esac
}

case "$hosts" in
  all|none) ;;
  *)
    for h in ${hosts//,/ }; do
      case " $SUPPORTED " in
        *" $h "*) ;;
        *) die "unknown host: $h (supported: $(echo "$SUPPORTED" | tr ' ' ','), none)" ;;
      esac
    done
    ;;
esac

chosen=""
if [ "$hosts" != none ]; then
  for h in $(if [ "$hosts" = all ]; then echo "$SUPPORTED"; else echo "${hosts//,/ }"; fi); do
    if [ "$hosts" = all ] && ! command -v "$(command_for "$h")" >/dev/null 2>&1; then
      warn "$(command_for "$h") is not on PATH; skipping $h"
      continue
    fi
    chosen="$chosen $h"
  done
fi

run() {
  if [ "$dry" = 1 ]; then
    printf '+ %s\n' "$*"
    return 0
  fi
  "$@"
}

# A host's own commands may refuse a second install. Tolerate that, but say so: a step that
# failed for another reason must not look like a success.
try_run() {
  local what="$1"; shift
  if [ "$dry" = 1 ]; then
    printf '+ %s\n' "$*"
    return 0
  fi
  if "$@" >/dev/null 2>&1; then
    say "  $what"
  else
    warn "$what did not run: $*"
  fi
}

build_plugin() {
  local name="$1"; shift
  if [ "$dry" = 1 ]; then
    say "+ build_plugin.py $*"
    return 0
  fi
  "$venv/bin/python" "$source_root/scripts/build_plugin.py" "$@" >/dev/null \
    || warn "$name: build_plugin.py $* failed"
}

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
if [ "$dry" = 1 ]; then
  say "+ create $venv if missing"
  say "+ $venv/bin/python -m pip install -e $source_root"
else
  if [ ! -x "$venv/bin/python" ]; then
    say "Creating $venv"
    "$python" -m venv "$venv" || die "could not create $venv (is the venv module installed?)"
  fi
  say "Installing $source_root in $venv"
  "$venv/bin/python" -m pip install --quiet --disable-pip-version-check --no-input -e "$source_root" \
    || die "pip install failed"
  "$venv/bin/python" -c 'import tree_sitter_language_pack' 2>/dev/null \
    || die "tree-sitter-language-pack is missing from $venv"
fi

# --- The `te` command line, globally ---------------------------------------

bin_dir="${TE_BIN_DIR:-$HOME/.local/bin}"
target="$bin_dir/te"
if [ -e "$target" ] || [ -L "$target" ]; then
  if ! grep -q 'install-dev.sh' "$target" 2>/dev/null && [ "$force" -ne 1 ]; then
    die "$target already exists and this script did not write it; rerun with --force to replace it"
  fi
fi
if [ "$dry" = 1 ]; then
  say "+ write $target (te -> $source_root)"
else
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
fi
case ":$PATH:" in
  *":$bin_dir:"*) ;;
  *) warn "$bin_dir is not on PATH; add it to your shell profile to run \`te\` everywhere." ;;
esac

# --- Each agent -------------------------------------------------------------

install_claude() {
  say "Claude Code: marketplace and plugin -> $source_root"
  try_run "Claude Code: marketplace added or already present" \
    claude plugin marketplace add "$source_root"
  try_run "Claude Code: plugin installed or already present" \
    claude plugin install tokeneconomizer@tokeneconomizer
}

install_codex() {
  say "Codex: marketplace and plugin -> $source_root"
  try_run "Codex: marketplace added or already present" \
    codex plugin marketplace add "$source_root"
  try_run "Codex: plugin installed or already present" \
    codex plugin add tokeneconomizer@tokeneconomizer
}

install_copilot() {
  local market state
  say "Copilot: marketplace and plugin -> $source_root"
  if [ "$dry" = 1 ]; then
    say "+ re-point the tokeneconomizer marketplace at $source_root if it points elsewhere"
    say "+ copilot plugin install tokeneconomizer@tokeneconomizer"
    return 0
  fi
  # Copilot refuses a second marketplace under the same name, so one that points at another
  # checkout (a beta build, another clone) must be removed before it can be re-pointed.
  market=$(copilot plugin marketplace list --json 2>/dev/null) || market="[]"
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
    local) say "  Copilot: marketplace already points at $source_root" ;;
    missing) try_run "Copilot: marketplace added" copilot plugin marketplace add "$source_root" ;;
    other)
      try_run "Copilot: plugin uninstalled from the other checkout" \
        copilot plugin uninstall tokeneconomizer@tokeneconomizer
      try_run "Copilot: stale marketplace removed" copilot plugin marketplace remove tokeneconomizer
      try_run "Copilot: marketplace re-pointed" copilot plugin marketplace add "$source_root"
      ;;
    *) warn "Copilot: could not read the marketplace state ($state)" ;;
  esac
  try_run "Copilot: plugin installed or already present" \
    copilot plugin install tokeneconomizer@tokeneconomizer
}

install_pi() {
  say "Pi: package -> $source_root"
  try_run "Pi: package installed or already present" pi install "$source_root"
}

install_vibe() {
  local vib_home plugins staging
  vib_home="${VIBE_HOME:-$HOME/.vibe}"
  plugins="${VIBE_PLUGIN_DIR:-$vib_home/plugins}"
  say "Vibe: native package -> $plugins/tokeneconomizer"
  if [ "$dry" = 1 ]; then
    say "+ build_plugin.py --vibe into a temporary directory, then replace $plugins/tokeneconomizer"
    return 0
  fi
  staging=$(mktemp -d "${TMPDIR:-/tmp}/te-vibe-dist.XXXXXX")
  if ! "$venv/bin/python" "$source_root/scripts/build_plugin.py" --vibe --out "$staging" >/dev/null; then
    warn "Vibe: build_plugin.py --vibe failed"
    rm -rf "$staging"
    return 0
  fi
  mkdir -p "$plugins"
  rm -rf "$plugins/tokeneconomizer"
  if cp -R "$staging/tokeneconomizer" "$plugins/tokeneconomizer"; then
    say "  Vibe: package installed"
  else
    warn "Vibe: could not copy the package into $plugins"
  fi
  rm -rf "$staging"
}

install_opencode() {
  local config_home
  config_home="${OPENCODE_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/opencode}"
  say "opencode: plugin symlink -> $config_home/plugins/tokeneconomizer.ts"
  run mkdir -p "$config_home/plugins"
  run ln -sfn "$source_root/plugin/opencode/tokeneconomizer.ts" \
    "$config_home/plugins/tokeneconomizer.ts"
}

install_cursor() {
  local dest
  dest="$HOME/.cursor/plugins/local"
  say "Cursor: package -> $dest/tokeneconomizer"
  run mkdir -p "$dest"
  build_plugin "Cursor" --out "$dest"
}

install_grok() {
  say "Grok: marketplace and plugin -> $source_root"
  try_run "Grok: marketplace added or already present" \
    grok plugin marketplace add "$source_root"
  try_run "Grok: plugin installed or already present" \
    grok plugin install tokeneconomizer --trust
}

install_droid() {
  say "Droid: package built into $source_root/dist/tokeneconomizer-droid"
  build_plugin "Droid" --droid
  try_run "Droid: marketplace added or already present" \
    droid plugin marketplace add "$source_root/dist/tokeneconomizer-droid"
  try_run "Droid: plugin installed or already present" \
    droid plugin install tokeneconomizer@tokeneconomizer-droid --scope user
}

install_agy() {
  say "Antigravity: package built into $source_root/dist/marketplace"
  build_plugin "Antigravity" --out "$source_root/dist/marketplace"
  try_run "Antigravity: plugin installed" \
    agy plugin install "$source_root/dist/marketplace/tokeneconomizer"
}

# --- Rex observer (optional, and entirely peripheral) -----------------------
# Rex is NOT a TokenEconomizer host: it is not in SUPPORTED and `--hosts` never names it. It gets a
# launcher only, only after the normal install, only when Vibe was installed and `rex` is on PATH,
# and only while `integrations/rex/` is part of the checkout -- deleting that directory is what
# removes the feature, and this function then says so and returns. Nothing here starts a server,
# opens a pane or writes Rex's own configuration (ticket #238).
install_rex() {
  local rex_dir="$source_root/integrations/rex"
  local launcher="$bin_dir/te-rex"

  if [ ! -d "$rex_dir" ]; then
    say "Rex: integrations/rex/ is not part of this checkout; the Rex observer is skipped"
    return 0
  fi
  if ! command -v rex >/dev/null 2>&1; then
    say "Rex: not detected on PATH; the Rex observer is skipped (TokenEconomizer is unaffected)"
    return 0
  fi
  if [ "$dry" = 1 ]; then
    say "+ write $launcher (te-rex -> $rex_dir/te-rex), if it needs writing"
    say "+ rex server status --autostart=false (read only: no server is started)"
    return 0
  fi
  if [ -e "$launcher" ] || [ -L "$launcher" ]; then
    if ! grep -q 'integrations/rex/te-rex' "$launcher" 2>/dev/null && [ "$force" -ne 1 ]; then
      warn "Rex: $launcher exists and this script did not write it; left untouched (rerun with --force to replace it)"
      rex_where
      return 0
    fi
  fi
  if action=$(write_rex_launcher "$rex_dir/te-rex" "$launcher"); then
    case "$action" in
      unchanged) say "  Rex: observer launcher already up to date -> $launcher" ;;
      *) say "  Rex: observer launcher -> $launcher" ;;
    esac
  else
    warn "  Rex: could not write $launcher; the TokenEconomizer install itself is unaffected"
    return 0
  fi
  rex_where
}

# The launcher is written the way `te` is, through the environment's own Python: a path with a
# space or a quote in it is then quoted once, where it is written.
write_rex_launcher() {
  local inner="$1" target="$2"
  mkdir -p "$(dirname -- "$target")" || return 1
  "$venv/bin/python" - "$inner" "$target" <<'PY' || return 1
import os
import shlex
import sys

inner, target = sys.argv[1:3]
body = ("#!/bin/sh\n"
        "# Written by TokenEconomizer scripts/install-dev.sh: the Rex observer launcher for this\n"
        "# checkout. Everything Rex lives in integrations/rex/: delete that directory to remove\n"
        "# the feature. Nothing here starts a server or a watcher.\n"
        'exec %s "$@"\n' % shlex.quote(inner))
try:
    with open(target, encoding="utf-8", newline="") as fh:
        if fh.read() == body:
            print("unchanged")
            raise SystemExit
except FileNotFoundError:
    pass
tmp = target + ".tmp"
with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
    fh.write(body)
os.chmod(tmp, 0o755)
os.replace(tmp, target)
print("written")
PY
}

# Installed or not, say how the view is opened later: `rex server status` is only ever asked, with
# `--autostart=false` -- its default is to START a server, and this script never does.
rex_where() {
  local asked=""
  if asked=$(rex server status --autostart=false 2>/dev/null); then
    say "  Rex: server running -- open the panel with \`te-rex open\` (no focus is taken)"
  else
    say "  Rex: server not running -- start it yourself (\`rex server start\`), then \`te-rex open\`"
  fi
  say "  Rex: or watch in any terminal, without Rex: \`te-rex watch\`"
}

# --- Dispatch ---------------------------------------------------------------

for host in $chosen; do
  "install_$host"
done

# The single conditional call the Rex observer gets from here (#238): it follows a Vibe install,
# and `install_rex` returns at once when the integration is gone or Rex is not on PATH.
case " $chosen " in
  *" vibe "*) install_rex ;;
esac

# --- Summary ----------------------------------------------------------------

say ""
say "TokenEconomizer dev install ready"
say "  checkout  $source_root"
if git -C "$source_root" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  say "  revision  $(git -C "$source_root" rev-parse --abbrev-ref HEAD) @ $(git -C "$source_root" rev-parse --short HEAD)"
fi
if [ "$dry" = 1 ]; then
  say "  (dry run: nothing changed)"
fi
say "  python    $venv/bin/python"
say "  command   $target"
say "  agents   ${chosen:-none}"
say ""
say "Start a new session in a repository, then check with \`te --host <agent> status\`."
say "Run \`te doctor\` from the same repository to check the installation."
