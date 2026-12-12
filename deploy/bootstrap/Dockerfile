# Builds the one-shot bootstrap image used by the Helm post-install Job:
# guardianctl + the Core SRE partition bundle.
#
# Build context is the workspace root (the public strata checkout plus the
# sibling source repos), e.g.:
#   docker build -f strata/deploy/bootstrap/Dockerfile -t ghcr.io/radryc/strata/strata-bootstrap:dev .
FROM golang:1.26.11 AS build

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

FROM alpine:3.21
RUN apk add --no-cache ca-certificates git curl jq
COPY --from=build /out/guardianctl /usr/local/bin/guardianctl
COPY deploy/partitions/core-sre /partitions/core-sre
COPY deploy/bootstrap/push-core-sre.sh /usr/local/bin/push-core-sre.sh
RUN chmod +x /usr/local/bin/push-core-sre.sh
ENTRYPOINT ["/usr/local/bin/push-core-sre.sh"]
