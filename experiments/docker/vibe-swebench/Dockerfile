# The native Vibe CLI on top of ONE official SWE-Bench task image (#143).
#
# Built by `te_harness/docker_native/swebench.py`'s `SwebenchSession.derived_image()`, which
# fills the build context:
#
#   <context>/Dockerfile          this file
#   <context>/plugin/tokeneconomizer/   the output of `python scripts/build_plugin.py --vibe`
#   <context>/provider_server.py  the scripted provider's in-container entry point
#
# and passes three `--build-arg`s:
#
#   BASE_IMAGE   the instance's OFFICIAL image, `swebench.image_for(instance_id)` -- unchanged
#                below except for the two additions on top: the CLI and the plugin install.
#                `/testbed` is the image's own checkout at the instance's `base_commit`, which
#                is what the lane attests from inside the container.
#   UV_IMAGE     the build-time tool that provides the interpreter (pinned release tag).
#                The CLI itself is installed from the latest stable channel; its actual
#                `vibe --version` is recorded in the lane stamp below.
#
# WHY THE CLI NEEDS ITS OWN INTERPRETER, AND WHY `uv`. The current stable `mistral-vibe`
# requires Python >= 3.12; the official images ship 3.9-3.11 in their conda envs, and their glibc is
# older than the one `python:3.12-slim` is built against -- copying that interpreter into this
# image fails with `GLIBC_2.38 not found` (measured on `psf__requests-2317`). `uv` installs a
# standalone CPython built against an older glibc, which does run here: the CLI lands in
# `/opt/te`, a venv of its own.
#
# The agent's own `python3` -- and therefore the instance's tests -- stay exactly the
# environment the image was built with. The plugin's hooks reach the CLI's interpreter through
# `TE_PYTHON`, which is the hook launcher's own escape hatch.
#
# Nothing here is a credential and nothing here is an answer key: the model is answered by a
# scripted provider on the run's own network, and the grading table never enters the image.
ARG BASE_IMAGE
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.9.9
FROM ${UV_IMAGE} AS uvbin
FROM ${BASE_IMAGE}

# The pinned interpreter and the floating-latest CLI, in a venv of their own.
ENV UV_PYTHON_INSTALL_DIR=/opt/te-runtime
COPY --from=uvbin /uv /usr/local/bin/uv
ARG VIBE_SPEC=mistral-vibe
RUN uv venv --python 3.12 /opt/te \
 && uv pip install --python /opt/te/bin/python "${VIBE_SPEC}" \
 && /opt/te/bin/vibe --version

ENV HOME=/home/agent
ENV VIBE_HOME=/vibe
ENV TE_PYTHON=/opt/te/bin/python3
RUN mkdir -p /vibe/plugins /home/agent

# The plugin install Vibe reads ($VIBE_HOME/plugins/<name>), built from this checkout.
COPY plugin/tokeneconomizer /vibe/plugins/tokeneconomizer

# The scripted provider's entry point. It runs in the OTHER container (the pinned native image),
# never here; the copy keeps one build context and lets a reader diff the two.
COPY provider_server.py /usr/local/lib/te/provider_server.py

# The lane's own stamp: what got installed where, readable from inside the container, so a run
# can attest the CLI it actually used instead of the one it asked for.
RUN test -f /vibe/plugins/tokeneconomizer/plugin.json \
 && /opt/te/bin/vibe --version \
 && /opt/te/bin/python3 - <<'PY'
import json, platform, subprocess, sys
document = {
    "ticket": 143,
    "lane": "swebench-native",
    "vibe_channel": "latest",
    "mistral_vibe_version": subprocess.check_output(
        ["/opt/te/bin/vibe", "--version"], text=True).strip(),
    "cli_python": platform.python_version(),
    "cli_python_executable": sys.executable,
    "plugin_dir": "/vibe/plugins/tokeneconomizer",
    "testbed": "/testbed",
}
with open("/etc/te-lane.json", "w", encoding="utf-8") as stream:
    json.dump(document, stream, indent=2, sort_keys=True)
    stream.write("\n")
print(json.dumps(document, sort_keys=True))
PY

WORKDIR /testbed
