# The official Web-Bench evaluator, in its own container (#146).
#
# The evaluator is a Node program that shells out to `npx playwright`; it therefore needs Node
# AND a browser the host is not sharing. Pinned by its own block in ../pins.json
# (`evaluator.node_image` by digest, `evaluator.playwright` by exact version), so a change here
# never rebuilds the native (plugin) image and vice versa.
#
# Built by `te_harness/docker_native/webbench.py:build_eval_image`, which fills the build
# context with this file only: the Web-Bench checkout is BIND-MOUNTED at run time, never copied
# into the image, because the checkout is the benchmark and a copy would be a second one.
ARG NODE_IMAGE
FROM ${NODE_IMAGE}

ARG PLAYWRIGHT
RUN npm install --global "playwright@${PLAYWRIGHT}"

# Browsers into a pinned path, so the evaluator's `npx playwright test` finds them without
# inheriting anything from the host. `--with-deps` is the point: a browser without its system
# libraries launches and dies, which reads as a failing task rather than a broken image.
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN playwright install --with-deps chromium

# The evaluator writes its own scratch inside the mounted checkout; nothing else is baked in.
WORKDIR /workspace
