"""Contract proofs over the declarations one observation returned, and the version identity.

One contract shape, and one rule: a proof is built from the bytes a read or a presented result
returned, at the instant it returned them, and never from a file read later. A contract proof
carries exactly six fields -- `path`, `symbol`, `language`, `grammar_version`, `runtime_version`,
`sha256` -- and names one declaration of the observed version and the fingerprint of its own
tokens, so a later change anywhere in the declaration invalidates it while a comment-only change
does not; a missing, extra or malformed field invalidates the whole contract, and there is no
discriminant and no other contract shape. `file_proof` and `verify_file` are the observed-version
identity -- the path and hash of the bytes a read returned -- which consolidation and the
capture's own bookkeeping keep beside the contract; that identity is never a contract itself.
`crossed_symbols` is what the read-time capture computes: the declarations a window of those
bytes crosses, the range each occupies and the proof of each -- the fold that consumes it never
parses or reads anything.
"""
import hashlib
from collections import Counter
from pathlib import Path


def file_proof(root, path, observed, *, complete):
    """Build a proof only from a complete observation; never hash a later file read."""
    if not complete or not isinstance(observed, bytes):
        return None
    # Identity side: an empty path is tolerated and resolves to the root itself, recorded '.'.
    # Containment is enforced by the shared resolve_in_root policy before anything is returned.
    resolved = resolve_in_root(root, path, allow_empty=True)
    if resolved is None:
        return None
    root, target = resolved
    return {"path": str(target.relative_to(root)), "sha256": hashlib.sha256(observed).hexdigest()}


def verify_file(root, proof):
    """Revalidate the stored observation, failing closed on unreadable files."""
    try:
        path = proof["path"]
    except (KeyError, TypeError):
        return False
    # Identity side: an empty path is tolerated (it resolves to the root, which then fails to
    # read as bytes). resolve_in_root enforces containment BEFORE the read below, so a stored
    # path that escapes the root is never read; a missing/unreadable target fails closed here.
    resolved = resolve_in_root(root, path, allow_empty=True)
    if resolved is None:
        return False
    _root, target = resolved
    try:
        return hashlib.sha256(target.read_bytes()).hexdigest() == proof["sha256"]
    except (OSError, RuntimeError, ValueError, KeyError, TypeError):
        return False


def resolve_in_root(root, path, *, allow_empty=False):
    """Resolve `path` as a file inside `root`, enforcing root containment -- the ONE safe-path
    policy, shared by `verify_proof`, `file_proof`, `verify_file` and the experiment diagnostics,
    so nothing ever reads outside root and a malformed path never reaches a filesystem call.

    Returns the resolved `(root, target)` pair, or None when `path` is not a string, the root is
    unsafe, or the path escapes the root (absolute, `..`, a symlink, a null byte). Resolution
    fails closed on any error, so a hand-edited or hostile path never raises; callers read
    `target` only after this returns a pair, which is what keeps reads inside root.

    The empty string is rejected before any filesystem access by default -- the contract side
    (`verify_proof`) requires a non-empty path. The observed-version identity (`file_proof`,
    `verify_file`) passes `allow_empty=True`: an empty path then resolves to the root itself,
    which `file_proof` records as the relative path '.', preserving the identity/contract
    distinction rather than conflating the two.
    """
    if not isinstance(path, str) or (not path and not allow_empty):
        return None
    try:
        root = Path(root).resolve()
        target = (root / path).resolve()
        target.relative_to(root)
    except (OSError, RuntimeError, ValueError, TypeError):
        return None
    return root, target


# Only grammars whose declaration/name conventions are explicitly supported here.
LANGUAGES = {".py": "python", ".js": "javascript", ".jsx": "javascript",
             ".ts": "typescript", ".tsx": "tsx", ".go": "go", ".rs": "rust",
             ".java": "java", ".c": "c", ".h": "c", ".cpp": "cpp"}
_DECLARATIONS = {"function_definition", "class_definition", "function_declaration",
                 "class_declaration", "method_definition", "method_declaration",
                 "function_item", "struct_item", "enum_item", "interface_declaration",
                 "type_declaration", "struct_specifier", "enum_specifier"}
# Declarations a declaration is named after: the field its container's own name is read from.
_CONTAINERS = {"class_definition": "name", "class_declaration": "name",
               "class_specifier": "name", "struct_specifier": "name",
               "struct_item": "name", "enum_item": "name", "enum_specifier": "name",
               "interface_declaration": "name", "trait_item": "name",
               "impl_item": "type"}


def available_languages():
    """Return extensions whose configured parser can actually be loaded."""
    try:
        from tree_sitter_language_pack import get_parser
    except (ImportError, OSError):
        return {}
    available = {}
    for extension, language in LANGUAGES.items():
        try:
            get_parser(language)
            available[extension] = language
        except Exception:
            continue
    return available


def _parse(data, language):
    """The parsed tree's root, or None when the file does not parse."""
    from tree_sitter_language_pack import get_parser
    tree = get_parser(language).parse(data)
    return None if tree.root_node.has_error else tree.root_node


def _declarations(root_node, data):
    """(node, qualified name) per declaration in the tree, decorators included.

    The name is the one its code designates it by: the container chain it is declared in --
    `Store.read`, `Outer.Inner.go` -- and the bare leaf when no container holds it.
    """
    out = []
    stack = [root_node]
    while stack:
        node = stack.pop()
        if node.type in _DECLARATIONS:
            name = node.child_by_field_name("name")
            if name is None and node.type == "function_definition":
                declarator = node.child_by_field_name("declarator")
                while declarator and declarator.type != "identifier":
                    declarator = declarator.child_by_field_name("declarator")
                name = declarator
            if name:
                # Decorators belong to the declared symbol.
                out.append((node.parent if node.parent and node.parent.type == "decorated_definition"
                            else node, _qualified(node, _text(data, name), data)))
        stack.extend(node.children)
    return out


def _text(data, node):
    """The bytes one node covers, decoded as the name or token they carry."""
    return data[node.start_byte:node.end_byte].decode("utf-8", "replace")


def _first(node, kinds):
    """The first node of one of these types under `node`, in the grammar's own order."""
    queue = [node] if node is not None else []
    while queue:
        current = queue.pop(0)
        if current.type in kinds:
            return current
        queue.extend(current.children)
    return None


def _qualified(node, leaf, data):
    """The name the code designates a declaration by: its containers, outermost first, then the
    leaf. A Go method's container is the type its receiver names, which encloses it in no tree
    but is what tells two `Read`s of one file apart."""
    containers, parent = [], node.parent
    while parent is not None:
        field = _CONTAINERS.get(parent.type)
        name = parent.child_by_field_name(field) if field else None
        if name is not None:
            containers.append(_text(data, name))
        parent = parent.parent
    receiver = _first(node.child_by_field_name("receiver"), {"type_identifier"})
    innermost = [_text(data, receiver)] if receiver else []
    return ".".join([*innermost, *reversed(containers), leaf])


def _node_hash(data, node):
    """One symbol's footprint: its tokens, comments left out."""
    tokens = []
    stack = [node]
    while stack:
        node = stack.pop()
        if "comment" in node.type:
            continue
        if node.children:
            stack.extend(reversed(node.children))
        else:
            value = data[node.start_byte:node.end_byte]
            tokens.append(len(value).to_bytes(8, "big") + value)
    return hashlib.sha256(b"".join(tokens)).hexdigest()


_VERSIONS = {}


def _versions():
    """The grammar and runtime versions a proof records: constant for one process, so read
    once -- a capture computes one proof per declaration its window crossed."""
    if not _VERSIONS:
        from importlib.metadata import version
        _VERSIONS["grammar"] = version("tree-sitter-language-pack")
        _VERSIONS["runtime"] = version("tree-sitter")
    return _VERSIONS


# The exactly six fields a contract proof carries. A missing, extra or malformed field
# invalidates the whole contract; there is no other contract shape and no discriminant.
PROOF_FIELDS = ("path", "symbol", "language", "grammar_version", "runtime_version", "sha256")


def well_formed(proof):
    """Whether a proof is exactly the six contract fields, each a non-empty string: the shape
    verification and comparison both read. Anything else -- a missing, extra or malformed
    field, or not a dict at all -- is an invalid proof, and an invalid proof never verifies or
    compares equal to a valid one."""
    return (isinstance(proof, dict) and set(proof) == set(PROOF_FIELDS)
            and all(isinstance(proof[field], str) and proof[field] for field in PROOF_FIELDS))


def _proof(file, language, symbol, digest):
    versions = _versions()
    return {"path": file["path"], "symbol": symbol,
            "language": language, "grammar_version": versions["grammar"],
            "runtime_version": versions["runtime"], "sha256": digest}


def _resolved(declared, symbol):
    """The qualified name a proposal's `symbol` designates, and why none does.

    The qualified form is the identity a proof is stored and matched under, so a short name is
    resolved to the one declaration whose leaf it is -- a proposer may keep writing the short
    form of a name the file declares once. Two declarations that answer to one name, of one
    leaf or of one qualified form, designate neither: `(None, "symbol-ambiguous")`.
    """
    counts = Counter(name for _node, name in declared)
    name = symbol
    if name not in counts:
        short = [candidate for candidate in counts if candidate.rsplit(".", 1)[-1] == symbol]
        if not short:
            return None, "symbol-absent"
        if len(short) > 1:
            return None, "symbol-ambiguous"
        name = short[0]
    if counts[name] != 1:
        return None, "symbol-ambiguous"
    return name, None


def resolve_symbol(root, path, observed, symbol):
    """The proof a `symbol` proposal is stored with over the observed version, and why there is
    none: `(proof, None)` when one declaration answers to the name -- the proof carries the
    qualified form, a short name resolved to it -- `(None, "symbol-absent")` when the file
    declares none, `(None, "symbol-ambiguous")` when several do, and
    `(None, "symbol-unresolvable")` when its declarations cannot be read at all: no grammar for
    the language, parser unavailable, or a file that does not parse. Only the last is an
    impossibility of analysis, and it is refused by name rather than stood in for by the file.
    """
    file = file_proof(root, path, observed, complete=True)
    language = LANGUAGES.get(Path(path).suffix.lower()) if isinstance(path, str) else None
    if not file or not language or not isinstance(symbol, str) or not symbol:
        return None, "symbol-unresolvable"
    try:
        root_node = _parse(observed, language)
        if root_node is None:
            return None, "symbol-unresolvable"
        declared = _declarations(root_node, observed)
        name, reason = _resolved(declared, symbol)
        if reason is not None:
            return None, reason
        node = next(node for node, declared_name in declared if declared_name == name)
        return _proof(file, language, name, _node_hash(observed, node)), None
    except Exception:
        return None, "symbol-unresolvable"


def symbol_proof(root, path, observed, symbol):
    """Create only an unambiguous proof over the observed version."""
    return resolve_symbol(root, path, observed, symbol)[0]


def symbol_proofs_in(root, path, data, first_line, last_line):
    """Proofs, by qualified name, over every declaration a read of these lines crossed.

    `data` is the file as the read returned it: the proof is over the WHOLE declaration in
    that version, comments excluded, so a later change anywhere in it -- read or not --
    invalidates the proof while a comment-only change does not. A name declared more than
    once in the file -- `read` in two containers being two names, `Store.read` twice being
    one -- is ambiguous and proves nothing.
    """
    return {name: crossed["proof"] for name, crossed
            in crossed_symbols(root, path, data, first_line, last_line)[0].items()}


def crossed_symbols(root, path, data, first_line, last_line):
    """The declarations a window of these lines crosses, with the range each occupies in these
    bytes and the proof over its own tokens: `({name: {"offset", "lines", "proof"}}, reason)`.

    `data` is the file as the read returned it. A declaration is CROSSED when these lines meet
    its bytes at all, whether they covered it whole or stopped inside it: the capture taken at
    the instant of the read is the only moment the bytes are the ones the model was shown, so it
    is the only moment this can be established, and the fold later decides from the stored
    ranges whether the windows of one version covered the declaration between them. Nothing here
    reads the disk, and nothing later may re-derive what it states.

    `reason` names why no declaration can be proved -- `unsupported-language`,
    `unparsed-file`, `no-declaration`, `outside-declaration` (the window meets none),
    `ambiguous-declaration` (every declaration it meets is a name the file repeats) or
    `unreadable-file` (no proof can name these bytes) -- and is None when at least one can.
    """
    language = LANGUAGES.get(Path(path).suffix.lower()) if isinstance(path, str) else None
    file = file_proof(root, path, data, complete=True)
    if not file:
        return {}, "unreadable-file"
    if not language:
        return {}, "unsupported-language"
    try:
        lines = data.decode("utf-8").split("\n")
        if not 1 <= first_line <= last_line <= len(lines):
            return {}, "unreadable-file"
        start = sum(len(line.encode("utf-8")) + 1 for line in lines[:first_line - 1])
        end = start + len("\n".join(lines[first_line - 1:last_line]).encode("utf-8"))
        root_node, reason = _tree(data, language)
        if reason is not None:
            return {}, reason
        declared = _declarations(root_node, data)
        if not declared:
            return {}, "no-declaration"
        occurrences = Counter(name for _, name in declared)
        out, met = {}, 0
        for node, name in declared:
            if node.start_byte >= end or node.end_byte <= start:
                continue
            met += 1
            if occurrences[name] != 1:
                continue
            try:
                out[name] = {"offset": node.start_point.row + 1,
                             "lines": node.end_point.row - node.start_point.row + 1,
                             "proof": _proof(file, language, name, _node_hash(data, node))}
            except Exception:
                continue
        if out:
            return out, None
        return {}, "ambiguous-declaration" if met else "outside-declaration"
    except Exception:
        return {}, "unparsed-file"


def declarations_of(path, data):
    """Every declaration one observed version of a file holds, in file order, and the named reason
    none can be read: `([{"symbol", "content", "offset", "lines"}], reason)`.

    `data` is the file as an observation returned it and `path` names it: the extension says which
    grammar answers, exactly as it does for a proof, and nothing here reads the disk -- a
    declaration's text is the observed version's own. `symbol` is the qualified name the code
    designates it by, the identity a proof is stored and cited under; `offset` and `lines` are the
    1-based window it occupies in the file. This is a listing of what a version DECLARES: `unsupported-language`, `unparsed-file` and `no-declaration` are the reasons a
    symbolic presentation has no code to show for it.
    """
    language = LANGUAGES.get(Path(path).suffix.lower()) if isinstance(path, str) else None
    if not language:
        return [], "unsupported-language"
    try:
        root_node = _parse(data, language)
    except (ImportError, OSError):
        return [], "unsupported-language"
    except Exception:
        return [], "unparsed-file"
    if root_node is None:
        return [], "unparsed-file"
    try:
        declared = _declarations(root_node, data)
        if not declared:
            return [], "no-declaration"
        listed = [{"symbol": name, "content": _text(data, node),
                   "offset": node.start_point.row + 1,
                   "lines": node.end_point.row - node.start_point.row + 1}
                  for node, name in declared]
        return sorted(listed, key=lambda entry: (entry["offset"], entry["lines"])), None
    except Exception:
        return [], "unparsed-file"


def outermost(declarations):
    """The declarations no other declaration of the same file contains, in file order.

    It is what a symbolic presentation shows as a file's code, so a class is not repeated line for
    line by each of its methods. The names of the contained declarations are listed all the same,
    and they stay citable: a child's proof is resolved inside the same observed version, never from
    the text the catalogue happened to render.
    """
    def holds(outer, inner):
        ends = outer["offset"] + outer["lines"], inner["offset"] + inner["lines"]
        return (outer["offset"] <= inner["offset"] and ends[1] <= ends[0]
                and (outer["offset"], outer["lines"]) != (inner["offset"], inner["lines"]))

    return [entry for entry in declarations
            if not any(holds(other, entry) for other in declarations)]


def printed(text):
    """A presented text without the blank lines a printer puts around it.

    Leading and trailing blank lines are dropped -- a `sed -n '9,12p'` ends every line it prints
    with a newline, including the last -- and every other byte is kept, so the comparison against
    a declaration stays exact. Nothing else is normalised: a gutter, a line number, a shell
    prefix or a truncated window survives the trim and matches no declaration.
    """
    lines = text.split("\n")
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines)


def window_of(text, data):
    """The one window of `data` a presented text is: `((offset, lines, total_lines), None)`.

    `text` is what a tool put in front of the agent and `data` the bytes of the file a hint named,
    as they stand at the instant the result was returned -- the only instant at which the two can
    be compared at all. The block of whole lines the text carries (`printed`, so the blank edges a
    printer adds are not part of the window) must occur in the file exactly ONCE: a numbered
    print, a window of a version the file no longer holds or a line a printer wrapped occurs
    nowhere and is `text-not-in-file`, and a block the file repeats designates no range at all and
    is `ambiguous-declaration`. Either way nothing is located, and nothing is filled in.
    """
    if not isinstance(text, str) or not isinstance(data, bytes):
        return None, "text-not-in-file"
    try:
        lines = data.decode("utf-8").split("\n")
    except UnicodeDecodeError:
        return None, "text-not-in-file"
    block = printed(text).split("\n")
    if not block or block == [""]:
        return None, "text-not-in-file"
    spans = _spans(lines, block)
    if not spans:
        return None, "text-not-in-file"
    if len(spans) > 1:
        return None, "ambiguous-declaration"
    first, last = spans[0]
    return (first + 1, last - first + 1, len(data.decode("utf-8").splitlines())), None


def _tree(data, language):
    """The parsed tree of these bytes, and the named reason no declaration can be read from
    them: a grammar that cannot be loaded is a language this repository does not support, and
    anything that does not parse is a file no declaration can be trusted from."""
    try:
        root_node = _parse(data, language)
    except (ImportError, OSError):
        return None, "unsupported-language"
    except Exception:
        return None, "unparsed-file"
    return (root_node, None) if root_node is not None else (None, "unparsed-file")


def _spans(lines, block):
    """Every place one presented block of lines occurs in the file, as 0-based `(first, last)`
    line ranges.

    The block is compared line by line, so only whole lines of this version of the file locate
    it: a window a printer numbered, wrapped or cut matches nowhere (`window_of` turns that into
    `text-not-in-file`). The first line is compared alone before the block is, so a large file
    costs one string comparison per row and not a slice.
    """
    if not block:
        return []
    size = len(block)
    return [(row, row + size - 1) for row in range(len(lines) - size + 1)
            if lines[row] == block[0] and lines[row:row + size] == block]


def verify_proof(root, proof):
    """Revalidate a stored contract against the checkout's current code, failing closed.

    A proof is exactly the six contract fields -- a missing, extra or malformed field
    invalidates the whole contract, without raising -- and verification rebuilds the proof of
    the declaration the stored one names from the file as it stands now: the contract holds
    only while that declaration is still declared, unambiguous, and unchanged in its own
    tokens. There is no file branch and no discriminant: a proof that names no declaration
    proves nothing. The observed-version identity (`file_proof`) is verified by `verify_file`,
    never here.
    """
    if not well_formed(proof):
        return False
    resolved = resolve_in_root(root, proof["path"])
    if resolved is None:
        return False
    root, target = resolved
    try:
        current = symbol_proof(root, proof["path"], target.read_bytes(), proof["symbol"])
        return current == proof
    except (OSError, RuntimeError, ValueError, KeyError, TypeError):
        return False
