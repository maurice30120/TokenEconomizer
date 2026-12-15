"""The harness reads the spelling the harness writes (spec #189, #220).

A results tree recorded before the rename is a historical record, not a surface this harness
still speaks: no reader normalises `knowledge_config`, `knowledge_attempts`, the stream's
`knowledge` block or a `knowledge_state/` stock into the current names any more. A tree spelled
that way therefore reads as a tree without those fields -- the quiet null every old spelling now
gets -- and the tree's own files are neither converted nor touched.

The December 6 campaign and the archived runs keep their own spelling on disk; `docs/benchmark/**`
still quotes it, as the historical evidence it is.
"""
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


def _aggregate():
    scripts = str(HERE.parent / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import aggregate                                            # noqa: F401
    return aggregate


def _scope():
    """The pre-rename spelling, as a tree recorded before the rename carries it: data here,
    named by no reader in this tree."""
    return ("knowledge_config", "knowledge_attempts", "knowledge_channel_installed",
            "knowledge_after_tool_calls", "knowledge_injected_chars", "knowledge_workspace",
            "knowledge_observed_transcript", "knowledge", "knowledge_state")


def test_a_stream_line_spelled_before_the_rename_carries_no_code_memory(tmp_path):
    """`stream_snapshots` reads the `code_memory` block of a stream line: a line that spells it
    the old way contributes no proposer total, instead of being normalised into one."""
    aggregate = _aggregate()
    cell = tmp_path / "cell"
    stream = cell / "_streams" / "calculator__standalone__stream.jsonl"
    stream.parent.mkdir(parents=True)
    stream.write_text("".join(json.dumps({"instance": f"task-{i}", "knowledge": {
        "proposer_tokens": running}}) + "\n"
        for i, running in enumerate((10.0, 25.5, 40.25))), encoding="utf-8")
    before = stream.read_bytes()

    snapshots = aggregate.stream_snapshots(str(cell))
    assert snapshots["files"] == 1
    assert snapshots["proposer_tokens"] is None, "a pre-rename block was read as Code Memory"
    assert stream.read_bytes() == before


def test_the_harness_keeps_no_module_that_names_the_former_spellings():
    """There is no `te_bench.former`: the spellings above are named by no reader, in one module
    or anywhere else."""
    import te_bench

    assert not hasattr(te_bench, "former")


def test_no_reader_in_this_tree_normalises_the_former_spellings():
    """The acceptance evidence: no harness module names an old spelling beside the current one.

    A module that names both is a module that can map one onto the other -- the normalisation
    this ticket removes. A diagnostic of one frozen historical run names the old spelling alone,
    with no fallback and no current twin, and is a quotation rather than a compatibility surface.
    """
    harness = list((HERE.parent / "te_bench").rglob("*.py"))
    harness += list((HERE.parent / "scripts").rglob("*.py"))
    harness += list((HERE.parent / "te_harness").rglob("*.py"))
    assert harness
    offenders = {}
    for path in harness:
        text = path.read_text(encoding="utf-8")
        old = [name for name in _scope()[1:] if f'"{name}"' in text]
        if old and '"code_memory' in text:
            offenders[str(path.relative_to(HERE.parent))] = old
    assert not offenders, offenders
