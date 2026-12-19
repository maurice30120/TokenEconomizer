"""Code Memory on a benchmark stream: the real cycle, delivered after a tool call.

This is the harness side of `tokeneconomizer/code_memory/`, not a second Code Memory. It drives
the same objects the plugin's fold and PostToolUse hook drive:

  * the SAME state (`code_memory.stage.CodeMemory`, keyed as the plugin keys it) -- so a
    Code Memory admitted here is admitted by the real engine, proofs built and verified by
    `proof.verify_proof` and refused when they do not hold;
  * the SAME mention detection (`code_memory.mentions.named_files`) and the SAME selection
    (`CodeMemory.selection`);
  * the SAME proposer cadence and paid-call accounting (`distiller.opt_tokens`);
  * the SAME read-time captures (`code_memory.capture`), and the SAME digest absorption
    (`CodeMemory.absorb`) split from the native fold that ticks the proposer (`CodeMemory.update`).

What the harness adds is only where each step gets its inputs:

  * a task is one conversation and ONE ATTEMPT IS ONE TREE. Web-Bench materializes each
    attempt in its own directory (`ws-attempt1`, `ws-attempt2`) with no Git metadata, so the
    same relative path in two attempts is two different files. The driver therefore ATTESTED
    the attempt to this stage -- its id, its real root, its own transcript, its captures --
    before running it (`te_bench.attempt_context`, ADR 0005). A hook call is bound to the
    active attempt, and the `cwd` a call reports is only ever a cross-check: it is never enough
    to say which tree an observation came from. A call that cannot be bound invalidates the
    measurement (`invalid`), and the runner stops the series with the reason.
  * a task is folded ONCE, chronologically, from its attempts: one digest unit per attempt,
    absorbed against that attempt's own root, then ONE native fold that advances the cadence
    and runs the proposer once. Learned state therefore does not move between the attempts of
    a task, and each attempt -- a new conversation -- gets the whole Code Memory allowance of
    one, as the plugin's own hook resets it per conversation, not per task.
  * the final root is the LAST attempt actually executed. A task whose final root is gone, or
    whose captures the wiring lost, is NOT learned from and says why: a wrong or silent
    fallback to an earlier attempt would file a Code Memory about code the agent never saw.
  * a series is repository/project x agent/model x arm x seed. The state root is the cell the
    driver hands the facade (`<results>/<arm>/<repo>_s<seed>/`), so two arms or two seeds
    cannot see each other, and a series starts empty (`fresh`). The state file's own key is
    derived from that root, not from a task's checkout.

Nothing here learns from a task the series has not run: the fold reads the transcripts of the
attempts that just ran, and reference patches are never read at all.

In a COMBINED arm (`code-memory-microskills`, ticket #74) this stage shares the product's one
proposer with micro-skills: `BenchmarkSharedProposer` wraps
`tokeneconomizer.code_memory.fold.SharedProposer`, the stage makes no paid call of its own, and
the micro-skills fold's single call proposes both kinds. Its `ledger` states what each task's
cycle proposed, admitted, refused and delivered -- per task, and for the series -- so a report
never has to sum a running total.

The row also carries `capture`: what this task's READ-TIME CAPTURE and its fold actually produced
(issue #174). A report must never confuse three questions, and they are three keys: `capture` says
what the hook kept and what the fold made of it (observations, whole and assembled apart, and the
refusals by the product's own reason), `ledger.per_task` says what admission did with a proposal,
and `cards_injected` says what delivery did after a mention. A task is then one of a closed set of
states -- `observed`, `not-in-digest`, `capture-refused`, `capture-absent`, `capture-lost`,
`no-eligible-read`, `host-read`, `n/a` -- and where the counters cannot tell two cases apart the
record says so in `limits` instead of publishing a zero that reads as a finding.
"""
import os

from tokeneconomizer.code_memory import capture as _capture
from tokeneconomizer.code_memory import mentions
from tokeneconomizer.code_memory.fold import CODE_MEMORY_HOSTS, SharedProposer
from tokeneconomizer.code_memory.provenance import Scope
from tokeneconomizer.code_memory.stage import (CODE_MEMORY_HEADER, CodeMemory, code_memory_tokens,
                                             workspace_id)
from tokeneconomizer.microskills import distiller as _distiller, GENERIC
from tokeneconomizer.plugin.store import Store
from tokeneconomizer.stage import Stage

from .attempt_context import AttemptContext
from .code_memory_artifacts import recorder
from . import code_memory_measures as _measures

# The one refusal that means a capture was never MADE for a result the lane weighed, as opposed to
# a capture that was made and refused it: `observation` names it, and the row reports the two
# cases apart (`capture-absent` / `capture-refused`).
ABSENT_CAPTURE = "capture-missing"


# The delivery header of ticket #115's A/B, and the experiment's own text: it describes the
# guarantee delivery makes -- the sources' contracts were re-verified against this checkout
# before the block was handed over -- without claiming a semantic check or exhaustiveness.
# It lives here, not in `tokeneconomizer/`, because the product does not deliver it and its
# own text makes no claims of effect; the package offers only the `header` seam that a caller
# NAMES, so this variant is dead outside the frozen-stock A/B and goes away with one commit.
TRUST_HEADER = (
    CODE_MEMORY_HEADER + "\n"
    "The source contracts backing this Code Memory were revalidated against this checkout "
    "before delivery. Use relevant Code Memory to avoid repeating exploration of the covered "
    "mechanism. Read code for details it omits, contradictions, or after relevant changes."
)


class BenchmarkSharedProposer(SharedProposer):
    """The product's ONE proposer, as a benchmark series observes it (ticket #74).

    The call, the two contexts, the independent caps, admission and the error handling are all
    `tokeneconomizer.code_memory.fold.SharedProposer`'s -- this class adds nothing to them. It
    adds what a benchmark ROW needs and the plugin does not, because the plugin's fold is one
    session and the harness's row is one task:

      * a per-task reset (`begin_task`), so a row states THIS task's tick and the series total
        stays the distiller's own cumulative `opt_tokens` -- never a second sum;
      * an honest outcome: whether the product actually made the call, or skipped the tick
        because the side call raised. A skipped tick's cost is UNKNOWN, and it is reported as
        such, never as a free call;
      * the attribution of the one call's cost (`row`), measured by the fold that paid it and
        never re-derived here, so the shared tick cannot be counted twice.
    """

    engine = "code_memory.fold.SharedProposer"
    charged_to = "optimizer_tokens"

    def __init__(self):
        super().__init__()
        self.begin_task()

    def begin_task(self):
        """Start a task with no inherited proposal state: whose stock this tick may propose
        on, and what the previous task's tick did, are both forgotten."""
        self.stage, self.root = None, None
        self.counts = None
        self.called = self.failed = False

    def propose(self, native):
        """One tick: the product's own call, and whether it happened.

        `False` means the product declined to use the shared path (no Code Memory stage to
        propose on, or no retained observation yet): the micro-skills proposer then runs its
        own call, which is one call for the tick either way.
        """
        self.counts = None              # never report the previous tick's outcome
        ran = super().propose(native)
        if ran:
            # `SharedProposer` returns True with `counts` unset when the side call RAISED:
            # its native error handling skips the tick and charges nothing.
            self.failed = self.counts is None
            self.called = not self.failed
        return ran

    def row(self, tokens):
        """This task's tick as the benchmark row states it.

        `tokens` is what the fold CHARGED the task for the tick (`optimizer_tokens`, the field
        the cost basis sums): the same number, not a second one. A tick whose side call raised
        reports `None` -- unavailable, never zero -- and a tick that had nothing to propose
        says so.
        """
        if self.failed:
            kind, charged = "failed", None
        elif self.called:
            kind, charged = "shared", round(float(tokens or 0.0), 3)
        elif tokens:
            # The product declined the shared path and the micro-skills proposer called alone.
            kind, charged = "native-only", round(float(tokens or 0.0), 3)
        else:
            kind, charged = "none", 0.0
        return {"engine": self.engine, "kind": kind, "charged_to": self.charged_to,
                "called": self.called, "failed": self.failed,
                "tokens": charged, "counts": self.counts}


class HarnessCall:
    """One executed tool call, in the shape Code Memory's mention detection reads.

    Detection asks a host adapter for `(name, args, result text, exit code)`. A runner
    already holds that from its transcript reader (`trace.load_trajectory` yields
    `(name, args, output, ok)`), so this is the two-way bridge and the matching rules stay
    in `code_memory/mentions.py`, where the plugin's live path also gets them.
    """

    def __init__(self, tool, args, output, ok=True):
        self.name = str(tool or "")
        self.args = dict(args) if isinstance(args, dict) else {}
        self.output = output if isinstance(output, str) else ""
        self.ok = ok is not False
        # The payload shape the hosts' own PostToolUse hooks carry, so `named_files` reads
        # this call exactly as it reads a live one -- a failed call names nothing.
        self.payload = {"tool_name": self.name, "tool_input": self.args,
                        "tool_response": {"content": self.output, "isError": not self.ok}}

    def tool_call(self, payload=None):
        p = payload if payload is not None else self.payload
        response = p.get("tool_response") or {}
        failed = bool(isinstance(response, dict) and response.get("isError"))
        return (str(p.get("tool_name") or ""), p.get("tool_input") or {},
                response.get("content") if isinstance(response, dict) else "",
                1 if failed else 0)


class CodeMemoryHook:
    """The hook one task's runner calls after each executed tool call, plus its attestation.

    Callable exactly as before -- `hook(tool, args, output, *, workspace, ok)` answers with the
    block to append after that result -- and carrying two optional seams the Web-Bench runner
    uses when it can:

      * `attests_attempts()`, called once per task: this runner attests its attempts, so a
        task it ran none of is a task that never ran;
      * `attest_attempt(...)`, called BEFORE the attempt runs: the harness says which attempt
        is active, in which tree, and where its own transcript is (ADR 0005);
      * `record_capture(payload)`, called by the channel at the instant a call returns: the
        bytes a host's measured read returned are pinned while they are still the bytes it
        returned (`code_memory.capture.captures` names the hosts, never a list here);
      * `invalid`, the reason this task's measurement cannot be attributed, and
        `attempts_row()`, the attestation as the row carries it.

    A runner that attests nothing (the offline stub) is not attested: the stage then keeps the
    historical rule -- the revision a call names -- and says so in its row (`attested: false`).
    """

    def __init__(self, stage):
        self.stage = stage

    def __call__(self, tool, args=None, output="", *, workspace=None, ok=True):
        return self.stage.after_tool(tool, args, output, workspace=workspace, ok=ok)

    def attests_attempts(self):
        return self.stage.attests_attempts()

    def attest_attempt(self, *, attempt_id, index, root, transcript, container_root=None):
        return self.stage.attest_attempt(attempt_id=attempt_id, index=index, root=root,
                                         transcript=transcript, container_root=container_root)

    def record_capture(self, payload):
        return self.stage.record_capture(payload)

    @property
    def invalid(self):
        return self.stage.invalid

    def attempts_row(self):
        return self.stage.attempts.row()


class CodeMemoryStage(Stage):
    """Code Memory around one task of a stream: inject while it runs, fold it after."""

    name = "code_memory"

    def __init__(self, cfg, repo, results_root, fresh, runner=None, optimizer_model="agent",
                 agent=None, shared=None, frozen=False, delivery_header=None):
        """`results_root` is the series' cell (see the module docstring) and `agent` the
        host whose transcript schema the fold reads. `runner` supplies the paid proposer
        call; Code Memory on a host with no verified delivery channel is refused rather than
        run, because its rows would look like a Code Memory result with no injection in it.

        `shared` is the ONE proposer a combined arm shares with micro-skills (ticket #74).
        Given one, this stage makes NO paid call of its own: it folds, publishes its stock to
        the shared proposer, and lets the micro-skills fold's single call propose both kinds.
        The cost is then charged once, by the fold that paid it.

        `frozen` is the warm-stock measurement phase (ticket #106): the stock was restored
        from a validated snapshot, and `after_task` never proposes, learns or saves -- while
        `after_tool` keeps delivering and revalidating contracts exactly as before. The
        default False is the historical learning behaviour, unchanged.

        `delivery_header` is the text the delivered block opens with. `None` -- the default --
        is the product's own (`code_memory.stage.CODE_MEMORY_HEADER`), and the one other value
        anything passes is ticket #115's variant, which only the warm-stock A/B's variant arm
        names. An argument of the arm, never a setting.
        """
        if agent not in CODE_MEMORY_HOSTS:
            raise RuntimeError(
                f"Code Memory is documented for {', '.join(CODE_MEMORY_HOSTS)}, not {agent!r}: "
                f"this host has no delivery channel the plugin verifies, so an arm on it "
                f"would be filed as a Code Memory result with nothing injected")
        self.cfg = cfg
        self.repo = repo
        self.results_root = results_root
        self.agent = agent
        self.series = workspace_id(repo, results_root)
        self.shared = shared
        self.frozen = bool(frozen)
        self.delivery_header = delivery_header or CODE_MEMORY_HEADER
        if shared is not None:
            runner = None           # the shared tick pays for both, once
        self.code_memory = (
            CodeMemory(self.series, runner=runner, model=optimizer_model, vocab=GENERIC) if fresh
            else CodeMemory.load(self.series, results_root, runner=runner,
                                model=optimizer_model, vocab=GENERIC))
        self.code_memory.host = agent
        # The novelty presentation policy (spec #274), threaded from the arm's
        # `CodeMemoryConfig.novelty` exactly as the plugin's fold threads
        # `code_memory_novelty`: the two paths must run the same policy for a parity
        # comparison to mean anything.
        self.code_memory.novelty = "on" if getattr(cfg, "novelty", True) else "off"
        self.code_memory.history.key = self.code_memory._novelty_key()
        self.workspace = None       # the revision this task's proofs are verified against
        self._given = []            # the cards this conversation was given
        self._tokens = 0            # the allowance they used
        self.injected = 0           # cards delivered over the series
        self.injected_tokens = 0     # context tokens those cards cost, over the series
        self.calls = 0              # tool calls that named something Code Memory covers
        # The learning ledger (ticket #74): what each task's fold proposed, admitted and
        # refused, and what its calls were given. `series` is the closed total of the tasks
        # BEFORE the current one; the current task is measured against `_task`, a snapshot
        # taken when it started. Both are reads -- `row()` never increments anything -- so a
        # report can ask for the row as often as it likes without counting a task twice.
        self.series_totals = self._empty_ledger()
        self._task = None
        # The attempts of the CURRENT task, as the harness attests them. Empty for a runner
        # that cannot attest (the offline stub): the series is then not attested at all.
        self.attempts = AttemptContext(self.series)
        self.attests = False        # whether THIS task's runner attested its attempts
        self.invalid = None         # why this task's measurement cannot be attributed
        self.skipped = None         # why this task was not learned from, None when it was
        # What `observation._recovered` -- the additive lane -- reported for THIS task's fold:
        # how many observations it added, how many one window covered alone, how many several
        # covered between them, how many windows it weighed as pieces, and what it refused by
        # name. None when the lane attempted nothing, so "the lane says nothing was presented"
        # stays distinguishable from "the lane never ran" (#196).
        self.recovered = None
        self._open = None           # the attempt whose conversation is under way
        # Read-time captures belong to the series, beside its state, exactly as the plugin
        # keeps them beside its own: one store, one lock, the existing layout.
        self.store = Store(results_root)
        self.artifacts = recorder(self.series, results_root, self.code_memory)
        self.hook = CodeMemoryHook(self)
        # What this task's read-time capture and its fold produced (issue #174), accumulated as
        # the task folds and reported by `row()`. It is built during the fold because a successful
        # fold DISCARDS the capture store: the row is the record, and nothing re-reads it later.
        self._capture_row = self._empty_capture()
        # What DELIVERY did on this task's calls (issue #174): the other half of the same
        # question, and a different held key on purpose -- a capture that folded into an
        # observation is evidence, and a card a call was given is a delivery.
        self._delivery_row = self._empty_delivery()

    # ---- what the harness attests -----------------------------------------------------------
    def attests_attempts(self):
        """Declare that this task's runner attests its attempts, before it runs any of them.

        A task the stream never reached has no attempt to attest, and that is not the same
        fact as a series whose runner cannot attest at all (the offline stub): the first
        learns nothing because nothing ran, the second keeps the historical rule. So the
        runner says which it is once per task, and `after_task` can tell the two apart.
        """
        self.attests = True

    def attest_attempt(self, *, attempt_id, index, root, transcript, container_root=None):
        """Record the attempt the runner is about to run, and arm its capture store.

        Called BEFORE the agent runs. The capture directory is created here rather than on the
        first capture, so a store the wiring LOST (deleted, redirected, unmounted) can be told
        apart at the fold from an attempt that simply read nothing in part: only the second one
        is a normal absence of evidence.

        Which hosts have a read-time lane is the Code Memory package's to say
        (`capture.captures`), exactly as the plugin's hook asks it: a host whose reads nothing
        pins has no store to create, and its attempt carries none.

        `container_root` is the path the agent saw the tree at, when it did not run in `root`
        itself -- a task container mounts the attested tree at a fixed path, and the CLI's
        session metadata records that one. Declared by the runner, never read back from the
        agent's own recording (ADR-0008).
        """
        self.attests = True
        capture_dir = None
        if _capture.captures(self.agent):
            capture_dir = _capture.session_dir(self.store, attempt_id)
            os.makedirs(capture_dir, exist_ok=True)
        return self.attempts.attest(attempt_id=attempt_id, index=index, root=root,
                                    transcript=transcript, captures=capture_dir,
                                    container_root=container_root)

    def record_capture(self, payload):
        """Pin what a measured read returned, at the instant it returned, in the active attempt.

        Keyed by the attempt, so the fold that reads it back is the fold of the attempt that
        made the read. The payload is read in the shape of THIS lane's host (`capture.record`'s
        `host`), and a host the capture module does not measure records nothing, exactly as it
        would have before the lane existed: the read it belongs to is then simply not evidence.
        A payload whose tree cannot be told records nothing either.
        """
        if not _capture.captures(self.agent) or not isinstance(payload, dict):
            return None
        attempt, _reason = self.attempts.bound_to(payload.get("cwd"))
        if attempt is None or not attempt.captures:
            return None
        try:
            if self.artifacts:
                self.artifacts.calls.setdefault(attempt.id, []).append(
                    payload.get("tool_call_id") or payload.get("tool_use_id"))
            _capture.record(self.store, attempt.id, _CaptureContext(attempt.root), payload,
                            scope=Scope(None, (attempt.root,)), host=self.agent,
                            container_root=attempt.container_root)
        except Exception:                       # a hook must never fail the agent's call
            return None
        return attempt

    # ---- while the task runs ---------------------------------------------------------------
    def run_kwargs(self, task):
        """The live injection hook, and this task's own attestation.

        `hook(tool, args, output, *, workspace, ok)` answers with the block to append after
        that result, `""` when the call names nothing Code Memory covers.
        """
        self._given, self._tokens = [], 0
        self.attempts = AttemptContext(self.series,
                                       task.get("instance_id") if isinstance(task, dict) else None)
        self.attests, self.invalid, self.skipped, self._open = False, None, None, None
        # A new task reports its OWN capture and delivery, never the previous one's (#174).
        self._capture_row = self._empty_capture()
        self._delivery_row = self._empty_delivery()
        if self.artifacts:
            self.artifacts.begin(self.attempts.task)
        self._close_task()
        if self.shared is not None:
            # A row states this task's tick: the previous task's stock and outcome are not
            # this one's, and the series total is the distiller's own cumulative cost.
            self.shared.begin_task()
        return {"code_memory_after_tool": self.hook}

    def after_tool(self, tool, args=None, output="", *, workspace=None, ok=True):
        """What this executed call brings, computed the way the plugin computes it: the
        call's mentions, then the eligible Code Memory within what is left of the
        conversation's allowance, revalidated against the revision the agent sees."""
        self.calls += 1
        # Binding is what an ATTESTED series does. A runner that attests nothing (the offline
        # stub) keeps the historical rule: the revision the call itself names.
        attempt, reason = (self.attempts.bound_to(workspace) if self.attempts.attested
                           else (None, None))
        if reason:
            # A call nobody can attribute is not an absence of applicable Code Memory: keeping
            # it silent would let the series file a Code Memory result built on another
            # attempt's tree.
            self.invalid = reason
            return ""
        root = attempt.root if attempt is not None else (_real(workspace) or self.workspace)
        if not root or not os.path.isdir(root):
            # A call whose tree this host cannot open can name nothing it can prove. Answering
            # `{}` and saying nothing else is what let an arm report 78 hook calls, one
            # injectable entry and zero delivered characters with no reason on the row (#174):
            # silence there is indistinguishable from "no Code Memory covers this call".
            self.invalid = (f"the call reports {workspace!r}, which no attested tree answers to: "
                            f"the root {root!r} is not a directory this process can read")
            return ""
        if attempt is not None:
            # One attempt is one conversation: its own Code Memory allowance, and the learned
            # state frozen where the previous attempt left it -- never reset by hand, and
            # never advanced by a continuation or a compaction of the same conversation.
            if attempt is not self._open:
                self._open_conversation(attempt)
        self.code_memory.workspace = root
        call = HarnessCall(tool, args, output, ok)
        named = mentions.named_files(call, call.payload, self.code_memory.nameable(),
                                     cwd=_real(workspace) or root, root=root)
        # What this call brought, counted where it is decided (issue #174): a call that named
        # nothing, one the allowance had nothing left for and one nothing injectable covered are
        # three different silences, and the delivery half keeps them apart.
        self._delivery_row["calls"] += 1
        if not named:
            self._note_delivery("no-mention")
            return ""
        self._delivery_row["mentions"] += 1
        facts = self.cfg.max_cards - len(self._given)
        tokens = self.cfg.max_tokens - self._tokens
        if facts <= 0 or tokens <= 0:
            self._note_delivery("allowance-spent")
            return ""
        text, chosen = self.code_memory.selection(mentions=named, max_facts=facts,
                                                max_tokens=tokens, given=self._given,
                                                header=self.delivery_header)
        if text:
            cost = code_memory_tokens(text)
            self._tokens += cost
            self.injected_tokens += cost
            self.injected += len(chosen)
            self._delivery_row["cards"] += len(chosen)
            if self.artifacts:
                self.artifacts.observe(self.artifacts.delivery, chosen, self._delivery_row["calls"])
            self._delivery_row["chars"] += len(text)
        else:
            self._note_delivery("nothing-injectable")
        return text

    def _open_conversation(self, attempt):
        """Start this attempt's conversation: the whole allowance, and the tree it runs in."""
        self._open = attempt
        self._given, self._tokens = [], 0
        self.workspace = attempt.root

    # ---- after the task --------------------------------------------------------------------
    def after_task(self, task, row, run_dir_path, srow):
        """Fold the finished task into the real cycle, then report its paid cost.

        An ATTESTED task folds each attempt against its own root, from its own transcript and
        captures, then folds the task once for the cadence and the proposer. A task the series
        did not execute -- unreached after a broken stream -- learns nothing and does not move
        the cadence: it is not a task the series ran.

        A runner that attests nothing (the offline stub) keeps the historical path: one
        aggregated transcript, folded against the revision the row or the hook names.

        A FROZEN stage (the warm-stock measurement phase, ticket #106) folds nothing at
        all: no absorb, no cadence advance, no proposer tick, no save -- the restored
        stock is measured exactly as it was snapshotted. Delivery is not frozen:
        `after_tool` above keeps selecting, contract-checking and injecting on every
        call, which is the whole point of the reuse measurement.
        """
        if self.frozen:
            self._capture_not_folded("frozen: the measurement phase folds nothing, so there is "
                                     "no capture to read")
            self._close_delivery()
            srow["code_memory"] = self.row()
            return 0, "code-memory-frozen"
        self.recovered = None       # never the previous task's lane record
        if self.attempts.attested:
            paid = self._fold_attempts(task, run_dir_path, srow)
        elif self.attests:
            # The runner attests its attempts and this task had none: the stream broke before
            # it ran (an unreached Web-Bench task). It is not a task the series executed, so
            # it learns nothing and the cadence does not move for it.
            self._capture_not_folded("no-executed-attempt: the stream stopped before this task")
            paid = self._skip(srow, "no-executed-attempt: the stream stopped before this task")
        else:
            # No attestation at all (the offline stub): nothing armed a capture store, so this
            # row cannot say anything about a read-time capture (#174).
            self._capture_not_folded("the runner attested no attempt, so no capture store was "
                                     "armed for this task: N/A, never a zero")
            paid = self._fold_unattested(task, row, run_dir_path, srow)
        srow["code_memory"] = self.row()
        return paid, "code_memory"

    def _fold_attempts(self, task, run_dir_path, srow):
        """One task's attested attempts, chronologically, then one fold for the task."""
        attempts = list(self.attempts.attempts)
        # The final root is the LAST attempt actually executed, never an earlier one: a
        # Code Memory learned here must hold against the tree the task ended in.
        final = attempts[-1]
        self.workspace = final.root
        self.code_memory.workspace = final.root
        # Admission's second control: a contract must also hold in this tree, so a card learned
        # from an earlier attempt's divergent code is refused here rather than delivered later
        # (#73).
        self.code_memory.final_root = final.root
        if not final.usable():
            reason = f"no-usable-final-root: attempt {final.index} ran in {final.root}, which is gone"
            self._capture_not_folded(f"the task did not fold: {reason}")
            if self.agent == "vibe":
                raise RuntimeError(reason)
            return self._skip(srow, reason)
        lost = [a for a in attempts if a.captures and not os.path.isdir(a.captures)]
        if lost:
            # The harness's own loss diagnostic, and the one case where a capture is LOST rather
            # than absent: the store was armed for this attempt and is gone, so what it held can
            # never be told from what was never captured -- `capture` says which (#174).
            self._capture_row["state"] = "capture-lost"
            self._capture_row["limits"] = [
                "the store the harness armed for this attempt is gone, so its captures are lost "
                "rather than absent: the row cannot say what it held"]
            return self._skip(srow, "capture-lost: " + ", ".join(
                f"attempt {a.index}'s captures are gone from {a.captures}" for a in lost))
        # An attempt's transcript is the one its own agent wrote (ticket #73: a native
        # transcript, never a reconstruction). A missing one means the agent did not record
        # the attempt we are about to learn from: no learning, and the series says why rather
        # than folding an empty conversation and reporting it as a measurement.
        unrecorded = []
        for a in attempts:
            if self.agent == "vibe":
                self._validate_vibe_transcript(a)
            elif not (a.transcript and os.path.isfile(a.transcript)):
                unrecorded.append(f"attempt {a.index} recorded no session at {a.transcript}")
        if unrecorded:
            reason = "native-transcript-lost: " + ", ".join(unrecorded)
            self._capture_not_folded(f"the task did not fold: {reason}")
            return self._skip(srow, reason)
        transcript = os.path.join(run_dir_path, "transcript.jsonl")
        before = self.code_memory.opt_tokens
        previous = _distiller.PROPOSE_EVERY
        _distiller.PROPOSE_EVERY = int(self.cfg.propose_every or previous)
        try:
            recovered = {}
            for attempt in attempts:
                self.code_memory.workspace = attempt.root
                # What the hook kept for this attempt, before the fold is handed it: the captures
                # it stored and the reasons it recorded instead, so a task whose results were never
                # relayed is told apart from one nobody weighed (#174).
                if self.artifacts:
                    self.artifacts.snapshot(attempt)
                self._note_capture_store(attempt)
                record = {}
                self.code_memory.absorb(attempt.transcript, iid=attempt.id,
                                      captures=attempt.captures,
                                      # Only this attempt's tree: an observation keeps the root
                                      # it was read in, never the one that happens to be current.
                                      scope=Scope(None, (attempt.root,)),
                                      # The additive lane's own record (#196). `observation.reads`
                                      # always runs the lane and fills the dict a caller passes,
                                      # and stores nothing: a caller that passes none produces the
                                      # record and throws it away.
                                      recovery=record)
                if record:
                    _merge_recovery(recovered, record)
                # Measured HERE, not asked of the product: what this fold cost the digest and
                # which declarations its reads stated is the benchmark's question, and #121/#152
                # keep it out of the product (`te_bench.code_memory_measures`).
                ordered = [] if self.artifacts else None
                stats = _measures.fold_measures(
                    attempt.transcript, attempt.root, attempt.id, host=self.code_memory.host,
                    captures=attempt.captures, scope=Scope(None, (attempt.root,)), ordered=ordered)
                self._note_capture_fold(record, stats)
                if self.artifacts:
                    self.artifacts.observe(self.artifacts.measured, attempt, ordered, stats)
            self.code_memory.workspace = final.root
            # One task, one fold: the cadence advances once and the proposer ticks at most
            # once, however many attempts the task took.
            self.code_memory.update(transcript, iid=task.get("instance_id"),
                                  resolved=srow.get("resolved"), absorb_digest=False)
            self.code_memory.save(self.results_root)
        finally:
            _distiller.PROPOSE_EVERY = previous
        # The lane's record, kept where the plugin's own fold keeps it on its row
        # (`code_memory.fold.fold_code_memory`'s `recovered`), and only when the lane said
        # something: an absent key is "the lane attempted nothing", never "it found nothing".
        self.recovered = recovered or None
        self._publish_shared()
        for attempt in attempts:
            if attempt.captures:
                # The fold has taken what it can from them; a failed fold keeps them, as the
                # plugin's does, because only a read-time capture is evidence.
                _capture.discard(attempt.captures)
        self._close_capture()
        self._close_delivery()
        return self.code_memory.opt_tokens - before

    # ---- what the read-time capture and the fold actually did (issue #174) -------------------
    @staticmethod
    def _empty_capture():
        """The capture record of a task before anything is known about it.

        `unit` is what every count in the record is in: ONE OBSERVATION -- one declaration of one
        file version, covered by one stored window or by several between them -- so a reader never
        has to guess whether a number is reads, windows, declarations or units. `state` is filled
        when the task's fold closes, and starts at `n/a` because a stage that has not folded has
        nothing to report and must not look like a fold that found nothing.
        """
        return {"unit": "observation", "state": "n/a",
                "observations": 0, "whole": 0, "assembled": 0, "fragments": 0,
                "symbols": set(), "refused": {}, "captures": 0, "hook_refusals": {},
                "digest": {"reads": 0, "units": 0, "retained": 0, "evicted": 0},
                "limits": []}

    def _capture_not_folded(self, limit):
        """This task reached no fold of a capture lane: N/A, with the reason beside it."""
        self._capture_row["state"] = "n/a"
        self._capture_row["limits"] = [limit]

    def _note_capture_store(self, attempt):
        """What the HOOK left for one attempt: the captures it stored, and the reasons it
        recorded instead of one.

        Both come from the store the harness armed before the attempt ran, and both are read
        BEFORE the fold is given them, because a successful fold discards the store. A store that
        holds nothing for a result is the diagnostic the fold needs: no capture and no refusal
        means the relay never called the hook, which is not the same fact as a hook that weighed
        the result and refused it by name.
        """
        if not attempt.captures:
            return
        stored = _capture.load(attempt.captures)
        missed = _capture.refusals(attempt.captures)
        self._capture_row["captures"] += len(stored)
        for reason in missed.values():
            self._capture_row["hook_refusals"][reason] = (
                self._capture_row["hook_refusals"].get(reason, 0) + 1)

    def _note_capture_fold(self, recovery, measures):
        """What the FOLD made of that store: the observations, the refusals by name, and what the
        digest kept of them.

        `recovery` is the additive lane's own record (`observation._recovered`) and is absent when
        the lane attempted nothing at all; `measures` is this benchmark's report of the same fold
        (`te_bench.code_memory_measures`): the product's retention figures plus the declarations the
        fold stated, which the product does not state (#121/#152). The
        two kinds of observation are counted apart -- one window covered a declaration, or several
        of one version covered it between them -- so neither can hide behind the other.
        """
        row = self._capture_row
        row["observations"] += int(recovery.get("observations") or 0)
        row["whole"] += int(recovery.get("whole") or 0)
        row["assembled"] += int(recovery.get("assembled") or 0)
        row["fragments"] += int(recovery.get("fragments") or 0)
        for reason, count in (recovery.get("refused") or {}).items():
            row["refused"][reason] = row["refused"].get(reason, 0) + int(count)
        row["symbols"].update(measures.get("symbols") or ())
        for key in ("reads", "units", "retained"):
            row["digest"][key] += int(measures.get(key) or 0)
        row["digest"]["evicted"] += len(measures.get("evicted") or ())

    def _close_capture(self):
        """Say WHICH case this task is, and what its counters could not settle.

        The four cases #174 exists to tell apart, in precedence order: an observation that reached
        the digest, an observation the digest did not retain, a capture the hook refused by name,
        and a capture that was never made for a result the lane weighed. Two more are reported
        rather than folded into those: the host's OWN reader answering every read (no capture was
        needed, so the absence of one proves nothing) and a task nothing was weighed in at all.
        """
        row = self._capture_row
        refusals = row["refused"]
        # Both sources count: the fold reports the reasons it read out of the store, and the store
        # itself is the hook's own record -- the second is all a row can say when the recording
        # itself could not be read, and neither can be read as an absence of a capture.
        named = set(refusals) | set(row["hook_refusals"])
        other = sorted(reason for reason in named if reason != ABSENT_CAPTURE)
        retain = row["digest"]["retained"]
        if row["observations"] and retain:
            row["state"] = "observed"
        elif row["observations"]:
            row["state"] = "not-in-digest"
        elif other:
            row["state"] = "capture-refused"
        elif ABSENT_CAPTURE in refusals:
            row["state"] = "capture-absent"
        elif row["digest"]["reads"]:
            row["state"] = "host-read"
        else:
            row["state"] = "no-eligible-read"
        row["limits"] = self._capture_limits(row)

    @staticmethod
    def _capture_limits(row):
        """What this record cannot say, stated where it is read rather than left to a footnote.

        One general limit applies to every folded task: the counts are those the fold had at the
        row, because a successful fold discards the capture store and the digest keeps only its
        eight newest sessions, so a session retained here can be dropped later. The rest are the
        limits of the state itself.
        """
        limits = ["counted when the task folded: a successful fold discards its capture store and "
                  "the digest keeps only its 8 newest sessions, so this record is what the fold "
                  "had, not what the store holds now"]
        if row["state"] == "not-in-digest":
            limits.append("the observation was built and dropped by its session's own 16 000-"
                          "character budget, so nothing of this task could be cited")
        elif row["state"] == "capture-absent":
            limits.append("no capture and no refusal is stored for the results the lane weighed: "
                          "the relay did not record them, and the store cannot say why")
        elif row["state"] == "host-read":
            limits.append("this record counts the recovery lane only: the host's own reader "
                          "answered these reads, so no capture was needed and none was made")
        elif row["state"] == "no-eligible-read":
            limits.append("no result of this task was weighed and no read reached the digest: the "
                          "counters cannot say whether the agent read nothing or read in a shape "
                          "neither lane sees")
        return limits

    # ---- and what delivery did with the calls (issue #174) -----------------------------------
    @staticmethod
    def _empty_delivery():
        """The delivery record of a task before any call is made.

        `unit` is what every count in the record is in: ONE CARD -- one admitted entry handed to
        one call after a mention. `state` stays `n/a` until the task closes, because a stage whose
        calls have not ended has nothing to report and must not read as a conversation that was
        given nothing.
        """
        return {"unit": "card", "state": "n/a", "calls": 0, "mentions": 0, "cards": 0,
                "chars": 0, "silent": {}, "limits": []}

    def _note_delivery(self, reason):
        """One call that brought no block, and the reason the DELIVERY half gives it.

        Three silences, kept apart on purpose: the call named nothing, the conversation's
        allowance was spent, or nothing the stock holds was injectable for the mention. A report
        that summed them would say "no delivery" about three different faults.
        """
        self._delivery_row["silent"][reason] = self._delivery_row["silent"].get(reason, 0) + 1

    def _close_delivery(self):
        """Say WHICH delivery case this task is, and what its counters could not settle.

        Precedence: a call the harness could not attribute, a card that was handed over, the
        reason a mentioning call was answered with nothing, a call that named nothing, and last
        the case the counters cannot settle at all. That last one is N/A, never a zero: a
        conversation that made no tool call and a relay that never reached the driver leave the
        same record here, and nothing in this record can tell them apart.
        """
        row = self._delivery_row
        named = {reason: count for reason, count in row["silent"].items()
                 if reason != "no-mention"}
        if self.invalid:
            row["state"] = "unattributable"
        elif row["cards"]:
            row["state"] = "delivered"
        elif named:
            row["state"] = sorted(named, key=lambda reason: (-named[reason], reason))[0]
        elif row["calls"]:
            row["state"] = "no-mention"
        else:
            row["state"] = "n/a"
        row["limits"] = self._delivery_limits(row)

    @staticmethod
    def _delivery_limits(row):
        """What this delivery record cannot say, stated where it is read.

        The general limit is the record's own provenance: these are the driver's counts of the
        blocks it answered with, not the tokens the agent's turn cost, and a call the relay never
        carried is invisible to it.
        """
        limits = ["counted when the task closed: these are the blocks the relay answered with, "
                  "and their characters are not the tokens the agent's turn cost"]
        if row["state"] == "n/a":
            limits.append("no call reached the relay, so this record cannot say whether the "
                          "conversation made no tool call at all or the channel did not carry "
                          "them: read the trace's own calls beside it")
        elif row["state"] == "unattributable":
            limits.append("a call named a tree no attested attempt answers to, so nothing it "
                          "mentioned could be proved and nothing was selected")
        elif row["state"] == "no-mention":
            limits.append("the calls named no file or symbol the stock could cover, which is not "
                          "the same fact as a stock with nothing injectable")
        elif row["state"] == "nothing-injectable":
            limits.append("the mention resolved and no admitted entry was injectable for it: what "
                          "emptied the stock is on the admission ledger, by refusal")
        elif row["state"] == "allowance-spent":
            limits.append("this conversation's card or token allowance was spent before the call "
                          "came, so the mention could not be answered")
        return limits

    def delivery_row(self):
        """This task's delivery, as the row carries it (issue #174).

        Every key is a COPY, for the reason `capture_row`'s are: a report may read the row as
        often as it likes and get the same record. It never carries what a capture or an
        admission did -- `delivery` answers the one question `cards_injected` answers with a
        number, and it answers it by case.
        """
        row = self._delivery_row
        return {"unit": row["unit"], "state": row["state"], "calls": row["calls"],
                "mentions": row["mentions"], "cards": row["cards"], "chars": row["chars"],
                "silent": dict(row["silent"]), "limits": list(row["limits"])}

    @staticmethod
    def _validate_vibe_transcript(attempt):
        """Refuse an invalid native recording before any attempt is absorbed.

        The recording is a native session directory -- `meta.json`, `CURRENT`, the journal --
        that the CLI wrote itself (ticket #73: never a reconstruction). A runner that cannot
        name the session when it attests the attempt, because the CLI mints the id and writes it
        only at the end, attests the STORE the CLI writes into; the single session inside it is
        the recording. Zero or two would make "this attempt's recording" a guess, so both are
        refused rather than picked.

        The origin the CLI records is the path the AGENT saw. A task container mounts the
        attested tree at a fixed path, so such a runner declares `container_root` and both are
        accepted: the host root, and the container path it hands the agent. The recording is
        never rewritten to agree -- see ADR-0008.
        """
        import json
        from tokeneconomizer.trace import vibe

        if not attempt.usable():
            raise RuntimeError(f"{attempt.id}: no usable Vibe attempt root: {attempt.root}")
        transcript = _native_session_dir(attempt.transcript)
        if not transcript:
            raise RuntimeError(f"{attempt.id}: native-transcript-lost: {attempt.transcript}")
        try:
            with open(os.path.join(transcript, "meta.json"), encoding="utf-8") as fh:
                origin = json.load(fh)["origin_directory"]
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise RuntimeError(f"{attempt.id}: invalid Vibe session attribution: {transcript}") from exc
        accepted = [attempt.root]
        if getattr(attempt, "container_root", None):
            accepted.append(attempt.container_root)
        if not isinstance(origin, str) or not origin or os.path.realpath(origin) not in accepted:
            raise RuntimeError(f"{attempt.id}: Vibe session origin {origin!r} does not match "
                               f"{' or '.join(accepted)}")
        try:
            if not os.path.isfile(os.path.join(transcript, "CURRENT")):
                raise ValueError("missing native session index")
            vibe.messages(transcript)
            vibe.tool_effects(transcript, strict=True)
        except (OSError, KeyError, TypeError, ValueError, AttributeError) as exc:
            raise RuntimeError(f"{attempt.id}: unreadable Vibe session at {transcript}: {exc}") from exc

    def _fold_unattested(self, task, row, run_dir_path, srow):
        """The historical fold: one aggregated transcript, one revision, one session."""
        self.code_memory.final_root = None      # no attested attempt: no second control
        stated = row.get("code_memory_workspace")
        if isinstance(stated, str) and stated:
            self.workspace = os.path.realpath(stated)
        self.code_memory.workspace = self.workspace
        transcript = os.path.join(run_dir_path, "transcript.jsonl")
        before = self.code_memory.opt_tokens
        # Code Memory's cadence is its own (`CodeMemoryConfig.propose_every`), not whatever the
        # micro-skills stage last rebound the shared clock to: the two arms that activate
        # Code Memory must tick alike. Restored, so the historical cadence of an arm that runs
        # both mechanisms is left exactly as it was.
        previous = _distiller.PROPOSE_EVERY
        _distiller.PROPOSE_EVERY = int(self.cfg.propose_every or previous)
        try:
            observed = row.get("code_memory_observed_transcript") if self.agent == "vibe" else None
            if self.agent == "vibe" and not observed and not row.get("unreached"):
                raise RuntimeError("Vibe Code Memory needs its native session for observed-read evidence")
            self.code_memory.update(transcript, iid=task["instance_id"],
                                  resolved=srow.get("resolved"), observed_transcript=observed)
            self.code_memory.save(self.results_root)
        finally:
            _distiller.PROPOSE_EVERY = previous
        self._publish_shared()
        return self.code_memory.opt_tokens - before

    # ---- the learning ledger (ticket #74) ---------------------------------------------------
    @staticmethod
    def _empty_ledger():
        return {"proposals": 0, "admitted": 0, "refusals": {}, "cards": 0,
                "injected_tokens": 0, "proposer_tokens": 0.0}

    def _task_ledger(self):
        """This task's share of the series, measured against the snapshot it started from.

        A task's proposals, admissions and refusals are DERIVED from the stock, because the
        product keeps no per-cycle counter for them and admission is the product's own: an
        admitted candidate is a new entry or a new revision (`rev` moves, `promoted_at` is
        this cycle), and every candidate that was not admitted is in `rejected`, by reason.
        A fold that proposed nothing reports zeros -- never the previous cycle's numbers.
        """
        snap = self._task or {}
        stock = self.code_memory.facts
        before, revs = snap.get("ids", {}), snap.get("revs", {})
        proposals, admitted, refusals = 0, 0, {}
        # A cycle happened in THIS task iff the proposer's own clock moved during its fold:
        # `now` advances on every fold, `last_propose` only when a cycle ran.
        ticked = snap.get("last_propose", self.code_memory.last_propose) != self.code_memory.last_propose
        if ticked:
            for fid, fact in stock.items():
                if fid not in before:
                    admitted += 1
                elif fact.spec.get("rev", 1) > revs.get(fid, 1):
                    admitted += 1
            refusals = dict(self.code_memory.rejected or {})
            proposals = admitted + sum(refusals.values())
        return {"proposals": proposals, "admitted": admitted, "refusals": refusals,
                "cards": self.injected - snap.get("injected", 0),
                "injected_tokens": self.injected_tokens - snap.get("injected_tokens", 0),
                "proposer_tokens": round(self.code_memory.opt_tokens
                                         - snap.get("opt_tokens", 0.0), 3)}

    def _close_task(self):
        """Close the task that just finished into the series total, exactly once, and open the
        next one: this runs when the NEXT task starts, so a row may be read any number of
        times in between without any figure moving."""
        if self._task is not None:
            mine = self._task_ledger()
            self.series_totals["proposals"] += mine["proposals"]
            self.series_totals["admitted"] += mine["admitted"]
            for reason, count in mine["refusals"].items():
                self.series_totals["refusals"][reason] = (
                    self.series_totals["refusals"].get(reason, 0) + count)
            for key in ("cards", "injected_tokens", "proposer_tokens"):
                self.series_totals[key] = round(self.series_totals[key] + mine[key], 3)
        self._task = {
            "ids": dict.fromkeys(self.code_memory.facts),
            "revs": {fid: fact.spec.get("rev", 1)
                     for fid, fact in self.code_memory.facts.items()},
            "last_propose": self.code_memory.last_propose,
            "injected": self.injected, "injected_tokens": self.injected_tokens,
            "opt_tokens": self.code_memory.opt_tokens}

    def ledger(self):
        """The mechanism ledger as the row states it: THIS task, and the series beside it.

        Two bases, never one substituted for the other: the historical top-level counters
        (`cards_injected`, `proposer_tokens`) are RUNNING TOTALS of the series, so summing
        them across a stream's lines double-counts, while `ledger.per_task` is the task's own
        share and adds up to `ledger.cumulative`.
        """
        mine = self._task_ledger()
        series = {"proposals": self.series_totals["proposals"] + mine["proposals"],
                  "admitted": self.series_totals["admitted"] + mine["admitted"],
                  "refusals": dict(self.series_totals["refusals"]),
                  "cards": round(self.series_totals["cards"] + mine["cards"], 3),
                  "injected_tokens": round(self.series_totals["injected_tokens"]
                                           + mine["injected_tokens"], 3),
                  "proposer_tokens": round(self.series_totals["proposer_tokens"]
                                           + mine["proposer_tokens"], 3)}
        for reason, count in mine["refusals"].items():
            series["refusals"][reason] = series["refusals"].get(reason, 0) + count
        return {"per_task": mine, "cumulative": series, "cumulative_base": "series"}

    def _publish_shared(self):
        """Offer this task's folded stock to the ONE proposer (ticket #74).

        Only a task that actually folded is offered: a task the series could not learn from
        leaves the shared proposer without a stage, so its tick proposes native Facts alone
        rather than Code Memory about a tree nobody attested. The product saves the stock it
        admits, under the same series root.
        """
        if self.shared is not None:
            self.shared.stage, self.shared.root = self.code_memory, self.results_root

    def _skip(self, srow, reason):
        """Learn nothing from this task, and say why.

        Not folding is the point: a task with no usable final root, or whose captures the
        wiring lost, cannot be learned from without inventing where its reads happened. The
        stock is left exactly as it was -- a locally negative validity never purges it -- and
        the benchmark row keeps its own verdict, which this stage has no business changing.
        """
        self.skipped = reason
        self._close_delivery()
        return 0

    # ---- what the row says -----------------------------------------------------------------
    def capture_row(self):
        """This task's read-time capture and fold, as the row carries them (issue #174).

        Every key is a COPY: the row is a read a report may take as often as it likes, and asking
        it twice yields the same record however deep the caller inspects it. What the record never
        carries is an admission (`code_memory.ledger`) or a delivery (`cards_injected`): a capture
        that became an observation is evidence, which is a different claim from a card a call was
        given, and #166 was unreadable precisely because the two were read as one.
        """
        row = self._capture_row
        return {"unit": row["unit"], "state": row["state"],
                "observations": row["observations"], "whole": row["whole"],
                "assembled": row["assembled"], "fragments": row["fragments"],
                "symbols": sorted(row["symbols"]), "refused": dict(row["refused"]),
                "captures": row["captures"], "hook_refusals": dict(row["hook_refusals"]),
                "digest": dict(row["digest"]), "limits": list(row["limits"])}

    def row(self):
        """This series' Code Memory, as the row carries it: the state it is keyed by, how much
        it holds, what the tasks' calls were given, and what the proposer cost."""
        out = {"series": self.series, "host": self.agent,
               "facts": len(self.code_memory.facts),
               "injectable": sum(1 for fact in self.code_memory.facts.values()
                                 if fact.injectable()),
               "stale_facts": sum(1 for fact in self.code_memory.facts.values()
                                  if fact.injectable()
                                  and not self.code_memory.contract_valid(fact)),
               "after_tool_calls": self.calls, "cards_injected": self.injected,
               "proposer_tokens": round(self.code_memory.opt_tokens, 3),
               "workspace": self.workspace,
               "attempts": self.attempts.row(),
               "capture": self.capture_row(),
               "delivery": self.delivery_row(),
               "ledger": self.ledger()}
        if self.shared is not None:
            # No second attribution and no zero-as-free: this stage made no paid call, and the
            # one shared call's cost is charged to `optimizer_tokens` (see the stream row's
            # `shared_proposer`, which carries the number and the per-kind counts).
            out["shared_proposer"] = {"charged_to": self.shared.charged_to}
        # A tick whose side call raised says WHY: a proposer that never ran must not read as a
        # mechanism with nothing to propose (issue #170).
        failure = getattr(self.code_memory, "last_propose_failure", "")
        if failure:
            out["proposer_failure"] = failure
        if self.recovered:
            # The additive lane's own count for this task (#196): what it added, how many of
            # those one window covered alone and how many several covered between them, how many
            # windows it weighed as pieces, and what it refused by name. A report that has to say
            # how much of a task's code the fold ever saw reads it here rather than recomputing
            # the lane a second way.
            out["recovered"] = self.recovered
        if self.invalid:
            out["invalid"] = self.invalid
        if getattr(self, "skipped", None):
            out["skipped"] = self.skipped
        if self.frozen:
            # The measurement phase states its freeze explicitly: the proposer made no
            # call and the stock was not saved, so the row cannot be read as a learning
            # cycle that happened to propose nothing.
            out["frozen"] = True
            out["proposer_calls"] = 0
        return out


def _merge_recovery(target, record):
    """Count one attempt's lane record into the task's: the counts sum, the reasons keep their names.

    A task with several attempts folds one attempt at a time, and `observation.reads` reports itself
    into a fresh dict per attempt, so the task's record is their sum. The reasons are summed per
    name -- never merely unioned -- because `n` results refused for one reason and `m` for another
    is what a reader has to be able to tell apart (#196, #199).
    """
    for key in ("observations", "whole", "assembled", "fragments"):
        if key in record:
            target[key] = int(target.get(key) or 0) + int(record[key] or 0)
    if "refused" in record:
        refused = target.setdefault("refused", {})
        for reason, count in (record.get("refused") or {}).items():
            refused[reason] = int(refused.get(reason) or 0) + int(count or 0)
    return target


class _CaptureContext:
    """What `code_memory.capture.record` needs of a plugin fold context, for one attempt.

    The plugin hands it the context of a live session; the harness has no session, only the
    attested attempt, so this is the two fields it reads (`repo.root`) and nothing else.
    """

    def __init__(self, root):
        self.repo = type("_Repo", (), {"root": root})()


def _real(path):
    """A path as the file system spells it, or None when it names nothing."""
    try:
        return os.path.realpath(path) if isinstance(path, (str, os.PathLike)) and path else None
    except (OSError, TypeError, ValueError):
        return None


def _native_session_dir(path):
    """The one native Vibe session recorded at `path`, or '' when there is not exactly one.

    `path` is either the session directory itself -- a host lane knows it before the run -- or
    the store the CLI writes into, which is what a container lane can attest before the CLI has
    minted the id. A store holding zero or two sessions is refused: "this attempt's recording"
    would then be a guess, and a guess is what ticket #73 forbids.
    """
    if not path or not os.path.isdir(path):
        return ""
    if os.path.isfile(os.path.join(path, "meta.json")):
        return path
    try:
        sessions = [entry.path for entry in os.scandir(path)
                    if entry.is_dir() and os.path.isfile(os.path.join(entry.path, "meta.json"))]
    except OSError:
        return ""
    return sessions[0] if len(sessions) == 1 else ""
