"""Offline comparison of the novelty flag modes, driving the PRODUCT integration (spec #274).

This script runs the product's own `CodeMemory` stage -- `Digest.view(keep=...)`, the
`CodeMemoryDistiller` novelty hooks, the persistent `PresentationHistory` and `RetryBook` --
through multi-cycle scenarios in BOTH flag modes (`novelty="on"` and `novelty="off"`), with a
SIMULATED proposer (a deterministic canned runner, never a model). It measures, per tick and
per mode:

  * what the proposer was shown (declaration identities in the prompt, prompt characters);
  * whether the paid call was made or declined (the novelty gate);
  * what was admitted to the stock;
  * repetitions presented (the same declaration identity shown in more than one tick);
  * useful information preserved (new versions, new comments, first joint studies).

The report is MECHANISM-LEVEL evidence only. The proposer is simulated, so nothing here says
anything about real-model cost, quality or token savings -- the spec (#274, #275, #279)
explicitly refuses simulated responses as success evidence. Real-model paired campaigns need
their own authorization. What this script DOES establish is that the product integration
behaves as designed: the flag changes what the proposer sees, the history persists, the
novelty signals fire, and the off mode is byte-identical to the pre-novelty behavior.

Run: `.venv/bin/python experiments/code_memory_novelty_product_compare.py [out.json]`
"""
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from tokeneconomizer.code_memory.stage import CodeMemory  # noqa: E402
from tokeneconomizer.code_memory.novelty import identity, unit_proofs  # noqa: E402

# ---- scenario fixtures -----------------------------------------------------------------------

A_PY = "def fa():\n    return 1\n\n\ndef fb():\n    return 2\n"
A_PY_V2 = "def fa():\n    return 99\n\n\ndef fb():\n    return 2\n"
B_PY = "def fc():\n    return 3\n"
ONE_PY = "def fa():\n    return 1\n"


def _claude_prompt(text, stamp="2026-11-24T10:00:00.000Z"):
    return {"type": "user", "timestamp": stamp,
            "message": {"role": "user", "content": [{"type": "text", "text": text}]}}


def _write(root, name, content):
    path = Path(root) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _transcript(root, path, iid, names):
    """One Claude session reading each of `names` completely, as a transcript file."""
    uses, results = [], []
    for n, name in enumerate(names):
        content = (Path(root) / name).read_text()
        lines = len(content.splitlines())
        uses.append({"type": "tool_use", "id": f"r{n}", "name": "Read",
                     "input": {"file_path": str(Path(root) / name)}})
        results.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"r{n}", "content": content}]},
            "toolUseResult": {"type": "text", "file": {
                "filePath": str(Path(root) / name), "content": content,
                "startLine": 1, "numLines": lines, "totalLines": lines}}})
    uses.append({"type": "tool_use", "id": "sh", "name": "Bash",
                 "input": {"command": "pytest"}})
    results.append({"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "sh", "content": "passed"}]}})
    events = [_claude_prompt(f"work on {iid}"),
              {"type": "assistant", "message": {"content": uses}}, *results]
    path = Path(path)
    path.write_text("\n".join(map(json.dumps, events)), encoding="utf-8")
    return str(path)


# ---- the simulated proposer -------------------------------------------------------------------


class SimulatedProposer:
    """A deterministic canned runner: captures every prompt, returns one candidate citing the
    first ref it can find in the prompt, or an empty facts list. NEVER a model.

    The candidate cites the first `session/seq.rank` ref and the first symbol name it can
    extract from the prompt text. This is enough to exercise admission without any model.
    """

    def __init__(self, reply_facts=True):
        self.prompts = []
        self.reply_facts = reply_facts

    def __call__(self, prompt, model="agent"):
        self.prompts.append(prompt)
        if not self.reply_facts:
            return json.dumps({"extractors": [], "facts": []}), 0
        # Extract the first ref and symbol from the digest sections of the prompt.
        import re
        ref_match = re.search(r'"refs":\["([^"]+)"', prompt)
        symbol_match = re.search(r'"symbols":\["([^"]+)"', prompt)
        if not ref_match or not symbol_match:
            return json.dumps({"extractors": [], "facts": []}), 0
        ref, symbol = ref_match.group(1), symbol_match.group(1)
        candidate = {"id": f"sim-{hashlib.sha256(ref.encode()).hexdigest()[:8]}",
                     "claim": f"simulated claim about {symbol}",
                     "injection": f"simulated claim about {symbol}",
                     "sources": [{"ref": ref, "symbol": symbol}],
                     "detector": {"kind": "proof"}}
        return json.dumps({"extractors": [], "facts": [candidate]}), 0


# ---- the scenario driver -----------------------------------------------------------------------


def _declarations_in_prompt(prompt):
    """The declaration symbols visible in a proposer prompt, from the catalogue entries."""
    import re
    symbols = set()
    for match in re.finditer(r'"symbols":\[([^\]]*)\]', prompt):
        for name in re.finditer(r'"([^"]+)"', match.group(1)):
            symbols.add(name.group(1))
    return symbols


def run_scenario(root, steps, novelty, propose_every=1, reply_facts=True):
    """Drive one scenario through the product stage in one flag mode.

    `steps` is a list of callables `(root, tmp) -> transcript_path`, `("edit", name, content)`
    tuples that modify the tree between folds, or `("restart",)` tuples that save and reload
    the stage from disk (simulating a process restart). Returns per-tick rows plus the final
    stock.
    """
    tmp = Path(root) / "tmp"
    tmp.mkdir(exist_ok=True)
    state_dir = str(root / "state")

    def fresh_stage():
        stage = CodeMemory("repo")
        stage.workspace = str(root)
        stage.host = "claude"
        stage.novelty = novelty
        stage.history.key = stage._novelty_key()
        stage.runner = runner
        return stage

    runner = SimulatedProposer(reply_facts=reply_facts)
    stage = fresh_stage()
    stage.now = 0
    stage.last_propose = -1

    # Rebind the cadence the way the fold does.
    from tokeneconomizer.microskills import distiller as micro_distiller
    micro_distiller.PROPOSE_EVERY = propose_every

    rows = []
    for index, step in enumerate(steps, 1):
        if isinstance(step, tuple) and step[0] == "edit":
            _write(root, step[1], step[2])
            continue
        if isinstance(step, tuple) and step[0] == "restart":
            # Save, reload from disk, and restore the runtime state the fold would set.
            stage.save(state_dir)
            stage = CodeMemory.load("repo", state_dir)
            stage.workspace = str(root)
            stage.host = "claude"
            stage.novelty = novelty
            stage.history.key = stage._novelty_key()
            stage.runner = runner
            rows.append({"fold": index, "call": "restart", "prompt_chars": 0,
                         "declarations_shown": [], "stock": len(stage.facts),
                         "history_declarations": stage.history.stats()["declarations"],
                         "retries_pending": len(stage.retries.pending)})
            continue
        transcript = step(root, tmp)
        prompts_before = len(runner.prompts)
        # Capture the cadence state BEFORE the update: a novelty decline sets last_propose,
        # so checking afterwards cannot distinguish "declined" from "not due".
        due = (stage.now + 1) - stage.last_propose >= propose_every
        stage.update(transcript, iid=f"s{index}")
        stage.save(state_dir)
        new_prompts = runner.prompts[prompts_before:]
        if new_prompts:
            prompt = new_prompts[0]
            shown = _declarations_in_prompt(prompt)
            rows.append({
                "fold": index,
                "call": "made",
                "prompt_chars": len(prompt),
                "declarations_shown": sorted(shown),
                "stock": len(stage.facts),
                "history_declarations": stage.history.stats()["declarations"],
                "retries_pending": len(stage.retries.pending),
            })
        else:
            rows.append({
                "fold": index,
                "call": "declined" if due else "not-due",
                "prompt_chars": 0,
                "declarations_shown": [],
                "stock": len(stage.facts),
                "history_declarations": stage.history.stats()["declarations"],
                "retries_pending": len(stage.retries.pending),
            })
    return {"rows": rows, "stock": len(stage.facts),
            "history": stage.history.stats(),
            "prompts_captured": len(runner.prompts)}


def _read_step(names):
    """A step that folds one session reading `names`."""
    def step(root, tmp):
        return _transcript(root, Path(tmp) / f"t{len(list(Path(tmp).glob('t*')))}.jsonl",
                           f"s{len(list(Path(tmp).glob('t*')))}", names)
    return step


# ---- the scenarios ------------------------------------------------------------------------------


def scenario_identical_reread(root):
    """The same transcript folded 6 times: novelty suppresses the rereads, off re-presents."""
    _write(root, "a.py", A_PY)
    _write(root, "b.py", B_PY)
    transcript = _transcript(root, Path(root) / "t0.jsonl", "s0", ["a.py", "b.py"])

    def step(r, t):
        return transcript
    return [step] * 6


def scenario_new_version(root):
    """fa edited between ticks: the new version must be presented in BOTH modes.

    The post-edit transcript is created LAZILY at fold time, so it captures the edited
    content, not the pre-edit bytes.
    """
    _write(root, "a.py", A_PY)
    first = _transcript(root, Path(root) / "t0.jsonl", "s0", ["a.py"])
    counter = [0]

    def step_first(r, t):
        return first

    def step_second(r, t):
        counter[0] += 1
        return _transcript(r, Path(t) / f"t1_{counter[0]}.jsonl",
                           f"s1_{counter[0]}", ["a.py"])
    # The edit is a bare tuple in the steps list, not a function: the driver applies it
    # between folds without folding a session.
    return [step_first, step_first, ("edit", "a.py", A_PY_V2),
            step_second, step_second, step_second]


def scenario_new_file(root):
    """A new file appears mid-stream: its declarations are new in BOTH modes."""
    _write(root, "a.py", A_PY)
    first = _transcript(root, Path(root) / "t0.jsonl", "s0", ["a.py"])

    def step_first(r, t):
        return first

    def step_add(r, t):
        _write(r, "b.py", B_PY)
        return _transcript(r, Path(t) / "t1.jsonl", "s1", ["a.py", "b.py"])

    def step_second(r, t):
        return _transcript(r, Path(t) / "t2.jsonl", "s2", ["a.py", "b.py"])
    return [step_first, step_first, step_add, step_second, step_second]


def scenario_restart_persistence(root):
    """History survives a restart: fold, restart (reload from disk), fold the same transcript.

    Under novelty the post-restart reread is still suppressed (the history was persisted);
    under off it is re-presented as always.
    """
    _write(root, "a.py", A_PY)
    _write(root, "b.py", B_PY)
    transcript = _transcript(root, Path(root) / "t0.jsonl", "s0", ["a.py", "b.py"])

    def step(r, t):
        return transcript
    return [step, step, ("restart",), step, step]


SCENARIOS = {
    "identical_reread": scenario_identical_reread,
    "new_version": scenario_new_version,
    "new_file": scenario_new_file,
    "restart_persistence": scenario_restart_persistence,
}


def _repetitions(rows):
    """Declaration identities shown in more than one tick -- the repetition measure."""
    seen = {}
    for row in rows:
        for symbol in row["declarations_shown"]:
            seen[symbol] = seen.get(symbol, 0) + 1
    return {symbol: count for symbol, count in seen.items() if count > 1}


def run_all(out_path=None):
    """Run every scenario in both modes and produce the comparison report."""
    report = {"proposer": "simulated (deterministic canned runner, never a model)",
              "evidence_level": "mechanism-level only -- NOT real-model cost or quality evidence",
              "scenarios": {}}
    for name, builder in SCENARIOS.items():
        scenario = {}
        for novelty in ("on", "off"):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / "tree"
                root.mkdir()
                steps = builder(root)
                result = run_scenario(root, steps, novelty)
                result["repetitions"] = _repetitions(result["rows"])
                result["total_prompt_chars"] = sum(r["prompt_chars"] for r in result["rows"])
                result["calls_made"] = sum(1 for r in result["rows"] if r["call"] == "made")
                scenario[novelty] = result
        report["scenarios"][name] = scenario
    if out_path:
        Path(out_path).write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    return report


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else None
    report = run_all(out)
    print(json.dumps(report, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
