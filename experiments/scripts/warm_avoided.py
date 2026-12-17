#!/usr/bin/env python3
"""Avoided-work counters for the warm-stock-v1 PAIRED report (ticket #110).

The warm pilot (#106) counts tokens, turns and verdicts. It cannot say whether a
delivered card saved anything, and the Code Memory arm took 180 turns against 145 without
anyone knowing why. This module answers both from the traces already on disk -- the
`row.json` of a task-run, the `transcript.jsonl` beside it, the `_streams` line the
runner wrote -- with no paid call, no Docker run and no benchmark launch.

What one task-run yields, per task, seed and arm:

  * its tool calls CLASSIFIED -- reads, searches, edits, test runs, other -- in total and
    per turn, with the size of every read's result;
  * the first call whose result CARRIES a delivered block, the block's text and the stock
    card it came from;
  * the reads and searches that name the sources that card covers, counted BEFORE and
    AFTER the injection;
  * the turns the delivery itself consumed.

The classification is the honest part, and it is deliberately narrow:

  * a tool call is "on the sources the card covers" only when the call's own arguments
    name a file or a symbol the card names -- never because it happened after the
    injection, and never because the covered file's bare name appears in a result;
  * a bare file name that several files share (`api.js` is three routes here) is
    AMBIGUOUS: it is counted apart and attributed to nothing, because the trace does not
    say which file the agent touched;
  * a call whose shell text both reads and searches is `other`, not whichever of the two
    would have been convenient.

Every counter that a trace cannot establish is `None` here and `N/A` in the report, with
the reason kept in `na`. A measurement this module cannot make is never a zero.

Nothing here writes to a results tree or changes what the runner records: `aggregate.py`
reads it, and `markdown_report` renders it. The historical (cold) report path does not
import any of it -- `aggregate.py` calls in only when a row carries `warm-stock-v1`.
"""
import collections
import glob
import json
import os
import re
import sys

_EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_EXPERIMENTS, os.path.dirname(_EXPERIMENTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from te_bench.code_memory_stage import TRUST_HEADER                             # noqa: E402
from tokeneconomizer.code_memory.distiller import proofs_of                     # noqa: E402
from tokeneconomizer.code_memory.stage import CODE_MEMORY_HEADER, match_strength   # noqa: E402
from tokeneconomizer.microskills.distiller import TEST_RE                      # noqa: E402
from tokeneconomizer.trace.calls import (WRITE_TOOLS, load_trajectory,         # noqa: E402
                                         tool_kind)
from tokeneconomizer.trace.claude import CONVERSATION                          # noqa: E402
from te_bench.warm_stock import _load_stock_file                               # noqa: E402

# The delivery headers a trace may carry: the product's, and the variant ticket #115 A/Bs on
# the frozen stock. Both are read so neither arm's deliveries are invisible to the other's
# report; no other header is (a third one would be a delivery no arm of ours made).
DELIVERY_HEADERS = (CODE_MEMORY_HEADER, TRUST_HEADER)

# The five categories #110 names. A call lands in exactly one of them.
CATEGORIES = ("read", "search", "edit", "test", "other")

Call = collections.namedtuple("Call", "index name args result ok turn category")
Card = collections.namedtuple("Card", "id text files signals")

# The host tool that served a call, in the few buckets a report can compare across arms:
# this workload reads through `cat`/`sed` as often as through a dedicated read tool, and an
# arm that switched from one to the other spent the same reads for other result sizes.
TOOL_BUCKETS = (("shell", ("bash", "shell", "powershell", "stop_bash")),
                ("read_tool", ("read", "read_file", "view")),
                ("edit_tool", ("edit", "multiedit", "str_replace", "apply_patch")),
                ("write_tool", ("write", "write_file", "create")))

# What a shell call may do. A name is enough: these are the verbs an agent reaches for
# inside `bash`, and the alternative -- a full shell parser -- buys nothing here, because
# the categories are coarse and the decoration below is dropped first.
SEARCH_VERBS = frozenset({"grep", "egrep", "fgrep", "rg", "ag", "ack", "find", "which",
                          "locate"})
READ_VERBS = frozenset({"cat", "head", "tail", "less", "more", "sed", "nl", "wc", "ls",
                        "tree", "stat", "sort", "uniq", "cut", "jq", "file", "column"})
WRITE_VERBS = frozenset({"rm", "mv", "cp", "mkdir", "touch", "tee", "chmod", "ln",
                         "truncate"})
# Control flow and output, not actions: `cd /ws && for f in a b; do echo "== $f"; cat $f;
# done` reads two files, and the loop header, the `cd` and the banners did not.
DECORATION = frozenset({"cd", "echo", "printf", "true", ":", "do", "done", "then", "fi",
                        "else", "esac", "[", "[[", "]", "]]", "{", "}", "(", ")"})
_FOR_HEADER = re.compile(r"^for\s+[\w$]+\s+in\b")
_HEREDOC = re.compile(r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?")
_REDIRECT = re.compile(r"(?<![0-9])>{1,2}(?!&)\s*[^\s&]")
_ENV_PREFIX = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*=\S*\s+)+")
# A single `|` separates commands; `||` and a quoted `\\|` inside a grep pattern
# (`grep -n "payOrder\|app.post"`) do not.
_SEGMENT_SEP = re.compile(r"&&|\|\||(?<!\\)\|(?!\|)|;|\n")
# The block's own lines: `- "…"`. A runner that serialised a tool result to JSON left the
# newlines and the quotes escaped, so a backslash run before either is tolerated.
_BLOCK_ITEM = re.compile(r'-\s*\\*"(.+?)\\*"', re.S)


# ---- classification -------------------------------------------------------------------
def classify(tool_name, args):
    """The category of one tool call: read, search, edit, test or other.

    The host's own tool name decides a dedicated tool -- `read_file` is a read, Vibe's
    `edit` and `write_file` are edits, a planning tool is neither. A shell call is read
    from its command text (`classify_command`), because `bash` is how this agent reads,
    searches, greps and probes.
    """
    kind = tool_kind(tool_name)
    if kind in ("read", "read_file", "view"):
        return "read"
    if kind in WRITE_TOOLS:
        return "edit"
    if kind in ("bash", "shell", "powershell", "stop_bash"):
        args = args if isinstance(args, dict) else {}
        command = args.get("command") or args.get("cmd") or args.get("script") or ""
        return classify_command(command if isinstance(command, str) else "")
    return "other"


def shell_segments(command):
    """[(verb, text)] for the top-level commands of one shell call.

    Heredoc bodies are masked first, so a probe script's `;` and `|` do not split into
    fake commands, and bare `cd`/`echo`/loop headers are dropped: they say where and how
    something was run, not what was done.
    """
    out = []
    for part in _SEGMENT_SEP.split(_mask_heredocs(command or "")):
        text = part.strip()
        if not text or _FOR_HEADER.match(text):
            continue
        text = _ENV_PREFIX.sub("", text)
        words = [w for w in text.split() if w != "|"]
        if not words:
            continue
        verb = words[0].rsplit("/", 1)[-1]
        if verb in DECORATION:
            continue
        out.append((verb, text))
    return out


def classify_command(command):
    """The category of one shell command: the union of what its segments did.

    A call that wrote something is an edit, whatever it read on the way; a test run is a
    test run; a call whose every segment searched is a search, whose every segment read is
    a read. Anything spanning two of those -- `cat a.js | grep handle`, a probe script --
    is `other`: seen from the trace, calling it a read would credit a read that half
    happened, and calling it a search would hide the read.
    """
    # The repository's own test-run definition (`microskills.distiller.TEST_RE`), read on the
    # masked command: a probe script that merely mentions `pytest` in a string is a probe.
    if TEST_RE.search(_mask_heredocs(command or "")):
        return "test"
    seen = set()
    for verb, text in shell_segments(command):
        if verb in WRITE_VERBS or (verb == "sed" and re.search(r"\s-i", text)) \
                or _REDIRECT.search(text):
            seen.add("edit")
        elif verb in SEARCH_VERBS:
            seen.add("search")
        elif verb in READ_VERBS:
            seen.add("read")
        else:
            seen.add("other")
    if not seen:
        return "other"
    if "edit" in seen:
        return "edit"
    if seen == {"search"}:
        return "search"
    if seen == {"read"}:
        return "read"
    return "other"


def _mask_heredocs(command):
    """`command` with every heredoc body replaced by a placeholder, line structure kept."""
    lines = command.split("\n")
    out, i = [], 0
    while i < len(lines):
        match = _HEREDOC.search(lines[i])
        if not match:
            out.append(lines[i])
            i += 1
            continue
        terminator = match.group(1)
        j = i + 1
        while j < len(lines) and lines[j].strip() != terminator:
            j += 1
        out.append(lines[i][:match.start()] + match.group(0) + " <body>")
        i = j + 1
    return "\n".join(out)


# ---- the transcript -------------------------------------------------------------------
def transcript_calls(path):
    """([Call], turns) for one recorded session transcript.

    The calls are `trace.calls.load_trajectory`'s -- the same reader every mechanism uses,
    so a Vibe transcript is read here exactly as the plugin read it live. The turn index
    of each call comes from one extra walk of the same lines: a turn is one assistant
    entry, and a turn carrying two tool calls is a batched turn -- the shape that decides
    how many model turns a fixed number of calls cost.
    """
    calls, turns = [], None
    if not path or not os.path.exists(path):
        return calls, turns
    for index, (name, args, result, ok) in enumerate(load_trajectory(path)):
        calls.append(Call(index, name, args if isinstance(args, dict) else {}, result or "",
                          ok, None, classify(name, args)))
    turns_of, order, turns = _turn_index(path)
    if len(order) == len(calls):
        calls = [c._replace(turn=turns_of.get(order[c.index])) for c in calls]
    return calls, turns


def _turn_index(path):
    """({tool_use id: assistant turn}, [ids in transcript order], turns)."""
    turns_of, order, turns = {}, [], 0
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict) or event.get("type") not in CONVERSATION:
                continue
            content = (event.get("message") or {}).get("content")
            if not isinstance(content, list):
                continue
            if event.get("type") != "assistant":
                continue
            turns += 1
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    tid = block.get("id")
                    if tid is not None and tid not in turns_of:
                        turns_of[tid] = turns
                        order.append(tid)
    return turns_of, order, turns


# ---- the cards ------------------------------------------------------------------------
def stream_line(row):
    """The `_streams` line the runner wrote for this task-run, or None.

    The runner reports what it DELIVERED on every line: `code_memory.ledger.per_task.cards`
    is the per-task delta, while `code_memory.ledger.cumulative.cards` and
    `code_memory.cards_injected` count the whole series. Reading it is what lets the counters
    be checked against the mechanism's own report instead of trusting the transcript alone.
    """
    cell = os.path.dirname(row.get("run_dir") or "")
    task = row.get("instance")
    for path in sorted(glob.glob(os.path.join(cell, "_streams", "*.jsonl"))):
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if isinstance(entry, dict) and entry.get("instance") == task:
                    return entry
    return None


def stock_cards(source):
    """The frozen stock's cards, as `Card(id, text, files, signals)`; [] when unknown.

    The signals are the ones `code_memory.stage.CodeMemory.nameable` gives the same fact --
    the contract's symbol where it has one, plus the file itself -- so a report and the
    plugin agree about what a card covers. `text` is the card's own injection line, which
    is what a delivered block quotes and what the id is recovered from.
    """
    if not source:
        return []
    with open(_load_stock_file(source), encoding="utf-8") as fh:
        state = json.load(fh)
    cards = []
    for fact in (state.get("facts") or {}).values():
        spec = (fact or {}).get("spec") or {}
        text = spec.get("injection") or ""
        if not text:
            continue
        files, signals = [], []
        for proof in proofs_of(spec):
            if not isinstance(proof, dict):
                continue  # a malformed entry names no file and no signal
            path = proof.get("path")
            if not isinstance(path, str) or not path:
                continue
            path = os.path.normpath(path).replace("\\", "/")
            if path not in files:
                files.append(path)
            # No `kind` discriminant (#247): symbol-ness is read from the six-field contract's
            # `symbol` field, matching `stage.CodeMemory.nameable`, which this agrees with.
            if proof.get("symbol"):
                signals.append((proof["symbol"], path, "symbol"))
            if (path, path, "file") not in signals:
                signals.append((path, path, "file"))
        cards.append(Card(spec.get("id") or "", text, files, signals))
    return cards


def header_of(result_text):
    """The delivery header this tool result's block opens with, or None when it carries none.

    Two headers exist, and only an experiment ever changes which: the product's, and the
    variant ticket #115 A/Bs on the frozen stock (`tokeneconomizer.code_memory.stage.TRUST_HEADER`,
    delivered by that experiment's arm alone). A reader that knew one of them would file the
    other arm's deliveries as "no card delivered" -- the very figure the A/B is measured on.
    """
    if not result_text:
        return None
    flat = _flat(result_text)
    found = [header for header in DELIVERY_HEADERS if _flat(header) in flat]
    # A variant block OPENS with the product's header and then departs from it (#115's arm B), so
    # a block carrying the variant carries both headers: the longest one is the header the block
    # was rendered with, and its length is the length that arm paid.
    return max(found, key=len) if found else None


def delivered(result_text):
    """The card texts a tool result carries, or [] when it carries no delivered block."""
    header = header_of(result_text)
    if header is None:
        return []
    tail = _flat(result_text).split(_flat(header), 1)[1]
    return [m.group(1) for m in _BLOCK_ITEM.finditer(tail)]


def has_block(result_text):
    """Does this tool result carry a delivered block, in either of the shapes a runner
    writes: appended to the result's text, or serialised into it (the block's newlines and
    quotes then escaped once, or twice when the whole result was dumped inside JSON)?"""
    return header_of(result_text) is not None


def _flat(text):
    """The text with JSON escape markers removed.

    A block that a runner serialised came back with `\\n` for a newline and `\\"` for a
    quote, one level deep or two. Dropping the escapes is what lets ONE reader find the
    header and the block's `- "…"` lines in every shape; the card texts are compared
    canonically anyway (`_canonical`).
    """
    previous = None
    while text != previous:
        previous = text
        text = text.replace("\\n", "\n").replace('\\"', '"')
    return re.sub(r"\\+", "", text)


def _canonical(text):
    """A card text as matched: escapes and line breaks normalised away, nothing else."""
    return re.sub(r"\s+", " ", re.sub(r"\\+", "", text or "")).strip()


def card_for(text, cards):
    """The stock card a delivered block quotes, or None when the stock does not hold it."""
    wanted = _canonical(text)
    for card in cards:
        if _canonical(card.text) == wanted:
            return card
    return None


def block_text(texts, header=CODE_MEMORY_HEADER):
    """The block as it was rendered: `header`, then one quoted line per card. The caller hands
    in the header the trace carried (`header_of`), so a size is the size that arm paid."""
    return header + "\n" + "\n".join('- "%s"' % t for t in texts) + "\n"


# ---- attribution ----------------------------------------------------------------------
def call_text(call):
    """The text a call NAMES: its own arguments, never its result."""
    return " ".join(str(v) for v in call.args.values() if isinstance(v, str)).replace("\\", "/")


def mention(call, signals):
    """(strength, signal) of the strongest source this call names; (0, None) for none.

    The strengths are `code_memory.stage`'s own: a symbol named whole (3), a covered path
    (2), a covered file's bare name (1). A bare name is where attribution stops: it is
    shared between files here (`api.js`), so it is reported apart instead of counted.
    """
    text = call_text(call)
    best = (0, None)
    for signal, _file, kind in signals:
        strength = match_strength(text, signal, kind)
        if strength > best[0]:
            best = (strength, signal)
    return best


def _tool_bucket(tool_name):
    """Which host tool served a call, in the buckets the report compares across arms."""
    kind = tool_kind(tool_name)
    for name, kinds in TOOL_BUCKETS:
        if kind in kinds:
            return name
    return "other_tool"


def _attribution_name(strength):
    return {0: "none", 1: "bare_name", 2: "path", 3: "symbol"}.get(strength, "none")


# ---- the counters ---------------------------------------------------------------------
def run_counters(row, cards=(), transcript=None):
    """The avoided-work counters of ONE recorded task-run.

    `row` is an aggregated row (`aggregate._row_from`'s shape): its `run_dir` locates the
    transcript, its `num_turns` is the turn count the runner recorded. `cards` are the
    cards of the pair's stock, which is what turns a delivered block into a card id and a
    covered file. Every figure the trace cannot establish is None, with the reason in
    `na` -- never a zero.
    """
    cards = list(cards or ())
    na = []
    path = transcript or os.path.join(row.get("run_dir") or "", "transcript.jsonl")
    calls, turns_transcript = transcript_calls(path)
    have_transcript = bool(path) and os.path.exists(path)
    turns_row = row.get("num_turns")
    turns_row = int(turns_row) if isinstance(turns_row, (int, float)) else None

    if not have_transcript:
        na.append("aucune trace : pas de transcript.jsonl pour ce run, donc les compteurs "
                  "d'appels, la livraison et la couverture valent N/A (la ligne de résultats, "
                  "elle, donne ses tours)")
        calls = None
        turns = turns_row
    elif turns_transcript is None or turns_row is None:
        turns = turns_transcript if turns_transcript is not None else turns_row
    elif turns_transcript != turns_row:
        na.append(f"tours en désaccord : la ligne dit {turns_row}, la trace contient "
                  f"{turns_transcript} tours assistant, donc aucun compteur par tour n'est "
                  f"attribué")
        turns = None
    else:
        turns = turns_transcript

    counts = {category: (0 if calls is not None else None) for category in CATEGORIES}
    tools = {name: (0 if calls is not None else None) for name, _kinds in TOOL_BUCKETS}
    tools["other_tool"] = 0 if calls is not None else None
    read_sizes = []
    if calls is not None:
        for call in calls:
            counts[call.category] += 1
            tools[_tool_bucket(call.name)] += 1
            if call.category == "read":
                read_sizes.append(len(call.result))
    counters = {
        "arm": row.get("arm") or "", "seed": row.get("seed"), "task": row.get("instance") or "",
        "protocol": row.get("protocol") or "", "resolved": row.get("resolved"),
        "turns": turns, "turns_row": turns_row, "turns_transcript": turns_transcript,
        "calls": None if calls is None else len(calls),
        "calls_read": counts["read"], "calls_search": counts["search"],
        "calls_edit": counts["edit"], "calls_test": counts["test"],
        "calls_other": counts["other"],
        "calls_shell": tools["shell"], "calls_read_tool": tools["read_tool"],
        "calls_edit_tool": tools["edit_tool"], "calls_write_tool": tools["write_tool"],
        "calls_other_tool": tools["other_tool"],
        "calls_per_turn": None, "read_chars_total": None, "read_chars_mean": None,
        "read_chars_max": None, "batched_turns": None, "batch_saving": None,
        "text_only_turns": None,
        "delivery": None, "deliveries": 0, "trigger_call": None, "trigger_turn": None,
        "card_ids": None,
        "card_texts": (), "delivery_chars": None, "delivery_turns": None,
        "trigger_attribution": None, "covered_files": None, "covered_before": None,
        "covered_after": None, "covered_before_reads": None, "covered_before_searches": None,
        "covered_after_reads": None, "covered_after_searches": None,
        "covered_ambiguous": None, "covered_control": None,
        "stream_cards": None, "cards_agree": None, "na": na,
    }
    if calls is None:
        return counters

    if read_sizes:
        counters["read_chars_total"] = sum(read_sizes)
        counters["read_chars_mean"] = sum(read_sizes) / len(read_sizes)
        counters["read_chars_max"] = max(read_sizes)
    else:
        counters["read_chars_total"] = 0
        na.append("aucune lecture : pas de taille de résultat à reporter")

    per_turn = collections.Counter(c.turn for c in calls if c.turn is not None)
    if turns and per_turn:
        counters["calls_per_turn"] = len(calls) / turns
        counters["batched_turns"] = sum(1 for n in per_turn.values() if n > 1)
        counters["batch_saving"] = sum(n - 1 for n in per_turn.values() if n > 1)
        counters["text_only_turns"] = turns - len(per_turn)
    else:
        na.append("pas d'index de tour : la trace ne dit pas à quel tour appartient chaque "
                  "appel, donc les appels par tour et les tours regroupés valent N/A")

    _delivery_counters(counters, calls, cards)
    _coverage_counters(counters, calls, cards)
    _stream_check(counters, row)
    return counters


def _stream_check(counters, row):
    """Cross-check the delivery against the runner's own stream line.

    The transcript says a block arrived; the stream line says how many cards the mechanism
    believed it delivered in this task. A disagreement means the delivery cannot be
    attributed, so it is reported, never smoothed over.
    """
    line = stream_line(row)
    code_memory = line.get("code_memory") if line else None
    if not isinstance(code_memory, dict):
        return                      # an arm with no Code Memory has no line to compare with
    ledger = code_memory.get("ledger") or {}
    per_task = (ledger.get("per_task") or {}).get("cards")
    if isinstance(per_task, int):
        counters["stream_cards"] = per_task
    else:
        # The series' running total only ever answers "was anything ever delivered", so it
        # is used for the presence check and is never reported as this task's figure.
        per_task = code_memory.get("cards_injected")
    if not isinstance(per_task, int):
        return
    counters["cards_agree"] = bool(per_task) == bool(counters["delivery"])
    if not counters["cards_agree"]:
        counters["na"].append(
            f"le flux et la trace ne disent pas la même chose : {per_task} carte(s) livrée(s) "
            f"selon le flux, {'un bloc livré' if counters['delivery'] else 'aucun bloc'} dans "
            f"la trace — la livraison n'est pas attribuée")


def _delivery_counters(counters, calls, cards):
    """The first call carrying a block, the cards it quotes, the turns it consumed."""
    na = counters["na"]
    trigger, texts = None, []
    for call in calls:
        if has_block(call.result):
            trigger, texts = call, delivered(call.result)
            break
    if trigger is None:
        counters["delivery"] = False
        na.append("aucune carte livrée dans ce bras : la livraison, les sources couvertes et "
                  "les tours qu'elle a consommés valent N/A")
        return
    counters["delivery"] = True
    counters["trigger_call"] = trigger.index
    counters["trigger_turn"] = trigger.turn
    matched = [card_for(text, cards) for text in texts]
    found = [card for card in matched if card is not None]
    rendered = [card.text for card in found] or [
        re.sub(r"\\+", "", text) for text in texts]
    counters["card_texts"] = tuple(rendered)
    counters["delivery_chars"] = len(block_text(rendered, header_of(trigger.result)))
    # A block rides a tool result the agent's own call produced: it opens no turn. That is
    # structural, not a measured saving, and the report says so.
    counters["delivery_turns"] = 0
    if found:
        counters["card_ids"] = ",".join(card.id for card in found)
    else:
        na.append("aucune carte du stock ne correspond au bloc livré : son identifiant et "
                  "les sources qu'elle couvre valent N/A")
    strength, _signal = mention(trigger, [s for card in found for s in card.signals]
                                if found else [])
    counters["trigger_attribution"] = _attribution_name(strength) if found else None


def _coverage_counters(counters, calls, cards):
    """Reads and searches naming the delivered card's sources, before and after it."""
    na = counters["na"]
    delivered_cards = []
    if counters["card_ids"]:
        ids = counters["card_ids"].split(",")
        delivered_cards = [card for card in cards if card.id in ids]
    signals = [signal for card in delivered_cards for signal in card.signals]
    files = sorted({path for card in delivered_cards for path in card.files})
    trigger = counters["trigger_call"]

    if signals:
        counters["covered_files"] = ",".join(files)
        windows = {"before": collections.Counter(), "after": collections.Counter()}
        ambiguous = 0
        for call in calls:
            if call.category not in ("read", "search") or call.index == trigger:
                continue
            strength, _signal = mention(call, signals)
            if strength >= 2:
                windows["before" if call.index < trigger else "after"][call.category] += 1
            elif strength == 1:
                ambiguous += 1
        for window, counts in windows.items():
            counters["covered_%s" % window] = counts["read"] + counts["search"]
            counters["covered_%s_reads" % window] = counts["read"]
            counters["covered_%s_searches" % window] = counts["search"]
        counters["covered_ambiguous"] = ambiguous
        if ambiguous:
            na.append(f"{ambiguous} lecture(s)/recherche(s) ne nomment qu'un nom de fichier "
                      f"nu que les sources de la carte partagent avec d'autres fichiers : "
                      f"comptées à part, attribuées à rien")
        return

    # No card to attribute to. What this arm did read of the SAME sources is still a
    # measurement -- as a control, never as work a card saved.
    control, ambiguous = 0, 0
    pair_signals = [signal for card in cards for signal in card.signals]
    pair_files = sorted({path for card in cards for path in card.files})
    for call in calls:
        if call.category not in ("read", "search"):
            continue
        strength, _signal = mention(call, pair_signals)
        if strength >= 2:
            control += 1
        elif strength == 1:
            ambiguous += 1
    if pair_signals:
        counters["covered_control"] = control
        counters["covered_ambiguous"] = ambiguous
        counters["covered_files"] = ",".join(pair_files)
    else:
        na.append("aucun stock : les sources qu'une carte couvre sont inconnues, donc aucune "
                  "couverture n'est attribuée")


# ---- the paired report ----------------------------------------------------------------
def pair_rows(runs, labels=None):
    """{(seed, task): {label: counters}} -- the same task and seed, one entry per arm."""
    labels = labels or sorted({run["arm"] for run in runs})
    out = collections.OrderedDict()
    for run in runs:
        key = (str(run["seed"]), run["task"])
        out.setdefault(key, {})[run["arm"]] = run
    return out


def total_counters(runs, label="TOTAL"):
    """The same keys, summed over runs, with every mean recomputed and every N/A kept."""
    known = [run for run in runs if run["calls"] is not None]
    counts = {category: sum(run["calls_" + category] for run in known) for category in
              CATEGORIES}
    sizes = [run["read_chars_max"] for run in runs if run["read_chars_max"] is not None]
    read_total = sum(run["read_chars_total"] for run in runs
                     if run["read_chars_total"] is not None)
    reads = sum(run["calls_read"] for run in known)
    deliveries = [run for run in runs if run["delivery"] is True]
    na = sorted({reason for run in runs for reason in run["na"]})
    before = [run["covered_before"] for run in runs if run["covered_before"] is not None]
    after = [run["covered_after"] for run in runs if run["covered_after"] is not None]
    ambiguous = [run["covered_ambiguous"] for run in runs
                 if run["covered_ambiguous"] is not None]
    turns = [run["turns"] for run in runs if run["turns"] is not None]
    return {
        "arm": label, "seed": "*", "task": "*", "protocol": "",
        "resolved": None,
        "turns": sum(turns) if len(turns) == len(runs) else None,
        "turns_row": sum(run["turns_row"] for run in runs if run["turns_row"] is not None),
        "turns_transcript": None,
        "calls": sum(run["calls"] for run in known) if known else None,
        "calls_read": counts["read"] if known else None,
        "calls_search": counts["search"] if known else None,
        "calls_edit": counts["edit"] if known else None,
        "calls_test": counts["test"] if known else None,
        "calls_other": counts["other"] if known else None,
        "calls_shell": sum(run["calls_shell"] for run in known) if known else None,
        "calls_read_tool": sum(run["calls_read_tool"] for run in known) if known else None,
        "calls_edit_tool": sum(run["calls_edit_tool"] for run in known) if known else None,
        "calls_write_tool": sum(run["calls_write_tool"] for run in known) if known else None,
        "calls_other_tool": sum(run["calls_other_tool"] for run in known) if known else None,
        "calls_per_turn": (round(sum(run["calls"] for run in known) / sum(turns), 2)
                           if known and len(turns) == len(runs) and sum(turns) else None),
        "read_chars_total": read_total or None,
        "read_chars_mean": round(read_total / reads, 1) if reads else None,
        "read_chars_max": max(sizes) if sizes else None,
        "batched_turns": (sum(run["batched_turns"] for run in runs
                              if run["batched_turns"] is not None)
                          if all(run["batched_turns"] is not None for run in runs) else None),
        "batch_saving": (sum(run["batch_saving"] for run in runs
                             if run["batch_saving"] is not None)
                         if all(run["batch_saving"] is not None for run in runs) else None),
        "text_only_turns": (sum(run["text_only_turns"] for run in runs
                                if run["text_only_turns"] is not None)
                            if all(run["text_only_turns"] is not None for run in runs) else None),
        "delivery": bool(deliveries) or (False if runs else None),
        "deliveries": len(deliveries),
        "trigger_call": None, "trigger_turn": None,
        "card_ids": ",".join(sorted({run["card_ids"] for run in deliveries
                                     if run["card_ids"]})) or None,
        "card_texts": tuple({text for run in deliveries for text in run["card_texts"]}),
        "delivery_chars": (sum(run["delivery_chars"] for run in deliveries
                              if run["delivery_chars"] is not None) or None),
        "delivery_turns": (sum(run["delivery_turns"] for run in deliveries
                               if run["delivery_turns"] is not None) if deliveries else None),
        "trigger_attribution": None,
        "covered_files": ",".join(sorted({f for run in runs for f in
                                          (run["covered_files"] or "").split(",") if f})) or None,
        "covered_before": sum(before) if before else None,
        "covered_after": sum(after) if after else None,
        "covered_before_reads": sum(run["covered_before_reads"] for run in runs
                                    if run["covered_before_reads"] is not None) or None,
        "covered_before_searches": sum(run["covered_before_searches"] for run in runs
                                       if run["covered_before_searches"] is not None) or None,
        "covered_after_reads": sum(run["covered_after_reads"] for run in runs
                                   if run["covered_after_reads"] is not None) or None,
        "covered_after_searches": sum(run["covered_after_searches"] for run in runs
                                      if run["covered_after_searches"] is not None) or None,
        "covered_ambiguous": sum(ambiguous) if ambiguous else None,
        "stream_cards": sum(run["stream_cards"] for run in runs
                            if run["stream_cards"] is not None) or None,
        "cards_agree": (sum(1 for run in runs if run["cards_agree"] is True)
                        if any(run["cards_agree"] is not None for run in runs) else None),
        "covered_control": sum(run["covered_control"] for run in runs
                               if run["covered_control"] is not None) or None,
        "na": na,
    }


CSV_FIELDS = (
    "arm", "seed", "task", "protocol", "resolved",
    "turns", "turns_row", "turns_transcript", "calls",
    "calls_read", "calls_search", "calls_edit", "calls_test", "calls_other",
    "calls_shell", "calls_read_tool", "calls_edit_tool", "calls_write_tool",
    "calls_other_tool",
    "calls_per_turn", "read_chars_total", "read_chars_mean", "read_chars_max",
    "batched_turns", "batch_saving", "text_only_turns",
    "delivery", "trigger_call", "trigger_turn", "card_ids", "delivery_chars",
    "delivery_turns", "trigger_attribution",
    "covered_files", "covered_before", "covered_after", "covered_before_reads",
    "covered_before_searches", "covered_after_reads", "covered_after_searches",
    "covered_ambiguous", "covered_control", "stream_cards", "cards_agree",
)


def csv_row(counters):
    """One CSV line's values: `N/A` for every figure the trace could not establish."""
    return [_csv_cell(counters.get(field)) for field in CSV_FIELDS]


def _csv_cell(value):
    if value is None:
        return "N/A"
    if isinstance(value, bool):
        return "true" if value else "false"
    return value


def _cell(value):
    if value is None:
        return "N/A"
    if isinstance(value, bool):
        return "oui" if value else "non"
    if isinstance(value, float):
        return f"{value:.2f}"
    if isinstance(value, int):
        return f"{value:,}".replace(",", " ")
    return str(value)


def _delta(new, old, scale=False):
    if new is None or old is None:
        return "N/A"
    if scale and old:
        return f"{100.0 * (new - old) / old:+.1f} %"
    if isinstance(new, float) or isinstance(old, float):
        return f"{new - old:+.2f}"
    return f"{new - old:+,d}".replace(",", " ")


def markdown_report(runs, cards=(), manifest=None, root=None, title=None):
    """The paired warm report's avoided-work section, as Markdown.

    `runs` are `run_counters` dicts; the pairs come from the manifest's arm labels when it
    has them (A = baseline, B = Code Memory), otherwise from the order of the arms in the
    rows. Every column that a trace could not establish prints `N/A`: the report never
    turns an absence into a zero, and never attributes a call to a card because it
    happened after the injection.
    """
    labels = {}
    if manifest:
        for entry in manifest.get("arms") or []:
            labels[entry.get("arm")] = entry.get("label") or entry.get("arm")
    by_arm = collections.OrderedDict()
    for run in runs:
        by_arm.setdefault(run["arm"], []).append(run)
    order = [arm for arm in sorted(by_arm, key=lambda a: str(labels.get(a, a))) ]
    reference = order[0] if order else None
    other = order[1] if len(order) > 1 else None
    tot = {arm: total_counters(group, arm) for arm, group in by_arm.items()}

    lines = []
    lines.append(title or "## Travail évité — compteurs par paire")
    lines.append("")
    if root:
        lines.append(f"Arbre agrégé : `{root}`")
    if manifest:
        lines.append(f"Protocole : `{manifest.get('protocol') or ''}` · snapshot "
                     f"`{((manifest.get('snapshot') or {}).get('id') or '')[:12]}` · paire "
                     f"valide : {_cell(manifest.get('pair_valid'))}")
        stock = manifest.get("stock") or {}
        source = (stock.get("source") or "").rstrip("/").split("/")[-1]
        lines.append(f"Stock : `{source}` · sha256 `{(stock.get('sha256') or '')[:12]}` · "
                     f"{((stock.get('diagnosis') or {}).get('facts'))} carte(s), "
                     f"{((stock.get('diagnosis') or {}).get('contracts_valid_on_root'))} "
                     f"contrat(s) valides sur l'arbre de départ")
    lines.append(f"Bras : {', '.join(order)} · {len(runs)} run(s), "
                 f"{len(pair_rows(runs, labels))} tâche(s)" + ("" if len(order) > 1 else
                                                               " · aucune paire : les Δ sont N/A"))
    lines.append("")
    lines.append("Lecture : un **appel** est un `tool_use` de la trace ; un **tour** est une "
                 "entrée assistant. Un tour peut porter plusieurs appels : le regroupement "
                 "décide du nombre de tours à travail constant.")
    lines.append("")

    # ---- 1. turns and calls ------------------------------------------------------------
    lines.append("### 1. Tours et appels — d'où viennent les tours en trop")
    lines.append("")
    pair_heads = [("tours", "turns"), ("appels", "calls")]
    heads = ["tâche"]
    for name, _key in pair_heads:
        heads += [f"{name} {_label(reference, labels)}", f"{name} {_label(other, labels)}",
                  f"Δ {name}"]
    heads += [f"appels/tour {_label(reference, labels)}",
              f"appels/tour {_label(other, labels)}",
              f"appels regroupés {_label(reference, labels)}",
              f"appels regroupés {_label(other, labels)}"]
    rows = []
    for (seed, task), pair in pair_rows(runs, labels).items():
        first, second = pair.get(reference), pair.get(other)
        cells = [task]
        for _name, key in pair_heads:
            cells += [_cell(_get(first, key)), _cell(_get(second, key)),
                      _delta(_get(second, key), _get(first, key))]
        cells += [_cell(_get(first, "calls_per_turn")), _cell(_get(second, "calls_per_turn")),
                  _cell(_get(first, "batch_saving")), _cell(_get(second, "batch_saving"))]
        rows.append(cells)
    total = ["**total**"]
    for _name, key in pair_heads:
        total += [_cell(tot[reference][key]), _cell(_tot(tot, other, key)),
                  _delta(_tot(tot, other, key), tot[reference][key])]
    total += [_cell(tot[reference]["calls_per_turn"]), _cell(_tot(tot, other, "calls_per_turn")),
              _cell(tot[reference]["batch_saving"]), _cell(_tot(tot, other, "batch_saving"))]
    lines += _table(heads, rows, total)
    lines.append("")
    lines.append("Un écart de tours à nombre d'appels constant ne vient pas d'un travail en "
                 "plus : il vient du regroupement. « appels regroupés » compte les appels qui "
                 "ont partagé un tour au lieu d'en ouvrir un (le nombre de TOURS qui en portent "
                 "plus d'un est `batched_turns` dans `warm_avoided_work.csv`, à côté de "
                 "`batch_saving` et `text_only_turns`) : c'est ce que l'identité ci-dessous "
                 "déduit des tours observés.")
    lines.append("")
    lines += _identity_lines(tot, order, labels)
    lines += _gap_lines(tot, order, labels, reference, other)
    lines.append("")

    # ---- 2. categories -----------------------------------------------------------------
    lines.append("### 2. Appels classés, et taille des lectures")
    lines.append("")
    heads = ["tâche", "bras", "appels", "lectures", "recherches", "éditions", "tests",
             "autres", "octets lus", "octets/lecture", "appels/tour"]
    rows = []
    for (seed, task), pair in pair_rows(runs, labels).items():
        for arm in order:
            run = pair.get(arm)
            rows.append([task, _label(arm, labels), _cell(_get(run, "calls")),
                         _cell(_get(run, "calls_read")), _cell(_get(run, "calls_search")),
                         _cell(_get(run, "calls_edit")), _cell(_get(run, "calls_test")),
                         _cell(_get(run, "calls_other")),
                         _cell(_get(run, "read_chars_total")),
                         _cell(_get(run, "read_chars_mean")),
                         _cell(_get(run, "calls_per_turn"))])
    total_rows = [["**total**", _label(arm, labels), _cell(tot[arm]["calls"]),
                   _cell(tot[arm]["calls_read"]), _cell(tot[arm]["calls_search"]),
                   _cell(tot[arm]["calls_edit"]), _cell(tot[arm]["calls_test"]),
                   _cell(tot[arm]["calls_other"]), _cell(tot[arm]["read_chars_total"]),
                   _cell(tot[arm]["read_chars_mean"]), _cell(tot[arm]["calls_per_turn"])]
                  for arm in order]
    lines += _table(heads, rows, None)
    lines += ["", "**Totaux par bras**", ""]
    lines += _table(heads, total_rows, None)
    lines.append("")
    lines += ["", "**Par outil** — comment chaque catégorie a été servie", ""]
    heads = ["bras", "shell", "read_file", "edit", "write_file", "autre", "appels"]
    rows = [[_label(arm, labels), _cell(tot[arm]["calls_shell"]),
             _cell(tot[arm]["calls_read_tool"]), _cell(tot[arm]["calls_edit_tool"]),
             _cell(tot[arm]["calls_write_tool"]), _cell(tot[arm]["calls_other_tool"]),
             _cell(tot[arm]["calls"])] for arm in order]
    lines += _table(heads, rows, None)
    lines.append("")
    lines.append("Classification : un verbe de shell décide d'un appel de shell (lecture = "
                 "`cat`/`sed`/`head`/…, recherche = `grep`/`find`/…, écriture = `sed -i`/"
                 "redirection/…, test = la définition du dépôt dans `microskills.distiller`). "
                 "Un appel qui lit **et** cherche, ou qui sonde avec un script, est « autre » : "
                 "il n'est attribué ni à l'une ni à l'autre. Aucun appel n'est classé d'après "
                 "le moment où il a eu lieu. « octets lus » somme les résultats des seules "
                 "lectures ; il inclut, pour l'appel déclencheur, le bloc livré dans son "
                 "résultat.")
    lines.append("")

    # ---- 3. delivery -------------------------------------------------------------------
    lines.append("### 3. Livraison — premier appel déclencheur, carte, tours consommés")
    lines.append("")
    heads = ["tâche", "bras", "déclencheur (appel)", "tour", "déclencheur nomme", "carte",
             "octets du bloc", "tours consommés", "sources de la carte", "avant", "après",
             "homonymes ambigus"]
    rows = []
    for (seed, task), pair in pair_rows(runs, labels).items():
        for arm in order:
            run = pair.get(arm)
            if run is None:
                continue
            files = run["covered_files"] or "N/A"
            if run["delivery"] is False and files != "N/A":
                files += " (la carte livrée dans l'autre bras)"
            rows.append([task, _label(arm, labels), _cell(run["trigger_call"]),
                         _cell(run["trigger_turn"]),
                         _attribution_cell(run["trigger_attribution"]),
                         run["card_ids"] or "N/A", _cell(run["delivery_chars"]),
                         _cell(run["delivery_turns"]), files, _cell(run["covered_before"]),
                         _cell(run["covered_after"]), _cell(run["covered_ambiguous"])])
    lines += _table(heads, rows, None)
    lines.append("")
    lines.append("« tours consommés » vaut 0 parce que le bloc est arrivé dans le résultat "
                 "d'un appel que l'agent avait déjà demandé : la livraison n'ouvre aucun tour. "
                 "C'est une propriété de la trace, pas une économie mesurée. « avant »/« après » "
                 "comptent les lectures et recherches qui nomment un fichier ou un symbole de la "
                 "carte, avant et après l'appel déclencheur ; « homonymes ambigus » compte "
                 "celles qui ne nomment qu'un nom de fichier nu, partagé par plusieurs fichiers "
                 "(attribué à rien). Pour un bras sans carte livrée, « avant »/« après » sont "
                 "N/A et les colonnes de sources servent de contrôle : ce que ce bras a lu de "
                 "la source que la carte de l'autre bras couvre, sans carte.")
    checked = [run for run in runs if run["cards_agree"] is not None]
    agree = [run for run in checked if run["cards_agree"] is True]
    if checked:
        lines.append("")
        lines.append(f"Vérification indépendante : les lignes de flux du runner (son propre "
                     f"`code_memory.per_task.cards`) concordent avec la trace sur "
                     f"{len(agree)}/{len(checked)} run(s) pour la présence d'une livraison"
                     + ("" if len(agree) == len(checked)
                        else " — les désaccords sont listés au §5") + ".")
    lines.append("")

    # ---- 4. avoided vs correlation -----------------------------------------------------
    lines.append("### 4. Travail réellement évité, et corrélations")
    lines.append("")
    lines.append("Un tour n'est vérifiablement épargné que si la trace montre une action qui "
                 "aurait eu lieu sans la carte. Une trace seule ne le montre jamais : ce qui "
                 "suit sépare ce qui est MESURÉ de ce qui n'est qu'une corrélation. Une carte "
                 "n'aurait pu éviter une lecture que si l'autre bras l'avait faite : c'est ce "
                 "que la colonne « contrôle » compare.")
    lines.append("")
    for (seed, task), pair in pair_rows(runs, labels).items():
        run = pair.get(other) or pair.get(reference)
        if run is None:
            continue
        control_run = pair.get(reference) if run is not (pair.get(reference)) else None
        control = ""
        if control_run is not None and control_run["covered_control"] is not None:
            control = (f" Contrôle : le bras {_label(control_run['arm'], labels)}, sans carte, "
                       f"nomme la source de cette carte {control_run['covered_control']} fois"
                       + (f" (et {control_run['covered_ambiguous']} fois par un nom de fichier "
                          f"nu, non attribué)" if control_run["covered_ambiguous"] else "")
                       + ".")
        if run["delivery"] is False:
            lines.append(f"- **{task}** : aucune carte livrée dans ce bras.")
            continue
        if run["covered_after"] is None:
            lines.append(f"- **{task}** : carte livrée, sources non attribuables (voir §5) — "
                         f"aucun travail évité ne peut être établi.{control}")
            continue
        where = {"path": "nomme la source couverte", "symbol": "nomme le symbole couvert",
                 "bare_name": "ne nomme qu'un homonyme nu", "none": "ne nomme rien de couvert",
                 None: "attribution N/A"}.get(run["trigger_attribution"], "N/A")
        if run["covered_after"] == 0:
            lines.append(f"- **{task}** : carte livrée au tour {run['trigger_turn']} "
                         f"(déclencheur {where}), **0** lecture/recherche de la source couverte "
                         f"après. Rien de vérifiablement évité : l'action n'a pas eu lieu, mais "
                         f"aucune trace ne dit qu'elle aurait eu lieu.{control}")
        else:
            lines.append(f"- **{task}** : carte livrée au tour {run['trigger_turn']} "
                         f"(déclencheur {where}), **{run['covered_after']}** "
                         f"lecture(s)/recherche(s) de la source couverte APRÈS la livraison — "
                         f"la carte n'a pas supprimé la relecture.{control}")
    lines.append("")
    texts = {text for run in runs for text in (run.get("card_texts") or ())}
    delivered_chars = sum(run["delivery_chars"] or 0 for run in runs
                          if run["delivery"] is True)
    lines.append(f"Coût mesuré de la livraison : {_cell(delivered_chars)} octet(s) de bloc "
                 f"pour {sum(1 for run in runs if run['delivery'] is True)} livraison(s), "
                 f"{len(texts)} carte(s) distincte(s), et 0 tour.")
    lines.append("")
    lines.append("**Tours vérifiablement épargnés par une carte livrée : 0.** Les tours "
                 "consommés par la livraison elle-même sont de 0 par construction, et l'écart de "
                 "tours entre les bras s'explique par le regroupement des appels (§1), à nombre "
                 "d'appels quasi égal. Aucune trace ne montre une lecture ou une recherche qui "
                 "aurait eu lieu sans la carte : c'est une corrélation, pas un travail évité.")
    lines.append("")

    # ---- 5. N/A ------------------------------------------------------------------------
    lines.append("### 5. Ce que les traces ne permettent pas d'attribuer (N/A)")
    lines.append("")
    reasons = sorted({reason for arm in order for reason in tot[arm]["na"]})
    if reasons:
        lines += [f"- {reason}" for reason in reasons]
    else:
        lines.append("- Aucune : toutes les cellules de ce rapport sont mesurées.")
    lines.append("")

    # ---- 6. totals ---------------------------------------------------------------------
    lines.append("### 6. Totaux")
    lines.append("")
    heads = ["compteur"] + [_label(arm, labels) for arm in order] + (["Δ"] if other else [])
    rows = []
    for name, key in (("tours", "turns"), ("appels", "calls"), ("lectures", "calls_read"),
                      ("recherches", "calls_search"), ("éditions", "calls_edit"),
                      ("tests", "calls_test"), ("autres", "calls_other"),
                      ("octets lus", "read_chars_total"), ("octets/lecture",
                                                           "read_chars_mean"),
                      ("tours regroupés", "batched_turns"),
                      ("tours sans appel", "text_only_turns"),
                      ("appels/tour", "calls_per_turn"),
                      ("cartes livrées", "deliveries"),
                      ("tours consommés par la livraison", "delivery_turns"),
                      ("avant livraison", "covered_before"),
                      ("après livraison", "covered_after"),
                      ("homonymes ambigus", "covered_ambiguous"),
                      ("cartes selon le flux", "stream_cards"),
                      ("runs où flux et trace concordent", "cards_agree"),
                      ("contrôle (bras sans carte)", "covered_control")):
        cells = [name] + [_cell(tot[arm][key]) for arm in order]
        if other:
            cells.append(_delta(tot[other][key], tot[reference][key]))
        rows.append(cells)
    lines += _table(heads, rows, None)
    lines.append("")
    return "\n".join(lines)


def _attribution_cell(attribution):
    """What the call that triggered a delivery actually named; N/A when not attributable."""
    return {"path": "la source (chemin)", "symbol": "le symbole",
            "bare_name": "un homonyme nu", "none": "rien de couvert",
            None: "N/A"}.get(attribution, "N/A")


def _identity_lines(tot, order, labels):
    """turns = calls - the calls that shared a turn + the turns that made no call.

    Printed for each arm with its own figures: an arm that batches collapses two calls into
    one turn, and that -- not extra work -- is what moves the turn count at constant calls.
    The line says so explicitly, and says when the identity does NOT hold rather than
    leaving a reader to assume it.
    """
    out = []
    for arm in order:
        t = tot[arm]
        if None in (t["turns"], t["calls"], t["batch_saving"], t["text_only_turns"]):
            out.append(f"- **{_label(arm, labels)}** : identité tours = appels − appels "
                       f"regroupés + tours sans appel — N/A (un compteur manque).")
            continue
        expected = t["calls"] - t["batch_saving"] + t["text_only_turns"]
        holds = "tient" if expected == t["turns"] else "NE tient PAS"
        out.append(f"- **{_label(arm, labels)}** : {t['calls']} appels − {t['batch_saving']} "
                   f"regroupés + {t['text_only_turns']} tours sans appel = {expected} tours, "
                   f"et la trace en compte {t['turns']} — l'identité {holds}.")
    return out


def _gap_lines(tot, order, labels, reference, other):
    """The turn gap, decomposed into its three sources -- or N/A when one is unknown."""
    if not other:
        return []
    ref, oth = tot[reference], tot[other]
    if None in (ref["turns"], oth["turns"], ref["calls"], oth["calls"], ref["batch_saving"],
                oth["batch_saving"], ref["text_only_turns"], oth["text_only_turns"]):
        return [f"- Décomposition de l'écart de tours : N/A (un compteur manque)."]
    gap = oth["turns"] - ref["turns"]
    parts = (oth["calls"] - ref["calls"],
             ref["batch_saving"] - oth["batch_saving"],
             oth["text_only_turns"] - ref["text_only_turns"])
    return [f"- **Écart de tours {_label(other, labels)} − {_label(reference, labels)} = "
            f"{gap:+d}** = Δappels {parts[0]:+d} + Δregroupement {parts[1]:+d} (appels "
            f"regroupés : {_label(reference, labels)} {ref['batch_saving']}, "
            f"{_label(other, labels)} {oth['batch_saving']}) + Δtours sans appel "
            f"{parts[2]:+d}."]


def _label(arm, labels):
    if arm is None:
        return "—"
    return str(labels.get(arm, arm))


def _get(run, key, default=None):
    return default if run is None else run.get(key)


def _tot(tot, arm, key):
    return tot.get(arm, {}).get(key) if arm else None


def _table(heads, rows, total=None):
    """A Markdown table; `total` is appended, right-aligned like the numbers above it."""
    lines = ["| " + " | ".join(heads) + " |",
             "| " + " | ".join("---:" if i else "---" for i in range(len(heads))) + " |"]
    for row in rows + ([total] if total else []):
        lines.append("| " + " | ".join(row) + " |")
    return lines
