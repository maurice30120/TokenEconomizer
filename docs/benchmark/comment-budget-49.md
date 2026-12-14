# Comment budgets · offline diagnostic #49

Keep native retention pending #160. In five deliberately stressful synthetic sessions,
prioritising code recovers four valid references but loses the only comment the
control kept. A separate 4,000 characters restores it and adds one more. Increasing
that allowance to 8,000 buys one further relation at 5,165 more rendered characters
in the last window. These cases distinguish the hypotheses. They cannot establish
a useful ceiling or the value of the resulting proposals.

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
The earlier `--series` path remains historical only. ExpressJS had seven
observation overflows and no gain in twenty sessions (#109). No representative
#160 trace was measured here.

The window JSON compares sets of path/version pairs, refs, texts and text/ref
pairs against native retention. Proofs are checked on each observation's own
root. A stale proof remains a refusal, even when its ref appears in the prompt.
The experiment does not simulate multi-source admission or final-root checks.
