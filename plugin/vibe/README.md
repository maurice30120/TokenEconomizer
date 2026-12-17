# TokenEconomizer for Mistral Vibe

Build with `python3 scripts/build_plugin.py --vibe --out dist/vibe` and install the resulting
`tokeneconomizer` directory under `~/.vibe/plugins/`. From a checkout, `scripts/install-dev.sh
--hosts vibe` does both. The native package is separate from the
Claude Code marketplace because Vibe does not load hooks from imported Claude plugins.

Run the harness with `python3 scripts/vibe_harness.py`, from the checkout, with a tested
Vibe on PATH: 3.2.0 and 3.2.1 are the tested versions. It builds and installs the built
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
Verified on the tested versions: Vibe compacts an over-threshold turn and tells no hook, so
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
