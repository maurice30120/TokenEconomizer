# Symbols only, measured: what A, B and C send, prove, collect and lose (#188)

Off-line replay of the `spec/138-symboles` integration branch, on `ticket/188-qualification`.
No model call, no network and no paid lane. It also runs in a container that has no network at all
(`--network none`), with the checkout mounted read-only, and the two artefacts written there are
byte-identical to the ones written on the host (see [Reproducing this](#reproducing-this)).

> **What this page is for.** #187 left three representations of one folded session and four
> measured sessions, and named what it had not measured: the CPU, memory and storage of preparing a
> digest, every host but Claude Code, the admissions a symbolic citation changes, and the guard
> rails around Knowledge. This page is that measurement, and the inventory beside it
> ([`inventory.md`](inventory.md)) is the exact list of what becomes dead if B or C becomes the
> only path. **Nothing here is switched on**: A is still the default, no product module changed for
> this ticket, and the removal is a separate decision.

> **What this page does not establish.** It does not measure a model. The proposer in every
> admission figure is a hand-written candidate, so the only thing those numbers say is what the
> ENGINE does with a citation form. There is no profitability claim anywhere on this page, no
> quality claim about the Knowledge a model would write from a symbolic digest or from a file one,
> and no extrapolation from these synthetic sessions to a real repository. The one attested corpus
> in this checkout is a single Vibe replay and **none of its transcripts are in git**: no A/B/C
> figure over attested sessions is published here, and no missing figure is replaced by a zero.

## What is compared, and why the split is trustworthy

`variants.representations` folds A and B **once** and renders them twice, and folds C again with the
recovery lane on. The window (`digest.SESSIONS`), the per-session budget (`digest.BUDGET` = 16 000
characters), the readers, refs, retention and every selection rule are the same three times, so:

- **A → B is presentation and nothing else** — the same observations, the same retained units, the
  same refs; only what an entry shows and what a citation proves changes;
- **B → C is collection and nothing else** — the same rendering over the observations the recovery
  lane adds;
- **selection is not replayed at all**: no variant reorders, splits or evicts differently, and the
  budget still keeps a prefix of the session's observations in read order
  (`#130`'s A–I experiment is where selection is measured, and it is separate).

This replay re-implements none of it. It renders the product's `Digest.view`, resolves the
product's `Digest.evidence`, admits through the product's `KnowledgeDistiller._admit` (the step
`_apply_proposals` calls), and reads the fold row the product writes. Its inputs are declared, not
recorded: `experiments/tests/fixtures/symbolic-variants-sessions.json` holds the tree, the host,
the ordered calls and, for a shell call, which lines of which file the command printed. The
materialiser writes each host's **own** transcript format from that declaration — Claude Code
`toolUseResult.file`, Pi's branch entries and footer, Copilot's 1.0.105 telemetry, Vibe's unified
capture and projection chunks — so a read is a read for the reason it is a read in a real fold, and
the two windowed cases carry the read-time capture the hook would have written.

## The corpus, and the four hosts

| | |
| --- | --- |
| declared sessions | 15, materialised as **22 folds** (`claude` 4, `pi` 3, `copilot` 2, `vibe` 13) |
| files | `service.py` (declarations), `urls.py` (a route table, no declaration), `settings.py` (configuration), `pricing.py`, `source.py`, `broken.py` (no parse), `theme.rb` (no grammar), two files declaring the same thing |
| attested corpus in this checkout | `docs/benchmark/vibe-20261206/manifest.json`: 4 declared cells, **0 streams on disk** |
| hosts with an attested corpus | `vibe` |
| hosts with no attested corpus | `claude`, `pi`, `copilot` → **N/A**, not zero |

Two of the twenty-two folds are deliberately **synthetic payloads**, flagged as such in the
fixture: they are write results that echo their content, and they exist to measure the lane's rule
rather than to claim anything about Vibe. They are named `*-synthetic` everywhere, including in the
table below.

**The per-host limit that decides the whole comparison.** The recovery lane is Vibe's alone:
`observation._recovered` answers `[], None` for any other host. For Claude Code, Pi and Copilot the
C row is therefore *the B row*, and `collection Δ` is reported `N/A` — not `+0`. A symbols-only
product without the lane would collect nothing new on three of the four hosts; with it, the
collection it gains is real but confined to one host.

<!-- symbolic-188:measured -->

## Measured: A, B and C of one corpus

Replayed from `experiments/tests/fixtures/symbolic-variants-sessions.json` (sha256 `4b0d8819040b`), 15 declared sessions over claude, copilot, pi, vibe. No model call, no network, no clock: `python3 experiments/scripts/replay_symbolic_variants.py --publish docs/benchmark/symbolic-variants-188` regenerates this section byte for byte.

### What each representation sends, and what it can no longer show

| session | host | prompt A | prompt B | Δ presentation (prompt / code) | prompt C | Δ collection (prompt / reads) | code A | code B | out of symbol (l / c / i) | reads A / B / C | refs A / B / C |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| complete-reads | claude | 6413 | 6075 | -338 / -610 | 6075 | N/A | 1111 | 501 | 19 / 603 / 4 | 4 / 4 / 4 | 4 / 4 / 4 |
| complete-reads | pi | 6357 | 6019 | -338 / -610 | 6019 | N/A | 1111 | 501 | 19 / 603 / 4 | 4 / 4 / 4 | 4 / 4 / 4 |
| complete-reads | copilot | 6427 | 6089 | -338 / -610 | 6089 | N/A | 1111 | 501 | 19 / 603 / 4 | 4 / 4 / 4 | 4 / 4 / 4 |
| complete-reads | vibe | 6385 | 6047 | -338 / -610 | 6047 | +0 / +0 | 1111 | 501 | 19 / 603 / 4 | 4 / 4 / 4 | 4 / 4 / 4 |
| windowed-read | pi | 4642 | 4845 | +203 / +0 | 4845 | N/A | 134 | 134 | 0 / 0 / 0 | 1 / 1 / 1 | 1 / 1 / 1 |
| windowed-read | vibe | 4652 | 4855 | +203 / +0 | 4855 | +0 / +0 | 134 | 134 | 0 / 0 / 0 | 1 / 1 / 1 | 1 / 1 / 1 |
| printed-whole | claude | 4216 | 4419 | +203 / +0 | 4419 | N/A | 0 | 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| printed-whole | pi | 4208 | 4411 | +203 / +0 | 4411 | N/A | 0 | 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| printed-whole | copilot | 4218 | 4421 | +203 / +0 | 4421 | N/A | 0 | 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| printed-whole | vibe | 4212 | 4415 | +203 / +0 | 4825 | +410 / +1 | 0 | 0 | 0 / 0 / 0 | 0 / 0 / 1 | 0 / 0 / 1 |
| printed-pieces | vibe | 4189 | 4392 | +203 / +0 | 4811 | +419 / +1 | 0 | 0 | 0 / 0 / 0 | 0 / 0 / 1 | 0 / 0 / 1 |
| printed-gap | vibe | 4185 | 4388 | +203 / +0 | 4388 | +0 / +0 | 0 | 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| printed-truncated | vibe | 4204 | 4407 | +203 / +0 | 4407 | +0 / +0 | 0 | 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| printed-unparsed | vibe | 4194 | 4397 | +203 / +0 | 4397 | +0 / +0 | 0 | 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| printed-language | vibe | 4180 | 4383 | +203 / +0 | 4383 | +0 / +0 | 0 | 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| printed-outside | vibe | 4192 | 4395 | +203 / +0 | 4395 | +0 / +0 | 0 | 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| printed-ambiguous | vibe | 4206 | 4409 | +203 / +0 | 4409 | +0 / +0 | 0 | 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| written-only | vibe | 4169 | 4372 | +203 / +0 | 4372 | +0 / +0 | 0 | 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| written-echo-synthetic | vibe | 4218 | 4421 | +203 / +0 | 4421 | +0 / +0 | 0 | 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| written-echo-textonly-synthetic | vibe | 4250 | 4453 | +203 / +0 | 4856 | +403 / +1 | 0 | 0 | 0 / 0 / 0 | 0 / 0 / 1 | 0 / 0 / 1 |
| broken-read | claude | 4511 | 4644 | +133 / -81 | 4644 | N/A | 81 | 0 | 2 / 81 / 0 | 1 / 1 / 1 | 1 / 1 / 1 |
| second-file | claude | 4662 | 4884 | +222 / -30 | 4884 | N/A | 218 | 188 | 1 / 27 / 1 | 1 / 1 / 1 | 1 / 1 / 1 |

`presentation Δ` is `B - A` on the complete prompt: the same observations rendered symbolically. `collection Δ` is `C - B`: the same rendering over what the recovery lane added, and `N/A` where the host runs no lane. A negative presentation Δ is a saving, a positive one a cost.

### Coverage of what the session actually showed

| session | host | A resolved / false neg. / false pos. | B resolved / false neg. / false pos. | C resolved / false neg. / false pos. | catalogue symbols A | B and C |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| complete-reads | claude | 4 / 0 / 0 | 4 / 0 / 0 | 4 / 0 / 0 | 0 | 4 |
| complete-reads | pi | 4 / 0 / 0 | 4 / 0 / 0 | 4 / 0 / 0 | 0 | 4 |
| complete-reads | copilot | 4 / 0 / 0 | 4 / 0 / 0 | 4 / 0 / 0 | 0 | 4 |
| complete-reads | vibe | 4 / 0 / 0 | 4 / 0 / 0 | 4 / 0 / 0 | 0 | 4 |
| windowed-read | pi | 1 / 0 / 0 | 1 / 0 / 0 | 1 / 0 / 0 | 2 | 2 |
| windowed-read | vibe | 1 / 0 / 0 | 1 / 0 / 0 | 1 / 0 / 0 | 2 | 2 |
| printed-whole | claude | 0 / 1 / 0 | 0 / 1 / 0 | 0 / 1 / 0 | 0 | 0 |
| printed-whole | pi | 0 / 1 / 0 | 0 / 1 / 0 | 0 / 1 / 0 | 0 | 0 |
| printed-whole | copilot | 0 / 1 / 0 | 0 / 1 / 0 | 0 / 1 / 0 | 0 | 0 |
| printed-whole | vibe | 0 / 1 / 0 | 0 / 1 / 0 | 1 / 0 / 0 | 0 | 0 |
| printed-pieces | vibe | 0 / 1 / 0 | 0 / 1 / 0 | 1 / 0 / 0 | 0 | 0 |
| printed-gap | vibe | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 | 0 |
| printed-truncated | vibe | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 | 0 |
| printed-unparsed | vibe | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 | 0 |
| printed-language | vibe | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 | 0 |
| printed-outside | vibe | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 | 0 |
| printed-ambiguous | vibe | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 | 0 |
| written-only | vibe | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 | 0 |
| written-echo-synthetic | vibe | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 | 0 |
| written-echo-textonly-synthetic | vibe | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 | 0 |
| broken-read | claude | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 | 0 | 0 |
| second-file | claude | 2 / 0 / 0 | 2 / 0 / 0 | 2 / 0 / 0 | 0 | 2 |

A symbol is *covered* when the fixture says the session showed that declaration in full and `Digest.evidence` still resolves it on the entry's own ref; a false negative is a covered symbol a representation cannot prove, a false positive one it would prove although the session never showed it. A COMPLETE read's entry lists no symbols under A because a file view names the file and not the declarations it holds; a PARTIAL read's entry carries the declarations its window crossed in all three, which is why that column is not always zero.

### Refusals of the recovery lane, by reason

| reason | count |
| --- | ---: |
| `ambiguous-declaration` | 1 |
| `truncated-output` | 1 |
| `unattested-path` | 1 |
| `uncovered-line` | 1 |
| `unparsed-file` | 1 |
| `unsupported-language` | 1 |

The reason strings are the lane's own. A refusal is not a silent drop: a session whose code was presented and refused keeps its named reason in the fold row's `knowledge.recovered` record.

### Admissions, with a fake proposer

| citation | source kinds | A | B | C |
| --- | --- | --- | --- | --- |
| `file-on-declaring-file` | file | admitted | `symbol-needed` | `symbol-needed` |
| `symbol-on-declaring-file` | symbol | admitted | admitted | admitted |
| `child-symbol` | symbol | admitted | admitted | admitted |
| `file-on-route-table` | file | admitted | `symbol-needed` | `symbol-needed` |
| `symbol-on-route-table` | symbol | `symbol-absent` | `symbol-absent` | `symbol-absent` |
| `file-on-settings` | file | admitted | `symbol-needed` | `symbol-needed` |
| `file-on-unsupported` | file | admitted | `symbol-needed` | `symbol-needed` |
| `symbol-on-unsupported` | symbol | admitted | `symbol-unresolvable` | `symbol-unresolvable` |
| `symbol-on-unparsed` | symbol | admitted | `symbol-unresolvable` | `symbol-unresolvable` |
| `multi-source` | symbol, symbol | admitted | admitted | admitted |
| `unknown-ref` | unknown | `out-of-digest` | `out-of-digest` | `out-of-digest` |
| `partial-needs-symbol` | file | `partial-needs-symbol` | `partial-needs-symbol` | `partial-needs-symbol` |
| `partial-symbol` | symbol | admitted | admitted | admitted |
| `partial-unseen-symbol` | symbol | `symbol-not-observed` | `symbol-not-observed` | `symbol-not-observed` |
| `lane-symbol` | symbol | `out-of-digest` | `out-of-digest` | admitted |
| `lane-no-symbol` | file | `out-of-digest` | `out-of-digest` | `partial-needs-symbol` |

The candidate is written here and not by a model: these figures say what the ENGINE does with a citation form, never what a proposer would write or how useful the result would be. A = 10 admitted, B = 4, C = 5 of 16.

### The guard rails, replayed

| rail | surface | verdict |
| --- | --- | --- |
| knowledge-disabled | `fold.fold_knowledge` | pass |
| knowledge-host-unreadable | `fold.fold_knowledge` | pass |
| microskills-allowance | `stage.Knowledge.selection` | pass |
| shared-proposer-prompt | `distiller._proposal_prompt` | pass |
| provenance-and-delivery | `stage.contract_valid` | pass |
| shell-writes-178 | `observation._vibe_recovered` | pass |

### Per-host limits

| host | sessions | reads A / B / C | recovery lane | B and C identical |
| --- | ---: | ---: | --- | --- |
| claude | 4 | 6 / 6 / 6 | no | yes |
| pi | 3 | 5 / 5 / 5 | no | yes |
| copilot | 2 | 4 / 4 / 4 | no | yes |
| vibe | 13 | 5 / 5 / 8 | yes | no |

The attested corpus: `docs/benchmark/vibe-20261206/manifest.json` declares 4 cells, of which 0 streams are on disk (4 missing, 0 verified by hash). Hosts with an attested corpus: vibe; no attested corpus: claude, pi, copilot. No A/B/C figure over attested sessions is published, and none is replaced by a zero.

`te knowledge variants SESSION` on one measured session exits 0 and prints 3 representation rows:

```
A, B and C of one session -- <session>/transcript.jsonl (host claude, root <repo>):
A is the native pipeline; B is the same observations, symbols only; C is B with the recovery lane. No model call, and no state read or written.
  A  prompt=6413c/1604t code=1111c comments=0c refs=136c units=4/4 shown=4/4 evicted=0 lost=0l/0c/0i
  B  prompt=6075c/1519t code=501c comments=0c refs=136c units=4/4 shown=4/4 evicted=0 lost=19l/603c/4i
  C  prompt=6075c/1519t code=501c comments=0c refs=136c units=4/4 shown=4/4 evicted=0 lost=19l/603c/4i

What B and C no longer show, per file (the context outside every declaration):
  service.py: 3 line(s), 83 character(s), 2 import(s)
  urls.py: 8 line(s), 326 character(s), 2 import(s)
  settings.py: 3 line(s), 132 character(s), 0 import(s)
  theme.rb: 5 line(s), 62 character(s), 0 import(s)

The recovery lane attempted nothing in this session.
```

<!-- symbolic-188:end -->

## Reading the tables

**Presentation.** On `complete-reads` — four complete reads: a module of declarations, a route
table, a configuration file, and a Ruby file no grammar here answers for — B saves **610 of 1 111
characters of code** and its prompt is **338 characters shorter**, across all four hosts. The
saving is the context outside every declaration: `urls.py`'s eight lines and 326 characters
(including two imports), `settings.py`'s three lines and 132 characters, `theme.rb`'s five lines and
62 characters, and `service.py`'s own imports and blank-line seams (3 lines, 83 characters).

That is the favourable shape. The corpus's **aggregate** is the opposite: summed over all 22 folds,
B removes 2 551 characters of code and its prompt is **2 251 characters longer**, because the
instruction sentence that tells the proposer a source must name a declaration costs 203 characters
per prompt and most of these sessions are small. `second-file` — one 218-character `pricing.py` read
— is the same case at its smallest: the prompt grows by 222 characters (`+203` instruction, `−30`
code, plus the `symbols` list) although B shows 30 characters less. This is the unfavourable case
#187 published on four rows, now measured over a corpus: **the saving belongs to the shape of the
code, not to the variant.**

**Collection.** All three sessions the lane recovered are Vibe's, and each is one declaration:
`printed-whole` (`sed -n '9,12p'`, one block), `printed-pieces` (signature then body, out of order,
assembled) and one synthetic echo. For `printed-whole` the prompt grows from 4 415 to 4 825
characters — 410 more, for 103 characters of code — and the coverage the fold reports goes from
`0 / 0` to `1 / 1` reads. Under A and B that session retains nothing at all, so no proposal could be
made from it.

**Coverage, false positives and false negatives.** The fixture annotates, per session, the
declarations it genuinely showed and a declaration of the tree it never showed. Under A and B, 20
covered symbols resolve and 5 do not; under C, 22 resolve and 3 do not. Every one of those five is
the same declaration (`beta`) on a host whose fold runs no lane, which is a measured per-host limit
and not a matcher fault. Across 16 "uncovered" asks — a citation naming a declaration the session
never showed — **no representation resolved it**, in any of the three: the false positives are 0,
because a ref only answers for code its own session retained.

**Out-of-symbol losses, and the relations that survive.** What disappears is exactly what no
declaration covers: **79 lines, 2 520 characters and 17 import statements** over the corpus, at
19/603/4 for each host's `complete-reads` fold. Concretely: the import graph between modules,
module-level initialisation, a route table and a configuration table — code that has no `def` and no
`class` and therefore cannot be proved by a symbol. What survives is measured too: a **multi-source**
citation of two symbols in two files, from two different sessions, is admitted in A, B and C alike,
and a **child** symbol (`Store.find` inside `Store`) stays citable although only the outermost
declaration's text is shown. One relation is *added* by the symbolic granularity rather than lost: a
symbol proof survives an edit **outside** the declaration it names, where the file proof of the same
read does not. The guard-rail row below measures it: after rewriting `Store.__init__`'s body, the
symbol card citing `total` is still valid and the file card of the same read is withheld.

## Admissions with a fake proposer

Sixteen citation forms, each written by hand, each admitted on a fresh stage folded in the
representation being measured:

| | A | B | C |
| --- | ---: | ---: | ---: |
| admitted of 16 | **10** | **4** | **5** |
| `symbol-needed` | 0 | 4 | 4 |
| `symbol-unresolvable` | 0 | 2 | 2 |
| `symbol-absent` | 1 | 1 | 1 |
| `partial-needs-symbol` | 1 | 1 | 2 |
| `symbol-not-observed` | 1 | 1 | 1 |
| `out-of-digest` | 3 | 3 | 1 |

Six of A's ten admissions do not survive a symbols-only engine, and they are the arbitration:

1. **Four file-level citations** — a complete read cited with no symbol, on a declaring file, on the
   route table, on the configuration, on the Ruby file. A proves the file; B and C refuse
   `symbol-needed`. This is the whole "route tables and configuration" loss in one line of the table.
2. **Two fallback citations** — a symbol named in a file that cannot be analysed (no grammar: the
   Ruby file; no parse: `broken.py`). A keeps the whole-file proof of ADR 0004 with its `fallback`
   record; B and C refuse `symbol-unresolvable`.

Against those six, C collects **one** admission A and B both refuse (`lane-symbol`: the declaration a
shell printed). Everything else is identical across the three: a symbol on a declaring file, a child
symbol, a multi-source pair, a windowed read's crossed declaration — all admitted three times — and
an unknown ref, an unseen symbol, a partial read with no symbol are refused three times, by the same
name. **No admission changes in the direction of a weaker proof**: nothing a symbolic engine admits
was unproved under A.

That is the honest shape of "fewer Knowledge": a strictly symbolic product loses the claims about
code that is not inside a declaration, and loses the fallback for code no parser can read, and it
gains nothing on three hosts. Whether that is a good trade depends on how much of the value sits in
those six rows, which this replay cannot answer, because a model's behaviour is not measured here.

## What it costs to prepare a digest

Two counters are the code's and are reproduced to the digit anywhere; the rest are the machine's and
are printed, never committed.

| representation | parses per 22 folds | digest state (bytes) |
| --- | ---: | ---: |
| A | **0** | 2 267 |
| B | **90** | 2 267 |
| C | **90** | 2 826 |

- A symbolic render parses each complete entry once (`digest._declared`), and a file view parses
  nothing: **4.1 parses per fold** here, one per complete entry.
- Retention is untouched, so **the stored digest is byte-identical under A and under B** (2 267
  characters of JSON); the lane is the only thing that grows it, by **559 bytes (+24.7 %)** for the
  three units it collected. Storage does not argue against the switch on its own.
- On this workstation (macOS, `python3.12`, `--cost --rounds 5`, best of five, fold plus render of
  the same 22 folds): A 61.5 ms / 29.1 KiB peak, B 72.2 ms / 55.9 KiB, C 101.9 ms / 55.9 KiB; process
  RSS 28.8 MiB. In the container (Linux, `python3:3.12-slim`): A 45.2 ms, B 56.8 ms, C 80.6 ms, with
  the same parses and the same state bytes. The ordering, not the digits, is the claim: a symbolic
  render costs roughly 20 % more wall time and twice the peak allocation of a file view on this
  corpus, and the lane's own folds add another 40 %.

The instruction sentence is charged on every prompt: 203 characters (51 estimated tokens) per fold,
4 466 characters over the corpus. That is the price of telling the proposer a source must name a
declaration, and it is paid whether or not the session read anything.

## The guard rails, replayed

| rail | what was executed | verdict |
| --- | --- | --- |
| Knowledge disabled | `fold.fold_knowledge` with `config.knowledge=False`: returns `None` **before** any representation is chosen, zero store writes | pass |
| host unreadable | the same gate for a host outside `KNOWLEDGE_HOSTS`: `None`, zero store writes | pass |
| Micro-skills allowance | a card admitted on a **symbol** proof is one card: 1 card / 45 tokens uncapped, 0 cards under a 30-token allowance, 1 under 150 | pass |
| shared proposer | the prompt the stage would send under C is byte-identical to `proposal_instructions + digest_sections` and to the 6 075 characters `variants` measures; one builder, one call | pass |
| provenance and delivery | the proof is re-validated against the checkout it would inject into, never against a stored hash; a symbol proof survives an edit outside its declaration, a file proof of the same read does not | pass |
| shell writes (#178) | a write result that names a path **and** carries text is the shape `_read_result` reserves for the host's read reader, so the lane skips it whole; a write presents no text, so `written-only` recovers nothing | pass |

The rails this replay cannot execute mechanically — the shared call itself, inside the plugin's fold
— are settled by the census instead: the representation is named in **19 functions across 4 files
under `knowledge/`** (`--inventory`), and in **none** of `microskills/`, `plugin/fold.py`, the
delivery selection or the shell-write path. No rail can branch on it because none of them mentions it.

`te knowledge variants SESSION` — the operator diagnostic — runs on a measured session and exits 0
with the three rows and the per-file losses (printed in the block at the end of the generated
section). The Vibe fold's own diagnostics are the lane's `knowledge.recovered` record, measured here
by reason: six refusals, one each of `ambiguous-declaration`, `truncated-output`, `unattested-path`,
`uncovered-line`, `unparsed-file`, `unsupported-language`. **A refusal is a diagnosis, never an
inference**: a session whose code was presented and refused keeps its named reason, and the lane
never falls back to a file.

## Recommendation

**Make B+C the only path, and do it in the order [`inventory.md`](inventory.md) gives — but arbitrate
these four losses first.** The evidence supports the switch on simplicity and honesty, not on cost:

1. **It simplifies what a proof can be.** After the switch there is one kind of evidence, one refusal
   vocabulary and no `fallback` record. The census counts 35 lines that exist only to choose, and the
   inventory's estimate is a net removal of code, not a rewrite: the matcher that replaces the file
   view (`proof.match_declaration`, `proof.match_fragments`) already exists and is not new complexity
   — it is the complexity this switch *keeps*, having been written by #185/#186 either way.
2. **It does not save prompt characters on a corpus of small sessions.** The instruction sentence
   costs more than the declarations save unless a session reads declaration-poor files. Anyone
   expecting a token saving from "symbols only" should expect the opposite on this corpus.
3. **It costs coverage on code with no declaration.** Routes, configuration, imports and module-level
   initialisation become uncitable — 79 lines and 17 imports here, 6 of A's 10 admissions. If those
   are the mechanisms the stock is supposed to explain, a symbols-only product cannot explain them.
4. **It is more durable, not less.** A symbol proof survives edits elsewhere in the file, so cards
   survive a task that touches neighbouring code — the exact case where the 2026-12-07 run filed
   sixteen refusals for one HTML project. That is a real gain, and it is a *loss of strictness*: an
   edit inside the declaration is caught, an edit beside it is not.

The losses I would accept, and would ask the owner to confirm:

- **the four file-level citations** — they are the price of one granularity, and their absence is
  visible as a named refusal rather than a wrong admission;
- **the two fallback admissions** — a proof that cannot analyse a declaration should not pretend to
  prove it; `symbol-unresolvable` is the honest answer, and the entry stays in the catalogue with no
  code so the refusal names what is missing;
- **the parse cost** — 4.1 parses per fold and ~2× peak allocation on a symbolic render, measured,
  bounded, and already paid by any fold that resolves a symbol today.

The loss I would **not** accept without a separate decision: **running the lane only for Vibe**. A
symbols-only product that collects nothing new on Claude Code, Pi and Copilot is a product whose
collection depends on the host, and this replay measures that as `N/A` rather than as a gain. If B+C
becomes the path, extending the lane to the other three hosts is the next ticket, not an assumption.

And no profitability conclusion: nothing here measures a model, so nothing here says a symbolic
digest produces better or worse Knowledge, only that it sends less code, proves less of what it
sends, and refuses more citations by name.

## If the switch is decided: the amendments it owes

Applying the switch is a separate ticket; these are the words it must change, prepared here so the
decision can be taken on the text rather than on a surprise diff.

**`GLOSSARY.md`, `**Knowledge Evidence**`** — the last two sentences become:

> A complete read that names a declaration proves that declaration, under the **Knowledge Signal**
> name that designates it. A name the observed version does not declare (`symbol-absent`), one
> several declarations answer to (`symbol-ambiguous`), or one no grammar can resolve
> (`symbol-unresolvable`) proves nothing, and a complete read that names no declaration proves
> nothing either (`symbol-needed`): there is no whole-file proof and no fallback, so a source is
> admissible only on the declaration it names. A partial read keeps its own rules and never falls
> back to the file.

**`GLOSSARY.md`, `**Knowledge Catalogue**`** — one sentence to add, after "…the work sequence,
session and read each ref names":

> An entry shows the declarations the observed version holds — the qualified names it proves and the
> source of the outermost ones — never the file: code outside every declaration is not shown and
> cannot be cited from that entry.

**`GLOSSARY.md`, `**Knowledge Observation**`** — unchanged in fact ("the whole file for a complete
read" stays true of the observation), but the entry must say that a complete observation is
*presented* as its declarations. Add: "A complete observation of a file whose declarations cannot be
read is retained and shown with no code: it can be cited by nothing."

**`docs/adr/0004-qualified-knowledge-signal.md`** — the note of 2026-12-13 becomes a **superseding
amendment**, not a note: the decision it records ("a symbol proof when a declaration can be resolved,
a whole-file proof where nothing about it can be analysed") is replaced by "a symbol proof, or the
named refusal". The consequences it lists must change with it: the `fallback` record disappears, the
"Known limitation" about a fallback survives as the `symbol-unresolvable` refusal, and the migration
paragraph must say **no legacy migration is forced**: a stored entry carrying a file proof or a
`fallback` keeps verifying where its file still matches (`proof.verify_proof` keeps its file branch),
is masked where it does not, and nothing rewrites it.

**`docs/ARCHITECTURE.md`** — the two sections "The representation variants A, B and C" and "What the
three representations cost, measured" become one section about the single path, and this page becomes
the evidence they cite.

**`tokeneconomizer/knowledge/README.md`** — the "Four hosts have a measured read-time lane" paragraph
and the digest paragraphs keep their text; what must go is every sentence that offers a file proof as
an outcome, and `te knowledge variants` must be re-described as a cost/diagnostic command over the
one representation (or dropped with `variants.py`, see the inventory).

## Reproducing this

Nothing below calls a model, and nothing needs a key.

```bash
# the whole document, as JSON
python3 experiments/scripts/replay_symbolic_variants.py --json

# the page's generated section, and the only writer of report.json + the section
python3 experiments/scripts/replay_symbolic_variants.py --publish docs/benchmark/symbolic-variants-188

# the cost figures (this machine's; the two counters are the code's)
python3 experiments/scripts/replay_symbolic_variants.py --cost --rounds 5

# the census the inventory quotes
python3 experiments/scripts/replay_symbolic_variants.py --inventory
```

In the container, with no network at all and an unprivileged user:

```bash
docker build -t te-188-symbolic experiments/docker/symbolic-variants
mkdir -p /tmp/out188
docker run --rm --network none --user 65534:65534 --tmpfs /tmp \
  -e HOME=/tmp -e TMPDIR=/tmp -v "$PWD:/repo:ro" -v /tmp/out188:/out:rw -w /repo \
  te-188-symbolic python experiments/scripts/replay_symbolic_variants.py --out /out
diff /tmp/out188/section.md <(python3 experiments/scripts/replay_symbolic_variants.py \
  --out /tmp/host188 >/dev/null && cat /tmp/host188/section.md)
```

The two artefacts are identical, on the host and in the container: the fixture declares every input,
the replay reads no clock into a counter and iterates no set, and the paths the diagnostic prints are
rewritten to the fixture's own names so a published figure cannot carry `/tmp`. The page's generated
section is pinned by
[`experiments/tests/test_symbolic_variants_report.py`](../../../experiments/tests/test_symbolic_variants_report.py):
a figure that moves fails that test, and `report.json` beside this file is the same document.

## Limits, stated plainly

- **Synthetic sessions.** Every figure here is the pipeline's behaviour on 15 declared sessions, not
  on a campaign. They are not extrapolated to a repository, a task or a model.
- **One host has a collection gain.** The lane is Vibe's alone in this branch; Claude Code, Pi and
  Copilot are measured for presentation only, and their `collection Δ` is `N/A`.
- **Two payloads are synthetic by design** (the write echoes): they measure a rule, not a host.
- **The tokens are an estimate.** `stage.knowledge_tokens` is `(characters + 3) // 4`, not a
  tokenizer's count, and every prompt figure above inherits that.
- **The cost figures are a machine's.** Only the parse counter and the digest state are properties of
  the code; wall time, CPU, peak allocation and RSS are printed and never committed.
- **No attested corpus.** The manifest's four cells have no streams on disk, so the "real sessions"
  half of the comparison is absent, named, and left `N/A`.
