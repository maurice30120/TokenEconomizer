"""The official metadata's coherence, decided from the metadata itself.

`swebench==3.0.0` scores exactly the tests named by `FAIL_TO_PASS` and `PASS_TO_PASS`
(`harness/grading.py::get_eval_tests_report` iterates the lists), so a failure in any
OTHER test is parsed and thrown away. `django__django-7530` is the measured case: its
`test_patch` modifies `test_makemigrations_consistency_checks_respect_routers`, that test
is in neither scored list, it errors on the unmodified tree -- and both the negative and
the positive control still report `resolved: true`.

These tests pin the audit that says so, and every verdict it can reach. They are offline:
no Docker, no `swebench` import, no network.
"""
import json

import pytest

from te_harness.grading_audit import (
    parse_test_id,
    same_test,
    scored_tests,
)
# Aliased on import: pytest collects any module-level name starting with `test`, and the
# audit's attribution entry point is called `tests_touched_by_test_patch`.
from te_harness.grading_audit import tests_touched_by_test_patch as touched_tests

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
