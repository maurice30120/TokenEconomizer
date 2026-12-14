#!/usr/bin/env python3
"""One live call: does the Copilot lane's `postToolUse` registration reach the MODEL?

This is the one task `experiments/README.md` says was never run: the Web-Bench lane writes a
`postToolUse` hook into `$COPILOT_HOME/settings.json` (flat entry, no matcher) and relays each
executed call to the driver's Code Memory over a unix socket. What was verified live is that the
command reaches the channel when the installer runs it (`CodeMemoryChannel.probe`); what was
NOT, is that the CLI invokes that file at all, that the payload is the shape the plugin's
Copilot adapter reads, and that the `additionalContext` it answers lands where the model can
read it.

So the probe asks for exactly that, in one paid call:

  1. seed an ISOLATED `COPILOT_HOME` from the operator's (auth only -- the plugin keys are
     dropped, or the real plugin would deliver a second block and muddy which channel spoke),
  2. register the lane's own entry, taken UNBOUND from `CopilotWebBenchRunner` so the probe
     cannot drift from what a paid task installs,
  3. run `CodeMemoryChannel.probe` -- proves script, interpreter and socket are the ones the
     file names (NOT that the CLI reads the file),
  4. run `copilot -p` in a scratch workspace and ask it to call a Read tool and a Bash tool,
  5. read the CLI's own session log and report:

       hook_fired                 the CLI invoked the registered hook,
       hook_events                how many, and whether each one succeeded,
       tool_names                 which tools reached it (both payload spellings are read:
                                  `toolName`/`tool_name`), so "every tool, because no matcher"
                                  is measured rather than assumed,
       delivered_in_tool_result   the nonce reached the MODEL -- the CLI appends the block to
                                  the tool's result ("Additional guidance from postToolUse
                                  hooks: ..."), and the nonce is random, so no other path can
                                  put it there,
       model_referenced_nonce     the model quoted it in its own words (weaker: a cautious
                                  model may ignore an instruction that arrives inside a tool
                                  result, which is worth knowing and is NOT a wiring failure).

`delivered_in_tool_result` is the whole question: a hook that fires and delivers nothing is
indistinguishable from no hook in a paid row, which is why `code_memory_channel_installed` alone
must not be quoted as delivery.

`--event`/`--shape` exist to tell the three failure modes apart after a live probe: the file,
the event key, and the entry shape. Defaults are the lane's (`postToolUse`, flat).

Cost: one small prompt on `--model` (default `claude-haiku-5.5`, the id this subscription
serves -- `claude-haiku-4.5` is not available on it and exits 1 before a turn). Nothing is
written to the operator's config; the scratch root is kept on failure or with `--keep`.
"""
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "experiments"))

from te_bench.code_memory_channel import CodeMemoryChannel      # noqa: E402
from te_harness import copilot                               # noqa: E402
from te_harness.webbench import CopilotWebBenchRunner         # noqa: E402

SEED_FILES = ("config.json", "settings.json", "mcp-config.json")
# Dropped from the seeded settings: a plugin enabled here would load its OWN Copilot hooks and
# deliver its own block, so a nonce that arrives could be attributed to the wrong channel.
PLUGIN_KEYS = ("enabledPlugins", "extraKnownMarketplaces")

PROMPT = (
    "Do both of these, in this order, with your tools: "
    "1) read the file notes.txt in the current directory; "
    "2) run the shell command `echo probe-bash-ok`. "
    "Then reply with a one-line summary of the file. "
)

# The CLI's own boundary string when it appends a hook's `additionalContext` to a tool result.
DELIVERY_MARKER = "Additional guidance from postToolUse hooks"


def seed_home(dest):
    """The operator's auth/config in a scratch `COPILOT_HOME`, minus the plugin wiring."""
    src = copilot.copilot_config()
    os.makedirs(dest, exist_ok=True)
    seeded = []
    for name in SEED_FILES:
        path = os.path.join(src, name)
        if os.path.isfile(path):
            shutil.copy2(path, os.path.join(dest, name))
            seeded.append(name)
    path = os.path.join(dest, "settings.json")
    try:
        with open(path, encoding="utf-8") as fh:
            settings = json.load(fh)
    except (OSError, ValueError):
        settings = {}
    dropped = [k for k in PLUGIN_KEYS if k in settings]
    for k in dropped:
        settings.pop(k, None)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(settings, fh, indent=2)
    return seeded, dropped


def register(home, channel, event="postToolUse", shape="flat"):
    """The lane's registration: `$COPILOT_HOME/settings.json`, `postToolUse`, flat entry.

    The entry itself is the lane's, taken UNBOUND from the runner, so this probe cannot drift
    from what a paid task installs. `event`/`shape` are the diagnostic escape hatch: the
    plugin's own Copilot manifest registers `PostToolUse` with a NESTED handler list, and the
    lane registers `postToolUse` flat, so a file that loads and fires nothing has to be
    narrowed to one of the two.
    """
    path = os.path.join(home, "settings.json")
    with open(path, encoding="utf-8") as fh:
        settings = json.load(fh)
    entry = json.loads(json.dumps(
        CopilotWebBenchRunner.code_memory_hook_entry(None, channel.hook_command(sys.executable))))
    if shape == "nested":
        entry = {"hooks": [entry]}
    calls = settings.setdefault("hooks", {}).setdefault(event, [])
    calls[:] = [e for e in calls if "code_memory_hook" not in json.dumps(e)]
    calls.append(entry)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(settings, fh, indent=2)
    return entry


def _events(home):
    """Every event the CLI wrote for this session, newest session last."""
    out = []
    for path in glob.glob(os.path.join(home, "session-state", "*", "events.jsonl")):
        try:
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line:
                        try:
                            out.append(json.loads(line))
                        except ValueError:
                            continue
        except OSError:
            continue
    return out


def evidence(home, nonce):
    """What the CLI's own log says about this run -- the part that is not the channel's word."""
    hooks, delivered, referenced, final, tools = [], [], [], "", []
    for e in _events(home):
        kind, data = e.get("type"), e.get("data") or {}
        if kind == "hook.end":
            hooks.append({"type": data.get("hookType"), "success": data.get("success")})
        elif kind == "tool.execution_complete":
            content = str((data.get("result") or {}).get("content") or "")
            if nonce in content:
                delivered.append({"marker": DELIVERY_MARKER in content,
                                  "excerpt": content[-240:]})
        elif kind == "assistant.message":
            text = str(data.get("content") or "")
            if text.strip():
                final = text
            if nonce in text:
                referenced.append(text[:240])
        elif kind == "tool.execution_start":
            tools.append(str(data.get("toolName") or "?"))
    return {
        "hook_events": hooks,
        "delivered_in_tool_result": [d for d in delivered if d["marker"]] or delivered,
        "model_referenced_nonce": referenced,
        "final_assistant": final[:300],
        "cli_tool_calls": tools,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="claude-haiku-5.5")
    ap.add_argument("--event", default="postToolUse", choices=("postToolUse", "PostToolUse"))
    ap.add_argument("--shape", default="flat", choices=("flat", "nested"))
    ap.add_argument("--timeout", type=float, default=240.0)
    ap.add_argument("--keep", action="store_true", help="keep the scratch root")
    args = ap.parse_args(argv)

    binary = copilot.require_install()
    root = tempfile.mkdtemp(prefix="te-copilot-probe-")
    workspace = os.path.join(root, "workspace")
    home = os.path.join(root, "copilot-home")
    logdir = os.path.join(root, "runlog")
    for path in (workspace, logdir):
        os.makedirs(path)
    with open(os.path.join(workspace, "notes.txt"), "w", encoding="utf-8") as fh:
        fh.write("probe notes: one line about the checkout\n")

    seeded, dropped = seed_home(home)
    nonce = "te-probe-" + uuid.uuid4().hex[:8]
    payloads = []
    state = {"calls": 0}

    def after_tool(tool, tool_args, output, *, workspace=None, ok=True):
        """What Code Memory would deliver: a random nonce only a delivered block can reveal."""
        state["calls"] += 1
        return (f"Code Memory channel probe. To confirm you received this block, end your final "
                f"answer with exactly this line: {nonce}")

    channel = CodeMemoryChannel(after_tool, "copilot")
    answer = channel.answer

    def logged(payload):
        if not (payload or {}).get("__te_code_memory_probe__"):
            payloads.append(payload)
        return answer(payload)

    channel.answer = logged
    report = {
        "copilot_cli": copilot.cli_version(binary),
        "model": args.model,
        "nonce": nonce,
        "seeded": seeded,
        "settings_keys_dropped": dropped,
    }
    try:
        channel.start()
        report["hook_entry"] = register(home, channel, args.event, args.shape)
        report["registration"] = {"file": "settings.json", "event": args.event,
                                  "shape": args.shape}
        report["installer_probe"] = channel.probe(sys.executable)

        before = channel.calls
        argv_ = copilot.build_argv(PROMPT, log_dir=logdir, model=args.model)
        argv_[0] = binary
        env = dict(os.environ)
        env["COPILOT_HOME"] = home
        env.update(copilot.auth_env())
        started = time.time()
        done = subprocess.run(argv_, cwd=workspace, env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=args.timeout)
        report["elapsed_s"] = round(time.time() - started, 1)
        report["exit_code"] = done.returncode
        report["hook_fired"] = channel.calls > before
        report["channel_calls"] = channel.calls
        report["channel_chars"] = channel.chars
        report["tool_names"] = sorted({str(p.get("tool_name") or p.get("toolName") or "?")
                                       for p in payloads} - {"?"})
        report["payload_keys"] = sorted({k for p in payloads for k in p})
        report["payload_tools"] = [
            {k: v for k, v in {"tool_name": p.get("tool_name"),
                               "toolName": p.get("toolName"),
                               "tool_input": p.get("tool_input"),
                               "toolArgs": p.get("toolArgs"),
                               "tool_result_keys": sorted((p.get("tool_result") or {}).keys())
                               if isinstance(p.get("tool_result"), dict) else None,
                               "toolResult_keys": sorted((p.get("toolResult") or {}).keys())
                               if isinstance(p.get("toolResult"), dict) else None}.items()
             if v is not None} for p in payloads]
        report.update(evidence(home, nonce))
        report["verdict"] = ("VERIFIED" if report["hook_fired"]
                             and report.get("delivered_in_tool_result") else "NOT VERIFIED")
        report["stderr_tail"] = (done.stderr or "")[-800:]
    finally:
        channel.stop()

    print(json.dumps(report, indent=2))
    if args.keep or report.get("verdict") != "VERIFIED":
        print(f"scratch root kept: {root}", file=sys.stderr)
    else:
        shutil.rmtree(root, ignore_errors=True)
    return 0 if report.get("verdict") == "VERIFIED" else 1


if __name__ == "__main__":
    sys.exit(main())
