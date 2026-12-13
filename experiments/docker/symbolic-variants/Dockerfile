# The #188 qualification lane: the replay in a container that cannot reach the network.
#
# It exists so the A/B/C figures are produced somewhere other than the workstation that wrote the
# fixture: the pinned base image, one pinned parser stack, no network at run time, no model call.
# The checkout is mounted read-only and the replay writes only to /out and to its own temporary
# directory, so a container run cannot alter the tree it measures.
#
#   docker build -t te-188-symbolic experiments/docker/symbolic-variants
#   docker run --rm --network none --user 65534:65534 --tmpfs /tmp \
#     -e HOME=/tmp -e TMPDIR=/tmp -v "$PWD:/repo:ro" -v "$(mktemp -d):/out:rw" \
#     -w /repo te-188-symbolic python experiments/scripts/replay_symbolic_variants.py --out /out
#
# The base image is the one experiments/docker/pins.json pins for every native lane, by digest,
# so this image cannot drift onto another Python unless that pin moves first.
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
RUN pip install --no-cache-dir pytest==9.2.0 tree-sitter-language-pack==0.13.0 \
        'tree-sitter>=0.25.2,<0.28'
ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /repo
