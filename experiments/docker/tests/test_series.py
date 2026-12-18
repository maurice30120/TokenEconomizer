"""Series identity, resume and isolation (#141, design D3).

The Docker-only suite, as #140's is: these tests are never collected by
`python -m pytest -q`, and the launcher fails rather than skipping when a
prerequisite is missing. The last two launch real containers -- the A/B the
ticket asks for -- and the rest are the Series' own contract: its run
directories, its refusals, and the inputs the agent can and cannot see.
"""
import json
import os
from pathlib import Path
import re

import pytest

from tokeneconomizer.code_memory.proof import symbol_proof
from tokeneconomizer.code_memory.stage import CODE_MEMORY_HEADER
from tests.test_code_memory_proof import SIX_FIELDS  # the shared test-owned six-field literal (#247)

pytestmark = pytest.mark.docker_native

HERE = os.path.dirname(os.path.abspath(__file__))
EXPERIMENTS = os.path.dirname(os.path.dirname(HERE))
SCRIPT = os.path.join(EXPERIMENTS, "docker", "scripts", "native_series.py")
WORKLOAD = "read-the-alpha-module"
REMOTE = "https://example.invalid/te/native-series.git"
PROMPT = "Read pkg/alpha.py and tell me what it holds"

# The plugin's own words for each kind of request (`code_memory/distiller.py`,
# `microskills/distiller.py`), and the header the delivery block opens with.
PROPOSER_MARK = "Mine repository-specific Code Memory"
BLOCK_HEAD = CODE_MEMORY_HEADER
# Part of the claim the scripted proposer makes, and nothing else in the run says it.
CLAIM_MARK = "describe() returns the value supplied by alpha_value()"

ALPHA = ('"""Alpha: the module every session of this Series reads."""\n'
         '\n'
         'def alpha_value():\n'
         '    return "observed"\n'
         '\n'
         '\n'
         'def describe():\n'
         '    return alpha_value()\n')
BETA = ('"""Beta: reports what alpha holds, without copying it."""\n'
        '\n'
        'from pkg.alpha import describe\n'
        '\n'
        '\n'
        'def report():\n'
        '    return "alpha holds: " + describe()\n')


def _launch(root, **kwargs):
    from te_harness.docker_native import Series

    options = dict(workload=WORKLOAD, agent="vibe", model="fake", arm="code-memory-only",
                   seed=0, repo_remote=REMOTE)
    options.update(kwargs)
    return Series.launch(root, **options)


def _checkout(root):
    """The fixture code the sessions read: a real module, copied into the Series' repo/.

    It lives outside every directory the Series mounts, so it is never an input the agent
    can read -- only the copy inside the Series' own `repo/` is.
    """
    directory = os.path.join(str(root), "fixture")
    os.makedirs(os.path.join(directory, "pkg"), exist_ok=True)
    with open(os.path.join(directory, "pkg", "alpha.py"), "w", encoding="utf-8") as stream:
        stream.write(ALPHA)
    with open(os.path.join(directory, "pkg", "beta.py"), "w", encoding="utf-8") as stream:
        stream.write(BETA)
    return directory


def _fingerprint(series, proof):
    """Compare declaration hashes across hosts. The container checks its own parser versions."""
    path = proof["path"]
    observed = (Path(series.repo_dir) / path).read_bytes()
    return symbol_proof(series.repo_dir, path, observed, proof["symbol"])["sha256"]


def _proposer_labels(series):
    """Which sessions' request logs carry the paid proposer's own prompt."""
    return sorted(label for label in series.evidence_files()
                  if any(PROPOSER_MARK in series.texts(request)
                         for request in series.requests(label)))


def _blocks(series, label):
    """Which of one session's requests carried a Code Memory block."""
    return [index for index, request in enumerate(series.requests(label))
            if BLOCK_HEAD in series.texts(request)]


# -- the Series' own contract (no container) ------------------------------------------------
def test_an_independent_launch_gets_a_fresh_run_id_and_fresh_state(tmp_path):
    """AC4: two launches with identical workload/agent/model/arm/seed are two Series."""
    first = _launch(str(tmp_path))
    second = _launch(str(tmp_path))

    assert first.run_id != second.run_id, (first.run_id, second.run_id)
    assert os.path.dirname(first.root) == os.path.dirname(second.root)
    for path in (first.state_dir, second.state_dir, first.vibe_dir, second.vibe_dir,
                 first.repo_dir, second.exports_dir, first.requests_path):
        assert os.path.exists(path), path
    assert first.root != second.root
    for series in (first, second):
        # Fresh state is state nothing has learned in: the Series writes its configuration
        # there, and no repository store exists until a session folds.
        assert not os.path.exists(os.path.join(series.state_dir, "repos")), series.state_dir
    assert os.listdir(first.sessions_dir) == [] and os.listdir(first.exports_dir) == []
    assert os.path.isfile(first.series_path) and os.path.isfile(second.series_path)

    document = json.loads(open(first.series_path, encoding="utf-8").read())
    assert document["run_id"] == first.run_id
    assert document["ticket"] == 141
    assert document["identity"]["workload"] == WORKLOAD
    assert document["identity"]["arm"] == "code-memory-only"
    assert document["identity"]["versions"]["vibe_channel"] == "latest"
    # The benchmark cadence, not a lowered one (design D7): five, the arms' own number.
    assert document["identity"]["configuration"]["microskills_propose_every"] == 5
    assert "TE_PROPOSE_EVERY" not in open(os.path.join(first.state_dir, "config.json")).read()
    assert document["identity_fingerprint"] == first.identity.fingerprint()


def test_resume_keeps_first_preflight_even_after_failed_task(tmp_path):
    from te_harness.docker_native.series import SeriesRefusal

    first = _launch(str(tmp_path))
    first.check_cli_version("vibe 3.2.1 (build 12)")
    resumed = _launch(str(tmp_path), resume=first.run_id)
    resumed.check_cli_version("vibe 3.2.1 (build 13)")
    with pytest.raises(SeriesRefusal, match="cli-version-drift"):
        resumed.check_cli_version("vibe 3.3.0")
    assert resumed.document["cli_version"] == "vibe 3.2.1"
    assert "cli_version" not in _launch(str(tmp_path)).document


def test_resume_checks_archived_cli_before_rebuilding(tmp_path):
    from te_harness.docker_native.series import SeriesRefusal

    first = _launch(str(tmp_path))
    first.document["sessions"] = [{"label": "01"}]
    first.save()
    archive = Path(first.exports_dir) / "01" / "native-export.json"
    archive.parent.mkdir()
    with pytest.raises(SeriesRefusal, match="no-version"):
        _launch(str(tmp_path), resume=first.run_id)
    archive.write_text(json.dumps({"cli": {"version": "vibe 3.2.1 (build 1)"}}))
    resumed = _launch(str(tmp_path), resume=first.run_id)
    assert resumed.document["cli_version"] == "vibe 3.2.1"
    resumed.save()
    archive.write_text(json.dumps({"cli": {"version": "vibe 3.3.0"}}))
    with pytest.raises(SeriesRefusal, match="cli-version-drift"):
        _launch(str(tmp_path), resume=first.run_id)


def test_resume_of_the_named_run_continues_it(tmp_path):
    first = _launch(str(tmp_path))
    again = _launch(str(tmp_path), resume=first.run_id)

    assert again.run_id == first.run_id
    assert again.root == first.root
    assert again.state_dir == first.state_dir
    assert again.identity.fingerprint() == first.identity.fingerprint()


@pytest.mark.parametrize("field,change", [
    ("workload", {"workload": "another-workload"}),
    ("agent", {"agent": "claude"}),
    ("model", {"model": "another-model"}),
    ("arm", {"arm": "baseline"}),
    ("seed", {"seed": 7}),
    ("versions", {"pins": "other-version"}),      # a changed pin set, applied below
    ("configuration", {"propose_every": 3}),
])
def test_resume_refuses_any_divergence_naming_the_field(tmp_path, field, change):
    """AC5: workload, agent, model, arm, seed, versions or configuration divergence refuses."""
    from te_harness.docker_native import NativeRefusal, Series, load_pins

    first = _launch(str(tmp_path))
    options = dict(workload=WORKLOAD, agent="vibe", model="fake", arm="code-memory-only", seed=0,
                   repo_remote=REMOTE)
    options.update(change)
    if options.get("pins") == "other-version":
        options["pins"] = load_pins().with_version(python="3.13")
    options["resume"] = first.run_id
    before = sorted(os.listdir(first.root))

    with pytest.raises(NativeRefusal) as found:
        Series.launch(str(tmp_path), **options)
    assert found.value.code == "series-diverged", found.value
    assert getattr(found.value, "field", "") == field, (found.value.field, str(found.value))
    assert field in str(found.value), str(found.value)
    # A refused resume wrote nothing: the Series it named is untouched.
    assert sorted(os.listdir(first.root)) == before


def test_resume_of_an_unknown_run_is_refused(tmp_path):
    from te_harness.docker_native import NativeRefusal, Series

    with pytest.raises(NativeRefusal) as found:
        Series.launch(str(tmp_path), resume="no-such-series", workload=WORKLOAD,
                      repo_remote=REMOTE)
    assert found.value.code == "no-series", found.value


def test_the_default_run_root_is_ignored_by_git(tmp_path):
    """AC6: states and traces stay out of git -- the root the README names is ignored.

    A launch with no root uses `experiments/.native-runs`, inside the checkout; git must
    ignore it, or a Series' state, its journals and its exports would be committable.
    """
    import subprocess

    from te_harness.docker_native import cleanup
    from te_harness.docker_native.image import checkout_root

    series = _launch(None, checkout=_checkout(tmp_path))
    try:
        assert str(series.root).startswith(checkout_root()), series.root
        done = subprocess.run(["git", "-C", checkout_root(), "check-ignore", "-q", series.root],
                              capture_output=True, text=True)
        assert done.returncode == 0, (done.stdout, done.stderr, series.root)
    finally:
        cleanup(os.path.dirname(series.root))


def test_native_rebuild_after_resume_keeps_the_release(pins, image, series_root, tmp_path,
                                                       docker_bin, monkeypatch):
    from te_harness.docker_native.series import SeriesRefusal
    from te_harness.docker_native.session import stable_cli_core

    first = _launch(series_root, checkout=_checkout(tmp_path), pins=pins)
    export = first.run_session(PROMPT, script=SCRIPT, image=image, binary=docker_bin)
    expected = stable_cli_core(export.cli_version)
    resumed = _launch(series_root, pins=pins, resume=first.run_id)
    assert resumed.document["cli_version"] == expected
    second = resumed.run_session(PROMPT, script=SCRIPT, binary=docker_bin)
    assert stable_cli_core(second.cli_version) == expected

    session = resumed.session(PROMPT, script=SCRIPT, binary=docker_bin)
    monkeypatch.setattr(session, "read_cli_version", lambda: "vibe 0.0.0")
    monkeypatch.setattr(session, "_run_cli", lambda: pytest.fail("ran despite CLI drift"))
    with pytest.raises(SeriesRefusal, match="cli-version-drift"):
        session.run()


# -- the A/B --------------------------------------------------------------------------------
def test_a_learns_natively_and_b_delivers_the_relevant_code_memory(pins, image, series_root,
                                                                tmp_path, docker_bin):
    """AC1-AC3: A learns on a real read at the benchmark cadence; B is given it back.

    A is five finished native conversations -- the arms' cadence, read back from the
    configuration the hooks actually used -- and the proposer ticks on the fourth fold,
    which is the plugin's own rule (`Distiller.update`: one tick per `PROPOSE_EVERY`
    finished sessions, the first after `PROPOSE_EVERY - 1`). B is a distinct container of
    the same Series, in the same native repository identity; the block it receives is
    asserted in the provider's own `requests.jsonl`, never in a harness log.
    """
    series = _launch(series_root, checkout=_checkout(tmp_path), pins=pins)
    series.prepare(image=image, binary=docker_bin)
    labels, exports = [], []

    def run(label):
        exports.append(series.run_session(PROMPT, script=SCRIPT, label=label, image=image,
                                          binary=docker_bin))
        labels.append(label)
        return exports[-1]

    # -- AC1: five real conversations at the benchmark cadence, nothing pre-filled ---------
    for label in ("01", "02", "03"):
        config = run(label).as_dict()["plugin_config"]
        assert config["microskills"]["microskills_propose_every"] == 5, config
        assert config["microskills"]["microskills"] == "distiller", config
        assert config["other"]["code_memory"] is True, config
        assert config["other"]["vibe_sidecall"] is True, config
        assert _proposer_labels(series) == [], "the proposer ticked before its cadence"
    assert series.stock() == [], "the stock was not empty before the proposer ran"

    # The fourth finished conversation is the plugin's own first tick (`Distiller.update`:
    # one tick per PROPOSE_EVERY finished sessions), not a benchmark schedule.
    run("04")
    learned = series.stock()
    assert len(learned) == 1 and learned[0]["state"] == "ACTIVE", learned
    assert _proposer_labels(series) == ["04"], _proposer_labels(series)

    # The fifth finishes and changes nothing: the Code Memory is what the one tick admitted.
    run("05")
    assert _proposer_labels(series) == ["04"], _proposer_labels(series)
    assert [(e["id"], e["claim"]) for e in series.stock()] == [(e["id"], e["claim"])
                                                               for e in learned]

    # The proposal was asked for, and grounded: the request carried the digest of the read
    # (the file's path, the ref of the retained observation, the code itself).
    proposer = [request for request in series.requests("04")
                if PROPOSER_MARK in series.texts(request)]
    assert len(proposer) == 1, proposer
    prompt = series.texts(proposer[0])
    assert "pkg/alpha.py" in prompt and "alpha_value" in prompt and "describe" in prompt, prompt[-1500:]
    # The digest's own ref form, shown to the proposer and copied into its answer.
    assert re.search(r"[0-9a-f-]{36}/\d+\.\d+", prompt), prompt[-1500:]

    # The Code Memory the native engine admitted, and the proof it verified itself.
    entry = learned[0]
    assert CLAIM_MARK in entry["claim"], entry
    proofs = {proof["symbol"]: proof for proof in entry["proof"]}
    assert set(proofs) == {"describe", "alpha_value"}
    for proof in proofs.values():
        assert set(proof) == SIX_FIELDS and proof["path"] == "pkg/alpha.py"
        assert _fingerprint(series, proof) == proof["sha256"], proof
    assert entry["provenance"]["sources"][0]["path"] == "pkg/alpha.py", entry
    assert entry["provenance"]["sources"][0]["session"] in {
        export.session_id for export in exports}, entry

    # The save happened before the containers went: every session is folded, has its ledger
    # row, and left its own archive; no container of the Series survives.
    folded = json.load(open(os.path.join(series.store_dir(), "folded.json"), encoding="utf-8"))
    assert sorted(folded) == sorted(export.session_id for export in exports)
    for label in labels:
        archive = os.path.join(series.exports_dir, label, "native-export.json")
        assert os.path.isfile(archive), archive
        assert json.load(open(archive, encoding="utf-8"))["save"]["usage_status"] in (
            "complete", "partial")
    names = series_names(docker_bin)
    for label in labels:
        assert not [name for name in names if series.docker_slug(label) in name], (label, names)

    # -- AC2: a distinct container, the same identity, the block in a model request --------
    assert len(series.repo_keys()) == 1, series.repo_keys()
    before = sorted(series.evidence_files())
    delivery = series.run_session(PROMPT, script=SCRIPT, label="06", image=image,
                                  binary=docker_bin)
    assert delivery.session_id not in {export.session_id for export in exports}
    assert sorted(series.evidence_files()) == sorted(before + ["06"])
    # The native repository identity B recovered is the one A folded under.
    assert series.repo_keys() == [series.document["sessions"][0]["repo_key"]], series.repo_keys()
    row = delivery.as_dict()["save"]
    assert row["repo"] == "te/native-series", row          # named by TOKENECONOMIZER_REPO
    blocks = _blocks(series, "06")
    assert blocks == [1], (blocks, "the Code Memory reached no later model request")
    carried = series.texts(series.requests("06")[1])
    assert BLOCK_HEAD in carried and CLAIM_MARK in carried, carried[-1500:]
    assert CLAIM_MARK not in series.texts(series.requests("06")[0]), "carried before the read"
    # The whole Series' consolidated log holds every provider line, unchanged.
    lines = [json.loads(line) for line in
             open(series.requests_path, encoding="utf-8") if line.strip()]
    assert len(lines) == sum(len(series.requests(label))
                             for label in series.evidence_files()), len(lines)

    # -- AC3: the covered code moves, the Code Memory stops arriving, and comes back ---------
    covered = os.path.join(series.repo_dir, "pkg", "alpha.py")
    original = open(covered, encoding="utf-8").read()
    try:
        with open(covered, "w", encoding="utf-8") as stream:
            stream.write(original.replace('return "observed"', 'return "changed"'))
        series.run_session(PROMPT, script=SCRIPT, label="07", image=image, binary=docker_bin)
        assert _blocks(series, "07") == [], "the Code Memory was delivered on changed code"
        assert _fingerprint(series, proofs["alpha_value"]) != proofs["alpha_value"]["sha256"]
        assert _fingerprint(series, proofs["describe"]) == proofs["describe"]["sha256"]
    finally:
        with open(covered, "w", encoding="utf-8") as stream:
            stream.write(original)
    assert all(_fingerprint(series, p) == p["sha256"] for p in proofs.values())
    series.run_session(PROMPT, script=SCRIPT, label="08", image=image, binary=docker_bin)
    assert _blocks(series, "08") == [1], "restoring the code did not bring the delivery back"
    assert series.stock()[0]["state"] == "ACTIVE", series.stock()
    series.snapshot()

    # -- AC6: the expected answer is not among the inputs the agent can read ---------------
    checkout_files = sorted(os.path.join(base, name)[len(series.repo_dir) + 1:]
                            for base, _dirs, files in os.walk(series.repo_dir)
                            for name in files)
    assert checkout_files == ["pkg/alpha.py", "pkg/beta.py"], checkout_files
    for name in checkout_files:
        text = open(os.path.join(series.repo_dir, name), encoding="utf-8").read()
        assert CLAIM_MARK not in text and BLOCK_HEAD not in text, name


def test_a_second_launch_shares_nothing_with_the_first(pins, image, series_root, tmp_path,
                                                       docker_bin):
    """AC4: the same workload, agent, model, arm, seed and repository identity, and no leak.

    The second Series is launched exactly as the first was -- same `TOKENECONOMIZER_REPO`,
    so the same native repository key -- and still starts with nothing: its state home is
    its own, so the first Series' stock is not reachable from it, and the request it makes
    carries no Code Memory.
    """
    first = _launch(series_root, checkout=_checkout(tmp_path), pins=pins)
    first.prepare(image=image, binary=docker_bin)
    for label in (f"{index:02d}" for index in range(1, 6)):
        first.run_session(PROMPT, script=SCRIPT, label=label, image=image, binary=docker_bin)
    assert len(first.stock()) == 1, first.stock()

    second = _launch(series_root, checkout=_checkout(tmp_path), pins=pins)
    second.prepare(image=image, binary=docker_bin)
    assert second.run_id != first.run_id
    assert second.state_dir != first.state_dir
    assert not os.path.exists(os.path.join(second.state_dir, "repos")), "state was not fresh"
    assert second.vibe_dir != first.vibe_dir

    second.run_session(PROMPT, script=SCRIPT, label="01", image=image, binary=docker_bin)
    assert second.stock() == [], "the second Series inherited a stock"
    assert _blocks(second, "01") == [], "the second Series received the first's Code Memory"
    # The same repository identity -- and still two isolated stores.
    assert second.repo_keys() and second.repo_keys() == first.repo_keys(), (
        second.repo_keys(), first.repo_keys())
    assert len(first.stock()) == 1, "the first Series' stock changed"


def series_names(docker_bin):
    """Every container name the daemon knows, running or not."""
    from te_harness.docker_native.image import docker

    done = docker(["ps", "-a", "--format", "{{.Names}}"], binary=docker_bin, check=False,
                  timeout=120)
    return [name for name in (done.stdout or "").split() if name]
