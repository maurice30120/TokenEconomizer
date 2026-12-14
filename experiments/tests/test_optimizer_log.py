"""The optimizer log keeps the proposer's whole reply, so one recorded tick can be replayed.

The offline investigation of #95 answers each proposer tick with the reply a paid run logged:
`experiments/scripts/replay_vibe_digest.py` reads it back and admits its candidates against
the digest those sessions built. A reply cut in the log is not a smaller candidate list but
an unparseable one -- the JSON ends mid-string -- so the tick's proposals are gone and the
count that survives is a collection gap reading as a proposer that proposed nothing.

`truncated` says something else: it is `stop_reason == "max_tokens"`, the model's own limit,
and stays `False` for an answer the log happened to cut short. That is why the stored string
has to be the whole answer, with `response_chars` alongside it.
"""
import json

from te_harness import swebench as sw


def test_a_reply_longer_than_the_old_cap_is_logged_whole(tmp_path, monkeypatch):
    """The #102 corpus lost one tick of four this way: a 4 121-character reply stored as 4 000."""
    log = tmp_path / "optimizer_calls.jsonl"
    monkeypatch.setenv("TE_OPTIMIZER_LOG", str(log))
    sw.set_optimizer_context(arm="code-memory-only", instance_id="task-8",
                             model="deepseek-v4-1-flash-1017", agent="vibe",
                             cell="code-memory-only/calculator_s0", run_dir="r")
    facts = [{"id": f"cand-{n}", "claim": "a claim long enough to matter" * 12,
              "sources": [{"ref": "task-1#attempt1/0.0"}]} for n in range(12)]
    text = json.dumps({"extractors": [], "facts": facts})
    try:
        assert len(text) > 4000
        sw._log_optimizer_call("deepseek-v4-1-flash-1017",
                               "You record durable, FILE-SPECIFIC structural Code Memory ...",
                               text, {"input_tokens": 1}, "end_turn")
    finally:
        sw.set_optimizer_context()
    row = json.loads(log.read_text().splitlines()[0])
    assert row["response"] == text
    assert row["response_chars"] == len(text)
    # The tick is replayable: every candidate the model returned is in the logged answer.
    assert json.loads(row["response"])["facts"] == facts
    assert row["truncated"] is False
