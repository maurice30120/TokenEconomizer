"""Mention detection: what a tool call names, read from the host's own report of it.

`named_files` is the seam both callers share: the gate that admits Code Memory after a tool
call and the recorder of what the session named take their answer from here, nowhere else.
It used to live on the host adapter; it reads only the host's existing `tool_call` contract
and its capabilities, so the adapter stays free of Code Memory and no adapter changes.
"""
import ntpath
import os
import re

from .stage import match_strength

_PATH_PREFIX = r"(?:[A-Za-z]:[\\/]|/|\.\.?/|[\w.-]+/)"
_EXPLICIT_PATH_RE = re.compile(
    rf'''(?<![\w:/.-])(?:"({_PATH_PREFIX}[^"\n]+)"|'({_PATH_PREFIX}[^'\n]+)'|'''
    rf'''({_PATH_PREFIX}[\w.\\/~-]+))''')


def named_files(host, p, signals=(), cwd="", root=""):
    """The workspace files this tool call names, strongest mention first, as
    `(signal, path, strength, kind)` tuples -- the signal the call's text named, the
    workspace-relative file it belongs to, how strongly it matched, and whether that signal
    is a symbol or the file itself; [] when the call names none. The signal is kept apart
    from the file it belongs to: a matched symbol is not a mention of the file it was
    inferred in, and the kind is the one the Code Memory's contract carries, never a guess
    from the signal's shape.

    A mention is a Code Memory Signal found in the call's text -- its symbol as its whole name,
    a dotted chain included, its path, or its bare file name -- whatever the tool: a shell `grep`,
    `sed` or `cat` naming a covered file, an edit or a write naming it, a host tool with its own
    name for reading. `signals` triples each nameable signal with the workspace-relative file
    it belongs to and what it is. A mention is never a parsed command: no shell parser lives
    here, so an `ls` naming a covered file and a `cat > file` writing over one name it too,
    and a search that shows three lines of a file names as much as a full read; the Contract
    check at injection time, not this trigger, covers the stale card that can follow.

    A failed call names nothing. Structured paths and simple explicit paths in text are
    checked against the workspace; shell expressions are not interpreted.
    """
    name, args, _text, code = host.tool_call(p)
    response = p.get("tool_response") or p.get("tool_result")
    if (code is not None and code != 0) or (
            isinstance(response, dict) and (response.get("isError") or response.get("is_error"))):
        return []

    def outside(path):
        try:
            if os.name != "nt" and ntpath.splitdrive(path)[0]:
                return True
            workspace = os.path.realpath(root)
            full = os.path.realpath(os.path.join(cwd, path))
            return os.path.commonpath((workspace, full)) != workspace
        except (ValueError, OSError):
            return True

    path = args.get("file_path") or args.get("path")
    if isinstance(path, str) and path and outside(path):
        return []
    text = " ".join(str(v) for v in args.values() if isinstance(v, str)).replace("\\", "/")
    # Mask only clear paths, so a separate workspace signal in the same call remains
    # eligible. Dynamic shell expressions, expansions and changed directories are unknown.
    text = _EXPLICIT_PATH_RE.sub(
        lambda m: " " if outside(next(g for g in m.groups() if g is not None)) else m.group(),
        text)
    named = {}
    for signal, file, kind in signals:
        strength = match_strength(text, signal, kind)
        if strength and strength > named.get((signal, file, kind), 0):
            named[(signal, file, kind)] = strength
    return sorted(((signal, file, strength, kind)
                   for (signal, file, kind), strength in named.items()),
                  key=lambda named_file: -named_file[2])
