"""A SWE-Bench-CL technical sequence: one Series, many official tasks (#144).

#143 runs ONE task of ONE SWE-Bench instance in its official image. This module runs an
attested ORDER of them as one Series, which is what makes it continual rather than repeated:

    one Series          `Series` (#141): one identity, one `state/`, one `vibe/`, one stock
    many tasks          every task its own container, its own `vibe -p`, its own official grade
    each task's code    the instance's OWN official image: `/testbed` is the image's checkout at
                        that instance's `base_commit`, never a tree a previous task's patch left
                        behind and never a copy the harness carries between containers
    per-task export     the CLI's export and the plugin's fold/save are archived before the
                        container is removed, and each task gets its own row

What is new here is the *sequence* and the curriculum it runs. Everything a task needs is
reused: `swebench.SwebenchSession` (the container shape, the completion gate, the export, the
initial-code attestation), `swebench.VibeSwebenchRunner` (the official grader: the eval script
in the container and `get_eval_report` on the host), `Series` (identity, resume, refusal),
`arms.native_config` (the arm's own native settings, from its `EconomizerConfig`), and
`docker_native.export` / `image` for the evidence and the install.

The curriculum is a PINNED file (`experiments/workloads/swebench_cl_requests.json`): an
attested order of real instances, each with its `base_commit`, its official image tag, a digest
of its grader row and the digest of the module the sequence reads. A task whose image, base
commit, grader row or covered file does not match the pin is refused by name, so a drifted
workload cannot be run under this Series' identity.

**Contracts are verified on the code the agent is presented.** Before the CLI runs, the
sequence runs `experiments/docker/scripts/native_contract_probe.py` inside the task container:
it loads the Series' own Code Memory stock and asks the PRODUCT's rule
(`code_memory.stage.CodeMemory.contract_valid`, the predicate the delivery seam walks, and
`CodeMemory.selection`, the seam itself) what would be delivered if a tool call named the
covered file. The verdict is the product's, on this task's tree; the probe prints the file
digests beside it as evidence, and the sequence never rewrites the rule, never compares digests
to decide, and never evaluates a contract against a mirror or a copy. A covered file that moved
with the task's revision therefore reads `masked` -- no card, no transition, no erase -- and a
task whose bytes return to the observed version reads `available` again
(`CodeMemoryFact.observe`: "the restored code brings it back"). The pinned order is chosen to
contain both, which `Curriculum.require_roles()` proves offline.

**Refusals, by name** (design D5 and the ticket's list): no grading table (`no-grading-table`),
no grader row (`no-grading-row`), a row that moved away from the pin (`grader-drift`), no
official image (`no-official-image`), a multi-conversation lane
(`multi-conversation-lane`), a lane that would run more than one conversation for a task
(`one-conversation`), a merged or missing conversation (`one-conversation`), a missing native
trace (`no-native-trace`, from #143), and a run whose evidence does not support its counts
(`no-trace`). Nothing falls back to the host and nothing invents a per-task session.

**What the numbers mean.** Tasks, finished conversations, proposer cycles, admissions and
deliveries are counted from different records and reported separately, never summed:
`folded.json` for conversations, the provider's `requests.jsonl` (cross-checked with the ledger
rows that charged a call) for cycles, the plugin's Code Memory stock for admissions, and the
provider's own requests for deliveries. The native scheduler counts FOLDED SESSIONS, not tasks:
at the benchmark cadence of five the product's rule (`microskills.distiller.update`:
`now - last_propose >= PROPOSE_EVERY`, `last_propose` starting at -1) puts the first call on the
FOURTH finished conversation and then one every five. A sequence of eight tasks therefore
yields ONE cycle -- which is what this ticket's technical sequence measures. It does not
promise that any Code Memory is useful, and one admitted card is one card.

**This is not the #136 value workload and not a budget authorization.** The curriculum is a
technical sequence of one repository's Verified instances, chosen because their official images
exist and their official grader rows are pinned; the value workload (task order, repository
mix, seeds and arm) stays to be qualified, and no paid model call happens here -- the scripted
provider answers every request, so the run costs nothing and measures nothing about a vendor
model's ability.
"""
import hashlib
import json
import os
import sys
import time

from te_harness import swebench as base

from . import arms as arms_mod
from . import export as export_mod
from . import image as image_mod
from . import session as session_mod
from . import swebench as lane
from .pins import NativeRefusal, load_pins
from .series import PRODUCT_DEFAULT, Series, benchmark_cadence

__all__ = [
    "TICKET", "LANE", "SCHEMA", "CURRICULUM_ENV", "SCRIPT_ENV", "PROBE_ENV", "TASKS_ENV",
    "DEFAULT_CURRICULUM", "QUALIFIED_LANE", "Curriculum", "CurriculumRefusal", "Sequence",
    "SequenceRefusal", "SequenceTask", "load_curriculum", "require_lane", "row_digest",
    "curriculum_path", "script_path", "probe_path", "path_with_cli", "CLI_BIN_DIR",
    "counts", "render", "main",
]

TICKET = 144
LANE = "swebench-cl-native"
SCHEMA = 1

# Where the pinned curriculum, the scripted provider and the contract probe live.
CURRICULUM_ENV = "TE_SWEBENCH_CL_CURRICULUM"
SCRIPT_ENV = "TE_SWEBENCH_CL_SCRIPT"
PROBE_ENV = "TE_SWEBENCH_CL_PROBE"
TASKS_ENV = "TOKENECONOMIZER_SWEBENCH_TASKS"

# The fields the official grader builds its eval script from (#143), re-stated here only to
# name the ones the pin covers.
GRADING_FIELDS = lane.GRADING_FIELDS

# The lane this sequence runs, as a value a caller can compare and a refusal can name. The
# ticket's qualification: one conversation per task, one conversation for the lane, no retry,
# no segment, nothing merged. Anything else is refused before task 0.
QUALIFIED_LANE = {"name": "one-conversation-per-task", "conversations_per_task": 1,
                  "conversations": 1, "segments": False, "retries": 0, "stream": False}
MULTI_CONVERSATION_FIELDS = ("segments", "stream", "spiral", "retries", "retry_conversations")
ROLE_FIELDS = ("first", "unchanged", "admit", "changed", "restored")


def _checkout():
    return image_mod.checkout_root()


def curriculum_path(path=None):
    """The pinned curriculum file: the caller's, the environment's, or the shipped one."""
    named = path or os.environ.get(CURRICULUM_ENV) or ""
    if named:
        return os.path.abspath(named)
    return os.path.join(_checkout(), "experiments", "workloads", "swebench_cl_requests.json")


def script_path(script=None):
    """The scripted provider's module: the caller's, the environment's, or the shipped one."""
    named = script or os.environ.get(SCRIPT_ENV) or ""
    if named:
        return os.path.abspath(named)
    return os.path.join(_checkout(), "experiments", "docker", "scripts", "native_sequence.py")


# The directory the latest-channel CLI lives in inside the derived image (`/opt/te/bin/vibe`). The
# plugin's own proposer call starts the host's CLI BY NAME (`sidecall.vibe_call` ->
# `program("vibe")`), so that directory has to be on the task container's PATH -- appended,
# never prepended: the official images put the repository's interpreters first, and the
# instance's own tests (and the official eval script) must keep running under them.
CLI_BIN_DIR = os.path.dirname(lane.CLI)
IMAGE_PATH = "PATH"
_DEFAULT_PATH = "/opt/miniconda3/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
_IMAGE_PATH_CACHE = {}


def path_with_cli(base, cli_dir=CLI_BIN_DIR):
    """`base` with the latest-channel CLI's directory appended, once: never prepended, never a guess."""
    parts = [part for part in str(base or "").split(":") if part]
    if cli_dir in parts:
        return ":".join(parts)
    return ":".join(parts + ([cli_dir] if cli_dir else []))


def _image_path(tag, binary="docker"):
    """The PATH the image config declares, or the official images' when it declares none."""
    key = (str(tag), str(binary))
    if key in _IMAGE_PATH_CACHE:
        return _IMAGE_PATH_CACHE[key]
    done = image_mod.docker(["image", "inspect", tag, "--format",
                             "{{range .Config.Env}}{{println .}}{{end}}"],
                            binary=binary, check=False, timeout=120)
    found = ""
    for line in (done.stdout or "").splitlines():
        if line.startswith(IMAGE_PATH + "="):
            found = line.split("=", 1)[1].strip()
            break
    _IMAGE_PATH_CACHE[key] = found or _DEFAULT_PATH
    return _IMAGE_PATH_CACHE[key]


def probe_path(probe=None):
    """The contract probe's module: the caller's, the environment's, or the shipped one."""
    named = probe or os.environ.get(PROBE_ENV) or ""
    if named:
        return os.path.abspath(named)
    return os.path.join(_checkout(), "experiments", "docker", "scripts",
                        "native_contract_probe.py")


# -- refusals ---------------------------------------------------------------------------------
class CurriculumRefusal(NativeRefusal):
    """The pinned curriculum cannot be run as asked. `field` and `instance` name what moved."""

    code = "curriculum"

    def __init__(self, message, code=None, field="", instance=""):
        super().__init__(message, code=code)
        self.field = field
        self.instance = instance

    def as_dict(self):
        return dict(super().as_dict(), field=self.field, instance=self.instance)


class SequenceRefusal(NativeRefusal):
    """The sequence cannot run as asked. `task` names the task when it can."""

    code = "sequence"

    def __init__(self, message, code=None, task=""):
        super().__init__(message, code=code)
        self.task = task

    def as_dict(self):
        return dict(super().as_dict(), task=self.task)


# -- what a row has to keep --------------------------------------------------------------------
def _canonical(document):
    return json.dumps(document, sort_keys=True, separators=(",", ":"), default=str)


def _digest(document):
    return hashlib.sha256(_canonical(document).encode("utf-8")).hexdigest()


def _list_field(value):
    """A grading field as the list of test ids it is, whether the table stores a JSON string."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return [value]
    return sorted(str(item) for item in (value or ()))


def row_digest(row):
    """The digest of the fields the official grader reads, so a moved row is refused.

    Only what `make_test_spec`/`get_eval_report` consume: the repository, the base commit, the
    test patch and the two test lists. The gold patch is not part of it -- this lane never
    reads it -- and the test NAMES are not stored in the pins, only their digest and counts, so
    the answer key stays on the host exactly as #143 requires.
    """
    row = dict(row or {})
    out = {"repo": str(row.get("repo") or ""), "base_commit": str(row.get("base_commit") or ""),
           "test_patch": str(row.get("test_patch") or "")}
    for field in ("FAIL_TO_PASS", "PASS_TO_PASS"):
        out[field] = _list_field(row.get(field))
    return _digest(out)


def _row_pin(row):
    """What the pin keeps about one grader row: its digest, its counts and its size."""
    return {"row_sha256": row_digest(row),
            "fail_to_pass": len(_list_field(row.get("FAIL_TO_PASS"))),
            "pass_to_pass": len(_list_field(row.get("PASS_TO_PASS"))),
            "test_patch_bytes": len(str(row.get("test_patch") or "").encode("utf-8"))}


# -- the lane ------------------------------------------------------------------------------------
def require_lane(config=None):
    """The lane a qualified sequence runs, or the refusal naming what it would do instead.

    The native scheduler counts folds, and this ticket qualifies the lane that already has one
    conversation per task (`experiments/README.md`, ADR-0006). A lane that declares more than
    one conversation for a task, a streamed/segmented re-spiral, or retries, is refused rather
    than trimmed: suppressing a conversation would change the agent's lifecycle to make a
    cadence line up, which the ticket forbids.
    """
    config = dict(QUALIFIED_LANE if config is None else config)
    per_task = int(config.get("conversations_per_task", 1) or 0)
    if per_task != 1:
        raise SequenceRefusal(
            f"multi-conversation-lane: this lane declares {per_task} conversation(s) per task "
            f"({config.get('name') or 'unnamed'}); the sequence is qualified for one, and it "
            f"will not merge, trim or suppress one to obtain the other", code="multi-conversation-lane")
    total = int(config.get("conversations", 0) or 0)
    if total > 1:
        raise SequenceRefusal(
            f"multi-conversation-lane: this lane declares {total} conversations "
            f"({config.get('name') or 'unnamed'}); a task is one conversation on this lane",
            code="multi-conversation-lane")
    for field in MULTI_CONVERSATION_FIELDS:
        value = config.get(field)
        if isinstance(value, bool):
            if value:
                raise SequenceRefusal(
                    f"one-conversation: this lane sets {field}={value!r}, so a task could run "
                    f"more than one conversation; this sequence runs one `vibe -p` per task",
                    code="one-conversation")
        elif int(value or 0) > 0:
            raise SequenceRefusal(
                f"one-conversation: this lane sets {field}={value!r}, so a task could run more "
                f"than one conversation; this sequence runs one `vibe -p` per task",
                code="one-conversation")
    return True


# -- the curriculum ----------------------------------------------------------------------------
class Curriculum:
    """The pinned order of real instances one Series runs, and what a run must find unchanged.

    A curriculum states, for every task: which instance, at which `base_commit`, in which
    official image, with which grader row (by digest and counts) and which digest of the module
    the sequence reads there. It also states, per task, the role the covered file plays in the
    order -- `admit` where the proposer's first call lands, `changed` where the bytes moved,
    `restored` where they came back -- so the mask/restore the ticket asks to exercise is a
    property of the pin a reader can check without a daemon.
    """

    def __init__(self, document, path=""):
        self.document = document
        self.path = path

    # -- construction ---------------------------------------------------------------------
    @classmethod
    def load(cls, path=None):
        target = curriculum_path(path)
        try:
            with open(target, encoding="utf-8") as stream:
                document = json.load(stream)
        except OSError as e:
            raise CurriculumRefusal(
                f"no-curriculum: {target} cannot be read ({e}); the sequence runs an attested "
                f"order and never invents one", code="no-curriculum")
        except ValueError as e:
            raise CurriculumRefusal(f"bad-curriculum: {target} is not valid JSON ({e})",
                                    code="bad-curriculum")
        curriculum = cls(document, path=target)
        curriculum.require_pinned()
        return curriculum

    def require_pinned(self):
        """Every field a run needs, or the refusal naming the first one missing."""
        document = self.document if isinstance(self.document, dict) else {}
        for field in ("schema", "id", "repo", "attested", "covered", "tasks"):
            if not document.get(field):
                raise CurriculumRefusal(
                    f"bad-curriculum: {self.path or 'the curriculum'} has no {field!r}; a "
                    f"curriculum this lane runs is pinned, attested and complete",
                    code="bad-curriculum", field=field)
        covered = document.get("covered") or {}
        if not isinstance(covered, dict) or not covered.get("path"):
            raise CurriculumRefusal(
                f"bad-curriculum: covered must name the module the sequence reads",
                code="bad-curriculum", field="covered")
        grader = (document.get("attested") or {}).get("grader") or {}
        if not grader.get("functions") or not grader.get("fields"):
            raise CurriculumRefusal(
                f"no-grader-pin: {(self.path or 'the curriculum')} does not pin the official "
                f"grader (its functions and the fields its eval script reads); a sequence "
                f"graded by anything else is not this lane", code="no-grader-pin")
        tasks = document.get("tasks")
        if not isinstance(tasks, list):
            raise CurriculumRefusal("bad-curriculum: tasks must be a list", code="bad-curriculum",
                                    field="tasks")
        orders, instances = [], {}
        for index, task in enumerate(tasks, start=1):
            label = f"task {index}"
            for field in ("order", "instance_id", "base_commit", "image", "grader", "covered"):
                if not task.get(field):
                    raise CurriculumRefusal(
                        f"bad-curriculum: {label} has no {field!r}", code="bad-curriculum",
                        field=field, instance=str(task.get("instance_id") or ""))
            if int(task["order"]) != index:
                raise CurriculumRefusal(
                    f"bad-order: task {index} is pinned as order {task['order']}; the order IS "
                    f"the sequence", code="bad-order", field="order",
                    instance=str(task["instance_id"]))
            if task["instance_id"] in instances:
                raise CurriculumRefusal(
                    f"duplicate-task: {task['instance_id']} is pinned twice (orders "
                    f"{instances[task['instance_id']]} and {index})", code="duplicate-task",
                    field="instance_id", instance=str(task["instance_id"]))
            instances[task["instance_id"]] = index
            if len(str(task["base_commit"])) != 40:
                raise CurriculumRefusal(
                    f"bad-curriculum: {task['instance_id']}'s base_commit is not a commit id "
                    f"({task['base_commit']!r})", code="bad-curriculum", field="base_commit",
                    instance=str(task["instance_id"]))
            expected_image = lane.image_for_instance(task["instance_id"])
            if str(task["image"]) != expected_image:
                raise CurriculumRefusal(
                    f"bad-curriculum: {task['instance_id']} is pinned in {task['image']}, but "
                    f"its official image is {expected_image}; the pin does not name another "
                    f"instance's image", code="bad-curriculum", field="image",
                    instance=str(task["instance_id"]))
            for field in ("row_sha256",):
                if not task["grader"].get(field):
                    raise CurriculumRefusal(
                        f"no-grader-pin: {task['instance_id']}'s grader pin has no {field}",
                        code="no-grader-pin", field=field, instance=str(task["instance_id"]))
            digest = str((task.get("covered") or {}).get("sha256") or "")
            if len(digest) != 64:
                raise CurriculumRefusal(
                    f"bad-curriculum: {task['instance_id']}'s covered digest is not a sha256 "
                    f"({digest!r})", code="bad-curriculum", field="covered",
                    instance=str(task["instance_id"]))
            role = str((task.get("covered") or {}).get("role") or "")
            if role not in ROLE_FIELDS:
                raise CurriculumRefusal(
                    f"bad-curriculum: {task['instance_id']}'s covered role is {role!r}, not one "
                    f"of {', '.join(ROLE_FIELDS)}", code="bad-curriculum", field="role",
                    instance=str(task["instance_id"]))
        orders = [int(task["order"]) for task in tasks]
        if orders != list(range(1, len(tasks) + 1)):
            raise CurriculumRefusal(f"bad-order: the pinned orders are {orders}", code="bad-order",
                                    field="order")
        return True

    # -- what it is -----------------------------------------------------------------------
    @property
    def id(self):
        return str(self.document.get("id") or "")

    @property
    def digest(self):
        """The digest of the pinned document: what a resume compares as the workload."""
        return _digest(self.document)

    @property
    def ident(self):
        """The Series workload: the curriculum's name AND its content, so a change moves it."""
        return f"{self.id}@{self.digest[:12]}"

    @property
    def repo(self):
        return str(self.document.get("repo") or "")

    @property
    def covered(self):
        return str((self.document.get("covered") or {}).get("path") or "")

    @property
    def tasks(self):
        return tuple(self.document.get("tasks") or ())

    def grader_pin(self):
        """The digest of every grader row the sequence runs, as one value a resume compares."""
        return _digest({task["instance_id"]: task["grader"]["row_sha256"]
                        for task in self.tasks})

    def task(self, order):
        for task in self.tasks:
            if int(task["order"]) == int(order):
                return task
        raise CurriculumRefusal(f"bad-order: the curriculum pins no task {order}",
                                code="bad-order", field="order")

    def task_of(self, instance_id):
        for task in self.tasks:
            if task["instance_id"] == instance_id:
                return task
        raise CurriculumRefusal(
            f"not-in-curriculum: {instance_id} is not one of the pinned tasks "
            f"({', '.join(t['instance_id'] for t in self.tasks)})", code="not-in-curriculum",
            instance=str(instance_id))

    def roles(self):
        """The pinned role of each task's covered file, in order."""
        return tuple({"order": int(task["order"]), "instance_id": task["instance_id"],
                      "role": task["covered"]["role"],
                      "covered_sha256": task["covered"]["sha256"]} for task in self.tasks)

    def require_roles(self, cadence=None):
        """The order must exercise an admission, a mask and a restore -- or it is not this.

        Pure and offline: it reads the pins. `admit` is the task the proposer's first call
        lands on under the attested rule (`microskills.distiller.update`:
        `now - last_propose >= PROPOSE_EVERY` with `last_propose` starting at -1, and `now`
        incremented before the check, so the first call is on the `cadence - 1`-th finished
        conversation), and a `restored` task must present the bytes `admit` presented.
        """
        cadence = int(cadence or benchmark_cadence())
        tick = max(1, cadence - 1)
        roles = list(self.roles())
        admits = [role for role in roles if role["role"] == "admit"]
        if len(admits) != 1:
            raise CurriculumRefusal(
                f"bad-curriculum: the order pins {len(admits)} admitting task(s); it must pin "
                f"exactly one, the task the proposer's first call lands on",
                code="bad-curriculum", field="role")
        if admits[0]["order"] != tick:
            raise CurriculumRefusal(
                f"bad-curriculum: the order admits at task {admits[0]['order']}, but at the "
                f"attested cadence of {cadence} the first call lands on task {tick} "
                f"(`now - last_propose >= PROPOSE_EVERY`, `last_propose` starting at -1)",
                code="bad-curriculum", field="role", instance=admits[0]["instance_id"])
        changed = [role for role in roles if role["role"] == "changed"]
        restored = [role for role in roles if role["role"] == "restored"]
        if not changed or not restored:
            raise CurriculumRefusal(
                f"bad-curriculum: the order pins {len(changed)} changed and {len(restored)} "
                f"restored task(s); a sequence that never masks and restores a contract does "
                f"not exercise the rule this ticket is about",
                code="bad-curriculum", field="role")
        if changed[0]["order"] <= tick or restored[0]["order"] <= changed[0]["order"]:
            raise CurriculumRefusal(
                f"bad-curriculum: the mask (task {changed[0]['order']}) and the restore (task "
                f"{restored[0]['order']}) must follow the admitting task {tick}, in that order",
                code="bad-curriculum", field="role")
        if restored[0]["covered_sha256"] != admits[0]["covered_sha256"]:
            raise CurriculumRefusal(
                f"bad-curriculum: the restore at task {restored[0]['order']} presents "
                f"{restored[0]['covered_sha256'][:12]}, but the admitting task {tick} proved "
                f"{admits[0]['covered_sha256'][:12]}; the restored task must present the same "
                f"bytes for the product to bring the card back", code="bad-curriculum",
                field="covered", instance=restored[0]["instance_id"])
        return True

    # -- what a run must find ---------------------------------------------------------------
    def require_grader(self, instance_id, row):
        """The host's grader row for this task, if it is the row the curriculum pinned."""
        task = self.task_of(instance_id)
        pin = dict(task.get("grader") or {})
        if str(row.get("base_commit") or "") != str(task["base_commit"]):
            raise CurriculumRefusal(
                f"grader-drift: {instance_id}'s grading row names base_commit "
                f"{str(row.get('base_commit'))[:12]}, but the curriculum pinned "
                f"{str(task['base_commit'])[:12]}", code="grader-drift", field="base_commit",
                instance=instance_id)
        found = row_digest(row)
        if found != pin.get("row_sha256"):
            raise CurriculumRefusal(
                f"grader-drift: {instance_id}'s grading row digests to {found[:12]}, but the "
                f"curriculum pinned {str(pin.get('row_sha256'))[:12]}; this row is another "
                f"task's grading, and a sequence does not run one under another's pin",
                code="grader-drift", field="grader", instance=instance_id)
        return dict(row)

    def require_covered(self, instance_id, path, sha256, bytes_=0):
        """The covered module read out of a task's image must be the bytes the pin names."""
        task = self.task_of(instance_id)
        pin = dict(task.get("covered") or {})
        if str(path) != self.covered:
            raise CurriculumRefusal(
                f"covered-drift: {instance_id} was read at {path!r}, but the curriculum pins "
                f"{self.covered!r}", code="covered-drift", field="covered", instance=instance_id)
        if str(sha256) != str(pin.get("sha256")):
            raise CurriculumRefusal(
                f"covered-drift: {instance_id}'s {path} digests to {str(sha256)[:12]}, but the "
                f"curriculum pinned {str(pin.get('sha256'))[:12]}; the image is not the "
                f"revision this task's role was attested on", code="covered-drift",
                field="covered", instance=instance_id)
        if bytes_ and int(bytes_) != int(pin.get("bytes") or 0):
            raise CurriculumRefusal(
                f"covered-drift: {instance_id}'s {path} is {bytes_} bytes, but the curriculum "
                f"pinned {pin.get('bytes')}; the file moved", code="covered-drift",
                field="covered", instance=instance_id)
        return pin

    def require_prefix(self, count=None):
        """How many tasks this launch runs: the caller's prefix of the pinned order."""
        count = len(self.tasks) if count is None else int(count)
        if count <= 0:
            raise CurriculumRefusal(f"bad-prefix: a sequence runs at least one task ({count})",
                                    code="bad-prefix", field="tasks")
        if count > len(self.tasks):
            raise CurriculumRefusal(
                f"bad-prefix: the curriculum pins {len(self.tasks)} task(s), not {count}",
                code="bad-prefix", field="tasks")
        return count

    def configuration(self, count=None):
        """What a Series' configuration says about this curriculum: the resume compares it."""
        count = self.require_prefix(count)
        return {"lane": LANE, "curriculum": self.digest, "curriculum_id": self.id,
                "tasks": count, "covered": [self.covered], "grader": self.grader_pin(),
                "repo": self.repo}

    def as_dict(self):
        return {"path": self.path, "id": self.id, "digest": self.digest, "ident": self.ident,
                "repo": self.repo, "covered": self.covered, "tasks": list(self.tasks),
                "roles": list(self.roles()), "attested": dict(self.document.get("attested") or {}),
                "grader": self.grader_pin()}


def load_curriculum(path=None):
    """The pinned curriculum, loaded and checked."""
    return Curriculum.load(path)


# -- one task of the sequence -------------------------------------------------------------------
class SequenceTask(lane.SwebenchSession):
    """One task: #143's session, plus the contracts read on the tree this task presents.

    `_before_cli` is the seam #143's `execute` grew for this ticket: it runs after the initial
    code is attested and before `vibe -p` touches the tree, so the probe sees exactly the code
    the agent is given. The second probe runs after the gate, before the container goes, and
    records what the agent's own edits did to the same contracts.
    """

    def __init__(self, *args, covered=(), probe=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.covered = tuple(covered)
        self.probe_script = probe or probe_path()
        self.contracts = {}

    def container_env(self):
        """The image's environment, plus the one directory the plugin's side call needs.

        `sidecall.vibe_call` runs the host's CLI by name, and the latest-channel CLI is at
        `/opt/te/bin/vibe` -- one directory the official image's PATH does not name. The
        proposer's first tick is exactly where that shows up: without it the fold records
        `FileNotFoundError: 'vibe'` in the plugin's `errors.log`, charges 0 tokens and admits
        nothing (measured on this lane's first run, 2026-12-09). Appending keeps the image's
        own interpreters -- and therefore the instance's tests and the official eval script --
        exactly where they were.
        """
        env = super().container_env()
        env[IMAGE_PATH] = path_with_cli(_image_path(self.image, self.binary))
        return env

    def _before_cli(self):
        self.contracts["before"] = self.probe_contracts("before")

    # -- the probe -------------------------------------------------------------------------
    def probe_contracts(self, when=""):
        """Evaluate the Series' Code Memory contracts against THIS container's checkout."""
        if not os.path.isfile(self.probe_script):
            raise SequenceRefusal(
                f"no-contract-probe: {self.probe_script} is absent, so the contracts would not "
                f"be verified on the code this task presents", code="no-contract-probe",
                task=self.instance)
        self.docker(["cp", self.probe_script, f"{self.name}:/opt/te/native_contract_probe.py"],
                    timeout=300)
        command = ["exec", "-w", lane.TESTBED]
        for key, value in self.container_env().items():
            command += ["-e", f"{key}={value}"]
        command += [self.name, lane.CLI_PYTHON, "/opt/te/native_contract_probe.py",
                    *self.covered]
        done = self.docker(command, check=False, timeout=600)
        for line in (done.stdout or "").splitlines():
            if line.startswith("TE_CONTRACT_PROBE "):
                document = json.loads(line[len("TE_CONTRACT_PROBE "):])
                document["when"] = when
                return document
        raise SequenceRefusal(
            f"no-contract-probe: the probe printed nothing readable for {self.instance} "
            f"({((done.stderr or done.stdout) or '').strip()[-600:]})",
            code="no-contract-probe", task=self.instance)


# -- the sequence -------------------------------------------------------------------------------
class Sequence:
    """One Series over an attested order of SWE-Bench tasks, graded by the official grader."""

    def __init__(self, curriculum, series, runner=None, *, tasks=None, arm="code-memory-only",
                 script=None, probe=None, lane_config=None, root="", report_dir="", log=print):
        self.curriculum = curriculum
        self.series = series
        self._runner = runner
        self.tasks = curriculum.tasks if tasks is None else tuple(curriculum.tasks)[:int(tasks)]
        self.arm = arm
        self.script = script or script_path()
        self.probe = probe or probe_path()
        self.lane_config = dict(lane_config or QUALIFIED_LANE)
        self.root = os.path.abspath(root or os.path.dirname(series.root))
        self.report_dir = os.path.abspath(report_dir or self.root)
        self.rows = []
        self.qualification = {}
        self.log = log

    # -- construction ---------------------------------------------------------------------
    @classmethod
    def launch(cls, root, *, curriculum=None, path=None, resume="", tasks=None, agent="vibe",
               model="fake", arm="code-memory-only", seed=0, pins=None, script=None, probe=None,
               lane_config=None, log=print):
        """Launch a fresh Series over the pinned curriculum, or resume the one `resume` names.

        A fresh launch always gets a new run id and empty state; `resume` continues the Series
        whose id is named and is refused, naming the field, if the workload (the curriculum's
        name AND digest), agent, model, arm, seed, versions or configuration moved.
        """
        require_lane(lane_config)
        lane.require_qualified_arm(arm)
        imported = curriculum if isinstance(curriculum, Curriculum) else load_curriculum(path)
        imported.require_roles()
        count = imported.require_prefix(tasks)
        # The arm's own native settings come from the benchmark's one source of truth (#142),
        # not from a second table here: on `code-memory-only` the micro-skills proposer is OFF, so
        # the tick is Code Memory's alone and one proposer is what a task can reach. The
        # curriculum adds what it pins (its digest, its prefix, its covered module, its grader).
        settings = arms_mod.native_config(arm)
        cadence = settings.pop("microskills_propose_every", None)
        remote = f"https://github.com/{imported.repo}.git" if imported.repo else ""
        series = Series.launch(
            os.path.join(os.path.abspath(root), "native"), workload=imported.ident, agent=agent,
            model=model, arm=arm, seed=seed, repo_remote=remote,
            pins=pins or load_pins(),
            propose_every=(PRODUCT_DEFAULT if cadence is None else cadence),
            config=dict(settings, **imported.configuration(count)), resume=resume, log=log)
        return cls(imported, series, tasks=count, arm=arm, script=script, probe=probe,
                   lane_config=lane_config, root=root, log=log)

    @property
    def runner(self):
        """The #143 runner this sequence grades with, built on first use.

        Built here rather than at launch so that the identity a Series records can be read
        (and a resume refused, naming what moved) without a SWE-Bench checkout on the machine:
        the grading inputs are a qualification prerequisite, refused before task 0 by
        `qualification_document`, not a condition for naming a run.
        """
        if self._runner is None:
            self._runner = lane.VibeSwebenchRunner(model=self.series.identity.model)
        return self._runner

    # -- what a run must prove before it starts -------------------------------------------
    def qualification_document(self, binary=None, images=True, pull=None):
        """The free pre-flight: everything a task needs, checked before the first one runs.

        Reproducible and free: no task runs, no container is launched for a task, and no model
        is called at all. `images` adds the two checks that need a daemon -- the official image
        of every pinned task is local (or may be pulled), and the pinned native image the
        provider runs in is buildable. A missing prerequisite is a refusal here rather than a
        failed task later, and the document is what the sequence keeps as its qualification.
        """
        binary = binary or os.environ.get(session_mod.DOCKER_BIN_ENV) or "docker"
        lane.require_qualified_lane(os.environ)
        require_lane(self.lane_config)
        lane.require_qualified_arm(self.arm)
        checks = {"lane": dict(self.lane_config), "arm": self.arm,
                  "cadence": {"microskills_propose_every": benchmark_cadence(),
                              "source": "te_bench.mechanism_arms.PROPOSE_EVERY"},
                  "paid_measurement": False, "task_model_calls": "scripted provider only"}
        checks["grader"] = {"source": lane.require_grader(),
                            "table": lane.grading_path(self.runner.grading_path),
                            "functions": ["make_test_spec", "get_eval_report"]}
        rows = []
        for task in self.tasks:
            instance_id = task["instance_id"]
            row = self.curriculum.require_grader(
                instance_id, lane.grading_row(instance_id, path=self.runner.grading_path))
            self.runner._problem(instance_id)          # the prompt comes from the host list
            rows.append({"order": int(task["order"]), "instance_id": instance_id,
                         "base_commit": task["base_commit"], "image": task["image"],
                         "grader_row": _row_pin(row)})
        checks["tasks"] = rows
        checks["pins"] = {"fingerprint": self.series.pins.fingerprint(),
                          "vibe_channel": self.series.pins.vibe_channel}
        if images:
            self.qualification["images"] = self._qualify_images(binary, pull=pull)
        self.qualification = dict(checks, images=self.qualification.get("images", {}),
                                  at=time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
        return self.qualification

    def _qualify_images(self, binary, pull=None):
        """The official image of every task, and the provider's own image."""
        image_mod.require_docker(binary)
        present = []
        for task in self.tasks:
            present.append({"instance_id": task["instance_id"],
                            "image": lane.require_official_image(task["instance_id"],
                                                                 binary=binary, pull=pull)})
        native = image_mod.image_tag(self.series.pins)
        local = image_mod.docker(["image", "inspect", native], binary=binary, check=False,
                                 timeout=120).returncode == 0
        return {"official": present, "native": {"image": native, "local": bool(local),
                                                "note": "built from this checkout if absent"},
                "platform": os.environ.get(lane.PLATFORM_ENV) or "linux/amd64"}

    # -- the run --------------------------------------------------------------------------
    def run(self, binary=None, log=None, qualify=True):
        """Run the pinned tasks in order, one container each, and return the report document."""
        binary = binary or os.environ.get(session_mod.DOCKER_BIN_ENV) or "docker"
        log = log or self.log
        self.rows = self._completed_prefix()
        expected = self._expected_cli_version()
        if expected:
            self.series.check_cli_version(expected)
        if qualify:
            self.qualification_document(binary=binary)
        image = self.series.prepare(binary=binary)
        if not expected:
            # Resolve once from the native plugin image, including for the first task build.
            version = image_mod.docker(["run", "--rm", "--network", "none", image,
                                        "vibe", "--version"], binary=binary, timeout=120)
            self.series.check_cli_version(version.stdout)
        for task in self.tasks[len(self.rows):]:
            row = self.run_task(task, binary=binary, log=log)
            self.rows.append(row)
            if not row.get("attested"):
                self.write(binary=binary)
                raise SequenceRefusal(
                    "incomplete-sequence: task did not finish with its grade and native "
                    "evidence; refusing later tasks and retaining state", code="incomplete-sequence")
        document = self.document()
        return self.write(document, binary=binary)

    def _completed_prefix(self):
        """Resume only a graded, archived prefix; never replay against future stock.

        A task interrupted after changing native state but before its row is durable cannot
        safely be retried. Refuse that case and preserve the attempt for inspection.
        """
        records = self.series.document.get("sessions") or []
        labels = {record["label"] for record in records}
        started = set(os.listdir(self.series.sessions_dir))
        if started - labels:
            raise SequenceRefusal(
                "incomplete-sequence: unarchived native session; start a fresh Series "
                "instead of replaying a task with partly learned state", code="incomplete-sequence")
        rows = []
        for index, record in enumerate(records):
            path = os.path.join(self.series.root, "tasks", record["label"], "row.json")
            try:
                with open(path, encoding="utf-8") as stream:
                    row = json.load(stream)
                task = self.tasks[index]
                valid = (row.get("attested") and row.get("graded")
                         and row.get("instance") == task["instance_id"]
                         and row.get("order") == int(task["order"])
                         and row.get("label") == record["label"]
                         and (row.get("series") or {}).get("run_id") == self.series.run_id)
            except (OSError, ValueError, TypeError, IndexError, AttributeError):
                valid = False
            if not valid:
                raise SequenceRefusal(
                    f"incomplete-sequence: no matching completed task row at {path}; "
                    "refusing replay against existing native state", code="incomplete-sequence")
            rows.append(row)
        return rows

    def run_task(self, task, binary=None, log=None):
        """One task: its own container, one conversation, its own grade and its own export."""
        binary = binary or os.environ.get(session_mod.DOCKER_BIN_ENV) or "docker"
        log = log or self.log
        instance_id = task["instance_id"]
        label = self.series.label()
        run_dir = os.path.join(self.series.root, "tasks", label)
        os.makedirs(run_dir, exist_ok=True)
        started = time.time()
        row = {"order": int(task["order"]), "label": label, "instance": instance_id,
               "repo": self.curriculum.repo, "lane": LANE, "ticket": TICKET,
               "agent": self.series.identity.agent, "model": self.series.identity.model,
               "arm": self.arm, "graded": False, "resolved": False, "attested": False,
               "base_commit": task["base_commit"], "image": task["image"]}
        session = None
        try:
            grading = self.curriculum.require_grader(
                instance_id, lane.grading_row(instance_id, path=self.runner.grading_path))
            session = self._session(task, label, grading, binary=binary)
            self._write_run_config(run_dir, task, session)
            self._start(session)
            export = session.execute()
            session.contracts["after"] = session.probe_contracts("after")
            patch, report, graded, resolved = self._grade(session, instance_id, run_dir)
            archived = self.series._archive(label, session.prompt, session, export)
            row.update({
                "graded": graded, "resolved": bool(resolved) if graded else False,
                "eval_report": report, "patch_bytes": len(patch),
                "export": archived.get("export", ""),
                "session_id": export.session_id,
                "native": lane.native_evidence(session, export, session.install),
                "initial_code": session.initial,
                "contracts": _contract_row(session.contracts, self.curriculum.covered),
                "provider": dict(self._provider_row(session), requests=len(export.requests())),
                "cli_version": session.cli_version, "lane_stamp": session.lane_stamp,
                "images": {"official": lane.image_for_instance(instance_id),
                           "derived": session.image, "derived_id": session.image_id},
                "plugin_config": export.plugin_config,
                "series": {"run_id": self.series.run_id, "root": self.series.root,
                           "state_dir": self.series.state_dir,
                           "vibe_dir": self.series.vibe_dir},
                "wall_s": round(time.time() - started, 1)})
            if graded:
                row["attested"] = bool(lane.require_attested(row))
        except NativeRefusal as error:
            row.update({"is_error": True, "api_error_status": error.code,
                        "refusal": error.as_dict(), "wall_s": round(time.time() - started, 1)})
        finally:
            if session is not None:
                session.finish()
        with open(os.path.join(run_dir, "row.json"), "w", encoding="utf-8") as stream:
            json.dump(row, stream, indent=2, default=str, sort_keys=True)
            stream.write("\n")
        log(f"{instance_id}: {'refused ' + str(row.get('api_error_status')) if row.get('is_error') else ('graded, resolved=' + str(row['resolved']))}")
        return row

    def _expected_cli_version(self):
        """The normalized `vibe X.Y.Z` shared by every completed task, or None when fresh."""
        cores = []
        for row in self.rows:
            label = row.get("cli_version")
            task = str(row.get("label") or row.get("instance") or "")
            if not label:
                raise SequenceRefusal(
                    f"no-version: completed task {task or '?'} has no readable cli_version; "
                    f"a resume cannot prove that it used one CLI version",
                    code="no-version", task=task)
            try:
                cores.append(session_mod.stable_cli_core(label))
            except NativeRefusal as error:
                raise SequenceRefusal(str(error), code="no-version", task=task) from error
        if cores and len(set(cores)) != 1:
            raise SequenceRefusal(
                f"cli-version-drift: completed tasks used {sorted(set(cores))}; "
                f"a resume cannot mix CLI versions", code="cli-version-drift")
        return cores[0] if cores else None

    def _session(self, task, label, grading, binary=None):
        """The task's `SequenceTask`: the Series' homes, the instance's own image."""
        instance_id = task["instance_id"]
        return SequenceTask(
            self.series.pins, self.series.session_dir(label), self.series.repo_dir,
            instance=instance_id, grading=grading, arm=self.arm, binary=binary,
            install=self.series.install, deadline=self.runner.deadline,
            expected_cli_version=self._expected_cli_version() or self.series.document["cli_version"],
            state_dir=self.series.state_dir, vibe_dir=self.series.vibe_dir,
            env=dict(arms_mod.native_env(self.arm),
                     TOKENECONOMIZER_REPO=self.series.repo_remote,
                     TE_SEQUENCE_COVERED=self.curriculum.covered),
            slug=self.series.docker_slug(label), covered=(self.curriculum.covered,),
            probe=self.probe,
            prompt=base.build_prompt({"problem_statement": self.runner._problem(instance_id)},
                                     injected=""),
            script=lane.require_provider_script(self.script), log=self.log)

    def _start(self, session):
        """Bring the task container up the way #143 does: rm, reap, prepare, run, activate."""
        base._run(["docker", "rm", "-f", session.name])
        self.runner._reap_exited(session.name)
        session.prepare()
        session.start_container()
        base._run(["docker", "exec", session.name, "mkdir", "-p", lane.CONTAINER_HOME],
                  timeout=120)
        self.runner._activate_project_env(session.name)
        return session.name

    def _grade(self, session, instance_id, run_dir):
        """The agent's diff and the official grade of it, in the still-live container."""
        try:
            patch = self.runner._graded_diff(session.name)
            with open(os.path.join(run_dir, "model_patch.diff"), "w",
                      encoding="utf-8") as stream:
                stream.write(patch)
            resolved, report = self.runner._grade(session.name, instance_id, patch, run_dir)
        except Exception as e:                                # noqa: BLE001 - flagged, not fatal
            report = {"grading_error": f"{type(e).__name__}: {e}"[:400]}
            self.log(f"{instance_id}: grading did not run ({report['grading_error']}) -> "
                     f"unresolved, flagged")
            return "", report, False, False
        graded = bool(report) and not any(key in report for key in lane.NOT_GRADED)
        return patch, report, graded, (resolved if graded else False)

    def _provider_row(self, session):
        """Which scripted provider answered, and the fact that it holds no answer key."""
        digest = lane.provider_script_digest(lane.require_provider_script(session.script))
        return {"kind": "scripted", "network": session.network,
                "api_base": self.series.pins.api_base, "script_sha256": digest["sha256"],
                "script_bytes": digest["bytes"], "answer_key": False,
                "paid_measurement": False,
                "usage_source": "the provider's requests.jsonl and the CLI's own export.json"}

    def _write_run_config(self, run_dir, task, session):
        """Everything that shapes this task's run, written before its container starts."""
        instance_id = task["instance_id"]
        config = {
            "ticket": TICKET, "lane": LANE, "instance_id": instance_id,
            "order": int(task["order"]), "arm": self.arm,
            "agent": self.series.identity.agent, "model": self.series.identity.model,
            "cli": lane.cli_config(self.series.pins),
            "curriculum": {"path": self.curriculum.path, "id": self.curriculum.id,
                           "digest": self.curriculum.digest, "covered": self.curriculum.covered,
                           "task": {k: task[k] for k in ("order", "instance_id", "base_commit",
                                                          "image", "covered")}},
            "images": {"official": lane.image_for_instance(instance_id),
                       "derived": lane.vibe_image_for(instance_id, self.series.pins)},
            "pins": self.series.pins.as_dict(), "pins_fingerprint": self.series.pins.fingerprint(),
            "mounts": list(lane.MOUNTS), "answer_key": dict(lane.ANSWER_KEY),
            "grading": {"source": self.runner.grading_source,
                        "table": lane.grading_path(self.runner.grading_path),
                        "row": _row_pin(task["grader"])},
            "provider": {"kind": "scripted",
                         "script": lane.provider_script_digest(self.script),
                         "paid_measurement": False},
            "series": {"run_id": self.series.run_id, "root": self.series.root,
                       "state_dir": self.series.state_dir, "vibe_dir": self.series.vibe_dir,
                       "repo_remote": self.series.repo_remote},
            "lane_config": dict(self.lane_config),
            "timeouts": {"task_s": self.runner.task_timeout, "eval_s": self.runner.eval_timeout,
                         "gate_s": session.deadline},
            "session": {"name": session.name, "network": session.network,
                        "container_run": ["docker", "run", "-d", "--entrypoint", "bash", "-w",
                                          lane.TESTBED, "<official-derived image>", "-lc",
                                          "sleep infinity"]},
        }
        path = os.path.join(run_dir, "run_config.json")
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(config, stream, indent=2, default=str, sort_keys=True)
            stream.write("\n")
        return config

    # -- what the run was ---------------------------------------------------------------
    def document(self):
        """The sequence's own attestation: what each task was, and the five counts."""
        return {
            "schema": SCHEMA, "ticket": TICKET, "lane": LANE,
            "curriculum": self.curriculum.as_dict(),
            "series": dict(self.series.as_dict(), root=self.series.root,
                           state_dir=self.series.state_dir, vibe_dir=self.series.vibe_dir,
                           identity_fingerprint=(
                               self.series.document.get("identity_fingerprint") or "")),
            "lane_config": dict(self.lane_config),
            "qualification": self.qualification,
            "cadence": {"microskills_propose_every": benchmark_cadence(),
                        "first_call_on_finished_conversation": max(1, benchmark_cadence() - 1),
                        "source": "te_bench.mechanism_arms.PROPOSE_EVERY, applied by "
                                  "microskills.distiller.update"},
            "tasks": list(self.rows),
            "counts": counts(self),
            "statements": {
                "freezes_value_workload": False,
                "budget_authorization": False,
                "paid_measurement": False,
                "useful_code_memory_promised": False,
            },
        }

    def write(self, document=None, binary=None):
        """Write `<report>/sequence.json` and `sequence.md`, and return the document."""
        document = document or self.document()
        os.makedirs(self.report_dir, exist_ok=True)
        for name, payload in (("sequence.json", json.dumps(document, indent=2, default=str,
                                                          sort_keys=True) + "\n"),
                              ("sequence.md", render(document))):
            with open(os.path.join(self.report_dir, name), "w", encoding="utf-8") as stream:
                stream.write(payload)
        return document


def _contract_row(contracts, covered):
    """The per-task contract reading: the product's verdict before and after the CLI."""
    out = {"covered": covered, "when": {}, "verdict": {}}
    for when in ("before", "after"):
        document = contracts.get(when) or {}
        out["when"][when] = document
        out["verdict"][when] = document.get("verdict", "")
    out["entries"] = {when: list((contracts.get(when) or {}).get("entries") or [])
                      for when in ("before", "after")}
    return out


# -- the five counts ----------------------------------------------------------------------------
PROPOSER_MARKS = (arms_mod.FACT_PROPOSER_MARK, arms_mod.CODE_MEMORY_PROPOSER_MARK)


def _proposer_requests(series, label):
    """How many requests that session sent carried a proposer prompt (one call is one tick)."""
    return sum(1 for request in series.requests(label)
               if any(mark in series.texts(request) for mark in PROPOSER_MARKS))


def counts(sequence):
    """Tasks, finished conversations, proposer cycles, admissions and deliveries -- separately.

    Five numbers from five records, never one number derived from another:

    * tasks -- the rows this sequence ran, one per pinned task;
    * conversations -- `folded.json`, the plugin's own record of a finished session, which is
      what the native scheduler advances on (a task whose fold never completed is not one);
    * proposer cycles -- requests carrying the proposer's own prompt at the provider,
      cross-checked against the ledger rows that charged one: one tick is one call;
    * admissions -- the entries the plugin's Code Memory stock holds, and what admission refused
      by reason;
    * deliveries -- requests whose text carries Code Memory's delivery header, and the sessions
      they reached, deduplicated by request.

    The readers themselves are `arms`' (#142), not copies: `_ledger_cycles`, `_is_proposer`,
    `_head`, `_code_memory_header` and the two proposer marks are the same readings that counted
    the four arms, so the two tickets cannot drift into two accounts of one ledger.
    """
    series = sequence.series
    folded = export_mod.folded(series.pins, series.root, series.state_dir) or {}
    labels = [str(row.get("label")) for row in sequence.rows if row.get("session_id")]
    cycles = sum(_proposer_requests(series, label) for label in labels)
    # The ledger is the other half of the same claim: one tick is one call, so a provider that
    # answered a proposer prompt the ledger never charged (or the reverse) is not this run.
    charged = arms_mod._ledger_cycles(export_mod.ledger_rows(series.pins, series.root,
                                                             series.state_dir))
    if cycles != charged:
        raise SequenceRefusal(
            f"no-trace: the provider answered {cycles} proposer request(s) but the ledger "
            f"charges {charged}; one tick is one call, so one of the two records is not "
            f"describing this Series", code="no-trace")
    stock = series.stock()
    head = arms_mod._head(arms_mod._code_memory_header())
    delivered, delivered_sessions = [], []
    for label in labels:
        for index, request in enumerate(series.requests(label)):
            if head and head in series.texts(request):
                delivered.append({"label": label, "index": index})
                if label not in delivered_sessions:
                    delivered_sessions.append(label)
    roles = {str(role["instance_id"]): role["role"] for role in sequence.curriculum.roles()}
    observed = []
    for row in sequence.rows:
        verdict = ((row.get("contracts") or {}).get("verdict") or {}).get("before", "")
        observed.append({"label": row.get("label"), "instance": row.get("instance"),
                         "pinned_role": roles.get(str(row.get("instance")), ""),
                         "verdict": verdict})
    return {
        "tasks": len(sequence.rows),
        "tasks_source": "the sequence's rows, one per pinned task",
        "conversations": len(folded),
        "conversations_source": "folded.json (the plugin's own record of a finished session)",
        "proposer_cycles": cycles,
        "cycles_source": "the provider's requests.jsonl, a request carrying either proposer "
                         "prompt; cross-checked against the ledger rows that charged one",
        "ledger_cycles": charged,
        "admissions": {"entries": len(stock),
                       "active": sum(1 for entry in stock if entry.get("state") == "ACTIVE"),
                       "ids": [entry["id"] for entry in stock]},
        "admissions_source": "the plugin's Code Memory stock under the Series' state home",
        "deliveries": {"requests": len(delivered), "sessions": delivered_sessions,
                       "detail": delivered},
        "deliveries_source": "the provider's requests.jsonl, searched for Code Memory's delivery "
                             "header (`code_memory.stage.CODE_MEMORY_HEADER`)",
        "contracts": observed,
        "note": ("the native scheduler counts folded sessions, not tasks: at the attested "
                 "cadence the first call lands on the fourth finished conversation, so eight "
                 "tasks give one cycle. What the plugin admitted is one card, not a promise "
                 "that any card is useful"),
    }


def render(document):
    """The sequence as a short Markdown page: what ran, what it answered, what it cannot say."""
    counts_ = document.get("counts") or {}
    series = document.get("series") or {}
    curriculum = document.get("curriculum") or {}
    lines = ["# A SWE-Bench-CL technical sequence (ticket #144)", "",
             f"* series `{series.get('run_id', '')}` under `{series.get('root', '')}`",
             f"* curriculum `{curriculum.get('id', '')}` ({curriculum.get('digest', '')[:12]}), "
             f"covered module `{curriculum.get('covered', '')}`",
             f"* official grader: `{((document.get('qualification') or {}).get('grader') or {}).get('source', '')}`",
             "", "## Counts, each from its own record", "",
             "| what | number | read from |", "|---|---|---|",
             f"| tasks | {counts_.get('tasks', 0)} | {counts_.get('tasks_source', '')} |",
             f"| finished conversations | {counts_.get('conversations', 0)} | "
             f"{counts_.get('conversations_source', '')} |",
             f"| proposer cycles | {counts_.get('proposer_cycles', 0)} | "
             f"{counts_.get('cycles_source', '')} |",
             f"| admissions | {(counts_.get('admissions') or {}).get('active', 0)} active | "
             f"{counts_.get('admissions_source', '')} |",
             f"| deliveries | {(counts_.get('deliveries') or {}).get('requests', 0)} request(s) | "
             f"{counts_.get('deliveries_source', '')} |", "",
             "## Tasks", "",
             "| # | instance | base_commit | graded | resolved | contracts before | pinned |",
             "|---|---|---|---|---|---|---|"]
    observed = {str(item.get("label")): item for item in counts_.get("contracts") or []}
    for row in document.get("tasks") or []:
        contract = observed.get(str(row.get("label")), {})
        lines.append(
            f"| {row.get('order')} | {row.get('instance')} | {str(row.get('base_commit'))[:12]} "
            f"| {row.get('graded')} | {row.get('resolved')} | {contract.get('verdict', '')} "
            f"| {contract.get('pinned_role', '')} |")
    lines += ["", "## What this is not", "",
              "* it does NOT freeze the #136 value workload: this is a technical sequence of one "
              "repository's Verified instances, and the value workload's task order, repository "
              "mix, seeds and arm stay to be qualified;",
              "* it is NOT a budget authorization: every request here was answered by the "
              "scripted provider, so nothing was paid and nothing is measured about a vendor "
              "model;",
              "* it does NOT promise useful Code Memory: admissions and deliveries are counted, "
              "not judged.", ""]
    return "\n".join(lines)


# -- the command line ---------------------------------------------------------------------------
def _parser():
    import argparse

    parser = argparse.ArgumentParser(
        prog="python -m te_harness.docker_native.sequence",
        description="Run a pinned SWE-Bench-CL technical sequence as one native Series (#144).")
    parser.add_argument("--root", default="", help="the run directory (state, exports, report)")
    parser.add_argument("--curriculum", default="", help=f"the pinned curriculum "
                                                         f"({CURRICULUM_ENV})")
    parser.add_argument("--resume", default="", help="the Series run id to continue")
    parser.add_argument("--tasks", type=int, default=0, help="run a prefix of the pinned order")
    parser.add_argument("--arm", default="code-memory-only")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--qualify", action="store_true",
                        help="run the free qualification only (no task, no container for a task)")
    parser.add_argument("--attest", action="store_true",
                        help="re-measure the pins against the official images and compare")
    parser.add_argument("--json", action="store_true", help="print the qualification as JSON")
    return parser


def main(argv=None):
    args = _parser().parse_args(argv)
    root = os.path.abspath(args.root or os.path.join(
        _checkout(), "experiments", ".native-runs", "swebench-cl",
        time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())))
    curriculum = load_curriculum(args.curriculum or None)
    if args.attest:
        document = attest_curriculum(curriculum, tasks=args.tasks or None)
        print(json.dumps(document, indent=2, sort_keys=True))
        return 0
    sequence = Sequence.launch(root, curriculum=curriculum, resume=args.resume,
                               tasks=args.tasks or None, arm=args.arm, seed=args.seed)
    if args.qualify:
        document = sequence.qualification_document(images=True)
        print(json.dumps(document, indent=2, sort_keys=True) if args.json else render(
            {"series": sequence.series.as_dict(), "curriculum": curriculum.as_dict(),
             "qualification": document, "counts": {}, "tasks": []}))
        return 0
    document = sequence.run()
    print(os.path.join(root, "sequence.md"))
    return 0 if all(not row.get("is_error") for row in document.get("tasks") or []) else 1


# -- attestation ----------------------------------------------------------------------------------
def attest_curriculum(curriculum, tasks=None, binary=None, log=print):
    """Re-measure the pins inside each official image, and refuse any drift.

    For every pinned task, read inside its own official image: HEAD has the pinned
    `base_commit` as an ancestor, no content moved between the two, the tree is CLEAN before
    anything runs (the lane refuses a dirty tree `not-at-base`, so a dirty image is not
    pinnable), and the covered module's digest and size are the pinned ones. The grader row is
    compared against the host table. Nothing is written: an attestation that disagrees with the
    pin is a refusal naming the field, and a new pin is a human decision.
    """
    binary = binary or os.environ.get(session_mod.DOCKER_BIN_ENV) or "docker"
    image_mod.require_docker(binary)
    out = []
    base_commit = None
    for task in (curriculum.tasks if tasks is None else tuple(curriculum.tasks)[:int(tasks)]):
        instance_id = task["instance_id"]
        base_commit = str(task["base_commit"])
        tag = lane.require_official_image(instance_id, binary=binary)
        script = (f"cd /testbed || exit 1\n"
                  f"git merge-base --is-ancestor {base_commit} HEAD || exit 2\n"
                  f"echo TE-NUMSTAT\n"
                  f"git diff --numstat {base_commit} HEAD\n"
                  f"echo TE-STATUS\n"
                  f"git status --porcelain\n"
                  f"echo TE-COVERED\n"
                  f"sha256sum {curriculum.covered}\n"
                  f"wc -c < {curriculum.covered}\n")
        done = image_mod.docker(["run", "--rm", "--platform",
                                 os.environ.get(lane.PLATFORM_ENV) or "linux/amd64",
                                 "--entrypoint", "bash", tag, "-lc", script],
                                binary=binary, check=False, timeout=600)
        if done.returncode != 0:
            raise CurriculumRefusal(
                f"not-at-base: {instance_id}'s {tag} does not carry {base_commit[:12]} as an "
                f"ancestor of HEAD ({(done.stderr or done.stdout or '').strip()[-400:]})",
                code="not-at-base", instance=instance_id)
        numstat, status, covered = _attestation_sections(done.stdout or "")
        moved = [line for line in numstat if len(line.split("\t")) == 3
                 and any(int(part) for part in line.split("\t")[:2] if part.isdigit())]
        dirty = [line for line in status if line.strip()]
        sha, size = covered
        entry = {"order": int(task["order"]), "instance_id": instance_id, "image": tag,
                 "base_commit": base_commit, "content_moved": len(moved),
                 "dirty": dirty, "head_clean": not dirty,
                 "covered": {"sha256": sha, "bytes": size},
                 "matches_pin": (sha == task["covered"]["sha256"]
                                 and size == int(task["covered"].get("bytes") or 0))}
        if moved:
            raise CurriculumRefusal(
                f"not-at-base: {instance_id}'s {tag} differs from {base_commit[:12]} in "
                f"{len(moved)} file(s), starting with {moved[0].split(chr(9))[-1]}",
                code="not-at-base", instance=instance_id)
        if dirty:
            raise CurriculumRefusal(
                f"not-at-base: {instance_id}'s {tag} is not clean at {base_commit[:12]} "
                f"({len(dirty)} entr(y/ies), starting with {dirty[0]!r}), so the lane would "
                f"refuse the task before the CLI runs; a dirty image is not pinnable",
                code="not-at-base", instance=instance_id)
        curriculum.require_covered(instance_id, curriculum.covered, sha, size)
        entry["grader_row"] = _row_pin(curriculum.require_grader(
            instance_id, lane.grading_row(instance_id)))
        out.append(entry)
        log(f"{instance_id}: image at {base_commit[:12]}, {curriculum.covered} {sha[:12]} "
            f"({size} B), tree clean -- matches the pin")
    return {"ticket": TICKET, "curriculum": curriculum.id, "digest": curriculum.digest,
            "covered": curriculum.covered, "tasks": out,
            "at": time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())}


def _attestation_sections(text):
    """The three readings the attestation's one container printed, by their markers."""
    sections, current = {}, None
    for line in str(text or "").splitlines():
        if line.strip() in ("TE-NUMSTAT", "TE-STATUS", "TE-COVERED"):
            current = line.strip()
            sections[current] = []
            continue
        if current is not None:
            sections[current].append(line)
    numstat = [line for line in sections.get("TE-NUMSTAT", []) if line.strip()]
    status = [line for line in sections.get("TE-STATUS", []) if line.strip()]
    covered = [line for line in sections.get("TE-COVERED", []) if line.strip()]
    sha = covered[0].split()[0] if covered and covered[0].split() else ""
    size = int(covered[1].strip()) if len(covered) > 1 and covered[1].strip().isdigit() else 0
    return numstat, status, (sha, size)


if __name__ == "__main__":
    sys.exit(main())
