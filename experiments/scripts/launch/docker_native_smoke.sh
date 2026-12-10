#!/usr/bin/env bash
# The documented way to run the Docker native suite (#140, design D9).
#
# It runs the tests under `experiments/docker/tests/` -- real containers, the real Vibe CLI,
# a scripted provider on a per-run network -- and it FAILS, never skips, when a prerequisite
# is missing. That is the difference from the `local_vibe` pilot: a run that cannot happen is
# a red run, not a quiet one.
#
#   bash experiments/scripts/launch/docker_native_smoke.sh          # the whole suite
#   bash experiments/scripts/launch/docker_native_smoke.sh -k read  # one test
#
# Environment:
#   TE_DOCKER_NATIVE=1     set by this script; the tests refuse to run without it
#   TE_NATIVE_DEADLINE     seconds the completion gate waits (default 900)
#   TE_DOCKER_BIN          the docker client to use (default `docker`)
#   TE_NATIVE_RUN_ROOT     where run directories live (default experiments/.native-runs).
#                          It must be a host path the daemon carries: on a colima host a /tmp
#                          directory is not, and the state-root probe fails the run (by design).
#   PYTHON                 the interpreter with this repo importable (default python3)
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
EXPERIMENTS="$(cd "$HERE/../.." && pwd)"
REPO="$(cd "$EXPERIMENTS/.." && pwd)"
PY="${PYTHON:-python3}"
DOCKER="${TE_DOCKER_BIN:-docker}"

fail() { echo "docker-native smoke FAIL: $*" >&2; exit 1; }

command -v "$DOCKER" >/dev/null 2>&1 || fail "no \`$DOCKER\` on PATH (set TE_DOCKER_BIN)"
"$DOCKER" version --format '{{.Server.Version}}' >/dev/null 2>&1 \
  || fail "\`$DOCKER version\` cannot reach a daemon (is Docker running?)"

[ -f "$EXPERIMENTS/docker/pins.json" ] || fail "missing $EXPERIMENTS/docker/pins.json"
[ -f "$EXPERIMENTS/docker/vibe-native/Dockerfile" ] || fail "missing the native Dockerfile"
[ -f "$EXPERIMENTS/docker/tests/test_native_session.py" ] || fail "missing the Docker test suite"

# The image is built from this checkout: the plugin bundle has to be producible here.
"$PY" - "$REPO" <<'PY' || fail "the plugin build rule does not produce a bundle"
import os, subprocess, sys, tempfile
repo = sys.argv[1]
with tempfile.TemporaryDirectory() as out:
    done = subprocess.run([sys.executable, os.path.join(repo, "scripts", "build_plugin.py"),
                           "--vibe", "--out", out], capture_output=True, text=True)
    plugin = os.path.join(out, "tokeneconomizer")
    sys.exit(0 if done.returncode == 0 and os.path.isfile(os.path.join(plugin, "plugin.json"))
             else 1)
PY

echo "docker-native smoke: docker $("$DOCKER" version --format '{{.Server.Version}}'), " \
     "python $("$PY" -c 'import sys; print("%d.%d" % sys.version_info[:2])')"

cd "$EXPERIMENTS" || fail "cannot cd $EXPERIMENTS"
TE_DOCKER_NATIVE=1 PYTHONPATH="$EXPERIMENTS:$REPO:${PYTHONPATH:-}" \
  "$PY" -m pytest docker/tests -q -p no:cacheprovider "$@"
status=$?
if [ "$status" -ne 0 ]; then
  echo "docker-native smoke FAIL: suite exited $status" >&2
  exit "$status"
fi
echo "docker-native smoke OK"
