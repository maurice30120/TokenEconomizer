# The native Vibe image: the latest stable CLI, and the plugin built from this checkout,
# installed where Vibe looks for it ($VIBE_HOME/plugins).
#
# Built by experiments/te_harness/docker_native/image.py, which fills the build context:
#
#   <context>/Dockerfile          this file
#   <context>/plugin/tokeneconomizer/   the output of `python scripts/build_plugin.py --vibe`
#   <context>/provider_server.py  the scripted provider's in-container entry point
#
# Nothing in the image is a credential: the model is answered by a scripted provider on the
# run's own network (design D2), so there is no API key to bake in, and none is passed on
# the command line of any container. The build takes no secret argument.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}

# Pinned by digest in ../pins.json; the interpreter the pin names, as the image's own.
ARG PYTHON_VERSION
RUN test "$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')" = "${PYTHON_VERSION}"

# Fresh runs resolve latest stable. A resumed run requests its recorded release.
ARG VIBE_SPEC=mistral-vibe
# Native Code Memory hooks resolve declarations with the project's grammar dependencies.
RUN pip install --no-cache-dir "${VIBE_SPEC}" \
    tree-sitter-language-pack==0.13.0 'tree-sitter>=0.25.2,<0.28' \
 && python3 -c 'from tree_sitter_language_pack import get_parser; get_parser("python")' \
 && vibe --version

# A writable home: the agent's HOME is a bind mount at run time, but the image needs one so
# `vibe` and the plugin never write into a directory owned by nobody.
RUN mkdir -p /home/agent
ENV HOME=/home/agent

# $VIBE_HOME: the plugin install, the CLI's config.toml and its native session journal. The
# run mounts a host directory here (design D3), so a session that ran in the container is
# readable outside it without replaying stdout.
ENV VIBE_HOME=/vibe
RUN mkdir -p /vibe/plugins
COPY plugin/tokeneconomizer /vibe/plugins/tokeneconomizer

# The scripted provider. It is the same image on purpose: one pinned interpreter for the CLI
# and for the thing answering it, and no second build to keep in step.
COPY provider_server.py /usr/local/lib/te/provider_server.py

# Liveness for the completion gate: a session container is never assumed to have run.
HEALTHCHECK --interval=30s --timeout=5s --retries=1 CMD python3 -c "import sys; sys.exit(0)"

WORKDIR /workspace
