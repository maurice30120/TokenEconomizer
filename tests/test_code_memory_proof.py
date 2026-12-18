import hashlib
import os

from tokeneconomizer.code_memory.proof import file_proof, verify_file

# The exactly six fields a contract proof carries, as spec #247 states them. This is the
# test's own literal, deliberately independent of any constant the product defines.
SIX_FIELDS = {"path", "symbol", "language", "grammar_version", "runtime_version", "sha256"}


def test_file_proof_attests_observed_bytes_and_can_recover(tmp_path):
    path = tmp_path / "source.txt"
    path.write_bytes(b"original\n")
    proof = file_proof(tmp_path, "source.txt", b"original\n", complete=True)
    assert proof is not None
    assert verify_file(tmp_path, proof)
    path.write_bytes(b"changed\n")
    assert not verify_file(tmp_path, proof)
    path.unlink()
    assert not verify_file(tmp_path, proof)
    path.write_bytes(b"original\n")
    assert verify_file(tmp_path, proof)


def test_partial_or_unverifiable_observation_is_not_a_proof(tmp_path):
    assert file_proof(tmp_path, "source.txt", b"prefix", complete=False) is None
    assert file_proof(tmp_path, "source.txt", "text", complete=True) is None
    assert file_proof(tmp_path, "../outside", b"data", complete=True) is None


def test_malformed_or_cyclic_proof_fails_closed(tmp_path):
    (tmp_path / "cycle").symlink_to("cycle")
    assert not verify_file(tmp_path, {"path": "cycle", "sha256": "x"})
    assert not verify_file(tmp_path, {})


def test_symbol_proof_tracks_code_but_not_comments_or_other_symbols(tmp_path):
    from tokeneconomizer.code_memory.proof import symbol_proof, verify_proof
    path = tmp_path / "source.py"
    original = b"def alpha():\n    # old\n    return 1\n\ndef beta():\n    return 2\n"
    path.write_bytes(original)
    proof = symbol_proof(tmp_path, "source.py", original, "alpha")
    assert proof and verify_proof(tmp_path, proof)
    path.write_bytes(original.replace(b"# old", b"# new").replace(b"return 2", b"return 3"))
    assert verify_proof(tmp_path, proof)
    path.write_bytes(original.replace(b"return 1", b"return 9"))
    assert not verify_proof(tmp_path, proof)


def test_multiple_languages_and_ambiguity(tmp_path):
    from tokeneconomizer.code_memory.proof import symbol_proof, verify_proof
    examples = {"code.js": b"function foo() { return 1; }\n", "code.go": b"package main\nfunc foo() int { return 1 }\n", "code.rs": b"fn foo() -> i32 { 1 }\n", "code.c": b"int foo() { return 1; }\n", "code.java": b"class A { int foo() { return 1; } }\n"}
    for filename, data in examples.items():
        (tmp_path / filename).write_bytes(data)
        proof = symbol_proof(tmp_path, filename, data, "foo")
        assert proof and verify_proof(tmp_path, proof), filename
    duplicate = b"def foo(): pass\ndef foo(): pass\n"
    assert symbol_proof(tmp_path, "code.py", duplicate, "foo") is None
    assert symbol_proof(tmp_path, "code.unknown", b"foo", "foo") is None


def test_missing_parser_invalidates_existing_symbol(tmp_path, monkeypatch):
    from tokeneconomizer.code_memory.proof import symbol_proof, verify_proof
    import tree_sitter_language_pack
    data = b"def foo():\n    return 1\n"
    (tmp_path / "code.py").write_bytes(data)
    proof = symbol_proof(tmp_path, "code.py", data, "foo")
    assert proof
    def unavailable(*args):
        raise LookupError("unavailable")
    monkeypatch.setattr(tree_sitter_language_pack, "get_parser", unavailable)
    assert not verify_proof(tmp_path, proof)


def test_a_produced_proof_carries_exactly_the_six_contract_fields(tmp_path):
    """Construction builds the contract from the symbol's fields alone: exactly six, and no
    `kind` discriminant -- one contract shape for every proof the engine produces, whether the
    proof answers a proposal or a read-time capture."""
    from tokeneconomizer.code_memory.proof import symbol_proof, symbol_proofs_in
    data = b"def alpha():\n    return 1\n"
    (tmp_path / "source.py").write_bytes(data)
    proof = symbol_proof(tmp_path, "source.py", data, "alpha")
    assert proof is not None
    assert set(proof) == SIX_FIELDS
    crossed = symbol_proofs_in(tmp_path, "source.py", data, 1, 2)
    assert set(crossed["alpha"]) == SIX_FIELDS


def test_the_six_fields_alone_verify_without_any_discriminant(tmp_path):
    """Verification reads the six contractual fields and the current declaration, never a
    `kind` discriminant: the exact six-field proof of an unchanged declaration verifies, and
    an edit inside the declaration still invalidates it."""
    from tokeneconomizer.code_memory.proof import symbol_proof, verify_proof
    data = b"def alpha():\n    return 1\n"
    (tmp_path / "source.py").write_bytes(data)
    proof = symbol_proof(tmp_path, "source.py", data, "alpha")
    assert set(proof) == SIX_FIELDS
    assert verify_proof(tmp_path, proof)
    (tmp_path / "source.py").write_bytes(data.replace(b"return 1", b"return 9"))
    assert not verify_proof(tmp_path, proof)


def test_a_file_shaped_proof_is_not_a_contract(tmp_path):
    """The two-field {path, sha256} proof is the observed-version identity, not a contract:
    `verify_file` still verifies it -- version identity is preserved -- and `verify_proof`
    refuses it. A proof that names no declaration proves nothing; there is no legacy file
    branch left to fall back on."""
    from tokeneconomizer.code_memory.proof import verify_proof
    data = b"def alpha():\n    return 1\n"
    (tmp_path / "source.py").write_bytes(data)
    identity = file_proof(tmp_path, "source.py", data, complete=True)
    assert verify_file(tmp_path, identity)
    assert not verify_proof(tmp_path, identity)


def test_a_valid_proof_enriched_with_an_arbitrary_key_is_invalid(tmp_path):
    """An extra field invalidates the whole contract, in verification: a valid proof enriched
    with an arbitrary key -- a legacy `kind` discriminant included -- verifies nothing, even
    though the declaration it names is unchanged."""
    from tokeneconomizer.code_memory.proof import symbol_proof, verify_proof
    data = b"def alpha():\n    return 1\n"
    (tmp_path / "source.py").write_bytes(data)
    proof = symbol_proof(tmp_path, "source.py", data, "alpha")
    assert verify_proof(tmp_path, proof)
    assert not verify_proof(tmp_path, dict(proof, arbitrary="value"))
    assert not verify_proof(tmp_path, dict(proof, kind="symbol"))


def test_a_proof_missing_any_contract_field_is_invalid(tmp_path):
    """A missing field invalidates the whole contract: drop any one of the six and the proof
    verifies nothing, even though the declaration it names is unchanged."""
    from tokeneconomizer.code_memory.proof import symbol_proof, verify_proof
    data = b"def alpha():\n    return 1\n"
    (tmp_path / "source.py").write_bytes(data)
    proof = symbol_proof(tmp_path, "source.py", data, "alpha")
    for field in SIX_FIELDS:
        incomplete = {key: value for key, value in proof.items() if key != field}
        assert not verify_proof(tmp_path, incomplete), field


def test_a_malformed_proof_fails_closed_without_raising(tmp_path):
    """Malformed fields and malformed proofs invalidate the contract without an exception:
    verification fails closed on any shape it cannot read, and on a well-formed shape whose
    path leaves the root or names no readable file."""
    from tokeneconomizer.code_memory.proof import symbol_proof, verify_proof
    data = b"def alpha():\n    return 1\n"
    (tmp_path / "source.py").write_bytes(data)
    proof = symbol_proof(tmp_path, "source.py", data, "alpha")
    for not_a_proof in (None, "proof", [], 42):
        assert not verify_proof(tmp_path, not_a_proof)
    for field in SIX_FIELDS:
        for bad in (None, 123, b"bytes", ["alpha"], {"nested": "dict"}, ""):
            assert not verify_proof(tmp_path, dict(proof, **{field: bad})), (field, bad)
    assert not verify_proof(tmp_path, dict(proof, path="../outside.py"))
    assert not verify_proof(tmp_path, dict(proof, path="missing.py"))


def test_a_read_crossing_a_declaration_proves_only_that_whole_symbol(tmp_path):
    from tokeneconomizer.code_memory.proof import symbol_proofs_in, verify_proof
    data = b"def alpha():\n    return 1\n\ndef beta():\n    return 2\n"
    (tmp_path / "source.py").write_bytes(data)
    # the read saw one line inside `alpha`, and nothing of `beta`
    proofs = symbol_proofs_in(tmp_path, "source.py", data, 2, 2)
    assert list(proofs) == ["alpha"]
    assert set(proofs["alpha"]) == SIX_FIELDS and proofs["alpha"]["path"] == "source.py"
    assert verify_proof(tmp_path, proofs["alpha"])
    # the proof is over the whole declaration: an unread line of it still invalidates
    (tmp_path / "source.py").write_bytes(data.replace(b"return 1", b"return 9"))
    assert not verify_proof(tmp_path, proofs["alpha"])
    (tmp_path / "source.py").write_bytes(data.replace(b"    return 1", b"    return 1  # why"))
    assert verify_proof(tmp_path, proofs["alpha"])


def test_a_read_crossing_no_declaration_proves_nothing(tmp_path):
    from tokeneconomizer.code_memory.proof import symbol_proofs_in
    data = b"# header\nimport os\n\ndef alpha():\n    return 1\n"
    (tmp_path / "source.py").write_bytes(data)
    assert symbol_proofs_in(tmp_path, "source.py", data, 1, 2) == {}
    assert symbol_proofs_in(tmp_path, "source.py", data, 3, 3) == {}
    assert list(symbol_proofs_in(tmp_path, "source.py", data, 4, 4)) == ["alpha"]


def test_decorators_belong_to_the_symbol_a_read_crossed(tmp_path):
    from tokeneconomizer.code_memory.proof import symbol_proofs_in, verify_proof
    data = b"@cached\ndef alpha():\n    return 1\n"
    (tmp_path / "source.py").write_bytes(data)
    # the decorator line alone crosses the declaration, and the proof covers the decorator
    proof = symbol_proofs_in(tmp_path, "source.py", data, 1, 1)["alpha"]
    assert verify_proof(tmp_path, proof)
    (tmp_path / "source.py").write_bytes(data.replace(b"@cached", b"@chached"))
    assert not verify_proof(tmp_path, proof)


def test_a_read_inside_a_nested_symbol_proves_both(tmp_path):
    from tokeneconomizer.code_memory.proof import symbol_proofs_in
    data = b"def outer():\n    def inner():\n        return 1\n    return inner\n"
    (tmp_path / "source.py").write_bytes(data)
    assert sorted(symbol_proofs_in(tmp_path, "source.py", data, 3, 3)) == ["inner", "outer"]


def test_an_ambiguous_or_unparsable_file_proves_nothing(tmp_path):
    from tokeneconomizer.code_memory.proof import symbol_proofs_in
    duplicate = b"def alpha():\n    return 1\n\ndef alpha():\n    return 2\n"
    (tmp_path / "source.py").write_bytes(duplicate)
    assert symbol_proofs_in(tmp_path, "source.py", duplicate, 2, 2) == {}
    broken = b"def alpha(:\n    return 1\n"
    assert symbol_proofs_in(tmp_path, "broken.py", broken, 1, 1) == {}
    assert symbol_proofs_in(tmp_path, "notes.txt", b"def alpha():\n    return 1\n", 1, 1) == {}
    assert symbol_proofs_in(tmp_path, "source.py", duplicate, 4, 99) == {}


def test_a_typescript_exported_function_is_a_symbol_too(tmp_path):
    from tokeneconomizer.code_memory.proof import symbol_proofs_in, verify_proof
    data = (b"export function alpha(): number {\n  return 1;\n}\n\nexport function beta() {\n"
            b"  return 2;\n}\n")
    (tmp_path / "code.ts").write_bytes(data)
    proofs = symbol_proofs_in(tmp_path, "code.ts", data, 3, 4)
    assert list(proofs) == ["alpha"]
    assert verify_proof(tmp_path, proofs["alpha"])
    (tmp_path / "code.ts").write_bytes(data.replace(b"return 1", b"return 3"))
    assert not verify_proof(tmp_path, proofs["alpha"])


STORE = b"class Store:\n    def read(self):\n        return 1\n\n\nclass Buffer:\n    def read(self):\n        return 2\n"


def test_a_declaration_is_proved_under_its_container_chain(tmp_path):
    """A method is proved under the container that declares it, so two methods of one leaf name
    are two symbols, each proved by the read that crossed it; a declaration no container holds
    keeps its bare name."""
    from tokeneconomizer.code_memory.proof import symbol_proof, symbol_proofs_in, verify_proof
    (tmp_path / "store.py").write_bytes(STORE)
    crossed = symbol_proofs_in(tmp_path, "store.py", STORE, 3, 3)
    # The method is named by what declares it, and the class itself has no container.
    assert "Store.read" in crossed and "read" not in crossed and "Store" in crossed
    assert verify_proof(tmp_path, crossed["Store.read"])
    assert "Buffer.read" in symbol_proofs_in(tmp_path, "store.py", STORE, 8, 8)
    # A short name the file declares more than once designates no single declaration.
    assert symbol_proof(tmp_path, "store.py", STORE, "read") is None
    nested = b"class Outer:\n    class Inner:\n        def go(self):\n            return 1\n"
    (tmp_path / "nested.py").write_bytes(nested)
    assert "Outer.Inner.go" in symbol_proofs_in(tmp_path, "nested.py", nested, 4, 4)
    plain = b"def parse_token():\n    return 1\n"
    (tmp_path / "plain.py").write_bytes(plain)
    assert list(symbol_proofs_in(tmp_path, "plain.py", plain, 1, 1)) == ["parse_token"]


def test_a_short_symbol_is_resolved_to_the_one_declaration_the_file_holds(tmp_path):
    """The proposer may name a declaration by its leaf name: the proof it makes is stored under
    the qualified form, which is the name it answers to from then on."""
    from tokeneconomizer.code_memory.proof import symbol_proof, verify_proof
    data = b"class Store:\n    def read(self):\n        return 1\n"
    (tmp_path / "store.py").write_bytes(data)
    proof = symbol_proof(tmp_path, "store.py", data, "read")
    assert proof["symbol"] == "Store.read" and verify_proof(tmp_path, proof)
    (tmp_path / "store.py").write_bytes(data.replace(b"return 1", b"return 2"))
    assert not verify_proof(tmp_path, proof)


def test_one_qualified_name_declared_twice_proves_nothing(tmp_path):
    from tokeneconomizer.code_memory.proof import symbol_proof, symbol_proofs_in
    data = b"class Store:\n    def read(self):\n        return 1\n    def read(self):\n        return 2\n"
    (tmp_path / "store.py").write_bytes(data)
    assert symbol_proof(tmp_path, "store.py", data, "Store.read") is None
    assert symbol_proof(tmp_path, "store.py", data, "read") is None
    assert "Store.read" not in symbol_proofs_in(tmp_path, "store.py", data, 3, 3)


def test_a_go_method_is_qualified_by_the_type_it_is_declared_on(tmp_path):
    from tokeneconomizer.code_memory.proof import symbol_proofs_in
    data = (b"package main\n\nfunc (s *Store) Read() int {\n\treturn 1\n}\n\n"
            b"func (b *Buffer) Read() int {\n\treturn 2\n}\n")
    (tmp_path / "main.go").write_bytes(data)
    assert list(symbol_proofs_in(tmp_path, "main.go", data, 4, 4)) == ["Store.Read"]
    assert list(symbol_proofs_in(tmp_path, "main.go", data, 8, 8)) == ["Buffer.Read"]


def test_a_proof_answers_only_for_the_checkout_it_was_read_in(tmp_path):
    """A proof is a relative path and a version, so it holds in the checkout the read was made
    in and nowhere else: the same relative path of another checkout with other content verifies
    nothing, and the same content makes the other checkout valid again. The proof itself keeps
    no root -- which root it belongs to is the session's provenance, not the contract's."""
    first, second = tmp_path / "a", tmp_path / "b"
    first.mkdir()
    second.mkdir()
    for root, text in ((first, b"a version\n"), (second, b"b version\n")):
        (root / "source.txt").write_bytes(text)
    proof = file_proof(first, "source.txt", b"a version\n", complete=True)
    assert proof == {"path": "source.txt", "sha256": hashlib.sha256(b"a version\n").hexdigest()}
    assert verify_file(first, proof)
    assert not verify_file(second, proof)
    (second / "source.txt").write_bytes(b"a version\n")
    assert verify_file(second, proof)


def test_a_window_proves_the_declarations_it_crosses_and_states_where_each_one_sits(tmp_path):
    """What the read-time capture keeps: for every declaration a window crosses, the proof over
    the declaration's own tokens and the range it occupies in the bytes that were read. The
    proof is the same one a symbol proposal is stored with, and the range is what lets a later
    fold decide whether several windows of ONE version covered the declaration between them --
    neither is re-derived from a file afterwards, because the file may have moved."""
    from tokeneconomizer.code_memory.proof import crossed_symbols, symbol_proof
    data = (b"def alpha():\n"
            b"    return 1\n"
            b"\n"
            b"def beta(value):\n"
            b"    total = value * 2\n"
            b"    return total\n")
    (tmp_path / "source.py").write_bytes(data)
    crossed, reason = crossed_symbols(tmp_path, "source.py", data, 5, 6)
    assert reason is None
    assert crossed == {"beta": {"offset": 4, "lines": 3,
                                "proof": symbol_proof(tmp_path, "source.py", data, "beta")}}
    # a window that starts and ends inside declarations crosses both of them
    crossed, reason = crossed_symbols(tmp_path, "source.py", data, 2, 5)
    assert reason is None and sorted(crossed) == ["alpha", "beta"]
    assert crossed["alpha"]["offset"] == 1 and crossed["alpha"]["lines"] == 2
    assert crossed["beta"]["offset"] == 4 and crossed["beta"]["lines"] == 3


def test_a_window_that_proves_nothing_names_why(tmp_path):
    """The refusals a capture stores are the ones only the read-time bytes can answer: a window
    outside every declaration, a language no grammar reads, a file that does not parse, a module
    that declares nothing, and a name the file declares twice."""
    from tokeneconomizer.code_memory.proof import crossed_symbols
    data = b"# header\nimport os\n\ndef alpha():\n    return 1\n"
    (tmp_path / "source.py").write_bytes(data)
    assert crossed_symbols(tmp_path, "source.py", data, 1, 2) == ({}, "outside-declaration")
    assert crossed_symbols(tmp_path, "notes.rb", b"def alpha\n  1\nend\n", 1, 3) == (
        {}, "unsupported-language")
    assert crossed_symbols(tmp_path, "broken.py", b"def alpha(:\n    return 1\n", 1, 2) == (
        {}, "unparsed-file")
    assert crossed_symbols(tmp_path, "plain.py", b"VALUE = 1\nOTHER = VALUE + 1\n", 1, 2) == (
        {}, "no-declaration")
    duplicate = b"def alpha():\n    return 1\n\ndef alpha():\n    return 2\n"
    assert crossed_symbols(tmp_path, "twin.py", duplicate, 2, 2) == ({}, "ambiguous-declaration")


def test_the_window_a_presented_text_is_found_once_or_refused(tmp_path):
    """Locating a result's text in the bytes the result returned: only whole lines of this
    version of the file locate, the blank lines a printer put around them are not part of the
    window, and a block the file holds twice designates no range at all. This is what the
    read-time capture runs before it computes a proof, and it never fills a gap."""
    from tokeneconomizer.code_memory.proof import window_of
    data = b"def alpha():\n    return 1\n\ndef beta(value):\n    return value * 2\n"
    assert window_of("    return 1\n\ndef beta(value):\n", data) == ((2, 3, 5), None)
    assert window_of("\n\ndef alpha():\n    return 1\n\n", data) == ((1, 2, 5), None)
    assert window_of("5:    return value * 2\n", data) == (None, "text-not-in-file")
    assert window_of("    return value * 3\n", data) == (None, "text-not-in-file")
    twice = b"total = 1\n\ntotal = 2\n"
    assert window_of("total = 1\n", twice) == ((1, 1, 3), None)
    repeated = b"    return 1\n\n    return 2\n\n    return 1\n"
    assert window_of("    return 1\n", repeated) == (None, "ambiguous-declaration")


# --- Characterization regressions for the shared root-resolution policy (spec #247 standards
# review, round 3). These pin the CURRENT observed behavior of file_proof / verify_file /
# resolve_in_root across the path matrix, so consolidating the duplicated
# Path(root).resolve()/containment core into resolve_in_root must preserve it exactly. They
# pass both before and after that refactor; the A/B probe diff is the cross-check.


def test_file_proof_empty_and_dot_path_record_the_root_as_dot(tmp_path):
    """The observed-version identity tolerates an empty or '.' path: it resolves to the root
    itself and is recorded as the relative path '.', hashing only the observed bytes -- never
    a later file read. This is the identity side of the empty-path distinction."""
    for path in ("", "."):
        proof = file_proof(tmp_path, path, b"data", complete=True)
        assert proof is not None, path
        assert proof["path"] == "."
        assert proof["sha256"] == hashlib.sha256(b"data").hexdigest()


def test_file_proof_never_reads_the_file_it_names(tmp_path):
    """file_proof hashes the observed bytes, not the file: a target that does not exist still
    yields a proof of the observation, because no later read of the file ever happens."""
    proof = file_proof(tmp_path, "nonexistent.txt", b"data", complete=True)
    assert proof is not None
    assert proof["path"] == "nonexistent.txt"
    assert proof["sha256"] == hashlib.sha256(b"data").hexdigest()


def test_file_proof_refuses_escaping_and_malformed_paths(tmp_path):
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (root / "source.txt").write_bytes(b"original\n")
    (outside / "canary.txt").write_bytes(b"canary\n")
    os.symlink(str(outside / "canary.txt"), root / "link_out")
    # an absolute path outside root, a ../ escape, and a symlink reaching outside root
    assert file_proof(root, str(outside / "canary.txt"), b"d", complete=True) is None
    assert file_proof(root, "../outside/canary.txt", b"d", complete=True) is None
    assert file_proof(root, "link_out", b"d", complete=True) is None
    # an absolute path INSIDE root is fine and is recorded relative to root
    inside = file_proof(root, str(root / "source.txt"), b"original\n", complete=True)
    assert inside is not None and inside["path"] == "source.txt"
    # malformed path types, a null byte and an unsafe root fail closed to None, without raising
    for bad in (123, None, ["a"], b"a", 3.14, True, "a\x00b"):
        assert file_proof(root, bad, b"d", complete=True) is None, bad
    assert file_proof(None, "source.txt", b"d", complete=True) is None


def test_verify_file_fail_closed_matrix(tmp_path):
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (root / "source.txt").write_bytes(b"original\n")
    (outside / "canary.txt").write_bytes(b"canary\n")
    os.symlink(str(outside / "canary.txt"), root / "link_out")
    sha = hashlib.sha256(b"original\n").hexdigest()
    good = {"path": "source.txt", "sha256": sha}
    assert verify_file(root, good) is True
    # non-dict proofs fail closed without raising
    for bad in (["source.txt"], "source.txt", 123, None, b"source.txt"):
        assert verify_file(root, bad) is False, bad
    # missing path / missing sha256 fail closed
    assert verify_file(root, {}) is False
    assert verify_file(root, {"path": "source.txt"}) is False
    assert verify_file(root, {"sha256": sha}) is False
    # empty and '.' paths resolve to the root directory, which is not readable as bytes
    assert verify_file(root, {"path": "", "sha256": sha}) is False
    assert verify_file(root, {"path": ".", "sha256": sha}) is False
    # escaping, outside-reaching and malformed paths fail closed
    assert verify_file(root, {"path": str(outside / "canary.txt"), "sha256": sha}) is False
    assert verify_file(root, {"path": "../outside/canary.txt", "sha256": sha}) is False
    assert verify_file(root, {"path": "link_out", "sha256": sha}) is False
    assert verify_file(root, {"path": "a\x00b", "sha256": sha}) is False
    for bad in (123, None, ["a"], b"a"):
        assert verify_file(root, {"path": bad, "sha256": sha}) is False, bad
    # unsafe roots and missing targets fail closed
    assert verify_file(None, good) is False
    assert verify_file(root, {"path": "nonexistent.txt", "sha256": sha}) is False
    # an unreadable target fails closed (permission bits only bite for a non-root user)
    secret = root / "secret.txt"
    secret.write_bytes(b"secret\n")
    if getattr(os, "geteuid", lambda: 1)() != 0:
        secret.chmod(0o000)
        try:
            assert verify_file(root, {"path": "secret.txt",
                                      "sha256": hashlib.sha256(b"secret\n").hexdigest()}) is False
        finally:
            secret.chmod(0o644)


def test_resolve_in_root_empty_path_distinction(tmp_path):
    """The contract side rejects an empty path, while '.' -- a non-empty string -- resolves to
    the root itself. This is the distinction the identity side (file_proof, which records '.')
    and the contract side (verify_proof) rely on, and the consolidation must preserve it."""
    from pathlib import Path

    from tokeneconomizer.code_memory.proof import resolve_in_root
    assert resolve_in_root(tmp_path, "") is None
    resolved = resolve_in_root(tmp_path, ".")
    assert resolved is not None
    root, target = resolved
    assert Path(root) == Path(tmp_path).resolve()
    assert Path(target) == Path(tmp_path).resolve()
    for bad in (123, None, ["a"], b"a", 3.14, True, "a\x00b"):
        assert resolve_in_root(tmp_path, bad) is None, bad
    assert resolve_in_root(None, "source.txt") is None
