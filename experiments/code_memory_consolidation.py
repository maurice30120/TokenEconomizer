"""The consolidation ladder of #265: the successive effects of each track on the SAME witness.

Spec #122's consolidation ticket asks to isolate, on one witness, the successive effects of
prevalidation (#262), repetition suppression and direct-context novelty (#263), compression and
budget (#264), then to compare the retained combination -- without adding savings that overlap.
This module is that ladder. Each rung stacks one more track on the previous rung's view, on the
same folds, the same cadence and the same admission control:

- `witness` -- the raw `Digest.view()` rendering (what the product renders today).
- `prevalidated` -- + per-symbol prevalidation (#262): stale declarations excluded before
  rendering.
- `exact` -- + suppression of exact repetitions (#263): a fingerprint already presented is not
  presented again.
- `novelty` -- + direct-context selection (#263): an already-presented fingerprint comes back
  only with novel context (first joint study, new comment, new version).
- `novelty+dedup` -- + compression (#264): shared excerpts deduplicated on the selected view.
- `combination` -- + budget (#264): the priority order, compact rendering and deferral book
  under a token budget on the CM part, then dedup. This is the retained combination the brief
  compares against the witness.

Every rung is measured per tick on the same scenario: prompt chars, CM part chars, token
estimates (the product's `code_memory_tokens`), presented symbols, simulated proposals,
admissions, refusals and reference resolution. The deltas between adjacent rungs are the
isolated effects; the combination is measured directly, never summed from the deltas. No model
is called and nothing here predicts how a model would answer a modified prompt -- the simulated
proposer only answers what the rendering lists.
"""
import json
from collections import Counter
from pathlib import Path

import code_memory_compression as C
import code_memory_novelty as N
import code_memory_prevalidation as P
from tokeneconomizer.code_memory.digest import Digest, citable
from tokeneconomizer.code_memory.stage import CodeMemory, code_memory_tokens

RUNGS = ("witness", "prevalidated", "exact", "novelty", "novelty+dedup", "combination")
CADENCE = P.CADENCE


def _build_view(rung, digest, root, history, book, budget_tokens, tick, repo):
    """The view of one rung at one tick, plus the recording closure when the rung has one."""
    if rung == "witness":
        return digest.view(), None, {}
    if rung == "prevalidated":
        view, _report = P.prevalidated_view(digest, root)
        return view, None, {}
    if rung in ("exact", "novelty"):
        view, _report, record = N.arm_view(digest, root, history, rung)
        return view, record, {}
    if rung == "novelty+dedup":
        view, _report, record = N.arm_view(digest, root, history, "novelty")
        view, dedup = C.apply_dedup(view, digest, root)
        return view, record, {"shared_symbols": dedup["shared_symbols"]}
    # combination: the novelty selection first, then budget (priority, compact, deferral) on
    # top of it, then dedup on the result -- every track stacked, none replaced.
    decisions, _proofs, _seqs = N.arm_decisions(digest, root, history, "novelty")
    view, budget = C.budget_view(digest, root, history, book, budget_tokens, tick, repo,
                                 base_keep=lambda unit, symbol: decisions.get(
                                     (id(unit), symbol), False))
    view, dedup = C.apply_dedup(view, digest, root)
    return view, None, {"shared_symbols": dedup["shared_symbols"],
                        "compacted": len(budget["compacted"]),
                        "deferred": len(budget["deferred"]), "book": budget["book"],
                        "decisions": decisions}


def run_ladder(root, steps, repo="sim-repo", reset=None, budget_tokens=1_200):
    """Drive one scenario through every rung over the product cadence.

    Returns `{rung: {"rows": [...]}}`; each row carries fold, cold flag, outcome, call, presented
    symbols, excerpts, excerpt/CM/prompt chars, token estimates, proposed, admitted, refused,
    ref_resolution, stock, and the rung's own extras (shared symbols, compacted, deferred).
    """
    arms = {}
    for rung in RUNGS:
        if reset is not None:
            reset()
        digest = Digest()
        stage = CodeMemory(repo)
        history = N.PresentationHistory(f"{repo}/vibe")
        book = C.DeferralBook()
        now, last_propose = 0, -1
        rows = []
        for index, step in enumerate(steps, 1):
            now = index
            if callable(step):
                step(digest)
            elif isinstance(step, dict):
                digest.absorb(step)
            else:
                P.fold_session(step, root, f"s{index}", digest)
            if now - last_propose < CADENCE:
                continue
            last_propose = now
            view, record, extras = _build_view(rung, digest, root, history, book,
                                               budget_tokens, index, repo)
            decisions = extras.pop("decisions", None)
            prompt = P.render_prompt(view, repo)
            cm = C.cm_part(view)
            row = {"fold": index, "rung": rung, "cold": not rows,
                   "call": "shared" if view["excerpts"] else "native-solo",
                   "presented": P.presented_symbols(view),
                   "excerpts": len(view["excerpts"]),
                   "excerpt_chars": C.excerpt_chars(view), "cm_chars": len(cm),
                   "prompt_chars": len(prompt), "cm_tokens": code_memory_tokens(cm),
                   "prompt_tokens": code_memory_tokens(prompt), **extras}
            if not view["excerpts"]:
                row.update({"outcome": "declined", "proposed": 0, "admitted": 0, "refused": {},
                            "ref_resolution": "no-citations", "stock": len(stage.facts)})
                rows.append(row)
                continue
            candidates = P.simulated_candidates(view, index, digest=digest, root=root)
            stage.workspace = str(root)
            stage.digest = digest
            outcomes = [stage._admit(spec) for spec in candidates]
            refused = Counter(_r for admitted, _r in outcomes if not admitted)
            unresolved = []
            for spec in candidates:
                for source in spec.get("sources") or ():
                    _c, _s, _o, reason = digest.evidence(source, str(root))
                    if reason is not None:
                        unresolved.append({"ref": source.get("ref"),
                                           "symbol": source.get("symbol"), "reason": reason})
            row.update({"outcome": "ok", "proposed": len(candidates),
                        "admitted": sum(1 for a, _r in outcomes if a),
                        "refused": dict(refused),
                        "ref_resolution": "all-resolved" if not unresolved else unresolved,
                        "stock": len(stage.facts)})
            if record is not None:
                record()                       # the default proposer is always usable
            else:
                N.record_view(digest, root, history, view, decisions=decisions)
            rows.append(row)
        arms[rung] = {"rows": rows, "stock": len(stage.facts)}
    return arms


# ---- the ladder scenario ---------------------------------------------------------------------

BIG_BODY = "\n".join(f"    step_{j} = compute({j})" for j in range(40))
A_V1 = f"def fa():\n    return 1\n\n\ndef fb():\n{BIG_BODY}\n    return step_0\n"
A_V2 = f"def fa():\n    return 99\n\n\ndef fb():\n{BIG_BODY}\n    return step_0\n"


def _medium(name, tag, lines=18):
    body = "\n".join(f"    v_{j} = {j} * {tag}" for j in range(lines))
    return f"def {name}():\n{body}\n    return v_0\n"


def scenario_ladder(tmp, budget_tokens=1_200):
    """One scenario exercising every track: a stale declaration (prevalidation), identical
    rereads (repetition suppression), a first joint study (direct context), a big shared body
    across two versions (compression) and enough volume for the budget to bite."""
    tmp = Path(tmp)
    files = {"a.py": A_V1, "b.py": _medium("fc", 2), "c.py": _medium("fd", 3),
             "d.py": _medium("fe", 4), "e.py": _medium("ff", 5)}
    root = P.write_tree(tmp / "tree", files)
    reads = sorted(files)
    first = P.claude_transcript(tmp / "s1.jsonl", root, [{"prompt": "w", "reads": reads}])
    (Path(root) / "a.py").write_text(A_V2, encoding="utf-8")
    second = P.claude_transcript(tmp / "s2.jsonl", root, [{"prompt": "w", "reads": reads}])
    (Path(root) / "a.py").write_text(A_V1, encoding="utf-8")

    def edit(_digest):
        (Path(root) / "a.py").write_text(A_V2, encoding="utf-8")

    def reset():
        (Path(root) / "a.py").write_text(A_V1, encoding="utf-8")

    steps = [first, first, edit] + [second] * 5
    return run_ladder(root, steps, reset=reset, budget_tokens=budget_tokens)


def run_all(tmp):
    """Run the ladder scenario once and return the consolidated measurements for the brief."""
    return {"ladder": scenario_ladder(Path(tmp) / "ladder"),
            "budget_tokens": 1_200,
            "token_method": C.TOKEN_METHOD}


def main():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        report = run_all(tmp)
        print(json.dumps(report, indent=1, default=str))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
