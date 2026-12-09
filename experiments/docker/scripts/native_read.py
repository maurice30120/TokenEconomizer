"""Scripted provider for the native Docker session (#140): one real code read, then done.

The decisions live here; the chunks, the usage and the request log are
`provider_server.py`'s and the driver kit's. The tools are named as the CLI advertises them,
so the read is Vibe's own `file_system.read_file` -- the call the plugin's `post_tool` hook
captures and the fold later proves against the file's bytes.

The file it reads is a real file of the run's checkout: `relative_path` below. Nothing here
knows the checkout's absolute path -- the CLI resolves it, which is what makes the observation
the native path's rather than the harness's.
"""
import vibe_local

# The one real read this session makes. It is a path inside the run's checkout.
relative_path = "pkg/alpha.py"


def respond(request):
    """A read of `relative_path` on the first turn, then a plain stop."""
    data = request
    answered = any(m.get("role") == "tool" for m in data.get("messages") or [])
    if answered:
        return vibe_local.text_delta("Read."), "stop"
    names = [t["function"]["name"] for t in data.get("tools") or []]
    read = next((n for n in names if n.endswith("read_file")), None)
    if read is None:
        # A request without the repo's tools -- a compaction summarizer, for one -- has no
        # call to make; answer in text so the turn can proceed.
        return vibe_local.text_delta("Nothing to read here."), "stop"
    return vibe_local.tool_delta(read, {"path": relative_path}), "tool_calls"
