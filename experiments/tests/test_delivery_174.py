"""The delivery half of #174, driven through the historical Vibe lane's own relay.

#174's test decision is one sentence long and it is the whole point of this module:

    "Tester par le point d'entree de la voie historique Vibe du harnais, jusqu'a la ligne de tache
     ET au resultat de livraison ... Utiliser une declaration reellement observee et attestee, un
     refus nomme, et une mention lors d'une tache suivante. Verifier la reapparition de l'identite
     de l'entree admise dans la livraison. Aucun appel de modele n'est requis."

So nothing here builds the relay by hand at the driver's side. The path is the lane's:

  * **the entry point** is `te_harness.vibe_swebench:make_runner` -- the factory the driver's
    `--runner` names, and the only supported way to build the historical Vibe runner;
  * **the relay** is a `te_bench.code_memory_channel.CodeMemoryChannel` built the way
    `VibeHistoricalSwebenchRunner._open_code_memory_channel` builds it (TCP, the container's own
    script path, the tree mounted at the lane's `CODE_MEMORY_ROOT`), registered in the Vibe home by
    the lane's own `write_hooks` under Vibe's own `[[hooks]]` shape;
  * **the delivery** is what THAT registered command prints when it is handed a Vibe `post_tool`
    payload -- the real hook script, over a real socket, answered by the driver-side hook. Its
    stdout is the block the CLI appends after the tool result, so it is the delivery, not a
    description of one.

The conversation is simulated where a model would be: one attested Vibe attempt whose shell
printed a declaration (the read-time capture of #190), then a hand-written proposer answer -- one
candidate admitted, one refused BY NAME -- and then the LATER task's natural call. No container,
no CLI, no model call: the two host seams a constructor touches are faked exactly as
`test_vibe_swebench.py` fakes them, and the hook command is run with the host interpreter, which
is what "the same script, one process boundary further in" means offline.
"""
import json
import os
import subprocess
import sys
import types

import pytest

_EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _path in (os.path.join(_EXPERIMENTS, "scripts"), _EXPERIMENTS,
              os.path.dirname(_EXPERIMENTS), os.path.join(os.path.dirname(_EXPERIMENTS), "tests")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import test_capture_diagnostics_174 as fixtures                     # noqa: E402  the #190 shapes

from fixtures import unified_session                                 # noqa: E402
from te_bench.arms import ARMS                                       # noqa: E402
from te_bench.code_memory_channel import CodeMemoryChannel               # noqa: E402
from te_bench.code_memory_stage import CodeMemoryStage                   # noqa: E402
from te_harness import swebench as base                              # noqa: E402
from te_harness import vibe                                          # noqa: E402
from te_harness import vibe_swebench as lane                         # noqa: E402

MODEL = "deepseek-v4-1-flash-1017"


# ---- the lane's entry point, and the seams only a container would open ----------------------
def _install(tmp_path):
    """A fake Vibe install tree: `bin/vibe` plus the interpreter its shebang names."""
    root = tmp_path / "tool"
    (root / "bin").mkdir(parents=True)
    (root / "bin" / "vibe").write_text("#!/usr/bin/env python\n", encoding="utf-8")
    (root / "bin" / "python3").write_bytes(b"\x7fELF" + b"\0" * 64)
    return root


@pytest.fixture()
def runner(tmp_path, monkeypatch):
    """`te_harness.vibe_swebench:make_runner` -- the lane's documented entry point (#166).

    The three host seams a constructor touches are faked for the reason `test_vibe_swebench.py`
    fakes them: a test of the LANE must not depend on this machine having a pinned CLI, a
    credential or a grader. Everything after the constructor is the lane's own code.
    """
    for name in ("TE_AGENT", "TE_SCAFFOLD", "TE_VIBE_PLUGIN", "TE_VIBE_ROOT", "MODEL",
                 "TE_OPTIMIZER_MODEL"):
        monkeypatch.delenv(name, raising=False)
    root = _install(tmp_path)
    monkeypatch.setattr(vibe, "require_install", lambda: (str(root / "bin" / "vibe"),
                                                          "vibe 3.2.3"))
    monkeypatch.setattr(vibe, "resolve_api_key", lambda binary: "sk-test-not-a-key")
    monkeypatch.setattr(base, "_Grader",
                        lambda path=None: types.SimpleNamespace(path=path or "grading.json"))
    return lane.make_runner(agent="vibe", model=MODEL)


def test_the_entry_point_is_the_historical_lane_and_it_installs_a_learning_free_home(runner):
    """The fixture above is the shipped factory, so what it builds is the lane: the historical
    runner, no plugin in the container, and a relay it refuses to run without."""
    assert isinstance(runner, lane.VibeHistoricalSwebenchRunner)
    assert runner.agent == "vibe" and runner.plugin_learning is False
    assert runner.refuses_broken_relay is True


def _relay(runner, home, hook, python, tmp_path):
    """The channel and the registered command, built the way the lane builds them.

    This mirrors `VibeHistoricalSwebenchRunner._open_code_memory_channel`'s three decisions and
    nothing else: a TCP channel (the agent is in another process), the script the lane installs
    (copied by the lane's own `_install_guard_scripts`, so it is the same `vibe_hook.py`), and
    the attested tree mounted at the lane's own `CODE_MEMORY_ROOT` so a `/testbed/...` path played
    back from the container is the host tree this test can actually open. The ONE thing collapsed
    is the bind mount: offline there is no container, so the home this test writes IS the path the
    registered command names -- the same command string, one mount closer.
    """
    tree = str(tmp_path / "tree")
    installed = runner._install_guard_scripts(home)          # the lane's own copy, to the home
    script = os.path.join(str(home), os.path.basename(installed))
    channel = CodeMemoryChannel(hook, runner.agent, tcp=True, script=script,
                               mounts={runner.CODE_MEMORY_ROOT: tree}).start()
    command = channel.hook_command(python, channel.target)
    lane.write_hooks(home, python=python, guard=False, code_memory_command=command)
    return channel, command


def _deliver(command, payload, target):
    """Run the REGISTERED command exactly as the CLI runs it: the payload on stdin, its stdout
    back. The endpoint travels in `TE_VIBE_CODE_MEMORY_SOCKET`, which is what the CLI passes down
    to the hook it spawns."""
    env = dict(os.environ, **{lane.CODE_MEMORY_ENV: target})
    done = subprocess.run(command, shell=True, input=json.dumps(payload), capture_output=True,
                          text=True, timeout=60, env=env, cwd=payload.get("cwd") or None)
    assert done.returncode == 0, done.stderr[-2000:]
    return done.stdout


def _wire(payload):
    """One payload as the CLI WRITES it, on the wire, before any host prepares it.

    `replay_readtime_captures.post_tool` returns what the DRIVER reads -- `Vibe.prepare` has
    already normalised the event to `PostToolUse`. The hook script sits on the other side of that
    boundary and dispatches on the CLI's own spelling (`post_tool`), so the test hands it the
    wire shape: the same call, one boundary earlier.
    """
    return dict(payload, hook_event_name="post_tool")


def vouch(stage):
    """The ids the stock currently holds, as one string -- what a delivery can be traced to."""
    return json.dumps(sorted(stage.code_memory.facts))


def requested(command):
    """The script path one registered hook command names (the second word of it)."""
    return command.split(" ")[1].strip("'\"")


def _mentioned(call_id, command):
    """One Vibe `bash` call that NATURALLY names the file -- the mention a later task makes."""
    return fixtures._payload(fixtures._effect(call_id, command, ""), "s2")


# ---- the chain -----------------------------------------------------------------------------
def _first_task(tmp_path, stage, runner, hook):
    """Task one: the attested attempt, the read-time capture of a declaration, and the row.

    The capture is taken by the RELAY, at the instant the result is presented -- the hook the lane
    registers records it before it answers, which is the #138/#190 rule -- so the fold reads a
    record this lane made, not one the test handed it.
    """
    tree = fixtures._tree(tmp_path)
    session = fixtures._session([("call_1", "sed -n '9,12p' source.py", fixtures.BETA + "\n")],
                                "what does beta do?", tree, tmp_path)
    task = {"instance_id": "pydata__xarray-6798"}
    hook.attests_attempts()
    hook.attest_attempt(attempt_id="attempt-1", index=1, root=str(tree), transcript=str(session))
    return tree, session, task


def _stage(tmp_path, runner):
    """The driver's stage for the Code Memory arm on the lane's own agent, from an EMPTY stock."""
    stage = CodeMemoryStage(ARMS["code-memory-only"].cfg().code_memory, "pydata/xarray",
                           str(tmp_path / "cell"), fresh=True, runner=runner,
                           optimizer_model="agent", agent=runner.agent)
    assert stage.code_memory.digest.view()["excerpts"] == [], "the series starts from nothing"
    return stage


def test_a_declaration_read_on_task_one_is_delivered_on_task_two_by_the_lanes_relay(
        tmp_path, runner):
    """The whole of #174's second half, in one path.

    Task one reads `beta` through a shell window the relay captures and the fold proves; the
    simulated proposer admits one entry citing it and is REFUSED, by name, for one it cannot
    prove. Task two names the file in an ordinary call, and the block that comes back through the
    lane's registered hook command carries the ADMITTED entry -- the same identity the stock
    holds -- and never the refused one.
    """
    stage = _stage(tmp_path, runner)
    home = tmp_path / "vibe-home"
    home.mkdir()
    hook = stage.run_kwargs({"instance_id": "pydata__xarray-6798"})["code_memory_after_tool"]
    channel, command = _relay(runner, home, hook, sys.executable, tmp_path)
    try:
        tree, session, task = _first_task(tmp_path, stage, runner, hook)
        # --- task one, through the lane's relay: the call is presented, captured, answered
        empty = _deliver(command, _wire(fixtures._payload(
            fixtures._effect("call_1", "sed -n '9,12p' source.py", fixtures.BETA + "\n"), "s1")),
            channel.target)
        assert empty.strip() in ("{}", ""), "nothing was admitted yet, so nothing is delivered"
        srow = {}
        stage.after_task(task, {}, str(tmp_path / "run1"), srow)
        capture = srow["code_memory"]["capture"]
        assert capture["state"] == "observed" and capture["symbols"] == ["beta"]
        assert capture["digest"]["retained"] == 1

        # --- the proposer's answer, simulated: the ticket requires no model call
        (entry,) = stage.code_memory.digest.view()["excerpts"]
        answer = {"id": "readtime-declaration", "claim": "beta is declared in source.py",
                  "injection": "source.py's beta returns value * 2", "detector": {"kind": "proof"},
                  "sources": [{"ref": entry["refs"][0], "symbol": "beta"}]}
        held = set(stage.code_memory.facts)
        admitted, outcome = stage.code_memory._admit(answer)
        assert (admitted, outcome) == (True, "admitted"), \
            "the entry the read proved must be admissible"
        (identity,) = set(stage.code_memory.facts) - held   # minted by admission: its identity
        fact = stage.code_memory.facts[identity]
        assert fact.injection == "source.py's beta returns value * 2"
        refused, why = stage.code_memory._admit({
            "id": "unproved-declaration", "claim": "gamma is declared in source.py",
            "injection": "NEVER-DELIVERED: gamma is declared in source.py",
            "detector": {"kind": "proof"},
            "sources": [{"ref": entry["refs"][0], "symbol": "gamma"}]})
        assert refused is False and why, "the second answer is refused, and it is refused BY NAME"
        assert why == "symbol-not-observed"

        # --- task two: a LATER task that names the file in a natural call
        later = {"instance_id": "pydata__xarray-6804"}
        hook = stage.run_kwargs(later)["code_memory_after_tool"]
        hook.attests_attempts()
        hook.attest_attempt(attempt_id="attempt-2", index=1, root=str(tree),
                            transcript=str(session))
        block = _deliver(command, _wire(fixtures._payload(
            fixtures._effect("call_9", "grep -n 'def beta' source.py", ""), "s2")),
            channel.target)
        # what the CLI appends after the tool result IS this stdout: the host's own envelope
        # around the block, so the whole answer is what "delivered" means here
        text = block

        # the identity of the ADMITTED entry is what reappears: the same id the stock holds, and
        # the text that only that entry carries
        assert identity in vouch(stage), "the admitted entry is still the stock's own"
        assert fact.injection in text, \
            f"the admitted entry's own text is in the delivery: {text!r}"
        assert "beta" in text
        # and the refused one is not delivered, anywhere
        assert "NEVER-DELIVERED" not in text

        srow = {}
        stage.after_task(later, {}, str(tmp_path / "run2"), srow)
        delivery = srow["code_memory"]["delivery"]
        assert delivery["state"] == "delivered"
        assert delivery["cards"] >= 1 and delivery["chars"] > 0
        assert delivery["mentions"] >= 1 and delivery["calls"] >= 1
        # the row keeps the halves apart: this task's call was WEIGHED and carried no capture,
        # so `capture` names the absence, while `delivery` says a card was handed over. Neither
        # number can be read out of the other.
        capture = srow["code_memory"]["capture"]
        assert capture["state"] == "capture-absent" and capture["observations"] == 0
        assert "cards" not in capture and delivery["cards"] >= 1
        assert capture["state"] != delivery["state"]
    finally:
        channel.stop()


def test_the_registered_command_is_the_one_the_lane_writes_into_the_vibe_home(runner, tmp_path):
    """A delivery that the CLI would never invoke is not a delivery: the command this test runs
    is the command `hooks.toml` carries, under Vibe's own `post_tool` event."""
    home = tmp_path / "vibe-home"
    home.mkdir()
    hook = lambda *args, **kwargs: ""                       # noqa: E731  -- a silent relay
    channel, command = _relay(runner, home, hook, sys.executable, tmp_path)
    try:
        manifest = lane.home_manifest(home)
        assert "post_tool" in manifest["hooks"], \
            "the lane writes a post_tool hook; without one nothing is delivered"
        hooks_file = open(os.path.join(str(home), "hooks.toml"), encoding="utf-8").read()
        assert f"command = {json.dumps(command)}" in hooks_file, \
            "the registered command is the one this test runs"
        assert os.path.basename(lane.guard_script_name()) in command
        assert os.path.isfile(requested(command)), "and it names a script that is really there"
        # and the channel answers the installer's own probe, which is how the lane proves it:
        # `_container_hook` runs the registered command with the endpoint in the environment,
        # and this is that seam, one container closer.
        def host_hook(argv, payload):
            done = subprocess.run(argv, input=payload, capture_output=True, text=True,
                                  env=dict(os.environ, **{lane.CODE_MEMORY_ENV: channel.target}))
            return done.returncode, done.stdout

        assert channel.probe(sys.executable, channel.target, run=host_hook) is True
    finally:
        channel.stop()
