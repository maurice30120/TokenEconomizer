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

Calibrated over the 277 frozen TE tasks against the two pinned exports, 2026-12-10:

    coherent                         251
    metadata_inconsistent             16   (every one: unscored_test_patch_test)
    insufficient_evidence             10   (no test attributable from the test patch)
    unscored_test_patch_test         gate 16 / signal 11 / union 27 (9.7%)
    fail_to_pass_also_passes_to_pass   0   (28 if parameter suffixes are stripped)
    empty_fail_to_pass                 0
    fail_to_pass_passes_at_base        not assessed 277/277: the workload has no logs.
                                       Assessed for django__django-7530 from the archived
                                       control's statuses, where it is a violation.

The measured parse traps are why this module normalises ids and params rather than
splitting on `' ('`: that split alone flags 189 of the 277 rows (68%), of which 162 do not
survive the comparison above.

Those two exports are *attested* before a row of them is used: their canonical-rows digest
is pinned in `pinned_exports` (the one home of both digests), and a present file whose
digest differs raises `PinnedExportRefused` naming the file, the expected digest with its
dataset revision and the observed one -- none of its rows are read, and the audit renders
no verdict. An ABSENT export is not that: it is reported as absent and the tasks that
needed it come out `insufficient_evidence`, so a clone without the archives still runs the
suite and never reads as a coherent workload.
"""
from __future__ import annotations

import json
import os
import re

from .pinned_exports import PINNED_EXPORTS, canonical_sha256

__all__ = [
    "ABSENT",
    "ATTESTED",
    "COHERENT",
    "EMPTY_FAIL_TO_PASS",
    "EXPORT_NAMES",
    "FAIL_TO_PASS_ALSO_PASSES_TO_PASS",
    "FAIL_TO_PASS_PASSES_AT_BASE",
    "INSUFFICIENT_EVIDENCE",
    "METADATA_INCONSISTENT",
    "NO_ROW",
    "PARTIAL",
    "PinnedExportRefused",
    "SCORED_LISTS",
    "TestId",
    "UNSCORED_TEST_PATCH_TEST",
    "attest_exports",
    "audit_row",
    "audit_workload",
    "default_inputs_dir",
    "describe",
    "load_exports",
    "read_exports",
    "parse_test_id",
    "same_test",
    "same_scored_test",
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
    one another, and two tests that both carry parameters must carry the same ones. Being
    tolerant here only ever *loses* a violation, which is the direction a gate may be
    wrong in.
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
    return _walk(patch)


def _walk(patch, descriptions=None):
    tests = {}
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
                    # Django's unittest output can use shortDescription() as the
                    # scoring key. Only accept a literal on the very next visible
                    # post-image line, never a guess from surrounding prose.
                    if descriptions is not None and _TEST_NAME.match(test):
                        following = next((s for s in lines[position + 1:]
                                          if not s.startswith("-")), "")
                        if following[:1] in (" ", "+"):
                            literal = following[1:]
                            match = re.fullmatch(r'\s*"""([^"\n]+)"""\s*', literal)
                            if match and len(literal) - len(literal.lstrip()) > found:
                                descriptions[_patch_id(module, test)] = match[1].strip()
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
    return tests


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


# --------------------------------------------------------------------------------------
# the invariants, and how much weight each carries
# --------------------------------------------------------------------------------------
# Each name is a statement the official metadata makes about itself. A GATE violation
# makes the row ungradeable as published; a SIGNAL is recorded and does not. The split is
# measured, not aesthetic -- see `docs/benchmark/te-workload-136/README.md#calibration`.
EMPTY_FAIL_TO_PASS = "empty_fail_to_pass"
FAIL_TO_PASS_ALSO_PASSES_TO_PASS = "fail_to_pass_also_passes_to_pass"
UNSCORED_TEST_PATCH_TEST = "unscored_test_patch_test"
FAIL_TO_PASS_PASSES_AT_BASE = "fail_to_pass_passes_at_base"

# Not invariants: the two ways the audit can lack the evidence an invariant needs.
SCORED_LISTS = "scored_lists"
NO_ROW = "no_row"

# `fail_to_pass_passes_at_base` is the only invariant that needs a run. Without one it is
# not assessed -- and because no row in the frozen workload has one, treating that as a
# reason to withhold the verdict would leave all 277 rows undecided, which says nothing.
# It stays a gate whenever it *can* be evaluated.
_SUPPLEMENTARY = (FAIL_TO_PASS_PASSES_AT_BASE,)


def _unscored_is_gate(unscored):
    """Does a touched-but-unscored test make this row ungradeable, or is it ordinary?

    Measured on the 277 TE rows: 27 instances touch a test in neither scored list, and 11
    of them only ADD one (`basis == 'defined'`). Adding a sibling test the dataset never
    scores is ordinary SWE-bench metadata -- the scored lists are the authority -- and a
    gate that fired on it would refuse a tenth of the corpus for a non-reason. A test the
    patch MODIFIES that no list names is different: that is django__django-7530, where the
    fix's own test errors and the grader never looks at it.
    """
    return any(basis != DEFINED for _, basis in unscored)


class Verdict:
    """One row's answer: the verdict, what it rests on, and what could not be assessed."""

    __slots__ = ("instance_id", "verdict", "violations", "signals", "not_assessed", "evidence")

    def __init__(self, instance_id, verdict, violations=(), signals=(), not_assessed=(), evidence=None):
        self.instance_id = instance_id
        self.verdict = verdict
        self.violations = tuple(violations)
        self.signals = tuple(signals)
        self.not_assessed = tuple(not_assessed)
        self.evidence = evidence if evidence is not None else {}

    def _key(self):
        return (self.instance_id, self.verdict, self.violations, self.signals,
                self.not_assessed, sorted(self.evidence.items()))

    def __eq__(self, other):
        return isinstance(other, Verdict) and self._key() == other._key()

    def __repr__(self):
        return f"Verdict({self.instance_id!r}, {self.verdict!r}, {self.violations!r})"


def audit_row(row, *, statuses=None):
    """Decide one instance's coherence from its own metadata, and the statuses if given.

    `statuses` maps a test id, exactly as the scored lists spell it, to what a run
    observed of it (`PASSED`, `FAILED`, ...). Without it `fail_to_pass_passes_at_base` is
    not assessed; it is never inferred from the metadata, which cannot know.
    """
    instance_id = row.get("instance_id") or ""
    violations, signals, not_assessed = [], [], []
    evidence = {"unscored": [], "overlap": [], "fail_to_pass_passes_at_base": [],
                "unparseable": [], "counts": {"fail_to_pass": 0, "pass_to_pass": 0, "touched": 0}}

    declared = {key: _declared(row, key) for key in ("FAIL_TO_PASS", "PASS_TO_PASS")}
    fail_to_pass, pass_to_pass = scored_tests(row)
    evidence["counts"]["fail_to_pass"] = len(fail_to_pass)
    evidence["counts"]["pass_to_pass"] = len(pass_to_pass)
    if declared["FAIL_TO_PASS"] and not fail_to_pass:
        # `compute_fail_to_pass` returns 1 for an empty list: a row with no fail-to-pass
        # test is resolved by a green PASS_TO_PASS alone.
        violations.append(EMPTY_FAIL_TO_PASS)
    parsed = [(raw, parse_test_id(raw)) for raw in fail_to_pass + pass_to_pass]
    evidence["unparseable"] = [raw for raw, test in parsed if test is None]
    scored = [test for _, test in parsed if test is not None]

    if declared["FAIL_TO_PASS"] and declared["PASS_TO_PASS"]:
        scored_fail = [test for raw, test in parsed[:len(fail_to_pass)] if test is not None]
        scored_pass = [test for raw, test in parsed[len(fail_to_pass):] if test is not None]
        overlap = [(a, b) for a in scored_fail for b in scored_pass if same_scored_test(a, b)]
        if overlap:
            violations.append(FAIL_TO_PASS_ALSO_PASSES_TO_PASS)
            evidence["overlap"] = [[describe(a), describe(b)] for a, b in overlap]

        descriptions = {} if row.get("repo") == "django/django" else None
        touched = _walk(row.get("test_patch") or "", descriptions)
        descriptions = descriptions or {}
        labels = list(descriptions.values())
        aliases = {test: label for test, label in descriptions.items()
                   if label and labels.count(label) == 1
                   and (fail_to_pass + pass_to_pass).count(label) == 1}
        if aliases:
            evidence["scored_descriptions"] = {describe(t): label for t, label in aliases.items()}
        evidence["counts"]["touched"] = len(touched)
        unscored = [(test, basis) for test, basis in touched.items()
                    if test not in aliases and not any(same_test(test, other) for other in scored)]
        if not touched:
            not_assessed.append(UNSCORED_TEST_PATCH_TEST)
        elif unscored:
            evidence["unscored"] = [{"test": describe(test), "basis": basis}
                                    for test, basis in unscored]
            (violations if _unscored_is_gate(unscored) else signals).append(UNSCORED_TEST_PATCH_TEST)
    else:
        not_assessed.append(SCORED_LISTS)

    observed = _observed_fail_to_pass(fail_to_pass, statuses)
    if observed is None:
        not_assessed.append(FAIL_TO_PASS_PASSES_AT_BASE)
    elif observed:
        violations.append(FAIL_TO_PASS_PASSES_AT_BASE)
        evidence["fail_to_pass_passes_at_base"] = observed

    if violations:
        verdict = METADATA_INCONSISTENT
    elif [name for name in not_assessed if name not in _SUPPLEMENTARY]:
        verdict = INSUFFICIENT_EVIDENCE
    else:
        verdict = COHERENT
    return Verdict(instance_id, verdict, violations, signals, not_assessed, evidence)


def same_scored_test(left, right):
    """The same lookup key: two scored entries name one test only if their params agree.

    `test_x` and `test_x[365_day]` are distinct ids the grader looks up separately, so an
    overlap between them would be invented, not found.
    """
    return same_test(left, right) and left.param == right.param


def _observed_fail_to_pass(fail_to_pass, statuses):
    """Which fail-to-pass tests a run observed passing, or None when nothing is recorded."""
    if not statuses:
        return None
    seen = [(raw, statuses[raw]) for raw in fail_to_pass if raw in statuses]
    if not seen:
        return None
    return [raw for raw, status in seen if str(status).strip().lower() in ("passed", "pass", "ok")]


def _declared(row, key):
    """Is this list a declared value, as opposed to an absent one? `[]` is declared."""
    return key in row and row[key] is not None and row[key] != ""


# --------------------------------------------------------------------------------------
# one workload, in order
# --------------------------------------------------------------------------------------
# The two pinned exports the frozen selection was built from. They are gitignored (they
# carry the answer keys), so a clean clone has none of them and the audit says so.
EXPORT_NAMES = ("te-cl-verified.json", "te-historical-full.json")
DEFAULT_INPUTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                  ".native-runs", "te136-inputs")
# `TE_NATIVE_RUN_ROOT` names another `.native-runs` root -- the override the Docker suite's
# own tests use -- so a worktree, which cannot hold a gitignored archive, reads a checkout
# that does rather than skipping the evidence.
NATIVE_RUN_ROOT_ENV = "TE_NATIVE_RUN_ROOT"

# What `attest_exports` says about a directory: both pins held, none present, or one of two.
ATTESTED = "attested"
PARTIAL = "partial"
ABSENT = "absent"


class PinnedExportRefused(ValueError):
    """A pinned export is present, and is not the artefact its pin names.

    Raised before a single row of it is used. An ABSENT export is not this: it is reported
    as absent, and the tasks that needed it come out `insufficient_evidence` downstream.
    """


def default_inputs_dir():
    """Where the exports are read from when the caller names no directory."""
    root = os.environ.get(NATIVE_RUN_ROOT_ENV)
    return os.path.join(root, "te136-inputs") if root else DEFAULT_INPUTS_DIR


def read_exports(inputs_dir=None, *, pins=None):
    """`(rows, attestation)` for the pinned exports this directory holds -- the ONE seam.

    Every reader of the exports goes through here: `load_exports` is this function's rows,
    `attest_exports` is its attestation, and `audit_workload` reads both. Three public names
    over one implementation, so a caller cannot attest one thing and audit another.

    `pins` replaces the published pin table -- for a re-pin, or for a test that attests its
    own fixtures through the same seam; the default is the only shipped pin.
    """
    return _read_pinned(inputs_dir or default_inputs_dir(), pins)


def attest_exports(inputs_dir=None, *, pins=None):
    """Which pinned exports this directory holds, and which source each one attests.

    The attestation half of `read_exports`: what a caller asks when the question is "is this
    checkout's data the data the pins name?", without needing the rows to answer it.
    """
    return read_exports(inputs_dir, pins=pins)[1]


def load_exports(inputs_dir=None, *, pins=None):
    """The attested rows, `{instance_id: row}`, Verified winning a clash.

    Only the rows of an export whose canonical-rows digest matches its pin are returned: a
    correctly named file holding substituted or truncated rows raises
    `PinnedExportRefused`, naming the file, the expected digest and the observed one, and
    none of its rows are used. An absent file contributes nothing -- the tasks that needed
    it are reported `insufficient_evidence`, never as coherent.
    """
    return read_exports(inputs_dir, pins=pins)[0]


def _read_pinned(inputs_dir, pins):
    """`(rows, attestation)` for the pinned exports this directory holds."""
    pins = PINNED_EXPORTS if pins is None else pins
    rows, attested, absent = {}, [], []
    for name in reversed(EXPORT_NAMES):        # full first, so Verified overwrites it
        pin = pins[name]
        path = os.path.join(inputs_dir, name)
        if not os.path.exists(path):
            absent.append(name)
            continue
        loaded = _load_pinned(path, name, pin)
        digest = canonical_sha256(loaded)
        if digest != pin["canonical_rows_sha256"]:
            raise PinnedExportRefused(
                f"pinned-export-refused: {path} is not the attested {name}: "
                f"expected canonical-rows sha256 {pin['canonical_rows_sha256']} of "
                f"{pin['source']}@{pin['revision']}, actual {digest}")
        attested.append({"name": name, "path": path, "source": pin["source"],
                         "revision": pin["revision"], "sha256": digest, "rows": len(loaded)})
        for row in loaded.values() if isinstance(loaded, dict) else loaded:
            rows[row.get("instance_id")] = row
    order = {name: position for position, name in enumerate(EXPORT_NAMES)}
    attested.sort(key=lambda entry: order[entry["name"]])
    absent.sort(key=order.get)
    status = ATTESTED if not absent else (ABSENT if not attested else PARTIAL)
    return rows, {"inputs_dir": inputs_dir, "status": status,
                  "attested": attested, "absent": absent}


def _load_pinned(path, name, pin):
    """Parse one present export, or refuse it: an unreadable file is not an absent one."""
    expected = (f"expected canonical-rows sha256 {pin['canonical_rows_sha256']} of "
                f"{pin['source']}@{pin['revision']}")
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except OSError as error:
        raise PinnedExportRefused(
            f"pinned-export-refused: {path} is not the attested {name}: {expected}, "
            f"and the file could not be read ({error})") from error
    except ValueError as error:                 # json.JSONDecodeError is a ValueError
        raise PinnedExportRefused(
            f"pinned-export-refused: {path} is not the attested {name}: {expected}, "
            f"and the file could not be parsed as JSON ({error})") from error


def audit_workload(instance_ids, rows=None, *, statuses=None, inputs_dir=None, pins=None):
    """Audit every id, in the order given. Never drops, reorders or invents a task.

    `rows` may be a mapping or a sequence of dataset rows; when it is omitted the two
    pinned exports are read from `inputs_dir` (by default the gitignored
    `experiments/.native-runs/te136-inputs/`, or the same directory under a
    `TE_NATIVE_RUN_ROOT` override). Each one is attested before a row of it is used: its
    canonical-rows digest must be the pinned one, or the audit refuses rather than audit a
    substituted file. An ABSENT export is a different matter -- the tasks that needed it
    come out `not_assessed`, because an unready checkout must not read as a coherent
    workload -- and `report["exports"]` says which of the two happened.
    """
    exports = None
    if rows is None:
        rows, exports = read_exports(inputs_dir, pins=pins)
    index = _index(rows)
    verdicts = {COHERENT: 0, METADATA_INCONSISTENT: 0, INSUFFICIENT_EVIDENCE: 0}
    inconsistent, signalled, missing = [], [], []
    not_assessed_invariants = {}
    for instance_id in instance_ids:
        row = index.get(instance_id)
        if row is None:
            verdict = Verdict(instance_id, INSUFFICIENT_EVIDENCE, not_assessed=(NO_ROW,))
            missing.append({"instance_id": instance_id})
        else:
            verdict = audit_row(row, statuses=statuses)
        verdicts[verdict.verdict] += 1
        for name in verdict.not_assessed:
            not_assessed_invariants[name] = not_assessed_invariants.get(name, 0) + 1
        if verdict.violations:
            inconsistent.append({"instance_id": instance_id, "violations": list(verdict.violations),
                                 "signals": list(verdict.signals), "evidence": verdict.evidence})
        elif verdict.signals:
            signalled.append({"instance_id": instance_id, "signals": list(verdict.signals),
                              "evidence": verdict.evidence})
    return {
        "task_count": len(instance_ids),
        "exports": exports,
        "verdicts": verdicts,
        "inconsistent": inconsistent,
        "signalled": signalled,
        "missing": missing,
        "not_assessed": verdicts[INSUFFICIENT_EVIDENCE],
        "not_assessed_invariants": not_assessed_invariants,
    }


def _index(rows):
    if rows is None:
        return {}
    if isinstance(rows, dict):
        return {key: value for key, value in rows.items() if value is not None}
    return {row.get("instance_id"): row for row in rows if row}
