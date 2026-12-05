# Vibe 3.2.0 local-provider captures

`messages.json` is the checkpoint message chunk from a real Vibe CLI run against the scripted
loopback provider in `tests/drivers/vibe_local.py`. `effect.json` is the tool's completed
projection event from the same run. `usage.json` is the native listing's cumulative token usage;
`usage-journal.json` contains that run's completion intents and results. The tests construct only
the surrounding directory and manifest so they can replay these captures without Vibe installed.
No remote model was contacted.

`compacted-projection.json.gz` is the public projection from a second local-provider run with a
long synthetic prompt and forced low compaction threshold. It retains the full synthetic prompt,
tool effect, compaction marker and final assistant reply.
