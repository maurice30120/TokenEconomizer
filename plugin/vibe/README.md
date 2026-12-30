# TokenEconomizer for Mistral Vibe

Build with `python3 scripts/build_plugin.py --vibe --out dist/vibe` and install the resulting
`tokeneconomizer` directory under `~/.vibe/plugins/`. From a checkout, `scripts/install-dev.sh
--hosts vibe` does both. The native package is separate from the
Claude Code marketplace because Vibe does not load hooks from imported Claude plugins.

Run the harness with `python3 scripts/vibe_harness.py`, from the checkout, with the latest
Vibe release on PATH. It builds and installs the built
package into an isolated Vibe home with a temporary repository and TokenEconomizer state,
and drives a real `vibe -p` against a local scripted provider (telemetry and update checks
off; no remote API key). It verifies the built package end to end: the full injected block
and repo map in the first request, with all five hook events hooked (#84); the fact cycle
across sessions, where four exercised sessions feed the proposer -- a `vibe -p` side call
-- until a Fact is promoted and a fifth session receives it in its first request, with a
control run with the switch off making no side call (#87); the Code Memory cycle and its
verified compaction limit (below) (#88). Contributors can run the same phases through the
driver the command wraps, `tests/drivers/vibe_local.py`. `TE_HOST=vibe` selects Vibe for
`te`, and `TE_DISABLE=1` disables hook processing. History import reads Vibe sessions from
`$VIBE_HOME/logs/session` (default `~/.vibe/logs/session`). Native usage is complete only when
the recorded completion usage reconciles with the session total; missing evidence is marked
partial or absent. Billed dollar cost remains `unknown`. Complete sessions with a single
recorded `deepseek-v4-1-flash-1017` model carry an API reference estimate at Mistral's global
Standard rates, with the source, verification date and rates retained. This is a reference
tariff, not proof of the session's provider or invoice. Missing identity, recorded model
switches and partial usage remain unestimated. Status displays coverage and the known
session subtotal, excluding plugin overhead; it does not establish subscription savings.

## ToolPrune capability matrix (#256)

The [local capability matrix](../../docs/benchmark/vibe-toolprune-256/README.md) records the measured
Vibe 3.2.7 behavior for built-in tools, MCP servers and plugins. CLI and config filters deny Bash
execution while leaving its definition advertised; `enabled_tools` removes only three peripheral
definitions in the fixture. Per-server MCP switches, `enable_mcp = false` and `disabled_plugins` remove
tools from search and programmatic execution, with their scope and restoration measured. The global MCP
`disabled_tools` spellings tested had no effect, and direct plugin exposure requested through
`toolOverrides` was not observed. The report also covers the `--auto-approve` permission limitation.

Run `python3 scripts/vibe_toolprune_harness.py --output /tmp/vibe-toolprune-256/report.json`. Its
provider and fixtures are loopback-only and scripted; no hosted model is called.

The plugin's own model calls (the micro-skills proposer, the loop guard's judge) run `vibe -p`
headless with every tool denied (`--enabled-tools read_file --disabled-tools read_file`).
The allowlist excludes all other tools and the denylist refuses the sole remaining tool;
the harness forces write and shell calls and checks that neither executes. They are OFF
unless enabled with `te config set vibe_sidecall on`
or `TE_VIBE_SIDECALL=1`: a side call writes a session of its own under `$VIBE_HOME`, so it is
opt-in like Droid's, and it is charged from that session's recorded usage: the `inputTokens`,
`cachedInputTokens` and `outputTokens` of `listing-summary.json`, reconciled with the journal's
completion usage, whose `cache_write_tokens` is optional. Cached prompt tokens are never counted
again as fresh input, and a reported cache write is billed at the cache-write weight rather than
dropped, while one the session does not report is billed as none. If that session
cannot be identified, overhead is estimated instead of using another session's counters.
The ledger stores only each side call's effective token total, not its raw usage breakdown.
Existing records are not rewritten after accounting corrections, and their historical overhead
cannot be recalculated from the ledger alone.

Vibe may discard old journal segments and compacts its model context. Compacted sessions are
read from retained public history, which omits image bytes. Completion usage may remain partial
when the supporting journal has been removed. Set `TE_FORCE_COMPACT=1` when running the local
harness to exercise compaction.

## Code Memory

A Code Memory entry is grounded in what a session verifiably read: the evidence is the read
tool's own structured result, recorded by the session itself -- never text a hook added to a
rendered result -- so a delivered entry's sources match what the session actually covered.
In the recorded compaction checks, Vibe compacted an over-threshold turn without notifying a hook, so
the Relevant Code Memory delivered before the compaction is dropped with it and is not given
again in that session; a fresh session whose tool call names the signal gets it again.

A Code Memory entry delivered after a tool call is announced through the hook's `system_message`, so
the CLI shows the entry itself -- whole, unaltered and in the order it was injected -- under a line
naming the files it is about and the tool whose result named them: what the person reads is the text
the model was given. TokenEconomizer never summarises or shortens that text; a length Vibe's own
rendering cuts is Vibe's limit and not the plugin's. The delivery itself is unchanged: the entry
reaches the model once, through `hook_specific_output.additional_context`, and nothing is announced
when nothing is delivered (the mechanism off, a shadow run, a card already given, an exhausted
allowance, a replayed hook, or a call naming no covered file). The other mechanisms' notices use the
same channel.

## Run book: installing, and starting from a blank slate

Two modes, and they are not the same command:

- `scripts/install-dev.sh --hosts vibe` — reinstall/update the package from this checkout. It
  changes nothing about what has been learned and forces no setting (#237).
- `scripts/install-dev.sh --fresh-vibe` — **destructive, one-off, first-time setup**: it deletes
  every Vibe repository's learned state, installs the package, and turns both memories on for
  Vibe. No backup, no archive, no extra question: running it *is* the authorisation. Add
  `--dry-run` to see every path and setting without changing anything. Nothing runs it for you —
  not `git pull`, not an upgrade, not a plain reinstall.

The reset on its own is `te --host vibe reset-learning [--dry-run]`, and `--fresh-vibe` is that
command plus the install and the activation.

### What the reset removes

Per repository and per agent, under `$TOKENECONOMIZER_HOME/repos/<key>/<agent>/` — for every
repository TokenEconomizer knows for that agent, including every clone and linked worktree of it
(they share one stock, removed once):

- `sessions/` — the per-session records a fold reads. Kept, every old session would be folded
  again and its facts learned back.
- `folded.json` — the register of sessions already folded.
- `injection.json` — the cached rendered Micro-skills block, which the hook injects until the next
  fold: the one file whose survival would still put old facts in front of the model.
- `mechanisms/envfacts_state/` — the Facts `envfacts` learned.
- `mechanisms/manual_state/` — the proposer's Facts, its window of session digests and its
  `forgotten` list.
- `mechanisms/code_memory_state/` — the Code Memory stock of the logical repository.
- `mechanisms/code_memory_captures/` — the read-time captures of sessions still open.

### What it deliberately leaves

- `repos/<key>/config.json` — the settings: this removes what was learned, not how the plugin is
  configured. `repos/<key>/repo.json` — the repository's identity.
- `untool.json`, `untool_applied.json` — tool pruning is another mechanism, and the applied list is
  what `te toolprune restore` needs to take back what it wrote into a checkout.
- `envelope.json` — the loop guard's learned turn envelope, never injected as a memory.
- `history.json` — the history import's own record: what it read, and the `skipped` marker that
  keeps it from starting again.
- `ledger.jsonl` — the append-only record of what each session cost, and the other half of the
  import gate: an import runs only into a store with **no** `folded.json` entry **and** no
  `kind:"session"` record in the ledger, so keeping the ledger is what actually stops an agent's
  earlier sessions being read again once `folded.json` is gone. `events.jsonl`, `notices.json`,
  `sidecalls.json` — append-only records and bookkeeping; nothing in them is injected.
- `history.log` — with `fold.log`, `judge.log` and `repomap.log`: detached-job output.
- `mechanisms/interface_state/` (Codex's capability-package evidence) and
  `mechanisms/knowledge_state/` (the retired pre-#189 layout, which nothing reads).
- `sessions/<agent>/` and `hosts/<agent>/` under the state root — the session-to-repository pins,
  the tool catalog and the "model calls paused" marker.
- `~/.vibe` — Vibe's own home: the raw session history, the logs and the plugin itself. No git
  checkout is touched, and no other agent's state is touched.

One file is *written* rather than removed, and the rule is one sentence: **a store under that
agent with no `history.json` gets one**, whatever else it still holds. The file is the import's
own record of what it read, and the reset cannot tell a store it has just emptied from one an
earlier version emptied — while a store left with neither that record nor a `kind:"session"`
record in its ledger is the one that reads as never imported, so a session start with
`history_import=on` would read the agent's old logs again. So the reset writes the `skipped`
marker the import writes for itself, and nothing old is re-read. It is a work item in its own
right: a run that stopped after its last deletion and before that write leaves the store owing
it, and running the command again finishes it. `--dry-run` names the file it would write.

### When it refuses

It changes nothing and exits non-zero when the scope cannot be established — there is no state
directory at the effective root, or no `repos/` in it (an empty `repos/` is a store with nothing
learned yet, and a successful no-op), or the root is not a directory, is your home directory
itself, or a state path leads outside it — when a fold, the proposer or a live session is holding
its lock, and when a history import still has a live heartbeat. A mistyped `TOKENECONOMIZER_HOME`
therefore fails here instead of reporting an empty scope. A dry run never writes a lock file
either, so a preview is safe at any time.

### If a run stops half-way

Every refusal above is a check made before the first file is deleted, so a refusal deletes
nothing — including a store it cannot lock or read, which is one more refusal and not a
half-done run. A run that fails *while* deleting — a full disk, a directory made unwritable under
it — is not rolled back: it names the path it stopped at, and what was already deleted stays
deleted, so a repository can be left half blank. Running the same command again finishes the
rest; it is idempotent, and a rerun finds nothing left of what the first run removed.

The three outcomes have their own exit codes, because `scripts/install-dev.sh` and any script of
yours has to tell them apart without reading prose: **0** nothing left to do, **1** stopped
part-way (a rerun finishes it), **2** refused (nothing was changed, so there is nothing to
finish).

### What is on for Vibe afterwards

`--fresh-vibe` writes `<state root>/hosts/vibe/config.json` — the settings one *agent* owns, which
apply in every Vibe repository, present and future — with `microskills=on` (which is
`envfacts+distiller`), `code_memory=on`, `shadow=off` and `enabled=true`. Other agents read the
same repositories and none of it applies to them; the shared per-repository `config.json` is not
touched. Inspect or undo it with `te --host vibe config show --for-host` and
`te config unset --for-host KEY`.

The run then reports what the plugin **resolves** for Vibe — the same four values, read back
through the settings path its hooks use — rather than repeating what it asked for, and fails when
the two differ. That is how a `TE_*` variable in Vibe's environment (or a layer written later)
shows up instead of being claimed away: `TE_CODE_MEMORY=off` makes the run end with
`code_memory=false` and the variable's name, not with a line saying the memory is on.

**A repository cannot opt out of a host-level "on".** The host file outranks the shared
per-repository `config.json` — that is what makes an agent-only switch possible at all — and only
environment variables outrank it in turn. So once `--fresh-vibe` has written
`microskills=envfacts+distiller` and `code_memory=true` for Vibe, a repository whose own
`config.json` says `microskills=off` is **still on for Vibe**: the shared file is not touched, and
it is outranked rather than obeyed. To keep one sensitive repository out of it, turn the switch
off for Vibe (`te --host vibe config unset --for-host microskills`, and the same for
`code_memory`), or override Vibe's own environment for the session you are in
(`TE_MICROSKILLS=off`, `TE_CODE_MEMORY=off`). There is no per-repository escape while the
host-level switch is on everywhere.

`vibe_sidecall` is **not** part of the activation. A side call runs `vibe -p`, which may consume
quota or be billed depending on the account, so it stays off until a person has checked the
subscription and the plan's overage settings:

    te --host vibe config set --for-host vibe_sidecall=on

### What is generic here, and what is Vibe's

Both mechanisms are agent-generic, and only the *activation* is Vibe-scoped. `te --host <agent>
reset-learning` erases that agent's learning with the same lists whether the agent is Vibe,
Claude Code or Codex; and `<state root>/hosts/<agent>/config.json` is a precedence layer for
**every** host — it is inert while the file is absent, so nothing changes for the agents this
preset never writes. #237 permitted a Vibe-only override, so that is what `--fresh-vibe` writes:
it names `vibe`, and no other agent's resolution moves. A future reader should not take the
`vibe` in these commands for a Vibe-only command.

### What is left for the person at the keyboard

Nothing here can be established from a remote machine, and the run book says so rather than
claiming it:

1. the real install: `scripts/install-dev.sh --fresh-vibe` on the machine that runs Vibe;
2. `te --host vibe status` and `te --host vibe code-memory` in a real repository, expecting zero
   learned entries and no inherited block, and `te doctor` for the installation;
3. the subscription check above, before any side call;
4. a short smoke test on real sessions: a few finished Vibe sessions, a new session that names a
   covered file, and the injected block read in Vibe's notice.

### What this code does, and what it cannot claim

Five different things, kept apart on purpose (#237):

| | whose |
| --- | --- |
| the installer, the reset, the Vibe-only settings layer | this branch, tested offline |
| the plugin actually installed in `~/.vibe/plugins` | your run of `--fresh-vibe` |
| the Vibe subscription and its overage settings, before any side call | you |
| a Code Memory actually admitted on a real repository | your sessions |
| that memory actually injected, and the same block shown in Vibe's notice | your sessions |

A run of `--fresh-vibe` establishes the first line and nothing above it. Status, an empty
`te code-memory` and a clean `te doctor` are evidence for the second when you run them; the
third is a check on your account, not on this repository; the fourth and fifth need real
sessions and are what the smoke test below is for.
