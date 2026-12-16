# Recorded rows the reports are pinned against

`vibe-20261206-rows.jsonl` holds the 44 files of the December 6 2026 Vibe Web-Bench replay,
one per line:

```json
{"path": "baseline/calculator_s0/20261206T103341Z__000__vibe__init__baseline__s0__standalone/row.json",
 "text": "<the exact file text>"}
```

`path` is relative to the results-tree root (`vibe_webbench_deepseekv41flash1017/`), so a test
recreates the tree by writing each `text` where its `path` says. The 42 `row.json` files are
the arms' rows (21 `baseline`, 21 `code-memory-only`); the two `_streams/calculator__standalone__
stream.jsonl` files carry the series' cumulative mechanism counters, which is the only place
the proposer's total survives as a running figure.

## Where it comes from

Commit `3068d6e` (the published December 6 campaign), which is **outside the lineage of this
branch and stays there**:

```bash
git ls-tree -r --name-only 3068d6e -- \
  experiments/results/replay-20261206/vibe_webbench_deepseekv41flash1017 \
  | grep -E 'row\.json$|__stream\.jsonl$'
```

The historical `index/` (`all_rows.csv`, `summary_by_cell.csv`) is deliberately NOT copied:
it is the derived artifact these tests recompute, and the expected figures live in
`../test_vibe_row_reconciliation.py` as literals with their source named. Copying the old
index would turn the test into a comparison between the script and its own past output.

## How to read it

The rows are **historical and diagnostic**: the Code Memory-only arm of that campaign proposed
nothing (see #93), so its 1.68 % cost excess measures a proposer called on empty counts, not
Code Memory's value. The tests here pin what the reports must keep reproducing from these rows —
`0.477627 USD` (baseline) and `0.485642 USD` (Code Memory-only, `0.006829` of it proposer) — and
must never be read as a gain figure. Nothing in this fixture is rewritten to make a test pass:

* a figure that moves means the aggregation changed, not the run;
* a row that needs to be invalid (a killed rollout, a re-run task) is synthesized in the test,
  never edited here.

# The declared digest-selection edge cases

`digest-variants-cycles.json` is the synthetic corpus `experiments/tests/test_replay_digest_variants.py`
folds for #130, one cycle per edge case of the parent spec: a single-session cold start, short
sessions, a cycle where nothing is dropped, a session that saturates the 16 000-character cap, a
group a **Code Memory Comment** joined, and one cycle that folds two sessions so that recurrence and
novelty can disagree about the same unit.

It is fixture **data**, not a run output: `replay_digest_variants.materialise` writes every byte of
the corpus from this document into a temporary directory, so no agent produced these transcripts and
nothing is copied from a benchmark. That is why it may be committed where a recorded transcript may
not (CLAUDE.md), and why it carries no figure: `chars` stands for a deterministic comment-only file
of exactly that many characters, which is how a session reaches the cap without a wall of literal.

Nothing here is regenerated. A cycle that stops exercising its case (nothing dropped where the cap
should bite, no variant recovering anything) is a fault in the harness, not a document to edit: the
tests assert the cases, and `replay_digest_variants.py --fixtures` prints what they measure.

# The declared intrasession-proximity cases (#192)

`digest-proximity-192-cycles.json` is the synthetic corpus
`experiments/tests/test_digest_proximity_192.py` folds for #192's variant **J**, the intrasession
proximity order, in the same replay #130 ships. Five cycles, one session each: A/B/C read one after
the other with D read far from them and a comment on A; one result exposing three declarations and
moved as one read; two declaring reads three events apart, which is no signal at all; a session
that fits the 16 000-character cap, where nothing may be reordered; and one cycle where a comment
follows a call series that returned two reads, so the grouping #130 already measures (C) has a
group to select and can be folded beside J on the same observations.

It is fixture **data** on the same terms as `digest-variants-cycles.json`: every byte is written from
this document by `replay_digest_variants.materialise`, no agent produced these transcripts, and
`chars` stands for a deterministic comment-only file of exactly that many characters. It carries no
figure either: `docs/benchmark/digest-proximity-192/README.md` quotes what this document measures, and
the test that folds it here is what pins those figures.

The attested #217/#219 artefacts and the #160 corpus are not on this machine, so nothing folded from
this document is validated on real traces. It is a declared edge-case corpus, not evidence.
