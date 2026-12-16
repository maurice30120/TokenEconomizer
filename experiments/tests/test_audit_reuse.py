import pytest

from tokeneconomizer.code_memory.stage import CODE_MEMORY_HEADER
from experiments.scripts.audit_reuse import (
    Digest, decide, navigation, pair, proximity, ratio, resolve, simulate,
)


def test_native_delivery_and_conflicting_version():
    proof = dict(path="db/base.py", symbol="Model.save", sha256="v1")
    fact = {"spec": dict(id="card", proof=[proof], injection="save details")}
    calls = {"a": "Model.save", "b": "templates/base.py"}
    results = {"a": "Model.save save details",
               "b": CODE_MEMORY_HEADER + "\n- save details"}
    row = pair(fact, calls, results, results, [("db/base.py", "Model.save", "v2")])
    assert row["mentions"]["qualified"] == ["a"]
    assert row["mentions"]["basename"] == ["b"]
    assert "path" not in row["mentions"]
    assert row["native"] == ["b"]
    assert row["response_mentions"] == ["a"]
    assert row["version_conflict"]
    assert pair(fact, calls, {}, {}, [])["valid_at_delivery"] is None


def test_navigation_from_shell_to_builder_and_unrelated_save():
    route = ["DatabaseClient.runshell", "DatabaseClient.runshell_db"]
    names = route + ["Model._save_table"]
    assert navigation(route[1], route, names)["missing"] == [route[0]]
    assert navigation("DatabaseClient.runshell calls DatabaseClient.runshell_db",
                      route, names)["missing"] == []
    assert navigation("Model._save_table", route, names)["wrong"] == ["Model._save_table"]


def test_repeated_group_requires_distinct_sessions_and_preserves_budget():
    history = [["a", "b", "a", "b"]]
    assert proximity(history)["a", "b"] == 1
    assert simulate(history, ["a", "c"], {"b"})["gained"] == []
    history.append(["b", "a"])
    result = simulate(history, ["a", "c"], {"b", "c"})
    assert result["gained"] == ["b"]
    assert result["lost"] == ["c"]
    assert result["budget"] == 2
    assert simulate(history, ["a"], {"b"})["gained"] == []


def test_unknown_cost_and_invalid_reference():
    assert ratio(0, 0) is ratio(None, 1) is None
    with pytest.raises(ValueError):
        resolve(Digest(), "missing", "Model.save")


def test_decision_requires_valid_proofs_and_comparable_cost():
    base = dict(relevant=1, off_topic=1, invalid=0, coverage=.5, precision=.5, cost=10)
    assert decide(base, dict(base, relevant=2)) == "discuss"
    assert decide(base, dict(base, cost=9)) == "discuss"
    assert decide(base, dict(base, cost=9, invalid=1)) == "reject"
    assert decide(base, dict(base, cost=None)) == "unknown"
    assert decide(base, dict(base, cost=9, precision=.4)) == "reject"
