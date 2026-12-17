"""The native Vibe lane on ONE SWE-Bench task, in the instance's official image (#143).

The lane is a *port of the existing lifecycle*, not a second one. Everything that makes a
SWE-Bench run a SWE-Bench run is inherited from `te_harness.swebench`:

    image_for(instance_id)                 the official tag, spelled in exactly one place
    swebench_repo() / _import_swebench()   the official grader, from $TE_SWEBENCH_REPO
    default_grading_path()                 the instance -> grading fields table
    _Grader.eval_script() / .score()       make_test_spec(...).eval_script, get_eval_report
    _reap_exited / _activate_project_env   how a task container is brought up
    _graded_diff / _grade                  the patch, and the official eval script + report
    _stop / _keep                          how it is taken down

and what #140/#141/#142 built is reused for the native half:

    docker_native.Provider          the scripted provider container, on the run's own network
    docker_native.NativeSession     the container shape, the bounded completion gate, the export
    docker_native.Series            one identity, one state home, one Vibe home
    docker_native.export            what the CLI and the plugin wrote, read before removal
    docker_native.image             the pinned plugin install, its hooks, its refusals
    docker_native.arms              the arm's own native settings, from its EconomizerConfig

What is new here is only the wiring between the two, and every step of it is attested from a
file a component wrote:

    initial code      `git rev-parse HEAD`, `git merge-base --is-ancestor <base_commit> HEAD`,
                      `git diff --numstat <base_commit> HEAD` and `git status --porcelain` inside
                      /testbed, BEFORE the CLI runs. The official images carry a "SWE-bench"
                      commit on top of `base_commit` (125 files, 0 insertions, 0 deletions on
                      `psf__requests-2317`), so the rule is "base is an ancestor and no content
                      moved", not "HEAD == base_commit";
    one conversation   `require_single_learner`: a harness-side injection is refused, the retry
                      rules are untouched, and one `vibe -p` per task is enforced -- a run that
                      wrote two session records is refused, never trimmed;
    native evidence    the plugin install, the five declared hooks, the events the CLI's own
                      journal records, `folded.json`, the ledger row, the CLI's `export.json`
                      and its unified journal -- all read from the mount before removal;
    grade             `_grade`, i.e. the official eval script in the container and
                      `get_eval_report` on the host, so `resolved` means leaderboard semantics.
                      The scripted provider is not expected to earn one, and a run whose patch
                      is empty is recorded `graded: false, empty_patch` -- never as a resolve,
                      never as a scored miss.

**What this lane refuses to do** (design D5 and the ticket's refusal list): run without the
plugin, without the per-Series state volume, without the hooks, without the native trace, or
outside a qualified lane (open network, disabled plugin, lowered cadence, harness injection,
unknown arm). There is no host fallback anywhere: the CLI is reached only through `docker exec`
in `SwebenchSession._run_cli`, and the provider only through its own container.

The answer key stays on the host. The grading table (`$TE_SWEBENCH_GRADING`) holds the gold
patch, the test patch and the FAIL_TO_PASS list; this lane never mounts it, never copies it
into the container and never hands it to the scripted provider -- `ANSWER_KEY` states that,
and `provider.script_sha256` records which script answered.

One task, one Series: #144 is what carries a Series across a curriculum. Nothing here retries,
re-injects or re-seeds to make a single task look like a series.
"""
import hashlib
import json
import os
import subprocess
import sys
import time

from te_harness import swebench as base

from . import export as export_mod
from . import image as image_mod
from . import provider as provider_mod
from . import session as session_mod
from .pins import NativeRefusal, load_pins

__all__ = [
    "TICKET", "LANE", "NATIVE_AGENT", "IMAGE_PREFIX", "MOUNTS", "ANSWER_KEY",
    "CLI_PYTHON", "CLI", "TESTBED", "SCRIPT_ENV", "PULL_ENV", "PLATFORM_ENV", "REQUIRED_EVENTS",
    "SwebenchRefusal", "SwebenchSession", "VibeSwebenchRunner",
    "image_for_instance", "vibe_image_for", "cli_config", "require_official_image", "require_grader",
    "grading_path", "grading_row", "initial_code", "initial_code_refusal",
    "require_single_learner", "require_qualified_lane", "require_qualified_arm",
    "require_attested", "hooks_fired", "native_evidence", "script_path", "provider_script_digest",
]

TICKET = 143
LANE = "swebench-native"
NATIVE_AGENT = "vibe"
SCHEMA = 1

# The derived image: `FROM <the official one>`, plus the floating-latest CLI and plugin install.
# One tag per (instance, static pin set); each build resolves the CLI afresh and attests its version.
IMAGE_PREFIX = "te-vibe-"

# The CLI lives outside the image's own interpreters on purpose: the current stable
# `mistral-vibe` needs Python >= 3.12 and the official images ship 3.9-3.11 in their conda envs.
# The derived image
# installs it into `/opt/te` (a standalone CPython from `uv`, see the Dockerfile) and this
# module names it absolutely, so the plugin's hooks read it through `TE_PYTHON` -- the hook
# launcher's own escape hatch (`plugin/scripts/te-hook`) -- while the agent's `python3` stays
# the repository's, i.e. the one the instance's own tests run under.
CLI_PYTHON = "/opt/te/bin/python3"
CLI = "/opt/te/bin/vibe"
# The build-time tool that provides the CLI's interpreter: the current stable `mistral-vibe`
# needs Python >= 3.12, and the official images ship 3.9-3.11 on a glibc older than `python:3.12-slim`'s
# (`GLIBC_2.38 not found` when that interpreter is copied in). `uv` installs a standalone
# CPython that runs on them. Pinned to a release tag, not `latest`.
UV_IMAGE = "ghcr.io/astral-sh/uv:0.9.9"
CONTAINER_HOME = "/home/agent"
TESTBED = "/testbed"

# What the container carries. `/testbed` is the image's own checkout at the instance's
# `base_commit` -- it is NOT a bind mount, which is why the initial code is attested from
# inside the container. The grading table is not here and never is.
MOUNTS = (TESTBED, "/vibe", "/state", "/export")
ANSWER_KEY = {
    "in_container": False,
    "mounted": (),
    "note": ("the grading table stays on the host: it holds the gold patch, the test patch and "
             "the FAIL_TO_PASS list, none of which the agent or the scripted provider is given"),
}

SCRIPT_ENV = "TE_SWEBENCH_NATIVE_SCRIPT"
PULL_ENV = "TE_SWEBENCH_PULL"
PLATFORM_ENV = "TE_SWEBENCH_PLATFORM"
DEADLINE_ENV = "TE_SWEBENCH_NATIVE_DEADLINE"

# The fields the official grader reads; a row missing one is refused HERE rather than raising
# inside `make_test_spec` after the task has been run.
GRADING_FIELDS = ("repo", "base_commit", "test_patch", "FAIL_TO_PASS", "PASS_TO_PASS")

# The events a run with one executed tool call must show. These four are the ones the host
# pilot also asserts (`tests/drivers/vibe_local.py`); `session_end` is recorded but not
# required, because the CLI's exit ordering against the detached fold is not assumed here.
REQUIRED_EVENTS = ("session_start", "pre_agent", "post_tool", "post_agent")

# What `_grade` answers when the official grading did NOT run. A patch-shaped absence is not a
# scored miss, and the row says which it is.
NOT_GRADED = ("empty_patch", "eval_timeout", "eval_exec_failed", "grading_error")


class SwebenchRefusal(NativeRefusal):
    """The SWE-Bench native lane cannot run as asked. `instance` names the task when it can."""

    code = "swebench"

    def __init__(self, message, code=None, instance=""):
        super().__init__(message, code=code)
        self.instance = instance

    def as_dict(self):
        return dict(super().as_dict(), instance=self.instance)


# -- the official inputs ---------------------------------------------------------------------
def image_for_instance(instance_id):
    """The official image tag, from the one place that spells it (`swebench.image_for`)."""
    return base.image_for(instance_id)


def vibe_image_for(instance_id, pins):
    """The tag of the image this lane runs: the official one plus the latest-channel CLI and plugin."""
    official = image_for_instance(instance_id).rsplit(":", 1)[0]
    return f"{IMAGE_PREFIX}{official}:{pins.fingerprint()[:12]}"


def cli_config(pins):
    """Static pre-run CLI identity; the actual version is post-preflight run evidence."""
    return {"python": CLI_PYTHON, "entry": CLI, "channel": pins.vibe_channel,
            "version_source": "read in preflight; recorded in row.json and native-export.json"}


def require_official_image(instance_id, binary="docker", pull=None, platform=None):
    """The official image, pulled if the caller allowed it; a refusal otherwise.

    `platform` defaults to `linux/amd64`: the official images are amd64, and on an arm64 host
    `docker pull` without it fails for most instances with "no matching manifest for
    linux/arm64/v8" (measured on `psf__requests-2317`). Running them there means emulation,
    which a report must state rather than hide.
    """
    tag = image_for_instance(instance_id)
    inspect = image_mod.docker(["image", "inspect", tag], binary=binary, check=False, timeout=120)
    if inspect.returncode == 0:
        return tag
    if pull is None:
        pull = (os.environ.get(PULL_ENV, "1").strip().lower() not in ("0", "false", "no"))
    if not pull:
        raise SwebenchRefusal(
            f"no official image: {tag} ({instance_id}) is not local and {PULL_ENV}=0; the lane "
            f"will not substitute another image", code="no-official-image", instance=instance_id)
    platform = platform or os.environ.get(PLATFORM_ENV) or "linux/amd64"
    done = image_mod.docker(["pull", "--platform", platform, tag], binary=binary, check=False,
                            timeout=int(os.environ.get("TE_SWEBENCH_PULL_TIMEOUT", "3600")))
    if done.returncode != 0:
        raise SwebenchRefusal(
            f"no official image: `docker pull --platform {platform} {tag}` failed: "
            f"{(done.stderr or done.stdout or '').strip()[-500:]}", code="no-official-image",
            instance=instance_id)
    return tag


def require_grader():
    """The official grader this lane is graded by, or a refusal naming `TE_SWEBENCH_REPO`."""
    try:
        repo = base.swebench_repo()
    except RuntimeError as e:
        raise SwebenchRefusal(str(e), code="no-grader")
    try:
        base._import_swebench()
    except Exception as e:                                    # noqa: BLE001 - any import failure
        raise SwebenchRefusal(
            f"no-grader: {repo} cannot supply `make_test_spec` / `get_eval_report` "
            f"({type(e).__name__}: {e}); this lane is graded by the official grader only",
            code="no-grader")
    return repo


def grading_path(path=None):
    """The instance -> grading fields table, or a refusal naming what to set."""
    if path:
        return path
    try:
        return base.default_grading_path()
    except RuntimeError as e:
        raise SwebenchRefusal(str(e), code="no-grading-table")


def grading_row(instance_id, path=None):
    """One instance's official grading fields. Host-only; never mounted into the container."""
    target = grading_path(path)
    try:
        with open(target, encoding="utf-8") as stream:
            rows = json.load(stream)
    except OSError as e:
        raise SwebenchRefusal(f"no grading table: {target} cannot be read ({e})",
                              code="no-grading-table", instance=instance_id)
    except ValueError as e:
        raise SwebenchRefusal(f"no grading table: {target} is not valid JSON ({e})",
                              code="no-grading-table", instance=instance_id)
    row = rows.get(instance_id) if isinstance(rows, dict) else None
    if not isinstance(row, dict):
        raise SwebenchRefusal(f"no grading row: {instance_id} is not in {target}",
                              code="no-grading-row", instance=instance_id)
    missing = [field for field in GRADING_FIELDS if field not in row]
    if missing:
        raise SwebenchRefusal(
            f"no grading row: {instance_id}'s entry in {target} lacks {', '.join(missing)}; "
            f"the official grader builds its eval script from these fields",
            code="no-grading-row", instance=instance_id)
    return dict(row)


def script_path(script=None, root=None):
    """The scripted provider's module: the caller's, the environment's, or the shipped one."""
    named = script or os.environ.get(SCRIPT_ENV) or ""
    if named:
        return os.path.abspath(named)
    return os.path.join(image_mod.checkout_root(root), "experiments", "docker", "scripts",
                        "native_swebench.py")


def require_provider_script(path):
    """The scripted provider's module, or a refusal: a session with no script has no model."""
    if not os.path.isfile(path):
        raise SwebenchRefusal(f"no-provider-script: {path} is absent",
                              code="no-provider-script")
    return path


def provider_script_digest(path):
    """sha256 and size of the scripted provider's module: which script answered is evidence."""
    with open(path, "rb") as stream:
        blob = stream.read()
    return {"path": path, "sha256": hashlib.sha256(blob).hexdigest(), "bytes": len(blob)}


# -- the initial code ------------------------------------------------------------------------
def initial_code_refusal(*, instance, base_commit, head, ancestor, numstat, dirty):
    """None when /testbed is the instance's own tree, else the refusal that says why not.

    Pure, so the rule is offline-testable: `base_commit` must be an ancestor of HEAD, nothing
    may have moved between the two, and the tree must be clean before the CLI touches it.
    """
    if not base_commit or not head:
        return SwebenchRefusal(
            f"not-at-base: {instance} has no {'base_commit' if not base_commit else 'HEAD'} to "
            f"compare (base_commit={base_commit!r}, head={head!r})", code="not-at-base",
            instance=instance)
    if not ancestor:
        return SwebenchRefusal(
            f"not-at-base: {instance}'s {TESTBED} is at {head[:12]}, which is not the "
            f"instance's base_commit {base_commit[:12]}: this image is not that task",
            code="not-at-base", instance=instance)
    moved = [path for added, removed, path in numstat if int(added) or int(removed)]
    if moved:
        return SwebenchRefusal(
            f"not-at-base: {instance}'s {TESTBED} differs from base_commit {base_commit[:12]} "
            f"in {len(moved)} file(s), starting with {moved[0]}: the tree is not the task's "
            f"initial code", code="not-at-base", instance=instance)
    if dirty:
        return SwebenchRefusal(
            f"not-at-base: {instance}'s {TESTBED} is not clean before the run "
            f"({len(dirty)} entr(y/ies), starting with {dirty[0]!r})", code="not-at-base",
            instance=instance)
    return None


def initial_code(*, instance, base_commit, head, ancestor, numstat, dirty, image=""):
    """What the attestation states -- the readings it took, not what it assumed."""
    numstat = list(numstat)
    return {"instance": instance, "base_commit": base_commit, "head": head,
            "ancestor": bool(ancestor), "files_in_diff": len(numstat),
            "content_moved": sum(int(a) + int(r) for a, r, _p in numstat),
            "clean": not dirty, "dirty": list(dirty), "image": image, "root": TESTBED,
            "measured": (f"`git rev-parse HEAD`, `git merge-base --is-ancestor {base_commit} "
                         f"HEAD`, `git diff --numstat` and `git status --porcelain` inside the "
                         f"container, before the CLI ran")}


def _numstat(text):
    """`git diff --numstat` output as (added, removed, path); '-' (binary) counts as 0."""
    out = []
    for line in (text or "").splitlines():
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        added, removed, path = parts
        out.append((added if added.isdigit() else 0, removed if removed.isdigit() else 0, path))
    return out


# -- one learner, a qualified lane -----------------------------------------------------------
def require_single_learner(injected):
    """The harness must not also inject on this lane: the native plugin is the one learner."""
    if injected:
        raise SwebenchRefusal(
            f"second-learner: this lane was handed a {len(injected)}-character harness "
            f"injection; on the native lane the plugin composes and delivers the block, and a "
            f"harness prefix beside it would be a second proposer and a second prefix "
            f"(design D6/D8)", code="second-learner")
    return True


def require_qualified_lane(env=None):
    """The configuration a qualified native SWE-Bench cell runs under, or the refusal.

    Each check is a way the lane could look native and not be: an open network (the answer is a
    fetch away), `TE_DISABLE` (the plugin's hooks no-op), or a lowered cadence
    (`TE_PROPOSE_EVERY`, which the host pilot sets and a Docker run must not copy -- risk R2).
    """
    env = os.environ if env is None else env
    truthy = ("1", "true", "yes", "on")
    if str(env.get("TE_ALLOW_NETWORK_TOOLS", "")).strip().lower() in truthy:
        raise SwebenchRefusal(
            "open-network: TE_ALLOW_NETWORK_TOOLS lifts the answer-key layers; a qualified "
            "native cell runs with the task's own network only", code="open-network")
    if str(env.get("TE_DISABLE", "")).strip().lower() in truthy:
        raise SwebenchRefusal(
            "plugin-disabled: TE_DISABLE=1 makes every plugin hook a no-op, so the run would "
            "prove nothing about the native path", code="plugin-disabled")
    if str(env.get("TE_PROPOSE_EVERY", "")).strip():
        raise SwebenchRefusal(
            f"lowered-cadence: TE_PROPOSE_EVERY={env['TE_PROPOSE_EVERY']!r} overrides the "
            f"cadence the configuration states; this lane attests the cadence it ran "
            f"(design D7)", code="lowered-cadence")
    return True


def require_qualified_arm(arm):
    """An arm this lane can express from the arm table's own configuration (design D8)."""
    from te_bench import arms as table

    if arm not in table.ARMS:
        raise SwebenchRefusal(
            f"unqualified-arm: {arm!r} is not in the arm table ({', '.join(sorted(table.ARMS))})",
            code="unqualified-arm")
    if arm in table.SCAFFOLD_ARMS:
        raise SwebenchRefusal(
            f"unqualified-arm: {arm!r} installs an external tool scaffold, and this lane runs "
            f"no scaffold inside the task's own image", code="unqualified-arm")
    return arm


# -- the attested row ------------------------------------------------------------------------
def _missing(document, path):
    """The value at `path`, or None when it is absent/false/blank (an explicit 0 is a value)."""
    node = document
    for key in path:
        if not isinstance(node, dict):
            return None
        node = node.get(key)
    if node is None or node is False or node == "" or node == []:
        return None
    return node


def require_attested(row):
    """Refuse a row that claims a native SWE-Bench result without the evidence for it.

    Each refusal names the field that is missing, and a resolve is accepted only when the
    official report states it: this is the gate a report writer runs before it writes, so an
    unprovable run leaves no lane-shaped row behind.
    """
    row = row or {}
    if not row.get("instance"):
        raise SwebenchRefusal("not-attested: the row names no instance", code="not-attested")
    for field in ("session_id", "series_volume", "plugin_installed", "hooks_registered",
                  "hooks_fired", "fold_completed", "saved", "exported"):
        if _missing(row, ("native", field)) is None:
            raise SwebenchRefusal(
                f"no-native-evidence: the row's native.{field} is absent or false; a SWE-Bench "
                f"result without the plugin, the volume, the hooks, the fold, the save and the "
                f"export is a host run wearing the lane's name", code="no-native-evidence")
    for field in ("base_commit", "head", "clean"):
        if _missing(row, ("initial_code", field)) is None:
            raise SwebenchRefusal(
                f"no-initial-code: the row's initial_code.{field} is absent; the task's initial "
                f"code was not attested", code="no-initial-code")
    if int((row.get("initial_code") or {}).get("content_moved") or 0) != 0:
        raise SwebenchRefusal(
            "no-initial-code: initial_code.content_moved is not 0, so /testbed was not the "
            "instance's base tree", code="no-initial-code")
    if _missing(row, ("provider", "script_sha256")) is None:
        raise SwebenchRefusal(
            "no-provider: the row does not say which scripted provider answered "
            "(provider.script_sha256)", code="no-provider")
    if _missing(row, ("provider", "answer_key")) is not None:
        raise SwebenchRefusal(
            "no-provider: provider.answer_key must be absent/false on this lane: the answer key "
            "stays on the host", code="no-provider")
    report = row.get("eval_report")
    if row.get("resolved") is True and not (isinstance(report, dict)
                                            and report.get("resolved") is True):
        raise SwebenchRefusal(
            "invented-resolve: the row claims resolved=true but the official report does not "
            "state it; a resolve is never inferred from a patch, a configuration or a habit",
            code="invented-resolve")
    if not isinstance(report, dict) or not report or row.get("graded") is not True:
        raise SwebenchRefusal(
            "no-grade: the row has no official grade (eval_report/graded); this lane reports "
            "only what `get_eval_report` answered", code="no-grade")
    return True


# -- the CLI's own journal -------------------------------------------------------------------
def hooks_fired(vibe_dir, session_id="", types=image_mod.HOOK_TYPES):
    """The hook events the CLI's own session journal records for this run.

    Read from the mount (`<vibe>/logs/session/**/*.jsonl`) while the container is still up:
    this is the CLI's record of firing the plugin's hooks, not the harness's opinion that they
    are registered. When the journal names the session, only that session's files are read.
    """
    root = os.path.join(vibe_dir, "logs", "session")
    files = []
    for base_dir, _dirs, names in os.walk(root):
        files += [os.path.join(base_dir, name) for name in names if name.endswith(".jsonl")]
    if session_id:
        files = [path for path in files if session_id in path] or []
    seen = {}
    for path in sorted(files):
        try:
            with open(path, encoding="utf-8", errors="replace") as stream:
                text = stream.read()
        except OSError:
            continue
        for name in types:
            if name in text and name not in seen:
                seen[name] = path
    return {"events": sorted(seen), "files": sorted(set(seen.values())),
            "all": sorted(types), "root": root,
            "source": "the CLI's own session journal under $VIBE_HOME/logs/session"}


def native_evidence(session, export, install, plugin_config=None):
    """Everything the native half proved, read from files, before the container is removed."""
    pins, state, vibe = session.pins, session.state_dir, session.vibe_dir
    session_id = export.session_id
    row = export_mod.session_row(pins, session.run_dir, session_id, state) or {}
    fired = hooks_fired(vibe, session_id)
    journal = export_mod.require_native_trace(pins, session.run_dir, session_id, state, vibe)
    return {
        "session_id": session_id,
        "plugin_installed": bool(os.path.isfile(os.path.join(install, "plugin.json"))),
        "hooks_registered": list(image_mod.hook_types(os.path.join(
            install, "ai.mistral.vibe", "hooks.toml"))),
        "hooks_fired": all(name in fired["events"] for name in REQUIRED_EVENTS),
        "hook_events": fired,
        "fold_completed": session_id in export_mod.folded(pins, session.run_dir, state),
        "saved": export_mod.used_tokens(row) > 0,
        "exported": bool(session.export_json(session_id)),
        "journal": journal,
        "series_volume": state,
        "vibe_home": vibe,
        "install": install,
        "usage": {"input_tokens": row.get("input_tokens"),
                  "output_tokens": row.get("output_tokens"),
                  "usage_status": row.get("usage_status")},
        "plugin_config": plugin_config if plugin_config is not None else (
            session.read_plugin_config()),
        "source": ("native evidence read from the mount: sessions/<sid>.json, folded.json, "
                   "ledger.jsonl, the CLI's export.json and its unified journal"),
    }


# -- one session -----------------------------------------------------------------------------
class SwebenchSession(session_mod.NativeSession):
    """One task-run: the instance's official image, the mounted homes, the #140 gate.

    Inherits the completion gate, the export, the diagnostics and the plugin install handling
    from `NativeSession`. Three things differ, and each is a step rather than a new lifecycle:

    * `prepare()` builds the derived image (`FROM <official>` + the latest-channel CLI + the plugin) and
      seeds the one plugin install into the Series' `$VIBE_HOME`;
    * `_start_session_container()` runs the official image on the run's own network, with the
      CLI's homes mounted and `/testbed` the image's own checkout (no repo bind mount);
    * `_run_cli()` invokes the latest-channel CLI by absolute interpreter inside the container.

    The container outlives the CLI so the caller can grade the patch in it: `run(keep_open=True)`
    is the shape the runner uses, and removal happens after the official eval, never before.
    """

    def __init__(self, pins, run_dir, repo, instance="", grading=None, arm="code-memory-only",
                 official_image="", keep_open=False, expected_cli_version=None, **kwargs):
        super().__init__(pins, run_dir, repo, **kwargs)
        self.instance = instance
        self.grading = dict(grading or {})
        self.arm = arm
        self.official_image = official_image or (image_for_instance(instance) if instance else "")
        self.keep_open = keep_open
        self.expected_cli_version = expected_cli_version
        self.initial = {}
        self.cli_version = None
        self.image_id = ""
        self.lane_stamp = {}

    # -- what the container is ------------------------------------------------------------
    def pins_derived_from(self):
        """The pinned native image the scripted PROVIDER runs in (a container of its own)."""
        return image_mod.image_tag(self.pins)

    def derived_image(self):
        """Build this official instance's image without cache; preflight refuses version drift."""
        official = require_official_image(self.instance, binary=self.binary)
        tag = vibe_image_for(self.instance, self.pins)
        root = image_mod.checkout_root(self.root)
        context = os.path.join(self.run_dir, "build")
        if os.path.isdir(context):
            export_mod.cleanup(context)
        os.makedirs(context, exist_ok=True)
        for name, source in (("Dockerfile", ("experiments", "docker", "vibe-swebench",
                                             "Dockerfile")),
                             ("provider_server.py", ("experiments", "docker",
                                                     "provider_server.py"))):
            with open(os.path.join(root, *source), "rb") as stream:
                blob = stream.read()
            with open(os.path.join(context, name), "wb") as stream:
                stream.write(blob)
        script, extra = self.pins.plugin_build[0], list(self.pins.plugin_build[1:])
        done = subprocess.run([sys.executable, os.path.join(root, script)] + extra
                              + ["--out", os.path.join(context, "plugin")],
                              capture_output=True, text=True, timeout=600)
        if done.returncode != 0:
            raise SwebenchRefusal(
                f"no-plugin: the plugin build failed: {(done.stderr or done.stdout).strip()[-500:]}",
                code="no-plugin", instance=self.instance)
        image_mod.docker(["build", "--no-cache", "-t", tag,
                          *image_mod.vibe_build_args(self.expected_cli_version),
                          "--platform", _platform(),
                          "--build-arg", f"BASE_IMAGE={official}",
                          "--build-arg", f"UV_IMAGE={UV_IMAGE}",
                          "-f", os.path.join(context, "Dockerfile"), context],
                         binary=self.binary, timeout=3600)
        self.log(f"image {tag} built from {official}")
        return tag

    def cpu_args(self):
        """`--cpus` plus the thread caps, CLAMPED to the CPUs this daemon actually has.

        `swebench._cpu_limit_args()` is reused for the spellings and the cap names, but its
        default (16) is written for a shared 384-core host: on a 4-CPU daemon `docker run`
        refuses outright -- "range of CPUs is from 0.01 to 4.00, as there are only 4 CPUs
        available" (measured) -- which would make this lane unrunnable on a laptop and leave
        no row to refuse with.
        """
        have = _daemon_cpus(self.binary)
        if not have:
            return base._cpu_limit_args()
        wanted = int(os.environ.get("TE_SWEBENCH_MAX_CPUS", "16") or 16)
        saved = os.environ.get("TE_SWEBENCH_MAX_CPUS")
        os.environ["TE_SWEBENCH_MAX_CPUS"] = str(max(1, min(wanted, have)))
        try:
            return base._cpu_limit_args()
        finally:
            if saved is None:
                os.environ.pop("TE_SWEBENCH_MAX_CPUS", None)
            else:
                os.environ["TE_SWEBENCH_MAX_CPUS"] = saved

    def container_env(self):
        """The image's paths, the pinned interpreter for the hooks, and the provider's base URL."""
        env = super().container_env()
        env.update({"TE_PYTHON": CLI_PYTHON, "HOME": CONTAINER_HOME,
                    "VIBE_TEST_DISABLE_KEYRING": "1"})
        return env

    def prepare(self):
        """Everything that must exist before the container: image, install, homes, config."""
        image_mod.require_docker(self.binary)
        self.image = self.image or self.derived_image()
        install = self.plugin_install()
        self.install = install
        image_mod.require_plugin_install(install)
        image_mod.require_hooks(install)
        for path in (self.state_dir, self.vibe_dir, self.exports_dir):
            os.makedirs(path, exist_ok=True)
        session_mod.write_config(self.pins, self.run_dir, root=self.root, vibe=self.vibe_dir)
        self.image_id = _image_id(self.image, self.binary)
        return self.image

    def start_container(self):
        """The run's network, its provider container, and the task container."""
        self._network_up()
        self.provider = provider_mod.Provider(
            self.pins, self.pins_derived_from(), self.run_dir, self.network, script=self.script,
            binary=self.binary, root=self.root, name=f"te-{self.run_id}-provider")
        self.provider.start()
        self.log(f"provider {self.provider.name} answering on {self.pins.api_base}")
        self._start_session_container()
        return self.name

    def _start_session_container(self):
        """`docker run -d` the official image, on the run's network, with the CLI's homes."""
        os.makedirs(self.state_dir, exist_ok=True)
        os.makedirs(self.vibe_dir, exist_ok=True)
        args = ["run", "-d", "--name", self.name, "--network", self.network,
                "--entrypoint", "bash",
                "-v", f"{self.vibe_dir}:{self.pins.vibe_home}",
                "-v", f"{self.state_dir}:{self.pins.state_home}",
                "-v", f"{self.exports_dir}:{self.pins.export}",
                "-w", TESTBED] + self.cpu_args()
        for key, value in self.container_env().items():
            args += ["-e", f"{key}={value}"]
        args += [self.image, "-lc", "sleep infinity"]
        self.docker(args, timeout=int(os.environ.get("TE_DOCKER_START_TIMEOUT", "900")))
        self.docker(["exec", self.name, "mkdir", "-p", CONTAINER_HOME], check=False, timeout=120)
        self.log(f"session container {self.name} up on {self.network} (image {self.image})")

    # -- the run -------------------------------------------------------------------------
    def _before_cli(self):
        """A seam for a caller that has to read the container before the CLI touches it (#144).

        One task on this lane needs nothing here, so the default is a no-op and #143's run is
        byte-for-byte the run it was. The technical sequence overrides it to evaluate the
        Series' Code Memory contracts against the tree this container presents -- read BEFORE
        `vibe -p` runs, so what is measured is the code the agent is given, never a tree a
        previous task's patch or this task's own edits left behind.
        """
        return None

    def execute(self):
        """Prove the prerequisites, attest the initial code, run ONE CLI, gate on the evidence."""
        self._preflight()
        self.initial = self.attest_initial_code()
        self._before_cli()
        session_id = self._run_cli()
        self._gate(session_id)
        self.export = export_mod.Export(self.pins, self.run_dir, session_id, state=self.state_dir,
                                       vibe=self.vibe_dir, cli_version=self.cli_version)
        self.export.plugin_config = self.read_plugin_config()
        export_mod.require_native_trace(self.pins, self.run_dir, session_id, state=self.state_dir,
                                       vibe=self.vibe_dir)
        self.export.write()
        self.log(f"session {session_id} folded, saved and exported")
        return self.export

    def run(self, keep_open=None):
        """prepare + start + execute, and remove unless the caller still needs the container."""
        if keep_open is not None:
            self.keep_open = keep_open
        try:
            self.prepare()
            self.start_container()
            return self.execute()
        finally:
            if not self.keep_open:
                self.finish()

    def _preflight(self):
        """Prove, in the container, the things this lane cannot assume (design D5)."""
        super()._preflight()
        self.docker(["exec", self.name, "test", "-d", TESTBED], timeout=120)
        cli = self.docker(["exec", self.name, CLI_PYTHON, CLI, "--version"], check=False,
                          timeout=300)
        if cli.returncode != 0:
            raise SwebenchRefusal(
                f"no-plugin: the latest-channel CLI cannot run in {self.image} "
                f"({(cli.stderr or cli.stdout or '').strip()[-400:]})", code="no-plugin",
                instance=self.instance)
        try:
            self.cli_version = session_mod.stable_cli_version((cli.stdout or "").strip())
            actual_core = session_mod.stable_cli_core(self.cli_version)
            expected_core = (session_mod.stable_cli_core(self.expected_cli_version)
                             if self.expected_cli_version else None)
        except NativeRefusal as error:
            raise SwebenchRefusal(str(error), code=error.code, instance=self.instance) from error
        if expected_core and actual_core != expected_core:
            raise SwebenchRefusal(
                f"cli-version-drift: the earlier task used {self.expected_cli_version}, but "
                f"{self.image} provides {self.cli_version}; one benchmark run cannot mix CLI "
                f"versions. Start a fresh run after re-attesting the new release",
                code="cli-version-drift", instance=self.instance)
        self.lane_stamp = self.read_lane_stamp()
        probe = "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
        usable = self.docker(["exec", self.name, CLI_PYTHON, "-c", probe], check=False,
                             timeout=120)
        if usable.returncode != 0:
            raise SwebenchRefusal(
                f"no-plugin: {CLI_PYTHON} is older than 3.10, which the plugin requires",
                code="no-plugin", instance=self.instance)
        return True

    def read_lane_stamp(self):
        """`/etc/te-lane.json`: what the derived image says it installed, read in the container."""
        done = self.docker(["exec", self.name, "cat", "/etc/te-lane.json"], check=False,
                           timeout=120)
        try:
            document = json.loads(done.stdout)
        except ValueError:
            return {"error": (done.stderr or done.stdout or "no stamp").strip()[-400:]}
        return document if isinstance(document, dict) else {"error": str(document)[:400]}

    def attest_initial_code(self):
        """`/testbed` is the instance's own tree -- measured inside, before the CLI runs."""
        base_commit = str(self.grading.get("base_commit") or "")
        head = self.docker(["exec", "-w", TESTBED, self.name, "git", "rev-parse", "HEAD"],
                           check=False, timeout=120)
        head_sha = (head.stdout or "").strip()
        if not head_sha:
            raise SwebenchRefusal(
                f"not-at-base: {TESTBED} has no git HEAD in {self.image} "
                f"({(head.stderr or '').strip()[-300:]})", code="not-at-base",
                instance=self.instance)
        ancestor = self.docker(["exec", "-w", TESTBED, self.name, "git", "merge-base",
                                "--is-ancestor", base_commit, "HEAD"], check=False, timeout=120)
        diff = self.docker(["exec", "-w", TESTBED, self.name, "git", "diff", "--numstat",
                            base_commit, "HEAD"], check=False, timeout=300)
        status = self.docker(["exec", "-w", TESTBED, self.name, "git", "status", "--porcelain"],
                             check=False, timeout=120)
        dirty = tuple(line for line in (status.stdout or "").splitlines() if line.strip())
        numstat = _numstat(diff.stdout)
        refused = initial_code_refusal(instance=self.instance, base_commit=base_commit,
                                       head=head_sha, ancestor=(ancestor.returncode == 0),
                                       numstat=numstat, dirty=dirty)
        if refused is not None:
            raise refused
        self.initial = initial_code(instance=self.instance, base_commit=base_commit,
                                    head=head_sha, ancestor=True, numstat=numstat, dirty=dirty,
                                    image=self.image)
        self.log(f"{self.instance}: {TESTBED} attested at {head_sha[:12]} (base_commit "
                 f"{base_commit[:12]}, {self.initial['files_in_diff']} file(s) with no content "
                 f"moved)")
        return self.initial

    def _run_cli(self):
        """ONE `vibe -p` through `docker exec` -- the only way this lane reaches the CLI.

        The prompt is the task's own problem statement, and the output directory is the mounted
        `/export`, so the CLI's `export.json` and its copy of the session journal are on the
        host before the container goes.
        """
        before = {sid for sid, _ in export_mod.session_ids(self.pins, self.run_dir,
                                                          self.state_dir)}
        command = ["exec", "-w", TESTBED]
        for key, value in self.container_env().items():
            command += ["-e", f"{key}={value}"]
        command += [self.name, CLI_PYTHON, CLI, "-p", self.prompt, "--trust", "--auto-approve",
                    "--output-dir", f"{self.pins.export}/{session_mod.EXPORT_DIR}"]
        started = time.time()
        done = self._invoke_cli(command)
        self.log(f"the CLI exited {done.returncode} after {time.time() - started:.1f}s")
        if done.returncode != 0:
            self._diagnostics({"cli_exit": done.returncode,
                               "cli_stderr": (done.stderr or "")[-4000:],
                               "cli_stdout": (done.stdout or "")[-4000:]})
            raise SwebenchRefusal(
                f"cli-failed: the CLI exited {done.returncode}: "
                f"{((done.stderr or done.stdout) or '').strip()[-1200:]}", code="cli-failed",
                instance=self.instance)
        new = [sid for sid, _ in export_mod.session_ids(self.pins, self.run_dir, self.state_dir)
               if sid not in before]
        if not new:
            self._diagnostics({"cli_exit": done.returncode})
            raise SwebenchRefusal(
                f"no-native-trace: the CLI wrote no session record for {self.instance}",
                code="no-native-trace", instance=self.instance)
        if len(new) > 1:
            raise SwebenchRefusal(
                f"many-sessions: one task-run wrote {len(new)} session records "
                f"({', '.join(new)}); this lane is one conversation per task and does not retry "
                f"to obtain one", code="many-sessions", instance=self.instance)
        return new[0]

    def read_plugin_config(self):
        """The plugin's effective settings, read back with the interpreter its hooks use."""
        command = ["exec", "-w", TESTBED]
        for key, value in self.container_env().items():
            command += ["-e", f"{key}={value}"]
        command += [self.name, CLI_PYTHON,
                    os.path.join(self.pins.plugin_dir, "scripts", "te_bootstrap.py"),
                    "cli", "config", "show"]
        done = self.docker(command, check=False, timeout=300)
        try:
            document = json.loads(done.stdout)
        except ValueError:
            return {"error": (done.stderr or done.stdout or "").strip()[-800:]}
        return document if isinstance(document, dict) else {"error": str(document)[:800]}


# -- the runner ------------------------------------------------------------------------------
class VibeSwebenchRunner(base.ClaudeSwebenchRunner):
    """AgentRunner: the real Vibe CLI plus the native plugin, in the instance's official image.

    Shares the SWE-Bench lifecycle with the Claude/Copilot/Codex runners -- `_reap_exited`,
    `_activate_project_env`, `_graded_diff`, `_grade`, `_stop` are inherited unchanged -- and
    differs in four places: construction (no paid credential and no Anthropic endpoint), the
    container (`_start`: the official image, the run's own network, the CLI's homes mounted),
    the agent invocation (`SwebenchSession`: one `vibe -p`, then the completion gate), and the
    accounting (the scripted provider's usage, never a vendor price).

    It refuses, by name, rather than degrading: no grader, no grading row, no official image,
    no plugin install, no hooks, no state volume, no native trace, an unqualified arm, a
    harness injection, a lowered cadence, or an open network.
    """

    # Vibe reads project instructions from AGENTS.md. No scaffold is installable on this lane;
    # the profile exists so the inherited helpers have one place to spell the agent's home.
    scaffold_profile = base.scaffolds_pkg.AgentProfile(
        kind="vibe", home=CONTAINER_HOME, instructions_file="AGENTS.md", nav_tools=(),
        mcp_args=lambda cfg: [], patch_excludes=())

    def __init__(self, agent=NATIVE_AGENT, model=None, grading_path=None, scaffold=None):
        self.agent = agent
        if scaffold or os.environ.get("TE_SCAFFOLD"):
            raise SwebenchRefusal(
                f"unqualified-arm: a scaffold ({scaffold or os.environ.get('TE_SCAFFOLD')!r}) "
                f"cannot be installed in the task's own image on this lane",
                code="unqualified-arm")
        if os.environ.get("TE_OPTIMIZER_MODEL"):
            raise SwebenchRefusal(
                "no-optimizer: TE_OPTIMIZER_MODEL is not honoured here; this lane makes no "
                "harness-side model call, the plugin's own side call is what the scripted "
                "provider answers", code="no-optimizer")
        require_qualified_lane(os.environ)
        self.pins = load_pins()
        self.grading_source = require_grader()
        self.grading_path = grading_path
        # The official grader object, built through the routine the other lanes use; it reads
        # the table and imports make_test_spec/get_eval_report, so a missing table or an
        # unusable checkout refuses before task 0.
        try:
            self.grader = base._Grader(grading_path)
        except (OSError, ValueError, RuntimeError) as e:
            raise SwebenchRefusal(f"no-grading-table: {grading_path or 'the default table'} is "
                                  f"unusable ({type(e).__name__}: {e})",
                                  code="no-grading-table")
        # The CLI's own config pins `active_model = "fake"` (the kit's `write_vibe_config`):
        # record what the CLI was told rather than a priced vendor id it never called.
        self.model = model or "fake"
        self.optimizer_model = ""
        self.optimizer_transport = "scripted"
        self.effort = "default"
        self.scaffold_name = None
        self.scaffold = None
        self.agent_bin = CLI
        self.protected_tools = frozenset()
        self.routing_base = self.pins.api_base
        self.cli_version = None
        self.task_timeout = int(os.environ.get("TE_TASK_TIMEOUT", "1800"))
        self.eval_timeout = int(os.environ.get("TE_EVAL_TIMEOUT", "1800"))
        self.keep = os.environ.get("TE_KEEP_CONTAINERS") == "1"
        self.deadline = _deadline()
        self.image = ""
        self.install = ""

    # -- what the base class would otherwise reach for a host ---------------------------
    def optimizer_call(self, prompt, model="agent"):
        raise SwebenchRefusal(
            "no-optimizer: this lane makes no harness-side model call; the native plugin owns "
            "the proposer and the scripted provider answers it", code="no-optimizer")

    def _segment(self, *args, **kwargs):
        raise SwebenchRefusal(
            "one-conversation: this lane runs one `vibe -p` per task through `SwebenchSession`; "
            "the streamed segment/re-spiral path is not used and must not be",
            code="one-conversation")

    def _install_net_guard(self, name):
        """No hook-based net guard here: the container has no route off the run's network."""
        return False

    def _install_answer_key_hosts(self, name):
        return False

    # -- the container -------------------------------------------------------------------
    def _start(self, session):
        """Bring the task container up the way swebench does: rm, reap, run, activate the env."""
        base._run(["docker", "rm", "-f", session.name])
        self._reap_exited(session.name)
        session.prepare()
        session.start_container()
        base._run(["docker", "exec", session.name, "mkdir", "-p", CONTAINER_HOME], timeout=120)
        self._activate_project_env(session.name)
        return session.name

    # -- the task ------------------------------------------------------------------------
    def run_task(self, task, *, arm, injected, exclude_tools, run_dir_path, **run_kwargs):
        """One official SWE-Bench task, run natively, graded by the official grader.

        The row is the lane's attestation: what the container was, what the plugin proved, what
        the model patch was, and what `get_eval_report` said about it. Nothing here invents a
        resolve; a run that could not be graded says so in `api_error_status`.
        """
        instance_id = task["instance_id"]
        os.makedirs(run_dir_path, exist_ok=True)
        require_qualified_arm(arm)
        require_single_learner(injected)
        if run_kwargs.get("code_memory_after_tool") is not None:
            require_single_learner(str(run_kwargs.get("code_memory_after_tool")))
        started = time.time()
        row = {"instance": instance_id, "repo": task.get("repo", ""), "model": self.model,
               "agent": self.agent, "arm": arm, "lane": LANE, "ticket": TICKET,
               "graded": False, "resolved": False, "attested": False}
        session = None
        try:
            series = self._launch_series(task, arm, run_dir_path)
            session = self._session(series, instance_id, run_dir_path)
            self._write_run_config(run_dir_path, task, arm, series, session)
            self._start(session)
            export = session.execute()
            patch, report, graded, resolved = self._grade_patch(session, instance_id, run_dir_path)
            row.update({
                "graded": graded, "resolved": bool(resolved) if graded else False,
                "eval_report": report, "patch_bytes": len(patch),
                "native": native_evidence(session, export, session.install),
                "initial_code": session.initial,
                "provider": dict(self._provider_row(session), requests=len(export.requests())),
                "cli_version": session.cli_version,
                "lane_stamp": session.lane_stamp,
                "images": {"official": image_for_instance(instance_id),
                           "derived": session.image, "derived_id": session.image_id},
                "plugin_config": export.plugin_config,
                "series": {"run_id": series.run_id, "root": series.root,
                           "state_dir": series.state_dir, "vibe_dir": series.vibe_dir,
                           "identity_fingerprint": series.document.get("identity_fingerprint")},
                "wall_s": round(time.time() - started, 1)})
            if graded:
                row["attested"] = bool(require_attested(row))
        except NativeRefusal as error:
            row.update({"is_error": True, "api_error_status": error.code,
                        "eval_report": {"refusal": error.as_dict()},
                        "wall_s": round(time.time() - started, 1)})
        finally:
            if session is not None:
                if self.cli_version is None:
                    self.cli_version = session.cli_version
                session.finish()
        return row, run_dir_path

    def _grade_patch(self, session, instance_id, run_dir_path):
        """The agent's diff and the official grade of it -- inside the still-live container."""
        try:
            patch = self._graded_diff(session.name)
            with open(os.path.join(run_dir_path, "model_patch.diff"), "w",
                      encoding="utf-8") as stream:
                stream.write(patch)
            resolved, report = self._grade(session.name, instance_id, patch, run_dir_path)
        except Exception as e:                                # noqa: BLE001 - flagged, not fatal
            report = {"grading_error": f"{type(e).__name__}: {e}"[:400]}
            base._log(f"{instance_id}: grading did not run ({report['grading_error']}) "
                      f"-> unresolved, flagged")
            return "", report, False, False
        graded = bool(report) and not any(key in report for key in NOT_GRADED)
        return patch, report, graded, (resolved if graded else False)

    def _provider_row(self, session):
        """Which scripted provider answered, and the fact that it holds no answer key."""
        script = require_provider_script(script_path(session.script,
                                                    image_mod.checkout_root()))
        digest = provider_script_digest(script)
        return {"kind": "scripted", "network": session.network, "api_base": self.pins.api_base,
                "script_sha256": digest["sha256"], "script_bytes": digest["bytes"],
                "answer_key": False, "paid_measurement": False,
                "usage_source": "the provider's requests.jsonl and the CLI's own export.json"}

    # -- the Series this task runs in ----------------------------------------------------
    def _launch_series(self, task, arm, run_dir_path):
        """One task, one Series: its own identity, state home and Vibe home (design D3)."""
        from .arms import native_config
        from .series import PRODUCT_DEFAULT, Series

        repo = str(task.get("repo") or self._grading_row(task["instance_id"]).get("repo") or "")
        remote = f"https://github.com/{repo}.git" if repo else ""
        settings = native_config(arm)
        cadence = settings.pop("microskills_propose_every", None)
        return Series.launch(
            os.path.join(run_dir_path, "native"), workload=task["instance_id"], agent=self.agent,
            model=self.model, arm=arm, seed=0, repo_remote=remote, pins=self.pins,
            propose_every=(PRODUCT_DEFAULT if cadence is None else cadence), config=settings)

    def _grading_row(self, instance_id):
        return grading_row(instance_id, path=self.grading_path)

    def _session(self, series, instance_id, run_dir_path, name=""):
        """The session of this Series: a `SwebenchSession` with the series' own homes."""
        from .arms import native_env

        label = series.label()
        problem = self._problem(instance_id)
        return SwebenchSession(
            self.pins, series.session_dir(label), series.repo_dir, instance=instance_id,
            grading=self._grading_row(instance_id), arm=series.identity.arm,
            binary=os.environ.get(session_mod.DOCKER_BIN_ENV) or "docker",
            image=getattr(series, "image", None), install=getattr(series, "install", None),
            expected_cli_version=self.cli_version,
            deadline=self.deadline, log=base._log, state_dir=series.state_dir,
            vibe_dir=series.vibe_dir,
            env=dict(native_env(series.identity.arm), TOKENECONOMIZER_REPO=series.repo_remote),
            slug=series.docker_slug(label),
            prompt=base.build_prompt({"problem_statement": problem}, injected=""),
            script=require_provider_script(script_path(None, image_mod.checkout_root())))

    def _problem(self, instance_id):
        """The instance's problem statement, from the driver's task list (never invented)."""
        tasks_file = os.environ.get("TOKENECONOMIZER_SWEBENCH_TASKS") or ""
        if tasks_file:
            try:
                with open(tasks_file, encoding="utf-8") as stream:
                    for task in json.load(stream):
                        if task.get("instance_id") == instance_id:
                            return str(task.get("problem_statement") or "")
            except (OSError, ValueError):
                pass
        raise SwebenchRefusal(
            f"no-problem: {instance_id}'s problem statement is not available; set "
            f"TOKENECONOMIZER_SWEBENCH_TASKS to the driver's task list "
            f"(scripts/export_swebench_tasks.py writes it)", code="no-problem",
            instance=instance_id)

    # -- what this run was ---------------------------------------------------------------
    def _write_run_config(self, run_dir_path, task, arm, series, session):
        """Everything that shapes this run, written before the container starts."""
        instance_id = task["instance_id"]
        script = require_provider_script(script_path(None, image_mod.checkout_root()))
        config = {
            "ticket": TICKET, "lane": LANE, "instance_id": instance_id, "arm": arm,
            "agent": self.agent, "model": self.model,
            "cli": cli_config(self.pins),
            "images": {"official": image_for_instance(instance_id),
                       "derived": vibe_image_for(instance_id, self.pins)},
            "pins": self.pins.as_dict(), "pins_fingerprint": self.pins.fingerprint(),
            "mounts": list(MOUNTS), "answer_key": dict(ANSWER_KEY),
            "grading": {"source": self.grading_source,
                        "table": grading_path(self.grading_path),
                        "row": dict(self._grading_row(instance_id))},
            "provider": {"kind": "scripted", "script": provider_script_digest(script),
                         "paid_measurement": False},
            "series": {"run_id": series.run_id, "root": series.root,
                       "state_dir": series.state_dir, "vibe_dir": series.vibe_dir,
                       "repo_remote": series.repo_remote},
            "routing": {"base_url": self.pins.api_base, "optimizer_model": None,
                        "optimizer_transport": self.optimizer_transport},
            "timeouts": {"task_s": self.task_timeout, "eval_s": self.eval_timeout,
                         "gate_s": self.deadline},
            "session": {"name": session.name, "network": session.network,
                        "container_run": ["docker", "run", "-d", "--entrypoint", "bash",
                                          "-w", TESTBED, "<official-derived image>",
                                          "-lc", "sleep infinity"]},
        }
        with open(os.path.join(run_dir_path, "run_config.json"), "w", encoding="utf-8") as stream:
            json.dump(config, stream, indent=2, default=str)
        return config


def _image_id(tag, binary="docker"):
    """The digest of the derived image: which bytes ran, not which tag was asked for."""
    done = image_mod.docker(["image", "inspect", tag, "--format", "{{.Id}}"], binary=binary,
                            check=False, timeout=120)
    return (done.stdout or "").strip()


_CPUS = {}


def _daemon_cpus(binary="docker"):
    """How many CPUs the daemon has, or 0 when it will not say."""
    if binary not in _CPUS:
        done = image_mod.docker(["info", "--format", "{{.NCPU}}"], binary=binary, check=False,
                                timeout=120)
        try:
            _CPUS[binary] = int((done.stdout or "").strip())
        except ValueError:
            _CPUS[binary] = 0
    return _CPUS[binary]


def _platform():
    """The platform the official images are published for (`linux/amd64`), or the caller's.

    `docker build` resolves the base image for the HOST platform by default, and the official
    images have no arm64 manifest: without this the build fails with "no match for platform in
    manifest" on an arm64 host. Running them there is emulation, which the report states.
    """
    return os.environ.get(PLATFORM_ENV) or "linux/amd64"


def _deadline():
    raw = (os.environ.get(DEADLINE_ENV) or "").strip()
    if not raw:
        return session_mod.deadline_from_env()
    try:
        value = float(raw)
    except ValueError:
        raise SwebenchRefusal(f"{DEADLINE_ENV}={raw!r} is not a number of seconds",
                              code="bad-deadline")
    if value <= 0:
        raise SwebenchRefusal(f"{DEADLINE_ENV}={value} must be positive", code="bad-deadline")
    return value
