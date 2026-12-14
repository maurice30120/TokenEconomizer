"""The official metadata's coherence, decided from the metadata itself.

`swebench==3.0.0` scores exactly the tests named by `FAIL_TO_PASS` and `PASS_TO_PASS`
(`harness/grading.py::get_eval_tests_report` iterates the lists), so a failure in any
OTHER test is parsed and thrown away. `django__django-7530` is the measured case: its
`test_patch` modifies `test_makemigrations_consistency_checks_respect_routers`, that test
is in neither scored list, it errors on the unmodified tree -- and both the negative and
the positive control still report `resolved: true`.

The two exports the audit calibrates against are not trusted by their file names: their
pinned digests are checked before a row of them is used, and a substituted or truncated
file is refused. Those pins live in `te_harness.pinned_exports` and nowhere else.

These tests pin the audit that says so, and every verdict it can reach. They are offline:
no Docker, no `swebench` import, no network.
"""
import json
import os
import re

import pytest

from te_harness.grading_audit import (
    COHERENT,
    EMPTY_FAIL_TO_PASS,
    EXPORT_NAMES,
    FAIL_TO_PASS_ALSO_PASSES_TO_PASS,
    FAIL_TO_PASS_PASSES_AT_BASE,
    INSUFFICIENT_EVIDENCE,
    METADATA_INCONSISTENT,
    PinnedExportRefused,
    UNSCORED_TEST_PATCH_TEST,
    audit_row,
    audit_workload,
    attest_exports,
    default_inputs_dir,
    load_exports,
    parse_test_id,
    read_exports,
    same_test,
    scored_tests,
)
from te_harness.pinned_exports import (FULL_ROWS_SHA, VERIFIED_ROWS_SHA, canonical_sha256,
                                       PINNED_EXPORTS)
# Aliased on import: pytest collects any module-level name starting with `test`, and the
# audit's attribution entry point is called `tests_touched_by_test_patch`.
from te_harness.grading_audit import tests_touched_by_test_patch as touched_tests

# experiments/ is the tests' repo root (see conftest.py).
_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARCHIVED_INSTANCE = "django__django-7530"
_CONTROL = os.path.join(_REPO, "..", "docs", "benchmark", "te-workload-136", "grading-control.json")


def _archived_statuses(half="no-fix"):
    """The statuses the official grader observed, as the published control records them.

    `tests_status` buckets every scored test into success/failure per list, so it is the
    archived run's own answer to "did this test pass on the unmodified tree?".
    """
    with open(_CONTROL, encoding="utf-8") as handle:
        document = json.load(handle)
    statuses = {}
    for bucket in document["reports"][half]["tests_status"].values():
        statuses.update({test: "PASSED" for test in bucket["success"]})
        statuses.update({test: "FAILED" for test in bucket["failure"]})
    return statuses


# The two official id forms, one test. `FAIL_TO_PASS` uses the unittest form for django;
# the same repository-mate is spelled as a pytest node id by the pytest-form datasets.
UNITTEST_ID = ("test_makemigrations_consistency_checks_respect_routers "
               "(migrations.test_commands.MakeMigrationsTests)")
NODE_ID = ("tests/migrations/test_commands.py::MakeMigrationsTests"
           "::test_makemigrations_consistency_checks_respect_routers")


def _naive_key(raw):
    """The parse this module exists to replace: split the name off at `' ('`."""
    return raw.split(" (")[0]


def test_both_official_id_forms_normalise_to_one_comparable_key():
    """One test, two spellings: a grader's list and a pytest node id must compare equal.

    The naive `split(' (')` parse leaves the node form intact and the unittest form a bare
    name, so the two never meet and every touched test looks unscored.
    """
    assert _naive_key(UNITTEST_ID) != _naive_key(NODE_ID)      # the trap, demonstrated
    assert same_test(parse_test_id(UNITTEST_ID), parse_test_id(NODE_ID))


def test_a_dotted_module_path_matches_a_file_path_for_the_same_test():
    """`migrations.test_commands` and `tests/migrations/test_commands.py` are one file."""
    left = parse_test_id("test_migrate_initial_false (migrations.test_commands.MigrateTests)")
    right = parse_test_id("tests/migrations/test_commands.py::MigrateTests::test_migrate_initial_false")
    assert same_test(left, right)


def test_two_same_named_tests_in_different_modules_are_not_the_same_test():
    """`inline_formsets.tests` and `model_formsets.tests` both end in `.tests`.

    Comparing only the trailing path component makes these one test and invents an overlap
    between the scored lists.
    """
    inline = parse_test_id("test_deletion (inline_formsets.tests.DeletionTests)")
    model = parse_test_id("test_deletion (model_formsets.tests.DeletionTests)")
    assert not same_test(inline, model)


def test_a_parametrised_case_is_not_its_base_test():
    """`test_x[a]` and `test_x[b]` are two node ids the grader looks up separately."""
    one = parse_test_id("lib/matplotlib/tests/test_colors.py::test_index_dtype[uint8]")
    two = parse_test_id("lib/matplotlib/tests/test_colors.py::test_index_dtype[float]")
    assert not same_test(one, two)
    assert same_test(parse_test_id("lib/matplotlib/tests/test_colors.py::test_index_dtype[uint8]"),
                     parse_test_id("tests/test_colors.py::test_index_dtype[uint8]"))


def test_a_bare_test_name_is_comparable_to_a_qualified_one():
    """Several pinned rows list `test_latex_basic`, with no module and no class at all."""
    bare = parse_test_id("test_latex_basic")
    qualified = parse_test_id("sympy/printing/tests/test_latex.py::test_latex_basic")
    assert same_test(bare, qualified)


def test_a_prose_id_is_not_a_test_id():
    """`django__django-10097` lists docstrings, not test ids; they are reported, not matched."""
    assert parse_test_id("Named URLs should be reversible") is None
    assert parse_test_id("") is None


def test_scored_tests_accept_the_pinned_json_string_form():
    """The pinned exports store both lists as JSON *strings*, not lists."""
    row = {"FAIL_TO_PASS": "[\"test_a (m.A)\"]", "PASS_TO_PASS": "[\"test_b (m.A)\", \"test_c (m.B)\"]"}
    fail_to_pass, pass_to_pass = scored_tests(row)
    assert fail_to_pass == ["test_a (m.A)"]
    assert pass_to_pass == ["test_b (m.A)", "test_c (m.B)"]


# --------------------------------------------------------------------------------------
# which tests a test_patch touches
# --------------------------------------------------------------------------------------
# The archived django__django-7530 shape, names changed: the first hunk adds a decorator
# immediately before a `def` that is only hunk CONTEXT (the test is modified, not
# redefined), the second hunk rewrites body lines with no `def` in the hunk at all, and
# its `@@ ... @@` hint names a nested helper rather than the test. Both hunks belong to
# `test_consistency_checks_respect_routers`; neither says so.
MODIFIED_NOT_REDEFINED = """\
diff --git a/tests/migrations/test_commands.py b/tests/migrations/test_commands.py
--- a/tests/migrations/test_commands.py
+++ b/tests/migrations/test_commands.py
@@ -598,6 +598,7 @@ def test_empty_connections(self):
                 init_file = os.path.join(migration_dir, '__init__.py')
                 self.assertTrue(os.path.exists(init_file))
 
+    @override_settings(INSTALLED_APPS=['migrations'])
     def test_consistency_checks_respect_routers(self):
         \"\"\"
         The history consistency checks respect routers
@@ -638,7 +639,15 @@ def patched_ensure_schema(migration_recorder):
                 with self.settings(DATABASE_ROUTERS=['migrations.routers.TestRouter']):
                     with mock.patch.object(TestRouter, 'allow_migrate', return_value=False) as allow_migrate:
                         call_command('makemigrations', 'migrations', verbosity=0)
-                allow_migrate.assert_called_with('other', 'migrations', model_name='UnicodeModel')
+                allow_migrate.assert_any_call('other', 'migrations', model_name='UnicodeModel')
+                self.assertGreater(len(allow_migrate.mock_calls), 0)
                 self.assertEqual(ensure_schema.call_count, 4)
 
     def test_failing_migration(self):
"""

NEWLY_DEFINED = """\
diff --git a/tests/migrations/test_commands.py b/tests/migrations/test_commands.py
--- a/tests/migrations/test_commands.py
+++ b/tests/migrations/test_commands.py
@@ -1,3 +1,8 @@
 from django.test import TestCase
 
 
+def test_a_brand_new_case():
+    assert True
+
+
 class MakeMigrationsTests(TestCase):
"""


def test_a_test_modified_without_being_redefined_is_attributed_to_its_body():
    """Both hunks belong to the context `def`, even the one with no `def` in it.

    Reading the `@@ ... @@` hint instead attributes the decorator to the PREVIOUS test and
    the second hunk to the nested helper it names, which is how django__django-7530
    escapes every diff-scan rule tried before this one.
    """
    touched = touched_tests(MODIFIED_NOT_REDEFINED)
    assert [test.name for test in touched] == ["test_consistency_checks_respect_routers"]
    (test,) = touched
    assert test.module == ("tests", "migrations", "test_commands")
    assert touched[test] == "decorated"           # a decorator added to a context `def`


def test_a_test_newly_defined_by_an_added_line_is_attributed():
    touched = touched_tests(NEWLY_DEFINED)
    assert {(test.name, basis) for test, basis in touched.items()} == {("test_a_brand_new_case", "defined")}


def test_a_helper_def_touched_by_a_test_patch_is_not_a_test():
    """`def handle(..)`, `def db_for_write(..)` and nested classes are not scored tests."""
    patch = """\
diff --git a/tests/admin_views/test_actions.py b/tests/admin_views/test_actions.py
--- a/tests/admin_views/test_actions.py
+++ b/tests/admin_views/test_actions.py
@@ -10,6 +10,12 @@ class ChangeListTests(TestCase):
     def setUp(self):
         self.client = Client()
 
+    class TestRouter:
+        def db_for_write(self, model, **hints):
+            return 'default'
+
+    def handle(self, *args, **options):
+        return None
+
     def test_change_list_sorting(self):
"""
    assert touched_tests(patch) == {}


def test_a_patch_that_touches_no_python_test_file_touches_no_test():
    assert touched_tests("diff --git a/docs/conf.py b/docs/conf.py\n"
                                       "--- a/docs/conf.py\n+++ b/docs/conf.py\n"
                                       "@@ -1,2 +1,3 @@\n x = 1\n+y = 2\n") == {}


# --------------------------------------------------------------------------------------
# the invariants, one at a time
# --------------------------------------------------------------------------------------
def _row(**overrides):
    """A coherent instance: a scored fail-to-pass, a scored pass-to-pass, and a patch
    whose changed lines sit in the fail-to-pass test's own body."""
    row = {
        "instance_id": "example__example-1",
        "repo": "example/example",
        "test_patch": (
            "diff --git a/tests/test_mod.py b/tests/test_mod.py\n"
            "--- a/tests/test_mod.py\n"
            "+++ b/tests/test_mod.py\n"
            "@@ -1,4 +1,4 @@ def test_the_fix():\n"
            "     assert True\n"
            "-    assert 1 == 2\n"
            "+    assert 1 == 1\n"
            " \n"
            "     def test_untouched():\n"
        ),
        "FAIL_TO_PASS": "[\"test_the_fix (tests.test_mod.Tests)\"]",
        "PASS_TO_PASS": "[\"test_still_passing (tests.test_mod.Tests)\"]",
    }
    row.update(overrides)
    return row


def test_a_genuinely_coherent_instance_is_coherent():
    verdict = audit_row(_row())
    assert verdict.verdict == COHERENT
    assert verdict.violations == ()
    assert verdict.signals == ()


def test_a_touched_test_in_neither_scored_list_is_metadata_inconsistent():
    """The django__django-7530 shape: the patch modifies a test nothing scores."""
    row = _row(test_patch=(
        "diff --git a/tests/test_mod.py b/tests/test_mod.py\n"
        "--- a/tests/test_mod.py\n"
        "+++ b/tests/test_mod.py\n"
        "@@ -10,3 +10,4 @@ def test_never_scored():\n"
        "     assert True\n"
        "+    assert 2 == 2\n"
    ))
    verdict = audit_row(row)
    assert verdict.verdict == METADATA_INCONSISTENT
    assert UNSCORED_TEST_PATCH_TEST in verdict.violations
    assert [(item["test"], item["basis"]) for item in verdict.evidence["unscored"]] == [
        ("tests/test_mod::test_never_scored", "body")]


def test_a_test_the_patch_defines_but_no_list_scores_is_a_signal_not_a_gate():
    """Measured over the 277 TE rows: 11 of the 27 flagged instances are only this shape.

    A test patch that ADDS a sibling test the dataset never scores is ordinary SWE-bench
    metadata -- the scored lists are the authority -- so it is recorded, not refused.
    A test whose BODY is changed and that no list names is the case that hides a fix.
    """
    row = _row(test_patch=(
        "diff --git a/tests/test_mod.py b/tests/test_mod.py\n"
        "--- a/tests/test_mod.py\n"
        "+++ b/tests/test_mod.py\n"
        "@@ -1,3 +1,7 @@\n"
        " from mod import thing\n"
        " \n"
        "+def test_added_by_the_patch():\n"
        "+    assert thing\n"
        "+\n"
        " def test_the_fix():\n"
    ))
    verdict = audit_row(row)
    assert verdict.signals == (UNSCORED_TEST_PATCH_TEST,)
    assert verdict.violations == ()
    assert verdict.verdict == COHERENT
    assert [(item["test"], item["basis"]) for item in verdict.evidence["unscored"]] == [
        ("tests/test_mod::test_added_by_the_patch", "defined")]


def test_a_fail_to_pass_that_is_also_scored_as_a_pass_to_pass_is_refused():
    """The grader's count math assumes the lists are disjoint; nothing checks it."""
    row = _row(PASS_TO_PASS="[\"test_still_passing (tests.test_mod.Tests)\", \"test_the_fix (tests.test_mod.Tests)\"]")
    verdict = audit_row(row)
    assert verdict.verdict == METADATA_INCONSISTENT
    assert FAIL_TO_PASS_ALSO_PASSES_TO_PASS in verdict.violations


def test_a_parametrised_case_does_not_overlap_its_own_base_test():
    """The 28 false overlaps a parameter-stripping parse produces over the 277 rows."""
    row = _row(FAIL_TO_PASS="[\"tests/test_mod.py::test_the_fix\"]",
               PASS_TO_PASS="[\"tests/test_mod.py::test_the_fix[a]\", \"tests/test_mod.py::test_the_fix[b]\"]")
    verdict = audit_row(row)
    assert FAIL_TO_PASS_ALSO_PASSES_TO_PASS not in verdict.violations


def test_an_empty_fail_to_pass_is_refused():
    """`compute_fail_to_pass` returns 1 for an empty list: resolvable with no test at all."""
    verdict = audit_row(_row(FAIL_TO_PASS="[]"))
    assert verdict.verdict == METADATA_INCONSISTENT
    assert EMPTY_FAIL_TO_PASS in verdict.violations


def test_a_fail_to_pass_that_passes_at_base_needs_observed_statuses_to_be_refused():
    """Metadata alone cannot know; the observed statuses can, so it is not guessed."""
    row = _row()
    without = audit_row(row)
    assert FAIL_TO_PASS_PASSES_AT_BASE not in without.violations
    assert FAIL_TO_PASS_PASSES_AT_BASE in without.not_assessed

    with_statuses = audit_row(row, statuses={"test_the_fix (tests.test_mod.Tests)": "PASSED"})
    assert with_statuses.verdict == METADATA_INCONSISTENT
    assert FAIL_TO_PASS_PASSES_AT_BASE in with_statuses.violations

    failing = audit_row(row, statuses={"test_the_fix (tests.test_mod.Tests)": "FAILED"})
    assert FAIL_TO_PASS_PASSES_AT_BASE not in failing.violations
    assert FAIL_TO_PASS_PASSES_AT_BASE not in failing.not_assessed


def test_a_status_map_that_names_none_of_the_fail_to_pass_is_not_assessed():
    verdict = audit_row(_row(), statuses={"some_other_test (tests.test_mod.Tests)": "PASSED"})
    assert FAIL_TO_PASS_PASSES_AT_BASE not in verdict.violations
    assert FAIL_TO_PASS_PASSES_AT_BASE in verdict.not_assessed


def test_missing_scored_lists_are_insufficient_evidence_never_coherent():
    """An absence of data is not a proof of coherence (#151 user story 30)."""
    verdict = audit_row({"instance_id": "example__example-2", "test_patch": _row()["test_patch"]})
    assert verdict.verdict == INSUFFICIENT_EVIDENCE
    assert verdict.violations == ()
    assert "scored_lists" in verdict.not_assessed


def test_the_audit_never_rewrites_the_row_it_was_given():
    row = _row()
    before = json.dumps(row, sort_keys=True)
    audit_row(row, statuses={"test_the_fix (tests.test_mod.Tests)": "PASSED"})
    assert json.dumps(row, sort_keys=True) == before


# --------------------------------------------------------------------------------------
# one workload, in order
# --------------------------------------------------------------------------------------
def test_the_workload_audit_counts_every_verdict_and_names_the_inconsistent_instances():
    rows = {
        "a__a-1": _row(instance_id="a__a-1"),
        "b__b-1": _row(instance_id="b__b-1", FAIL_TO_PASS="[]"),
        # "c__c-1" is in the workload and absent from the rows: neither dropped nor passed.
    }
    report = audit_workload(["a__a-1", "b__b-1", "c__c-1"], rows)
    assert report["task_count"] == 3
    assert report["verdicts"] == {COHERENT: 1, METADATA_INCONSISTENT: 1, INSUFFICIENT_EVIDENCE: 1}
    assert [item["instance_id"] for item in report["inconsistent"]] == ["b__b-1"]
    assert EMPTY_FAIL_TO_PASS in report["inconsistent"][0]["violations"]
    assert report["not_assessed"] == 1
    assert report["not_assessed_invariants"]["fail_to_pass_passes_at_base"] == 2


def test_the_workload_audit_keeps_the_given_order_and_never_drops_a_task():
    ids = ["a__a-1", "b__b-1", "c__c-1"]
    report = audit_workload(ids, {})
    assert [item["instance_id"] for item in report["missing"]] == ids
    assert report["verdicts"][INSUFFICIENT_EVIDENCE] == 3


def test_a_truncated_export_is_refused_rather_than_skipped_as_absent(tmp_path):
    """Half a download is not an absent file: it must not degrade to a quiet skip.

    Truncation is the case a name-based reader cannot tell from a substitution, and the one
    that would otherwise silently shrink the calibration -- the refused file names the pin
    it failed, so the operator knows which copy to re-fetch.
    """
    whole = json.dumps([_row(instance_id="a__a-1")])
    (tmp_path / "te-cl-verified.json").write_text(whole[:len(whole) // 2])
    with pytest.raises(PinnedExportRefused) as refusal:
        load_exports(str(tmp_path))
    message = str(refusal.value)
    assert str(tmp_path / "te-cl-verified.json") in message
    assert VERIFIED_ROWS_SHA in message
    assert "JSON" in message


def test_the_workload_audit_degrades_to_not_assessed_when_the_exports_are_absent(tmp_path):
    """Those two exports are gitignored: a clean clone has no evidence, not a pass."""
    report = audit_workload(["django__django-7530"], inputs_dir=str(tmp_path / "absent"))
    assert report["verdicts"] == {COHERENT: 0, METADATA_INCONSISTENT: 0, INSUFFICIENT_EVIDENCE: 1}
    assert [item["instance_id"] for item in report["missing"]] == ["django__django-7530"]
    assert report["not_assessed"] == 1
    # Absence is reported as absence, export by export, not left to be inferred.
    assert report["exports"]["status"] == "absent"
    assert report["exports"]["absent"] == list(EXPORT_NAMES)
    assert report["exports"]["attested"] == []


# --------------------------------------------------------------------------------------
# the two pinned exports: a file name is not an attestation
# --------------------------------------------------------------------------------------
# The published pin is a canonical-rows digest, and `te_harness.pinned_exports` is its only
# home (the scripts import it from there). These tests never read the real 54 MB exports: a
# test that wants an attested export pins its own two rows through the same seam, which is
# what makes the refusal below a statement about the rows rather than about the file name.
SYNTHETIC_SOURCE = "synthetic/fixture"
SYNTHETIC_REVISION = "0" * 40


def _pin_for(rows, name="te-cl-verified.json"):
    """The pin a fixture of `rows` would carry, in the shape the library reads."""
    return {name: {"source": SYNTHETIC_SOURCE, "revision": SYNTHETIC_REVISION,
                   "canonical_rows_sha256": canonical_sha256(rows)}}


def _two_pins(verified_rows, full_rows):
    pins = _pin_for(verified_rows, "te-cl-verified.json")
    pins.update(_pin_for(full_rows, "te-historical-full.json"))
    return pins


def test_a_substituted_export_is_refused_with_file_expected_and_actual(tmp_path):
    """Right name, wrong rows: the calibration must not read a substituted file.

    The refusal names the file, the published digest it expected and the digest it found,
    and it names them as a refusal -- it never falls through to auditing the rows it read.
    """
    substituted = [_row(instance_id="a__a-1", FAIL_TO_PASS="[]")]
    (tmp_path / "te-cl-verified.json").write_text(json.dumps(substituted))
    with pytest.raises(PinnedExportRefused) as refusal:
        load_exports(str(tmp_path))
    message = str(refusal.value)
    assert str(tmp_path / "te-cl-verified.json") in message
    digests = re.findall(r"\b[0-9a-f]{64}\b", message)
    assert VERIFIED_ROWS_SHA in digests                  # the published pin, quoted as expected
    assert len(set(digests)) == 2                        # plus what the file actually digests to
    assert canonical_sha256(substituted) in digests


def test_the_same_rows_are_used_once_they_are_what_the_pin_names(tmp_path):
    """The name is shared with the pin; the rows are what attests. Pin them and they load."""
    verified_rows = [_row(instance_id="a__a-1")]
    full_rows = [_row(instance_id="b__b-1", FAIL_TO_PASS="[]")]
    (tmp_path / "te-cl-verified.json").write_text(json.dumps(verified_rows))
    (tmp_path / "te-historical-full.json").write_text(json.dumps(full_rows))
    report = audit_workload(["a__a-1", "b__b-1"], inputs_dir=str(tmp_path),
                            pins=_two_pins(verified_rows, full_rows))
    assert report["missing"] == []
    assert report["verdicts"] == {COHERENT: 1, METADATA_INCONSISTENT: 1, INSUFFICIENT_EVIDENCE: 0}
    exports = report["exports"]
    assert exports["status"] == "attested"
    assert [entry["name"] for entry in exports["attested"]] == list(EXPORT_NAMES)
    assert [(entry["source"], entry["revision"], entry["rows"])
            for entry in exports["attested"]] == [(SYNTHETIC_SOURCE, SYNTHETIC_REVISION, 1),
                                                  (SYNTHETIC_SOURCE, SYNTHETIC_REVISION, 1)]
    assert exports["absent"] == []


def test_the_pinned_digest_is_the_canonical_rows_serialisation():
    """Sorted keys, `,`/`:` separators, UTF-8, no ASCII escaping -- and nothing else.

    The expected value was computed outside this code, with an independent implementation
    (`printf '%s' '{"a":"é","b":[1,2]}' | shasum -a 256`), so the rule cannot pass by
    agreeing with itself. It matters: the published pins are digests of that form.
    """
    assert canonical_sha256({"b": [1, 2], "a": "é"}) == (
        "9cfb1f938a87f2b8f3b8cc429c7a09116d54f048322742d4c23d4767b85f85da")


def test_the_pins_have_one_home_and_the_scripts_read_that_one():
    """`te_harness` must not import from `scripts/`, so the pins live in the library.

    One copy, read by the two scripts that verify the same exports for the freeze and the
    derivation: a second literal would drift and one of the three checks would go blind.
    """
    from scripts import derive_te_grading, inventory_swebench_cl, qualify_te_workload
    for module in (inventory_swebench_cl, derive_te_grading):
        assert module.VERIFIED_ROWS_SHA is VERIFIED_ROWS_SHA, module.__name__
        assert module.FULL_ROWS_SHA is FULL_ROWS_SHA, module.__name__
    assert inventory_swebench_cl.PINNED_EXPORTS is PINNED_EXPORTS
    assert qualify_te_workload.digest is canonical_sha256
    for module in (inventory_swebench_cl, qualify_te_workload, derive_te_grading):
        with open(module.__file__, encoding="utf-8") as handle:
            source = handle.read()
        assert VERIFIED_ROWS_SHA not in source, module.__name__
        assert FULL_ROWS_SHA not in source, module.__name__


def test_the_two_archived_exports_are_attested_against_the_published_pins():
    """The published pins against the real files, measured on the archived copies.

    The only test that reads them: they carry answer keys, so `.gitignore` keeps them out
    and a worktree holds none. `TE_NATIVE_RUN_ROOT` points at a `.native-runs` that does;
    this skips loudly otherwise, and a skip is not a validation of those archives.
    """
    inputs_dir = default_inputs_dir()
    missing = [name for name in EXPORT_NAMES
               if not os.path.exists(os.path.join(inputs_dir, name))]
    if missing:
        pytest.skip("the pinned dataset exports are not in this checkout (" + ", ".join(missing)
                    + " missing under " + inputs_dir + "): see "
                    "docs/benchmark/te-workload-136/README.md, or point TE_NATIVE_RUN_ROOT at "
                    "a checkout whose experiments/.native-runs holds them")
    exports = attest_exports(inputs_dir)
    assert exports["status"] == "attested"
    assert exports["absent"] == []
    assert [(entry["name"], entry["sha256"], entry["rows"]) for entry in exports["attested"]] == [
        ("te-cl-verified.json", VERIFIED_ROWS_SHA, 500),
        ("te-historical-full.json", FULL_ROWS_SHA, 2294)]
    for entry in exports["attested"]:
        assert entry["source"].startswith("princeton-nlp/SWE-bench"), entry
        assert re.fullmatch(r"[0-9a-f]{40}", entry["revision"]), entry


def test_the_audit_reads_the_exports_through_the_one_exported_seam(monkeypatch):
    """`attest_exports` was exported and had a test for its only caller.

    Every reader -- `load_exports`, `attest_exports` and `audit_workload`'s default path --
    now goes through `read_exports`, so the three cannot attest one thing and audit another.
    Proved by replacing the seam: if the audit still reached a private helper, this raises no
    call and the substitution never happens.
    """
    import te_harness.grading_audit as audit

    seen = {}

    def fake(inputs_dir=None, *, pins=None):
        seen["inputs_dir"] = inputs_dir
        return {}, {"inputs_dir": inputs_dir, "status": audit.ABSENT,
                    "attested": [], "absent": list(audit.EXPORT_NAMES)}

    monkeypatch.setattr(audit, "read_exports", fake)
    report = audit.audit_workload(["django__django-7530"], inputs_dir="/nowhere")
    assert seen["inputs_dir"] == "/nowhere", "audit_workload bypassed the exported seam"
    assert report["exports"]["status"] == audit.ABSENT
    # The two halves are the same seam's projections, not a second implementation.
    assert audit.attest_exports("/nowhere")["status"] == audit.ABSENT
    assert audit.load_exports("/nowhere") == {}


# --------------------------------------------------------------------------------------
# the archived instance this exists for
# --------------------------------------------------------------------------------------
def test_the_archived_django_7530_control_is_metadata_inconsistent():
    """The published controls, audited: the metadata is what is wrong, not the harness.

    `grading-control.json` carries both halves of the published control and the per-list
    statuses of the no-fix run (`resolved: true`, FAIL_TO_PASS 1/0, PASS_TO_PASS 59/0).
    The row itself is the gitignored extraction of the pinned dataset, so this test skips
    -- visibly -- in a clone that does not hold the exports.
    """
    report = audit_workload([ARCHIVED_INSTANCE], statuses=_archived_statuses())
    if report["missing"]:
        pytest.skip("the pinned dataset exports are not in this checkout: "
                    "see docs/benchmark/te-workload-136/README.md for the two files")
    assert report["verdicts"] == {COHERENT: 0, METADATA_INCONSISTENT: 1, INSUFFICIENT_EVIDENCE: 0}
    (inconsistent,) = report["inconsistent"]
    assert inconsistent["instance_id"] == ARCHIVED_INSTANCE
    assert set(inconsistent["violations"]) >= {UNSCORED_TEST_PATCH_TEST, FAIL_TO_PASS_PASSES_AT_BASE}
    assert inconsistent["evidence"]["unscored"][0]["test"] == (
        "tests/migrations/test_commands::test_makemigrations_consistency_checks_respect_routers")


def test_a_signal_is_reported_without_refusing_the_workload():
    """A gate that fired on every added sibling test would refuse a tenth of the corpus."""
    report = audit_workload(["a__a-1", "b__b-1"], {
        "a__a-1": _row(instance_id="a__a-1"),
        "b__b-1": _row(instance_id="b__b-1", test_patch=(
            "diff --git a/tests/test_mod.py b/tests/test_mod.py\n"
            "--- a/tests/test_mod.py\n"
            "+++ b/tests/test_mod.py\n"
            "@@ -1,3 +1,6 @@\n"
            " from mod import thing\n"
            " \n"
            "+def test_added_by_the_patch():\n"
            "+    assert thing\n"
            "+\n"
            " def test_the_fix():\n")),
    })
    assert report["inconsistent"] == []
    assert [(item["instance_id"], item["signals"]) for item in report["signalled"]] == [
        ("b__b-1", [UNSCORED_TEST_PATCH_TEST])]
    assert report["verdicts"] == {COHERENT: 2, METADATA_INCONSISTENT: 0, INSUFFICIENT_EVIDENCE: 0}


def test_django_short_description_must_be_exact_and_unambiguous():
    patch = ("+++ b/tests/test_mod.py\n@@ -1,3 +1,3 @@\n"
             "     def test_signal(self):\n"
             '         """A signal is ignored."""\n'
             "-        old()\n+        new()\n")
    row = _row(repo="django/django", test_patch=patch, FAIL_TO_PASS=["A signal is ignored."])
    assert audit_row(row).verdict == COHERENT
    assert audit_row(dict(row, FAIL_TO_PASS=["A signal is ignored"])).verdict == METADATA_INCONSISTENT
    other = patch.replace("test_signal", "test_other")
    assert audit_row(dict(row, test_patch=patch + other)).verdict == METADATA_INCONSISTENT
