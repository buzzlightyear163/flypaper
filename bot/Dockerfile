# fly-trader: the trading engine and its console, on the CPU (a Linux container has no Metal GPU; the fly infers fine on CPU).
# Base images are pinned by digest and every Python dependency by hash (uv.lock): a release builds exactly what was
# reviewed, whatever the registries serve later.
ARG PYTHON_IMAGE=python:3.13-slim@sha256:7c61056e61ac89e852de05f3dc6fa51a6dd2181797bceed46aa725dd7cb2cd3b

# FLYPAPER: pump.fun's own SDK builds the creator-fee payouts (tools/fees)
FROM node:22-slim AS fees
WORKDIR /fees
COPY tools/fees/package.json tools/fees/package-lock.json ./
RUN npm ci --omit=dev --ignore-scripts

FROM ${PYTHON_IMAGE}
ENV PYTHONUNBUFFERED=1 \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    UV_COMPILE_BYTECODE=1 \
    HOME=/tmp \
    PATH="/app/.venv/bin:${PATH}"

RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client ca-certificates curl libstdc++6 procps \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -g 10000 fly && useradd -u 10001 -g 10000 -M -s /usr/sbin/nologin fly
COPY --from=ghcr.io/astral-sh/uv:0.12.19@sha256:04d046b13e60d6bcec73cbc5e1cad25d680dea90c8573340950a0ac2d1aef424 /uv /usr/local/bin/uv

WORKDIR /app
COPY . .
COPY --from=fees /usr/local/bin/node /usr/local/bin/node
COPY --from=fees /fees/node_modules /app/tools/fees/node_modules
# Which torch: TORCH_INDEX=cpu (default: any machine, ~200 MB), cu126 / cu130 for an NVIDIA GPU (the CUDA runtime is
# inside the wheel; the host needs only the driver and the NVIDIA Container Toolkit -- see docker-compose.cuda.yml), or
# rocm72 for an AMD GPU (the ROCm runtime is inside the wheel; the host needs only the amdgpu driver --
# docker-compose.rocm.yml).
# It names the project extra that pins torch to that index. --frozen: exactly uv.lock with its hashes, never a fresh
# resolution. The project installs editable: the package IS /app/fly_trader, so config.REPO_ROOT is /app.
ARG TORCH_INDEX=cpu
ENV TORCH_INDEX=${TORCH_INDEX}
RUN uv sync --frozen --no-dev --extra "${TORCH_INDEX}"
HEALTHCHECK --interval=60s --timeout=20s --start-period=600s --retries=5 CMD pgrep -f fly_trader.arena || exit 1
ENTRYPOINT ["/bin/sh", "/app/docker/arena.sh"]
