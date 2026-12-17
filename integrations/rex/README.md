# Rex observer for Code Memory (optional, personal, removable)

A text view of what TokenEconomizer's **Code Memory** does while you actually use Vibe: the entries
a session's fold **created** or **updated**, and the entries `te` **injected** after a tool call.

Rex is the terminal multiplexer the maintainer uses; it is not a TokenEconomizer host, it is not in
`SUPPORTED`, `--hosts` never names it, and nothing here is shipped in a wheel, a plugin bundle or a
marketplace install. This directory is the whole integration (ticket #238), and deleting it removes
the feature without touching TokenEconomizer.

## What it is not

- No new event kind, no new telemetry and no change under `tokeneconomizer/`: the observer **reads**
  two files the core already writes, and writes nothing anywhere.
- No model call, no network, no Docker, no new dependency: standard library only.
- No daemon and no service. Nothing is started by the installer, and `rex server status` is only
  ever asked with `--autostart=false` (Rex's own default is to **start** a server).
- No pane, no focus change and no `~/.config/rex` edit unless you type `te-rex open`.
- No desktop notification in this version: the pane (or a plain terminal) is the only output.

## What the view says, and what it refuses to say

| Label | Means |
| --- | --- |
| `CREATED` | an id that was **not** in the stock at the observer's baseline, or appeared since |
| `UPDATED` | a known id whose **contract** changed (its spec: claim, proofs, revision) |
| `RETIRED` | an id that left the stock (forgotten, or replaced) |
| `INJECTION` | `te` logged `kind=code_memory` for it after a tool call |
| `NOTICE` | something the observer tolerated: a rotation, an unreadable line, a missing stock |
| `baseline` | what was already stored when the observer started |

Two honest limits, both in the ticket:

1. **`INJECTION` is a selection, not a delivery.** The core writes that row **before**
   `host.context(...)`, so the row does not prove the block reached the model or the screen. The
   line says `INJECTION` because that is the mechanism's own name for the event; the header of
   every run spells the limit out. `shadow=on-nothing-delivered` marks a run where nothing was
   delivered at all.
2. **The first read of a stock is a baseline.** What `te` learned before you started watching is
   reported as existing, with its count, and never as a burst of `CREATED` lines. A stock that did
   not exist yet is a baseline too: the first entries written after that are real creations.

Restarting the observer never repeats an event of the same run: `events.jsonl` is followed by byte
offset, a rotation or a truncation is noticed and re-read, and an event already reported is not
reported twice.

## Prerequisites

- A TokenEconomizer checkout installed for Vibe (`scripts/install-dev.sh --hosts vibe`), with Code
  Memory on: `te --host vibe config set code_memory=on`.
- The checkout's `.venv` (what the installer builds), or any `python3` >= 3.10 with the checkout on
  `PYTHONPATH`. The observer imports the package's own repository-identity helpers, so it reads the
  stock the plugin writes, never a second copy of the layout.
- Optional: the `rex` CLI. Without it everything still works in a plain terminal.

## Commands

The installer writes `te-rex` into `TE_BIN_DIR` (`~/.local/bin`) when it finds Rex. You can also run
`./integrations/rex/te-rex` from the checkout at any time -- it picks `$TE_PYTHON`, else the
checkout's `.venv`, else `python3`.

```sh
te-rex watch                     # the view in this terminal; no Rex at all
te-rex watch --repo ~/src/proj   # watch another repository's stock (default: here)
te-rex watch --from-start        # replay the events log instead of starting at its end
te-rex watch --interval 0.5      # poll faster (default: every 2s)
te-rex watch --once              # one poll, then exit

te-rex status                    # which files it reads, what is stored, is Rex there
te-rex open                      # ask Rex for a pane labelled "TokenEconomizer Memories"
te-rex open --dry-run            # print the command Rex would run, run nothing
te-rex demo                      # write a small stock and log to watch (simulation mode)
```

Stop the view with `Ctrl-C` in the pane, or close the pane. Nothing else has to be cleaned up, and
stopping it changes no TokenEconomizer behaviour.

`te-rex open` asks Rex for a block that does not take the focus, keeps its output after the
observer exits (so a failure stays readable) and never autostarts a server:

```sh
rex split --focus=false --keep-open --autostart=false --label "TokenEconomizer Memories" -- \
    <the checkout's python> integrations/rex/rex_observer.py watch --repo <checkout>
```

A stopped server is reported, not started: run `rex server start` yourself first.

## What it watches

One explicitly chosen **logical repository**, and the **`vibe`** host's state for it, under
`$TOKENECONOMIZER_HOME` (default `~/.tokeneconomizer`):

```
repos/<repository identity>/vibe/mechanisms/code_memory_state/<identity>.json   the Code Memory stock
repos/<repository identity>/vibe/events.jsonl                                   what the hooks logged
```

The identity is the `origin` remote when the checkout has one, so a clone, a linked worktree and a
re-clone of the same repository share one stock and one log -- which is exactly why two checkouts
never report each other's entries as new. No session log is re-read, no fold is triggered and no
repository other than the chosen one is scanned.

## Simulation mode

`te-rex demo --dir /tmp/rex-demo` writes a two-entry `stock.json` and a two-line `events.jsonl`, and
prints the command that watches them. The tests use the same two entry points directly:

```sh
te-rex watch --stock /tmp/rex-demo/stock.json --events /tmp/rex-demo/events.jsonl \
             --from-start --once
```

## The installer's one line

`scripts/install-dev.sh` keeps a single guarded call, after the normal install: when Vibe was
chosen, `integrations/rex/` is still part of the checkout and `command -v rex` succeeds, it writes
(or refreshes) `$TE_BIN_DIR/te-rex` and prints how to open the view. It is idempotent, it never
overwrites a `te-rex` this script did not write (it says so, and `--force` replaces it), `--dry-run`
changes nothing, and `--hosts none` or any selection without Vibe skips the step entirely.

- Rex absent: `Rex: not detected on PATH; the Rex observer is skipped (TokenEconomizer is
  unaffected)` -- no error, no change to the Vibe install.
- Directory deleted: `Rex: integrations/rex/ is not part of this checkout; the Rex observer is
  skipped` -- even with `rex` on `PATH`. That is the decisive removability property, and
  `tests/test_removability.py` checks it by running the real installer against a checkout without
  this directory.

## Removing it

```sh
rm -rf integrations/rex            # the whole feature
rm -f  ~/.local/bin/te-rex         # the launcher the installer wrote, if it wrote one
```

No state is migrated and none has to be cleaned: the observer never wrote any. Re-running the
installer afterwards prints the skip line and does nothing else. `te`, the hooks, the fold, the
proposer, the budgets and every other host are untouched by any of this.

## Tests

```sh
PYTHONPATH=. python -m pytest integrations/rex/tests -q
```

They live here, not in `tests/`, so the normal suite is exactly what it was and keeps passing with
this directory deleted. Nothing in them touches your real `$HOME`, your real Vibe install or a real
Rex: the installer tests run against a throwaway checkout with every directory redirected, a fake
`rex` on `PATH` that records its arguments, and a stand-in for the venv Python so no `pip install`
and no plugin build happen.

## Note on publishing

This integration is versioned in this repository, which is public: committing this directory makes
its code visible to anyone, whether or not they ever install it (the ticket calls that out -- "non
diffusée" cannot be achieved by not installing it). It is not included in any wheel, plugin bundle
or marketplace package, and the same files can live in a separate personal repository instead:
nothing outside `scripts/install-dev.sh`'s guarded call names them.
