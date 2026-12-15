"""Code Memory's selection and injection preparation.

What a tool call that names a file or a symbol is given: the eligible Code Memory its mentions
make eligible, ranked and cut to the budgets, as the text the plugin injects after that call.
The distiller specialization -- the proposal, admission and state -- is `distiller`; the fold
step that drives it on a finished session is `fold`."""
import json
import os
import re

from .distiller import (COMMENTS_HEADER, DIGEST_HEADER, EXCERPTS_HEADER,  # re-exported
                        CodeMemoryDistiller, deliverable_proofs, SIGNALS_HEADER, proofs_of)
from .paths import workspace_id  # re-exported: the key the benchmark harness names its series by


# Strength of a match; 0 means the request does not name it. A signal's kind -- `"symbol"` or
# `"file"`, what its contract says it is -- decides which ranking applies, and is never guessed
# from the name's shape, which would make `Makefile` a symbol and `target` a file.
SYMBOL, PATH, FILE_NAME = 3, 2, 1
CODE_MEMORY_HEADER = (
    "# Code Memory from earlier sessions\n"
    "Use Code Memory if it covers the point and sources match code. "
    "Read code for gaps or contradictions."
)
def code_memory_block(lines, header=CODE_MEMORY_HEADER):
    """The block these cards are delivered in: the delivery `header`, then one line per card,
    and `""` when no card fits. `header` is the product's own unless a caller NAMES another:
    no setting, no environment variable, and no caller inside `tokeneconomizer/` names one, so
    the text an experiment A/Bs lives in that experiment (ticket #115) and the package carries
    no wording it does not deliver."""
    return "\n".join([header, *lines]) + "\n" if lines else ""


def code_memory_tokens(text):
    return (len(text) + 3) // 4


# A dot extends the name only between identifier characters. A leading ellipsis or a
# sentence-ending dot still delimits it.
_WHOLE_NAME_LEFT = r"(?<!\w)(?<!\w\.)"
_WHOLE_NAME_RIGHT = r"(?!\w)(?!\.\w)"


def match_strength(text, signal, kind):
    """How strongly a text names this signal, whose `kind` -- "symbol" or "file" -- the contract
    carries: a symbol named as its whole name, dotted chain included, beats the file named by its
    full path, which beats its bare file name; never a piece of a longer name. The kind is never
    guessed from the name's shape, which would make `Makefile` a symbol and `target` a file."""
    if not isinstance(signal, str) or not signal:
        return 0
    text = text.replace("\\", "/")
    if kind == "symbol":
        return SYMBOL if re.search(
            rf"{_WHOLE_NAME_LEFT}{re.escape(signal)}{_WHOLE_NAME_RIGHT}", text) else 0
    path = signal.replace("\\", "/")
    for name, strength in ((path, PATH), (path.rsplit("/", 1)[-1], FILE_NAME)):
        if name and re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-]|\.\w)", text,
                              re.IGNORECASE):
            return strength
    return 0


class CodeMemory(CodeMemoryDistiller):
    """The Code Memory stage the plugin runs: the specialized distiller, plus the selection a
    tool call's mentions drive. `CodeMemory` stays importable from here -- the controller, the
    CLI and the tests load it by this name."""

    def signals(self, fact):
        """A Code Memory's signals, one per source, as `(signal, kind)` pairs: the symbol its
        contract names, else its file. An entry whose target is test code names nothing at all
        (#220): `deliverable_proofs` withholds every proof of it, so it is offered nowhere, and
        `covering_symbol` walks this list."""
        out = []
        for proof in deliverable_proofs(fact):
            kind = "symbol" if proof.get("kind") == "symbol" and proof.get("symbol") else "file"
            signal = proof.get("symbol") if kind == "symbol" else proof.get("path")
            if isinstance(signal, str) and signal and (signal, kind) not in out:
                out.append((signal, kind))
        return out

    def files(self, fact):
        """The files a Code Memory covers: one per source, and none at all for an entry whose
        target is test code (#220) -- which is what makes it unreachable by a file mention, and
        what `read_before` reads."""
        out = []
        for proof in deliverable_proofs(fact):
            path = proof.get("path")
            if isinstance(path, str) and path:
                path = os.path.normpath(path).replace("\\", "/")
                if path not in out:
                    out.append(path)
        return out

    def nameable(self):
        """Every signal a tool call can name, as `(signal, workspace file, kind)` triples: for
        each injectable Code Memory and each source, the contract's signal -- the symbol when it has
        one, else the file -- with the source's file itself and what each signal is, so a call
        names a covered file by its path or bare name even when the Code Memory's signal is a
        symbol, and no matcher has to guess the kind from the signal's shape. The plugin's
        tool-call seam matches these against a call's text; what counts is what a triple says,
        never a parsed command. An entry whose target is test code contributes no triple (#220),
        and this is the only list a call is matched against."""
        out = []
        for fact in self.facts.values():
            if not fact.injectable():
                continue
            for proof in deliverable_proofs(fact):
                path = proof.get("path")
                if not isinstance(path, str) or not path:
                    continue
                path = os.path.normpath(path).replace("\\", "/")
                symbol = proof.get("symbol") if proof.get("kind") == "symbol" else None
                if symbol:
                    out.append((symbol, path, "symbol"))
                out.append((path, path, "file"))
        return out

    def _covering(self, match):
        """The eligible Code Memory `match` accepts, as `(fact, matched)` pairs: highest firing
        rate first, then registration order. `match(fact)` answers the signal the entry covers
        -- always a non-empty string -- or None when it covers nothing of the kind asked for.
        The walk, the eligibility, the proof check and the ranking are one thing; what an
        entry has to cover is all that the file and symbol paths decide."""
        ranked = []
        for order, fact in enumerate(self.facts.values()):
            if not fact.injectable():
                continue
            matched = match(fact)
            if matched and self.contract_valid(fact):
                ranked.append(((-fact.firing_rate(), order), fact, matched))
        return [(fact, matched) for _key, fact, matched in sorted(ranked, key=lambda r: r[0])]

    def covering(self, path):
        """The eligible Code Memory covering a file named by its path or bare name (a
        workspace-relative path), as `(fact, path)` pairs, highest firing rate first, then
        registration order."""
        return self._covering(lambda fact: path if path in self.files(fact) else None)

    def covering_symbol(self, symbol):
        """The eligible Code Memory covering a symbol named as a whole identifier, as `(fact,
        symbol)` pairs, highest firing rate first, then registration order."""
        return self._covering(
            lambda fact: symbol if (symbol, "symbol") in self.signals(fact) else None)

    def named(self, mentions):
        """The eligible Code Memory these `(signal, path, strength, kind)` mentions make eligible,
        strongest mention first, then highest firing rate, then registration order. A file
        mention -- its path or bare name -- makes every entry covering that file eligible,
        including those about its symbols; a symbol mention makes only the entries covering
        that symbol eligible, never the file it was inferred in."""
        order = {fact.id: n for n, fact in enumerate(self.facts.values())}
        ranked, seen = [], set()
        for signal, path, strength, kind in mentions:
            if not isinstance(strength, int) or strength <= 0:
                continue
            items = (self.covering_symbol(signal) if kind == "symbol"
                     else self.covering(path))
            for fact, matched in items:
                if fact.id in seen:
                    continue
                seen.add(fact.id)
                ranked.append(((-strength, -fact.firing_rate(), order[fact.id]), fact, matched))
        return [(fact, matched) for _key, fact, matched in sorted(ranked, key=lambda r: r[0])]

    def selection(self, mentions=None, max_facts=4, max_tokens=150, given=None,
                  header=CODE_MEMORY_HEADER):
        """What the mentions of one tool call put in context: its text ("" when nothing fits)
        and the `(fact, signal)` pairs that fit the budget, ranked before the cut -- the eligible
        Code Memory the `(signal, path, strength, kind)` mentions make eligible, a file mention
        every entry covering that file including its symbols' entries, a symbol mention only
        the entries covering that symbol. `given`, when a list, holds the ids already injected:
        those are left out, and the ids chosen here are appended to it (the caller's list is
        mutated). `header` opens the block and counts against the cap like any other text: the
        product's own, unless the #115 experiment names its variant, which nothing in the
        plugin does."""
        chosen, lines, seen = [], [], set(given or ())
        for fact, signal in self.named(mentions or ()):
            if len(lines) >= max_facts:
                break
            if fact.id in seen:
                continue
            line = self._card_line(fact)
            if code_memory_tokens(code_memory_block([*lines, line], header)) > max_tokens:
                continue
            lines.append(line)
            chosen.append((fact, signal))
            seen.add(fact.id)
            if given is not None:
                given.append(fact.id)
        return code_memory_block(lines, header), chosen

    @staticmethod
    def _card_line(fact):
        return "- " + json.dumps(fact.injection, ensure_ascii=False)
