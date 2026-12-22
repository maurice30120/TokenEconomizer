"""Code Memory's fold step and the proposer it shares with the native Facts.

The plugin's fold (`tokeneconomizer.plugin.fold`) owns the execution order, the locks and the
ledger; this module owns the Code Memory work that order calls: loading the workspace's stage,
folding the finished session and its read captures into it and saving its state. When the
native micro-skills proposer ticks on the same session, both kinds are proposed in ONE model
call (`SharedProposer`), with an independent cap of four candidates per kind and the whole
response parsed and classified before either cap, so one kind's candidates never truncate the
other's. Nothing here knows the plugin runtime: the fold context and the paid side call's
runner are handed in by the plugin's call site.
"""
from ..microskills.distiller import MAX_CANDS, parse_payload
from ..pricing import runner_effective_or_approx
from .stage import CodeMemory

# The hosts whose tool-call seam reads a session well enough to fold Code Memory from it; the
# same set the plugin's injection path supports. Vibe's session is its unified projection:
# the reads it attests are the read tool's own structured results (see observation._vibe_reads).
CODE_MEMORY_HOSTS = ("claude", "pi", "copilot", "vibe")


def fold_code_memory(ctx, adapter, transcript, session_id, runner_for=None, imported=False,
                   trace_path=None, shared=None, scope=None):
    """Fold one finished session into Code Memory, and return its row of the fold record: the
    proposer's tokens this session spent. None when Code Memory is off, the host cannot be read,
    or there is no transcript -- the fold then leaves the record exactly as an install without
    Code Memory writes it. `runner_for` (the plugin's paid side call, never imported here) is
    called only when this fold's proposer runs alone: with `shared`, the shared call pays for
    both. An imported session (read from the agent's history) never calls a model. `scope` names
    the roots this session's reads may come from, as the plugin attests them
    (`plugin.fold.read_scope`); the default is the checkout the fold runs in alone."""
    if not ctx.config.code_memory or not transcript or ctx.host.name not in CODE_MEMORY_HOSTS:
        return None
    from ..microskills import distiller
    from . import capture
    distiller.PROPOSE_EVERY = ctx.config.microskills_propose_every
    runner = None
    if not imported and shared is None and runner_for is not None:
        runner = runner_for(ctx)
    stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir, runner=runner,
                           vocab=adapter.env_vocabulary())
    stage.workspace = ctx.repo.root
    stage.host = ctx.host.name
    # The novelty presentation policy (spec #274): the flag the configuration carries, default
    # "on" for the trials. Set before the first tick so the history key names this host.
    stage.novelty = "on" if getattr(ctx.config, "code_memory_novelty", "on") == "on" else "off"
    stage.history.key = stage._novelty_key()
    before = stage.opt_tokens
    captures = capture.session_dir(ctx.store, session_id)
    # What the additive lane recovered from the code this session's tools presented, and what it
    # refused by name. The lane always runs (`digest.session_unit`), so a host whose results its
    # own reader answered, and a session recorded before the capture existed, both reach it and
    # report the named refusal: the key appears whenever the lane attempted anything at all.
    recovered = {}
    stage.update(trace_path or transcript, iid=session_id, observed_transcript=transcript,
                 captures=captures, scope=scope, recovery=recovered)
    stage.save(ctx.mech_dir)
    # Kept on failure: a retried fold still needs them, and only a read-time capture is evidence.
    capture.discard(captures)
    if shared is not None:
        shared.stage, shared.root = stage, ctx.mech_dir
    row = {"optimizer_tokens": stage.opt_tokens - before}
    # A proposal this fold made alone records its refusals where its own outcome is recorded;
    # with `shared`, the shared row carries both kinds' counts instead.
    if stage.rejected is not None:
        row["rejected"] = dict(stage.rejected)
    # Additive, and only when the lane attempted something: an install without it, and a session
    # whose results the host's own reader answered, write exactly the row they wrote before.
    if recovered:
        row["recovered"] = recovered
    return row


def shared_for(ctx, imported=False):
    """The proposer both mechanisms share on this fold, or None: Code Memory off, a session read
    from history (no model call), a host Code Memory cannot fold, or the native micro-skills
    proposer not running."""
    if (not ctx.config.code_memory or imported
            or ctx.host.name not in CODE_MEMORY_HOSTS
            or "distiller" not in ctx.config.microskills):
        return None
    return SharedProposer()


def _context(distiller):
    """A distiller's proposer context: the one place the shared proposer reaches the
    protected template method both kinds override."""
    return distiller._proposal_prompt()


def _admit(distiller, extractors, batch):
    """Admit a kind's candidates through its own protected admission step."""
    return distiller._apply_proposals(extractors, batch)


def _kind_row(eligible, batch, admitted):
    """One kind's share of the ledger: the candidates it submitted to admission, how many of
    them were admitted, and the eligible ones its own cap refused. A refusal inside the batch
    uses its place, so the batch never grows past the cap."""
    return {"proposed": len(batch), "admitted": admitted,
            "dropped_by_cap": len(eligible) - len(batch)}


def _code_memory_row(eligible, batch, admitted, rejected):
    """Code Memory's row: the kind row, plus how many candidates admission refused and why. The
    native row keeps its own shape, and a line written before these counts stays readable."""
    return dict(_kind_row(eligible, batch, admitted), rejected=dict(rejected or {}))


class SharedProposer:
    """Propose native Facts and Code Memory on the same tick with independent caps."""
    stage = None
    root = None
    counts = None

    def propose(self, native):
        stage = self.stage
        if stage is None:
            return False
        try:
            if not stage.has_proposal_sources():
                if getattr(stage, "_novelty_on", lambda: False)():
                    # A novelty decline still counts as this CM tick; otherwise a later solo
                    # switch could fire immediately and break the established cadence.
                    stage.last_propose = stage.now
                    stage.save(self.root)
                return False
            code_memory_prompt = _context(stage)
        except Exception:
            return False  # Code Memory context is optional; keep the native tick.
        # The instructions both kinds share -- the one JSON object the call returns, and the
        # two independent caps -- are stated once, before the contexts; each context carries
        # only its own kind's cap and rules.
        prompt = ("One proposer call produces two distinct kinds of candidates. "
                  "Native Fact rules apply only to candidates WITHOUT sources; "
                  "Code Memory rules apply only to candidates WITH sources. "
                  "Native command detectors, two citations and revision restrictions "
                  "are not Code Memory requirements. Each context's schema and evidence "
                  "rules apply only to its own kind.\n\n"
                  "Return one JSON object {extractors, facts}; preserve any native "
                  "extractors in extractors, even though Code Memory alone needs none. "
                  f"Return one facts list with up to {MAX_CANDS} native Facts and include "
                  f"up to {MAX_CANDS} Code Memory candidates in that same list; include "
                  "sources only on Code Memory.\n\n"
                  f"Native Fact context -- at most {MAX_CANDS} native Facts this cycle:\n"
                  + _context(native)
                  + f"\n\nCode Memory context -- at most {MAX_CANDS} Code Memory candidates "
                  "this cycle:\n" + code_memory_prompt)
        try:
            raw, tokens = native.runner(prompt, native.model)
        except Exception as exc:
            native.last_propose = native.now
            tracks_usability = getattr(stage, "_proposer_response_usable", None) is not None
            if tracks_usability:
                stage.last_propose = stage.now
                stage.last_propose_failure = f"{type(exc).__name__}: {exc}"
            # A technical failure is not a presentation the proposer saw (spec #274): the Code
            # Memory side schedules a bounded retry instead of recording the view as seen.
            try:
                stage._propose_failed(exc)
            except Exception:
                pass
            if tracks_usability:
                try:
                    stage.save(self.root)
                except Exception:
                    pass
            return True
        # A CLI that reports no usage is not free: the shared tick is the plugin's largest
        # prompt, so it is charged the same effective-or-approximate tokens the native
        # proposer charges, once, with the existing attribution.
        native.opt_tokens += runner_effective_or_approx(native.runner, prompt, raw or "", tokens)
        extractors, facts = parse_payload(raw)
        # The whole response is parsed and classified before either cap: one kind's candidates
        # never truncate the other's, and each kind fills only its own places.
        # The Code Memory stage also rejects the retired source/dependencies forms.
        kinds = ("source", "sources", "dependencies")
        native_eligible = [f for f in facts if not any(k in f for k in kinds)]
        code_memory_eligible = [f for f in facts if any(k in f for k in kinds)]
        # A forgotten id is refused at admission anyway: keep it from taking a native place.
        native_eligible = [f for f in native_eligible if f.get("id") not in native.forgotten]
        native_batch = native_eligible[:MAX_CANDS]
        code_memory_batch = code_memory_eligible[:MAX_CANDS]
        self.counts = {
            "native": _kind_row(native_eligible, native_batch,
                                _admit(native, extractors, native_batch)),
            "code_memory": _code_memory_row(code_memory_eligible, code_memory_batch, 0, {})}
        response_usable = getattr(stage, "_proposer_response_usable", None)
        if response_usable is not None and not response_usable(raw):
            exc = ValueError("unusable proposer response")
            stage.last_propose = stage.now
            stage.last_propose_failure = f"{type(exc).__name__}: {exc}"
            try:
                stage._propose_failed(exc)
            except Exception:
                pass
            try:
                stage.save(self.root)
            except Exception:
                self.counts["code_memory"]["error"] = "proposal not saved"
            else:
                self.counts["code_memory"]["error"] = "unusable-response"
            return True
        try:
            admitted = _admit(stage, extractors, code_memory_batch)
            # A usable response records what the filtered view presented (spec #274): the
            # history learns only what the proposer actually saw, and pending retries whose
            # information was presented close.
            try:
                stage._propose_succeeded()
            except Exception:
                pass
            stage.save(self.root)
            self.counts["code_memory"] = _code_memory_row(
                code_memory_eligible, code_memory_batch, admitted, stage.rejected)
        except Exception:
            # A failed Code Memory save must not discard the native response.
            self.counts["code_memory"]["error"] = "proposal not saved"
        return True
