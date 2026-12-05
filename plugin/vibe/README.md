# TokenEconomizer for Mistral Vibe

Build with `python3 scripts/build_plugin.py --vibe --out dist/vibe` and install the resulting
`tokeneconomizer` directory under `~/.vibe/plugins/`. The native package is separate from the
Claude Code marketplace because Vibe does not load hooks from imported Claude plugins.

The tested target is the Vibe 3.2 line. Run `python3 tests/drivers/vibe_local.py` from the
checkout
with that version on PATH to validate the built package against a local scripted provider. The
harness uses an isolated Vibe home, temporary repository and TokenEconomizer state; it disables
telemetry and update checks, and requires no remote API key. `TE_HOST=vibe` selects Vibe for `te`,
and `TE_DISABLE=1` disables hook processing. It runs the micro-skills cycle across sessions:
four exercised sessions feed the proposer -- a nested `vibe -p` side call -- until a Fact is
promoted, and a fifth session receives it in its first request; a control run with the side-call
switch off makes no side call and learns nothing. History import reads Vibe sessions from
`$VIBE_HOME/logs/session` (default `~/.vibe/logs/session`). Native usage is complete only when
the recorded completion usage reconciles with the session total; missing evidence is marked
partial or absent. Vibe does not supply a verified dollar cost, so it remains unknown.

The plugin's own model calls (the micro-skills proposer, the loop guard's judge) run `vibe -p`
headless with the shell denied. They are OFF unless enabled with `te config set vibe_sidecall on`
or `TE_VIBE_SIDECALL=1`: a side call writes a session of its own under `$VIBE_HOME`, so it is
opt-in like Droid's, and it is charged from that session's recorded usage.

Vibe may discard old journal segments and compacts its model context. Compacted sessions are
read from retained public history, which omits image bytes. Completion usage may remain partial
when the supporting journal has been removed. Set `TE_FORCE_COMPACT=1` when running the local
harness to exercise compaction.
