# Product and benchmark retain distinct proposer cadences

Status: accepted, 9 December 2026. See [issue #137](https://github.com/maurice30120/TokenEconomizer/issues/137).

The native plugin retains its default cadence of three finished conversations. The
historical benchmark harness retains five tasks for each learning arm in the standard
four-arm comparison. Both Micro-skills and Knowledge use the shared proposer; baseline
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
`envfacts+distiller` at ten. Configuration defaults such as `KnowledgeConfig` at three
must be distinguished from the effective settings of the compared arms; silent profile
substitution must be rejected.
