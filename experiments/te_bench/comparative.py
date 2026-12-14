"""The comparative benchmark's protocol: the historical harness, one conversation, no plugin (#154/#155).

`#154` (11 December 2026) puts the main comparison back on TokenEconomizer/Microsoft's
historical architecture. The benchmark orchestrates the mechanisms -- a Micro-skills prefix at
the start of the conversation, Code Memory after a relevant tool call, and the product's own
selection, capture, contracts, admission and proposer underneath -- on the harness that already
does that (`experiments/scripts/run_experiment.py`, `te_bench/facade.py`,
`te_bench/code_memory_stage.py`). The agent's lane carries neither the plugin's install nor its
hooks. Only the benchmark learns.

This module states that protocol once, so the driver, the plan and a report cannot each read it
differently. It asks four things of a lane, and every one is read from the lane itself:

* **no plugin on it.** A runner that learns inside the container is refused: the facade folds
  the finished task too, and two learners on one task is the double learning #154 removes.
* **one conversation per task.** A lane whose own retry rule makes a task two conversations is
  refused, never quietly lowered: `ADR-0006` makes the counting unit something a report states.
* **Code Memory keeps its relay.** An arm that activates Code Memory needs a runner that names
  `code_memory_after_tool`, and a lane that refuses to spend a task when that relay cannot be
  armed (`bind` sets the switch the historical harness reads).
* **the trace is what counts.** `transcript.jsonl` is read after each task; a declared `retry`
  is a claim, and a second CLI invocation is a second learning unit even when the CLI reuses
  its session id. A conversation that announces its start and never its end did not finish, so
  it is not a learning unit either -- the trace's terminal event is what says it did.

The lane also states the one MODE it can measure a stock learned elsewhere in (#183): a frozen
stock is restored into the cell and delivered, and this lane never proposes, learns or saves
during the run (`frozen_fields`, `require_frozen`). The mode is not a second protocol -- the
protocol and the lane stay `PROTOCOL` -- and it is the lane's own, never `historical-host`'s,
whose learning happens in the container.

Two things this module deliberately is NOT:

* **not a selection by arm name.** `baseline` is also a warm-stock and a paired-run arm. The
  protocol is selected explicitly (`--benchmark-protocol historical-no-plugin`), and without
  that selection nothing here applies.
* **not the qualification gate.** Whether a lane may be launched is
  `te_bench.qualification`'s answer (#148), and every one of these arms goes through it. That
  the plugin is absent is a prerequisite a matrix row attests (`plugin: {absent: true,
  evidence: ...}`), not an exemption, and this module never calls a lane qualified.
"""
from .mechanism_arms import FOUR_ARMS

__all__ = [
    "PROTOCOL", "CONVERSATIONS_PER_TASK", "PLUGIN", "PLUGIN_LANE_PREFIX", "TRACE",
    "HISTORICAL_CONFIGURATION", "FOUR_ARMS",
    "ComparativeRefusal", "protocol_fields", "plugin_statement", "require_protocol_name",
    "require_selection",
"require_protocol", "bind",
    "require_no_plugin_lane", "require_one_conversation", "require_relay",
    "require_single_attempt", "require_known_terminal", "conversations_in_trace",
    "trace_facts", "terminal_events", "attest_task", "export_trace",
    "TERMINAL_EVENTS", "EXPORT_TRACE", "EXPORT_TRACES", "VIBE_OUTCOMES",
    "FROZEN", "FROZEN_LANES", "require_frozen", "frozen_fields",
]

# The protocol's name, as a launch states it. Deliberately not the `protocol` row key: that one
# names the warm-stock measurement (#106), and two protocols sharing one field would let a
# paired report read a comparative row as a warm one.
PROTOCOL = "historical-no-plugin"

# The matrix configuration a comparative run is filed under. The configuration is part of the
# lane identity, so a plan asks about `historical-no-plugin` and a historical run asks about
# `historical-host` -- two lanes, two rows, never a wildcard that means whichever exists.
HISTORICAL_CONFIGURATION = "historical-host"

# The MODE in which this lane measures a stock learned elsewhere (ticket #183): the stock is
# restored into the cell, delivered after a tool call, and never proposed, learned from or
# saved during the run. A mode, never a protocol -- the protocol and the lane stay `PROTOCOL`,
# so a frozen cell is filed under a name this module already states and no report can read it
# as a protocol of its own (the `protocol` row key is the warm-stock measurement's, #106).
FROZEN = "frozen-stock"

# The lanes a frozen stock may be measured on. `historical-host` builds the plugin this
# checkout packages: its learning is the container's (#137/#154), so a supplied stock would be
# delivered by a lane that also learns, and the measurement would be of neither mode.
FROZEN_LANES = (PROTOCOL,)

# One task executed = one finished conversation = one learning unit (#154).
CONVERSATIONS_PER_TASK = 1

# What a row states about the plugin: not off and not disabled -- absent. A silenced install is
# still an install; this lane has none.
PLUGIN = "absent"

# The module every plugin-native lane lives under: structural, not declared, so a runner whose
# class comes from it is refused even when a caller never spelled the plugin's name.
PLUGIN_LANE_PREFIX = "te_harness.docker_native"

# The trace a lane writes per task and this module reads.
TRACE = "transcript.jsonl"

# An agent whose CLI states how a run ended in a per-invocation export, instead of writing a
# Claude-shaped `result` line: the harness copies the CLI's own record beside the task's trace,
# one line per invocation. Read verbatim -- the harness never appends a line of its own, so a
# run that was killed leaves no line and attests nothing.
EXPORT_TRACE = "vibe-exports.jsonl"

# Vibe's closed end-of-run taxonomy (`vibe/app_server/run_export.py`, `RunOutcome`, 3.2.1):
# every headless run ends in exactly one of these, written to the `--output-dir`'s export.json.
# It is the terminal this lane has, and it is the CLI's statement, not this module's.
VIBE_OUTCOMES = (
    "finished", "usage_error", "config_error", "infrastructure_failure", "turn_limit",
    "token_limit", "price_limit", "deadline", "terminated", "length", "refusal", "aborted",
)

# Which artifact carries an agent's per-task evidence, when it is not the trace above.
EXPORT_TRACES = {"vibe": EXPORT_TRACE}


class ComparativeRefusal(RuntimeError):
    """This arm may not run on this lane, and the reason has a stable name.

    `code` is one of `unknown-protocol`, `protocol-arm`, `plugin-on-lane`,
    `multi-conversation`, `no-code-memory-relay`, `relay-not-refusing`, `no-trace`. Nothing here
    returns a warning, a lower setting or a zero: a protocol that does not hold is not softened
    into one that runs.
    """

    code = "refused"

    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code or type(self).code

    def as_dict(self):
        return {"code": self.code, "message": str(self)}


def protocol_fields():
    """What every row of a comparative run states about the protocol that produced it."""
    return {"benchmark_protocol": PROTOCOL,
            "conversations_per_task": CONVERSATIONS_PER_TASK,
            "plugin": PLUGIN}


def plugin_statement(configuration=None):
    """The `versions.plugin` the lane filed under `configuration` states (#157).

    The driver's cell, the planner's sweep and the launchers' plan gate ask THIS function, so
    one plan cannot be authorized on one surface and refused on the next. It exists because a
    gate that stated nothing left `conforms()` skipping the plan's versions: a document
    written for another plugin version was approved by the launcher and refused by the first
    cell -- two answers to the one question #157 requires the three entry points to share.

    `historical-no-plugin` installs no plugin, so its statement is `PLUGIN` ("absent") and no
    file has a say in it. `historical-host` builds the plugin this checkout packages, which
    this module cannot read for a lane it only names: its statement is the plan module's
    "measure the manifest" word, imported there so that word is spelled once. Any other
    configuration is a refusal -- a lane whose plugin condition nobody stated must not be read
    as "no constraint", the same distinction the plan makes between absent and unwritten.
    """
    from te_harness import campaign_plan

    name = str(configuration or HISTORICAL_CONFIGURATION)
    if name == PROTOCOL:
        return PLUGIN
    if name == HISTORICAL_CONFIGURATION:
        return campaign_plan.PLUGIN_UNSET
    raise ComparativeRefusal(
        f"unknown-configuration: {name!r} is not a lane this module states. It states "
        f"{PROTOCOL!r}, which runs with no plugin on it, and {HISTORICAL_CONFIGURATION!r}, "
        f"which builds the plugin this checkout packages. A lane whose plugin condition "
        f"nobody states cannot be asked about a plan's versions.plugin, and an unknown "
        f"state is not the same answer as 'no constraint'.",
        code="unknown-configuration")


# ---- the frozen stock (#183) --------------------------------------------------------------
def require_frozen(configuration):
    """The lane a frozen stock is measured on, or a refusal NAMING the lane that was asked for.

    A frozen stock is the comparative lane's own measurement mode (#183): the stock was learned
    elsewhere, this lane restores it and never learns from the run, so the two refusals the
    tickets #125/#126 relied on -- a protocol selector that accepts one name, a warm-stock
    launch that refuses the historical lane -- no longer leave the mode unreachable. What stays
    refused is a frozen stock on a lane that cannot host it: `historical-host` builds the plugin
    this checkout packages and learns inside the container, so a supplied stock there would be
    delivered by a lane that also learns, and the cell would be filed under a lane whose plugin
    condition is the opposite of "frozen".
    """
    name = str(configuration or "")
    if name not in FROZEN_LANES:
        raise ComparativeRefusal(
            f"frozen-lane: a frozen Code Memory stock is measured on the lane this module states "
            f"for it ({', '.join(FROZEN_LANES)}: the historical harness, one conversation per "
            f"task, no plugin on it), not on {name or 'an unnamed lane'!r}. A lane whose "
            f"learning is the container's -- {HISTORICAL_CONFIGURATION!r} -- would deliver a "
            f"supplied stock from a lane that also learns, and its cell would be filed under a "
            f"plugin condition the frozen mode contradicts. Launch the frozen pairs on "
            f"--benchmark-protocol {PROTOCOL}.",
            code="frozen-lane")
    return name


def frozen_fields(configuration=None):
    """What a frozen run DECLARES on every row: the mode it applied, and the lane it ran on.

    One function, so the declaration and the refusal cannot disagree: a lane that may not host
    a frozen stock is refused here (`require_frozen`), before the run states anything about
    itself. The values are the launch's own answer, not a caller's -- `run_experiment.py` asks
    with the configuration it resolved (`lane_configuration`), and `warm_stock`'s in-cell
    manifest carries the same three words.
    """
    return {"code_memory_frozen": True, "lane": require_frozen(configuration)}


# ---- selection ---------------------------------------------------------------------------
def require_protocol_name(name):
    """The protocol called `name`, or a refusal: this module states exactly one.

    The name lives here so a second caller -- the driver's `lane_configuration` -- cannot
    accept a truthy string as a protocol. `PROTOCOL` is a lane identity in the qualification
    matrix, so a near-miss spelling files a run under a lane that does not exist.
    """
    if str(name or "") != PROTOCOL:
        raise ComparativeRefusal(
            f"unknown-protocol: {name!r} is not a protocol this module states. The comparative "
            f"benchmark runs {PROTOCOL!r} (#154): the historical harness, one conversation per "
            f"task, no plugin on the lane. A different protocol needs its own statement and its "
            f"own proof -- not a spelling this module silently accepts.",
            code="unknown-protocol")
    return PROTOCOL


def require_selection(arm, name):
    """The selected protocol, or a refusal. `name` is the launch's own statement.

    Two refusals, because a launch can be wrong in two ways: a protocol this module does not
    state (`unknown-protocol`) and an arm the stated protocol does not govern
    (`protocol-arm`). Neither falls back to a name match on `arm`.
    """
    require_protocol_name(name)
    if arm not in FOUR_ARMS:
        raise ComparativeRefusal(
            f"protocol-arm: {arm!r} is not one of the four arms the comparative benchmark "
            f"compares ({', '.join(FOUR_ARMS)}). Every other arm keeps whatever it had: a "
            f"warm-stock cell, a paired run and a plugin lane are not this protocol, and running "
            f"one under this tag would file a different measurement under its name.",
            code="protocol-arm")
    return PROTOCOL


# ---- what the lane must be ---------------------------------------------------------------
def _lane_module(runner, spec=""):
    """The module the lane's learner is built from: the runner's, or the `module:factory`."""
    module = str(getattr(type(runner), "__module__", "") or "")
    if module.startswith(PLUGIN_LANE_PREFIX):
        return module
    declared = str(spec or "").split(":", 1)[0]
    return declared if declared.startswith(PLUGIN_LANE_PREFIX) else ""


def _activates_code_memory(arm):
    """Whether this arm asks the runner for the Code Memory relay, read from its own config."""
    from .arms import ARMS
    return bool(ARMS[arm].cfg().code_memory.enabled)


def require_no_plugin_lane(runner, spec=""):
    """Refuse a lane that learns inside the container, for a comparative arm.

    Two signals, either sufficient: a runner built from the plugin-native package (its Series
    installs the bundle and its hooks fold the task), or a runner that declares
    `plugin_learning = True`. A plugin disable switch would not be enough -- an install the lane
    merely silences is still an install #154 does not put on this path.
    """
    module = _lane_module(runner, spec)
    if module or getattr(runner, "plugin_learning", False) is True:
        raise ComparativeRefusal(
            f"plugin-on-lane: {module or type(runner).__name__} is a plugin-native lane, and the "
            f"comparative benchmark runs WITHOUT the plugin (#154): the plugin installs, its "
            f"hooks fold the task, and the facade would fold it again -- two learners, one task. "
            f"Run these arms on the historical harness (`te_harness.webbench:make_runner`) and "
            f"keep the plugin's integration proofs on their own lane.",
            code="plugin-on-lane")


def require_one_conversation(runner):
    """Refuse a lane whose own retry rule makes one task more than one conversation.

    The number is read from the lane (`retry`, the attribute every Web-Bench runner carries),
    never from an environment variable read a second time here: a runner constructed at two
    attempts and an environment saying one is a lane nobody can state. A lane with no retry rule
    (SWE-bench) satisfies this by construction.
    """
    attempts = getattr(runner, "retry", None)
    if attempts is None:
        return CONVERSATIONS_PER_TASK
    if int(attempts) != CONVERSATIONS_PER_TASK:
        raise ComparativeRefusal(
            f"multi-conversation: this lane runs {int(attempts)} conversation(s) per task, and "
            f"the comparative protocol is {CONVERSATIONS_PER_TASK} (#154: a task executed is a "
            f"finished conversation and one learning unit). Construct the lane at one attempt "
            f"for this run (`TE_WEBBENCH_RETRY={CONVERSATIONS_PER_TASK}`, which the driver sets "
            f"when the protocol is selected) rather than running a lane that makes more.",
            code="multi-conversation")
    return int(attempts)


def require_relay(runner, spec=""):
    """Refuse a runner that cannot deliver Code Memory after a tool call.

    Two proofs, both needed before a paid task. The agent must HAVE a delivery channel --
    Code Memory is documented for a list of hosts, and its hook payload and answer are each
    agent's own, so a host with no adapter cannot deliver it however the lane is wired. And
    the runner must name the hook in its `run_task`: `**run_kwargs` alone is what a harness
    that drops it looks like from here.
    """
    agent = str(getattr(runner, "agent", "") or "")
    if agent:
        from tokeneconomizer.code_memory.fold import CODE_MEMORY_HOSTS
        from tokeneconomizer.plugin.hosts import HOSTS

        if agent not in CODE_MEMORY_HOSTS or agent not in HOSTS:
            raise ComparativeRefusal(
                f"no-code-memory-relay: {agent!r} has no Code Memory delivery channel. Code Memory "
                f"is documented for {', '.join(CODE_MEMORY_HOSTS)}, and a hook is answered in "
                f"each agent's own payload shape, so a lane on another host would file rows "
                f"for an arm that cannot deliver. Run these arms on a host that has one.",
                code="no-code-memory-relay")
    import inspect

    try:
        params = inspect.signature(runner.run_task).parameters
    except (AttributeError, TypeError, ValueError):
        params = {}
    if "code_memory_after_tool" not in params:
        raise ComparativeRefusal(
            f"no-code-memory-relay: this arm activates Code Memory, but runner "
            f"{spec or type(runner).__name__!r} does not name a `code_memory_after_tool` "
            f"parameter. A runner that took the hook in **run_kwargs and dropped it would file "
            f"rows that look like a Code Memory cell with nothing injected. The relay is the "
            f"harness's (`te_bench.code_memory_channel`, `te_bench.code_memory_stage`); a lane with "
            f"none cannot host this arm.",
            code="no-code-memory-relay")
    return True


def bind(runner):
    """Turn on the lane's strict relay for this run: return `runner`.

    The historical harness registers the agent's `PostToolUse` hook and PROBES it. On a
    historical run a probe that fails is logged and the task still runs (its row says
    `code_memory_channel_installed: false`); under this protocol that would spend a paid task on a
    lane that delivers nothing, so the bound lane refuses BEFORE the agent's CLI starts. The
    lane opts into that behaviour by declaring `refuses_broken_relay = True`, which
    `require_protocol` reads.
    """
    setattr(runner, "comparative_protocol", PROTOCOL)
    return runner


def require_known_terminal(runner=None, spec="", agent=None):
    """Refuse a lane whose agent's terminal trace event this module cannot state.

    The protocol counts FINISHED conversations, so it has to know what "finished" looks like on
    the host it runs. Guessing a union would read the first unlisted CLI's trace as a run that
    never ended -- every task filed `unfinished`, nothing learned, the whole arm paid for and
    empty. Refused at launch instead, and the fix is to add that agent's event with a trace
    that proves it.
    """
    agent = str(agent or getattr(runner, "agent", "") or "")
    if terminal_events(agent) is not None:
        return agent
    raise ComparativeRefusal(
        f"no-terminal-marker: this protocol counts a FINISHED conversation, and "
        f"{agent or 'this runner'!r} has no terminal trace event stated here "
        f"(known: {', '.join(sorted(TERMINAL_EVENTS))}). Adding one means pinning the event "
        f"its CLI writes when a conversation ends -- not assuming it ends like Claude's.",
        code="no-terminal-marker")


def require_protocol(arm, runner=None, spec=""):
    """The protocol, or the refusal. Returns the row fields, or None for an arm it does not govern.

    `None` is deliberate: this module is asked about ONE protocol, and a caller that did not
    select it gets no new rule. Nothing here decides whether the lane may run -- that is
    `te_bench.qualification`.
    """
    if arm not in FOUR_ARMS:
        return None
    require_known_terminal(runner, spec)
    require_no_plugin_lane(runner, spec)
    require_one_conversation(runner)
    if _activates_code_memory(arm):
        require_relay(runner, spec)
        # A SYNTHETIC lane (`spec == 'stub'`) starts no CLI and probes no channel: it calls the
        # hook itself, so the guarantee this rule protects -- no paid task spent on a lane whose
        # delivery channel cannot be armed -- has nothing left to protect. It is read off the
        # launch's own marker, the one `gate_qualified_lane` already treats as no lane at all,
        # and its rows say `learning: synthetic` rather than attesting a delivery.
        if not str(spec or "") == "stub" and not getattr(runner, "refuses_broken_relay", False):
            raise ComparativeRefusal(
                f"relay-not-refusing: {spec or type(runner).__name__!r} accepts the Code Memory "
                f"relay but does not refuse a task whose relay cannot be armed, so a broken "
                f"channel would be paid for and filed as an arm that delivered nothing (#154/#155). "
                f"Use a lane that refuses before the agent's CLI starts, or an arm without "
                f"Code Memory.",
                code="relay-not-refusing")
    return protocol_fields()


def require_single_attempt(run_kwargs):
    """Refuse a per-task run that would invoke the agent more than once.

    `require_one_conversation` reads the LANE's retry rule, which is a declaration. This reads
    the run the driver is about to make: an arm whose `run_kwargs` carries a spiral guard
    re-invokes the agent in the same container on top of its own edits, i.e. a second
    conversation inside one task -- the retry #154 removes, spelled through the mechanism
    instead of through `retry`.
    """
    if not (run_kwargs or {}).get("spiral_guard"):
        return True
    raise ComparativeRefusal(
        "multi-conversation: this arm's run_kwargs carries a spiral guard, and the comparative "
        "protocol runs ONE conversation per task (#154). A nudge re-invokes the agent in the "
        "same container: that is a second conversation inside one task, and it would make the "
        "arm's learning unit differ from the baseline's. Run the comparative arms with the "
        "spiral disabled rather than lowering its budget.",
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


# The event each CLI writes when a conversation ENDS, by agent. A start with no terminal is a
# conversation that never finished -- a killed container, a hung CLI, a stream cut at
# `TE_TASK_TIMEOUT` -- and #154 counts a FINISHED conversation as one learning unit, never a
# started one.
#
# Per agent, not a union, and `None` for a host this module does not state: "we cannot tell"
# must never be filed as "it did not finish", which is what a union would do to the first
# Copilot or Pi trace nobody had checked. An unstated host is refused before the first task
# (`require_known_terminal`), so the gap costs a launch rather than a paid, empty arm.
TERMINAL_EVENTS = {
    "claude": ("result",),
    "codex": ("turn.completed",),
    "vibe": VIBE_OUTCOMES,
}


def terminal_events(agent):
    """The events that end a conversation on `agent`, or None when this module cannot say."""
    return TERMINAL_EVENTS.get(str(agent or ""))


def conversations_in_trace(run_dir, agent="claude"):
    """How many conversations the agent actually started in `run_dir`, read from its trace.

    A conversation is one CLI invocation, and the CLI's `system`/`init` marker is what announces
    one: two invocations are two conversations even when the CLI RESUMES the same session and
    repeats its id, which is why the markers are counted first. A CLI that emits no marker falls
    back to distinct session ids, which is the weaker evidence and is all that lane offers.

    `(count, path)`; `count` is 0 when the trace is absent, empty, or carries neither signal,
    which the caller must read as "not attested" rather than as "one".
    """
    count, _terminals, path = trace_facts(run_dir, agent)
    return count, path


def export_trace(agent):
    """The per-invocation export this agent's CLI writes, or None when it writes a `result` line.

    An agent is named here only when its CLI states its own end in an artifact of its own; the
    alternative -- teaching the harness to append a `result` line to a trace whose CLI never
    emits one -- would make the trace say something the CLI did not.
    """
    return EXPORT_TRACES.get(str(agent or ""))


def trace_facts(run_dir, agent="claude"):
    """`(conversations, terminals, path)`: what the task's own trace proves.

    Both numbers are needed. `conversations` says how many CLI invocations began;
    `terminals` says how many of them announced an end. A trace that carries starts and no
    terminal is the shape of every killed or timed-out run, and it must not be attested as a
    learning unit just because a session id appeared in it.

    An agent this module states no terminal for counts zero terminals: the caller refuses
    before it gets here (`require_known_terminal`), and a caller that skipped that check gets
    "unfinished" rather than a free pass.
    """
    import os

    events = terminal_events(agent) or ()
    export = export_trace(agent)
    path = os.path.join(str(run_dir), export or TRACE)
    if export:
        # One line is one invocation the CLI itself recorded when it ended, with the `outcome`
        # its closed taxonomy gives. Two lines stay two conversations even when they share a
        # session id (a resumed session): the invocation count is what the protocol bounds.
        begins = terminals = 0
        sessions = []
        try:
            for event in _events(path):
                if event.get("outcome") not in events:
                    continue
                begins += 1
                terminals += 1
                sid = event.get("session_id")
                if sid and sid not in sessions:
                    sessions.append(sid)
        except OSError:
            return 0, 0, path
        return (begins or len(sessions)), terminals, path
    sessions, begins, terminals = [], 0, 0
    try:
        for event in _events(path):
            if event.get("type") == "system" and event.get("subtype") == "init":
                begins += 1
            if event.get("type") in events:
                terminals += 1
            sid = event.get("session_id") or event.get("sessionId")
            if sid and sid not in sessions:
                sessions.append(sid)
    except OSError:
        return 0, 0, path
    return (begins or len(sessions)), terminals, path


def _never_started(row):
    """Whether the agent never ran this task at all.

    A container that never started bought no conversation, so `#154` says such a task must not
    advance the cadence: it folds nothing and is still filed. A task whose GRADING failed did
    run and stays an observation. Everything else is decided by the trace -- a row that claims
    execution and leaves no trace is not silently "unexecuted", it is unattested and refused.
    """
    return bool(row.get("start_error")
                or row.get("api_error_status") == "container_start_failed")


def attest_task(arm, row, run_dir, synthetic=False, agent=None):
    """What this task is, in protocol terms, for an arm the protocol governs. None otherwise.

    Returns the row's protocol fields plus `learned`, `conversations` and `learning`. `learned`
    false means: do not fold this task, do not advance the cadence, do not call the proposer --
    it was not a learning unit. `learned` true means exactly one conversation, proven by the
    trace; anything else is refused here rather than filed.

    `synthetic` is the driver's `stub`: it runs no agent, so its row is labelled and excluded
    from the learned counts instead of being dressed in a fabricated trace.
    """
    if arm not in FOUR_ARMS:
        return None
    fields = protocol_fields()
    if synthetic:
        fields.update({"learned": False, "conversations": 0, "learning": "synthetic",
                       "evidence": "synthetic"})
        return fields
    if _never_started(row):
        fields.update({"learned": False, "conversations": 0, "learning": "unexecuted"})
        return fields
    agent = require_known_terminal(agent=agent or row.get("agent"))
    count, terminals, path = trace_facts(run_dir, agent)
    if count != CONVERSATIONS_PER_TASK:
        raise ComparativeRefusal(
            f"{'multi-conversation' if count > CONVERSATIONS_PER_TASK else 'no-trace'}: this "
            f"task's trace ({path}) attests {count} conversation(s), and the comparative "
            f"protocol is {CONVERSATIONS_PER_TASK} per task (#154). A second invocation is a "
            f"second learning unit, and a row that claims execution with no trace in it proves "
            f"nothing about the arm. Neither is filed as a comparative observation.",
            code="multi-conversation" if count > CONVERSATIONS_PER_TASK else "no-trace")
    if terminals < count:
        # Started and never ended: the CLI was killed, hung, or cut at the task timeout. The
        # task was paid for, so the row stays -- but it is not a learning unit, and folding it
        # would advance the cadence on a conversation that never finished.
        fields.update({"learned": False, "conversations": count, "learning": "unfinished",
                       "terminal_events": terminals})
        return fields
    fields.update({"learned": True, "conversations": count, "learning": "one-conversation",
                   "trace": TRACE, "terminal_events": terminals})
    return fields
