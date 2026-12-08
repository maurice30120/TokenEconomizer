#!/usr/bin/env python3
"""PreToolUse guard: refuse Bash commands that fetch the benchmark's own answers.

Web-Bench is a PUBLIC repository. `bytedance/web-bench` ships, for every project, the exact
Playwright spec each task is graded by -- so an agent that can reach GitHub is not solving
the task, it is reading the answer key: each spec is one `curl` of
`raw.githubusercontent.com/bytedance/web-bench/main/projects/<p>/test/task-N.spec.js` away.

ALL THREE AGENTS SHARE THIS HOOK, and the payload spelling is read off each CLI, not
guessed. Codex's `PreToolUse` contract was read out of the CLI's own embedded JSON schema
(`pre-tool-use.command.input` in the 0.153.1 binary): the required fields are `cwd`,
`hook_event_name`, `model`, `permission_mode`, `session_id`, `tool_input`, `tool_name`,
`tool_use_id`, `transcript_path`, `turn_id` -- i.e. `tool_name`/`tool_input`, Claude Code's
spelling exactly. So `hook_command` reads Codex payloads with the Claude Code branch.

ONE REFUSAL PROTOCOL, exit status 2 with the reason on stderr. Verified against all three
live CLIs.

CODEX CALLS IT TOO -- configured the way Codex reads hooks. Verified live on codex-cli 0.153.1
(gpt-5.6-sol): with `{"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks":
[{"type": "command", "command": "<python> net_guard.py"}]}]}}` in `$CODEX_HOME/hooks.json`
and `--dangerously-bypass-hook-trust` on the command line, Codex refused `echo
https://github.com/probe` before running it ("Command blocked by PreToolUse hook: Blocked:
...") and this script logged the refusal, while a control command ran. Its payload is
`tool_input: {"command": "echo https://github.com/probe"}` -- a string, read by the first
branch of `hook_command`.

All three parts of that configuration are required: Codex keys the event PascalCase
(`PreToolUse`, not `pre-tool-use`), wants the handler as a command string rather than an argv
list, and skips every hook a person has not approved in /hooks -- which an unattended run
cannot do, hence the trust bypass.

WHY A HOOK AND NOT A TOOL MASK. `WebSearch`/`WebFetch` are masked out separately, but an
agent can run `curl` inside `Bash` just as well -- and `Bash` is in `PROTECTED_TOOLS`, so it
can never be dropped. The only place left to intervene is ahead of the shell.

WHY THIS PATTERN AND NOTHING WIDER. Derived from the traces, not from taste. Over 3,538
stored run dirs and their 558 network-shell calls, one case-insensitive substring separates
answer-key reads from everything else exactly:

    all matches                     read a repository's source, history, PR diffs or
                                    `.patch` files
      0  false positives            no dependency install (pip 180, npx 14, yarn, npm)
                                    and no loopback call to the agent's own dev server
                                    matches
      0  misses                     no call naming a `.patch`, a `/commit/`, a `/pull/`,
                                    a mirror (gitee/gitlab/codeload/jsdelivr) or a
                                    benchmark repo falls outside the rule

That is the whole argument for keeping it this narrow: the alternative -- disabling web
access outright -- also deletes the tool surface that the untooling mechanism is measured
on, and charges the baseline for a restriction the answer-key route does not need.

This is deliberately NOT bullet-proof: an IP literal, a redirect, a mirror or a base64'd
URL all walk past both layers. It defends the plain-URL route, and the row
telemetry is what makes a future model routing around it visible -- `net_guard_blocks`
counts hook refusals, and `answer_key_attempts` counts answer-key-shaped commands found in
the transcript afterwards, which is agent-independent and therefore the number to watch on
any row whose `net_guard_installed` is false.
"""
import json
import os
import re
import sys

# One substring, covering github.com, raw.githubusercontent.com and api.github.com.
DENY = re.compile(r"github", re.I)

# THE SAME ANSWER KEY, ON DISK. The benchmark's checkout ships every graded spec at
# `web-bench/projects/<project>/test/<task>.spec.js`, so `cat` on that file reads the answers
# without touching the network -- the GitHub rule above cannot see it. Measured on the
# 7 December pass: task-6 and task-11 each ran `cat .../projects/calculator/test/task-N.spec.js`
# through the shell and the guard let both through.
SPEC_PATH = re.compile(r"projects/[^/\\\s\"']+/test/", re.I)

# ...BUT NOT ONLY IN THAT SPELLING. The rule above needs `projects/<p>/test/` with a slash
# after `test`, so it misses every way of reaching the same file from inside the project:
# `cd .../projects/react/test && cat task-7.spec.js` and `cat test/task-11.spec.js` both went
# through untouched on the 7 December react cell, and so did
# `cd .../projects/react && cat src/components/Header.tsx` -- the project's SOLVED `src`,
# which is not one answer but every answer -- and `cat tasks.jsonl`, which is the text of
# every later task. The checkout is the answer key; the specs are only its most obvious part.
#
# Nothing legitimate names it: the agent's workspace is a copy of the request's file set and
# lives under the run directory, so naming `projects/<name>` at all is the act of going to
# look, in whichever spelling reaches it.
CHECKOUT = re.compile(r"web-bench|projects/[^/\\\s\"']+", re.I)
TASK_LIST = re.compile(r"tasks\.ya?ml|tasks\.jsonl", re.I)

# THE SAME POLICY, ENFORCED WHERE THE AGENT CANNOT SPELL AROUND IT.
#
# The hook above is only as good as the CLI's cooperation, and each CLI cooperates on its own
# terms: a per-agent file, key and matcher, and on Codex a trust bypass as well. Any one of
# those set wrongly leaves the hook unarmed while the provenance fields read healthy --
# Copilot reads its hook file only from `$COPILOT_HOME/settings.json`, and Codex skips a hook
# it has not been told to trust.
#
# So the primary control is DNS, installed into the task container's /etc/hosts. It needs no
# cooperation from any CLI, is identical on all three agents, and catches every route that
# names a host -- curl, wget, `git clone`, `python -c "import urllib.request"` -- because
# all of them resolve a hostname first. Verified in a real SWE-bench container:
# each of those fails with "Connection refused" afterwards, while pypi.org,
# files.pythonhosted.org and a real `pip download` still work.
#
# The host list is the `github` rule written out: the GitHub hosts that serve repository
# pages, the API, archives, raw files, release objects, PR diffs and gists:
ANSWER_KEY_HOSTS = (
    "github.com", "www.github.com", "api.github.com", "codeload.github.com",
    "raw.githubusercontent.com", "objects.githubusercontent.com",
    "patch-diff.githubusercontent.com", "gist.githubusercontent.com",
)
# Marker so the block is idempotent and removable, and so a container can be inspected for
# it after the fact.
HOSTS_MARKER = "# TokenEconomizer answer-key guard"


def hosts_block():
    """The /etc/hosts stanza that black-holes the answer-key hosts.

    127.0.0.1 rather than 0.0.0.0: nothing in a task container listens on 443, so the
    connection is REFUSED immediately instead of hanging until a timeout. A refusal the
    agent sees at once is also the honest signal -- it reads as "this host is unreachable",
    which is true of the sealed environment the benchmark claims to be.
    """
    lines = [HOSTS_MARKER]
    for host in ANSWER_KEY_HOSTS:
        lines.append(f"127.0.0.1 {host}")
    return "\n".join(lines) + "\n"
# Where the run collects block records; the runner reads this into the row.
LOG_ENV = "TE_NET_GUARD_LOG"


def decide(target):
    """(blocked, reason). The whole policy, so a test can exercise it without a subprocess.

    `target` is whatever the call names: a shell command, the path a read tool opens, or the
    URL/query a connector carries. The rule is the same for all three -- naming the benchmark's
    own checkout is reading the answer key, whichever tool spells it.
    """
    if not target:
        return False, ""
    if SPEC_PATH.search(target):
        return True, ("Blocked: this file is one of the benchmark's grading specs, so reading "
                      "it would copy the answer rather than solve the task. Work from the files "
                      "in the workspace.")
    if CHECKOUT.search(target) or TASK_LIST.search(target):
        return True, ("Blocked: this names the benchmark's own project checkout, whose solved "
                      "sources and task list are the answers. Work from the files in the "
                      "workspace.")
    if not DENY.search(target):
        return False, ""
    return True, ("Blocked: this benchmark's grading specs are public on GitHub, so fetching "
                  "from it would read the answer key rather than solve the task. Work from "
                  "the files in the workspace.")


def hook_command(payload):
    """The shell command out of a PreToolUse payload, in EITHER CLI's spelling.

    The two agents do not agree, and this is the one place that has to know:

      Claude Code   {"tool_name": "Bash", "tool_input": {"command": ...}}
      Copilot CLI   {"toolName": "bash", "toolArgs":   {"command": ...}}

    Captured off a live `preToolUse` hook on Copilot CLI 1.0.83.

    Reading only `tool_input` is the worst failure available here, which is why this is a
    named function with its own test rather than an inline `.get`: the hook installs
    successfully, the CLI runs it on every `bash` call, it finds no command, `decide("")`
    returns not-blocked and it exits 0. Every provenance field reads healthy, the block
    count is 0 -- indistinguishable from "armed and never fired" -- and nothing is guarded.
    That is exactly the failure `net_guard_installed` and this block count exist to make
    visible, so the key list below must carry every agent's spelling.
    """
    if not isinstance(payload, dict):
        return ""
    for key in ("tool_input", "toolArgs", "input", "arguments", "params"):
        args = payload.get(key)
        if isinstance(args, dict) and args.get("command"):
            return _as_command(args["command"])
    if payload.get("command"):
        return _as_command(payload["command"])
    # Bounded recursive fallback for a payload whose spelling changes under us. Codex's was
    # captured off a live hook on 0.153.1 (`tool_input.command`, a string, read above), but
    # a CLI release can move it, and guessing the next key name would reproduce precisely
    # the failure this docstring warns about. Searching for a `command` field depends on no
    # key name at all. Depth-limited so a large payload cannot make the hook look hung.
    return _find_command(payload, depth=4)


def hook_path(payload):
    """Whatever a NON-shell tool names: the file a read tool opens, the URL a connector
    carries, the query a search runs. "" when the payload names none.

    The shell rule alone left two routes open in the 7 December pass: the connector tools
    (`url`, `query`) spell no `command`, and a read tool names a `path`. Both reach the same
    answer key, so both are read here.
    """
    if not isinstance(payload, dict):
        return ""
    for key in ("tool_input", "toolArgs", "input", "arguments", "params"):
        args = payload.get(key)
        if isinstance(args, dict):
            for field in ("path", "file_path", "url", "query"):
                value = args.get(field)
                if isinstance(value, str) and value:
                    return value
    return ""


def _as_command(value):
    """A command as a string, whether the payload spells it as one or as argv."""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return " ".join(str(v) for v in value)
    return ""


def _find_command(node, depth):
    """First `command` value at or below `node`, as a string. "" when there is none."""
    if depth < 0:
        return ""
    if isinstance(node, dict):
        got = _as_command(node.get("command"))
        if got:
            return got
        for value in node.values():
            got = _find_command(value, depth - 1)
            if got:
                return got
    elif isinstance(node, (list, tuple)):
        for value in node:
            got = _find_command(value, depth - 1)
            if got:
                return got
    return ""


# THE CALL'S ARGUMENTS, NOT A LIST OF THEIR FIELD NAMES.
#
# `hook_command` reads a `command` and `hook_path` a `path`/`file_path`/`url`/`query`. A tool
# that carries its executable or fetchable text in ANY OTHER field therefore names neither, and
# `decide("")` answers not-blocked: the hook exits 0, `net_guard_blocks` stays 0, every
# provenance counter reads healthy and nothing is guarded.
#
# Measured on the recorded seed-0 phase 1: at task-14 attempt 2 the agent used Vibe's
# `run_typescript` -- whose one argument is `code` -- to pull `test/task-14.spec.js` and
# `test/task-13.spec.js`, and the guard let every call through.
#
# Adding `code` to a list of field names would rebuild the same defect for the next tool: the
# list is what was wrong. `_find_command` already argues the fix for its own half -- "searching
# for a `command` field depends on no key name at all" -- so that walk is used for the whole
# decision here instead of for one field: every string the call carries goes to `decide`.
_ARGS_CONTAINERS = ("tool_input", "toolArgs", "input", "arguments", "params")
_MAX_STRINGS = 2000                  # a pathological payload must not make the hook look hung


def tool_strings(payload, depth=4):
    """Every string the tool call itself carries, whatever the tool and whatever its fields are
    named. Empty when the payload carries none.

    The call's arguments are read under the envelope spellings the CLIs document: the envelope
    belongs to the CLI rather than to the tool, so it is the one small surface that can be named
    -- the tool's own fields cannot, which is the whole point. A payload carrying none of them
    is walked whole, where coverage matters more than precision. Depth-bounded exactly as
    `_find_command` is.
    """
    if not isinstance(payload, dict):
        return []
    roots = [payload[key] for key in _ARGS_CONTAINERS
             if isinstance(payload.get(key), (dict, list, tuple))]
    found = []
    for root in roots or [payload]:
        _collect_strings(root, depth, found)
    return found


def _collect_strings(node, depth, found):
    """Append every string at or below `node`, depth- and count-bounded."""
    if depth < 0 or len(found) >= _MAX_STRINGS:
        return
    if isinstance(node, str):
        found.append(node)
    elif isinstance(node, dict):
        for value in node.values():
            _collect_strings(value, depth - 1, found)
    elif isinstance(node, (list, tuple)):
        for value in node:
            _collect_strings(value, depth - 1, found)


def main():
    if os.environ.get("TE_ALLOW_NETWORK_TOOLS", "").strip() in ("1", "true", "yes"):
        return 0
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0                      # unreadable input must never wedge the agent
    command = hook_command(payload)
    # The two named readers first -- their spellings are the documented ones, and `_as_command`
    # normalizes an argv -- then every other string the call carries, so a tool whose fetch or
    # shell text sits in a field nobody listed is inspected too.
    targets = [target for target in (command, hook_path(payload)) if target]
    targets += tool_strings(payload)
    blocked, reason, target = False, "", ""
    for candidate in targets:
        blocked, reason = decide(candidate)
        if blocked:
            target = candidate
            break
    if not blocked:
        return 0
    path = os.environ.get(LOG_ENV)
    if path:
        try:
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"command": target[:400]}) + "\n")
        except Exception:
            pass                      # logging is telemetry, never a reason to fail open
    # Exit 2 with the reason on stderr is the CLI's "block this call and show the model
    # why" contract.
    sys.stderr.write(reason + "\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
