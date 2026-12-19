"""The mechanisms' own configuration, one dataclass each (the plugin's settings are
`plugin.config`):

  * `InjectionConfig` -- micro-skills: which distiller renders the block (`envfacts`, the paid
                         `distiller`, or both), its caps, and the proposer's cadence;
  * `ToolingConfig`   -- tool pruning: the evidence threshold, the optional per-task judge, and
                         Codex's capability controller;
  * `SpiralConfig`    -- the loop guard as a benchmark harness runs it (the plugin's guard takes
                         its settings from `plugin.config`);
  * `Code MemoryConfig` -- Code Memory: the file- and symbol-level contract cycle, delivered in a
                         benchmark harness after a tool call (the plugin's delivery rule).

`EconomizerConfig` is their union, and `from_args` maps a harness's command-line flags onto it;
unknown attributes default off, so a partial args object is fine.
"""
from dataclasses import dataclass, field


@dataclass
class InjectionConfig:
    """Injection (learned per-repo operating manual) stage.

    `propose_every` is the paid proposer cadence (one LLM tick per this many tasks). The
    injection Stage is the single source of truth for it and rebinds the distiller module
    global at build time. Default 5 -- first injection a few tasks earlier and more
    revision/grounding ticks over a stream.
    """
    enabled: bool = False
    propose_every: int = 5
    # Which distiller(s) render the prefix:
    #   distiller           -- the generic paid-proposer manual (`injection.Distiller`);
    #   envfacts            -- LLM-free environment facts learned from recurring evidence
    #                          shapes (`envfacts.EnvFactsDistiller`). Makes NO paid call;
    #   envfacts+distiller  -- both, the free layer first and its claims handed to the
    #                          proposer as already-stated. Paid (the proposer).
    profile: str = "distiller"
    # Caps on the environment-fact block (`envfacts`): at most this many facts, and this many
    # tokens (~4 characters each) for the whole block. 0 keeps envfacts.MAX_FACTS / MAX_TOKENS.
    max_facts: int = 0
    max_tokens: int = 0

    PROFILES = ("distiller", "envfacts", "envfacts+distiller")

    def __post_init__(self):
        if self.profile not in self.PROFILES:
            raise ValueError(f"injection profile {self.profile!r} is not one of {self.PROFILES}")

    @property
    def paid(self):
        """True when this stage will make a paid between-task LLM call."""
        return bool(self.enabled and "distiller" in self.profile)


@dataclass
class ToolingConfig:
    """Tool pruning.

    Evidence pruning (Claude Code / Copilot):
      * evidence          -- drop a tool loaded-but-unused for >= this many tasks (>0 on).
      * evidence_reaudit  -- periodically reload the full catalog every this many tasks.
      * judge             -- add a per-task instruction-aware LLM tool judge.

    Codex capability pruning:
      * codex_untool      -- enable the evidence-gated, resolve-safe capability controller.
    """
    evidence: int = 0
    evidence_reaudit: int = 0
    judge: bool = False
    codex_untool: bool = False

    @property
    def enabled(self):
        return bool(self.evidence or self.codex_untool)


@dataclass
class SpiralConfig:
    """The loop guard in a benchmark harness (generic for Claude/Copilot; Codex-native for
    Codex)."""
    guard: bool = False            # generic loop guard (Claude / Copilot)
    judge: bool = False            # sampled LLM trace-judge for the abort decision
    nudge: bool = False            # rung-1 same-container nudge before abort
    nudge_llm: bool = False        # LLM-written nudge redirect (vs the count template)
    aggr: str = "default"          # aggressiveness: conservative | default | aggressive
    frozen_envelope: float = None  # pre-registered resolved-turn envelope for SHORT
                                   # streams where within-stream p90 never warms up;
                                   # None = learn within-stream only.
    codex_spiral: bool = False     # Codex-native controller (post-green finalize)
    # Which Codex policy: "post-green" (the shipped finalize rule alone) or "defensive"
    # (finalize plus every deterministic spiral signature, two distinct nudges per task,
    # never an abort).
    codex_spiral_profile: str = "post-green"
    CODEX_SPIRAL_PROFILES = ("post-green", "defensive")

    def __post_init__(self):
        if self.codex_spiral_profile not in self.CODEX_SPIRAL_PROFILES:
            raise ValueError(f"codex_spiral_profile must be one of "
                             f"{self.CODEX_SPIRAL_PROFILES}, got {self.codex_spiral_profile!r}")

    @property
    def enabled(self):
        return bool(self.guard or self.codex_spiral)


def needs_optimizer(config):
    """Whether ANY enabled mechanism will make a paid between-task LLM call.

    The clauses mirror `te_bench.facade.Economizer.__init__` exactly -- it resolves an
    optimizer runner for injection when `injection.paid` (enabled AND a profile that
    carries the paid `distiller`; the LLM-free `envfacts` profile never calls), for pruning when
    `tooling.judge`, for spiral when the guard is on AND it has a judge or an LLM
    nudge writer, and for Code Memory when it is on (its proposer is its only LLM call, and
    a Code Memory tick makes one). Kept as one predicate because callers
    OUTSIDE the facade need the aggregate answer: a harness whose mechanism transport must
    be preflighted should not pay for (or depend on) that probe when the arm will never
    call it. Arm `mode` is NOT the test -- `spiral-only` and `untool-only` are `standalone`
    and do make paid calls.

    experiments/tests/test_optimizer_basis.py asserts this agrees with the facade for every
    arm in the registry, so the two cannot drift.
    """
    return bool(
        config.injection.paid
        or config.tooling.judge
        or (config.spiral.guard and (config.spiral.judge or config.spiral.nudge_llm))
        or config.code_memory.paid
    )


@dataclass
class CodeMemoryConfig:
    """Code Memory in a benchmark harness: the plugin's native settings, and its cadence.

    `max_cards` and `max_tokens` are `code_memory_max_cards` and `code_memory_max_tokens` -- the
    allowance ONE conversation has, so a harness task (a fresh conversation each time) starts
    with the whole of it. `propose_every` is stated here rather than read from
    `InjectionConfig`: in the plugin Code Memory ticks on `microskills_propose_every` (default
    3), and an arm that ran micro-skills at a different cadence would otherwise move
    Code Memory's cadence with it, which the two code_memory arms must not do.

    There is no representation to select (#192): the stage folds and proves symbols only, so a
    harness that wanted another granularity has nothing to name and this object offers nothing to
    name it with -- no field, and no launcher flag that could set one.
    """
    enabled: bool = False
    max_cards: int = 4
    max_tokens: int = 300
    propose_every: int = 3
    novelty: bool = True     # spec #274: novelty-filtered proposer view, on by default for trials

    @property
    def paid(self):
        """True when this stage will make a paid between-task LLM call. Code Memory's
        proposer is the only model call it has, and it makes it whenever it is on."""
        return bool(self.enabled)


@dataclass
class EconomizerConfig:
    injection: InjectionConfig = field(default_factory=InjectionConfig)
    tooling: ToolingConfig = field(default_factory=ToolingConfig)
    spiral: SpiralConfig = field(default_factory=SpiralConfig)
    code_memory: CodeMemoryConfig = field(default_factory=CodeMemoryConfig)

    @classmethod
    def from_args(cls, args):
        injection = InjectionConfig(
            enabled=bool(getattr(args, "inject", False)),
            propose_every=int(getattr(args, "propose_every", 0)
                              or InjectionConfig.propose_every),
            profile=str(getattr(args, "inject_profile", "") or InjectionConfig.profile))
        tooling = ToolingConfig(
            evidence=int(getattr(args, "untool_evidence", 0)),
            evidence_reaudit=int(getattr(args, "untool_evidence_reaudit", 0)),
            judge=bool(getattr(args, "untool_judge", False)),
            codex_untool=bool(getattr(args, "codex_untool", False)))
        spiral = SpiralConfig(
            guard=bool(getattr(args, "spiral_guard", False)),
            judge=bool(getattr(args, "spiral_judge", False)),
            nudge=bool(getattr(args, "spiral_nudge", False)),
            nudge_llm=bool(getattr(args, "spiral_nudge_llm", False)),
            aggr=getattr(args, "spiral_aggr", "default"),
            frozen_envelope=getattr(args, "spiral_frozen_envelope", None),
            codex_spiral=bool(getattr(args, "codex_spiral", False)),
            codex_spiral_profile=getattr(args, "codex_spiral_profile", None) or "post-green")
        code_memory = CodeMemoryConfig(
            enabled=bool(getattr(args, "code_memory", False)),
            max_cards=int(getattr(args, "code_memory_max_cards", 0)
                          or CodeMemoryConfig.max_cards),
            max_tokens=int(getattr(args, "code_memory_max_tokens", 0)
                           or CodeMemoryConfig.max_tokens),
            propose_every=int(getattr(args, "code_memory_propose_every", 0)
                              or CodeMemoryConfig.propose_every),
            novelty=bool(getattr(args, "code_memory_novelty", True)))
        return cls(injection=injection, tooling=tooling, spiral=spiral, code_memory=code_memory)
