"""Budget enforcement and interruption resume for the Vibe five-arm benchmark (#284/#287).

#287 puts one requirement on a simulated Vibe series: **interrupt the spend in time and resume
at the first admissible cell without replaying a conversation.** This module is that
requirement as code. It is the spend-side companion to `vibe_campaign_plan.py`: the plan says
what may run; this module says when to stop and where to restart.

Three ideas, each with a name:

* **The pre-call gate.** Before every provider call, the gate checks the approved cap against
  accumulated spend PLUS in-flight calls PLUS the call about to be made. A call that would
  exceed the cap, or whose cost is uncertain, is suspended -- never made and hoped for. The
  gate answers `may this cell start?`, never `did it stay under?` after the fact.

* **The cell state.** One cell is one task of one repository under one arm at one seed. Its
  state is `pending` (nothing spent), `in_flight` (sent, awaiting response), `executed`
  (persisted), `failed` (persisted failure), `unreached` (never ran: an earlier task in the
  series exhausted its attempts) or `uncertain` (sent but persistence unknown -- the interrupt
  landed between send and persist). Only `pending` cells are resumable; `uncertain` cells are
  blocked for arbitration, never retried.

* **The resume rule.** After an interruption, resume walks the series in frozen order and
  stops at the first `pending` cell whose plan fingerprint and accord match. A series with an
  `uncertain` cell, a fingerprint mismatch or an accord that does not cover it is refused --
  not skipped, not guessed. The pilot's accord never unblocks the extension: they are separate
  authorizations, and a resume names which one it runs under.

**Everything here is simulated.** `SimulatedProvider` answers from canned responses and can
cut a call at `before_send`, `after_send` or `after_persist`. No socket is opened, no model is
called, no dollar is spent. The test suite drives every interruption point and every refusal
through the simulated provider.

This module imports the standard library only.
"""

__all__ = [
    "PENDING", "IN_FLIGHT", "EXECUTED", "FAILED", "UNREACHED", "UNCERTAIN",
    "TERMINAL_STATES", "RESUMABLE_STATES", "BLOCKED_STATES",
    "BEFORE_SEND", "AFTER_SEND", "AFTER_PERSIST", "INTERRUPTION_POINTS",
    "ACCORD_PILOT", "ACCORD_EXTENSION", "ACCORDS",
    "BudgetRefusal", "CellRecord", "SeriesLedger", "BudgetGate",
    "SimulatedProvider", "SimulatedCut", "resume", "reconcile",
]

# --- cell states ---------------------------------------------------------------------------
# A cell's state says what happened to it, not what should have. The distinction matters at
# resume: a cell that spent nothing is resumable; a cell whose spend is uncertain is not.
PENDING = "pending"           # nothing sent, nothing spent -- resumable
IN_FLIGHT = "in_flight"       # sent, awaiting the provider's response
EXECUTED = "executed"         # response received and persisted -- terminal
FAILED = "failed"             # response received, persisted as a failure -- terminal
UNREACHED = "unreached"       # never ran: an earlier task exhausted its attempts -- terminal
UNCERTAIN = "uncertain"       # sent but persistence unknown -- blocked for arbitration

TERMINAL_STATES = (EXECUTED, FAILED, UNREACHED)
RESUMABLE_STATES = (PENDING,)
BLOCKED_STATES = (UNCERTAIN,)

# --- interruption points -------------------------------------------------------------------
# Where a simulated cut can land. Each point tests a different resume hazard: before_send
# spent nothing (safe to resume); after_send spent money the ledger may not know about
# (uncertain); after_persist spent and recorded (terminal, do not replay).
BEFORE_SEND = "before_send"
AFTER_SEND = "after_send"
AFTER_PERSIST = "after_persist"
INTERRUPTION_POINTS = (BEFORE_SEND, AFTER_SEND, AFTER_PERSIST)

# --- accords -------------------------------------------------------------------------------
# The pilot and the extension are separate authorizations. Holding one never implies the
# other: a resume names which accord it runs under, and an accord that does not cover the
# series being resumed refuses it.
ACCORD_PILOT = "pilot"
ACCORD_EXTENSION = "extension"
ACCORDS = (ACCORD_PILOT, ACCORD_EXTENSION)


class BudgetRefusal(RuntimeError):
    """A call may not be made, or a resume may not proceed, and the reason has a stable name.

    Codes: `cap-exceeded`, `cost-uncertain`, `concurrency-limit`, `accord-missing`,
    `accord-mismatch`, `fingerprint-mismatch`, `uncertain-cell`, `no-resumable-cell`,
    `series-contamination`.
    """

    def __init__(self, message, code="refused"):
        super().__init__(message)
        self.code = code

    def as_dict(self):
        return {"code": self.code, "message": str(self)}


class CellRecord:
    """What the ledger knows about one cell: its state, its spend, and when it changed.

    `spend_usd` is `None` when the cost is unknown -- an uncertain cell never records zero,
    because a unknown cost is not a free one (GLOSSARY: Total Known Spend counts lower bounds,
    and neither basis is ever assumed to be zero).
    """

    __slots__ = ("key", "state", "spend_usd", "agent_usd", "proposer_usd", "detail")

    def __init__(self, key, state=PENDING, spend_usd=None, agent_usd=0.0,
                 proposer_usd=0.0, detail=""):
        self.key = key
        self.state = state
        self.spend_usd = spend_usd
        self.agent_usd = agent_usd
        self.proposer_usd = proposer_usd
        self.detail = detail

    def as_dict(self):
        return {"key": list(self.key), "state": self.state, "spend_usd": self.spend_usd,
                "agent_usd": self.agent_usd, "proposer_usd": self.proposer_usd,
                "detail": self.detail}

    def __repr__(self):
        return f"<CellRecord {self.key} {self.state} spend={self.spend_usd}>"


class SeriesLedger:
    """The budget and state ledger for ONE series: one arm, one repository, one seed.

    A series is the isolation unit (GLOSSARY: Benchmark Series). Two series never share a
    ledger, so spend and state cannot contaminate across arms, repositories or seeds. The
    ledger is append-only about spend: a recorded cost is never revised down, and an unknown
    cost stays unknown until reconciled against provider evidence.
    """

    def __init__(self, series_key, cap_usd, accord=ACCORD_PILOT, plan_fingerprint=""):
        self.series_key = tuple(series_key)
        self.cap_usd = float(cap_usd)
        self.accord = accord
        self.plan_fingerprint = str(plan_fingerprint)
        self.cells = {}            # cell_key -> CellRecord
        self.in_flight = 0         # calls sent but not yet persisted

    # -- spend accounting ------------------------------------------------------------------
    @property
    def known_spend(self):
        """The sum of every RECORDED cell cost. Unknown costs are not zero: they are absent."""
        return sum(c.spend_usd for c in self.cells.values()
                   if c.spend_usd is not None)

    @property
    def unknown_spend_cells(self):
        """The cells whose cost is recorded as unknown -- a lower bound, never a zero."""
        return [c for c in self.cells.values() if c.spend_usd is None
                and c.state in (EXECUTED, FAILED, UNCERTAIN, IN_FLIGHT)]

    @property
    def agent_spend(self):
        return sum(c.agent_usd for c in self.cells.values())

    @property
    def proposer_spend(self):
        return sum(c.proposer_usd for c in self.cells.values())

    @property
    def headroom(self):
        """What remains before the cap, counting in-flight calls at their recorded cost."""
        inflight_spend = sum(c.spend_usd or 0.0 for c in self.cells.values()
                             if c.state == IN_FLIGHT)
        return self.cap_usd - self.known_spend - inflight_spend

    # -- cell access ------------------------------------------------------------------------
    def cell(self, cell_key):
        return self.cells.get(tuple(cell_key))

    def record(self, cell_key, state, spend_usd=None, agent_usd=0.0, proposer_usd=0.0,
               detail=""):
        """Record a cell's state. Spend is append-only: a recorded cost is never revised."""
        key = tuple(cell_key)
        existing = self.cells.get(key)
        if existing is not None and existing.spend_usd is not None and spend_usd is not None:
            if abs(existing.spend_usd - spend_usd) > 1e-9:
                raise BudgetRefusal(
                    f"double-counting: cell {key} already recorded "
                    f"{existing.spend_usd} USD and is asked to record {spend_usd} USD",
                    code="double-counting")
        self.cells[key] = CellRecord(key, state=state, spend_usd=spend_usd,
                                     agent_usd=agent_usd, proposer_usd=proposer_usd,
                                     detail=detail)
        self.in_flight = sum(1 for c in self.cells.values() if c.state == IN_FLIGHT)
        return self.cells[key]

    def as_dict(self):
        return {"series_key": list(self.series_key), "cap_usd": self.cap_usd,
                "accord": self.accord, "plan_fingerprint": self.plan_fingerprint,
                "known_spend": self.known_spend, "in_flight": self.in_flight,
                "cells": [c.as_dict() for c in self.cells.values()]}


class BudgetGate:
    """The pre-call gate: may this cell start, within the approved cap?

    The gate is consulted BEFORE every provider call. It counts accumulated spend, in-flight
    calls, elapsed duration and the estimated cost of the call about to be made. Four refusals,
    each named:

    * `cap-exceeded` -- the call would push total spend past the cap;
    * `cost-uncertain` -- the call's cost cannot be estimated, and an unknown cost is not a
      zero: the gate suspends rather than hoping;
    * `concurrency-limit` -- too many calls are already in flight;
    * `duration-exceeded` -- the series has run past its approved duration.

    The gate never reads a clock: elapsed duration is passed in by the caller, so the same
    check re-derives the same verdict offline.
    """

    def __init__(self, ledger, max_in_flight=1, max_duration_seconds=None):
        self.ledger = ledger
        self.max_in_flight = int(max_in_flight)
        self.max_duration_seconds = (float(max_duration_seconds)
                                     if max_duration_seconds is not None else None)

    def check(self, cell_key, estimated_usd, elapsed_seconds=0.0):
        """May this cell start? Returns the estimate, or raises `BudgetRefusal`."""
        key = tuple(cell_key)
        existing = self.ledger.cell(key)
        if existing is not None and existing.state in TERMINAL_STATES:
            raise BudgetRefusal(
                f"cell {key} is already {existing.state}: a terminal cell is never replayed "
                f"(#154: one conversation per task, no retry)", code="already-terminal")
        if existing is not None and existing.state == UNCERTAIN:
            raise BudgetRefusal(
                f"cell {key} is uncertain: its send may have spent money the ledger cannot "
                f"see. It is blocked for arbitration, never retried.", code="uncertain-cell")
        if self.ledger.in_flight >= self.max_in_flight:
            raise BudgetRefusal(
                f"{self.ledger.in_flight} call(s) already in flight and the limit is "
                f"{self.max_in_flight}: parallel series only, within the approved bounds",
                code="concurrency-limit")
        if self.max_duration_seconds is not None and \
                elapsed_seconds > self.max_duration_seconds:
            raise BudgetRefusal(
                f"the series has run {elapsed_seconds:.1f}s against an approved duration of "
                f"{self.max_duration_seconds:.1f}s: the call is suspended before it is made",
                code="duration-exceeded")
        if estimated_usd is None:
            raise BudgetRefusal(
                f"the cost of cell {key} cannot be estimated: an unknown cost is not a zero, "
                f"and the gate suspends rather than hoping", code="cost-uncertain")
        if estimated_usd < 0:
            raise BudgetRefusal(
                f"the estimated cost of cell {key} is {estimated_usd} USD: a negative cost is "
                f"not a cost", code="cost-uncertain")
        projected = self.ledger.known_spend + estimated_usd
        inflight = sum(c.spend_usd or 0.0 for c in self.ledger.cells.values()
                       if c.state == IN_FLIGHT)
        projected += inflight
        if projected > self.ledger.cap_usd:
            raise BudgetRefusal(
                f"cell {key} would bring projected spend to {projected:.4f} USD against a cap "
                f"of {self.ledger.cap_usd} USD (known {self.ledger.known_spend:.4f} + "
                f"in-flight {inflight:.4f} + estimate {estimated_usd:.4f}): the call is "
                f"suspended before it is made", code="cap-exceeded")
        return estimated_usd


class SimulatedCut(Exception):
    """A simulated interruption at a named point in a call's lifecycle."""

    def __init__(self, point, cell_key):
        super().__init__(f"simulated cut at {point} for cell {cell_key}")
        self.point = point
        self.cell_key = tuple(cell_key)


class SimulatedProvider:
    """A provider that answers from canned responses and can cut a call at a named point.

    `responses` maps a cell key to `(cost_usd, result)`. `cut_at` names the interruption
    point for the NEXT call only -- one cut per test, so each hazard is isolated. No socket,
    no model, no dollar.
    """

    def __init__(self, responses=None, cut_at=None, cut_cell=None):
        self.responses = dict(responses or {})
        self.cut_at = cut_at
        self.cut_cell = tuple(cut_cell) if cut_cell else None
        self.calls = []            # cell keys, in order -- what was actually sent

    def estimate(self, cell_key):
        """The estimated cost of a call, or None when the provider cannot say."""
        entry = self.responses.get(tuple(cell_key))
        if entry is None:
            return None
        return entry[0]

    def call(self, cell_key):
        """Make one simulated call, honoring the configured cut point.

        Returns `(cost_usd, result)`. Raises `SimulatedCut` when the cut point is reached.
        The caller's ledger state at each point is what the resume tests assert against.
        """
        key = tuple(cell_key)
        if self.cut_at == BEFORE_SEND and (self.cut_cell is None or self.cut_cell == key):
            self.cut_at = None       # one cut per provider
            raise SimulatedCut(BEFORE_SEND, key)
        self.calls.append(key)
        entry = self.responses.get(key)
        cost, result = entry if entry is not None else (None, {"resolved": False})
        if self.cut_at == AFTER_SEND and (self.cut_cell is None or self.cut_cell == key):
            self.cut_at = None
            raise SimulatedCut(AFTER_SEND, key)
        # after_persist: the caller persists, THEN the cut fires. The provider returns
        # normally; the caller raises SimulatedCut(AFTER_PERSIST) after recording.
        return cost, result


def resume(ledger, plan_fingerprint, accord, expected_cells):
    """The first admissible cell to resume from, or a `BudgetRefusal`.

    The resume rule, in order:

    1. **fingerprint** -- the ledger's plan fingerprint must match the plan being resumed
       under. A mismatch means the series was started under a different plan, and resuming it
       under this one would mix two executions (`fingerprint-mismatch`).
    2. **accord** -- the accord must cover this series. The pilot's accord never unblocks the
       extension (`accord-mismatch`).
    3. **uncertain cells** -- any cell in an uncertain state blocks the whole series for
       arbitration. A resume that stepped over an uncertain cell would replay a conversation
       whose spend is unknown (`uncertain-cell`).
    4. **first pending** -- the first cell in `expected_cells` (frozen order) whose state is
       `pending`. A cell that is terminal is never replayed; a cell that is in_flight is not
       pending. If no cell is pending, there is nothing to resume (`no-resumable-cell`).
    """
    if ledger.plan_fingerprint != str(plan_fingerprint):
        raise BudgetRefusal(
            f"fingerprint-mismatch: the series was started under plan "
            f"{ledger.plan_fingerprint!r} and the resume names {plan_fingerprint!r}: a resume "
            f"that changes the plan mixes two executions", code="fingerprint-mismatch")
    if ledger.accord != accord:
        raise BudgetRefusal(
            f"accord-mismatch: the series holds the {ledger.accord!r} accord and the resume "
            f"names {accord!r}. The pilot's accord never unblocks the extension, and vice "
            f"versa: they are separate authorizations.", code="accord-mismatch")
    if accord not in ACCORDS:
        raise BudgetRefusal(
            f"accord-missing: {accord!r} is not an accord this benchmark knows "
            f"({', '.join(ACCORDS)})", code="accord-missing")
    for cell_key in expected_cells:
        record = ledger.cell(cell_key)
        if record is not None and record.state == UNCERTAIN:
            raise BudgetRefusal(
                f"uncertain-cell: cell {tuple(cell_key)} was sent but its persistence is "
                f"unknown. The whole series is blocked for arbitration -- reconciling the "
                f"journal, the provider evidence and the stock -- never stepped over.",
                code="uncertain-cell")
    for cell_key in expected_cells:
        record = ledger.cell(cell_key)
        if record is None or record.state == PENDING:
            return tuple(cell_key)
    raise BudgetRefusal(
        f"no-resumable-cell: every cell of the series is terminal or in flight. There is "
        f"nothing to resume.", code="no-resumable-cell")


def reconcile(ledger, provider_evidence):
    """Reconcile the ledger against provider evidence after an interruption.

    `provider_evidence` maps a cell key to the cost the provider recorded for it. A cell the
    ledger marks `uncertain` but the provider confirms was persisted is moved to `executed`
    with the provider's cost; a cell the provider has no record of is moved back to `pending`
    (nothing was received). A cell the ledger and the provider DISAGREE about stays uncertain
    and is returned for arbitration -- the resume refuses it either way.

    Returns the list of cell keys that remain uncertain after reconciliation.
    """
    still_uncertain = []
    for key, record in list(ledger.cells.items()):
        if record.state != UNCERTAIN:
            continue
        evidence = provider_evidence.get(tuple(key))
        if evidence is None:
            # The provider has no record: nothing was received, nothing was spent.
            ledger.record(key, PENDING, detail="reconciled: no provider record")
        elif evidence.get("persisted"):
            ledger.record(key, EXECUTED, spend_usd=evidence.get("cost_usd"),
                          agent_usd=evidence.get("agent_usd", 0.0),
                          proposer_usd=evidence.get("proposer_usd", 0.0),
                          detail="reconciled: provider confirms persistence")
        else:
            still_uncertain.append(key)
    return still_uncertain
