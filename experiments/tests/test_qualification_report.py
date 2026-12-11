"""What the #159 report publishes, and what it refuses to publish.

The report's whole value is that a reader can tell a measurement from a hole, so these tests
assert the *shape* of every figure as well as its value: no bare zero may stand for "we did not
measure", and no development-marked row may enter an official aggregate.
"""
import json
import os

import pytest

from te_harness import four_arm_qualification as qualification
from te_harness import qualification_report as report

TRACE = "transcript.jsonl"


def _write(path, document):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with open(str(path), "w", encoding="utf-8") as handle:
        json.dump(document, handle)
    return path


def _line(path, document):
    os.makedirs(os.path.dirname(str(path)), exist_ok=True)
    with open(str(path), "a", encoding="utf-8") as handle:
        handle.write(json.dumps(document) + "\n")
    return path


def _cell(root, arm, cell, rows=(), development=True, streams=()):
    """One cell in the driver's layout, with the markers #157 writes beside the rows."""
    cell_dir = os.path.join(str(root), arm, cell)
    os.makedirs(cell_dir, exist_ok=True)
    if development:
        _write(os.path.join(cell_dir, report.MARKER),
               {"qualification": "development", "campaign_qualified": False,
                "code": "unqualified-lane", "lane": "claude/x/y"})
    for index, row in enumerate(rows):
        run_dir = os.path.join(cell_dir, f"20260101T000000Z__{index:03d}__claude__"
                                        f"{row.get('instance')}__{arm}__s0__standalone")
        _write(os.path.join(run_dir, "row.json"), row)
    for name, events in streams:
        for event in events:
            _line(os.path.join(cell_dir, report.STREAMS, name), event)
    return cell_dir


# --- the marking rule -----------------------------------------------------------------------

def test_the_report_refuses_an_official_aggregate_holding_development_rows(tmp_path):
    _cell(tmp_path, "baseline--development", "django_s0",
          rows=[{"instance": "django__django-7530", "resolved": True,
                 "qualification": "development"}])
    cells = report.cells_of(str(tmp_path))
    assert [cell["development"] for cell in cells] == [True]
    with pytest.raises(report.ReportRefusal) as raised:
        report.official(cells, include_development=True)
    assert raised.value.code == "development-rows"
    assert "nobody qualified" in str(raised.value)


def test_a_tree_of_only_development_cells_is_insufficient_evidence_not_zero_effect(tmp_path):
    _cell(tmp_path, "baseline--development", "django_s0",
          rows=[{"instance": "django__django-7530", "resolved": True,
                 "qualification": "development"}])
    document = report.build(str(tmp_path))
    aggregate = document["marking"]["official_aggregate"]
    assert aggregate["verdict"] == "insufficient_evidence"
    assert aggregate["excluded"] == ["baseline--development/django_s0"]
    assert "not a measurement" in aggregate["reason"]
    assert document["verdict"] == "insufficient_evidence"
    # The development row really was counted, and counted AS development.
    assert document["marking"]["development_cells"]["value"] == 1
    assert document["accounting"]["usage"]["value"]["tasks"] == 1


def test_an_unmarked_campaign_cell_is_what_an_official_aggregate_may_hold(tmp_path):
    _cell(tmp_path, "baseline", "django_s0", development=False,
          rows=[{"instance": "django__django-7530", "resolved": True}])
    cells = report.cells_of(str(tmp_path))
    eligible, marked = report.official(cells)
    assert len(eligible) == 1 and marked == []
    document = report.build(str(tmp_path))
    assert document["marking"]["official_aggregate"]["verdict"] == "published"
    assert document["marking"]["official_aggregate"]["rows"]["value"] == 1


def test_a_cell_marker_alone_excludes_rows_that_carry_no_field(tmp_path):
    """The marker beside the cell is enough: the driver writes both, and either is evidence."""
    cell_dir = _cell(tmp_path, "inject-only", "django_s0", development=False,
                     rows=[{"instance": "django__django-7530", "resolved": True}])
    _write(os.path.join(cell_dir, report.MARKER),
           {"qualification": "development", "campaign_qualified": False})
    assert [cell["development"] for cell in report.cells_of(str(tmp_path))] == [True]


def test_no_cell_at_all_is_the_absence_of_a_run_and_says_so(tmp_path):
    document = report.build(str(tmp_path))
    aggregate = document["marking"]["official_aggregate"]
    assert aggregate["verdict"] == "insufficient_evidence"
    assert "nothing to aggregate" in aggregate["reason"]


# --- the shape of every figure ---------------------------------------------------------------

def test_every_figure_is_either_measured_or_a_named_hole(tmp_path):
    """No bare number, no bare null: `measured` is always present, and a hole names a producer."""
    _cell(tmp_path, "baseline--development", "django_s0",
          rows=[{"instance": "django__django-7530", "qualification": "development"}])
    document = report.build(str(tmp_path))
    seen = 0
    for section in ("saturation", "granularity", "accounting", "execution"):
        for name, item in document[section].items():
            if not isinstance(item, dict) or "measured" not in item:
                continue
            seen += 1
            assert item["measured"] in (True, False), name
            if item["measured"]:
                assert "basis" in item and item["basis"], name
            else:
                assert item["value"] is None, name
                assert item["reason"], name
    assert seen >= 15
    # And the collected list of holes agrees with the sections it came from.
    holes = document["not_measured"]
    assert holes and all(hole["reason"] for hole in holes)
    assert {hole["metric"] for hole in holes} <= {
        name for section in ("saturation", "granularity", "accounting", "execution")
        for name, item in document[section].items()
        if isinstance(item, dict) and item.get("measured") is False}


# --- granularity -----------------------------------------------------------------------------

def test_granularity_is_summed_from_the_ledger_the_run_persisted(tmp_path):
    ledger = {"per_task": {"proposals": 3, "admitted": 2, "refusals": {"no-proof": 1},
                           "cards": 1, "injected_tokens": 40, "proposer_tokens": 0.0},
              "cumulative": {"proposals": 3}, "cumulative_base": "series"}
    _cell(tmp_path, "knowledge-only", "django_s0", development=False,
          rows=[{"instance": "django__django-7530"}],
          streams=[("stream.jsonl", [{"task": "django__django-7530",
                                      "knowledge": {"ledger": ledger}}])])
    granularity = report.build(str(tmp_path))["granularity"]
    assert granularity["proposals"] == {"measured": True, "value": 3,
                                        "basis": granularity["proposals"]["basis"]}
    assert granularity["admitted"]["value"] == 2
    assert granularity["refused_by_reason"]["value"] == {"no-proof": 1}
    assert granularity["delivered_cards"]["value"] == 1
    assert granularity["injected_tokens"]["value"] == 40


def test_granularity_adds_the_per_task_share_and_never_the_running_total(tmp_path):
    """`cards_injected`/`proposer_tokens` are series totals: summing them double-counts."""
    first = {"per_task": {"proposals": 1, "admitted": 1, "refusals": {}, "cards": 1,
                          "injected_tokens": 10, "proposer_tokens": 5.0}, "cumulative": {}}
    second = {"per_task": {"proposals": 2, "admitted": 0, "refusals": {"stale": 2}, "cards": 0,
                           "injected_tokens": 0, "proposer_tokens": 0.0}, "cumulative": {}}
    _cell(tmp_path, "knowledge-only", "django_s0", development=False,
          streams=[("stream.jsonl", [
              {"knowledge": {"ledger": first, "cards_injected": 1}},
              {"knowledge": {"ledger": second, "cards_injected": 1}}])])
    granularity = report.build(str(tmp_path))["granularity"]
    assert granularity["proposals"]["value"] == 3
    assert granularity["admitted"]["value"] == 1
    assert granularity["refused_by_reason"]["value"] == {"stale": 2}
    assert granularity["delivered_cards"]["value"] == 1     # 1 + 0, not 1 + 1


def test_file_versus_symbol_granularity_is_a_named_hole_with_its_reason(tmp_path):
    document = report.build(str(tmp_path))
    item = document["granularity"]["file_vs_symbol"]
    assert item["measured"] is False
    assert "file or a symbol" in item["reason"]
    assert "proof kind" in item["producer"]
    assert document["granularity"]["whole_vs_partial_reads"]["measured"] is False
    assert "_entry" in document["granularity"]["whole_vs_partial_reads"]["reason"]


# --- saturation ------------------------------------------------------------------------------

def test_the_budget_cap_is_measured_and_the_rest_is_a_named_hole(tmp_path):
    saturation = report.build(str(tmp_path))["saturation"]
    # The cap is a product constant, so it is stated, with its own basis saying what it is.
    assert saturation["budget_cap_chars"]["measured"] is True
    assert saturation["budget_cap_chars"]["value"] == 16000
    assert "product constant" in saturation["budget_cap_chars"]["basis"]
    for name in ("code_volume_before_after_retention", "discarded_observations_and_symbols",
                 "discarded_evidence_still_valid", "budget_saturation_vs_prompt_after_dedup"):
        assert saturation[name]["measured"] is False, name
        assert saturation[name]["producer"], name


def test_the_saturated_session_proportion_is_reported_as_having_no_producer(tmp_path):
    """The count has an instrument; the PROPORTION has none, and the report says which."""
    item = report.build(str(tmp_path))["saturation"]["saturated_sessions_count_and_proportion"]
    assert item["measured"] is False
    assert "PROPORTION has none" in item["reason"]
    assert "sessions_over_budget" in item["producer"] or "sessions_over_budget" in item["reason"]


def test_per_file_concentration_is_reported_as_having_no_producer_at_all(tmp_path):
    item = report.build(str(tmp_path))["saturation"]["per_file_concentration_and_largest_file_share"]
    assert item["measured"] is False
    assert "NO producer" in item["reason"]
    assert "none exists" in item["producer"]


def test_a_recorded_stream_yields_end_of_series_stock_validity_but_not_the_cycle_instant_one(tmp_path):
    _cell(tmp_path, "knowledge-only", "django_s0", development=False,
          streams=[("stream.jsonl", [{"knowledge": {"injectable": 4, "stale_facts": 1,
                                                    "ledger": {"per_task": {}}}}])])
    saturation = report.build(str(tmp_path))["saturation"]
    assert saturation["stock_validity_at_end_of_series"]["measured"] is True
    assert saturation["stock_validity_at_end_of_series"]["value"] == {"injectable": 4, "stale": 1}
    # It is NOT the cycle-instant share of discarded-but-still-valid evidence.
    assert saturation["discarded_evidence_still_valid"]["measured"] is False


# --- accounting ------------------------------------------------------------------------------

def test_a_scripted_provider_is_published_as_unable_to_measure_model_or_vendor_cost(tmp_path):
    _cell(tmp_path, "baseline", "django_s0", development=False,
          rows=[{"instance": "django__django-7530", "resolved": True, "opt_tokens": 12.0,
                 "cards_injected": 2, "model": "scripted"}])
    accounting = report.build(str(tmp_path))["accounting"]
    assert accounting["usage"]["measured"] is True
    assert accounting["usage"]["value"]["optimizer_tokens"] == 12.0
    assert accounting["cost"]["measured"] is False
    assert "scripted provider" in accounting["cost"]["reason"]
    assert "ni résolution d'un modèle ni coût fournisseur" \
        in accounting["model_resolution_or_vendor_cost"]["reason"]


def test_no_row_means_no_usage_rather_than_a_zero(tmp_path):
    accounting = report.build(str(tmp_path))["accounting"]
    assert accounting["rows"]["value"] == 0
    assert accounting["usage"]["measured"] is False
    assert accounting["usage"]["value"] is None


# --- the synthetic cell, end to end ----------------------------------------------------------

def _documents(tasks):
    sequences = [{"repo": "django/django", "task_count": len(tasks),
                  "tasks": [{"instance_id": instance, "repo": "django/django",
                             "base_commit": f"sha-{instance}",
                             "image_tag": qualification.image_for(instance)}
                            for instance in tasks]}]
    manifest = {"schema_version": 1, "sequences": sequences,
                "arms": list(qualification.ARMS), "seeds": [0],
                "total_tasks": len(tasks), "order": "exact groups arrays"}
    workload = {"domain": "swebench", "seeds": [0], "total_tasks": len(tasks),
                "groups": {"django/django": list(tasks)}}
    return manifest, workload


def test_a_synthetic_cell_runs_end_to_end_and_stays_out_of_the_official_aggregate(tmp_path):
    """preflight admit -> one conversation -> grading stub -> row -> aggregate exclusion.

    The corpus run cannot happen here (276 of 277 task images are absent), so the machinery is
    proved on a two-task selection with a scripted executor. Everything downstream of the
    preflight -- the conversation count, the row, the development mark, the exclusion -- is the
    production code path; only the agent and the container are stood in for.
    """
    tasks = ["django__django-7530", "django__django-10097"]
    manifest, workload = _documents(tasks)
    selection = qualification.load_selection(_write(tmp_path / "m.json", manifest),
                                            _write(tmp_path / "w.json", workload))
    results = tmp_path / "results"
    graded = []

    def executor(cell, pending):
        for instance in pending:
            # The driver marks a development run's arm directory (#157); the fixture
            # writes where the driver writes, so the exclusion below names the real path.
            cell_root = results / f"{cell.arm}--development" / f"{cell.repo_tag}_s{cell.seed}"
            run_dir = cell_root / (f"20260101T000000Z__001__claude__{instance}"
                                   f"__{cell.arm}__s0__standalone")
            os.makedirs(run_dir, exist_ok=True)
            with open(run_dir / TRACE, "w", encoding="utf-8") as handle:
                handle.write(json.dumps({"type": "system", "subtype": "init",
                                         "session_id": f"s-{instance}"}) + "\n")
                handle.write(json.dumps({"type": "result", "subtype": "success",
                                         "session_id": f"s-{instance}"}) + "\n")
            # The grading STUB: the official grader needs its image and a SWE-bench checkout,
            # so the fixture states the verdict instead of pretending to have run it.
            graded.append(instance)
            _write(os.path.join(run_dir, "row.json"),
                   {"instance": instance, "resolved": True, "graded_by": "stub",
                    "qualification": "development", "opt_tokens": 3.0})
        _write(os.path.join(str(results), f"{cell.arm}--development",
                            f"{cell.repo_tag}_s{cell.seed}", report.MARKER),
               {"qualification": "development", "campaign_qualified": False,
                "code": "unqualified-lane"})

    run_document = qualification.run(
        selection, str(tmp_path / "state"), str(results), arms=["baseline"], seeds=[0],
        execute=executor,
        probe=type("Probe", (), {"available": lambda self: "test",
                                 "present": lambda self, tag: True})(),
        echo=False)

    # 1. The preflight admitted the cell.
    assert run_document["verdict"] == "executed"
    assert run_document["totals"]["cells_executed"] == 1
    assert run_document["totals"]["task_cells_executed"] == 2
    # 2. Exactly one conversation per task, counted from the transcripts.
    assert run_document["cells"][0]["conversations"]["per_task"] == {
        "django__django-7530": 1, "django__django-10097": 1}
    assert run_document["cells"][0]["conversations"]["problems"] == []
    # 3. The state remembers both, with each task's own base_commit.
    state = qualification.RunState.load(
        os.path.join(str(tmp_path / "state"), "baseline", "django_s0.json"))
    assert state.task("django__django-7530")["base_commit"] == "sha-django__django-7530"
    assert state.complete(tasks) is True
    # 4. Resuming the finished cell runs nothing.
    again = qualification.run(
        selection, str(tmp_path / "state"), str(results), arms=["baseline"], seeds=[0],
        execute=lambda cell, pending: graded.append("RERUN"), echo=False)
    assert "RERUN" not in graded
    assert again["cells"][0]["resumed"] == "already complete"

    # 5. The report publishes it and keeps it OUT of the official aggregate.
    document = report.build(str(results), run_document)
    aggregate = document["marking"]["official_aggregate"]
    assert aggregate["verdict"] == "insufficient_evidence"
    assert aggregate["excluded"] == ["baseline--development/django_s0"]
    assert document["marking"]["development_cells"]["value"] == 1
    assert document["verdict"] == "executed"
    # 6. And the run's own execution figures came from the run document, not from a guess.
    assert document["execution"]["task_cells_executed"]["value"] == 2
    # The scope is the cell the run planned (2 tasks), not the campaign's 3324.
    assert document["execution"]["task_cells_total"]["value"] == 2
