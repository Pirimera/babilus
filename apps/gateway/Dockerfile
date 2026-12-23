# Build from the repository root. The gateway and consumer share a locked build.
FROM rust:1.100.1-slim-trixie@sha256:996ea1f6b13cbc7c6af06cca5e109a178aadc9717bfcd58ca64240f9bbc15e7c AS build
WORKDIR /src
COPY contracts/openapi.yaml /src/contracts/openapi.yaml
COPY contracts/schemas/evidence-quote.v1.json /src/contracts/schemas/
COPY contracts/schemas/text-summarize.v1.json /src/contracts/schemas/
COPY contracts/schemas/runtime-packs.v1.json /src/contracts/schemas/
COPY database/migrations/*.sql /src/database/migrations/
COPY Cargo.toml Cargo.lock ./
COPY packages/brain-core/ packages/brain-core/
COPY packages/brain-jobs/ packages/brain-jobs/
COPY packages/brain-runtime/ packages/brain-runtime/
COPY apps/gateway/ apps/gateway/
COPY apps/job-consumer/ apps/job-consumer/
ARG TARGETARCH
# Git checkouts can restore older source mtimes. Reuse dependencies only.
RUN --mount=type=cache,id=brain-cargo-registry,target=/usr/local/cargo/registry,sharing=locked \
    --mount=type=cache,id=brain-cargo-${TARGETARCH},target=/src/target,sharing=locked \
    cargo clean --locked --release --workspace && \
    cargo build --locked --release --package brain-gateway --package brain-consumer --bins && \
    install -d /out && \
    install -m 0755 target/release/brain-gateway target/release/brain-consumer target/release/brain-health /out/

FROM gcr.io/distroless/cc-debian13:nonroot@sha256:147226966a55b5d45e282d5c504872f2b0abcc2ef2a3a7eba44f8e175f872bdd AS runtime
WORKDIR /app
COPY LICENSE NOTICE DEPENDENCIES.md /usr/share/doc/brain/
COPY --from=build /out/brain-health /usr/local/bin/
COPY packages/brain-runtime/THIRD_PARTY.md /usr/share/doc/brain/THIRD_PARTY.md
# Match the owner of writable catalog mounts used by the existing gateway.
USER 1000:1000
ENV BRAIN_RUNTIME=service BRAIN_CONFIG_DIR=/app/config

FROM runtime AS consumer
COPY --from=build /out/brain-consumer /usr/local/bin/
ENV JOB_METRICS_HOST=0.0.0.0
EXPOSE 3081
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD ["/usr/local/bin/brain-health", "consumer"]
ENTRYPOINT ["/usr/local/bin/brain-consumer"]

FROM runtime AS gateway
COPY --from=build /out/brain-gateway /usr/local/bin/
ENV BRAIN_BIND_HOST=0.0.0.0
EXPOSE 3080 3082
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD ["/usr/local/bin/brain-health", "gateway"]
ENTRYPOINT ["/usr/local/bin/brain-gateway"]
