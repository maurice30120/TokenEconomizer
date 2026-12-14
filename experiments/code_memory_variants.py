"""What one finished session costs Code Memory, measured from one fold (#187, re-framed by #192).

This is the measurement that compared three representations of one session -- A, the native
pipeline, B, the same observations shown and proved symbols only, and C, B plus the recovery lane
of #185/#186/#190 -- and it is kept because the #188 report
(`docs/benchmark/symbolic-variants-188/`) is reproduced from it. What changed is the product, not
the measurement's job: the owner decided that Code Memory is symbols only, so A and B no longer
exist as paths and C is what every installation now runs. The module therefore folds ONCE and
measures that one pipeline, and the name it publishes the row under is `"C"` -- the name the page's
own tables already used for the representation that survived.

Two of its figures outlived the comparison, because neither of them needs a second rendering:

- `lost` is what the catalogue no longer carries of the code it read: the imports, the module-level
  initialisation and the route and configuration tables that stand outside every declaration. It
  used to be `B - A`, computed from the retained text of the same fold rather than from a second
  render, so it is the same number now that A is gone.
- `refusals` is the recovery lane's own record of itself, and the lane runs on every fold, so the
  report says what it refused -- by name -- instead of that it did not run.

The counterfactuals the comparison needed (`B - A` on the prompt, `C - B` on reads and entries)
are gone with the paths they compared. Nothing here calls a model, reads a clock, or iterates a
set: one session measures the same twice, and no number is a claim about a model's quality or about
a saving a real run would produce.

A representation is not the stock's variant of a mechanism (`distiller._admit_code_memory`): that one
is another version of the code an entry explains, and it is untouched by any of this.

`measure` at the bottom is the operator's command that was `te Code Memory variants`: it left the
product CLI for the same reason and is run from here
(`python3 experiments/code_memory_variants.py SESSION`).
"""
import json
import os
import re

from tokeneconomizer.code_memory.digest import BUDGET, Digest, session_unit
from tokeneconomizer.code_memory.distiller import digest_sections, proposal_instructions
from tokeneconomizer.code_memory.proof import declarations_of
from tokeneconomizer.code_memory.stage import code_memory_tokens

# The name the #188 page publishes this one row under: the representation that survived the
# switch, spelled as its own tables already spelled it. Nothing selects it -- it is a label.
STATE = "C"

# The statements a module runs besides declaring: the catalogue keeps none of them, and counting
# the import lines apart says whether what was lost was context or a route table.
_IMPORT = re.compile(r"^\s*(?:import|from|require|use|package|#include|using)\b")


def measurement(transcript, root, iid="s0", host="claude", captures=None, scope=None,
                repo="", catalogue=()):
    """What one finished session costs the product's one pipeline, measured from one fold.

    `transcript` is what the agent logged and `root` the checkout it ran in; `host` names the
    reader, `captures` the session's partial-read captures and `scope` the roots its reads may come
    from (see `provenance.Scope`). `repo` is the logical repository the prompt names, and
    `catalogue` the stock the prompt offers for revision -- empty by default, because the stock is
    a constant of the installation and not of the session.

    The report is `{"session": {...}, "measurement": {...}}`, and the measurement reports:

    - `prompt_chars`/`prompt_tokens`: the COMPLETE proposal prompt the proposer would receive --
      the instructions `distiller.proposal_instructions` writes and the digest
      `distiller.digest_sections` renders -- with the characters turned into tokens the way
      `stage.code_memory_tokens` estimates them;
    - `code_chars`, `comment_chars`, `ref_chars`: the volume of the catalogue's code, of the
      agent's own comments, and of the paths and refs the catalogue names;
    - `saturation`: the session's budget, the reads it made, the units they became, the units it
      retained, the refs the budget evicted and the characters it charged. A session that does not
      fit saturates; what it evicted cannot be cited (`out-of-digest`);
    - `coverage`: the reads the session made, the refs the catalogue shows, and the fraction
      between them -- `None`, never zero, when the session read nothing at all;
    - `repetitions`: the reads one unit absorbed (`merged`) and the catalogue entries those units
      became, so a repeated read of one version shows as one entry and its own ref;
    - `lost`: what this catalogue no longer carries of the code it read -- the non-blank lines
      outside every declaration of the complete reads, the characters they hold newline included,
      how many of them are import statements, and the same figures per file. Blank lines are not
      context and are counted nowhere. Before #192 this was the B-minus-A difference; with one
      representation it is the product's own figure, and it is the one the #188 report publishes;
    - `refusals`: what the recovery lane reported of itself -- `{}` when it ran and refused
      nothing, never a missing key, because the lane runs on every fold.

    A recording with no real user message is no session: the measurement reports no unit, and the
    coverage fraction stays `None` rather than becoming a zero it cannot mean.
    """
    refusals = {}
    session, measured = _folded(transcript, root, iid, host, captures, scope, refusals)
    return {"session": {"id": iid, "host": host, "transcript": str(transcript),
                        "root": str(root)},
            "measurement": _measured(session, measured, repo, catalogue, refusals)}


def _folded(transcript, root, iid, host, captures, scope, recovery):
    """One session folded once, and what its retention did: `(session, measures)` -- the same
    transcript, the same readers, and the one recovery lane every fold now runs."""
    measured = {}
    session = session_unit(transcript, root, iid, host=host, captures=captures, scope=scope,
                           recovery=recovery, measures=measured)
    return session, measured


def _measured(session, measured, repo, catalogue, refusals):
    """The product's row: the digest this window renders as, what the prompt would cost, and the
    volumes, saturation, coverage, repetitions and lost context behind it."""
    digest = Digest()
    digest.absorb(session)                       # a session with no real message keeps nothing
    view = digest.view()
    prompt = proposal_instructions(repo, list(catalogue)) + digest_sections(view)
    reads = measured.get("reads", 0)
    shown = sum(len(entry["refs"]) for entry in view["excerpts"])
    return {"prompt_chars": len(prompt), "prompt_tokens": code_memory_tokens(prompt),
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
            "lost": _lost(session),
            "refusals": refusals}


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
    """The measurement as the line a reader scans: its prompt in characters and estimated tokens,
    its volumes, what the budget evicted and what the catalogue no longer shows.

    It is a rendering of the report and nothing more -- every number is the one `measurement`
    measured, so a published figure can be read straight off this line.
    """
    row = report["measurement"]
    return [f"{STATE}  prompt={row['prompt_chars']}c/{row['prompt_tokens']}t "
            f"code={row['code_chars']}c comments={row['comment_chars']}c refs={row['ref_chars']}c "
            f"units={row['saturation']['retained']}/{row['saturation']['units']} "
            f"shown={row['coverage']['shown']}/{row['coverage']['reads']} "
            f"evicted={len(row['saturation']['evicted'])} "
            f"lost={row['lost']['lines']}l/{row['lost']['chars']}c/{row['lost']['imports']}i"
            + (f" refused={row['refusals']}" if row["refusals"] else "")]


def measure(transcript, workspace, host="claude", sid="s0", repo=""):
    """This experiment's operator command: what one recorded session costs, printed.

    It was `te Code Memory variants`, and it left the product CLI with the module it renders: the
    product has one representation, so a command whose subject is the comparison of three has no
    business in `te`. It reads a session already on disk and measures it (`measurement`) with no
    model call, so an operator can see what a symbols-only digest would send -- its prompt, its
    code, comment and ref volume, the budget it saturated and the context outside every
    declaration the catalogue drops. Nothing is created and no state is written: it is an
    inspection, and it writes to stdout so the #188 replay can keep the operator's own text.
    """
    if not os.path.isfile(transcript):
        print(f"not measured: no session at {transcript}; pass the transcript of a finished "
              f"session, as the fold reads it")
        return 2
    report = measurement(transcript, workspace, sid, host=host, repo=repo)
    print(f"This session, as Code Memory sends it -- {report['session']['transcript']} "
          f"(host {host}, root {workspace}):")
    print("One representation: a declaration is the unit of evidence, and the recovery lane "
          "always runs. No model call, and no state read or written.")
    for line in summary(report):
        print("  " + line)
    lost = report["measurement"]["lost"]
    if lost["files"]:
        print("\nWhat the catalogue no longer shows, per file (the context outside every "
              "declaration):")
        for entry in lost["files"]:
            print(f"  {entry['path']}: {entry['lines']} line(s), {entry['chars']} character(s), "
                  f"{entry['imports']} import(s)")
    else:
        print("\nNothing outside a declaration was read here: the catalogue drops no context.")
    refused = report["measurement"]["refusals"]
    print("\nThe recovery lane attempted nothing in this session." if not refused else
          f"\nWhat the recovery lane refused: {json.dumps(refused, sort_keys=True)}")
    return 0


if __name__ == "__main__":            # python3 experiments/code_memory_variants.py SESSION
    import sys
    sys.exit(measure(*sys.argv[1:]))
