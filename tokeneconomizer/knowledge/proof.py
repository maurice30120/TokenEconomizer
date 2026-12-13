"""File contracts over bytes captured by a complete, trustworthy observation."""
import hashlib
from collections import Counter
from pathlib import Path


def file_proof(root, path, observed, *, complete):
    """Build a proof only from a complete observation; never hash a later file read."""
    if not complete or not isinstance(observed, bytes):
        return None
    try:
        root = Path(root).resolve()
        target = (root / path).resolve()
        relative = target.relative_to(root)
    except (OSError, RuntimeError, TypeError, ValueError):
        return None
    return {"path": str(relative), "sha256": hashlib.sha256(observed).hexdigest()}


def verify_file(root, proof):
    """Revalidate the stored observation, failing closed on unreadable files."""
    try:
        root = Path(root).resolve()
        target = (root / proof["path"]).resolve()
        target.relative_to(root)
        return hashlib.sha256(target.read_bytes()).hexdigest() == proof["sha256"]
    except (OSError, RuntimeError, ValueError, KeyError, TypeError):
        return False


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


def _proof(file, language, symbol, digest):
    versions = _versions()
    return {"kind": "symbol", "path": file["path"], "symbol": symbol,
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
    impossibility of analysis, which is what a whole-file proof may stand in for.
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
    language = LANGUAGES.get(Path(path).suffix.lower()) if isinstance(path, str) else None
    file = file_proof(root, path, data, complete=True)
    if not language or not file:
        return {}
    try:
        lines = data.decode("utf-8").split("\n")
        if not 1 <= first_line <= last_line <= len(lines):
            return {}
        start = sum(len(line.encode("utf-8")) + 1 for line in lines[:first_line - 1])
        end = start + len("\n".join(lines[first_line - 1:last_line]).encode("utf-8"))
        root_node = _parse(data, language)
        if root_node is None:
            return {}
        declared = _declarations(root_node, data)
        occurrences = Counter(name for _, name in declared)
        out = {}
        for node, name in declared:
            if occurrences[name] != 1 or node.start_byte >= end or node.end_byte <= start:
                continue
            try:
                out[name] = _proof(file, language, name, _node_hash(data, node))
            except Exception:
                continue
        return out
    except Exception:
        return {}


def declarations_of(path, data):
    """Every declaration one observed version of a file holds, in file order, and the named reason
    none can be read: `([{"symbol", "content", "offset", "lines"}], reason)`.

    `data` is the file as an observation returned it and `path` names it: the extension says which
    grammar answers, exactly as it does for a proof, and nothing here reads the disk -- a
    declaration's text is the observed version's own. `symbol` is the qualified name the code
    designates it by, the identity a proof is stored and cited under; `offset` and `lines` are the
    1-based window it occupies in the file. Like the matchers, this is a listing of what a version
    DECLARES: `unsupported-language`, `unparsed-file` and `no-declaration` are the reasons a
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


def _printed(text):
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


def _current(root, path, data):
    """The file a matcher reads over: its proof, the bytes of its current version and the
    language its extension names -- or the named reason there is none.

    `data` is what the caller already holds, or None for the file at `root`; either way a matcher
    answers for one version of one file, so both of them below start here.
    """
    language = LANGUAGES.get(Path(path).suffix.lower()) if isinstance(path, str) else None
    if not language:
        return None, None, None, "unsupported-language"
    root = Path(root)
    if data is None:
        try:
            target = (root.resolve() / path).resolve()
            target.relative_to(root.resolve())
            data = target.read_bytes()
        except (OSError, RuntimeError, TypeError, ValueError):
            return None, None, None, "unreadable-file"
    file = file_proof(root, path, data, complete=True)
    if not file:
        return None, None, None, "unreadable-file"
    return file, data, language, None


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


def _unit(file, data, language, node, name, reads):
    """The declaration one proof establishes, in the shape a captured window already has: the
    file's version, the declaration's own source, its symbol proof under the qualified name the
    code designates it by, and the 1-based windows a read of it returned."""
    total = len(data.decode("utf-8", "replace").splitlines())
    return {"version": file["sha256"], "content": _text(data, node),
            "symbols": {name: _proof(file, language, name, _node_hash(data, node))},
            "observed": {"reads": list(reads), "total_lines": total}}


def _spans(lines, block):
    """Every place one presented block of lines occurs in the file, as 0-based `(first, last)`
    line ranges.

    The block is compared line by line, so only whole lines of this version of the file locate
    it: a window a printer numbered, wrapped or cut matches nowhere, exactly as `_printed`'s
    exact comparison refuses it for a whole declaration. The first line is compared alone before
    the block is, so a large file costs one string comparison per row and not a slice.
    """
    if not block:
        return []
    size = len(block)
    return [(row, row + size - 1) for row in range(len(lines) - size + 1)
            if lines[row] == block[0] and lines[row:row + size] == block]


def _owner(declared, first, last):
    """The index of the innermost declaration whose own lines contain this range, or None when
    the range lies outside every declaration.

    Innermost, because a method's body lies inside its class as well, and the declaration a
    fragment certifies is the one whose every line it could cover: a class is assembled only from
    pieces that cover the class's own lines, never from one method's.
    """
    covering = [(node.start_point.row, index) for index, (node, _name) in enumerate(declared)
                if node.start_point.row <= first and last <= node.end_point.row]
    return max(covering)[-1] if covering else None


def match_declaration(root, path, text, data=None):
    """The declaration one presented text IS in the file's current version, and why it is none:
    `(declaration, None)` or `(None, reason)`.

    `text` is the code the conversation actually put in front of the agent -- what a shell
    printed, what another agent's viewer showed, what a read no reader recognised returned --
    and `data` the bytes of `path` at `root`, read here when the caller does not already hold
    them. Only an exact match of ONE whole declaration counts. Leading and trailing blank lines
    are dropped (`_printed`) and nothing else is normalised, so an incomplete excerpt, a
    line-number gutter, an older version of the declaration or a window that stops
    mid-declaration matches nothing: the disk locates and verifies the declaration the
    conversation presented, and never fills a gap in it.

    Two declarations spelled identically are two identities and designate neither
    (`ambiguous-declaration`) -- so is a declaration whose qualified name the file repeats,
    which no proof could verify afterwards. The other reasons are `unsupported-language`,
    `unreadable-file`, `unparsed-file`, `no-declaration` and `partial-declaration`, and the last
    is no refusal: a text that is a PIECE of one declaration is what `match_fragments` assembles
    from several.

    The `declaration` is what the file establishes, in the shape a captured window already has:
    the file's version, the declaration's own source, its symbol proof under the qualified name
    the code designates it by, and the 1-based window it occupies.
    """
    file, data, language, reason = _current(root, path, data)
    if reason is not None:
        return None, reason
    root_node, reason = _tree(data, language)
    if reason is not None:
        return None, reason
    try:
        declared = _declarations(root_node, data)
        if not declared:
            return None, "no-declaration"
        wanted = _printed(text) if isinstance(text, str) else None
        found = [(node, name) for node, name in declared if _text(data, node) == wanted]
        if len(found) > 1:
            return None, "ambiguous-declaration"
        if not found:
            return None, "partial-declaration"
        node, name = found[0]
        if sum(1 for _node, other in declared if other == name) != 1:
            return None, "ambiguous-declaration"
        first = node.start_point.row + 1
        lines = node.end_point.row - node.start_point.row + 1
        return _unit(file, data, language, node, name, [{"offset": first, "lines": lines}]), None
    except Exception:
        return None, "unparsed-file"


def match_fragments(root, path, texts, data=None):
    """The declarations these presented fragments assemble in the file's current version, and
    the named reasons an assembly was refused: `([(declaration, used), ...], reasons)`, where
    `used` are the indexes of the texts that contributed.

    `texts` are the pieces the conversation put in front of the agent, in read order, and `data`
    the bytes of `path` at `root`, read here when the caller does not already hold them. One
    grammar answers for both this and `match_declaration`, and one rule: the disk locates and
    verifies the code the conversation presented, and never supplies a line nobody read.

    Each fragment is located as a block of whole lines of the file, so a piece of an older
    version, a numbered print or a window a printer wrapped occurs nowhere and is
    `fragment-elsewhere`. Every place a fragment occurs must lie inside ONE and the same
    declaration (`ambiguous-declaration` otherwise, never a guess) -- a fragment that occurs
    twice inside one declaration is that declaration -- so a piece that kept no `def`/`class`
    line is still attributable, and a line two declarations share designates neither.

    A declaration then assembles only when the fragments cover EVERY one of its lines: one
    uncovered line (`uncovered-line`) and it is no observation at all. Fragments of one line
    agree by construction, both being lines of this file, so an overlap is deduplicated rather
    than arbitrated, and the declaration keeps its own source, its own symbol proof and the
    range of every fragment that contributed. Two declarations spelled identically are two
    identities and designate neither, exactly as for a whole one. The other reasons are
    `unsupported-language`, `unreadable-file`, `unparsed-file` and `no-declaration`.
    """
    file, data, language, reason = _current(root, path, data)
    if reason is not None:
        return [], Counter({reason: 1})
    root_node, reason = _tree(data, language)
    if reason is not None:
        return [], Counter({reason: 1})
    reasons = Counter()
    try:
        declared = _declarations(root_node, data)
        if not declared:
            return [], Counter({"no-declaration": 1})
        lines = data.decode("utf-8", "replace").split("\n")
        owners = {}
        for index, text in enumerate(texts):
            block = _printed(text).split("\n") if isinstance(text, str) else []
            spans = _spans(lines, block)
            if not spans:
                reasons["fragment-elsewhere"] += 1
                continue
            attributed = [_owner(declared, first, last) for first, last in spans]
            if None in attributed or len(set(attributed)) != 1:
                reasons["ambiguous-declaration"] += 1
                continue
            owners.setdefault(attributed[0], []).append((index, spans))
        assembled = []
        for owner in sorted(owners):
            node, name = declared[owner]
            covered, kept, used = set(), set(), []
            for index, spans in owners[owner]:
                for first, last in spans:
                    covered.update(range(first, last + 1))
                kept.add((spans[0][0] + 1, spans[0][1] - spans[0][0] + 1))
                used.append(index)
            if any(row not in covered
                   for row in range(node.start_point.row, node.end_point.row + 1)):
                reasons["uncovered-line"] += 1
                continue
            if sum(1 for _node, other in declared if other == name) != 1:
                reasons["ambiguous-declaration"] += 1
                continue
            reads = [{"offset": first, "lines": count} for first, count in sorted(kept)]
            assembled.append((_unit(file, data, language, node, name, reads), used))
        return assembled, reasons
    except Exception:
        return [], Counter({"unparsed-file": 1})


def verify_proof(root, proof):
    if not isinstance(proof, dict):
        return False
    if proof.get("kind") is None or proof.get("kind") == "file":
        return verify_file(root, proof)
    if proof.get("kind") != "symbol":
        return False
    try:
        root = Path(root).resolve()
        target = (root / proof["path"]).resolve()
        target.relative_to(root)
        current = symbol_proof(root, proof["path"], target.read_bytes(), proof["symbol"])
        return current == proof
    except (OSError, RuntimeError, ValueError, KeyError, TypeError):
        return False
