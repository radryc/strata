# Builds the one-shot bootstrap image used by the Helm post-install Job:
# guardianctl + the legacy-observability and per-component platform partition bundles.
#
# Build context is the workspace root (the public strata checkout plus the
# sibling source repos), e.g.:
#   docker build -f strata/deploy/bootstrap/Dockerfile -t ghcr.io/radryc/strata/strata-bootstrap:dev .
FROM golang:1.26.12 AS build

ARG TARGETARCH=amd64
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates git && rm -rf /var/lib/apt/lists/*

# guardian/go.mod replaces ../monofs, and monofs/go.mod replaces ../kvs.
COPY guardian/ /src/guardian/
COPY monofs/ /src/monofs/
COPY kvs/ /src/kvs/
COPY cfg/ /src/cfg/
COPY sqlagregator/ /src/sqlagregator/
COPY sse/ /src/sse/

WORKDIR /src/guardian
RUN CGO_ENABLED=0 GOOS=linux GOARCH=${TARGETARCH} \
    go build -buildvcs=false -trimpath -ldflags "-s -w" \
    -o /out/guardianctl ./cmd/guardianctl

WORKDIR /src/monofs
RUN CGO_ENABLED=0 GOOS=linux GOARCH=${TARGETARCH} \
    go build -buildvcs=false -trimpath -ldflags "-s -w" \
    -o /out/monofs-pqkey ./cmd/monofs-pqkey

FROM alpine:3.21
RUN apk add --no-cache ca-certificates git curl jq
COPY --from=build /out/guardianctl /usr/local/bin/guardianctl
COPY --from=build /out/monofs-pqkey /usr/local/bin/monofs-pqkey
COPY deploy/partitions/legacy-observability /partitions/legacy-observability
COPY deploy/partitions/platform /partitions/platform
COPY deploy/bootstrap/push-partitions.sh /usr/local/bin/push-partitions.sh
RUN chmod +x /usr/local/bin/push-partitions.sh
ENTRYPOINT ["/usr/local/bin/push-partitions.sh"]
