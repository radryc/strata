# Tiny filesystem-backed S3 emulator for local distributed MonoFS testing.
# Build context is the strata repository root:
#   docker build -f deploy/s3-emulator/Dockerfile -t strata/s3-emulator:dev .
FROM --platform=$BUILDPLATFORM golang:1.26.12-alpine AS build

ARG TARGETOS=linux
ARG TARGETARCH=amd64
WORKDIR /src
COPY go.mod ./
COPY cmd/s3-emulator ./cmd/s3-emulator
RUN CGO_ENABLED=0 GOOS=${TARGETOS} GOARCH=${TARGETARCH} \
    go build -trimpath -ldflags "-s -w" -o /out/s3-emulator ./cmd/s3-emulator

FROM scratch
COPY --from=build /out/s3-emulator /s3-emulator
EXPOSE 9000
ENTRYPOINT ["/s3-emulator"]
