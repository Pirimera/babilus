# syntax=docker/dockerfile:1
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv
FROM ubuntu:24.04@sha256:b70dd3c4c01054b2d52f59986b17a9b070612a0a8eee1bc8a8dde885bd120e18 AS runtime

ENV UV_PYTHON_INSTALL_DIR=/opt/python
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=type=bind,source=tools/lib/python-runtime.sh,target=/runtime.sh \
    sh /runtime.sh 10001 10001

WORKDIR /app
COPY LICENSE NOTICE /usr/share/doc/babilus/

RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=type=bind,target=/source \
    --mount=type=cache,target=/root/.cache/uv \
    UV_LINK_MODE=copy \
    python /source/tools/dev/sync-python.py --environment /opt/venv training
ENV PATH="/opt/venv/bin:$PATH"
COPY config/models/ /app/config/models/
COPY --exclude=tests apps/training/ /app/training/

RUN install -d -o appuser -g appuser /app/data
USER appuser
ENV PYTHONPATH=/app
ENV TRAINING_MODE=maintenance
ENV TRAINING_DRY_RUN=true

CMD ["python", "-m", "training.fine_tune.runner"]

# Exercise the shipped code as its runtime user before adding test tools.
FROM runtime AS test
RUN --network=none \
    --mount=type=bind,source=tools/ci/check_image_runtime.py,target=/check-runtime.py \
    PYTHONPATH=/app python -B -P /check-runtime.py training
USER root
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=type=bind,target=/source \
    --mount=type=cache,target=/root/.cache/uv \
    UV_LINK_MODE=copy /usr/local/bin/python /source/tools/dev/sync-python.py \
    --dev --environment /opt/venv training
USER appuser
RUN --network=none --mount=type=bind,target=/source \
    PYTHONPATH=/app python -B -P /source/tools/ci/run_image_tests.py training

# Keep the default build free of the validation layers.
FROM runtime AS production
