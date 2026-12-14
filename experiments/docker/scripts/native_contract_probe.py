"""What the Series' own stock makes of the tree this container presents (#144).

Copied into a task container of the sequence and run with the CLI's interpreter
(`/opt/te/bin/python3`), from the task's checkout, with the Series' homes mounted. It answers
ONE question, with the product's own rule rather than a benchmark re-implementation of it:

    for each Code Memory the Series admitted in an earlier task, does its contract still hold
    against the bytes THIS task presents, and therefore what would the delivery seam put in
    front of the model if a tool call named the covered file?

The rule is `code_memory.stage.CodeMemory.contract_valid` -- the very predicate the delivery seam
walks in `CodeMemory._covering` -- and the delivery is `CodeMemory.selection`, the product's own
selection over a tool call's mentions. Nothing here compares digests to decide anything: the
digests it prints (`present`) are the evidence that explains the verdict, and `matches` beside
them is a reading, not the rule.

Two properties matter to the ticket and are why this runs where it runs:

* the workspace is the container's own checkout (`/testbed`, as the image presents it for
  THIS task), never a copy the harness carried over from another task and never a mirror the
  harness mutated to make a contract pass;
* it writes nothing: the store is read through `CodeMemory.load`, its state directory is
  addressed directly rather than through `Store.ensure` (which would create it), and the
  plugin's context is built with `settle=False` so no session is pinned and no key is
  carried over.

`CodeMemoryFact.observe` is the product's statement of the rule this probe reports: "A proof
that stops verifying takes the card away and the restored code brings it back, with no fold
and no lifecycle transition either way." A sequence task whose covered file differs from the
one the contract was proved on must therefore read `masked` here, and a task whose bytes
return must read `available` again.
"""
import hashlib
import json
import os
import sys

MARKER = "TE_CONTRACT_PROBE "
TICKET = 144


def core_path():
    """The product's package root, from the mounted plugin install (`lib/tokeneconomizer`)."""
    plugin_root = os.environ.get("TE_PLUGIN_ROOT") or os.path.join(
        os.environ.get("VIBE_HOME") or "/vibe", "plugins", "tokeneconomizer")
    for candidate in (os.environ.get("TE_CORE_PATH"), os.path.join(plugin_root, "lib")):
        if candidate and os.path.isfile(os.path.join(candidate, "tokeneconomizer", "plugin",
                                                     "hook.py")):
            return candidate
    return ""


def sha256_of(path):
    """The file's digest, or "" when it cannot be read: an absent file proves nothing."""
    try:
        with open(path, "rb") as stream:
            return hashlib.sha256(stream.read()).hexdigest()
    except OSError:
        return ""


def context(cwd=None, env=None):
    """The plugin's context for this checkout, built the way a hook builds it -- read-only."""
    from tokeneconomizer.plugin import hosts
    from tokeneconomizer.plugin.context import LiveContext

    host = hosts.HOSTS["vibe"]()
    return LiveContext.build(host, cwd or os.getcwd(), dict(os.environ if env is None else env),
                             settle=False)


def stock_stage(ctx):
    """The Code Memory stage this Series folded, loaded (never created) from its own home."""
    from tokeneconomizer.code_memory.stage import CodeMemory

    mechanisms = os.path.join(ctx.store.base, "mechanisms")
    stage = CodeMemory.load(ctx.repo.key, mechanisms)
    stage.workspace = ctx.repo.root
    stage.host = ctx.host.name
    return stage


def probe(covered=(), cwd=None, env=None):
    """The contracts of the Series' stock, evaluated on THIS container's (or test's) tree."""
    ctx = context(cwd=cwd, env=env)
    stage = stock_stage(ctx)
    covered = [str(path) for path in covered]
    mentions = [(path, path, 1, "file") for path in covered]
    text, chosen = stage.selection(mentions=mentions)
    delivered = [fact.id for fact, _signal in chosen]
    entries = []
    for fact in stage.facts.values():
        proofs = list((getattr(fact, "spec", None) or {}).get("proof") or [])
        present = []
        for proof in proofs:
            path = str(proof.get("path") or "")
            digest = sha256_of(os.path.join(stage.workspace, path))
            present.append({"path": path, "sha256": digest,
                            "observed": proof.get("sha256", ""),
                            "matches": bool(digest) and digest == proof.get("sha256")})
        entries.append({
            "id": fact.id,
            "state": getattr(fact.life, "state", ""),
            "injectable": bool(fact.injectable()),
            # THE RULE: the product's own predicate, on the product's own workspace.
            "contract_valid": bool(stage.contract_valid(fact)),
            "rev": (getattr(fact, "spec", None) or {}).get("rev", 1),
            "proofs": proofs,
            "present": present,
            "delivered": fact.id in delivered,
        })
    document = {
        "ticket": TICKET, "scope": "sequence-contract",
        "workspace": str(stage.workspace), "repo_key": getattr(ctx.repo, "key", ""),
        "cwd": cwd or os.getcwd(),
        "mentions": mentions and covered,
        "covered": {path: sha256_of(os.path.join(stage.workspace, path)) for path in covered},
        "stock": {"entries": len(entries),
                  "injectable": sum(1 for e in entries if e["injectable"]),
                  "valid": sum(1 for e in entries if e["contract_valid"]),
                  "admitted_ids": [e["id"] for e in entries]},
        "entries": entries,
        "delivery": {"text": text, "ids": delivered},
        "rule": ("code_memory.stage.CodeMemory.contract_valid / .selection -- the predicate and "
                 "the seam the plugin's delivery path uses, evaluated against this "
                 "container's own checkout"),
    }
    document["verdict"] = verdict(document)
    return document


def verdict(document):
    """What the probe means for the task, in one word: no stock, or masked, or available."""
    stock = (document or {}).get("stock") or {}
    if not int(stock.get("entries") or 0):
        return "empty"
    return "available" if int(stock.get("valid") or 0) else "masked"


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    core = core_path()
    if core:
        sys.path.insert(0, core)
    covered = [arg for arg in argv if not arg.startswith("-")]
    if not covered:
        covered = [path for path in (os.environ.get("TE_SEQUENCE_COVERED") or "").split(",")
                   if path.strip()]
    try:
        document = probe(covered)
    except Exception as error:                      # noqa: BLE001 - reported, not swallowed
        document = {"ticket": TICKET, "error": f"{type(error).__name__}: {error}",
                    "workspace": os.getcwd(), "core": core}
    sys.stdout.write(MARKER + json.dumps(document, sort_keys=True) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
