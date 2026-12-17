"""One repository's learning state as the plugin writes it, for the tests that read or remove it.

`seed_learning_state` writes the files `tokeneconomizer` keeps for one repository under
`$TOKENECONOMIZER_HOME`, split into the two lists a test needs: what a Vibe blank slate removes
(`gone`) and what it must leave alone (`kept`). Both are literals of the on-disk names, taken from
the inventory in `docs/PLUGIN.md` -- not derived from the code that deletes them -- so a change to
either side shows up as a failure rather than agreeing with itself.
"""
import json
import os


def seed_learning_state(root_path, *, host="vibe", key="owner__repo-0123456789",
                        label="owner/repo", stock="stock"):
    """One repository's learning state, as the plugin writes it, plus what must survive.

    Returns the paths the reset is expected to remove and the ones it is expected to keep, so a
    test never has to restate the inventory: it reads it from here.
    """
    repo_dir = os.path.join(str(root_path), "repos", key)
    store = os.path.join(repo_dir, host)
    gone, kept = {}, {}

    def write(path, text="x\n"):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def mkdir(path):
        os.makedirs(path, exist_ok=True)
        return path

    gone["session"] = write(os.path.join(store, "sessions", "sess-1.json"), "{}\n")
    gone["folded"] = write(os.path.join(store, "folded.json"), '{"sess-1": {}}\n')
    gone["injection"] = write(os.path.join(store, "injection.json"),
                              '{"rendered": "- old fact\\n"}\n')
    gone["envfacts"] = write(os.path.join(store, "mechanisms", "envfacts_state",
                                          label.replace("/", "__") + ".json"), '{"facts": {}}\n')
    gone["manual"] = write(os.path.join(store, "mechanisms", "manual_state",
                                        label.replace("/", "__") + ".json"),
                           '{"facts": {}, "window": []}\n')
    gone["stock"] = write(os.path.join(store, "mechanisms", "code_memory_state", stock + ".json"),
                          '{"facts": {}}\n')
    gone["captures"] = write(os.path.join(store, "mechanisms", "code_memory_captures",
                                         "sess-1", "cap.json"), "{}\n")

    kept["repo_config"] = write(os.path.join(repo_dir, "config.json"), '{"shadow": false}\n')
    kept["repo"] = write(os.path.join(repo_dir, "repo.json"),
                         json.dumps({"key": key, "label": label}) + "\n")
    kept["history"] = write(os.path.join(store, "history.json"), '{"state": "done"}\n')
    kept["ledger"] = write(os.path.join(store, "ledger.jsonl"), '{"kind": "session"}\n')
    kept["untool"] = write(os.path.join(store, "untool.json"), "{}\n")
    kept["untool_applied"] = write(os.path.join(store, "untool_applied.json"), "{}\n")
    kept["envelope"] = write(os.path.join(store, "envelope.json"), "{}\n")
    kept["notices"] = write(os.path.join(store, "notices.json"), "{}\n")
    kept["sidecalls"] = write(os.path.join(store, "sidecalls.json"), "{}\n")
    kept["events"] = write(os.path.join(store, "events.jsonl"), '{"kind": "code_memory"}\n')
    kept["interface_state"] = write(os.path.join(store, "mechanisms", "interface_state",
                                                 "x.json"), "{}\n")
    kept["knowledge_state"] = write(os.path.join(store, "mechanisms", "knowledge_state",
                                                 "old.json"), "{}\n")
    kept["pins"] = write(os.path.join(str(root_path), "sessions", host, "sess-1.json"),
                         '{"key": "%s"}\n' % key)
    kept["catalog"] = write(os.path.join(str(root_path), "hosts", host, "catalog.json"), "{}\n")
    mkdir(os.path.join(str(root_path), "locks", host))
    return {"repo_dir": repo_dir, "store": store, "gone": gone, "kept": kept}
