# Product and benchmark retain distinct proposer cadences

Status: accepted, 9 December 2026; revised 11 December 2026 (#154/#155 — see "Revision" below). See [issue #137](https://github.com/maurice30120/TokenEconomizer/issues/137).

The native plugin retains its default cadence of three finished conversations. The
historical benchmark harness retains five tasks for each learning arm in the standard
four-arm comparison. Both Micro-skills and Code Memory use the shared proposer; baseline
does not propose. This supersedes the earlier requirement in #137 to harmonize the
product and benchmark at five finished conversations.

The product follows its native Session lifecycle. The harness keeps the historical
task-based experimental protocol and its reference cadence, rather than changing the
product default to suit experiments or changing that protocol during the Docker
integration. These are different operating contexts, not equivalent counting units:
one task may involve several conversations. Retaining the historical cadence preserves
that aspect of the protocol, but does not establish comparability of the entire Docker
integration or demonstrate that either cadence is optimal.

Workloads must allow several discovery cycles and subsequent tasks on which reuse can be
observed, retaining state between tasks. This addresses the concern that short sequences
leave too few opportunities for discovery and reuse without accelerating the proposer
specifically for the benchmark. Reports must state effective settings and separately
count tasks, finished Sessions and proposer cycles. Results at different cadences or
counting units must not be presented as equivalent.

First Docker qualification is limited to a lane that already has one native conversation
per task, without changing its retry rules. This preserves the existing Micro-skills
protocol and native triggering behavior: configuring five does not promise calls on
tasks 5, 10 and 15. Lanes with multiple conversations per task remain explicitly
unqualified until their parity is resolved before a campaign. Do not merge sessions,
suppress hooks or add a competing counter or proposer to force a task-based schedule.
This decision does not authorize changes to digest, evidence, admission or locking.

Profiles outside the standard comparison remain unchanged in #137, including Codex
`envfacts+distiller` at ten. Configuration defaults such as `Code MemoryConfig` at three
must be distinguished from the effective settings of the compared arms; silent profile
substitution must be rejected.

## Revision of 11 December 2026 — what the comparison is, and what it is not

[#154](https://github.com/maurice30120/TokenEconomizer/issues/154) decides the main comparison
returns to the historical architecture of TokenEconomizer/Microsoft, and
[#155](https://github.com/maurice30120/TokenEconomizer/issues/155) wires it. The three points
below say which passages of the text above are **replaced**; the rest stands, including every
retry rule and every counting unit of a usage that does not select this protocol.

1. **The comparison no longer runs the plugin on the agent's lane.** The benchmark orchestrates
   the mechanisms through `experiments/scripts/run_experiment.py`, `te_bench/facade.py` and
   `te_bench/code_memory_stage.py`: the Micro-skills prefix at the start of the conversation,
   Code Memory after a relevant tool call through the harness relay (`code_memory_after_tool`,
   the relay of `te_bench/code_memory_channel.py`), and the product's own selection, capture,
   contracts, admission and proposer underneath. That relay has one implementation and two
   addresses, chosen by the lane: a unix socket where the agent shares the host's filesystem,
   and a loopback TCP port behind the runtime's host alias where it runs in a task container --
   a unix socket bind-mounted into a container carries the path and not the socket, and every
   call comes back `{}`. In the container case the harness also copies the task's tree out and
   attests that copy as the attempt's root, because Code Memory verifies a proof against real
   bytes and `/testbed` is not a path the driver can open. The plugin is neither installed nor
   activated in the agent's container. It follows that "the Docker integration" no longer names
   the comparison: Docker isolates the agent, the repository and the evaluation, and nothing
   else learns there. The protocol is **selected by name** (`--benchmark-protocol
   historical-no-plugin`), never inferred from an arm name: `baseline` and `code-memory-only` are
   also warm-stock and paired-run arms, and those keep the rules this revision does not touch.
   The absence of the plugin is a **prerequisite of the lane, attested in the qualification
   matrix with its evidence** -- not an exemption from #148, and not a qualification of its own.
2. **The counting unit is now the same on both sides, and it is still stated.** For these four
   arms a task executed is a finished conversation is one learning unit, so the sentence above
   -- "one task may involve several conversations" -- describes the other historical uses and no
   longer describes this one. The four arms therefore run **one conversation per task and
   without retry**, and a lane whose own retry rule makes two conversations is refused for them
   (`te_bench/comparative.py`, code
   `multi-conversation`) rather than silently lowered. Retry rules on every other arm and
   every other lane are unchanged. The fourth paragraph above -- a qualification "limited to a
   lane that already has one native conversation per task, without changing its retry rules" --
   described the first Docker step under #137; what replaces it is a protocol that refuses the
   multi-conversation lane outright, not one that qualifies it later. The unit is checked
   against the agent's own trace, not against a declared parameter: exactly one invocation, and
   the terminal event that says that conversation ended. A start with no end is a killed or
   timed-out conversation -- filed, and folded by nobody. Which terminal that is comes from the
   host: `result` for Claude, `turn.completed` for Codex, and for Vibe the `outcome` of the
   `export.json` a headless run leaves (its closed `RunOutcome` taxonomy), copied verbatim
   beside the trace. An agent whose terminal the harness cannot name is refused at launch
   rather than read as a run that never finishes.
3. **The plugin keeps its own proofs, separately.** The four-arm suite in
   `experiments/te_harness/docker_native/arms.py` is relabelled as what it measures
   (`KIND = "plugin-integration"`): the real plugin, installed and activated in a container,
   learning natively and delivering its own blocks. It is #121/#152's evidence and it is not
   the comparison. A lane with two learners is not a comparison of one.

What this revision does **not** decide: that the two paths are equivalent. Parity of the
components is pinned on controlled traces (`experiments/tests/test_code_memory_parity.py`,
#74) and the free parity of the native plugin against the harness is #156's own ticket. The
cadence stays 5 tasks for the three learning arms and the product default stays 3 finished
conversations; this revision changes neither number.
