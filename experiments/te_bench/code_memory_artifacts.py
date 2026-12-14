"""Private, opt-in evidence for the benchmark's attested folds (#217)."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import FunctionType
import warnings

from tokeneconomizer.code_memory import digest
from tokeneconomizer.code_memory.distiller import DIGEST_HEADER, EXCERPTS_HEADER, proofs_of
from tokeneconomizer.plugin.store import Store


def revision(root):
    try:
        result = subprocess.run(["git", "-C", root, "rev-parse", "HEAD"],
                                capture_output=True, text=True, timeout=5)
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def recorder(series, results_root, memory):
    root = os.getenv("TE_CODE_MEMORY_ARTIFACTS")
    if not root:
        return None
    directory = Path(root).resolve()
    if not Path(root).is_absolute() or Path(__file__).resolve().parents[2] in (
            directory, *directory.parents):
        raise ValueError("TE_CODE_MEMORY_ARTIFACTS needs an absolute directory outside the repo")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    manifest = os.getenv("TE_CODE_MEMORY_MANIFEST")
    return Artifacts(tempfile.mkdtemp(dir=directory, prefix="series-"), memory, {
        "budget": digest.BUDGET, "window": digest.SESSIONS,
        "series": series, "results_root": os.path.abspath(results_root),
        "benchmark_sha": revision(Path(__file__).parent),
        "manifest": os.path.abspath(manifest) if manifest else None,
        "manifest_sha256": hashlib.sha256(Path(manifest).read_bytes()).hexdigest()
        if manifest else None})


class Artifacts:
    def __init__(self, directory, memory, identity):
        self.memory = memory
        self.store = Store(directory)
        self.identity = identity
        self.calls = {}
        self.number = 0
        # The shared proposer runs after the stage returns. Observe its actual context and
        # the product's verdicts on this series instance, including that deferred tick.
        prompt, admit = memory._proposal_prompt, memory._admit

        apply_batch = memory._apply_proposals

        def batch(extractors, facts):
            self.cycle["candidates"] = []
            result = apply_batch(extractors, facts)
            self.save()
            return result

        def proposal():
            text = prompt()
            self.observe(self.presented, text)
            return text

        def decision(spec):
            previous = set(memory.facts)
            admitted, reason = admit(spec)
            self.observe(self.candidate, spec, admitted, reason, previous)
            return admitted, reason

        memory._proposal_prompt, memory._admit = proposal, decision
        memory._apply_proposals = batch

    def observe(self, action, *args):
        try:
            action(*args)
            self.save()
        except Exception as error:  # an optional measurement must never change a verdict
            warnings.warn(f"Missing benchmark measurement for {self.task}: {error}")

    def presented(self, text):
        section = text[text.index(DIGEST_HEADER):]
        self.cycle["presented"] = section
        self.cycle["presented_chars"] = len(section)
        catalogue = section.split(EXCERPTS_HEADER, 1)[1].lstrip()
        excerpts, _ = json.JSONDecoder().raw_decode(catalogue)
        self.paths = {ref: item["path"] for item in excerpts for ref in item["refs"]}

    def candidate(self, spec, admitted, reason, previous):
        card = None
        if admitted:
            card = next(iter(set(self.memory.facts) - previous), spec["id"])
        sources = []
        entries = spec.get("sources")
        for entry in entries if isinstance(entries, list) else ():
            if isinstance(entry, dict):
                ref, symbol = entry.get("ref"), entry.get("symbol")
                path = self.paths.get(ref) if isinstance(ref, str) else None
                sources.append(dict(ref=ref, symbol=symbol, path=path,
                                    category=category(path, symbol)))
        self.cycle["candidates"].append(dict(id=spec.get("id"), sources=sources,
                                             admitted=admitted, reason=reason, card=card))

    def delivery(self, chosen, call):
        for fact, _signal in chosen:
            proofs = [dict(p, category=category(p.get("path"), p.get("symbol")))
                      for p in proofs_of(fact.spec)]
            self.cycle["delivered"].append(dict(call=call, id=fact.id, proofs=proofs))

    def begin(self, task):
        self.number += 1
        self.task = task
        self.calls.clear()
        self.paths = {}
        self.cycle = dict(self.identity, task=task, attempts=[], presented=None,
                          before=self.window(), window_exits=[], candidates=None, delivered=[])

    def window(self):
        return [s["session"] for s in self.memory.digest.sessions]

    def measured(self, attempt, units, stats):
        before = self.cycle.get("after", self.cycle["before"])
        after = self.window()
        added = [attempt.id] if stats else []
        self.cycle["window_exits"].extend(
            key for key in dict.fromkeys(before + added) if key not in after)
        self.cycle["after"] = after
        self.cycle["attempts"].append({
            "attempt": attempt.id, "charged": stats.get("charged"),
            "units": [describe(unit, rank, stats["retained"])
                      for rank, unit in enumerate(units)] if stats else None})

    def save(self):
        try:
            self.store.write(f"{self.number:05d}/cycle.json", self.cycle)
        except (OSError, ValueError, TypeError) as error:
            warnings.warn(f"Missing cycle for {self.task}: {error}")

    def snapshot(self, attempt):
        try:
            prefix = f"{self.number:05d}/{int(attempt.index):03d}"
            row = dict(self.identity, task=self.task, attempt=attempt.id,
                       root=attempt.root, root_sha=revision(attempt.root),
                       container_root=attempt.container_root, calls=self.calls.get(attempt.id, []),
                       armed=bool(attempt.captures), index_sha256=None)
            source = Path(attempt.captures, "index.json") if attempt.captures else None
            if source and source.is_file():
                data = source.read_bytes()
                self.store.ensure(prefix)
                Path(self.store.path(prefix, "index.json")).write_bytes(data)
                row["index_sha256"] = hashlib.sha256(data).hexdigest()
            self.store.write(f"{prefix}/attempt.json", row)
        except (OSError, ValueError, TypeError) as error:
            warnings.warn(f"Missing benchmark snapshot for {attempt.id}: {error}")


def measure_session(units):
    """Observe the benchmark's second pass without patching process-wide digest globals."""
    def observe(ordered):
        units.extend(ordered)
        return digest._retain(ordered)

    session = digest.session_unit
    return FunctionType(session.__code__, dict(vars(digest), _retain=observe),
                        session.__name__, session.__defaults__)


def describe(unit, rank, retained):
    symbols = list(unit.get("symbols") or ())
    if not unit.get("partial"):
        symbols = digest._declared(unit["path"], unit.get("content") or "")["symbols"]
    return {"path": unit["path"], "refs": unit["refs"], "symbols": symbols,
            "category": category(unit["path"], bool(symbols)),
            "chars": digest.unit_chars(unit),
            "excluded": None if rank < retained else
            "budget-cap" if rank == retained else "after-cap"}


def category(path, symbol):
    if not path or not symbol:
        return "unknown"
    *dirs, name = path.lower().replace("\\", "/").split("/")
    if (set(dirs) & {"test", "tests", "testing", "spec", "specs", "__tests__"}
            or name in {"tests.py", "test.py", "conftest.py"} or name.startswith("test_")
            or name.endswith(("_test.py", "_tests.py")) or ".test." in name or ".spec." in name):
        return "test"
    return "production"
