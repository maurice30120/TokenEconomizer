"""The attestation #121 asks for: what the plugin was validated against, and by which proof.

The mother spec lists what has to be shown -- the Vibe version and the pins, the five hook
events, the Injected Block at start, the Relevant Code Memory after a relevant read (ADR 0002),
discovery/import without duplication, `TE_DISABLE=1`, Toolprune with the native tool names,
fold, contract, save and delivery, the native transcript, complete and partial accounting and
unknown costs, no regression on the other hosts, and no trace rebuilt from stdout -- and a
report stating each one.

This module is that report's only writer, and it is built to refuse:

* every item names the **artifact** that states it or the **test node** that exercises it, and
  a path that moved makes the item `unproved` rather than silently still claimed;
* the two items this host cannot run are declared, not omitted: the plugin inside a container
  (`native-cycle`) and a real session against the latest stable CLI (`real-cli-session`) carry
  the producer each one lacks -- the pinned base image, and a real CLI run -- and `require_proved`
  refuses the report while any *required* item is unproved;
* nothing here starts a process, a container or a model. The figures it publishes are read from
  committed files (the pin set, the plugin's own pages, the attested Calculator manifest), so
  the fast contract tests stay runnable in CI without a Vibe installation.

Regenerate the page with::

    PYTHONPATH=experiments:. python3 -m te_harness.docker_native.attestation --write

The rendered bytes are compared to `docs/benchmark/vibe-plugin-validation-121/README.md` by
`experiments/tests/test_vibe_attestation_121.py`, so the page cannot say anything this tree no
longer proves.
"""
import json
import os
import re
import sys

from .image import HOOK_TYPES, hook_types_in
from .pins import NativeRefusal, load_pins

TICKET = 121
SCHEMA = 1
REPORT_NAME = "README.md"
REPORT_DIR = os.path.join("docs", "benchmark", "vibe-plugin-validation-121")

# The pages this attestation is read from, named once so a reader (and a test) can find them.
PINS_PATH = os.path.join("experiments", "docker", "pins.json")
PLUGIN_PAGE = os.path.join("plugin", "vibe", "README.md")
MANIFEST = os.path.join("docs", "benchmark", "vibe-20261206", "manifest.json")
RECONCILIATION = os.path.join("docs", "benchmark", "vibe-20261206-reconciliation.md")
HOOKS = os.path.join("plugin", "vibe", "ai.mistral.vibe", "hooks.toml")
MANIFEST_JSON = os.path.join("plugin", "vibe", "plugin.json")
GITIGNORE = ".gitignore"
QUALIFICATION = os.path.join("docs", "benchmark", "qualification-137", "validation.md")
ADR_0002 = os.path.join("docs", "adr", "0002-code-memory-only-where-a-mention-names-it.md")
EXPORT = os.path.join("experiments", "te_harness", "docker_native", "export.py")
FOLD = os.path.join("tokeneconomizer", "plugin", "fold.py")
ACCOUNTING = os.path.join("tokeneconomizer", "plugin", "accounting.py")
ARMS = os.path.join("experiments", "te_harness", "docker_native", "arms.py")
CONTRACT_PROBE = os.path.join("experiments", "docker", "scripts", "native_contract_probe.py")
STAGE = os.path.join("tokeneconomizer", "code_memory", "stage.py")
TOOL_NAMES = os.path.join("tokeneconomizer", "trace", "calls.py")
RUN_BOOK = os.path.join("experiments", "README.md")
WEBBENCH = os.path.join("experiments", "te_harness", "docker_native", "webbench.py")
VERSION_TEST = (os.path.join("experiments", "tests", "test_docker_webbench_lane.py"),
                "test_the_versions_come_from_what_ran_not_from_the_constant_that_was_asked_for")

HOOK_TEST = (os.path.join("tests", "test_vibe_hooks.py"),
             "test_captured_vibe_session_replays_all_five_events")
START_TEST = (os.path.join("tests", "test_vibe_hooks.py"),
              "test_vibe_start_injects_full_block_and_native_notice")
DISABLE_TEST = (os.path.join("tests", "test_vibe_hooks.py"),
                "test_captured_event_disabled_and_unknown_are_nonblocking")
BUILD_TEST = (os.path.join("tests", "test_vibe_hooks.py"), "test_vibe_build_produces_native_plugin")
NOTICE_TEST = (os.path.join("tests", "test_vibe_hooks.py"),
               "test_only_vibe_enables_the_short_code_memory_notice")
CODE_MEMORY_TEST = (os.path.join("tests", "test_code_memory_vibe.py"),
                    "test_a_mention_in_a_later_session_delivers_the_full_relevant_code_memory")
TOOLPRUNE_TEST = (os.path.join("tests", "test_vibe_history.py"),
                  "test_toolprune_cli_counts_qualified_calls_and_shows_recommendations")
TOOL_NAME_TEST = (os.path.join("tests", "test_vibe_tool_names.py"),
                  "test_the_loop_guard_reads_the_vibe_writes_as_an_edit_and_a_create")
CONTRACT_TEST = (os.path.join("tests", "test_code_memory_workflow.py"),
                 "test_the_code_memory_contract_calls_prompts_comments_and_results_untrusted")
OTHER_HOST_TEST = (os.path.join("tests", "test_live_hooks.py"),
                   "test_a_resumed_copilot_session_gets_back_the_facts_it_started_with")
FINALIZATION_TEST = (os.path.join("experiments", "tests", "test_native_finalization.py"),
                     "test_the_gate_returns_only_once_the_folds_last_write_has_landed")
FINALIZATION_CONTAINER_TEST = (
    os.path.join("experiments", "docker", "tests", "test_native_finalization.py"),
    "test_a_delayed_last_write_keeps_the_container_until_the_fold_has_finished")
TRACE_TEST = (os.path.join("experiments", "tests", "test_vibe_attestation_121.py"),
              "test_the_native_trace_is_the_cli_journal_and_never_a_stream_rebuilt_from_stdout")
FREE_TEST = (os.path.join("experiments", "tests", "test_vibe_attestation_121.py"),
             "test_the_attestation_runs_no_process_and_calls_no_model")


class AttestationRefusal(NativeRefusal):
    """The attestation cannot be published as it stands. `code` is stable and short."""

    code = "attestation"


# -- two readers, tested on text so a moved sentence is a failure and not a surprise --------
_EMITTED = re.compile(r"from the (\w+) events actually emitted by the (?:pinned )?CLI")
_COUNTS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}


def hook_types(hooks_toml):
    """The hook types a `hooks.toml` text registers: `image.hook_types_in`, re-exported."""
    return hook_types_in(hooks_toml)


def _root(root=None):
    """The checkout this module lives in: `experiments/te_harness/docker_native/` -> four up."""
    return root or os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))))


def _text(root, path):
    """A file's text, or None when it is not there -- the caller decides what that means."""
    try:
        with open(os.path.join(root, path), encoding="utf-8") as stream:
            return stream.read()
    except OSError:
        return None


def _json(root, path):
    text = _text(root, path)
    try:
        return json.loads(text) if text else None
    except ValueError:
        return None


def _proof(root, kind, path, node="", states=""):
    """One citation, resolved: a file this tree holds, and the test node defined in it."""
    entry = {"kind": kind, "path": path, "states": states}
    if node:
        entry["node"] = node
    text = _text(root, path)
    entry["present"] = bool(text is not None and (not node or f"def {node}(" in text))
    return entry


def _test(root, pair, states):
    return _proof(root, "test", pair[0], pair[1], states)


def _artifact(root, path, states):
    return _proof(root, "artifact", path, "", states)


def _doc(root, path, states):
    return _proof(root, "doc", path, "", states)


# -- the items, in the spec's own order ---------------------------------------------------
ITEMS = (
    "vibe-version",
    "hook-events",
    "injected-block",
    "relevant-code-memory",
    "discovery-import",
    "te-disable",
    "toolprune",
    "fold-save",
    "contract",
    "native-transcript",
    "accounting",
    "other-hosts",
    "raw-traces-out-of-git",
    "calculator-diagnostic",
    "native-cycle",
    "real-cli-session",
)

# Items a tree must be able to prove for the report to be publishable. The last two are
# declared instead: they are published with the producer each one lacks.
DECLARED = ("native-cycle", "real-cli-session")


def _calculator(root):
    """The Calculator corpus, as the committed manifest states it, term by term.

    Absent Traces and Unreached Tasks are not the same statement as a cost, and the two cost
    bases are kept apart: a report that summed them would publish a figure no artifact carries.
    """
    document = _json(root, MANIFEST)
    runs = {}
    for run in (document or {}).get("runs") or ():
        summary = run.get("summary") or ()
        runs[run.get("role")] = {
            "lines": len(run.get("lines") or ()),
            "absent_traces": sum(1 for line in run.get("lines") or ()
                                 if line.get("reason") == "unreached"),
            "unreached_tasks": sum(int(cell.get("n_unreached") or 0) for cell in summary),
            "valid_series_usd": sum(float((cell.get("valid_series_usd") or {}).get("total") or 0)
                                    for cell in summary),
            "total_known_spend_usd": sum(float((cell.get("total_known_usd") or {}).get("total")
                                               or 0) for cell in summary),
            "proposer_ticks": sum(int((cell.get("proposer") or {}).get("ticks") or 0)
                                  for cell in summary),
            "valid_rows": sum(int(cell.get("n_valid") or 0) for cell in summary),
            "tasks": sum(int(cell.get("n_tasks") or 0) for cell in summary),
            "arms": sorted(str(cell.get("arm")) for cell in summary),
        }
    return runs


def attest(root=None, pins=None):
    """Build the attestation from the tree. Reads files; starts nothing."""
    root = _root(root)
    pins = pins or load_pins(os.path.join(root, PINS_PATH))
    page = _text(root, PLUGIN_PAGE)

    items = []

    def item(identifier, claim, observed, evidence, gap=None):
        proven = not gap and bool(evidence) and all(p["present"] for p in evidence)
        if not evidence:
            gap = gap or "no proof is named"
        elif gap is None:
            gone = [p["path"] + (f"::{p['node']}" if p.get("node") else "")
                    for p in evidence if not p["present"]]
            if gone:
                gap = f"{', '.join(gone)} is not in this tree"
        items.append({"id": identifier, "claim": claim,
                      "required": identifier not in DECLARED, "proved": proven,
                      "observed": observed, "evidence": evidence,
                      "missing_producer": None if proven else (gap or "no proof is named")})

    # 1. the floating CLI channel and the pins ---------------------------------------
    if pins.vibe_channel != "latest":
        gap = f"{PINS_PATH} names {pins.vibe_channel!r} instead of the latest stable channel"
    elif "latest" not in (page or "").lower():
        gap = f"{PLUGIN_PAGE} no longer states that the harness follows the latest Vibe release"
    else:
        gap = None
    item("vibe-version",
         "The CLI follows the latest stable channel; each run attests the actual version from "
         "`vibe --version` and the installed plugin, never from a configured version pin.",
         {"channel": pins.vibe_channel,
          "version_source": "vibe --version in the run image and the installed plugin.json",
          "python": pins.python, "base_image": pins.base_image,
          "fingerprint": pins.fingerprint()},
         [_artifact(root, PINS_PATH, "the floating CLI channel and the remaining pins"),
          _doc(root, PLUGIN_PAGE, "the harness follows the latest stable Vibe release"),
          _artifact(root, WEBBENCH, "versions_of_run reads the binary and installed plugin"),
          _test(root, VERSION_TEST, "the run version comes from what ran, not from configuration")],
         gap)

    # 2. the five hook events ---------------------------------------------------------
    registered = list(hook_types(_text(root, HOOKS) or ""))
    emitted = _EMITTED.search(_text(root, QUALIFICATION) or "")
    emitted_count = _COUNTS.get(emitted.group(1).lower()) if emitted else None
    if registered != list(HOOK_TYPES):
        gap = (f"{HOOKS} registers {registered}, and the image requires {list(HOOK_TYPES)}")
    elif emitted_count is None:
        gap = f"{QUALIFICATION} no longer states how many events the CLI emitted"
    else:
        gap = None
    item("hook-events",
         "All five native hook events are registered, and the count the CLI was seen "
         "emitting is stated separately rather than read as five.",
         {"registered": registered, "declared_by_the_image": list(HOOK_TYPES),
          "emitted_by_the_cli": emitted_count, "emitted_source": QUALIFICATION},
         [_artifact(root, HOOKS, "the five hook types the plugin registers"),
          _doc(root, QUALIFICATION, "what the CLI actually emitted"),
          _test(root, HOOK_TEST, "real payloads of all five events reach the controller")], gap)

    # 3. the Injected Block at start --------------------------------------------------
    from tokeneconomizer.plugin import hosts

    host = hosts.HOSTS["vibe"]()
    item("injected-block",
         "A session start delivers the Injected Block through the hook output the CLI inserts "
         "into the first request.",
         {"native_event": "session_start",
          "context_field": "hook_specific_output.additional_context",
          "wire": host.context("SessionStart", "x"), "notice_field": "system_message"},
         [_test(root, START_TEST, "the block reaches additional_context at session start"),
          _test(root, HOOK_TEST, "the same, replayed from a captured native payload")],
         None if host.context("SessionStart", "x") else "the host delivers no context at start")

    # 4. Relevant Code Memory after a relevant read (ADR 0002) --------------------------
    notice = bool(host.code_memory_notice)
    item("relevant-code-memory",
         "Relevant Code Memory is given after a tool call that names the file or symbol it "
         "covers, on Vibe's own channel (ADR 0002).",
         {"rule": "after a tool call explicitly naming a covered file or symbol",
          "context_field": "hook_specific_output.additional_context",
          "short_notice": notice, "adr": ADR_0002},
         [_test(root, CODE_MEMORY_TEST, "a mention in a later session delivers the card"),
          _doc(root, ADR_0002, "the one delivery rule across hosts")],
         None if notice else "Vibe's short Code Memory notice is off, so delivery is silent")

    # 5. discovery/import without duplication -----------------------------------------
    manifest = _json(root, MANIFEST_JSON) or {}
    directory = os.path.join(root, os.path.dirname(HOOKS))
    try:
        hook_files = len([n for n in os.listdir(directory) if n.endswith(".toml")])
    except OSError:
        hook_files = 0
    skills = len(manifest.get("skills") or ())
    commands = len(manifest.get("commands") or ())
    if hook_files != 1 or len(registered) != len(HOOK_TYPES) or skills or commands:
        gap = (f"the native package declares {hook_files} hook file(s), { skills } skill(s) and "
               f"{commands} command(s): a second copy of the hooks would fire them twice")
    else:
        gap = None
    item("discovery-import",
         "The CLI discovers one native package, and it carries its hooks once: no skill or "
         "command imports a second copy of them.",
         {"name": manifest.get("name"), "hook_files": hook_files, "hooks": len(registered),
          "declared_skills": skills, "declared_commands": commands},
         [_artifact(root, MANIFEST_JSON, "the manifest Vibe reads on discovery"),
          _doc(root, PLUGIN_PAGE, "the native package is separate: Vibe imports no hooks from "
                                  "an imported Claude plugin"),
          _test(root, BUILD_TEST, "the built package carries the five hooks once")], gap)

    # 6. TE_DISABLE=1 -----------------------------------------------------------------
    item("te-disable",
         "`TE_DISABLE=1` turns every native event into a no-op that writes nothing.",
         {"env": {"TE_DISABLE": "1"}, "answer": {}, "writes_state": False},
         [_test(root, DISABLE_TEST, "a disabled event answers {} and creates no state"),
          _test(root, HOOK_TEST, "and no error is logged either")], None)

    # 7. Toolprune with the native tool names -----------------------------------------
    from tokeneconomizer.trace import calls as call_names

    item("toolprune",
         "Toolprune counts the CLI's own tool names, and the host namespace is stripped only "
         "where the mechanisms read the bare name.",
         {"namespaces": list(call_names.TOOL_NAMESPACES),
          "native_example": "file_system.read_file", "bare": ["bash", "edit", "read_file"],
          "proposition_example": "mcp.server.unused"},
         [_artifact(root, TOOL_NAMES, "the namespaced tool names and the bare ones they read as"),
          _test(root, TOOLPRUNE_TEST, "the CLI counts native calls and proposes an unused tool"),
          _test(root, TOOL_NAME_TEST, "the loop guard reads two Vibe writes it did not know")],
         None if call_names.TOOL_NAMESPACES else "no host namespace is stripped")

    # 8. fold, save and delivery ------------------------------------------------------
    from tokeneconomizer.plugin.config import LiveConfig

    from .session import ARRIVALS

    default = LiveConfig().microskills_propose_every
    item("fold-save",
         "The fold finalises a conversation, saves a ledger row with usage, and the gate waits "
         "for its last write; the product default of three finished conversations is untouched.",
         {"product_default_conversations": default, "arrivals": list(ARRIVALS),
          "save": "ledger.jsonl", "benchmark_cadence": "te_bench.mechanism_arms.PROPOSE_EVERY"},
         [_artifact(root, FOLD, "the write order: ledger row, folded.json, then the session flag"),
          _test(root, FINALIZATION_TEST, "the gate does not settle before the last write")],
         None if default == 3 and list(ARRIVALS) == ["fold", "save", "export", "session"]
         else f"the product default moved to {default} or the arrivals changed")

    # 9. the Code Memory contract -------------------------------------------------------
    item("contract",
         "Delivery walks a Code Memory Contract evaluated on the code the task presents, never "
         "on a copy.",
         {"probe": CONTRACT_PROBE, "predicate": f"{STAGE}::CodeMemory.contract_valid"},
         [_artifact(root, CONTRACT_PROBE, "the probe that reads the contracts in the container"),
          _artifact(root, STAGE, "the predicate the delivery seam walks"),
          _test(root, CONTRACT_TEST, "a contract is evaluated on the cited root alone")], None)

    # 10. the native transcript -------------------------------------------------------
    item("native-transcript",
         "The trace is the CLI's own unified journal, resolved through the plugin's record; a "
         "missing journal is a refusal, and nothing is rebuilt from stdout.",
         {"resolved_from": "sessions/<session_id>.json -> transcript",
          "refusal": "no-native-trace", "reads_a_process": False},
         [_artifact(root, EXPORT, "the trace comes from the record, and the module has no process"),
          _test(root, TRACE_TEST, "no subprocess import, and a gap is refused")], None)

    # 11. complete and partial accounting, unknown costs ------------------------------
    from .arms import cost_of

    unknown = cost_of([{"save": {}}])
    known = cost_of([{"save": {"input_tokens": 10, "output_tokens": 2, "effective_tokens": 12.5}}])
    item("accounting",
         "Complete and partial accounting stay apart, and a cost nobody stated is published as "
         "unknown: an absent usage is None, never zero.",
         {"unknown_effective_tokens": unknown["agent"]["effective_tokens"],
          "unknown_total": unknown["total_effective_tokens"],
          "known_effective_tokens": known["agent"]["effective_tokens"],
          "known_total": known["total_effective_tokens"]},
         [_artifact(root, ACCOUNTING, "the one place the plugin's own numbers come from"),
          _artifact(root, ARMS, "cost_of: an absent usage is None and never 0"),
          _doc(root, PLUGIN_PAGE, "native usage is complete, partial or absent; the dollar "
                                  "cost stays unknown")],
         None if unknown["total_effective_tokens"] is None else "an absent usage was published")

    # 12. no regression on the other hosts --------------------------------------------
    item("other-hosts",
         "The native package is one adapter over the shared dispatcher: every other host keeps "
         "its own contract, and only Vibe turns the short Code Memory notice on.",
         {"hosts": sorted(hosts.HOSTS), "short_notice_hosts": ["vibe"]},
         [_test(root, OTHER_HOST_TEST, "another host still gets its own facts back on resume"),
          _test(root, NOTICE_TEST, "Vibe alone enables the notice, every other host is off")], None)

    # 13. raw traces stay out of git --------------------------------------------------
    ignore = _text(root, GITIGNORE) or ""
    pattern = "experiments/.native-runs/"
    item("raw-traces-out-of-git",
         "Raw traces, transcripts and run outputs stay outside git: this page carries no "
         "transcript, only the counts and the paths a reader can check.",
         {"pattern": pattern, "quoted_transcript": False},
         [_artifact(root, GITIGNORE, "the run root is excluded")],
         None if pattern in ignore else f"{GITIGNORE} no longer excludes {pattern}")

    # 14. the Calculator corpus stays a diagnostic ------------------------------------
    runs = _calculator(root)
    if len(runs) != 2 or not all(r.get("lines") for r in runs.values()):
        gap = f"{MANIFEST} states no readable reference and diagnostic run"
    else:
        gap = None
    item("calculator-diagnostic",
         "The Calculator corpus is a diagnostic: Absent Traces, Valid Series, Total Known Spend "
         "and Unreached Tasks are kept apart, and no value verdict follows from it.",
         {"runs": runs, "value_verdict": False, "reconciliation": RECONCILIATION},
         [_artifact(root, MANIFEST, "the attested counters and tables of both runs"),
          _doc(root, RECONCILIATION, "what the corpus does and does not support")], gap)

    # 15/16. what this host cannot run, published with the producer each one lacks -----
    item("native-cycle",
         "A real A/B inter-container cycle was run: one container learns, a second is given it "
         "in a model request.",
         {"stub": "experiments/tests/test_native_finalization.py",
          "container_case": FINALIZATION_CONTAINER_TEST[0]},
         [_test(root, FINALIZATION_TEST, "the window is reproduced on the host, no daemon"),
          _test(root, FINALIZATION_CONTAINER_TEST, "the container case, not run here")],
         f"no built image of this lane: {PINS_PATH}'s pinned base is not on this daemon and "
         f"a new image cannot be pulled here, so no container ran")
    item("real-cli-session",
         "A native session can run against the latest stable CLI and record the version that "
         "actually answered.",
         {"channel": pins.vibe_channel, "harness": os.path.join("scripts", "vibe_harness.py")},
         [_doc(root, PLUGIN_PAGE, "the harness command and its latest-stable channel"),
          _artifact(root, os.path.join("scripts", "vibe_harness.py"),
                    "the harness the page documents"),
          _test(root, VERSION_TEST, "the version evidence comes from the CLI that ran")],
         "no real CLI session is started by this offline attestation: run "
         "scripts/vibe_harness.py with the latest stable CLI and retain its version export")

    document = {
        "schema": SCHEMA, "ticket": TICKET,
        "pins": {"base_image": pins.base_image, "python": pins.python,
                 "vibe_channel": pins.vibe_channel, "fingerprint": pins.fingerprint()},
        "basis": {"paid_measurement": False, "vibe_install": False, "docker": False,
                  "provider_calls": 0,
                  "note": "read from committed files only: no provider, no container and no "
                          "CLI were started, so nothing here is a paid measurement"},
        "items": items,
        "proved": sum(1 for i in items if i["proved"]),
        "unproved": [i["id"] for i in items if not i["proved"]],
    }
    return document


def require_proved(document):
    """Refuse a document that publishes a required item it cannot prove.

    A `proved: true` flag is not a proof: the evidence is read, and an item with none is
    refused whatever it says about itself. A declared item (`required: false`) may be unproved
    only while it names the producer it lacks.
    """
    items = (document or {}).get("items") or []
    if not items:
        raise AttestationRefusal("no items: the attestation holds nothing to publish",
                                 code="no-items")
    for item in items:
        identifier = item.get("id") or "?"
        if item.get("proved") and not item.get("evidence"):
            raise AttestationRefusal(f"{identifier}: a claim with no proof -- nothing in this "
                                     f"tree states it", code="unproved")
        if item.get("proved"):
            continue
        missing = item.get("missing_producer")
        if not item.get("required"):
            if not missing:
                raise AttestationRefusal(
                    f"{identifier}: declared as unproved without naming the producer it lacks",
                    code="unproved")
            continue
        raise AttestationRefusal(
            f"{identifier}: no proof -- {missing or 'no proof is named'}; a required item of "
            f"#{TICKET} cannot be published unproved", code="unproved")
    return True


def _usd(value):
    return f"{value:.6f}"


def _render_item(item):
    observed = json.dumps(item["observed"], sort_keys=True)
    lines = [f"### `{item['id']}`", "",
             f"**Claim.** {item['claim']}", "",
             f"**Observed.** `{observed}`", "",
             "**Proof.** " + ", ".join(
                 f"`{p['path']}{'::' + p['node'] if p.get('node') else ''}`"
                 f" ({p['kind']}: {p['states']})" for p in item["evidence"]), ""]
    if not item["proved"]:
        lines += [f"**Not proved.** {item['missing_producer']}", ""]
    return lines


def render(document):
    """The report, as markdown. Byte-stable: no stamp, no wall clock, no run id."""
    document = document or {}
    pins = document.get("pins") or {}
    basis = document.get("basis") or {}
    items = document.get("items") or []
    unproved = [i for i in items if not i["proved"]]

    lines = [f"# The native Vibe plugin, attested (#{document.get('ticket') or TICKET})", "",
             "What the TokenEconomizer plugin for Vibe was validated against, and the artifact "
             "that states each claim. Every line below is generated by "
             "`experiments/te_harness/docker_native/attestation.py` from files committed in this "
             "tree; regenerate it with", "",
             "```bash",
             "PYTHONPATH=experiments:. python3 -m te_harness.docker_native.attestation --write",
             "```", "",
             "| | |", "|---|---|",
             f"| CLI channel | `{pins.get('vibe_channel', '')}`; version attested from each run |",
             f"| Interpreter | python `{pins.get('python', '')}` |",
             f"| Base image | `{pins.get('base_image', '')}` |",
             f"| Pin fingerprint | `{pins.get('fingerprint', '')}` |",
             f"| Items proved | {document.get('proved', 0)} of {len(items)} |",
             ""]

    lines += ["## Basis, and what this is not", "",
              f"- **No paid measurement.** A provider call count of "
              f"{basis.get('provider_calls', 0)}: "
              "nothing here starts a model, so no tariff, quality or saving follows from it.",
              "- **No Vibe installation and no Docker daemon.** The items below are read from "
              "committed files and from test nodes, so these contract tests run in CI on a host "
              "with neither.",
              "- **Not the comparative benchmark.** The plugin's integration proof is its own "
              "lane (#121/#152); the comparison runs without a plugin (#154).",
              "- **No change to the product.** The default of three finished conversations, the "
              "proofs, admission, the locks and the native proposer are read here, never set: "
              "building this page writes no configuration and no state file.",
              "- **Raw traces stay out of git.** No transcript, prompt or model reply is quoted "
              "here; the run root is excluded by `.gitignore`.", ""]

    lines += ["## The items", "",
              "| # | item | required | status |", "|---|---|---|---|"]
    for index, item in enumerate(items, 1):
        lines.append(f"| {index} | `{item['id']}` | {'yes' if item['required'] else 'no'} | "
                     f"{'proved' if item['proved'] else 'not proved'} |")
    lines.append("")
    for item in items:
        lines += _render_item(item)

    lines += ["## What is not proved here", "",
              f"{len(unproved)} of {len(items)} item(s) are declared rather than proved, and each "
              "one names the producer it lacks. They are not zeros and they are not passes:", ""]
    for item in unproved:
        lines.append(f"- `{item['id']}`: {item['missing_producer']}")
    lines += ["",
              "A fold that finalises is not a Code Memory that learned, and a stubbed window is "
              "not a container cycle. Both statements are what "
              "`docs/benchmark/qualification-137/validation.md` and "
              "`experiments/README.md` already say about this lane.", ""]

    diagnostic = next((i for i in items if i["id"] == "calculator-diagnostic"), None)
    runs = (diagnostic or {}).get("observed", {}).get("runs") or {}
    lines += ["## The Calculator corpus, kept as a diagnostic", "",
              "The two committed runs of the December 2026 Vibe replay, term by term. Absent "
              "Traces are the lines whose stream never reached the task: they are neither "
              "evaluated tasks nor zero-cost measurements. Valid Series sums the reached, "
              "graded, usage-complete rows and is the only figure two arms are comparable on. "
              "Total Known Spend sums every trial on disk, the trials whose usage is a lower "
              "bound included. Unreached Tasks is the count the run's own summary states.", "",
              "| run | lines | Absent Traces | Valid Series (USD) | Total Known Spend (USD) | "
              "Unreached Tasks | proposer ticks |",
              "|---|---|---|---|---|---|---|"]
    for role in sorted(runs):
        run = runs[role]
        lines.append(f"| {role} | {run['lines']} | {run['absent_traces']} | "
                     f"{_usd(run['valid_series_usd'])} | {_usd(run['total_known_spend_usd'])} | "
                     f"{run['unreached_tasks']} | {run['proposer_ticks']} |")
    lines += ["",
              "**No value verdict follows from this corpus.** It is a single-file project, its "
              "runs are smoke and diagnostic runs, and `calculator` is the workload #136 names "
              "as not representative of Code Memory's value. The two figures the ticket quotes "
              "for it -- an estimated `0.713719 USD` and `16 proposals` -- are not carried by "
              "either run's artifacts; `docs/benchmark/vibe-20261206-reconciliation.md` records "
              "what the attested counters do carry, and this page does not repeat the ticket's "
              "numbers as if they were measured.", "",
              "`#152`'s fold finalisation is the barrier item `fold-save`: the gate waits for "
              "the fold's last write, and an errored Code Memory fold is refused as learning "
              "evidence rather than reported as a Code Memory that learned.", ""]

    lines += ["## What an item's status means", "",
              "- **proved**: every cited artifact is in this tree and every cited test node is "
              "defined in the file that holds it. A path that moved makes the item unproved, "
              "and `require_proved` refuses to publish the report.",
              "- **not proved**: the item names what it would need. Nothing is filled in, and "
              "no missing figure is reported as zero.", ""]
    return "\n".join(lines)


def write(directory=None, root=None, pins=None):
    """Write the report, after `require_proved` -- an unprovable attestation writes nothing."""
    document = attest(root=root, pins=pins)
    require_proved(document)
    target = directory or os.path.join(_root(root), REPORT_DIR)
    os.makedirs(target, exist_ok=True)
    path = os.path.join(target, REPORT_NAME)
    with open(path, "w", encoding="utf-8") as stream:
        stream.write(render(document))
    return path


def main(argv=None):
    """`--write [DIR]` writes the page; `--json` prints the attestation itself."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--json" in argv:
        document = attest()
        require_proved(document)
        json.dump(document, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
        return 0
    if "--write" in argv:
        argv.remove("--write")
        path = write(argv[0] if argv else None)
        print(path)
        return 0
    print(__doc__)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
