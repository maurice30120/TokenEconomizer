"""The Docker native lane's pinned inputs, offline (#140, design D1/D2/D5).

The pins are the lane's only claim to reproducibility, and they are the one part of it that a
machine without Docker can still check: the base image is a digest, the CLI and its interpreter
are exact versions, and an incomplete set is refused rather than half-used. What cannot be
checked here is anything that needs a daemon -- the build, the session, the completion gate --
which lives in `experiments/docker/tests/` and runs through
`experiments/scripts/launch/docker_native_smoke.sh`.
"""
import json
import os
import sys

import pytest

_TESTS = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(_TESTS)
for _p in (os.path.dirname(_REPO), _REPO):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from te_harness.docker_native import pins as pins_mod


def _pins_path():
    return os.path.join(_REPO, "docker", "pins.json")


def _document():
    """The pin document as written, so a test can break one field at a time."""
    with open(_pins_path(), encoding="utf-8") as stream:
        return json.load(stream)


def test_the_pinned_set_loads_and_names_its_versions():
    pins = pins_mod.load_pins(_pins_path())
    assert pins.base_image.startswith("python:3.12-slim@sha256:")
    assert pins.python == "3.12"
    assert pins.mistral_vibe == "3.2.1"
    assert pins.plugin_build == ("scripts/build_plugin.py", "--vibe")
    assert pins.paths["vibe_home"] == "/vibe"
    assert pins.paths["state_home"] == "/state"
    assert pins.provider_host == "provider"
    assert pins.provider_port == 8000


def test_the_fingerprint_covers_every_pin_and_only_them():
    pins = pins_mod.load_pins(_pins_path())
    assert pins.fingerprint() == pins_mod.load_pins(_pins_path()).fingerprint()
    assert len(pins.fingerprint()) == 64
    other = pins_mod.load_pins(_pins_path()).with_version(mistral_vibe="3.2.0")
    assert other.fingerprint() != pins.fingerprint()


def test_an_unpinned_base_image_is_refused():
    doc = _document()
    doc["base_image"] = "python:3.12-slim"
    with pytest.raises(pins_mod.PinError) as found:
        pins_mod.pins_from(doc)
    assert "digest" in str(found.value)


def test_an_incomplete_pin_set_is_refused_naming_the_field():
    for field in ("base_image", "python", "mistral_vibe", "plugin_build", "paths", "provider"):
        doc = _document()
        doc.pop(field)
        with pytest.raises(pins_mod.PinError) as found:
            pins_mod.pins_from(doc)
        assert field in str(found.value)


def test_a_missing_pins_file_is_refused_not_defaulted(tmp_path):
    with pytest.raises(pins_mod.PinError) as found:
        pins_mod.load_pins(str(tmp_path / "no-pins.json"))
    assert "no pins" in str(found.value)


def test_a_guessed_python_version_is_refused():
    doc = _document()
    doc["python"] = "3"
    with pytest.raises(pins_mod.PinError) as found:
        pins_mod.pins_from(doc)
    assert "python" in str(found.value)


def test_the_docker_suite_is_opt_in_and_stays_out_of_the_ordinary_suite():
    """The precedent of the local Vibe pilot (`tests/test_webbench_vibe_lane.py`): the lane
    launches a real CLI in a container, so it is never collected by `python -m pytest -q`."""
    launcher = os.path.join(_REPO, "scripts", "launch", "docker_native_smoke.sh")
    with open(launcher, encoding="utf-8") as stream:
        source = stream.read()
    assert "TE_DOCKER_NATIVE" in source
    assert os.path.isdir(os.path.join(_REPO, "docker", "tests"))
    import tomllib
    with open(os.path.join(_REPO, "..", "pyproject.toml"), "rb") as stream:
        settings = tomllib.load(stream)
    joined = " ".join(settings["tool"]["pytest"]["ini_options"]["testpaths"])
    assert "docker" not in joined
