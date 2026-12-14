"""Build the study bundle for the #113 refusal replay.

Reads what TWO paid replays left (`run1-truncated/` and `s1/`+`s2/`), plus the seed-0 stock the
run itself saved, and writes the data files a debrief reads from. No model call, no network.

    python build_debrief.py

Writes, next to this file:
  `refusals.jsonl`         the 23 refused cards of the complete replay (run 2)
  `refusals-run1.jsonl`    the 23 of the first replay, whose claims were truncated at 160 chars
  `stock-seed0.json`       the three cards the seed-0 run admitted, and where they still hold
  `quality.json`           both runs, the variance between them, and the stock

The two replays share their fold, their prompts and their tick cadence, and almost none of their
cards. That is the bundle's central fact, so it is measured rather than mentioned.
"""
import collections
import glob
import json
import os
import sys

BUNDLE = os.path.dirname(os.path.abspath(__file__))
CORPUS = os.environ.get(
    "TE_CODE_MEMORY_CORPUS",
    os.path.expanduser("~/te_data/results/vibe_webbench_deepseekv41flash1017/knowledge-only"))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(BUNDLE)))
sys.path.insert(0, os.path.join(REPO, "experiments", "scripts"))
sys.path.insert(0, REPO)

import diagnose_code_memory_stock as stock                       # noqa: E402
from tokeneconomizer.code_memory.proof import verify_proof       # noqa: E402

# The second run is the complete one; the first kept only 160 characters of each claim.
RUNS = {"run2": (os.path.join(BUNDLE, "s1"), os.path.join(BUNDLE, "s2")),
        "run1": (os.path.join(BUNDLE, "run1-truncated", "s1"),
                 os.path.join(BUNDLE, "run1-truncated", "s2"))}
# Effective tokens the replays charged, summed from each run's own `live_tokens`.
TOKENS = {"run1": 174785.92, "run2": 191988.92}
RATE = 0.30 / 1e6


def rows_of(run):
    """Every refused card of one run, tagged with its seed."""
    out = []
    for seed, path in zip(("s1", "s2"), RUNS[run]):
        with open(os.path.join(path, "rows.json"), encoding="utf-8") as fh:
            for row in json.load(fh):
                out.append(dict(row, seed=seed))
    return out


def final_roots():
    """The tree each seed's task 16 ended in."""
    out = {}
    for seed in ("expressjs_s0", "expressjs_s1", "expressjs_s2"):
        roots = stock.final_roots(stock.task_roots(os.path.join(CORPUS, seed)))
        out[seed] = roots[sorted(roots, key=stock._task_number)[-1]]
    return out


def stock_cards(roots):
    """The three cards the seed-0 run admitted, each checked against all three final trees."""
    path = glob.glob(os.path.join(CORPUS, "expressjs_s0", "knowledge_state", "*.json"))[0]
    with open(path, encoding="utf-8") as fh:
        state = json.load(fh)
    cards = []
    for card in stock.cards_from(state):
        holds = {}
        for seed, root in roots.items():
            verdicts = [verify_proof(root, proof) for proof in card["proofs"]]
            holds[seed] = {"held": sum(verdicts), "of": len(verdicts),
                           "broken": [proof["path"] for proof, ok
                                      in zip(card["proofs"], verdicts) if not ok]}
        cards.append({"id": card["id"], "claim": card["claim"],
                      "promoted_at": card["promoted_at"], "paths": card["paths"],
                      "proofs": card["proofs"], "holds": holds})
    return cards


def measure(rows):
    """One run, measured: what it refused, on what evidence, anchored where."""
    paths = collections.Counter(path for row in rows for path in row["paths"])
    proofs = [proof for row in rows for proof in row.get("proofs") or ()]
    return {
        "refusals": {
            "total": len(rows),
            "by_seed": dict(collections.Counter(row["seed"] for row in rows)),
            "by_reason": dict(collections.Counter(row["reason"] for row in rows)),
            "by_seed_and_reason": {
                seed: dict(collections.Counter(r["reason"] for r in rows if r["seed"] == seed))
                for seed in ("s1", "s2")},
            "by_seed_and_tick": {
                seed: dict(collections.Counter(r["tick"] for r in rows if r["seed"] == seed))
                for seed in ("s1", "s2")},
            "distinct_ids": len({row["id"] for row in rows}),
            "claims_truncated_at_160": sum(1 for row in rows if len(row["claim"]) == 160),
        },
        "evidence": {
            "proof_kinds": dict(collections.Counter(proof.get("kind") or "file" for proof in proofs)),
            "proofs_checked_total": sum(row["final_tree"]["checked"] for row in rows),
            "cards_with_no_proof": sum(1 for row in rows if row["final_tree"]["checked"] == 0),
            "holds_byte_for_byte": sum(1 for row in rows if row["final_tree"]["holds"]),
            "cites_a_file_still_present": sum(1 for row in rows if row["final_tree"]["present"]),
            "still_resolves_a_cited_declaration": sum(
                1 for row in rows if row["final_tree"]["symbols_resolved"]),
        },
        "churn_anchoring": {
            "citing_index_js": sum(1 for row in rows if "index.js" in row["paths"]),
            "citing_only_index_js": sum(1 for row in rows if row["paths"] == ["index.js"]),
            "citing_a_file_other_than_index_js": sum(
                1 for row in rows if any(path != "index.js" for path in row["paths"])),
            "most_cited": paths.most_common(12),
        },
    }


def main():
    runs = {name: rows_of(name) for name in RUNS}
    roots = final_roots()
    cards = stock_cards(roots)
    ids = {name: {row["id"] for row in rows} for name, rows in runs.items()}
    shared = ids["run1"] & ids["run2"]
    cadence = {name: measure(rows)["refusals"]["by_seed_and_tick"] for name, rows in runs.items()}

    summary = {
        "read_this_first": (
            "Two replays of the same six ticks, through the same fold, with the same prompts. They "
            "produce the same NUMBER of refusals per tick and almost none of the same cards. "
            "`run2` is the complete one and the one `refusals.jsonl` holds; `run1` is kept because "
            "the #113 comment quotes it, and because the gap between the two is itself a result."),
        "cost": {
            "run1_usd": round(TOKENS["run1"] * RATE, 4),
            "run2_usd": round(TOKENS["run2"] * RATE, 4),
            "cumulative_usd": round((TOKENS["run1"] + TOKENS["run2"]) * RATE, 4),
            "ledger_107_after_usd": round(2.3322 + (TOKENS["run1"] + TOKENS["run2"]) * RATE, 4),
            "effective_tokens": dict(TOKENS),
        },
        "variance_between_runs": {
            "ids_run1": len(ids["run1"]),
            "ids_run2": len(ids["run2"]),
            "shared_ids": sorted(shared),
            "shared_count": len(shared),
            "union": len(ids["run1"] | ids["run2"]),
            "same_cadence_per_tick": cadence["run1"] == cadence["run2"],
            "cadence": cadence,
            "read": ("The cadence is stable to the card count per tick; the cards themselves are "
                     "not. Nothing here can be read as 'the 23 refusals' -- only as '23 refusals, "
                     "under these conditions, on this draw'."),
        },
        "runs": {name: measure(rows) for name, rows in runs.items()},
        "seed0_stock": {
            "cards": len(cards),
            "proofs": sum(len(card["proofs"]) for card in cards),
            "held_on_its_own_final_tree": sum(c["holds"]["expressjs_s0"]["held"] for c in cards),
            "held_on_seed1_final_tree": sum(c["holds"]["expressjs_s1"]["held"] for c in cards),
            "held_on_seed2_final_tree": sum(c["holds"]["expressjs_s2"]["held"] for c in cards),
        },
    }

    for name, filename in (("run2", "refusals.jsonl"), ("run1", "refusals-run1.jsonl")):
        with open(os.path.join(BUNDLE, filename), "w", encoding="utf-8") as fh:
            for row in runs[name]:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    with open(os.path.join(BUNDLE, "stock-seed0.json"), "w", encoding="utf-8") as fh:
        json.dump({"final_roots": roots, "cards": cards}, fh, indent=1, ensure_ascii=False)
    with open(os.path.join(BUNDLE, "quality.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=1, ensure_ascii=False)
    print(json.dumps(summary["variance_between_runs"], indent=1, ensure_ascii=False))
    print(json.dumps(summary["cost"], indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
