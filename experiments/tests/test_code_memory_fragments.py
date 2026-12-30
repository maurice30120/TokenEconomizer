"""Dedicated regression tests for fragment consumers and measurement seams."""
import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import code_memory_novelty as N
import code_memory_prevalidation as P
from tokeneconomizer.code_memory.digest import Digest
from tokeneconomizer.code_memory.stage import CodeMemory


def disjoint_digest(root):
    digest = Digest()
    digest.absorb(P.partial_session("alpha", root, "alpha.py", offset=1, lines=2))
    digest.absorb(P.partial_session("beta", root, "alpha.py", offset=5, lines=2))
    return digest


def test_simulated_candidates_use_each_fragment_ref_and_count_all_symbols(tmp_path):
    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V1})
    digest = disjoint_digest(root)
    view, _report = P.prevalidated_view(digest, root)
    assert view == digest.view()

    candidates = P.simulated_candidates(view, tick=2)

    assert [
        (candidate["sources"][0]["ref"], candidate["sources"][0]["symbol"])
        for candidate in candidates
    ] == [("alpha/0.0", "alpha"), ("beta/0.0", "beta")]
    assert P.presented_symbols(view) == 2

    filtered, _report = P.prevalidated_view(
        digest, root, keep=lambda _unit, symbol: symbol == "beta",
    )
    candidates = P.simulated_candidates(filtered, tick=2)
    assert [
        (candidate["sources"][0]["ref"], candidate["sources"][0]["symbol"])
        for candidate in candidates
    ] == [("beta/0.0", "beta")]
    assert P.presented_symbols(filtered) == 1



def test_triples_of_includes_each_fragment(tmp_path):
    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V1})
    view, _report = P.prevalidated_view(disjoint_digest(root), root)
    version = view["excerpts"][0]["version"]

    assert N.triples_of(view) == {
        ("alpha.py", version, "alpha"),
        ("alpha.py", version, "beta"),
    }



def test_record_view_records_fragments_and_suppresses_identical_reread(tmp_path):
    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V1})
    digest = disjoint_digest(root)
    history = N.PresentationHistory("repo/vibe")
    view, _report = P.prevalidated_view(digest, root)

    N.record_view(digest, root, history, view)

    assert history.stats()["declarations"] == 2
    assert history.stats()["pairs"] == 2
    reread, _report, _record = N.arm_view(digest, root, history, "novelty")
    assert reread["excerpts"] == []



def fragment_session(iid, root):
    first = P.partial_session(iid, root, "alpha.py", offset=1, lines=2)
    second = P.partial_session(iid, root, "alpha.py", offset=5, lines=2)
    second["units"][0]["refs"] = [f"{iid}/0.1"]
    first["units"].append(second["units"][0])
    return first



def test_retry_counts_and_represents_every_fragment(tmp_path):
    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V1})
    steps = [fragment_session(f"s{index}", root) for index in range(8)]

    def fail_once(tick, view, _history):
        if tick == 2:
            return ("fail", "timeout")
        return ("ok", P.simulated_candidates(view, tick))

    arms = N.run_novelty_scenario(root, steps, script=fail_once)

    for arm, data in arms.items():
        assert [row["presented"] for row in data["rows"][:2]] == [2, 2], arm
        assert [event["kind"] for event in data["retries"]] == [
            "retry-scheduled", "completed",
        ], arm



def test_suppressed_partial_declaration_is_not_in_rendered_prompt(tmp_path):
    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V1})
    digest = Digest()
    digest.absorb(P.partial_session("partial", root, "alpha.py", offset=1, lines=6))

    view, report = P.prevalidated_view(
        digest, root, keep=lambda _unit, symbol: symbol == "alpha",
    )
    prompt = P.render_prompt(view)

    assert report["units"][0]["kept"] == ["alpha"]
    assert view["excerpts"][0]["symbols"] == ["alpha"]
    assert "def alpha" in prompt
    assert "def beta" not in prompt
    assert "return alpha()" not in prompt



def test_suppressed_nested_declaration_is_not_in_rendered_prompt(tmp_path):
    code = (
        "class A:\n"
        "    def kept(self):\n"
        "        return 1\n"
        "\n"
        "    def dropped(self):\n"
        "        return 2\n"
    )
    root = P.write_tree(tmp_path / "tree", {"a.py": code})
    digest = Digest()
    digest.absorb(P.complete_session("complete", root, "a.py"))

    view, report = P.prevalidated_view(
        digest, root, keep=lambda _unit, symbol: symbol in {"A", "A.kept"},
    )
    prompt = P.render_prompt(view)

    assert report["units"][0]["kept"] == ["A", "A.kept"]
    assert view["excerpts"][0]["symbols"] == ["A", "A.kept"]
    assert "class A" in prompt
    assert "def kept" in prompt
    assert "def dropped" not in prompt
    assert "return 2" not in prompt



def test_ambiguous_partial_text_is_withheld_and_counted(tmp_path):
    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V1})
    digest = Digest()
    digest.absorb(P.partial_session("cut", root, "alpha.py", offset=2, lines=4))

    view, report = P.prevalidated_view(
        digest, root, keep=lambda _unit, symbol: symbol == "beta",
    )

    assert view["excerpts"][0]["symbols"] == ["beta"]
    assert view["excerpts"][0]["text"] == ""
    assert report["text_withheld_regions"] == 1
    assert sum(report["text_filter_reasons"].values()) == 1
    assert "def beta" not in P.render_prompt(view)



def test_compression_counts_and_defers_every_fragment(tmp_path):
    import code_memory_compression as C

    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V1})
    digest = disjoint_digest(root)
    view, _report = P.prevalidated_view(digest, root)
    book = C.DeferralBook()

    key = book.defer(view["excerpts"][0], tick=2)

    assert book.entries[key]["names"] == {"alpha", "beta"}
    assert book.entries[key]["refs"] == {"alpha/0.0", "beta/0.0"}
    _view, report = C.budget_view(digest, root, N.PresentationHistory("repo/vibe"),
                                  C.DeferralBook(), 16_000, 2)
    assert report["presented_symbols"] == 2



def test_consolidation_counts_every_fragment(tmp_path):
    import code_memory_consolidation as L

    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V1})
    steps = [P.partial_session("alpha", root, "alpha.py", offset=1, lines=2),
             P.partial_session("beta", root, "alpha.py", offset=5, lines=2)]

    arms = L.run_ladder(root, steps)

    assert arms["prevalidated"]["rows"][0]["presented"] == 2



def test_mechanism_script_uses_each_fragment_ref(tmp_path):
    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V1})
    view, _report = P.prevalidated_view(disjoint_digest(root), root)

    _kind, candidates = N._mechanism_script(2, view, N.PresentationHistory("repo/vibe"))

    assert [(candidate["sources"][0]["ref"], candidate["sources"][0]["symbol"])
            for candidate in candidates] == [("alpha/0.0", "alpha"), ("beta/0.0", "beta")]



def test_retry_force_covers_all_fragments_of_the_same_declaration(tmp_path):
    code = ("def alpha():\n"
            "    first = 1\n"
            "    second = 2\n"
            "    third = 3\n"
            "    fourth = 4\n"
            "    return first\n")
    root = P.write_tree(tmp_path / "tree", {"alpha.py": code})
    digest = Digest()
    digest.absorb(P.partial_session("first", root, "alpha.py", offset=1, lines=2))
    digest.absorb(P.partial_session("second", root, "alpha.py", offset=5, lines=2))
    view, _report = P.prevalidated_view(digest, root)
    assert len(view["excerpts"][0]["fragments"]) == 2
    assert P.presented_symbols(view) == 2
    history = N.PresentationHistory("repo/vibe")
    N.record_view(digest, root, history, view)

    suppressed, _report, _record = N.arm_view(digest, root, history, "novelty")
    forced, _report, _record = N.arm_view(
        digest, root, history, "novelty", force=N.triples_of(view))

    assert suppressed["excerpts"] == []
    assert N.triples_of(view) == {("alpha.py", view["excerpts"][0]["version"], "alpha")}
    assert P.presented_symbols(forced) == 2
    assert len(forced["excerpts"][0]["fragments"]) == 2



def test_record_uses_the_proofs_from_the_rendered_view(tmp_path):
    root = P.write_tree(tmp_path / "tree", {"a.py": "def fa():\n    return 1\n"})
    digest = Digest()
    digest.absorb(P.complete_session("s1", root, "a.py"))
    history = N.PresentationHistory("repo/vibe")
    _view, _report, record = N.arm_view(digest, root, history, "systematic")

    (Path(root) / "a.py").write_text("def fa():\n    return 2\n", encoding="utf-8")
    record()

    assert history.stats()["declarations"] == 1



def test_record_does_not_learn_a_comment_filtered_out_of_the_view(tmp_path):
    root = P.write_tree(tmp_path / "tree", {"a.py": "def fa():\n    return 1\n"})
    session = P.complete_session("s1", root, "a.py")
    session["units"][0]["comments"] = [{"text": "not presented", "refs": ["other/0.0"]}]
    digest = Digest()
    digest.absorb(session)
    view, _report = P.prevalidated_view(digest, root)
    assert view["comments"] == []
    history = N.PresentationHistory("repo/vibe")

    N.record_view(digest, root, history, view)

    assert history.stats()["comments"] == 0



def test_dedup_does_not_reintroduce_suppressed_nested_text(tmp_path):
    import code_memory_compression as C

    first = ("def shared():\n    return 0\n\nclass A:\n"
             "    def kept(self):\n        return 1\n\n"
             "    def dropped(self):\n        return 2\n")
    second = first.replace("return 1", "return 3")
    root1 = P.write_tree(tmp_path / "r1", {"a.py": first})
    root2 = P.write_tree(tmp_path / "r2", {"a.py": second})
    digest = Digest()
    digest.absorb(P.complete_session("v1", root1, "a.py", origin=root1))
    digest.absorb(P.complete_session("v2", root2, "a.py", origin=root2))

    view, report = C.dedup_view(
        digest, root1, keep=lambda _unit, symbol: symbol != "A.dropped")

    assert report["shared_symbols"] == 1
    assert "def dropped" not in P.render_prompt(view)
    assert "return 2" not in P.render_prompt(view)



def test_compaction_preserves_and_compacts_every_fragment(tmp_path):
    import code_memory_compression as C

    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V1})
    view, _report = P.prevalidated_view(disjoint_digest(root), root)
    entry = view["excerpts"][0]

    C._compact_entry(entry)

    assert len(entry["fragments"]) == 2
    assert [fragment["text"] for fragment in entry["fragments"]] == [
        "def alpha():", "def beta():",
    ]
    assert entry["compact"] is True



def test_merged_partial_candidates_use_refs_accepted_by_real_local_admission(tmp_path):
    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V2})
    digest = Digest()
    digest.absorb(P.partial_session("w1", root, "alpha.py", offset=1, lines=2))
    digest.absorb(P.partial_session("w2", root, "alpha.py", offset=2, lines=5))
    before = copy.deepcopy(digest.state())

    def keep(unit, symbol):
        expected = "alpha" if unit["refs"][0].startswith("w1") else "beta"
        return symbol == expected

    view, _report = P.prevalidated_view(digest, root, keep=keep)
    entry = view["excerpts"][0]
    assert len(P.entry_regions(entry)) == 1
    assert entry["observed_lines"] == "1-6 of 6"

    candidates = P.simulated_candidates(view, tick=2)

    assert [(candidate["sources"][0]["ref"], candidate["sources"][0]["symbol"])
            for candidate in candidates] == [("w1/0.0", "alpha"), ("w2/0.0", "beta")]
    pairs = P.presented_pairs(view)
    assert (entry["path"], entry["version"], "w1/0.0", "beta") not in pairs
    assert (entry["path"], entry["version"], "w2/0.0", "beta") in pairs
    restored = dict(view)                       # attributes are intentionally not serialized
    assert P.simulated_candidates(restored, tick=2) == []
    restored_candidates = P.simulated_candidates(
        restored, tick=2, digest=digest, root=root)
    assert [(candidate["sources"][0]["ref"], candidate["sources"][0]["symbol"])
            for candidate in restored_candidates] == [("w1/0.0", "alpha"), ("w2/0.0", "beta")]
    json.dumps(view)
    stage = CodeMemory("review")
    stage.workspace = root
    stage.digest = digest
    for candidate in candidates:
        admitted, reason = stage._admit(candidate)
        assert admitted, (candidate["sources"], reason)
    assert digest.state() == before



def test_budget_does_not_reintroduce_proofless_partial_text(tmp_path):
    import code_memory_compression as C

    root = P.write_tree(tmp_path / "tree", {"alpha.py": P.ALPHA_V2})
    session = P.partial_session("partial", root, "alpha.py", offset=1, lines=6)
    session["units"][0]["symbols"].pop("beta")
    digest = Digest()
    digest.absorb(session)

    view, _report = C.budget_view(
        digest, root, N.PresentationHistory("repo/vibe"), C.DeferralBook(), 16_000, 2)

    assert view["excerpts"][0]["symbols"] == ["alpha"]
    assert "def beta" not in P.render_prompt(view)
    assert "return alpha()" not in P.render_prompt(view)
