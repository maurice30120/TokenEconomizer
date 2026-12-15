# Comment budgets · offline diagnostic #49

Keep native retention pending #160. In five deliberately stressful synthetic sessions,
prioritising code recovers four valid references but loses the only comment the
control kept. A separate 4,000 characters restores it and adds one more. Increasing
that allowance to 8,000 buys one further relation at 5,165 more rendered characters
in the last window. These cases distinguish the hypotheses. They cannot establish
a useful ceiling or the value of the resulting proposals. On the one recorded
cell this machine holds the answer is **null** — seven overflows, all of them the
observations' own — and that cell is not the attested TE corpus, so no
representative conclusion follows from it (see
[Recorded traces](#the-one-recorded-cell-this-machine-holds)).

## Reproduce

From the repository root with the local symbolic image, run

```sh
docker run --rm --pull never --network none --user 65534:65534 \
  -v "$PWD:/repo:ro" -w /repo -e HOME=/tmp -e PYTHONPATH=/repo:/repo/experiments \
  --entrypoint sh te-188-symbolic:latest -ec '
    python experiments/tests/fixtures/comment_budget_cases.py >/tmp/cases.json
    python experiments/scripts/replay_comment_budget.py --fixtures /tmp/cases.json --out /tmp
    cat /tmp/comment_windows.json'
```

The fixture declares one task per render. Each arm uses the same native consolidated
observations, eight-session window, order, paths, refs and versions. The control
uses native retention. Code-first charges observations first up to 16,000 characters,
then packs whole comments into the balance. The independent arms keep that same
code prefix and use the named comment allowance. Both alternatives charge identical
texts once per session and preserve occurrences and surviving links. No #130
ranking enters the comparison.

## Measured result

The six comments total 33,427 characters before truncation and 30,427 after
deduplication. Nearest-rank median, p95 and maximum were 3,000 / 20,000 / 20,000
individually, 5,000 / 20,000 / 20,000 cumulatively per session and
3,000 / 20,000 / 20,000 per session after deduplication.

| Rendered prompt in characters | Native | Code-first | 4,000 | 8,000 |
|---|---:|---:|---:|---:|
| Cold start, comment evicts code | 4,356 | 18,881 | 21,453 | 21,453 |
| Between caps | 4,507 | 31,250 | 33,822 | 38,987 |
| Duplicate contexts | 15,037 | 45,825 | 51,649 | 56,814 |
| Oversized observation | 15,188 | 45,976 | 51,800 | 56,965 |
| Oversized comment | 15,339 | 46,443 | 52,267 | 57,432 |

| Last window | Observations | Refs | Valid proofs | Comments | Relations |
|---|---:|---:|---:|---:|---:|
| Native | 1 | 1 | 1 | 1 | 1 |
| Code-first | 5 | 5 | 5 | 0 | 0 |
| 4,000 | 5 | 5 | 5 | 2 | 3 |
| 8,000 | 5 | 5 | 5 | 3 | 4 |

Each retained ref here names one valid declaration. The 17,000-character read
never fits, and neither independent allowance holds the 20,000-character comment.
The prompt includes instructions and a fixed empty stock, even for an empty digest.
These are hypothetical renders. No generation, admission or delivery occurred.
The additional work is one pass over comment associations per alternative and
verification of each shown ref and symbol per window. The replay holds four
digests in memory and writes only diagnostic output and temporary fixture files.

## Recorded traces

For the shared manifest adapter use `--manifest FILE --root CORPUS --run RUN`
in place of `--fixtures`, with the corpus mounted read-only. This follows the
manifest cadence. It requires a usable Vibe capture index for each attempt, plus
the transcript and checkout. It rejects missing inputs, including sessions with
no usable captures. Inspect coverage and provenance before extrapolating.

### The one recorded cell this machine holds

Replaying the `--series` path on 2026-12-15, at
`results/vibe_webbench_deepseekv41flash1017/knowledge-only/expressjs_s0`: the
seed-0 Web-Bench ExpressJS cell of 8 December 2026, 16 tasks, 20 attempts, three
proposer ticks. **This is not the TE corpus of #136/#160.** It is a Web-Bench cell
of the arm recorded *before* the rename, so it carries `knowledge_state/` and
`knowledge_*` row keys, and — decisively — it is not the attested corpus the
ticket names: the representative conclusion still needs the #160 traces on #136,
which are absent from this machine and from git. What follows is a diagnostic on
one repository, and it keeps the #130 selection variants out of the comparison
(the window stays at 8 sessions and the cap at 16 000 characters; nothing is
reordered).

Before any truncation, the comments of the 20 attempts measured: **13 comments in
8 of 20 sessions, 2 327 characters** — 2 327 after deduplication, **0 repeats**.
Per comment: median 155, p95 492, max 492. Per session: median 0, p95 441,
max 679.

| | sessions over the budget | caused by the observations alone | caused only by a comment |
|---|---:|---:|---:|
| this corpus | 7 | **7** | **0** |

| variant, at 1 000 / 4 000 / 8 000 characters | observations | refs | comments | comment characters | relations | sessions that differ |
|---|---:|---:|---:|---:|---:|---:|
| `current` (the product's `_retain`) | 55 | 55 | 6 | 806 | 6 | — |
| `code-first` | +0 | +0 | +0 | +0 | +0 | 0 of 20 |
| `independent`, any of the three caps | +0 | +0 | +0 | +0 | +0 | 0 of 20 |

The pressure is entirely observation-driven: `task-15` alone hands `_retain`
56 614 characters of code and **no** comment, and the whole comment volume is
1.6 % of the 145 966 characters the corpus charges. So the null of #109 is
reproduced on traces that still exist, and the control stays the product's own
retention (`control differs from the product in 0 attempts`). The ticket's own
hypotheses, 4 000 and 8 000, bind on nothing here; the measured allowance is
1 000, which is a floor under "generous" and not a validated value.

**Limits of this run, published with it.**

- No representative conclusion. One repository, one seed, 20 attempts.
- The reconciliation with the recorded state matches the sessions (the same eight
  ids), `now` (16) and `last_propose` (14), but the fold admits **0 of the 3
  facts** that state holds: today's digest proves a *declaration*, while the
  8 December run still admitted whole-file proofs. All 12 recorded candidates are
  refused — 8 `symbol-needed` (no symbol named) and 4 `symbol-absent`. Admission
  is not an input of this measurement: the units are captured before retention
  and before admission, so the comment figures do not read it.
- What a variant would have made *citable* stays `N/A`, never 0: the recorded
  replies answer the digest that was rendered, and this corpus records 0
  `out-of-digest` refusals anyway.
- `react_s0` and `table_s0` have lost the workspaces their rows attest, and
  `expressjs_s1`/`s2` have no recorded proposer reply on this machine, which
  `RecordedProposer` refuses by design. `expressjs_s0` is the only foldable cell.

**Reproducing it.** A cell recorded before the rename is copied *outside* the
repository and translated there — no product or experiment reader learns the old
spelling (#189 removed it on purpose):

```bash
CELL=".../vibe_webbench_deepseekv41flash1017/knowledge-only/expressjs_s0"
cp -a "$CELL" /tmp/t49-corpus/expressjs_s0
mv /tmp/t49-corpus/expressjs_s0/knowledge_state \
   /tmp/t49-corpus/expressjs_s0/code_memory_state
python - /tmp/t49-corpus/expressjs_s0 <<'PY'
import glob, json, os, sys                      # knowledge_* -> code_memory_*, on the copy only
for path in glob.glob(os.path.join(sys.argv[1], "2026*", "row.json")):
    row = json.load(open(path))
    for old, new in (("knowledge_attempts", "code_memory_attempts"),
                     ("knowledge_config", "code_memory_config")):
        if old in row:
            row[new] = row.pop(old)
    json.dump(row, open(path, "w"), indent=2)
PY
python - <<'PY'                                 # keep this cell's replies, and only its own
import json
rows = [json.loads(line) for line in open(".../logs/optimizer_calls.jsonl") if line.strip()]
keep = [r for r in rows if r.get("cell") == "knowledge-only/expressjs_s0" and r.get("response")]
with open("/tmp/t49-corpus/calls-expressjs_s0.jsonl", "w") as out:
    for r in keep:
        out.write(json.dumps(r) + "\n")
PY
python experiments/scripts/replay_comment_budget.py \
  --series /tmp/t49-corpus/expressjs_s0 \
  --calls /tmp/t49-corpus/calls-expressjs_s0.jsonl \
  --state /tmp/t49-corpus/expressjs_s0/code_memory_state/<series>.json --out /tmp/replay-49
```

The `--calls` filter is not cosmetic. The run's log names replies by bare task id
(`task-4`, `task-9`, …), and its last twelve real rows belong to three different
cells, so handing the whole file to one cell folds it with another cell's replies
in silence.

**One input-handling fix this run needed.** Every attempt of every recorded cell
on this machine attests a Vibe **native export directory** (`vibe-export-*/session`),
which is what `vibe.messages` documents as that host's transcript, while the
`--series` walk accepted only a regular file — so it reported twenty recorded
sessions as a trace that is not on disk, then failed on a count mismatch. The walk
now asks whether the named transcript is there, and leaves readability to the
reader, which fails closed
(`test_a_native_export_directory_is_a_transcript_not_a_missing_trace`). No
product code changed, and no legacy spelling came back.

The window JSON compares sets of path/version pairs, refs, texts and text/ref
pairs against native retention. Proofs are checked on each observation's own
root. A stale proof remains a refusal, even when its ref appears in the prompt.
The experiment does not simulate multi-source admission or final-root checks.

