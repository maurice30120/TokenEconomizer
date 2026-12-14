#!/usr/bin/env python3
"""Run the Vibe integration harness: the dedicated command for the documented harness run.

    python3 scripts/vibe_harness.py [--capture DIR] [--force-compact]

Builds and installs the native Vibe plugin into an isolated Vibe home, creates a temporary
repository and TokenEconomizer state, and drives a real `vibe -p` (a Vibe 3.2 CLI must be on
PATH) against a scripted OpenAI-compatible provider on loopback — no remote key, no hosted
model, telemetry and update checks off. It then verifies, in order:

  one session (#84)      the full Injected Block and the repo map in the first request, all
                         five native hook events, one fold with native usage (cost unknown),
                         and `--disabled-tools bash` denying execution while bash stays
                         advertised
  side-call isolation   forced write_file and bash calls are denied, with no file written
  fact cycle (#87)       four exercised sessions feed the paid proposer — a nested `vibe -p`
                         side call, opt-in via TE_VIBE_SIDECALL=1 — until a Fact is promoted,
                         and a fifth session receives it in its first request, charged as
                         optimizer overhead; a control run with the switch off makes no side
                         call and learns nothing
  Code Memory (#88)      a session's observed read (the read tool's own structured result)
                         becomes a Code Memory entry grounded by the same proposer hookup, and
                         a later session whose tool call names the Code Memory Signal gets
                         the full Relevant Code Memory in the request that follows post_tool
  Code Memory compaction the verified limit: a compacted turn drops the delivered card and
                         Vibe tells no hook, so it is not re-given in that session; a fresh
                         session gets it again

Switches: `--capture DIR` keeps the Vibe session transcripts under DIR (TE_VIBE_CAPTURE);
`--force-compact` lowers the compaction threshold for the one-session phase (TE_FORCE_COMPACT).
Exit code 0 means every assertion held on the version printed at the end.
"""
import os
import runpy
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    argv = sys.argv[1:]
    env = dict(os.environ)
    if "--capture" in argv:
        i = argv.index("--capture")
        env["TE_VIBE_CAPTURE"] = argv[i + 1]
        del argv[i:i + 2]
    if "--force-compact" in argv:
        env["TE_FORCE_COMPACT"] = "1"
        argv.remove("--force-compact")
    if argv:
        raise SystemExit(__doc__)
    saved = dict(os.environ)
    os.environ.clear()
    os.environ.update(env)
    try:
        runpy.run_path(os.path.join(REPO, "tests", "drivers", "vibe_local.py"),
                       run_name="__main__")
    finally:
        os.environ.clear()
        os.environ.update(saved)


if __name__ == "__main__":
    main()
