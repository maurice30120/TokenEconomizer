#!/usr/bin/env python3
"""The scripted provider, serving inside a container on the run's own Docker network.

Design D2: one provider container per run, on the per-run network `te-<run_id>`; the session
container reads `TE_VIBE_API_BASE=http://provider:<port>/v1`. This file is that container's
entry point. It binds `0.0.0.0` (never loopback: a loopback bind inside the provider container
answers only the provider), and appends EVERY request it receives to a host-visible
`requests.jsonl` -- that file, not a harness log, is the evidence that delivery reached a model
request.

The scripted kit is the host driver's, not a copy of it: `tests/drivers/vibe_local.py` is
imported from the checkout mounted read-only, and this server inherits its
`Provider` handler, so the streamed chunk shape, the finish reasons and the usage are the
ones the local pilot already exercises. A script module -- also mounted read-only -- supplies
only the decisions:

    respond(request) -> (delta, finish_reason)

`delta` is one of the kit's deltas (`text_delta(...)`, `tool_delta(...)`); a module may also
set `USAGE = {"prompt_tokens": n, "completion_tokens": m}` to state what the call billed.
That is the one thing the kit's handler computes inline and so the one method overridden
below (`do_POST`), kept in step with `vibe_local.Provider.do_POST` on purpose.

    python3 provider_server.py --script /script/native_read.py \\
        --requests /evidence/requests.jsonl --kit /te/tests/drivers --port 8000

Exit status is non-zero when the script module cannot be loaded or the port cannot be bound:
a provider that is not answering must fail the session rather than be mistaken for a silent
model.
"""
import argparse
import importlib.util
import json
import os
import sys
import time
from http.server import ThreadingHTTPServer


def load_module(path, name):
    """Import one file by path (the script module, or the shared kit)."""
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_handler(kit, module, log_path):
    """The kit's `Provider` handler, with the request log and the module's usage."""
    usage = dict(getattr(module, "USAGE", {}) or {})

    class Provider(kit.Provider):
        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            # The evidence line is written before the script is asked to answer: a request
            # that reached the provider is delivered whether or not the answer was usable.
            with open(log_path, "a", encoding="utf-8") as log:
                log.write(json.dumps(data) + "\n")
            delta, reason = module.respond(data)
            billed = dict(prompt_tokens=10, completion_tokens=2)
            billed.update({k: v for k, v in usage.items() if k in billed})
            chunks = [
                dict(id="x", object="chat.completion.chunk", created=1, model="fake",
                     choices=[dict(index=0, delta=delta, finish_reason=None)]),
                dict(id="x", object="chat.completion.chunk", created=1, model="fake",
                     choices=[dict(index=0, delta={}, finish_reason=reason)]),
                dict(id="x", object="chat.completion.chunk", created=1, model="fake", choices=[],
                     usage=dict(total_tokens=billed["prompt_tokens"] + billed["completion_tokens"],
                                **billed)),
            ]
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for chunk in chunks:
                self.wfile.write(("data: " + json.dumps(chunk) + "\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")

    return Provider


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--script", required=True, help="the mounted script module")
    ap.add_argument("--requests", required=True, help="the host-visible requests.jsonl")
    ap.add_argument("--kit", required=True,
                    help="directory holding tests/drivers/vibe_local.py (mounted read-only)")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--ready", default="",
                    help="write this file once the port is bound (the client's readiness)")
    args = ap.parse_args(argv)

    sys.path.insert(0, os.path.dirname(os.path.abspath(args.kit)))
    sys.path.insert(0, args.kit)
    kit = load_module(os.path.join(args.kit, "vibe_local.py"), "vibe_local")
    module = load_module(args.script, "te_provider_script")
    if not callable(getattr(module, "respond", None)):
        print(f"{args.script}: no respond(request) -> (delta, finish_reason)",
              file=sys.stderr)
        return 2
    os.makedirs(os.path.dirname(os.path.abspath(args.requests)), exist_ok=True)
    open(args.requests, "a", encoding="utf-8").close()
    server = ThreadingHTTPServer((args.host, args.port), make_handler(kit, module, args.requests))
    if args.ready:
        os.makedirs(os.path.dirname(os.path.abspath(args.ready)), exist_ok=True)
        with open(args.ready, "w", encoding="utf-8") as fh:
            json.dump({"host": args.host, "port": args.port, "pid": os.getpid(),
                       "bound": time.time()}, fh)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
