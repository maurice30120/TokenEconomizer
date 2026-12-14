"""Economizer facade: drives the three lifecycle mechanisms around one task.

A caller builds one Economizer per repo stream and calls, per task, in this order:

    injected      = econ.injection_prefix(task)      # learned manual for this task
    exclude_tools = econ.build_tools(task, i)         # untool exclusion set / capability mask
    run_kwargs    = econ.run_kwargs(task)             # spiral params for the runner
    ... run the task via the AgentRunner with those decisions ...
    opt_tokens, reason = econ.after_task(task, row, run_dir_path, srow)

The facade owns runner resolution (the ``runner or make_runner()`` fallback so the paid
proposer / tool-judge / spiral-judge / nudge-writer closures work even when no standing
runner is threaded) and calls each mechanism's post-task hook in a fixed order
(tooling -> spiral -> injection) so the emitted row is deterministic.

`adapter` is the DomainAdapter the mechanisms read the task domain through (default
SwebenchAdapter). `runner` may be an AgentRunner or a bare ``(prompt, model) ->
(text, eff_tokens)`` optimizer callable; it is adapted for the mechanisms automatically.

Code Memory is wired through the same hooks, but it does not deliver a prefix: `run_kwargs`
hands the runner a `code_memory_after_tool` hook, which the runner calls after each executed
tool call (see `te_bench.code_memory_stage`). A config with Code Memory off builds nothing, so
an arm that existed before it behaves exactly as it did.
"""
from tokeneconomizer.config import EconomizerConfig
from .runner import as_optimizer_callable
from .adapters.swebench import SwebenchAdapter
from .code_memory_stage import BenchmarkSharedProposer, CodeMemoryStage
from tokeneconomizer.microskills import PrefixStage
from tokeneconomizer.toolprune import ToolingStage
from .spiral_stage import SpiralStage


class Economizer:
    def __init__(self, config, *, agent, repo, results_root, fresh,
                 optimizer_model="agent", max_turns=80,
                 runner=None, make_runner=None, adapter=None, frozen_code_memory=False,
                 code_memory_delivery_header=None):
        """`runner` supplies the paid optimizer call; `make_runner` is a zero-arg factory
        used to lazily build one only when a mechanism actually needs it. Either may be an
        AgentRunner or a bare optimizer callable. `adapter` defaults to SwebenchAdapter.

        `frozen_code_memory` is the warm-stock measurement phase (ticket #106): the Code Memory
        stage delivers but never proposes, learns or saves. The default False is the
        historical behaviour, unchanged.

        `code_memory_delivery_header` is the delivery header of ticket #115's A/B and of nothing
        else: `None` -- every caller but that experiment -- is the product's own header, and a
        stage that is not the frozen warm-stock measurement refuses any other value, so the
        variant cannot reach the learning phase or a cold arm."""
        if code_memory_delivery_header is not None and not frozen_code_memory:
            raise RuntimeError(
                "the delivery header of ticket #115 is the warm-stock A/B's: a stage that is "
                "not the frozen measurement (frozen_code_memory=True) delivers the product's "
                "header, so this option is refused here")
        self.config = config
        self.adapter = adapter if adapter is not None else SwebenchAdapter()
        # ---- the ONE proposer of a combined arm (ticket #74) ----------------------------
        # The plugin proposes native Facts and Code Memory in ONE call. An arm that runs both
        # mechanisms therefore shares ONE proposer instance: the Code Memory stage folds and
        # publishes its stock, the micro-skills fold makes the single paid call, and that
        # call's cost is charged once, to `optimizer_tokens`. Two independent proposers (the
        # historical arrangement) would make two calls on the same tick and charge a cadence
        # twice -- a comparison of arms that pay different numbers of proposers.
        self.shared = (BenchmarkSharedProposer()
                       if config.injection.paid and config.code_memory.enabled else None)

        def _resolve():
            r = runner if runner is not None else (make_runner() if make_runner else None)
            return as_optimizer_callable(r)

        # ---- injection ----
        # The paid proposer needs a live optimizer runner; resolve one lazily. The LLM-free
        # `envfacts` profile makes no call, so it gets none (config.needs_optimizer agrees).
        injection_runner = _resolve() if config.injection.paid else None
        self.injection = PrefixStage(
            config.injection, repo, results_root, fresh,
            runner=injection_runner, optimizer_model=optimizer_model,
            adapter=self.adapter, agent=agent,
            shared_propose=self.shared.propose if self.shared is not None else None)

        # ---- tooling (untooling) ----
        judge_tool_runner = _resolve() if config.tooling.judge else None
        self.tooling = ToolingStage(
            config.tooling, agent, optimizer_model,
            judge_tool_runner=judge_tool_runner,
            adapter=self.adapter, repo=repo, results_root=results_root, fresh=fresh)

        # ---- spiral ----
        spiral_runner = None
        if config.spiral.guard and (config.spiral.judge or config.spiral.nudge_llm):
            spiral_runner = _resolve()
        self.spiral = SpiralStage(
            config.spiral, max_turns,
            runner=spiral_runner, optimizer_model=optimizer_model,
            adapter=self.adapter, agent=agent)

        # ---- Code Memory ----
        # The real `tokeneconomizer.code_memory` cycle: the paid proposer after each task, the
        # live injection hook inside it. `results_root` is the series' own cell, which is
        # what keeps one arm's or one seed's state out of another's. Off (the default)
        # builds nothing at all, so no historical arm pays for it.
        self.code_memory = None
        if config.code_memory.enabled:
            self.code_memory = CodeMemoryStage(
                config.code_memory, repo, results_root, fresh,
                # With a shared proposer this stage makes no call of its own (see above).
                # A FROZEN stage (the warm-stock measurement, ticket #106) also gets no
                # runner: resolving one during construction could trigger a paid
                # preflight, and a frozen measurement must make zero proposer calls --
                # delivery (after_tool) does not need the runner.
                runner=None if (self.shared is not None or frozen_code_memory)
                else (_resolve() if config.code_memory.paid else None),
                optimizer_model=optimizer_model, agent=agent, shared=self.shared,
                frozen=frozen_code_memory, delivery_header=code_memory_delivery_header)

    @classmethod
    def from_args(cls, args, *, repo, results_root, fresh, runner=None,
                  make_runner=None, adapter=None):
        return cls(EconomizerConfig.from_args(args),
                   agent=args.agent, repo=repo, results_root=results_root,
                   fresh=fresh, optimizer_model=getattr(args, "optimizer_model", "agent"),
                   max_turns=getattr(args, "max_turns", 80),
                   runner=runner, make_runner=make_runner, adapter=adapter)

    # ---- per-task hooks the orchestrator calls ----
    def injection_prefix(self, task=None):
        """The learned per-repo manual for this task ('' if injection disabled)."""
        return self.injection.render(task=task) if self.config.injection.enabled else ""

    def build_tools(self, task, i):
        """Tool-exclusion set / capability mask for this task (None if untooling off)."""
        return self.tooling.build_tools(task, i)

    def run_kwargs(self, task):
        """Per-task runner kwargs from the tooling, spiral and Code Memory mechanisms."""
        out = dict(self.tooling.run_kwargs(task))
        out.update(self.spiral.run_kwargs(task))
        if self.code_memory is not None:
            out.update(self.code_memory.run_kwargs(task))
        return out

    def after_task(self, task, row, run_dir_path, srow):
        """Run every mechanism's post-task hook in a fixed order and return
        (opt_tokens, reason|None). `reason` names the injection stage that ran, else
        Code Memory when it is the one that folded the task."""
        self.tooling.after_task(task, row, run_dir_path, srow)
        self.spiral.after_task(task, row, run_dir_path, srow)
        if self.shared is not None:
            return self._after_task_shared(task, row, run_dir_path, srow)
        opt_tokens, reason = 0, None
        if self.config.injection.enabled:
            opt_tokens, reason = self.injection.after_task(task, row, run_dir_path, srow)
        if self.code_memory is not None:
            paid, code_memory_reason = self.code_memory.after_task(task, row, run_dir_path, srow)
            opt_tokens += paid
            reason = reason or code_memory_reason
        return opt_tokens, reason

    def _after_task_shared(self, task, row, run_dir_path, srow):
        """One combined task: Code Memory folds, then micro-skills makes the ONE paid call.

        The order is the plugin's own (`plugin.fold`: Code Memory's fold step, then the
        micro-skills fold that carries the shared proposer), and it is what makes the call
        able to propose Code Memory at all: the digest the proposer reads is the one this task
        just absorbed. `srow["shared_proposer"]` states that tick -- whether the product made
        the call, what each kind proposed and got admitted, and the cost the fold charged
        (`optimizer_tokens`), which is the ONE charge: nothing is attributed twice and an
        unavailable cost is reported as unknown.
        """
        opt_tokens, reason = 0, None
        if self.code_memory is not None:
            opt_tokens, reason = self.code_memory.after_task(task, row, run_dir_path, srow)
        charged, injection_reason = self.injection.after_task(task, row, run_dir_path, srow)
        srow["shared_proposer"] = self.shared.row(charged)
        if self.code_memory is not None:
            # The row is a snapshot of the stock, and the ONE call just admitted entries into
            # it: re-taken here, it states what this task actually learned. It is a read, not
            # an increment, so nothing is counted twice.
            srow["code_memory"] = self.code_memory.row()
        return opt_tokens + charged, injection_reason or reason
