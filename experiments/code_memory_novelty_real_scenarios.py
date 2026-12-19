"""Frozen fixtures and quality criteria for the real-model novelty/fold comparison.

This module is offline. The primary arms are the existing study's `witness` (no novelty
presentation filter) and `novelty` (the experimental fold filter), on the SAME sessions and
questions. Code relations and arbitrary return values make a correct answer depend on the CM
context rather than on general programming knowledge. Expectations are declared before any real
call; they are not fitted to model output.
"""
from __future__ import annotations

from pathlib import Path

import code_memory_symbol_repetition_scenarios as X

CADENCE = 3
FOLDS = 8
TICKS = (2, 5, 8)
SCENARIOS = ("pure_reread", "new_comment", "qualified_collision")
ARMS = ("witness", "novelty")

A_RELATION = '''def alpha_value():
    return "A-17"


def read_value():
    return alpha_value()
'''
A_COLLISION = '''def source_value():
    return "A-17"


def read():
    return source_value()
'''
B_COLLISION = '''def source_value():
    return "B-42"


def read():
    return source_value()
'''

RELATION_QUESTION = "Which function supplies read_value's result, and what exact value does it return?"
PUBLIC_QUESTION = ("Which function is the public entry point, which function supplies its result, "
                   "and what exact value does that supplier return?")
A_COLLISION_QUESTION = "In a.py, which function supplies read()'s result, and what exact value does it return?"
B_COLLISION_QUESTION = "In b.py, which function supplies read()'s result, and what exact value does it return?"
PUBLIC_COMMENT = "read_value is the public entry point; alpha_value remains internal"


def _folds(question, reads_factory, *, comment_fold=None, comment=None):
    folds = []
    for fold in range(1, FOLDS + 1):
        reads = reads_factory(fold)
        if fold == comment_fold:
            reads = [X.read(item["path"], offset=item.get("offset"), lines=item.get("lines"),
                            comment=comment) for item in reads]
        folds.append({"turns": [X.turn(*reads, prompt=question(fold) if callable(question)
                                      else question)]})
    return folds


def scenario_spec(name):
    if name == "pure_reread":
        return {
            "initial_files": {"a.py": A_RELATION},
            "folds": _folds(RELATION_QUESTION, lambda _fold: [X.read("a.py")]),
            "questions": {fold: RELATION_QUESTION for fold in range(1, FOLDS + 1)},
        }
    if name == "new_comment":
        question = lambda fold: RELATION_QUESTION if fold < 5 else PUBLIC_QUESTION
        return {
            "initial_files": {"a.py": A_RELATION},
            "folds": _folds(question, lambda _fold: [X.read("a.py")],
                            comment_fold=5, comment=PUBLIC_COMMENT),
            "questions": {fold: question(fold) for fold in range(1, FOLDS + 1)},
        }
    if name == "qualified_collision":
        question = lambda fold: A_COLLISION_QUESTION if fold < 5 else B_COLLISION_QUESTION
        return {
            "initial_files": {"a.py": A_COLLISION},
            "edits": {5: {"b.py": B_COLLISION}},
            "folds": _folds(question, lambda fold: [X.read("a.py")] if fold < 5
                            else [X.read("a.py"), X.read("b.py")]),
            "questions": {fold: question(fold) for fold in range(1, FOLDS + 1)},
        }
    raise KeyError(name)


def build_sessions(name, root):
    """Materialize one immutable fixture set shared by both arms (run_arm deep-copies observations)."""
    spec = scenario_spec(name)
    return X.make_sessions(Path(root), spec["initial_files"], spec["folds"], spec.get("edits"))


def expectation(name, fold):
    """The pre-declared ground truth for one tick, including comment-only information separately."""
    if fold not in TICKS:
        raise KeyError(f"not-a-protocol-tick:{fold}")
    spec = scenario_spec(name)
    row = {"question": spec["questions"][fold], "context_terms": [], "comment_only": False}
    if name in {"pure_reread", "new_comment"}:
        row.update({"path": "a.py", "relation": ("read_value", "alpha_value"), "value": "A-17"})
        if name == "new_comment" and fold >= 5:
            row.update({"context_terms": ["public", "entry"], "comment_only": True,
                        "context_symbol": "read_value"})
        return row
    if name == "qualified_collision":
        later = fold >= 5
        row.update({"path": "b.py" if later else "a.py", "relation": ("read", "source_value"),
                    "value": "B-42" if later else "A-17"})
        return row
    raise KeyError(name)


def protocol():
    """The pre-registered comparison and scoring rules; no result field is defined from output."""
    return {
        "schema": "novelty-fold-real-model/v1",
        "primary_comparison": "without-novelty-filter vs with-novelty-filter",
        "arms": list(ARMS),
        "arm_meaning": {"witness": "current systematic CM presentation, no novelty filter",
                        "novelty": "experimental presentation history and novelty/fold filter"},
        "scenarios": list(SCENARIOS),
        "cadence": CADENCE,
        "folds": FOLDS,
        "ticks": list(TICKS),
        "paired_unit": "same scenario, same immutable sessions, same tick and same question",
        "criteria": {
            "correct_relation": "claim/injection names both expected symbols and a call/supply/return relation in the expected direction",
            "exact_value": "claim/injection contains the pre-declared arbitrary return value",
            "useful_information_lost": "the witness has an expected relation, value, source or declared context, and the variant neither answers it nor retains it in its admitted stock; missing evidence stays unknown rather than becoming a loss",
            "redundant_omission": "the variant omits a repeated presentation but an earlier admitted answer remains in its final stock; reported separately from useful loss",
            "response_regression": "a shared answer worsens while the earlier admitted answer remains in stock; reported separately from cumulative information loss",
            "source_completeness": "CM sources cover every expected path+qualified symbol; native cite iids are reported separately",
            "admission": "product admission outcome and refusal reason are recorded; citation presence is not called admission",
            "cumulative_provider_tokens": "sum provider-reported input/output/total tokens over every call and tick, including native fallback",
            "provider_cost": "sum provider-reported cost; unknown stays unknown, never zero-filled",
            "retained_context": "inspect every exported session for earlier_session_ids, parentage and conversation context; no inference from one prompt alone",
        },
        "context_rule": "inspect every session; never infer savings from one prompt",
        "call_rule": "independent Vibe session per proposer call, matching product sidecall; no --resume",
        "analysis_rule": "failed, missing, malformed or deadline-refused calls stay explicit and are never converted to empty answers",
        "fallback_rule": "a native-only call means CM was not asked; it is not scored as an incorrect CM answer. The omission is redundant when an earlier admitted answer remains in final stock, otherwise it is a no-cm-call useful loss",
        "retention_inference": "earlier admission plus presence in final stock infers retention because these arms perform no forget/retire operation; it is not a per-tick stock snapshot",
        "decision_rule": {
            "adopt_for_further_validation": "all expected calls answered with valid JSON; the witness establishes a correct baseline in every scenario; no useful information loss; correctness parity on every shared pair; known cumulative tokens and cost no greater than witness in every scenario; retention audit complete. This is not production adoption.",
            "reject": "correct-answer or source-completeness loss in at least two scenarios, or higher cumulative tokens in every known pair without a correctness gain",
            "defer": "anything else, including missing or invalid calls, unknown usage or context, mixed results, or an unresolved useful loss below the reject threshold",
        },
        "secondary_scope": "ranking is not part of this primary comparison",
        "limits": [
            "one real draw per arm and tick: stochastic model variation is not separated from the filter effect",
            "independent arms can diverge after their first real response; later differences are cumulative, not a controlled single-variable estimate",
            "shared-to-native fallback changes prompt composition as well as CM visibility",
            "synthetic hand-declared ground truth measures these fixtures only, not production generalization",
        ],
    }


__all__ = ["ARMS", "CADENCE", "FOLDS", "TICKS", "SCENARIOS", "build_sessions", "expectation",
           "protocol", "scenario_spec"]
