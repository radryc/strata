#!/usr/bin/env bash
# Check the host tools Strata needs, and optionally install the missing ones.
#
# Usage:
#   ./scripts/ensure-deps.sh                  check, then offer to install
#   ./scripts/ensure-deps.sh --check          check only (non-zero if missing)
#   ./scripts/ensure-deps.sh --yes            install without prompting
#   ./scripts/ensure-deps.sh --need go,helm   check only these tools
#   ./scripts/ensure-deps.sh --cluster k3d    local cluster flavour (kind|k3d|existing)
#
# Default checks: go, kubectl, helm, plus docker + kind (or k3d) for local
# clusters. With --cluster existing only go, kubectl, and helm are checked.
#
# Environment:
#   STRATA_DEPS_YES=1         same as --yes
#   STRATA_DEPS_NO_INSTALL=1  same as --check
#
# Installs are opt-in: the script always asks first (unless --yes) and never
# runs when stdin is not a terminal.
set -euo pipefail

CHECK_ONLY="${STRATA_DEPS_NO_INSTALL:-0}"
ASSUME_YES="${STRATA_DEPS_YES:-0}"
NEED=""
CLUSTER="kind"

usage() {
  cat <<'EOF'
Check the host tools Strata needs, and optionally install the missing ones.

Usage:
  ./scripts/ensure-deps.sh                  check, then offer to install
  ./scripts/ensure-deps.sh --check          check only (non-zero if missing)
  ./scripts/ensure-deps.sh --yes            install without prompting
  ./scripts/ensure-deps.sh --need go,helm   check only these tools
  ./scripts/ensure-deps.sh --cluster k3d    local cluster flavour (kind|k3d|existing)

Default checks: go, kubectl, helm, plus docker + kind (or k3d) for local
clusters. With --cluster existing only go, kubectl, and helm are checked.
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --check) CHECK_ONLY=1 ;;
    --yes|-y) ASSUME_YES=1 ;;
    --need) shift; [ $# -gt 0 ] || { echo "error: --need requires a value" >&2; exit 2; }; NEED="$1" ;;
    --need=*) NEED="${1#--need=}" ;;
    --cluster) shift; [ $# -gt 0 ] || { echo "error: --cluster requires a value" >&2; exit 2; }; CLUSTER="$1" ;;
    --cluster=*) CLUSTER="${1#--cluster=}" ;;
    --help|-h) usage; exit 0 ;;
    *) echo "error: unknown argument $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

say() { printf '%s\n' "$*"; }
warn() { printf 'warning: %s\n' "$*" >&2; }
die() { printf 'error: %s\n' "$*" >&2; exit 2; }

WORKDIR=""
cleanup() {
  if [ -n "$WORKDIR" ]; then rm -rf "$WORKDIR"; fi
  return 0
}
trap cleanup EXIT

have() { command -v "$1" >/dev/null 2>&1; }

# --- defaults -------------------------------------------------------------

case "$CLUSTER" in
  kind|k3d|existing) ;;
  *) die "unknown --cluster $CLUSTER (use kind, k3d, or existing)" ;;
esac

if [ -z "$NEED" ]; then
  NEED="go kubectl helm"
  case "$CLUSTER" in
    kind) NEED="$NEED docker kind" ;;
    k3d) NEED="$NEED docker k3d" ;;
    existing) ;;
  esac
else
  NEED="$(printf '%s' "$NEED" | tr ',' ' ')"
fi

min_version() {
  case "$1" in
    go) echo "1.24" ;;
    helm) echo "3.12" ;;
    *) echo "" ;;
  esac
}

tool_why() {
  case "$1" in
    go) echo "build the strata CLI" ;;
    docker) echo "run the kind/k3d containers" ;;
    kubectl) echo "talk to the cluster" ;;
    helm) echo "install the Strata Helm chart" ;;
    kind) echo "create the local kind cluster" ;;
    k3d) echo "create the local k3d cluster" ;;
    git) echo "clone the sibling repositories" ;;
    *) echo "required by Strata" ;;
  esac
}

tool_hint() {
  case "$1" in
    go) echo "https://go.dev/dl/" ;;
    docker) echo "https://docs.docker.com/engine/install/" ;;
    kubectl) echo "https://kubernetes.io/docs/tasks/tools/" ;;
    helm) echo "https://helm.sh/docs/intro/install/" ;;
    kind) echo "https://kind.sigs.k8s.io/docs/user/quick-start/#installation" ;;
    k3d) echo "https://k3d.io/#installation" ;;
    git) echo "https://git-scm.com/downloads" ;;
    *) echo "" ;;
  esac
}

tool_version() {
  case "$1" in
    go) go version 2>/dev/null | awk '{print $3}' | sed 's/^go//' ;;
    helm) helm version --short 2>/dev/null | sed 's/^v//; s/[-+].*$//' ;;
    kubectl) kubectl version --client 2>/dev/null | awk 'NR==1{print $3}' | sed 's/^v//' ;;
    kind) kind version 2>/dev/null | awk '{print $2}' | sed 's/^v//' ;;
    k3d) k3d version 2>/dev/null | awk '/k3d version/{print $3; exit}' | sed 's/^v//' ;;
    docker) docker --version 2>/dev/null | sed -n 's/^Docker version \([^,]*\),.*/\1/p' ;;
    *) echo "" ;;
  esac
}

# version_ge HAVE NEED
version_ge() {
  [ -n "$1" ] || return 1
  [ "$(printf '%s\n%s\n' "$2" "$1" | sort -V | head -n1)" = "$2" ]
}

# check_tool returns 0 when the tool is ready, otherwise prints the status on
# stdout and returns 1.
check_tool() {
  local tool="$1" version min
  if ! have "$tool"; then
    echo "missing"
    return 1
  fi
  version="$(tool_version "$tool")"
  min="$(min_version "$tool")"
  if [ -n "$min" ] && ! version_ge "$version" "$min"; then
    echo "outdated $version"
    return 1
  fi
  if [ "$tool" = docker ] && ! docker info >/dev/null 2>&1; then
    echo "daemon-down"
    return 1
  fi
  echo "ok ${version:-installed}"
  return 0
}

print_status() {
  local tool="$1" status="$2" detail="${3:-}"
  case "$status" in
    ok) printf '  %-8s ok           %s\n' "$tool" "$detail" ;;
    missing) printf '  %-8s MISSING      %s\n' "$tool" "$(tool_why "$tool")" ;;
    outdated) printf '  %-8s OUTDATED     %s (need %s+)\n' "$tool" "$detail" "$(min_version "$tool")" ;;
    daemon-down) printf '  %-8s NOT RUNNING  docker daemon is not reachable (start it or join the docker group)\n' "$tool" ;;
    *) printf '  %-8s %s\n' "$tool" "$status" ;;
  esac
}

# --- downloads ------------------------------------------------------------

download() { # url dest
  if have curl; then
    curl -fsSL --retry 3 -o "$2" "$1"
  elif have wget; then
    wget -q -O "$2" "$1"
  else
    die "curl or wget is required to download $1"
  fi
}

download_text() { # url
  if have curl; then
    curl -fsSL --retry 3 "$1"
  elif have wget; then
    wget -qO- "$1"
  else
    die "curl or wget is required to download $1"
  fi
}

as_root() {
  if [ "$(id -u)" -eq 0 ]; then
    "$@"
  elif have sudo; then
    sudo "$@"
  else
    die "root privileges are required to run: $* (install sudo or re-run as root)"
  fi
}

linux_arch() {
  case "$(uname -m)" in
    x86_64|amd64) echo "amd64" ;;
    aarch64|arm64) echo "arm64" ;;
    armv7l|armv6l) echo "arm" ;;
    *) die "unsupported architecture: $(uname -m)" ;;
  esac
}

# --- installers -----------------------------------------------------------

install_macos() {
  local tool="$1"
  if ! have brew; then
    warn "Homebrew is required for automatic installs on macOS; install it from https://brew.sh and re-run."
    return 1
  fi
  case "$tool" in
    docker) brew install --cask docker ;;
    *) brew install "$tool" ;;
  esac
}

start_docker() {
  docker info >/dev/null 2>&1 && return 0
  if have systemctl && [ -d /run/systemd/system ]; then
    as_root systemctl enable --now docker && return 0
  fi
  if have service; then
    as_root service docker start && return 0
  fi
  return 1
}

install_linux_docker() {
  if have apt-get; then
    as_root apt-get update
    as_root env DEBIAN_FRONTEND=noninteractive apt-get install -y docker.io
  elif have dnf; then
    as_root dnf install -y docker
  elif have yum; then
    as_root yum install -y docker
  elif have pacman; then
    as_root pacman -S --noconfirm docker
  elif have zypper; then
    as_root zypper install -y docker
  elif have apk; then
    as_root apk add docker
  else
    warn "no supported package manager found (apt, dnf, yum, pacman, zypper, apk); install Docker manually."
    return 1
  fi

  if [ "$(id -u)" -ne 0 ] && have usermod; then
    as_root usermod -aG docker "$(id -un)" || warn "could not add $(id -un) to the docker group"
  fi
  if ! start_docker; then
    warn "Docker is installed but the daemon is not running. Start it with: sudo systemctl start docker"
    return 1
  fi
  if ! docker info >/dev/null 2>&1; then
    warn "Docker is running but this shell cannot use it yet."
    warn "Log out and back in (or run 'newgrp docker') before running 'strata up'."
    return 1
  fi
}

install_linux() {
  local tool="$1" arch tmp version
  arch="$(linux_arch)"
  tmp="$WORKDIR"
  [ -n "$tmp" ] || { tmp="$(mktemp -d)"; WORKDIR="$tmp"; }

  case "$tool" in
    go)
      version="$(download_text 'https://go.dev/VERSION?m=text' | head -n1)"
      [ -n "$version" ] || { warn "could not resolve the latest Go version"; return 1; }
      say "Downloading ${version} for linux/${arch} ..."
      download "https://go.dev/dl/${version}.linux-${arch}.tar.gz" "$tmp/go.tgz"
      as_root rm -rf /usr/local/go
      as_root tar -C /usr/local -xzf "$tmp/go.tgz"
      as_root ln -sf /usr/local/go/bin/go /usr/local/bin/go
      as_root ln -sf /usr/local/go/bin/gofmt /usr/local/bin/gofmt
      ;;
    helm)
      say "Downloading the Helm installer ..."
      download "https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3" "$tmp/get-helm-3"
      as_root bash "$tmp/get-helm-3"
      ;;
    kubectl)
      version="$(download_text 'https://dl.k8s.io/release/stable.txt')"
      [ -n "$version" ] || { warn "could not resolve the latest kubectl version"; return 1; }
      say "Downloading kubectl ${version} for linux/${arch} ..."
      download "https://dl.k8s.io/release/${version}/bin/linux/${arch}/kubectl" "$tmp/kubectl"
      as_root install -m 0755 "$tmp/kubectl" /usr/local/bin/kubectl
      ;;
    kind)
      say "Downloading kind for linux/${arch} ..."
      download "https://kind.sigs.k8s.io/dl/latest/kind-linux-${arch}" "$tmp/kind"
      as_root install -m 0755 "$tmp/kind" /usr/local/bin/kind
      ;;
    k3d)
      say "Downloading the k3d installer ..."
      download "https://raw.githubusercontent.com/k3d-io/k3d/main/install.sh" "$tmp/k3d-install.sh"
      as_root env K3D_INSTALL_DIR=/usr/local/bin bash "$tmp/k3d-install.sh"
      ;;
    docker)
      install_linux_docker
      ;;
    *)
      warn "no automatic installer for $tool; install it from $(tool_hint "$tool")"
      return 1
      ;;
  esac
}

install_tool() {
  local tool="$1"
  say "Installing $tool ..."
  case "$(uname -s)" in
    Darwin) install_macos "$tool" ;;
    Linux) install_linux "$tool" ;;
    *)
      warn "automatic installs are not supported on $(uname -s); install $tool from $(tool_hint "$tool")"
      return 1
      ;;
  esac
  hash -r 2>/dev/null || true
}

# --- prompts --------------------------------------------------------------

confirm() {
  [ "$ASSUME_YES" -eq 1 ] && return 0
  [ -t 0 ] || return 1
  local answer
  printf '%s [y/N] ' "$1"
  read -r answer || return 1
  case "$answer" in
    y|Y|yes|YES|Yes) return 0 ;;
    *) return 1 ;;
  esac
}

print_hints() {
  local tool
  for tool in "$@"; do
    printf '  - %-8s %s\n' "$tool" "$(tool_hint "$tool")"
  done
}

# --- main -----------------------------------------------------------------

issues=()
say "== Strata prerequisites =="
for tool in $NEED; do
  status="$(check_tool "$tool")" || true
  read -r state detail <<<"$status"
  print_status "$tool" "$state" "${detail:-}"
  [ "$state" = ok ] || issues+=("$tool")
done

if [ ${#issues[@]} -eq 0 ]; then
  say ""
  say "All prerequisites are installed."
  exit 0
fi

if [ "$CHECK_ONLY" -eq 1 ]; then
  say ""
  say "Missing prerequisites: ${issues[*]}"
  print_hints "${issues[@]}"
  say ""
  say "Run 'make deps' (or ./scripts/ensure-deps.sh) to install them."
  exit 1
fi

if [ "$ASSUME_YES" -ne 1 ] && [ ! -t 0 ]; then
  say ""
  say "Missing prerequisites: ${issues[*]}"
  say "Not running interactively, so nothing was installed. Install manually:"
  print_hints "${issues[@]}"
  exit 1
fi

failed=()
for tool in "${issues[@]}"; do
  say ""
  if ! confirm "Install $tool ($(tool_why "$tool"))?"; then
    say "Skipped $tool."
    failed+=("$tool")
    continue
  fi
  if install_tool "$tool" && check_tool "$tool" >/dev/null; then
    say "$tool is ready."
  else
    failed+=("$tool")
    warn "$tool is still not usable; install it from $(tool_hint "$tool")"
  fi
done

if [ ${#failed[@]} -gt 0 ]; then
  say ""
  say "Still missing: ${failed[*]}"
  print_hints "${failed[@]}"
  exit 1
fi

say ""
say "All prerequisites are installed."
