"""The comparative lane: the historical harness under Docker, with no plugin on it (#154/#155).

`#154` (11 December 2026) puts the main comparison back on TokenEconomizer/Microsoft's
historical architecture. The benchmark orchestrates the mechanisms; the agent's container
carries neither the plugin's install nor its hooks. `te_bench.comparative` states that
protocol and refuses a lane that breaks it; this package is the lane it can accept.

What it reuses, deliberately, is the whole of `te_harness.swebench`: the official SWE-bench
image at `base_commit`, the real CLI bind-mounted into it, the spiral guard's container-side
install, the diff capture and the official grader. The only differences are the three the
protocol is about:

  * no plugin bundle, no `TE_KNOWLEDGE`, no plugin hook -- the agent runs the CLI as the image
    ships it (`plugin_learning = False`, and `te_bench.comparative.require_no_plugin_lane`
    would refuse this package's sibling `te_harness.docker_native` here);
  * `retry = 1`: one invocation per task, and the trace is what proves it
    (`te_bench.comparative.attest_task` reads `transcript.jsonl`, not this attribute);
  * Knowledge, when the arm activates it, is delivered by the harness: the driver's own
    `after_tool` hook answers the agent's `PostToolUse` hook over
    `te_bench.knowledge_channel`'s unix socket, mounted into the container. The engine,
    contracts, admission and proposer underneath are the product's, in the driver, exactly as
    on the historical Web-Bench lane -- nothing about Knowledge is re-implemented here.

A lane this package has no class for is an ERROR, never a fallback to the plugin-native lane:
running two learners under a comparative arm's name is the double learning #154 removes.
"""
from .swebench import (HISTORICAL_SPEC, RUNNERS, ComparativeClaudeRunner,
                       build, make_runner)

__all__ = ["HISTORICAL_SPEC", "RUNNERS", "ComparativeClaudeRunner",
           "build", "make_runner"]
