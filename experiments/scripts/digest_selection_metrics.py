"""Offline diagnostic counters for the native digest (#130)."""
from collections import Counter
import os

from tokeneconomizer.code_memory.digest import BUDGET, Digest, unit_chars


def _test_file(path):
    parts = path.lower().split("/")
    return (bool({"test", "tests", "__tests__"} & set(parts)) or
            parts[-1].startswith("test_") or parts[-1].endswith("_test.py") or
            ".test." in parts[-1] or ".spec." in parts[-1])


def _distribution(rows):
    by_file, by_extension = Counter(), Counter()
    tests = total = 0
    for path, chars, symbols in rows:
        by_file[path] += chars
        by_extension[os.path.splitext(path)[1] or "(none)"] += symbols
        total += symbols
        if _test_file(path):
            tests += symbols
    volume = sum(by_file.values())
    return {"code_chars": volume, "by_file": dict(by_file),
            "largest_share": max(by_file.values()) / volume if volume else None,
            "symbols": total, "symbols_by_extension": dict(by_extension),
            "test_symbols": tests, "test_fraction": tests / total if total else None}


def _charge(units, symbols):
    origins = Counter()
    for unit in units:
        kind = ("complete" if not unit.get("partial") else
                "assembled" if unit.get("observed", {}).get("reads") else "window")
        origins[kind] += len(symbols(unit))
    return dict(_distribution((u["path"], len(u["content"]), len(symbols(u))) for u in units),
                observations=len(units), symbols_by_origin=dict(origins),
                path_chars=sum(len(u["path"]) for u in units),
                ref_chars=sum(len(r) for u in units for r in u["refs"]),
                comment_chars=sum(len(c["text"]) for u in units for c in u.get("comments", [])),
                charged=sum(map(unit_chars, units)))


def saturation(fold, symbols):
    cycles, sessions = [], []
    previous = set()
    for index, row in enumerate(fold["cycles"]):
        pool, kept = fold["inputs"][index], fold["kept"][index]
        rendered = Digest(fold["windows"][index]).view()["excerpts"]
        entries = [(e["path"], e["version"], f) for e in rendered
                   for f in e.get("fragments", [e])]
        shown = {(path, version, name) for path, version, fragment in entries
                 for name in fragment["symbols"]}
        cycle = {"cycle": index, "pool": _charge(pool, symbols), "kept": _charge(kept, symbols),
                 "render": _distribution((path, len(f["text"]), len(f["symbols"]))
                                          for path, _, f in entries),
                 "repeated_declarations": len(previous & shown), "sessions": []}
        previous = shown
        for sid in row["sessions"]:
            def belongs(unit):
                return unit["refs"][0].rsplit("/", 1)[0] == sid.rsplit("/", 1)[0]

            units = list(filter(belongs, pool))
            retained = list(filter(belongs, kept))
            dropped = [u for u in units if u not in retained]
            session = {"id": sid, "pool": _charge(units, symbols),
                       "kept": _charge(retained, symbols), "dropped": _charge(dropped, symbols),
                       "reason": "session cap" if dropped else None}
            cycle["sessions"].append(session)
            sessions.append(session)
        cycles.append(cycle)
    count = sum(s["pool"]["charged"] > BUDGET for s in sessions)
    return {"sessions": len(sessions), "saturated": count,
            "saturated_fraction": count / len(sessions) if sessions else None,
            "max_charge_before": max((s["pool"]["charged"] for s in sessions), default=None),
            "cycles": cycles}


def subgroup(unit, remaining, digest, root):
    """I is a projection of already resolved (ref, qualified name) pairs.

    A pair is never inserted into a digest. A bare ref to a complete read could
    expose every omitted sibling, so this projection has no evidence API.
    """
    import ast
    from tokeneconomizer.code_memory.proof import declarations_of, verify_proof

    path = unit["path"]
    declarations, _ = declarations_of(path, unit["content"].encode())
    ref = unit["refs"][0]
    observed = {}
    for item in declarations:
        name = item["symbol"]
        proof, _, origin, _ = digest.evidence({"ref": ref, "symbol": name}, root)
        if proof and verify_proof(origin, proof):
            observed[name] = item["content"]

    # Explicit, unqualified Python calls to observed top-level definitions.
    edges = set()
    if path.endswith(".py"):
        for caller, text in observed.items():
            try:
                tree = ast.parse(text)
            except (SyntaxError, ValueError):
                continue
            edges.update((caller, node.func.id) for node in ast.walk(tree)
                         if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                         and node.func.id in observed and node.func.id != caller)

    def cost(names):
        return unit_chars(unit) - len(unit["content"]) + len("\n\n".join(
            observed[name] for name in names))

    def pairs(names):
        return [[ref, name] for name in observed if name in names]

    simple = next(([name] for name in observed if cost([name]) <= remaining), [])
    whole = list(observed) if cost(observed) <= remaining else []
    selected = whole
    if not whole:
        for name in observed:
            group = {name} | {target for source, target in edges if source == name}
            if len(group) < 2 or any(a in group and b not in group for a, b in edges):
                continue
            if cost(group) <= remaining:
                selected = group
                break
    return {"remaining": remaining, "whole": pairs(whole), "simple": pairs(simple),
            "selected": pairs(selected), "direct_dependencies": len(edges),
            "lost_dependencies": sum(a not in selected or b not in selected for a, b in edges),
            "simple_lost_dependencies": len(edges),
            "no_coherent_fit": not selected,
            "recoverable_extract_chars": sum(len(observed[name]) for name in selected)}
