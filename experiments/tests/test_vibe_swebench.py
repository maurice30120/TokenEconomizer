"""The historical Vibe SWE-Bench lane (#166), offline: the factory, its refusals, its argv.

Nothing here runs Docker, reaches the network, starts a CLI or spends a token. What it pins
is the SHAPE of the lane, because every one of these can be wrong in a way that still
produces a plausible results tree:

  * **the factory**, and that it cannot be talked into another agent's name or a scaffold --
    a row filed under the wrong agent, or under a scaffold's name on a lane that installs
    none, is wrong numbers rather than a crash;
  * **the refusals by name**: a plugin install (`plugin-install`), a scaffold (`scaffold`),
    an unknown model (`unknown-model`), a thinking level or a mounted install that cannot run
    in a Linux image (`host-install`), and a spiral arm this lane has no adapter for;
  * **the isolated home**: built from `vibe.write_config` alone -- one provider, every plugin
    disabled, no plugins, no tools, no MCP server -- plus the BENCHMARK's own hook file;
  * **the argv and the environment** the container's CLI is handed, including that the
    credential travels by NAME and that no operator `VIBE_*` variable reaches it;
  * **the accounting**: `vibe.export_usage`'s row is the row, a run that left no export is
    UNKNOWN (never zero), and one export line is one finished conversation for
    `te_bench.comparative`;
  * **the lane's identity**: unqualified in the matrix, which `--development` converts and a
    campaign does not.

The Docker run, the real CLI and the paid call are #166's other half; this module says so in
its own docstring, and `experiments/qualification.json` states it in a row.
"""
import importlib.util
import inspect
import json
import os
import tomllib
import types

import pytest

from te_bench import comparative
from te_bench import qualification as q
from te_harness import swebench as base
from te_harness import vibe
from te_harness import vibe_swebench as lane
from tokeneconomizer import api_pricing

MODEL = "deepseek-v4-1-flash-1017"
SPEC = "te_harness.vibe_swebench:make_runner"
_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SCRIPTS = os.path.join(_REPO, "scripts")

# The export Vibe wrote for one real task (the host Web-Bench lane's own record, 3.2.1):
# measured numbers, so the arithmetic below is checked against what the CLI states rather
# than against a shape invented here.
EXPORT = {
    "outcome": "finished", "stop_reason": None, "error": None,
    "session_id": "7a397a4d-befc-194f-56ca-ec83327416e6",
    "usage": {"input_tokens": 391186, "cached_input_tokens": 366848,
              "output_tokens": 8115, "total_tokens": 399301},
    "steps": 19, "exit_code": 0,
}


def _install(tmp_path, magic=b"\x7fELF"):
    """A fake Vibe install tree: `bin/vibe` plus the interpreter its shebang names."""
    root = tmp_path / "tool"
    (root / "bin").mkdir(parents=True)
    (root / "bin" / "vibe").write_text("#!/usr/bin/env python\n", encoding="utf-8")
    (root / "bin" / "python3").write_bytes(magic + b"\0" * 64)
    return root


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """No ambient launch variable may decide what these tests assert."""
    for name in ("TE_AGENT", "TE_SCAFFOLD", "TE_VIBE_PLUGIN", "TE_VIBE_ROOT", "MODEL",
                 "TE_EFFORT_LEVEL", "TE_OPTIMIZER_MODEL", "TE_SWEBENCH_RELEASE_IMAGE",
                 "TE_KEEP_CONTAINERS"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture()
def installed(tmp_path, monkeypatch):
    """The three host seams a constructor touches: the CLI, its key, and the grader.

    Faked for the same reason `test_vibe_webbench.py` fakes them: this lane's contract with
    the host is "a stable Vibe install and one credential", and a test of the LANE must not
    depend on the machine having either.
    """
    root = _install(tmp_path)
    monkeypatch.setattr(vibe, "require_install",
                        lambda: (str(root / "bin" / "vibe"), "vibe 3.2.1"))
    monkeypatch.setattr(vibe, "resolve_api_key", lambda binary: "sk-test-not-a-key")
    monkeypatch.setattr(base, "_Grader",
                        lambda path=None: types.SimpleNamespace(path=path or "grading.json"))
    return root


@pytest.fixture()
def runner(installed):
    return lane.make_runner(agent="vibe", model=MODEL)


def test_stable_version_preserves_build_metadata_but_refuses_a_prerelease():
    label = "vibe 3.2.4 (build deadbeef)"
    assert vibe.stable_version(label) == label
    assert vibe.version_core(label) == "vibe 3.2.4"
    with pytest.raises(RuntimeError, match="stable semantic version"):
        vibe.stable_version("vibe 3.2.4-rc1")


# ---- the factory ----------------------------------------------------------------------
def test_preflight_refuses_missing_grading_before_vibe(runner):
    runner.grader.rows = {}
    with pytest.raises(lane.VibeSwebenchRefusal, match="django__django-7530") as error:
        runner.begin_stream([{"instance_id": "django__django-7530"}])
    assert error.value.code == "grading-preflight"


def test_preflight_refuses_incompatible_grader_before_vibe(runner):
    runner.grader.rows = {}

    def incompatible(key):
        raise base.GradingUnavailable("incompatible NumPy extension")

    runner.grader.eval_script = incompatible
    with pytest.raises(lane.VibeSwebenchRefusal, match="incompatible NumPy") as error:
        runner.begin_stream([{"instance_id": "outside-manifest"}])
    assert error.value.code == "grading-preflight"


def test_the_factory_builds_the_historical_runner(runner):
    assert isinstance(runner, lane.VibeHistoricalSwebenchRunner)
    # It IS the Claude runner's lifecycle: the lane inherits, it does not fork.
    assert isinstance(runner, base.ClaudeSwebenchRunner)
    assert runner.agent == "vibe" and runner.model == MODEL
    # The endpoint recorded is the one the isolated config pins, not a default.
    assert runner.routing_base == vibe.ENDPOINT
    assert runner.optimizer_model == MODEL and runner.optimizer_transport == "vibe-cli"
    assert runner.protected_tools == vibe.PROTECTED_TOOLS
    assert runner.scaffold is None and runner.effort == "high"


def test_the_factory_normalizes_a_vendor_prefixed_model(installed):
    assert lane.make_runner(agent="vibe", model="mistral/" + MODEL).model == MODEL


def test_no_learner_in_the_container_and_a_relay_that_refuses(runner):
    """What `te_bench.comparative` asks of a historical lane, declared rather than inferred."""
    assert runner.plugin_learning is False
    assert runner.refuses_broken_relay is True
    assert not type(runner).__module__.startswith(comparative.PLUGIN_LANE_PREFIX)


def test_the_factory_refuses_another_agent_label(installed, monkeypatch):
    """Rows filed under an agent that did not run are worse than a crash."""
    with pytest.raises(lane.VibeSwebenchRefusal) as refused:
        lane.make_runner(agent="claude", model=MODEL)
    assert refused.value.code == "unknown-agent"
    monkeypatch.setenv("TE_AGENT", "codex")
    with pytest.raises(lane.VibeSwebenchRefusal) as refused:
        lane.make_runner(model=MODEL)
    assert refused.value.code == "unknown-agent"
    assert "vibe" in str(refused.value)


def test_the_label_defaults_to_vibe(installed):
    assert lane.make_runner(model=MODEL).agent == "vibe"


# ---- the refusals, by name ---------------------------------------------------------------
def test_a_scaffold_is_refused_by_name(installed, monkeypatch):
    """This lane installs none, so accepting the name would run NATIVE under its label."""
    with pytest.raises(lane.VibeSwebenchRefusal) as refused:
        lane.make_runner(agent="vibe", model=MODEL, scaffold="rtk")
    assert refused.value.code == "scaffold" and "rtk" in str(refused.value)
    monkeypatch.setenv("TE_SCAFFOLD", "serena")
    with pytest.raises(lane.VibeSwebenchRefusal) as refused:
        lane.make_runner(agent="vibe", model=MODEL)
    assert refused.value.code == "scaffold" and "serena" in str(refused.value)


def test_a_plugin_install_is_refused_by_name(installed, monkeypatch):
    """A lane that quietly installed one would be the plugin lane wearing this one's name."""
    monkeypatch.setenv(lane.PLUGIN_ENV, "ai.mistral.vibe")
    with pytest.raises(lane.VibeSwebenchRefusal) as refused:
        lane.make_runner(agent="vibe", model=MODEL)
    assert refused.value.code == "plugin-install"
    assert "ai.mistral.vibe" in str(refused.value)


def test_a_home_that_already_carries_a_plugin_is_refused(tmp_path):
    home = tmp_path / "vibe-home"
    (home / "plugins" / "ai.mistral.vibe").mkdir(parents=True)
    (home / "plugins" / "ai.mistral.vibe" / "plugin.json").write_text("{}", encoding="utf-8")
    assert lane.plugin_installs(home) == ["ai.mistral.vibe"]
    with pytest.raises(lane.VibeSwebenchRefusal) as refused:
        lane.install_home(home, MODEL)
    assert refused.value.code == "plugin-install"
    assert "ai.mistral.vibe" in str(refused.value)


@pytest.mark.parametrize("model", ["mistral-large-4-0", "openrouter/auto", None, ""])
def test_an_unknown_model_is_refused_before_anything_is_paid(installed, model):
    """No tariff, no lane: a router directive is not a cost basis."""
    with pytest.raises(lane.VibeSwebenchRefusal) as refused:
        lane.make_runner(agent="vibe", model=model)
    assert refused.value.code == "unknown-model"


def test_a_model_with_no_weight_entry_is_refused_at_construction(installed, monkeypatch):
    """`pricing.effective_tokens` raises at the END of a paid task; this refuses at task -1."""
    monkeypatch.setitem(api_pricing.MISTRAL_RATES, "mystery-model-9",
                        {"input": 1.0, "output": 2.0, "cache_read": 0.1})
    with pytest.raises(lane.VibeSwebenchRefusal) as refused:
        lane.make_runner(agent="vibe", model="mystery-model-9")
    assert refused.value.code == "unknown-model"
    assert "MODEL_WEIGHTS" in str(refused.value)


def test_an_unknown_thinking_level_is_refused(installed, monkeypatch):
    monkeypatch.setenv("TE_EFFORT_LEVEL", "turbo")
    with pytest.raises(lane.VibeSwebenchRefusal) as refused:
        lane.make_runner(agent="vibe", model=MODEL)
    assert refused.value.code == "unknown-effort"


def test_an_optimizer_model_override_is_refused(installed, monkeypatch):
    monkeypatch.setenv("TE_OPTIMIZER_MODEL", "claude-haiku")
    with pytest.raises(lane.VibeSwebenchRefusal) as refused:
        lane.make_runner(agent="vibe", model=MODEL)
    assert refused.value.code == "optimizer-model"


def test_a_mounted_install_that_cannot_run_in_the_image_is_refused(tmp_path, installed,
                                                                   monkeypatch):
    """A Darwin tree in a Linux image is `exec format error` on every task, after paying for
    each one -- so the tree's own bytes are read here instead."""
    darwin = _install(tmp_path / "darwin", magic=b"\xcf\xfa\xed\xfe")
    monkeypatch.setattr(vibe, "require_install",
                        lambda: (str(darwin / "bin" / "vibe"), "vibe 3.2.1"))
    with pytest.raises(lane.VibeSwebenchRefusal) as refused:
        lane.make_runner(agent="vibe", model=MODEL)
    assert refused.value.code == "host-install"
    assert lane.VIBE_ROOT_ENV in str(refused.value)


def test_the_mounted_tree_is_the_one_holding_bin(installed, monkeypatch):
    assert lane.install_root(str(installed / "bin" / "vibe")) == str(installed)
    monkeypatch.setenv(lane.VIBE_ROOT_ENV, "/opt/vibe-linux")
    assert lane.install_root(str(installed / "bin" / "vibe")) == "/opt/vibe-linux"


# ---- the isolated home --------------------------------------------------------------------
def test_the_home_is_one_config_and_nothing_of_the_operators(tmp_path):
    """No plugins, no tools, no MCP servers, no operator state: measured, not claimed."""
    home = tmp_path / "vibe-home"
    manifest = lane.install_home(home, MODEL)
    config = tomllib.loads((home / "config.toml").read_text(encoding="utf-8"))
    assert config["active_model"] == MODEL
    assert config["disabled_plugins"] == ["*"]
    assert config["enable_telemetry"] is False and config["enable_update_checks"] is False
    assert [p["api_base"] for p in config["providers"]] == [vibe.ENDPOINT]
    assert [m["name"] for m in config["models"]] == [MODEL]
    assert config["providers"][0]["api_key_env_var"] == lane.KEY_ENV
    # Nothing else is in there: no install to inherit, no tool tree, no MCP config, no hook.
    assert manifest["plugins"] == [] and manifest["tools"] == []
    assert manifest["mcp_servers"] == [] and manifest["hooks"] == []
    assert manifest["plugin"] == "absent"
    assert sorted(os.listdir(home)) == ["config.toml"]
    assert "mcp" not in (home / "config.toml").read_text(encoding="utf-8").lower()


def test_the_hook_file_is_the_benchmarks_own_and_names_the_container_script(tmp_path):
    """Vibe reads `hooks.toml`, not a JSON settings file -- the shape is what makes it fire."""
    home = tmp_path / "vibe-home"
    lane.install_home(home, MODEL)
    assert lane.write_hooks(home, python="/usr/bin/python3") == ["pre_tool"]
    hooks = tomllib.loads((home / "hooks.toml").read_text(encoding="utf-8"))["hooks"]
    assert hooks[0]["type"] == "pre_tool"
    assert hooks[0]["command"] == f"/usr/bin/python3 {lane.CONTAINER_HOME}/vibe_hook.py"


def test_the_relay_hook_is_the_exact_command_that_is_probed(tmp_path):
    home = tmp_path / "vibe-home"
    lane.install_home(home, MODEL)
    command = "/usr/bin/python3 /tmp/vibe-home/vibe_hook.py tcp:host.docker.internal:41234"
    written = lane.write_hooks(home, python="/usr/bin/python3", code_memory_command=command)
    assert written == ["pre_tool", "post_tool"]
    hooks = tomllib.loads((home / "hooks.toml").read_text(encoding="utf-8"))["hooks"]
    assert [h["type"] for h in hooks] == ["pre_tool", "post_tool"]
    assert hooks[1]["command"] == command, "the registered command IS the probed command"
    assert lane.hooks_written(home) == ["pre_tool", "post_tool"]


def test_a_lane_with_no_hook_has_no_hook_file(tmp_path):
    home = tmp_path / "vibe-home"
    lane.install_home(home, MODEL)
    assert lane.write_hooks(home, python="/usr/bin/python3", guard=False) == []
    assert not (home / "hooks.toml").exists()
    assert lane.hooks_written(home) == []


# ---- the argv and the environment the container's CLI is handed ----------------------------
def test_the_argv_is_what_vibe_build_argv_describes(runner):
    cmd, argv = runner._segment_command("te-x", "FIX IT", ["WebSearch"], 5)
    assert argv[0] == runner.vibe and argv[1] == "-p" and argv[2] == "FIX IT"
    assert argv[argv.index("--model") + 1] == MODEL
    assert argv[argv.index("--thinking") + 1] == "high"
    assert argv[argv.index("--output-dir") + 1] == lane.CONTAINER_EXPORT
    assert argv[argv.index("--max-turns") + 1] == "5"
    assert argv[argv.index("--time-limit") + 1] == str(runner.task_timeout)
    assert "--trust" in argv and "--auto-approve" in argv
    assert argv[argv.index("--output") + 1] == "streaming"
    # The web tools are disabled on every arm, and the mechanism's mask rides along.
    assert lane.disabled_tools(argv) == ["WebSearch", "web_search", "web_fetch", "task",
                                         "run_subagent"]


@pytest.mark.parametrize("protected", list(vibe.PROTECTED_TOOLS))
def test_a_protected_tool_is_never_masked_out(runner, protected):
    """Without an edit path and a shell there is no task; the mask must not remove them."""
    _cmd, argv = runner._segment_command("te-x", "FIX IT", [protected, "web_search"], 5)
    assert protected not in lane.disabled_tools(argv)


def test_the_credential_travels_by_name_and_the_home_is_isolated(runner, monkeypatch):
    monkeypatch.setenv("VIBE_HOME", "/operator/vibe-home")
    monkeypatch.setenv("VIBE_CWD", "/operator/workspace")
    cmd, _argv = runner._segment_command("te-x", "FIX IT", [], 5)
    assert cmd[:5] == ["docker", "exec", "-i", "-w", "/testbed"]
    # `-e VAR` with no value: docker takes it from the client's environment, so the secret
    # never reaches the process table. Never `-e VAR=<value>`.
    assert lane.KEY_ENV in cmd
    assert not any(part.startswith(f"{lane.KEY_ENV}=") for part in cmd)
    assert cmd[cmd.index(lane.KEY_ENV) + 1] == "-e"
    env = {part.split("=", 1)[0]: part.split("=", 1)[1]
           for part in cmd if "=" in part and not part.startswith("/")}
    assert env["HOME"] == lane.AGENT_HOME
    assert env["VIBE_HOME"] == lane.CONTAINER_HOME
    assert env["TE_DISABLE"] == "1"
    assert env["TE_NET_GUARD_LOG"] == runner.NET_GUARD_LOG
    assert "VIBE_CWD" not in env and "/operator" not in " ".join(cmd)


def test_the_project_env_reaches_docker_and_never_the_cli(runner):
    """An activated project env is DOCKER flags: after the name they become the CLI's argv.

    The inherited lane places `_env_activation_args` among the docker flags; this lane used
    to append them after the CLI's argv, so a container whose project env was activated
    handed `vibe` `-e PATH=...` and the CLI exited on it ("unexpected argument '-e' found").
    The task had already started, and the lane read the exit as `cli-refused`.
    """
    runner._env_activation = {"te-x": {"mode": "path-prepend",
                                       "env": {"PATH": "/opt/conda/envs/testbed/bin"}}}
    cmd, argv = runner._segment_command("te-x", "FIX IT", [], 5)
    # The CLI's argv is the tail of the command, and nothing of docker's leaks into it.
    assert cmd[-len(argv):] == list(argv)
    assert "-e" not in cmd[-len(argv):] and "-w" not in cmd[-len(argv):]
    # The activation is there, on docker's side of the container name.
    assert cmd[cmd.index("PATH=/opt/conda/envs/testbed/bin") - 1] == "-e"
    assert cmd.index("PATH=/opt/conda/envs/testbed/bin") < cmd.index("te-x")


def test_the_fold_is_handed_the_native_session_store(runner, tmp_path):
    """The Code Memory fold reads the CLI's own recording, never a reconstruction of it (#73).

    The CLI mints the session id and writes it only at the end, so the lane cannot name the
    session directory when it attests the attempt -- that happens BEFORE the segment. It attests
    the store the CLI writes into, and the fold takes the single session inside it.
    """
    run = tmp_path / "run"
    run.mkdir()
    assert runner.container_root == lane.TESTBED == "/testbed"
    assert runner.attempt_transcript(str(run)) == str(
        run / "vibe-home" / "logs" / "session" / "unified")
    # The converted trace the other lanes' readers consume is still written beside it.
    assert base.ClaudeSwebenchRunner.attempt_transcript(runner, str(run)) == \
        str(run / "transcript.jsonl")


def test_the_relay_address_reaches_only_a_cli_that_has_one(runner):
    _cmd, _argv = runner._segment_command("te-x", "FIX IT", [], 5)
    assert lane.CODE_MEMORY_ENV not in _cmd
    runner._code_memory_target = "tcp:host.docker.internal:41234"
    cmd, _argv = runner._segment_command("te-x", "FIX IT", [], 5)
    assert f"{lane.CODE_MEMORY_ENV}=tcp:host.docker.internal:41234" in cmd


def test_a_spiral_arm_is_refused_rather_than_run_as_a_baseline(runner):
    assert runner._build_guard({}) is None
    with pytest.raises(lane.VibeSwebenchRefusal) as refused:
        runner._build_guard({"spiral_guard": True})
    assert refused.value.code == "no-spiral"


def test_run_config_states_the_lane_its_mounts_and_vibes_own_tool_mask(runner, tmp_path):
    """The artifact a reader has after the fact: what ran, where its state lived, what it saw."""
    run = tmp_path / "run"
    run.mkdir()
    runner._run_dir = str(run)
    task = {"instance_id": "psf__requests-2317", "repo": "psf/requests",
            "problem_statement": "an issue"}
    runner._write_run_config(str(run), task, "baseline", "", ["WebSearch"], 5, {}, None)
    cfg = json.loads((run / "run_config.json").read_text(encoding="utf-8"))
    assert cfg["agent"] == "vibe" and cfg["model"] == MODEL
    assert cfg["image"] == base.image_for("psf__requests-2317")
    assert cfg["routing"]["base_url"] == vibe.ENDPOINT
    # The mask recorded is the one the CLI was handed, in Vibe's spelling, not Claude's.
    assert cfg["tools"]["excluded_applied"] == lane.disabled_tools(cfg["vibe"]["argv"])
    assert cfg["vibe"]["plugin"] == "absent" and cfg["vibe"]["lane"] == lane.LANE
    assert cfg["vibe"]["home"]["mount"] == f"{run / 'vibe-home'}:{lane.CONTAINER_HOME}"
    assert cfg["vibe"]["export"]["mount"] == f"{run / 'vibe-export'}:{lane.CONTAINER_EXPORT}"
    assert cfg["vibe"]["cli"]["mount"] == f"{runner.vibe_root}:{runner.vibe_root}:ro"
    assert cfg["vibe"]["pricing"]["rates_per_million"] == \
        api_pricing.MISTRAL_RATES[MODEL]
    # Keeping the image is the default; a run that releases it says so here.
    assert cfg["image_release"]["release_after_task"] is False
    assert cfg["image_release"]["env"] == lane.RELEASE_ENV


def test_the_official_image_is_kept_unless_the_run_asks_for_it(runner, monkeypatch):
    """Keeping every image is the default: it is what a resume needs, and it costs only disk."""
    calls = []
    monkeypatch.setattr(base, "_run", lambda argv, **kwargs: calls.append(argv))
    monkeypatch.delenv(lane.RELEASE_ENV, raising=False)
    runner._release_image({"instance_id": "psf__requests-2317"})
    assert calls == [] and lane.release_requested() is False
    assert lane.release_requested({"TE_SWEBENCH_RELEASE_IMAGE": "0"}) is False


def test_releasing_the_image_removes_the_official_tag_and_never_raises(runner, monkeypatch):
    """A paid sequence is ten ~4 GB images; releasing one after its task is how it fits."""
    seen = []

    def fake_run(argv, **kwargs):
        seen.append(argv)
        raise RuntimeError("daemon busy")       # a disk problem, not a result

    monkeypatch.setattr(base, "_run", fake_run)
    monkeypatch.setenv(lane.RELEASE_ENV, "1")
    assert lane.release_requested() is True
    # Swallowed: this runs in `run_task`'s finally, after the row exists.
    runner._release_image({"instance_id": "psf__requests-2317"})
    assert seen == [["docker", "rmi", base.image_for("psf__requests-2317")]]


def test_a_kept_container_keeps_its_image(runner, monkeypatch):
    calls = []
    monkeypatch.setattr(base, "_run", lambda argv, **kwargs: calls.append(argv))
    monkeypatch.setenv(lane.RELEASE_ENV, "1")
    runner.keep = True
    runner._release_image({"instance_id": "psf__requests-2317"})
    assert calls == []


# ---- accounting ---------------------------------------------------------------------------
def test_export_usage_carries_the_usage_fields_the_other_lanes_carry():
    row = vibe.export_usage(json.loads(json.dumps(EXPORT)), MODEL)
    assert row["input_tokens"] == 391186 - 366848      # fresh input, not the grand total
    assert row["cache_read_input_tokens"] == 366848
    assert row["cache_creation_input_tokens"] == 0
    assert row["output_tokens"] == 8115
    assert row["tokens_total"] == 399301
    assert row["num_turns"] == 19 and row["n_api_calls"] == 19
    assert row["tokens_source"] == "vibe_export"
    # Dollars here are an API reference estimate, never a vendor charge.
    assert row["cost_usd_vendor"] is None and row["api_cost_estimate"]["usd"] > 0
    assert row["usage_incomplete"] is False and row["output_tokens_missing"] is False
    assert row["is_error"] is False and row["vibe_outcome"] == "finished"


def test_the_row_is_the_export_row_and_not_claude_s_result_event(runner):
    row = runner._row_from_segment(vibe.export_usage(json.loads(json.dumps(EXPORT)), MODEL))
    assert row["input_tokens"] == 24338 and row["output_tokens"] == 8115
    assert row["tokens_source"] == "vibe_export" and row["num_turns"] == 19
    assert row["usage_incomplete"] is False and row["output_tokens_missing"] is False
    assert row["num_turns_recovered"] is False and row["cost_usd_vendor"] is None
    assert row["is_error"] is False


@pytest.mark.parametrize("usage", [
    {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
    {"input_tokens": 5, "cached_input_tokens": 11, "output_tokens": 3, "total_tokens": 8},
])
def test_an_unaccountable_export_is_refused_rather_than_priced(usage):
    """A row of zeros reads as a free task, which is the one thing a cost lane cannot say."""
    with pytest.raises(RuntimeError):
        vibe.export_usage({"outcome": "finished", "steps": 1, "usage": usage}, MODEL)


def test_a_run_with_no_export_records_unknown_never_zero():
    row = lane.missing_export_row("task_timeout")
    for key in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens",
                "output_tokens", "tokens_total", "api_cost_estimate"):
        assert row[key] is None, key
    assert row["tokens_source"] == "no_export" and row["usage_incomplete"] is True
    assert row["output_tokens_missing"] is True and row["is_error"] is True


@pytest.mark.parametrize("outcome", lane.UNRUNNABLE_OUTCOMES)
def test_an_export_that_says_the_cli_never_ran_stops_the_sweep(outcome):
    with pytest.raises(lane.VibeSwebenchRefusal) as refused:
        lane.require_ran({"outcome": outcome, "error": "no credential"})
    assert refused.value.code == "cli-refused"
    assert "no credential" in str(refused.value)


@pytest.mark.parametrize("outcome", ["finished", "deadline", "turn_limit", "refused"])
def test_a_run_that_ended_is_a_row_not_a_refusal(outcome):
    """The CLI's own closed taxonomy ends a conversation; only the unrunnable three refuse."""
    assert lane.require_ran({"outcome": outcome})["outcome"] == outcome


def test_one_export_line_is_one_finished_conversation(tmp_path):
    """The comparative protocol's terminal on this host, proved from the file it reads."""
    assert lane.record_export(tmp_path, json.loads(json.dumps(EXPORT)))["outcome"] == "finished"
    written = (tmp_path / comparative.EXPORT_TRACE).read_text(encoding="utf-8").splitlines()
    assert len(written) == 1
    line = json.loads(written[0])
    assert line["session_id"] == EXPORT["session_id"] and line["outcome"] == "finished"
    assert set(line) <= set(lane.EXPORT_KEYS), "nothing is invented into the CLI's own record"
    assert comparative.trace_facts(tmp_path, "vibe")[:2] == (1, 1)
    fields = comparative.attest_task("baseline", {"agent": "vibe"}, tmp_path)
    assert fields["learned"] is True and fields["conversations"] == 1
    assert fields["learning"] == "one-conversation"


def test_a_second_invocation_is_a_second_conversation_the_protocol_refuses(tmp_path):
    lane.record_export(tmp_path, dict(EXPORT))
    lane.record_export(tmp_path, dict(EXPORT, session_id="another"))
    assert comparative.trace_facts(tmp_path, "vibe")[:2] == (2, 2)
    with pytest.raises(comparative.ComparativeRefusal) as refused:
        comparative.attest_task("baseline", {"agent": "vibe"}, tmp_path)
    assert refused.value.code == "multi-conversation"


def test_no_export_line_means_no_terminal_and_nothing_attested(tmp_path):
    """A killed run leaves no line; the protocol must read that as unattested, not finished."""
    assert comparative.trace_facts(tmp_path, "vibe")[:2] == (0, 0)
    with pytest.raises(comparative.ComparativeRefusal) as refused:
        comparative.attest_task("baseline", {"agent": "vibe"}, tmp_path)
    assert refused.value.code == "no-trace"


# ---- the protocol and the lane's identity -------------------------------------------------
def test_the_runner_names_the_relay_the_comparative_protocol_requires(runner):
    """`require_relay` refuses a runner that takes the hook in **run_kwargs and drops it."""
    assert "code_memory_after_tool" in inspect.signature(runner.run_task).parameters
    assert comparative.require_relay(runner, SPEC) is True
    assert comparative.require_one_conversation(runner) == 1
    assert comparative.require_no_plugin_lane(runner, SPEC) is None
    assert comparative.require_protocol("baseline", runner, SPEC) == comparative.protocol_fields()


def test_the_lane_is_unqualified_and_development_is_the_only_way_to_exercise_it():
    """Not a wildcard, not a campaign: a row that says so, and the driver that reads it."""
    strict = q.decide("vibe", SPEC, comparative.PROTOCOL, campaign=True)
    assert strict.qualified is False and strict.code == "unqualified-lane"
    loose = q.decide("vibe", SPEC, comparative.PROTOCOL, campaign=True, development=True)
    assert loose.development is True and loose.qualified is False

    driver = _driver()
    with pytest.raises(SystemExit) as refused:
        driver.gate_qualified_lane("vibe", SPEC, comparative.PROTOCOL)
    assert "unqualified-lane" in str(refused.value)
    assert driver.gate_qualified_lane("vibe", SPEC, comparative.PROTOCOL,
                                      development=True) is None


def test_the_matrix_row_states_the_lane_and_claims_no_proof():
    """The row is how the lane is NAMED; it must never read as a qualification."""
    matrix = q.load()
    row = matrix.row(q.Lane("vibe", SPEC, comparative.PROTOCOL).key)
    assert row is not None, "the lane has no row, so --development could not exercise it"
    assert row.qualified is False and row.proof_strength == "none"
    assert row.conversations == comparative.CONVERSATIONS_PER_TASK
    assert row.prerequisites["plugin"]["absent"] is True
    assert not row.hooks, "a lane with no plugin install registers none of its hooks"
    assert row.proof["attests"] == [] and row.proof["does_not_attest"]
    assert SPEC in row.command


def _driver():
    """`run_experiment.py` as a module, exactly as the qualification suite loads it."""
    spec = importlib.util.spec_from_file_location(
        "_vibe_swebench_run_experiment", os.path.join(_SCRIPTS, "run_experiment.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- the CLI attestation, when the host cannot execute the tree it mounts (#166) -----------

def _linux_tree(root, version="3.2.1"):
    """A mounted tree's shape: a launcher, an ELF interpreter, and the installed metadata."""
    (root / "bin").mkdir(parents=True, exist_ok=True)
    (root / "bin" / "vibe").write_text("#!/bin/sh\n", encoding="utf-8")
    (root / "bin" / "python3").write_bytes(b"\x7fELF" + b"\0" * 12)
    dist = root / "lib" / "python3.12" / "site-packages" / f"mistral_vibe-{version}.dist-info"
    dist.mkdir(parents=True, exist_ok=True)
    (dist / "METADATA").write_text(f"Metadata-Version: 2.1\nName: mistral-vibe\nVersion: {version}\n",
                                   encoding="utf-8")
    return root


def test_a_linux_tree_is_attested_from_its_metadata_when_the_host_cannot_run_it(tmp_path,
                                                                              monkeypatch):
    root = _linux_tree(tmp_path / "vibe-linux")
    monkeypatch.setenv("VIBE_BIN", str(root / "bin" / "vibe"))
    monkeypatch.setattr(lane.vibe, "require_install",
                        lambda: (_ for _ in ()).throw(OSError("exec format error")))
    monkeypatch.setattr(lane, "host_is_linux", lambda: False)
    binary, label = lane.attested_cli()
    assert binary == str(root / "bin" / "vibe")
    assert label == "vibe 3.2.1"


def test_a_tree_recording_a_newer_stable_version_is_attested(tmp_path, monkeypatch):
    root = _linux_tree(tmp_path / "vibe-linux", version="3.2.3")
    monkeypatch.setenv("VIBE_BIN", str(root / "bin" / "vibe"))
    monkeypatch.setattr(lane.vibe, "require_install",
                        lambda: (_ for _ in ()).throw(OSError("exec format error")))
    monkeypatch.setattr(lane, "host_is_linux", lambda: False)
    binary, label = lane.attested_cli()
    assert binary == str(root / "bin" / "vibe")
    assert label == "vibe 3.2.3"


def test_a_host_that_can_run_its_cli_still_uses_the_cli_s_own_version(monkeypatch):
    """The metadata path is a fallback for one host shape, never the default."""
    monkeypatch.setenv("VIBE_BIN", "/nowhere/bin/vibe")
    monkeypatch.setattr(lane.vibe, "require_install",
                        lambda: ("/nowhere/bin/vibe", "vibe 3.2.1"))
    assert lane.attested_cli() == ("/nowhere/bin/vibe", "vibe 3.2.1")


def test_the_between_task_calls_get_a_cli_this_host_can_run(runner, monkeypatch, tmp_path):
    """One binary cannot serve both sides of this lane (issue #170).

    `VIBE_BIN` is the Linux tree the task container runs; the mechanisms call their proposer on
    the HOST, where that tree raises `exec format error`. The host side is resolved apart, and a
    missing one is refused by name instead of dying one swallowed tick at a time.
    """
    fake = tmp_path / "host-vibe"
    fake.write_text("#!/bin/sh\necho vibe 3.2.3\n", encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setenv(lane.HOST_BIN_ENV, str(fake))
    binary, label = lane.host_cli()
    assert binary == os.path.realpath(str(fake)) and "3.2.3" in label

    monkeypatch.delenv(lane.HOST_BIN_ENV, raising=False)
    monkeypatch.setattr(vibe, "require_install",
                        lambda: (_ for _ in ()).throw(RuntimeError("no install here")))
    assert lane.host_cli() == ("", "")

    runner.optimizer_bin = ""
    with pytest.raises(RuntimeError) as refused:
        runner.optimizer_call("propose")
    assert lane.HOST_BIN_ENV in str(refused.value)


# ---- the scripted provider (#159): a fake provider, a real CLI, no spend -----------------
#
# The lane's own two endpoints: the TASK CONTAINER reads the provider by its network alias,
# the HOST mechanisms read it through the published port. They are different strings over the
# same provider, so they are two explicit variables rather than one value used twice -- and a
# lane that could not tell them apart would send the host CLI to a name it cannot resolve.

def test_the_container_endpoint_is_not_the_host_endpoint(tmp_path):
    """One provider, two names: `provider:<port>` in the container, loopback on the host."""
    home = tmp_path / "home"
    vibe.write_config(home, MODEL, base_url="http://provider:8000/v1")
    text = (home / "config.toml").read_text(encoding="utf-8")
    assert 'api_base = "http://provider:8000/v1"' in text


def test_the_endpoint_defaults_to_the_host_one(monkeypatch, tmp_path):
    """Unset, the config is the pinned Mistral endpoint -- the pilot seam is opt-in."""
    monkeypatch.delenv("TE_VIBE_API_BASE", raising=False)
    home = tmp_path / "home"
    vibe.write_config(home, MODEL)
    assert f'api_base = "{vibe.ENDPOINT}"' in (home / "config.toml").read_text(encoding="utf-8")


def test_a_scripted_provider_names_everything_it_needs_and_pulls_nothing(monkeypatch):
    """Refusals by name: a lane that guessed would silently reach Mistral or pull an image."""
    for name in (lane.PROVIDER_SCRIPT_ENV, lane.PROVIDER_IMAGE_ENV, lane.PROVIDER_EVIDENCE_ENV,
                 lane.CONTAINER_BASE_ENV, lane.PROVIDER_NETWORK_ENV):
        monkeypatch.delenv(name, raising=False)
    assert lane.scripted_provider_requested() is False
    monkeypatch.setenv(lane.PROVIDER_SCRIPT_ENV, "/nope/probe.py")
    assert lane.scripted_provider_requested() is True
    with pytest.raises(lane.VibeSwebenchRefusal) as raised:
        lane.ScriptedProvider.from_environment()
    assert raised.value.code == "no-provider-script"


def test_a_scripted_provider_is_created_on_the_runs_own_network(monkeypatch, tmp_path):
    """`docker network create` then `docker run` with the alias and the published port.

    The alias is what the container's `api_base` names; the published port is what the HOST
    mechanisms call. Both are stated, and no `pull` is ever requested.
    """
    script = tmp_path / "probe.py"
    script.write_text("def respond(request):\n    return None, 'stop'\n", encoding="utf-8")
    monkeypatch.setenv(lane.PROVIDER_SCRIPT_ENV, str(script))
    monkeypatch.setenv(lane.PROVIDER_IMAGE_ENV, "te-provider:test")
    monkeypatch.setenv(lane.PROVIDER_EVIDENCE_ENV, str(tmp_path / "evidence"))
    monkeypatch.setenv(lane.CONTAINER_BASE_ENV, "http://provider:8123/v1")
    monkeypatch.setenv(lane.PROVIDER_NETWORK_ENV, "t159-probe-net")
    monkeypatch.setenv(lane.PROVIDER_PORT_ENV, "8123")
    # The host half of the same provider: the mechanisms' proposer runs HERE.
    monkeypatch.setenv("TE_VIBE_API_BASE", "http://127.0.0.1:8123/v1")
    calls = []
    monkeypatch.setattr(lane.base, "_run",
                        lambda cmd, **kw: calls.append(cmd) or types.SimpleNamespace(
                            returncode=0, stdout="", stderr=""))
    provider = lane.ScriptedProvider.from_environment()
    monkeypatch.setattr(lane, "wait_ready",
                        lambda path, **kw: (os.makedirs(os.path.dirname(path), exist_ok=True),
                                            open(path, "w").write("{}"), True)[-1])
    provider.start()
    created = calls[0]
    assert created[:3] == ["docker", "network", "create"]
    run = calls[1]
    assert run[1] == "run" and "--network" in run and "t159-probe-net" in run
    assert run[run.index("--network-alias") + 1] == lane.PROVIDER_ALIAS
    assert "127.0.0.1:8123:8123" in run
    assert "pull" not in " ".join(run)
    assert provider.container_base == "http://provider:8123/v1"
    assert provider.host_base == "http://127.0.0.1:8123/v1"


def test_a_host_endpoint_pointing_elsewhere_is_refused(monkeypatch, tmp_path):
    """A scripted provider with `TE_VIBE_API_BASE` unset would fold through a REAL endpoint."""
    script = tmp_path / "probe.py"
    script.write_text("def respond(request):\n    return None, 'stop'\n", encoding="utf-8")
    monkeypatch.setenv(lane.PROVIDER_SCRIPT_ENV, str(script))
    monkeypatch.setenv(lane.PROVIDER_IMAGE_ENV, "te-provider:test")
    monkeypatch.setenv(lane.PROVIDER_EVIDENCE_ENV, str(tmp_path / "evidence"))
    monkeypatch.setenv(lane.CONTAINER_BASE_ENV, "http://provider:8000/v1")
    monkeypatch.delenv("TE_VIBE_API_BASE", raising=False)
    with pytest.raises(lane.VibeSwebenchRefusal) as raised:
        lane.ScriptedProvider.from_environment()
    assert raised.value.code == "api-base-mismatch"


def test_a_new_provider_does_not_wipe_the_requests_its_predecessors_answered(monkeypatch,
                                                                            tmp_path):
    """A window runs one provider per cycle: the requests together are the delivery trail."""
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    (evidence / lane.PROVIDER_REQUESTS).write_text('{"messages": []}\n', encoding="utf-8")
    (evidence / lane.PROVIDER_READY).write_text("{}", encoding="utf-8")
    calls = []
    monkeypatch.setattr(lane.base, "_run",
                        lambda cmd, **kw: calls.append(cmd) or types.SimpleNamespace(
                            returncode=0, stdout="", stderr=""))
    monkeypatch.setattr(lane, "wait_ready", lambda path, **kw: True)
    provider = lane.ScriptedProvider(script=__file__, image="te-provider:test",
                                     evidence=str(evidence),
                                     container_base="http://provider:8000/v1",
                                     network="t159-probe-net", port=8000, name="t159-provider")
    provider.start()
    assert (evidence / lane.PROVIDER_REQUESTS).read_text(encoding="utf-8") != ""
    # The stale liveness file is removed; the server writes its own once the port is bound.
    assert not (evidence / lane.PROVIDER_READY).exists()
    assert "--name" in calls[1] and "t159-provider" in calls[1]


def test_the_endpoint_the_row_records_is_the_one_the_container_read(installed, monkeypatch,
                                                                    tmp_path):
    """`run_config.json`'s `routing.base_url` is what the CLI resolved, not the host's answer.

    Measured on the first window (#159): with a scripted provider the container reads
    `http://provider:<port>/v1` while the host processes read loopback, and the lane recorded
    the HOST value -- an endpoint the container never resolved, on the very file a reader
    consults to know where a row was routed.
    """
    script = tmp_path / "probe.py"
    script.write_text("def respond(request):\n    return None, 'stop'\n", encoding="utf-8")
    monkeypatch.setenv(lane.PROVIDER_SCRIPT_ENV, str(script))
    monkeypatch.setenv(lane.PROVIDER_IMAGE_ENV, "te-provider:test")
    monkeypatch.setenv(lane.PROVIDER_EVIDENCE_ENV, str(tmp_path / "evidence"))
    monkeypatch.setenv(lane.CONTAINER_BASE_ENV, "http://provider:8000/v1")
    monkeypatch.setenv("TE_VIBE_API_BASE", "http://127.0.0.1:8000/v1")
    runner = lane.make_runner(agent="vibe", model=MODEL)
    assert runner.routing_base == "http://provider:8000/v1"


def test_without_a_scripted_provider_the_endpoint_stays_the_hosts(installed, monkeypatch):
    monkeypatch.setenv("TE_VIBE_API_BASE", "http://127.0.0.1:8123/v1")
    monkeypatch.delenv(lane.PROVIDER_SCRIPT_ENV, raising=False)
    assert lane.make_runner(agent="vibe", model=MODEL).routing_base == "http://127.0.0.1:8123/v1"


def test_budget_reserves_task_and_optimizer_before_launch(tmp_path, monkeypatch):
    path = tmp_path / "budget.json"
    path.write_text(json.dumps(dict(remaining_cents=21, task_cents=20, optimizer_cents=1)))
    monkeypatch.setenv("TE_VIBE_BUDGET_FILE", str(path))
    assert lane.reserve_price("task") == "0.20"
    assert lane.reserve_price("optimizer") == "0.01"
    with pytest.raises(lane.VibeSwebenchRefusal, match="budget"):
        lane.reserve_price("task")
    assert json.loads(path.read_text())["remaining_cents"] == 0


def test_silent_cli_is_stopped_inside_container(runner, monkeypatch, tmp_path):
    from unittest.mock import Mock

    runner._run_dir = str(tmp_path)
    proc = Mock()
    proc.wait.side_effect = [lane.subprocess.TimeoutExpired("docker", 315), -9]
    monkeypatch.setattr(lane.subprocess, "Popen", Mock(return_value=proc))
    monkeypatch.setattr(runner, "_segment_command", lambda *args: (["docker"], []))
    monkeypatch.setattr(runner, "_convert_trace", lambda *args: None)
    monkeypatch.setattr(lane.time, "sleep", lambda seconds: None)
    commands = []
    monkeypatch.setattr(base, "_run", commands.append)
    row = runner._segment("cell", "prompt", None, (), 80, None)
    assert proc.wait.call_args_list[0].kwargs["timeout"] == runner.task_timeout + 15
    assert commands == [["docker", "exec", "cell", "pkill", signal, "-f", runner.vibe]
                        for signal in ("-TERM", "-KILL")]
    assert row["vibe_missing_export"] == "task_timeout"
    assert row["usage_incomplete"]
