"""What one fold cost the digest, measured from OUTSIDE the product (#174, with #188).

#121 and #152 say the same thing from two sides: a benchmark's needs change neither the product
nor the cadence, the digest or the contract. So the two figures the benchmark's task row states
about a fold live HERE, not in `tokeneconomizer/`:

* the **retention report** `digest.session_unit` already publishes for a caller that measures a
  fold (`measures`): how many reads the session made, how many units they became, how many of
  those the budget kept, the refs it evicted and the characters it charged. It was #188's
  measurement argument and it is unchanged: the product keeps it because it always had it;
* the **declarations those reads stated**, counted over EVERY read, so a symbol the budget threw
  away is still named on the row that reports it. This is the half #174 needs and the product
  does not state: `digest.session_unit` reports retention and never symbols, and
  `distiller.absorb` takes no `measures` argument at all.

**Why a second pass, and what it costs.** The digest keeps a *prefix* of a session's units, so
the units a budget evicted are not in the session it returns; re-deriving them from a private
helper would be a second copy of `_consolidate` in an experiment, which is how a report starts
measuring something the product does not. So the harness measures the same session again through
the two functions the product already exports for exactly this -- `session_unit`'s `measures`
argument, and `observation.reads` -- and derives the names from the reads those two agree on.
That spends one extra fold and nothing else: no model call, no clock, no network.

**What a name is.** One name per declaration a read stated, read from the record's own `symbols`
map -- the declarations the read's windows crossed, each carrying the proof of its own tokens.
The observed-version identity a read keeps beside them (`record["proof"]`, the path and hash of
the bytes it returned) is not a contract and carries no `kind` discriminant and no declaration
name (#247), so it contributes none here -- the granularity ADR 0004 fixes.

**The one difference from counting over units, and why it is the honest one.** The digest merges
the reads of one file version, and a complete read SUBSUMES a partial read of the same version:
the unit keeps the whole file and drops the partial's symbols map. Counting over reads therefore
also names a declaration a partial read stated when a complete read of the same version absorbed
it. It is not an invention -- that read showed that declaration, of that version, in this
session -- and the row is asked for the declarations a session's reads stated, which is what the
budget refused to keep. A name the digest still shows is never removed by this rule.
"""
from tokeneconomizer.code_memory import digest
from tokeneconomizer.code_memory.observation import reads, records

__all__ = ["declared", "fold_measures"]


def declared(transcript, root, iid="", host="claude", captures=None, scope=None):
    """The declarations one session's reads stated, as a sorted list of names.

    `transcript` is what the agent logged, `root` the checkout the session ran in, `captures`
    that session's capture directory and `scope` the roots its reads may come from -- the same
    four arguments the fold itself is given, read the same way (`observation.reads`).
    """
    events = records(transcript, host)
    # An empty `recovery` dict, so the additive lane runs exactly as it does inside the fold: a
    # caller that surfaces diagnostics passes one, and a lane that recorded nothing here must not
    # answer differently from the lane the digest read.
    found = reads(events, root, host=host, captures=captures, scope=scope, recovery={})
    names = set()
    for _position, read in found:
        record = read.get("record") or {}
        names.update(name for name in (record.get("symbols") or {}) if isinstance(name, str))
        # `record["proof"]` is the observed-version identity -- the path and hash of the bytes
        # the read returned -- never a contract proof: it carries no `kind` discriminant and no
        # `symbol` (#247), so the retired discriminant branch that read it was dead and is
        # removed. The declaration names come from the record's `symbols` map above; the
        # observed-version identity itself is untouched.
    return sorted(names)


def fold_measures(transcript, root, iid="", host="claude", captures=None, scope=None,
                  ordered=None):
    """`{reads, units, retained, evicted, charged, symbols}` for one finished session.

    The first five are the product's own retention report (`digest.session_unit`'s `measures`),
    keyed exactly as the product keys them; `symbols` is `declared()`'s list. A session the fold
    has no unit for -- one that logged no real user message -- measures nothing, and this says so
    with `{}` rather than with five zeros beside an empty list: there was no fold.
    """
    measured = {}
    session = digest.session_unit
    if ordered is not None:
        from .code_memory_artifacts import measure_session
        session = measure_session(ordered)
    session(transcript, root, iid, host=host, captures=captures, scope=scope, measures=measured)
    if not measured:
        return {}
    measured["symbols"] = declared(transcript, root, iid, host=host, captures=captures,
                                   scope=scope)
    return measured
