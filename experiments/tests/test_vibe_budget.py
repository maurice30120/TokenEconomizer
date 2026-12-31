"""Budget enforcement and interruption resume on a simulated Vibe series (#284/#287).

#287 puts one requirement on a simulated series: interrupt the spend in time and resume at the
first admissible cell WITHOUT replaying a conversation. These tests drive every interruption
point (before send, after send, after persist), every refusal (cap, uncertainty, concurrency,
accord, fingerprint) and the resume rule through `SimulatedProvider` -- no socket, no model,
no dollar.

The seams under test are the public ones: `BudgetGate.check` (may this cell start?),
`SeriesLedger.record` (what did it cost?), `resume` (where do we restart?) and `reconcile`
(what does the provider evidence say?). Nothing here reaches inside the ledger's storage.
"""
import os
import sys

import pytest

EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(EXPERIMENTS)
if EXPERIMENTS not in sys.path:
    sys.path.insert(0, EXPERIMENTS)

from te_harness import vibe_arms                          # noqa: E402
from te_harness import vibe_budget as b                   # noqa: E402


# --- fixtures -----------------------------------------------------------------------------

def _cells(n=4, arm="A", repo="example/project", seed=0):
    """`n` cell keys in frozen order for one series."""
    return tuple(vibe_arms.cell_key(arm, repo, f"task-{i}", seed) for i in range(1, n + 1))


def _ledger(cells, cap=10.0, accord=b.ACCORD_PILOT, fingerprint="plan-sha-1"):
    series = vibe_arms.series_key(cells[0][0], cells[0][1], cells[0][3])
    return b.SeriesLedger(series, cap_usd=cap, accord=accord,
                          plan_fingerprint=fingerprint)


def _responses(cells, cost=1.0):
    return {cell: (cost, {"resolved": True}) for cell in cells}


# --- the pre-call gate ----------------------------------------------------------------------

def test_a_call_within_the_cap_is_allowed():
    cells = _cells()
    ledger = _ledger(cells, cap=10.0)
    gate = b.BudgetGate(ledger)
    assert gate.check(cells[0], estimated_usd=1.0) == 1.0


def test_a_call_that_would_exceed_the_cap_is_suspended_before_it_is_made():
    cells = _cells()
    ledger = _ledger(cells, cap=2.0)
    ledger.record(cells[0], b.EXECUTED, spend_usd=1.5)
    gate = b.BudgetGate(ledger)
    with pytest.raises(b.BudgetRefusal) as refused:
        gate.check(cells[1], estimated_usd=1.0)
    assert refused.value.code == "cap-exceeded"
    # The call was suspended BEFORE it was made: the cell stays pending, nothing was sent.
    assert ledger.cell(cells[1]) is None


def test_in_flight_calls_count_against_the_cap():
    cells = _cells()
    ledger = _ledger(cells, cap=2.0)
    ledger.record(cells[0], b.EXECUTED, spend_usd=0.5)
    ledger.record(cells[1], b.IN_FLIGHT, spend_usd=1.0)
    gate = b.BudgetGate(ledger, max_in_flight=3)
    with pytest.raises(b.BudgetRefusal) as refused:
        gate.check(cells[2], estimated_usd=1.0)
    assert refused.value.code == "cap-exceeded"
    assert "in-flight" in str(refused.value)


def test_a_call_whose_cost_is_uncertain_is_suspended():
    """An unknown cost is not a zero: the gate suspends rather than hoping."""
    cells = _cells()
    ledger = _ledger(cells, cap=10.0)
    gate = b.BudgetGate(ledger)
    with pytest.raises(b.BudgetRefusal) as refused:
        gate.check(cells[0], estimated_usd=None)
    assert refused.value.code == "cost-uncertain"


def test_a_negative_estimated_cost_is_refused():
    cells = _cells()
    ledger = _ledger(cells, cap=10.0)
    gate = b.BudgetGate(ledger)
    with pytest.raises(b.BudgetRefusal) as refused:
        gate.check(cells[0], estimated_usd=-1.0)
    assert refused.value.code == "cost-uncertain"


def test_the_concurrency_limit_is_enforced():
    cells = _cells(n=4)
    ledger = _ledger(cells, cap=100.0)
    ledger.record(cells[0], b.IN_FLIGHT, spend_usd=1.0)
    gate = b.BudgetGate(ledger, max_in_flight=1)
    with pytest.raises(b.BudgetRefusal) as refused:
        gate.check(cells[1], estimated_usd=1.0)
    assert refused.value.code == "concurrency-limit"


def test_the_duration_limit_is_enforced():
    """#287: verify before each call the approved caps, the DURATION, the concurrency."""
    cells = _cells()
    ledger = _ledger(cells, cap=100.0)
    gate = b.BudgetGate(ledger, max_duration_seconds=300.0)
    # Within duration: allowed.
    assert gate.check(cells[0], estimated_usd=1.0, elapsed_seconds=120.0) == 1.0
    # Past duration: suspended before the call is made.
    with pytest.raises(b.BudgetRefusal) as refused:
        gate.check(cells[0], estimated_usd=1.0, elapsed_seconds=301.0)
    assert refused.value.code == "duration-exceeded"


def test_no_duration_limit_means_no_duration_refusal():
    cells = _cells()
    ledger = _ledger(cells, cap=100.0)
    gate = b.BudgetGate(ledger)   # no max_duration_seconds
    assert gate.check(cells[0], estimated_usd=1.0, elapsed_seconds=99999.0) == 1.0


def test_a_terminal_cell_is_never_replayed():
    """#154: one conversation per task, no retry. A terminal cell is not a resumable one."""
    cells = _cells()
    ledger = _ledger(cells, cap=10.0)
    ledger.record(cells[0], b.EXECUTED, spend_usd=1.0)
    gate = b.BudgetGate(ledger)
    with pytest.raises(b.BudgetRefusal) as refused:
        gate.check(cells[0], estimated_usd=1.0)
    assert refused.value.code == "already-terminal"


def test_an_uncertain_cell_is_blocked_not_retried():
    cells = _cells()
    ledger = _ledger(cells, cap=10.0)
    ledger.record(cells[0], b.UNCERTAIN, spend_usd=None)
    gate = b.BudgetGate(ledger)
    with pytest.raises(b.BudgetRefusal) as refused:
        gate.check(cells[0], estimated_usd=1.0)
    assert refused.value.code == "uncertain-cell"


# --- no double-counting ---------------------------------------------------------------------

def test_a_cell_cannot_record_two_different_costs():
    cells = _cells()
    ledger = _ledger(cells, cap=10.0)
    ledger.record(cells[0], b.EXECUTED, spend_usd=1.0)
    with pytest.raises(b.BudgetRefusal) as refused:
        ledger.record(cells[0], b.EXECUTED, spend_usd=2.0)
    assert refused.value.code == "double-counting"


def test_recording_the_same_cost_twice_is_idempotent():
    cells = _cells()
    ledger = _ledger(cells, cap=10.0)
    ledger.record(cells[0], b.EXECUTED, spend_usd=1.0)
    ledger.record(cells[0], b.EXECUTED, spend_usd=1.0)
    assert ledger.known_spend == 1.0


def test_agent_and_proposer_spend_are_tracked_separately():
    """#284 user story 13: charge agent and proposer separately for the total spend."""
    cells = _cells()
    ledger = _ledger(cells, cap=10.0)
    ledger.record(cells[0], b.EXECUTED, spend_usd=1.5, agent_usd=1.0, proposer_usd=0.5)
    assert ledger.agent_spend == 1.0
    assert ledger.proposer_spend == 0.5
    assert ledger.known_spend == 1.5


def test_an_unknown_cost_is_not_a_zero():
    """GLOSSARY: Total Known Spend counts lower bounds; neither basis is ever assumed zero."""
    cells = _cells()
    ledger = _ledger(cells, cap=10.0)
    ledger.record(cells[0], b.EXECUTED, spend_usd=None)
    assert ledger.known_spend == 0.0
    assert len(ledger.unknown_spend_cells) == 1
    assert ledger.unknown_spend_cells[0].key == cells[0]


# --- interruption: before send ---------------------------------------------------------------

def test_a_cut_before_send_spent_nothing_and_the_cell_stays_pending():
    cells = _cells()
    ledger = _ledger(cells, cap=10.0)
    provider = b.SimulatedProvider(responses=_responses(cells),
                                   cut_at=b.BEFORE_SEND, cut_cell=cells[0])
    gate = b.BudgetGate(ledger)
    gate.check(cells[0], estimated_usd=1.0)
    with pytest.raises(b.SimulatedCut) as cut:
        provider.call(cells[0])
    assert cut.value.point == b.BEFORE_SEND
    # Nothing was sent, nothing was spent: the cell is still pending and resumable.
    assert provider.calls == []
    assert ledger.cell(cells[0]) is None
    nxt = b.resume(ledger, "plan-sha-1", b.ACCORD_PILOT, cells)
    assert nxt == cells[0]


# --- interruption: after send ----------------------------------------------------------------

def test_a_cut_after_send_leaves_the_cell_uncertain_and_blocks_resume():
    cells = _cells()
    ledger = _ledger(cells, cap=10.0)
    provider = b.SimulatedProvider(responses=_responses(cells),
                                   cut_at=b.AFTER_SEND, cut_cell=cells[0])
    gate = b.BudgetGate(ledger)
    gate.check(cells[0], estimated_usd=1.0)
    ledger.record(cells[0], b.IN_FLIGHT, spend_usd=1.0)
    with pytest.raises(b.SimulatedCut) as cut:
        provider.call(cells[0])
    assert cut.value.point == b.AFTER_SEND
    # The send happened but persistence is unknown: mark uncertain, not executed.
    ledger.record(cells[0], b.UNCERTAIN, spend_usd=None,
                  detail="cut after send: persistence unknown")
    with pytest.raises(b.BudgetRefusal) as refused:
        b.resume(ledger, "plan-sha-1", b.ACCORD_PILOT, cells)
    assert refused.value.code == "uncertain-cell"


def test_reconcile_clears_an_uncertain_cell_the_provider_confirms():
    cells = _cells()
    ledger = _ledger(cells, cap=10.0)
    ledger.record(cells[0], b.UNCERTAIN, spend_usd=None)
    still = b.reconcile(ledger, {cells[0]: {"persisted": True, "cost_usd": 1.0,
                                             "agent_usd": 0.8, "proposer_usd": 0.2}})
    assert still == []
    record = ledger.cell(cells[0])
    assert record.state == b.EXECUTED
    assert record.spend_usd == 1.0
    # After reconciliation the resume moves to the NEXT pending cell, never replays the first.
    nxt = b.resume(ledger, "plan-sha-1", b.ACCORD_PILOT, cells)
    assert nxt == cells[1]


def test_reconcile_returns_a_cell_the_provider_has_no_record_of_to_pending():
    cells = _cells()
    ledger = _ledger(cells, cap=10.0)
    ledger.record(cells[0], b.UNCERTAIN, spend_usd=None)
    still = b.reconcile(ledger, {})
    assert still == []
    assert ledger.cell(cells[0]).state == b.PENDING
    nxt = b.resume(ledger, "plan-sha-1", b.ACCORD_PILOT, cells)
    assert nxt == cells[0]


def test_reconcile_keeps_a_disputed_cell_uncertain_for_arbitration():
    cells = _cells()
    ledger = _ledger(cells, cap=10.0)
    ledger.record(cells[0], b.UNCERTAIN, spend_usd=None)
    still = b.reconcile(ledger, {cells[0]: {"persisted": False}})
    assert still == [cells[0]]
    with pytest.raises(b.BudgetRefusal) as refused:
        b.resume(ledger, "plan-sha-1", b.ACCORD_PILOT, cells)
    assert refused.value.code == "uncertain-cell"


# --- interruption: after persist -------------------------------------------------------------

def test_a_cut_after_persist_is_terminal_and_never_replayed():
    cells = _cells()
    ledger = _ledger(cells, cap=10.0)
    provider = b.SimulatedProvider(responses=_responses(cells))
    gate = b.BudgetGate(ledger)
    gate.check(cells[0], estimated_usd=1.0)
    ledger.record(cells[0], b.IN_FLIGHT, spend_usd=1.0)
    cost, _result = provider.call(cells[0])
    ledger.record(cells[0], b.EXECUTED, spend_usd=cost)
    # The cut lands after persistence: the cell is terminal. Resume moves to the next cell.
    nxt = b.resume(ledger, "plan-sha-1", b.ACCORD_PILOT, cells)
    assert nxt == cells[1]
    # And the terminal cell is never replayed.
    with pytest.raises(b.BudgetRefusal) as refused:
        gate.check(cells[0], estimated_usd=1.0)
    assert refused.value.code == "already-terminal"


# --- the resume rule -------------------------------------------------------------------------

def test_resume_returns_the_first_pending_cell_in_frozen_order():
    cells = _cells(n=4)
    ledger = _ledger(cells, cap=10.0)
    ledger.record(cells[0], b.EXECUTED, spend_usd=1.0)
    ledger.record(cells[1], b.FAILED, spend_usd=1.0)
    assert b.resume(ledger, "plan-sha-1", b.ACCORD_PILOT, cells) == cells[2]


def test_resume_refuses_a_fingerprint_mismatch():
    """A resume that changes the plan mixes two executions."""
    cells = _cells()
    ledger = _ledger(cells, fingerprint="plan-sha-1")
    with pytest.raises(b.BudgetRefusal) as refused:
        b.resume(ledger, "plan-sha-2", b.ACCORD_PILOT, cells)
    assert refused.value.code == "fingerprint-mismatch"


def test_the_pilot_accord_never_unblocks_the_extension():
    """#287: show that the pilot's accord never unblocks the extension."""
    cells = _cells()
    ledger = _ledger(cells, accord=b.ACCORD_PILOT)
    with pytest.raises(b.BudgetRefusal) as refused:
        b.resume(ledger, "plan-sha-1", b.ACCORD_EXTENSION, cells)
    assert refused.value.code == "accord-mismatch"
    assert "pilot" in str(refused.value)


def test_the_extension_accord_never_unblocks_the_pilot():
    cells = _cells()
    ledger = _ledger(cells, accord=b.ACCORD_EXTENSION)
    with pytest.raises(b.BudgetRefusal) as refused:
        b.resume(ledger, "plan-sha-1", b.ACCORD_PILOT, cells)
    assert refused.value.code == "accord-mismatch"


def test_an_unknown_accord_is_refused():
    cells = _cells()
    ledger = _ledger(cells, accord=b.ACCORD_PILOT)
    with pytest.raises(b.BudgetRefusal) as refused:
        b.resume(ledger, "plan-sha-1", "nonexistent", cells)
    assert refused.value.code in ("accord-mismatch", "accord-missing")


def test_resume_with_no_pending_cell_is_refused():
    cells = _cells(n=2)
    ledger = _ledger(cells, cap=10.0)
    ledger.record(cells[0], b.EXECUTED, spend_usd=1.0)
    ledger.record(cells[1], b.EXECUTED, spend_usd=1.0)
    with pytest.raises(b.BudgetRefusal) as refused:
        b.resume(ledger, "plan-sha-1", b.ACCORD_PILOT, cells)
    assert refused.value.code == "no-resumable-cell"


# --- isolation between series ------------------------------------------------------------------

def test_two_series_never_share_spend_or_state():
    """#284 user story 11: isolate the stocks to avoid leaks between arms and seeds."""
    cells_a = _cells(n=2, arm="A", seed=0)
    cells_b = _cells(n=2, arm="B", seed=0)
    ledger_a = _ledger(cells_a, cap=10.0)
    ledger_b = _ledger(cells_b, cap=10.0)
    ledger_a.record(cells_a[0], b.EXECUTED, spend_usd=5.0)
    assert ledger_a.known_spend == 5.0
    assert ledger_b.known_spend == 0.0
    assert ledger_b.cell(cells_a[0]) is None
    # A's cap pressure does not affect B's gate.
    gate_b = b.BudgetGate(ledger_b)
    assert gate_b.check(cells_b[0], estimated_usd=1.0) == 1.0


def test_two_seeds_of_the_same_arm_are_isolated():
    cells_s0 = _cells(n=2, arm="A", seed=0)
    cells_s1 = _cells(n=2, arm="A", seed=1)
    ledger_s0 = _ledger(cells_s0, cap=10.0)
    ledger_s1 = _ledger(cells_s1, cap=10.0)
    ledger_s0.record(cells_s0[0], b.EXECUTED, spend_usd=9.0)
    gate_s1 = b.BudgetGate(ledger_s1)
    assert gate_s1.check(cells_s1[0], estimated_usd=1.0) == 1.0


# --- unreached tasks ---------------------------------------------------------------------------

def test_an_unreached_task_is_terminal_and_not_resumable():
    """GLOSSARY: an Unreached Task is neither an evaluated task nor a zero-cost measurement."""
    cells = _cells(n=3)
    ledger = _ledger(cells, cap=10.0)
    ledger.record(cells[0], b.FAILED, spend_usd=1.0)
    ledger.record(cells[1], b.UNREACHED, spend_usd=None,
                  detail="earlier task exhausted its attempts")
    # The unreached cell is terminal: resume skips it and stops at the next pending cell.
    assert b.resume(ledger, "plan-sha-1", b.ACCORD_PILOT, cells) == cells[2]
    # But it is not a zero-cost measurement: its cost is unknown, not zero.
    assert ledger.cell(cells[1]).spend_usd is None


# --- the full simulated series ------------------------------------------------------------------

def test_a_full_simulated_series_with_a_mid_series_cut_resumes_without_replay():
    """The ticket's core scenario, end to end: run, cut after send, reconcile, resume."""
    cells = _cells(n=4)
    ledger = _ledger(cells, cap=10.0)
    provider = b.SimulatedProvider(responses=_responses(cells, cost=1.0))
    gate = b.BudgetGate(ledger)

    # Cell 1: runs clean.
    gate.check(cells[0], estimated_usd=1.0)
    ledger.record(cells[0], b.IN_FLIGHT, spend_usd=1.0)
    cost, _ = provider.call(cells[0])
    ledger.record(cells[0], b.EXECUTED, spend_usd=cost)

    # Cell 2: cut after send. The send happened; persistence is unknown.
    provider.cut_at = b.AFTER_SEND
    provider.cut_cell = cells[1]
    gate.check(cells[1], estimated_usd=1.0)
    ledger.record(cells[1], b.IN_FLIGHT, spend_usd=1.0)
    with pytest.raises(b.SimulatedCut):
        provider.call(cells[1])
    ledger.record(cells[1], b.UNCERTAIN, spend_usd=None)

    # Resume is blocked until reconciliation.
    with pytest.raises(b.BudgetRefusal) as refused:
        b.resume(ledger, "plan-sha-1", b.ACCORD_PILOT, cells)
    assert refused.value.code == "uncertain-cell"

    # Reconcile against provider evidence: cell 2 WAS persisted.
    still = b.reconcile(ledger, {cells[1]: {"persisted": True, "cost_usd": 1.0}})
    assert still == []

    # Resume moves to cell 3 -- cell 1 and cell 2 are never replayed.
    nxt = b.resume(ledger, "plan-sha-1", b.ACCORD_PILOT, cells)
    assert nxt == cells[2]
    assert provider.calls.count(cells[0]) == 1
    assert provider.calls.count(cells[1]) == 1

    # Cell 3 runs clean. The series completes without exceeding the cap.
    gate.check(cells[2], estimated_usd=1.0)
    ledger.record(cells[2], b.IN_FLIGHT, spend_usd=1.0)
    cost, _ = provider.call(cells[2])
    ledger.record(cells[2], b.EXECUTED, spend_usd=cost)
    assert ledger.known_spend == 3.0
    assert ledger.known_spend <= ledger.cap_usd
