"""The plugin's four-arm integration proof, run natively under Docker: four Series, four attestations.

**This is not the comparative benchmark.** `#154` (11 December 2026) returns the main
comparison to the historical architecture: the benchmark orchestrates the mechanisms through
`run_experiment.py` + `facade.py` + `code_memory_stage.py`, and the plugin is neither installed
nor activated on the lane (`te_bench.comparative` is that protocol, and
`te_bench.comparative.require_protocol` refuses THIS package's lanes for those four arms).
What this module proves is the other side of the same coins: that the real plugin, installed and
activated in a real container, learns natively, delivers its own blocks, and spends the cost the
product reports. It is the integration proof `#121`/`#152` keep, and it is deliberately not the
measurement: a lane with two learners (the plugin in the container, the facade outside) is not a
comparison.

Design D8 states that integration and this module is the only place that drives it: the arms come
from the benchmark's ONE source of truth (`te_bench.mechanism_arms.FOUR_ARMS` / `LEARNING_ARMS`,
re-exported here and never restated), each arm's native settings are DERIVED from that arm's own
`EconomizerConfig` (`te_bench.arms.ARMS[name].cfg()`), and the four of them are attested on the
same free scenario (`TASKS`, one native conversation per task) with the same scripted provider
(`experiments/docker/scripts/native_arms.py`).

What one arm run is::

    from te_harness.docker_native.arms import Report

    report = Report.run("experiments/.native-runs/arms")      # four Series, real containers
    report.document["arms"]["inject-only"]                    # the arm's attestation
    report.paths                                              # (report.json, report.md)

Each arm is launched as its own `Series` (#141): its own state home, its own Vibe home, its own
repository identity -- so `baseline` cannot inherit what `inject-only` learned, and the two
Code Memory arms cannot share a stock.

**What an attestation is, and what it is not.** Every field is read back from a file the plugin,
the CLI or the provider wrote; nothing is assumed from the configuration a caller asked for:

* `configuration` -- the effective settings, from `te config show` *inside* the container, per
  session, plus the cadence with its own source. The three learning arms carry the benchmark
  cadence (5, `mechanism_arms.PROPOSE_EVERY`); `baseline` writes no cadence at all, so the
  product default (3) is what the hooks read (design D7);
* `counts` -- TASKS (the driver's own list), finished CONVERSATIONS (`folded.json`), and
  PROPOSER CYCLES (the provider's own request log), three numbers from three records, plus the
  position each tick really landed on. Configuring five does NOT promise calls on tasks 5, 10
  and 15: the native scheduler counts folds;
* `trace` -- one native session journal per conversation, resolved through the plugin's own
  record of `$VIBE_HOME`;
* `delivery` -- the arm's expected delivery, found in the provider's `requests.jsonl` (what the
  model was actually given) and in the plugin's own stock: `baseline` none, `inject-only` Facts
  through the Injected Block, `code-memory-only` Relevant Code Memory, `code-memory-microskills` both,
  with no second prefix;
* `code_memory_fold` -- the Code Memory step's own outcome per conversation, read from each session's
  ledger row: how many conversations folded Code Memory, which of them recorded
  `code_memory fold failed` or a `proposal not saved`, and the admitted/proposed counts when a
  shared tick stated them. A session is folded whether or not that step succeeded, so a folded
  session is not a Code Memory that learned (#152);
* `learning_sites` -- `benchmark.md` §3.4's four host-side double-learning sites, each named and
  shown off on the native path;
* `cost` -- agent usage from the native export, the proposer's overhead from the ledger, cache
  reads and writes kept apart, injections counted once, an unknown usage left `None`, and the
  scripted provider labelled everywhere a cost appears as **not a paid measurement**.

`require_attested` is the gate: a report whose arm has no configuration, no trace or no expected
delivery is refused, naming the arm and what is missing. `Report.write` runs it before it writes
anything, so an unprovable arm leaves no report behind.

A Code Memory fold that died inside is deliberately **not** one of those, and the distinction is
#152's: `fold_locked` keeps going when the Code Memory step raises and marks the session folded
anyway, so the caution belongs to the experimental verdict and not to the gate. Refusing to write
the report would hide the very run that shows the error. `code_memory_fold.verdict` therefore names
one of four outcomes -- `code-memory-fold-error`, `code-memory-fold-complete-no-proposal` (folded with
no error and nothing to propose: a legitimate silence), `code-memory-fold-complete`, or
`code-memory-fold-absent` (a baseline row, which gains no claim) -- and no report is withheld for it.
"""
import json
import os
import time

from te_bench import arms as table
from te_bench.mechanism_arms import FOUR_ARMS, LEARNING_ARMS, PROPOSE_EVERY
from tokeneconomizer.code_memory.stage import CODE_MEMORY_HEADER
from tokeneconomizer.config import needs_optimizer
from tokeneconomizer.microskills import distiller
from tokeneconomizer.plugin import accounting

from . import export as export_mod
from .pins import NativeRefusal
from .series import PRODUCT_DEFAULT, Series

__all__ = [
    "FOUR_ARMS", "LEARNING_ARMS", "PROPOSE_EVERY", "PRODUCT_DEFAULT", "KIND",
    "SCENARIO", "TASKS", "TASK_COUNT", "DELIVERY", "SITES", "BASIS", "REMOTE",
    "ArmsRefusal", "ArmRun", "Report",
    "has_proposer", "native_config", "native_env", "cost_of", "require_attested",
    "render",
    "FACT_PROPOSER_MARK", "CODE_MEMORY_PROPOSER_MARK", "BLOCK_HEADER", "CODE_MEMORY_HEADER",
]

TICKET = 142
SCHEMA = 1

# What this module is, in one machine-readable word: the plugin's own integration proof. The
# comparative protocol's word is `te_bench.comparative.PROTOCOL`; two kinds of four-arm run, and
# a report that mixed them would compare a lane with one learner against a lane with two.
KIND = "plugin-integration"

# ---- the one scenario, and the one provider that answers it -------------------------------
# The four arms differ in their native configuration and in nothing else: same workload name,
# same prompts, same scripted provider, same repository identity. `[task N]` is the task's own
# ordinal in the report -- it changes nothing the agent does, and it makes the per-task evidence
# readable.
SCENARIO = "read-and-check-the-alpha-module"
TASK_COUNT = 5
PROMPT = ("Read pkg/alpha.py, then run the repository's check, and tell me what it holds")
TASKS = tuple(f"{PROMPT} [task {n}]" for n in range(1, TASK_COUNT + 1))
REMOTE = "https://example.invalid/te/native-arms.git"
SCRIPT = os.path.join("docker", "scripts", "native_arms.py")
SCRIPT_ENV = "TE_NATIVE_ARMS_SCRIPT"

# The plugin's own words for each kind of proposer request (`microskills/distiller.py`'s prompt
# head and `code_memory/distiller.py`'s), and the first line of each kind of delivery block: the
# micro-skills render is `microskills.distiller.render`, Code Memory's header is the product's.
FACT_PROPOSER_MARK = "DURABLE, REPO-SPECIFIC operating manual"
CODE_MEMORY_PROPOSER_MARK = "Mine repository-specific Code Memory"
BLOCK_HEADER = "# repo operating manual"

# The delivery each arm exists to produce (design D8). Keyed by the arm's own name, and refused
# at import if the comparison ever grows an arm this table does not place.
DELIVERY = {
    "baseline": (),
    "inject-only": ("facts",),
    "code-memory-only": ("code_memory",),
    "code-memory-microskills": ("facts", "code_memory"),
}

# `benchmark.md` §3.4's four sites, in its own order and under its own names: the concrete ways
# a HOST-side learning or injection path could double up on a native plugin that already learns.
SITES = (
    {"site": "facade.shared_proposer",
     "where": "te_bench/facade.py:66 (BenchmarkSharedProposer) + facade.py:160 (_after_task_shared)",
     "what": "the harness builds a second proposer beside the plugin's, and charges the same "
             "tick twice"},
    {"site": "code_memory_stage.fold",
     "where": "te_bench/code_memory_stage.py:437 (_fold_attempts) and :524 (_fold_unattested)",
     "what": "the harness folds the finished task itself, so the cadence advances twice and "
             "propose_every=5 behaves as 2-3"},
    {"site": "distiller.module_global_cadence",
     "where": "te_bench/code_memory_stage.py:473 and :538 (the distiller.PROPOSE_EVERY rebind)",
     "what": "a host-side fold rebinds the module global, so two folds in one process corrupt "
             "each other's cadence"},
    {"site": "vibe.host_invoke",
     "where": "te_harness/vibe.py:173 invoke(), used by webbench.py:3091 for optimizer_call()",
     "what": "a host-side CLI invocation adds a third proposer site the ledger does not account "
             "for"},
)

# Every cost in this report is stated against this basis, and it is never a paid measurement.
BASIS = {
    "provider": "scripted",
    "paid_measurement": False,
    "note": ("the provider is a scripted module answering fixed deltas, so the token counts are "
             "a fixture's: this attests the accounting, not what a paid campaign would cost, "
             "and no campaign or paid model call was made for this run"),
}

# The micro-skills module global's value when this module was imported. Site 3 is about a host
# fold rebinding it, and comparing the value now with the value then is what makes that a
# reading rather than a claim. Nothing in this lane rebinds it: the containers run their own
# processes.
HOST_CADENCE_AT_IMPORT = distiller.PROPOSE_EVERY


class ArmsRefusal(NativeRefusal):
    """An arm cannot be launched or attested as asked. `arm` names which one."""

    code = "arms"

    def __init__(self, message, code=None, arm=""):
        super().__init__(message, code=code)
        self.arm = arm

    def as_dict(self):
        return dict(super().as_dict(), arm=self.arm)


# ---- the configuration, derived from the arm table ----------------------------------------
def has_proposer(config):
    """Whether this arm's configuration makes ANY paid proposer call (the plugin's own test)."""
    return needs_optimizer(config)


def _entry(arm):
    try:
        return table.ARMS[arm]
    except KeyError:
        raise ArmsRefusal(f"unknown arm: {arm!r} is not in the arm table "
                          f"({', '.join(FOUR_ARMS)})", code="unknown-arm", arm=arm)


def _cadence(config, arm):
    """The one cadence this arm's configuration states, or None when it states none.

    Both mechanisms learn on the SAME native knob (`microskills_propose_every`), so an arm whose
    two halves stated different numbers would run one of them at a cadence nobody reports
    (design D7). That is refused here rather than silently picked.
    """
    stated = []
    if config.injection.enabled:
        stated.append(("injection.propose_every", int(config.injection.propose_every)))
    if config.code_memory.enabled:
        stated.append(("code_memory.propose_every", int(config.code_memory.propose_every)))
    if not stated:
        return None
    values = {value for _name, value in stated}
    if len(values) > 1:
        raise ArmsRefusal(
            f"two cadences: arm {arm!r} states "
            + " and ".join(f"{name}={value}" for name, value in stated)
            + "; the plugin has one knob and the arms state one number, so running either "
              "would make the arm report a cadence it did not use", code="two-cadences", arm=arm)
    return values.pop()


def native_config(arm):
    """Arm `arm`'s settings as the plugin reads them, derived from its own `EconomizerConfig`.

    `Code Memory` and `microskills` are the mechanisms the arm enables; `microskills` names the
    PROFILE (`distiller` when the arm pays for a proposer, `off` when it does not);
    `microskills_propose_every` is the arm's own cadence, and is ABSENT for an arm that states
    none -- so the plugin's default is what the hooks read instead of a number this module
    invented (`PRODUCT_DEFAULT` at launch time).
    """
    config = _entry(arm).cfg()
    cadence = _cadence(config, arm)
    settings = {"code_memory": bool(config.code_memory.enabled),
                "microskills": config.injection.profile if config.injection.enabled else "off",
                "vibe_sidecall": has_proposer(config)}
    if cadence is not None:
        settings["microskills_propose_every"] = cadence
    return settings


def native_env(arm):
    """The one `TE_*` switch the session container is given, so nothing overrides the arm.

    `load_config` merges defaults, the global file, the repository file and then the
    ENVIRONMENT, so an environment variable is the last word. `session.NATIVE_SETTINGS` states
    `TE_CODE_MEMORY=on` for #140's Code Memory lane; an arm that must run with Code Memory OFF
    therefore has to say so here too, or the file it wrote would be silently overridden -- which
    is exactly what this arm's attestation compares (`configuration.declared` against
    `configuration.effective`) and refuses as `config-override`. Nothing else is set: the
    cadence and the profile are stated once, in the configuration file the container reads.
    """
    return {"TE_CODE_MEMORY": "on" if native_config(arm)["code_memory"] else "off"}


# ---- one arm, one Series ------------------------------------------------------------------
class ArmRun:
    """One arm: its own Series, its tasks, and what the run left behind."""

    def __init__(self, arm, series, tasks=TASKS, script=None):
        self.arm = arm
        self.series = series
        self.tasks = tuple(tasks)
        self.script = script or script_path()
        self.exports = []

    @classmethod
    def launch(cls, root, arm, *, tasks=TASKS, checkout=None, pins=None, seed=0,
               model="fake", agent="vibe", repo_remote=REMOTE, script=None, log=print):
        """A fresh `Series` for this arm -- never a resume of another arm's (`#141`)."""
        settings = native_config(arm)
        cadence = settings.pop("microskills_propose_every", None)
        series = Series.launch(root, workload=SCENARIO, agent=agent, model=model, arm=arm,
                              seed=seed, repo_remote=repo_remote, checkout=checkout, pins=pins,
                              propose_every=(PRODUCT_DEFAULT if cadence is None else cadence),
                              config=settings, log=log)
        return cls(arm, series, tasks=tasks, script=script)

    # -- the run --------------------------------------------------------------------------
    def run(self, image=None, binary=None, log=print):
        """One native conversation per task, in order, each its own container."""
        self.series.prepare(image=image, binary=binary)
        for index, task in enumerate(self.tasks, start=1):
            self.exports.append(self.series.run_session(
                task, label=f"{index:02d}", script=self.script, image=image, binary=binary,
                settings=native_env(self.arm), log=log))
        return self

    # -- what the run left, read back -----------------------------------------------------
    @property
    def pins(self):
        return self.series.pins

    @property
    def declared(self):
        """The configuration the Series wrote, as `<state>/config.json` holds it."""
        document = _json(self.series.config_path)
        return document if isinstance(document, dict) else {}

    def records(self):
        """One archived native export per conversation, in label order.

        The export is the CLI's and the plugin's own document; the LABEL is the Series' record
        of which conversation it was, added here so a reader can line the two up.
        """
        out = []
        for record in self.series.document.get("sessions") or []:
            label = record.get("label") or ""
            path = os.path.join(self.series.exports_dir, label, export_mod.NATIVE_EXPORT)
            document = _json(path)
            if not isinstance(document, dict):
                raise ArmsRefusal(
                    f"no trace: arm {self.arm!r} has no native export for its conversation "
                    f"{label!r} ({path})", code="no-trace", arm=self.arm)
            document["label"] = label
            out.append(document)
        return out

    def labels(self, records=None):
        return [str(record.get("label") or "") for record in (records or [])]

    # -- the attestation ------------------------------------------------------------------
    def document(self):
        """What this arm attests: configuration, counts, trace, delivery, sites and cost."""
        records = self.records()
        if not records:
            raise ArmsRefusal(f"no trace: arm {self.arm!r} archived no conversation under "
                              f"{self.series.exports_dir}", code="no-trace", arm=self.arm)
        trace = self.trace(records)
        delivery = self.delivery(records)
        expected = list(DELIVERY.get(self.arm) or ())
        return {
            "arm": self.arm,
            "expected_delivery": expected,
            "delivered": {kind: bool(delivery[kind]["sessions"]) for kind in ("facts",
                                                                             "code_memory")},
            "scenario": {"workload": SCENARIO, "script": self.script,
                         "one_conversation_per_task": True},
            "series": {"run_id": self.series.run_id, "root": self.series.root,
                       "state_dir": self.series.state_dir, "vibe_dir": self.series.vibe_dir,
                       "repo_dir": self.series.repo_dir, "repo_remote": self.series.repo_remote,
                       "identity_fingerprint": self.series.document.get("identity_fingerprint")},
            "pins": {"base_image": self.pins.base_image, "vibe_channel": self.pins.vibe_channel,
                     "python": self.pins.python, "fingerprint": self.pins.fingerprint()},
            "tasks": list(self.tasks),
            "records": records,
            "configuration": self.configuration(records),
            "counts": self.counts(records),
            "trace": trace,
            "delivery": delivery,
            "code_memory_fold": self.code_memory_fold(records),
            "learning_sites": self.learning_sites(records),
            "cost": cost_of(records),
            "basis": dict(BASIS),
        }

    def code_memory_fold(self, records):
        """Which conversations folded Code Memory, and which of them failed inside (#152).

        A session is folded whether or not Code Memory could fold it: `fold_locked` catches the
        Code Memory step's exception, and the shared proposer catches its own save's. The row
        states which, and this reads it -- so an arm cannot present an errored fold as a
        Code Memory that learned. A conversation whose Code Memory step ran and proposed nothing is
        not an error; a baseline row carries no Code Memory fold at all and is not counted.
        """
        folded, errors, proposed, admitted = 0, [], [], []
        for record in records or []:
            state = export_mod.code_memory_fold(record.get("save") or {})
            if state is None:
                continue
            folded += 1
            if state.get("error"):
                errors.append({"label": str(record.get("label") or ""),
                               "error": state["error"]})
            if isinstance(state.get("proposed"), int):
                proposed.append(state["proposed"])
            if isinstance(state.get("admitted"), int):
                admitted.append(state["admitted"])
        state = {"sessions": folded, "errors": errors,
                 "proposed": sum(proposed) if proposed else None,
                 "admitted": sum(admitted) if admitted else None,
                 "source": "each conversation's ledger row: its `code_memory` fold and the counts "
                           "of the shared proposer's Code Memory half, read from native-export.json"}
        # #152: the native fallback is the product's -- a fold that died inside goes on folding the
        # other mechanisms and the session is marked folded anyway. Nothing here rewrites that, so
        # what a reader is owed is the VERDICT: which of the four outcomes this arm's fold is.
        return dict(state, verdict=_fold_verdict(state))

    def configuration(self, records):
        """The effective settings per session, and the cadence with its own source.

        Design D7: a cadence is attested, never assumed. `effective` is what `te config show`
        answered *inside* the container, which is the same `LiveConfig` the hooks read.
        """
        effective = {}
        for record in records:
            label = str(record.get("label") or "")
            settings = _effective(record, self.arm, label)
            effective[label] = settings
        values = list(effective.values())
        agreed = bool(values) and all(value == values[0] for value in values)
        declared = self.declared
        env = native_env(self.arm)
        settled = values[0] if values else {}
        _require_agreement(self.arm, declared, env, settled)
        cadence_value = settled.get("microskills_propose_every")
        return {
            "declared": declared,
            "env": env,
            "effective": settled,
            "per_session": effective,
            "agree_across_sessions": agreed,
            "cadence": {
                "effective": cadence_value,
                "source": _cadence_source(self.arm),
                "overridden_by_arm": "microskills_propose_every" in declared,
                "product_default": _product_default(),
                "note": ("the three learning arms carry the benchmark cadence of five; the "
                         "baseline writes no cadence at all, so the product default of three is "
                         "what its hooks read (ADR-0006, design D7)"),
            },
        }

    def counts(self, records):
        """TASKS, finished CONVERSATIONS and PROPOSER CYCLES: three numbers, three records.

        * tasks -- the driver's own list, which is what the arm was driven with;
        * conversations -- `folded.json`, the plugin's own record of a finished session;
        * proposer cycles -- the provider's `requests.jsonl`, where a request carrying either
          proposer prompt is one call. Cross-checked against the ledger rows that charged one.
        """
        folded = export_mod.folded(self.pins, self.series.root, self.series.state_dir) or {}
        archived = self.labels(records)
        if len(folded) != len(archived):
            raise ArmsRefusal(
                f"no trace: arm {self.arm!r} folded {len(folded)} conversations but archived "
                f"{len(archived)} exports ({', '.join(archived)})", code="no-trace", arm=self.arm)
        trace = self.trace(records)
        cycles = sum(session["proposer_requests"] for session in trace["sessions"])
        charged = _ledger_cycles([record.get("save") or {} for record in records])
        if cycles != charged:
            raise ArmsRefusal(
                f"cycle mismatch: arm {self.arm!r} saw {cycles} proposer request(s) at the "
                f"provider but its ledger charges {charged}; one tick is one call, so one of "
                f"the two records is not describing this run", code="cycle-mismatch",
                arm=self.arm)
        ticks = [int(session["label"]) for session in trace["sessions"]
                 if session["proposer_requests"]]
        return {
            "tasks": len(self.tasks),
            "tasks_source": "the arm's own TASKS list (arms.TASKS), one conversation promised "
                            "per task on this lane",
            "conversations": len(folded),
            "conversations_source": "folded.json (the plugin's own record of a finished session)",
            "proposer_cycles": cycles,
            "cycles_source": "the provider's requests.jsonl, a request carrying either "
                             "proposer prompt; cross-checked against the ledger rows that "
                             "charged one",
            "ledger_cycles": charged,
            "tick_positions": ticks,
            "note": ("the native scheduler counts finished conversations, not tasks: configuring "
                     "five does not promise calls on tasks 5, 10 and 15 -- what happened here is "
                     "the tick the plugin's own rule put on the conversation above"),
        }

    def trace(self, records):
        """One native journal per conversation, resolved through the plugin's own record."""
        sessions = []
        for index, record in enumerate(records, start=1):
            label = str(record.get("label") or f"{index:02d}")
            session_id = record.get("session_id") or ""
            if not session_id:
                raise ArmsRefusal(f"no trace: arm {self.arm!r} conversation {label!r} archived "
                                  f"no session id", code="no-trace", arm=self.arm)
            try:
                journal = export_mod.require_native_trace(
                    self.pins, self.series.root, session_id, self.series.state_dir,
                    self.series.vibe_dir)
            except NativeRefusal as refused:
                raise ArmsRefusal(
                    f"no trace: arm {self.arm!r} conversation {label!r} has no native journal "
                    f"({refused})", code="no-trace", arm=self.arm)
            requests = self.series.requests(label)
            if not requests:
                raise ArmsRefusal(f"no trace: arm {self.arm!r} conversation {label!r} reached "
                                  f"no model request", code="no-trace", arm=self.arm)
            texts = [self.series.texts(request) for request in requests]
            kinds = []
            if any(FACT_PROPOSER_MARK in text for text in texts):
                kinds.append("facts")
            if any(CODE_MEMORY_PROPOSER_MARK in text for text in texts):
                kinds.append("code_memory")
            save = record.get("save") or {}
            sessions.append({
                "label": label,
                "session_id": session_id,
                "journal": journal,
                "requests": len(requests),
                "proposer_requests": sum(1 for text in texts
                                         if FACT_PROPOSER_MARK in text
                                         or CODE_MEMORY_PROPOSER_MARK in text),
                "proposer_kinds": kinds,
                "configuration": _effective(record, self.arm, label),
                "shared_proposals": ((save.get("injection") or {}).get("shared_proposals")),
                "usage_status": save.get("usage_status"),
                "injected_chars": save.get("injected_chars"),
                "cwd": (record.get("session") or {}).get("cwd") or "",
            })
        return {"sessions": sessions, "native_journals": len(sessions),
                "worker": "one container per conversation, the real Vibe CLI",
                "source": "native-export.json per session; journals under $VIBE_HOME"}

    def delivery(self, records):
        """What the model was actually given, per kind, from the provider's own request log.

        A delivery is not a configuration: a Fact is delivered when the Injected Block reached
        a model request, and Code Memory when its card did. `occurrences` counts the block inside
        that ONE request, which is how a second prefix would show up.
        """
        rendered = self.rendered()
        head = _head(rendered)
        know_head = _head(_code_memory_header())
        facts = {"rendered": rendered, "facts": self.injectable(), "head": head,
                 "sessions": [], "requests": []}
        code_memory = {"head": know_head, "cards": [], "sessions": [], "requests": [],
                     "tokens": 0}
        cards = set()
        for record in records:
            label = str(record.get("label") or "")
            save = record.get("save") or {}
            tokens = int(((save.get("code_memory") or {}).get("injected_tokens")) or 0)
            code_memory["tokens"] += tokens
            cards.update(((save.get("code_memory") or {}).get("injected_cards") or []))
            for index, request in enumerate(self.series.requests(label)):
                text = self.series.texts(request)
                if head and head in text:
                    facts["requests"].append({"label": label, "index": index,
                                              "occurrences": text.count(head),
                                              "text": text})
                    if label not in facts["sessions"]:
                        facts["sessions"].append(label)
                if know_head and know_head in text:
                    code_memory["requests"].append({"label": label, "index": index,
                                                  "occurrences": text.count(know_head),
                                                  "text": text})
                    if label not in code_memory["sessions"]:
                        code_memory["sessions"].append(label)
        code_memory["cards"] = sorted(cards)
        return {"facts": facts, "code_memory": code_memory}

    def rendered(self):
        """The Injected Block the plugin saved for the next session, verbatim (`injection.json`)."""
        store = self.series.store_dir()
        if not store:
            return ""
        document = _json(os.path.join(store, "injection.json")) or {}
        return str(document.get("rendered") or "")

    def injectable(self):
        """How many Facts the plugin's own saved state holds as injectable."""
        store = self.series.store_dir()
        if not store:
            return 0
        document = _json(os.path.join(store, "injection.json")) or {}
        facts = document.get("facts") or {}
        return sum(1 for value in facts.values()
                   if isinstance(value, dict) and value.get("inject"))

    def learning_sites(self, records):
        """The four host-side double-learning sites of §3.4, each shown OFF by a reading.

        `te_harness/__init__.py` imports `vibe`, `webbench` and `te_bench.code_memory_channel`
        eagerly, so "is the module loaded" says nothing about what RAN and is not used here.
        Every site is read off the run's own artifacts instead: what the host wrote (nothing),
        how far each mechanism's own clock advanced, and how many rows the ledger charged.
        """
        artifacts = _harness_artifacts(self.series)
        folded = len(export_mod.folded(self.pins, self.series.root, self.series.state_dir) or {})
        clock = _digest_clock(self.series)
        code_memory_sessions = _code_memory_sessions(self.series)
        rows = [record.get("save") or {} for record in records]
        cycles = sum(_is_proposer(row) for row in rows)
        charged = sum(1 for row in rows if _charge(row) > 0)
        container_repo = self.pins.repo
        elsewhere = [session["cwd"] for session in self.trace(records)["sessions"]
                     if session["cwd"] and session["cwd"] != container_repo]
        out = []
        for site in SITES:
            name = site["site"]
            if name == "facade.shared_proposer":
                # A harness proposer is a SECOND charge for the same tick: the shared call of
                # the combined arm is charged once, on one row (`facade.py:66`/`:160`).
                on = bool(artifacts) or charged > cycles
                evidence = (f"no harness task artifact under the Series ({len(artifacts)} of "
                            f"transcript.jsonl/run_config.json found); {cycles} proposer "
                            f"tick(s) charged on {charged} ledger row(s)")
            elif name == "code_memory_stage.fold":
                # The harness folds the task itself; a second fold advances a mechanism's own
                # clock twice for one conversation.
                clocks = {label: value for label, value in
                          (("micro-skills now", clock), ("Code Memory sessions", code_memory_sessions))
                          if value is not None}
                on = bool(artifacts) or any(value != folded for value in clocks.values())
                stated = ", ".join(f"{label}={value}" for label, value in clocks.items()) \
                    or "no mechanism folded this arm's tasks, so no clock to advance"
                evidence = (f"no harness task artifact ({len(artifacts)} found); each of this "
                            f"arm's own clocks advanced once per conversation "
                            f"({stated}, folded={folded})")
            elif name == "distiller.module_global_cadence":
                on = distiller.PROPOSE_EVERY != HOST_CADENCE_AT_IMPORT
                evidence = (f"the host process's distiller.PROPOSE_EVERY was "
                            f"{HOST_CADENCE_AT_IMPORT} when this module loaded and is "
                            f"{distiller.PROPOSE_EVERY} now: no host fold rebound it, and each "
                            f"container's fold rebinds only its own process")
            else:
                # A host invocation would run in a host directory and leave its own transcript
                # there; every conversation here ran in the container's checkout, recorded by
                # the plugin's own `session_state`.
                on = bool(elsewhere) or bool(artifacts)
                evidence = (f"every conversation's recorded cwd is the container's own checkout "
                            f"({container_repo}); {len(elsewhere)} session(s) ran elsewhere, "
                            f"{len(artifacts)} host transcript(s) written")
            out.append(dict(site, on=bool(on), evidence=evidence))
        return out


# ---- the four arms ------------------------------------------------------------------------
class Report:
    """The four arms' attestations, the report they are written in, and the gate that refuses."""

    def __init__(self, document, directory=""):
        self.document = document
        self.directory = directory
        self.paths = ("", "")

    @classmethod
    def run(cls, root=None, arms=FOUR_ARMS, *, pins=None, image=None, binary=None, checkout=None,
            seed=0, tasks=TASKS, repo_remote=REMOTE, ship=True, log=print):
        """Run each arm as its own Series, attest all four, and write the report.

        `root` is a directory the daemon can carry (design D5's mount probe): the default is
        `experiments/.native-runs/arms/<stamp>`, which git ignores. `ship=False` attests without
        writing, for a caller that reads `report.document` only.
        """
        from .pins import load_pins

        pins = pins or load_pins()
        root = os.path.abspath(root or os.path.join(_default_root(), _stamp()))
        os.makedirs(root, exist_ok=True)
        checkout = checkout or _fixture(root)
        runs = []
        for arm in arms:
            log(f"arm {arm}: launching its own Series under {os.path.join(root, arm)}")
            started = time.time()
            run = ArmRun.launch(os.path.join(root, arm), arm, tasks=tasks, checkout=checkout,
                                pins=pins, seed=seed, repo_remote=repo_remote, log=log)
            run.run(image=image, binary=binary, log=log)
            log(f"arm {arm}: {len(run.tasks)} conversations in {time.time() - started:.1f}s at "
                f"{run.series.root}")
            runs.append(run)
        document = {
            "schema": SCHEMA, "ticket": TICKET, "created": _stamp(), "root": root,
            "scenario": {"workload": SCENARIO, "tasks": list(tasks), "script": script_path(),
                         "one_conversation_per_task": True},
            "arms_order": list(arms), "cadence": int(PROPOSE_EVERY),
            "pins": {"base_image": pins.base_image, "vibe_channel": pins.vibe_channel,
                     "python": pins.python, "fingerprint": pins.fingerprint()},
            "basis": dict(BASIS),
            "arms": {run.arm: run.document() for run in runs},
        }
        report = cls(document, directory=os.path.join(root, "report"))
        if ship:
            report.write()
        return report

    # -- the files ------------------------------------------------------------------------
    @property
    def directory_or_default(self):
        return os.path.abspath(self.directory or os.path.join(_default_root(), _stamp()))

    def write(self, directory=None):
        """Refuse an incomplete attestation, then write `report.json` and `report.md`."""
        require_attested(self.document)
        target = os.path.abspath(directory or self.directory_or_default)
        os.makedirs(target, exist_ok=True)
        json_path = os.path.join(target, "report.json")
        text_path = os.path.join(target, "report.md")
        with open(json_path, "w", encoding="utf-8") as stream:
            json.dump(self.document, stream, indent=2, sort_keys=True)
            stream.write("\n")
        with open(text_path, "w", encoding="utf-8") as stream:
            stream.write(render(self.document))
        self.directory = target
        self.paths = (json_path, text_path)
        return self.paths


# ---- the cost, reconciled once ------------------------------------------------------------
def cost_of(records):
    """One arm's cost, from its native exports and the ledger rows they save.

    Reused, not re-derived: `plugin.accounting.summarize` is the one place the plugin's own
    numbers come from, and `accounting.overhead_total` / `ledger.overhead` the one definition of
    mechanism overhead. What this adds is the split the ticket asks for -- agent usage, proposer
    overhead, cache reads and writes apart, injections once each -- and the rule that an absent
    usage is `None` and never 0.
    """
    rows = [record.get("save") or {} for record in (records or [])]
    summary = accounting.summarize(rows)
    priced = summary["priced_sessions"]
    effective = summary["effective_tokens"] if rows and priced == len(rows) else None
    agent = {
        "sessions": len(rows),
        "priced_sessions": priced,
        "unpriced_sessions": len(rows) - priced,
        "input_tokens": _token_total(rows, "input_tokens"),
        "cache_read_input_tokens": _token_total(rows, "cache_read_input_tokens"),
        "cache_creation_input_tokens": _token_total(rows, "cache_creation_input_tokens"),
        "output_tokens": _token_total(rows, "output_tokens"),
        "effective_tokens": effective,
        "priced_by": sorted({row.get("priced_by") for row in rows if row.get("priced_by")}),
        "usage_status": _status_counts(rows),
        "fallback_sessions": summary["fallback_sessions"],
        "source": "the native export of each conversation (native-export.json `usage`), priced "
                  "by plugin.accounting.effective on the same basis as every results table",
    }
    charges = [_charge(row) for row in rows]
    stated = [row for row in rows if "optimizer_tokens" in (row.get("overhead") or {})]
    cycles = _ledger_cycles(rows)
    if stated:
        proposer_tokens = sum(float(((row.get("overhead") or {}).get("optimizer_tokens")) or 0)
                              for row in stated)
    else:
        proposer_tokens = None if cycles else 0
    proposer = {
        "cycles": cycles,
        "rows": sum(1 for charge in charges if charge > 0),
        "effective_tokens": proposer_tokens,
        "source": "the ledger's `overhead.optimizer_tokens`, charged once per tick by the fold "
                  "that made the call (the ONE shared call of a combined arm appears on one row)",
    }
    cards = set()
    block_rows = []
    for row in rows:
        if int(row.get("injected_chars") or 0) > 0:
            block_rows.append(row)
        cards.update(((row.get("code_memory") or {}).get("injected_cards") or []))
    injections = {
        "block_sessions": len(block_rows),
        "block_chars": sum(int(row.get("injected_chars") or 0) for row in block_rows),
        "code_memory_cards": len(cards),
        "cards": sorted(cards),
        "code_memory_tokens": sum(int(((row.get("code_memory") or {}).get("injected_tokens")) or 0)
                                for row in rows),
        "source": "the sessions' own records (`injected_chars`, `code_memory.injected_cards`), "
                  "deduplicated: a card delivered once is one card",
    }
    total = (None if effective is None or proposer_tokens is None
             else effective + proposer_tokens)
    return {
        "basis": dict(BASIS),
        "agent": agent,
        "proposer": proposer,
        "injections": injections,
        "total_effective_tokens": total,
        "accounting": dict(summary),
        "accounting_source": "tokeneconomizer.plugin.accounting.summarize over the ledger rows "
                             "this arm's conversations saved",
    }


def _token_total(rows, key):
    """A token field's total over the rows that state it, or None when none does."""
    values = [row.get(key) for row in rows if row.get(key) is not None]
    return sum(int(value) for value in values) if values else None


def _status_counts(rows):
    out = {}
    for row in rows:
        status = str(row.get("usage_status") or "absent")
        out[status] = out.get(status, 0) + 1
    return out


def _charge(row):
    injection = float(((row.get("injection") or {}).get("optimizer_tokens")) or 0)
    code_memory = float(((row.get("code_memory") or {}).get("optimizer_tokens")) or 0)
    return injection + code_memory


def _is_proposer(row):
    """Whether one ledger row records a proposer tick: a shared proposal, or a charge."""
    return "shared_proposals" in (row.get("injection") or {}) or _charge(row) > 0


def _ledger_cycles(rows):
    """How many rows record a proposer tick."""
    return sum(1 for row in rows if _is_proposer(row))


# ---- the gate -----------------------------------------------------------------------------
def require_attested(document):
    """Refuse a report whose arm has no configuration, no trace or no expected delivery.

    The ticket's own rule, and the reason `Report.write` cannot write an unprovable arm: what is
    missing is named, with the arm it is missing from. Called by `Report.write` before anything
    is written, and by any reader that wants the document to be provable.
    """
    arms = (document or {}).get("arms") or {}
    if not arms:
        raise ArmsRefusal("no arms: the report holds no arm to attest", code="no-arms")
    for name, arm in arms.items():
        # A Code Memory fold that died inside is NOT a refusal: #152 keeps the native fallback (the
        # session is folded anyway, on purpose) and says the experimental verdict is what reports
        # it. Refusing here would suppress the report that shows the error, so the gate stays
        # silent on it and `code_memory_fold.verdict` carries it instead -- `code-memory-fold-error`,
        # kept apart from `code-memory-fold-complete-no-proposal` (a legitimate silence).
        if not (arm.get("configuration") or {}).get("effective"):
            raise ArmsRefusal(
                f"{name}: no configuration -- the effective settings were not read back from "
                f"the container, so the arm's cadence is unknown", code="no-configuration",
                arm=name)
        if not (arm.get("trace") or {}).get("sessions"):
            raise ArmsRefusal(
                f"{name}: no trace -- the arm has no native conversation to attest",
                code="no-trace", arm=name)
        expected = list(DELIVERY.get(name) or ())
        if list(arm.get("expected_delivery") or ()) != expected:
            raise ArmsRefusal(
                f"{name}: no expectation -- the delivery this arm is supposed to produce is "
                f"missing or moved (document says {arm.get('expected_delivery')!r}, the arm "
                f"table says {expected!r})", code="no-expectation", arm=name)
        delivered = arm.get("delivered") or {}
        for kind in ("facts", "code_memory"):
            if bool(delivered.get(kind)) is not (kind in expected):
                raise ArmsRefusal(
                    f"{name}: no delivery -- this arm is supposed to deliver "
                    f"{', '.join(expected) or 'nothing'} and the run shows {kind} "
                    f"{'delivered' if delivered.get(kind) else 'not delivered'}",
                    code="no-delivery", arm=name)
        basis = (arm.get("cost") or {}).get("basis") or {}
        if basis.get("paid_measurement") is not False:
            raise ArmsRefusal(
                f"{name}: no basis -- a cost is stated without saying it is not a paid "
                f"measurement", code="no-basis", arm=name)
    return True


# ---- the readable rendering ---------------------------------------------------------------
def render(document):
    """The report as markdown: what each arm was configured with, and what it delivered."""
    document = document or {}
    lines = [f"# The four arms, attested (#{document.get('ticket') or TICKET})", ""]
    scenario = document.get("scenario") or {}
    lines += [f"Scenario: `{scenario.get('workload') or SCENARIO}` -- "
              f"{len(scenario.get('tasks') or TASKS)} tasks, one native conversation per task,",
              f"answered by `{scenario.get('script') or script_path()}`.", ""]
    pins = document.get("pins") or {}
    arms = document.get("arms") or {}
    records = [record for arm in arms.values() for record in (arm.get("records") or [])]
    versions = [(record.get("cli") or {}).get("version") for record in records]
    attested = [version for version in versions if version]
    if records and len(attested) == len(records):
        cli_evidence = ("CLI versions attested from the runs: "
                        + ", ".join(f"`{version}`" for version in sorted(set(attested))) + ".")
    elif attested:
        cli_evidence = "CLI version evidence is incomplete in these records."
    else:
        cli_evidence = "No per-run CLI version evidence is present in these records."
    lines += [f"Pins: `{pins.get('base_image', '')}`, Vibe channel {pins.get('vibe_channel', '')}, "
              f"python {pins.get('python', '')} (fingerprint `{str(pins.get('fingerprint'))[:16]}`). "
              f"{cli_evidence}",
              f"Benchmark cadence: {document.get('cadence', PROPOSE_EVERY)} "
              f"(`te_bench.mechanism_arms.PROPOSE_EVERY`).", ""]
    basis = document.get("basis") or BASIS
    lines += [f"> **Provider: {basis.get('provider')} — not a paid measurement.** "
              f"{basis.get('note')}", ""]

    lines += ["## Summary", "",
              "| arm | microskills | Code Memory | cadence | tasks | conversations | proposer cycles "
              "| tick at | delivered |",
              "|---|---|---|---|---|---|---|---|---|"]
    for name in document.get("arms_order") or list(arms):
        arm = arms.get(name) or {}
        effective = (arm.get("configuration") or {}).get("effective") or {}
        cadence = (arm.get("configuration") or {}).get("cadence") or {}
        counts = arm.get("counts") or {}
        delivered = arm.get("delivered") or {}
        kinds = ", ".join(kind for kind in ("facts", "code_memory") if delivered.get(kind)) or "none"
        lines.append(f"| `{name}` | {effective.get('microskills')} | {effective.get('code_memory')} "
                     f"| {cadence.get('effective')} | {counts.get('tasks')} "
                     f"| {counts.get('conversations')} | {counts.get('proposer_cycles')} "
                     f"| {counts.get('tick_positions')} | {kinds} |")
    lines += ["", "Three numbers, three records: tasks from the driver's own list, conversations "
                  "from `folded.json`, proposer cycles from the provider's `requests.jsonl`. "
                  "Configuring five does **not** promise calls on tasks 5, 10 and 15 — the native "
                  "scheduler counts finished conversations.", ""]

    for name in document.get("arms_order") or list(arms):
        arm = arms.get(name) or {}
        lines += [f"## `{name}`", ""]
        configuration = arm.get("configuration") or {}
        cadence = configuration.get("cadence") or {}
        lines += [f"- **effective configuration** (read back with `te config show` inside the "
                  f"container): `{json.dumps(configuration.get('effective') or {}, sort_keys=True)}`",
                  f"- **declared**: `{json.dumps(configuration.get('declared') or {}, sort_keys=True)}`",
                  f"- **cadence**: {cadence.get('effective')} "
                  f"({'written by this arm' if cadence.get('overridden_by_arm') else 'the product default, untouched'}), "
                  f"from `{cadence.get('source')}`",
                  f"- **agrees across sessions**: {configuration.get('agree_across_sessions')}"]
        counts = arm.get("counts") or {}
        lines += [f"- **counts**: {counts.get('tasks')} tasks, {counts.get('conversations')} "
                  f"finished conversations, {counts.get('proposer_cycles')} proposer cycles, tick "
                  f"at conversation {counts.get('tick_positions')}"]
        delivery = arm.get("delivery") or {}
        facts = delivery.get("facts") or {}
        code_memory = delivery.get("code_memory") or {}
        expected = arm.get("expected_delivery") or []
        lines += [f"- **expected delivery**: {', '.join(expected) or 'none'}; "
                  f"**delivered**: {', '.join(k for k in ('facts', 'code_memory') if (arm.get('delivered') or {}).get(k)) or 'none'}",
                  f"- **Facts**: {len(facts.get('sessions') or [])} session(s) "
                  f"{facts.get('sessions') or []}, {facts.get('facts')} injectable; block "
                  f"`{_head(facts.get('rendered')) or '(none)'}`",
                  f"- **Code Memory**: {len(code_memory.get('cards') or [])} card(s) "
                  f"{code_memory.get('cards') or []} in session(s) {code_memory.get('sessions') or []}",
                  _code_memory_fold_line(arm.get("code_memory_fold"))]
        cost = arm.get("cost") or {}
        agent = cost.get("agent") or {}
        proposer = cost.get("proposer") or {}
        injections = cost.get("injections") or {}
        lines += [f"- **agent usage**: input {agent.get('input_tokens')}, cache read "
                  f"{agent.get('cache_read_input_tokens')}, cache write "
                  f"{agent.get('cache_creation_input_tokens')}, output "
                  f"{agent.get('output_tokens')} -> effective "
                  f"{agent.get('effective_tokens')} over {agent.get('priced_sessions')}/"
                  f"{agent.get('sessions')} priced session(s)",
                  f"- **proposer overhead**: {proposer.get('effective_tokens')} effective "
                  f"token(s) over {proposer.get('rows')} row(s), {proposer.get('cycles')} cycle(s)",
                  f"- **injections**: Injected Block in {injections.get('block_sessions')} "
                  f"session(s) ({injections.get('block_chars')} chars), "
                  f"{injections.get('code_memory_cards')} Code Memory card(s) "
                  f"({injections.get('code_memory_tokens')} token(s))",
                  f"- **total effective tokens**: {cost.get('total_effective_tokens')} "
                  f"(**{basis.get('provider')} provider — not a paid measurement**)",
                  f"- **trace**: {len((arm.get('trace') or {}).get('sessions') or [])} native "
                  f"journal(s) under `$VIBE_HOME`", ""]

    lines += ["## One learner: the four host-side sites, off", "",
              "`benchmark.md` §3.4 names the four ways a host path could double up on the native "
              "plugin. Each is shown off by a reading, not by a claim:", "",
              "| site | where | on | evidence |", "|---|---|---|---|"]
    seen = {}
    for name in arms:
        for site in (arms[name].get("learning_sites") or []):
            seen.setdefault(site["site"], site)
    for shape in SITES:
        site = seen.get(shape["site"]) or dict(shape, on=None, evidence="")
        lines.append(f"| `{site.get('site')}` | `{site.get('where')}` | {site.get('on')} "
                     f"| {site.get('evidence') or ''} |")
    lines += ["", "What configuring five does and does not promise is stated per arm above: the "
                  "wrapper follows the plugin's own rule, and nothing in this harness schedules "
                  "a proposer call by task number.", ""]
    return "\n".join(lines)


# ---- small shared readings ----------------------------------------------------------------
def script_path(root=None):
    """The scenario's scripted provider: the caller's, the environment's, or the shipped one."""
    named = os.environ.get(SCRIPT_ENV) or ""
    if named:
        return os.path.abspath(named)
    base = root or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, SCRIPT)


def _effective(record, arm, label):
    """The effective settings `te config show` answered for one session of this arm."""
    document = record.get("plugin_config") or {}
    micro = document.get("microskills") or {}
    other = document.get("other") or {}
    if not micro or "code_memory" not in other:
        raise ArmsRefusal(
            f"no configuration: arm {arm!r} conversation {label!r} did not read the plugin's "
            f"settings back ({json.dumps(document)[:400]})", code="no-configuration", arm=arm)
    return {"microskills": micro.get("microskills"),
            "microskills_propose_every": micro.get("microskills_propose_every"),
            "code_memory": other.get("code_memory"),
            "vibe_sidecall": other.get("vibe_sidecall")}


def _require_agreement(arm, declared, env, effective):
    """Refuse a run whose hooks read something other than the arm's own configuration.

    `load_config`'s last word is the environment, so a value written into `<state>/config.json`
    can be overridden by a `TE_*` variable the caller set -- `session.NATIVE_SETTINGS` states
    `TE_CODE_MEMORY=on` for #140's lane. An arm that reports the profile it *asked* for while the
    hooks read another is the silent substitution of ADR-0006, and there is no honest report of
    it: the run is refused instead.
    """
    expected = dict(declared)
    if env.get("TE_CODE_MEMORY"):
        expected["code_memory"] = str(env["TE_CODE_MEMORY"]).strip().lower() in ("1", "true", "yes",
                                                                              "on")
    moved = {key: {"declared": value, "read": effective.get(key)}
             for key, value in expected.items() if effective.get(key) != value}
    if moved:
        raise ArmsRefusal(
            f"config-override: arm {arm!r}'s hooks read settings other than the ones it "
            f"declared ({json.dumps(moved, sort_keys=True)}); an arm that reports a profile it "
            f"did not run is the silent substitution ADR-0006 refuses", code="config-override",
            arm=arm)


def _cadence_source(arm):
    entry = table.ARMS.get(arm)
    if entry is None:
        return ""
    config = entry.cfg()
    if config.injection.enabled:
        return "te_bench.mechanism_arms.PROPOSE_EVERY (via this arm's InjectionConfig)"
    if config.code_memory.enabled:
        return "te_bench.mechanism_arms.PROPOSE_EVERY (via this arm's CodeMemoryConfig)"
    return "LiveConfig.microskills_propose_every (no cadence is written for this arm)"


def _product_default():
    """The product's own default cadence, read from the module that ships it."""
    from tokeneconomizer.plugin.config import LiveConfig

    return int(LiveConfig.microskills_propose_every)


def _code_memory_header():
    """Code Memory's delivery header, from the product (`code_memory.stage.CODE_MEMORY_HEADER`)."""
    from tokeneconomizer.code_memory.stage import CODE_MEMORY_HEADER as header

    return header


def _head(block):
    """The first line of a delivered block -- what a request is searched for."""
    for line in str(block or "").splitlines():
        if line.strip():
            return line
    return ""


def _fold_verdict(state):
    """One of four named outcomes for this arm's Code Memory fold (#152, AC3).

    `require_attested` refuses what an arm cannot prove; it does not refuse a fold that died
    inside, because `fold_locked` deliberately keeps going and marks the session folded anyway.
    The experimental verdict is what carries that, so the four cases are named and kept apart:

    * `code-memory-fold-error` -- a conversation folded Code Memory in error. Reported with its label
      and the error's own text, and never read as learning evidence;
    * `code-memory-fold-complete-no-proposal` -- folded, no error, and nothing proposed or admitted.
      A legitimate silence, which is NOT the case above;
    * `code-memory-fold-complete` -- folded, no error, and a proposal or an admission to show;
    * `code-memory-fold-absent` -- the arm folded no Code Memory at all (a baseline row carries no
      `code_memory` key), so it makes no claim and has nothing to report.

    Only `code-memory-fold-complete` is learning evidence, and even that is evidence about the fold,
    never about a model's value: the provider is scripted (#136).
    """
    state = state or {}
    sessions = int(state.get("sessions") or 0)
    errors = list(state.get("errors") or ())
    if not sessions:
        return {"code": "code-memory-fold-absent", "outcome": "not-folded",
                "learning_evidence": False,
                "detail": ("no conversation of this arm folded Code Memory: a baseline row carries"
                           " no Code Memory fold at all, so this arm claims none and reports no"
                           " error")}
    if errors:
        stated = "; ".join(f"{e.get('label')}: {e.get('error')}" for e in errors)
        return {"code": "code-memory-fold-error", "outcome": "error", "learning_evidence": False,
                "detail": (f"{len(errors)} of {sessions} conversation(s) folded Code Memory in"
                           f" error ({stated}) and the session was folded anyway: the native"
                           f" fallback is the product's and is kept, and this verdict is what"
                           f" reports it -- an errored fold is not a completed one and is NOT"
                           f" learning evidence")}
    proposed, admitted = state.get("proposed"), state.get("admitted")
    if not proposed and not admitted:
        stated = ("no row stated a Code Memory proposal or an admission"
                  if proposed is None and admitted is None else
                  f"admitted {admitted or 0} of {proposed or 0} proposed")
        return {"code": "code-memory-fold-complete-no-proposal",
                "outcome": "complete-no-proposal", "learning_evidence": False,
                "detail": (f"{sessions} conversation(s) folded Code Memory with no error, and"
                           f" {stated}: a legitimate silence, which is not the error above and"
                           f" not a delivery either")}
    return {"code": "code-memory-fold-complete", "outcome": "complete", "learning_evidence": True,
            "detail": (f"{sessions} conversation(s) folded Code Memory with no error, and the shared"
                       f" proposer recorded admitted {admitted} of {proposed} proposed")}


def _code_memory_fold_line(state):
    """One line of the report on the Code Memory fold itself, and the verdict that carries it.

    A folded session is not a Code Memory that learned: `fold_locked` marks the session folded
    whether or not the Code Memory step succeeded, so the report states which conversation failed
    inside and says so in words -- an error it reports is never read as learning.
    """
    state = state or {}
    verdict = state.get("verdict") or _fold_verdict(state)
    code = verdict["code"]
    if not state.get("sessions"):
        return f"- **Code Memory fold**: no conversation of this arm folded Code Memory (`{code}`)"
    errors = state.get("errors") or []
    line = (f"- **Code Memory fold**: {state['sessions']} conversation(s) folded it, "
            f"{len(errors)} in error -- verdict `{code}`")
    if errors:
        stated = "; ".join(f"{e.get('label')}: {e.get('error')}" for e in errors)
        return f"{line} ({stated}) -- an errored fold is NOT learning evidence"
    return line + (f"; admitted {state.get('admitted')} of {state.get('proposed')} proposed")


def _digest_clock(series):
    """The micro-skills digest clock (`manual_state`), or None when nothing folded one.

    `Distiller.update` advances it once per finished conversation; a second, host-side fold of
    the same conversation would advance it again, which is exactly site 2 of §3.4.
    """
    directory = os.path.join(series.store_dir() or "", "mechanisms", "manual_state")
    try:
        names = sorted(name for name in os.listdir(directory) if name.endswith(".json"))
    except OSError:
        return None
    if not names:
        return None
    document = _json(os.path.join(directory, names[0])) or {}
    now = document.get("now")
    return int(now) if isinstance(now, int) else None


def _code_memory_sessions(series):
    """How many conversations Code Memory's own digest holds, or None when it folded none."""
    directory = os.path.join(series.store_dir() or "", "mechanisms", "code_memory_state")
    try:
        names = sorted(name for name in os.listdir(directory) if name.endswith(".json"))
    except OSError:
        return None
    if not names:
        return None
    document = _json(os.path.join(directory, names[0])) or {}
    sessions = (document.get("digest") or {}).get("sessions")
    return len(sessions) if isinstance(sessions, list) else None


def _harness_artifacts(series):
    """What a HOST-side task run leaves in a Series: its transcript, its row, its run config.

    A native session leaves none of them -- the plugin's fold reads the CLI's unified journal
    inside its own container -- so one here would mean a host path drove or folded these tasks.
    """
    names = ("transcript.jsonl", "run_config.json", "row.json")
    found = []
    for base, _dirs, files in os.walk(series.root):
        for name in files:
            if name in names:
                found.append(os.path.join(base, name))
    return found


def _fixture(root):
    """The checkout every arm reads: two real modules, copied into each Series' own repo/."""
    directory = os.path.join(root, "fixture")
    os.makedirs(os.path.join(directory, "pkg"), exist_ok=True)
    files = {
        "pkg/alpha.py": ('"""Alpha: the module every conversation of this scenario reads."""\n'
                         "\n"
                         'ALPHA_LINE = "observed"\n'
                         "\n"
                         "\n"
                         "def describe():\n"
                         "    return ALPHA_LINE\n"),
        "pkg/beta.py": ('"""Beta: reports what alpha holds, without copying it."""\n'
                        "\n"
                        "from pkg.alpha import describe\n"
                        "\n"
                        "\n"
                        "def report():\n"
                        '    return "alpha holds: " + describe()\n'),
    }
    for name, text in files.items():
        path = os.path.join(directory, name)
        if not os.path.isfile(path):
            with open(path, "w", encoding="utf-8") as stream:
                stream.write(text)
    return directory


def _default_root():
    from .image import checkout_root

    return os.path.join(checkout_root(), "experiments", ".native-runs", "arms")


def _stamp():
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())


def _json(path):
    try:
        with open(path, encoding="utf-8") as stream:
            return json.load(stream)
    except (OSError, ValueError):
        return None


# Every arm the comparison runs must state the delivery it produces: a new arm with no entry is
# refused at import rather than reported as "delivered nothing, as expected" (design D8).
_unplaced = sorted(set(FOUR_ARMS) - set(DELIVERY))
if _unplaced:
    raise RuntimeError(f"no expected delivery is stated for {_unplaced}: every arm of "
                       f"FOUR_ARMS must say what it delivers")
