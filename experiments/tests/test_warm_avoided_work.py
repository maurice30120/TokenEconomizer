"""Avoided-work counters for the warm-stock-v1 paired report (ticket #110).

The warm pilote counts tokens, turns and verdicts, but not what an agent did NOT do.
These tests pin the counters that answer it, computed offline from a recorded row.json
plus its transcript.jsonl -- no paid call, no Docker, no benchmark launch.

The three trace shapes #110 names are the fixtures below: a delivery followed by
re-reads of the sources the card covers, a delivery followed by none, and no delivery at
all. What the counters may NOT say is the fourth shape: a call that names only a bare
file name several files share is left unattributed ("N/A"), because the trace does not
say that the file the card covers is the file the agent touched.

The last test is the acceptance criterion on the historical path: a cold tree aggregated
by `aggregate.py` writes the same two CSVs, byte for byte, and no avoided-work artefact.
"""
import importlib.util
import json
import os
import sys

import pytest

from te_bench.code_memory_stage import TRUST_HEADER
from tokeneconomizer.code_memory.stage import CODE_MEMORY_HEADER

_EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SCRIPTS = os.path.join(_EXPERIMENTS, "scripts")
_AGGREGATE = os.path.join(_SCRIPTS, "aggregate.py")
_AVOIDED = os.path.join(_SCRIPTS, "warm_avoided.py")
if _SCRIPTS not in sys.path:            # scripts/ is not a package; the tests load by path
    sys.path.insert(0, _SCRIPTS)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _wa():
    return _load("_warm_avoided", _AVOIDED)


def _agg():
    return _load("_aggregate", _AGGREGATE)


# ---------------------------------------------------------------------------------------
# Fixture material. Every expected value below is a sum of these literals, never a value
# the implementation produced.
# ---------------------------------------------------------------------------------------
COVERED = "routes/products/api.js"
APP = "a" * 100                       # what a read of src/app.js returns
APP_TOO = "b" * 40                    # a second read's result
GREP_OUT = "12:handle(req, res)\n"
CARD_TEXT = ("Wrapping that db.run callback in an arrow function would lose the statement "
             "binding and make this.lastID undefined, so the inserted id could no longer be "
             "reported; keep the function form for any handler that returns the new row id.")
BLOCK = CODE_MEMORY_HEADER + '\n- "' + CARD_TEXT + '"\n'
CARD = {"id": "card-db-run", "injection": CARD_TEXT, "claim": "routes/products/api.js ...",
        "proof": [{"path": COVERED, "sha256": "0" * 64}]}


def _stock(root):
    """A learning cell root holding exactly one stock file, as the loader expects."""
    state = os.path.join(root, "code_memory_state")
    os.makedirs(state, exist_ok=True)
    path = os.path.join(state, "expressjs--deadbeef.json")
    with open(path, "w") as f:
        json.dump({"repo": "expressjs--deadbeef", "now": 16, "opt_tokens": 0.0,
                   "facts": {"card-db-run": {"spec": CARD, "life": {"state": "ACTIVE"}},
                             "card-other": {"spec": dict(CARD, id="card-other",
                                                         injection="Something else.",
                                                         proof=[{"path": "index.js",
                                                                 "sha256": "1" * 64}]),
                                            "life": {"state": "ACTIVE"}}}},
                  f)
    return root


def _row(root, arm, instance, calls, turns, ws, *, protocol="warm-stock-v1",
         text_only_turns=1, no_transcript=False):
    """One recorded task-run: a row.json plus the transcript.jsonl beside it."""
    run = os.path.join(root, arm, "expressjs_s0",
                       f"20261208T1200{len(calls):02d}Z__000__vibe__{instance}__{arm}__standalone")
    os.makedirs(run, exist_ok=True)
    row = {"instance": instance, "repo": "expressjs", "seed": 0, "arm": arm, "agent": "vibe",
           "resolved": True, "num_turns": turns, "tokens_total": 1000, "input_tokens": 10,
           "output_tokens": 100, "cache_read_input_tokens": 800,
           "cache_creation_input_tokens": 90, "model": "deepseek-v4-1-flash-1017",
           "effort": "high", "protocol": protocol, "run_dir": run}
    with open(os.path.join(run, "row.json"), "w") as f:
        json.dump(row, f)
    if not no_transcript:
        _transcript(os.path.join(run, "transcript.jsonl"), calls, text_only_turns)
    return row


def _transcript(path, calls, text_only_turns=1):
    lines = [{"type": "user", "message": {"role": "user", "content": "do the task"}}]
    for c in calls:
        lines.append({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": c["id"], "name": c["name"], "input": c["input"]}]}})
        lines.append({"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": c["id"], "content": c["result"]}]}})
    for _ in range(text_only_turns):
        lines.append({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "text", "text": "all done"}]}})
    with open(path, "w") as f:
        for line in lines:
            f.write(json.dumps(line) + "\n")


def _na(counters):
    """Every reason this run could not attribute something, as one searchable line."""
    return " ".join(counters["na"])


def _call(cid, name, args, result):
    return {"id": cid, "name": name, "input": args, "result": result}


# ---------------------------------------------------------------------------------------
# The classification -- the honest part. A category is about what the call did, never
# about when it happened.
# ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("name,args,expected", [
    ("file_system.read_file", {"path": "src/app.js"}, "read"),
    ("file_system.edit", {"file_path": "src/app.js", "old_string": "a", "new_string": "b"},
     "edit"),
    ("file_system.write_file", {"path": "src/new.js", "content": "x"}, "edit"),
    ("vibe.todo", {"todos": []}, "other"),
])
def test_classify_reads_writes_and_planning_by_the_hosts_own_tool(name, args, expected):
    assert _wa().classify(name, args) == expected


@pytest.mark.parametrize("command,expected", [
    # A read, whatever shell verb it used, and whatever decoration surrounds it.
    ("cd /ws && echo '=== a ===' && cat src/app.js", "read"),
    ("cd /ws && sed -n '1,40p' src/app.js", "read"),
    ("cd /ws && wc -l src/*.js && head -20 src/app.js", "read"),
    ("cd /ws && for f in a.js b.js; do echo \"$f\"; cat $f; done", "read"),
    # A search: the agent asked the tree a question.
    ("cd /ws && grep -n handle src/app.js", "search"),
    ("cd /ws && find . -type f -name '*.js'", "search"),
    # A test run, by the repository's own definition of one.
    ("cd /ws && python -m pytest -q", "test"),
    ("cd /ws && npm test", "test"),
    # A write, including one written through a heredoc, whose body is not a command.
    ("cd /ws && sed -i 's/a/b/' src/app.js", "edit"),
    ("cat > /tmp/probe.py <<'PY'\nimport os; print(os.getcwd())\nPY\npython3 /tmp/probe.py",
     "edit"),
    # Neither: an ad-hoc probe, a syntax check, or a call that both read and searched.
    ("cd /ws && node -e \"assert(1 === 1)\"", "other"),
    ("cd /ws && node --check src/app.js", "other"),
    ("cd /ws && cat src/app.js | grep handle", "other"),
])
def test_classify_shell_commands_by_what_they_did(command, expected):
    assert _wa().classify("file_system.bash", {"command": command}) == expected


# ---------------------------------------------------------------------------------------
# Shape 1: a delivery, then the agent goes back to the sources the card covers.
# ---------------------------------------------------------------------------------------
def _shape_reread(root, ws):
    calls = [
        _call("t1", "file_system.read_file", {"path": ws + "/" + COVERED}, APP),
        _call("t2", "file_system.bash",
              {"command": f"cd {ws} && grep -n handle {COVERED}"}, GREP_OUT),
        _call("t3", "file_system.read_file", {"path": ws + "/" + COVERED}, APP + "\n" + BLOCK),
        _call("t4", "file_system.bash", {"command": f"cd {ws} && cat {COVERED}"}, APP),
        _call("t5", "file_system.bash", {"command": f"cd {ws} && grep -n missing src/other.js"},
              "no match"),
    ]
    return _row(root, "code-memory-only", "task-17", calls, turns=6, ws=ws)


def test_delivery_followed_by_rereads_counts_before_and_after_the_injection(tmp_path):
    wa = _wa()
    stock = _stock(str(tmp_path / "stock"))
    cards = wa.stock_cards(stock)
    row = _shape_reread(str(tmp_path / "B"), "/ws")
    c = wa.run_counters(row, cards)

    assert c["calls"] == 5
    assert c["turns"] == 6 and c["turns_row"] == 6
    assert (c["calls_read"], c["calls_search"], c["calls_edit"], c["calls_test"],
            c["calls_other"]) == (3, 2, 0, 0, 0)
    assert c["calls_per_turn"] == pytest.approx(5 / 6)
    # Sizes come from each read's own result; the trigger read carries the block too.
    assert c["read_chars_total"] == 100 + (100 + 1 + len(BLOCK)) + 100
    assert c["read_chars_max"] == 100 + 1 + len(BLOCK)

    # The delivery: the first call whose result carries the block, its turn, its card.
    assert c["delivery"] is True
    assert c["trigger_call"] == 2 and c["trigger_turn"] == 3
    assert c["card_ids"] == "card-db-run"
    assert c["delivery_chars"] == len(BLOCK)
    assert c["delivery_turns"] == 0          # it rides a tool result, it opens no turn

    # Coverage: two calls before it, one after -- the re-read the ticket asks about.
    assert (c["covered_before"], c["covered_after"]) == (2, 1)
    assert (c["covered_before_reads"], c["covered_before_searches"]) == (1, 1)
    assert (c["covered_after_reads"], c["covered_after_searches"]) == (1, 0)
    assert c["covered_ambiguous"] == 0


# ---------------------------------------------------------------------------------------
# Shape 2: a delivery, and the agent never comes back to the covered source.
# ---------------------------------------------------------------------------------------
def test_delivery_followed_by_no_reread_reports_zero_after(tmp_path):
    wa = _wa()
    cards = wa.stock_cards(_stock(str(tmp_path / "stock")))
    ws = "/ws"
    calls = [
        _call("t1", "file_system.bash", {"command": f"cd {ws} && grep -n 'db.run' {COVERED}"},
              GREP_OUT),
        _call("t2", "file_system.read_file", {"path": ws + "/src/app.js"},
              APP_TOO + "\n" + BLOCK),
        _call("t3", "file_system.edit", {"file_path": ws + "/src/app.js", "old_string": "a",
                                         "new_string": "b"}, "edited"),
        _call("t4", "file_system.bash", {"command": f"cd {ws} && cat src/app.js"}, APP_TOO),
    ]
    row = _row(str(tmp_path / "B"), "code-memory-only", "task-18", calls, turns=4, ws=ws,
               text_only_turns=0)
    c = wa.run_counters(row, cards)

    assert (c["calls"], c["calls_search"], c["calls_read"], c["calls_edit"]) == (4, 1, 2, 1)
    assert c["delivery"] is True and c["trigger_call"] == 1 and c["trigger_turn"] == 2
    assert c["covered_before"] == 1 and c["covered_after"] == 0
    assert c["covered_before_searches"] == 1 and c["covered_after_reads"] == 0
    assert c["batched_turns"] == 0 and c["text_only_turns"] == 0


def test_the_variant_header_of_115_is_read_as_a_delivered_block(tmp_path):
    """The delivery-header A/B (#115) delivers the SAME cards under another header, and its
    arm has to be measurable: a result carrying the variant's block is a delivery exactly like
    one carrying the product's -- same card, same stock match, same attribution -- and the
    block's rendered size is the one that arm paid, never the product header's, so no figure
    is computed with the other arm's text."""
    wa = _wa()
    cards = wa.stock_cards(_stock(str(tmp_path / "stock")))
    variant_block = TRUST_HEADER + '\n- "' + CARD_TEXT + '"\n'
    calls = [
        _call("t1", "file_system.read_file", {"path": "/ws/" + COVERED}, APP),
        _call("t2", "file_system.read_file", {"path": "/ws/src/app.js"},
              APP_TOO + "\n" + variant_block),
    ]
    row = _row(str(tmp_path / "B"), "code-memory-only", "task-17", calls, turns=3, ws="/ws")
    c = wa.run_counters(row, cards)

    assert c["delivery"] is True and c["trigger_call"] == 1 and c["trigger_turn"] == 2
    assert c["card_ids"] == "card-db-run"
    assert c["delivery_chars"] == len(variant_block)
    assert c["delivery_chars"] - len(BLOCK) == len(TRUST_HEADER) - len(CODE_MEMORY_HEADER)


# ---------------------------------------------------------------------------------------
# Shape 3: no delivery at all -- the baseline arm. The counters still classify the calls,
# and every delivery/coverage figure is N/A, because there was no card to attribute to.
# ---------------------------------------------------------------------------------------
def test_no_delivery_prints_na_for_everything_a_card_would_have_explained(tmp_path):
    wa = _wa()
    cards = wa.stock_cards(_stock(str(tmp_path / "stock")))
    ws = "/ws"
    calls = [
        _call("t1", "file_system.read_file", {"path": ws + "/" + COVERED}, APP),
        _call("t2", "file_system.bash", {"command": f"cd {ws} && cat src/app.js"}, APP),
    ]
    row = _row(str(tmp_path / "A"), "baseline", "task-17", calls, turns=3, ws=ws)
    c = wa.run_counters(row, cards)

    assert (c["calls"], c["calls_read"]) == (2, 2)      # the calls are still counted
    assert c["delivery"] is False
    for key in ("trigger_call", "trigger_turn", "card_ids", "delivery_chars", "delivery_turns",
                "covered_before", "covered_after", "covered_before_reads",
                "covered_after_reads", "covered_before_searches", "covered_after_searches"):
        assert c[key] is None, key
    # What arm A did read of the pair's covered sources is measured, not blamed on a card.
    assert c["covered_control"] == 1
    assert "aucune carte livrée dans ce bras" in _na(c)

    md = wa.markdown_report([c], cards=cards)
    assert "N/A" in md
    assert "aucune carte livrée dans ce bras" in md


# ---------------------------------------------------------------------------------------
# The N/A the ticket insists on: a call that names only a bare file name. `api.js` is
# routes/cart/api.js, routes/auth/api.js and routes/products/api.js at once, so the trace
# does not say the agent touched the file the card covers -- it is counted apart.
# ---------------------------------------------------------------------------------------
def test_a_bare_file_name_shared_by_several_files_is_not_attributed(tmp_path):
    wa = _wa()
    cards = wa.stock_cards(_stock(str(tmp_path / "stock")))
    ws = "/ws"
    calls = [
        _call("t1", "file_system.bash", {"command": f"cd {ws} && wc -l routes/*/api.js"},
              "  40 routes/cart/api.js"),
        _call("t2", "file_system.read_file", {"path": ws + "/src/app.js"}, APP + "\n" + BLOCK),
        _call("t3", "file_system.bash", {"command": f"cd {ws} && cat routes/cart/api.js"},
              APP),
    ]
    row = _row(str(tmp_path / "B"), "code-memory-only", "task-19", calls, turns=3, ws=ws)
    c = wa.run_counters(row, cards)

    assert (c["covered_before"], c["covered_after"]) == (0, 0)
    assert c["covered_ambiguous"] == 2
    assert "nom de fichier nu" in _na(c)


def test_a_delivered_block_no_stock_card_matches_leaves_the_card_id_na(tmp_path):
    wa = _wa()
    cards = wa.stock_cards(_stock(str(tmp_path / "stock")))
    ws = "/ws"
    stranger = CODE_MEMORY_HEADER + '\n- "A card this stock does not hold."\n'
    calls = [
        _call("t1", "file_system.read_file", {"path": ws + "/" + COVERED}, APP + "\n" + stranger),
    ]
    row = _row(str(tmp_path / "B"), "code-memory-only", "task-20", calls, turns=2, ws=ws)
    c = wa.run_counters(row, cards)

    assert c["delivery"] is True and c["trigger_call"] == 0
    assert c["card_ids"] is None
    assert c["covered_before"] is None and c["covered_after"] is None
    assert "aucune carte du stock" in _na(c)


def test_a_run_without_a_transcript_is_na_not_zero(tmp_path):
    wa = _wa()
    row = _row(str(tmp_path / "B"), "code-memory-only", "task-17", [], turns=9, ws="/ws",
               no_transcript=True)
    c = wa.run_counters(row, wa.stock_cards(_stock(str(tmp_path / "stock"))))

    assert c["calls"] is None
    assert c["turns"] == 9 and c["turns_row"] == 9      # the row still says how many
    assert c["calls_per_turn"] is None
    assert "aucune trace" in _na(c)


def test_turns_that_disagree_with_the_row_are_na_rather_than_guessed(tmp_path):
    wa = _wa()
    ws = "/ws"
    row = _row(str(tmp_path / "B"), "code-memory-only", "task-17",
               [_call("t1", "file_system.bash", {"command": f"cd {ws} && cat a.js"}, APP)],
               turns=7, ws=ws)
    c = wa.run_counters(row, wa.stock_cards(_stock(str(tmp_path / "stock"))))

    assert c["turns"] is None and c["turns_row"] == 7
    assert c["calls_per_turn"] is None
    assert "désaccord" in _na(c)


def _stream(root, arm, instance, cards, code_memory=True):
    """The runner's own `_streams` line for one task-run, as the pair cells hold it."""
    cell = os.path.join(root, arm, "expressjs_s0")
    os.makedirs(os.path.join(cell, "_streams"), exist_ok=True)
    path = os.path.join(cell, "_streams", "expressjs__standalone__stream.jsonl")
    entry = {"instance": instance, "resolved": True, "protocol": "warm-stock-v1"}
    if code_memory:
        entry["code_memory"] = {"facts": 1, "cards_injected": cards,
                              "ledger": {"per_task": {"cards": cards}}}
    with open(path, "a") as f:
        f.write(json.dumps(entry) + "\n")


def test_the_runners_own_stream_line_confirms_the_delivery_it_reports(tmp_path):
    wa = _wa()
    cards = wa.stock_cards(_stock(str(tmp_path / "stock")))
    ws = "/ws"
    calls = [_call("t1", "file_system.read_file", {"path": ws + "/" + COVERED},
                   APP + "\n" + BLOCK)]
    row = _row(str(tmp_path / "B"), "code-memory-only", "task-17", calls, turns=2, ws=ws)
    _stream(str(tmp_path / "B"), "code-memory-only", "task-17", 1)
    c = wa.run_counters(row, cards)
    assert c["stream_cards"] == 1 and c["cards_agree"] is True


def test_a_stream_that_contradicts_the_transcript_attributed_nothing(tmp_path):
    wa = _wa()
    cards = wa.stock_cards(_stock(str(tmp_path / "stock")))
    ws = "/ws"
    calls = [_call("t1", "file_system.read_file", {"path": ws + "/src/app.js"}, APP + "\n" + BLOCK)]
    row = _row(str(tmp_path / "B"), "code-memory-only", "task-17", calls, turns=2, ws=ws)
    _stream(str(tmp_path / "B"), "code-memory-only", "task-17", 0)     # the runner says none
    c = wa.run_counters(row, cards)
    assert c["cards_agree"] is False
    assert "le flux et la trace ne disent pas la même chose" in _na(c)


def test_an_arm_with_no_code_memory_line_reports_na_not_a_disagreement(tmp_path):
    wa = _wa()
    row = _row(str(tmp_path / "A"), "baseline", "task-17",
               [_call("t1", "file_system.bash", {"command": "cd /ws && cat a.js"}, APP)],
               turns=2, ws="/ws")
    _stream(str(tmp_path / "A"), "baseline", "task-17", 0, code_memory=False)
    c = wa.run_counters(row, [])
    assert c["stream_cards"] is None and c["cards_agree"] is None
    assert "le flux" not in _na(c)


# ---------------------------------------------------------------------------------------
# The paired report: per pair, per total, and the batching that explains the turn gap.
# ---------------------------------------------------------------------------------------
def _pair_tree(tmp_path):
    """One A/B pair: arm A batches two calls into one turn, arm B never does."""
    ws = "/ws"
    a = _row(str(tmp_path / "A"), "baseline", "task-17", [
        _call("a1", "file_system.bash", {"command": f"cd {ws} && cat a.js"}, APP),
        _call("a2", "file_system.bash", {"command": f"cd {ws} && grep -n x a.js"}, GREP_OUT),
    ], turns=2, ws=ws)
    # Arm B: the same two calls, one per turn, then the delivery on a third.
    b_dir = str(tmp_path / "B")
    b = _row(b_dir, "code-memory-only", "task-17", [
        _call("b1", "file_system.bash", {"command": f"cd {ws} && cat a.js"}, APP),
        _call("b2", "file_system.bash", {"command": f"cd {ws} && grep -n x a.js"}, GREP_OUT),
        _call("b3", "file_system.read_file", {"path": ws + "/" + COVERED}, APP + "\n" + BLOCK),
    ], turns=3, ws=ws, text_only_turns=0)
    # Arm A's transcript is the batched shape: both calls in the first assistant turn.
    path = os.path.join(a["run_dir"], "transcript.jsonl")
    lines = [{"type": "user", "message": {"role": "user", "content": "go"}},
             {"type": "assistant", "message": {"role": "assistant", "content": [
                 {"type": "tool_use", "id": "a1", "name": "file_system.bash",
                  "input": {"command": f"cd {ws} && cat a.js"}},
                 {"type": "tool_use", "id": "a2", "name": "file_system.bash",
                  "input": {"command": f"cd {ws} && grep -n x a.js"}}]}},
             {"type": "user", "message": {"role": "user", "content": [
                 {"type": "tool_result", "tool_use_id": "a1", "content": APP},
                 {"type": "tool_result", "tool_use_id": "a2", "content": GREP_OUT}]}},
             {"type": "assistant", "message": {"role": "assistant", "content": [
                 {"type": "text", "text": "done"}]}}]
    with open(path, "w") as f:
        for line in lines:
            f.write(json.dumps(line) + "\n")
    return a, b


def test_the_pair_report_explains_a_turn_gap_by_batching_not_by_more_calls(tmp_path):
    wa = _wa()
    cards = wa.stock_cards(_stock(str(tmp_path / "stock")))
    a, b = _pair_tree(tmp_path)
    runs = [wa.run_counters(a, cards), wa.run_counters(b, cards)]

    ca, cb = runs
    # The same work twice over: two calls in A, and B's third call is the delivered one.
    assert (ca["calls"], cb["calls"]) == (2, 3)
    assert ca["turns"] == 2 and ca["batched_turns"] == 1 and ca["batch_saving"] == 1
    assert cb["turns"] == 3 and cb["batched_turns"] == 0

    md = wa.markdown_report(runs, cards=cards)
    assert "tours" in md.lower()
    assert "regroup" in md.lower()          # the batching that collapses calls into turns
    assert "identité" in md.lower()          # turns = calls - regroupés + sans appel
    # The report never claims the card caused anything: it says so in so many words.
    assert "corrélation" in md.lower()


# ---------------------------------------------------------------------------------------
# The historical path: a cold tree writes its two CSVs, byte for byte, and nothing else.
# ---------------------------------------------------------------------------------------
# `qualification` is #157's column and the last one: empty on every campaign row, and
# `development` on a row a development run filed. It is a column of its own rather than a
# filter, so an index that does include development rows says so in the data.
COLD_HEADER = """arm,repo,seed,instance,repo_full,mode,agent,resolved,resolved_p1,resolved_p2,webbench_attempts,is_error,aborted,num_turns,usage_incomplete,usage_incomplete_reason,output_tokens_missing,not_graded,not_graded_reason,unreached,stream_broken,tokens_total,input_tokens,output_tokens,cache_read_input_tokens,cache_creation_input_tokens,cost_usd,vendor_cost_missing,vendor_cost_missing_reason,api_estimated_cost_usd,api_estimated_overhead_usd,api_estimated_total_usd,api_estimate_basis,api_price_source,api_price_verified_on,effective_tokens,overhead_tokens,cost_effective_tokens,wall_clock_s,patch_bytes,model,effort,run_dir,source_path,protocol,qualification
"""


def _cold_tree(tmp_path):
    root = str(tmp_path / "cold")
    for arm, instance, turns in (("baseline", "task-1", 10), ("code-memory-only", "task-1", 12)):
        d = os.path.join(root, arm, "expressjs_s0",
                         f"20261206T00000{len(instance)}Z__000__vibe__{instance}__{arm}__standalone")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "row.json"), "w") as f:
            json.dump({"instance": instance, "repo": "expressjs", "seed": 0, "arm": arm,
                       "agent": "vibe", "resolved": True, "num_turns": turns,
                       "tokens_total": 1000, "input_tokens": 10, "output_tokens": 100,
                       "cache_read_input_tokens": 800, "cache_creation_input_tokens": 90,
                       "model": "deepseek-v4-1-flash-1017", "effort": "high", "run_dir": d}, f)
    return root


def _run_aggregate(argv):
    mod = _agg()
    old = sys.argv
    sys.argv = ["aggregate.py"] + argv
    try:
        mod.main()
    finally:
        sys.argv = old


def test_the_historical_report_is_unchanged_by_the_warm_counters(tmp_path, capsys):
    root = _cold_tree(tmp_path)
    out = str(tmp_path / "index")
    _run_aggregate([root, "--out", out])
    printed = capsys.readouterr().out

    assert sorted(os.listdir(out)) == ["all_rows.csv", "summary_by_cell.csv"]
    with open(os.path.join(out, "all_rows.csv")) as f:
        written = f.read()
    # The columns are the historical ones, in the historical order, with `protocol` empty:
    # a cold run has no protocol identity, and no counter column was added to this file.
    assert written.splitlines()[0] == COLD_HEADER.splitlines()[0]
    for column in (1, 2):                 # protocol, qualification: both empty on a cold row
        assert all(line.split(",")[-column] == "" for line in written.splitlines()[1:])
    assert "avoided" not in printed.lower()


def test_a_warm_tree_writes_the_avoided_work_counters_beside_the_index(tmp_path, capsys):
    wa = _wa()
    stock = _stock(str(tmp_path / "stock"))
    a, b = _pair_tree(tmp_path)
    root = str(tmp_path)
    out = str(tmp_path / "index")
    _run_aggregate([root, "--out", out, "--stock", stock,
                    "--avoided-report", str(tmp_path / "report.md")])
    printed = capsys.readouterr().out

    assert "warm_avoided_work.csv" in os.listdir(out)
    with open(os.path.join(out, "warm_avoided_work.csv")) as f:
        header = f.readline().strip().split(",")
    assert header[:4] == ["arm", "seed", "task", "protocol"]
    for column in ("turns", "calls", "calls_read", "calls_search", "calls_edit", "calls_test",
                   "calls_other", "delivery", "trigger_call", "card_ids", "delivery_turns",
                   "covered_before", "covered_after", "covered_ambiguous"):
        assert column in header, column
    assert "warm-stock-v1" in printed
    with open(str(tmp_path / "report.md")) as f:
        report = f.read()
    assert "card-db-run" in report and "N/A" in report
    # The two historical CSVs still describe the tree.
    assert sorted(n for n in os.listdir(out)
                  if n.endswith(".csv") and not n.startswith("warm_")) == [
        "all_rows.csv", "summary_by_cell.csv"]
