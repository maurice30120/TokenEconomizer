"""pytest setup for the reproduction suite (experiments/tests).

`experiments/` holds te_harness/, te_bench/, scripts/ and workloads/, so a test's "repo
root" (`_REPO` in the test files) is experiments/.
The shared core, `tokeneconomizer`, lives one level up at the repository root, and so do
the shared transcript writers (`fixtures`), with the plugin's own tests in tests/.
"""
import os
import sys

import pytest

_TESTS = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(_TESTS)
for p in (os.path.dirname(_REPO), os.path.join(os.path.dirname(_REPO), "tests"), _REPO, _TESTS):
    if p not in sys.path:
        sys.path.insert(0, p)

import vibe_cells                                        # noqa: E402


@pytest.fixture()
def tree(tmp_path):
    """The synthetic five-line replay cell, built once per test.

    It lives here rather than in a test module because two of them read it: the manifest
    writer's tests assert what the document says about it, and the replay's tests fold it.
    A fixture imported from a sibling test module is a test that cannot be run alone.
    """
    return vibe_cells.december_cell(tmp_path / "replay")


@pytest.fixture()
def diagnostic(tmp_path):
    """The synthetic stopped-stream cell: two unreached rows, no attempt attestation."""
    return vibe_cells.diagnostic_cell(tmp_path / "full")


@pytest.fixture()
def former_tree(tmp_path):
    """The same five-line replay, spelled the way a tree recorded before the rename is.

    Only the spelling differs from `tree`: the rows, the stream and the stock hold the same
    figures under the former names (`knowledge_config`, `knowledge_attempts`, `knowledge`),
    which is what a reader of a historic results tree still receives (spec #189).
    """
    return vibe_cells.respell_formerly(vibe_cells.december_cell(tmp_path / "former"))
