# syntax=docker/dockerfile:1
# Unified worker image — set WORKER / PORT / SERVICE_NAME (see worker-images.yaml).

ARG WORKER=llm
ARG PORT=8010
ARG SERVICE_NAME=llm-service
ARG APT_PACKAGES=
ARG APP_UID=10001
ARG APP_GID=10001

FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv
FROM ubuntu:24.04@sha256:b70dd3c4c01054b2d52f59986b17a9b070612a0a8eee1bc8a8dde885bd120e18 AS base

ARG WORKER
ARG APT_PACKAGES
ARG APP_UID
ARG APP_GID
ENV UV_PYTHON_INSTALL_DIR=/opt/python
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=type=bind,source=tools/lib/python-runtime.sh,target=/runtime.sh \
    case "$WORKER" in \
        vlm|face|ocr|video|transform) set -- libjpeg8 zlib1g libwebpdemux2 libwebpmux3 libtiff6 libavif16 libfreetype6 liblcms2-2 ;; \
    esac && sh /runtime.sh "$APP_UID" "$APP_GID" $APT_PACKAGES "$@"

# Build the fixed Pillow source without shipping compilers or headers.
FROM base AS dependencies
RUN case "$WORKER" in \
        vlm|face|ocr|video|transform) apt-get update --error-on=any && \
            apt-get install -y --no-install-recommends build-essential pkg-config libjpeg-dev zlib1g-dev \
                libwebp-dev libtiff-dev libavif-dev libfreetype-dev liblcms2-dev ;; \
    esac

RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=type=bind,target=/source \
    --mount=type=cache,id=babilus-uv-pillow-10641,target=/root/.cache/uv \
    UV_LINK_MODE=copy \
    python /source/tools/dev/sync-python.py --environment /opt/venv "workers/$WORKER"

FROM base AS runtime
ARG PORT
ARG SERVICE_NAME
WORKDIR /app
COPY LICENSE NOTICE /usr/share/doc/babilus/
COPY --from=dependencies /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
RUN --mount=type=bind,target=/source \
    python -B /source/tools/dev/fetch-models.py "workers/$WORKER" --output /app/models
COPY workers/${WORKER}/src/ ./src/

ENV SERVICE_NAME=${SERVICE_NAME}
ENV PORT=${PORT}
ENV HOME=/home/appuser
USER appuser
EXPOSE ${PORT}

CMD ["sh", "-c", "exec uvicorn src.main:app --host 0.0.0.0 --port \"${PORT}\""]

# Exercise the shipped code as its runtime user before adding test tools.
FROM runtime AS test
RUN --network=none \
    --mount=type=bind,source=tools/ci/check_image_runtime.py,target=/check-runtime.py \
    PYTHONPATH=/app python -B -P /check-runtime.py "$WORKER"
USER root
RUN --mount=from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=type=bind,target=/source \
    --mount=type=cache,id=babilus-uv-pillow-10641,target=/root/.cache/uv \
    UV_LINK_MODE=copy /usr/local/bin/python /source/tools/dev/sync-python.py \
    --dev --environment /opt/venv "workers/$WORKER"
USER appuser
RUN --network=none --mount=type=bind,target=/source \
    PYTHONPATH=/app python -B -P /source/tools/ci/run_image_tests.py "$WORKER"

# Keep the default build free of the validation layers.
FROM runtime AS production
