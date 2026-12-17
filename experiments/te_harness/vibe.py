"""Vibe's benchmark transport: isolated state, pinned Mistral model, native export.

No operator plugins, tools, hooks or model routing are copied into a task. The
native export is preserved as evidence; dollars computed here are API estimates,
never vendor charges. Cached input in the export is a subset of input tokens.
"""
import json
import hashlib
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess

from tokeneconomizer import api_pricing

PROTECTED_TOOLS = ("bash", "read_file", "write_file", "edit")
ENDPOINT = "https://api.mistral.ai/v1"

_STABLE_VERSION = re.compile(r"(vibe [0-9]+\.[0-9]+\.[0-9]+)(?:\s+\([^()\r\n]*\))?")


def stable_version(label):
    """Return the CLI's stable version label, or refuse an unreadable/non-stable answer.

    The lane follows the latest stable CLI rather than pinning one. Parenthetical build metadata
    is preserved as evidence; a prerelease suffix is not a stable release. Every caller records
    the label beside the run instead of assuming a version.
    """
    label = (label or "").strip()
    if not _STABLE_VERSION.fullmatch(label):
        raise RuntimeError(f"Vibe CLI did not report a stable semantic version: {label!r}")
    return label


def version_core(label):
    """The normalized `vibe X.Y.Z` core used to compare releases, ignoring build metadata."""
    stable = stable_version(label)
    return _STABLE_VERSION.fullmatch(stable).group(1)


def api_base(env=None):
    """The provider URL this lane writes into its isolated Vibe config.

    `TE_VIBE_API_BASE` exists for the LOCAL pilot only: a scripted OpenAI-compatible provider
    on loopback answers the real CLI, so the lane can be proven end to end with no key and no
    spend. It moves the one line that names the endpoint and nothing else, and unset (or
    blank) it stays the pinned Mistral endpoint every benchmark row's tariff and routing are
    stated against. The runner records what it actually wrote, so a pilot row cannot claim to
    have routed to Mistral while it talked to loopback.
    """
    env = os.environ if env is None else env
    return (env.get("TE_VIBE_API_BASE") or "").strip() or ENDPOINT


def source_identity():
    """Fingerprint the current files, including uncommitted/new adapter code."""
    root = Path(__file__).resolve().parents[2]
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root,
                          capture_output=True, text=True, timeout=30, check=True).stdout.strip()
    files = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
                           cwd=root, capture_output=True, timeout=30, check=True).stdout
    digest = hashlib.sha256()
    for name in sorted(set(files.split(b"\0")) - {b""}):
        path = root / os.fsdecode(name)
        digest.update(name + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest() if path.is_file() else b"missing")
    return {"head": head, "worktree_sha256": digest.hexdigest()}


def normalize_model(model):
    model = (model or "").strip()
    if model.startswith("mistral/"):
        model = model[len("mistral/"):]
    if model not in api_pricing.MISTRAL_RATES:
        raise RuntimeError(f"Vibe needs a pinned model with a verified Mistral API tariff: {model!r}")
    return model


def require_install():
    binary = os.environ.get("VIBE_BIN") or shutil.which("vibe")
    if not binary:
        raise RuntimeError("Vibe CLI missing: install the latest stable Vibe or set VIBE_BIN")
    version = subprocess.run([binary, "--version"], capture_output=True, text=True,
                             timeout=30, stdin=subprocess.DEVNULL)
    label = (version.stdout or version.stderr or "").strip()
    if version.returncode != 0:
        raise RuntimeError(f"Vibe CLI --version failed: {label!r}")
    return binary, stable_version(label)


def resolve_api_key(binary):
    """Use Vibe's credential resolver before isolating HOME; never persist its result.

    Generic providers in an isolated Vibe home do not inherit the operator's
    Mistral sign-in/keyring selection. Use the installed CLI's own Python when
    available; frozen distributions require an exported key instead.
    """
    if os.environ.get("MISTRAL_API_KEY"):
        return os.environ["MISTRAL_API_KEY"]
    python = Path(binary).resolve().parent / "python"
    if python.is_file():
        try:
            done = subprocess.run([str(python), "-c",
                "import sys; from vibe.utils.api_keys import resolve_api_key; "
                "sys.stdout.write(resolve_api_key('MISTRAL_API_KEY', allow_oidc=False) or '')"],
                capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
            if done.returncode == 0 and done.stdout.strip():
                return done.stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            pass
    raise RuntimeError("No Mistral API credential available to Vibe; export MISTRAL_API_KEY "
                       "before launching. The benchmark never writes credentials to disk.")


def write_config(home, model, base_url=None):
    """Only the benchmark's configuration. Credentials stay in the environment.

    `base_url` names the endpoint THIS config should route to, when it is not the one the host
    processes use. One lane can need both: the task container reads a scripted provider by its
    container-network name while the mechanisms call the same provider on loopback (#159), and
    one global value cannot be both. Unset, it is `api_base()` -- the host answer.
    """
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True)
    rates = api_pricing.MISTRAL_RATES[model]
    (home / "config.toml").write_text(
        f'active_model = {json.dumps(model)}\n'
        'enable_telemetry = false\nenable_update_checks = false\n'
        'disabled_plugins = ["*"]\n'
        '[session_logging]\ngenerate_titles = false\n'
        '[[providers]]\nname = "te-mistral"\n'
        f'api_base = "{base_url or api_base()}"\napi_key_env_var = "MISTRAL_API_KEY"\n'
        'api_style = "openai"\nbackend = "mistral"\npreserve_api_base = true\n'
        f'[[models]]\nname = {json.dumps(model)}\nalias = {json.dumps(model)}\n'
        'provider = "te-mistral"\n'
        f'input_price = {rates["input"]}\noutput_price = {rates["output"]}\n'
        f'cached_input_price = {rates["cache_read"]}\n', encoding="utf-8")


def run_env(home):
    env = {k: v for k, v in os.environ.items() if not k.startswith("VIBE_")}
    # HOME isolation also prevents inherited AGENTS.md and other agent state.
    host_home = Path(home).parent / ".host-home"
    host_home.mkdir(parents=True, exist_ok=True)
    env.update(VIBE_HOME=str(home), HOME=str(host_home), TE_DISABLE="1")
    return env


def build_argv(prompt, *, binary, model, output_dir, timeout, max_turns=80,
               thinking="high", exclude_tools=(), no_tools=False):
    argv = [binary, "-p", prompt, "--model", model, "--thinking", thinking,
            "--trust", "--output", "streaming", "--output-dir", str(output_dir),
            "--time-limit", str(timeout), "--max-turns", str(max_turns)]
    if no_tools:
        # A verified denial boundary, as in the plugin's own opt-in side calls.
        argv += ["--enabled-tools", "read_file", "--disabled-tools", "read_file"]
    else:
        argv += ["--auto-approve"]
        for tool in exclude_tools or ():
            if tool not in PROTECTED_TOOLS:
                argv += ["--disabled-tools", tool]
        for tool in ("web_search", "web_fetch", "task", "run_subagent"):
            argv += ["--disabled-tools", tool]
    return argv


def export_usage(data, model):
    """Price only measured tokens; missing/all-zero usage must never look free."""
    usage = data.get("usage")
    if not isinstance(usage, dict):
        raise RuntimeError("Vibe export has no usage; refusing an unaccounted benchmark row")
    keys = ("input_tokens", "cached_input_tokens", "output_tokens", "total_tokens")
    if any(type(usage.get(k)) is not int or usage[k] < 0 for k in keys):
        raise RuntimeError("Vibe export has invalid usage")
    inp, cached, output = (usage[k] for k in keys[:3])
    if cached > inp or usage["total_tokens"] != inp + output or inp + output == 0:
        raise RuntimeError("Vibe export has inconsistent or empty usage")
    # Cache writes are reported BESIDE `input_tokens`, not inside it (Vibe's input is
    # fresh plus cached), so they are mapped and never subtracted. An export without the
    # field is unchanged; one that carries it must not read as free, and its dollar
    # estimate stays absent rather than silent.
    writes = usage.get("cache_write_tokens", 0)
    if type(writes) is not int or writes < 0:
        raise RuntimeError("Vibe export has invalid cache writes")
    if data.get("subagents"):
        raise RuntimeError("Vibe subagent accounting is not supported on this benchmark lane")
    row = {"input_tokens": inp - cached, "cache_read_input_tokens": cached,
           "cache_creation_input_tokens": writes, "output_tokens": output,
           "tokens_total": inp + output, "num_turns": data.get("steps"),
           "n_api_calls": data.get("steps"), "tokens_source": "vibe_export",
           "cost_usd_vendor": None, "usage_incomplete": False,
           "output_tokens_missing": False, "num_turns_recovered": False,
           "is_error": data.get("outcome") in ("config_error", "usage_error", "infrastructure_failure"),
           "vibe_outcome": data.get("outcome")}
    row["api_cost_estimate"] = api_pricing.estimate(row, model)
    return row


def invoke(prompt, *, binary, home, model, workspace, output_dir, timeout,
           max_turns=80, thinking="high", exclude_tools=(), no_tools=False, env=None,
           max_price=None):
    argv = build_argv(prompt, binary=binary, model=model, output_dir=output_dir,
                      timeout=timeout, max_turns=max_turns, thinking=thinking,
                      exclude_tools=exclude_tools, no_tools=no_tools)
    if max_price is not None:
        argv += ["--max-price", max_price]
    proc = subprocess.Popen(argv, cwd=workspace, env=env if env is not None else run_env(home), stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, start_new_session=True)
    try:
        stdout, stderr = proc.communicate(timeout=timeout + 15)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGTERM)
        try:
            stdout, stderr = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            stdout, stderr = proc.communicate()
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "stdout.jsonl").write_text(stdout or "", encoding="utf-8")
    (output_dir / "stderr.log").write_text(stderr or "", encoding="utf-8")
    try:
        data = json.loads((output_dir / "export.json").read_text())
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"Vibe left no readable export (exit {proc.returncode}); see {output_dir}") from exc
    if data.get("outcome") in ("config_error", "usage_error", "infrastructure_failure"):
        raise RuntimeError(f"Vibe refused this run ({data.get('outcome')}); see {output_dir}")
    return export_usage(data, model), data
