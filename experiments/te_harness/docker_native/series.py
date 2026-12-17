"""A Series: one native identity, one state home, many containers (#141, design D3).

A *Series* is one run of one workload under one agent, model, arm and seed, and it is the
unit the isolation rule is stated over: every independent launch is a **new** Series with
**fresh** state, even when repo, agent, model, arm and seed are identical to the previous
one. Continuing a Series is never implicit -- it names the run it continues (`resume=`),
and a resume whose identity moved in any of the seven fields the ticket names (workload,
agent, model, arm, seed, versions, configuration) is refused, naming the field.

The run directory is design D3's, and the native homes inside it are what make a second
container see what the first learned::

    <results_root>/native_series/<run_id>/
        series.json        the identity, the fingerprint, and the sessions in order
        state/             TOKENECONOMIZER_HOME -- config.json and the plugin's own state
        vibe/              VIBE_HOME -- the one plugin install and config.toml
        repo/              the checkout every container of this Series reads
        sessions/<label>/   one NativeSession's own evidence and CLI export
        requests.jsonl     every request the providers answered, in order
        exports/<label>/   the CLI's export and the session's attestation, archived

`state/` and `vibe/` are mounted at the same absolute container paths in every container of
the Series (`/state`, `/vibe`), which is what the product requires: `Vibe.session_state`
records `$VIBE_HOME` inside `sessions/<sid>.json` and the fold re-reads it, and the Code Memory
stock is filed under the repository's native identity inside `$TOKENECONOMIZER_HOME`, which
does not follow a container's path (`plugin.paths`, `code_memory.paths.stock_path`).

`TOKENECONOMIZER_REPO` names the repository for a checkout that carries no git metadata --
an export of a checkout, which is what a container mounts -- so every container of the
Series is keyed by the same remote and folds into the same `<state>/repos/<key>/vibe` store.
That is the series identity the ticket asks B to recover; `repo_key()` reads it back from
the state the plugin wrote rather than assuming it.
"""
import hashlib
import json
import os
import re
import shutil
import time

from . import export as export_mod
from . import image as image_mod
from . import session as session_mod
from .pins import NativeRefusal, load_pins

SERIES_ENV = "TE_NATIVE_SERIES_ROOT"
SERIES_DIR = "native_series"
SERIES_JSON = "series.json"
REQUESTS = "requests.jsonl"
SCHEMA = 1
TICKET = 141

# Design D3/D7: the cadence is the benchmark's own (`te_bench.mechanism_arms.PROPOSE_EVERY`),
# read from that one source of truth rather than restated here; a series that ran another
# cadence is another configuration and cannot be resumed as this one.
# The Code Memory lane's native settings, written to `<state>/config.json` so that every
# container of the Series reads the same attested configuration:
#   Code Memory              -- the read-time capture and the delivery seam are on;
#   microskills=distiller  -- the native shared proposer runs (Code Memory is proposed on its
#                             tick, `code_memory.fold.shared_for`);
#   microskills_propose_every -- the benchmark cadence;
#   vibe_sidecall          -- the proposer's call runs `vibe -p`, the one model call.
# Nothing here sets `TE_PROPOSE_EVERY`, and nothing lowers the cadence: a run at 1 would
# prove nothing about the cadence the arms are compared at (design D7, risk R2).
NATIVE_CONFIG = {"code_memory": True, "microskills": "distiller", "vibe_sidecall": True}

# The seven fields a resume compares; a divergence is refused under the field's own name.
IDENTITY_FIELDS = ("workload", "agent", "model", "arm", "seed", "versions", "configuration")

# `propose_every=PRODUCT_DEFAULT` writes NO cadence at all, so `LiveConfig`'s own default (3) is
# what the hooks read. Design D7 requires that default to be distinguished from the benchmark
# cadence the learning arms run at: an arm with no proposer has no cadence of its own, and
# writing 5 into its configuration would claim one it never used (#142).
PRODUCT_DEFAULT = "product-default"


class SeriesRefusal(NativeRefusal):
    """A Series cannot be launched or resumed as asked. `field` names what moved."""

    code = "series"

    def __init__(self, message, code=None, field=""):
        super().__init__(message, code=code)
        self.field = field

    def as_dict(self):
        return dict(super().as_dict(), field=self.field)


def benchmark_cadence():
    """The benchmark proposer cadence, from the arms' one source of truth (design D7/D8)."""
    from te_bench.mechanism_arms import PROPOSE_EVERY

    return int(PROPOSE_EVERY)


def _slug(text, limit=40):
    out = re.sub(r"[^A-Za-z0-9._-]+", "-", str(text or "")).strip("-")
    return out[:limit] or "series"


def _canonical(document):
    return json.dumps(document, sort_keys=True, separators=(",", ":"), default=str)


def versions_of(pins):
    """What a resume compares under `versions`: the pinned inputs, by name and fingerprint."""
    return {"pins_fingerprint": pins.fingerprint(), "base_image": pins.base_image,
            "python": pins.python, "vibe_channel": pins.vibe_channel,
            "plugin_build": " ".join(pins.plugin_build)}


class Identity:
    """What a Series is, and what a resume must find unchanged."""

    def __init__(self, workload, agent="vibe", model="", arm="code-memory-only", seed=0,
                 versions=None, configuration=None):
        self.workload = str(workload or "")
        self.agent = str(agent or "")
        self.model = str(model or "")
        self.arm = str(arm or "")
        self.seed = int(seed or 0)
        self.versions = dict(versions or {})
        self.configuration = dict(configuration or {})

    def as_dict(self):
        return {"workload": self.workload, "agent": self.agent, "model": self.model,
                "arm": self.arm, "seed": self.seed, "versions": dict(self.versions),
                "configuration": dict(self.configuration)}

    def fingerprint(self):
        return hashlib.sha256(_canonical(self.as_dict()).encode("utf-8")).hexdigest()

    def divergences(self, other):
        """The fields that differ, in ticket order, as `(field, mine, theirs)`."""
        mine, theirs = self.as_dict(), other.as_dict()
        return [(field, mine[field], theirs[field]) for field in IDENTITY_FIELDS
                if mine[field] != theirs[field]]


def _merge_config(propose_every_value, config=None):
    settings = dict(NATIVE_CONFIG)
    if propose_every_value is not None:
        settings["microskills_propose_every"] = int(propose_every_value)
    settings.update(config or {})
    return settings


def _cadence_value(propose_every):
    """What to write as `microskills_propose_every`, or None to write no key.

    `None` keeps the historical meaning -- the benchmark cadence, stated by the arms' one
    source of truth. `PRODUCT_DEFAULT` is the sentinel for an arm that has no cadence of its
    own: the key is left out, and the plugin's own default is what the hooks read (#142).
    """
    if propose_every is None:
        return benchmark_cadence()
    if propose_every == PRODUCT_DEFAULT:
        return None
    return int(propose_every)


class Series:
    """One Series: its identity, its run directory, and the sessions it has run."""

    def __init__(self, root, identity, pins, document, repo_remote=""):
        self.root = os.path.abspath(root)
        self.identity = identity
        self.pins = pins
        self.repo_remote = repo_remote
        self.document = document

    # -- construction ---------------------------------------------------------------------
    @classmethod
    def launch(cls, results_root=None, *, workload, agent="vibe", model="", arm="code-memory-only",
               seed=0, repo_remote="", checkout=None, pins=None, propose_every=None,
               config=None, resume="", log=print):
        """Launch a fresh Series, or -- with `resume` -- continue the one that run names.

        A fresh launch always gets a new `run_id` and empty state, whatever it is launched
        with; `resume` is the only way to continue another Series, and it refuses any
        divergence from the identity that Series recorded.

        `propose_every` is the `microskills_propose_every` the Series writes: `None` is the
        benchmark cadence (`te_bench.mechanism_arms.PROPOSE_EVERY`), a number is that number, and
        `PRODUCT_DEFAULT` writes no cadence at all so the plugin's own default is what its hooks
        read -- which is how an arm with no proposer is attested without claiming a cadence it
        never used (#142, design D7).
        """
        pins = pins or load_pins()
        identity = Identity(workload, agent=agent, model=model, arm=arm, seed=seed,
                            versions=versions_of(pins),
                            configuration=_merge_config(_cadence_value(propose_every), config))
        root = _results_root(results_root)
        if resume:
            return cls._resume(root, resume, identity, pins)
        run_id = _fresh_run_id(root, identity, repo_remote)
        series = cls(os.path.join(root, SERIES_DIR, run_id), identity, pins,
                     document=None, repo_remote=repo_remote)
        series.document = {"schema": SCHEMA, "ticket": TICKET, "run_id": run_id,
                           "created": _stamp(), "identity": identity.as_dict(),
                           "identity_fingerprint": identity.fingerprint(),
                           "repo": {"remote": repo_remote, "container_path": pins.repo},
                           "paths": {"state": pins.state_home, "vibe": pins.vibe_home,
                                     "repo": pins.repo},
                           "sessions": []}
        series._create(checkout=checkout, log=log)
        return series

    @classmethod
    def _resume(cls, root, run_id, identity, pins):
        run_id = os.path.basename(str(run_id).strip().rstrip("/"))
        directory = os.path.join(root, SERIES_DIR, run_id)
        path = os.path.join(directory, SERIES_JSON)
        try:
            with open(path, encoding="utf-8") as stream:
                document = json.load(stream)
        except OSError as e:
            raise SeriesRefusal(f"no series: {path} cannot be read ({e}); an independent "
                                f"launch is a fresh Series, not a resume", code="no-series")
        except ValueError as e:
            raise SeriesRefusal(f"no series: {path} is not valid JSON ({e})", code="no-series")
        recorded = Identity(**{k: v for k, v in (document.get("identity") or {}).items()
                               if k in IDENTITY_FIELDS})
        found = identity.divergences(recorded)
        if found:
            field, mine, theirs = found[0]
            raise SeriesRefusal(
                f"{field}: this launch would run {mine!r} but series {run_id} was launched "
                f"with {theirs!r}; a resume cannot change the {field} of the run it continues "
                f"({', '.join(f for f, _a, _b in found)})",
                code="series-diverged", field=field)
        series = cls(directory, recorded, pins, document=document,
                     repo_remote=(document.get("repo") or {}).get("remote") or "")
        for record in document.get("sessions", []):
            path = os.path.join(series.exports_dir, record["label"], "native-export.json")
            try:
                with open(path, encoding="utf-8") as stream:
                    label = json.load(stream)["cli"]["version"]
                if not isinstance(label, str):
                    raise TypeError("expected a CLI version string")
            except (OSError, ValueError, KeyError, TypeError) as error:
                raise SeriesRefusal(f"no-version: cannot read CLI version from {path}",
                                    code="no-version") from error
            series.check_cli_version(label, persist=False)
        return series

    def check_cli_version(self, label, persist=True):
        """Remember the first release before execution, even if the task later fails."""
        actual = session_mod.stable_cli_core(label)
        expected = self.document.get("cli_version")
        if expected is None:
            self.document["cli_version"] = actual
            if persist:
                self.save()
        elif actual != expected:
            raise SeriesRefusal(f"cli-version-drift: series {self.run_id} requires {expected}, "
                                f"found {actual}. Start a fresh series to upgrade.",
                                code="cli-version-drift")

    # -- paths ----------------------------------------------------------------------------
    @property
    def run_id(self):
        return self.document.get("run_id") or os.path.basename(self.root)

    @property
    def results_root(self):
        """The root the Series directories live under: `<root>/native_series/<run_id>`."""
        return os.path.dirname(os.path.dirname(self.root))

    @property
    def series_path(self):
        return os.path.join(self.root, SERIES_JSON)

    @property
    def state_dir(self):
        return os.path.join(self.root, "state")

    @property
    def vibe_dir(self):
        return os.path.join(self.root, "vibe")

    @property
    def repo_dir(self):
        return os.path.join(self.root, "repo")

    @property
    def exports_dir(self):
        return os.path.join(self.root, "exports")

    @property
    def requests_path(self):
        return os.path.join(self.root, REQUESTS)

    @property
    def sessions_dir(self):
        return os.path.join(self.root, "sessions")

    @property
    def config_path(self):
        return os.path.join(self.state_dir, "config.json")

    # -- the directory --------------------------------------------------------------------
    def _create(self, checkout=None, log=print):
        for path in (self.state_dir, self.vibe_dir, self.repo_dir, self.exports_dir,
                     self.sessions_dir):
            os.makedirs(path, exist_ok=True)
        if checkout:
            _populate(self.repo_dir, checkout)
        self.write_config()
        with open(self.requests_path, "a", encoding="utf-8"):
            pass                        # design D3's file, created before its first line
        self.save()
        log(f"series {self.run_id} at {self.root}")

    def write_config(self):
        """The Series' native configuration, in the one place every container reads it.

        `plugin.context.LiveContext` merges defaults, `<state>/config.json`, the repository
        file and the environment; this is the global file, so every session of the Series
        -- in any container -- runs under the same attested settings.
        """
        os.makedirs(self.state_dir, exist_ok=True)
        document = dict(self.identity.configuration)
        with open(self.config_path, "w", encoding="utf-8") as stream:
            json.dump(document, stream, indent=2, sort_keys=True)
            stream.write("\n")
        return self.config_path

    def save(self):
        os.makedirs(self.root, exist_ok=True)
        with open(self.series_path, "w", encoding="utf-8") as stream:
            json.dump(self.document, stream, indent=2, sort_keys=True)
            stream.write("\n")
        return self.series_path

    def as_dict(self):
        return dict(self.document, requests_path=self.requests_path,
                    requests=len(self.requests()))

    # -- sessions -------------------------------------------------------------------------
    def prepare(self, image=None, binary=None):
        """The image, and the one plugin install every container of the Series mounts.

        Seeded once into the Series' own `$VIBE_HOME`, from the image's layer: the mount
        shadows the image, so the install Vibe reads has to be here, and one install is what
        makes two containers one Series.
        """
        binary = binary or os.environ.get(session_mod.DOCKER_BIN_ENV) or "docker"
        context = os.path.join(self.root, "build")
        try:
            image = image or image_mod.build_image(self.pins, self.root, binary=binary,
                                                  expected_cli_version=self.document.get("cli_version"),
                                                  log=print)
        finally:
            if os.path.isdir(context):
                export_mod.cleanup(context)
        install = image_mod.seed_plugin_install(image, self.pins, self.root, binary=binary)
        image_mod.require_plugin_install(install)
        image_mod.require_hooks(install)
        self.image = image
        self.install = install
        return image

    def label(self, index=None):
        """The ordinal label of the next session (`01`, `02`, ...), or of `index`."""
        if index is None:
            index = len(self.document.get("sessions") or []) + 1
        return f"{int(index):02d}"

    def session_dir(self, label):
        return os.path.join(self.sessions_dir, label)

    def docker_slug(self, label):
        """A docker name two Series cannot share: the end of the run id, then the label."""
        return _slug(f"{self.run_id[-24:]}-{label}", 40)

    def session(self, prompt, label=None, script=None, image=None, binary=None, settings=None,
                deadline=None, log=None, workspace=None, cli_args=None):
        """One `NativeSession` of this Series: its own evidence, the Series' homes."""
        label = label or self.label()
        binary = binary or os.environ.get(session_mod.DOCKER_BIN_ENV) or "docker"
        if image is None and getattr(self, "image", ""):
            image = self.image
        if not getattr(self, "install", ""):
            image = self.prepare(image=image, binary=binary)
        env = dict(settings or {})
        if self.repo_remote:
            env.setdefault("TOKENECONOMIZER_REPO", self.repo_remote)
        return session_mod.NativeSession(
            self.pins, self.session_dir(label), self.repo_dir, prompt=prompt, script=script,
            binary=binary, image=image, install=getattr(self, "install", None),
            deadline=deadline, log=print if log is None else log,
            state_dir=self.state_dir, vibe_dir=self.vibe_dir, env=env,
            slug=self.docker_slug(label), workspace=workspace, cli_args=cli_args,
            check_cli_version=self.check_cli_version)

    def run_session(self, prompt, label=None, script=None, image=None, binary=None,
                    settings=None, deadline=None, log=None, workspace=None, cli_args=None):
        """Run one session of this Series and archive what it leaves before its container goes.

        The order is the ticket's: the session runs, the completion gate proves fold, save and
        export, the CLI's own export is copied out of the session's directory into
        `exports/<label>/`, the provider's requests are consolidated, and only then is the
        Series' record of the session written.
        """
        label = label or self.label()
        session = self.session(prompt, label=label, script=script, image=image, binary=binary,
                               settings=settings, deadline=deadline, log=log,
                               workspace=workspace, cli_args=cli_args)
        os.makedirs(session.run_dir, exist_ok=True)
        export = session.run()
        record = self._archive(label, prompt, session, export)
        return export

    def _archive(self, label, prompt, session, export):
        """What one session leaves in the Series: its requests, its export, its record."""
        record = {"label": label, "session_id": export.session_id, "prompt": prompt,
                  "run_dir": os.path.relpath(session.run_dir, self.root),
                  "requests": len(export.requests()), "ended": time.time(),
                  "export": os.path.relpath(self._archive_export(label, session, export),
                                            self.root)}
        keys = self.repo_keys()
        record["repo_key"] = keys[0] if len(keys) == 1 else ""
        row = export_mod.session_row(export.pins, export.run_dir, export.session_id,
                                     export.state) or {}
        record["repo_label"] = row.get("repo") or ""
        sessions = [s for s in self.document.get("sessions") or [] if s.get("label") != label]
        self.document["sessions"] = sorted(sessions + [record], key=lambda s: s["label"])
        self._consolidate()
        self.save()
        return record

    def _archive_export(self, label, session, export):
        """Copy the CLI's export and the session's attestation into `exports/<label>/`."""
        target = os.path.join(self.exports_dir, label)
        os.makedirs(target, exist_ok=True)
        document = export.write()
        source = document.get("export", {}).get("dir") or ""
        if source and os.path.isdir(source):
            destination = os.path.join(target, os.path.basename(source))
            if os.path.isdir(destination):
                shutil.rmtree(destination)
            shutil.copytree(source, destination)
        with open(os.path.join(target, "native-export.json"), "w", encoding="utf-8") as stream:
            json.dump(document, stream, indent=2, sort_keys=True)
            stream.write("\n")
        return target

    def _consolidate(self):
        """`<series>/requests.jsonl`: every provider's own line, in session order, unchanged."""
        lines = []
        for label, path in self.evidence_files().items():
            with open(path, encoding="utf-8") as stream:
                lines += [line for line in stream if line.strip()]
        with open(self.requests_path, "w", encoding="utf-8") as stream:
            stream.writelines(lines)
        return self.requests_path

    # -- what the Series can prove ---------------------------------------------------------
    def evidence_files(self):
        """Each session's provider-written `requests.jsonl`, in label order."""
        out = {}
        for record in self.document.get("sessions") or []:
            path = os.path.join(self.root, record.get("run_dir") or "", "evidence", "requests.jsonl")
            if os.path.isfile(path):
                out[record["label"]] = path
        return out

    def requests(self, label=None):
        """Every request the providers answered, as the providers wrote them.

        With `label`, only that session's. This is design D2's evidence: a request that
        reached the provider, never a harness log and never a harness assertion.
        """
        if label is not None:
            path = self.evidence_files().get(label)
            return [dict(line) for line in _lines(path)]
        return [line for label_ in self.evidence_files() for line in self.requests(label_)]

    def texts(self, request):
        """Every text a request carries, flattened -- what the model would have read."""
        return _texts(request)

    def repo_keys(self):
        """Every repository key the plugin filed state under in this Series' home."""
        root = os.path.join(self.state_dir, "repos")
        try:
            return sorted(name for name in os.listdir(root)
                          if os.path.isdir(os.path.join(root, name)))
        except OSError:
            return []

    def store_dir(self):
        """`<state>/repos/<key>/vibe`: the one store this Series folds into, if any."""
        keys = self.repo_keys()
        return os.path.join(self.state_dir, "repos", keys[0], "vibe") if keys else ""

    def stock(self):
        """The Code Memory stock this Series' state holds, as the plugin saved it.

        Read from the state file the fold writes (`code_memory.paths.stock_path`) rather than
        from a harness record: an entry here is one the native engine admitted, with the
        proofs it verified at admission (`ACTIVE` for a Code Memory).
        """
        store = self.store_dir()
        if not store:
            return []
        directory = os.path.join(store, "mechanisms", "code_memory_state")
        try:
            names = sorted(name for name in os.listdir(directory) if name.endswith(".json"))
        except OSError:
            return []
        entries = []
        for name in names:
            document = _json(os.path.join(directory, name))
            if not isinstance(document, dict):
                continue
            for key, fact in sorted((document.get("facts") or {}).items()):
                spec = fact.get("spec") or {}
                life = fact.get("life") or {}
                entries.append({"id": key, "state": life.get("state", ""),
                                "claim": spec.get("claim", ""),
                                "injection": spec.get("injection", ""),
                                "proof": list(spec.get("proof") or []),
                                "provenance": dict(spec.get("provenance") or {}),
                                "rev": spec.get("rev", 1),
                                "document": name})
        return entries

    def snapshot(self, name="stock.json"):
        """Write what the stock holds right now -- the save a Series is kept on."""
        document = {"ticket": TICKET, "run_id": self.run_id, "taken": time.time(),
                    "repo_keys": self.repo_keys(), "stock": self.stock()}
        path = os.path.join(self.root, name)
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(document, stream, indent=2, sort_keys=True)
            stream.write("\n")
        return path


def _results_root(results_root=None):
    """Where Series directories live: the caller's, the environment's, or the checkout's."""
    root = (results_root or os.environ.get(SERIES_ENV)
            or os.path.join(image_mod.checkout_root(), "experiments", ".native-runs"))
    os.makedirs(os.path.join(root, SERIES_DIR), exist_ok=True)
    return os.path.abspath(root)


def _stamp():
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())


def _fresh_run_id(root, identity, repo_remote):
    """`<arm>-<repo-slug>-s<seed>-<UTC stamp>`, and never one that already exists.

    Two launches in the same second are still two Series (AC4), so the second takes the
    next free suffix rather than the first one's directory.
    """
    name = (repo_remote or "").rstrip("/").rsplit("/", 1)[-1] or "repo"
    name = name[:-4] if name.endswith(".git") else name
    base = f"{_slug(identity.arm, 24)}-{_slug(name, 24)}-s{identity.seed}-{_stamp()}"
    candidate, suffix = base, 1
    while True:
        try:
            os.mkdir(os.path.join(root, SERIES_DIR, candidate))
            return candidate
        except FileExistsError:
            suffix += 1
            candidate = f"{base}-{suffix}"


def _populate(target, source):
    """Copy a fixture checkout into the Series' `repo/`, contents only.

    A Series owns its checkout (design D3): two Series over the same fixture read two
    directories, so neither can change what the other sees and neither shares a path that
    `repo_identity` would key on.
    """
    source = os.path.abspath(source)
    if not os.path.isdir(source):
        raise SeriesRefusal(f"no checkout: {source} is not a directory", code="no-checkout")
    for name in sorted(os.listdir(source)):
        origin = os.path.join(source, name)
        destination = os.path.join(target, name)
        if os.path.isdir(origin):
            shutil.copytree(origin, destination, dirs_exist_ok=True)
        else:
            shutil.copyfile(origin, destination)
    return target


def _json(path):
    try:
        with open(path, encoding="utf-8") as stream:
            return json.load(stream)
    except (OSError, ValueError):
        return None


def _lines(path):
    try:
        with open(path, encoding="utf-8") as stream:
            return [json.loads(line) for line in stream if line.strip()]
    except (OSError, ValueError):
        return []


def _texts(request):
    """Every text a request's messages carry, the way the driver kit reads one."""
    out = []
    for message in (request or {}).get("messages") or []:
        content = message.get("content")
        if isinstance(content, str):
            out.append(content)
        elif isinstance(content, list):
            out += [block.get("text", "") for block in content
                    if isinstance(block, dict) and block.get("type") == "text"]
    return "\n".join(out)
