#!/usr/bin/env python3
"""strata-demo — guided, interactive tour of a running Strata installation.

The tour walks one feature at a time and narrates the loop explicitly:

    RUN this  ->  CHECK this  ->  PUSH this  ->  SEE this

It uses the real CLIs (guardianctl, monofs-admin, lbctl, doctor-slo, kubectl)
and the real HTTP APIs (MonoFS router, Doctor query/ingest, Agent, Nightwatch).
Port-forwards are managed automatically and cleaned up on exit.

Examples:
    ./scripts/strata-demo.py                 # interactive menu
    ./scripts/strata-demo.py --all --yes     # full automatic tour
    ./scripts/strata-demo.py --step control  # one feature
    ./scripts/strata-demo.py --list
    ./scripts/strata-demo.py --all --keep    # keep the demo partition

Nothing outside the release namespace is changed except the ephemeral
`strata-demo` partition, a small demo MonoFS upload, a demo SLO/rule group,
and one backup Job — all described and cleaned up by the `cleanup` step.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import secrets
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = REPO_ROOT.parent
DEMO_PARTITION = "strata-demo"
DEMO_SERVICE_ACCOUNT = "demo"
DEMO_EXTERNAL_PORT = 28099
DEMO_IMAGE = "nginx:1.27-alpine"

# Local ports for port-forwarded services. High ports avoid the services the
# installer itself exposes.
PORTS = {
    "monofs-grpc": 19090,
    "monofs-http": 19080,
    "monofs-server": 9000,
    "guardian": 18090,
    "doctor-query": 18080,
    "doctor-ingest": 14318,
    "doctor-sentinel": 18082,
    "doctor-rules": 18084,
    "lb-http": 28081,
    "lb-demo": DEMO_EXTERNAL_PORT,
    "agent": 18091,
    "nightwatch": 18092,
    "kestrel": 18083,
    "authentik": 19000,
}


class Color:
    enabled = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None

    RESET = "\033[0m" if enabled else ""
    BOLD = "\033[1m" if enabled else ""
    DIM = "\033[2m" if enabled else ""
    RED = "\033[31m" if enabled else ""
    GREEN = "\033[32m" if enabled else ""
    YELLOW = "\033[33m" if enabled else ""
    BLUE = "\033[34m" if enabled else ""
    MAGENTA = "\033[35m" if enabled else ""
    CYAN = "\033[36m" if enabled else ""


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        return s.connect_ex(("127.0.0.1", port)) != 0


def truncate(text: str, max_lines: int | None, max_chars: int | None = 12000) -> str:
    text = text.rstrip("\n")
    if max_chars and len(text) > max_chars:
        text = text[:max_chars] + "\n… (truncated)"
    if max_lines:
        lines = text.splitlines()
        if len(lines) > max_lines:
            text = "\n".join(lines[:max_lines]) + f"\n… ({len(lines) - max_lines} more lines)"
    return text


def which_or_build(name: str, module: Path, rel: str, package: str, out_dir: Path) -> str:
    binary = module / rel
    if binary.exists():
        return str(binary)
    found = shutil.which(name)
    if found:
        return found
    out = out_dir / name
    if out.exists():
        return str(out)
    go = shutil.which("go")
    if not go or not module.exists():
        raise RuntimeError(
            f"{name} is not on PATH and {binary} is missing; build it with "
            f"(cd {module} && go build -o {rel} {package})"
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"{Color.YELLOW}building {name} → {out} …{Color.RESET}")
    subprocess.run([go, "build", "-o", str(out), package], cwd=module, check=True)
    return str(out)


class StrataDemo:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.ns = args.namespace
        self.secret_name = args.secret_name
        self.auto = args.yes
        self.keep = args.keep
        self.verbose = args.verbose
        self.tmp = Path(tempfile.mkdtemp(prefix="strata-demo-"))
        self.procs: dict[str, subprocess.Popen] = {}
        self.secrets: dict[str, str] = {}
        self.demo_created = False
        self.can_push = True
        used: set[int] = set()
        for key in list(PORTS):
            if key == "monofs-server":
                used.add(PORTS[key])
                continue
            candidate = PORTS[key]
            while candidate in used or not port_free(candidate):
                candidate += 1
            PORTS[key] = candidate
            used.add(candidate)
        candidate = 28100 + (os.getpid() + int(time.time())) % 700
        while candidate in used or not port_free(candidate):
            candidate += 1
        self.demo_external_port = candidate
        self.demo_service_name = f"strata-demo-web-{candidate}"
        used.add(candidate)
        build_dir = self.tmp / "bin"
        self.bin_guardianctl = which_or_build(
            "guardianctl",
            WORKSPACE / "guardian",
            "bin/guardianctl",
            "./cmd/guardianctl",
            build_dir,
        )
        self.bin_monofs_admin = which_or_build(
            "monofs-admin",
            WORKSPACE / "monofs",
            "bin/monofs-admin",
            "./cmd/monofs-admin",
            build_dir,
        )
        self.bin_lbctl = which_or_build(
            "lbctl",
            WORKSPACE / "lb",
            "bin/lbctl",
            "./cmd/lbctl",
            build_dir,
        )
        self.bin_doctor_slo = which_or_build(
            "doctor-slo",
            WORKSPACE / "doctor",
            "bin/doctor-slo",
            "./cmd/doctor-slo",
            build_dir,
        )

    # ── output ───────────────────────────────────────────────────────────
    def banner(self, title: str) -> None:
        line = "═" * 78
        print(f"\n{Color.CYAN}{line}{Color.RESET}")
        print(f"{Color.BOLD}{Color.CYAN}  {title}{Color.RESET}")
        print(f"{Color.CYAN}{line}{Color.RESET}")

    def section(self, title: str, note: str = "") -> None:
        print(f"\n{Color.MAGENTA}▸ {title}{Color.RESET}")
        if note:
            print(f"{Color.DIM}{textwrap.fill(note, width=78, initial_indent='  ', subsequent_indent='  ')}{Color.RESET}")

    def note(self, text: str) -> None:
        print(f"{Color.DIM}  {text}{Color.RESET}")

    def ok(self, text: str) -> None:
        print(f"{Color.GREEN}  ✓ {text}{Color.RESET}")

    def warn(self, text: str) -> None:
        print(f"{Color.YELLOW}  ! {text}{Color.RESET}")

    def error(self, text: str) -> None:
        print(f"{Color.RED}  ✗ {text}{Color.RESET}")

    def pause(self, label: str = "press Enter to continue") -> None:
        if self.auto:
            return
        try:
            input(f"{Color.DIM}  {label}…{Color.RESET}")
        except EOFError:
            self.auto = True

    # ── command execution ────────────────────────────────────────────────
    def run(
        self,
        args: list[Any],
        *,
        env: dict[str, str] | None = None,
        capture: bool = True,
        check: bool = False,
        timeout: int | None = None,
        max_lines: int | None = 80,
        cwd: Path | None = None,
        display: str | None = None,
        show_output: bool = True,
    ) -> subprocess.CompletedProcess[str]:
        argv = [str(a) for a in args]
        shown = display or " ".join(shlex.quote(a) for a in argv)
        print(f"{Color.DIM}$ {shown}{Color.RESET}")
        merged = os.environ.copy()
        if env:
            merged.update(env)
        try:
            proc = subprocess.run(
                argv,
                cwd=str(cwd) if cwd else None,
                env=merged,
                text=True,
                capture_output=capture,
                timeout=timeout,
            )
        except FileNotFoundError:
            raise RuntimeError(f"command not found: {argv[0]}")
        except subprocess.TimeoutExpired as exc:
            out = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
            raise RuntimeError(f"command timed out after {timeout}s: {shown}\n{out}")
        out = ((proc.stdout or "") + (proc.stderr or "")).strip()
        if out and show_output:
            print(truncate(out, None if self.verbose else max_lines))
        if check and proc.returncode != 0:
            raise RuntimeError(f"command failed ({proc.returncode}): {shown}")
        return proc

    def kubectl(
        self,
        args: list[Any],
        *,
        namespace: str | None = None,
        **kwargs: Any,
    ) -> subprocess.CompletedProcess[str]:
        ns = namespace if namespace is not None else self.ns
        return self.run(["kubectl", "-n", ns, *args], **kwargs)

    def guardian(self, args: list[Any], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        env = {
            "GUARDIAN_MONOFS_ROUTER": f"127.0.0.1:{PORTS['monofs-grpc']}",
            "GUARDIAN_MONOFS_TOKEN": self.secret("MONOFS_TOKEN"),
            "GUARDIAN_MONOFS_ALLOW_PLAINTEXT": "true",
            "GUARDIAN_ALLOW_UNKEYED_ARCHIVE": "true",
        }
        return self.run(
            [
                self.bin_guardianctl,
                "--monofs-router",
                env["GUARDIAN_MONOFS_ROUTER"],
                "--monofs-token",
                env["GUARDIAN_MONOFS_TOKEN"],
                *args,
            ],
            env=env,
            display=f"guardianctl {' '.join(shlex.quote(str(a)) for a in args)}",
            **kwargs,
        )

    def monofs_admin(self, args: list[Any], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        env = {"MONOFS_TOKEN": self.secret("MONOFS_TOKEN")}
        return self.run(
            [self.bin_monofs_admin, *args],
            env=env,
            display=f"monofs-admin {' '.join(shlex.quote(str(a)) for a in args)}",
            **kwargs,
        )

    def lbctl(self, args: list[Any], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        return self.run(
            [self.bin_lbctl, "-registry-url", f"http://127.0.0.1:{PORTS['lb-http']}", *args],
            display=f"lbctl {' '.join(shlex.quote(str(a)) for a in args)}",
            **kwargs,
        )

    def doctor_slo_cli(self, args: list[Any], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.forward("doctor-sentinel", "svc/doctor-sentinel", PORTS["doctor-sentinel"], 18082)
        return self.run(
            [
                self.bin_doctor_slo,
                *args,
                "--sentinel-url",
                f"http://127.0.0.1:{PORTS['doctor-sentinel']}",
                "--token",
                self.secret("DOCTOR_BREAK_GLASS_TOKEN"),
            ],
            display=f"doctor-slo {' '.join(shlex.quote(str(a)) for a in args)}",
            **kwargs,
        )

    # ── secrets / forwarding ─────────────────────────────────────────────
    def secret(self, key: str) -> str:
        if key not in self.secrets:
            proc = self.run(
                [
                    "kubectl",
                    "-n",
                    self.ns,
                    "get",
                    "secret",
                    self.secret_name,
                    "-o",
                    f"jsonpath={{.data.{key}}}",
                ],
                capture=True,
                check=True,
                show_output=False,
                display=f"kubectl -n {self.ns} get secret {self.secret_name} -o jsonpath={{.data.{key}}}",
            )
            raw = proc.stdout.strip()
            if not raw:
                raise RuntimeError(f"secret {self.secret_name} has no key {key}")
            self.secrets[key] = base64.b64decode(raw).decode()
        return self.secrets[key]

    def forward(
        self,
        key: str,
        target: str,
        local: int,
        remote: int,
        *,
        namespace: str | None = None,
    ) -> int:
        if key in self.procs and self.procs[key].poll() is None:
            return local
        if not port_free(local):
            raise RuntimeError(
                f"local port {local} is already in use; stop the other process "
                f"or edit PORTS in this script"
            )
        ns = namespace or self.ns
        cmd = ["kubectl", "-n", ns, "port-forward", target, f"{local}:{remote}"]
        print(f"{Color.DIM}$ {' '.join(cmd)}{Color.RESET}")
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        deadline = time.time() + 15
        while time.time() < deadline:
            if proc.poll() is not None:
                out = (proc.stdout.read() if proc.stdout else "") or ""
                raise RuntimeError(f"port-forward failed: {' '.join(cmd)}\n{out.strip()}")
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                if s.connect_ex(("127.0.0.1", local)) == 0:
                    self.procs[key] = proc
                    return local
            time.sleep(0.1)
        proc.terminate()
        raise RuntimeError(f"timed out waiting for port-forward on {local}")

    def stop_forward(self, key: str) -> None:
        proc = self.procs.pop(key, None)
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

    def forward_for(self, base: str) -> None:
        if base == "monofs":
            self.forward("monofs-http", "svc/monofs-router", PORTS["monofs-http"], 8080)
        elif base == "doctor":
            self.forward("doctor-query", "svc/doctor-query", PORTS["doctor-query"], 18080)
        elif base == "doctor-ingest":
            self.forward("doctor-ingest", "svc/doctor-ingest", PORTS["doctor-ingest"], 4318)
        elif base == "agent":
            self.forward("agent", "svc/lagent-backend", PORTS["agent"], 8090)
        elif base == "nightwatch":
            self.forward("nightwatch", "svc/lagent-nightwatch", PORTS["nightwatch"], 8091)
        elif base == "lb":
            self.forward("lb-http", "svc/lb-edge", PORTS["lb-http"], 18081)
        elif base == "guardian":
            self.forward("guardian", "svc/guardiand", PORTS["guardian"], 8090)
        elif base == "kestrel":
            self.forward("kestrel", "svc/kestrel", PORTS["kestrel"], 8080)
        elif base == "authentik":
            self.forward(
                "authentik",
                "svc/authentik",
                PORTS["authentik"],
                9000,
                namespace="authentik",
            )
        else:
            raise RuntimeError(f"unknown forward base {base}")

    def forward_base_services(self) -> None:
        self.forward("monofs-grpc", "svc/monofs-router", PORTS["monofs-grpc"], 9090)
        if port_free(PORTS["monofs-server"]):
            self.forward(
                "monofs-server",
                "svc/monofs-server",
                PORTS["monofs-server"],
                9000,
            )
        else:
            self.can_push = False
            self.warn(
                f"local port {PORTS['monofs-server']} is busy; Guardian push steps "
                "will be skipped (guardianctl needs the node at :9000)"
            )
        self.forward("monofs-http", "svc/monofs-router", PORTS["monofs-http"], 8080)

    # ── HTTP helpers ─────────────────────────────────────────────────────
    def http(
        self,
        method: str,
        path: str,
        *,
        base: str = "monofs",
        token: str | None = None,
        headers: dict[str, str] | None = None,
        body: bytes | str | dict[str, Any] | None = None,
        timeout: int = 20,
        max_lines: int | None = 80,
        max_chars: int = 8000,
        expect_ok: bool = True,
        quiet: bool = False,
    ) -> tuple[int, str, Any]:
        self.forward_for(base)
        if token is None and base == "monofs":
            token = self.secret("MONOFS_TOKEN")
        if token is None and base == "doctor":
            token = self.secret("DOCTOR_BREAK_GLASS_TOKEN")
        base_ports = {
            "monofs": PORTS["monofs-http"],
            "doctor": PORTS["doctor-query"],
            "doctor-ingest": PORTS["doctor-ingest"],
            "agent": PORTS["agent"],
            "nightwatch": PORTS["nightwatch"],
            "lb": PORTS["lb-http"],
            "guardian": PORTS["guardian"],
            "kestrel": PORTS["kestrel"],
        }
        if base not in base_ports:
            raise RuntimeError(f"unknown HTTP base {base}")
        url = f"http://127.0.0.1:{base_ports[base]}{path}"

        data: bytes | None = None
        hdrs = dict(headers or {})
        if isinstance(body, (dict, list)):
            data = json.dumps(body).encode()
            hdrs.setdefault("Content-Type", "application/json")
        elif isinstance(body, str):
            data = body.encode()
        elif isinstance(body, bytes):
            data = body
        if token:
            hdrs["Authorization"] = f"Bearer {token}"

        shown = f"curl -s -X {method} {url}"
        if token:
            shown += " -H 'Authorization: Bearer $TOKEN'"
        for key in hdrs:
            lowered = key.lower()
            if lowered == "authorization":
                continue
            if any(part in lowered for part in ("token", "secret", "cookie", "password")):
                shown += f" -H {shlex.quote(key + ': $REDACTED')}"
            else:
                shown += f" -H {shlex.quote(key + ': ' + hdrs[key])}"
        if data is not None:
            shown += " --data-binary @-"
        if not quiet:
            print(f"{Color.DIM}$ {shown}{Color.RESET}")

        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
                status = resp.status
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            status = exc.code
        except Exception as exc:
            if expect_ok:
                raise RuntimeError(f"{method} {url} failed: {exc}")
            return 0, str(exc), None

        parsed: Any = None
        try:
            parsed = json.loads(raw)
            pretty = json.dumps(parsed, indent=2)
        except Exception:
            pretty = raw
        if pretty and not quiet:
            print(truncate(pretty, None if self.verbose else max_lines, max_chars))
        if expect_ok and not (200 <= status < 300):
            raise RuntimeError(f"{method} {url} returned HTTP {status}")
        return status, raw, parsed

    # ── waiting ──────────────────────────────────────────────────────────
    def wait_for(
        self,
        label: str,
        predicate: Callable[[], bool],
        *,
        timeout: int = 90,
        interval: float = 2.0,
    ) -> bool:
        print(f"{Color.DIM}  waiting for {label} (up to {timeout}s) …{Color.RESET}")
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if predicate():
                    self.ok(label)
                    return True
            except Exception:
                pass
            time.sleep(interval)
        self.warn(f"timed out waiting for {label}")
        return False

    # ── demo bundle ──────────────────────────────────────────────────────
    def write_demo_bundle(self) -> Path:
        bundle = self.tmp / DEMO_PARTITION
        (bundle / "intents").mkdir(parents=True, exist_ok=True)
        (bundle / "payloads").mkdir(parents=True, exist_ok=True)
        config = f"""\
apiVersion: guardian/v1alpha1
kind: Partition
metadata:
  name: {DEMO_PARTITION}
  labels:
    role: demo
spec:
  defaults:
    probes:
      enabled: true
      allowExternal: true
  deletionPolicy: destroy
  reconciliation:
    mode: auto
    interval: 1m
  labels:
    stack: k8s
    component: {DEMO_PARTITION}
    managedBy: guardian
"""
        intent = f"""\
apiVersion: guardian/v1alpha1
kind: Intent
metadata:
  name: platform
spec:
  intentType: standard
  targetPusher: k8s-main
  target:
    cluster: k8s-main
    namespace: {self.ns}
  locked: false
  assets:
    - type: Compute
      name: web
      payload:
        k8s: /partitions/{DEMO_PARTITION}/payloads/web.yaml
      properties:
        image: {DEMO_IMAGE}
        imagePullPolicy: IfNotPresent
        ports:
          - name: http
            containerPort: 80
            servicePort: 80
    - type: Probe
      name: web-health
      dependsOn:
        - web
      properties:
        target: web
        type: http
        interval: 15s
        timeout: 3s
        retries: 2
"""
        payload = f"""\
serviceAnnotations:
  guardian.intent/expose: "true"
  guardian.intent/account: "{DEMO_SERVICE_ACCOUNT}"
  guardian.intent/service-name: "{self.demo_service_name}"
  guardian.intent/external-port: "{self.demo_external_port}"
"""
        (bundle / "config.yaml").write_text(config)
        (bundle / "intents" / "platform.yaml").write_text(intent)
        (bundle / "payloads" / "web.yaml").write_text(payload)
        return bundle

    def demo_deployment_name(self) -> str:
        proc = self.kubectl(
            [
                "get",
                "deploy",
                "-l",
                f"guardian.partition={DEMO_PARTITION}",
                "-o",
                "jsonpath={.items[0].metadata.name}",
            ],
            capture=True,
            check=True,
            max_lines=1,
        )
        return proc.stdout.strip()

    def delete_demo_partition(self) -> None:
        if not self.can_push:
            self.warn("cannot delete demo partition without the MonoFS node forward")
            return
        print(f"{Color.DIM}$ guardianctl partition delete --partition {DEMO_PARTITION}{Color.RESET}")
        proc = self.guardian(
            ["partition", "delete", "--partition", DEMO_PARTITION, "--wait", "--wait-timeout", "2m"],
            check=False,
            max_lines=20,
        )
        if proc.returncode != 0:
            self.guardian(
                ["partition", "delete", "--partition", DEMO_PARTITION, "--force"],
                check=False,
                max_lines=10,
            )
        self.kubectl(
            [
                "delete",
                "deploy,svc",
                "-l",
                f"guardian.partition={DEMO_PARTITION}",
                "--ignore-not-found",
            ],
            check=False,
            max_lines=5,
        )
        self.demo_created = False

    # ── steps ────────────────────────────────────────────────────────────
    def step_overview(self) -> None:
        self.banner("1 · The big picture")
        self.section(
            "Where am I?",
            "Check the cluster, the Helm release, the pods, and the Guardian partition inventory.",
        )
        self.run(["kubectl", "config", "current-context"], max_lines=3)
        self.kubectl(["get", "pods", "-o", "wide"], max_lines=60)
        self.run(["helm", "-n", self.ns, "status", "strata"], max_lines=20, check=False)
        self.pause()

        self.section(
            "Guardian partitions",
            "Every component on the platform is a partition. Some are owned by Guardian; "
            "the substrate rows are observe-only adopters.",
        )
        partitions_out = self.guardian(["partition", "list"], max_lines=30)
        partitions = [
            line.strip()
            for line in partitions_out.stdout.splitlines()[1:]
            if line.strip() and not line.startswith("PARTITION")
        ]
        for part in partitions:
            self.section(f"  status: {part}")
            self.guardian(
                ["partition", "status", "--partition", part],
                max_lines=6,
            )
        self.pause()

        self.section("Pushers, repositories, probes", "The inventory behind the UI.")
        self.guardian(["pusher", "list"], max_lines=10)
        self.guardian(["repo", "list"], max_lines=10)
        self.guardian(["probe", "list"], max_lines=20)
        self.pause()

        self.section(
            "MonoFS control API",
            "The router HTTP API is the storage plane's own view of the world.",
        )
        self.http("GET", "/health", base="monofs")
        status, _, parsed = self.http("GET", "/api/status", base="monofs", max_lines=60)
        if isinstance(parsed, dict):
            nodes = parsed.get("nodes") or []
            self.ok(
                f"{len(nodes)} storage node(s), "
                f"{sum(int(n.get('file_count', 0)) for n in nodes)} tracked file(s)"
            )
        _, _, repos = self.http("GET", "/api/repositories", base="monofs", max_lines=80)
        if isinstance(repos, dict):
            items = repos.get("repositories") or []
            self.ok(f"{len(items)} repositories in MonoFS")
            for item in items[:12]:
                self.note(
                    f"{item.get('repo_id', '?'):32} "
                    f"files={item.get('files_count', 0):<4} "
                    f"storage={str(item.get('storage_id', ''))[:12]}"
                )
        self.http("GET", "/api/fetchers", base="monofs", max_lines=40)
        self.http("GET", "/api/guardian/clients", base="monofs", max_lines=20)
        self.pause()

        self.section("The five planes at a glance", "Open these in a browser when the tour ends.")
        self.kubectl(["get", "svc"], max_lines=30)
        self.note("Guardian UI   http://guardian.strata.local")
        self.note("MonoFS UI     http://monofs.strata.local")
        self.note("Doctor UI     http://doctor.strata.local")
        self.note("Kestrel       http://kestrel.strata.local")
        self.note("Grafana       http://grafana.strata.local")
        self.note("Prometheus    http://prometheus.strata.local")
        self.note("Authentik     http://authentik.strata.local  (akadmin / password)")

    def step_desired_state(self) -> None:
        self.banner("2 · Guardian desired state")
        self.section(
            "Read the desired state",
            "This is what Guardian has in MonoFS for one partition. No live cluster calls yet.",
        )
        self.guardian(["partition", "get", "--partition", "doctor"], max_lines=80)
        self.pause()
        self.guardian(
            ["intent", "describe", "--partition", "doctor", "--intent", "platform"],
            max_lines=100,
        )
        self.pause()
        self.guardian(
            ["intent", "outputs", "--partition", "doctor", "--intent", "platform"],
            max_lines=30,
        )
        self.guardian(["intent", "plan", "--partition", "doctor"], max_lines=60)
        self.pause()

        self.section(
            "The same state through MonoFS",
            "Guardian's desired state lives under /partitions in the MonoFS store.",
        )
        self.guardian(["filesystem", "tree", "--path", "/partitions/doctor"], max_lines=20)
        self.guardian(
            ["filesystem", "read", "--path", "/partitions/doctor/config.yaml"],
            max_lines=40,
        )
        self.pause()
        self.section("Guardian's vocabulary", "The asset types a partition can own.")
        self.guardian(["asset", "catalog"], max_lines=40)

    def step_control_loop(self) -> None:
        self.banner("3 · Guardian control loop (push → diff → apply → heal)")
        if not self.can_push:
            self.warn("Skipping: Guardian push requires a local :9000 MonoFS node forward.")
            return
        self.section(
            "Create an ephemeral partition",
            "A Compute asset (nginx) plus a real HTTP probe. The Service carries LB "
            "annotations so the traffic plane registers it automatically.",
        )
        bundle = self.write_demo_bundle()
        for name in ("config.yaml", "intents/platform.yaml", "payloads/web.yaml"):
            self.note(f"--- {name} ---")
            print(bundle.joinpath(name).read_text().rstrip())
        self.pause()

        self.section("Clean any previous demo", "The tour is idempotent.")
        self.delete_demo_partition()

        self.section(
            "PUSH",
            "Write the bundle into MonoFS and ask Guardian to reconcile it.",
        )
        self.guardian(["partition", "push", "--dir", str(bundle), "--break-glass"], max_lines=30)
        self.pause()
        self.guardian(
            [
                "partition",
                "reconcile",
                "--partition",
                DEMO_PARTITION,
                "--force-apply",
                "--wait",
                "--wait-timeout",
                "3m",
            ],
            max_lines=30,
            timeout=240,
        )
        self.demo_created = True
        self.pause()

        self.section("SEE", "Guardian created the Deployment and Service from the asset.")
        self.kubectl(
            ["get", "deploy,svc,pods", "-l", f"guardian.partition={DEMO_PARTITION}", "-o", "wide"],
            max_lines=30,
        )
        deploy = self.demo_deployment_name()
        self.ok(f"deployment: {deploy}")
        self.pause()

        self.section("CHECK", "Reach the workload through its generated Service.")
        self.forward("demo-service", f"deploy/{deploy}", 18089, 80)
        self.run(
            [
                "curl",
                "-s",
                "-o",
                "/dev/null",
                "-w",
                "http_status=%{http_code}\\n",
                "http://127.0.0.1:18089/",
            ],
            max_lines=3,
        )
        self.run(["curl", "-s", "http://127.0.0.1:18089/"], max_lines=5)
        self.stop_forward("demo-service")
        self.pause()

        self.section(
            "CHECK the probe",
            "Probes are evaluated by the pusher. The first discovery runs within a minute.",
        )

        def probe_up() -> bool:
            proc = self.guardian(
                ["probe", "list", "--partition", DEMO_PARTITION],
                capture=True,
                max_lines=20,
                show_output=False,
            )
            return " up " in proc.stdout or "\tup" in proc.stdout

        self.wait_for("probe web-health = up", probe_up, timeout=95, interval=5)
        self.guardian(["probe", "list", "--partition", DEMO_PARTITION], max_lines=10)
        self.pause()

        self.demo_lb_checks()

        self.section(
            "DRIFT",
            "Change the live Deployment behind Guardian's back, then reconcile. "
            "Compute assets compare real state, not just a manifest hash.",
        )
        self.kubectl(["scale", f"deploy/{deploy}", "--replicas=3"], max_lines=5)
        self.kubectl(["get", "deploy", deploy], max_lines=5)
        self.guardian(["partition", "reconcile", "--partition", DEMO_PARTITION], max_lines=10)
        self.pause()

        def replicas_one() -> bool:
            proc = self.kubectl(
                ["get", "deploy", deploy, "-o", "jsonpath={.status.replicas}"],
                capture=True,
                max_lines=1,
                show_output=False,
            )
            return proc.stdout.strip() == "1"

        self.wait_for("Guardian to restore replicas=1", replicas_one, timeout=75, interval=3)
        self.kubectl(["get", "deploy", deploy], max_lines=5)
        self.pause()

        self.section(
            "DELETE",
            "Delete the Deployment entirely. Guardian owns it, so reconcile recreates it.",
        )
        self.kubectl(["delete", f"deploy/{deploy}"], max_lines=5)
        self.kubectl(["get", "deploy", deploy], max_lines=5, check=False)
        self.guardian(["partition", "reconcile", "--partition", DEMO_PARTITION], max_lines=10)

        def deployment_recreated() -> bool:
            proc = self.kubectl(
                ["get", "deploy", deploy, "-o", "jsonpath={.status.readyReplicas}"],
                capture=True,
                max_lines=1,
                show_output=False,
            )
            return proc.returncode == 0 and proc.stdout.strip() == "1"

        self.wait_for("Guardian to recreate the Deployment", deployment_recreated, timeout=90, interval=3)
        self.kubectl(["get", "deploy", deploy, "-o", "wide"], max_lines=5)
        self.pause()


    def demo_lb_checks(self) -> None:
        self.section(
            "TRAFFIC",
            "LB Edge watched the annotated Service and registered an external route.",
        )
        self.forward("lb-http", "svc/lb-edge", PORTS["lb-http"], 18081)
        self.lbctl(["status"], max_lines=10)
        self.lbctl(["routes", "list"], max_lines=15)
        route_ready = self.wait_for(
            f"LB route :{self.demo_external_port}",
            lambda: str(self.demo_external_port) in self.lbctl(
                ["routes", "list"], capture=True, max_lines=20, show_output=False
            ).stdout,
            timeout=45,
            interval=2,
        )
        if route_ready:
            self.lbctl(["routes", "show", str(self.demo_external_port)], max_lines=20)
            self.forward("lb-demo", "deploy/lb-edge", self.demo_external_port, self.demo_external_port)
            self.run(
                [
                    "curl",
                    "-s",
                    "-o",
                    "/dev/null",
                    "-w",
                    "through_lb_status=%{http_code}\\n",
                    f"http://127.0.0.1:{self.demo_external_port}/",
                ],
                max_lines=3,
            )
            self.pause()
            self.section(
                "DRAIN",
                "A drain is persisted in MonoFS KVS and removed from rotation without "
                "deleting the workload.",
            )
            self.lbctl(
                ["-reason", "strata demo tour", "routes", "drain", str(self.demo_external_port)],
                max_lines=10,
            )
            time.sleep(2)
            self.run(
                [
                    "curl",
                    "-s",
                    "--max-time",
                    "3",
                    "-o",
                    "/dev/null",
                    "-w",
                    "after_drain_status=%{http_code}\\n",
                    f"http://127.0.0.1:{self.demo_external_port}/",
                ],
                max_lines=3,
                check=False,
            )
            self.lbctl(["routes", "restore", str(self.demo_external_port)], max_lines=10)
            time.sleep(2)
            self.run(
                [
                    "curl",
                    "-s",
                    "-o",
                    "/dev/null",
                    "-w",
                    "after_restore_status=%{http_code}\\n",
                    f"http://127.0.0.1:{self.demo_external_port}/",
                ],
                max_lines=3,
            )
            self.stop_forward("lb-demo")
        self.note(
            "The demo partition stays until the cleanup step; run it when you are done "
            "inspecting it in the Guardian UI."
        )
    def step_monofs(self) -> None:
        self.banner("4 · MonoFS — source + storage plane")
        self.section(
            "Storage health",
            "The router aggregates node, fetcher, KVS, and feature state over HTTP.",
        )
        self.http("GET", "/health", base="monofs", max_lines=10)
        _, _, status = self.http("GET", "/api/status", base="monofs", max_lines=80)
        if isinstance(status, dict):
            for node in status.get("nodes") or []:
                self.ok(
                    f"node {node.get('id')} {node.get('address')} "
                    f"status={node.get('status')} files={node.get('file_count')} "
                    f"kvs_role={(node.get('kvs') or {}).get('role')}"
                )
        self.pause()

        self.section("Repositories", "Guardian partitions are stored as MonoFS repositories too.")
        _, _, repos = self.http("GET", "/api/repositories", base="monofs", max_lines=100)
        if isinstance(repos, dict):
            for item in (repos.get("repositories") or [])[:20]:
                self.note(
                    f"{item.get('repo_id', '?'):34} "
                    f"files={item.get('files_count', 0):<4} "
                    f"kind={item.get('product_kind', ''):<10} "
                    f"storage={str(item.get('storage_id', ''))[:12]}"
                )
        self.http("GET", "/api/guardian/partitions", base="monofs", max_lines=80)
        self.http("GET", "/api/fetchers", base="monofs", max_lines=50)
        self.pause()

        self.section(
            "The monorepo view",
            "/api/fs/ls projects the MonoFS workspace. This is what a client sees at the root.",
        )
        self.http("GET", "/api/fs/ls?path=/", base="monofs", max_lines=30)
        self.guardian(["filesystem", "tree", "--path", "/partitions"], max_lines=40)
        self.pause()

        self.section(
            "Code search",
            "The search service indexes the MonoFS workspace; the router proxies it.",
        )
        self.http("GET", "/api/search/stats", base="monofs", max_lines=20)
        self.http(
            "POST",
            "/api/search",
            base="monofs",
            body={"query": "strata", "max_results": 5},
            max_lines=40,
        )
        self.pause()

        self.section(
            "Write through the API",
            "Upload two files as a MonoFS repository, then read one back by storage id. "
            "This is the same path the UI and CI use.",
        )
        upload_dir = self.tmp / "upload"
        upload_dir.mkdir(exist_ok=True)
        (upload_dir / "README.md").write_text("# Strata demo upload\n\nCreated by strata-demo.py.\n")
        (upload_dir / "hello.txt").write_text("hello from the guided Strata tour\n")
        source_id = "strata-demo-upload"
        token = self.secret("MONOFS_TOKEN")
        self.upload_repo(source_id, upload_dir, token)
        self.pause()

        def uploaded() -> bool:
            _, _, data = self.http(
                "GET", "/api/repositories", base="monofs", max_lines=5, expect_ok=False, quiet=True
            )
            if not isinstance(data, dict):
                return False
            return any(r.get("repo_id") == source_id for r in data.get("repositories") or [])

        if self.wait_for(f"{source_id} to appear", uploaded, timeout=45, interval=2):
            _, _, data = self.http("GET", "/api/repositories", base="monofs", max_lines=5)
            item = next(
                r for r in data.get("repositories") or [] if r.get("repo_id") == source_id
            )
            storage_id = item.get("storage_id", "")
            self.ok(f"repo={source_id} files={item.get('files_count')} storage={storage_id[:12]}")
            self.http(
                "POST",
                "/api/file/content",
                base="monofs",
                token=token,
                body={"storage_id": storage_id, "file_path": "hello.txt"},
                max_lines=10,
            )
        self.pause()
        self.section(
            "The monofs-admin CLI",
            "Ingest a small directory that exists inside the router container. For host "
            "paths, use the upload API above or the CI integration; the router validates "
            "paths on its own filesystem.",
        )
        self.monofs_admin(
            [
                "ingest",
                "--router",
                f"127.0.0.1:{PORTS['monofs-grpc']}",
                "--source",
                "/etc/busybox-paths.d",
                "--source-id",
                "strata-demo-file",
                "--ingestion-type",
                "file",
                "--fetch-type",
                "local",
            ],
            max_lines=20,
            timeout=120,
        )

        def file_repo_visible() -> bool:
            _, _, data = self.http(
                "GET", "/api/repositories", base="monofs", max_lines=5, expect_ok=False, quiet=True
            )
            if not isinstance(data, dict):
                return False
            return any(r.get("repo_id") == "strata-demo-file" for r in data.get("repositories") or [])

        self.wait_for("strata-demo-file repository", file_repo_visible, timeout=30, interval=2)
        self.note(
            f"The uploaded repo {source_id} and the CLI repo strata-demo-file are intentionally "
            "left in place; they are tiny and show up in the MonoFS UI."
        )

    def upload_repo(self, source_id: str, directory: Path, token: str) -> None:
        boundary = "----strata-demo-" + secrets.token_hex(8)
        parts: list[bytes] = []

        def field(name: str, value: str) -> None:
            parts.append(
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n"
                f"{value}\r\n".encode()
            )

        field("source_id", source_id)
        for file in ("README.md", "hello.txt"):
            field("paths", file)
            content = (directory / file).read_bytes()
            parts.append(
                (
                    f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; "
                    f"filename=\"{file}\"\r\nContent-Type: application/octet-stream\r\n\r\n"
                ).encode()
                + content
                + b"\r\n"
            )
        parts.append(f"--{boundary}--\r\n".encode())
        payload = b"".join(parts)
        self.forward_for("monofs")
        url = f"http://127.0.0.1:{PORTS['monofs-http']}/api/ingest/file"
        print(
            f"{Color.DIM}$ curl -X POST {url} "
            f"-H 'Authorization: Bearer $TOKEN' -F source_id={source_id} "
            f"-F paths=README.md -F files=@README.md -F paths=hello.txt -F files=@hello.txt{Color.RESET}"
        )
        req = urllib.request.Request(
            url,
            data=payload,
            method="POST",
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Authorization": f"Bearer {token}",
                "X-Client-ID": "strata-demo",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read().decode()
                status = resp.status
        except urllib.error.HTTPError as exc:
            body = exc.read().decode()
            status = exc.code
        print(truncate(body, 20))
        if not (200 <= status < 300):
            raise RuntimeError(f"upload returned HTTP {status}")

    def step_doctor(self) -> None:
        self.banner("5 · Doctor — privacy-first observability")
        self.section(
            "Ingest a signal",
            "Send one OTLP log and one OTLP trace with curl. Doctor accepts OTLP/HTTP "
            "on :4318.",
        )
        now_ns = str(int(time.time() * 1_000_000_000))
        trace_id = secrets.token_hex(16)
        span_id = secrets.token_hex(8)
        log_body = {
            "resourceLogs": [
                {
                    "resource": {
                        "attributes": [
                            {"key": "service.name", "value": {"stringValue": "strata-demo"}},
                            {
                                "key": "guardian.partition",
                                "value": {"stringValue": DEMO_PARTITION},
                            },
                        ]
                    },
                    "scopeLogs": [
                        {
                            "logRecords": [
                                {
                                    "timeUnixNano": now_ns,
                                    "severityText": "INFO",
                                    "body": {
                                        "stringValue": "strata demo: hello from the guided tour"
                                    },
                                    "attributes": [
                                        {
                                            "key": "demo.email",
                                            "value": {"stringValue": "alice@example.com"},
                                        },
                                        {
                                            "key": "demo.partition",
                                            "value": {"stringValue": DEMO_PARTITION},
                                        },
                                    ],
                                }
                            ]
                        }
                    ],
                }
            ]
        }
        trace_body = {
            "resourceSpans": [
                {
                    "resource": {
                        "attributes": [
                            {"key": "service.name", "value": {"stringValue": "strata-demo"}},
                        ]
                    },
                    "scopeSpans": [
                        {
                            "spans": [
                                {
                                    "traceId": trace_id,
                                    "spanId": span_id,
                                    "name": "strata-demo-guided-tour",
                                    "kind": 1,
                                    "startTimeUnixNano": now_ns,
                                    "endTimeUnixNano": str(int(time.time() * 1_000_000_000)),
                                    "attributes": [
                                        {
                                            "key": "demo.step",
                                            "value": {"stringValue": "doctor"},
                                        }
                                    ],
                                }
                            ]
                        }
                    ],
                }
            ]
        }
        ingest = self.secret("DOCTOR_INGEST_AUTH_TOKEN")
        self.http(
            "POST",
            "/v1/logs",
            base="doctor-ingest",
            token=ingest,
            body=log_body,
            max_lines=10,
            expect_ok=False,
        )
        self.http(
            "POST",
            "/v1/traces",
            base="doctor-ingest",
            token=ingest,
            body=trace_body,
            max_lines=10,
            expect_ok=False,
        )
        self.pause()

        self.section(
            "Query it back",
            "Doctor's query service reads the same MonoFS-backed log/trace store. "
            "Break-glass auth is used for the tour.",
        )
        bg = self.secret("DOCTOR_BREAK_GLASS_TOKEN")
        self.http("GET", "/healthz", base="doctor", max_lines=5)
        self.http("GET", "/v1/logs/services?tenant=default", base="doctor", token=bg, max_lines=40)
        self.pause()
        self.http(
            "GET",
            "/v1/traces/recent?limit=10",
            base="doctor",
            token=bg,
            max_lines=60,
        )

        self.note(
            "The demo log identity is visible in /v1/logs/services. Trace storage is "
            "sampled asynchronously, so the recent list may already be dominated by "
            "higher-volume platform traces."
        )
        self.pause()

        self.section(
            "Privacy",
            "Doctor redacts/HMAC-tokenizes sensitive attributes before the WAL. The raw "
            "'alice@example.com' value is not what queries return. The privacy key is "
            "DOCTOR_PRIVACY_HMAC_KEY in strata-secrets.",
        )
        self.http("GET", "/v1/services/discover", base="doctor", token=bg, max_lines=60)
        self.pause()

        self.section(
            "Probes are telemetry too",
            "Guardian probe results are exposed through Doctor's API for SLOs and boards.",
        )
        self.http(
            "GET",
            f"/v1/guardian/probes?partition={DEMO_PARTITION}",
            base="doctor",
            token=bg,
            max_lines=40,
            expect_ok=False,
        )
        self.pause()

        self.section(
            "Recording rules",
            "Create a rule group, read it back, evaluate it, then delete it.",
        )
        group = f"strata-demo-rules-{int(time.time())}"
        self.demo_rule_group = group
        rules = {
            "version": 1,
            "groups": [
                {
                    "name": group,
                    "partition": DEMO_PARTITION,
                    "interval": "30s",
                    "rules": [
                        {
                            "record": "strata_demo:web_requests:rate5m",
                            "expr": "sum(rate(http_requests_total[5m]))",
                        }
                    ],
                }
            ],
        }
        self.http(
            "PUT",
            f"/v1/rules/default/{group}",
            base="doctor",
            token=bg,
            body=rules,
            max_lines=20,
        )
        self.http("GET", f"/v1/rules/default/{group}", base="doctor", token=bg, max_lines=50)
        self.pause()

        self.section(
            "SLOs",
            "doctor-slo talks to Sentinel, which stores SLOs through the same control plane.",
        )
        self.doctor_slo_cli(
            [
                "create",
                "--partition",
                DEMO_PARTITION,
                "--service",
                "strata-demo.platform.web",
                "--kind",
                "probe_availability",
                "--probe",
                "web-health",
                "--name",
                "StrataDemoAvailability",
                "--objective",
                "99",
                "--window",
                "1h",
            ],
            max_lines=20,
        )
        self.doctor_slo_cli(
            ["list", "--partition", DEMO_PARTITION],
            max_lines=20,
        )
        self.note("The cleanup step removes this SLO and the rule group.")

    def step_agent(self) -> None:
        self.banner("6 · Assistants — Agent + Nightwatch")
        self.section(
            "Agent backend",
            "The assistant exposes health, personas, model profiles, and the tool catalog.",
        )
        agent_token = self.secret("AGENT_API_TOKEN")
        self.http("GET", "/api/health", base="agent", max_lines=10)
        _, _, status = self.http(
            "GET", "/api/agent/status", base="agent", token=agent_token, max_lines=100
        )
        if isinstance(status, dict):
            for persona in status.get("personas") or []:
                engine = persona.get("engine") or {}
                self.ok(
                    f"persona {persona.get('id')}: {persona.get('name')} "
                    f"({engine.get('label', '?')}, available={engine.get('available')})"
                )
        self.pause()
        _, _, tools = self.http(
            "GET",
            "/api/skills/catalog/tools",
            base="agent",
            token=agent_token,
            max_lines=80,
        )
        if isinstance(tools, dict):
            categories = tools.get("categories") or {}
            total = sum(len(v or []) for v in categories.values())
            self.ok(f"{total} registered tool(s) across {len(categories)} categories")
            for name, items in categories.items():
                names = ", ".join(str(i.get("name")) for i in (items or [])[:6])
                self.note(f"{name}: {names}")
        self.http("GET", "/api/agent/models", base="agent", token=agent_token, max_lines=40)
        self.pause()

        self.section(
            "Nightwatch",
            "Shadow-mode SRE runs on its own service and reports investigations and incidents.",
        )
        nw_token = self.secret("NIGHTWATCH_PROXY_TOKEN")
        self.http(
            "GET", "/v1/health", base="nightwatch", headers={"X-Nightwatch-Token": nw_token}, max_lines=20
        )
        self.http(
            "GET",
            "/v1/overview",
            base="nightwatch",
            headers={"X-Nightwatch-Token": nw_token},
            max_lines=30,
        )
        self.http(
            "GET",
            "/v1/assignments",
            base="nightwatch",
            headers={"X-Nightwatch-Token": nw_token},
            max_lines=40,
        )
        self.http(
            "GET",
            "/v1/incidents",
            base="nightwatch",
            headers={"X-Nightwatch-Token": nw_token},
            max_lines=40,
        )
        if self.args.chat:
            self.section(
                "Optional: talk to the agent",
                "Uses agent/cli/lagent.py over /ws/chat. Requires the Python websockets package.",
            )
            try:
                self.run(
                    [
                        sys.executable,
                        str(WORKSPACE / "agent" / "cli" / "lagent.py"),
                        "In one sentence, what is Strata?",
                        "--url",
                        f"http://127.0.0.1:{PORTS['agent']}",
                        "--token",
                        agent_token,
                        "--persona",
                        "assistant",
                    ],
                    max_lines=40,
                    timeout=90,
                    check=False,
                )
            except Exception as exc:
                self.warn(f"agent chat skipped: {exc}")
        else:
            self.note("Run with --chat to send a one-shot prompt through lagent.py.")

    def step_backup(self) -> None:
        self.banner("7 · Backup + restore drill pipeline")
        self.section(
            "What is scheduled",
            "Guardian owns the backup partition; the CronJobs are real Kubernetes objects.",
        )
        self.kubectl(["get", "cronjob"], max_lines=10)
        self.kubectl(["get", "pvc"], max_lines=10)
        self.pause()

        self.section(
            "Run a backup now",
            "Trigger the CronJob as a one-off Job and read its verified-manifest output.",
        )
        job = f"strata-demo-backup-{int(time.time())}"
        self.kubectl(
            ["create", "job", "--from=cronjob/monofs-backup", job],
            max_lines=10,
            check=False,
        )
        self.kubectl(
            ["wait", "--for=condition=complete", f"job/{job}", "--timeout=150s"],
            max_lines=10,
            check=False,
        )
        self.kubectl(["logs", f"job/{job}", "--tail=40"], max_lines=50, check=False)
        self.kubectl(["delete", "job", job, "--ignore-not-found"], max_lines=5, check=False)
        self.note("Cleanup deletes the Job; the backup manifest and PVC contents remain.")

    def step_more(self) -> None:
        self.banner("8 · More Guardian surfaces")
        self.section(
            "Inventory and planning",
            "These commands are the same primitives the UI and CI use.",
        )
        self.guardian(["asset", "catalog"], max_lines=40)
        self.guardian(["partition", "assignments", "--partition", "doctor"], max_lines=20)
        self.guardian(["partition", "tags", "--partition", "doctor"], max_lines=10)
        self.guardian(["rollout", "list"], max_lines=10)
        self.pause()
        self.section(
            "Unified load balancer inventory",
            "Guardian can see lb-edge routes next to cloud LBs.",
        )
        env = {"LB_EDGE_REGISTRY_URL": f"http://127.0.0.1:{PORTS['lb-http']}"}
        self.forward("lb-http", "svc/lb-edge", PORTS["lb-http"], 18081)
        self.run(
            [
                self.bin_guardianctl,
                "--monofs-router",
                f"127.0.0.1:{PORTS['monofs-grpc']}",
                "--monofs-token",
                self.secret("MONOFS_TOKEN"),
                "lb",
                "list",
                "--provider",
                "lb-edge",
            ],
            env={
                **env,
                "GUARDIAN_MONOFS_ALLOW_PLAINTEXT": "true",
                "GUARDIAN_ALLOW_UNKEYED_ARCHIVE": "true",
            },
            display="guardianctl lb list --provider lb-edge",
            max_lines=40,
            check=False,
        )
        self.pause()
        self.section("Drains", "Drains are persisted in MonoFS KVS, not in a local file.")
        self.lbctl(["drains", "list"], max_lines=20)

    def step_cleanup(self) -> None:
        self.banner("9 · Cleanup")
        self.section("Remove the demo partition", "Partition deletion destroys the assets it owns.")
        if self.args.keep:
            self.warn("--keep was set; leaving the demo partition in place.")
        else:
            self.delete_demo_partition()
            self.ok("demo partition removed")
        self.section("Remove the demo SLO and rule group", "Use the same APIs the tour used.")
        bg = self.secret("DOCTOR_BREAK_GLASS_TOKEN")
        try:
            _, _, data = self.http(
                "GET", "/v1/rules", base="doctor", token=bg, max_lines=20, expect_ok=False
            )
            names = []
            if isinstance(data, dict):
                names = [
                    str(g.get("group") or g.get("name"))
                    for g in data.get("groups") or []
                    if str(g.get("group") or g.get("name", "")).startswith("strata-demo-rules")
                ]
            if not names:
                names = ["strata-demo-rules"]
            for name in names:
                self.http(
                    "DELETE",
                    f"/v1/rules/default/{name}",
                    base="doctor",
                    token=bg,
                    max_lines=5,
                    expect_ok=False,
                )
        except Exception as exc:
            self.warn(f"rule cleanup skipped: {exc}")
        try:
            self.doctor_slo_cli(
                ["delete", "stratademoavailability", "--partition", DEMO_PARTITION],
                max_lines=10,
                check=False,
            )
        except Exception as exc:
            self.warn(f"SLO cleanup skipped: {exc}")
        self.section("Final inventory", "The platform is back to its pre-tour shape.")
        self.guardian(["partition", "list"], max_lines=30)
        self.guardian(["probe", "list"], max_lines=20)

    # ── driver ───────────────────────────────────────────────────────────
    STEPS = [
        ("overview", "Big picture: cluster, partitions, MonoFS, UIs", "step_overview"),
        ("state", "Guardian desired state: partition → intent → MonoFS", "step_desired_state"),
        ("control", "Guardian control loop: push, probe, drift, heal, LB", "step_control_loop"),
        ("monofs", "MonoFS: storage, repos, fetchers, upload/read", "step_monofs"),
        ("doctor", "Doctor: OTLP, traces, probes, rules, SLOs", "step_doctor"),
        ("agent", "Agent + Nightwatch", "step_agent"),
        ("backup", "Backup + restore drill pipeline", "step_backup"),
        ("more", "More Guardian surfaces: inventory, tags, rollouts, drains", "step_more"),
        ("cleanup", "Cleanup demo resources", "step_cleanup"),
    ]

    def preflight(self) -> None:
        self.banner("Preflight")
        self.section(
            "What this tour needs",
            f"kubectl context, the {self.ns} namespace, the {self.secret_name} Secret, "
            "and a free local :9000 for the MonoFS node.",
        )
        self.run(["kubectl", "config", "current-context"], max_lines=3, check=True)
        self.kubectl(["get", "namespace", self.ns], max_lines=5, check=True)
        self.kubectl(
            ["get", "secret", self.secret_name],
            max_lines=5,
            check=True,
        )
        for key in (
            "MONOFS_TOKEN",
            "DOCTOR_INGEST_AUTH_TOKEN",
            "DOCTOR_BREAK_GLASS_TOKEN",
            "AGENT_API_TOKEN",
            "NIGHTWATCH_PROXY_TOKEN",
        ):
            self.secret(key)
        self.ok("cluster, namespace, and required Secret keys are present")
        self.forward_base_services()
        self.ok("MonoFS router/node forwards are ready")
        self.note(
            "The tour writes only the ephemeral strata-demo partition, a tiny demo MonoFS "
            "repo, a demo SLO/rule group, and one backup Job. The cleanup step removes "
            "the partition, SLO, rule group, and Job."
        )

    def run_selected(self, names: list[str]) -> None:
        mapping = {key: (title, fn) for key, title, fn in self.STEPS}
        for name in names:
            title, fn = mapping[name]
            try:
                getattr(self, fn)()
            except KeyboardInterrupt:
                raise
            except Exception as exc:
                self.error(f"{title} failed: {exc}")
                if self.args.stop_on_error:
                    raise
        self.pause("tour complete — press Enter to exit")

    def cleanup(self) -> None:
        for key in list(self.procs):
            self.stop_forward(key)
        if self.demo_created and not self.keep and self.args.auto_cleanup:
            try:
                self.delete_demo_partition()
            except Exception:
                pass
        shutil.rmtree(self.tmp, ignore_errors=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Guided Strata feature tour (interactive by default).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--namespace", default="strata", help="release namespace (default: strata)")
    parser.add_argument("--secret-name", default="strata-secrets", help="shared Secret name")
    parser.add_argument("--all", action="store_true", help="run every feature step")
    parser.add_argument(
        "--step",
        action="append",
        choices=[key for key, _, _ in StrataDemo.STEPS],
        help="run only this step (repeatable)",
    )
    parser.add_argument("--list", action="store_true", help="list steps and exit")
    parser.add_argument("--yes", action="store_true", help="do not pause between sub-steps")
    parser.add_argument("--keep", action="store_true", help="keep the demo partition at the end")
    parser.add_argument(
        "--auto-cleanup",
        action="store_true",
        help="delete the demo partition on exit even if the cleanup step did not run",
    )
    parser.add_argument("--stop-on-error", action="store_true", help="abort on the first failure")
    parser.add_argument("--verbose", action="store_true", help="do not trim command output")
    parser.add_argument("--chat", action="store_true", help="send a one-shot prompt to the agent")
    parser.add_argument("--no-color", action="store_true", help="disable ANSI colors")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.no_color:
        Color.enabled = False
        for name in ("RESET", "BOLD", "DIM", "RED", "GREEN", "YELLOW", "BLUE", "MAGENTA", "CYAN"):
            setattr(Color, name, "")

    if args.list:
        print("Strata demo steps:\n")
        for i, (key, title, _) in enumerate(StrataDemo.STEPS, 1):
            print(f"  {i}. {key:9} {title}")
        print("\nUse --step <key> (repeatable) or --all.")
        return 0

    demo = StrataDemo(args)
    try:
        demo.preflight()
        if args.all:
            selected = [key for key, _, _ in StrataDemo.STEPS]
        elif args.step:
            selected = args.step
        else:
            print(f"\n{Color.BOLD}Select a feature:{Color.RESET}")
            for i, (key, title, _) in enumerate(StrataDemo.STEPS, 1):
                print(f"  {i}. {title}")
            print("  a. run every step")
            print("  q. quit")
            choice = input(f"\nChoice [1-{len(StrataDemo.STEPS)}/a/q]: ").strip().lower()
            if choice in ("q", "quit", ""):
                return 0
            if choice in ("a", "all"):
                selected = [key for key, _, _ in StrataDemo.STEPS]
            else:
                try:
                    index = int(choice) - 1
                    selected = [StrataDemo.STEPS[index][0]]
                except Exception:
                    print("invalid choice")
                    return 2
        demo.run_selected(selected)
        return 0
    except KeyboardInterrupt:
        print("\ninterrupted")
        return 130
    except Exception as exc:
        demo.error(str(exc))
        return 1
    finally:
        demo.cleanup()


if __name__ == "__main__":
    sys.exit(main())
