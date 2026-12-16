"""The benchmark's path categories are the product's, and they answer what they always did.

#220 made the test-code rule a precondition of the digest, so the rule moved into
`tokeneconomizer.code_memory.testcode` and `te_bench.code_memory_paths` delegates to it. Two things
follow, and both are pinned here: the benchmark's counters still classify every path exactly as they
did before the move, and `"unknown"` still means the row carried no symbol to classify with -- never
"production".
"""
import pytest

from te_bench.code_memory_paths import category
from tokeneconomizer.code_memory.testcode import is_test_path

PATHS = ["tests/test_store.py", "experiments/tests/fixtures/a.json", "django/test/client.py",
         "src/test_store.py", "conftest.py", "web/store.test.js", "src/store.py",
         "tokeneconomizer/code_memory/testcode.py", "attestation.py", "fixtures/data.json",
         "docs/ARCHITECTURE.md"]


@pytest.mark.parametrize("path", PATHS)
def test_the_benchmark_category_is_the_product_rule(path):
    """One rule, one name. A path is test code for the benchmark exactly when the product drops it,
    so a #130 figure and a fold's exclusion can never disagree about the same file."""
    assert category(path, 1) == ("test" if is_test_path(path) else "production")


@pytest.mark.parametrize("path", ["tests/test_store.py", "src/store.py"])
def test_a_row_without_a_symbol_is_unknown_as_it_always_was(path):
    """`0` is what `_distribution` passes for a unit whose window crossed no declaration, and the
    counters have always called that `"unknown"`: it is a third answer, not a failure to classify,
    and the move must not turn it into `"production"`."""
    assert category(path, 0) == "unknown"
    assert category("", 1) == "unknown"
