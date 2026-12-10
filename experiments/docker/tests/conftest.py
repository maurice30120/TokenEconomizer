"""Setup for the Docker-only suite (#140, design D9).

Nothing here is collected by `python -m pytest -q`: `pyproject.toml`'s `testpaths` does not
name this directory, and the launcher sets `TE_DOCKER_NATIVE=1` before invoking pytest. A
missing prerequisite is a **failure**, never a skip -- the ticket's rule, and the opposite of
the `local_vibe` pilot's silence.
"""
import os
import shutil
import sys

import pytest

TESTS = os.path.dirname(os.path.abspath(__file__))
DOCKER = os.path.dirname(TESTS)
EXPERIMENTS = os.path.dirname(DOCKER)
REPO = os.path.dirname(EXPERIMENTS)
for _path in (EXPERIMENTS, REPO):
    if _path not in sys.path:
        sys.path.insert(0, _path)

OPT_IN = "TE_DOCKER_NATIVE"
RUN_ROOT_ENV = "TE_NATIVE_RUN_ROOT"
DEFAULT_RUN_ROOT = os.path.join(EXPERIMENTS, ".native-runs")


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "docker_native: launches the real Vibe CLI in a container with a scripted "
                    "provider; runs only through scripts/launch/docker_native_smoke.sh")


def pytest_collection_modifyitems(config, items):
    """Refuse to run without the opt-in rather than pretending the lane is covered."""
    if os.environ.get(OPT_IN) != "1":
        raise pytest.UsageError(
            f"the Docker native suite runs only with {OPT_IN}=1; use "
            f"scripts/launch/docker_native_smoke.sh")


@pytest.fixture(scope="session")
def docker_bin():
    binary = os.environ.get("TE_DOCKER_BIN") or "docker"
    assert shutil.which(binary), f"no {binary} on PATH: this suite needs a daemon, not a skip"
    return binary


@pytest.fixture(scope="session")
def pins():
    from te_harness.docker_native import load_pins
    return load_pins(os.path.join(DOCKER, "pins.json"))


def _run_root():
    root = os.environ.get(RUN_ROOT_ENV) or DEFAULT_RUN_ROOT
    os.makedirs(root, exist_ok=True)
    return root


@pytest.fixture(scope="session")
def image(pins, docker_bin):
    """The pinned image, built once for the whole session (a changed pin builds another).

    Built from a run root inside the checkout, not from `tmp_path_factory`: the build context
    is read by the client, but the plugin bundle inside it is easier to inspect afterwards.
    """
    from te_harness.docker_native import build_image, cleanup
    run_dir = os.path.join(_run_root(), f"image-{os.getpid()}")
    os.makedirs(run_dir, exist_ok=True)
    try:
        return build_image(pins, run_dir, binary=docker_bin)
    finally:
        cleanup(run_dir)


@pytest.fixture()
def run_dir(tmp_path):
    """A run directory the daemon can carry: the probe fails on one it cannot, on purpose.

    `tmp_path` is under the system temp dir, which a colima daemon does not mount; the run
    root is therefore a directory inside the checkout unless `TE_NATIVE_RUN_ROOT` names one.
    """
    directory = os.path.join(_run_root(), f"pytest-{os.getpid()}-{tmp_path.name}")
    os.makedirs(directory, exist_ok=True)
    yield directory
    from te_harness.docker_native import cleanup
    cleanup(directory)


@pytest.fixture()
def series_root(tmp_path):
    """Where a Series directory lives: a run root the daemon carries, cleaned afterwards.

    A Series (#141, design D3) is a directory of its own under `<root>/native_series/`, so
    the root is the fixture's unit here -- not one run directory, as for a single session.
    """
    directory = os.path.join(_run_root(), f"series-{os.getpid()}-{tmp_path.name}")
    os.makedirs(directory, exist_ok=True)
    yield directory
    from te_harness.docker_native import cleanup

    cleanup(directory)


@pytest.fixture()
def repo(run_dir):
    """A real checkout with a real file: what the native path reads.

    The origin is a fixed URL, so `repo_identity` keys by remote and the key is the same in
    every container of a series (design D3) -- and `git init` keeps `find_repo_root` honest.
    """
    import subprocess
    root = os.path.join(run_dir, "repo")
    os.makedirs(os.path.join(root, "pkg"))
    with open(os.path.join(root, "pkg", "alpha.py"), "w", encoding="utf-8") as stream:
        stream.write('"""Alpha module: the file the session reads."""\n\n'
                     'ALPHA_LINE = "observed"\n')
    subprocess.run(["git", "init", "-q", root], check=True)
    subprocess.run(["git", "-C", root, "remote", "add", "origin",
                    "https://example.invalid/te/native-smoke.git"], check=True)
    return root
