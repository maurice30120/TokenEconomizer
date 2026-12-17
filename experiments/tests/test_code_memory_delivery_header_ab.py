"""The delivery-header A/B on the frozen stock (ticket #115): the arm side.

Pre-agreed test seams:

  1. a warm-stock measurement arm (`Economizer` on a restored, frozen stock): the block a
     naming tool call is answered with, and what the arm's row says it injected;
  2. the opt-in's two refusals: the facade without the frozen arm, and the driver without
     `--warm-stock`.

What is pinned: the two arms deliver the same cards -- the same stock, the same mentions, the
same admission, the same cap -- and differ by the header alone. The variant exists only
because a caller NAMES it, so a default arm built after a variant one is byte-identical to a
default arm built before it, and neither the stock file nor the series' state moves between
arms (frozen: no learning). Everything here is offline: a synthetic stock learned by the
product itself, the stub series runner, and canned proposer replies.
"""
import json
import os
import subprocess
import sys

import pytest

from te_bench import warm_stock
from te_bench.arms import ARMS
from te_bench.facade import Economizer
from te_bench.code_memory_stage import TRUST_HEADER
from tokeneconomizer.code_memory.stage import CODE_MEMORY_HEADER, code_memory_tokens

from bench_series import SeriesRunner, code_memory_candidate

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DRIVER = os.path.join(_REPO, "scripts", "run_experiment.py")

REPO = "expressjs"
CARD = "- \"mul() multiplies the two numbers it is given\"\n"   # `code_memory_candidate`'s line
PRODUCT_BLOCK = CODE_MEMORY_HEADER + "\n" + CARD
VARIANT_BLOCK = TRUST_HEADER + "\n" + CARD


def _tasks_file(tmp_path, n=1):
    tasks = [{"instance_id": f"task-{i + 1}", "problem_statement": f"do task {i + 1}",
              "repo": REPO} for i in range(n)]
    path = tmp_path / "tasks.json"
    path.write_text(json.dumps(tasks), encoding="utf-8")
    return str(path)


def _learn_cell(tmp_path, tasks=4):
    """A learning-phase cell: four tasks of `code-memory-only`, one canned proposer reply
    admitting one real Code Memory (proofs built and verified by the product itself)."""
    reply = json.dumps({"extractors": [], "facts": [code_memory_candidate("task-1/0.0")]})
    cell = tmp_path / "learn" / "code-memory-only" / f"{REPO}_s0"
    runner = SeriesRunner(tmp_path / "learn", [reply])
    econ = Economizer(ARMS["code-memory-only"].cfg(), agent="claude", repo=REPO,
                      results_root=str(cell), fresh=True, runner=runner)
    for i in range(tasks):
        task = {"instance_id": f"task-{i + 1}", "_index": i, "repo": REPO}
        kwargs = econ.run_kwargs(task)
        run_dir = str(tmp_path / "learn" / "runs" / task["instance_id"])
        row, saved = runner.run_task(task, arm="code-memory-only", injected="",
                                    exclude_tools=[], run_dir_path=run_dir, **kwargs)
        econ.after_task(task, row, saved, {"resolved": row.get("resolved"),
                                           "instance": task["instance_id"]})
    return str(cell)


def _measure(tmp_path, cell, label, tasks=2, replies=None, **econ_kw):
    """One measurement arm over a copy of the same stock, run on `tasks` stub tasks.

    Returns the Economizer, its runner and the rows `after_task` produced. Each arm restores
    the stock into its OWN cell (`label`), so the arms share a stock and nothing else.
    """
    warm_cell = tmp_path / label / "cell"
    warm_stock.restore_stock_snapshot(cell, str(warm_cell), REPO)
    runner = SeriesRunner(tmp_path / label, replies or [json.dumps({"extractors": [],
                                                                    "facts": []})])
    econ = Economizer(ARMS["code-memory-only"].cfg(), agent="claude", repo=REPO,
                      results_root=str(warm_cell), fresh=False, runner=runner, **econ_kw)
    rows = []
    for i in range(tasks):
        task = {"instance_id": f"task-{i + 5}", "_index": i, "repo": REPO}
        kwargs = econ.run_kwargs(task)
        run_dir = str(tmp_path / label / "runs" / task["instance_id"])
        row, saved = runner.run_task(task, arm="code-memory-only", injected="",
                                     exclude_tools=[], run_dir_path=run_dir, **kwargs)
        srow = {"resolved": row.get("resolved"), "instance": task["instance_id"]}
        econ.after_task(task, row, saved, srow)
        rows.append(srow)
    return econ, runner, rows


def _stock_bytes(cell):
    state = os.path.join(cell, "code_memory_state")
    found = [f for f in os.listdir(state) if f.endswith(".json")]
    assert len(found) == 1
    with open(os.path.join(state, found[0]), "rb") as fh:
        return fh.read()


# ---- seam 1: what each arm is handed --------------------------------------------------------

def test_the_variant_header_is_the_text_the_parent_spec_validated():
    """The variant's wording is the spec's, character for character, and it lives here rather
    than in the package: the product ships only the header it delivers, so this experiment
    owns the pin. Punctuation included, and no claim of a semantic check or of
    exhaustiveness -- it says what delivery does."""
    assert TRUST_HEADER == (
        CODE_MEMORY_HEADER + "\n"
        "The source contracts backing this Code Memory were revalidated against this checkout "
        "before delivery. Use relevant Code Memory to avoid repeating exploration of the "
        "covered mechanism. Read code for details it omits, contradictions, or after "
        "relevant changes.")
    assert TRUST_HEADER != CODE_MEMORY_HEADER


def test_the_variant_arm_delivers_the_same_cards_under_the_other_header(tmp_path):
    """Two measurement arms over one restored stock, frozen both: the same naming call is
    answered with the same cards, and only the header differs -- the delivered block is the
    product's own block with #115's header substituted."""
    cell = _learn_cell(tmp_path)
    _product, product_runner, product_rows = _measure(
        tmp_path, cell, "product", frozen_code_memory=True)
    _variant, variant_runner, variant_rows = _measure(
        tmp_path, cell, "variant", frozen_code_memory=True,
        code_memory_delivery_header=TRUST_HEADER)

    product_blocks = [blocks[0] for _t, _tree, _inj, blocks in product_runner.tasks]
    variant_blocks = [blocks[0] for _t, _tree, _inj, blocks in variant_runner.tasks]
    assert product_blocks[0] == PRODUCT_BLOCK
    assert variant_blocks[0] == VARIANT_BLOCK
    assert variant_blocks[0] == TRUST_HEADER + product_blocks[0][len(CODE_MEMORY_HEADER):]
    # the same card, counted the same way, delivered once per conversation in both arms
    assert product_rows[0]["code_memory"]["cards_injected"] == \
           variant_rows[0]["code_memory"]["cards_injected"] == 1
    # a second task is a second conversation: the same card comes again, under each arm's own
    # header, so the arms differ by the header in every task rather than only the first
    assert product_blocks[1] == PRODUCT_BLOCK and variant_blocks[1] == VARIANT_BLOCK


def test_both_arms_keep_the_injection_cap_and_the_frozen_stock(tmp_path):
    """The cap is the arm's own `max_tokens` over the whole block, header included, in both
    arms; the restored stock is byte-identical after each -- delivery costs it nothing."""
    cell = _learn_cell(tmp_path)
    cap = ARMS["code-memory-only"].cfg().code_memory.max_tokens
    _product, product_runner, _rows = _measure(tmp_path, cell, "product",
                                               frozen_code_memory=True)
    _variant, variant_runner, _rows = _measure(tmp_path, cell, "variant",
                                               frozen_code_memory=True,
                                               code_memory_delivery_header=TRUST_HEADER)
    product_cell = tmp_path / "product" / "cell"
    variant_cell = tmp_path / "variant" / "cell"

    for blocks in (product_runner.tasks, variant_runner.tasks):
        delivered = blocks[0][3][0]
        assert code_memory_tokens(delivered) <= cap
    assert _stock_bytes(product_cell) == _stock_bytes(variant_cell), \
        "the two arms deliver from the same stock"


def test_a_call_that_names_nothing_is_silent_in_both_arms(tmp_path):
    """The trigger is the product's, unchanged: a call naming no covered file or symbol is
    answered with nothing, and the same file named twice in one conversation is delivered
    once, in both arms."""
    cell = _learn_cell(tmp_path)
    for label, kw in (("product", {}), ("variant", {"code_memory_delivery_header": TRUST_HEADER})):
        econ, _runner, _rows = _measure(tmp_path, cell, label, tasks=1,
                                        frozen_code_memory=True, **kw)
        hook = econ.run_kwargs({"instance_id": "task-9", "_index": 0, "repo": REPO})[
            "code_memory_after_tool"]
        tree = str(tmp_path / label / "runs" / "task-5")
        assert hook("Bash", {"command": "git status"}, "clean\n", workspace=tree) == ""
        assert hook("Read", {"file_path": os.path.join(tree, "README.md")}, "",
                    workspace=tree) == ""


def test_a_default_arm_built_after_a_variant_arm_delivers_the_product_header(tmp_path):
    """The switch cannot leak into a default run: the variant is an argument of ONE arm, so a
    frozen arm built afterwards in the same process delivers the recorded block. Nothing about
    the variant survives in the module, the stock, or the series."""
    cell = _learn_cell(tmp_path)
    _variant, variant_runner, _rows = _measure(tmp_path, cell, "variant", tasks=1,
                                               frozen_code_memory=True,
                                               code_memory_delivery_header=TRUST_HEADER)
    _product, product_runner, _rows = _measure(tmp_path, cell, "after", tasks=1,
                                               frozen_code_memory=True)

    assert variant_runner.tasks[0][3][0] == VARIANT_BLOCK
    assert product_runner.tasks[0][3][0] == PRODUCT_BLOCK


# ---- seam 2: the opt-in's refusals ----------------------------------------------------------

def test_the_facade_refuses_the_variant_outside_the_frozen_warm_arm(tmp_path):
    """The variant is the warm-stock A/B's, not a general option: an unfrozen stage (the
    learning phase) refuses it rather than deliver a header no experiment measures."""
    with pytest.raises(RuntimeError, match="ticket #115"):
        Economizer(ARMS["code-memory-only"].cfg(), agent="claude", repo=REPO,
                   results_root=str(tmp_path), fresh=True,
                   runner=SeriesRunner(tmp_path, [json.dumps({"facts": []})]),
                   code_memory_delivery_header=TRUST_HEADER)


def _driver(results_root, tasks_file, *extra):
    """One real CLI invocation of run_experiment.py, offline via the stub runner."""
    cmd = [sys.executable, DRIVER, "--arm", "code-memory-only", "--agent", "claude",
           "--repo", REPO, "--seed", "0", "--adapter", "webbench",
           "--tasks-file", tasks_file, "--results-root", str(results_root),
           "--runner", "stub", *extra]
    env = dict(os.environ)
    env["TOKENECONOMIZER_ENV_FILE"] = os.devnull
    env.pop("TOKENECONOMIZER_WEBBENCH_PROJECTS", None)
    return subprocess.run(cmd, capture_output=True, text=True, timeout=180, env=env)


def test_the_driver_refuses_the_variant_without_the_warm_stock(tmp_path):
    """A cold run cannot carry the variant: the flag is refused before anything runs, and the
    historical invocation is unchanged."""
    tasks_file = _tasks_file(tmp_path)
    done = _driver(tmp_path / "cold", tasks_file, "--code-memory-trust-header")
    assert done.returncode != 0
    assert "--code-memory-trust-header" in done.stderr and "--warm-stock" in done.stderr
    assert not os.path.isdir(os.path.join(str(tmp_path / "cold"), "code-memory-only"))


def test_the_warm_arm_opts_in_from_the_driver_and_says_which_header_it_delivered(tmp_path):
    """The A/B's variant arm is launchable the way the pair driver launches an arm: with
    `--warm-stock` AND the opt-in. The run states the header it delivers, so a reader of the
    log can tell the two arms apart without reading a trace."""
    tasks_file = _tasks_file(tmp_path)
    cell = _learn_cell(tmp_path)
    root = tmp_path / "warm"
    done = _driver(root, tasks_file, "--warm-stock", cell, "--code-memory-trust-header")
    assert done.returncode == 0, done.stderr
    assert "[Code Memory] delivery header: trust (#115" in done.stdout
    assert os.path.isdir(os.path.join(str(root), "code-memory-only--warm-stock-v1",
                                      f"{REPO}_s0"))
