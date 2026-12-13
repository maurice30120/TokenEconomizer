# A declaration captured when the tool showed it (#190)

Two measurements of the read-time capture, both off-line, with no model call, no network and no
paid lane: the Hook replayed over the 36 real Vibe sessions of the #166 paid run, and one capture
whose inputs are real, taken on this checkout and folded end to end. The script is
`experiments/scripts/replay_readtime_captures.py`; it writes a `report.json` under `--out` and
commits nothing.

> **What this page does not establish.** It does not measure a model, a saving or a quality: the
> only candidate anywhere below is hand-written, so what it says is what the ENGINE does with a
> capture. It does not replay the 36 archived sessions through the FOLD either — they were recorded
> before this hook existed, so they carry no capture, and the lane names that absence
> (`capture-missing`) instead of re-reading a tree that has moved. And every figure of the first
> half is an INDICATION, not a production result, for the reason stated under it.

## The problem this capture answers

The ticket's own measurement, dated 13 December, replayed the 36 sessions through the chain as it
stood: the native path A yielded 15 reads and the symbolic path C **one** declaration. #185/#186
located the text a result showed in the tree the fold saw, and by then the tree had moved — a window
that covered a declaration when it was returned located nowhere (`fragment-elsewhere`), and one that
started or ended mid-declaration never proved one (`uncovered-line`). The proof of a read can only be
taken at the instant the result is returned, so it now is (`capture.record`), and the fold checks the
transcript's text against that record instead of re-deriving anything from disk.

**That "before" figure is the ticket's, not this page's, and it is not reproduced here.** Replaying
the current branch over the same archives yields no A observation either: those sessions' Vibe read
results are windows, a window is evidence only through a capture taken when it returned, and these
were recorded before the hook existed. So this page publishes no before/after delta — a replay of
the archives cannot show the gain of a capture that is not in them. What it publishes is what the
hook would capture on that corpus, and one capture whose inputs are real.

## First half: the hook, replayed over the 36 archived sessions

`replay_readtime_captures.py` rebuilds the `post_tool` payload of every settled tool result of each
recorded Vibe session and drives the product's own `capture.record` on the attempt's archived
`tree`, then folds the session through the lane to show that what it captured is citable.

| run | sessions | settled results | sessions with ≥1 window | windows captured | declarations captured | folded observations | folded units |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| as recorded | 36 | 1 107 | 17 | 28 | 156 | 103 | 75 |
| with `/testbed` read as the archived tree | 36 | 1 107 | 18 | 31 | 169 | 108 | 79 |

`declarations captured` counts distinct `(path, symbol, version)` triples: one window can state
several declarations, and the same declaration seen twice in one session is one. `folded units` is
what the digest retained from those observations under the session budget, which is why it is
smaller than the observations.

Refusals, by name, over the 36 sessions:

| refusal | as recorded | with the alias | what it means |
| --- | ---: | ---: | --- |
| `text-not-in-file` | 118 | 244 | the printed text is not the file's own lines NOW |
| `unattested-path` | 250 | 124 | the command named a path no attested root holds |
| `unsupported-language` | 2 | 2 | the file's extension has no grammar here |
| `outside-declaration` | 1 | 1 | the window locates, and crosses no declaration |

**The two limits that decide these figures, and neither is small.**

*The archived tree is the END state of the attempt, not the file as it stood when each result was
returned.* A window whose text the final tree no longer holds locates nowhere here and is refused
`text-not-in-file` — 244 of them — although it may well have located at the instant it was shown.
That is precisely the django-7530 case this ticket exists for, and it is unmeasurable off-line
because **the trees as they were at each read are not archived**. So the window and declaration
counts are a LOWER bound on what a real session would have captured, and the `text-not-in-file`
count is an over-count. Nothing here is a production result.

*The sessions ran in a container whose checkout was `/testbed`.* As recorded, every absolute hint
of those commands names a directory the archive does not hold, so the first run refuses 250 hints
`unattested-path` and captures almost nothing from them. The second run rewrites the CALL — never
the result's text, whose fingerprint is what ties a capture to its transcript — so `/testbed` reads
as the attempt's archived tree, which is what the harness copied out. The 124 `unattested-path` that
remain name files outside it (`/dev/null`, another interpreter's tree, `../` siblings) and would be
refused in a real run too.

Neither run reaches the capture cap (`MAX_CAPTURES` = 12 per session; the maximum observed is 5),
so nothing measured here is truncated by storage.

## Second half: one capture whose inputs are real

`--checkout .` takes a declaration of this checkout as it stands, prints those lines the way a shell
result carries them, drives `capture.record` with the Vibe `post_tool` payload shape recorded in
`tests/fixtures/vibe/post_tool.json`, writes the unified session the fold reads
(`tests/fixtures/vibe-unified`'s chunk layout), and folds it in the C representation with a
hand-written candidate standing in for the proposer.

| | |
| --- | --- |
| file | `docs/assets/results_overview.py` (147 lines, version `e3f3f3b7aa5a`) |
| command | `sed -n '62,73p' docs/assets/results_overview.py` |
| window captured | lines 62–73, 12 lines |
| declaration stated | `rounded_bar`, at 62–73, proof `480e9e2b2883` |
| catalogue entry | one, `readtime/0.0`, 736 characters of code |
| admission | `admitted`, `symbol`, `path` = the file |
| delivery after a mention | 221 characters |

What this establishes is the shape end to end and nothing about value: the hook states one
declaration with the proof over its own tokens at the instant the shell result came back, the fold
admits a citation of that ref, and a mention of the symbol delivers it — with no model call, no
shell grammar, no second store and no second hook. The file is real and the payload shape is
recorded, but the PROPOSER is hand-written, so no figure above is a claim about what a model would
write or about a saving.

## Reproducing this

```
# the 36 archived sessions of the #166 paid run (not in git: the attested corpus lives outside it)
python experiments/scripts/replay_readtime_captures.py \
    --series CORPUS/results-fix/knowledge-only--development/django_s0 \
    --series CORPUS/results-paid/knowledge-only--development/django_s0 \
    ... --out /tmp/readtime-190
python experiments/scripts/replay_readtime_captures.py ... --alias /testbed --out /tmp/readtime-190

# the real capture, on any checkout
python experiments/scripts/replay_readtime_captures.py --checkout . --out /tmp/readtime-190
```

`experiments/tests/test_readtime_captures_190.py` pins the machinery on a fabricated series and a
fabricated checkout — a captured declaration that folds into one observation and is admitted, and a
printed text that locates nowhere and is refused by name — so the script cannot rot silently while
the corpus stays out of git.
