#!/usr/bin/env python3
"""The Vibe Web-Bench lane, offline: read -> digest -> proposal -> admission -> delivery.

This is the LOCAL PILOT of spec #99 step 3 (seam 1), not a second harness. It runs the
benchmark's own entry points, unchanged:

  * `experiments/scripts/run_experiment.py` drives the stream, and its
    `--runner te_harness.webbench:make_runner` resolves to `VibeWebBenchRunner`;
  * the REAL latest-stable Vibe CLI runs each attempt, and the REAL Web-Bench evaluator grades it;
  * the only substitution is the provider: `tests/drivers/vibe_local.py`'s scripted
    OpenAI-compatible server on loopback answers the model's requests, reached through the
    lane's documented `TE_VIBE_API_BASE` override. No key, no remote call, no spend.

What it proves, with the artifacts to show for it: a session's observed read of one file
lands in the fold's digest, the proposer proposes a Code Memory on it, admission accepts it,
the state file keeps it, and a LATER task's tool call naming that file gets the card's exact
text appended AFTER `post_tool` -- visible in the request the model receives. Two negative
controls run in the same stream: a call that names nothing, and a call whose proof the agent
has just invalidated, must both deliver nothing.

The scripted provider's choices are what make the run cheap and deterministic, so they are
unit-tested in `tests/test_webbench_vibe_lane.py`; this file is run by the marked pilot test
(`TE_LOCAL_VIBE=1`) and by hand. Its last line of stdout is the JSON report.

The report also RECONCILES the run's own artifacts, which is #101's second criterion on this
lane: the row's tokens against the sum of the attempts' native Vibe exports, and the row's
`optimizer_tokens` against the ledger's charge for the proposer's side call, with no tolerance
on either. The exports are read here, before this script's cleanup deletes them.
"""
import glob
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "experiments"))

from te_harness.vibe import stable_version  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "vibe_local", Path(__file__).with_name("vibe_local.py"))
vibe_local = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vibe_local)

MODEL = "deepseek-v4-1-flash-1017"
ARM = "code-memory-only"
# The card the proposer grounds on the observed read. It stays inside the file the proof
# covers: naming another EXISTING workspace file makes admission refuse it as
# `uncovered-file`, which is the product's rule and not something a pilot may bend.
INJECTION = ("calc.js funnels every operator button through calculate()'s OPERATORS table, "
             "so a new operator is one entry in OPERATORS that applyOperator() resolves.")
CLAIM = INJECTION
FACT_ID = "calculator-operators"
PROPOSER = "Mine repository-specific Code Memory"

CALC_JS = """// The calculator's one dispatch point.
const OPERATORS = {
  sqrt: (x) => Math.sqrt(x),
  square: (x) => Math.pow(x, 2),
  reciprocal: (x) => 1 / x,
  sin: (x) => Math.sin(x),
}

let displayValue = ''

function applyOperator(name) {
  return OPERATORS[name](eval(displayValue)).toString()
}

function calculate(token) {
  if (token === 'C') {
    displayValue = ''
  } else if (OPERATORS[token]) {
    displayValue = applyOperator(token)
  } else if (token === '=') {
    try {
      displayValue = eval(displayValue).toString()
    } catch (error) {
      displayValue = 'Error'
    }
  } else {
    displayValue += token
  }
  document.getElementById('display').value = displayValue
}
"""

CLEAR = """        <button onclick="calculate('C')" style="grid-column: span 4">
          Clear
        </button>"""

PAGE = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <title>Simple Calculator</title>
    <style>
      .calculator { width: 300px; margin: 40px auto; }
      #display { width: 100%; height: 40px; text-align: right; font-size: 24px; }
      .buttons { display: grid; grid-template-columns: repeat(4, 1fr); gap: 5px; }
      button { padding: 10px; font-size: 18px; }
    </style>
  </head>
  <body>
    <div class="calculator">
      <input type="text" class="display" id="display" readonly />
      <div class="buttons">
        <button onclick="calculate('7')">7</button>
        <button onclick="calculate('8')">8</button>
        <button onclick="calculate('9')">9</button>
        <button onclick="calculate('/')">/</button>
        <button onclick="calculate('4')">4</button>
        <button onclick="calculate('5')">5</button>
        <button onclick="calculate('6')">6</button>
        <button onclick="calculate('*')">*</button>
        <button onclick="calculate('1')">1</button>
        <button onclick="calculate('2')">2</button>
        <button onclick="calculate('3')">3</button>
        <button onclick="calculate('-')">-</button>
        <button onclick="calculate('0')">0</button>
        <button onclick="calculate('.')">.</button>
        <button onclick="calculate('=')">=</button>
        <button onclick="calculate('+')">+</button>
""" + CLEAR + """
      </div>
    </div>
    <script src="calc.js"></script>
  </body>
</html>
"""

TASKS = {
    "init": "generate a calculator in a single HTML file",
    "task-1": "add button sqrt with text",
    "task-2": "add button square with text",
    "task-3": "add button reciprocal with text",
    "task-4": "add button sin with text",
}
# Each task's button goes immediately AFTER Clear: every Web-Bench spec locates its own as
# `button:text("Clear") + button:text(...)`, chained in task order.
BUTTONS = {
    "task-1": '        <button onclick="calculate(\'sqrt\')">√</button>',
    "task-2": ('        <button onclick="calculate(\'sqrt\')">√</button>\n'
               '        <button onclick="calculate(\'square\')">^2</button>'),
    "task-3": ('        <button onclick="calculate(\'sqrt\')">√</button>\n'
               '        <button onclick="calculate(\'square\')">^2</button>\n'
               '        <button onclick="calculate(\'reciprocal\')">1/x</button>'),
    "task-4": ('        <button onclick="calculate(\'sqrt\')">√</button>\n'
               '        <button onclick="calculate(\'square\')">^2</button>\n'
               '        <button onclick="calculate(\'reciprocal\')">1/x</button>\n'
               '        <button onclick="calculate(\'sin\')">sin</button>'),
}
# The task whose read is where the card is due: the proposer ticks at the 4th fold
# (PROPOSE_EVERY=5, `last_propose` starting at -1), so the card exists once task-3 folded.
DELIVERY_TASK = "task-4"

REQUESTS = []           # every provider request, in order: what the model actually received
CALLS = {"n": 0}


# ---- the scripted provider's decisions ------------------------------------------------------
def texts_of(data):
    """Every string the model can see in one request: messages, tool results, calls."""
    out = []
    for message in data.get("messages") or []:
        content = message.get("content")
        if isinstance(content, str):
            out.append(content)
        elif isinstance(content, list):
            out += [block.get("text", "") for block in content
                    if isinstance(block, dict) and block.get("type") == "text"]
        for call in message.get("tool_calls") or []:
            out.append(json.dumps(call))
    return "\n".join(out)


def tool_delta(name, args):
    """One tool call, with its OWN id: Vibe keys a turn's arguments by the streamed call id,
    so reusing one merges a later call's arguments into an earlier call's."""
    CALLS["n"] += 1
    return {"role": "assistant",
            "tool_calls": [{"index": 0, "id": f"call_{CALLS['n']}", "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args)}}]}


def text_delta(text):
    return {"role": "assistant", "content": text}


def index_with(task):
    """The page carrying this task's buttons. Built from the pilot's own constant page, so
    every attempt ships deterministic bytes and the stable `calc.js` is what gets read."""
    return PAGE.replace(CLEAR, CLEAR + "\n" + BUTTONS[task]) if task in BUTTONS else PAGE


def _started(task):
    """How many attempts of `task` have begun: a request with no tool result is one."""
    return sum(1 for request in REQUESTS
               if TASKS[task] in texts_of(request)
               and not any(m.get("role") == "tool" for m in request.get("messages") or []))


def _newest_ref(prompt):
    """The ref of the newest session in the digest -- the only tree the fold still holds.

    An older session's attempt tree is released when the next task starts, so a proof cited
    on it no longer verifies: admission would refuse `stale-proof`, which is the product
    working, not something the pilot should paper over.
    """
    ids = re.findall(r'"id": "([^"]+#attempt\d+)/\d+"', prompt)
    refs = re.findall(r'"([^"]+#attempt\d+/\d+\.\d+)"', prompt)
    mine = [ref for ref in refs if ids and ref.startswith(ids[-1] + "/")] or refs
    return mine[-1] if mine else None


def script(data):
    """What the scripted provider answers: one turn's decision, per task and attempt."""
    prompt = texts_of(data)
    tools = [tool["function"]["name"] for tool in data.get("tools") or []]
    results = [m for m in data.get("messages") or [] if m.get("role") == "tool"]

    def tool(suffix):
        return next(name for name in tools if name.endswith(suffix))

    if PROPOSER in prompt:
        ref = _newest_ref(prompt)
        facts = [{"id": FACT_ID, "claim": CLAIM, "injection": INJECTION,
                  "sources": [{"ref": ref}], "detector": {"kind": "proof"}}] if ref else []
        return text_delta(json.dumps({"extractors": [], "facts": facts})), "stop"

    task = next((name for name, mark in TASKS.items() if mark in prompt), None)
    if task is None:
        return text_delta("Nothing to call here."), "stop"

    if task == "init":
        # The mechanism first, then the page that loads it: `calc.js` never changes again,
        # which is what lets the same observed bytes be proved in every later attempt.
        if not results:
            return tool_delta(tool("write_file"),
                              {"path": "calc.js", "content": CALC_JS}), "tool_calls"
        if len(results) == 1:
            return tool_delta(tool("write_file"),
                              {"path": "index.html",
                               "content": index_with("init")}), "tool_calls"
        return text_delta("Done."), "stop"

    if task == "task-1" and _started(task) == 1:
        # Attempt 1: observe, change nothing. The evaluator grades it red -- which is what
        # exercises the per-attempt fold -- and its read is still absorbed, one unit each.
        if not results:
            return tool_delta(tool("read_file"), {"path": "calc.js"}), "tool_calls"
        return text_delta("Nothing to change yet."), "stop"

    if task == DELIVERY_TASK:
        # The delivery task: the read is where the card is due, `ls` names nothing, the write
        # invalidates the proof, and `cat` of the changed file must then deliver nothing.
        if not results:
            return tool_delta(tool("read_file"), {"path": "calc.js"}), "tool_calls"
        if len(results) == 1:
            return tool_delta(tool("bash"), {"command": "ls"}), "tool_calls"
        if len(results) == 2:
            return tool_delta(tool("write_file"),
                              {"path": "calc.js",
                               "content": CALC_JS + "// edited after the read\n"}), "tool_calls"
        if len(results) == 3:
            return tool_delta(tool("bash"), {"command": "cat calc.js"}), "tool_calls"
        if len(results) == 4:
            return tool_delta(tool("write_file"),
                              {"path": "index.html",
                               "content": index_with(task)}), "tool_calls"
        return text_delta("Done."), "stop"

    # Every other task: observe the stable mechanism, then ship this task's page.
    if not results:
        return tool_delta(tool("read_file"), {"path": "calc.js"}), "tool_calls"
    if len(results) == 1:
        return tool_delta(tool("write_file"),
                          {"path": "index.html", "content": index_with(task)}), "tool_calls"
    return text_delta("Done."), "stop"


# ---- the run ---------------------------------------------------------------------------------
def main():
    vision = _require()
    root = Path(tempfile.mkdtemp(prefix="te-vibe-lane-"))
    port, server = _serve()
    try:
        report = _run(root, port, vision)
    finally:
        server.shutdown()
        keep = os.environ.get("TE_LOCAL_VIBE_KEEP")
        if keep:
            # The Vibe home's plugin cache is read-only; the evidence is the run's own files
            # plus what the model received, which is dumped beside them.
            shutil.copytree(root, keep, dirs_exist_ok=True, ignore=shutil.ignore_patterns(
                ".vibe-home", "ws-attempt*", "plugins"))
            Path(keep).mkdir(parents=True, exist_ok=True)
            Path(keep, "provider_requests.json").write_text(
                json.dumps(REQUESTS, ensure_ascii=False), encoding="utf-8")
        shutil.rmtree(root, ignore_errors=True)
    # ONE line: the report is the pilot's contract with its caller (and with the marked test).
    print(json.dumps(report, ensure_ascii=False))
    if report["failed"]:
        print("the lane did not prove the chain: " + ", ".join(report["failed"]),
              file=sys.stderr)
        recon = report.get("reconciliation") or {}
        for problem in (recon.get("missing_exports", []) + recon.get("token_gaps", [])
                        + recon.get("proposer_gaps", [])):
            print("reconciliation: " + problem, file=sys.stderr)
        raise SystemExit(1)


def _host_home():
    """The operator's real home, not `$HOME`: the test fixtures relocate `$HOME` to an empty
    directory, and the pilot must still find the installed CLI and the checkout."""
    try:
        import pwd
        return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except (ImportError, KeyError, OSError):
        return Path(os.path.expanduser("~"))


def _require():
    binary = (os.environ.get("VIBE_BIN") or shutil.which("vibe")
              or str(_host_home() / ".local/share/uv/tools/mistral-vibe/bin/vibe"))
    if not os.path.isfile(binary):
        raise SystemExit(f"no Vibe CLI at {binary!r}: install the latest stable Vibe or set VIBE_BIN")
    version = subprocess.run([binary, "--version"], capture_output=True, text=True,
                             timeout=60, stdin=subprocess.DEVNULL).stdout.strip()
    try:
        version = stable_version(version)
    except RuntimeError:
        raise SystemExit(f"this pilot needs a stable Vibe release, found {version!r}") from None
    web = (os.environ.get("TE_WEBBENCH_REPO")
           or str(_host_home() / "te_data" / "web-bench"))
    if not os.path.isfile(os.path.join(web, "apps", "eval", "dist", "index.js")):
        raise SystemExit(f"no built Web-Bench evaluator under {web!r}: set TE_WEBBENCH_REPO "
                         f"to a checkout built with `rush build --to @web-bench/eval`")
    return {"binary": binary, "version": version, "webbench": os.path.realpath(web)}


def _serve():
    vibe_local.requests = REQUESTS
    vibe_local.SCRIPT = script
    server = HTTPServer(("127.0.0.1", 0), vibe_local.Provider)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server.server_port, server


def _env(port, vision):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("VIBE_") and not k.startswith("TE_")}
    env.update({
        "VIBE_BIN": vision["binary"],
        # The scripted provider never reads it; Vibe insists the variable exists.
        "MISTRAL_API_KEY": "te-local-pilot-no-remote-call",
        "TE_VIBE_API_BASE": f"http://127.0.0.1:{port}/v1",
        "TE_WEBBENCH_REPO": vision["webbench"],
        "TOKENECONOMIZER_WEBBENCH_PROJECTS": os.path.join(vision["webbench"], "projects"),
        "TE_WEBBENCH_RETRY": "2",
        "TE_WEBBENCH_TASK_TIMEOUT": "180",
        "TE_MAX_TURNS": "20",
        "NO_COLOR": "1",
    })
    # The evaluator's grading is Playwright's, and Playwright keeps its browsers in the
    # operator's home. A caller that relocated `$HOME` (the test fixtures do) would grade
    # every task red for a reason that has nothing to do with the lane, so the browser cache
    # is stated explicitly and `HOME` is put back: this layer is the benchmark's, and only
    # the agent's own task environment relocates it (`vibe.run_env`).
    browsers = _host_home() / "Library" / "Caches" / "ms-playwright"
    env["HOME"] = str(_host_home())
    if browsers.is_dir():
        env["PLAYWRIGHT_BROWSERS_PATH"] = str(browsers)
    return env


def _run(root, port, vision):
    env = _env(port, vision)
    env["TOKENECONOMIZER_WEBBENCH_TASKS"] = str(root / "tasks.json")
    subprocess.run([sys.executable, str(ROOT / "experiments" / "scripts"
                                        / "export_webbench_tasks.py")],
                   env=env, check=True, capture_output=True, text=True, timeout=120)
    arm_root = root / "results" / ARM / "calculator_s0"
    if list(arm_root.glob("code_memory_state/*.json")):
        raise SystemExit(f"{arm_root} is not a fresh series; the pilot starts from empty state")
    # The digest the fold starts FROM, read off the state before the first task runs: the
    # report never states a `before` it did not measure.
    before = _digest_before(arm_root)
    cmd = [sys.executable, str(ROOT / "experiments" / "scripts" / "run_experiment.py"),
           "--arm", ARM, "--agent", "vibe", "--model", MODEL, "--repo", "calculator",
           "--adapter", "webbench", "--tasks-file", env["TOKENECONOMIZER_WEBBENCH_TASKS"],
           "--workload", str(ROOT / "experiments" / "workloads" / "webbench.json"),
           "--limit", str(len(TASKS)), "--results-root", str(root / "results"),
           "--runner", "te_harness.webbench:make_runner", "--fresh", "--seed", "0"]
    done = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=3000)
    if done.returncode:
        print(done.stdout[-6000:], file=sys.stderr)
        print(done.stderr[-6000:], file=sys.stderr)
        raise SystemExit(f"the lane failed (rc={done.returncode})")
    return _report(arm_root, vision, port, before)


# ---- what the run left on disk, read back as evidence ---------------------------------------
def _task_rows(arm_root):
    """Per-task `row.json`: what the driver wrote for each task (attempts, verdicts, tokens)."""
    rows = {}
    for path in arm_root.glob("*/row.json"):
        row = json.loads(path.read_text(encoding="utf-8"))
        rows[row.get("instance")] = row
    return rows


def _stream_rows(arm_root):
    rows = {}
    for path in arm_root.glob("_streams/*__stream.jsonl"):
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            rows[row.get("instance")] = row
    return rows


def _state(arm_root):
    paths = sorted(arm_root.glob("code_memory_state/*.json"))
    if not paths:
        raise SystemExit(f"no Code Memory state was written under {arm_root}")
    return json.loads(paths[-1].read_text(encoding="utf-8")), str(paths[-1])


def _digest_counts(digest):
    """The digest as a reader can count it: one unit is one observed read of one file."""
    sessions = digest.get("sessions") or []
    units = [unit for session in sessions for unit in (session.get("units") or [])]
    return {"sessions": sum(1 for session in sessions if session.get("units")),
            "reads": sum(len(unit.get("refs") or []) for unit in units),
            "files": len({unit.get("path") for unit in units})}


def _digest_before(arm_root):
    """The digest the series STARTED from: the state as it stood before the first fold.

    Measured, not written down. The pilot refuses a non-fresh series (`_run`), so what it finds
    here is the state no fold has touched yet -- an absent state file, whose digest is empty.
    A figure nobody measured is a claim: if a run ever started from a kept series, this reads
    that series' digest and the report's after/before comparison sees it.
    """
    paths = sorted(arm_root.glob("code_memory_state/*.json"))
    state = json.loads(paths[-1].read_text(encoding="utf-8")) if paths else {}
    return _digest_counts((state or {}).get("digest") or {})


def _cards(rows):
    """The product's own injection counter, on both bases it keeps, from the stream's rows.

    `code_memory.cards_injected` is a RUNNING TOTAL of the series, so it is read once -- the last
    line's -- and never summed; `code_memory.ledger.per_task.cards` is the task's own share and
    adds up to it. Both are the product's counters: the model's requests only say what a call
    DELIVERED, which is what the negative controls check.

    `DELIVERY_TASK` is where both controls run and where its one card is due: five tool calls,
    one card, so its own share settling on 1 is what says neither control injected anything.
    """
    per_task = {task: ((((row.get("code_memory") or {}).get("ledger") or {})
                        .get("per_task") or {}).get("cards"))
                for task, row in rows.items()}
    total = max([(row.get("code_memory") or {}).get("cards_injected") or 0
                 for row in rows.values()] or [0])
    return {"injected": total, "per_task": per_task,
            "per_task_total": sum(value or 0 for value in per_task.values())}


def _native_exports(run_dir):
    """`{attempt number: native session}` for every export this task kept.

    The harness opens one per attempt, beside that attempt's own workspace
    (`_attempt_record` writes `vibe-export-attempt<N>-<suffix>/session`), and keeps it: this is
    what the CLI itself recorded, read here before the pilot's cleanup takes the run away.
    """
    found = {}
    for path in sorted(glob.glob(os.path.join(run_dir or "", "vibe-export-attempt*", "session"))):
        match = re.search(r"vibe-export-attempt(\d+)-", os.path.basename(os.path.dirname(path)))
        if match:
            found[int(match.group(1))] = path
    return found


def _reconcile(full, stream):
    """The row, the ledger and the native exports, reconciled on the run's own artifacts (#101).

    Three records of one task's spend, each written by a different layer: the row FILE
    (`row.json`: the token counters, and where the run's own directory is), the native export of
    each attempt (what the Vibe CLI recorded, read through `tokeneconomizer.trace.vibe.usage`),
    and the mechanism ledger's charge for the proposer's side call, which the fold rides onto
    the series' STREAM line rather than onto the row file.

    Tokens are compared with NO tolerance: one token of difference is a second charge or an
    attempt whose export went missing, never a rounding. A missing or unreadable export is
    reported by the attempt it belongs to. The proposer's charge is the row's own number
    rounded by the ledger to a thousandth, so that comparison is made on the ledger's rounding.
    """
    from tokeneconomizer.trace.vibe import usage
    keys = ("input_tokens", "output_tokens", "cache_read_input_tokens",
            "cache_creation_input_tokens")
    facts = {"tasks": {}, "tokens": {"row": 0, "native": 0},
             "proposer": {"row": 0.0, "ledger": 0.0},
             "missing_exports": [], "token_gaps": [], "proposer_gaps": []}
    for instance, row in sorted(full.items()):
        run_dir = row.get("run_dir") or ""
        exports = _native_exports(run_dir)
        attempts = int(row.get("webbench_attempts") or 0)
        if not attempts:
            facts["missing_exports"].append(f"{instance}: the row records no attempt to check")
        for index in range(1, attempts + 1):
            if index not in exports:
                facts["missing_exports"].append(
                    f"{instance} attempt {index}: no native export under {run_dir!r}")
        native = dict.fromkeys(keys, 0)
        for index, path in sorted(exports.items()):
            recorded = usage(path)
            if recorded.get("usage_status") != "complete":
                facts["missing_exports"].append(
                    f"{instance} attempt {index}: native usage is "
                    f"{recorded.get('usage_status')!r}, not a complete one ({path})")
                continue
            for key in keys:
                native[key] += recorded.get(key) or 0
        mine = {key: int(row.get(key) or 0) for key in keys}
        for key in keys:
            if mine[key] != native[key]:
                facts["token_gaps"].append(
                    f"{instance}: row {key}={mine[key]}, its {len(exports)} native export(s) "
                    f"sum to {native[key]}")
        ledger = (stream.get(instance) or {}).get("code_memory") or {}
        charge = ((ledger.get("ledger") or {}).get("per_task") or {}).get("proposer_tokens")
        charged = round(float(row.get("optimizer_tokens") or 0), 3)
        if charge is None:
            facts["proposer_gaps"].append(
                f"{instance}: the ledger records no charge for the proposer's side call")
            charge = 0.0
        elif charged != round(float(charge), 3):
            facts["proposer_gaps"].append(
                f"{instance}: row optimizer_tokens={charged} but the ledger charged {charge}")
        facts["proposer"]["row"] += charged
        facts["proposer"]["ledger"] += round(float(charge), 3)
        for key in keys:
            facts["tokens"]["row"] += mine[key]
            facts["tokens"]["native"] += native[key]
        facts["tasks"][instance] = {
            "attempts": attempts, "exports": sorted(exports), "row": mine, "native": native,
            "optimizer_tokens": charged, "ledger_proposer_tokens": charge}
    return facts


def _card_text(injection):
    """The block the product renders for one card (the stage's own header and shape)."""
    from tokeneconomizer.code_memory.stage import code_memory_block
    return code_memory_block(["- " + json.dumps(injection, ensure_ascii=False)])


def _tool_results(request):
    """`{tool_call_id: content}` for the tool results this request carries."""
    out = {}
    for message in request.get("messages") or []:
        if message.get("role") == "tool" and message.get("tool_call_id"):
            content = message.get("content")
            out[message["tool_call_id"]] = (content if isinstance(content, str)
                                            else json.dumps(content))
    return out


def _calls_by_id(request):
    """`{tool_call_id: (name, args)}` for the tool calls this request's history names."""
    out = {}
    for message in request.get("messages") or []:
        for call in message.get("tool_calls") or []:
            function = call.get("function") or {}
            try:
                args = json.loads(function.get("arguments") or "{}")
            except ValueError:
                args = {}
            out[call.get("id")] = (function.get("name") or "", args)
    return out


def _result_label(content, name, args):
    """What a tool result was: the name and its own argument, whichever the request shows.

    Vibe does not necessarily repeat an assistant `tool_calls` block in the history it sends,
    so the call's identity is also read off the result payload the tool itself produced --
    the same bytes the evaluator's grading sees.
    """
    if args.get("command"):
        return f"{name}:{args['command']}"
    if args.get("path"):
        return f"{name}:{args['path']}"
    try:
        payload = json.loads(content)
    except ValueError:
        payload = {}
    if isinstance(payload, dict):
        for key in ("command", "path"):
            if isinstance(payload.get(key), str) and payload[key]:
                return f"{name}:{payload[key][:120]}"
    return name or "result"


def _delivery():
    """Where the card first appears in a model request, and what the controls did NOT add.

    Counted off the request the model RECEIVED (never off an internal counter), and counted
    as occurrences: Vibe may carry the hook's context beside the tool result rather than
    inside it, so the honest claim is "the exact text is in this request, exactly once" --
    and a control that appended anything would make it two.
    """
    card = _card_text(INJECTION)
    found = {"text": card, "header": card.splitlines()[0], "request_before": "",
             "request_after": "", "call": None, "task": DELIVERY_TASK, "attempt": 1,
             "excerpt": "", "occurrences": [], "after_each_call": {}}
    for index, request in enumerate(REQUESTS):
        text = texts_of(request)
        if DELIVERY_TASK not in text or PROPOSER in text:
            continue
        count = text.count(INJECTION)
        found["occurrences"].append(count)
        calls = _calls_by_id(request)
        for call_id, content in _tool_results(request).items():
            name, args = calls.get(call_id, ("", {}))
            found["after_each_call"][_result_label(content, name, args)] = count
        if count and not found["request_after"]:
            found["request_after"] = text
            found["request_before"] = (texts_of(REQUESTS[index - 1]) if index else "")
            found["call"] = str(sorted(found["after_each_call"]))[:200]
            at = text.find(card if card in text else INJECTION)
            found["excerpt"] = text[max(0, at - 160):at + len(card) + 80]
    controls = {}
    for tail, key in ((":ls", "no_signal"), (":cat calc.js", "stale_proof")):
        seen = {call: count for call, count in found["after_each_call"].items()
                if call.endswith(tail)}
        controls[key] = {"call": tail.lstrip(":"), "observed": bool(seen),
                         "cards": (max(seen.values()) - 1) if seen else None}
    found["max_occurrences"] = max(found["occurrences"] or [0])
    return found, controls


def _report(arm_root, vision, port, before):
    rows = _stream_rows(arm_root)
    full = _task_rows(arm_root)
    state, state_path = _state(arm_root)
    code_memory = [{"id": fid, "rev": (fact.get("spec") or {}).get("rev"),
                  "state": (fact.get("life") or {}).get("state"),
                  "claim": (fact.get("spec") or {}).get("claim"),
                  "injection": (fact.get("spec") or {}).get("injection"),
                  "proof": (fact.get("spec") or {}).get("proof"),
                  "provenance": (fact.get("spec") or {}).get("provenance"),
                  "promoted_at": (fact.get("life") or {}).get("promoted_at")}
                 for fid, fact in (state.get("facts") or {}).items()]
    delivery, controls = _delivery()
    digest = state.get("digest") or {}
    report = {
        "vibe": vision["version"], "model": MODEL, "arm": ARM,
        "webbench": vision["webbench"], "endpoint": f"http://127.0.0.1:{port}/v1",
        "series": state.get("repo"), "state_file": state_path,
        "digest": {"before": before,
                   "after": _digest_counts(digest),
                   "units": [{"session": session.get("id"), "path": unit.get("path"),
                              "refs": unit.get("refs"), "version": unit.get("version")}
                             for session in (digest.get("sessions") or [])
                             for unit in (session.get("units") or [])]},
        "code_memory": code_memory,
        "proposals": sum((row.get("code_memory") or {}).get("ledger", {}).get(
            "per_task", {}).get("proposals", 0) for row in rows.values()),
        "admitted": sum((row.get("code_memory") or {}).get("ledger", {}).get(
            "per_task", {}).get("admitted", 0) for row in rows.values()),
        "refusals": {task: (row.get("code_memory") or {}).get("ledger", {}).get(
            "per_task", {}).get("refusals") for task, row in rows.items()},
        "optimizer_tokens": sum(row.get("optimizer_tokens") or 0 for row in rows.values()),
        "injection": delivery, "negatives": controls, "cards": _cards(rows),
        "reconciliation": _reconcile(full, rows),
        "attempts": {task: {"attempts": row.get("webbench_attempts"),
                            "verdicts": row.get("webbench_attempt_results"),
                            "resolved": row.get("resolved"),
                            "cards": (rows.get(task) or {}).get("code_memory", {}).get(
                                "cards_injected"),
                            "proposer_tokens": row.get("optimizer_tokens")}
                     for task, row in full.items()},
        "rows": {task: {key: row.get(key) for key in (
            "resolved", "optimizer_tokens", "input_tokens", "output_tokens",
            "webbench_attempts", "webbench_attempt_results")} for task, row in rows.items()},
    }
    report["checks"], report["failed"] = _checks(report)
    return report


def _checks(report):
    """The chain as pass/fail facts. A pilot that silently delivers nothing is exactly the
    bug this ticket exists to catch, so every step is named rather than implied."""
    card = report["code_memory"][0] if report["code_memory"] else {}
    delivery = report["injection"]
    reconciliation = report["reconciliation"]
    proofs = card.get("proof") or [{}]
    checks = {
        "digest_non_empty": report["digest"]["after"]["reads"] > 0,
        "proposed": report["proposals"] == 1,
        "admitted": report["admitted"] == 1 and bool(card),
        "active": card.get("state") == "ACTIVE",
        "persisted": bool(card.get("id")) and os.path.isfile(report["state_file"]),
        # The proof must be the bytes the pilot shipped as calc.js, not a re-derivation.
        "proof_is_the_observed_bytes": proofs[0].get("sha256") == hashlib.sha256(
            CALC_JS.encode("utf-8")).hexdigest(),
        "delivered_after_post_tool": bool(delivery["request_after"]),
        "exact_text_in_the_model_request": (bool(delivery["request_after"])
                                           and delivery["text"] in delivery["request_after"]),
        "absent_before_the_call": bool(delivery["request_before"]) and (
            INJECTION not in delivery["request_before"]),
        "control_no_signal": report["negatives"]["no_signal"]["cards"] == 0,
        "control_stale_proof": report["negatives"]["stale_proof"]["cards"] == 0,
        "delivered_exactly_once": delivery["max_occurrences"] == 1,
        # The product's own counter, asserted rather than merely reported: one card in the whole
        # series, and the delivery task's share -- where BOTH negative controls run -- is that
        # one, so neither control can have injected anything.
        "one_card_injected": report["cards"]["injected"] == 1,
        "card_charged_to_the_delivery_task": (
            report["cards"]["per_task"].get(DELIVERY_TASK) == 1
            and report["cards"]["per_task_total"] == 1),
        "attempt_1_failed_grading": report["attempts"].get("task-1", {}).get(
            "verdicts") == [False, True],
        "optimizer_tokens_charged": report["optimizer_tokens"] > 0,
        # #101's second criterion on this lane: the row, the ledger and the native exports are
        # three records of one spend, and they agree to the token.
        "row_tokens_are_the_native_exports": (
            not reconciliation["missing_exports"] and not reconciliation["token_gaps"]
            and reconciliation["tokens"]["row"] == reconciliation["tokens"]["native"]),
        "optimizer_tokens_are_the_ledger_charge": (
            not reconciliation["proposer_gaps"]
            and round(reconciliation["proposer"]["row"], 3)
            == round(reconciliation["proposer"]["ledger"], 3)),
    }
    return checks, [name for name, ok in checks.items() if not ok]


if __name__ == "__main__":
    main()
