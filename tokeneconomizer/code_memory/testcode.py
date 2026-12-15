"""Which files are test code: the rule that keeps tests out of Code Memory (#220).

The maintainer decided on 15/12/2026 that the tests are filtered, with no option and no exception:
test code must not become the subject of a Code Memory. Nothing here decides what happens to a
filtered file -- the fold drops the observation before it is retained, and selection drops the
stored entry before it can be offered (see `digest.session_unit` and `stage.CodeMemory`) -- so this
module is one predicate and the reasons behind it, and it imports nothing.

WHY A PATH IS ENOUGH. A symbol never leaves its file anywhere in this pipeline: a read names the
file it returned, a unit keeps that path, a declaration's identity is purely textual inside it, and
a stored proof a symbol stands on carries the `path` its contract requires. Filtering the file
therefore takes every declaration inside it with it, and there is no "test symbol in a production
file" and no "production symbol in a test file" to tell apart. A test-support module such as
`django/test/client.py` is test code by this rule, and refusing it is the decision, not an
oversight.

WHY COMPONENTS AND NOT A SUBSTRING. `"test" in name` would classify `attestation.py`, `latest.py`,
`contest/` and `testament.py` as test code -- and this module's own name with them. Directories are
compared as whole components instead, and basenames against explicit prefixes, suffixes and names.

WHAT THE RULE CATCHES. A directory component, case-folded and after normalising `\\` to `/`:
`test`, `tests`, `testing`, `spec`, `specs`, `__tests__`. That covers this repository (`tests/`,
`experiments/tests/`, `experiments/docker/tests/`), Django (`tests/`), Jest and Vitest
(`__tests__/`) and RSpec. A basename `test_*`; a basename whose stem ends `_test` or `_tests` in
any extension (`store_test.py`, `main_test.go`, `store_tests.py`); a basename containing `.test.`
or `.spec.` (`store.test.js`, `store.spec.ts`); and the bare names `tests.py`, `test.py` and
`conftest.py`. Language is never consulted, because a `.md`, `.json` or `.html` read costs the
digest characters just as a `.py` one does.

WHAT IT DOES NOT CATCH, deliberately: a test-support package that is not named after testing
(`testing_utils/`, `support/`), and a single file named `StoreTests.swift` outside such a
directory. `fixtures/` is absent on purpose: `experiments/tests/fixtures/*.json` are data, and many
projects ship a production `fixtures` package. Growing this list needs a reason in hand, not a
guess.
"""

# Directory components that hold test code, whole and case-folded.
TEST_DIRECTORIES = frozenset({"test", "tests", "testing", "spec", "specs", "__tests__"})

# Basenames that are test code whatever directory they stand in.
TEST_NAMES = frozenset({"tests.py", "test.py", "conftest.py"})

# A stem ending one of these is a test module, in any extension.
TEST_STEMS = ("_test", "_tests")

# Markers a test framework puts in the basename itself, before the extension.
TEST_INFIXES = (".test.", ".spec.")


def is_test_path(rel):
    """Whether this workspace-relative path is test code.

    Reads a path and nothing else, so it answers the same for a live read, for a unit a fold
    retained and for a proof a stock saved. Never raises: a stored stock is a file a hand may
    edit, and a path no rule recognises is not test code.
    """
    if not isinstance(rel, str) or not rel:
        return False
    *directories, name = rel.lower().replace("\\", "/").split("/")
    if not name:
        return bool(TEST_DIRECTORIES.intersection(directories))
    stem = name.rsplit(".", 1)[0]
    return bool(TEST_DIRECTORIES.intersection(directories)
                or name in TEST_NAMES
                or name.startswith("test_")
                or stem.endswith(TEST_STEMS)
                or any(marker in name for marker in TEST_INFIXES))
