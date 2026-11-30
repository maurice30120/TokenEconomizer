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
    """(node, name) per declaration in the tree, decorators included."""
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
                            else node, data[name.start_byte:name.end_byte].decode("utf-8", "replace")))
        stack.extend(node.children)
    return out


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


def _proof(file, language, symbol, digest):
    from importlib.metadata import version
    return {"kind": "symbol", "path": file["path"], "symbol": symbol,
            "language": language, "grammar_version": version("tree-sitter-language-pack"),
            "runtime_version": version("tree-sitter"), "sha256": digest}


# Why a symbol proof could not be built: the name is not declared, it is declared more than
# once, or its declaration cannot be read (no grammar, no parser, a file that does not parse, a
# form Knowledge does not recognise). Admission refuses the first two and proves the whole file
# for the last.
SYMBOL_ABSENT = "symbol-absent"
SYMBOL_AMBIGUOUS = "symbol-ambiguous"
SYMBOL_UNREADABLE = "symbol-unreadable"


def _mentions(root_node, data, symbol):
    """Whether the tree names `symbol` anywhere -- as a declaration's identifier, a reference or a
    property. A declaration form Knowledge does not recognise still shows the name this way, so
    the name is unread rather than absent."""
    stack = [root_node]
    while stack:
        node = stack.pop()
        if node.type.endswith("identifier"):
            if data[node.start_byte:node.end_byte].decode("utf-8", "replace") == symbol:
                return True
        stack.extend(node.children)
    return False


def resolve_symbol_proof(root, path, observed, symbol):
    """The proof for `symbol` over the observed version, and why one cannot be built: `(proof,
    None)` when it can, else `(None, reason)` with one of `SYMBOL_ABSENT`, `SYMBOL_AMBIGUOUS` or
    `SYMBOL_UNREADABLE`."""
    file = file_proof(root, path, observed, complete=True)
    language = LANGUAGES.get(Path(path).suffix.lower()) if isinstance(path, str) else None
    if not file or not language or not isinstance(symbol, str) or not symbol:
        return None, SYMBOL_UNREADABLE
    try:
        root_node = _parse(observed, language)
    except Exception:
        return None, SYMBOL_UNREADABLE
    if root_node is None:
        return None, SYMBOL_UNREADABLE
    try:
        declared = _declarations(root_node, observed)
        matches = [node for node, name in declared if name == symbol]
        if len(matches) > 1:
            return None, SYMBOL_AMBIGUOUS
        if not matches:
            # A declaration form Knowledge does not recognise leaves the name unread, not absent:
            # the whole file still proves the source.
            return None, (SYMBOL_UNREADABLE if _mentions(root_node, observed, symbol)
                          else SYMBOL_ABSENT)
        return _proof(file, language, symbol, _node_hash(observed, matches[0])), None
    except Exception:
        return None, SYMBOL_UNREADABLE


def symbol_proof(root, path, observed, symbol):
    """Create only an unambiguous proof over the observed version."""
    return resolve_symbol_proof(root, path, observed, symbol)[0]


def symbol_proofs_in(root, path, data, first_line, last_line):
    """Proofs, by name, over every declaration a read of these lines crossed.

    `data` is the file as the read returned it: the proof is over the WHOLE declaration in
    that version, comments excluded, so a later change anywhere in it -- read or not --
    invalidates the proof while a comment-only change does not. A name declared more than
    once in the file is ambiguous and proves nothing.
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
