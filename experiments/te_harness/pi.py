"""The pi coding agent on the host: one headless invocation, one JSON event stream.

This module is to `PiWebBenchRunner` what `te_harness.copilot` is to the Copilot lane: the
CLI's own surface (binary, version, argv, environment, stream parsing) kept in ONE place so
the runner, the probe and the tests cannot disagree about how this agent is called.

Read off pi 1.7.0's own output, not guessed. `pi -p <prompt> --mode json` writes one JSON
object per line:

    {"type": "turn_end", "message": {"usage": {"input": …, "output": …,
                                                "cacheRead": …, "cacheWrite": …,
                                                "totalTokens": …, "cost": {"total": …}}}}
    {"type": "tool_execution_start", "toolName": "bash", "args": {...}}
    {"type": "tool_execution_end",   "toolName": "bash", "result": {"content": [...]}}

so the accounting needs no log mining and no vendor price table: the CLI reports its own
`cost` per turn, in dollars, summed here into `cost_usd_vendor`. That is the one number a
pi row has that neither the Copilot nor the Claude lane can produce from the same place.

**Isolation is the part that must not be improvised.** This harness runs pi while itself
running INSIDE pi: the child inherits PI_SESSION_ID, PI_SESSION_FILE, PI_CODING_AGENT and
the model/reasoning variables of whatever session launched the sweep. Left alone, every
task-run would attach to the operator's session. `run_env` therefore DROPS every `PI_*`
variable, and `build_argv` pins `--agent-dir` (settings, extensions, auth) at a per-task
directory, `--no-session` (nothing to attach to) and `--no-mcp`.

Tool names, as this agent spells them: `bash`, `read`, `write`, `edit`. The network tools
are not built in, so a pi lane's network block is the bash guard's job alone.
"""
import json
import os
import shutil
import subprocess
import tempfile

# The thinking levels pi accepts (`--thinking`). TE's effort knob maps onto them 1:1 for
# the three the sweep uses; the others are not part of a controlled cost basis.
EFFORT_LEVELS = ("off", "minimal", "low", "medium", "high", "xhigh", "max")

# Never prunable: without these the agent cannot do a Web-Bench task at all.
PROTECTED_TOOLS = ("bash", "read", "write", "edit")

# The surface a pi lane loads when extensions and MCP are off. Untooling on this lane is the
# PLUGIN's decision, so the harness's catalog telemetry records this fixed set rather than
# guessing from a stream that does not dump declarations.
DEFAULT_TOOL_CATALOG = {
    "bash": "run a shell command",
    "read": "read a file",
    "write": "write a file",
    "edit": "edit a file",
}

# Not priceable by the harness: pi reports its own cost, so a pinned model is the only
# requirement. These are routing directives, not billable ids.
_ROUTERS = ("", "auto", "agent", "pi", "default")


# Where the managed install puts the CLI, and where an older npm global may still sit.
MANAGED_BIN = "~/.pi/agent/bin/pi"


def pi_bin():
    """The pi binary this lane runs. PI_BIN, then the MANAGED install, then PATH.

    The managed path comes BEFORE PATH on purpose, and this is not tidiness: a stale npm
    global (`/opt/homebrew/bin/pi`, 1.2.0 here) sits on PATH on some hosts, and a sweep that
    exported `/opt/homebrew/bin` first picked it -- every task then died in a second with
    `Error: Unknown option: --agent-dir`, which reads downstream as a model that failed the
    task. The managed install is the one `pi` itself upgrades and the one this harness runs
    under, so it wins regardless of PATH order.
    """
    for candidate in (os.environ.get("PI_BIN"),
                      os.path.expanduser(MANAGED_BIN),
                      shutil.which("pi")):
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return ""


def require_install():
    """The binary, checked for the ONE flag this lane cannot run without.

    `--agent-dir` is what isolates a task's config, extensions and credentials. An older
    pi rejects it with exit 1 before its first turn, which a row reads as a failed task --
    so it is a launch error here, naming the versions, rather than 200 silent zeros.
    """
    path = pi_bin()
    if not path:
        raise RuntimeError(
            "the pi CLI is not on this host: install it, or point PI_BIN at it "
            "(curl -fsSL https://pi.dev/install.sh | bash)")
    try:
        out = subprocess.run([path, "--help"], capture_output=True, text=True, timeout=60,
                             stdin=subprocess.DEVNULL)
        text = (out.stdout or "") + (out.stderr or "")
    except (OSError, subprocess.TimeoutExpired):
        text = ""
    if "--agent-dir" not in text:
        raise RuntimeError(
            f"the pi at {path} ({cli_version(path) or 'version unknown'}) does not support "
            "--agent-dir, which this lane needs to isolate every task's config. Point "
            f"PI_BIN at a current pi (the managed install is {os.path.expanduser(MANAGED_BIN)}).")
    return path


def cli_version(binary):
    """`pi --version`, or "" when it cannot be read (recorded, never fatal)."""
    try:
        out = subprocess.run([binary, "--version"], capture_output=True, text=True,
                             timeout=60, stdin=subprocess.DEVNULL)
        return (out.stdout or out.stderr or "").strip().splitlines()[0][:80]
    except Exception:
        return ""


def normalize_model(model):
    """`auto`/`agent` are routing directives, not model ids: recorded as None."""
    model = (model or "").strip()
    return None if model.lower() in _ROUTERS else model


def validate_priceable(model, agent):
    """A pi row's cost basis is the model id the CLI bills, so it must be pinned."""
    if model is None:
        raise RuntimeError(
            f"{agent}: a pi lane needs a pinned model id (--model/pi MODEL=...); "
            "'auto' is a routing directive and cannot be a cost basis")


def effort_applies(model):
    return model is not None


def provider_for(model):
    """The provider to pin: TE_PI_PROVIDER, else what the model id itself says.

    Both are explicit on purpose. A lane that let the CLI fall back to whatever the
    operator's settings prefer would record `model` for a run that may have billed a
    different provider, which is exactly the cost basis this harness refuses to blur. So an
    unprefixed id on a lane with no TE_PI_PROVIDER is an error, not a guess.
    """
    explicit = os.environ.get("TE_PI_PROVIDER")
    if explicit:
        return explicit
    if model and "/" in model:
        return model.split("/", 1)[0]
    return "mistral"


def agent_dir(run_dir_path):
    """The per-task config dir: settings, extensions, auth, sessions all land here."""
    return os.path.join(run_dir_path, ".pi-agent")


def run_env(extra=None):
    """`os.environ` minus every PI_* variable, plus `extra`.

    The drop is the point: this harness runs inside a pi session, and a child that inherits
    PI_SESSION_FILE / PI_SESSION_ID / PI_CODING_AGENT writes its transcript into the
    operator's own session and reads the operator's own config. `--agent-dir` overrides
    some of it, but not the session handle, and not the `PI_MODEL`/`PI_REASONING_LEVEL`
    preferences that would silently override the lane's pinned model.
    """
    env = {k: v for k, v in os.environ.items() if not k.startswith("PI_")}
    env.pop("PIPESTATUS", None)
    if extra:
        env.update(extra)
    return env


def build_argv(prompt, *, binary="pi", agent_dir_path, model, provider=None, thinking=None,
               exclude_tools=(), extensions=(), extra=(), no_tools=False,
               context_files=True, approve=True):
    """The one invocation: headless, JSON, no session, isolated config dir."""
    argv = [binary, "-p", prompt, "--mode", "json", "--no-session",
            "--agent-dir", agent_dir_path]
    if provider:
        argv += ["--provider", provider]
    if model:
        argv += ["--model", model]
    if thinking:
        argv += ["--thinking", thinking]
    # Web-Bench hands the agent a scratch workspace and no repository: MCP servers, skills
    # and prompt templates would only add a surface the other lanes do not have, and the
    # comparison is per-arm, so every arm gets the same empty one.
    argv += ["--no-mcp", "--no-skills", "--no-prompt-templates"]
    if not context_files:
        argv += ["--no-context-files"]
    if no_tools:
        argv += ["--no-tools"]
    for tool in exclude_tools or ():
        argv += ["--exclude-tools", tool]
    # `--no-extensions` when the lane installs none: the agent dir is already isolated, and
    # this keeps a stray extension in it from changing what the arm pays for. With an
    # extension (the guard, or the TE plugin on a TE arm) discovery stays ON, because
    # `--no-extensions` would disable the very hook the arm is testing.
    if extensions:
        for path in extensions:
            argv += ["-e", path]
    else:
        argv += ["--no-extensions"]
    return argv + list(extra)


def parse_stream(lines):
    """Accounting for one segment out of pi's JSON stream lines.

    Contract, shared with `_segment_usage`/`_row_from_segment`: the same token key names the
    other lanes use, `num_turns` for accounted turns, and the vendor's own dollar figure.
    """
    usage = {"input_tokens": 0, "cache_read_input_tokens": 0,
             "cache_creation_input_tokens": 0, "output_tokens": 0}
    turns = 0
    cost = 0.0
    errors = 0
    tool_calls = []
    for line in lines or ():
        line = (line or "").strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        kind = event.get("type")
        if kind == "tool_execution_start":
            tool_calls.append({"tool": event.get("toolName"), "args": event.get("args") or {}})
        elif kind == "turn_end":
            turns += 1
            message = event.get("message") or {}
            if message.get("stopReason") == "error":
                errors += 1
            u = message.get("usage") or {}
            usage["input_tokens"] += int(u.get("input") or 0)
            usage["output_tokens"] += int(u.get("output") or 0)
            usage["cache_read_input_tokens"] += int(u.get("cacheRead") or 0)
            usage["cache_creation_input_tokens"] += int(u.get("cacheWrite") or 0)
            cost += float(((u.get("cost") or {}).get("total")) or 0.0)
    usage.update({
        "num_turns": turns,
        "n_api_calls": turns,
        "tokens_source": "json_stream",
        "stream_output_tokens": usage["output_tokens"],
        "cost_usd_vendor": round(cost, 6) if cost else None,
        "is_error": bool(turns) and errors == turns,
        "usage_incomplete": False,
        "output_tokens_missing": False,
        "num_turns_recovered": False,
        "tool_calls": tool_calls,
    })
    return usage


def merge_usage(a, b):
    """Two segments of one task (spiral restart) as one accounting dict."""
    out = dict(a or {})
    for key in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens",
                "output_tokens", "num_turns", "n_api_calls", "stream_output_tokens"):
        out[key] = int((a or {}).get(key) or 0) + int((b or {}).get(key) or 0)
    costs = [x for x in ((a or {}).get("cost_usd_vendor"),
                         (b or {}).get("cost_usd_vendor")) if x is not None]
    out["cost_usd_vendor"] = round(sum(costs), 6) if costs else None
    out["tool_calls"] = ((a or {}).get("tool_calls") or []) + ((b or {}).get("tool_calls") or [])
    out["is_error"] = bool((a or {}).get("is_error")) and bool((b or {}).get("is_error"))
    out.setdefault("tokens_source", "json_stream")
    return out


def text_from_stream(lines):
    """The assistant's own words from a pi JSON stream (its answer, not its tool calls)."""
    text = ""
    for line in lines or ():
        try:
            event = json.loads((line or "").strip() or "{}")
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("type") != "turn_end":
            continue
        for block in ((event.get("message") or {}).get("content") or []):
            if isinstance(block, dict) and block.get("type") == "text" and block.get("text"):
                text = block["text"]
    return text


def call(prompt, *, binary, agent_dir_path, model, provider=None, thinking=None,
         timeout=300):
    """One tool-less side call on the lane's own model: the mechanisms' own transport.

    Same isolation rules as a task segment -- no session, no tools, no MCP, no extensions,
    no context files -- and a NEUTRAL cwd, because a judge that could read a workspace would
    be judging something the task's agent never saw.
    """
    neutral = tempfile.mkdtemp(prefix="te_pi_optimizer_cwd_")
    argv = build_argv(prompt, binary=binary, agent_dir_path=agent_dir_path, model=model,
                      provider=provider, thinking=thinking, no_tools=True,
                      context_files=False, approve=False)
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL, env=run_env(), cwd=neutral)
    except (OSError, subprocess.TimeoutExpired):
        return "", {}
    finally:
        shutil.rmtree(neutral, ignore_errors=True)
    usage = parse_stream((done.stdout or "").splitlines())
    return text_from_stream((done.stdout or "").splitlines()), usage


def fatal_config_error(stderr_text):
    """A launch-level refusal hiding in a task's failure: not the same as a bad answer.

    pi refuses an unknown provider/model, an unreadable agent dir and an unauthenticated
    provider before its first turn. Those must stop the lane rather than be filed as
    `resolved: false`, which is what a task that simply failed looks like.
    """
    text = stderr_text or ""
    for marker in ("Unknown provider", "Model not found", "No auth for provider",
                   "not authenticated", "Authentication failed", "401"):
        if marker in text:
            return f"{marker} (see stderr)"
    return ""
