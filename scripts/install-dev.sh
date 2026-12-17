#!/usr/bin/env bash
# TokenEconomizer -- install this checkout for local development, on every agent it finds.
#
#   scripts/install-dev.sh [--hosts all|LIST|none] [--source DIR] [--force] [--dry-run]
#                          [--fresh-vibe] [--help]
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
#
# `--fresh-vibe` is the one destructive mode, and only for Vibe: it deletes every Vibe
# repository's learned state -- Micro-skills and Code Memory -- with no backup, no archive and
# no further question, installs the package, and turns both memories on for Vibe
# only. Running it is the authorisation; `--dry-run` previews it and changes nothing. No pull,
# upgrade or plain reinstall ever resets anything.
set -euo pipefail

usage() {
  cat <<'HELP'
Usage: scripts/install-dev.sh [--hosts all|LIST|none] [--source DIR] [--force] [--dry-run]
                               [--fresh-vibe]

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

Vibe only, DESTRUCTIVE, one-off:
  --fresh-vibe   delete every Vibe repository's learned state -- Micro-skills and Code
                 Memory, for every repository TokenEconomizer has seen in Vibe, with
                 NO backup, NO archive and NO question asked -- then
                 install the package and turn both memories on for Vibe alone
                 (microskills, code_memory; shadow off, enabled on). Vibe's own
                 history, your settings, other agents and every git checkout are left
                 alone. Combine with --dry-run to see every path and setting without
                 changing anything. It never runs on a pull, an upgrade or a plain
                 reinstall, and nothing about the Rex observer is reset.

Environment: TE_BIN_DIR (where `te` goes), VIBE_HOME (Vibe's home, default ~/.vibe),
VIBE_PLUGIN_DIR (where the Vibe package goes), TOKENECONOMIZER_HOME (where the learned
state lives, default ~/.tokeneconomizer).

Re-run after switching branches or pulling; it only changes what differs, and never what
was learned.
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
fresh=0
while [ $# -gt 0 ]; do
  case "$1" in
    --hosts) [ $# -ge 2 ] || die "--hosts needs a value"; hosts="$2"; shift 2 ;;
    --hosts=*) hosts="${1#*=}"; shift ;;
    --source) [ $# -ge 2 ] || die "--source needs a value"; source_root="$2"; shift 2 ;;
    --source=*) source_root="${1#*=}"; shift ;;
    --force) force=1; shift ;;
    --dry-run) dry=1; shift ;;
    --fresh-vibe) fresh=1; shift ;;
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

# `--fresh-vibe` is a Vibe preset, not a flag that can be bolted onto any selection: it deletes
# state, and it deletes one agent's.
if [ "$fresh" = 1 ]; then
  case "$hosts" in
    all|vibe) hosts=vibe ;;
    *) die "--fresh-vibe is Vibe only, and it deletes Vibe's learned state: give no --hosts, or --hosts vibe (asked for: $hosts)" ;;
  esac
fi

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

# The one launcher writer: a `#!/bin/sh` file that exports what the command needs and execs it,
# written beside its target through the environment's own Python -- so a path with a space or a
# quote is quoted once, where it is written -- and renamed into place, so a reader never sees
# half a launcher. A launcher that already says the same thing is left alone and reported
# `unchanged`, which is what makes a second run of this script change nothing.
#   $1 target, $2 the command it execs, $3 the header comment, then NAME=VALUE to export.
write_launcher() {
  local target="$1" inner="$2" note="$3"
  shift 3
  mkdir -p "$(dirname -- "$target")" || return 1
  "$venv/bin/python" - "$target" "$inner" "$note" "$@" <<'PY' || return 1
import os
import shlex
import sys

target, inner, note = sys.argv[1:4]
lines = ["#!/bin/sh"] + ["# %s" % line for line in note.split("\n")]
for pair in sys.argv[4:]:
    name, value = pair.split("=", 1)
    lines += ["%s=%s" % (name, shlex.quote(value)), "export %s" % name]
lines.append('exec %s "$@"' % shlex.quote(inner))
body = "\n".join(lines) + "\n"
try:
    with open(target, encoding="utf-8", newline="") as fh:
        if fh.read() == body:
            print("unchanged")
            raise SystemExit
except FileNotFoundError:
    pass
tmp = "%s.%d.tmp" % (target, os.getpid())
with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
    fh.write(body)
os.chmod(tmp, 0o755)
os.replace(tmp, target)
print("written")
PY
}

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
  action=$(write_launcher "$target" "$source_root/plugin/scripts/te" \
    "Written by TokenEconomizer scripts/install-dev.sh: the te command line for this checkout." \
    "TE_PYTHON=$venv/bin/python") || die "could not write $target"
  say "Command line: $target ($action)"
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

# The five hook events Vibe loads, which a bundle must register. A bundle that names one event
# five times registers one hook, not five: it starts sessions and never folds them, so this is a
# set check and not a line count.
VIBE_HOOK_EVENTS="session_start pre_agent post_tool post_agent session_end"

# The distinct hook event types a bundle's `hooks.toml` registers, one per line: anything else
# it says is Vibe's business, not this check's.
vibe_hook_types() {
  sed -n 's/^[[:space:]]*type[[:space:]]*=[[:space:]]*"\([a-zA-Z_]*\)".*/\1/p' \
    "$1/ai.mistral.vibe/hooks.toml" 2>/dev/null | sort -u
}

# How many distinct hook events that is: what the summary prints as "5 hooks".
vibe_hook_count() {
  vibe_hook_types "$1" | grep -c . || true
}

# Why a built bundle is not one Vibe can load, or nothing when it is. Vibe reads the package
# `plugin.json` names, the five hook events `hooks.toml` registers and the hook script and the
# library they run: a bundle missing any of them loads as nothing or as half a plugin, so it is
# never switched in.

vibe_bundle_problem() {
  local bundle="$1" hooks missing
  [ -d "$bundle" ] || { printf 'the built bundle is missing'; return 1; }
  [ -f "$bundle/plugin.json" ] || { printf 'plugin.json is missing'; return 1; }
  grep -q '"tokeneconomizer"' "$bundle/plugin.json" 2>/dev/null \
    || { printf 'plugin.json does not name tokeneconomizer'; return 1; }
  [ -f "$bundle/ai.mistral.vibe/hooks.toml" ] \
    || { printf 'ai.mistral.vibe/hooks.toml is missing'; return 1; }
  grep -q 'scripts/te-hook' "$bundle/ai.mistral.vibe/hooks.toml" 2>/dev/null \
    || { printf 'hooks.toml registers no scripts/te-hook'; return 1; }
  for missing in $VIBE_HOOK_EVENTS; do
    vibe_hook_types "$bundle" | grep -qx "$missing" \
      || { printf 'hooks.toml registers no `%s` hook event; Vibe loads all 5 (%s)' \
             "$missing" "$VIBE_HOOK_EVENTS"; return 1; }
  done
  hooks=$(vibe_hook_count "$bundle")
  [ "$hooks" = 5 ] \
    || { printf 'hooks.toml registers %s distinct hook event type(s), and Vibe loads five' \
           "${hooks:-0}"; return 1; }
  [ -x "$bundle/scripts/te-hook" ] \
    || { printf 'scripts/te-hook is missing or not executable'; return 1; }
  [ -f "$bundle/lib/tokeneconomizer/plugin/hook.py" ] \
    || { printf 'lib/tokeneconomizer/plugin/hook.py is missing'; return 1; }
}

# The Vibe bundle, replaced only once a whole valid one is ready. The staging directory and the
# previous package both live inside the plugin directory, so the switch is two renames within one
# directory rather than a copy that can leave half a package behind -- and nothing shaped like a
# plugin is left there for Vibe to load twice.
install_vibe() {
  local vib_home plugins dest stage backup problem had
  vib_home="${VIBE_HOME:-$HOME/.vibe}"
  plugins="${VIBE_PLUGIN_DIR:-$vib_home/plugins}"
  dest="$plugins/tokeneconomizer"
  say "Vibe: native package -> $dest"
  if [ "$dry" = 1 ]; then
    say "+ build_plugin.py --vibe into a staging directory inside $plugins"
    say "+ validate the staged tree: plugin.json, ai.mistral.vibe/hooks.toml with its five hook events, scripts/te-hook, lib/"
    say "+ keep the current package beside the staged one, then rename the staged one to $dest"
    say "+ remove the staging, or put the current package back if the build, the tree or the switch fails"
    return 0
  fi
  mkdir -p "$plugins" || die "Vibe: could not create $plugins"
  stage=$(mktemp -d "$plugins/.te-vibe-stage.XXXXXX") \
    || die "Vibe: could not create a staging directory inside $plugins"
  if ! "$venv/bin/python" "$source_root/scripts/build_plugin.py" --vibe \
       --out "$stage/dist" >/dev/null; then
    rm -rf "$stage"
    die "Vibe: build_plugin.py --vibe failed; $dest was left exactly as it was"
  fi
  if ! problem=$(vibe_bundle_problem "$stage/dist/tokeneconomizer"); then
    rm -rf "$stage"
    die "Vibe: the bundle build_plugin.py --vibe wrote cannot be installed ($problem); $dest was left exactly as it was"
  fi
  say "  Vibe: built and validated ($(vibe_hook_count "$stage/dist/tokeneconomizer") hooks)"
  backup="$stage/previous"
  had=0
  if [ -e "$dest" ]; then
    if ! mv "$dest" "$backup"; then
      rm -rf "$stage"
      die "Vibe: could not set the current package aside; $dest was left exactly as it was"
    fi
    had=1
  fi
  if ! mv "$stage/dist/tokeneconomizer" "$dest"; then
    if [ "$had" = 1 ]; then mv "$backup" "$dest"; fi
    rm -rf "$stage"
    die "Vibe: could not move the new package into $dest; the previous package was put back"
  fi
  # Asked again of what is now in place: that is the tree Vibe will load.
  if ! problem=$(vibe_bundle_problem "$dest"); then
    rm -rf "$dest"
    if [ "$had" = 1 ]; then mv "$backup" "$dest"; fi
    rm -rf "$stage"
    die "Vibe: the package in $dest is not one Vibe can load ($problem); the previous package was put back"
  fi
  rm -rf "$stage"
  say "  Vibe: package installed and validated"
  # Two packages under the plugin directory is not something to fix silently: whichever Vibe
  # loads first wins, and this script only owns the one it just installed. Reported, not enforced.
  for other in "$plugins"/tokeneconomizer*; do
    [ "$other" = "$dest" ] && continue
    [ -e "$other" ] || continue
    warn "Vibe: $other is another copy of the plugin next to $dest; Vibe may load it instead (reported, not enforced: this script did not write it, and leaves it alone)"
  done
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
  if action=$(write_launcher "$launcher" "$rex_dir/te-rex" \
       "Written by TokenEconomizer scripts/install-dev.sh: the Rex observer launcher for this
checkout. Everything Rex lives in integrations/rex/: delete that directory to remove the
feature. Nothing here starts a server or a watcher."); then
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

# --- The one-off Vibe preset (#237) -----------------------------------------
# The interpreter the preset's own `te` runs under. A real run has just created the environment,
# so it is the checking-out environment; a dry run creates nothing, and on a clean machine there
# is no `.venv` yet -- so the preview falls back to the interpreter this script already found on
# PATH, with the checkout on `PYTHONPATH`. A preview that needed a file it does not create could
# never show what the first run on a clean machine would do.
te_python() {
  if [ -x "$venv/bin/python" ]; then
    printf '%s\n' "$venv/bin/python"
  else
    printf '%s\n' "$python"
  fi
}

# `te`, from this checkout: the preset never depends on a `te` on PATH, which may be another
# checkout's or missing.
te_here() {
  PYTHONPATH="$source_root${PYTHONPATH:+:$PYTHONPATH}" \
    "$(te_python)" -m tokeneconomizer.plugin.cli "$@"
}

# What the plugin resolves for Vibe, through its own settings path: the file the activation
# writes, the global and repository layers, and the environment. Printed as `key=value` so the
# preset can compare it with what the ticket claims, instead of repeating the claim.
te_read_back() {
  PYTHONPATH="$source_root${PYTHONPATH:+:$PYTHONPATH}" "$(te_python)" - <<'PY'
import os
import sys

from tokeneconomizer.plugin.config import load_config
from tokeneconomizer.plugin.paths import state_root

cfg = load_config(state_root(), None, os.environ, host="vibe")
for problem in cfg.warnings:
    sys.stderr.write("te: %s\n" % problem)
print(" ".join("%s=%s" % (key, str(getattr(cfg, key)).lower())
               for key in ("microskills", "code_memory", "shadow", "enabled")))
PY
}

# The blank slate. A refusal here leaves the machine exactly as it was -- except for the
# environment and the `te` command line written above, which this script refreshes on every run.
fresh_vibe_reset() {
  local root="${TOKENECONOMIZER_HOME:-$HOME/.tokeneconomizer}"
  say "Vibe: blank slate -- every repository TokenEconomizer knows for Vibe"
  # A machine that has never run the plugin has no state root, and that is not a scope with
  # something in it: the reset refuses to work in a scope it cannot establish (a wrong
  # TOKENECONOMIZER_HOME must be an error), so the preset says what it found and installs.
  if [ ! -d "$root" ]; then
    say "  nothing to reset: no state directory at $root yet"
    return 0
  fi
  if [ "$dry" = 1 ]; then
    te_here --host vibe reset-learning --dry-run
  else
    te_here --host vibe reset-learning
  fi
}

# Both memories on for this agent, in every repository it has and every one it will have: the
# file names an agent, so no repository's shared settings file is touched and no other agent
# changes. `vibe_sidecall` is deliberately absent -- it is a paid call that waits for a person.
# What the run then reports is what the plugin resolves, read back through its own settings path,
# not a line repeating what was asked for (#237: "vérifier shadow=off, enabled=true et l'état
# effectif"): an environment variable outranks the file, and a claim would hide it.
fresh_vibe_activate() {
  local want resolved
  say "Vibe: both memories on, for Vibe only"
  if [ "$dry" = 1 ]; then
    say "+ te --host vibe config set --for-host microskills=on code_memory=on shadow=off enabled=on"
    say "+ read the resolved settings back: microskills, code_memory, shadow, enabled"
    return 0
  fi
  if ! te_here --host vibe config set --for-host microskills=on code_memory=on shadow=off enabled=on; then
    warn "Vibe: its settings could not be written; set them with \`te --host vibe config set --for-host microskills=on code_memory=on\`"
    return 1
  fi
  want="microskills=envfacts+distiller code_memory=true shadow=false enabled=true"
  if ! resolved=$(te_read_back); then
    warn "Vibe: the settings could not be read back, so what Vibe will resolve is unknown"
    return 1
  fi
  if [ "$resolved" != "$want" ]; then
    warn "Vibe: the settings were written, but Vibe resolves"
    warn "  $resolved"
    warn "  not $want"
    warn "  an environment variable outranks the file: TE_MICROSKILLS, TE_CODE_MEMORY, TE_SHADOW, TE_DISABLE"
    warn "  unset it in the environment Vibe runs in and rerun --fresh-vibe"
    return 1
  fi
  say "  Vibe: resolves $resolved"
}

# The reset's own exit codes are the contract (`tokeneconomizer/plugin/reset.py`): 0 done, 1
# stopped part-way, 2 refused. The two failures are not the same outcome -- a refusal deleted
# nothing, an interrupted deletion already deleted some of that agent's learning -- so they do
# not get the same sentence.
if [ "$fresh" = 1 ]; then
  status=0
  fresh_vibe_reset || status=$?
  case "$status" in
    0) ;;
    2) die "the blank slate was refused (above): no agent was installed, and nothing was learned or deleted -- the environment and the \`te\` command line this script refreshed first are the only things that changed" ;;
    *) die "the blank slate stopped part-way (above): no agent was installed, and some of that agent's learning is already deleted while the rest is not. Run \`te --host vibe reset-learning\` again to finish the deletion -- it is idempotent, and picks up where this run stopped -- then run this preset again to install and activate" ;;
  esac
fi

# --- Dispatch ---------------------------------------------------------------

for host in $chosen; do
  "install_$host"
done

# The single conditional call the Rex observer gets from here (#238): it follows a Vibe install,
# and `install_rex` returns at once when the integration is gone or Rex is not on PATH.
case " $chosen " in
  *" vibe "*) install_rex ;;
esac

if [ "$fresh" = 1 ]; then
  fresh_vibe_activate || die "Vibe: the package is installed, but the activation above did not resolve as this preset claims (see the lines before it)"
fi

# --- Summary ----------------------------------------------------------------

# Where each agent was pointed, as the summary states it. Read from the same variables the
# installers above use, so a host added there wants a line here.
component_where() {
  local installed
  case "$1" in
    claude|codex|copilot|grok) printf 'marketplace tokeneconomizer -> %s' "$source_root" ;;
    pi) printf 'package -> %s' "$source_root" ;;
    vibe) installed="${VIBE_PLUGIN_DIR:-${VIBE_HOME:-$HOME/.vibe}/plugins}/tokeneconomizer"
          printf 'native package -> %s' "$installed"
          if [ -f "$installed/plugin.json" ]; then
            printf ' (plugin.json %s, %s hooks)' \
              "$(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "$installed/plugin.json" | head -1)" \
              "$(vibe_hook_count "$installed")"
          fi ;;
    opencode) printf 'plugin symlink -> %s' \
            "${OPENCODE_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/opencode}/plugins/tokeneconomizer.ts" ;;
    cursor) printf 'package -> %s' "$HOME/.cursor/plugins/local/tokeneconomizer" ;;
    droid) printf 'package -> %s' "$source_root/dist/tokeneconomizer-droid" ;;
    agy) printf 'package -> %s' "$source_root/dist/marketplace/tokeneconomizer" ;;
    *) printf 'installed' ;;
  esac
}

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
if [ -z "$chosen" ]; then
  say "  agents    none"
else
  say "  agents    $chosen"
  for host in $chosen; do
    printf '    %-9s %s\n' "$host" "$(component_where "$host")"
  done
fi
case ":$PATH:" in
  *":$bin_dir:"*) ;;
  *) say "  warning   $bin_dir is not on PATH: \`te\` will not run from this shell until it is" ;;
esac
if [ "$fresh" = 1 ]; then
  say "  memory    microskills + code_memory on, shadow off, enabled on -- Vibe only"
  say "  sidecalls off. A side call runs \`vibe -p\` and may use quota or be billed: check"
  say "            your plan and your overage settings first, then"
  say "            \`te --host vibe config set --for-host vibe_sidecall=on\`"
fi
say ""
say "Start a new session in a repository, then check with \`te --host <agent> status\`."
say "From Vibe: \`te --host vibe status\` and \`te --host vibe code-memory\`."
say "Run \`te doctor\` from the same repository to check the installation."
