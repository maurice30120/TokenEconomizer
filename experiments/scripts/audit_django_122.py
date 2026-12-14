"""Read-only diagnostic of the historical Django c10 artifacts, not a fold or replay."""
import hashlib
import json
import sys
from pathlib import Path


def audit(root):
    stream, = (root / "_streams").glob("*.jsonl")
    snapshot, = (root / "knowledge_state").glob("*.json")
    hashes = {}

    def read(path):
        data = path.read_bytes()
        hashes[str(path.relative_to(root))] = hashlib.sha256(data).hexdigest()
        return data

    state = json.loads(read(snapshot))
    rows = [json.loads(line) for line in read(stream).splitlines()]
    tasks = []
    for row in rows:
        k = row["knowledge"]
        attempt = k["attempts"]
        if (k["series"] != state["repo"] or not attempt["attested"]
                or attempt["executed"] != 1 or attempt["task"] != row["instance"]):
            raise ValueError("Unmatched attempt")
        transcript, = root.glob(f'*__{row["instance"]}__*/transcript.jsonl')
        calls = []
        for line in read(transcript).splitlines():
            blocks = json.loads(line)["message"]["content"]
            if isinstance(blocks, list):
                calls.extend(b for b in blocks if b["type"] == "tool_use")
        reads = []
        mentions = []
        for position, call in enumerate(calls, 1):
            args = call["input"]
            if call["name"] == "file_system.read_file":
                reads.append([position, args["path"]])
            if (call["name"] == "file_system.bash"
                    and "test_qs_combinators.py" in args["command"]):
                mentions.append(position)
        tasks.append(dict(task=row["instance"], read_file=reads, bash_mentions=mentions,
                          ledger=k["ledger"]["per_task"]))

    sessions = state["digest"]["sessions"]
    ids = [r["knowledge"]["attempts"]["attempts"][0]["id"] for r in rows]
    if (len(set(ids)) != len(rows) or len(rows) != state["now"] or len(rows) != 10
            or [s["session"] for s in sessions] != ids[-8:]):
        raise ValueError("Incomplete series or mismatched final window")
    retained = [{"session": s["session"], "path": u["path"], "symbols": sorted(u["symbols"])}
                for s in sessions for u in s["units"]]
    facts = []
    for fact in state["facts"].values():
        spec = fact["spec"]
        facts.append(dict(tick=fact["life"]["promoted_at"],
                          sources=sorted({p["session"] for p in spec["provenance"]["sources"]}),
                          proofs=[[p["path"], p["symbol"]] for p in spec["proof"]]))
    return dict(sha256=hashes, tasks=tasks, final_window=ids[-8:], retained=retained,
                final_facts=facts)


if __name__ == "__main__":
    print(json.dumps(audit(Path(sys.argv[1])), indent=2))
