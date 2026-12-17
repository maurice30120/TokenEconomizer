"""Code Memory's share of one live hook call.

The live controller (`plugin.controller.LiveController`) keeps the event connectors: the
hookqueue asks `LiveController.code_memory_on_tool()` whether a PostToolUse may carry
Code Memory, and its PostToolUse connector delegates here. Everything Code Memory does at a
hook -- loading its stage, detecting what the call names, selecting and injecting within
the session's Code Memory Allowance, tracking what a Pi compaction kept, recording the files
the session named -- lives in this module, so the native controller carries no Code Memory
logic and the host adapter no mention search.

This package never imports the plugin's runtime: the live controller hands in `NativeSeams`,
the session document, events log and error record both sides of that line already share.

The mentions of an event are detected once and reused for the queue decision, the
`files_named` record and the injection; the final selection -- the contract validation
included -- reads the last published stock WITHOUT taking the mechanisms lock a fold holds
(`#6`), and a stock that changed since the detection (a fold committed in between) is
re-detected before selecting. Those mentions' ambiguity vetoes are traced once, where the
event is settled (`on_tool`) and never where they are first detected: the queue decision
detects the same event on a second controller when the hook that queued it is not the hook
that applies it, and one occurrence is one line.
"""
from dataclasses import dataclass
from typing import Any, Callable

from . import mentions
from .stage import CodeMemory, code_memory_tokens

NAMED = 500                    # files a session remembers having named


def notice_text(files, tool, block=""):
    """The line an announcing host shows the person when a card is delivered: what the card is
    about, and the tool whose result named it. Two names at most, then a count -- a notice is
    one line in their UI, and the card itself is already in front of the model.

    `block` is that card, as it reached the model: the host that shows a delivery shows the block
    itself too, whole and in its own order, under the line (#236). Nothing here summarises it,
    shortens it or reorders it; a length a host's own UI cuts is that host's limit, and the
    plugin never truncates a card it delivered.
    """
    paths = list(dict.fromkeys(path for _signal, path, _strength, _kind in files))
    names = [path.replace("\\", "/").rsplit("/", 1)[-1] for path in paths[:2]]
    if not names:
        line = f"TokenEconomizer: injected Relevant Code Memory after {tool}"
    else:
        more = len(paths) - len(names)
        about = ", ".join(names) + (f" (+{more} more)" if more > 0 else "")
        line = f"TokenEconomizer: injected Relevant Code Memory for {about} after {tool}"
    return f"{line}\n\n{block}" if block else line


@dataclass(frozen=True)
class NativeSeams:
    """What Code Memory uses of the native hook call, and nothing more."""
    session: Callable[[], dict]
    save: Callable[[dict], None]
    log: Callable[..., None]
    record_error: Callable[[], None]
    replaying: Callable[[], bool]


class CodeMemoryController:
    """One hook call's Code Memory: what the event's tool call names, and what that gives the
    conversation within its allowance."""

    def __init__(self, ctx: Any, host: Any, cfg: Any, p: dict, native: NativeSeams):
        self.ctx = ctx
        self.host = host
        self.cfg = cfg
        self.p = p
        self.native = native
        # (signals, files): this event's detection, with the nameable signals it ran against.
        self._mentions = None
        # The vetoes this event's mentions made (#223), collected by the search and written once
        # the event is settled: a fold between the detection and the selection searches the same
        # call again, and a second search is not a second occurrence.
        self._vetoes = []

    # ---- the stage -----------------------------------------------------------------------
    def stage(self):
        """The repository's Code Memory stage, its stock filed under the repository's native
        identity -- what every checkout of it shares -- and its workspace pinned to the checkout
        the session runs in (its contracts are verified against these files)."""
        stage = CodeMemory.load(self.ctx.repo.key, self.ctx.mech_dir)
        stage.workspace = self.ctx.repo.root
        return stage

    def detect(self):
        """The files and symbols this event's tool call names, as `(signal, path, strength,
        kind)` mentions, strongest first, with the nameable signals the detection ran
        against: detected once per event, and reused by everything that asks -- the queue
        decision, the `files_named` record, the injection -- while the state holds."""
        if self._mentions is None:
            signals = self.stage().nameable()
            self._mentions = (signals, self._search(signals))
        return self._mentions

    def _search(self, signals):
        """The mentions of this event's call, from `named_files` over the signals it ran against.

        The latest search replaces this event's previous vetoes, one per
        occurrence, deduplicated by the seam that makes them; `trace_vetoes` writes them. Nothing
        is logged from here, because a search is not an occurrence: a fold between the detection
        and the selection searches the same call again, and so does the controller a queued event
        is replayed through, while the event itself is settled once.
        """
        self._vetoes = []
        return mentions.named_files(self.host, self.p, signals,
                                    cwd=self.host.cwd(self.p, self.ctx.env),
                                    root=self.ctx.repo.root, vetoes=self._vetoes)

    def trace_vetoes(self):
        """Write this event's ambiguity vetoes to the existing events log, one line per vetoed
        occurrence (#223): the qualified name, the candidate files the stock knows that declare
        it, and why nothing was delivered for it. The records are collected by the search,
        deduplicated there, and taken and cleared here before any is written, so a second search
        and a second controller cannot write the same occurrence twice -- and a write that fails
        owes no retry. A mention with one candidate is not news and a mention the call resolved is
        not a veto at all, so neither leaves a record to write. A trace that cannot be written
        costs no card, nothing depending on it but the reading, and is recorded as any step that
        fails open is.
        """
        vetoes, self._vetoes = self._vetoes, []
        for veto in vetoes:
            try:
                self.native.log("code_memory_veto", **veto)
            except Exception:
                self.native.record_error()

    def _selecting(self, stage):
        """The mentions to select on, against the stage as the mechanisms lock holds it: the
        event's detection, reused while the state it was detected on holds, and run again
        when a fold committed in between -- a call that named a file may now name entries
        that did not exist, or no longer do."""
        signals, files = self.detect()
        current = stage.nameable()
        if current != signals:
            files = self._search(current)
            self._mentions = (current, files)
        return files

    # ---- a fresh conversation -------------------------------------------------------------
    def reset(self, s):
        """A fresh conversation starts with Code Memory's whole allowance, and with nothing
        named yet: a conversation started, cleared or compacted anew no longer holds the
        context those counters described. Only Code Memory's own session keys are touched."""
        for key in ("code_memory_given", "code_memory_tokens", "code_memory_read_blocks",
                    "files_named"):
            s.pop(key, None)

    # ---- the PostToolUse connector ---------------------------------------------------------
    def reports_named(self):
        """Did the host report a tool call that names a Code Memory's file, whether or not it
        could inject? A state that cannot be read answers no and the hook moves on."""
        try:
            return bool(self.detect()[1])
        except Exception:
            self.native.record_error()
            return False

    def injects(self):
        """Whether a mention here may reach the model: Code Memory on, not shadow, on a host
        verified to put its context after the result without rewriting the cached prefix."""
        return bool(self.cfg.code_memory and not self.cfg.shadow and self.host.tool_context)

    def on_tool(self):
        """Remember the files the call named (`files_named`), and where the host allows it
        give the Code Memory those mentions make relevant -- a named file every entry covering
        it, including its symbols' entries; a named symbol only the entries covering that
        symbol -- logged with the matched signal, the tool that named it, `after_call` and
        whether one of the Code Memory's own files had been named earlier in the session. {}
        when none is given; a failure leaves the output as it would be without Code Memory.

        Where the person reads the host's notices -- Copilot CLI's progress lines, Vibe's
        `system_message` -- the same block is shown, whole and unaltered, so what they see is
        what the model was given; Vibe keeps its one line naming the files and the tool above it.

        This connector is where the event's mentions are settled, and the only place they are:
        the hook that holds the session's lock runs it, or the hook that later applies the event
        it queued, never both, so the ambiguity vetoes of that one event are traced here and
        nowhere else (`trace_vetoes`). An event no call to this connector settles -- a failed
        one, which the live controller stops before reaching it -- traces nothing, because there
        was no delivery for the veto to refuse. A subagent's call settles its own event (#228),
        and traces like any other.
        """
        try:
            files = self.detect()[1]
            if not files:
                return {}
            tool, _args, _text, _code = self.host.tool_call(self.p)
            s = self.native.session()
            read = self._named_files(s)
            paths = list(dict.fromkeys(path for _signal, path, _strength, _kind in files))
            named = [path for path in paths if path not in read]
            if named:
                s["files_named"] = (read + named)[-NAMED:]
            block = ""
            if self.injects() and not self.native.replaying():
                block = self.inject(
                    s, "tool", files,
                    extra=lambda stage, fact, _signal: {
                        "when": "after_call",
                        "read_before": any(f in read for f in stage.files(fact)),
                        "tool": tool,
                        **({"tool_use_id": self.p["tool_use_id"]}
                           if self.p.get("tool_use_id") else {})})
            self.native.save(s)
            if not block:
                return {}
            delivered = self.host.context("PostToolUse", block)
            if delivered and getattr(self.host, "code_memory_notice", False):
                return {**delivered, **self.host.notice(notice_text(files, tool, block))}
            if self.host.name != "copilot":
                return delivered
            # Copilot shows a notice only as a progress line ahead of the hook's output, and
            # `hook.main` writes those lines out and drops the key, so the display never reaches
            # the model. The line carries the block itself: no label, no summary, no truncation.
            # Pi's extension renders the same text with `display: true`. Copilot writes
            # context and progress to separate keys. The native `merge_outputs` appends any
            # loop guard notice from the same hook.
            return {**delivered, **self.host.notice(block)}
        except Exception:
            self.native.record_error()
            return {}
        finally:
            # Also on the early `{}` above: a call that names no file at all is the bare vetoed
            # mention this trace exists for, and it returns before anything else runs.
            self.trace_vetoes()

    def inject(self, s, trigger, files, extra=None):
        """Deliver eligible cards within the budget left in this conversation context."""
        given = list(s.get("code_memory_given") or [])
        # Old sessions recorded IDs but not the token cost. Keep their deduplication and
        # conservatively wait for a context reset before giving more cards.
        tokens_used = s.get("code_memory_tokens",
                            self.cfg.code_memory_max_tokens if given else 0)
        facts = self.cfg.code_memory_max_cards - len(given)
        tokens = self.cfg.code_memory_max_tokens - tokens_used
        if facts <= 0 or tokens <= 0:
            return ""
        # The selection reads the LAST PUBLISHED state and takes no lock (#6). A fold holds the
        # mechanisms lock for a whole session while it publishes; waiting on it delivered nothing
        # for that long -- the card a call named was lost, and arrived on the call after -- and
        # the wait could exhaust the hook's own budget. Publication is atomic (`write_json_atomic`
        # in `save`, `Store.write`), so a reader sees the state before or after a fold, never a
        # half-written file, and selecting mutates nothing: only this session's own record of
        # what it was given is written, once the block is chosen. The fold's own lock still keeps
        # two folds and their accounting serial, and no other lock moves.
        stage = self.stage()
        text, chosen = stage.selection(mentions=self._selecting(stage), max_facts=facts,
                                       max_tokens=tokens, given=given)
        for fact, signal in chosen:
            self.native.log("code_memory", code_memory_id=fact.id, signal=signal, trigger=trigger,
                            **(extra(stage, fact, signal) if extra else {}))
        if text:
            cost = code_memory_tokens(text)
            delivered = s.setdefault("code_memory_injected_cards",
                                     list(s.get("code_memory_injected_cards") or ()))
            for fact, _ in chosen:
                if fact.id not in delivered:
                    delivered.append(fact.id)
            s["code_memory_injected_tokens"] = s.get("code_memory_injected_tokens", 0) + cost
            s["code_memory_given"] = given
            s["code_memory_tokens"] = tokens_used + cost
            if trigger == "tool" and self.host.name == "pi" and self.p.get("tool_use_id"):
                blocks = dict(s.get("code_memory_read_blocks") or {})
                blocks[self.p["tool_use_id"]] = {
                    "cards": [fact.id for fact, _ in chosen], "tokens": cost,
                }
                s["code_memory_read_blocks"] = blocks
        return text

    def _named_files(self, s):
        """The files this session named."""
        named = s.get("files_named")
        return list(named) if isinstance(named, list) else []

    # ---- Pi compaction --------------------------------------------------------------------
    def compact_pi(self, retained):
        """Pi keeps the messages after the compaction boundary: the read blocks it no longer
        carries are dropped from the session's allowance, and the cards only they delivered
        are giveable again."""
        s = self.native.session()
        blocks = dict(s.get("code_memory_read_blocks") or {})
        dropped = [block for call_id, block in blocks.items() if call_id not in retained]
        if dropped:
            ids = {fid for block in dropped for fid in block["cards"]}
            s["code_memory_given"] = [fid for fid in s.get("code_memory_given") or ()
                                     if fid not in ids]
            s["code_memory_tokens"] = (s.get("code_memory_tokens", 0)
                                       - sum(block["tokens"] for block in dropped))
            s["code_memory_read_blocks"] = {call_id: block for call_id, block in blocks.items()
                                          if call_id in retained}
            self.native.save(s)
        return {}
