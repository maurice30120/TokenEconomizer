# Build the native image through docker_native_smoke.sh first. No repository or secrets
# are copied here; the suite runs against a read-only bind mount with networking disabled.
FROM tokeneconomizer-vibe-native:9893e4c241d4
RUN apt-get update && apt-get install -y --no-install-recommends git nodejs npm && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir pytest==9.2.0 tree-sitter-language-pack==0.13.0 'tree-sitter>=0.25.2,<0.28'
ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /workspace
