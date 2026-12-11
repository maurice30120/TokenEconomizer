"""The comparative benchmark's protocol: the historical harness, and no plugin (#154/#155).

`#154` (11 December 2026) returns the main comparison to TokenEconomizer/Microsoft's
historical architecture. The benchmark orchestrates the mechanisms -- a Micro-skills prefix at
the start of the conversation, Knowledge after a relevant tool call, and the product's own
selection, capture, contracts, admission and proposer underneath -- while the agent's lane
carries NEITHER the plugin's install NOR its hooks. The evaluator, the repository and the
agent still run where the lane puts them (Docker, per `#137`/`#153`); what changes is who
learns. Only the benchmark does.

This module is the one place that states that protocol, so the driver, the plans and the
reports cannot each carry their own reading of it:

* **four arms, and nothing else** -- `baseline`, `inject-only`, `knowledge-only`,
  `knowledge-microskills`. Every other arm keeps whatever it had; this module never widens a
  historical use of the benchmark to make the comparison fit.
* **one conversation per task**: a task executed is a finished conversation and one learning
  unit (`#154`). A lane whose own retry rule makes a task two conversations is REFUSED, never
  quietly lowered: a lowered retry is a protocol the row does not state, and `ADR-0006` makes
  the effective counting unit something a report must be able to read.
* **no plugin on the lane**: a runner that learns inside the container (the
  `te_harness.docker_native` lanes) is refused for these arms. Running it beside the facade
  would fold every task twice, once per learner -- the double learning `#154` removes, and it
  is refused by name rather than left to a configuration flag.
* **Knowledge keeps its relay**: an arm that activates Knowledge needs a runner that names
  `knowledge_after_tool`, because the delivery is the harness's. A runner that swallowed the
  hook in `**run_kwargs` would file rows that look like a Knowledge cell with nothing
  injected -- the same class of error as a harness that ignores `--agent`.

What this module deliberately does not do: it does not run a container, build an image, read
a task file, propose, fold or write a row. It answers "may this arm run on this lane, and what
does the row then say?", which is the question the driver asks before the first paid task.
"""
from .mechanism_arms import FOUR_ARMS, LEARNING_ARMS, PROPOSE_EVERY

__all__ = [
    "PROTOCOL", "CONVERSATIONS_PER_TASK", "PLUGIN", "PLUGIN_LANE_PREFIX", "TRACE",
    "FOUR_ARMS", "LEARNING_ARMS", "PROPOSE_EVERY",
    "ComparativeRefusal", "protocol_fields", "require_protocol", "governs",
    "require_no_plugin_lane", "require_one_conversation", "require_delivery", "require_relay",
    "require_single_attempt", "conversations_in_trace", "attest_task",
]

# The protocol identity a row carries. Deliberately not the `protocol` key: that one names
# the warm-stock measurement (ticket #106), and two protocols sharing one field would make
# the aggregator's paired report read a cold comparative row as a warm one.
PROTOCOL = "historical-no-plugin"

# One task executed = one finished conversation = one learning unit (#154).
CONVERSATIONS_PER_TASK = 1

# What the row states about the plugin: not "off" and not "disabled" -- absent. `TE_DISABLE`
# or `disabled_plugins` would still describe an install on the lane.
PLUGIN = "absent"

# The module every plugin-native lane lives under. Structural, not declared: a lane that
# imports this package is a lane whose learner runs inside the container, whichever runner
# class a caller names.
PLUGIN_LANE_PREFIX = "te_harness.docker_native"

# The trace a lane writes per task, and which this module READS. A declared parameter is not
# evidence: `retry` can say one while the harness made two invocations, and the spiral guard
# re-invokes the agent in the same container without touching any retry attribute. The trace
# is what the agent actually did.
TRACE = "transcript.jsonl"


class ComparativeRefusal(RuntimeError):
    """This arm may not run on this lane, and the reason has a stable name.

    `code` is one of `multi-conversation`, `plugin-on-lane`, `no-knowledge-relay`. Nothing
    here returns a warning, a lower setting or a zero: a protocol that does not hold is not
    softened into one that runs.
    """

    code = "refused"

    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code or type(self).code

    def as_dict(self):
        return {"code": self.code, "message": str(self)}


def protocol_fields():
    """What every row of a comparative arm states about the protocol that produced it."""
    return {"benchmark_protocol": PROTOCOL,
            "conversations_per_task": CONVERSATIONS_PER_TASK,
            "plugin": PLUGIN}


def _lane_module(runner, spec=""):
    """The module the lane's learner is built from: the runner's, or the `module:factory`."""
    module = str(getattr(type(runner), "__module__", "") or "")
    if module.startswith(PLUGIN_LANE_PREFIX):
        return module
    declared = str(spec or "").split(":", 1)[0]
    return declared if declared.startswith(PLUGIN_LANE_PREFIX) else ""


def _activates_knowledge(arm):
    """Whether this arm asks the runner for the Knowledge relay, read from its own config."""
    from .arms import ARMS
    return bool(ARMS[arm].cfg().knowledge.enabled)


def require_no_plugin_lane(runner, spec=""):
    """Refuse a lane that learns inside the container, for a comparative arm.

    Two signals, either sufficient: a runner whose module is the plugin-native package (its
    `Series` installs the bundle and its hooks fold the task), or a runner that declares
    `plugin_learning = True`. A plugin disable switch would not be enough here -- an install
    the lane merely silences is still an install `#154` says is not on this path.
    """
    module = _lane_module(runner, spec)
    if module or getattr(runner, "plugin_learning", False) is True:
        raise ComparativeRefusal(
            f"plugin-on-lane: {module or type(runner).__name__} is a plugin-native lane, and "
            f"the comparative benchmark runs WITHOUT the plugin (#154): the plugin installs, "
            f"its hooks fold the task, and the facade would fold it again -- two learners, one "
            f"task. Run these arms on the historical harness "
            f"(`te_harness.webbench:make_runner`, `te_harness.swebench:make_runner`), and keep "
            f"the plugin's own integration proofs on their own lane.",
            code="plugin-on-lane")


def require_one_conversation(runner, conversations=None):
    """Refuse a lane whose own retry rule makes one task more than one conversation.

    The lane's number is read from the lane (`retry`, the attribute every Web-Bench runner
    already carries), never from an environment variable read a second time here: a runner
    constructed at two attempts and an environment saying one is a lane nobody can state.
    A lane with no retry rule (SWE-Bench) satisfies this by construction.
    """
    attempts = getattr(runner, "retry", None) if conversations is None else conversations
    if attempts is None:
        return CONVERSATIONS_PER_TASK
    if int(attempts) != CONVERSATIONS_PER_TASK:
        raise ComparativeRefusal(
            f"multi-conversation: this lane runs {int(attempts)} conversation(s) per task, "
            f"and the comparative protocol is {CONVERSATIONS_PER_TASK} (#154: a task executed "
            f"is a finished conversation and one learning unit; ADR-0006 keeps the counting "
            f"unit something a report can state). Set the lane's own retry to "
            f"{CONVERSATIONS_PER_TASK} rather than relying on a lane that runs more.",
            code="multi-conversation")
    return int(attempts)


def require_delivery(arm, runner, spec=""):
    """Refuse an arm that activates Knowledge on a runner that cannot deliver it."""
    if not _activates_knowledge(arm):
        return None
    return require_relay(runner, spec)


def require_relay(runner, spec=""):
    """Refuse a runner that cannot deliver Knowledge after a tool call.

    The proof is the parameter's NAME in the runner's `run_task`: `**run_kwargs` alone is
    what a harness that drops the hook looks like from here.
    """
    import inspect

    try:
        params = inspect.signature(runner.run_task).parameters
    except (AttributeError, TypeError, ValueError):
        params = {}
    if "knowledge_after_tool" not in params:
        raise ComparativeRefusal(
            f"no-knowledge-relay: this arm activates Knowledge, but runner "
            f"{spec or type(runner).__name__!r} does not name a `knowledge_after_tool` "
            f"parameter. A runner that took the hook in **run_kwargs and dropped it would "
            f"file rows that look like a Knowledge cell with nothing injected. The hook is "
            f"the harness's (see `te_bench.knowledge_stage` and the socket in "
            f"`te_bench.knowledge_channel`), or pick an arm without Knowledge.",
            code="no-knowledge-relay")
    return True


def require_protocol(arm, runner=None, spec=""):
    """The protocol, or the refusal. Returns the row fields, or None for an arm it does not govern.

    `None` is deliberate: this module governs the FOUR arms of the comparative benchmark and
    nothing else, so a caller can ask it about any arm without changing what the others do.
    """
    if arm not in FOUR_ARMS:
        return None
    require_no_plugin_lane(runner, spec)
    require_one_conversation(runner)
    require_delivery(arm, runner, spec)
    return protocol_fields()


def governs(arm):
    """Whether this protocol governs `arm` at all. The driver's routing question."""
    return arm in FOUR_ARMS


def require_single_attempt(run_kwargs):
    """Refuse a per-task run that would invoke the agent more than once.

    `require_one_conversation` reads the LANE's retry rule, which is a declaration. This reads
    the run the driver is about to make: an arm whose `run_kwargs` carries a spiral guard
    re-invokes the agent in the same container on top of its own edits, i.e. a second
    conversation inside one task -- the retry #154 removes, spelled through the mechanism
    instead of through `retry`. Nothing else is refused, so every other arm keeps its spiral.
    """
    if not (run_kwargs or {}).get("spiral_guard"):
        return True
    raise ComparativeRefusal(
        "multi-conversation: this arm's run_kwargs carries a spiral guard, and the "
        "comparative protocol runs ONE conversation per task (#154). A nudge re-invokes the "
        "agent in the same container: that is a second conversation inside one task, and it "
        "would make the arm's learning unit differ from the baseline's. Run the comparative "
        "arms with the spiral disabled rather than lowering its budget.",
        code="multi-conversation")


# ---- what actually happened: the trace, not the declaration ------------------------------
def _events(path):
    """The JSON objects in one trace file, in order. Unparseable lines are skipped."""
    import json

    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict):
                yield event


def conversations_in_trace(run_dir):
    """How many conversations the agent actually started in `run_dir`, read from its trace.

    A conversation is one CLI invocation. Claude Code announces each one with a
    `system`/`init` event carrying a `session_id`, and every later event repeats that id, so
    distinct ids -- falling back to the init markers when a CLI omits the id -- is the count.
    `(count, path)`; `count` is 0 when the trace is absent, empty, or carries neither signal,
    which the caller must read as "not attested" rather than as "one".
    """
    import os

    path = os.path.join(str(run_dir), TRACE)
    sessions, begins = [], 0
    try:
        for event in _events(path):
            sid = event.get("session_id") or event.get("sessionId")
            if sid and sid not in sessions:
                sessions.append(sid)
            if event.get("type") == "system" and event.get("subtype") == "init":
                begins += 1
    except OSError:
        return 0, path
    return (len(sessions) or begins), path


def _unexecuted(row, run_dir):
    """Whether the agent never ran this task at all.

    A container that never started, or a trace with no agent in it, bought no conversation:
    `#154` says such a task must not advance the cadence, so the caller folds nothing. A task
    whose GRADING failed did run and stays an observation -- that is the difference between
    "not executed" and "executed, unresolved". A MISSING trace is not that difference: the
    row claims the task ran and nothing can attest it, so it is refused as unattested
    (`no-trace`) rather than quietly filed as unexecuted.
    """
    import os

    if row.get("start_error") or row.get("api_error_status") == "container_start_failed":
        return True
    try:
        return os.path.getsize(os.path.join(str(run_dir), TRACE)) == 0
    except OSError:
        return False


def attest_task(arm, row, run_dir):
    """What this task is, in protocol terms, for an arm the protocol governs. None otherwise.

    Returns the row's protocol fields plus `learned` and `conversations`. `learned` false
    means: do not fold this task, do not advance the cadence, do not call the proposer --
    it was not executed, so it is not a learning unit. `learned` true means exactly one
    conversation, proven by the trace; anything else is refused here rather than filed.
    """
    if not governs(arm):
        return None
    fields = protocol_fields()
    if _unexecuted(row, run_dir):
        fields.update({"learned": False, "conversations": 0,
                       "learning": "unexecuted"})
        return fields
    count, path = conversations_in_trace(run_dir)
    if count != CONVERSATIONS_PER_TASK:
        code = "multi-conversation" if count > CONVERSATIONS_PER_TASK else "no-trace"
        raise ComparativeRefusal(
            f"{code}: this task's trace ({path}) attests {count} conversation(s), and the "
            f"comparative protocol is {CONVERSATIONS_PER_TASK} per task (#154). A second "
            f"invocation is a second learning unit -- the lane retried, or its spiral guard "
            f"nudged -- and a trace with no conversation in it proves nothing about the arm. "
            f"Neither is filed as a comparative observation.",
            code=code)
    fields.update({"learned": True, "conversations": count, "learning": "one-conversation",
                   "trace": TRACE})
    return fields
