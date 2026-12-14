# Code Memory is given where a tool call names it

Status: accepted. Amended in part by ADR 0004, which settles what a call has to write to name
a symbol; the delivery rule below is unchanged.

Relevant Code Memory reaches the agent after a tool call explicitly names a file or symbol
it covers. This is the single delivery rule across hosts. Hosts without a channel for
Code Memory after a tool call have no Code Memory delivery. Micro-skills still deliver
their Facts at session start.

A local benchmark on Pi (2026-11-27, three runs per variant, blind evaluation) compared
startup, delivery after a tool call, and the combination. Delivery after a tool call was
judged best and cost least. The benchmark measured Pi only.

## Considered options

- Keeping startup delivery would retain a second delivery path and require the agent
  to spend context on Code Memory before encountering the code it covers.
- Keeping prompt delivery where a host cannot inject after a tool call would give
  Hermes and Droid some Code Memory coverage. A single delivery point keeps the rule
  and its matching behavior consistent across hosts.

## Consequences

- A call naming only a symbol makes entries covering that symbol eligible. A call
  naming a file makes entries covering that file eligible, including entries about
  its symbols.
- Delivery after a tool call uses the full Code Memory Allowance. The startup settings
  and restoration path are removed. Development sessions that need a clean context
  can be restarted.
