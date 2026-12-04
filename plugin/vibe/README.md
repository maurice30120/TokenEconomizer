# TokenEconomizer for Mistral Vibe

Build with `python3 scripts/build_plugin.py --vibe --out dist/vibe` and install the resulting
`tokeneconomizer` directory under `~/.vibe/plugins/`. The native package is separate from the
Claude Code marketplace because Vibe does not load hooks from imported Claude plugins.

The tested target is Vibe 3.2.0. Run `python3 tests/drivers/vibe_local.py` from the checkout
with that version on PATH to validate the built package against a local scripted provider. The
harness uses an isolated Vibe home, temporary repository and TokenEconomizer state; it disables
telemetry and update checks, and requires no remote API key. `TE_HOST=vibe` selects Vibe for `te`,
and `TE_DISABLE=1` disables hook processing. Session history, transcript normalization and usage
accounting are not yet supplied by this package.
