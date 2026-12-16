"""Mention detection: what a tool call names, read from the host's own report of it.

`named_files` is the seam both callers share: the gate that admits Code Memory after a tool
call and the recorder of what the session named take their answer from here, nowhere else.
It used to live on the host adapter; it reads only the host's existing `tool_call` contract
and its capabilities, so the adapter stays free of Code Memory and no adapter changes.

A bare file name in free text names a file only when the workspace holds a single file by that
name: an ambiguous name names nothing and nothing is delivered on it (#220 Lot 2). No homonym
is arbitrated between, on the stock or otherwise, so an entry on one of them changes no
answer; the question is asked of the tree, by `workspace.Workspace`, once per name and once
per call. A written path that resolves to one file is untouched by that rule.

A symbol's bare name obeys the same shape of rule, asked of the declarations rather than of the
tree: a qualified name two observed files declare designates neither, so a mention of it
delivers nothing unless the call also named one of those files -- by a path it wrote, or by a
bare name the workspace resolves to one file. The stock does not arbitrate there either -- a
declaration one of the homonyms proves is not evidence that the call meant it -- and no symbol
index is consulted: what a call's text says, plus the paths it wrote, is all this seam reads.

Each such veto is recorded for the caller that asks for it (#223): the name, the candidate files
the stock knows, and the reason. Nothing is counted, indexed or logged from here -- the caller
owns the log -- and a mention with one candidate, or one the call resolved, records nothing.
"""
import ntpath
import os
import re

from .stage import FILE_NAME, match_strength
from .workspace import Workspace

_PATH_PREFIX = r"(?:[A-Za-z]:[\\/]|/|\.\.?/|[\w.-]+/)"
_EXPLICIT_PATH_RE = re.compile(
    rf'''(?<![\w:/.-])(?:"({_PATH_PREFIX}[^"\n]+)"|'({_PATH_PREFIX}[^'\n]+)'|'''
    rf'''({_PATH_PREFIX}[\w.\\/~-]+))''')


def named_files(host, p, signals=(), cwd="", root="", vetoes=None):
    """The workspace files this tool call names, strongest mention first, as
    `(signal, path, strength, kind)` tuples -- the signal the call's text named, the
    workspace-relative file it belongs to, how strongly it matched, and whether that signal
    is a symbol or the file itself; [] when the call names none. The signal is kept apart
    from the file it belongs to: a matched symbol is not a mention of the file it was
    inferred in, and the kind is the one the Code Memory's contract carries, never a guess
    from the signal's shape.

    A mention is a Code Memory Signal found in the call's text -- its symbol as its whole name,
    a dotted chain included, its path, or its bare file name when the workspace holds one file
    by that name -- whatever the tool: a shell `grep`, `sed` or `cat` naming a covered file,
    an edit or a write naming it, a host tool with its own name for reading. `signals` triples
    each nameable signal with the workspace-relative file it belongs to and what it is. A
    mention is never a parsed command: no shell parser lives here, so an `ls` naming a covered
    file and a `cat > file` writing over one name it too, and a search that shows three lines
    of a file names as much as a full read; the Contract check at injection time, not this
    trigger, covers the stale card that can follow.

    A failed call names nothing. Structured paths and simple explicit paths in text are
    checked against the workspace; shell expressions are not interpreted.

    `vetoes`, when a list, receives one record per symbol mention this call's ambiguity
    discarded -- `{"name": the qualified name, "candidates": the workspace files the stock
    knows that declare it, "reason": "symbol-ambiguous"}` -- so the caller can trace it. It is
    the same answer the mention got either way: the veto is not what the argument decides.
    """
    name, args, _text, code = host.tool_call(p)
    response = p.get("tool_response") or p.get("tool_result")
    if (code is not None and code != 0) or (
            isinstance(response, dict) and (response.get("isError") or response.get("is_error"))):
        return []

    def resolve(path):
        try:
            if os.name != "nt" and ntpath.splitdrive(path)[0]:
                return None
            workspace = os.path.realpath(root)
            full = os.path.realpath(os.path.join(cwd or workspace, path))
            if os.path.commonpath((workspace, full)) == workspace:
                return os.path.normcase(full)
        except (ValueError, OSError):
            return None

    # Keep the original spelling for ranking, but never let a path donate its
    # basename (or a suffix) to a different file. Free text can still name it.
    paths = {}

    def extract(match):
        path = next(g for g in match.groups() if g is not None)
        target = resolve(path)
        if target:
            paths.setdefault(target, []).append(path)
        return " "

    free = []
    for key, value in args.items():
        if not isinstance(value, str) or not value:
            continue
        value = value.replace("\\", "/")
        if key in ("path", "file_path"):
            target = resolve(value)
            if not target:
                return []
            paths.setdefault(target, []).append(value)
        else:
            free.append(_EXPLICIT_PATH_RE.sub(extract, value))
    text = " ".join(free)
    # A symbol's name is not its identity: two files may declare the same qualified name, and a
    # mention of the bare name then designates neither. The stock is where the declarations are
    # known from, so the name is ambiguous when it answers to more than one file there -- and only
    # a file the call NAMED, by a path it wrote or by a bare name the workspace resolves to one
    # file, can say which declaration was meant. The stock never arbitrates: an entry on one
    # homonym is not evidence that the call meant it.
    homonymous = {}
    for signal, file, kind in signals:
        if kind == "symbol":
            files = homonymous.setdefault(signal, [])
            if file not in files:
                files.append(file)
    named, tree = {}, None
    file_named = set()
    for signal, file, kind in signals:
        target = (os.path.normcase(os.path.realpath(os.path.join(root, file)))
                  if paths else None)
        candidate = text
        if target in paths:
            candidate = " ".join([text, *paths[target]])
        strength = match_strength(candidate, signal, kind)
        if strength == FILE_NAME and kind == "file" and target not in paths:
            # A bare name in free text names a file only when the workspace holds one file by
            # that name: an ambiguous one names nothing, and nothing is arbitrated on the
            # stock, so a homonym carrying no entry of its own still vetoes the mention. A
            # path an argument resolved to is untouched -- it already designates one file.
            try:
                tree = tree if tree is not None else Workspace(root)
                strength = 0 if tree.ambiguous(file) else strength
            except Exception:
                # Fail CLOSED for this mention alone: a question about the tree that cannot be
                # answered drops the name rather than guessing one -- the same answer an
                # ambiguous name gets, and the call's other mentions still stand. Nothing is
                # logged: no seam from a mechanism reaches `errors.log` (the plugin owns that
                # file and a mechanism may not import it), so the swallow is silent by
                # construction. `code_memory/README.md` states that gap; this is not the hook's
                # own fail-open boundary (`plugin/hook.py`), which does log a traceback.
                strength = 0
        if not strength:
            continue
        if kind == "file":
            file_named.add(file)
        if strength > named.get((signal, file, kind), 0):
            named[(signal, file, kind)] = strength
    # The symbol half, once every file the call named is known: a qualified name two files
    # declare names a declaration only where the call also named one of those files. A dropped
    # mention is this mention's alone -- the call's other mentions stand, and a multisymbol
    # entry stays reachable through any symbol the call did identify. Each drop is recorded for
    # the caller's trace (#223), but only where the mention resolved to NO candidate file: one
    # the call disambiguated is not an ambiguity, so it leaves no record. The veto itself is
    # what it was, and nothing here counts.
    kept = {}
    for (signal, file, kind), strength in named.items():
        candidates = homonymous.get(signal, ()) if kind == "symbol" else ()
        if len(candidates) > 1 and file not in file_named:
            if vetoes is not None and not set(candidates) & file_named:
                record = {"name": signal, "candidates": sorted(candidates),
                          "reason": "symbol-ambiguous"}
                if record not in vetoes:
                    vetoes.append(record)
            continue
        kept[(signal, file, kind)] = strength
    return sorted(((signal, file, strength, kind)
                   for (signal, file, kind), strength in kept.items()),
                  key=lambda named_file: -named_file[2])
