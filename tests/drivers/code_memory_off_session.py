"""One full plugin life, driven through real hook events, run as its own process.

The Code Memory guardrail tests (tests/test_code_memory_off_guardrail.py) run this driver against
the checkout under test and compare what it prints with literals captured from an install
without Code Memory: the same sessions must leave the same hook outputs, the same persisted
state, the same Injected Block, the same ledger and the same number of proposer calls. Running
in its own process is what lets the driver also report which Code Memory modules it loaded and
which Code Memory state files it opened -- facts a shared test process cannot see cleanly.

Usage: code_memory_off_session.py <package_root> <work_dir> <mode>
Prints one JSON object on stdout. `<mode>` is the micro-skills mode of the whole run: `on`
(learning, the Injected Block and the proposer at its cadence) and `off` are what the
guardrail pins; `envfacts` (learning without a model call) runs the same life. Code Memory
stays off throughout (`TE_CODE_MEMORY=off`, its default). The side calls are stubbed the way
tests/conftest.py stubs them for the in-process suite, with a counter on each, so the
proposer-call count is real behaviour under the stub.
"""
import io
import json
import os
import sys


def main():
    root, work, mode = sys.argv[1], sys.argv[2], sys.argv[3]
    sys.path.insert(0, root)
    home = os.path.join(work, "home")
    repo = os.path.join(work, "repo")
    _make_repo(repo)
    empty_history = os.path.join(work, "agent-home")
    os.makedirs(empty_history, exist_ok=True)
    os.makedirs(os.path.join(empty_history, ".claude"), exist_ok=True)
    env = {"TOKENECONOMIZER_HOME": home, "TE_FOLD_SYNC": "1",
           "TE_TOOLPRUNE_QUIET_MINUTES": "0", "TE_MICROSKILLS": mode,
           "TE_CODE_MEMORY": "off", "GIT_CEILING_DIRECTORIES": work,
           "HOME": empty_history, "USERPROFILE": empty_history,
           "CLAUDE_CONFIG_DIR": os.path.join(empty_history, ".claude"),
           "PATH": os.environ.get("PATH", "")}
    os.environ.update(env)
    calls = _stub_side_calls()
    reads = _watch_code_memory_reads()

    from tokeneconomizer.plugin import hook
    out = []

    def call(sid, payload):
        # The live hook seam: one real hook event in, the host's JSON answer out.
        buf = io.StringIO()
        hook.main([], io.StringIO(json.dumps(payload)), buf, env)
        lines = buf.getvalue().splitlines()
        res = json.loads(lines[-1])
        progress = [json.loads(ln) for ln in lines[:-1]]
        assert all(p["type"] == "progress" for p in progress)
        if progress:
            res["progress"] = [p["message"] for p in progress]
        out.append(res)

    def session(sid, prompts):
        """A session as the host reports it: start, one turn per prompt, end (fold: TE_FOLD_SYNC)."""
        tp = _write_transcript(os.path.join(work, f"{sid}.jsonl"), prompts)
        base = {"session_id": sid, "transcript_path": tp, "cwd": repo}
        call(sid, dict(base, hook_event_name="SessionStart", source="startup"))
        for pi, (text, tools) in enumerate(prompts):
            pbase = dict(base, prompt_id=f"{sid}-p{pi}")
            call(sid, dict(pbase, hook_event_name="UserPromptSubmit", prompt=text))
            for name, args, result, is_error in tools:
                if is_error:
                    call(sid, dict(pbase, hook_event_name="PostToolUseFailure", tool_name=name,
                                   tool_input=args,
                                   error=f"Exit code 127\n{result}"))
                else:
                    call(sid, dict(pbase, hook_event_name="PostToolUse", tool_name=name,
                                   tool_input=args, tool_response=result))
            call(sid, dict(pbase, hook_event_name="Stop", stop_hook_active=False))
        call(sid, dict(base, hook_event_name="SessionEnd", reason="other"))

    # The trap test_live_hooks.py's pattern runs: the first sessions fall into the missing
    # `pytest`, the next run the working form and see the fact injected.
    trap = [("fix bug", [
        ("Edit", {"file_path": f"{repo}/pkg/mod.py", "old_string": "a", "new_string": "b"},
         "ok", False),
        ("Bash", {"command": "pytest -q tests/test_a.py"},
         "bash: pytest: command not found", True),
        ("Bash", {"command": "python -m pytest -q tests/test_a.py"}, "1 passed in 0.1s",
         False)])]
    prevented = [("fix bug", [
        ("Edit", {"file_path": f"{repo}/pkg/mod.py", "old_string": "a", "new_string": "b"},
         "ok", False),
        ("Bash", {"command": "python -m pytest -q tests/test_a.py"}, "1 passed in 0.1s",
         False)])]
    for i in range(6):
        session(f"s{i}", trap)
    for i in range(2):
        session(f"p{i}", prevented)

    report = {
        "mode": mode,
        "hook_outputs": out,
        "state": _dump_state(home),
        "ledger": _dump_ledger(home),
        "model_calls": calls,
        "code_memory_modules": sorted(m for m in sys.modules
                                     if m.startswith("tokeneconomizer.code_memory")),
        "code_memory_state_reads": reads,
    }
    print(json.dumps(report, indent=1, sort_keys=True))


def _make_repo(repo):
    os.makedirs(os.path.join(repo, ".git", "info"))
    with open(os.path.join(repo, ".git", "HEAD"), "w") as fh:
        fh.write("ref: refs/heads/main\n")
    with open(os.path.join(repo, ".git", "config"), "w") as fh:
        fh.write('[remote "origin"]\n\turl = https://github.com/acme/widget.git\n')
    with open(os.path.join(repo, "pyproject.toml"), "w") as fh:
        fh.write("[project]\nname='w'\n")
    os.makedirs(os.path.join(repo, "pkg"))
    with open(os.path.join(repo, "pkg", "mod.py"), "w") as fh:
        fh.write("a = 1\n")


def _write_transcript(path, prompts):
    lines = []
    for text, tools in prompts:
        lines.append({"type": "user", "message": {"role": "user", "content": text}})
        for n, (name, args, result, is_error) in enumerate(tools):
            tid = f"tu{n}"
            lines.append({"type": "assistant", "message": {
                "id": f"msg_{os.path.basename(path)}_{n}", "model": "claude-opus-5-5",
                "role": "assistant",
                "usage": {"input_tokens": 10, "cache_read_input_tokens": 1000,
                          "cache_creation_input_tokens": 100, "output_tokens": 50},
                "content": [{"type": "tool_use", "id": tid, "name": name, "input": args}]}})
            lines.append({"type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": tid, "content": result,
                 "is_error": is_error}]}})
    with open(path, "w") as fh:
        fh.write("\n".join(json.dumps(x) for x in lines) + "\n")
    return path


def _stub_side_calls():
    """The conftest stubs with a counter on each: no process leaves, no model answers."""
    from tokeneconomizer.plugin import judge, sidecall
    counts = {}

    def counted(name, answer):
        def fn(*a, **k):
            counts[name] = counts.get(name, 0) + 1
            return answer
        return fn

    for name in ("claude_call", "codex_call", "copilot_call", "droid_call", "grok_call",
                 "hermes_call", "pi_call"):
        setattr(sidecall, name, counted(name, ("", None)))
    sidecall.fm_call = counted("fm_call", (None, 0))
    sidecall._fm_ok = {}
    judge.spawn_job = judge.run_job
    return counts


def _watch_code_memory_reads():
    """Every open() whose path names Code Memory state, on the hook and the fold path alike."""
    reads = []
    real_open = open

    def watching_open(file, *a, **k):
        if "code_memory_state" in str(file):
            reads.append(str(file))
        return real_open(file, *a, **k)

    import builtins
    builtins.open = watching_open
    return reads


def _dump_state(home):
    """Every persisted file under the live-state root, relative path to scrubbed content."""
    state = {}
    for dirpath, dirs, files in os.walk(home):
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(dirpath, name)
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            # POSIX separators: the goldens are one capture, and Windows writes `repos\\<id>`.
            state[os.path.relpath(path, home).replace(os.sep, "/")] = _scrub(text, home)
    return state


def _dump_ledger(home):
    rows = []
    path = os.path.join(home, "repos")
    for dirpath, dirs, files in os.walk(path):
        if "ledger.jsonl" in files:
            with open(os.path.join(dirpath, "ledger.jsonl"), encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        rows.append(_scrub(line.strip(), home))
    return rows


def _scrub(text, home):
    """Nothing of this run's temporary directories or clock survives into the comparison:
    paths become markers (their realpath spellings too, which differ per platform), and a
    field that holds a moment in time becomes <TS>.

    The paths are scrubbed inside the decoded JSON, not in its text: a state file holds a
    Windows path with its backslashes doubled, so the text spelling of the directory is not
    in it -- and a joined path keeps the platform's separator (`<WORK>\\repo`)."""
    work = os.path.dirname(home)
    markers = ((os.path.realpath(work), "<WORK>"), (os.path.realpath(home), "<HOME>"),
               (work, "<WORK>"), (home, "<HOME>"))
    try:
        return json.dumps(_scrub_times(_scrub_paths(json.loads(text), markers)), sort_keys=True)
    except ValueError:
        pass
    try:                                    # a .jsonl append-log: one object per line
        lines = text.splitlines()
        return "\n".join(json.dumps(_scrub_times(_scrub_paths(json.loads(ln), markers)),
                                     sort_keys=True)
                         for ln in lines) + ("\n" if text.endswith("\n") else "")
    except ValueError:                       # a launcher script, a lock, a log: its text as-is
        for path, marker in markers:
            text = text.replace(path, marker)
        return text.replace("<WORK>" + os.sep, "<WORK>/").replace("<HOME>" + os.sep, "<HOME>/")


def _scrub_paths(value, markers):
    if isinstance(value, dict):
        return {_scrub_paths(k, markers): _scrub_paths(v, markers) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub_paths(v, markers) for v in value]
    if isinstance(value, str):
        for path, marker in markers:
            value = value.replace(path, marker)
        return value.replace("<WORK>" + os.sep, "<WORK>/").replace("<HOME>" + os.sep, "<HOME>/")
    return value


def _scrub_times(value):
    if isinstance(value, dict):
        return {k: _scrub_times(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub_times(v) for v in value]
    if isinstance(value, float) and value > 1e9:
        return "<TS>"
    return value


if __name__ == "__main__":
    main()
