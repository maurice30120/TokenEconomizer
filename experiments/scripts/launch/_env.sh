# Shell half of the .env loader (sourced by the launchers; see scripts/_env.py for the
# Python half — the two agree on the same file format).
#
#   . "$HERE/_env.sh"        # defines te_load_env / te_require_key / te_check_routing
#
# Format: plain `KEY=value`, optional leading `export`, `#` comments, quote values with
# spaces. Shell-sourced, so keep the file free of command substitution.
# Precedence: variables ALREADY exported in your shell win over the file.

# Load $TOKENECONOMIZER_ENV_FILE (default: experiments/.env, else the repository root's .env)
# without clobbering existing exports.
te_env_file() {
  if [[ -n "${TOKENECONOMIZER_ENV_FILE:-}" ]]; then echo "$TOKENECONOMIZER_ENV_FILE"
  elif [[ -f "${REPO_ROOT:-.}/.env" || ! -f "${REPO_ROOT:-.}/../.env" ]]; then echo "${REPO_ROOT:-.}/.env"
  else echo "${REPO_ROOT:-.}/../.env"; fi
}
te_load_env() {
  local file; file="$(te_env_file)"
  [[ -f "$file" ]] || return 0
  local line key val
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line#"${line%%[![:space:]]*}"}"                 # ltrim
    [[ -z "$line" || "$line" == \#* || "$line" != *=* ]] && continue
    [[ "$line" == export\ * ]] && line="${line#export }"
    key="${line%%=*}"; val="${line#*=}"
    key="${key%"${key##*[![:space:]]}"}"                    # rtrim key
    val="${val#"${val%%[![:space:]]*}"}"; val="${val%"${val##*[![:space:]]}"}"
    [[ "$val" == \"*\" || "$val" == \'*\' ]] && val="${val:1:${#val}-2}"
    [[ -z "$key" || -z "$val" ]] && continue                # KEY= means "not set here"
    [[ -n "${!key:-}" ]] && continue                        # shell export wins
    export "$key=$val"
  done < "$file"
}

# te_dryrun_skips_billed <what> — true when this is a DRYRUN, so a BILLED probe must not run.
#
# A dry run is how a lane is costed before spending anything, so a probe that BILLS during
# one contradicts the whole point: on a Copilot lane the auth and model probes are up to
# three premium requests and ~240 s.
te_dryrun_skips_billed() {
  [[ "${DRYRUN:-0}" == "1" ]] || return 1
  echo "[env] DRYRUN: skipping the billed $1 probe" >&2
  return 0
}

# te_require_timeout — the billed preflights below bound the CLI with `timeout`, which macOS
# does NOT ship. Without it the probe's subshell exits 127 with "timeout: command not
# found", and every "did the CLI refuse?" test below reads that as a REFUSAL-FREE answer:
# te_check_copilot_model would print "serves; effort accepted" for a model nobody asked
# about, then launch a 200-cell lane on credentials that were never checked. So this is a
# launch-time error, in the same class as a missing key, not a warning.
te_require_timeout() {
  command -v timeout >/dev/null 2>&1 && return 0
  echo "!! 'timeout' is not on PATH, and every billed preflight below bounds the CLI with it." >&2
  echo "   macOS does not ship it; install GNU coreutils and put its gnubin on PATH:" >&2
  echo "     brew install coreutils" >&2
  echo "     export PATH=\"\$(brew --prefix coreutils)/libexec/gnubin:\$PATH\"" >&2
  echo "   (a shell function named 'timeout' is not enough: the probes run it in a subshell)" >&2
  exit 2
}

# te_require_key <VAR> [...] — fail fast before burning Docker time on a missing credential.
te_require_key() {
  local missing=() k
  for k in "$@"; do [[ -n "${!k:-}" ]] || missing+=("$k"); done
  if (( ${#missing[@]} )); then
    echo "!! missing credential(s): ${missing[*]}" >&2
    echo "   set them in $(te_env_file) (copy .env.example)" >&2
    exit 2
  fi
}

# te_detach <tag> <this-script> [args...] — re-exec the launcher DETACHED and return the
# terminal, unless DETACH=0 or we are already the detached copy.
#
# A real sweep is hours of Docker + paid agent time; losing it to a closed laptop or a
# dropped ssh session is the expensive failure. `setsid` puts the run in its own session,
# so it survives SIGHUP, and the whole tree (launcher -> driver -> docker exec -> agent)
# shares one process group that a single `kill -TERM -<pid>` stops cleanly.
#
# Call it AFTER the config + credential preflight, so a bad key or missing task file still
# fails in the user's terminal instead of silently in a log file.
te_detach() {
  local tag="$1"; shift
  [[ "${DETACH:-1}" == "0" || -n "${TE_DETACHED:-}" ]] && return 0
  local stamp; stamp="$(date +%Y%m%d-%H%M%S)"
  local log="${TE_LOG:-${RESULTS_ROOT:-$PWD}/logs/${tag}__${stamp}.log}"
  mkdir -p "$(dirname "$log")" || { echo "!! cannot create log dir for $log" >&2; exit 2; }
  local pidfile="${log%.log}.pid"
  export TE_DETACHED=1
  export PYTHONUNBUFFERED=1          # else the driver's progress sits in a pipe buffer
  # The inner shell records its OWN pid (the session leader) -- $! here would be setsid's,
  # which is not the group the run ends up in.
  # `setsid` puts the run in its own session so `kill -TERM -<pid>` stops the whole tree
  # (launcher -> driver -> agent). macOS ships no `setsid`: there `nohup` alone keeps the
  # run alive across a closed terminal, and the stop hint names the single pid instead of
  # a group that would not exist. Failing outright would be worse than either -- the whole
  # point of detaching is that a sweep outlives the shell that started it.
  local grouped=0
  if command -v setsid >/dev/null 2>&1; then
    grouped=1
    setsid nohup bash -c 'echo $$ > "$1"; shift; exec bash "$@"' _ "$pidfile" "$@" \
      >"$log" 2>&1 &
  else
    nohup bash -c 'echo $$ > "$1"; shift; exec bash "$@"' _ "$pidfile" "$@" \
      >"$log" 2>&1 &
  fi
  disown 2>/dev/null || true
  echo "[detach] $tag started in the background (DETACH=0 to run in the foreground)"
  echo "[detach] log:    $log"
  echo "[detach] follow: tail -f $log"
  if ((grouped)); then
    echo "[detach] stop:   kill -TERM -\$(cat $pidfile)     # leading '-' = whole group"
  else
    echo "[detach] stop:   kill -TERM \$(cat $pidfile)      # no setsid on this host: pid, not group"
  fi
  exit 0
}

# te_tree_name <agent> <domain> [model-tag] — the results tree for one (agent, domain, model).
#
# `<agent>_<domain>`, plus `_<tag>` when a model tag is given: claude_swebench_opus48,
# copilot_webbench_sonnet5, codex_swebench_gpt56sol. The MODEL is in the name because it
# is part of the cost basis: the aggregator averages a cell, and two models in one cell
# average two bases into a number that describes neither. Omitted (2-arg call) the name is
# `<agent>_<domain>`.
te_tree_name() {
  local agent="$1" domain="$2" tag="${3:-}" name
  name="${agent}_${domain}"
  [[ -n "$tag" ]] && name="${name}_${tag}"
  echo "$name"
}

# te_model_tag <model-id> — the short, filesystem-safe tag te_tree_name appends.
#
# `claude-opus-4-8` and `claude-opus-4.8` are the same model spelled two ways (the CLI takes
# both; the stored rows carry both), so the tag normalizes separators away and they cannot
# produce two trees for one model. A router directive is NOT a model: `auto`/`agent` means
# "whatever the CLI picks per request", which is not a cost basis worth naming, so it maps
# to the empty tag and the tree keeps its 2-arg name.
te_model_tag() {
  local m
  m="$(printf '%s' "${1:-}" | tr '[:upper:]' '[:lower:]')"
  case "$m" in
    ""|agent|auto|copilot) echo "" ; return 0 ;;
  esac
  m="${m#claude-}"                       # opus-4-8 / sonnet-4.6
  # `/` GOES TOO, and not merely for tidiness: a provider-prefixed id (`vendor/model`, as a
  # Copilot BYOK provider may spell one) would otherwise turn the tree name into a nested
  # PATH, which splits one cell across two directories and hides it from the tree walk.
  printf '%s' "$m" | tr -d './-'         # opus48 / sonnet46 / gpt56sol
  echo
}

# te_model_alt_spelling <model-id> — the same id with its version separator swapped, or
# nothing when the id has only one spelling.
#
#   claude-opus-4-8  -> claude-opus-4.8        claude-haiku-4.5 -> claude-haiku-4-5
#   claude-sonnet-5  -> (empty)
#
# Two catalogs serve the same model under two spellings: the Copilot CLI's own list uses
# a DOT (`claude-opus-4.8`, measured healthy on 63 stored subscription rows), while the
# Anthropic API uses a DASH (`claude-opus-4-8`) and 404s the dotted form. te_model_tag folds
# both to one tree, so switching spelling never forks a tree; only the upstream call cares.
te_model_alt_spelling() {
  local m="${1:-}" alt
  if printf '%s' "$m" | grep -q '[0-9]\.[0-9]'; then
    alt="$(printf '%s' "$m" | sed 's/\([0-9]\)\.\([0-9]\)/\1-\2/')"
  else
    alt="$(printf '%s' "$m" | sed 's/\([0-9]\)-\([0-9]\)/\1.\2/')"
  fi
  [[ "$alt" != "$m" ]] && printf '%s\n' "$alt"
  return 0
}

# te_model_for_agent <agent> <model-id> — the spelling the agent's backend serves.
#
# The docs and the launchers name every model ONCE, in the Anthropic API's dashed form
# (`claude-opus-4-8`). The one backend that spells it differently is the Copilot CLI's
# native catalog on a subscription (`claude-opus-4.8`), so a copilot lane gets the dotted
# form there -- and only there: under Copilot BYOK the CLI speaks the Anthropic wire API,
# which takes the dash. Any other agent is normalised TO the dash, so a dotted id typed from
# an older doc cannot 404 once per task. Ids with a single spelling (`claude-sonnet-5`)
# pass through untouched, as does anything that is not a versioned
# Claude id. te_check_copilot_model still VERIFIES the result against the CLI and switches
# back if a vendor rotates a catalog, so this is a default, not a bet.
te_model_for_agent() {
  local agent="${1:-}" m="${2:-}" alt out
  out="$m"
  # TE_STRICT_MODEL_ID: send the id exactly as typed -- no re-spelling here, and the probe
  # refuses rather than switches. For the operator who needs the wire id to be literal.
  [[ -n "${TE_STRICT_MODEL_ID:-}" ]] && { printf '%s\n' "$m"; return 0; }
  case "$m" in claude-*[0-9][.-][0-9]*) ;; *) printf '%s\n' "$m"; return 0 ;; esac
  alt="$(te_model_alt_spelling "$m")"
  case "$agent" in
    copilot)
      if [[ -z "${COPILOT_PROVIDER_BASE_URL:-}" ]]; then
        printf '%s' "$m" | grep -q '[0-9]\.[0-9]' || out="$alt"      # subscription: dot
      else
        printf '%s' "$m" | grep -q '[0-9]-[0-9]' || out="$alt"        # BYOK wire: dash
      fi ;;
    *)  printf '%s' "$m" | grep -q '[0-9]-[0-9]' || out="$alt" ;;     # Anthropic API
  esac
  [[ -n "$out" ]] || out="$m"
  if [[ "$out" != "$m" ]]; then
    echo "[env] model id: '$m' -> '$out' (the spelling this agent's backend serves; the" >&2
    echo "[env]           tree tag is $(te_model_tag "$m") either way)"                  >&2
  fi
  printf '%s\n' "$out"
}

# te_drop_anthropic_endpoint — ANTHROPIC_BASE_URL / ANTHROPIC_AUTH_TOKEN are not inputs.
#
# Claude Code bills the Anthropic API on ANTHROPIC_API_KEY, and nothing here selects another
# endpoint. Claude Code itself still honours both variables wherever it inherits them, so a
# value left in an older .env or the shell is removed from this launcher's environment --
# nothing it starts sees it -- and said once, rather than silently.
te_drop_anthropic_endpoint() {
  local set=() k
  for k in ANTHROPIC_BASE_URL ANTHROPIC_AUTH_TOKEN; do
    [[ -n "${!k:-}" ]] && set+=("$k")
  done
  (( ${#set[@]} )) || return 0
  echo "[env] ${set[*]} set but IGNORED: Claude Code bills the Anthropic API on" >&2
  echo "[env]   ANTHROPIC_API_KEY. Unset for this run; remove from $(te_env_file)." >&2
  unset "${set[@]}"
}

# te_check_openai_base_url — OPENAI_BASE_URL may only name OpenAI's own API.
#
# It exists for a key issued against a regional endpoint (https://us.api.openai.com/v1),
# which 401s on the global one. Any other host would bill something that is not the OpenAI
# API under a tree that says it is, so it is refused at launch.
te_check_openai_base_url() {
  local url="${OPENAI_BASE_URL:-}" host
  [[ -n "$url" ]] || return 0
  host="${url#*://}"; host="${host%%/*}"; host="${host%%:*}"
  host="$(printf '%s' "$host" | tr '[:upper:]' '[:lower:]')"
  [[ "$url" == https://* && ( "$host" == "api.openai.com" || "$host" == *.api.openai.com ) ]] \
    && return 0
  echo "!! OPENAI_BASE_URL=$url is not an OpenAI API endpoint." >&2
  echo "   It is only for a regional OpenAI key (https://<region>.api.openai.com/v1);" >&2
  echo "   unset it for a global key." >&2
  exit 2
}

# te_check_qualification <agent> [runner] [--report-only|--campaign] [configuration]
#
# The shell's half of `te_bench/qualification.py`, which owns the verdict and the vocabulary:
# a lane is `agent/runner/configuration`, and a lane with no attested row is REFUSED
# (`no-qualification`), as is a row that says NO (`unqualified-lane`), a smoke-proven row
# asked for a campaign (`smoke-only`) and a lane qualified for a run but not for a campaign
# (`no-campaign`). This function never decides anything itself -- it runs the module and
# passes its exit status, 2, on. That is the point: two launchers and a driver that each
# carried their own list would disagree at the worst possible moment.
#
# `configuration` defaults to `historical-host` (the harness as it has always run).
# `historical-no-plugin` is the comparative protocol (#154/#155), a DIFFERENT lane: a launcher
# that runs one must say so here, exactly as it passes `--benchmark-protocol` to the driver.
#
#   --report-only   print the verdict and return 0: a DRYRUN costs nothing and enumerates
#                   cells, so it must not be refused -- but the operator sees the verdict
#                   BEFORE the cells, which is what "visible before any campaign" means
#   --campaign      ask the campaign question, which also refuses a lane whose proof covers a
#                   run and not a campaign (#136's workload, full parity and the budget are
#                   separate gates)
#   --development   ask the DEVELOPMENT question (#157) as well: a lane that is not qualified
#                   is exercised, announced with the matrix's own reason, and its rows are
#                   marked qualification=development and kept out of the official aggregates.
#                   Exit 0 for a lane a development run may use, 2 for one nothing attests (a
#                   synthetic runner, a lane with no row, an ambiguous lane, a missing
#                   attestation, versions that moved). Never a qualification
#
# `runner` defaults to $RUNNER (the launcher's own), and the module reads $TE_QUALIFICATION
# for another matrix document. Nothing here falls back to the host: Docker, the plugin, the
# volume, the hooks, the trace and the parity are the module's refusals, and the ones a
# container has to check are re-measured by `--preflight` at launch time.
te_check_qualification() {
  local agent="${1:-}" runner="${2:-${RUNNER:-stub}}" mode="${3:-}"
  local configuration="${4:-${LANE_CONFIGURATION:-historical-host}}"
  local here experiments repo py out status
  case "$mode" in
    ""|--report-only|--campaign|--development) ;;
    *) echo "!! te_check_qualification: unknown mode '$mode' " \
            "(--report-only|--campaign|--development)" >&2
       return 2 ;;
  esac
  here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  experiments="$(cd "$here/../.." && pwd)"
  repo="$(cd "$experiments/.." && pwd)"
  py="${PYTHON:-${PY:-python3}}"
  local args=(--agent "$agent" --runner "$runner" --configuration "$configuration")
  [[ "$mode" == --campaign ]] && args+=(--campaign)
  [[ "$mode" == --development ]] && args+=(--development)
  [[ "$mode" != --report-only ]] && args=(--require "${args[@]}")
  out="$(PYTHONPATH="$experiments:$repo:${PYTHONPATH:-}" \
         "$py" -m te_bench.qualification "${args[@]}" 2>&1)"
  status=$?
  [[ -n "$out" ]] && printf '%s\n' "$out" >&2
  [[ "$mode" == --report-only ]] && return 0
  return "$status"
}

# te_launch_mode — the ONE place a launcher's MODE is decided (#157).
#
# `campaign` is the default and the strict one; `development` is the explicit one, and it is
# the only way a lane the matrix has not qualified may be exercised. One block, here, because
# the three launchers used to carry a copy each and a copy is what drifts: main_sweep's plan
# gate, codex_ab's plan gate and the qualification relay below all read these three variables
# back instead of re-deciding them. An unknown mode is a launch error, not a default.
#
# `QUAL_MODE` is the suffix `te_check_qualification` takes, `PLAN_MODE` the one
# `te_check_campaign_plan` takes, and `DEVELOPMENT_ARGS` what the driver call appends.
# te_mode_arg — the flag a gate takes for the mode currently selected, or non-zero.
#
# The ONLY place `MODE` is read. `te_launch_mode` and `te_check_routing` both ask this, so a
# gate cannot be given one mode while the cells run another.
te_mode_arg() {
  case "${MODE:-campaign}" in
    campaign)    printf '%s\n' --campaign ;;
    development) printf '%s\n' --development ;;
    *)           return 1 ;;
  esac
}

te_launch_mode() {
  MODE="${MODE:-campaign}"
  QUAL_MODE="$(te_mode_arg)" || {
    echo "!! MODE='$MODE' is not a launch mode (campaign|development)" >&2; exit 2; }
  PLAN_MODE="$QUAL_MODE"
  if [[ "$MODE" == development ]]; then DEVELOPMENT_ARGS=(--development)
  else DEVELOPMENT_ARGS=(); fi
}

# te_campaign_plan_gate <plan-mode> [campaign_plan args...] — the plan as a campaign condition.
#
# The pre-execution plan (#151) is a condition of a CAMPAIGN (#157): a missing, incomplete,
# inconsistent or refused document stops the lane HERE, before the first cell and before any
# paid call. Two exceptions, both deliberate and both announced:
#
#   MODE=development  the plan is not consulted: a development run is not a campaign
#   DRYRUN=1          the verdict is printed instead of dying on it -- a dry run spends
#                     nothing, and "visible before any campaign" means visible, not silent
#
# The stub is not a campaign either: it makes no paid call to authorize.
te_campaign_plan_gate() {
  local mode="${1:-}"; shift || true
  if [[ "${MODE:-campaign}" == development ]]; then
    te_check_campaign_plan --development
  elif [[ "${DRYRUN:-0}" == "1" ]]; then
    te_check_campaign_plan --report-only "$@"
  elif [[ "${RUNNER:-stub}" != "stub" ]]; then
    te_check_campaign_plan "${mode:-$PLAN_MODE}" "$@" || exit 2
  fi
}

# te_lane_plugin [configuration] — the `versions.plugin` this launcher's LANE states (#157).
#
# The plan's versions are half of "l'exécution correspond-elle au périmètre et aux versions
# réellement validés ?", so the gate has to state the lane's plugin condition the way it
# already states its arms, seeds and repositories — otherwise `conforms()` skips it, and an
# unasked fact reads as "no constraint". The statement is not a second table: it comes from
# the module that states lanes (`te_bench.comparative.plugin_statement`), keyed on
# `$LANE_CONFIGURATION` — the ONE variable a launcher already names its lane with, and the
# same one `te_check_qualification` asks the matrix about. `historical-no-plugin` answers
# `absent`, `historical-host` answers the plan's "measure this checkout" word.
#
# Prints the statement on stdout and nothing else. A lane the module does not state, a
# statement it cannot make, or no python at all all come back non-zero: the gate then refuses
# rather than passing an empty --plugin, because "unknown" and "no constraint" are two
# different answers and only one of them is true.
te_lane_plugin() {
  local configuration="${1:-${LANE_CONFIGURATION:-historical-host}}"
  local here experiments repo py out status
  here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  experiments="$(cd "$here/../.." && pwd)"
  repo="$(cd "$experiments/.." && pwd)"
  py="${PYTHON:-${PY:-python3}}"
  out="$(PYTHONPATH="$experiments:$repo:${PYTHONPATH:-}" "$py" -c \
    'import sys; from te_bench import comparative; print(comparative.plugin_statement(sys.argv[1]))' \
    "$configuration" 2>&1)"
  status=$?
  if (( status != 0 )) || [[ -z "${out// /}" ]]; then
    echo "!! the lane '$configuration' states no plugin condition, so the plan's" >&2
    echo "!! versions.plugin cannot be compared against it. Refusing rather than leaving" >&2
    echo "!! an unknown plugin state to read as no constraint (#157)." >&2
    [[ -n "$out" ]] && printf '%s\n' "$out" >&2
    return 2
  fi
  printf '%s\n' "$out"
}

# te_check_campaign_plan <mode> [campaign_plan args...] — does the pre-execution plan (#151)
# authorize this campaign (#157)?
#
#   --report-only   print the verdict and return 0: a DRYRUN spends nothing, and the operator
#                   still sees whether the cells would be authorized
#   --campaign      return the module's status (0 approved AND in scope, 1 authorizes nothing,
#                   2 not a plan), so a missing, incomplete, inconsistent or refused document
#                   stops the sweep before the first cell
#   --development   not consulted: a development run is not a campaign, and no document
#                   authorizes one. Announced, never silent
#
# The extra arguments are the campaign_plan CLI's own (`--arms a b --seeds 0 --repository r`),
# so the launcher states the cells it is REALLY about and the module answers for those. The
# `--plugin` is the LANE's own statement (`te_lane_plugin`), added HERE so no launcher can
# forget it and none can spell it differently: unasked, the plan's versions are skipped. It is
# added unconditionally -- this gate owns the question, and a caller passing a second
# `--plugin` would be a second answer that argparse silently resolves by keeping the last.
te_check_campaign_plan() {
  local mode="${1:-}"; shift || true
  local here experiments repo py out status
  case "$mode" in
    ""|--report-only|--campaign|--development) ;;
    *) echo "!! te_check_campaign_plan: unknown mode '$mode' " \
            "(--report-only|--campaign|--development)" >&2
       return 2 ;;
  esac
  if [[ "$mode" == --development ]]; then
    echo "!! [development] the campaign plan is NOT consulted: a development run is not a" \
         "campaign, and no document authorizes one" >&2
    return 0
  fi
  # The lane's plugin condition, stated to the same CLI the driver and the planner call, so
  # the plan's versions are compared and not left unasked (#157). A lane that cannot state it
  # refuses here: this gate never answers a narrower question than the other two.
  local plugin
  plugin="$(te_lane_plugin)" || return 2
  here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  experiments="$(cd "$here/../.." && pwd)"
  repo="$(cd "$experiments/.." && pwd)"
  py="${PYTHON:-${PY:-python3}}"
  local args=("${CAMPAIGN_PLAN:-$repo/docs/benchmark/campaign-plan-151/plan.json}" "$@" \
              --plugin "$plugin")
  out="$(PYTHONPATH="$experiments:$repo:${PYTHONPATH:-}" \
         "$py" -m te_harness.campaign_plan "${args[@]}" 2>&1)"
  status=$?
  [[ -n "$out" ]] && printf '%s\n' "$out" >&2
  [[ "$mode" == --report-only ]] && return 0
  return "$status"
}

# te_check_routing <agent> — say what this lane bills, and preflight the credential it needs.
#
#   claude   the Anthropic API on ANTHROPIC_API_KEY
#   codex    the OpenAI API on OPENAI_API_KEY (OPENAI_BASE_URL only for a regional key)
#   copilot  the GitHub Copilot subscription, or Copilot's own BYOK (COPILOT_PROVIDER_*)
te_check_routing() {
  case "$1" in
    claude)  te_drop_anthropic_endpoint ;;
    codex)   te_check_openai_base_url ;;
    copilot|pi|vibe) ;;
    *) echo "!! unknown agent '$1' (claude | copilot | codex | pi | vibe)" >&2; exit 2 ;;
  esac
  # The stub writes plausible rows with a FIXED resolve pattern and no agent behind them.
  # Its output is indistinguishable from a real sweep once it is sitting in results/, so say
  # so at launch rather than letting synthetic numbers be mistaken for a benchmark.
  if [[ "${RUNNER:-stub}" == "stub" ]]; then
    echo "[env] RUNNER=stub -- SYNTHETIC run: no agent, no grading, numbers are NOT a benchmark" >&2
    echo "[env]   set RUNNER=<module>:<factory> for a real run" >&2
    return 0
  fi
  # #148: a real runner means this lane would spend money, so it needs an attested row --
  # and the refusal has to come BEFORE demanding a credential, or the operator would go and
  # find a key for a lane that cannot run.
  #
  # #157: the question asked is the one the launcher was told to answer. `--campaign` here for
  # every lane refused `MODE=development` with the CAMPAIGN refusal on exactly the lane
  # development mode exists to exercise -- and since this preflight runs before the first cell,
  # `--development` never reached the driver. `te_launch_mode` decides the mode ONCE; this
  # reads its answer (and a caller that only sets `MODE`, as the probes in the suite do,
  # reads the same one: `te_mode_arg` is the single place `MODE` is read).
  local mode
  mode="$(te_mode_arg)" || {
    echo "!! MODE='${MODE:-}' is not a launch mode (campaign|development)" >&2; exit 2; }
  if [[ "${DRYRUN:-0}" == "1" ]]; then
    te_check_qualification "$1" "${RUNNER:-stub}" --report-only
  else
    te_check_qualification "$1" "${RUNNER:-stub}" "$mode" || exit 2
  fi
  case "$1" in
    copilot)
      # The Copilot CLI authenticates to GitHub, NOT to Anthropic: it reads a token from
      # COPILOT_GITHUB_TOKEN / GH_TOKEN / GITHUB_TOKEN, or the credentials `copilot` itself
      # wrote under COPILOT_HOME. Demanding ANTHROPIC_API_KEY here would refuse to start on
      # a box perfectly able to run the lane (te_harness/copilot.py says the same about the
      # runner). te_check_copilot_auth prints the routing line and gives the better error:
      # it checks the binary, the token, and probes the CLI, exiting 2 with the remedy.
      te_check_copilot_auth ;;
    claude)
      te_require_key ANTHROPIC_API_KEY
      echo "[env] routing: Anthropic API (key ...${ANTHROPIC_API_KEY: -4})" ;;
    codex)
      te_require_key OPENAI_API_KEY
      echo "[env] routing: OpenAI API at ${OPENAI_BASE_URL:-https://api.openai.com/v1} (key ...${OPENAI_API_KEY: -4})" ;;
    pi)
      # pi bills through ITS OWN auth store (`pi auth`), whatever the operator configured:
      # there is no key variable to require here, and demanding one would refuse to start on
      # a box where the lane runs fine. Name the provider the lane pins instead -- an
      # unprefixed model on a lane with no TE_PI_PROVIDER would be sent to that default.
      echo "[env] routing: pi CLI, provider ${TE_PI_PROVIDER:-(unset -- the lane pins one)}, on its own auth (pi auth check)" ;;
    vibe)
      echo "[env] routing: Vibe CLI, pinned Mistral API model; sourced API estimates, not invoices" ;;
  esac
}

# te_copilot_refused <probe-output> — did the CLI refuse the probe outright?
#
# Both checks below look for one known error string, and its ABSENCE is not success: any
# other refusal would read as one. A spent subscription is that case, and it is not rare on
# a long sweep: the CLI prints "You have exceeded your monthly quota", the JSON stream
# carries {"errorType":"quota","statusCode":402,"errorCode":"quota_exceeded"}, and the auth
# probe still EXITS 0 -- on its own the launcher would print `token warm` and `model serves`
# for an account that cannot run a single task, and the lane would fill its cells with
# turns=1 / eff_tok=0 rows that nothing aborts. Keyed on the vendor's own error text and
# structured code, so it covers both the JSON and the plain-text probe shapes.
te_copilot_refused() {
  local out="$1"
  printf '%s' "$out" | grep -qiE 'quota_exceeded|exceeded your monthly quota|"errorType"[[:space:]]*:[[:space:]]*"quota"|"statusCode"[[:space:]]*:[[:space:]]*402'
}

te_copilot_refused_die() {
  local out="$1" where="$2"
  te_copilot_refused "$out" || return 0
  echo "!! the Copilot subscription REFUSED the $where probe: monthly quota exceeded (HTTP 402)." >&2
  echo "   Nothing aborts a lane on this, so launching now would fill cells with" >&2
  echo "   turns=1 / eff_tok=0 rows." >&2
  echo "   Wait for the quota to reset, or run the Copilot CLI on your own provider:" >&2
  echo "     COPILOT_PROVIDER_TYPE=anthropic COPILOT_PROVIDER_BASE_URL=https://api.anthropic.com \\" >&2
  echo "     COPILOT_PROVIDER_API_KEY=...   (see README.md)" >&2
  exit 2
}

# te_check_copilot_auth — the GitHub Copilot CLI is signed in and its token is warm.
#
# Copilot does NOT use ANTHROPIC_API_KEY; it authenticates against GitHub from ~/.copilot
# (or COPILOT_GITHUB_TOKEN / GH_TOKEN / GITHUB_TOKEN). Probing for on-disk artifacts is not
# enough: a ~/.copilot/session-state directory survives a sign-out, so a stale box would
# pass and then fail every task with "No model backend available".
#
# TWO attempts, because one is not conclusive: the short-lived token is refreshed into
# ~/.copilot/config.json only when a copilot process RUNS on the host, so on a box that has
# been idle a while the FIRST invocation can report "No authentication information found"
# and warm the token as a side effect. The probe therefore doubles as the warm-up -- and
# for a long unattended sweep on the subscription, keep the token warm (or use BYOK).
te_check_copilot_auth() {
  local bin="${COPILOT_HOST_BIN:-$HOME/.local/bin/copilot}" out ok=0
  command -v "$bin" >/dev/null 2>&1 || [[ -x "$bin" ]] || bin="$(command -v copilot || true)"
  if [[ -z "$bin" ]]; then
    echo "!! copilot CLI not found." >&2
    echo "   install: curl -fsSL https://gh.io/copilot-install | bash" >&2
    echo "   or set COPILOT_HOST_BIN to its path" >&2
    exit 2
  fi
  # BYOK: COPILOT_PROVIDER_BASE_URL points the CLI at a custom provider, which it bills
  # INSTEAD of the subscription -- GitHub auth is then not required at all
  # (`copilot help providers`). The sweep's default is still the subscription; this branch
  # exists for a host without one. Say so plainly, because the cost basis differs and
  # run_config.json records the provider URL rather than "github-copilot".
  if [[ -n "${COPILOT_PROVIDER_BASE_URL:-}" ]]; then
    echo "[env] routing: Copilot CLI BYOK -> ${COPILOT_PROVIDER_TYPE:-openai} at $COPILOT_PROVIDER_BASE_URL (GitHub auth not used)"
    if [[ -z "${COPILOT_PROVIDER_API_KEY:-}${COPILOT_PROVIDER_BEARER_TOKEN:-}" ]]; then
      echo "!! BYOK is active but neither COPILOT_PROVIDER_API_KEY nor COPILOT_PROVIDER_BEARER_TOKEN is set." >&2
      echo "   a remote provider will refuse every task; unset COPILOT_PROVIDER_BASE_URL to go back to the subscription." >&2
    fi
    return 0
  fi
  if [[ -n "${COPILOT_GITHUB_TOKEN:-}${GH_TOKEN:-}${GITHUB_TOKEN:-}" ]]; then
    echo "[env] routing: native Copilot (token from the environment)"
    return 0
  fi
  if te_dryrun_skips_billed "copilot auth"; then
    echo "[env] routing: native Copilot (on-disk GitHub auth, not probed on a dry run)"
    return 0
  fi
  te_require_timeout
  local try
  for try in 1 2; do
    out="$(timeout 120 "$bin" -p "ok" --no-color --output-format json \
             --log-level none 2>&1)"
    if ! printf '%s' "$out" | grep -qi "No authentication information found"; then
      ok=1; break
    fi
    [[ "$try" == 1 ]] && echo "[env] cold copilot token; retrying once to let it refresh..." >&2
  done
  if (( ok != 1 )); then
    echo "!! the copilot CLI is not signed in on this host." >&2
    echo "   run 'copilot' then '/login' (OAuth device flow), or" >&2
    echo "   export COPILOT_GITHUB_TOKEN (or GH_TOKEN / GITHUB_TOKEN)." >&2
    exit 2
  fi
  te_copilot_refused_die "$out" "auth"
  echo "[env] routing: native Copilot (on-disk GitHub auth, token warm)"
}

# te_copilot_model_unserved <probe-output> — did the CLI say the model does not exist?
# Subscription: "Model 'x' is not available". BYOK: "Model 'x' not found on provider at
# <url> (HTTP 404)". Anything else is not this failure.
te_copilot_model_unserved() {
  printf '%s' "$1" | grep -qiE "is not available|not found on provider|\(HTTP 404\)"
}

# te_check_copilot_model <model> <effort> — the pinned model exists AND accepts this effort.
#
# Both mistakes fail PER TASK, not at launch: the CLI exits before its first turn, so a
# sweep would write a whole tree of 0-turn rows that look like the agent tried and failed.
# One probe up front turns that into a launch-time error.
#
# The two cases are not equally fatal, so they are not treated equally:
#   * model not served      -> hard fail; nothing can run.
#   * model rejects effort  -> WARN and export TE_EFFORT_APPLIES=0. The run is still valid,
#                              it just cannot control reasoning effort, and the rows record
#                              effort: null so nobody later assumes it was held fixed.
te_check_copilot_model() {
  local model="$1" effort="$2" bin out
  # 'auto' (the router) never takes an effort level; the runner already records null.
  [[ -z "$model" || "$model" == "auto" ]] && return 0
  te_dryrun_skips_billed "copilot model/effort" && return 0
  te_require_timeout
  # Idempotent, but keyed to the MODEL it was decided for: te_detach re-execs this script
  # and the exports below survive into the detached copy, so without this the probe is paid
  # for twice per launch -- while a bare "already set" check would let a stale value from a
  # previous launch with a DIFFERENT model silently skip validation.
  [[ "${TE_EFFORT_APPLIES_FOR:-}" == "$model" && -n "${TE_EFFORT_APPLIES:-}" ]] && return 0
  bin="${COPILOT_HOST_BIN:-$HOME/.local/bin/copilot}"
  [[ -x "$bin" ]] || bin="$(command -v copilot || true)"
  [[ -n "$bin" ]] || return 0                # te_check_copilot_auth already reported this
  out="$(timeout 120 "$bin" -p "ok" --no-color --log-level none \
           --model "$model" ${effort:+--effort "$effort"} 2>&1)"
  # Before the model verdict: a refused probe says nothing about the model, and reading it
  # as "serves" would put a spent quota on the run banner as all-green.
  te_copilot_refused_die "$out" "model"
  # Two "not served" shapes, one per billing path. The subscription says "is not
  # available"; a BYOK provider says "Model 'x' not found on provider at <url> (HTTP 404)".
  # Keying on the first alone would let a BYOK lane print `serves; effort accepted` for an
  # id the provider 404s, then write a tree of turns=1 / eff_tok=0 rows.
  if te_copilot_model_unserved "$out"; then
    # The same model under the other separator, once: the Copilot CLI's own catalog spells
    # the older Opus `claude-opus-4.8` while an Anthropic-wire BYOK provider takes
    # `claude-opus-4-8`. te_model_for_agent already picked the likely one; this is the
    # verified fallback for when a catalog moves. One more billed probe, only on failure.
    local alt out2
    alt="$(te_model_alt_spelling "$model")"
    if [[ -n "$alt" && -z "${TE_STRICT_MODEL_ID:-}" ]]; then
      case "$model" in claude-*) ;; *) alt="" ;; esac
    else
      alt=""
    fi
    if [[ -n "$alt" ]]; then
      out2="$(timeout 120 "$bin" -p "ok" --no-color --log-level none \
                --model "$alt" ${effort:+--effort "$effort"} 2>&1)"
      te_copilot_refused_die "$out2" "model"
      if ! te_copilot_model_unserved "$out2"; then
        echo "[env] !! copilot does not serve '$model' but DOES serve '$alt' -- the same model," >&2
        echo "[env] !! other separator. Using '$alt' for this lane (tree tag $(te_model_tag "$model")" >&2
        echo "[env] !! either way; TE_STRICT_MODEL_ID=1 to refuse instead)."                    >&2
        MODEL="$alt"; export MODEL
        model="$alt"; out="$out2"
      fi
    fi
  fi
  if te_copilot_model_unserved "$out"; then
    if [[ -n "${COPILOT_PROVIDER_BASE_URL:-}" ]]; then
      echo "!! copilot model '$model' is not served by the BYOK provider at $COPILOT_PROVIDER_BASE_URL." >&2
      echo "   $(printf '%s' "$out" | grep -i 'not found on provider' | head -1)" >&2
      echo "   Under COPILOT_PROVIDER_TYPE=anthropic the provider takes Anthropic's own ids" >&2
      echo "   (claude-sonnet-5, claude-opus-4-8); pin one it serves." >&2
    else
      echo "!! copilot model '$model' is not available on this subscription." >&2
      echo "   pick one it serves, or set COPILOT_MODEL=auto (which cannot apply an" >&2
      echo "   effort level)." >&2
    fi
    exit 2
  fi
  if printf '%s' "$out" | grep -qi "does not support reasoning effort"; then
    echo "[env] WARNING: model '$model' does not accept --effort $effort." >&2
    echo "[env]   running WITHOUT an effort level; rows record effort: null, so these" >&2
    echo "[env]   numbers are NOT comparable to effort-pinned runs." >&2
    export TE_EFFORT_APPLIES=0 TE_EFFORT_APPLIES_FOR="$model"
    return 0
  fi
  export TE_EFFORT_APPLIES=1 TE_EFFORT_APPLIES_FOR="$model"
  echo "[env] copilot model '$model' serves; effort=${effort:-<unset>} accepted"

}

# te_cell_dir <dest> <arm> <repo> <seed> — the cell root a series writes (<arm>/<repo>_s<seed>).
te_cell_dir() {
  local tag="${3##*/}"; tag="${tag//-/_}"
  printf '%s/%s/%s_s%s\n' "$1" "$2" "$tag" "$4"
}

# te_cell_state <cell-dir> — what that cell's compared trajectory actually IS, one line.
#
#   rows=<run dirs on disk> compared=<tasks in the trajectory> superseded=<rows - compared>
#   stream_lines=<lines in the LAST invocation's stream file> unreached=<never attempted>
#   problems=<count> proposer_tokens_final=<cumulative mechanism spend, or None>
#
# followed by one `problem=<text>` line per defect. aggregate.py owns the logic, because a
# count of `row.json` cannot tell a finished cell from one holding two invocations' rows: a
# relaunch in the same cell root leaves the new rows of tasks 0..k beside the old rows for
# k+1..n, and a Web-Bench task graded cumulatively on the project is then scored on files
# the current trajectory never built. A cell is complete only when `compared` reaches the
# expected task count AND `problems` is 0.
te_cell_state() {
  local cell="$1" state scripts
  if [[ ! -d "$cell" ]]; then
    echo "rows=0 compared=0 superseded=0 stream_lines=0 unreached=0 problems=0 proposer_tokens_final=None"
    return 0
  fi
  scripts="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
  state="$(PYTHONPATH="${PYTHONPATH:-}" "${PY:-python3}" "$scripts/aggregate.py" --cell-state "$cell" 2>/dev/null)" || state=""
  [[ -n "$state" ]] || state="rows=0 compared=0 superseded=0 stream_lines=0 unreached=0 problems=0 proposer_tokens_final=None"
  printf '%s\n' "$state"
}

# te_cell_field <name> <state> — one `name=value` field of te_cell_state, or 0 when absent.
te_cell_field() {
  local name="$1" state="$2" kv
  for kv in $state; do
    if [[ "${kv%%=*}" == "$name" ]]; then printf '%s\n' "${kv#*=}"; return 0; fi
  done
  printf '0\n'
}

# te_cell_complete <want> <state> — 0 when the cell's trajectory is complete and clean.
te_cell_complete() {
  local want="$1" state="$2" compared problems
  compared="$(te_cell_field compared "$state")"
  problems="$(te_cell_field problems "$state")"
  [[ "$want" -gt 0 && "$compared" -ge "$want" && "$problems" -eq 0 ]]
}
