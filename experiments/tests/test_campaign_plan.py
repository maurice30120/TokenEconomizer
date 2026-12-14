"""The pre-execution plan (#151): "no paid model call without a validated plan", executed.

Spec #151 makes one deliverable a prerequisite of every real execution: a costed plan naming
the pilot repository, the effective provider and model with their versions, the image digests,
the generation and attempt parameters, the resolution margin and the avoided-work gain sought,
the analysis method, the consumption cap, and the stop and resume conditions -- plus what the
plan is measured against, the existing digest and prompt unchanged.

Its last paragraph says the publication of the spec authorizes no paid model call at all. A
sentence in a specification enforces nothing, so `te_harness/campaign_plan.py` turns it into a
verdict with a name. The tests below guard, in this order:

* **a gap authorizes nothing** -- a required field left absent, null, empty or still holding a
  placeholder makes the plan `incomplete`, and no combination of the rules below can read
  "allowed" out of a document that has not been filled in;
* **the six named rules**, each asserted through the field that makes it which: a threshold
  with no analysis method is `inconsistent`, a threshold frozen after observations exist is
  `refused`, a plan with no reference control is `refused`, a cap that is absent, zero or
  negative is `refused`, a resume condition that names no version is `refused`;
* **the judgement is offline and repeatable** -- no network, no ledger, no clock: the only
  instant the checker compares is one the document itself provides;
* **the committed skeleton** states only facts a reader can verify in this tree, and the
  README names every field the checker requires.

The fixture plan is written by hand with obviously synthetic values (``example/project``,
``example-model-1``). It is deliberately *not* derived from the schema: a fixture built out of
``FIELDS`` could never disagree with it, so it would approve a document whose field list had
quietly grown. The pilot repository, the provider, the model and every threshold are the
maintainer's to decide; nothing here decides them.
"""
import ast
import json
import os
import subprocess
import sys

import pytest

EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(EXPERIMENTS)
if EXPERIMENTS not in sys.path:
    sys.path.insert(0, EXPERIMENTS)

from te_harness import campaign_plan as c            # noqa: E402

PACKAGE = os.path.join(REPO, "docs", "benchmark", "campaign-plan-151")
PLAN = os.path.join(PACKAGE, "plan.json")
PAGE = os.path.join(PACKAGE, "README.md")


def _plan():
    """A complete, coherent plan whose every value is invented here and nowhere else."""
    return {
        "schema": 1,
        "_status": "approved",
        "pilot": {"repository": "example/project"},
        "effective": {"provider": "example-provider", "model": "example-model-1"},
        "versions": {
            "plugin": "0.0.1",
            "cli": "0.0.2",
            "model": "example-model-1",
            "provider_revision": "rev-7",
            "image_digests": ["sha256:" + "a" * 64],
        },
        "parameters": {
            "generation": {"temperature": 0.0, "max_tokens": 8192},
            "attempt": {"max_attempts": 2, "retry_on": ["timeout"]},
        },
        "analysis": {
            "resolution_margin": 0.02,
            "avoided_work_gain": 0.10,
            "method": "paired per task and seed, interval reported, judge blind to arm",
            "frozen_at": "2026-12-11",
        },
        "observations": {"first_at": None},
        "cap": {"amount_usd": 12.0},
        "stop": {"conditions": ["stop at the cap", "stop when a task reaches three attempts"]},
        "resume": {"condition": "resume only if the plugin 0.0.1, the CLI 0.0.2 and "
                                "example-model-1 are the frozen ones"},
        "reference_control": {
            "description": "the existing digest and prompt, byte-identical",
            "digest_unchanged": True,
            "prompt_unchanged": True,
        },
        # #157: what the execution costs, and what it covers. The four arms are written out
        # here rather than imported, so this fixture can disagree with the registry (a test
        # below pins the two together instead of letting one define the other).
        "estimate": {"task_runs": 4, "usd": 12.0},
        "scope": {
            "arms": ["baseline", "inject-only", "code-memory-only", "code-memory-microskills"],
            "seeds": [0],
            "conversations_per_task": 1,
            "order": [{"arm": arm, "repository": "example/project", "seed": 0}
                      for arm in ("baseline", "inject-only", "code-memory-only",
                                  "code-memory-microskills")],
        },
    }


def _node(document, path, create=False):
    """Walk to the parent of a dotted path, optionally creating the missing steps."""
    node = document
    for part in path.split(".")[:-1]:
        if part not in node:
            if not create:
                return None
            node[part] = {}
        node = node[part]
        if not isinstance(node, dict):
            return None
    return node


def _put(document, path, value):
    _node(document, path, create=True)[path.split(".")[-1]] = value
    return document


def _drop(document, path):
    holder = _node(document, path)
    if holder is not None:
        holder.pop(path.split(".")[-1], None)
    return document


def _where(verdict):
    """The field paths a verdict names, in the order the findings carry them."""
    return [finding.where for finding in verdict.findings]


def _codes(verdict):
    return [finding.code for finding in verdict.findings]


# --- a gap authorizes nothing -------------------------------------------------------------

def test_a_document_with_no_value_at_all_authorizes_nothing():
    """Nothing filled in is not a plan -- and the empty document is `refused`, not `incomplete`.

    An empty plan has no cap, no reference control and no resume condition, and #151 refuses
    those three by name. A refusal outranks a gap on purpose: filling the other fields would
    not make this document spendable, so "incomplete" would understate it and send a reader to
    fill in a form that is still refused at the end.
    """
    verdict = c.assess({})
    assert verdict.verdict == c.REFUSED
    assert verdict.verdict not in c.AUTHORIZING
    assert {"no-cap", "no-resume-condition", "no-reference-control"} <= set(_codes(verdict))
    assert len(verdict.findings) >= len(c.FIELDS), "every required field is reported"


def test_a_complete_coherent_plan_is_approved_and_has_no_finding():
    verdict = c.assess(_plan())
    assert verdict.verdict == c.APPROVED, _codes(verdict)
    assert verdict.findings == ()


def test_a_null_required_field_is_incomplete_and_the_finding_names_that_field():
    verdict = c.assess(_put(_plan(), "pilot.repository", None))
    assert verdict.verdict == c.INCOMPLETE
    assert "pilot.repository" in _where(verdict)
    assert "missing-pilot-repository" in _codes(verdict)


def test_a_field_left_out_of_the_document_is_incomplete_too():
    verdict = c.assess(_drop(_plan(), "pilot.repository"))
    assert verdict.verdict == c.INCOMPLETE
    assert "pilot.repository" in _where(verdict)


def test_a_placeholder_value_is_not_a_decision_and_makes_the_plan_incomplete():
    verdict = c.assess(_put(_plan(), "effective.provider", "TBD"))
    assert verdict.verdict == c.INCOMPLETE
    assert "effective.provider" in _where(verdict)
    assert "TBD" in " ".join(verdict.reasons)


def test_a_placeholder_written_as_a_template_is_incomplete():
    verdict = c.assess(_put(_plan(), "effective.model", "<model>"))
    assert verdict.verdict == c.INCOMPLETE
    assert "effective.model" in _where(verdict)


def test_an_empty_required_collection_is_incomplete():
    for path, empty in (("stop.conditions", []), ("parameters.generation", {}),
                        ("versions.image_digests", [])):
        verdict = c.assess(_put(_plan(), path, empty))
        assert verdict.verdict == c.INCOMPLETE, path
        assert path in _where(verdict), path


def test_every_declared_field_is_required_so_removing_any_one_authorizes_nothing():
    for field in c.FIELDS:
        verdict = c.assess(_put(_plan(), field.path, None))
        assert verdict.verdict != c.APPROVED, field.path
        assert field.path in _where(verdict), field.path


def test_a_refusal_wins_over_a_gap_so_a_plan_can_never_slip_through_on_precedence():
    document = _put(_plan(), "pilot.repository", None)          # a gap: incomplete
    _put(document, "cap.amount_usd", 0)                         # a refusal: zero cap
    verdict = c.assess(document)
    assert verdict.verdict == c.REFUSED
    assert "bad-cap" in _codes(verdict)
    assert "pilot.repository" in _where(verdict), "the gap is still reported beside the refusal"


# --- the six rules, each through the field that makes it which -----------------------------

def test_the_absence_of_a_cap_is_a_refusal_while_a_missing_pilot_repository_is_a_gap():
    """Two absences, two verdicts: this is the distinction the whole checker exists for."""
    cap = c.assess(_put(_plan(), "cap.amount_usd", None))
    assert cap.verdict == c.REFUSED
    assert "no-cap" in _codes(cap)

    pilot = c.assess(_put(_plan(), "pilot.repository", None))
    assert pilot.verdict == c.INCOMPLETE
    assert "no-cap" not in _codes(pilot)


@pytest.mark.parametrize("cap", [0, 0.0, -1, -0.01, "50", "500 USD", True])
def test_a_cap_that_is_zero_negative_or_not_a_number_is_refused(cap):
    verdict = c.assess(_put(_plan(), "cap.amount_usd", cap))
    assert verdict.verdict == c.REFUSED
    assert "bad-cap" in _codes(verdict)


@pytest.mark.parametrize("cap", [float("inf"), float("-inf"), float("nan")])
def test_a_nonfinite_cap_cannot_authorize_spending(cap):
    verdict = c.assess(_put(_plan(), "cap.amount_usd", cap))
    assert verdict.verdict == c.REFUSED
    assert "bad-cap" in _codes(verdict)


def test_a_json_number_that_overflows_to_infinity_is_refused(tmp_path):
    document = _plan()
    raw = json.dumps(document).replace('"amount_usd": 12.0', '"amount_usd": 1e309')
    path = tmp_path / "plan.json"
    path.write_text(raw, encoding="utf-8")
    assert c.main([str(path)]) == 1


@pytest.mark.parametrize("threshold", ["analysis.resolution_margin",
                                       "analysis.avoided_work_gain"])
def test_a_threshold_with_no_stated_analysis_method_is_inconsistent(threshold):
    document = _plan()
    _put(document, threshold, 0.05)
    _put(document, "analysis.method", None)
    verdict = c.assess(document)
    assert verdict.verdict == c.INCONSISTENT
    assert "threshold-without-method" in _codes(verdict)
    assert "analysis.method" in _where(verdict)


def test_an_analysis_method_with_no_threshold_is_a_gap_and_not_an_inconsistency():
    document = _put(_put(_plan(), "analysis.resolution_margin", None),
                    "analysis.avoided_work_gain", None)
    verdict = c.assess(document)
    assert verdict.verdict == c.INCOMPLETE
    assert "threshold-without-method" not in _codes(verdict)


def test_a_threshold_frozen_after_the_first_observation_is_refused():
    document = _plan()
    _put(document, "analysis.frozen_at", "2026-12-11")
    _put(document, "observations.first_at", "2026-12-10")
    verdict = c.assess(document)
    assert verdict.verdict == c.REFUSED
    assert "threshold-recorded-after-observations" in _codes(verdict)
    assert "analysis.frozen_at" in _where(verdict)


def test_a_threshold_frozen_on_the_very_day_of_the_first_observation_is_refused():
    """The freeze must *precede* the evidence: the same day is already too late."""
    document = _plan()
    _put(document, "analysis.frozen_at", "2026-12-10")
    _put(document, "observations.first_at", "2026-12-10")
    assert c.assess(document).verdict == c.REFUSED


def test_a_threshold_frozen_strictly_before_the_first_observation_is_approved():
    document = _plan()
    _put(document, "analysis.frozen_at", "2026-12-10T09:00:00")
    _put(document, "observations.first_at", "2026-12-11")
    verdict = c.assess(document)
    assert verdict.verdict == c.APPROVED, _codes(verdict)


def test_a_freeze_that_is_not_a_readable_date_is_refused_under_its_own_code():
    """An unreadable date is not a date ordered wrongly: two violations, two codes."""
    document = _plan()
    _put(document, "analysis.frozen_at", "the day we agreed on it")
    _put(document, "observations.first_at", "2026-12-10")
    verdict = c.assess(document)
    assert verdict.verdict == c.REFUSED
    assert "threshold-freeze-unreadable" in _codes(verdict)
    assert "threshold-recorded-after-observations" not in _codes(verdict), \
        "an unreadable date is not an ordering failure"


def test_an_unreadable_freeze_is_refused_before_any_observation():
    document = _put(_plan(), "analysis.frozen_at", "date invalide")
    assert document["observations"]["first_at"] is None
    verdict = c.assess(document)
    assert verdict.verdict == c.REFUSED
    assert "threshold-freeze-unreadable" in _codes(verdict)
    assert "threshold-recorded-after-observations" not in _codes(verdict)


def test_an_unreadable_observation_is_reported_as_unreadable_too():
    """The other half of the comparison: a date nobody can read cannot bound a freeze."""
    document = _put(_plan(), "observations.first_at", "when we first looked")
    verdict = c.assess(document)
    assert verdict.verdict == c.REFUSED
    assert "threshold-freeze-unreadable" in _codes(verdict)
    assert "threshold-recorded-after-observations" not in _codes(verdict)


def test_a_readable_freeze_that_is_simply_too_late_keeps_the_ordering_code():
    """Not collapsed into the unreadable one: the ordering violation keeps its own name."""
    document = _plan()
    _put(document, "analysis.frozen_at", "2026-12-12")
    _put(document, "observations.first_at", "2026-12-10")
    verdict = c.assess(document)
    assert verdict.verdict == c.REFUSED
    assert "threshold-recorded-after-observations" in _codes(verdict)
    assert "threshold-freeze-unreadable" not in _codes(verdict)


def test_no_freeze_beside_observations_is_an_ordering_failure_not_an_unreadable_one():
    document = _put(_plan(), "analysis.frozen_at", None)
    _put(document, "observations.first_at", "2026-12-10")
    verdict = c.assess(document)
    assert verdict.verdict == c.REFUSED
    assert "threshold-recorded-after-observations" in _codes(verdict)
    assert "threshold-freeze-unreadable" not in _codes(verdict)


def test_with_no_observation_yet_a_readable_freeze_is_allowed():
    document = _put(_plan(), "observations.first_at", None)
    assert "threshold-recorded-after-observations" not in _codes(c.assess(document))


@pytest.mark.parametrize("move", [
    lambda document: _drop(document, "reference_control"),
    lambda document: _put(document, "reference_control.digest_unchanged", None),
    lambda document: _put(document, "reference_control.prompt_unchanged", None),
])
def test_a_plan_with_no_reference_control_is_refused(move):
    document = _plan()
    move(document)
    verdict = c.assess(document)
    assert verdict.verdict == c.REFUSED
    assert "no-reference-control" in _codes(verdict)


@pytest.mark.parametrize("field", ["reference_control.digest_unchanged",
                                   "reference_control.prompt_unchanged"])
def test_a_reference_control_declared_changed_is_refused(field):
    verdict = c.assess(_put(_plan(), field, False))
    assert verdict.verdict == c.REFUSED
    assert "reference-control-changed" in _codes(verdict)


def test_a_resume_condition_that_names_no_version_is_refused():
    document = _put(_plan(), "resume.condition",
                    "resume if everything looks compatible with the freeze")
    verdict = c.assess(document)
    assert verdict.verdict == c.REFUSED
    assert "resume-without-versions" in _codes(verdict)
    assert "resume.condition" in _where(verdict)


def test_a_resume_condition_that_names_one_frozen_version_is_enough():
    for named in ("plugin 0.0.1", "CLI 0.0.2", "example-model-1", "rev-7"):
        document = _put(_plan(), "resume.condition", f"resume only if {named} is the frozen one")
        assert c.assess(document).verdict == c.APPROVED, named


def test_the_declared_status_is_a_label_and_never_overrides_the_verdict():
    """A self-declaration is not evidence: neither word changes what the content earns."""
    for declared in ("approved", "incomplete"):
        filled = _put(_plan(), "_status", declared)
        assert c.assess(filled).verdict == c.APPROVED, declared
        broken = _put(_put(_plan(), "pilot.repository", None), "_status", declared)
        assert c.assess(broken).verdict == c.INCOMPLETE, declared


# --- the CLI: one verdict, one exit status -------------------------------------------------

def _cli(*argv):
    """Run the checker as the README says to run it, with `experiments/` as the working dir."""
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([EXPERIMENTS, REPO]))
    return subprocess.run([sys.executable, "-m", "te_harness.campaign_plan", *argv],
                          cwd=EXPERIMENTS, env=env, capture_output=True, text=True,
                          timeout=120)


def _written(tmp_path, document, name="plan.json"):
    path = tmp_path / name
    path.write_text(json.dumps(document), encoding="utf-8")
    return str(path)


def test_the_cli_exits_0_and_says_approved_for_a_plan_that_authorizes_the_execution(tmp_path):
    done = _cli(_written(tmp_path, _plan()))
    assert done.returncode == 0, (done.returncode, done.stdout, done.stderr)
    assert "approved" in done.stdout


def test_the_cli_exits_1_and_names_its_reasons_for_a_plan_that_authorizes_nothing(tmp_path):
    document = _put(_put(_plan(), "pilot.repository", None), "cap.amount_usd", 0)
    done = _cli(_written(tmp_path, document))
    assert done.returncode == 1, (done.returncode, done.stdout, done.stderr)
    assert "refused" in done.stdout
    assert "no paid model call" in done.stdout
    assert "missing-pilot-repository" in done.stdout and "pilot.repository" in done.stdout
    assert "bad-cap" in done.stdout


def test_the_cli_exits_2_for_a_document_that_is_not_a_plan(tmp_path):
    not_json = tmp_path / "plan.json"
    not_json.write_text("{not json", encoding="utf-8")
    array = tmp_path / "array.json"
    array.write_text("[1, 2, 3]", encoding="utf-8")
    other = tmp_path / "other.json"
    other.write_text(json.dumps({"schema": 99}), encoding="utf-8")
    for path in (str(not_json), str(array), str(other), str(tmp_path / "absent.json")):
        done = _cli(path)
        assert done.returncode == 2, (path, done.returncode, done.stdout, done.stderr)
        assert "!!" in done.stderr, (path, done.stderr)


def test_the_cli_reports_a_malformed_document_without_raising(tmp_path):
    not_json = tmp_path / "plan.json"
    not_json.write_text("{not json", encoding="utf-8")
    assert c.main([str(not_json)]) == 2


# --- the committed skeleton: nothing decided, nothing invented ----------------------------

def _skeleton():
    with open(PLAN, encoding="utf-8") as stream:
        return json.load(stream)


def test_the_committed_skeleton_authorizes_nothing():
    verdict = c.assess(_skeleton())
    assert verdict.verdict == c.REFUSED
    assert verdict.verdict not in c.AUTHORIZING
    assert {"no-cap", "no-resume-condition", "no-reference-control"} <= set(_codes(verdict))


def test_the_committed_skeleton_leaves_every_required_value_unset():
    document = _skeleton()
    assert document["_status"] == "incomplete"
    for field in c.FIELDS:
        if field.path == "_status":
            continue
        assert c.vacancy(c.read(document, field.path)), field.path


def test_the_committed_skeleton_invents_no_provider_model_repository_or_threshold():
    document = _skeleton()
    assert document["pilot"] == {"repository": None}
    assert document["effective"] == {"provider": None, "model": None}
    assert document["cap"]["amount_usd"] is None
    assert document["reference_control"]["digest_unchanged"] is None
    assert document["reference_control"]["prompt_unchanged"] is None
    assert not c.read(document, "analysis.resolution_margin")
    assert not c.read(document, "analysis.avoided_work_gain")


def test_the_skeleton_states_the_four_arms_and_seeds_of_the_frozen_workload():
    manifest_path = os.path.join(REPO, c.read(_skeleton(), "context.workload.manifest"))
    with open(manifest_path, encoding="utf-8") as stream:
        manifest = json.load(stream)
    assert c.read(_skeleton(), "context.workload.total_tasks") == manifest["total_tasks"] == 277
    assert c.read(_skeleton(), "context.workload.arms") == manifest["arms"]
    assert c.read(_skeleton(), "context.workload.seeds") == manifest["seeds"]


def test_every_fact_the_skeleton_quotes_is_in_the_tree_where_it_says_it_is():
    """A quoted cap is worth nothing unless a reader can open the file and read the words."""
    for cap in c.read(_skeleton(), "context.existing_caps"):
        assert cap["amount_usd"] == 50
        for source in cap["sources"]:
            path = os.path.join(REPO, source["path"])
            assert os.path.isfile(path), source["path"]
            with open(path, encoding="utf-8") as stream:
                text = stream.read()
            assert source["wording"] in text, source["path"]
            assert "50" in source["wording"], source["path"]


# --- the judgement stays offline, and the schema stays data -------------------------------

FORBIDDEN_ATTRIBUTES = {"now", "today", "utcnow", "fromtimestamp", "time", "monotonic",
                        "perf_counter", "environ", "getenv", "urlopen", "connect", "socket"}


def test_the_module_imports_the_standard_library_only_and_never_asks_the_clock():
    source = open(os.path.join(EXPERIMENTS, "te_harness", "campaign_plan.py"),
                  encoding="utf-8").read()
    tree = ast.parse(source)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            imported.add((node.module or "").split(".")[0])
    assert imported <= set(sys.stdlib_module_names), imported - set(sys.stdlib_module_names)
    for name in ("socket", "ssl", "http", "urllib", "requests", "asyncio", "subprocess"):
        assert name not in imported, name
    touched = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
    assert not touched & FORBIDDEN_ATTRIBUTES, touched & FORBIDDEN_ATTRIBUTES


def test_one_more_field_entry_is_all_a_new_required_value_needs(monkeypatch):
    monkeypatch.setattr(c, "FIELDS", c.FIELDS + (c.Field("pilot.note", "a note on the pilot"),))
    verdict = c.assess(_plan())
    assert verdict.verdict == c.INCOMPLETE
    assert "pilot.note" in _where(verdict)


def test_one_more_version_entry_widens_what_a_resume_may_name(monkeypatch):
    monkeypatch.setattr(c, "FIELDS", c.FIELDS + (c.Field("versions.grader", "the grader version",
                                                        group="version"),))
    document = _put(_plan(), "versions.grader", "3.0.0")
    _put(document, "resume.condition", "resume only if the grader 3.0.0 is the frozen one")
    assert c.assess(document).verdict == c.APPROVED


# --- the page: every field, every code, and the seam it does not close yet ----------------

def test_the_readme_names_every_field_the_checker_requires():
    text = open(PAGE, encoding="utf-8").read()
    for field in c.FIELDS:
        assert field.path in text, field.path


def test_the_readme_names_every_code_the_checker_can_return():
    text = open(PAGE, encoding="utf-8").read()
    for field in c.FIELDS:
        assert field.code in text, field.code
    for check in c.CHECKS:
        assert check.code in text, check.code


def test_the_readme_names_the_four_verdicts_and_says_a_gap_authorizes_nothing():
    text = open(PAGE, encoding="utf-8").read()
    for verdict in c.VERDICTS:
        assert verdict in text, verdict
    assert "n'autorise rien" in text
    assert "aucun appel modèle payant" in text.lower()


def test_the_page_names_the_spec_sentence_the_package_answers():
    """#151 asks for "un plan chiffré"; this package is that deliverable, not an engine.

    The quote is a known-good literal from the issue body, so a page that paraphrased it into a
    softer promise would fail here. The sentence it belongs to is the one the frame repeats
    ("Livrable préalable à toute exécution réelle").
    """
    text = " ".join(open(PAGE, encoding="utf-8").read().split())
    assert "Livrable préalable à toute exécution réelle" in text
    assert ("un plan chiffré désignant le dépôt pilote, le fournisseur et le modèle effectifs, "
            "leurs versions, les paramètres de génération et de tentative, les seuils et la "
            "méthode d'analyse, le plafond de consommation et les conditions d'arrêt/reprise"
            ) in text
    assert "Aucun nouveau moteur ni infrastructure de test propre à cette issue" in text


def _rows(text, header_needle):
    """The rows of the one table whose header carries `header_needle`, as cell lists."""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.startswith("|") and header_needle in line:
            header = [cell.strip() for cell in line.strip().strip("|").split("|")]
            rows, cursor = [], index + 2
            while cursor < len(lines) and lines[cursor].startswith("|"):
                rows.append([cell.strip() for cell in lines[cursor].strip().strip("|").split("|")])
                cursor += 1
            return header, rows
    raise AssertionError(f"no table whose header carries {header_needle!r}")


def test_every_field_and_rule_the_package_keeps_names_the_spec_sentence_it_traces_to():
    """The rule this page states: a line without a #151 sentence in the next column does not stay.

    Trimming is only credible if what remains says where it came from, so both tables are read
    cell by cell: the field/rule name has to be there, and so does its source.
    """
    text = open(PAGE, encoding="utf-8").read()
    header, rows = _rows(text, "pourquoi le figer avant le premier appel")
    source = header.index("source #151")
    assert [row[0].strip("`") for row in rows] == [field.path for field in c.FIELDS]
    for row in rows:
        assert row[source].strip() and row[source].strip() != "—", row[0]
        assert "«" in row[source], f"{row[0]} names no #151 sentence"
    header, rows = _rows(text, "ce qui le déclenche")
    source = header.index("source #151")
    assert [row[0].strip("`") for row in rows] == [check.code for check in c.CHECKS]
    for row in rows:
        assert "«" in row[source], f"{row[0]} names no #151 sentence"


def test_the_readme_says_the_values_are_the_maintainers_to_decide():
    text = open(PAGE, encoding="utf-8").read()
    assert "à déterminer par le mainteneur" in text
    assert "la spec ne les fournit pas" in text


def test_the_readme_says_which_entry_points_consult_the_plan():
    """#157 wired the three of them: a page still saying "not yet" would be the stale claim."""
    text = " ".join(open(PAGE, encoding="utf-8").read().split()).lower()
    assert "le lanceur ne consulte pas encore ce plan" not in text
    assert "consultent ce plan depuis #157" in text
    for surface in ("run_experiment.load_runner", "sweep_plan.py", "main_sweep.sh"):
        assert surface.lower() in text, surface


def test_the_cli_defaults_to_the_committed_skeleton_and_exits_1():
    done = _cli()
    assert done.returncode == 1, (done.returncode, done.stdout, done.stderr)
    assert "refused" in done.stdout
    assert "plan.json" in done.stdout


# --- #157: an estimate, an exploitable scope, and an execution that matches them ----------
# A cap alone is not a plan (#157): it says what the run may not exceed, not what it costs or
# what it covers. The three blocks below are the ones the ticket names -- the consumption
# estimate, the pilot scope (frozen order, four arms, seed 0, one conversation per task with
# no retry) -- and the conformance question the launchers ask before a cell exists.

def test_a_plan_without_a_consumption_estimate_authorizes_nothing():
    """A cap bounds a spend; an estimate states it. #157 requires both."""
    for path in ("estimate.task_runs", "estimate.usd"):
        verdict = c.assess(_drop(_plan(), path))
        assert verdict.verdict == c.INCOMPLETE, path
        assert path in _where(verdict), path


def test_a_plan_without_an_exploitable_scope_authorizes_nothing():
    for path in ("scope.arms", "scope.seeds", "scope.conversations_per_task", "scope.order"):
        verdict = c.assess(_drop(_plan(), path))
        assert verdict.verdict == c.INCOMPLETE, path
        assert path in _where(verdict), path


@pytest.mark.parametrize("estimate", [
    {"task_runs": 0, "usd": 12.0},
    {"task_runs": -3, "usd": 12.0},
    {"task_runs": True, "usd": 12.0},
    {"task_runs": "4", "usd": 12.0},
    {"task_runs": 4, "usd": 0},
    {"task_runs": 4, "usd": -1.0},
    {"task_runs": 4, "usd": float("inf")},
    {"task_runs": 4, "usd": float("nan")},
])
def test_an_estimate_that_is_zero_negative_boolean_or_nonfinite_is_refused(estimate):
    verdict = c.assess(_put(_plan(), "estimate", estimate))
    assert verdict.verdict == c.REFUSED
    assert "bad-estimate" in _codes(verdict)


def test_an_estimate_that_overflows_to_infinity_is_refused(tmp_path):
    """The same JSON hazard the cap has: `1e309` is `inf`, and `inf` is not a budget."""
    document = _plan()
    document["estimate"]["usd"] = float("inf")
    raw = json.dumps(document).replace('"usd": Infinity', '"usd": 1e309')
    path = tmp_path / "plan.json"
    path.write_text(raw, encoding="utf-8")
    assert c.main([str(path)]) == 1


def test_a_scope_that_is_not_the_four_arms_in_frozen_order_authorizes_nothing():
    """`four-arms` is one preset, in comparison order: a plan covering three is another plan."""
    for arms in (["baseline", "inject-only", "code-memory-only"],
                 ["code-memory-only", "baseline", "inject-only", "code-memory-microskills"]):
        verdict = c.assess(_put(_plan(), "scope.arms", arms))
        assert verdict.verdict == c.REFUSED, arms
        assert "scope-not-four-arms" in _codes(verdict), arms


def test_a_scope_that_is_not_seed_zero_authorizes_nothing():
    """One seed, the first one. Three seeds are the campaign, and #160 owns its values."""
    for seeds in ([1], [0, 1, 2], [2]):
        verdict = c.assess(_put(_plan(), "scope.seeds", seeds))
        assert verdict.verdict == c.REFUSED, seeds
        assert "scope-not-seed-zero" in _codes(verdict), seeds
    # An EMPTY scope is a gap, not a refusal: nothing was decided, so nothing is contradicted.
    verdict = c.assess(_put(_plan(), "scope.seeds", []))
    assert verdict.verdict == c.INCOMPLETE
    assert "scope.seeds" in _where(verdict)


def test_a_scope_that_runs_more_than_one_conversation_per_task_is_refused():
    """#154's comparative protocol: one task, one finished conversation, no retry."""
    for value in (2, 0, -1, True, "1"):
        verdict = c.assess(_put(_plan(), "scope.conversations_per_task", value))
        assert verdict.verdict == c.REFUSED, value
        assert "scope-not-one-conversation" in _codes(verdict), value


def test_a_frozen_order_that_does_not_name_the_declared_cells_is_refused():
    """The order is executable data: it must be the arms x the pilot x the seeds, in order."""
    moves = (
        # one arm missing
        [{"arm": a, "repository": "example/project", "seed": 0}
         for a in ("baseline", "inject-only", "code-memory-only")],
        # another repository
        [{"arm": "baseline", "repository": "other/project", "seed": 0}],
        # another seed
        [{"arm": "baseline", "repository": "example/project", "seed": 1}],
        # an arm the plan does not declare
        [{"arm": "spiral-only", "repository": "example/project", "seed": 0}],
        # the right cells, in a different order
        [{"arm": a, "repository": "example/project", "seed": 0}
         for a in ("code-memory-microskills", "code-memory-only", "inject-only", "baseline")],
    )
    for order in moves:
        verdict = c.assess(_put(_plan(), "scope.order", order))
        assert verdict.verdict == c.REFUSED, order
        assert "scope-order-mismatch" in _codes(verdict), order


def test_the_frozen_four_arms_are_the_benchmark_registry_s_own():
    """One vocabulary: the plan's scope cannot drift from the arms the driver runs."""
    from te_bench import mechanism_arms

    assert c.FOUR_ARMS == tuple(mechanism_arms.FOUR_ARMS)
    assert c.CONVERSATIONS_PER_TASK == 1
    assert tuple(c.PILOT_SEEDS) == (0,)


# --- the execution must match the plan it was authorized by ------------------------------

def test_an_execution_outside_the_validated_scope_is_refused(tmp_path):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(_plan()), encoding="utf-8")
    with pytest.raises(c.PlanRefused) as refused:
        c.require(str(path), arms=["spiral-only"], seeds=[0],
                  repository="example/project", conversations=1, plugin="0.0.1")
    assert refused.value.code == "plan-scope-mismatch"
    assert "spiral-only" in str(refused.value)


@pytest.mark.parametrize("requested, code", [
    ({"arms": ["baseline"], "repository": "other/project"}, "plan-scope-mismatch"),
    ({"arms": ["baseline"], "seeds": [1]}, "plan-scope-mismatch"),
    ({"arms": ["baseline"], "conversations": 2}, "plan-scope-mismatch"),
    ({"arms": ["baseline"], "plugin": "9.9.9"}, "plan-scope-mismatch"),
])
def test_each_requested_fact_that_disagrees_with_the_plan_refuses_the_execution(
        tmp_path, requested, code):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(_plan()), encoding="utf-8")
    request = dict(arms=[], seeds=[], repository="", conversations=None, plugin="0.0.1")
    request.update(requested)
    with pytest.raises(c.PlanRefused) as refused:
        c.require(str(path), **request)
    assert refused.value.code == code


def test_the_scope_the_plan_names_is_what_an_execution_inside_it_gets(tmp_path):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(_plan()), encoding="utf-8")
    verdict = c.require(str(path), arms=["baseline", "code-memory-only"], seeds=[0],
                        repository="example/project", conversations=1, plugin="0.0.1")
    assert verdict.verdict == c.APPROVED


def test_a_plan_may_state_that_its_lane_has_no_plugin(tmp_path):
    """#154's lane runs "sans exiger le plugin": the plan says so and no manifest is read.

    `NO_PLUGIN` is one word in two modules -- `te_bench/comparative.py` states it for the
    historical lane, and a plan states it in `versions.plugin` -- because a plan forced to name
    a version could not describe a lane that installs none, and the lane cannot be changed to
    match the document.
    """
    from te_bench import comparative

    assert c.NO_PLUGIN == comparative.PLUGIN
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(_put(_plan(), "versions.plugin", c.NO_PLUGIN)), encoding="utf-8")
    verdict = c.require(str(path), arms=["baseline"], seeds=[0], repository="example/project",
                        conversations=1, plugin=c.NO_PLUGIN)
    assert verdict.verdict == c.APPROVED


def test_a_plan_naming_a_version_does_not_conform_to_the_lane_without_one(tmp_path):
    """A version in `versions.plugin` describes a lane that installs it -- this lane installs
    none."""
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(_plan()), encoding="utf-8")
    with pytest.raises(c.PlanRefused) as refused:
        c.require(str(path), arms=["baseline"], seeds=[0], repository="example/project",
                  conversations=1, plugin=c.NO_PLUGIN)
    assert refused.value.code == "plan-scope-mismatch"
    assert "versions.plugin is '0.0.1'" in str(refused.value)
    assert "has no plugin" in str(refused.value), \
        "the refusal is about the LANE, not about what this checkout builds"


def test_a_lane_that_builds_the_plugin_refuses_when_its_manifest_cannot_be_read(tmp_path,
                                                                              monkeypatch):
    """The other half, unchanged: a plugin lane that cannot name its version authorizes nothing.

    The manifest is the one file a test cannot make unreadable without touching the checkout, so
    the read itself is stubbed -- `plugin_version` is a function precisely so that a lane can
    state its version instead of being measured by a file it may not even have.
    """
    monkeypatch.setattr(c, "plugin_version", lambda: "")
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(_plan()), encoding="utf-8")
    with pytest.raises(c.PlanRefused) as refused:
        c.require(str(path), arms=["baseline"], seeds=[0], repository="example/project",
                  conversations=1)
    assert refused.value.code == "plan-scope-mismatch"
    assert "cannot say which plugin version" in str(refused.value)


def test_a_missing_or_unapproved_plan_stops_an_execution_before_it_starts(tmp_path):
    """The launcher's question: may this cell run? No document, no answer, no run."""
    with pytest.raises(c.PlanRefused) as missing:
        c.require(str(tmp_path / "absent.json"))
    assert missing.value.code == "plan-malformed"

    skeleton = _put(_plan(), "pilot.repository", None)
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(skeleton), encoding="utf-8")
    with pytest.raises(c.PlanRefused) as refused:
        c.require(str(path))
    assert refused.value.code == "plan-incomplete"

    infinite = _plan()
    infinite["cap"]["amount_usd"] = 12.0
    path = tmp_path / "infinite.json"
    path.write_text(json.dumps(infinite).replace('"amount_usd": 12.0',
                                                  '"amount_usd": 1e309'), encoding="utf-8")
    with pytest.raises(c.PlanRefused) as refused:
        c.require(str(path))
    assert refused.value.code == "plan-refused"


def test_the_committed_skeleton_authorizes_no_execution_at_all():
    """#160 owns the values; until they exist, the driver is refused by this document."""
    with pytest.raises(c.PlanRefused) as refused:
        c.require(PLAN)
    assert refused.value.code.startswith("plan-")


def test_the_command_line_refuses_a_scope_the_plan_does_not_cover(tmp_path):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(_plan()), encoding="utf-8")
    covered = c.main([str(path), "--arms", "baseline", "--seeds", "0",
                      "--repository", "example/project", "--conversations", "1"])
    assert covered == 0, covered
    outside = c.main([str(path), "--arms", "spiral-only"])
    assert outside == 1, outside


def test_the_command_line_takes_every_repository_a_sweep_would_run(tmp_path, capsys):
    """`main_sweep.sh` hands the gate the sweep's own list, not one name per invocation.

    `--repository` was declared single-valued, so a sweep over two repositories exited 2 on a
    usage error -- the status that means "this file is not a plan" -- instead of the
    `plan-scope-mismatch` this check exists to print, and a `DRYRUN=1` sweep (whose gate is
    `--report-only`) swallowed that into a clean exit. The one-repository call is the driver's
    and stays as it was.
    """
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(_plan()), encoding="utf-8")
    assert c.main([str(path), "--arms", "baseline", "--seeds", "0",
                   "--repository", "example/project"]) == 0
    capsys.readouterr()
    assert c.main([str(path), "--arms", "baseline", "--seeds", "0",
                   "--repository", "example/project", "other/project"]) == 1
    outside = capsys.readouterr().err
    assert "unrecognized arguments" not in outside, outside
    assert "other/project" in outside, outside
    assert "is not the plan's pilot repository" in outside, outside
