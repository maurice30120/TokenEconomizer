# Recorded rows the reports are pinned against

`vibe-20261206-rows.jsonl` holds the 44 files of the December 6 2026 Vibe Web-Bench replay,
one per line:

```json
{"path": "baseline/calculator_s0/20261206T103341Z__000__vibe__init__baseline__s0__standalone/row.json",
 "text": "<the exact file text>"}
```

`path` is relative to the results-tree root (`vibe_webbench_deepseekv41flash1017/`), so a test
recreates the tree by writing each `text` where its `path` says. The 42 `row.json` files are
the arms' rows (21 `baseline`, 21 `knowledge-only`); the two `_streams/calculator__standalone__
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

The rows are **historical and diagnostic**: the Knowledge-only arm of that campaign proposed
nothing (see #93), so its 1.68 % cost excess measures a proposer called on empty counts, not
Knowledge's value. The tests here pin what the reports must keep reproducing from these rows —
`0.477627 USD` (baseline) and `0.485642 USD` (Knowledge-only, `0.006829` of it proposer) — and
must never be read as a gain figure. Nothing in this fixture is rewritten to make a test pass:

* a figure that moves means the aggregation changed, not the run;
* a row that needs to be invalid (a killed rollout, a re-run task) is synthesized in the test,
  never edited here.
