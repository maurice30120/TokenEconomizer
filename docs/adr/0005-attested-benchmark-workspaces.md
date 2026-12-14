# Web-Bench workspace provenance is attested by the harness

Status: accepted.

A Web-Bench workspace is a materialization of one attempt in a cumulative project series; it
is not necessarily a Git checkout or an export of one. The harness therefore attests which
real workspace belongs to its active attempt and Benchmark Series. A shared evaluator remote,
a project name, or a working directory supplied by a hook cannot establish that relationship.

Code Memory continues to use TokenEconomizer's native repository identity for ordinary
repositories. The benchmark may pass an explicitly attested attempt context to the shared
Code Memory primitives when the existing interfaces cannot express it, without inventing a
remote or repository. Series remain isolated, and unregistered, external, ambiguous, or
distinct-repository reads do not become evidence. Attestation establishes provenance, not
correctness: every Code Memory Contract still requires the observed evidence and the existing
verification rules at admission and injection.
