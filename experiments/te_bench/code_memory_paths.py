"""Path categories shared by Code Memory benchmark diagnostics.

The rule belongs to the product. #220 made it a precondition of the digest -- no Code Memory may be
proposed, admitted or injected on test code -- so it lives in
`tokeneconomizer.code_memory.testcode`, and this module is a delegate: the benchmark's
`test_symbols` / `test_fraction` counters and the product's exclusion cannot drift apart, and there
is one place to correct if the rule is ever wrong. The direction is the allowed one -- `experiments/`
imports `tokeneconomizer`, never the reverse (`tests/test_plugin_package.py`).
"""
from tokeneconomizer.code_memory.testcode import is_test_path


def category(path, symbol):
    """Which side of a Code Memory one observation stands on: `"test"`, `"production"`, or
    `"unknown"` when the row names no path or crossed no symbol, which is what the counters have
    always answered and is not the same claim as "production"."""
    if not path or not symbol:
        return "unknown"
    return "test" if is_test_path(path) else "production"
