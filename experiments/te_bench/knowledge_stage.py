"""Knowledge on a benchmark stream: the real cycle, delivered after a tool call.

This is the harness side of `tokeneconomizer/knowledge/`, not a second Knowledge. It drives
the same objects the plugin's fold and PostToolUse hook drive:

  * the SAME state (`knowledge.stage.Knowledge`, keyed as the plugin keys it) -- so a
    Knowledge admitted here is admitted by the real engine, proofs built and verified by
    `proof.verify_proof` and refused when they do not hold;
  * the SAME mention detection (`knowledge.mentions.named_files`) and the SAME selection
    (`Knowledge.selection`);
  * the SAME proposer cadence and paid-call accounting (`distiller.opt_tokens`).

What the harness adds is only where each step gets its inputs:

  * a task is one conversation. `run_kwargs` hands the runner a `knowledge_after_tool`
    hook; the runner calls it after each EXECUTED tool call and appends the block it
    answers with to the conversation, after that result. Nothing is delivered before a
    tool call, or as a prefix -- the plugin's delivery rule, and the reason a Knowledge arm
    is not an `injected` string.
  * a series is repository/project x agent/model x arm x seed. The state root is the cell
    the driver hands the facade (`<results>/<arm>/<repo>_s<seed>/`, inside the
    `<agent>_<benchmark>_<model>` tree), so two arms or two seeds cannot see each other and
    a series starts empty (`fresh`). The state file's own key is derived from that root, not
    from a task's checkout: one series spans tasks whose containers and revisions differ.
  * proofs are verified against the revision the agent actually saw. The runner states it on
    the row (`knowledge_workspace`) and passes it to every hook call, with the call's
    arguments written the way the agent wrote them (workspace-relative or absolute paths
    under it). An unverifiable proof proves nothing, so a task whose revision the runner
    does not state admits nothing and injects nothing.

Nothing here learns from a task the series has not run: the fold reads the transcript of the
task that just finished, and reference patches are never read at all.
"""
import os

from tokeneconomizer.knowledge import mentions
from tokeneconomizer.knowledge.fold import KNOWLEDGE_HOSTS
from tokeneconomizer.knowledge.stage import Knowledge, knowledge_tokens, workspace_id
from tokeneconomizer.microskills import distiller as _distiller
from tokeneconomizer.stage import Stage


class HarnessCall:
    """One executed tool call, in the shape Knowledge's mention detection reads.

    Detection asks a host adapter for `(name, args, result text, exit code)`. A runner
    already holds that from its transcript reader (`trace.load_trajectory` yields
    `(name, args, output, ok)`), so this is the two-way bridge and the matching rules stay
    in `knowledge/mentions.py`, where the plugin's live path also gets them.
    """

    def __init__(self, tool, args, output, ok=True):
        self.name = str(tool or "")
        self.args = dict(args) if isinstance(args, dict) else {}
        self.output = output if isinstance(output, str) else ""
        self.ok = ok is not False
        # The payload shape the hosts' own PostToolUse hooks carry, so `named_files` reads
        # this call exactly as it reads a live one -- a failed call names nothing.
        self.payload = {"tool_name": self.name, "tool_input": self.args,
                        "tool_response": {"content": self.output, "isError": not self.ok}}

    def tool_call(self, payload=None):
        p = payload if payload is not None else self.payload
        response = p.get("tool_response") or {}
        failed = bool(isinstance(response, dict) and response.get("isError"))
        return (str(p.get("tool_name") or ""), p.get("tool_input") or {},
                response.get("content") if isinstance(response, dict) else "",
                1 if failed else 0)


class KnowledgeStage(Stage):
    """Knowledge around one task of a stream: inject while it runs, fold it after."""

    name = "knowledge"

    def __init__(self, cfg, repo, results_root, fresh, runner=None, optimizer_model="agent",
                 agent=None):
        """`results_root` is the series' cell (see the module docstring) and `agent` the
        host whose transcript schema the fold reads. `runner` supplies the paid proposer
        call; Knowledge on a host with no verified delivery channel is refused rather than
        run, because its rows would look like a Knowledge result with no injection in it."""
        if agent not in KNOWLEDGE_HOSTS:
            raise RuntimeError(
                f"Knowledge is documented for {', '.join(KNOWLEDGE_HOSTS)}, not {agent!r}: "
                f"this host has no delivery channel the plugin verifies, so an arm on it "
                f"would be filed as a Knowledge result with nothing injected")
        self.cfg = cfg
        self.repo = repo
        self.results_root = results_root
        self.agent = agent
        self.series = workspace_id(repo, results_root)
        self.knowledge = (
            Knowledge(self.series, runner=runner, model=optimizer_model) if fresh
            else Knowledge.load(self.series, results_root, runner=runner,
                                model=optimizer_model))
        self.knowledge.host = agent
        self.workspace = None       # the revision this task's proofs are verified against
        self._given = []            # the cards this conversation was given
        self._tokens = 0            # the allowance they used
        self.injected = 0           # cards delivered over the series
        self.calls = 0              # tool calls that named something Knowledge covers

    # ---- while the task runs ---------------------------------------------------------------
    def run_kwargs(self, task):
        """The live injection hook, and the fresh conversation's allowance.

        `knowledge_after_tool(tool, args, output, *, workspace, ok)` answers with the block
        to append after that result, `""` when the call names nothing Knowledge covers."""
        self._given, self._tokens = [], 0
        return {"knowledge_after_tool": self.after_tool}

    def after_tool(self, tool, args=None, output="", *, workspace=None, ok=True):
        """What this executed call brings, computed the way the plugin computes it: the
        call's mentions, then the eligible Knowledge within what is left of the
        conversation's allowance, revalidated against the revision the agent sees."""
        self.calls += 1
        if isinstance(workspace, str) and workspace:
            self.workspace = os.path.realpath(workspace)
        root = self.workspace
        if not root or not os.path.isdir(root):
            return ""
        self.knowledge.workspace = root
        call = HarnessCall(tool, args, output, ok)
        named = mentions.named_files(call, call.payload, self.knowledge.nameable(),
                                     cwd=root, root=root)
        if not named:
            return ""
        facts = self.cfg.max_cards - len(self._given)
        tokens = self.cfg.max_tokens - self._tokens
        if facts <= 0 or tokens <= 0:
            return ""
        text, chosen = self.knowledge.selection(mentions=named, max_facts=facts,
                                                max_tokens=tokens, given=self._given)
        if text:
            self._tokens += knowledge_tokens(text)
            self.injected += len(chosen)
        return text

    # ---- after the task --------------------------------------------------------------------
    def after_task(self, task, row, run_dir_path, srow):
        """Fold the finished task into the real cycle, then report its paid cost.

        The revision the fold verifies against is the one the runner states it gave the agent
        (`row["knowledge_workspace"]`), else the one its own hook calls named. A task's
        transcript is all that is folded, so the series never learns from work it has not
        run, and no reference patch is read here or anywhere in `knowledge/`.
        """
        stated = row.get("knowledge_workspace")
        if isinstance(stated, str) and stated:
            self.workspace = os.path.realpath(stated)
        self.knowledge.workspace = self.workspace
        transcript = os.path.join(run_dir_path, "transcript.jsonl")
        before = self.knowledge.opt_tokens
        # Knowledge's cadence is its own (`KnowledgeConfig.propose_every`), not whatever the
        # micro-skills stage last rebound the shared clock to: the two arms that activate
        # Knowledge must tick alike. Restored, so the historical cadence of an arm that runs
        # both mechanisms is left exactly as it was.
        previous = _distiller.PROPOSE_EVERY
        _distiller.PROPOSE_EVERY = int(self.cfg.propose_every or previous)
        try:
            observed = row.get("knowledge_observed_transcript") if self.agent == "vibe" else None
            if self.agent == "vibe" and not observed and not row.get("unreached"):
                raise RuntimeError("Vibe Knowledge needs its native session for observed-read evidence")
            self.knowledge.update(transcript, iid=task["instance_id"],
                                  resolved=srow.get("resolved"), observed_transcript=observed)
            self.knowledge.save(self.results_root)
        finally:
            _distiller.PROPOSE_EVERY = previous
        delta = self.knowledge.opt_tokens - before
        srow["knowledge"] = self.row()
        return delta, "knowledge"

    # ---- what the row says -----------------------------------------------------------------
    def row(self):
        """This series' Knowledge, as the row carries it: the state it is keyed by, how much
        it holds, what the tasks' calls were given, and what the proposer cost."""
        return {"series": self.series, "host": self.agent,
                "facts": len(self.knowledge.facts),
                "injectable": sum(1 for fact in self.knowledge.facts.values()
                                  if fact.injectable()),
                "stale_facts": sum(1 for fact in self.knowledge.facts.values()
                                   if fact.injectable()
                                   and not self.knowledge.contract_valid(fact)),
                "after_tool_calls": self.calls, "cards_injected": self.injected,
                "proposer_tokens": round(self.knowledge.opt_tokens, 3),
                "workspace": self.workspace}
