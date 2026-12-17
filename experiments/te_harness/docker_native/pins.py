"""The pinned inputs of the Docker native lane: one file, one fingerprint, no defaults.

Design D1 puts the pins in `experiments/docker/pins.json` and D5 says an unpinned or
unbuildable image is an explicit refusal. This module is that refusal, and the fingerprint
that lets a later report say which pins a run was built from:

* the base image is a **digest** (`python:3.12-slim@sha256:...`), not a tag that moves;
* the interpreter is an exact version (`python: "3.12"`); the Vibe CLI follows the floating
  `vibe_channel` (`"latest"`), and each build/run attests the actual `vibe --version` it used;
* the plugin is built from this checkout by the command named in `plugin_build`, so an image
  cannot carry a plugin the checkout does not produce;
* the container paths are part of the pin set (`paths`), because the plugin records them
  (`Vibe.session_state` writes `$VIBE_HOME` into `sessions/<sid>.json`) and a fold in another
  namespace is the failure D3 describes.

A required field that is absent or blank, a range, an unpinned base-image tag, or a relative
container path is refused here -- never filled in with a guess. The Vibe CLI is the deliberate
exception: its channel is floating, so the version in a run comes from the binary, not from this
file. That is the whole point: every other guarantee in this package is stated against these
numbers.
"""
import hashlib
import json
import os
import re
from dataclasses import dataclass, field, replace

# The fields a complete pin set has. `schema` and `base_image_index` are commentary.
REQUIRED = ("base_image", "python", "vibe_channel", "plugin_build", "paths", "provider",
            "evaluator")
PATH_KEYS = ("vibe_home", "state_home", "repo", "evidence", "export")
PROVIDER_KEYS = ("host", "port", "bind")
EVALUATOR_KEYS = ("node_image", "playwright", "browsers", "command")

_DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")
_PYTHON = re.compile(r"^[0-9]+\.[0-9]+$")
_VERSION = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")


class NativeRefusal(RuntimeError):
    """A prerequisite is missing, so the lane refuses instead of running.

    Design D5: no host fallback, no zero, no synthetic row. `code` is stable and short so a
    test can assert *which* prerequisite was refused without matching prose.
    """

    code = "refused"

    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code or type(self).code

    def as_dict(self):
        return {"code": self.code, "message": str(self)}


class PinError(NativeRefusal):
    """The pin set is unusable. A refusal, carrying the field that made it one."""

    code = "pins"


@dataclass(frozen=True)
class Pins:
    """One complete, validated pin set."""

    base_image: str
    python: str
    vibe_channel: str
    plugin_build: tuple
    paths: dict = field(default_factory=dict)
    provider: dict = field(default_factory=dict)
    evaluator: dict = field(default_factory=dict)
    schema: int = 1

    # -- the container's own paths, as the plugin will record them -------------------------
    @property
    def vibe_home(self):
        return self.paths["vibe_home"]

    @property
    def state_home(self):
        return self.paths["state_home"]

    @property
    def repo(self):
        return self.paths["repo"]

    @property
    def evidence(self):
        return self.paths["evidence"]

    @property
    def export(self):
        return self.paths["export"]

    @property
    def plugin_dir(self):
        """Where Vibe looks for a plugin: `$VIBE_HOME/plugins` (`GLOBAL_PLUGINS_DIR`)."""
        return os.path.join(self.vibe_home, "plugins", "tokeneconomizer")

    @property
    def provider_host(self):
        return self.provider["host"]

    @property
    def provider_port(self):
        return int(self.provider["port"])

    @property
    def provider_bind(self):
        return self.provider["bind"]

    @property
    def api_base(self):
        """What the container reads as `TE_VIBE_API_BASE` (design D2)."""
        return f"http://{self.provider_host}:{self.provider_port}/v1"

    # -- the official evaluator's own image (#146) -----------------------------------------
    # The Web-Bench evaluator is a Node program that shells out to `npx playwright`, so it
    # needs its own image. It is pinned by ITS OWN fingerprint (`eval_fingerprint`) rather
    # than folded into `as_dict()`: the native image is keyed on this document's fingerprint,
    # and moving a headline tag because a browser pin changed would rebuild (and re-attest)
    # the plugin image for no reason.
    @property
    def eval_node_image(self):
        return self.evaluator["node_image"]

    @property
    def eval_playwright(self):
        return self.evaluator["playwright"]

    @property
    def eval_browsers(self):
        return tuple(self.evaluator["browsers"])

    @property
    def eval_command(self):
        """The evaluator's official command, as pinned: the argv after `node`."""
        return tuple(self.evaluator["command"])

    def eval_fingerprint(self):
        """sha256 of the evaluator pin block: one tag per evaluator pin set."""
        canonical = json.dumps(self.evaluator, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def as_dict(self):
        return {"schema": self.schema, "base_image": self.base_image, "python": self.python,
                "vibe_channel": self.vibe_channel, "plugin_build": list(self.plugin_build),
                "paths": dict(self.paths), "provider": dict(self.provider)}

    def fingerprint(self):
        """sha256 of the pin set, so a run can say what it was built from."""
        canonical = json.dumps(self.as_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def with_version(self, **changes):
        """A copy with versions changed -- how a test proves the fingerprint covers them."""
        unknown = set(changes) - {"base_image", "python", "vibe_channel", "schema"}
        if unknown:
            raise PinError(f"not a pinned field: {sorted(unknown)}")
        return replace(self, **changes)


def _require_text(doc, key):
    value = doc.get(key)
    if not isinstance(value, str) or not value.strip():
        raise PinError(f"pins: {key} is missing or blank")
    return value.strip()


def pins_from(doc):
    """Validate one pin document. Raises `PinError`, naming the field that refused."""
    if not isinstance(doc, dict):
        raise PinError("pins: the document is not an object")
    missing = [key for key in REQUIRED if doc.get(key) in (None, "", [], {})]
    if missing:
        raise PinError(f"pins: incomplete pin set, missing {', '.join(missing)}")
    base_image = _require_text(doc, "base_image")
    if not _DIGEST.search(base_image):
        raise PinError(f"pins: base_image must be pinned by digest (@sha256:<64 hex>), "
                       f"got {base_image!r}")
    python = _require_text(doc, "python")
    if not _PYTHON.match(python):
        raise PinError(f"pins: python must be an exact major.minor version, got {python!r}")
    channel = _require_text(doc, "vibe_channel")
    if channel != "latest":
        raise PinError(f"pins: vibe_channel must be 'latest', got {channel!r}; "
                       "the CLI version is attested from the binary that ran")
    build = doc.get("plugin_build")
    if not isinstance(build, (list, tuple)) or not all(isinstance(a, str) and a for a in build):
        raise PinError(f"pins: plugin_build must be a command as a list of strings, got {build!r}")
    paths = doc.get("paths")
    if not isinstance(paths, dict):
        raise PinError("pins: paths must be an object")
    for key in PATH_KEYS:
        value = paths.get(key)
        if not isinstance(value, str) or not value.startswith("/"):
            raise PinError(f"pins: paths.{key} must be an absolute container path, got {value!r}")
    provider = doc.get("provider")
    if not isinstance(provider, dict):
        raise PinError("pins: provider must be an object")
    for key in PROVIDER_KEYS:
        if provider.get(key) in (None, ""):
            raise PinError(f"pins: provider.{key} is missing")
    if not isinstance(provider["port"], int) or isinstance(provider["port"], bool):
        raise PinError(f"pins: provider.port must be an integer, got {provider['port']!r}")
    if provider["bind"] == "127.0.0.1":
        # Design D2: a loopback bind answers only the provider's own container.
        raise PinError("pins: provider.bind must not be loopback (design D2)")
    evaluator = doc.get("evaluator")
    if not isinstance(evaluator, dict):
        raise PinError("pins: evaluator must be an object")
    for key in EVALUATOR_KEYS:
        if evaluator.get(key) in (None, "", [], {}):
            raise PinError(f"pins: evaluator.{key} is missing")
    node_image = str(evaluator["node_image"])
    if not _DIGEST.search(node_image):
        raise PinError(f"pins: evaluator.node_image must be pinned by digest "
                       f"(@sha256:<64 hex>), got {node_image!r}")
    playwright = str(evaluator["playwright"])
    if not _VERSION.match(playwright):
        raise PinError(f"pins: evaluator.playwright must be an exact version, got {playwright!r}")
    if not isinstance(evaluator["browsers"], list) or not all(
            isinstance(name, str) and name for name in evaluator["browsers"]):
        raise PinError(f"pins: evaluator.browsers must be a list of names, "
                       f"got {evaluator['browsers']!r}")
    command = evaluator["command"]
    if not isinstance(command, list) or not all(isinstance(a, str) and a for a in command):
        raise PinError(f"pins: evaluator.command must be an argv list of strings, got {command!r}")
    return Pins(base_image=base_image, python=python, vibe_channel=channel,
                plugin_build=tuple(build), paths={k: paths[k] for k in PATH_KEYS},
                provider={k: provider[k] for k in PROVIDER_KEYS},
                evaluator={k: evaluator[k] for k in EVALUATOR_KEYS},
                schema=int(doc.get("schema") or 1))


def default_path(root=None):
    """`experiments/docker/pins.json`, from the checkout this module lives in."""
    base = root or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, "docker", "pins.json")


def load_pins(path=None):
    """Load and validate the pin set. A missing file is a refusal, not an empty default."""
    path = path or default_path()
    try:
        with open(path, encoding="utf-8") as stream:
            doc = json.load(stream)
    except OSError as e:
        raise PinError(f"no pins at {path}: {e}")
    except ValueError as e:
        raise PinError(f"pins at {path} are not valid JSON: {e}")
    return pins_from(doc)
