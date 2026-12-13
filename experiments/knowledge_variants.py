"""A, B and C: the three representations of one finished session, measured side by side (#187).

THIS IS AN EXPERIMENT (#192). It was `tokeneconomizer/knowledge/variants.py`, and it left the
product when the owner decided that Knowledge is symbols only: the product has one path, so a
module whose whole subject is the comparison of two or three cannot live beside it. What it
measures is still exactly what #187 measured, and the #188 report
(`docs/benchmark/symbolic-variants-188/`) is still reproduced from here -- that is why the module
moved rather than died (`experiments/scripts/replay_symbolic_variants.py`).

A is the native pipeline and stays the reference: the host readers' own observations, a complete
read proved as the file it observed, the whole-file fallback of ADR 0004 -- and no recovery lane. B
is the same observations in a strictly symbolic presentation: a complete read is shown as the
declarations it holds, the unit of evidence is a symbol, and no proof is ever a file's or falls back
to one. C is B plus the recovery lane of #185/#186, which is the only collection it adds.

The split is what makes the comparison honest. A and B are folded ONCE and rendered twice, so the
difference between them is presentation and nothing else; C is folded again with the lane on, so
`B -> C` is collection and nothing else. Window, cap, cadence, quotas and retention are the same
three times: the variant decides what an entry shows and what a citation proves, never which unit a
session kept or which ref it took.

Nothing here calls a model, reads a clock, or iterates a set: one session measures the same twice.
No number here is a claim about a model's quality or about a saving it would produce in a real run;
they are the volumes of the text the proposer would be sent, and of what a strictly symbolic view
can no longer show.

A representation variant is not the stock's variant of a mechanism (`distiller._admit_knowledge`):
this one says how a digest is read, that one is another version of the code an entry explains. The
two never meet -- a window folded under any representation admits the same variants.

`variants` at the bottom is the operator's command that was `te knowledge variants`: it left the
product CLI for the same reason and is run from here
(`python3 experiments/knowledge_variants.py SESSION`).
"""
import json
import os
import re

from tokeneconomizer.knowledge.digest import BUDGET, Digest, session_unit, symbolic
from tokeneconomizer.knowledge.distiller import digest_sections, proposal_instructions
from tokeneconomizer.knowledge.proof import declarations_of
from tokeneconomizer.knowledge.stage import knowledge_tokens

# The statements a module runs besides declaring: a symbolic view keeps none of them, and counting
# the import lines apart says whether what was lost was context or a route table.
_IMPORT = re.compile(r"^\s*(?:import|from|require|use|package|#include|using)\b")


def representations(transcript, root, iid="s0", host="claude", captures=None, scope=None,
                    repo="", catalogue=()):
    """A, B and C of one finished session, measured from the same folded state.

    `transcript` is what the agent logged and `root` the checkout it ran in; `host` names the
    reader, `captures` the session's partial-read captures and `scope` the roots its reads may come
    from (see `provenance.Scope`). `repo` is the logical repository the prompt names, and
    `catalogue` the stock the prompt offers for revision -- empty by default, because the stock is
    the same text in every representation and would add a constant to all three.

    The report is `{"session": {...}, "variants": {"A": {...}, "B": {...}, "C": {...}}}`. Each
    representation reports:

    - `prompt_chars`/`prompt_tokens`: the COMPLETE proposal prompt the proposer would receive --
      the instructions `distiller.proposal_instructions` writes and the digest
      `distiller.digest_sections` renders -- with the characters turned into tokens the way
      `stage.knowledge_tokens` estimates them;
    - `code_chars`, `comment_chars`, `ref_chars`: the volume of the catalogue's code, of the
      agent's own comments, and of the paths and refs the catalogue names;
    - `saturation`: the session's budget, the reads it made, the units they became, the units it
      retained, the refs the budget evicted and the characters it charged. A session that does not
      fit saturates; what it evicted cannot be cited (`out-of-digest`);
    - `coverage`: the reads the session made, the refs the catalogue shows, and the fraction
      between them -- `None`, never zero, when the session read nothing at all;
    - `repetitions`: the reads one unit absorbed (`merged`) and the catalogue entries those units
      became, so a repeated read of one version shows as one entry and its own ref;
    - `lost`: what a symbolic view drops that a file view kept -- the non-blank lines outside every
      declaration of the complete reads, the characters they hold newline included, how many of
      them are import statements, and the same figures per file. A shows all of it, so its own
      figure is zero; blank lines are not context and are counted nowhere;
    - `refusals`: what the recovery lane refused by name, `{}` when it ran and refused nothing, and
      `None` for A and B, whose collection is the host readers' own and attempts no lane.

    A recording with no real user message is no session: its representations report no unit, and the
    coverage fraction stays `None` rather than becoming a zero it cannot mean.
    """
    reference, measured = _folded(transcript, root, iid, host, captures, scope, "A")
    refusals = {}
    collected, collected_measures = _folded(transcript, root, iid, host, captures, scope, "C",
                                            recovery=refusals)
    return {"session": {"id": iid, "host": host, "transcript": str(transcript),
                        "root": str(root)},
            "variants": {
                "A": _measured(reference, measured, "A", repo, catalogue, None),
                "B": _measured(reference, measured, "B", repo, catalogue, None),
                "C": _measured(collected, collected_measures, "C", repo, catalogue, refusals)}}


def _folded(transcript, root, iid, host, captures, scope, variant, recovery=None):
    """One session folded in one representation, and what its retention did: `(session, measures)`
    -- the same transcript, the same readers, and the lane only where the representation has one."""
    measured = {}
    session = session_unit(transcript, root, iid, host=host, captures=captures, scope=scope,
                           recovery=recovery, variant=variant, measures=measured)
    return session, measured


def _measured(session, measured, variant, repo, catalogue, refusals):
    """One representation's row: the digest this window renders as, what the prompt would cost, and
    the volumes, saturation, coverage, repetitions and lost context behind it."""
    digest = Digest(variant=variant)
    digest.absorb(session)                       # a session with no real message keeps nothing
    view = digest.view()
    prompt = proposal_instructions(repo, list(catalogue), variant) + digest_sections(view)
    reads = measured.get("reads", 0)
    shown = sum(len(entry["refs"]) for entry in view["excerpts"])
    return {"variant": variant,
            "prompt_chars": len(prompt), "prompt_tokens": knowledge_tokens(prompt),
            "code_chars": _code(view), "comment_chars": _comments(view),
            "ref_chars": _refs(view),
            "saturation": {"budget": BUDGET, "reads": reads,
                           "units": measured.get("units", 0),
                           "retained": measured.get("retained", 0),
                           "evicted": list(measured.get("evicted") or ()),
                           "charged": measured.get("charged", 0)},
            "coverage": {"reads": reads, "shown": shown,
                         "fraction": shown / reads if reads else None},
            "repetitions": {"reads": reads, "units": measured.get("units", 0),
                            "merged": reads - measured.get("units", 0),
                            "entries": len(view["excerpts"])},
            "lost": _lost(session) if symbolic(variant) else _nothing_lost(),
            "refusals": refusals}


def _nothing_lost():
    """The reference representation's own figure: a file view drops none of the context outside a
    declaration, because that context is part of what it shows."""
    return {"lines": 0, "chars": 0, "imports": 0, "files": []}


def _code(view):
    """The code characters the catalogue shows: one entry's text, or the text of every fragment an
    entry several reads of one version had to keep apart."""
    return sum(sum(len(fragment.get("text") or "") for fragment in entry["fragments"])
               if "fragments" in entry else len(entry.get("text") or "")
               for entry in view["excerpts"])


def _comments(view):
    """The characters of the agent's own comments, as the proposer reads them."""
    return sum(len(comment["text"]) for comment in view["comments"])


def _refs(view):
    """The characters of the paths and refs the catalogue names: what citing costs before any code
    is shown."""
    return sum(len(entry["path"]) + sum(len(ref) for ref in entry["refs"])
               for entry in view["excerpts"])


def _lost(session):
    """The context outside every declaration of the complete reads a session retained: the lines no
    declaration covers, the characters they hold newline included, how many are imports, and the
    same figures per file.

    A partial read keeps a declaration's own source already, so it loses nothing here; a file whose
    declarations cannot be read at all -- no grammar, no parse, no declaration -- loses all of it,
    which is the unfavourable case this figure exists to publish. The files come in read order,
    one entry per path and version, so the breakdown is as deterministic as the total.
    """
    files, seen = [], set()
    for unit in (session or {}).get("units") or ():
        content = unit.get("content")
        if unit.get("partial") or not isinstance(content, str):
            continue
        key = (unit["path"], unit.get("version") or (unit.get("proof") or {}).get("sha256"))
        if key in seen:
            continue
        seen.add(key)
        declarations, _reason = declarations_of(unit["path"], content.encode("utf-8"))
        covered = set()
        for declaration in declarations:
            covered.update(range(declaration["offset"],
                                 declaration["offset"] + declaration["lines"]))
        lines = chars = imports = 0
        for number, line in enumerate(content.split("\n"), 1):
            if number in covered or not line.strip():
                continue
            lines += 1
            chars += len(line) + 1
            if _IMPORT.match(line):
                imports += 1
        if lines:
            files.append({"path": unit["path"], "lines": lines, "chars": chars,
                          "imports": imports})
    return {"lines": sum(file["lines"] for file in files),
            "chars": sum(file["chars"] for file in files),
            "imports": sum(file["imports"] for file in files), "files": files}


def summary(report):
    """One representation's row as the line a reader scans: the variant, its prompt in characters
    and estimated tokens, its volumes, what the budget evicted and what a symbolic view lost.

    It is a rendering of the report and nothing more -- every number is the one
    `representations` measured, so a published figure can be read straight off this line.
    """
    rows = []
    for name in ("A", "B", "C"):
        row = report["variants"][name]
        rows.append(
            f"{name}  prompt={row['prompt_chars']}c/{row['prompt_tokens']}t "
            f"code={row['code_chars']}c comments={row['comment_chars']}c refs={row['ref_chars']}c "
            f"units={row['saturation']['retained']}/{row['saturation']['units']} "
            f"shown={row['coverage']['shown']}/{row['coverage']['reads']} "
            f"evicted={len(row['saturation']['evicted'])} "
            f"lost={row['lost']['lines']}l/{row['lost']['chars']}c/{row['lost']['imports']}i"
            + (f" refused={row['refusals']}" if row["refusals"] else ""))
    return rows


def variants(transcript, workspace, host="claude", sid="s0", repo=""):
    """This experiment's operator command: A, B and C of one recorded session, printed.

    It was `te knowledge variants`, and it left the product CLI with the module it renders: the
    product has one representation, so a command whose subject is the comparison of three has no
    business in `te`. It reads a session already on disk and renders the three representations of
    it (`representations`) with no model call, so an operator can see what a strictly symbolic
    digest would send -- its prompt, its code, comment and ref volume, the budget it saturated and
    the context outside every declaration it drops -- beside the reference that would be sent
    instead. Nothing is created and no state is written: it is an inspection, and it writes to
    stdout so the #188 replay can keep the operator's own text.
    """
    if not os.path.isfile(transcript):
        print(f"not measured: no session at {transcript}; pass the transcript of a finished "
              f"session, as the fold reads it")
        return 2
    report = representations(transcript, workspace, sid, host=host, repo=repo)
    print(f"A, B and C of one session -- {report['session']['transcript']} "
          f"(host {host}, root {workspace}):")
    print("A is the native pipeline; B is the same observations, symbols only; C is B with the "
          "recovery lane. No model call, and no state read or written.")
    for line in summary(report):
        print("  " + line)
    lost = report["variants"]["B"]["lost"]
    if lost["files"]:
        print("\nWhat B and C no longer show, per file (the context outside every declaration):")
        for entry in lost["files"]:
            print(f"  {entry['path']}: {entry['lines']} line(s), {entry['chars']} character(s), "
                  f"{entry['imports']} import(s)")
    else:
        print("\nNothing outside a declaration was read here: B and C drop no context.")
    refused = report["variants"]["C"]["refusals"]
    print("\nThe recovery lane attempted nothing in this session." if not refused else
          f"\nWhat the recovery lane refused: {json.dumps(refused, sort_keys=True)}")
    return 0


if __name__ == "__main__":            # python3 experiments/knowledge_variants.py SESSION
    import sys
    sys.exit(variants(*sys.argv[1:]))
