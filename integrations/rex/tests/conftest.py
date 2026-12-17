"""Fixtures for the Rex observer's own tests.

Everything under `integrations/rex/` is peripheral: the repository's normal suite (`pytest tests`)
never imports this directory, and these tests never write outside `tmp_path`. They are run
explicitly, from the checkout root:

    PYTHONPATH=. python -m pytest integrations/rex/tests -q
"""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REX = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(REX))
for path in (ROOT, REX):
    if path not in sys.path:
        sys.path.insert(0, path)


def fact(fid, claim="A mechanism.", rev=1, path="tokeneconomizer/plugin/store.py",
         symbol="Store.read", state="ACTIVE"):
    """One Code Memory as the stock file holds it, in the shape `te` writes.

    Only what the observer reads is filled in: the spec's id, claim, revision and proofs (the
    files and symbols it covers), and the lifecycle state. The proofs' hashes are opaque here --
    the observer never shows or compares them.
    """
    return {"spec": {"id": fid, "claim": claim, "injection": claim, "rev": rev,
                     "proof": [{"kind": "symbol", "path": path, "symbol": symbol,
                                "sha256": "0" * 64}],
                     "provenance": {"sources": [{"path": path, "session": "s0",
                                                 "symbol": symbol}]}},
            "life": {"state": state}}


def stock(**facts):
    """A stock document holding the given `id=fact(...)` entries."""
    return {"repo": "owner/repo", "now": len(facts), "facts": dict(facts)}


def write_stock(path, document):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        json.dump(document, fh, indent=2, sort_keys=True)
    return path


def append_events(path, *events):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="") as fh:
        for event in events:
            fh.write(json.dumps(event, sort_keys=True) + "\n")
    return path


def injection(fid, at=1000.0, signal="Store.read", trigger="tool", session="sess-1", **extra):
    """A `code_memory` event exactly as `LiveController._log` writes it (see the core)."""
    event = dict(kind="code_memory", code_memory_id=fid, signal=signal, trigger=trigger,
                 when="after_call", read_before=False, tool="Read", at=at, session_id=session,
                 shadow=False)
    event.update(extra)      # a caller may state any field differently, shadow included
    return event


@pytest.fixture
def paths(tmp_path):
    """The two files the observer watches, in a temporary state directory."""
    return {"events": str(tmp_path / "events.jsonl"),
            "stock": str(tmp_path / "mechanisms" / "code_memory_state" / "owner__repo.json")}
