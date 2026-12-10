"""Is the official SWE-bench grading metadata coherent with its own test patch?

`swebench==3.0.0` decides `resolved` by iterating the two scored lists
(`harness/grading.py::get_eval_tests_report`): a test the lists do not name is parsed out
of the log and thrown away. So the grader is conservative *inside* the lists (`test_failed`
returns True for a scored test the log never mentions) and blind *outside* them.

On `django__django-7530` that blindness is load-bearing. The row's `FAIL_TO_PASS` names
`test_squashmigrations_initial_attribute`, which passes on the unmodified tree; the test its
`test_patch` actually modifies, `test_makemigrations_consistency_checks_respect_routers`,
is in neither scored list and errors without the fix. Both the negative and the positive
control report `resolved: true`, so the published gate cannot say *why* it failed.

This module answers that question from the metadata and, when they are supplied, the
observed statuses. It never edits a list, never derives a corrected `FAIL_TO_PASS`, and
never guesses: an invariant it cannot evaluate is reported as not assessed, because an
absence of data is not a proof of coherence.

Offline by construction -- standard library only, no `swebench` import, no Docker, no
network, no product code. `experiments/` is excluded from the distributed package.

"""
from __future__ import annotations

import json
import os
import re

__all__ = [
    "TestId",
    "describe",
    "parse_test_id",
    "same_test",
    "scored_tests",
    "tests_touched_by_test_patch",
]

# The three verdicts a row can reach. `INSUFFICIENT_EVIDENCE` is not a soft `COHERENT`:
# #151's rule is that an absence of data is never reported as zero violations.
COHERENT = "coherent"
METADATA_INCONSISTENT = "metadata_inconsistent"
INSUFFICIENT_EVIDENCE = "insufficient_evidence"

# --------------------------------------------------------------------------------------
# the two official id forms, normalised to one comparable key
# --------------------------------------------------------------------------------------
# `FAIL_TO_PASS`/`PASS_TO_PASS` carry whichever id form the repository's own test runner
# prints: unittest's `name (dotted.module.Class)` for django, a pytest node id
# `path/to/test_x.py::test_name` (optionally `::Class::` and `[param]`) for the pytest
# datasets. A bare `test_name` also occurs. All three must meet.
_UNITTEST_ID = re.compile(r"^(?P<name>[^\s()]+) \((?P<dotted>[^()]+)\)$")
_BARE_ID = re.compile(r"^[A-Za-z_]\w*$")
_PARAM = re.compile(r"^(?P<name>.+?)(?P<param>\[[^\]]*\])$")


class TestId:
    """One test, reduced to what both id forms can agree on.

    `module` is a path: `('migrations', 'test_commands')` for the unittest form,
    `('tests', 'migrations', 'test_commands')` for a node id. The two are compared as
    path suffixes, because the unittest form does not say where the repository roots its
    test tree. `owner` is the enclosing class, when the form proves it; `param` is the
    `[..]` suffix of a parametrised case, kept because `test_x[a]` and `test_x[b]` are
    two ids the grader looks up separately.
    """

    __slots__ = ("module", "owner", "name", "param", "form")

    def __init__(self, module=(), owner="", name="", param="", form=""):
        self.module = tuple(module)
        self.owner = owner
        self.name = name
        self.param = param
        self.form = form

    def _key(self):
        return (self.module, self.owner, self.name, self.param, self.form)

    def __eq__(self, other):
        return isinstance(other, TestId) and self._key() == other._key()

    def __hash__(self):
        return hash(self._key())

    def __repr__(self):
        return f"TestId({describe(self)!r})"


def parse_test_id(raw):
    """Normalise one scored-list entry, or return None when it is not a test id.

    None is a real answer: `django__django-10097` lists sentences such as `Named URLs
    should be reversible`, and a row like that must be reported as unmatchable rather
    than silently compared as if it were a name.
    """
    text = (raw or "").strip()
    if not text:
        return None
    found = _UNITTEST_ID.match(text)
    if found:
        parts = [p for p in found.group("dotted").split(".") if p]
        owner = ""
        # Django's test classes are CamelCase and its modules are not, which is the only
        # signal the id carries about where the module stops and the class starts.
        if len(parts) >= 2 and parts[-1][:1].isupper():
            owner, parts = parts[-1], parts[:-1]
        name, param = _split_param(found.group("name"))
        return TestId(parts, owner, name, param, "unittest")
    if "::" in text:
        path, _, rest = text.partition("::")
        parts = [p for p in rest.split("::") if p]
        if not parts:
            return None
        module = [p for p in path.split("/") if p]
        if module and module[-1].endswith(".py"):
            module[-1] = module[-1][:-3]
        owner = parts[-2] if len(parts) >= 2 and parts[-2][:1].isupper() else ""
        name, param = _split_param(parts[-1])
        return TestId(module, owner, name, param, "node")
    if _BARE_ID.match(text):
        name, param = _split_param(text)
        return TestId((), "", name, param, "bare")
    return None


def _split_param(name):
    found = _PARAM.match(name)
    if found:
        return found.group("name"), found.group("param")
    return name, ""


def describe(test_id):
    """A readable one-line key, stable enough to publish in a report."""
    path = "/".join(test_id.module)
    owner = f"::{test_id.owner}" if test_id.owner else ""
    return f"{path}{owner}::{test_id.name}{test_id.param}"


def _suffix(short, long):
    return len(short) <= len(long) and tuple(long[len(long) - len(short):]) == tuple(short)


def _module_agrees(left, right):
    if not left or not right:
        return True
    return _suffix(left, right) or _suffix(right, left)


def same_test(left, right):
    """Is this the same test, spelled in either official form?

    Tolerant where a form cannot speak: a bare id has no module and no class, and a test
    patch hunk does not prove the enclosing class, so an unknown side never disagrees.
    Strict where it can: the name must match exactly, the module paths must be suffixes of
    one another, and two parametrised cases must carry the same parameters. Being tolerant
    here only ever *loses* a violation, which is the direction a gate may be wrong in.
    """
    if left is None or right is None:
        return False
    if left.name != right.name:
        return False
    if not _module_agrees(left.module, right.module):
        return False
    if left.owner and right.owner and left.owner != right.owner:
        return False
    if left.param and right.param and left.param != right.param:
        return False
    return True


# --------------------------------------------------------------------------------------
# which tests a test_patch touches
# --------------------------------------------------------------------------------------
# Attribution runs over the POST-IMAGE (context + added lines) and carries its state from
# one hunk of a file to the next, because the archive's own case needs both:
#
#   * the added decorator belongs to the `def` that FOLLOWS it, even though that `def` is
#     only hunk context -- the test is modified, never redefined;
#   * the body hunk that follows has no `def` in it at all, so its enclosing test is only
#     known from the previous hunk.
#
# The `@@ ... @@` hint cannot be trusted for either: git names the nearest *preceding*
# function-shaped line, which on this shape is the previous test for the first hunk and a
# nested helper for the second. It is used only as a seed, when nothing else is known.
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+\d+(?:,\d+)? @@(?P<context>.*)$")
_DEF = re.compile(r"^(?P<indent>\s*)def (?P<name>\w+)\s*\(")
_CLASS = re.compile(r"^(?P<indent>\s*)class (?P<name>\w+)\s*[:(]")
_DECORATOR = re.compile(r"^\s*@")
_TEST_NAME = re.compile(r"^test")

# How the enclosing test was established, weakest last. A `defined` test is one the patch
# adds; `decorated` and `body` are tests it modifies in place. The distinction is what the
# module's gate/signal split rests on (see `_unscored_is_gate`).
DEFINED = "defined"
DECORATED = "decorated"
BODY = "body"


def tests_touched_by_test_patch(patch):
    """The tests whose definition or body `patch` changes, as {TestId: basis}.

    Only functions a test runner would collect are reported; helpers, fixtures and nested
    classes touched by the same patch are dropped, because they are not scored tests and
    naming them would be a violation the metadata never committed.
    """
    return _walk(patch)[0]


def _walk(patch):
    tests = {}
    helpers = set()
    module = ()
    test, indent = None, None
    lines = (patch or "").splitlines()
    for position, line in enumerate(lines):
        if line.startswith("+++ b/"):
            module = _module_of(line[6:])
            test, indent = None, None
            continue
        hint = _HUNK.match(line)
        if hint:
            if test is None:
                named = _DEF.search(hint.group("context").strip())
                if named and _TEST_NAME.match(named.group("name")):
                    # Seed only, and the hint carries no indentation: any `def` seen later
                    # in the post-image wins, and a body line only counts if it is
                    # indented at all (a module-level `+import` is in no test's body).
                    test, indent = named.group("name"), None
            continue
        if not module or line[:1] not in (" ", "+", "-"):
            continue
        tag, body = line[0], line[1:]
        if tag in (" ", "+"):
            klass, defined = _CLASS.match(body), _DEF.match(body)
            if klass and not (test is not None and indent is not None
                              and len(klass.group("indent")) > indent):
                # A module-level class owns its tests; a nested class inside a test body
                # (sympy's `class Foo(object):`) does not end that test.
                test, indent = (test, indent) if klass.group("indent") else (None, None)
            elif defined:
                found = len(defined.group("indent"))
                if not (test is not None and indent is not None and found > indent):
                    test, indent = defined.group("name"), found
                    if tag == "+" and _TEST_NAME.match(test):
                        tests.setdefault(_patch_id(module, test), DEFINED)
        if tag == " ":
            continue
        target = basis = None
        if tag == "+" and _DEF.match(body):
            continue                                  # the definition is already recorded
        if _DECORATOR.match(body):
            target = _next_def(lines, position, len(body) - len(body.lstrip()))
            basis = DECORATED
        elif test is not None:
            floor = 1 if indent is None else indent + 1
            if len(body) - len(body.lstrip()) >= floor:
                target, basis = test, BODY
        if target is None:
            continue
        if _TEST_NAME.match(target):
            tests.setdefault(_patch_id(module, target), basis)
        else:
            helpers.add(target)
    return tests, helpers


def _next_def(lines, position, indentation):
    """The `def` an added line at `indentation` introduces, if the post-image shows one."""
    for line in lines[position + 1:]:
        if line[:1] not in (" ", "+"):
            continue
        body = line[1:]
        if _DECORATOR.match(body) or not body.strip():
            continue
        defined = _DEF.match(body)
        return defined.group("name") if defined and len(defined.group("indent")) == indentation else None
    return None


def _module_of(path):
    parts = [part for part in path.split("/") if part]
    if parts and parts[-1].endswith(".py"):
        parts[-1] = parts[-1][:-3]
    return tuple(parts)


def _patch_id(module, name):
    """A test named by the patch. Its enclosing class is not knowable from a hunk."""
    return TestId(module, "", name, "", "patch")


def scored_tests(row):
    """The two scored lists, in the pinned exports' JSON-string form or as lists."""
    return _list_field(row, "FAIL_TO_PASS"), _list_field(row, "PASS_TO_PASS")


def _list_field(row, key):
    value = row.get(key)
    if value is None:
        return []
    if isinstance(value, str):
        value = json.loads(value)
    return [str(item) for item in value]
