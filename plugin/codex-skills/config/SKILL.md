---
name: "config"
description: >
  Show or change TokenEconomizer's settings: turn micro-skills, tool pruning, the loop guard or Knowledge on or off, or tune them, for this repository or (with --global) every repository. Use when the user asks to configure, enable or disable TokenEconomizer.
---

# TokenEconomizer: config

Run this command in the repository's root directory:

```
"${TOKENECONOMIZER_HOME:-$HOME/.tokeneconomizer}/bin/te" --host codex --cwd "$(pwd)" config ARGS
```

Use `show` as ARGS unless the user asked to change a setting; then `set KEY=VALUE ...` or `unset KEY ...`, adding `--global` only if they asked for every repository. Show the output verbatim in a code block; if a setting was rejected, say why in one sentence.

Changing a setting (`set`, `unset`) writes TokenEconomizer's own state under `~/.tokeneconomizer`, outside the workspace, which the sandbox keeps read-only: run that command with `sandbox_permissions` set to `"require_escalated"` and a one-line `justification`, so that Codex asks the user to approve it. `show` reads only and needs no approval.

The command reads and writes only TokenEconomizer's own state (under `~/.tokeneconomizer`); it
makes no model call. If it reports that the launcher does not exist, the plugin has not run in a session yet:
ask the user to start a new Codex session in this repository first.

## Knowledge

Knowledge is enabled with one setting: `set knowledge=on` (`knowledge=off` disables it).
Relevant Knowledge then arrives only after a tool call that names a covered file or symbol, on
Pi, Copilot and Claude Code. There is no other delivery point: no Knowledge at session start,
on resume or after a prompt, and no Knowledge at all on Codex, Cursor, Antigravity, Grok,
Hermes, Droid or opencode. Two settings bound what a conversation may receive in total,
`knowledge_max_cards` and `knowledge_max_tokens`; there is nothing else to choose.

The old `knowledge_injection` and `knowledge_startup_share` settings no longer exist. `set`
refuses each one and says where its behaviour went; `unset` still accepts it and removes the
key, so a development install can be cleaned.

Settings apply on subsequent hooks; already delivered cards stay in context.
