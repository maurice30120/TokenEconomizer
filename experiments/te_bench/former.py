"""Spec #189: the row keys a results tree recorded BEFORE the rename still carries.

The rename changed what the harness WRITES; it did not rewrite the trees already recorded -- the
December 6 campaign, and every results tree the published qualification archives address. Those
carry `knowledge_config`, `knowledge_attempts`, `knowledge_channel_installed`, the stream's
`knowledge` block with its ledger, and a `knowledge_state/` stock. A reader that knows only the
current spelling answers `code_memory_config: null`, a delivery counter of `0` and an EMPTY
ledger -- a silent absence, which reads as "this arm delivered nothing" instead of "this tree
spells it the old way". The suite cannot catch that, because the committed manifests are already
in the current spelling.

So each renamed key is read under its CURRENT name, or under its former one while the current one
is absent from the document. A document that carries both is read as the current spelling says:
an explicit null is a measurement, not a gap to fill in from the old name.

Read only. Nothing here writes a former key back, converts a tree, migrates it in place or deletes
it: the next run of a live harness writes the current keys, and a recorded tree stays exactly as
it was recorded. Named once, so two readers cannot invent two spellings of the same history.
"""
import os

# Row and stream-line keys, current -> the spelling a pre-rename tree has (spec #189).
FORMER_KEYS = {
    # The block a row or a stream line carries the mechanism's counters and its ledger under.
    "code_memory": "knowledge",                                    # deprecated alias, read only
    "code_memory_config": "knowledge_config",                      # deprecated alias, read only
    "code_memory_after_tool_calls": "knowledge_after_tool_calls",  # deprecated alias, read only
    "code_memory_injected_chars": "knowledge_injected_chars",      # deprecated alias, read only
    "code_memory_channel_installed": "knowledge_channel_installed",  # deprecated alias, read only
    "code_memory_attempts": "knowledge_attempts",                  # deprecated alias, read only
    "code_memory_observed_transcript": "knowledge_observed_transcript",  # deprecated alias, read only
    "code_memory_workspace": "knowledge_workspace",                # deprecated alias, read only
}
# The directories a cell files its stock and its captures under, same rule: a cell written before
# the rename has them under the former name, and a reader that only looks for the current one
# reports no stock rather than an unreadable one.
FORMER_DIRS = {
    "code_memory_state": "knowledge_state",        # deprecated alias, read only
    "code_memory_captures": "knowledge_captures",  # deprecated alias, read only
}


def field(document, name, default=None):
    """`document[name]`, or the former spelling of it while that name is absent.

    A key that is PRESENT wins, whatever it holds: a row that says `code_memory_config: null`
    measured that, and the old spelling beside it is the leftover of a writer that documented
    both. Nothing is coerced -- this returns exactly what the tree carries.
    """
    if not isinstance(document, dict):
        return default
    if name in document:
        return document[name]
    former = FORMER_KEYS.get(name)
    if former is not None and former in document:
        return document[former]
    return default


def block(document):
    """The `code_memory` block of a row or a stream line, or `{}` when it carries none.

    The block's own keys were not renamed -- `ledger`, `proposer_tokens`, `cards_injected`,
    `after_tool_calls` and `series` are what both spellings call them -- so this is the one
    accessor a reader of the counters needs.
    """
    return field(document, "code_memory") or {}


def read_dir(directory, name):
    """The `<directory>/<name>` a read opens: the current one, else its former spelling.

    Pure, as `os.path.join` is: a reader that finds neither creates nothing.
    """
    current = os.path.join(str(directory), name)
    former = FORMER_DIRS.get(name)
    if former is None or os.path.isdir(current):
        return current
    former_path = os.path.join(str(directory), former)
    return former_path if os.path.isdir(former_path) else current
