"""Knowledge's fold step and the proposer it shares with the native Facts.

The plugin's fold (`tokeneconomizer.plugin.fold`) owns the execution order, the locks and the
ledger; this module owns the Knowledge work that order calls: loading the workspace's stage,
folding the finished session and its read captures into it and saving its state. When the
native micro-skills proposer ticks on the same session, both kinds are proposed in ONE model
call (`SharedProposer`), with an independent cap of four candidates per kind and the whole
response parsed and classified before either cap, so one kind's candidates never truncate the
other's. Nothing here knows the plugin runtime: the fold context and the paid side call's
runner are handed in by the plugin's call site.
"""
from ..microskills.distiller import MAX_CANDS, parse_payload
from ..pricing import runner_effective_or_approx

# The hosts whose tool-call seam reads a session well enough to fold Knowledge from it; the
# same set the plugin's injection path supports. Vibe's session is its unified projection:
# the reads it attests are the read tool's own structured results (see observation._vibe_reads).
KNOWLEDGE_HOSTS = ("claude", "pi", "copilot", "vibe")


def fold_knowledge(ctx, adapter, transcript, session_id, runner_for=None, imported=False,
                   trace_path=None, shared=None, scope=None):
    """Fold one finished session into Knowledge, and return its row of the fold record: the
    proposer's tokens this session spent. None when Knowledge is off, the host cannot be read,
    or there is no transcript -- the fold then leaves the record exactly as an install without
    Knowledge writes it. `runner_for` (the plugin's paid side call, never imported here) is
    called only when this fold's proposer runs alone: with `shared`, the shared call pays for
    both. An imported session (read from the agent's history) never calls a model. `scope` names
    the roots this session's reads may come from, as the plugin attests them
    (`plugin.fold.read_scope`); the default is the checkout the fold runs in alone."""
    if not ctx.config.knowledge or not transcript or ctx.host.name not in KNOWLEDGE_HOSTS:
        return None
    from ..microskills import distiller
    from . import capture
    distiller.PROPOSE_EVERY = ctx.config.microskills_propose_every
    runner = None
    if not imported and shared is None and runner_for is not None:
        runner = runner_for(ctx)
    variant = _variant(ctx)
    stage = _load_stage(ctx, adapter, runner, variant)
    stage.workspace = ctx.repo.root
    stage.host = ctx.host.name
    before = stage.opt_tokens
    captures = capture.session_dir(ctx.store, session_id)
    # What the additive lane recovered from the code this session's tools presented, and what it
    # refused by name: a fold that attempted nothing leaves this empty and the row unchanged. The
    # lane is the C representation's collection step, and the stage's variant decides whether it
    # runs: it is the reference (A) unless this install named another (`knowledge_variant`,
    # `digest.VARIANTS`), so the key appears only when a setting or a test has named C.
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
    """The proposer both mechanisms share on this fold, or None: Knowledge off, a session read
    from history (no model call), a host Knowledge cannot fold, or the native micro-skills
    proposer not running."""
    if (not ctx.config.knowledge or imported
            or ctx.host.name not in KNOWLEDGE_HOSTS
            or "distiller" not in ctx.config.microskills):
        return None
    return SharedProposer()


def _variant(ctx):
    """The representation this fold proves under: the install's `knowledge_variant`, and A -- the
    reference -- when an install (or a state written before the setting existed) names none.

    Read from the settings, never from the stage: which representation a session is folded in is
    a property of the run, and a caller that flipped the class attribute is what let C fold
    unasked. A name outside `digest.VARIANTS` cannot arrive through the settings (they validate
    it), so this is a plain read of one setting.
    """
    from .digest import DEFAULT_VARIANT
    return str(getattr(ctx.config, "knowledge_variant", "") or DEFAULT_VARIANT)


def _load_stage(ctx, adapter, runner, variant):
    """Load the Knowledge stage UNDER `variant`, and pin it on the stage that comes back.

    A stage restores its digest while it is built (`_restore_extra`), and the digest takes the
    representation of the stage that reads it, so the class attribute is set for the build and
    put back after it: the product is A everywhere else, and a fold may not leave C behind for
    the next mechanism that loads a stage in this process. The instance keeps the variant, so
    the fold's own `absorb` re-pins the digest before it reads a session (#187): the setting
    survives the restore it could not have been part of.
    """
    from .stage import Knowledge
    previous = Knowledge.variant
    Knowledge.variant = variant
    try:
        stage = Knowledge.load(ctx.repo.key, ctx.mech_dir, runner=runner,
                               vocab=adapter.env_vocabulary())
    finally:
        Knowledge.variant = previous
    stage.variant = variant
    return stage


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


def _knowledge_row(eligible, batch, admitted, rejected):
    """Knowledge's row: the kind row, plus how many candidates admission refused and why. The
    native row keeps its own shape, and a line written before these counts stays readable."""
    return dict(_kind_row(eligible, batch, admitted), rejected=dict(rejected or {}))


class SharedProposer:
    """Propose native Facts and Knowledge on the same tick with independent caps."""
    stage = None
    root = None
    counts = None

    def propose(self, native):
        stage = self.stage
        try:
            if stage is None or not stage.has_proposal_sources():
                return False
            knowledge_prompt = _context(stage)
        except Exception:
            return False  # Knowledge context is optional; keep the native tick.
        # The instructions both kinds share -- the one JSON object the call returns, and the
        # two independent caps -- are stated once, before the contexts; each context carries
        # only its own kind's cap and rules.
        prompt = ("One proposer call produces two distinct kinds of candidates. "
                  "Native Fact rules apply only to candidates WITHOUT sources; "
                  "Knowledge rules apply only to candidates WITH sources. "
                  "Native command detectors, two citations and revision restrictions "
                  "are not Knowledge requirements. Each context's schema and evidence "
                  "rules apply only to its own kind.\n\n"
                  "Return one JSON object {extractors, facts}; preserve any native "
                  "extractors in extractors, even though Knowledge alone needs none. "
                  f"Return one facts list with up to {MAX_CANDS} native Facts and include "
                  f"up to {MAX_CANDS} Knowledge candidates in that same list; include "
                  "sources only on Knowledge.\n\n"
                  f"Native Fact context -- at most {MAX_CANDS} native Facts this cycle:\n"
                  + _context(native)
                  + f"\n\nKnowledge context -- at most {MAX_CANDS} Knowledge candidates "
                  "this cycle:\n" + knowledge_prompt)
        try:
            raw, tokens = native.runner(prompt, native.model)
        except Exception:
            native.last_propose = native.now
            return True
        # A CLI that reports no usage is not free: the shared tick is the plugin's largest
        # prompt, so it is charged the same effective-or-approximate tokens the native
        # proposer charges, once, with the existing attribution.
        native.opt_tokens += runner_effective_or_approx(native.runner, prompt, raw or "", tokens)
        extractors, facts = parse_payload(raw)
        # The whole response is parsed and classified before either cap: one kind's candidates
        # never truncate the other's, and each kind fills only its own places.
        # The Knowledge stage also rejects the retired source/dependencies forms.
        kinds = ("source", "sources", "dependencies")
        native_eligible = [f for f in facts if not any(k in f for k in kinds)]
        knowledge_eligible = [f for f in facts if any(k in f for k in kinds)]
        # A forgotten id is refused at admission anyway: keep it from taking a native place.
        native_eligible = [f for f in native_eligible if f.get("id") not in native.forgotten]
        native_batch = native_eligible[:MAX_CANDS]
        knowledge_batch = knowledge_eligible[:MAX_CANDS]
        self.counts = {
            "native": _kind_row(native_eligible, native_batch,
                                _admit(native, extractors, native_batch)),
            "knowledge": _knowledge_row(knowledge_eligible, knowledge_batch, 0, {})}
        try:
            admitted = _admit(stage, extractors, knowledge_batch)
            stage.save(self.root)
            self.counts["knowledge"] = _knowledge_row(
                knowledge_eligible, knowledge_batch, admitted, stage.rejected)
        except Exception:
            # A failed Knowledge save must not discard the native response.
            self.counts["knowledge"]["error"] = "proposal not saved"
        return True
