"""The scripted provider container: one per run, on the run's own network (design D2).

The container runs `experiments/docker/provider_server.py` with a script module mounted
read-only, and appends every request it answers to a **host-visible** `requests.jsonl`. That
file is the evidence delivery reached a model request; a harness log is not.

Two things this module is careful about, both measured:

* the provider is reachable by the name the session's `TE_VIBE_API_BASE` uses
  (`http://provider:<port>/v1`), so the container carries that network alias -- a bare
  container name is not the alias the design pins;
* readiness is a file the server writes once the port is bound, never a model request: a
  probe request would land in `requests.jsonl` and change the arithmetic a fold is checked
  against.
"""
import json
import os
import time

from .image import docker
from .pins import NativeRefusal

READY = "ready.json"
REQUESTS = "requests.jsonl"
SCRIPT_DIR = "/script"
KIT = os.path.join("tests", "drivers")


def read_requests(path):
    """Every request the provider answered, in order. A short read is no request, not an error."""
    try:
        with open(path, encoding="utf-8") as stream:
            return [json.loads(line) for line in stream if line.strip()]
    except OSError:
        return []


def script_path(script=None):
    """The script module to mount: the run's own, or the shipped read-then-stop one."""
    if script:
        return os.path.abspath(script)
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(here, "docker", "scripts", "native_read.py")


class Provider:
    """The provider container of one run."""

    def __init__(self, pins, image, run_dir, network, script=None, binary="docker",
                 root=None, name=None):
        self.pins = pins
        self.image = image
        self.run_dir = os.path.abspath(run_dir)
        self.network = network
        self.binary = binary
        self.root = root
        # Its own name unless the session names it: two Series may run a session whose
        # directory has the same name, and two live containers cannot share a name.
        self.name = (name or f"te-{os.path.basename(self.run_dir)}-provider")[:63]
        self.evidence = os.path.join(self.run_dir, "evidence")
        self.script = script_path(script)
        self._started = False

    # -- paths the host reads -------------------------------------------------------------
    @property
    def requests_path(self):
        return os.path.join(self.evidence, REQUESTS)

    @property
    def ready_path(self):
        return os.path.join(self.evidence, READY)

    def requests(self):
        return read_requests(self.requests_path)

    # -- lifecycle ------------------------------------------------------------------------
    def start(self, timeout=120.0):
        """Start the container and wait for the bound port, not for a model request."""
        if not os.path.isfile(self.script):
            raise NativeRefusal(f"no provider script at {self.script}", code="no-provider-script")
        os.makedirs(self.evidence, exist_ok=True)
        for stale in (self.ready_path, self.requests_path):
            if os.path.exists(stale):
                os.remove(stale)
        checkout = _checkout(self.root)
        docker(["run", "-d", "--name", self.name, "--network", self.network,
                "--network-alias", self.pins.provider_host,
                "-v", f"{self.evidence}:{self.pins.evidence}",
                "-v", f"{os.path.dirname(self.script)}:{SCRIPT_DIR}:ro",
                # The scripted kit is this checkout's, not a copy: `tests/drivers/vibe_local.py`
                # is imported read-only, exactly as the host pilot imports it.
                "-v", f"{checkout}:/te:ro",
                self.image,
                "python3", "/usr/local/lib/te/provider_server.py",
                "--script", f"{SCRIPT_DIR}/{os.path.basename(self.script)}",
                "--requests", f"{self.pins.evidence}/{REQUESTS}",
                "--ready", f"{self.pins.evidence}/{READY}",
                "--kit", f"/te/{KIT}",
                "--host", self.pins.provider_bind,
                "--port", str(self.pins.provider_port)],
               binary=self.binary, timeout=300)
        self._started = True
        deadline = time.time() + timeout
        while time.time() < deadline:
            if os.path.isfile(self.ready_path):
                return self
            state = docker(["inspect", "-f", "{{.State.Running}}", self.name],
                           binary=self.binary, check=False, timeout=60)
            if state.stdout.strip() != "true":
                logs = docker(["logs", "--tail", "20", self.name], binary=self.binary,
                              check=False, timeout=60)
                raise NativeRefusal(f"the provider container exited before it bound: "
                                    f"{(logs.stdout + logs.stderr).strip()[-1500:]}",
                                    code="no-provider")
            time.sleep(0.2)
        raise NativeRefusal(f"the provider never bound {self.pins.provider_port} in {timeout}s",
                            code="no-provider")

    def logs(self, tail=40):
        done = docker(["logs", "--tail", str(tail), self.name], binary=self.binary, check=False,
                      timeout=120)
        return (done.stdout or "") + (done.stderr or "")

    def stop(self):
        if self._started:
            docker(["rm", "-f", self.name], binary=self.binary, check=False, timeout=300)
            self._started = False


def _checkout(root=None):
    """The checkout the driver kit is imported from (`<repo>/tests/drivers`)."""
    return root or os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))))
