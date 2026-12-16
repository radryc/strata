#!/usr/bin/env python3
"""strata-demo — guided, interactive tour of a running Strata installation.

The tour walks one feature at a time and narrates the loop explicitly:

    RUN this  ->  CHECK this  ->  PUSH this  ->  SEE this

It covers Guardian, Doctor, MonoFS, Kestrel, FCB, Agent/Nightwatch, and the
P0 SRE workflows: on-call, status page, log/trace alerting, metrics ACL,
supply-chain attestations, runbooks, chaos, FinOps/capacity, Atlas multi-cloud
capacity (pools, placement plans, simulation, virtual keys), and backup/DR.
Each step prints a concrete UI checklist (URL + what to verify) in addition to
the CLI/API output.

It uses the real CLIs (guardianctl, monofs-admin, lbctl, doctor-slo, kubectl)
and the real HTTP APIs (MonoFS router, Doctor query/ingest, Sentinel, on-call,
status, Kestrel, Agent, Nightwatch, FCB callback). Port-forwards are managed
automatically and cleaned up on exit.

Examples:
    ./scripts/strata-demo.py                 # web dashboard (default)
    ./scripts/strata-demo.py --cli           # terminal menu
    ./scripts/strata-demo.py --all --yes     # full automatic CLI tour
    ./scripts/strata-demo.py --step control  # one feature
    ./scripts/strata-demo.py --list
    ./scripts/strata-demo.py --web --port 19099 --no-open
    ./scripts/strata-demo.py --all --keep    # keep the demo partition

The tour writes only the ephemeral `strata-demo` partition, small demo MonoFS
repos, demo SLO/rule/alert groups, a backup/drill/game-day Job, on-call
schedules/overrides/escalations, a status page, FCB receiver config and test
alert, a cost batch, and sample profile/RUM/error records. The `cleanup` step
removes what the APIs allow; the status page, cost batch, and demo MonoFS
repos are additive records without delete endpoints in this release.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import hmac
import html
import http.server
import io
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
import threading
import time
import traceback
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = REPO_ROOT.parent
DEMO_PARTITION = "strata-demo"
DEMO_SERVICE_ACCOUNT = "demo"
DEMO_EXTERNAL_PORT = 28099
DEMO_IMAGE = "nginx:1.27-alpine"
ATLAS_MOCK_NAME = "strata-demo-llm-mock"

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
    "doctor-oncall": 18095,
    "doctor-status": 18096,
    "agent-ui": 19097,
    "lb-http": 28081,
    "atlas": 18088,
    "atlas-gateway": 18089,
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
        self.atlas_demo_created: list[str] = []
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
        self._lazy_bins: dict[str, str] = {}
        self.log_lines: list[str] = []
        self.last_headers: Any = None
        self._log_lock = threading.Lock()
        self.ui_checks: list[dict[str, Any]] = []
        self.step_states: dict[str, str] = {key: "pending" for key, _, _ in self.STEPS}
        self.current_step: str | None = None
        self.web_mode = bool(getattr(args, "web", False))
        self._preflight_done = False

    def lazily(self, name: str, module: str, rel: str, package: str) -> str:
        """Build a CLI only when a step needs it, and cache the path."""
        if name not in self._lazy_bins:
            self._lazy_bins[name] = which_or_build(
                name,
                WORKSPACE / module,
                rel,
                package,
                self.tmp / "bin",
            )
        return self._lazy_bins[name]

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

    def ui_check(self, title: str, url: str, checks: list[str]) -> None:
        """Print and record a UI verification checklist for the current step."""
        self.ui_checks.append({"title": title, "url": url, "checks": checks})
        print(f"\n{Color.CYAN}  ┌─ CHECK IN UI — {title} ─────────────────────────────{Color.RESET}")
        print(f"{Color.BOLD}  │ {url}{Color.RESET}")
        for item in checks:
            print(f"{Color.DIM}  │ • {item}{Color.RESET}")

    def ui_checks_for(self, key: str) -> list[dict[str, Any]]:
        app_url = f"http://127.0.0.1:{self.demo_external_port}/"
        lb_url = f"http://127.0.0.1:{PORTS['lb-http']}"
        status_url = f"http://127.0.0.1:{PORTS['doctor-status']}/status/strata-demo"
        guides: dict[str, list[dict[str, Any]]] = {
            "overview": [
                {
                    "title": "Guardian UI",
                    "url": "http://guardian.strata.local",
                    "checks": [
                        "Overview shows every partition and its health (expect Healthy/Stable).",
                        "Partitions should include monofs, doctor, lb, agent, kestrel, legacy-observability, valkey, authentik.",
                        "Open monofs partition: expect node-a, node-b, node-c, router-a, router-b, fetcher-a, fetcher-b and monofs-s3.",
                    ],
                },
                {
                    "title": "MonoFS + Doctor + Grafana UIs",
                    "url": "http://monofs.strata.local",
                    "checks": [
                        "MonoFS UI -> Cluster shows 3 storage nodes, 2 routers, 2 fetchers; Overview/status is green.",
                        "Doctor UI -> Overview shows services and recent telemetry.",
                        "Grafana UI -> dashboards load with Prometheus/Doctor datasources.",
                        "Authentik UI (akadmin / password) lists the monofs OAuth2 provider and users.",
                    ],
                },
            ],
            "state": [
                {
                    "title": "Guardian desired state",
                    "url": "http://guardian.strata.local/#/partitions/doctor",
                    "checks": [
                        "Partition doctor shows intent platform, assets, outputs and drift status.",
                        "MonoFS UI repositories contains guardian-system and the partition files under /partitions/doctor.",
                    ],
                }
            ],
            "control": [
                {
                    "title": "Guardian demo partition + live app",
                    "url": "http://guardian.strata.local/#/partitions/strata-demo",
                    "checks": [
                        "strata-demo partition shows Compute web, Probe web-health, and live outputs.",
                        "When the demo app is failed/scaled to 0, the probe turns red/degraded; after reconcile it turns green.",
                        "Open the example app through LB Edge and confirm the Strata demo storefront page loads.",
                    ],
                },
                {
                    "title": "Traffic plane (LB Edge) + doctor view",
                    "url": lb_url,
                    "checks": [
                        f"Route for external port {self.demo_external_port} is registered and marked healthy.",
                        "Drain removes the route from rotation; restore brings it back.",
                        f"App URL via LB: {app_url}",
                        "Doctor UI -> Probes/Synthetics shows web-health history before, during, and after the failure.",
                    ],
                },
            ],
            "monofs": [
                {
                    "title": "MonoFS UI",
                    "url": "http://monofs.strata.local",
                    "checks": [
                        "Repositories shows strata-demo-upload with the uploaded files, then the edited file after re-ingest.",
                        "Open the file/editor view and confirm the edited content is visible and versioned.",
                        "Cluster page shows 3 nodes, 2 routers, 2 fetchers, and the KVS leader/followers.",
                        "Fetchers and object storage show the S3 backend (monofs-s3) serving shared blob storage.",
                        "Search tab returns results for the demo repo after indexing.",
                    ],
                }
            ],
            "doctor": [
                {
                    "title": "Doctor UI",
                    "url": "http://doctor.strata.local",
                    "checks": [
                        "Logs/Search contains the strata-demo log (email should appear redacted/tokenized).",
                        "Traces contains the strata-demo-guided-tour trace or related service spans.",
                        "Recording Rules has the strata-demo-rules group and evaluation history.",
                        "SLOs shows StrataDemoAvailability plus auto-created availability SLOs for explicit Guardian probes (discovery.source=auto).",
                        "Alerts/Incidents shows probe-derived state and SLO burn-rate alerts when budget burns.",
                    ],
                }
            ],
            "appobs": [
                {
                    "title": "Doctor UI — RUM, Profiles, Errors",
                    "url": "http://doctor.strata.local/rum",
                    "checks": [
                        "RUM shows the demo session page views, web vitals, and error rate.",
                        "Profiles shows strata-demo-web CPU sample; open flame graph view.",
                        "Errors shows the demo TypeError issue with fingerprint and occurrence count.",
                    ],
                }
            ],
            "oncall": [
                {
                    "title": "Doctor UI — On-call",
                    "url": "http://doctor.strata.local/oncall",
                    "checks": [
                        "Schedule strata-demo-primary resolves to alice/bob rotation.",
                        "Override strata-demo-override shows carol as active for the hour.",
                        "Escalation policy strata-demo-policy shows schedule + user steps.",
                    ],
                }
            ],
            "status": [
                {
                    "title": "Status page (internal)",
                    "url": status_url,
                    "checks": [
                        "Strata demo status page shows component web and the published investigating update.",
                        "Incidents list and Atom feed include the demo incident.",
                    ],
                }
            ],
            "runbook": [
                {
                    "title": "Guardian UI — Runbooks",
                    "url": "http://guardian.strata.local",
                    "checks": [
                        "Runbooks panel renders the demo runbook and run history/approval state when enabled.",
                        "Dry-run output shows wait -> approval -> notify steps and guard parameters.",
                    ],
                }
            ],
            "chaos": [
                {
                    "title": "Chaos result in Guardian + Doctor",
                    "url": "http://doctor.strata.local/probes",
                    "checks": [
                        "Guardian probe web-health transitions during the injected fault and recovers afterward.",
                        "Doctor UI -> Probes/Synthetics shows the steady-state series for web-health.",
                        "Doctor UI -> Alerts/Incidents shows any alert generated by the experiment.",
                        "Example app URL remains reachable after the fault is removed.",
                    ],
                }
            ],
            "finops": [
                {
                    "title": "Doctor + Grafana dashboards",
                    "url": "http://doctor.strata.local/dashboards",
                    "checks": [
                        "Cost summary/breakdown/forecast reflects the published demo batch.",
                        "Grafana shows cost/capacity panels when the cost datasource is configured.",
                        "Rightsizing recommendation flags over-provisioned demo workload.",
                    ],
                }
            ],
            "atlas": [
                {
                    "title": "Doctor UI — Atlas Capacity",
                    "url": "http://doctor.strata.local/atlas",
                    "checks": [
                        "Capacity Pools lists aws-eu, gcp-eu, demo-llm and their tiers; Pool Sets lists demo-prod with priority reserved -> spot -> api.",
                        "Workloads lists default/strata-demo/web; Explain shows the placement plan and DecisionTrace candidate scores/rejection reasons.",
                        "Decision buttons fetch the historical DecisionTrace; the timeline shows atlas.decision events emitted by atlasd into Doctor.",
                        "Simulate placement dry-runs a failure/freeze and returns a plan with allocations; Drain/Restore honors the Drain TTL field; Freeze/Unfreeze accepts an optional partition scope.",
                        "Virtual keys lists default/strata-demo-key; creating a key shows the raw sk-strata-... secret once and Revoke removes it; the CLI (`atlasctl`) reads the same MonoFS-backed state.",
                        "Workload default/strata-demo/web maps to one PlacementPlan keyed tenant/partition/service; allocations carry targetReplicas and trafficWeight; DecisionTrace explains rejected pools.",
                        "demo-llm is an API pool: workload placement marks it UNREACHABLE without supply; virtual keys use it through atlas-gateway (auth, model/pool-set ACLs, RPM/TPM/budget, revoke).",
                        "Ingress/UI: http://atlas.strata.local/readyz and http://atlas-gateway.strata.local/healthz respond when enabled.",
                    ],
                }
            ],
            "agent": [
                {
                    "title": "Agent UI + Nightwatch",
                    "url": f"http://127.0.0.1:{PORTS['agent-ui']}",
                    "checks": [
                        "Agent UI loads and shows personas/model profiles if the frontend port-forward is running.",
                        "Nightwatch overview/incidents/assignments are visible through its API or UI.",
                    ],
                }
            ],
            "backup": [
                {
                    "title": "Doctor UI — Backups + manifest PVC",
                    "url": "http://doctor.strata.local/backups",
                    "checks": [
                        "Backup catalog shows RPO/RTO per component (MonoFS metadata, Guardian state, Kestrel).",
                        "Backup manifests and drill reports appear after the CronJob/drill runs.",
                        "A drill reports passed=true with measured RTO; game-day restore report is written.",
                    ],
                }
            ],
            "supplychain": [
                {
                    "title": "Guardian UI — Supply chain",
                    "url": "http://guardian.strata.local",
                    "checks": [
                        "Supply-chain panel shows policy mode, waivers, and attestation lookup by repo/digest.",
                        "The demo attestation lookup returns policy decision and SBOM/signature status.",
                    ],
                }
            ],
            "alerts": [
                {
                    "title": "Doctor UI — Alerts & Incidents",
                    "url": "http://doctor.strata.local/alerts",
                    "checks": [
                        "Alert rule group contains a log rule (mode: log) and a trace rule (mode: trace).",
                        "Preview/test displays evaluated count/rate/absence values and wouldFire.",
                        "Silence can be created and deleted; alert appears/acknowledges if routed.",
                    ],
                }
            ],
            "acl": [
                {
                    "title": "Doctor UI — Metrics access preview",
                    "url": "http://doctor.strata.local",
                    "checks": [
                        "Metrics access preview reports enforced/observe mode and allowed partitions.",
                        "Rejected metrics list shows denied series when enforce mode is active.",
                    ],
                }
            ],
            "kestrel": [
                {
                    "title": "Kestrel UI — issues, reviews, inbox",
                    "url": "http://kestrel.strata.local",
                    "checks": [
                        "Sign in through Authentik; project demo contains the demo issue and deploy review.",
                        "The issue has comments, link evidence (trace/guardian), and timeline events.",
                        "The review shows check guardian/plan=passing and decision approved by alice.",
                        "Inbox shows alice's assignment and recent activity; ledger projections are visible.",
                    ],
                }
            ],
            "fcb": [
                {
                    "title": "Doctor UI — FCB route + device ack",
                    "url": "http://doctor.strata.local/alerts",
                    "checks": [
                        "Alerts shows StrataDemoMobilePage; ack status flips acked then unacked (nack).",
                        "Routing tab shows partition strata-demo receivers mobile-fcb (target strata-demo-mobile) and kestrel-noncritical.",
                        "Delivery log shows outbox entries when delivery is enabled; FCB callback endpoint accepted ack/nack.",
                    ],
                }
            ],
            "more": [
                {
                    "title": "Guardian UI + Kestrel",
                    "url": "http://kestrel.strata.local",
                    "checks": [
                        "Guardian UI inventory/assignments/tags/rollouts/LB inventory reflect the cluster.",
                        "Kestrel UI loads with Authentik SSO and shows boards/reviews.",
                    ],
                }
            ],
            "roadmap": [
                {
                    "title": "Guardian UI — implemented boundary check",
                    "url": "http://guardian.strata.local",
                    "checks": [
                        "The UI exposes only implemented controls; design-only feature flags, browser synthetics, and Prometheus remote-write are not shown as runnable actions.",
                        "Adjacent shipped capabilities remain visible: cost anomaly/forecast (FinOps step), supply-chain verify, and runbooks.",
                    ],
                }
            ],
            "cleanup": [
                {
                    "title": "Final UI state after cleanup",
                    "url": "http://guardian.strata.local/#/partitions",
                    "checks": [
                        "strata-demo is gone from the partition list and probe list no longer shows web-health.",
                        "Demo SLO and alert rule group are removed; MonoFS repositories may still show the tiny demo uploads (additive).",
                    ],
                }
            ],
        }
        return guides.get(key, [])

    def show_ui_for(self, key: str) -> None:
        for item in self.ui_checks_for(key):
            self.ui_check(item["title"], item["url"], item["checks"])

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
        show_command: bool = True,
    ) -> subprocess.CompletedProcess[str]:
        argv = [str(a) for a in args]
        shown = display or " ".join(shlex.quote(a) for a in argv)
        if show_command:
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

    def monofs_repos(
        self,
        *,
        quiet: bool = False,
        expect_ok: bool = True,
        max_lines: int = 100,
    ) -> dict[str, Any] | None:
        """List repositories through `monofs-admin repos --format json`."""
        proc = self.monofs_admin(
            [
                "repos",
                "--router",
                f"127.0.0.1:{PORTS['monofs-http']}",
                "--format",
                "json",
            ],
            capture=True,
            check=False,
            max_lines=max_lines,
            show_output=not quiet,
            show_command=not quiet,
        )
        if proc.returncode != 0:
            if expect_ok:
                detail = (proc.stderr or proc.stdout).strip()
                raise RuntimeError(f"monofs-admin repos failed: {detail}")
            return None
        try:
            parsed = json.loads(proc.stdout)
        except Exception as exc:
            if expect_ok:
                raise RuntimeError(f"monofs-admin repos returned invalid JSON: {exc}")
            return None
        return parsed if isinstance(parsed, dict) else None

    def monofs_status(
        self,
        *,
        quiet: bool = False,
        expect_ok: bool = True,
        max_lines: int = 80,
    ) -> dict[str, Any] | None:
        """Read cluster/node/KVS state via `monofs-admin status --format json`."""
        proc = self.monofs_admin(
            [
                "status",
                "--router",
                f"127.0.0.1:{PORTS['monofs-grpc']}",
                "--http-router",
                f"127.0.0.1:{PORTS['monofs-http']}",
                "--format",
                "json",
            ],
            capture=True,
            check=False,
            max_lines=max_lines,
            show_output=not quiet,
            show_command=not quiet,
        )
        if proc.returncode != 0:
            if expect_ok:
                detail = (proc.stderr or proc.stdout).strip()
                raise RuntimeError(f"monofs-admin status failed: {detail}")
            return None
        try:
            parsed = json.loads(proc.stdout)
        except Exception as exc:
            if expect_ok:
                raise RuntimeError(f"monofs-admin status returned invalid JSON: {exc}")
            return None
        return parsed if isinstance(parsed, dict) else None

    def monofs_fetchers(
        self,
        *,
        quiet: bool = False,
        expect_ok: bool = True,
        max_lines: int = 60,
    ) -> dict[str, Any] | None:
        """Read fetcher cluster state via `monofs-admin fetchers --format json`."""
        proc = self.monofs_admin(
            [
                "fetchers",
                "--router",
                f"127.0.0.1:{PORTS['monofs-http']}",
                "--format",
                "json",
            ],
            capture=True,
            check=False,
            max_lines=max_lines,
            show_output=not quiet,
            show_command=not quiet,
        )
        if proc.returncode != 0:
            if expect_ok:
                detail = (proc.stderr or proc.stdout).strip()
                raise RuntimeError(f"monofs-admin fetchers failed: {detail}")
            return None
        try:
            parsed = json.loads(proc.stdout)
        except Exception as exc:
            if expect_ok:
                raise RuntimeError(f"monofs-admin fetchers returned invalid JSON: {exc}")
            return None
        return parsed if isinstance(parsed, dict) else None

    def monofs_cat_json(
        self,
        storage_id: str,
        file_path: str,
        *,
        quiet: bool = False,
        max_lines: int = 20,
    ) -> dict[str, Any] | None:
        """Read file content via `monofs-admin cat --format json`."""
        proc = self.monofs_admin(
            [
                "cat",
                "--router",
                f"127.0.0.1:{PORTS['monofs-http']}",
                "--storage-id",
                storage_id,
                "--path",
                file_path,
                "--format",
                "json",
            ],
            capture=True,
            check=False,
            max_lines=max_lines,
            show_output=not quiet,
            show_command=not quiet,
        )
        if proc.returncode != 0:
            return None
        try:
            parsed = json.loads(proc.stdout)
        except Exception:
            return None
        return parsed if isinstance(parsed, dict) else None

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

    def atlasctl_cli(self, args: list[Any], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        binary = self.lazily("atlasctl", "atlas", "bin/atlasctl", "./cmd/atlasctl")
        env = {
            "ATLAS_MONOFS_ROUTER": f"127.0.0.1:{PORTS['monofs-grpc']}",
            "ATLAS_MONOFS_TOKEN": self.secret("MONOFS_TOKEN"),
            "ATLAS_MONOFS_ALLOW_PLAINTEXT": "true",
        }
        return self.run(
            [binary, *args],
            env=env,
            display=f"atlasctl {' '.join(shlex.quote(str(a)) for a in args)}",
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
        elif base == "agent-ui":
            self.forward("agent-ui", "svc/lagent-frontend", PORTS["agent-ui"], 3000)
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
        elif base == "oncall":
            self.forward("doctor-oncall", "svc/doctor-oncall", PORTS["doctor-oncall"], 18083)
        elif base == "status":
            self.forward("doctor-status", "svc/doctor-status", PORTS["doctor-status"], 18084)
        elif base == "sentinel":
            self.forward("doctor-sentinel", "svc/doctor-sentinel", PORTS["doctor-sentinel"], 18082)
        elif base == "authentik":
            self.forward(
                "authentik",
                "svc/authentik",
                PORTS["authentik"],
                9000,
                namespace="authentik",
            )
        elif base == "atlas":
            self.forward("atlas", "svc/atlasd", PORTS["atlas"], 8088)
        elif base == "atlas-gateway":
            self.forward("atlas-gateway", "svc/atlas-gateway", PORTS["atlas-gateway"], 8080)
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
        if token is None and base == "atlas":
            token = self.secret("ATLAS_TOKEN")
        base_ports = {
            "monofs": PORTS["monofs-http"],
            "doctor": PORTS["doctor-query"],
            "doctor-ingest": PORTS["doctor-ingest"],
            "agent": PORTS["agent"],
            "nightwatch": PORTS["nightwatch"],
            "lb": PORTS["lb-http"],
            "guardian": PORTS["guardian"],
            "kestrel": PORTS["kestrel"],
            "oncall": PORTS["doctor-oncall"],
            "status": PORTS["doctor-status"],
            "sentinel": PORTS["doctor-sentinel"],
            "kestrel": PORTS["kestrel"],
            "atlas": PORTS["atlas"],
            "atlas-gateway": PORTS["atlas-gateway"],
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
        self.last_headers = None
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
                status = resp.status
                self.last_headers = resp.headers
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            status = exc.code
            self.last_headers = exc.headers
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
partition "{DEMO_PARTITION}" {{
  metadata {{
    labels = {{
      role = "demo"
    }}
  }}
  deletion_policy = "destroy"
  reconciliation {{
    mode     = "auto"
    interval = "1m"
  }}
  labels = {{
    stack     = "k8s"
    component = "{DEMO_PARTITION}"
    managedBy = "guardian"
  }}
  defaults {{
    probes {{
      enabled        = true
      allow_external = true
    }}
  }}
}}
"""
        intent = f"""\
intent "platform" {{
  intent_type   = "standard"
  target_pusher = "k8s-main"
  locked        = false
  target {{
    cluster   = "k8s-main"
    namespace = "{self.ns}"
  }}
  asset "web" {{
    type = "Compute"
    payload = {{
      k8s = "/partitions/{DEMO_PARTITION}/payloads/web.yaml"
    }}
    properties = {{
      image           = "{DEMO_IMAGE}"
      imagePullPolicy = "IfNotPresent"
      ports = [{{
        name          = "http"
        containerPort = 80
        servicePort   = 80
      }}]
    }}
  }}
  asset "web-health" {{
    type       = "Probe"
    depends_on = ["web"]
    properties = {{
      target   = "web"
      type     = "http"
      interval = "15s"
      timeout  = "3s"
      retries  = 2
    }}
  }}
}}
"""
        app_html = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Strata demo storefront</title>
<style>body{font-family:system-ui,sans-serif;margin:3rem;line-height:1.6}code{background:#eee;padding:.1rem .3rem;border-radius:4px}</style></head>
<body><h1>Strata demo storefront</h1>
<p>This example application is deployed, observed, failed and healed by Guardian.</p>
<p>Partition: <code>strata-demo</code> · Health: <a href="/healthz">/healthz</a> · Version: <code>v1</code></p>
</body></html>
"""
        payload = f"""\
inlineFiles:
  index.html: |
{textwrap.indent(app_html, "    ").rstrip()}
serviceAnnotations:
  guardian.intent/expose: "true"
  guardian.intent/account: "{DEMO_SERVICE_ACCOUNT}"
  guardian.intent/service-name: "{self.demo_service_name}"
  guardian.intent/external-port: "{self.demo_external_port}"
volumeMounts:
  - sourceKind: InlineFile
    sourceName: index.html
    mountPath: /usr/share/nginx/html/index.html
"""
        (bundle / "partition.hcl").write_text(config)
        (bundle / "intents" / "platform.hcl").write_text(intent)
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

    def demo_k8s_service_name(self) -> str:
        proc = self.kubectl(
            [
                "get",
                "svc",
                "-l",
                f"guardian.partition={DEMO_PARTITION}",
                "-o",
                "jsonpath={.items[0].metadata.name}",
            ],
            capture=True,
            check=False,
            max_lines=1,
        )
        return proc.stdout.strip()

    def ensure_demo_app(self) -> str:
        """Ensure the demo partition and web Compute exist; returns deployment name."""
        if not self.can_push:
            raise RuntimeError("Guardian push requires the local :9000 MonoFS node forward")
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
            check=False,
            max_lines=1,
            show_output=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            self.demo_created = True
            return proc.stdout.strip()
        bundle = self.write_demo_bundle()
        self.delete_demo_partition()
        self.guardian(["partition", "push", "--dir", str(bundle), "--break-glass"], max_lines=30)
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
        return self.demo_deployment_name()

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
            "MonoFS administration CLI",
            "monofs-admin is the storage plane's own view of the world; the demo "
            "uses it for cluster status, repositories, fetchers, search, uploads and reads.",
        )
        self.monofs_admin(
            [
                "status",
                "--router",
                f"127.0.0.1:{PORTS['monofs-grpc']}",
                "--http-router",
                f"127.0.0.1:{PORTS['monofs-http']}",
            ],
            max_lines=35,
        )
        parsed = self.monofs_status(quiet=True, expect_ok=False) or {}
        nodes = parsed.get("nodes") or []
        if nodes:
            self.ok(
                f"{len(nodes)} storage node(s), "
                f"{sum(int(n.get('file_count', 0)) for n in nodes)} tracked file(s)"
            )
        repos = self.monofs_repos(quiet=True, expect_ok=False) or {}
        items = repos.get("repositories") or []
        if items:
            self.ok(f"{len(items)} repositories in MonoFS (via monofs-admin repos)")
            for item in items[:12]:
                self.note(
                    f"{item.get('repo_id', '?'):32} "
                    f"files={item.get('files_count', 0):<4} "
                    f"storage={str(item.get('storage_id', ''))[:12]}"
                )
        self.monofs_admin(
            ["fetchers", "--router", f"127.0.0.1:{PORTS['monofs-http']}"],
            max_lines=30,
            check=False,
        )
        self.monofs_admin(
            [
                "guardian",
                "--router",
                f"127.0.0.1:{PORTS['monofs-http']}",
                "--action",
                "clients",
            ],
            max_lines=20,
            check=False,
        )
        self.pause()

        self.section("The five planes at a glance", "Open these in a browser when the tour ends.")
        self.kubectl(["get", "svc"], max_lines=30)
        self.note("Guardian UI   http://guardian.strata.local")
        self.note("MonoFS UI     http://monofs.strata.local")
        self.note("Doctor UI     http://doctor.strata.local  (Atlas Capacity: /atlas)")
        self.note("Atlas API     http://atlas.strata.local  (gateway: http://atlas-gateway.strata.local)")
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
            "Guardian's HCL partition sources compile into canonical manifests; "
            "the desired state lives under /partitions in the MonoFS store.",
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
        for name in ("partition.hcl", "intents/platform.hcl", "payloads/web.yaml"):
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

        self.section(
            "FAIL the example application",
            "Take the workload down deliberately (scale to 0) so the HTTP probe fails. "
            "This is the application-failure scenario you can watch in Guardian and Doctor.",
        )
        self.kubectl(["scale", f"deploy/{deploy}", "--replicas=0"], max_lines=5)
        self.kubectl(["get", "pods", "-l", f"guardian.partition={DEMO_PARTITION}"], max_lines=10)

        def probe_down() -> bool:
            proc = self.guardian(
                ["probe", "list", "--partition", DEMO_PARTITION, "--status", "down"],
                capture=True,
                max_lines=20,
                show_output=False,
            )
            return "web-health" in proc.stdout

        self.wait_for("probe web-health = down", probe_down, timeout=95, interval=5)
        self.guardian(["probe", "list", "--partition", DEMO_PARTITION], max_lines=10)
        self.note(
            "UI: Guardian partition strata-demo should now show the probe down/red; "
            "Doctor UI probes/logs reflect the failure window."
        )
        self.pause()

        self.section(
            "HEAL the example application",
            "Guardian owns the Deployment. Reconcile restores replicas=1 and the probe returns up.",
        )
        self.guardian(
            ["partition", "reconcile", "--partition", DEMO_PARTITION],
            max_lines=20,
            timeout=120,
        )
        self.wait_for("Guardian to restore replicas=1 after failure", lambda: replicas_one(), timeout=90, interval=3)
        self.wait_for("probe web-health = up after heal", probe_up, timeout=95, interval=5)
        self.kubectl(["get", "deploy,pods", "-l", f"guardian.partition={DEMO_PARTITION}", "-o", "wide"], max_lines=20)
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
        self.note(
            "The demo partition stays until the cleanup step; run it when you are done "
            "inspecting it in the Guardian UI."
        )
    def step_monofs(self) -> None:
        self.banner("4 · MonoFS — source + storage plane")
        self.section(
            "Storage health",
            "monofs-admin status reports router cluster health, nodes, fetchers, "
            "search indexer, and embedded KVS roles.",
        )
        self.monofs_admin(
            [
                "status",
                "--router",
                f"127.0.0.1:{PORTS['monofs-grpc']}",
                "--http-router",
                f"127.0.0.1:{PORTS['monofs-http']}",
            ],
            max_lines=45,
        )
        status = self.monofs_status(quiet=True, expect_ok=False) or {}
        for node in status.get("nodes") or []:
            self.ok(
                f"node {node.get('id')} {node.get('address')} "
                f"status={node.get('status')} files={node.get('file_count')} "
                f"kvs_role={(node.get('kvs') or {}).get('role')}"
            )
        self.pause()

        self.section(
            "Repositories",
            "Guardian partitions are stored as MonoFS repositories too. "
            "monofs-admin repos is the CLI equivalent of GET /api/repositories.",
        )
        self.monofs_admin(
            [
                "repos",
                "--router",
                f"127.0.0.1:{PORTS['monofs-http']}",
                "--format",
                "table",
            ],
            max_lines=45,
        )
        repos = self.monofs_repos(quiet=True, expect_ok=False) or {}
        for item in (repos.get("repositories") or [])[:20]:
            self.note(
                f"{item.get('repo_id', '?'):34} "
                f"files={item.get('files_count', 0):<4} "
                f"kind={item.get('product_kind', ''):<10} "
                f"storage={str(item.get('storage_id', ''))[:12]}"
            )
        self.monofs_admin(
            [
                "guardian",
                "--router",
                f"127.0.0.1:{PORTS['monofs-http']}",
                "--action",
                "partitions",
            ],
            max_lines=80,
            check=False,
        )
        self.monofs_admin(
            ["fetchers", "--router", f"127.0.0.1:{PORTS['monofs-http']}"],
            max_lines=50,
            check=False,
        )
        self.pause()

        self.section(
            "The monorepo view",
            "monofs-admin ls projects the MonoFS workspace. This is what a client sees at the root.",
        )
        self.monofs_admin(
            [
                "ls",
                "--router",
                f"127.0.0.1:{PORTS['monofs-http']}",
                "--path",
                "/",
            ],
            max_lines=30,
        )
        self.guardian(["filesystem", "tree", "--path", "/partitions"], max_lines=40)
        self.pause()

        self.section(
            "Code search",
            "The search service indexes the MonoFS workspace; the router proxies it.",
        )
        self.monofs_admin(
            [
                "search",
                "--router",
                f"127.0.0.1:{PORTS['monofs-http']}",
                "--stats",
            ],
            max_lines=20,
        )
        self.monofs_admin(
            [
                "search",
                "--router",
                f"127.0.0.1:{PORTS['monofs-http']}",
                "--query",
                "strata",
                "--max-results",
                "5",
            ],
            max_lines=40,
        )
        self.pause()

        self.section(
            "Distributed topology",
            "The local stack runs 3 storage nodes, 2 routers, 2 fetchers and the bundled "
            "S3 emulator. Check the router status and the backing services.",
        )
        self.kubectl(
            [
                "get",
                "deploy,pods,svc",
                "-l",
                "app=monofs-server",
                "-o",
                "wide",
            ],
            max_lines=30,
            check=False,
        )
        self.kubectl(
            [
                "get",
                "deploy,pods,svc",
                "-l",
                "app=monofs-router",
                "-o",
                "wide",
            ],
            max_lines=20,
            check=False,
        )
        self.monofs_admin(
            [
                "fetchers",
                "--router",
                f"127.0.0.1:{PORTS['monofs-http']}",
                "--format",
                "json",
            ],
            max_lines=40,
            check=False,
        )
        self.pause()

        self.section(
            "Write a repository through the API",
            "Upload files as a MonoFS repository, read one back by storage id. "
            "This is the same path the UI and CI use.",
        )
        upload_dir = self.tmp / "upload"
        upload_dir.mkdir(exist_ok=True)
        (upload_dir / "README.md").write_text("# Strata demo upload\n\nCreated by strata-demo.py.\n")
        (upload_dir / "hello.txt").write_text("hello from the guided Strata tour (v1)\n")
        source_id = "strata-demo-upload"
        token = self.secret("MONOFS_TOKEN")
        self.upload_repo(source_id, upload_dir, token)
        self.pause()

        def uploaded() -> bool:
            data = self.monofs_repos(quiet=True, expect_ok=False) or {}
            return any(r.get("repo_id") == source_id for r in data.get("repositories") or [])

        storage_id = ""
        if self.wait_for(f"{source_id} to appear", uploaded, timeout=45, interval=2):
            data = self.monofs_repos(quiet=True, expect_ok=False) or {}
            item = next(
                (r for r in data.get("repositories") or [] if r.get("repo_id") == source_id),
                {},
            )
            storage_id = item.get("storage_id", "")
            self.ok(f"repo={source_id} files={item.get('files_count')} storage={storage_id[:12]}")
            self.monofs_admin(
                [
                    "cat",
                    "--router",
                    f"127.0.0.1:{PORTS['monofs-http']}",
                    "--storage-id",
                    storage_id,
                    "--path",
                    "hello.txt",
                    "--format",
                    "json",
                ],
                max_lines=10,
            )
        self.pause()

        self.section(
            "Edit and re-ingest the repository",
            "Modify a file in the uploaded repo and upload the same source id again. "
            "The repo content/version should change in the MonoFS UI and API.",
        )
        (upload_dir / "hello.txt").write_text(
            "hello from the guided Strata tour (v2 edited by strata-demo)\n"
        )
        (upload_dir / "CHANGELOG.md").write_text("- v2: edited hello.txt and added CHANGELOG.md\n")
        self.upload_repo(source_id, upload_dir, token)

        def repo_item() -> dict[str, Any] | None:
            data = self.monofs_repos(quiet=True, expect_ok=False)
            if not isinstance(data, dict):
                return None
            return next(
                (r for r in data.get("repositories") or [] if r.get("repo_id") == source_id),
                None,
            )

        def reingest_ready() -> bool:
            item = repo_item()
            if not item:
                return False
            sid = item.get("storage_id") or storage_id
            data = self.monofs_cat_json(sid, "hello.txt", quiet=True)
            return isinstance(data, dict) and "v2" in (data.get("content") or "")

        self.wait_for("re-ingested repository to show v2 content", reingest_ready, timeout=60, interval=2)
        item = repo_item() or {}
        storage_id = item.get("storage_id") or storage_id
        self.ok(f"repo={source_id} files={item.get('files_count')} storage={storage_id[:12]}")
        for name in ("hello.txt", "CHANGELOG.md"):
            data = self.monofs_cat_json(storage_id, name, quiet=True) or {}
            self.note(f"{name}: {str(data.get('content', '')).strip()}")
        self.note(
            "UI: MonoFS -> Repositories -> strata-demo-upload should show the edited "
            "hello.txt (v2) and the new CHANGELOG.md after re-ingest."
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
            data = self.monofs_repos(quiet=True, expect_ok=False) or {}
            return any(r.get("repo_id") == "strata-demo-file" for r in data.get("repositories") or [])

        self.wait_for("strata-demo-file repository", file_repo_visible, timeout=30, interval=2)
        self.note(
            f"The uploaded repo {source_id} and the CLI repo strata-demo-file are intentionally "
            "left in place; they are tiny and show up in the MonoFS UI."
        )

    def upload_repo(self, source_id: str, directory: Path, token: str) -> None:
        # Use the real admin CLI multipart upload path instead of raw curl.
        self.monofs_admin(
            [
                "upload",
                "--router",
                f"127.0.0.1:{PORTS['monofs-http']}",
                "--source",
                str(directory),
                "--source-id",
                source_id,
            ],
            max_lines=20,
        )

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
        self.note(
            "The cleanup step removes this SLO and the rule group. Sentinel also "
            "auto-creates availability SLOs for explicit Guardian probes from the "
            "guardian_probe_info metric; they are visible in the SLOs tab with "
            "discovery source 'auto'."
        )

    def step_alerts(self) -> None:
        self.banner("9 · Sentinel log/trace alerting (P0-03)")
        self.section(
            "Create log and trace alert rules",
            "Sentinel evaluates PromQL, log and trace rules in one scheduler. The demo "
            "creates a group with a log count rule and a trace error-count rule, previews "
            "both, then tests the stored group.",
        )
        group = f"strata-demo-alerts-{int(time.time())}"
        self.demo_alert_group = group
        rules = {
            "version": 1,
            "groups": [
                {
                    "name": group,
                    "tenant": "default",
                    "partition": DEMO_PARTITION,
                    "interval": "30s",
                    "rules": [
                        {
                            "alert": "StrataDemoLogSpike",
                            "kind": "log",
                            "mode": "log",
                            "log": {
                                "selector": '{service="strata-demo"}',
                                "window": "5m",
                                "condition": {
                                    "type": "count",
                                    "operator": "gt",
                                    "threshold": 0,
                                },
                            },
                            "labels": {"severity": "warning"},
                            "annotations": {"summary": "Strata demo log spike"},
                        },
                        {
                            "alert": "StrataDemoTraceErrors",
                            "kind": "trace",
                            "mode": "trace",
                            "trace": {
                                "query": "{ status = error }",
                                "window": "5m",
                                "condition": {
                                    "type": "count",
                                    "operator": "gte",
                                    "threshold": 100,
                                },
                            },
                            "labels": {"severity": "warning"},
                            "annotations": {"summary": "Strata demo trace error count"},
                        },
                    ],
                }
            ],
        }
        self.http(
            "PUT",
            f"/v1/alerts/rules/default/{DEMO_PARTITION}/{group}",
            base="sentinel",
            body=rules,
            max_lines=20,
            expect_ok=False,
        )
        self.http(
            "GET",
            f"/v1/alerts/rules?tenant=default&partition={DEMO_PARTITION}",
            base="sentinel",
            max_lines=60,
            expect_ok=False,
        )
        self.pause()

        self.section(
            "Preview and test the new rule kinds",
            "Preview evaluates a log selector or TraceQL query against doctor-query's "
            "count backend without storing an alert. Test evaluates the stored group.",
        )
        self.http(
            "POST",
            f"/v1/alerts/rules/preview?tenant=default&partition={DEMO_PARTITION}",
            base="sentinel",
            body={
                "kind": "log",
                "log": {
                    "selector": '{service="strata-demo"}',
                    "window": "5m",
                    "condition": {"type": "count", "operator": "gt", "threshold": 0},
                },
            },
            max_lines=20,
            expect_ok=False,
        )
        self.http(
            "POST",
            f"/v1/alerts/rules/preview?tenant=default&partition={DEMO_PARTITION}",
            base="sentinel",
            body={
                "kind": "trace",
                "trace": {
                    "query": "{ status = error }",
                    "window": "5m",
                    "condition": {"type": "count", "operator": "gte", "threshold": 100},
                },
            },
            max_lines=20,
            expect_ok=False,
        )
        self.http(
            "POST",
            f"/v1/alerts/rules/test?tenant=default&partition={DEMO_PARTITION}&group={group}",
            base="sentinel",
            max_lines=30,
            expect_ok=False,
        )
        self.http(
            "GET",
            f"/v1/alerts?tenant=default&partition={DEMO_PARTITION}",
            base="sentinel",
            max_lines=40,
            expect_ok=False,
        )
        self.note(
            "UI: Doctor -> Alerts shows the group with kind=log/trace rules; "
            "Doctor -> Incidents receives anything routed from these rules. "
            "Cleanup removes the demo rule group."
        )

    def step_acl(self) -> None:
        self.banner("10 · Metrics access control (P0-04)")
        self.section(
            "Preview the metrics ACL",
            "Doctor computes the metrics ACL decision from the published access policy "
            "and reports whether enforcement or observe mode is active.",
        )
        bg = self.secret("DOCTOR_BREAK_GLASS_TOKEN")
        self.http(
            "GET",
            "/v1/access/metrics/preview",
            base="doctor",
            token=bg,
            max_lines=40,
            expect_ok=False,
        )
        self.http(
            "GET",
            "/v1/access/metrics/rejected?tenant=default&limit=20",
            base="doctor",
            token=bg,
            max_lines=40,
            expect_ok=False,
        )
        self.section(
            "Query a metric",
            "A scoped viewer sees only series allowed by metrics partitions; admin "
            "identities see all. Observe mode never drops data, it records the would-deny.",
        )
        self.http(
            "GET",
            "/api/v1/query?query=up",
            base="doctor",
            token=bg,
            max_lines=30,
            expect_ok=False,
        )
        self.note(
            "UI: Doctor -> Metrics / Settings shows the metrics ACL preview and rejected "
            "series. Set DOCTOR_METRICS_ACL=enforce to block unauthorized series."
        )

    def step_supplychain(self) -> None:
        self.banner("11 · Supply-chain security (P0-05)")
        self.section(
            "Show policy and waivers",
            "Guardian stores the supply-chain policy and CVE waivers under "
            "/.supplychain; the UI exposes the same policy and attestation lookup.",
        )
        self.guardian(["supplychain", "policy-show"], max_lines=40, check=False)
        self.guardian(["supplychain", "waiver-list"], max_lines=30, check=False)
        self.pause()

        self.section(
            "Write and verify an attestation",
            "Attestations are keyed by digest and carry SBOM, scan, signature and "
            "provenance. guardianctl supplychain verify is the CLI equivalent of the "
            "Guardian CHECK gate.",
        )
        att_path = self.tmp / "strata-demo-attestation.json"
        policy_path = self.tmp / "strata-demo-supplychain-policy.yaml"
        digest = "sha256:strata-demo-demo1234567890"
        attestation = {
            "version": 1,
            "tenant": "default",
            "repo": "strata-demo-web",
            "digest": digest,
            "sbom": {"digest": digest, "format": "spdx-json"},
            "scan": {"vulnerabilities": []},
            "signature": "strata-demo-signer",
            "provenance": "github.com/radryc/strata-demo",
            "decision": {"result": "pass"},
        }
        att_path.write_text(json.dumps(attestation, indent=2))
        policy_path.write_text(
            "version: 1\nmode: enforce\nrequire:\n  sbom: true\n  signature: true\n"
            "vulnerabilities:\n  maxSeverity: high\n"
        )
        self.guardian(
            ["supplychain", "attestation-put", "--file", str(att_path)],
            max_lines=20,
            check=False,
        )
        self.guardian(
            [
                "supplychain",
                "attestation-show",
                "--tenant",
                "default",
                "--repo",
                "strata-demo-web",
                "--digest",
                digest,
            ],
            max_lines=30,
            check=False,
        )
        self.guardian(
            [
                "supplychain",
                "verify",
                "--attestation",
                str(att_path),
                "--policy",
                str(policy_path),
                "--require-signature",
                "--require-sbom-digest",
                "--identity",
                "strata-demo-signer",
            ],
            max_lines=30,
            check=False,
        )
        bad_path = self.tmp / "strata-demo-unsigned-attestation.json"
        bad = dict(attestation)
        bad.pop("signature", None)
        bad_path.write_text(json.dumps(bad, indent=2))
        self.guardian(
            [
                "supplychain",
                "verify",
                "--attestation",
                str(bad_path),
                "--policy",
                str(policy_path),
                "--require-signature",
            ],
            max_lines=20,
            check=False,
        )
        self.guardian(["supplychain", "admission-policy"], max_lines=20, check=False)
        self.http("GET", "/api/supplychain/policy", base="guardian", max_lines=40, expect_ok=False)
        self.note(
            "UI: Guardian -> Supply chain shows policy mode, waivers, and attestation "
            "lookup by repo/digest. The demo attestation lookup can be queried above."
        )

    def step_kestrel(self) -> None:
        self.banner("16 · Kestrel — issues, reviews, links, inbox, ledger")
        self.section(
            "Health, meta, projects",
            "Kestrel runs in OIDC mode for humans and accepts an API token for the tour. "
            "The demo project holds an issue and a deploy review with evidence links.",
        )
        token = self.secret("MONOFS_TOKEN")
        self.http("GET", "/healthz", base="kestrel", max_lines=5, expect_ok=False)
        self.http("GET", "/api/v1/meta", base="kestrel", max_lines=30, expect_ok=False)
        status, _, projects = self.http(
            "GET", "/api/v1/projects", base="kestrel", token=token, max_lines=30, expect_ok=False
        )
        project_key = "demo"
        if status != 200 or not isinstance(projects, list) or not any(
            p.get("key") == project_key for p in projects if isinstance(p, dict)
        ):
            self.http(
                "POST",
                "/api/v1/projects",
                base="kestrel",
                token=token,
                headers={"X-Kestrel-Principal": "alice"},
                body={"key": project_key, "name": "Strata Demo Board", "description": "Created by strata-demo.py"},
                max_lines=20,
                expect_ok=False,
            )
        self.pause()

        self.section(
            "Issue workflow",
            "Create an issue, assign it, comment, attach evidence links, then read the "
            "timeline and inbox.",
        )
        _, _, issue = self.http(
            "POST",
            f"/api/v1/projects/{project_key}/issues",
            base="kestrel",
            token=token,
            headers={"X-Kestrel-Principal": "alice"},
            body={
                "title": "Investigate Strata demo app failure",
                "body": "Created by the guided tour: watch probe failure and recovery.",
                "assignee": "alice",
                "priority": "high",
                "labels": ["strata-demo", "reliability"],
            },
            max_lines=30,
            expect_ok=False,
        )
        issue_ref = issue.get("ref", "") if isinstance(issue, dict) else ""
        if issue_ref:
            self.http(
                "POST",
                f"/api/v1/issues/{issue_ref}/comments",
                base="kestrel",
                token=token,
                headers={"X-Kestrel-Principal": "bob"},
                body={"body": "Reproduced in the demo namespace; linking trace and Guardian partition."},
                max_lines=20,
                expect_ok=False,
            )
            for link in (
                {"kind": "trace", "ref": "trace://strata-demo-guided-tour", "label": "demo trace"},
                {"kind": "guardian", "ref": "guardian://strata-demo/web", "label": "demo partition"},
            ):
                self.http(
                    "POST",
                    f"/api/v1/issues/{issue_ref}/links",
                    base="kestrel",
                    token=token,
                    headers={"X-Kestrel-Principal": "alice"},
                    body=link,
                    max_lines=15,
                    expect_ok=False,
                )
            self.http(
                "GET",
                f"/api/v1/issues/{issue_ref}",
                base="kestrel",
                token=token,
                max_lines=60,
                expect_ok=False,
            )
        self.pause()

        self.section(
            "Review workflow and decision",
            "Create a deploy review, add a check, cast a vote/decision, and inspect the "
            "inbox and recent events.",
        )
        _, _, review = self.http(
            "POST",
            f"/api/v1/projects/{project_key}/reviews",
            base="kestrel",
            token=token,
            headers={"X-Kestrel-Principal": "alice"},
            body={
                "title": "Deploy Strata demo app",
                "body": "Approve the example app rollout for the demo partition.",
                "reviewKind": "deploy",
                "subjectRef": "guardian://strata-demo/web",
                "risk": "high",
                "priority": "high",
            },
            max_lines=30,
            expect_ok=False,
        )
        review_ref = review.get("ref", "") if isinstance(review, dict) else ""
        if review_ref:
            self.http(
                "POST",
                f"/api/v1/reviews/{review_ref}/checks",
                base="kestrel",
                token=token,
                headers={"X-Kestrel-Principal": "ci"},
                body={"name": "guardian/plan", "status": "passing", "detail": "no drift"},
                max_lines=20,
                expect_ok=False,
            )
            self.http(
                "POST",
                f"/api/v1/reviews/{review_ref}/decision",
                base="kestrel",
                token=token,
                headers={"X-Kestrel-Principal": "alice"},
                body={"decision": "approve", "comment": "blast radius is acceptable for the demo"},
                max_lines=30,
                expect_ok=False,
            )
            self.http(
                "GET",
                f"/api/v1/reviews/{review_ref}",
                base="kestrel",
                token=token,
                max_lines=60,
                expect_ok=False,
            )
        self.http(
            "GET",
            "/api/v1/inbox",
            base="kestrel",
            token=token,
            headers={"X-Kestrel-Principal": "alice"},
            max_lines=60,
            expect_ok=False,
        )
        self.http(
            "GET",
            "/api/v1/events?limit=10",
            base="kestrel",
            token=token,
            max_lines=40,
            expect_ok=False,
        )
        self.note(
            "UI: Kestrel at http://kestrel.strata.local (Authentik SSO as akadmin/password) "
            "-> project demo shows the issue, deploy review, checks, comments, links, inbox, "
            "and ledger projections. Docker/standalone starts dev auth by default; the chart "
            "uses OIDC plus the machine API token."
        )

    def step_fcb(self) -> None:
        self.banner("15 · FCB (fcm-bridge) receiver + device acknowledgement")
        self.section(
            "Configure partition routing for FCB + Kestrel",
            "FCB is the first-class mobile receiver (fcm-bridge). Non-critical alerts can "
            "route to Kestrel while critical pages route to an FCB target; the receiver "
            "configuration validates types, events, severities, and targets.",
        )
        routing = {
            "version": 1,
            "tenant": "default",
            "partition": DEMO_PARTITION,
            "receivers": [
                {
                    "name": "mobile-fcb",
                    "type": "fcb",
                    "description": "Demo fcm-bridge mobile receiver",
                    "target": "strata-demo-mobile",
                    "events": ["alert", "incident"],
                },
                {
                    "name": "kestrel-noncritical",
                    "type": "kestrel",
                    "description": "Non-critical alerts file Kestrel issues",
                    "target": "demo",
                    "severities": ["non-critical"],
                },
            ],
            "partitionReceiver": "mobile-fcb",
            "routes": [],
            "alertRoutes": [],
        }
        self.http(
            "PUT",
            f"/v1/alerts/receivers?tenant=default&partition={DEMO_PARTITION}",
            base="sentinel",
            body=routing,
            max_lines=30,
            expect_ok=False,
        )
        self.http(
            "GET",
            f"/v1/alerts/receivers?tenant=default&partition={DEMO_PARTITION}",
            base="sentinel",
            max_lines=60,
            expect_ok=False,
        )
        self.pause()

        self.section(
            "Create a page and ack/nack it from a device",
            "A Sentinel alert represents the page. fcm-bridge posts doctor.android.ack/v1 "
            "back to /v1/alerts/intake/fcb/ack signed with the shared HMAC secret "
            "(X-Doctor-Signature). The demo signs each ack/nack callback exactly like the bridge.",
        )
        dedupe = f"strata-demo-fcb-{int(time.time())}"
        status, _, created = self.http(
            "POST",
            "/v1/alerts/subspace?tenant=default",
            base="sentinel",
            body={
                "source": "strata-demo",
                "severity": "critical",
                "labels": {"alertname": "StrataDemoMobilePage"},
                "annotations": {"summary": "Demo mobile page via FCB"},
                "audience": {"type": "partitions", "partitions": [DEMO_PARTITION]},
                "dedupeKey": dedupe,
            },
            max_lines=40,
            expect_ok=False,
        )
        alert_payload = created.get("alert") if isinstance(created, dict) else None
        alert_id = ""
        if isinstance(alert_payload, dict):
            alert_id = str(alert_payload.get("fingerprint") or alert_payload.get("id") or "")
        if not alert_id:
            _, _, alerts = self.http(
                "GET",
                f"/v1/alerts?tenant=default&partition={DEMO_PARTITION}",
                base="sentinel",
                max_lines=40,
                expect_ok=False,
            )
            if isinstance(alerts, dict):
                for item in alerts.get("alerts") or []:
                    if item.get("labels", {}).get("alertname") == "StrataDemoMobilePage":
                        alert_id = str(item.get("fingerprint") or item.get("id") or "")
                        break
        if alert_id:
            fcb_secret = self.secret("DOCTOR_SENTINEL_FCB_WEBHOOK_SECRET")
            for action in ("ack", "nack"):
                payload = {
                    "schemaVersion": "doctor.android.ack/v1",
                    "pageId": f"page-{dedupe}",
                    "alertId": alert_id,
                    "kind": "alert",
                    "tenant": "default",
                    "partition": "subspace",
                    "action": action,
                    "deviceId": "demo-phone",
                    "deviceName": "Demo phone",
                    "owner": "alice",
                    "targetId": "strata-demo-mobile",
                }
                raw_body = json.dumps(payload)
                signature = "sha256=" + hmac.new(
                    fcb_secret.encode(), raw_body.encode(), hashlib.sha256
                ).hexdigest()
                self.http(
                    "POST",
                    "/v1/alerts/intake/fcb/ack",
                    base="sentinel",
                    headers={
                        "Content-Type": "application/json",
                        "X-Doctor-Signature": signature,
                    },
                    body=raw_body,
                    max_lines=20,
                    expect_ok=False,
                )
                self.http(
                    "GET",
                    f"/v1/alerts/{alert_id}?tenant=default&partition=subspace",
                    base="sentinel",
                    max_lines=40,
                    expect_ok=False,
                )
            self.http(
                "POST",
                f"/v1/alerts/subspace/{dedupe}/resolve?tenant=default",
                base="sentinel",
                max_lines=20,
                expect_ok=False,
            )
        else:
            self.warn("could not resolve the demo alert id for FCB ack/nack; see the response above")
        self.http(
            "GET",
            "/v1/alerts/delivery?tenant=default",
            base="sentinel",
            max_lines=40,
            expect_ok=False,
        )
        self.note(
            "UI: Doctor -> Alerts & Incidents shows the page and ack state; the FCB "
            "receiver and Kestrel severity split are visible in Routing. To send real FCM "
            "pushes, deploy notfify/fcm-bridge and set DOCTOR_SENTINEL_FCB_BACKEND_URL + "
            "DOCTOR_SENTINEL_FCB_ENABLED=true; the ack callback URL is "
            "POST /v1/alerts/intake/fcb/ack."
        )

    def step_agent(self) -> None:
        self.banner("17 · Assistants — Agent + Nightwatch")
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
        self.banner("18 · Backup + restore drill pipeline (P0-10)")
        self.section(
            "What is scheduled",
            "Guardian owns the backup partition; the CronJobs are real Kubernetes objects "
            "covering MonoFS metadata checkpoints, Kestrel SQLite snapshots, signed drills "
            "and a quarterly game-day restore.",
        )
        cron = self.kubectl(["get", "cronjob"], max_lines=15, check=False)
        self.kubectl(["get", "pvc"], max_lines=15, check=False)
        if "monofs-backup" not in cron.stdout:
            self.warn(
                "backup partition is not enabled in this release. Enable it with: "
                "strata up --local (or helm upgrade strata <chart> --reuse-values "
                "--set backup.enabled=true --set backup.sources.monofs=true "
                "--set backup.sources.kestrel=true)"
            )
        self.pause()

        self.section(
            "Backup catalog (RPO/RTO)",
            "monofs-backup exposes the published recovery catalog and Doctor serves it "
            "to the UI at /v1/backup/catalog.",
        )
        backup_bin = self.lazily(
            "monofs-backup", "monofs", "bin/monofs-backup", "./cmd/monofs-backup"
        )
        self.run([backup_bin, "catalog"], max_lines=30, check=False)
        bg = self.secret("DOCTOR_BREAK_GLASS_TOKEN")
        self.http("GET", "/v1/backup/catalog", base="doctor", token=bg, max_lines=60, expect_ok=False)
        self.pause()

        def run_cronjob(cronjob: str, label: str, timeout: str = "180s") -> None:
            if "monofs-backup" not in cron.stdout:
                return
            job = f"strata-demo-{label}-{int(time.time())}"
            self.kubectl(
                ["create", "job", f"--from=cronjob/{cronjob}", job],
                max_lines=10,
                check=False,
            )
            self.kubectl(
                ["wait", "--for=condition=complete", f"job/{job}", f"--timeout={timeout}"],
                max_lines=10,
                check=False,
            )
            self.kubectl(["logs", f"job/{job}", "--tail=60"], max_lines=70, check=False)
            self.kubectl(["delete", "job", job, "--ignore-not-found"], max_lines=5, check=False)

        self.section(
            "Run a backup now",
            "Trigger the scheduled backup CronJob as a one-off Job and read its "
            "verified-manifest output. The manifest, checksums and encryption metadata "
            "are written to the strata-backup PVC.",
        )
        run_cronjob("monofs-backup", "backup")
        self.pause()

        self.section(
            "Run a restore drill now",
            "The drill verifies every unit checksum, measures RTO, and signs the report "
            "with STRATA_BACKUP_DRILL_SECRET (HMAC).",
        )
        run_cronjob("monofs-backup-drill", "drill")
        self.pause()

        self.section(
            "Run a game-day isolated restore",
            "The game-day CronJob restores the newest manifest into an isolated directory "
            "under /backup/game-day and writes a report without touching live data.",
        )
        run_cronjob("monofs-backup-game-day", "gameday")
        self.note(
            "UI: Doctor -> Backups shows the catalog; verify passed=true and measured RTO "
            "in the drill report, and check the manifest checksum chain. The PVC "
            "strata-backup holds /backup/manifests, /backup/drills and /backup/game-day."
        )

    def step_more(self) -> None:
        self.banner("19 · More surfaces — inventory, security, Kestrel")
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
        self.pause()

        self.section(
            "Security surface",
            "Doctor exposes its identity/OIDC configuration and the hash-chained "
            "audit trail. The break-glass token is used for the tour.",
        )
        bg = self.secret("DOCTOR_BREAK_GLASS_TOKEN")
        self.http("GET", "/v1/ui/config", base="doctor", token=bg, max_lines=40, expect_ok=False)
        self.http("GET", "/v1/ui/user", base="doctor", token=bg, max_lines=20, expect_ok=False)
        self.http(
            "GET", "/v1/audit/status", base="doctor", token=bg, max_lines=30, expect_ok=False
        )
        self.http(
            "GET",
            "/v1/audit/events?limit=10",
            base="doctor",
            token=bg,
            max_lines=40,
            expect_ok=False,
        )
        self.note(
            "Guardian/Doctor/MonoFS use OIDC identities, tlsx SPIFFE mTLS between "
            "services, compiled partition RBAC, and a hash-chained audit WAL. "
            "The full audit-event reader requires ClickHouse (DOCTOR_AUDIT_CH_URL); "
            "on the local kind chart the status endpoint reports that boundary. "
            "P0-05 supply chain is covered in its own step."
        )
        self.pause()
        self.section(
            "Collaboration: Kestrel",
            "Kestrel is the unified review board for code, deploys, incidents, "
            "and design changes; the full API workflow is covered in the kestrel step.",
        )
        self.http("GET", "/healthz", base="kestrel", max_lines=10, expect_ok=False)
        self.http("GET", "/api/v1/meta", base="kestrel", max_lines=30, expect_ok=False)
        self.note("See the kestrel step for issues, reviews, comments, links, inbox and events.")

    def step_appobs(self) -> None:
        self.banner("6 · Application depth — RUM, profiling, error tracking")
        bg = self.secret("DOCTOR_BREAK_GLASS_TOKEN")
        now_rfc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        self.section(
            "Real user monitoring (RUM)",
            "Doctor serves a dependency-free browser SDK at /rum.js and accepts "
            "batches at /v1/rum/ingest. RUM is opt-in.",
        )
        self.http("GET", "/rum.js", base="doctor", token=bg, max_lines=12, expect_ok=False)
        status, _, _ = self.http(
            "GET",
            "/v1/rum/summary?tenant=default",
            base="doctor",
            token=bg,
            max_lines=10,
            expect_ok=False,
        )
        if status == 503:
            self.warn("RUM is disabled in this deployment (DOCTOR_RUM_ENABLED=false).")
            self.note(
                "Enable it on the doctor-query Deployment, then re-run this step:"
            )
            self.note(
                "  kubectl -n {ns} set env deploy/doctor-query DOCTOR_RUM_ENABLED=true "
                "DOCTOR_RUM_ALLOWED_ORIGINS=http://localhost:3000".format(ns=self.ns)
            )
            self.note("  kubectl -n {ns} rollout status deploy/doctor-query".format(ns=self.ns))
            self.note(
                "In a Helm-based install, add the same env to the doctor-query "
                "container in deploy/helm/strata/files/partitions/doctor.yaml."
            )
        else:
            self.http(
                "POST",
                "/v1/rum/ingest",
                base="doctor",
                token=bg,
                headers={"Origin": "http://doctor.strata.local"},
                body={
                    "tenant": "default",
                    "events": [
                        {
                            "type": "page",
                            "sessionId": "strata-demo-session",
                            "partition": DEMO_PARTITION,
                            "url": "https://strata.local/demo?token=redacted",
                        },
                        {
                            "type": "vital",
                            "sessionId": "strata-demo-session",
                            "partition": DEMO_PARTITION,
                            "url": "https://strata.local/demo",
                            "name": "LCP",
                            "value": 1180,
                            "rating": "good",
                        },
                        {
                            "type": "vital",
                            "sessionId": "strata-demo-session",
                            "partition": DEMO_PARTITION,
                            "url": "https://strata.local/demo",
                            "name": "CLS",
                            "value": 0.04,
                            "rating": "good",
                        },
                        {
                            "type": "error",
                            "sessionId": "strata-demo-session",
                            "partition": DEMO_PARTITION,
                            "url": "https://strata.local/demo",
                            "message": "TypeError: strata demo failure",
                            "stack": "at demo (app.js:42)",
                        },
                    ],
                },
                max_lines=20,
                expect_ok=False,
            )
            self.http(
                "GET",
                "/v1/rum/summary?tenant=default",
                base="doctor",
                token=bg,
                max_lines=40,
                expect_ok=False,
            )
            self.note(
                "The ingest strips URL query strings, keeps a session id (never a "
                "user id), and respects Do Not Track. The summary returns page "
                "views, error rate, web-vital percentiles, and top pages."
            )
        self.pause()

        self.section(
            "Profiling",
            "Doctor accepts pprof chunks at /v1/profiles/ingest and OTLP profiles "
            "at /v1/profiles/otlp. Profiles are stored next to logs and traces.",
        )
        chunk = base64.b64encode(b"strata-demo fake pprof chunk").decode()
        self.http(
            "POST",
            "/v1/profiles/ingest",
            base="doctor",
            token=bg,
            body={
                "tenant": "default",
                "partition": DEMO_PARTITION,
                "service": "strata-demo-web",
                "type": "cpu",
                "at": now_rfc,
                "chunkBase64": chunk,
            },
            max_lines=15,
            expect_ok=False,
        )
        self.http(
            "GET",
            f"/v1/profiles/services?tenant=default&partition={DEMO_PARTITION}",
            base="doctor",
            token=bg,
            max_lines=20,
            expect_ok=False,
        )
        self.http(
            "GET",
            f"/v1/profiles/query?tenant=default&partition={DEMO_PARTITION}"
            "&service=strata-demo-web&type=cpu",
            base="doctor",
            token=bg,
            max_lines=30,
            expect_ok=False,
        )
        self.http(
            "GET",
            f"/v1/profiles/summary?tenant=default&partition={DEMO_PARTITION}",
            base="doctor",
            token=bg,
            max_lines=30,
            expect_ok=False,
        )
        self.pause()

        self.section(
            "Error tracking",
            "The issue store deduplicates errors by fingerprint and keeps a "
            "status (open/acknowledged/resolved). RUM errors also surface here.",
        )
        status, _, issues_resp = self.http(
            "GET",
            f"/v1/errors?tenant=default&partition={DEMO_PARTITION}",
            base="doctor",
            token=bg,
            max_lines=40,
            expect_ok=False,
        )
        issues = issues_resp.get("issues") if isinstance(issues_resp, dict) else None
        if issues:
            issue_id = str(issues[0].get("id") or "")
            self.http(
                "POST",
                f"/v1/errors/{issue_id}/status?tenant=default&partition={DEMO_PARTITION}",
                base="doctor",
                token=bg,
                body={"status": "resolved", "assignee": "alice", "release": "demo"},
                max_lines=30,
                expect_ok=False,
            )
            self.http(
                "GET",
                f"/v1/errors/{issue_id}?tenant=default&partition={DEMO_PARTITION}",
                base="doctor",
                token=bg,
                max_lines=40,
                expect_ok=False,
            )
        else:
            self.warn(
                "No error issue was created; check that RUM is enabled and the "
                "doctor-query RUM-to-issue bridge is deployed."
            )
        self.note(
            "Issue ids returned above can be updated with "
            "POST /v1/errors/<id>/status. The RUM summary is the aggregate view; "
            "/v1/errors is the per-issue view."
        )

    def step_oncall(self) -> None:
        self.banner("7 · On-call — schedules, overrides, escalation")
        self.section(
            "Who is on call?",
            "doctor-oncall stores versioned schedules in MonoFS and answers "
            "resolve queries without a provider-specific adapter.",
        )
        self.http("GET", "/healthz", base="oncall", max_lines=5)
        self.http("GET", "/v1/meta", base="oncall", max_lines=10)
        start = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self.http(
            "POST",
            f"/v1/oncall/schedules?tenant=default&partition={DEMO_PARTITION}",
            base="oncall",
            body={
                "id": "strata-demo-primary",
                "name": "Strata demo primary",
                "tenant": "default",
                "partition": DEMO_PARTITION,
                "timezone": "UTC",
                "rotations": [
                    {
                        "id": "weekly",
                        "users": ["alice", "bob"],
                        "start": start,
                        "duration": "168h",
                    }
                ],
            },
            max_lines=25,
            expect_ok=False,
        )
        self.http(
            "GET",
            f"/v1/oncall/schedules?tenant=default&partition={DEMO_PARTITION}",
            base="oncall",
            max_lines=30,
            expect_ok=False,
        )
        self.http(
            "GET",
            f"/v1/oncall/resolve?tenant=default&partition={DEMO_PARTITION}"
            "&schedule=strata-demo-primary",
            base="oncall",
            max_lines=20,
            expect_ok=False,
        )
        self.pause()

        self.section(
            "Overrides and escalation",
            "An override wins over the rotation. An escalation policy pages a "
            "sequence of targets until the alert is acknowledged.",
        )
        self.http(
            "POST",
            f"/v1/oncall/overrides?tenant=default&partition={DEMO_PARTITION}",
            base="oncall",
            body={
                "id": "strata-demo-override",
                "schedule": "strata-demo-primary",
                "user": "carol",
                "from": start,
                "to": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 3600)),
                "reason": "demo handoff",
                "createdBy": "strata-demo",
            },
            max_lines=20,
            expect_ok=False,
        )
        self.http(
            "POST",
            f"/v1/oncall/escalations?tenant=default&partition={DEMO_PARTITION}",
            base="oncall",
            body={
                "id": "strata-demo-policy",
                "name": "Strata demo policy",
                "tenant": "default",
                "partition": DEMO_PARTITION,
                "match": {"severity": "critical"},
                "steps": [
                    {
                        "delay": "0m",
                        "target": {
                            "schedule": "strata-demo-primary",
                            "notify": ["#sre-demo"],
                        },
                    },
                    {"delay": "10m", "target": {"user": "bob"}},
                ],
                "repeat": "15m",
                "until": "acknowledged",
            },
            max_lines=30,
            expect_ok=False,
        )
        self.http(
            "GET",
            f"/v1/oncall/escalations?tenant=default&partition={DEMO_PARTITION}",
            base="oncall",
            max_lines=30,
            expect_ok=False,
        )
        self.http(
            "GET",
            "/v1/oncall/overrides?tenant=default&partition=" + DEMO_PARTITION,
            base="oncall",
            max_lines=20,
            expect_ok=False,
        )

        self.section("Cleanup", "Delete the demo-on-call objects.")
        for path in (
            "/v1/oncall/overrides/strata-demo-override",
            "/v1/oncall/escalations/strata-demo-policy",
            "/v1/oncall/schedules/strata-demo-primary",
        ):
            self.http(
                "DELETE",
                path + f"?tenant=default&partition={DEMO_PARTITION}",
                base="oncall",
                max_lines=10,
                expect_ok=False,
            )

    def step_status(self) -> None:
        self.banner("8 · Status page — components, observations, updates")
        self.section(
            "Create or reuse a page",
            "doctor-status maps probes, SLOs, and partition state to a public or "
            "internal status page. This release is internal-only by default.",
        )
        self.http("GET", "/healthz", base="status", max_lines=5)
        self.http("GET", "/status/pages", base="status", max_lines=30, expect_ok=False)
        page_id = "strata-demo"
        status, _, _ = self.http(
            "GET", f"/status/{page_id}", base="status", max_lines=10, expect_ok=False
        )
        if status == 404:
            self.http(
                "POST",
                "/status/pages",
                base="status",
                body={
                    "id": page_id,
                    "name": "Strata demo status",
                    "tenant": "default",
                    "visibility": "internal",
                    "components": [
                        {
                            "id": "web",
                            "name": "Strata demo web",
                            "sources": [
                                {
                                    "kind": "probe",
                                    "partition": DEMO_PARTITION,
                                    "probe": "web-health",
                                }
                            ],
                        }
                    ],
                },
                max_lines=40,
                expect_ok=False,
            )
        else:
            self.note(f"status page {page_id} already exists; reusing it.")
        self.http("GET", "/status/pages", base="status", max_lines=40, expect_ok=False)
        self.pause()

        self.section(
            "Observation",
            "A collector writes observations; the service applies hysteresis and "
            "state precedence.",
        )
        self.http(
            "PUT",
            f"/status/{page_id}/observations",
            base="status",
            body={
                "component": "web",
                "partitionState": "healthy",
                "probeUp": True,
            },
            max_lines=20,
            expect_ok=False,
        )
        self.http("GET", f"/status/{page_id}", base="status", max_lines=40, expect_ok=False)
        self.pause()

        self.section(
            "Incident update",
            "Publish an update; it appears in the page, the incident list, the "
            "Atom feed, and subscriber notifications.",
        )
        self.http(
            "POST",
            f"/status/{page_id}/updates",
            base="status",
            body={
                "status": "investigating",
                "components": ["web"],
                "body": "Demo incident: exercising the status-page path.",
                "publish": True,
            },
            max_lines=30,
            expect_ok=False,
        )
        self.http(
            "GET", f"/status/{page_id}/incidents", base="status", max_lines=40, expect_ok=False
        )
        self.http("GET", "/status.json", base="status", max_lines=40, expect_ok=False)
        self.note(
            "The page is additive and has no delete endpoint in this release; "
            "delete the MonoFS path if you need a clean slate."
        )

    def step_runbook(self) -> None:
        self.banner("12 · Runbooks — validation, dry-run, approvals")
        self.section(
            "What the executor can do",
            "A runbook is a YAML workflow: wait, approval, notify, guardian "
            "reconcile/rollback, probe.run, signed script, Kestrel issue, and "
            "doctor.query. Mutating steps stay behind guards and approvals.",
        )
        binary = self.lazily(
            "guardian-runbook", "guardian", "bin/guardian-runbook", "./cmd/guardian-runbook"
        )
        runbook = self.tmp / "strata-demo-runbook.yaml"
        runbook.write_text(
            f"""\
version: 1
id: strata-demo-runbook
name: Strata demo runbook
description: Read-only demo used to validate the executor.
tenant: default
partition: {DEMO_PARTITION}
match:
  alerts: [StrataDemoDemo]
parameters:
  - name: environment
    type: enum
    values: [staging, production]
    required: true
guards:
  environment: production
  maxConcurrent: 1
steps:
  - id: settle
    action: wait
    with:
      duration: 1s
  - id: approval
    action: approval
  - id: notify
    action: notify
    with:
      message: "demo runbook passed for ${{environment}}"
"""
        )
        self.run([binary, "validate", "--file", str(runbook)], max_lines=20, check=False)
        self.pause()
        self.section(
            "Dry run with an approval",
            "The dry run prints each step and skips side effects; --approve "
            "releases the approval gate.",
        )
        self.run(
            [
                binary,
                "run",
                "--file",
                str(runbook),
                "--dry-run",
                "--approve",
                "strata-demo-operator",
                "--param",
                "environment=staging",
                "--format",
                "text",
            ],
            max_lines=60,
            check=False,
        )
        self.pause()
        self.section(
            "Worker status",
            "guardiand runs an in-process worker; the separate deployment is "
            "opt-in and rate-isolated.",
        )
        self.kubectl(
            ["get", "deploy", "guardian-runbook"],
            max_lines=8,
            check=False,
        )
        self.note(
            "To run the standalone worker, set runbook.worker.enabled=true "
            "(and optionally allowWrites/allowScript) in the Helm values. "
            "Production script steps also require a signed HMAC and an "
            "allowlisted image."
        )

    def step_chaos(self) -> None:
        self.banner("13 · Chaos engineering — plan, guard, execute and verify (P0-08)")
        self.section(
            "Guardrails first",
            "A ChaosExperiment names a target, a fault, a duration, a steady-state "
            "hypothesis, guards, and an approval mode. Production needs an "
            "explicit approval and a signed secret.",
        )
        binary = self.lazily(
            "guardian-chaos", "guardian", "bin/guardian-chaos", "./cmd/guardian-chaos"
        )
        deploy = self.ensure_demo_app()
        svc = self.demo_k8s_service_name()
        steady_url = (
            f"http://{svc}.{self.ns}.svc.cluster.local:80/"
            if svc
            else "http://web:80/"
        )
        experiment = self.tmp / "strata-demo-pod-kill.yaml"
        experiment.write_text(
            f"""\
version: 1
id: strata-demo-pod-kill
name: Kill one demo replica and verify recovery
tenant: default
partition: {DEMO_PARTITION}
target:
  kind: selector
  labels:
    "guardian.partition": {DEMO_PARTITION}
    namespace: {self.ns}
  maxAffected: 1
fault:
  type: pod-kill
  duration: 15s
steadyState:
  - kind: probe
    probe: {steady_url}
    expect:
      status: up
guards:
  environment: staging
  maxDuration: 2m
  abortOn:
    - probe:failures>=3
approval: auto
"""
        )
        self.run([binary, "validate", "--file", str(experiment)], max_lines=20, check=False)
        self.pause()
        self.section(
            "Plan the fault",
            "The plan shows the Chaos Mesh manifest. No cluster mutation happens "
            "until run is called without --dry-run.",
        )
        self.run([binary, "plan", "--file", str(experiment)], max_lines=80, check=False)
        self.pause()
        self.section("Dry run", "Print the manifest and skip kubectl apply.")
        self.run(
            [binary, "run", "--file", str(experiment), "--dry-run"],
            max_lines=80,
            check=False,
        )
        self.pause()
        self.section(
            "Execute the fault",
            "If Chaos Mesh is installed, guardian-chaos applies the PodChaos manifest, "
            "waits for the duration, removes it, and verifies the app recovers. If "
            "Chaos Mesh is absent, the demo performs an equivalent real pod-kill with "
            "kubectl so the probe/failure path is still exercised.",
        )
        crd = self.kubectl(
            ["get", "crd", "podchaos.chaos-mesh.org"],
            max_lines=6,
            check=False,
            capture=True,
            show_output=False,
        )
        chaos_mesh = crd.returncode == 0
        if chaos_mesh:
            report = self.tmp / "strata-demo-chaos-report.json"
            self.run(
                [binary, "run", "--file", str(experiment), "--report", str(report)],
                max_lines=80,
                timeout=90,
                check=False,
            )
            if report.exists():
                self.note(report.read_text().strip())
            self.note("UI: Guardian probe history and Doctor probes/alerts show the fault window.")
        else:
            self.warn(
                "Chaos Mesh CRD not found; using real kubectl pod-delete fallback. "
                "Install Chaos Mesh and enable chaos.enabled=true for CRD execution."
            )
            self.kubectl(
                ["delete", "pod", "-l", f"guardian.partition={DEMO_PARTITION}", "--wait=false"],
                max_lines=10,
                check=False,
            )
            self.wait_for(
                "demo Deployment to replace the killed pod",
                lambda: self.kubectl(
                    ["get", "deploy", deploy, "-o", "jsonpath={.status.readyReplicas}"],
                    capture=True,
                    check=False,
                    max_lines=1,
                    show_output=False,
                ).stdout.strip()
                == "1",
                timeout=90,
                interval=3,
            )
            self.kubectl(
                ["get", "pods", "-l", f"guardian.partition={DEMO_PARTITION}", "-o", "wide"],
                max_lines=20,
            )
        self.kubectl(["get", "deploy", "guardian-chaos"], max_lines=6, check=False)
        self.note(
            "When Chaos Mesh CRDs are installed the guardian-chaos report records: "
            "experiment, started/ended, status, steady-state checks, recovery checks "
            "and abortedBy. Without Chaos Mesh the demo performs the real kubectl "
            "pod-delete fallback above; enable the worker with chaos.enabled=true "
            "for scheduled game-days under /runs."
        )

    def step_finops(self) -> None:
        self.banner("14 · FinOps + capacity — rightsize, forecast, anomaly")
        self.section(
            "Normalized billing and rightsizing",
            "doctor-cost is a standalone CLI over FOCUS-aligned rows; the demo "
            "uses generated sample data so it never touches a cloud bill.",
        )
        binary = self.lazily("doctor-cost", "doctor", "bin/doctor-cost", "./cmd/doctor-cost")
        rows_path = self.tmp / "strata-demo-rows.json"
        usage_path = self.tmp / "strata-demo-usage.json"
        rows = []
        for offset in range(35):
            start = time.strftime(
                "%Y-%m-%dT00:00:00Z", time.gmtime(time.time() - offset * 86400)
            )
            end = time.strftime(
                "%Y-%m-%dT00:00:00Z", time.gmtime(time.time() - (offset - 1) * 86400)
            )
            cost = 18.0 + (offset % 5) * 0.7
            if offset == 2:
                cost += 35.0  # deliberate spike for the anomaly detector
            rows.append(
                {
                    "billingAccount": "demo-account",
                    "provider": "aws",
                    "service": "ec2",
                    "resourceId": f"i-demo-{offset:03d}",
                    "resourceType": "compute",
                    "region": "us-east-1",
                    "usageStart": start,
                    "usageEnd": end,
                    "cost": cost,
                    "currency": "USD",
                    "chargeType": "Usage",
                    "tags": {"guardian.partition": DEMO_PARTITION},
                }
            )
        rows_path.write_text(json.dumps(rows, indent=2))
        usage_path.write_text(
            json.dumps(
                [
                    {
                        "tenant": "default",
                        "partition": DEMO_PARTITION,
                        "namespace": self.ns,
                        "workload": "strata-demo-web",
                        "cpuRequestMilli": 1000,
                        "cpuLimitMilli": 1000,
                        "cpuP95Milli": 80,
                        "memRequestBytes": 1 << 30,
                        "memLimitBytes": 1 << 30,
                        "memP95Bytes": 200 << 20,
                    }
                ],
                indent=2,
            )
        )
        self.run(
            [binary, "rightsize", "--usage", str(usage_path), "--format", "json"],
            max_lines=40,
            check=False,
        )
        self.pause()
        self.section(
            "Forecast and anomaly",
            "EWMA forecast over normalized rows plus a robust z-score anomaly "
            "scan. The spike at day 2 is deliberate.",
        )
        self.run(
            [binary, "forecast", "--rows", str(rows_path), "--format", "json"],
            max_lines=30,
            check=False,
        )
        self.run(
            [
                binary,
                "anomaly",
                "--rows",
                str(rows_path),
                "--min-days",
                "3",
                "--format",
                "json",
            ],
            max_lines=40,
            check=False,
        )
        self.pause()
        self.section(
            "Publish to Doctor",
            "Doctor stores cost batches under /v1/cost and serves summary, "
            "breakdown, budget, and forecast views.",
        )
        bg = self.secret("DOCTOR_BREAK_GLASS_TOKEN")
        today = time.strftime("%Y-%m-%d", time.gmtime())
        self.forward_for("doctor")
        self.run(
            [
                binary,
                "publish",
                "--rows",
                str(rows_path),
                "--period",
                today,
                "--url",
                f"http://127.0.0.1:{PORTS['doctor-query']}",
                "--tenant",
                "default",
                "--token",
                bg,
            ],
            max_lines=20,
            check=False,
        )
        self.http(
            "GET",
            "/v1/cost/summary?tenant=default",
            base="doctor",
            token=bg,
            max_lines=40,
            expect_ok=False,
        )
        self.note(
            "Capacity planning also uses k8s-top (node/pod utilization) and the "
            "rightsizing output above. Cost is showback, not automatic resize."
        )

    def atlas_ensure(self, path: str, body: dict[str, Any], token: str) -> None:
        status, _, _ = self.http(
            "GET", path, base="atlas", token=token, quiet=True, expect_ok=False
        )
        existed = status == 200
        headers: dict[str, str] | None = None
        if existed and self.last_headers is not None:
            version = self.last_headers.get("X-Atlas-VersionId")
            if version:
                headers = {"If-Match": version}
        self.http(
            "PUT",
            path,
            base="atlas",
            token=token,
            headers=headers,
            body=body,
            quiet=True,
            expect_ok=True,
        )
        if not existed and path not in self.atlas_demo_created:
            self.atlas_demo_created.append(path)

    def ensure_atlas_mock_provider(self) -> bool:
        """Deploy a tiny in-cluster OpenAI-compatible mock for gateway tests."""
        manifest = f"""\
apiVersion: v1
kind: ConfigMap
metadata:
  name: {ATLAS_MOCK_NAME}
  namespace: {self.ns}
  labels:
    strata.demo: "atlas"
data:
  default.conf: |
    server {{
      listen 8080;
      location / {{
        default_type application/json;
        return 200 '{{"id":"chatcmpl-demo","object":"chat.completion","model":"gpt-4o-mini","choices":[{{"index":0,"message":{{"role":"assistant","content":"demo-ok"}},"finish_reason":"stop"}}],"usage":{{"prompt_tokens":12,"completion_tokens":8,"total_tokens":20}}}}';
      }}
    }}
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: {ATLAS_MOCK_NAME}
  namespace: {self.ns}
  labels:
    strata.demo: "atlas"
spec:
  replicas: 1
  selector:
    matchLabels:
      app: {ATLAS_MOCK_NAME}
  template:
    metadata:
      labels:
        app: {ATLAS_MOCK_NAME}
        strata.demo: "atlas"
    spec:
      containers:
        - name: mock
          image: {DEMO_IMAGE}
          imagePullPolicy: IfNotPresent
          ports:
            - name: http
              containerPort: 8080
          volumeMounts:
            - name: config
              mountPath: /etc/nginx/conf.d/default.conf
              subPath: default.conf
              readOnly: true
      volumes:
        - name: config
          configMap:
            name: {ATLAS_MOCK_NAME}
---
apiVersion: v1
kind: Service
metadata:
  name: {ATLAS_MOCK_NAME}
  namespace: {self.ns}
  labels:
    strata.demo: "atlas"
spec:
  selector:
    app: {ATLAS_MOCK_NAME}
  ports:
    - name: http
      port: 8080
      targetPort: 8080
"""
        path = self.tmp / f"{ATLAS_MOCK_NAME}.yaml"
        path.write_text(manifest)
        proc = self.kubectl(
            ["apply", "-f", str(path)], capture=True, check=False, max_lines=20
        )
        if proc.returncode != 0:
            self.warn(
                f"could not deploy Atlas mock provider: {(proc.stdout or proc.stderr).strip()}"
            )
            return False
        proc = self.kubectl(
            [
                "rollout",
                "status",
                f"deploy/{ATLAS_MOCK_NAME}",
                "--timeout=90s",
            ],
            capture=True,
            check=False,
            timeout=100,
            max_lines=10,
        )
        if proc.returncode != 0:
            self.warn("Atlas mock provider did not become ready")
            return False
        return True

    def atlas_create_key(
        self,
        key_id: str,
        raw_key: str,
        token: str,
        *,
        allowed_pool_sets: list[str],
        allowed_models: list[str],
        **overrides: Any,
    ) -> None:
        body: dict[str, Any] = {
            "keyId": key_id,
            "tenant": "default",
            "partition": DEMO_PARTITION,
            "rawKey": raw_key,
            "allowedPoolSets": allowed_pool_sets,
            "allowedModels": allowed_models,
            "rpmLimit": 60,
            "tpmLimit": 100000,
            "maxConcurrency": 4,
            "dailyBudgetUsd": 10,
            "monthlyBudgetUsd": 200,
            "enabled": True,
        }
        body.update(overrides)
        self.http(
            "POST",
            "/v1/keys",
            base="atlas",
            token=token,
            body=body,
            max_lines=15,
            quiet=True,
        )
        path = f"/v1/keys/default/{key_id}"
        if path not in self.atlas_demo_created:
            self.atlas_demo_created.append(path)

    def atlas_delete_key(self, key_id: str, token: str) -> None:
        path = f"/v1/keys/default/{key_id}"
        self.http(
            "DELETE",
            path,
            base="atlas",
            token=token,
            quiet=True,
            max_lines=5,
            expect_ok=False,
        )
        if path in self.atlas_demo_created:
            self.atlas_demo_created.remove(path)

    def step_atlas(self) -> None:
        self.banner("P0-32 · Atlas capacity management — pools, plans, keys")

        def check(condition: bool, label: str) -> None:
            if condition:
                self.ok(label)
            else:
                self.warn(f"expected: {label}")
        self.section(
            "Atlas control plane",
            "atlasd stores /atlas/v1 through the live MonoFS GuardianPath CAS API. "
            "atlas-agent pushes supply snapshots; atlas-gateway fronts API/LLM provider pools.",
        )
        self.kubectl(
            ["get", "deploy,daemonset,svc", "-l", "app.kubernetes.io/name=atlas"],
            max_lines=30,
            check=False,
        )
        token = self.secret("ATLAS_TOKEN")
        self.http("GET", "/healthz", base="atlas", token=token, max_lines=10)
        self.http("GET", "/readyz", base="atlas", token=token, max_lines=10)
        self.pause()

        self.section(
            "Seed demo capacity state",
            "CapacityPool / CapacityPoolSet / PoolRate / WorkloadCapacity are written "
            "through atlasd's authenticated REST API and persisted in MonoFS.",
        )
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        aws_pool = {
            "apiVersion": "atlas/v1alpha1",
            "kind": "CapacityPool",
            "metadata": {"name": "aws-eu", "labels": {"strata.demo": "true"}},
            "spec": {
                "kind": "kubernetes",
                "cloud": "aws",
                "region": "eu-west-1",
                "marketTier": "reserved",
                "residencyTags": ["eu"],
                "kubernetes": {
                    "pusherRef": "k8s-main",
                    "clusterName": "prod-aws-eu-1",
                    "ingressEndpoint": "https://atlas.strata.local",
                    "tlsSAN": "spiffe://strata/cluster/prod-aws-eu-1/pool/aws-eu",
                },
                "capacityCeiling": {
                    "cpuMillicores": 32000,
                    "memoryBytes": 137438953472,
                },
                "enabled": True,
            },
        }
        gcp_pool = {
            "apiVersion": "atlas/v1alpha1",
            "kind": "CapacityPool",
            "metadata": {"name": "gcp-eu", "labels": {"strata.demo": "true"}},
            "spec": {
                "kind": "kubernetes",
                "cloud": "gcp",
                "region": "europe-west1",
                "marketTier": "spot",
                "residencyTags": ["eu"],
                "kubernetes": {
                    "pusherRef": "k8s-gcp-eu",
                    "clusterName": "prod-gcp-eu-1",
                    "ingressEndpoint": "https://atlas-gateway.strata.local",
                    "tlsSAN": "spiffe://strata/cluster/prod-gcp-eu-1/pool/gcp-eu",
                },
                "capacityCeiling": {
                    "cpuMillicores": 64000,
                    "memoryBytes": 274877906944,
                },
                "enabled": True,
            },
        }
        api_pool = {
            "apiVersion": "atlas/v1alpha1",
            "kind": "CapacityPool",
            "metadata": {"name": "demo-llm", "labels": {"strata.demo": "true"}},
            "spec": {
                "kind": "api",
                "cloud": "api",
                "region": "global",
                "marketTier": "api",
                "api": {
                    "provider": "openai-compat",
                    "baseUrl": f"http://{ATLAS_MOCK_NAME}.{self.ns}.svc.cluster.local:8080/v1",
                    "secretEnv": "OPENAI_API_KEY",
                    "models": ["gpt-4o-mini"],
                    "compatGroup": "openai",
                    "rpmLimit": 600,
                    "tpmLimit": 200000,
                    "maxConcurrency": 16,
                },
                "enabled": True,
            },
        }
        rate = lambda pool, vcpu, mem, inp, outp: {
            "apiVersion": "atlas/v1alpha1",
            "kind": "PoolRate",
            "metadata": {"name": f"rate-{pool}"},
            "spec": {
                "pool": pool,
                "currency": "USD",
                "vcpuHourlyUsd": vcpu,
                "memoryGiBHourlyUsd": mem,
                "inputPer1MTokensUsd": inp,
                "outputPer1MTokensUsd": outp,
                "egressUsdPerGbTo": {"europe-west1": 0.02, "eu-west-1": 0.0},
                "source": "bootstrap",
                "updatedAt": now,
            },
        }
        poolset = {
            "apiVersion": "atlas/v1alpha1",
            "kind": "CapacityPoolSet",
            "metadata": {"name": "demo-prod", "labels": {"strata.demo": "true"}},
            "spec": {
                "tenant": "default",
                "pools": ["aws-eu", "gcp-eu", "demo-llm"],
                "poolPriority": ["reserved", "spot", "api"],
            },
        }
        workload = {
            "apiVersion": "atlas/v1alpha1",
            "kind": "WorkloadCapacity",
            "metadata": {"name": "web", "labels": {"strata.demo": "true"}},
            "spec": {
                "tenant": "default",
                "partition": DEMO_PARTITION,
                "intent": "serve",
                "service": "web",
                "namespace": self.ns,
                "deploymentName": "strata-demo-web",
                "poolSet": "demo-prod",
                "homePool": "aws-eu",
                "strategy": "locality-first-waterfall",
                "versionSkewPolicy": "strict",
                "shape": {
                    "cpuMillicores": 1000,
                    "memoryBytes": 1073741824,
                    "estEgressGbPerHr": 10,
                },
                "bounds": {
                    "minReplicas": 2,
                    "maxReplicas": 6,
                    "minWarmPerSpillPool": 0,
                    "maxHourlySpendUsd": 0,
                    "maxScaleStepPerMin": 0,
                },
                "triggers": {
                    "utilizationWatermark": 0.70,
                    "pendingPodTimeoutSec": 75,
                },
                "constraints": {
                    "allowedRegions": ["eu-west-1", "europe-west1"],
                    "maxCrossCloudRttMs": 500,
                },
                "hysteresis": {
                    "minSavingsRatio": 0.15,
                    "dwellSeconds": 900,
                    "drainTimeoutSec": 60,
                },
            },
        }
        self.atlas_ensure("/v1/pools/aws-eu", aws_pool, token)
        self.atlas_ensure("/v1/pools/gcp-eu", gcp_pool, token)
        self.atlas_ensure("/v1/pools/demo-llm", api_pool, token)
        self.atlas_ensure("/v1/rates/aws-eu", rate("aws-eu", 0.05, 0.005, 0.5, 1.5), token)
        self.atlas_ensure("/v1/rates/gcp-eu", rate("gcp-eu", 0.01, 0.002, 0.0, 0.0), token)
        self.atlas_ensure("/v1/rates/demo-llm", rate("demo-llm", 0.0, 0.0, 0.15, 0.60), token)
        self.atlas_ensure("/v1/poolsets/demo-prod", poolset, token)
        self.atlas_ensure(
            f"/v1/workloads/default/{DEMO_PARTITION}/web", workload, token
        )
        self.ok("seeded aws-eu, gcp-eu, demo-llm, demo-prod and default/strata-demo/web")
        self.pause()

        self.section(
            "Live placement plan and explain",
            "atlasd reconciles every 5s. The plan and DecisionTrace are stored under "
            "/atlas/v1/plans and /atlas/v1/decisions, readable via REST and atlasctl.",
        )
        plan_path = f"/v1/plans/default/{DEMO_PARTITION}/web"
        self.wait_for(
            "Atlas PlacementPlan",
            lambda: self.http(
                "GET", plan_path, base="atlas", token=token, quiet=True, expect_ok=False
            )[0]
            == 200,
            timeout=45,
            interval=2,
        )
        _, _, workload_doc = self.http(
            "GET",
            f"/v1/workloads/default/{DEMO_PARTITION}/web",
            base="atlas",
            token=token,
            max_lines=50,
            expect_ok=False,
        )
        plan_status, _, plan_doc = self.http(
            "GET", plan_path, base="atlas", token=token, max_lines=70, expect_ok=False
        )
        _, _, decision_doc = self.http(
            "GET",
            f"/v1/decisions/default/{DEMO_PARTITION}/web",
            base="atlas",
            token=token,
            max_lines=50,
            expect_ok=False,
        )
        if isinstance(workload_doc, dict):
            wspec = workload_doc.get("spec") or {}
            check(
                wspec.get("service") == "web" and wspec.get("poolSet") == "demo-prod",
                "WorkloadCapacity declares service web on poolSet demo-prod",
            )
        if isinstance(plan_doc, dict):
            allocs = plan_doc.get("allocations") or []
            check(
                plan_doc.get("workloadKey") == f"default/{DEMO_PARTITION}/web",
                "PlacementPlan.workloadKey matches WorkloadCapacity tenant/partition/service",
            )
            check(
                bool(allocs)
                and all(
                    isinstance(a, dict)
                    and "targetReplicas" in a
                    and "trafficWeight" in a
                    and "pool" in a
                    for a in allocs
                ),
                "PlacementPlan allocations include pool, targetReplicas, and trafficWeight",
            )
            check(
                sum(int(a.get("trafficWeight", 0)) for a in allocs if isinstance(a, dict))
                <= 10000,
                "PlacementPlan traffic weights stay within 10000 basis points",
            )
        if isinstance(decision_doc, dict):
            candidates = {
                c.get("pool"): c
                for c in decision_doc.get("candidates") or []
                if isinstance(c, dict)
            }
            check(
                "demo-llm" in candidates,
                "DecisionTrace evaluates the demo-llm API pool as a placement candidate",
            )
            api_candidate = candidates.get("demo-llm")
            if isinstance(api_candidate, dict) and not api_candidate.get("accepted"):
                self.note(
                    "demo-llm is an API pool: workload placement marks it "
                    f"{api_candidate.get('rejectionReason')} without a supply heartbeat; "
                    "atlas-gateway serves it separately through virtual keys."
                )
        self.atlasctl_cli(["pools", "list", "--format", "json"], max_lines=30, check=False)
        self.atlasctl_cli(
            ["plan", "get", f"{DEMO_PARTITION}/web", "--tenant", "default"],
            max_lines=30,
            check=False,
        )
        self.atlasctl_cli(
            ["explain", f"{DEMO_PARTITION}/web", "--tenant", "default"],
            max_lines=50,
            check=False,
        )
        self.pause()

        self.section(
            "Simulate spillover offline",
            "atlasctl simulate runs the real Locality-First + Cost Waterfall pipeline "
            "against a two-pool supply snapshot: aws-eu is saturated, so replicas spill "
            "to gcp-eu spot.",
        )
        scenario = {
            "workload": workload,
            "poolSet": poolset,
            "pools": [aws_pool, gcp_pool],
            "rates": [
                rate("aws-eu", 0.05, 0.005, 0.5, 1.5),
                rate("gcp-eu", 0.01, 0.002, 0.0, 0.0),
            ],
            "supply": [
                {
                    "pool": "aws-eu",
                    "clusterName": "prod-aws-eu-1",
                    "observedAt": now,
                    "allocatableCpuMillicores": 3000,
                    "requestedCpuMillicores": 1000,
                    "allocatableMemBytes": 5368709120,
                    "requestedMemBytes": 1073741824,
                    "workloads": [
                        {
                            "tenant": "default",
                            "partition": DEMO_PARTITION,
                            "service": "web",
                            "desiredReplicas": 5,
                            "readyReplicas": 2,
                            "observedReleases": ["v2"],
                            "avgCpuUtilization": 0.85,
                        }
                    ],
                },
                {
                    "pool": "gcp-eu",
                    "clusterName": "prod-gcp-eu-1",
                    "observedAt": now,
                    "allocatableCpuMillicores": 100000,
                    "requestedCpuMillicores": 1000,
                    "allocatableMemBytes": 107374182400,
                    "requestedMemBytes": 1073741824,
                    "measuredRttFromHomeMs": {"aws-eu": 40},
                    "workloads": [
                        {
                            "tenant": "default",
                            "partition": DEMO_PARTITION,
                            "service": "web",
                            "desiredReplicas": 0,
                            "readyReplicas": 0,
                            "avgCpuUtilization": 0.10,
                        }
                    ],
                },
            ],
        }
        snapshot_path = self.tmp / "atlas-scenario.json"
        snapshot_path.write_text(json.dumps(scenario, indent=2))
        self.atlasctl_cli(
            ["simulate", "--snapshot", str(snapshot_path)],
            max_lines=60,
            check=False,
        )
        sim_status, _, sim_doc = self.http(
            "POST",
            "/v1/simulate",
            base="atlas",
            token=token,
            body={
                "tenant": "default",
                "partition": DEMO_PARTITION,
                "service": "web",
                "replicas": 3,
                "failPools": ["aws-eu"],
            },
            max_lines=50,
            expect_ok=False,
        )
        if isinstance(sim_doc, dict):
            sim_pools = [
                a.get("pool")
                for a in sim_doc.get("allocations") or []
                if isinstance(a, dict)
            ]
            check(
                sim_status == 200 and "gcp-eu" in sim_pools,
                "simulate failPools=[aws-eu] spills default/strata-demo/web onto gcp-eu",
            )
        self.pause()

        self.section(
            "Virtual key, freeze and drain guardrails",
            "Virtual keys are stored under /v1/keys and shared with atlas-gateway "
            "(AllowedPoolSets, model allow-list, RPM/TPM/concurrency, budgets).",
        )
        key_id = "strata-demo-key"
        key_raw = "sk-strata-" + secrets.token_hex(24)
        key_body = {
            "keyId": key_id,
            "tenant": "default",
            "partition": DEMO_PARTITION,
            "rawKey": key_raw,
            "allowedPoolSets": ["demo-prod"],
            "allowedModels": ["gpt-4o-mini"],
            "rpmLimit": 120,
            "tpmLimit": 200000,
            "maxConcurrency": 8,
            "dailyBudgetUsd": 25,
            "monthlyBudgetUsd": 500,
            "enabled": True,
        }
        self.http(
            "POST",
            "/v1/keys",
            base="atlas",
            token=token,
            body=key_body,
            max_lines=25,
        )
        key_path = f"/v1/keys/default/{key_id}"
        if key_path not in self.atlas_demo_created:
            self.atlas_demo_created.append(key_path)
        _, _, keys_doc = self.http(
            "GET", "/v1/keys", base="atlas", token=token, max_lines=30
        )
        if isinstance(keys_doc, list):
            listed = next(
                (k for k in keys_doc if isinstance(k, dict) and k.get("keyId") == key_id),
                None,
            )
            expected_hash = hashlib.sha256(key_raw.encode()).hexdigest()
            check(
                isinstance(listed, dict)
                and listed.get("keyHashSha256") == expected_hash,
                "GET /v1/keys returns the stored SHA-256 hash matching the raw key",
            )
            check(
                isinstance(listed, dict) and "rawKey" not in listed,
                "GET /v1/keys never returns the raw sk-strata-... secret",
            )
        self.atlasctl_cli(
            ["keys", "list", "--tenant", "default"], max_lines=20, check=False
        )
        self.note("rawKey is shown once at creation (not echoed here); hash stored in MonoFS.")
        self.http(
            "POST",
            "/v1/freeze",
            base="atlas",
            token=token,
            body={"reason": "strata-demo freeze window", "partition": DEMO_PARTITION},
            max_lines=20,
        )
        self.http(
            "POST",
            "/v1/unfreeze",
            base="atlas",
            token=token,
            body={"partition": DEMO_PARTITION},
            max_lines=20,
        )
        self.http(
            "POST",
            "/v1/pools/aws-eu/drain",
            base="atlas",
            token=token,
            body={"reason": "strata-demo maintenance", "ttl": "5m"},
            max_lines=20,
        )
        self.http(
            "POST",
            "/v1/pools/aws-eu/restore",
            base="atlas",
            token=token,
            max_lines=10,
        )
        self.pause()

        self.section(
            "Gateway, Doctor timeline and UI",
            "atlas-gateway fronts provider pools with the virtual keys above; "
            "atlasd emits PlacementPlan decisions to Doctor's /v1/atlas/events timeline; "
            "Doctor's Atlas Capacity page proxies the same atlasd API.",
        )
        gw_status, _, _ = self.http(
            "GET", "/healthz", base="atlas-gateway", max_lines=10, expect_ok=False
        )
        if 200 <= gw_status < 300:
            self.ok("atlas-gateway healthz is reachable")
            if self.ensure_atlas_mock_provider():
                self.note(
                    "demo-llm now points at the in-cluster OpenAI-compatible mock; "
                    "restarting atlas-gateway so it reloads provider pools/rates from MonoFS."
                )
                self.stop_forward("atlas-gateway")
                self.kubectl(
                    ["rollout", "restart", "deploy/atlas-gateway"],
                    check=False,
                    max_lines=5,
                )
                self.kubectl(
                    [
                        "rollout",
                        "status",
                        "deploy/atlas-gateway",
                        "--timeout=90s",
                    ],
                    check=False,
                    timeout=100,
                    max_lines=5,
                )
                self.wait_for(
                    "atlas-gateway reloaded provider pools",
                    lambda: self.http(
                        "GET",
                        "/healthz",
                        base="atlas-gateway",
                        quiet=True,
                        expect_ok=False,
                    )[0]
                    == 200,
                    timeout=30,
                    interval=1,
                )

                def gw_call(
                    method: str,
                    path: str,
                    *,
                    raw_key: str | None = None,
                    model: str = "gpt-4o-mini",
                ) -> tuple[int, str, Any]:
                    return self.http(
                        method,
                        path,
                        base="atlas-gateway",
                        token=raw_key,
                        body={
                            "model": model,
                            "messages": [{"role": "user", "content": "demo"}],
                        },
                        max_lines=20,
                        expect_ok=False,
                    )

                def error_code(payload: Any) -> str:
                    if isinstance(payload, dict):
                        err = payload.get("error")
                        if isinstance(err, dict):
                            return str(err.get("code") or "")
                    return ""

                status, _, data = gw_call("POST", "/v1/chat/completions", raw_key=None)
                check(
                    status == 401 and error_code(data) == "missing_api_key",
                    "gateway rejects a missing virtual key with 401 missing_api_key",
                )
                status, _, data = gw_call(
                    "POST", "/v1/chat/completions", raw_key="sk-strata-invalid"
                )
                check(
                    status == 401 and error_code(data) == "invalid_api_key",
                    "gateway rejects an invalid virtual key with 401 invalid_api_key",
                )
                status, _, data = gw_call(
                    "POST", "/v1/chat/completions", raw_key=key_raw
                )
                content = ""
                if isinstance(data, dict):
                    choices = data.get("choices") or []
                    if choices and isinstance(choices[0], dict):
                        message = choices[0].get("message") or {}
                        if isinstance(message, dict):
                            content = str(message.get("content") or "")
                check(
                    status == 200 and content == "demo-ok",
                    "valid virtual key reaches the API pool and returns a completion (demo-ok)",
                )
                status, _, data = gw_call(
                    "POST", "/v1/chat/completions", raw_key=key_raw, model="gpt-4"
                )
                check(
                    status == 403 and error_code(data) == "model_not_allowed",
                    "virtual key model allow-list returns 403 model_not_allowed",
                )

                def create_probe_key(
                    suffix: str, **overrides: Any
                ) -> tuple[str, str]:
                    probe_id = f"strata-demo-key-{suffix}"
                    raw = "sk-strata-" + secrets.token_hex(24)
                    self.atlas_create_key(
                        probe_id,
                        raw,
                        token,
                        allowed_pool_sets=["demo-prod"],
                        allowed_models=["gpt-4o-mini"],
                        **overrides,
                    )
                    return probe_id, raw

                blocked_id, blocked_raw = create_probe_key(
                    "blocked", allowedPoolSets=["not-demo-prod"]
                )
                status, _, data = gw_call(
                    "POST", "/v1/chat/completions", raw_key=blocked_raw
                )
                check(
                    status == 503 and error_code(data) == "no_capacity_pool",
                    "virtual key allowedPoolSets ACL rejects an unallowed pool set with 503 no_capacity_pool",
                )
                self.atlas_delete_key(blocked_id, token)

                rpm_id, rpm_raw = create_probe_key("rpm", rpmLimit=1)
                status, _, _ = gw_call("POST", "/v1/chat/completions", raw_key=rpm_raw)
                first_ok = status == 200
                status, _, data = gw_call(
                    "POST", "/v1/chat/completions", raw_key=rpm_raw
                )
                check(
                    first_ok
                    and status == 429
                    and error_code(data) == "rate_limit_exceeded",
                    "virtual key RPM limit allows the first request and returns 429 rate_limit_exceeded on the second",
                )
                self.atlas_delete_key(rpm_id, token)

                tpm_id, tpm_raw = create_probe_key("tpm", tpmLimit=1)
                status, _, data = gw_call(
                    "POST", "/v1/chat/completions", raw_key=tpm_raw
                )
                check(
                    status == 429 and error_code(data) == "rate_limit_exceeded",
                    "virtual key TPM limit returns 429 rate_limit_exceeded",
                )
                self.atlas_delete_key(tpm_id, token)

                budget_id, budget_raw = create_probe_key(
                    "budget", dailyBudgetUsd=0.0000001
                )
                status, _, data = gw_call(
                    "POST", "/v1/chat/completions", raw_key=budget_raw
                )
                check(
                    status == 429 and error_code(data) == "budget_exceeded",
                    "virtual key daily USD budget returns 429 budget_exceeded",
                )
                self.atlas_delete_key(budget_id, token)

                revoke_id, revoke_raw = create_probe_key("revoke")
                status, _, _ = gw_call(
                    "POST", "/v1/chat/completions", raw_key=revoke_raw
                )
                revoke_ok = status == 200
                self.atlas_delete_key(revoke_id, token)
                status, _, data = gw_call(
                    "POST", "/v1/chat/completions", raw_key=revoke_raw
                )
                check(
                    revoke_ok
                    and status == 401
                    and error_code(data) == "invalid_api_key",
                    "revoking a virtual key immediately returns 401 invalid_api_key",
                )
                self.note(
                    "Concurrency and SSE/provider failover paths are covered by "
                    "atlas/internal/gateway tests; the tour exercises auth, ACL, model, "
                    "RPM, TPM, budget and revoke live against atlas-gateway."
                )
            else:
                self.warn("Atlas gateway smoke checks skipped: mock provider not ready")
        else:
            self.warn("atlas-gateway is not deployed (enable atlas.gatewayEnabled=true)")
        timeline_path = f"/v1/atlas/events?workloadKey=default/{DEMO_PARTITION}/web&limit=5"
        timeline_token = self.secret("DOCTOR_BREAK_GLASS_TOKEN")
        self.wait_for(
            "Atlas decision timeline event",
            lambda: (
                self.http(
                    "GET",
                    timeline_path,
                    base="doctor",
                    token=timeline_token,
                    quiet=True,
                    expect_ok=False,
                )[2]
                or {}
            ).get("count", 0)
            > 0,
            timeout=20,
            interval=2,
        )
        self.http(
            "GET",
            timeline_path,
            base="doctor",
            token=timeline_token,
            max_lines=30,
            expect_ok=False,
        )
        self.note(
            "UI: Doctor -> Atlas Capacity (http://doctor.strata.local/atlas) shows pools, "
            "pool sets, workload plans, historical decision traces, simulation, virtual "
            "key create/revoke, freeze/drain controls and the decision timeline."
        )

    def step_roadmap(self) -> None:
        self.banner("20 · Design-only SRE capabilities")
        self.section(
            "Honest boundary",
            "These are accepted design plans or external integrations, not "
            "runnable features in this release. They are listed so the tour is "
            "complete rather than flattering.",
        )
        items = [
            (
                "Feature flags and error-budget release gating",
                "docs/design/sre-gaps/P1-11-feature-flags-release-gating.md",
                "Service-owned flag objects; fast-burn pauses, exhausted aborts.",
            ),
            (
                "Browser synthetic journeys",
                "docs/design/sre-gaps/P2-25-browser-synthetics.md",
                "Playwright bundled; declarative + script; web-vitals SLO.",
            ),
            (
                "Prometheus remote-write and Grafana import",
                "docs/design/sre-gaps/P1-14-prom-ingest-grafana-import.md",
                "Remote-write first; Doctor YAML remains authoritative.",
            ),
            (
                "Anomaly detection and forecasting",
                "docs/design/sre-gaps/P2-24-anomaly-detection.md",
                "Cost anomaly ships today; metric anomaly is design-only.",
            ),
            (
                "Supply-chain artifact generation (scanner/signer pipeline)",
                "docs/design/sre-gaps/P0-05-supply-chain-security.md",
                "Guardian policy, waivers, attestations and verification ship (see supplychain step); "
                "automated Trivy/Syft/cosign generation is design-only.",
            ),
            (
                "HA control plane / multi-region / mobile",
                "docs/design/sre-gaps/P1-16-ha-control-plane.md",
                "P2-30 multi-region and P2-31 mobile build on it.",
            ),
        ]
        for title, doc, note in items:
            self.note(f"{title}")
            self.note(f"  design: {doc}")
            self.note(f"  contract: {note}")
        self.pause()

    def step_cleanup(self) -> None:
        self.banner("21 · Cleanup")
        self.section("Remove the demo partition", "Partition deletion destroys the assets it owns.")
        if self.args.keep:
            self.warn("--keep was set; leaving the demo partition in place.")
        else:
            self.delete_demo_partition()
            self.ok("demo partition removed")
        self.section("Remove the demo SLO and rule groups", "Use the same APIs the tour used.")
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
        alert_group = getattr(self, "demo_alert_group", "")
        try:
            if alert_group:
                self.http(
                    "DELETE",
                    f"/v1/alerts/rules/default/{DEMO_PARTITION}/{alert_group}",
                    base="sentinel",
                    max_lines=10,
                    expect_ok=False,
                )
        except Exception as exc:
            self.warn(f"alert rule cleanup skipped: {exc}")
        try:
            self.doctor_slo_cli(
                ["delete", "stratademoavailability", "--partition", DEMO_PARTITION],
                max_lines=10,
                check=False,
            )
        except Exception as exc:
            self.warn(f"SLO cleanup skipped: {exc}")
        if self.atlas_demo_created:
            self.section(
                "Remove Atlas demo resources",
                "Deletes only pools/poolsets/rates/workloads/keys created by the tour "
                "through the Atlas API; MonoFS /atlas/v1 history remains auditable.",
            )
            token = self.secret("ATLAS_TOKEN")
            for path in reversed(self.atlas_demo_created):
                self.http(
                    "DELETE",
                    path,
                    base="atlas",
                    token=token,
                    max_lines=5,
                    expect_ok=False,
                )
            self.atlas_demo_created.clear()
        self.section(
            "Remove Atlas mock provider",
            "Deletes the temporary in-cluster OpenAI-compatible mock used by the tour.",
        )
        self.kubectl(
            [
                "delete",
                "deploy,svc,configmap",
                "-l",
                "strata.demo=atlas",
                "--ignore-not-found",
            ],
            check=False,
            max_lines=10,
        )
        self.section("Final inventory", "The platform is back to its pre-tour shape.")
        self.guardian(["partition", "list"], max_lines=30)
        self.guardian(["probe", "list"], max_lines=20)

    # ── driver ───────────────────────────────────────────────────────────
    STEPS = [
        ("overview", "Big picture: cluster, partitions, MonoFS, UIs", "step_overview"),
        ("state", "Guardian desired state: partition → intent → MonoFS", "step_desired_state"),
        ("control", "Guardian control loop: deploy, fail, heal demo app, LB", "step_control_loop"),
        ("monofs", "MonoFS: distributed nodes, repo upload/edit/re-ingest, search", "step_monofs"),
        ("doctor", "Doctor: OTLP, traces, privacy, probes, rules, SLOs", "step_doctor"),
        ("appobs", "Doctor app depth: RUM, profiling, error tracking (P0-07)", "step_appobs"),
        ("oncall", "Doctor on-call: schedules, overrides, escalation (P0-01)", "step_oncall"),
        ("status", "Doctor status page: observations, updates (P0-02)", "step_status"),
        ("alerts", "Sentinel log/trace alerting + previews (P0-03)", "step_alerts"),
        ("acl", "Doctor metrics access control preview (P0-04)", "step_acl"),
        ("supplychain", "Guardian supply-chain policy, attestation, verify (P0-05)", "step_supplychain"),
        ("runbook", "Runbooks: validate, dry-run, approvals, worker (P0-06)", "step_runbook"),
        ("chaos", "Chaos: plan, guards, execute fault, verify recovery (P0-08)", "step_chaos"),
        ("finops", "FinOps + capacity: rightsize, forecast, anomaly (P0-09)", "step_finops"),
        ("atlas", "Atlas: pools, placement plans, simulation, keys, freeze/drain (P0-32)", "step_atlas"),
        ("fcb", "FCB/fcm-bridge routing + device ack/nack callback", "step_fcb"),
        ("kestrel", "Kestrel: projects, issues, reviews, checks, inbox, links", "step_kestrel"),
        ("agent", "Agent + Nightwatch", "step_agent"),
        ("backup", "Backup + restore drill + game-day pipeline (P0-10)", "step_backup"),
        ("more", "More surfaces: inventory, LB, audit, security", "step_more"),
        ("roadmap", "Design-only SRE capabilities and their boundaries", "step_roadmap"),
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
            "repo, a demo SLO/rule group, one backup Job, on-call schedules, a status "
            "page, a cost batch, and sample profile/RUM records. The cleanup step "
            "removes the partition, SLO, rule group, Job, and on-call objects; the "
            "status page and cost batch are additive and have no delete endpoint."
        )

    def run_selected(self, names: list[str], *, final_pause: bool = True) -> None:
        mapping = {key: (title, fn) for key, title, fn in self.STEPS}
        for name in names:
            title, fn = mapping[name]
            self.current_step = name
            self.ui_checks = []
            self.step_states[name] = "running"
            try:
                getattr(self, fn)()
                self.step_states[name] = "done"
            except KeyboardInterrupt:
                self.step_states[name] = "stopped"
                raise
            except Exception as exc:
                self.step_states[name] = "error"
                self.error(f"{title} failed: {exc}")
                if self.args.verbose or os.environ.get("STRATA_DEMO_TRACE"):
                    traceback.print_exc()
                if self.args.stop_on_error:
                    raise
            finally:
                self.show_ui_for(name)
                self.current_step = None
        if final_pause:
            self.pause("tour complete — press Enter to exit")

    def ensure_preflight(self) -> None:
        if getattr(self, "_preflight_done", False):
            return
        self.preflight()
        self._preflight_done = True

    def cleanup(self) -> None:
        for key in list(self.procs):
            self.stop_forward(key)
        if self.demo_created and not self.keep and self.args.auto_cleanup:
            try:
                self.delete_demo_partition()
            except Exception:
                pass
        shutil.rmtree(self.tmp, ignore_errors=True)


class LogTee(io.TextIOBase):
    """Mirror stdout into the demo log buffer for the web dashboard."""

    def __init__(self, stream: io.TextIOBase, demo: StrataDemo) -> None:
        self.stream = stream
        self.demo = demo

    def writable(self) -> bool:
        return True

    def write(self, text: str) -> int:
        if self.stream is not None:
            try:
                self.stream.write(text)
            except Exception:
                pass
        if text:
            with self.demo._log_lock:
                self.demo.log_lines.append(text)
                if len(self.demo.log_lines) > 4000:
                    del self.demo.log_lines[: len(self.demo.log_lines) - 4000]
        return len(text)

    def flush(self) -> None:
        if self.stream is not None:
            try:
                self.stream.flush()
            except Exception:
                pass


class DemoWebServer:
    """Small stdlib-only web UI for the interactive demo."""

    def __init__(self, demo: StrataDemo, host: str, port: int) -> None:
        self.demo = demo
        self.host = host
        self.port = port
        self.lock = threading.Lock()
        self.running = False
        self.current: list[str] = []
        self.last_error = ""
        server = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                sys.stderr.write("demo-web: " + (fmt % args) + "\n")

            def _json(self, code: int, payload: Any) -> None:
                data = json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _html(self, code: int, body: str) -> None:
                data = body.encode()
                self.send_response(code)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                if self.path in ("/", "/index.html"):
                    self._html(200, DEMO_WEB_HTML)
                    return
                if self.path == "/api/steps":
                    self._json(
                        200,
                        {
                            "steps": [
                                {
                                    "key": key,
                                    "title": title,
                                    "status": server.demo.step_states.get(key, "pending"),
                                    "ui": server.demo.ui_checks_for(key),
                                }
                                for key, title, _ in StrataDemo.STEPS
                            ]
                        },
                    )
                    return
                if self.path == "/api/status":
                    with server.lock:
                        running = server.running
                        current = list(server.current)
                        error = server.last_error
                    with server.demo._log_lock:
                        log_text = "".join(server.demo.log_lines)
                    self._json(
                        200,
                        {
                            "running": running,
                            "current": current,
                            "error": error,
                            "stepStatus": server.demo.step_states,
                            "currentStep": server.demo.current_step,
                            "ui": server.demo.ui_checks,
                            "log": log_text[-80000:],
                        },
                    )
                    return
                self._json(404, {"error": "not found"})

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0") or 0)
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    body = json.loads(raw.decode() or "{}")
                except Exception:
                    self._json(400, {"error": "invalid JSON"})
                    return
                if self.path == "/api/run":
                    if body.get("all"):
                        names = [key for key, _, _ in StrataDemo.STEPS]
                    else:
                        names = [str(x) for x in body.get("steps", [])]
                    valid = {key for key, _, _ in StrataDemo.STEPS}
                    names = [n for n in names if n in valid]
                    if not names:
                        self._json(400, {"error": "no valid steps selected"})
                        return
                    ok, msg = server.start(names)
                    self._json(200 if ok else 409, {"ok": ok, "message": msg, "steps": names})
                    return
                if self.path == "/api/cleanup":
                    ok, msg = server.start(["cleanup"])
                    self._json(200 if ok else 409, {"ok": ok, "message": msg})
                    return
                self._json(404, {"error": "not found"})

        self.httpd = http.server.ThreadingHTTPServer((host, port), Handler)
        self.httpd.daemon_threads = True

    def start(self, names: list[str]) -> tuple[bool, str]:
        with self.lock:
            if self.running:
                return False, "a demo step is already running"
            self.running = True
            self.current = names
            self.last_error = ""
        self.demo.auto = True

        def worker() -> None:
            try:
                with contextlib.redirect_stdout(LogTee(sys.stdout, self.demo)):
                    self.demo.ensure_preflight()
                    self.demo.run_selected(names)
            except Exception as exc:
                self.last_error = str(exc)
                with contextlib.redirect_stdout(LogTee(sys.stdout, self.demo)):
                    self.demo.error(f"web demo runner failed: {exc}")
            finally:
                with self.lock:
                    self.running = False
                    self.current = []

        threading.Thread(target=worker, name="strata-demo-runner", daemon=True).start()
        return True, "started"

    def serve_forever(self) -> None:
        self.httpd.serve_forever()


DEMO_WEB_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Strata Guided Demo</title>
<style>
  :root { color-scheme: dark; }
  * { box-sizing: border-box; }
  body { margin: 0; font: 14px/1.5 ui-sans-serif, system-ui, sans-serif; background: #0b1020; color: #dbe4ff; }
  header { padding: 18px 24px; border-bottom: 1px solid #263252; background: #101833; position: sticky; top: 0; z-index: 2; }
  h1 { margin: 0 0 4px; font-size: 20px; }
  header p { margin: 0; color: #91a0c9; }
  .wrap { display: grid; grid-template-columns: minmax(360px, 1fr) minmax(420px, 1.25fr); gap: 16px; padding: 16px 24px 32px; }
  .toolbar { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 12px; }
  button { background: #1b2a55; color: #dbe4ff; border: 1px solid #3c5595; border-radius: 8px; padding: 7px 12px; cursor: pointer; font-weight: 600; }
  button:hover:not(:disabled) { background: #243a73; }
  button:disabled { opacity: .45; cursor: not-allowed; }
  button.run { background: #173f35; border-color: #2b8a6d; }
  button.all { background: #4a2a67; border-color: #8b5ac2; }
  button.cleanup { background: #4a2525; border-color: #a34d4d; }
  .step { background: #121c3a; border: 1px solid #263252; border-radius: 10px; padding: 12px; margin-bottom: 10px; }
  .step h3 { margin: 0 0 4px; font-size: 15px; }
  .step .key { color: #8ea1d6; font-family: ui-monospace, monospace; font-size: 12px; }
  .badge { display: inline-block; border-radius: 999px; padding: 1px 8px; font-size: 11px; font-weight: 700; text-transform: uppercase; margin-left: 6px; }
  .pending { background: #293350; color: #a9b7dc; }
  .running { background: #3a3170; color: #d8c8ff; }
  .done { background: #174a38; color: #9df2ce; }
  .error { background: #5b2020; color: #ffb3b3; }
  .stopped { background: #5b4a20; color: #ffe0a3; }
  .ui { margin-top: 8px; border-top: 1px dashed #2d3c68; padding-top: 8px; }
  .ui a { color: #80c7ff; word-break: break-all; }
  .ui ul { margin: 4px 0 6px 18px; padding: 0; color: #aab8df; }
  .ui h4 { margin: 6px 0 2px; font-size: 12px; color: #d4c1ff; }
  .panel { background: #0f1630; border: 1px solid #263252; border-radius: 10px; padding: 12px; position: sticky; top: 92px; height: calc(100vh - 112px); display: flex; flex-direction: column; }
  .panel h2 { margin: 0 0 8px; font-size: 15px; }
  .ui-live { max-height: 30vh; overflow: auto; border: 1px solid #263252; border-radius: 8px; padding: 8px; margin-bottom: 8px; background: #0b1228; }
  .ui-live:empty { display: none; }
  pre { flex: 1; overflow: auto; margin: 0; padding: 10px; background: #080d1d; border: 1px solid #263252; border-radius: 8px; color: #cfe0ff; font: 12px/1.45 ui-monospace, SFMono-Regular, Menlo, monospace; white-space: pre-wrap; }
  .err { color: #ff9b9b; margin-bottom: 6px; white-space: pre-wrap; }
  a { color: #80c7ff; }
  .hint { color: #93a3cc; fontSize: 12px; }
</style>
</head>
<body>
<header>
  <h1>Strata Guided Demo</h1>
  <p>Interactive tour of Doctor, Guardian, MonoFS, Atlas, Kestrel, FCB and P0 SRE features. Each step lists what to check in the real UIs.</p>
</header>
<div class="wrap">
  <div>
    <div class="toolbar">
      <button class="all" onclick="runAll()">Run all steps</button>
      <button class="cleanup" onclick="cleanup()">Cleanup demo resources</button>
      <button onclick="refresh(true)">Refresh</button>
      <span class="hint" id="runstate"></span>
    </div>
    <div id="steps"></div>
  </div>
  <div class="panel">
    <h2>Live output</h2>
    <div class="ui-live" id="liveUi"></div>
    <div class="err" id="err"></div>
    <pre id="log"></pre>
  </div>
</div>
<script>
let stepsData = [];
let busy = false;
let localStatus = {};
function el(tag, attrs, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === 'class') node.className = v;
    else if (k === 'onclick') node.onclick = v;
    else if (k === 'href') node.href = v;
    else if (k === 'target') node.target = v;
    else if (k === 'rel') node.rel = v;
    else node.setAttribute(k, v);
  }
  for (const c of children) {
    if (c === null || c === undefined) continue;
    node.appendChild(typeof c === 'string' ? document.createTextNode(c) : c);
  }
  return node;
}
function renderUi(container, items) {
  container.innerHTML = '';
  for (const item of items || []) {
    container.appendChild(el('h4', {}, item.title || ''));
    container.appendChild(el('div', {}, el('a', { href: item.url, target: '_blank', rel: 'noreferrer' }, item.url)));
    const ul = el('ul');
    for (const c of item.checks || []) ul.appendChild(el('li', {}, c));
    container.appendChild(ul);
  }
}
function renderSteps() {
  const root = document.getElementById('steps');
  root.innerHTML = '';
  for (const step of stepsData) {
    const status = localStatus[step.key] || step.status || 'pending';
    const card = el('div', { class: 'step' });
    const h = el('h3', {}, step.title, el('span', { class: 'badge ' + status }, status));
    card.appendChild(h);
    card.appendChild(el('div', { class: 'key' }, step.key));
    card.appendChild(el('div', { style: 'margin-top:8px' },
      el('button', { class: 'run', onclick: () => runSteps([step.key]) }, 'Run step')));
    if ((step.ui || []).length) {
      const ui = el('div', { class: 'ui' });
      renderUi(ui, step.ui);
      card.appendChild(ui);
    }
    root.appendChild(card);
  }
}
async function refresh(force) {
  try {
    const sr = await fetch('/api/steps');
    if (sr.ok) {
      const data = await sr.json();
      const newData = data.steps || [];
      if (force || JSON.stringify(newData.map(s => s.key + ':' + s.status)) !== JSON.stringify(stepsData.map(s => s.key + ':' + s.status))) {
        stepsData = newData;
        renderSteps();
      } else {
        stepsData = newData;
      }
    }
    const st = await fetch('/api/status');
    const s = await st.json();
    localStatus = s.stepStatus || {};
    busy = !!s.running;
    document.querySelectorAll('button').forEach(b => { if (b.dataset.keep !== '1') b.disabled = busy; });
    document.getElementById('runstate').textContent = busy ? ('running: ' + (s.current || []).join(', ')) : 'idle';
    document.getElementById('err').textContent = s.error || '';
    document.getElementById('log').textContent = s.log || '';
    const log = document.getElementById('log');
    log.scrollTop = log.scrollHeight;
    renderUi(document.getElementById('liveUi'), s.ui || []);
    renderSteps();
  } catch (err) {
    document.getElementById('err').textContent = String(err);
  }
}
async function post(path, body) {
  const res = await fetch(path, { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {}) });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) alert(data.message || data.error || ('HTTP ' + res.status));
  await refresh(true);
}
function runSteps(names) { post('/api/run', {steps: names}); }
function runAll() { post('/api/run', {all: true}); }
function cleanup() { post('/api/cleanup', {}); }
refresh(true);
setInterval(() => refresh(false), 1200);
</script>
</body>
</html>
"""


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
    parser.add_argument(
        "--web",
        action="store_true",
        help="start the interactive browser dashboard (default when no step is selected)",
    )
    parser.add_argument(
        "--cli",
        action="store_true",
        help="use the terminal menu instead of the web dashboard",
    )
    parser.add_argument("--host", default="127.0.0.1", help="web dashboard bind address")
    parser.add_argument("--port", type=int, default=19099, help="web dashboard port")
    parser.add_argument("--no-open", action="store_true", help="do not open a browser automatically")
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
        print("\nUse --step <key> (repeatable) or --all; run with no step for the web menu.")
        return 0

    if not args.all and not args.step and not args.cli and not args.web:
        args.web = True

    demo = StrataDemo(args)
    try:
        if args.web and not args.all and not args.step:
            server = DemoWebServer(demo, args.host, args.port)
            url = f"http://{args.host}:{args.port}/"
            print(f"Strata demo dashboard: {url}")
            print("Select steps in the browser. Press Ctrl+C to stop.")
            if not args.no_open:
                try:
                    webbrowser.open(url)
                except Exception:
                    pass
            server.serve_forever()
            return 0
        demo.ensure_preflight()
        if args.all:
            selected = [key for key, _, _ in StrataDemo.STEPS]
            demo.run_selected(selected)
            return 0
        if args.step:
            demo.run_selected(args.step)
            return 0
        # Terminal menu: keep the session alive after every step and return
        # to the menu until the user explicitly quits.
        valid_keys = {key for key, _, _ in StrataDemo.STEPS}
        while True:
            print(f"\n{Color.BOLD}Select a feature:{Color.RESET}")
            for i, (key, title, _) in enumerate(StrataDemo.STEPS, 1):
                print(f"  {i}. {title}")
            print("  a. run every step")
            print("  q. quit")
            try:
                choice = input(f"\nChoice [1-{len(StrataDemo.STEPS)}/a/q]: ").strip().lower()
            except EOFError:
                break
            if choice in ("q", "quit", ""):
                break
            if choice in ("a", "all"):
                selected = [key for key, _, _ in StrataDemo.STEPS]
            elif choice in valid_keys:
                selected = [choice]
            else:
                try:
                    index = int(choice) - 1
                    if index < 0 or index >= len(StrataDemo.STEPS):
                        raise IndexError
                    selected = [StrataDemo.STEPS[index][0]]
                except Exception:
                    print("invalid choice")
                    continue
            try:
                demo.run_selected(selected, final_pause=False)
            except KeyboardInterrupt:
                print("\nstep interrupted; returning to menu")
            print(f"\n{Color.DIM}Returned to the menu. Press q to quit and clean up port-forwards.{Color.RESET}")
        return 0
    except KeyboardInterrupt:
        if args.web:
            print("\nstopped web dashboard")
        else:
            print("\ninterrupted")
        return 130
    except Exception as exc:
        demo.error(str(exc))
        return 1
    finally:
        demo.cleanup()


if __name__ == "__main__":
    sys.exit(main())
