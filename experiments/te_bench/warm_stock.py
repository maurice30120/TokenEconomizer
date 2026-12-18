"""The warm-stock benchmark mode (ticket #106): restore a frozen Code Memory stock, measure.

This is the harness side of the opt-in "warm" mode validated on 2026-12-07: a benchmark
distinct from the historical cold protocol, never a change to it. Everything here lives in
the experiments layer and only READS the product's primitives (`verify_proof`, the stock's
own state file layout); the engine, its prompts, proofs, admission and the legacy cold
path are untouched.

Three pieces:

  * `validate_stock` / `restore_stock_snapshot` -- a prepared learning cell's stock is
    validated (non-empty, well-formed, belonging to this repository, and -- when a target
    tree is given -- actually holding contracts against it) and copied under the
    measurement cell's OWN series key. A zero, invalid or unrelated stock stops the
    measurement with a diagnosis instead of running an empty comparison. The copy keeps
    series identity and isolation: no shared path, no blind path copy, no disabled proof
    checks.

  * `fingerprint_tree` -- the deterministic content fingerprint of a starting tree,
    computed over tracked AND uncommitted AND untracked files when the tree is a git
    work tree (never the git SHA alone), and over every file otherwise. The paired run
    records it before each arm and refuses a divergent tree (risk 2 of #107).

  * `prepare_arm_copy` / `launch_pair` / `reconcile_pair` -- the paired evaluation's
    launch boundary: two isolated copies of ONE independently prepared task/seed
    snapshot, fingerprinted and recorded before each arm, a mismatch rejected BEFORE
    launch, and a divergence discovered after execution marked invalid in the manifest
    (never silently included in the compared deltas).

The mode is opt-in end to end: without `--warm-stock`, `run_experiment.py` behaves exactly
as it always did.
"""

import hashlib
import json
import os
import shutil
import subprocess

from tokeneconomizer.code_memory.distiller import proof_entries
from tokeneconomizer.code_memory.paths import STATE_SUBDIR, stock_path, workspace_id
from tokeneconomizer.code_memory.proof import verify_proof

# The mode's name and its explicit protocol identity, written into every warm row, stream
# line and manifest so the reporting can never read warm results as cold ones.
MODE = "warm-stock"
PROTOCOL = "warm-stock-v1"

MANIFEST_NAME = "warm_stock_manifest.json"


class StockError(SystemExit):
    """A zero, invalid or unrelated stock stops the measurement with its diagnosis."""


# ---- stock validation and restore ---------------------------------------------------------

def _load_stock_file(source):
    """The one stock JSON a learning cell root (or a direct file) holds, or StockError."""
    if os.path.isfile(source):
        return source
    state_dir = os.path.join(source, STATE_SUBDIR)
    if os.path.isdir(state_dir):
        found = sorted(f for f in os.listdir(state_dir) if f.endswith(".json"))
        if len(found) == 1:
            return os.path.join(state_dir, found[0])
        if not found:
            raise StockError(
                f"warm-stock: {source!r} holds no Code Memory stock under {STATE_SUBDIR}/; "
                "run the learning phase first (tasks 1-16, code-memory-only, --fresh)")
        raise StockError(
            f"warm-stock: {state_dir!r} holds {len(found)} stock files "
            f"({', '.join(found)}); name the exact one instead of the cell root")
    raise StockError(f"warm-stock: no stock snapshot at {source!r}")


def validate_stock(state, *, repo, root=None, series=None):
    """Is this stock a usable warm stock for `repo` (and for the tree at `root`, if given)?

    Returns a diagnosis dict, or raises StockError with the reason. The checks are the
    ones #106 names -- collecte, digest, proposition, admission, validité -- read off the
    stock file itself: it must be a state file this version can read, it must belong to
    this repository's series, it must hold at least one admitted entry, every entry must
    carry the proofs admission built, and -- when the evaluation tree is known -- at least
    one entry's contract must verify against it. An empty, malformed or unrelated stock is
    a result to publish, not something to pad: the measurement stops here.

    `series` is the destination series the stock would be restored under
    (`workspace_id(repo, cell_root)`), when the caller knows it: the refusal then names the
    stock's own series AND this cell's, so a reader of the diagnosis knows which stock was
    offered and which series it was offered to (#183) instead of comparing two repository
    names that are equal by construction.
    """
    if not isinstance(state, dict):
        raise StockError("warm-stock: the stock snapshot is not a state object")
    facts = state.get("facts")
    if not isinstance(facts, dict) or not facts:
        raise StockError(
            "warm-stock: zero Code Memory entries -- the learning phase produced an empty "
            "stock; stopping the reuse measurement (diagnosis: empty stock after the fold)")
    stock_series = state.get("repo")
    if not isinstance(stock_series, str) or not stock_series.startswith(repo + "--"):
        where = (f"and this cell's own series is {series!r}" if series
                 else f"not to this repository ({repo!r})")
        raise StockError(
            f"warm-stock: the stock belongs to series {stock_series!r} {where}; a stock "
            f"learned for another series is unrelated to this stream -- its proofs, its "
            f"proposer clock and its injection counters are that series' own, so measuring "
            f"it here would attribute one series' Code Memory to another")
    malformed = []
    for fid, fact in facts.items():
        spec = fact.get("spec") if isinstance(fact, dict) else None
        # `proof_entries` keeps every stored entry, malformed ones included, so the guard asks
        # explicitly for a readable (dict-shaped) proof rather than for any entry at all.
        if (not isinstance(spec, dict) or not isinstance(spec.get("claim"), str)
                or not spec["claim"].strip()
                or not any(isinstance(p, dict) for p in proof_entries(spec))):
            malformed.append(str(fid))
    if malformed:
        raise StockError(
            f"warm-stock: {len(malformed)} entr{'y' if len(malformed) == 1 else 'ies'} "
            f"carry no admission proofs ({', '.join(malformed[:5])}...); invalid stock, "
            "stopping the measurement")
    valid = None
    if root is not None:
        valid = sum(1 for fact in facts.values()
                    if all(verify_proof(root, p) for p in proof_entries(fact["spec"])))
        if valid == 0:
            raise StockError(
                f"warm-stock: none of the {len(facts)} entries' contracts verify against "
                f"{root!r}; the stock is unrelated to the code under evaluation -- "
                "stopping the measurement")
    return {"series": stock_series, "facts": len(facts), "contracts_valid_on_root": valid,
            "opt_tokens": state.get("opt_tokens", 0.0), "now": state.get("now", 0)}


def _evaluation_root(seed_tree=None, *, repo="", adapter="swebench", environ=None):
    """The tree the evaluator will actually seed from, as far as it is knowable here.

    Returns (root, reason): `root` is the tree path when it can be resolved, else None
    together with the reason it cannot. `--seed-tree` IS the tree the agent sees, so it
    wins when given. Without it, only the Web-Bench seed is resolvable from the
    experiments layer: the project's own `src-init` under TOKENECONOMIZER_WEBBENCH_PROJECTS
    -- the same env var `te_bench.adapters.webbench` and `te_harness.webbench` already
    read, no new one. Any other adapter's seed is not knowable here, and the caller must
    say so aloud rather than skip the re-verification silently.
    """
    if seed_tree:
        return seed_tree, f"--seed-tree {seed_tree!r}: the tree this run is seeded from"
    if adapter != "webbench" or not repo:
        return None, (f"no --seed-tree, and the {adapter!r} adapter's seed of "
                      f"{repo!r} is not resolvable from the experiments layer")
    environ = os.environ if environ is None else environ
    projects = environ.get("TOKENECONOMIZER_WEBBENCH_PROJECTS")
    if not projects:
        return None, ("no --seed-tree and TOKENECONOMIZER_WEBBENCH_PROJECTS is unset, "
                      "so the Web-Bench project's src-init cannot be located")
    src_init = os.path.join(projects, repo.split("/")[-1] or repo, "src-init")
    if not os.path.isdir(src_init):
        return None, (f"no --seed-tree and no src-init at {src_init!r} "
                      "(is TOKENECONOMIZER_WEBBENCH_PROJECTS the right checkout?)")
    return src_init, f"the Web-Bench project's own src-init ({src_init})"


def restore_stock_snapshot(source, cell_root, repo, root=None, *, protocol=None, mode=None,
                           lane=None):
    """Validate the stock snapshot at `source` and copy it under `cell_root`'s series key.

    The destination key is derived from THIS cell (`workspace_id(repo, cell_root)`), so
    the restored stock is the measurement series' own state -- never a shared path into
    the learning cell, and the learning cell's file is left exactly as it was. A
    `warm_stock_manifest.json` beside it records the provenance: source file, its
    sha256, the diagnosis counts and the protocol identity. Returns the manifest dict.

    `root`, when given, is the evaluation tree the stock's contracts are re-verified
    against (see `_evaluation_root`); `diagnosis.contracts_valid_on_root` in the manifest
    records how many entries held, or None when no tree was knowable.

    `protocol`, `mode` and `lane` are the identity of the RUN that restores the stock, and
    their defaults are this module's own (#106). Ticket #183's launch passes the comparative
    lane's: the same restore and the same freeze, declared in the cell as what it is, so a
    reader of one cell reads protocol, lane and mode without inferring them from a path.
    """
    stock_file = _load_stock_file(source)
    with open(stock_file, "rb") as fh:
        raw = fh.read()
    try:
        state = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise StockError(f"warm-stock: {stock_file!r} is not readable JSON: {exc}") from exc
    series = workspace_id(repo, cell_root)
    diagnosis = validate_stock(state, repo=repo, root=root, series=series)
    dest = stock_path(cell_root, series)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "wb") as fh:
        fh.write(raw)
    manifest = {"protocol": protocol or PROTOCOL, "mode": mode or MODE,
                "source": os.path.abspath(stock_file),
                "source_sha256": hashlib.sha256(raw).hexdigest(),
                "cell_root": os.path.abspath(cell_root), "series": series,
                "restored_stock": dest, "diagnosis": diagnosis,
                "learning": "frozen: after_task never proposes, learns or saves; "
                            "delivery (after_tool) stays active"}
    if lane:
        manifest["lane"] = lane
    with open(os.path.join(cell_root, MANIFEST_NAME), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
    return manifest


# ---- the deterministic content fingerprint of a starting tree ------------------------------

def _is_git_tree(root):
    return os.path.isdir(os.path.join(root, ".git")) or os.path.isfile(
        os.path.join(root, ".git"))


def working_tree_files(root):
    """The working files of `root`, sorted, as forward-slash relative paths.

    In a git work tree that is exactly `git ls-files --cached --others
    --exclude-standard` -- committed + uncommitted + untracked-but-not-ignored, never
    `.git` itself. In a plain tree it is every file it holds. This is the file set both
    the fingerprint and a staged seed copy are defined over, so the two can be compared
    file by file.
    """
    if _is_git_tree(root):
        listing = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            cwd=root, capture_output=True, timeout=30, check=True).stdout
        return sorted(os.fsdecode(n) for n in set(listing.split(b"\0")) - {b""})
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            out.append(os.path.relpath(full, root).replace(os.sep, "/"))
    return sorted(out)


def content_digest_map(root):
    """{relative path: sha256 of content} over exactly `working_tree_files(root)`.

    The comparison form of the fingerprint: two trees with equal maps hold equal
    relevant content, whether or not one of them is a git work tree (the map ignores
    HEAD, so a staged plain copy of a git snapshot compares equal to the snapshot).
    """
    out = {}
    for rel in working_tree_files(root):
        path = os.path.join(root, rel)
        try:
            with open(path, "rb") as fh:
                out[rel] = hashlib.sha256(fh.read()).hexdigest()
        except OSError:
            out[rel] = "missing"
    return out


def copy_working_tree(src, dest):
    """Copy the working files of `src` into `dest` (which must not exist).

    A git work tree is copied as its working files only -- committed, uncommitted and
    untracked content alike, no `.git` -- so the copy is exactly the tree
    `content_digest_map` sees and `fingerprint_tree` attests. Used to stage an arm's
    snapshot as a benchmark seed without carrying git metadata into it.
    """
    if os.path.exists(dest):
        raise PairLaunchError(f"warm pair: the seed copy {dest!r} already exists")
    os.makedirs(dest)
    for rel in working_tree_files(src):
        s = os.path.join(src, rel)
        d = os.path.join(dest, rel)
        os.makedirs(os.path.dirname(d), exist_ok=True)
        if os.path.islink(s):
            os.symlink(os.readlink(s), d)
        else:
            shutil.copy2(s, d)
    return dest


def _git_tree_fingerprint(root):
    """HEAD plus every tracked, modified and untracked-but-not-ignored file's content.

    The same rule the Vibe lane uses for its source identity: `git ls-files --cached
    --others --exclude-standard` is exactly "committed + uncommitted + untracked", so
    the fingerprint moves when any relevant working file moves -- never the git SHA
    alone, which would miss uncommitted edits entirely.
    """
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True,
                          text=True, timeout=30).stdout.strip()
    digest = hashlib.sha256()
    digest.update(b"head\0" + head.encode() + b"\0")
    for name in working_tree_files(root):
        name = name.encode()
        path = os.path.join(root, os.fsdecode(name))
        digest.update(name + b"\0")
        try:
            with open(path, "rb") as fh:
                digest.update(hashlib.sha256(fh.read()).digest())
        except OSError:
            digest.update(b"missing")
    return digest.hexdigest()


def _plain_tree_fingerprint(root):
    """Every file under a plain (non-git) tree, sorted by relative path: content + name."""
    digest = hashlib.sha256()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            digest.update(rel.encode() + b"\0")
            if os.path.islink(full):
                digest.update(b"symlink\0" + os.readlink(full).encode())
            else:
                with open(full, "rb") as fh:
                    digest.update(hashlib.sha256(fh.read()).digest())
    return digest.hexdigest()


def fingerprint_tree(root):
    """The deterministic content fingerprint of the starting tree at `root`.

    A git work tree is fingerprinted over HEAD plus all tracked/uncommitted/untracked
    files (see `_git_tree_fingerprint`); anything else -- a Web-Bench attempt workspace
    materialized from the evaluator's file map has no git metadata (ADR 0005) -- over
    every file it holds. Both are pure content reads: nothing is written, no network.
    """
    if _is_git_tree(root):
        return _git_tree_fingerprint(root)
    return _plain_tree_fingerprint(root)


# ---- the paired launch boundary (risk 2 of #107) -------------------------------------------

class PairLaunchError(SystemExit):
    """A pair whose arms did not start from the same attested tree is not launched."""


def prepare_arm_copy(snapshot, dest):
    """One isolated copy of the snapshot for one arm. `dest` must not exist."""
    if os.path.exists(dest):
        raise PairLaunchError(f"warm pair: the arm copy {dest!r} already exists")
    shutil.copytree(snapshot, dest)
    return dest


def arm_entry(label, arm, copy, fingerprint, snapshot_id):
    """One arm's pre-launch record: what it is, and the fingerprint it was verified at."""
    return {"label": label, "arm": arm, "copy": os.path.abspath(copy),
            "snapshot_id": snapshot_id, "fingerprint": fingerprint, "launched": False}


def check_launch_boundary(expected, actual, *, label, snapshot_id):
    """The blocking control: a copy that does not match the snapshot's fingerprint is
    refused BEFORE the arm launches. Returns nothing; raises PairLaunchError."""
    if actual != expected:
        raise PairLaunchError(
            f"warm pair: arm {label!r} would start from a divergent tree "
            f"(snapshot {snapshot_id}: expected fingerprint {expected}, "
            f"the copy holds {actual}); refusing to launch the pair")


def reconcile_pair(manifest):
    """Post-run reconciliation: a divergence discovered after execution marks the pair
    INVALID in its manifest -- the traces are kept, the pair is never included in the
    compared deltas. Returns the updated manifest."""
    fingerprints = {entry["label"]: entry.get("fingerprint") for entry in manifest["arms"]}
    problems = list(manifest.get("problems") or [])
    if len(set(fingerprints.values())) > 1:
        problems.append(
            "post-run mismatch: the arms' recorded starting fingerprints differ "
            f"({fingerprints}); the pair is invalid and excluded from comparative deltas")
        manifest["pair_valid"] = False
    elif manifest.get("pair_valid") is not False:
        manifest["pair_valid"] = True
    manifest["problems"] = problems
    return manifest


def write_manifest(path, manifest):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
    return path
