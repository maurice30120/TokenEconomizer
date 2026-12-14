# A container-recorded session origin is accepted beside the attested root

Status: accepted, 12 December 2026. See [issue #166](https://github.com/maurice30120/TokenEconomizer/issues/166)
and [ADR-0005](0005-attested-benchmark-workspaces.md).

The Code Memory fold learns from the recording the agent wrote itself, and refuses a
reconstruction of it: `_validate_vibe_transcript` re-reads the native session directory,
checks that the attempt's tree is still there, and checks that the session's
`meta.json.origin_directory` is the tree the attempt ran in. That rule is right for a lane
whose agent runs on the host.

It cannot hold for a lane whose agent runs in a **task container**. There the harness attests
the host copy of a tree (`<run>/tree`) and hands the agent the same tree mounted at a fixed
path (`/testbed`). The CLI writes the path it saw, so its session says `origin_directory:
"/testbed"` -- a path that, on the host, is where the container mounted the tree and where the
fold's copy is not. The check compared the two as one string and refused every recording of
the first real paid run of #166 (`native-transcript-lost`), which cost a whole cell.

**Decided.** A runner may declare `container_root` on the attempt it attests -- the path it
handed its agent -- and the fold then accepts the session's origin if it equals **either**
the attested root or that declared container path. Nothing else moves:

- the recording is never rewritten to agree. The host does not patch `meta.json`, does not
  shadow the path, and does not copy the session under a different origin: the agent's own
  provenance stays exactly what the agent wrote;
- the declaration comes from the runner, never from the recording. A session cannot name
  itself into acceptance;
- the host lanes keep the single-root rule. `container_root` defaults to `None`, and the
  `origin` case of `test_attested_vibe_transcript_diagnostics_stop_before_proposing` still
  refuses a session recorded elsewhere;
- a lane that cannot name the session when it attests the attempt (the CLI mints the id and
  writes it only at the end) attests the **store** the CLI writes into; the fold takes the
  single session inside it. Zero or two sessions are refused, never picked -- "this
  attempt's recording" has to be one recording.

What this does not change: ticket #73's rule that the fold reads a native recording and never
a reconstruction; the attempt root the read-time captures are verified against; the answer-key
layers; and the qualification status of the lane, which stays unqualified until a paid run
attests it.

The provenance chain is: the harness attests the tree (`root`) and the path the agent saw
(`container_root`); the CLI records the latter; the fold proves the recording belongs to the
attempt by matching it against the former. A mismatch is still a refusal, and it is the only
thing that changed -- the set of paths a match may come from now has two members instead of
one, and both were declared by the harness before the agent ran.
