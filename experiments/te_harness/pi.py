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

    `PI_BIN` is EXACT and is the one candidate that does not fall through: it is the binary
    the operator named, so an unset one is a default while a set-but-unusable one is an
    error. Falling back would run a CLI nobody chose while `run_config.json` records the
    pinned model and the launch looks healthy -- a campaign measured on a binary it did not
    name.
    """
    explicit = os.environ.get("PI_BIN")
    if explicit:
        if not (os.path.isfile(explicit) and os.access(explicit, os.X_OK)):
            raise RuntimeError(
                f"PI_BIN={explicit!r} is not an executable file. Unset PI_BIN to let the "
                f"lane pick the managed install ({os.path.expanduser(MANAGED_BIN)}) or PATH, "
                f"or point it at a pi that exists and can be executed.")
        return explicit
    for candidate in (os.path.expanduser(MANAGED_BIN), shutil.which("pi")):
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
    unprefixed id on a lane with no TE_PI_PROVIDER is an error, not a guess -- including the
    DeepSeek lane, whose ids (`deepseek-v4-1-flash-1017`) name no vendor at all.
    """
    explicit = (os.environ.get("TE_PI_PROVIDER") or "").strip()
    if explicit:
        return explicit
    if model and "/" in model:
        return model.split("/", 1)[0]
    raise RuntimeError(
        f"pi: model {model!r} names no provider and TE_PI_PROVIDER is unset. The CLI would "
        f"otherwise use whatever provider the operator's settings prefer, which is not a "
        f"cost basis: set TE_PI_PROVIDER (e.g. mistral, deepseek) or pass a vendor-prefixed "
        f"model id (e.g. mistral/{model or 'MODEL'}).")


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


def native_transcript(lines, *, session_id, root, prompt, version=3, binary=""):
    """One attempt's session in the shape pi records one, rebuilt from the events it emitted.

    A pi lane here runs `pi -p --mode json --no-session`, so the only record of an attempt is
    the JSON stream the CLI writes (`parse_stream` reads the same lines for its accounting).
    That stream is pi's own EVENTS (`tool_execution_start` / `tool_execution_end` / `turn_end`),
    not the session FILE the plugin's live path folds -- whose entries are `message`s on an
    id/parentId tree, which is what `tokeneconomizer.knowledge.observation` reads a Pi
    conversation from. This writes that session shape, and nothing else: the session header
    (with the attempt's own absolute `cwd`, the root its reads happened in), the task prompt as
    the conversation's one user message -- a read before it belongs to no work sequence and is
    dropped -- one assistant message per tool call carrying pi's own `toolCallId` and
    arguments, one `toolResult` message per result carrying its text and its error flag, and
    the agent's own written text per turn (the Knowledge Comment). No timestamp is invented:
    an event that carries one passes it through, and the digest orders what it can.

    Nothing is reordered and nothing is re-read: an entry only restates what pi emitted on this
    attempt's own stream, so a read is still attributed to the bytes of the tree the attempt
    ran in. A stream that cannot be parsed contributes no entry rather than a guessed one.
    """
    sid = str(session_id)
    header = {"type": "session", "version": version, "id": sid, "cwd": str(root)}
    if binary:
        header["binary"] = binary
    entries, state = [header], {"parent": sid, "n": 0, "pending": []}

    def add(message, timestamp=None):
        state["n"] += 1
        entry = {"type": "message", "id": f"{sid}#{state['n']}", "parentId": state["parent"],
                 "message": message}
        if timestamp is not None:
            entry["timestamp"] = timestamp
        entries.append(entry)
        state["parent"] = entry["id"]
        return entry

    add({"role": "user", "content": [{"type": "text", "text": prompt or ""}]})
    for line in lines or ():
        try:
            event = json.loads((line or "").strip() or "{}")
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        kind = event.get("type")
        stamp = event.get("timestamp")
        if kind == "tool_execution_start":
            call = event.get("toolCallId") or f"{sid}#call{state['n'] + 1}"
            state["pending"].append(call)
            add({"role": "assistant",
                 "content": [{"type": "toolCall", "id": call,
                              "name": event.get("toolName"),
                              "arguments": event.get("args") or {}}]}, stamp)
        elif kind == "tool_execution_end":
            result = event.get("result") if isinstance(event.get("result"), dict) else {}
            call = event.get("toolCallId") or (state["pending"].pop(0) if state["pending"]
                                               else f"{sid}#call{state['n'] + 1}")
            failed = event.get("isError")
            if failed is None:
                failed = result.get("isError")
            add({"role": "toolResult", "toolCallId": call, "toolName": event.get("toolName"),
                 "isError": bool(failed),
                 "content": [{"type": "text", "text": _entry_text(result.get("content"))}]},
                stamp)
        elif kind == "turn_end":
            message = event.get("message") if isinstance(event.get("message"), dict) else {}
            text = _entry_text(message.get("content"))
            if text.strip():
                add({"role": "assistant", "content": [{"type": "text", "text": text}]},
                    stamp or message.get("timestamp"))
    return entries


def _entry_text(content):
    """The text a pi content field carries: a string, or its `text` blocks joined."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(block.get("text") or "" for block in content
                         if isinstance(block, dict) and block.get("type") == "text")
    return ""


def write_native_transcript(path, lines, **kw):
    """Write `native_transcript` as one JSONL session file; returns how many entries it holds."""
    entries = native_transcript(lines, **kw)
    with open(path, "w", encoding="utf-8") as fh:
        for entry in entries:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return len(entries)


def parse_stream(lines):
    """Accounting for one segment out of pi's JSON stream lines.

    Contract, shared with `_segment_usage`/`_row_from_segment`: the same token key names the
    other lanes use, `num_turns` for accounted turns, and the vendor's own dollar figure.

    Two absences are possible and neither is a zero:

      * a `turn_end` with no `usage` block -- the turn happened, its tokens were not stated.
        The measured turns are still summed and the whole segment is flagged
        `usage_incomplete` (a lower bound), because a flat zero would read as a free turn;
      * turns that state no `cost.total` -- the dollars are then a lower bound too, flagged
        by `cost_usd_vendor_incomplete`, while `cost_usd_vendor: None` still means NO turn
        reported a cost at all (unknown, not free).
    """
    usage = {"input_tokens": 0, "cache_read_input_tokens": 0,
             "cache_creation_input_tokens": 0, "output_tokens": 0}
    turns = 0
    cost = 0.0
    errors = 0
    turns_without_usage = 0
    turns_with_cost = 0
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
            u = message.get("usage")
            if not isinstance(u, dict) or not u:
                turns_without_usage += 1
                continue
            usage["input_tokens"] += int(u.get("input") or 0)
            usage["output_tokens"] += int(u.get("output") or 0)
            usage["cache_read_input_tokens"] += int(u.get("cacheRead") or 0)
            usage["cache_creation_input_tokens"] += int(u.get("cacheWrite") or 0)
            reported = ((u.get("cost") or {}).get("total"))
            if reported is None:
                continue
            turns_with_cost += 1
            cost += float(reported)
    usage.update({
        "num_turns": turns,
        "n_api_calls": turns,
        "tokens_source": "json_stream",
        "stream_output_tokens": usage["output_tokens"],
        "cost_usd_vendor": round(cost, 6) if turns_with_cost else None,
        "cost_usd_vendor_incomplete": bool(turns_with_cost) and turns_with_cost < turns,
        "is_error": bool(turns) and errors == turns,
        "usage_incomplete": bool(turns_without_usage),
        "usage_incomplete_reason": (
            f"{turns_without_usage} of {turns} turn_end events carried no usage"
            if turns_without_usage else ""),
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
    # A segment that reported no cost at all makes the sum a lower bound, exactly as a
    # partly-reported one does: neither half may disappear into the merged figure.
    out["cost_usd_vendor_incomplete"] = (
        any(bool((x or {}).get("cost_usd_vendor_incomplete")) for x in (a, b))
        or (bool(costs) and len(costs) < 2))
    out["tool_calls"] = ((a or {}).get("tool_calls") or []) + ((b or {}).get("tool_calls") or [])
    out["is_error"] = bool((a or {}).get("is_error")) and bool((b or {}).get("is_error"))
    # Incompleteness is CUMULATIVE: an interrupted segment makes the task's accounting a
    # lower bound however complete the other segment was.
    reasons = [r for r in ((a or {}).get("usage_incomplete_reason"),
                           (b or {}).get("usage_incomplete_reason")) if r]
    out["usage_incomplete"] = any(bool((x or {}).get("usage_incomplete")) for x in (a, b))
    if reasons:
        out["usage_incomplete_reason"] = "; ".join(dict.fromkeys(reasons))
    out.setdefault("tokens_source", "json_stream")
    return out


def segment_diagnostic(usage, *, stopped="", returncode=None):
    """Why this segment's accounting is a LOWER BOUND, or "" when it is complete.

    The stream can be incomplete in itself (`parse_stream` flags turns that stated no
    usage), or because the segment ENDED EARLY: a segment this harness stopped (task
    timeout, spiral guard) or a pi killed by a signal never reported its last turn. `stopped`
    names the stop, so the diagnostic says which bound was hit. `returncode=None` means the
    exit status is unknown, which is not evidence of a clean exit -- it is simply not
    evidence either way, so only a NEGATIVE status is read as a signal death.
    """
    reasons = []
    existing = (usage or {}).get("usage_incomplete_reason")
    if existing:
        reasons.append(existing)
    if stopped:
        reasons.append(f"segment stopped by {stopped} before pi finished")
    elif returncode is not None and returncode < 0:
        reasons.append(f"pi was killed by signal {-returncode} before reporting its last turn")
    if not (usage or {}).get("num_turns"):
        reasons.append("pi reported no completed turn, so no usage was measured")
    return "; ".join(dict.fromkeys(reasons))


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
