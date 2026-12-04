# TokenEconomizer for Mistral Vibe

Build with `python3 scripts/build_plugin.py --vibe --out dist/vibe` and install the resulting
`tokeneconomizer` directory under `~/.vibe/plugins/`. From a checkout, `scripts/install-dev.sh
--hosts vibe` does both. The native package is separate from the
Claude Code marketplace because Vibe does not load hooks from imported Claude plugins.

The tested targets are Vibe 3.2.0 and 3.2.1. Run `python3 tests/drivers/vibe_local.py` from the checkout
with that version on PATH to validate the built package against a local scripted provider. The
harness uses an isolated Vibe home, temporary repository and TokenEconomizer state; it disables
telemetry and update checks, and requires no remote API key. `TE_HOST=vibe` selects Vibe for `te`,
and `TE_DISABLE=1` disables hook processing. History import reads Vibe sessions from
`$VIBE_HOME/logs/session` (default `~/.vibe/logs/session`). Native usage is complete only when
the recorded completion usage reconciles with the session total; missing evidence is marked
partial or absent. Vibe does not supply a verified dollar cost, so it remains unknown.

Vibe may discard old journal segments and compacts its model context. Compacted sessions are
read from retained public history, which omits image bytes. Completion usage may remain partial
when the supporting journal has been removed. Set `TE_FORCE_COMPACT=1` when running the local
harness to exercise compaction.

Vibe 3.2.0 and 3.2.1 cannot run a turn with no tool at all: their local harness advertises eight tools
whatever `enabled_tools` or `disabled_tools` say, and no setting the CLI reads removes them. The
filter does deny their execution — a forged Bash call with `--enabled-tools __none__` returns
`tool_denied` even under `--auto-approve`, while the same call without the allowlist runs under
that flag. The plugin's own model calls (micro-skills' proposer, the loop guard's judge) follow
that evidence: `vibe -p --enabled-tools __none__ --max-turns 1 --trust` in a throwaway directory,
with `TE_SIDECALL=1` so the nested session's hooks do nothing. They are **off by default**; turn
them on with `te --host vibe config set vibe_sidecall=on` or `TE_VIBE_SIDECALL=1` in the hook
environment, since the tools remain advertised. Usage comes from the `export.json` each call
writes, so a side call is charged rather than guessed: on its fresh input tokens, the export's
`input_tokens` net of the cached share the same field counts.

Vibe reads provider keys from the macOS Keychain when the key's environment variable is absent.
The harness sets a dummy one and asserts that no Keychain read is attempted, so it never reaches
the person's real credentials. Tool disabling in the CLI is verified for execution only: Bash and
the seven other harness tools stay in the model request whatever the filter says.

A Knowledge card delivered after a tool call is announced through the hook's `system_message`, so
the CLI shows a line naming the files it is about and the tool whose result named them. The other
mechanisms' notices use the same channel.
