#!/usr/bin/env bash
# TokenEconomizer -- install the beta build for Pi and the Copilot CLI.
#
#   curl -fsSL https://github.com/maurice30120/TokenEconomizer/releases/download/beta/install.sh \
#     | bash -s -- [--hosts pi,copilot] [--code-memory] [--microskills] [--dry-run]
#
# Downloads the bundle the CI publishes on the `beta` pre-release, checks its checksum, unpacks it
# under ~/.tokeneconomizer/beta and (re)installs it into each host. Re-run it to update.
# `--code-memory` and `--microskills` turn that mechanism on for every repository; without either
# flag, an interactive run asks and a piped run leaves the settings alone.
# `--knowledge` is the earlier name of `--code-memory`: deprecated, and still accepted.
set -euo pipefail

REPO="${TE_BETA_REPO:-maurice30120/TokenEconomizer}"
BASE="${TE_BETA_URL:-https://github.com/$REPO/releases/download/beta}"
DEST="${TE_BETA_HOME:-$HOME/.tokeneconomizer/beta}"
HOSTS="pi,copilot"
CODE_MEMORY=""
MICROSKILLS=""
DRY=0

usage() {
  cat <<'HELP'
Usage: install-beta.sh [--hosts pi,copilot] [--code-memory] [--microskills] [--dry-run]

  --hosts LIST    hosts to install into: pi, copilot (default: pi,copilot)
  --code-memory   turn Code Memory on for every repository
  --knowledge     the earlier name of --code-memory (deprecated, still accepted)
  --microskills   turn micro-skills on for every repository
  --dry-run       print what would run, change nothing
  -h, --help      show this help

Environment: TE_BETA_URL (bundle location, a file:// URL works), TE_BETA_HOME (unpack directory).
HELP
}

while [ $# -gt 0 ]; do
  case "$1" in
    --hosts) HOSTS="${2:?--hosts needs a list}"; shift ;;
    --code-memory) CODE_MEMORY=1 ;;
    # Deprecated alias of --code-memory (spec #189): still accepted, so a script that names it
    # keeps working.
    --knowledge) echo "warning: --knowledge is deprecated; use --code-memory" >&2; CODE_MEMORY=1 ;;
    --microskills) MICROSKILLS=1 ;;
    --dry-run) DRY=1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

run() {
  if [ "$DRY" = 1 ]; then echo "+ $*"; else "$@"; fi
}

ask() {
  # ask "question" -> 0 when answered yes; an unattended run answers no
  [ -r /dev/tty ] && [ -t 1 ] || return 1
  local reply
  read -r -p "$1 [y/N] " reply < /dev/tty
  [ "$reply" = y ] || [ "$reply" = Y ]
}

has_host() { case ",$HOSTS," in *",$1,"*) return 0 ;; *) return 1 ;; esac; }

sha256() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1
  else shasum -a 256 "$1" | cut -d' ' -f1; fi
}

command -v python3 >/dev/null 2>&1 || { echo "python3 (>= 3.10) is required" >&2; exit 1; }
for h in ${HOSTS//,/ }; do
  case "$h" in pi|copilot) ;; *) echo "unsupported host: $h" >&2; exit 2 ;; esac
  command -v "$h" >/dev/null 2>&1 || { echo "$h is not installed" >&2; exit 1; }
done

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

echo "Downloading the beta bundle from $BASE"
curl -fsSL "$BASE/tokeneconomizer-beta.zip" -o "$work/bundle.zip"
curl -fsSL "$BASE/tokeneconomizer-beta.zip.sha256" -o "$work/bundle.sha256"
expected="$(cut -d' ' -f1 "$work/bundle.sha256")"
[ "$(sha256 "$work/bundle.zip")" = "$expected" ] || { echo "checksum mismatch" >&2; exit 1; }

if [ "$DRY" = 1 ]; then
  echo "+ unpack the bundle into $DEST"
else
  mkdir -p "$work/unpacked"
  python3 -m zipfile -e "$work/bundle.zip" "$work/unpacked"
  rm -rf "$DEST"
  mkdir -p "$(dirname "$DEST")"
  mv "$work/unpacked" "$DEST"
  chmod +x "$DEST"/tokeneconomizer/scripts/te "$DEST"/tokeneconomizer/scripts/te-hook
fi
PLUGIN="$DEST/tokeneconomizer"
TE="$PLUGIN/scripts/te"

if has_host copilot; then
  echo "Installing into the Copilot CLI"
  # A registration left by an earlier run can point at another directory -- a dev checkout, an
  # older bundle -- and `add` then fails on the name alone. Swallowing that failure would let
  # `install` load the stale path while this script claimed the bundle was installed, so replace
  # the registration instead, and refuse to report a success that did not happen.
  if ! run copilot plugin marketplace add "$DEST"; then
    if copilot plugin marketplace remove tokeneconomizer --force; then
      echo "replaced the existing tokeneconomizer marketplace registration"
      run copilot plugin marketplace add "$DEST"
    else
      echo "copilot has a tokeneconomizer marketplace registered at another directory" >&2
      echo "remove it, then re-run this installer:" >&2
      echo "  copilot plugin marketplace remove tokeneconomizer --force" >&2
      exit 1
    fi
  fi
  run copilot plugin uninstall tokeneconomizer@tokeneconomizer >/dev/null 2>&1 || true
  run copilot plugin install tokeneconomizer@tokeneconomizer
fi

if has_host pi; then
  echo "Installing into Pi"
  run pi remove "$PLUGIN" >/dev/null 2>&1 || true
  run pi install "$PLUGIN"
fi

if [ -z "$CODE_MEMORY" ] && ask "Turn Code Memory on for every repository?"; then CODE_MEMORY=1; fi
if [ -z "$MICROSKILLS" ] && ask "Turn micro-skills on for every repository?"; then MICROSKILLS=1; fi
[ -z "$CODE_MEMORY" ] || run "$TE" config set code_memory=on --global
[ -z "$MICROSKILLS" ] || run "$TE" config set microskills=on --global

echo "Done. Start a new session, then check: /tokeneconomizer:status (Copilot), /te status (Pi)."
