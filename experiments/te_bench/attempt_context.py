"""One attempt of a benchmark task, as the harness attests it to Code Memory.

A Web-Bench workspace is a materialization of ONE attempt in a cumulative project series: a
plain directory (`ws-attempt<N>`) that the evaluator's file map is written into, with no Git
metadata at all (`te_harness.webbench`). Two attempts of one task are therefore two physical
roots, and the same relative path in each is a different file -- the case the shared
primitives already know how to keep apart once something tells them which root a read came
from (`tokeneconomizer.code_memory.provenance.Scope`).

Nothing about that can be derived from the directory's name, from a remote, or from the
working directory a hook reports: the driver that materializes the attempt is the only
authority, and the ADR says so (`docs/adr/0005-attested-benchmark-workspaces.md`). So it
attests, through `AttemptContext`: the series the attempt belongs to, the task it executed,
its own id, the real path of the tree its reads happened in, its own native transcript, and
-- on the host whose partial reads need one -- the store its read-time captures go to.

`AttemptContext` holds the attempts of ONE task, in the order they ran, and answers the two
questions the Code Memory stage asks:

  * which attempt a hook call belongs to -- the ACTIVE one, cross-checked against the path
    the call itself reports, which is never enough on its own (`bound_to`);
  * which attested root a read belongs to, by real path and most specific first
    (`root_of`), so an observation is proved against the tree it was read in.

What is deliberately absent: a repository identity, a remote, a proof, a Git repository. The
attestation says which tree an observation came from; every Code Memory contract is still
verified by the existing rules at admission and at delivery
(`tokeneconomizer.code_memory.proof`).
"""
import os
from pathlib import Path

from tokeneconomizer.code_memory.provenance import Scope


class Attempt:
    """One executed attempt: what it ran in, what it logged, and where its captures went."""

    def __init__(self, index, attempt_id, root, transcript, captures=None, container_root=None):
        self.index = index
        self.id = attempt_id
        self.root = os.path.realpath(root)
        self.transcript = transcript
        self.captures = captures
        #: The path the AGENT saw this tree at, when it ran somewhere other than `root`: a task
        #: container mounts the attested tree at a fixed path, and the CLI's own session
        #: metadata records that one, not the host's. Declared by the runner -- never read back
        #: from the agent's metadata -- so a recording can be proven to belong to this attempt
        #: without rewriting the provenance the agent wrote. See ADR-0008.
        self.container_root = os.path.realpath(container_root) if container_root else None

    def usable(self):
        """Whether the tree this attempt ran in is still there to be verified against.

        A fold that has no tree left cannot verify one proof, and it must not fall back to an
        earlier attempt's: the task is then reported as unlearned rather than learned askew.
        """
        return bool(self.root) and os.path.isdir(self.root)

    def row(self):
        """This attempt as the row carries it: identity and provenance, no content."""
        transcript = Path(self.transcript).resolve() if self.transcript else None
        run_dir = Path(self.root).parent
        if transcript is not None and transcript.is_relative_to(run_dir):
            transcript_ref = transcript.relative_to(run_dir).as_posix()
        else:
            transcript_ref = transcript.name if transcript is not None else ""
        return {"id": self.id, "index": self.index, "root": self.root,
                "transcript": transcript_ref,
                "captures": bool(self.captures),
                **({"container_root": self.container_root} if self.container_root else {})}


class AttemptContext:
    """The attempts of one task, in the order the harness started them."""

    def __init__(self, series, task=None):
        self.series = series
        self.task = task
        self.attempts = []

    # ---- what the harness attests ----------------------------------------------------------
    def attest(self, *, attempt_id, index, root, transcript, captures=None, container_root=None):
        """Record one attempt BEFORE it runs. Returns the `Attempt` it became."""
        attempt = Attempt(index, attempt_id, root, transcript, captures,
                          container_root=container_root)
        self.attempts.append(attempt)
        return attempt

    # ---- what the Code Memory stage asks -----------------------------------------------------
    @property
    def attested(self):
        """Whether this task's series attests its attempts at all (`False` for a runner that
        cannot -- the offline stub, which proves the channel and nothing else)."""
        return bool(self.attempts)

    @property
    def active(self):
        """The attempt a hook call belongs to: the last one the harness started."""
        return self.attempts[-1] if self.attempts else None

    def bound_to(self, reported=None):
        """The attempt a hook call belongs to, and whether the call's own path agrees.

        Returns `(attempt, reason)`: `reason` is `None` when the binding holds -- no active
        attempt yet is a wiring error, not an absence of applicable Code Memory -- else a
        diagnostic naming what was reported. `reported` is the `cwd` a call carries, when it
        carries one: a call made in another attempt's tree, or outside every attested one, is
        an event of another attempt and invalidates the measurement. A host whose payload
        reports no path at all (Pi's relay) binds by attestation alone, which is the point.
        """
        attempt = self.active
        if attempt is None:
            return None, "no attempt was attested for this task"
        if isinstance(reported, str) and reported.strip():
            if not Scope(attempt.root).origin(reported):
                return None, (f"the call reports {os.path.realpath(reported)} "
                              f"but attempt {attempt.index} runs in {attempt.root}")
        return attempt, None

    def root_of(self, target):
        """Which attested attempt `target` really sits in, or None when it sits in none."""
        if not isinstance(target, str) or not target:
            return None
        for attempt in reversed(self.attempts):
            if Scope(attempt.root).origin(target):
                return attempt
        return None

    def row(self):
        """The task's attestation as the row keeps it: what ran, and where."""
        return {"attested": self.attested, "series": self.series, "task": self.task,
                "executed": len(self.attempts),
                "attempts": [attempt.row() for attempt in self.attempts]}
