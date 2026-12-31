"""The five-arm Vibe pre-execution plan (#284/#286): "no paid model call without a validated
plan", executed on the Vibe benchmark.

The historical four-arm controller (`test_campaign_plan.py`) guards #151's plan; these tests
guard #286's: a VERSIONED, OFFLINE-VERIFIABLE plan for the five-arm Vibe benchmark, accepted
by the same controller pattern. The historical manifests and attestations are preserved --
this suite never touches `campaign_plan.py` or its fixtures.

The fixture plan is written by hand with obviously synthetic values (``example/project``,
``example-model-1``, a synthetic two-repository manifest written to ``tmp_path``). It is
deliberately *not* derived from the schema: a fixture built out of ``FIELDS`` could never
disagree with it, so it would approve a document whose field list had quietly grown. The pilot
repository, the SHAs, the provider, the model and every threshold are the maintainer's to
decide; nothing here decides them. A separate test opens the REAL #136 candidate manifest and
pins the workload arithmetic (277 tasks, six repositories, 4155 cells, 90 series) against it.

Every refusal is demonstrated with fixtures and no spend: no Docker, no network, no model.
"""
import json
import os
import subprocess
import sys

import pytest

EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(EXPERIMENTS)
if EXPERIMENTS not in sys.path:
    sys.path.insert(0, EXPERIMENTS)

from te_harness import vibe_arms                          # noqa: E402
from te_harness import vibe_campaign_plan as c            # noqa: E402

PACKAGE = os.path.join(REPO, "docs", "benchmark", "campaign-plan-284")
PLAN = os.path.join(PACKAGE, "plan.json")
REAL_MANIFEST = vibe_arms.WORKLOAD_MANIFEST

MICROSOFT_SHA = "a" * 40
FORK_SHA = "b" * 40


# --- fixtures -----------------------------------------------------------------------------

def _write_manifest(tmp_path, repos=(("example/project", ("task-1", "task-2", "task-3")),
                                      ("example/other", ("task-a", "task-b"))),
                    seeds=(0, 1, 2)):
    """A synthetic #136-shaped manifest: sequences of repos, each with ordered tasks."""
    manifest = {
        "schema_version": 1,
        "status": "candidate_not_execution_authorized",
        "seeds": list(seeds),
        "arms": ["baseline", "inject-only", "code-memory-only", "code-memory-microskills"],
        "sequences": [
            {"repo": repo,
             "task_count": len(tasks),
             "tasks": [{"instance_id": tid, "repo": repo, "position": i + 1}
                       for i, tid in enumerate(tasks)]}
            for repo, tasks in repos
        ],
    }
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return str(path), manifest


def _plan(manifest_path, pilot="example/project", seeds=(0,)):
    """A complete, coherent Vibe plan whose every value is invented here and nowhere else."""
    repos = (("example/project", ("task-1", "task-2", "task-3")),
             ("example/other", ("task-a", "task-b")))
    if seeds == (0,):
        scoped_repos = tuple((r, t) for r, t in repos if r == pilot)
    else:
        scoped_repos = repos
    order = [{"arm": arm, "repository": repo, "instance_id": tid, "seed": seed}
             for seed in seeds
             for repo, tasks in scoped_repos
             for arm in vibe_arms.VIBE_ARMS
             for tid in tasks]
    return {
        "schema": 1,
        "_status": "approved",
        "benchmark": "vibe-five-arm",
        "pilot": {"repository": pilot},
        "workload": {
            "manifest": manifest_path,
            "total_tasks": 5,
            "repositories": 2,
            "seeds": [0, 1, 2],
        },
        "versions": {
            "microsoft_sha": MICROSOFT_SHA,
            "fork_sha": FORK_SHA,
            "vibe": "3.2.1",
            "model": "example-model-1",
            "provider": "example-provider",
            "image_digests": ["sha256:" + "c" * 64],
        },
        "effective": {"provider": "example-provider", "model": "example-model-1"},
        "parameters": {
            "generation": {"temperature": 0.0, "max_tokens": 8192},
            "attempt": {"max_attempts": 1},
        },
        "analysis": {
            "resolution_margin": 0.02,
            "avoided_work_gain": 0.10,
            "method": "paired per task and seed, interval reported, judge blind to arm",
            "frozen_at": "2026-12-11",
        },
        "observations": {"first_at": None},
        "grading": {"profile": "official"},
        "cap": {"amount_usd": 12.0},
        "estimate": {"task_runs": len(order), "usd": 12.0},
        "stop": {"conditions": ["stop at the cap"]},
        "resume": {"condition": f"resume only if the fork {FORK_SHA} and the Microsoft SHA "
                                f"{MICROSOFT_SHA} are the frozen ones"},
        "accord": {
            "reference": "maintainer-accord-2026-12-11",
            "frozen_at": "2026-12-11",
            "plan_sha256": "d" * 64,
        },
        "reference_control": {
            "description": "the existing digest and prompt, byte-identical",
            "digest_unchanged": True,
            "prompt_unchanged": True,
        },
        "arms": {
            "A": {"provenance": "fork", "sha": FORK_SHA},
            "B": {"provenance": "microsoft", "sha": MICROSOFT_SHA},
            "C": {"provenance": "fork", "sha": FORK_SHA},
            "D": {"provenance": "fork", "sha": FORK_SHA},
            "E": {"provenance": "fork", "sha": FORK_SHA},
        },
        "scope": {
            "arms": list(vibe_arms.VIBE_ARMS),
            "seeds": list(seeds),
            "conversations_per_task": 1,
            "order": order,
        },
    }


def _node(document, path, create=False):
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
    return [finding.where for finding in verdict.findings]


def _codes(verdict):
    return [finding.code for finding in verdict.findings]


# --- a gap authorizes nothing -------------------------------------------------------------

def test_a_document_with_no_value_at_all_authorizes_nothing():
    verdict = c.assess({})
    assert verdict.verdict == c.REFUSED
    assert verdict.verdict not in c.AUTHORIZING
    assert {"no-cap", "no-resume-condition", "no-reference-control"} <= set(_codes(verdict))


def test_a_complete_coherent_pilot_plan_is_approved(tmp_path):
    path, _ = _write_manifest(tmp_path)
    verdict = c.assess(_plan(path))
    assert verdict.verdict == c.APPROVED, _codes(verdict)
    assert verdict.findings == ()


def test_a_complete_coherent_campaign_plan_is_approved(tmp_path):
    path, _ = _write_manifest(tmp_path)
    verdict = c.assess(_plan(path, seeds=(0, 1, 2)))
    assert verdict.verdict == c.APPROVED, _codes(verdict)


def test_a_null_required_field_is_incomplete_and_the_finding_names_that_field(tmp_path):
    path, _ = _write_manifest(tmp_path)
    verdict = c.assess(_put(_plan(path), "pilot.repository", None))
    assert verdict.verdict == c.INCOMPLETE
    assert "pilot.repository" in _where(verdict)
    assert "missing-pilot-repository" in _codes(verdict)


def test_a_placeholder_value_is_not_a_decision(tmp_path):
    path, _ = _write_manifest(tmp_path)
    verdict = c.assess(_put(_plan(path), "effective.provider", "TBD"))
    assert verdict.verdict == c.INCOMPLETE
    assert "effective.provider" in _where(verdict)


def test_every_declared_field_is_required(tmp_path):
    path, _ = _write_manifest(tmp_path)
    for field in c.FIELDS:
        verdict = c.assess(_put(_plan(path), field.path, None))
        assert verdict.verdict != c.APPROVED, field.path
        assert field.path in _where(verdict), field.path


def test_a_refusal_wins_over_a_gap(tmp_path):
    path, _ = _write_manifest(tmp_path)
    document = _put(_plan(path), "pilot.repository", None)   # a gap
    _put(document, "cap.amount_usd", 0)                       # a refusal
    verdict = c.assess(document)
    assert verdict.verdict == c.REFUSED
    assert "bad-cap" in _codes(verdict)
    assert "pilot.repository" in _where(verdict)


# --- the arm set: exactly A..E, in order ---------------------------------------------------

def test_a_scope_that_is_not_the_five_arms_in_frozen_order_authorizes_nothing(tmp_path):
    path, _ = _write_manifest(tmp_path)
    for arms in (["A", "B", "C", "D"],                          # four arms: the historical set
                 ["B", "A", "C", "D", "E"],                      # right set, wrong order
                 ["A", "B", "C", "D", "E", "F"],                 # a sixth arm
                 ["baseline", "inject-only", "code-memory-only", # registry names, not letters
                  "code-memory-microskills", "microsoft"]):
        verdict = c.assess(_put(_plan(path), "scope.arms", arms))
        assert verdict.verdict == c.REFUSED, arms
        assert "scope-not-five-arms" in _codes(verdict), arms


@pytest.mark.parametrize("forbidden", ["Pi", "pi", "PI"])
def test_a_plan_that_names_pi_is_refused_by_name(tmp_path, forbidden):
    path, _ = _write_manifest(tmp_path)
    verdict = c.assess(_put(_plan(path), "scope.arms",
                            ["A", "B", "C", "D", forbidden]))
    assert verdict.verdict == c.REFUSED
    assert "forbidden-arm" in _codes(verdict) or "scope-not-five-arms" in _codes(verdict)


def test_the_benchmark_field_must_name_the_vibe_five_arm_benchmark(tmp_path):
    path, _ = _write_manifest(tmp_path)
    verdict = c.assess(_put(_plan(path), "benchmark", "code-memory-four-arm"))
    assert verdict.verdict == c.REFUSED
    assert "benchmark-not-vibe" in _codes(verdict)


# --- seeds: pilot is [0], campaign is [0,1,2] ----------------------------------------------

def test_a_scope_with_invalid_seeds_authorizes_nothing(tmp_path):
    path, _ = _write_manifest(tmp_path)
    for seeds in ([1], [2], [0, 1], [1, 2], [0, 1, 2, 3]):
        verdict = c.assess(_put(_plan(path), "scope.seeds", seeds))
        assert verdict.verdict == c.REFUSED, seeds
        assert "scope-not-valid-seeds" in _codes(verdict), seeds


def test_an_empty_seed_scope_is_a_gap_not_a_refusal(tmp_path):
    path, _ = _write_manifest(tmp_path)
    verdict = c.assess(_put(_plan(path), "scope.seeds", []))
    assert verdict.verdict == c.INCOMPLETE
    assert "scope.seeds" in _where(verdict)


def test_more_than_one_conversation_per_task_is_refused(tmp_path):
    path, _ = _write_manifest(tmp_path)
    for value in (2, 0, -1, True, "1"):
        verdict = c.assess(_put(_plan(path), "scope.conversations_per_task", value))
        assert verdict.verdict == c.REFUSED, value
        assert "scope-not-one-conversation" in _codes(verdict), value


# --- the two SHAs: pinned, distinct, and B is not substituted ------------------------------

@pytest.mark.parametrize("path,value", [
    ("versions.microsoft_sha", "main"),              # a branch name is not a pin
    ("versions.microsoft_sha", "abc123"),            # a short SHA is not a pin
    ("versions.microsoft_sha", "A" * 40),            # uppercase is not lowercase hex
    ("versions.fork_sha", "main"),
    ("versions.fork_sha", "xyz" + "0" * 37),         # non-hex characters
])
def test_a_sha_that_is_not_pinned_to_40_lowercase_hex_is_refused(tmp_path, path, value):
    manifest, _ = _write_manifest(tmp_path)
    verdict = c.assess(_put(_plan(manifest), path, value))
    assert verdict.verdict == c.REFUSED
    assert "sha-not-pinned" in _codes(verdict)


def test_the_same_sha_for_microsoft_and_fork_is_refused(tmp_path):
    """B is the Microsoft witness: if both SHAs are equal, B is not a witness at all."""
    path, _ = _write_manifest(tmp_path)
    verdict = c.assess(_put(_plan(path), "versions.fork_sha", MICROSOFT_SHA))
    assert verdict.verdict == c.REFUSED
    assert "arm-substitution" in _codes(verdict)


def test_loading_the_fork_sha_for_arm_b_is_a_substitution(tmp_path):
    """The one substitution #284 names: C relabeled as B. The fork SHA on B refuses the plan."""
    path, _ = _write_manifest(tmp_path)
    document = _plan(path)
    document["arms"]["B"]["sha"] = FORK_SHA
    verdict = c.assess(document)
    assert verdict.verdict == c.REFUSED
    assert "arm-substitution" in _codes(verdict)
    assert "B" in " ".join(verdict.reasons)


def test_loading_the_microsoft_sha_for_a_fork_arm_is_a_substitution(tmp_path):
    path, _ = _write_manifest(tmp_path)
    document = _plan(path)
    document["arms"]["C"]["sha"] = MICROSOFT_SHA
    verdict = c.assess(document)
    assert verdict.verdict == c.REFUSED
    assert "arm-substitution" in _codes(verdict)


def test_a_wrong_provenance_declaration_for_arm_b_is_a_substitution(tmp_path):
    path, _ = _write_manifest(tmp_path)
    document = _plan(path)
    document["arms"]["B"]["provenance"] = "fork"
    verdict = c.assess(document)
    assert verdict.verdict == c.REFUSED
    assert "arm-substitution" in _codes(verdict)


# --- the workload correspondence with #136 -------------------------------------------------

def test_a_workload_that_disagrees_with_the_manifest_is_refused(tmp_path):
    path, _ = _write_manifest(tmp_path)
    verdict = c.assess(_put(_plan(path), "workload.total_tasks", 999))
    assert verdict.verdict == c.REFUSED
    assert "workload-mismatch" in _codes(verdict)


def test_a_workload_with_the_wrong_repository_count_is_refused(tmp_path):
    path, _ = _write_manifest(tmp_path)
    verdict = c.assess(_put(_plan(path), "workload.repositories", 99))
    assert verdict.verdict == c.REFUSED
    assert "workload-mismatch" in _codes(verdict)


def test_a_manifest_that_cannot_be_read_is_refused(tmp_path):
    path, _ = _write_manifest(tmp_path)
    verdict = c.assess(_put(_plan(path), "workload.manifest",
                            str(tmp_path / "absent.json")))
    assert verdict.verdict == c.REFUSED
    assert "workload-mismatch" in _codes(verdict)


def test_the_real_136_manifest_pins_the_campaign_arithmetic():
    """The freeze #284 attaches to: 277 tasks, six repositories, seeds 0/1/2.

    This test opens the REAL candidate manifest -- the one document in the suite that reads
    from the checkout rather than from a fixture -- and pins the derived counts against it.
    """
    manifest = c.load_workload_manifest(REAL_MANIFEST)
    assert c.workload_tasks(manifest) == 277
    assert len(manifest["sequences"]) == 6
    assert tuple(manifest["seeds"]) == (0, 1, 2)
    assert vibe_arms.CAMPAIGN_TASKS == 277
    assert vibe_arms.CAMPAIGN_REPOS == 6
    assert vibe_arms.CAMPAIGN_CELLS == 277 * 5 * 3 == 4155
    assert vibe_arms.CAMPAIGN_SERIES == 6 * 5 * 3 == 90


def test_the_real_136_manifest_first_task_is_django_7530():
    """The spec names django__django-7530 as the official negative-control failure."""
    manifest = c.load_workload_manifest(REAL_MANIFEST)
    repos = c.workload_repositories(manifest)
    first_repo, first_tasks = repos[0]
    assert first_repo == "django/django"
    assert first_tasks[0] == "django__django-7530"


# --- the frozen order: no omission, no duplicate, no permutation ---------------------------

def test_a_frozen_order_with_a_duplicate_cell_is_refused(tmp_path):
    path, _ = _write_manifest(tmp_path)
    document = _plan(path)
    document["scope"]["order"].append(document["scope"]["order"][0])
    verdict = c.assess(document)
    assert verdict.verdict == c.REFUSED
    assert "scope-order-mismatch" in _codes(verdict)
    assert "duplicate" in " ".join(verdict.reasons)


def test_a_frozen_order_with_an_omitted_cell_is_refused(tmp_path):
    path, _ = _write_manifest(tmp_path)
    document = _plan(path)
    document["scope"]["order"].pop()
    verdict = c.assess(document)
    assert verdict.verdict == c.REFUSED
    assert "scope-order-mismatch" in _codes(verdict)
    assert "omits" in " ".join(verdict.reasons)


def test_a_frozen_order_with_permuted_cells_is_refused(tmp_path):
    path, _ = _write_manifest(tmp_path)
    document = _plan(path)
    document["scope"]["order"].reverse()
    verdict = c.assess(document)
    assert verdict.verdict == c.REFUSED
    assert "scope-order-mismatch" in _codes(verdict)


def test_a_frozen_order_with_an_undeclared_cell_is_refused(tmp_path):
    path, _ = _write_manifest(tmp_path)
    document = _plan(path)
    document["scope"]["order"].append(
        {"arm": "A", "repository": "example/project", "instance_id": "task-999", "seed": 0})
    verdict = c.assess(document)
    assert verdict.verdict == c.REFUSED
    assert "scope-order-mismatch" in _codes(verdict)


# --- thresholds, freeze, accord ------------------------------------------------------------

@pytest.mark.parametrize("threshold", ["analysis.resolution_margin",
                                       "analysis.avoided_work_gain"])
def test_a_threshold_with_no_stated_analysis_method_is_inconsistent(tmp_path, threshold):
    path, _ = _write_manifest(tmp_path)
    document = _plan(path)
    _put(document, threshold, 0.05)
    _put(document, "analysis.method", None)
    verdict = c.assess(document)
    assert verdict.verdict == c.INCONSISTENT
    assert "threshold-without-method" in _codes(verdict)


def test_a_threshold_frozen_after_the_first_observation_is_refused(tmp_path):
    path, _ = _write_manifest(tmp_path)
    document = _plan(path)
    _put(document, "analysis.frozen_at", "2026-12-11")
    _put(document, "observations.first_at", "2026-12-10")
    verdict = c.assess(document)
    assert verdict.verdict == c.REFUSED
    assert "threshold-recorded-after-observations" in _codes(verdict)


def test_an_accord_frozen_after_the_first_observation_is_expired(tmp_path):
    path, _ = _write_manifest(tmp_path)
    document = _plan(path)
    _put(document, "accord.frozen_at", "2026-12-11")
    _put(document, "observations.first_at", "2026-12-10")
    verdict = c.assess(document)
    assert verdict.verdict == c.REFUSED
    assert "accord-expired" in _codes(verdict)


def test_an_unreadable_accord_date_is_refused(tmp_path):
    path, _ = _write_manifest(tmp_path)
    verdict = c.assess(_put(_plan(path), "accord.frozen_at", "the day we agreed"))
    assert verdict.verdict == c.REFUSED
    assert "accord-expired" in _codes(verdict)


# --- the grading profile: official or derived, named ---------------------------------------

def test_a_grading_profile_that_names_neither_official_nor_derived_is_refused(tmp_path):
    path, _ = _write_manifest(tmp_path)
    verdict = c.assess(_put(_plan(path), "grading.profile", "development"))
    assert verdict.verdict == c.REFUSED
    assert "grading-profile-unnamed" in _codes(verdict)


def test_the_derived_profile_is_accepted_when_named(tmp_path):
    """ADR-0007: the derived profile is a separate, identified profile -- not a promotion."""
    path, _ = _write_manifest(tmp_path)
    verdict = c.assess(_put(_plan(path), "grading.profile", "derived"))
    assert verdict.verdict == c.APPROVED, _codes(verdict)


# --- cap, estimate, reference control, resume ----------------------------------------------

@pytest.mark.parametrize("cap", [0, 0.0, -1, -0.01, "50", "500 USD", True,
                                 float("inf"), float("nan")])
def test_a_cap_that_is_zero_negative_or_not_a_number_is_refused(tmp_path, cap):
    path, _ = _write_manifest(tmp_path)
    verdict = c.assess(_put(_plan(path), "cap.amount_usd", cap))
    assert verdict.verdict == c.REFUSED
    assert "bad-cap" in _codes(verdict)


def test_the_absence_of_a_cap_is_a_refusal(tmp_path):
    path, _ = _write_manifest(tmp_path)
    verdict = c.assess(_put(_plan(path), "cap.amount_usd", None))
    assert verdict.verdict == c.REFUSED
    assert "no-cap" in _codes(verdict)


@pytest.mark.parametrize("estimate", [
    {"task_runs": 0, "usd": 12.0},
    {"task_runs": -3, "usd": 12.0},
    {"task_runs": True, "usd": 12.0},
    {"task_runs": 4, "usd": 0},
    {"task_runs": 4, "usd": -1.0},
    {"task_runs": 4, "usd": float("inf")},
])
def test_an_estimate_that_is_zero_negative_or_nonfinite_is_refused(tmp_path, estimate):
    path, _ = _write_manifest(tmp_path)
    verdict = c.assess(_put(_plan(path), "estimate", estimate))
    assert verdict.verdict == c.REFUSED
    assert "bad-estimate" in _codes(verdict)


def test_a_reference_control_that_has_moved_is_refused(tmp_path):
    path, _ = _write_manifest(tmp_path)
    verdict = c.assess(_put(_plan(path), "reference_control.digest_unchanged", False))
    assert verdict.verdict == c.REFUSED
    assert "reference-control-changed" in _codes(verdict)


def test_a_resume_condition_that_names_no_version_is_refused(tmp_path):
    path, _ = _write_manifest(tmp_path)
    verdict = c.assess(_put(_plan(path), "resume.condition", "resume when convenient"))
    assert verdict.verdict == c.REFUSED
    assert "resume-without-versions" in _codes(verdict)


# --- the execution must match the plan it was authorized by --------------------------------

def test_an_execution_outside_the_validated_scope_is_refused(tmp_path):
    path, _ = _write_manifest(tmp_path)
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(_plan(path)), encoding="utf-8")
    with pytest.raises(c.PlanRefused) as refused:
        c.require(str(plan_path), arms=["Pi"], seeds=[0],
                  repository="example/project", conversations=1)
    assert refused.value.code == "plan-scope-mismatch"


def test_an_execution_inside_the_validated_scope_is_approved(tmp_path):
    path, _ = _write_manifest(tmp_path)
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(_plan(path)), encoding="utf-8")
    verdict = c.require(str(plan_path), arms=["A", "B"], seeds=[0],
                        repository="example/project", conversations=1)
    assert verdict.verdict == c.APPROVED


def test_a_missing_or_unapproved_plan_stops_an_execution_before_it_starts(tmp_path):
    with pytest.raises(c.PlanRefused) as missing:
        c.require(str(tmp_path / "absent.json"))
    assert missing.value.code == "plan-malformed"

    path, _ = _write_manifest(tmp_path)
    skeleton = _put(_plan(path), "pilot.repository", None)
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(skeleton), encoding="utf-8")
    with pytest.raises(c.PlanRefused) as refused:
        c.require(str(plan_path))
    assert refused.value.code == "plan-incomplete"


# --- the arm model is one vocabulary --------------------------------------------------------

def test_the_five_arms_are_the_vibe_arm_model_s_own():
    """One vocabulary: the plan's scope cannot drift from the arms the benchmark runs."""
    assert c.VIBE_ARMS == vibe_arms.VIBE_ARMS == ("A", "B", "C", "D", "E")
    assert c.CONVERSATIONS_PER_TASK == 1
    assert tuple(c.PILOT_SEEDS) == (0,)
    assert tuple(c.CAMPAIGN_SEEDS) == (0, 1, 2)


def test_the_arm_model_derives_the_campaign_counts():
    assert vibe_arms.cell_count(277) == 4155
    assert vibe_arms.series_count(6) == 90
    assert vibe_arms.cell_count(40, seeds=(0,)) == 200   # one repo pilot: 40 tasks x 5 arms x 1


def test_arm_b_is_the_microsoft_witness_and_the_only_one():
    assert vibe_arms.arm_provenance("B") == "microsoft"
    for arm in ("A", "C", "D", "E"):
        assert vibe_arms.arm_provenance(arm) == "fork"
    assert vibe_arms.MICROSOFT_ARM == "B"
    assert vibe_arms.FORK_ARMS == ("C", "D", "E")


def test_pi_is_refused_by_the_arm_model():
    with pytest.raises(vibe_arms.VibeArmRefusal) as refused:
        vibe_arms.require_known_arm("Pi")
    assert refused.value.code == "forbidden-arm"


def test_an_unknown_arm_is_refused_by_the_arm_model():
    with pytest.raises(vibe_arms.VibeArmRefusal) as refused:
        vibe_arms.require_known_arm("F")
    assert refused.value.code == "unknown-arm"


def test_the_registry_map_names_no_registry_arm_for_b():
    """B has no counterpart in the historical four: mapping it would be the substitution."""
    assert vibe_arms.ARM_REGISTRY_MAP["B"] is None
    assert vibe_arms.ARM_REGISTRY_MAP["A"] == "baseline"
    assert vibe_arms.ARM_REGISTRY_MAP["C"] == "inject-only"
    assert vibe_arms.ARM_REGISTRY_MAP["D"] == "code-memory-only"
    assert vibe_arms.ARM_REGISTRY_MAP["E"] == "code-memory-microskills"


# --- the committed skeleton states only verifiable facts ------------------------------------

def test_the_committed_skeleton_is_incomplete_and_authorizes_nothing():
    """The skeleton under docs/benchmark/campaign-plan-284/ carries `incomplete` for its
    reader while this check reads `refused`, because three of the values it lacks are refusals
    rather than gaps. Both say the one thing that matters: this document authorizes no paid
    model call."""
    if not os.path.exists(PLAN):
        pytest.skip("skeleton not yet committed")
    verdict = c.assess(c.load(PLAN))
    assert verdict.verdict != c.APPROVED
    assert verdict.verdict not in c.AUTHORIZING


def test_the_cli_reads_the_skeleton_and_exits_nonzero():
    if not os.path.exists(PLAN):
        pytest.skip("skeleton not yet committed")
    env = dict(os.environ)
    env["PYTHONPATH"] = EXPERIMENTS + os.pathsep + REPO
    result = subprocess.run(
        [sys.executable, "-m", "te_harness.vibe_campaign_plan", PLAN],
        capture_output=True, text=True, env=env, cwd=REPO)
    assert result.returncode == 1
    assert "authorizes nothing" in result.stdout
