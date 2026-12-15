"""The arms of ticket #132's two creation-prompt comparisons, at one digest.

Pre-agreed test seams:

  1. the prompt ONE arm sends the proposer, rendered from a digest the product folded
     (`code_memory_creation_arms.creation_prompt` / `.proposer_prompt`);
  2. the citable-versus-cited projection of one digest view and one returned proposal
     (`code_memory_creation_arms.symbol_report`).

What is pinned: the control is the product's own prompt, byte for byte, in BOTH comparisons; the
treatment adds its frozen text and nothing else; the digest half is the same text in the two arms,
so a prompt effect is never read with a selection effect inside it; both comparisons send the same
proposer version, read at call time from the product's own `proposal_instructions`; the two never
carry each other's text; test code is excluded once, by the product, for both; and no frozen word
of the experiment exists in the package.

The two added sentences are typed here from spec #122 and the threshold's requirements from #132,
never imported from the module under test: a test that reads its expectation out of the code it
checks cannot disagree with it.
"""
import hashlib
import json
from pathlib import Path

import code_memory_creation_arms as creation
from tokeneconomizer.code_memory.digest import Digest, session_unit
from tokeneconomizer.code_memory.distiller import proposal_instructions
from tokeneconomizer.code_memory.stage import CodeMemory

# Spec #122, Implementation Decisions: the two additions, word for word.
SPEC_ADDITIONS = (
    "Prefer mechanisms whose knowledge would save a future agent unnecessary exploration, "
    "reasoning or mistakes.",
    "Capitalize on any well-grounded discovery that could help avoid unnecessary exploration "
    "or mistakes, even if it is rare or observed only once.",
)

REPO = Path(__file__).resolve().parents[2]      # the repository, not experiments/

# A checkout shaped like the one #204's own case was about: one container, two declarations whose
# short names are what a proposer is tempted to write (#220 lot 4).
CODE = ("class DatabaseClient:\n"
        "    def runshell(self, sql):\n"
        "        return self._db.execute(sql)\n"
        "\n"
        "    def runshell_db(self, sql):\n"
        "        return self.runshell(sql)\n")
TEST_CODE = ("def test_runshell():\n"
             "    assert DatabaseClient().runshell('select 1') is not None\n")
# One read that shows two declarations answering to the same short name: the ambiguity #204's
# `DatabaseClient.runshell` / `runshell_db` case is about, in the one place it can be read.
HOMONYM = ("class Shell:\n"
           "    def runshell(self, sql):\n"
           "        return sql\n"
           "\n"
           "class DatabaseClient:\n"
           "    def runshell(self, sql):\n"
           "        return sql\n")


def _checkout(tmp_path, files):
    """The checkout a session ran in: `files` written under `tmp_path/checkout`."""
    root = tmp_path / "checkout"
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def _session(path, root, names, message="how does the database client work"):
    """A Claude Code transcript whose one request read each of `names` completely, recorded the
    way Claude Code records a read: the tool result, and the file it printed."""
    events = [{"type": "user", "timestamp": "2026-11-24T10:00:00.000Z",
               "message": {"role": "user", "content": [{"type": "text", "text": message}]}}]
    uses, results = [], []
    for number, name in enumerate(names):
        content = (root / name).read_text(encoding="utf-8")
        lines = len(content.splitlines())
        uses.append({"type": "tool_use", "id": f"r{number}", "name": "Read",
                     "input": {"file_path": str(root / name)}})
        results.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"r{number}", "content": content}]},
            "toolUseResult": {"type": "text", "file": {
                "filePath": str(root / name), "content": content, "startLine": 1,
                "numLines": lines, "totalLines": lines}}})
    events += [{"type": "assistant", "message": {"content": uses}}, *results]
    path.write_text("\n".join(json.dumps(event) for event in events), encoding="utf-8")
    return str(path)


def _stage(tmp_path, files):
    """The stage a fold leaves behind: one session read these `files`, so the digest holds exactly
    that window, and the arm renders the prompt the proposer would receive."""
    root = _checkout(tmp_path, files)
    transcript = _session(tmp_path / "s0.jsonl", root, list(files))
    digest = Digest()
    digest.absorb(session_unit(transcript, str(root), "s0", host="claude"))
    stage = CodeMemory("store", runner=None, model="offline")
    stage.digest = digest
    stage.workspace = str(root)
    return stage


def _arms(stage):
    """Every arm of both comparisons, by its ticket name."""
    prompts = {f"creation:{arm}": creation.creation_prompt(stage, arm)
               for arm in creation.CREATION_ARMS}
    prompts.update({f"proposer:{arm}": creation.proposer_prompt(stage, arm)
                    for arm in creation.PROPOSER_ARMS})
    return prompts


# ---- criterion: the additions are the spec's, and the control is the product's -----------------

def test_the_additions_are_the_specs_two_sentences_word_for_word():
    assert creation.ADDITIONS == SPEC_ADDITIONS
    assert creation.additions_text() == SPEC_ADDITIONS[0] + "\n\n" + SPEC_ADDITIONS[1]


def test_the_control_arm_is_the_products_own_prompt(tmp_path):
    """-- and under the control's name nothing is added, whatever a caller asks for: an arm that
    carried text under the current name would not be a control."""
    stage = _stage(tmp_path, {"src/db.py": CODE})
    product = stage._proposal_prompt()
    assert creation.creation_prompt(stage, "current") == product
    assert creation.creation_prompt(stage, "current", SPEC_ADDITIONS[:1]) == product
    assert creation.proposer_prompt(stage, "monosymbol") == product


# ---- criteria: each treatment changes its own text and nothing else ---------------------------

def test_the_creation_arm_adds_the_two_frozen_sentences_and_nothing_else(tmp_path):
    """Removing exactly one addition block from the treatment gives the control back, byte for
    byte: the additions are inserted once, and no other character of the prompt moves."""
    stage = _stage(tmp_path, {"src/db.py": CODE})
    control = creation.creation_prompt(stage, "current")
    treatment = creation.creation_prompt(stage, "with-additions")
    addition = "\n\n" + creation.additions_text()
    assert treatment.count(addition) == 1
    assert treatment.replace(addition, "", 1) == control


def test_the_second_sentence_can_be_dropped_alone_so_the_report_can_judge_it(tmp_path):
    """Story 24 of #122: the report says whether the second sentence duplicates the first, which
    needs an arm that carries the first alone -- and that arm differs from the control by that one
    sentence."""
    stage = _stage(tmp_path, {"src/db.py": CODE})
    control = creation.creation_prompt(stage, "current")
    alone = creation.creation_prompt(stage, "with-additions", SPEC_ADDITIONS[:1])
    assert alone.replace("\n\n" + SPEC_ADDITIONS[0], "", 1) == control
    assert SPEC_ADDITIONS[1] not in alone


def test_the_multisymbol_arm_adds_the_threshold_and_nothing_else(tmp_path):
    """#132's separate proposer A/B: arm B is arm A plus ONE instruction, and that instruction
    says what the ticket requires of it."""
    stage = _stage(tmp_path, {"src/db.py": CODE})
    control = creation.proposer_prompt(stage, "monosymbol")
    treatment = creation.proposer_prompt(stage, "multisymbol")
    instruction = "\n\n" + creation.TWO_SYMBOL_INSTRUCTION
    assert treatment.count(instruction) == 1
    assert treatment.replace(instruction, "", 1) == control
    for required in ("at least two distinct symbols", "sources", "valid symbol proof",
                     "empty facts list", "never group", "every symbol"):
        assert required in creation.TWO_SYMBOL_INSTRUCTION, required


def test_the_digest_half_is_one_text_in_every_arm(tmp_path):
    """The prompt effect is measured at constant digest (#122 story 20): every arm ends with the
    product's own render of the same window, so no arm selected anything."""
    stage = _stage(tmp_path, {"src/db.py": CODE})
    digest = creation.digest_text(stage)
    assert digest.strip() and "DatabaseClient.runshell_db" in digest
    for name, prompt in _arms(stage).items():
        assert prompt.endswith(digest), name
        assert prompt.count(digest) == 1, name


# ---- criteria: one proposer version, two comparisons that never mix ----------------------------

def test_both_comparisons_send_the_same_frozen_proposer(tmp_path):
    """Both arms of both comparisons are built from the product's one
    `proposal_instructions`, read at call time -- so the version is frozen by construction, and it
    is the post-#220 one the installed product carries, not a copy of it."""
    stage = _stage(tmp_path, {"src/db.py": CODE})
    rules = proposal_instructions(stage.repo, stage.proposer_catalogue())
    for name, prompt in _arms(stage).items():
        assert prompt.startswith(rules), name
    assert creation.proposer_version(stage) == hashlib.sha256(rules.encode("utf-8")).hexdigest()


def test_the_proposer_version_is_the_products_catalogue_and_not_a_second_one(tmp_path):
    """What a run records is the version BOTH arms send: re-offering a stock entry to the proposer
    moves every arm, which is only true if no arm composes its own catalogue."""
    stage = _stage(tmp_path, {"src/db.py": CODE})
    before = creation.proposer_version(stage)
    stage.proposer_catalogue = lambda: [{"id": "store-read", "claim": "Store.read reads the rows"}]
    for name, prompt in _arms(stage).items():
        assert '"store-read"' in prompt, name
    assert creation.creation_prompt(stage, "with-additions").replace(
        "\n\n" + creation.additions_text(), "", 1) == creation.creation_prompt(stage, "current")
    assert before != creation.proposer_version(stage)


def test_the_two_comparisons_never_carry_each_others_text(tmp_path):
    """Selection, prompt and threshold are three effects (#132): the creation arms carry no
    threshold, the proposer arms carry no addition."""
    stage = _stage(tmp_path, {"src/db.py": CODE})
    for name, prompt in _arms(stage).items():
        if name.startswith("creation:"):
            assert creation.TWO_SYMBOL_INSTRUCTION not in prompt, name
        else:
            for sentence in SPEC_ADDITIONS:
                assert sentence not in prompt, name


def test_the_creation_arms_select_nothing(tmp_path):
    """The comparison is of PROMPTS at a constant digest, so the module that builds it reaches no
    retention and no selection variant: the digest it renders is the product's window, as it is."""
    source = Path(creation.__file__).read_text(encoding="utf-8")
    for forbidden in ("import replay_digest_variants", "_retain", "SESSIONS", "unit_chars"):
        assert forbidden not in source, forbidden
    assert not [name for name in vars(creation)
                if "variant" in name.casefold() or "selection" in name.casefold()]
    stage = _stage(tmp_path, {"src/db.py": CODE})
    held = [session["id"] for session in stage.digest.sessions]
    for arm in creation.CREATION_ARMS:
        creation.creation_prompt(stage, arm)
    assert [session["id"] for session in stage.digest.sessions] == held


# ---- criterion: test code excluded identically in both arms -----------------------------------

def test_test_code_is_excluded_once_for_both_comparisons(tmp_path):
    """#132: the two arms must exclude test code the same way. They do it by asking the product
    once, so neither can offer the test read and both carry the production one."""
    stage = _stage(tmp_path, {"src/db.py": CODE, "tests/test_db.py": TEST_CODE})
    assert [entry["path"] for entry in stage.digest.view()["excerpts"]] == ["src/db.py"]
    for name, prompt in _arms(stage).items():
        assert "test_runshell" not in prompt, name
        assert "tests/test_db.py" not in prompt, name
        assert "DatabaseClient.runshell_db" in prompt, name


# ---- criterion: the experiment is unreachable from the product --------------------------------

def test_no_frozen_word_of_the_experiment_is_in_the_package():
    """Nothing in the product's default path may change (#122): the two additions and the
    threshold live in `experiments/` and appear nowhere in the package's source."""
    package = Path(REPO, "tokeneconomizer")
    assert (package / "code_memory" / "distiller.py").is_file()      # the scan reads the package
    source = "\n".join(path.read_text(encoding="utf-8") for path in sorted(package.rglob("*.py")))
    for frozen in (*SPEC_ADDITIONS, creation.TWO_SYMBOL_INSTRUCTION):
        assert frozen not in source


# ---- the A/B's report: what was offered against what was cited --------------------------------

def test_the_report_separates_an_unoffered_symbol_from_an_offered_one_nobody_cited(tmp_path):
    """#132: "distinguer un symbole absent du digest d'un symbole disponible mais non cité" -- the
    two ways a proposal can miss are counted apart."""
    stage = _stage(tmp_path, {"src/db.py": CODE})
    report = creation.symbol_report(stage.digest.view(), {"sources": [
        {"ref": "s0/0.0", "symbol": "DatabaseClient.runshell_db"},
        {"ref": "s0/0.0", "symbol": "DatabaseClient.nowhere"}]})
    assert report["offered"] == {"DatabaseClient": ["s0/0.0"],
                                 "DatabaseClient.runshell": ["s0/0.0"],
                                 "DatabaseClient.runshell_db": ["s0/0.0"]}
    assert report["cited"] == {"s0/0.0": ["DatabaseClient.nowhere",
                                          "DatabaseClient.runshell_db"]}
    assert report["not_cited"] == ["DatabaseClient", "DatabaseClient.runshell"]
    assert report["unattested"] == ["DatabaseClient.nowhere"]


def test_a_short_name_answers_to_the_one_declaration_it_designates(tmp_path):
    """The product resolves a short name when one declaration answers to it, so the report must
    not count that citation as unoffered -- and it must count the sibling beside it as uncited."""
    stage = _stage(tmp_path, {"src/db.py": CODE})
    report = creation.symbol_report(stage.digest.view(),
                                    {"sources": [{"ref": "s0/0.0", "symbol": "runshell"}]})
    assert report["unattested"] == []
    assert report["not_cited"] == ["DatabaseClient", "DatabaseClient.runshell_db"]


def test_an_ambiguous_short_name_is_unattested_and_cites_nothing(tmp_path):
    """Two declarations of one read answer to the short name, so no qualified name answers to it
    (#204's `runshell` shape): the report keeps the returned name apart from the four it offered,
    and counts all four as uncited."""
    stage = _stage(tmp_path, {"src/shells.py": HOMONYM})
    report = creation.symbol_report(stage.digest.view(),
                                    {"sources": [{"ref": "s0/0.0", "symbol": "runshell"}]})
    assert sorted(report["offered"]) == ["DatabaseClient", "DatabaseClient.runshell", "Shell",
                                         "Shell.runshell"]
    assert report["unattested"] == ["runshell"]
    assert report["not_cited"] == ["DatabaseClient", "DatabaseClient.runshell", "Shell",
                                   "Shell.runshell"]
