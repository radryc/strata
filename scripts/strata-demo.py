#!/usr/bin/env python3
"""strata-demo — Strata Gateway & guided interactive tour of a running Strata stack.

The Gateway unifies Strata's six planes into one launchpad (service URLs, live
cluster & /etc/hosts diagnostics, on-demand local tunnels, masked credentials)
plus a guided interactive tour that walks one feature at a time:

    RUN this  ->  CHECK this  ->  PUSH this  ->  SEE this

It covers Guardian, Doctor, MonoFS, LB-Edge, Atlas, Agent/Nightwatch, Kestrel,
FCB (fcm-bridge), OTel Collector/Valkey/Grafana/Prometheus, Post-Quantum
cryptography (ML-KEM/ML-DSA), and all P0 SRE workflows.

Examples:
    ./scripts/strata-demo.py                 # browser Gateway dashboard (default)
    ./scripts/strata-demo.py --gateway       # print all plane URLs, pods & /etc/hosts
    ./scripts/strata-demo.py --check         # readiness check (cluster + /etc/hosts)
    ./scripts/strata-demo.py --cli           # interactive terminal menu
    ./scripts/strata-demo.py --preset quick  # run a curated journey
    ./scripts/strata-demo.py --all --yes     # full automatic CLI tour
    ./scripts/strata-demo.py --step pqc      # one feature (repeatable)
    ./scripts/strata-demo.py --list          # list steps & presets
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import hmac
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
import urllib.parse
import urllib.request
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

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
    "lb-http": 28081,
    "lb-demo": DEMO_EXTERNAL_PORT,
    "agent": 18091,
    "nightwatch": 18092,
    "kestrel": 18083,
    "authentik": 19000,
    "doctor-oncall": 18095,
    "doctor-status": 18096,
    "agent-ui": 19097,
    "atlas": 18088,
    "atlas-gateway": 18089,
    "demo-service": 18099,
    "fcb": 18098,
    "otel-health": 13133,
    "otel-http": 14319,
    "grafana": 13000,
    "prometheus": 19091,
}

STRATA_INGRESS_HOSTS = [
    "guardian.strata.local",
    "monofs.strata.local",
    "doctor.strata.local",
    "agent.strata.local",
    "lb.strata.local",
    "fcb.strata.local",
    "grafana.strata.local",
    "prometheus.strata.local",
    "authentik.strata.local",
    "kestrel.strata.local",
    "atlas.strata.local",
    "atlas-gateway.strata.local",
    "3000.lb.strata.local",
    "8080.lb.strata.local",
    "8082.lb.strata.local",
    "8083.lb.strata.local",
    "8090.lb.strata.local",
    "9090.lb.strata.local",
    "18080.lb.strata.local",
    "28088.lb.strata.local",
]


class StepCancelled(Exception):
    """Raised when the user cancels a running step or tour."""


@dataclass(frozen=True)
class StepSpec:
    key: str
    title: str
    summary: str
    plane: str
    method: str
    mutates: bool
    est_seconds: int
    tags: tuple[str, ...] = ()
    requires: tuple[str, ...] = ()


PLANES = [
    "Platform",
    "Deploy & Traffic",
    "Source & Storage",
    "Observability",
    "Incident & SRE",
    "Capacity & FinOps",
    "Security & DR",
    "Workspace & AI",
    "Housekeeping",
]

STEP_SPECS: list[StepSpec] = [
    StepSpec(
        key="overview",
        title="Platform overview: cluster, partitions, MonoFS, UIs",
        summary="Inspect cluster context, Helm release, pods, Guardian partitions, MonoFS nodes, and all six-plane URLs.",
        plane="Platform",
        method="step_overview",
        mutates=False,
        est_seconds=15,
        tags=("Cluster", "6 Planes", "Read-only"),
    ),
    StepSpec(
        key="state",
        title="Guardian desired state: partition -> intent -> MonoFS",
        summary="Read compiled partition manifests, intent outputs, dry-run plans, and the /partitions MonoFS tree.",
        plane="Deploy & Traffic",
        method="step_desired_state",
        mutates=False,
        est_seconds=10,
        tags=("Guardian", "HCL", "Read-only"),
    ),
    StepSpec(
        key="control",
        title="Guardian control loop: deploy, fail, heal demo app & LB",
        summary="Push an ephemeral partition, verify LB-Edge registration, test drain/restore, drift healing, and outage recovery.",
        plane="Deploy & Traffic",
        method="step_control_loop",
        mutates=True,
        est_seconds=120,
        tags=("Guardian", "LB-Edge", "Probes"),
    ),
    StepSpec(
        key="monofs",
        title="MonoFS: distributed nodes, upload/edit/re-ingest, search",
        summary="Inspect 3-node Raft/KVS health, fetchers, S3 backing, code search, and upload/edit/re-ingest a live repo.",
        plane="Source & Storage",
        method="step_monofs",
        mutates=True,
        est_seconds=45,
        tags=("MonoFS", "KVS", "Search"),
    ),
    StepSpec(
        key="doctor",
        title="Doctor: OTLP, traces, privacy redaction, rules & SLOs",
        summary="Ingest OTLP logs/traces with PII tokenization, query services, create recording rules, and manage SLOs.",
        plane="Observability",
        method="step_doctor",
        mutates=True,
        est_seconds=35,
        tags=("OTLP", "Privacy", "SLOs"),
    ),
    StepSpec(
        key="otel",
        title="OTel Collector, Valkey prefetch & legacy observability",
        summary="Verify the central OTel collector pipeline, Valkey L2 prefetch cache, k8s-top, Prometheus, and Grafana.",
        plane="Observability",
        method="step_otel",
        mutates=False,
        est_seconds=20,
        tags=("OTel", "Valkey", "Prometheus", "Grafana"),
    ),
    StepSpec(
        key="appobs",
        title="Doctor app depth: RUM, profiling, error tracking",
        summary="Exercise browser RUM ingestion, pprof profile ingest/query, and fingerprinted error issue workflows.",
        plane="Observability",
        method="step_appobs",
        mutates=True,
        est_seconds=20,
        tags=("P0-07", "RUM", "Profiling"),
        requires=("doctor.rum.enabled=true",),
    ),
    StepSpec(
        key="alerts",
        title="Sentinel log & trace alerting with live previews",
        summary="Create log-count and TraceQL alert rules, run non-mutating previews, and test group evaluation.",
        plane="Incident & SRE",
        method="step_alerts",
        mutates=True,
        est_seconds=20,
        tags=("P0-03", "Sentinel", "TraceQL"),
    ),
    StepSpec(
        key="acl",
        title="Metrics access control preview & enforcement check",
        summary="Inspect Doctor's metrics ACL decision preview, observe/enforce status, and rejected metric series.",
        plane="Security & DR",
        method="step_acl",
        mutates=False,
        est_seconds=10,
        tags=("P0-04", "RBAC", "Read-only"),
    ),
    StepSpec(
        key="oncall",
        title="Doctor on-call: schedules, overrides & escalation",
        summary="Create a weekly rotation schedule, apply a temporary handoff override, resolve active responder, and clean up.",
        plane="Incident & SRE",
        method="step_oncall",
        mutates=True,
        est_seconds=15,
        tags=("P0-01", "On-Call"),
    ),
    StepSpec(
        key="status",
        title="Doctor status page: components, observations, updates",
        summary="Create/reuse the strata-demo status page, submit probe observations, and publish an incident update.",
        plane="Incident & SRE",
        method="step_status",
        mutates=True,
        est_seconds=15,
        tags=("P0-02", "Status Page"),
    ),
    StepSpec(
        key="fcb",
        title="FCB (fcm-bridge) routing & signed device ack/nack",
        summary="Verify fcm-bridge health, configure FCB + Kestrel severity routing, page an alert, and send HMAC-signed ack/nack.",
        plane="Incident & SRE",
        method="step_fcb",
        mutates=True,
        est_seconds=20,
        tags=("FCB", "Mobile Paging", "HMAC"),
    ),
    StepSpec(
        key="runbook",
        title="Runbooks: validation, dry-run & approval gates",
        summary="Validate a guarded YAML runbook, dry-run wait -> approval -> notify steps, and inspect worker status.",
        plane="Incident & SRE",
        method="step_runbook",
        mutates=False,
        est_seconds=15,
        tags=("P0-06", "Automation"),
    ),
    StepSpec(
        key="chaos",
        title="Chaos engineering: plan, guards, fault & recovery",
        summary="Validate and plan a pod-kill experiment, execute via Chaos Mesh or kubectl fallback, and verify probe recovery.",
        plane="Incident & SRE",
        method="step_chaos",
        mutates=True,
        est_seconds=60,
        tags=("P0-08", "Chaos Mesh"),
    ),
    StepSpec(
        key="finops",
        title="FinOps & capacity: rightsize, EWMA forecast, anomaly",
        summary="Run rightsizing, EWMA cost forecasting, z-score anomaly detection via doctor-cost, and publish to Doctor.",
        plane="Capacity & FinOps",
        method="step_finops",
        mutates=True,
        est_seconds=20,
        tags=("P0-09", "FinOps", "FOCUS"),
    ),
    StepSpec(
        key="atlas",
        title="Atlas multi-cloud capacity: pools, plans, simulation & keys",
        summary="Seed aws-eu/gcp-eu/demo-llm pools, verify PlacementPlans, simulate spillover, and test virtual key ACLs/budgets live.",
        plane="Capacity & FinOps",
        method="step_atlas",
        mutates=True,
        est_seconds=75,
        tags=("P0-32", "Multi-Cloud", "LLM Gateway"),
        requires=("atlas.enabled=true",),
    ),
    StepSpec(
        key="pqc",
        title="Post-quantum security: ML-KEM, ML-DSA & PQ backup seal",
        summary="Audit cluster STRATA_TLS_PQC & strata-pq secrets, verify ML-KEM-768 DEK wrapping, ML-DSA-65 signing, and pq-seal.",
        plane="Security & DR",
        method="step_pqc",
        mutates=False,
        est_seconds=20,
        tags=("FIPS 203/204", "ML-KEM", "ML-DSA", "Read-only"),
    ),
    StepSpec(
        key="supplychain",
        title="Supply-chain security: policy, attestation & verify",
        summary="Inspect supply-chain policy/waivers, publish a signed SBOM attestation, and test pass/fail verification.",
        plane="Security & DR",
        method="step_supplychain",
        mutates=True,
        est_seconds=15,
        tags=("P0-05", "SBOM", "Attestation"),
    ),
    StepSpec(
        key="backup",
        title="Backup, restore drill & game-day pipeline",
        summary="Check recovery catalog (RPO/RTO) and run one-off backup, signed drill verification, and game-day restore Jobs.",
        plane="Security & DR",
        method="step_backup",
        mutates=True,
        est_seconds=60,
        tags=("P0-10", "DR", "RPO/RTO"),
        requires=("backup.enabled=true",),
    ),
    StepSpec(
        key="kestrel",
        title="Kestrel: projects, issues, reviews, checks & inbox",
        summary="Create a demo issue with comments/trace links, submit a deploy review with CI check, approve it, and read inbox.",
        plane="Workspace & AI",
        method="step_kestrel",
        mutates=True,
        est_seconds=20,
        tags=("Kestrel", "OIDC", "Reviews"),
    ),
    StepSpec(
        key="agent",
        title="Assistants: Agent personas, tools & Nightwatch SRE",
        summary="Inspect Agent personas, models, registered tool catalog, frontend UI, Nightwatch overview, and optional chat.",
        plane="Workspace & AI",
        method="step_agent",
        mutates=False,
        est_seconds=15,
        tags=("Agent", "Nightwatch", "Read-only"),
    ),
    StepSpec(
        key="more",
        title="More surfaces: inventory, LB drains & audit trail",
        summary="Inspect Guardian asset catalog, rollouts, unified LB inventory, KVS drains, OIDC config, and audit status.",
        plane="Platform",
        method="step_more",
        mutates=False,
        est_seconds=15,
        tags=("Inventory", "Audit", "Read-only"),
    ),
    StepSpec(
        key="roadmap",
        title="Design-only SRE capabilities & honest boundaries",
        summary="Review documented future design contracts (feature flags, browser synthetics, Prom remote-write, HA).",
        plane="Platform",
        method="step_roadmap",
        mutates=False,
        est_seconds=5,
        tags=("Roadmap", "Boundaries", "Read-only"),
    ),
    StepSpec(
        key="cleanup",
        title="Cleanup ephemeral demo resources",
        summary="Delete the strata-demo partition, rules, alert groups, SLOs, Atlas demo objects, and mock LLM provider.",
        plane="Housekeeping",
        method="step_cleanup",
        mutates=True,
        est_seconds=25,
        tags=("Cleanup",),
    ),
]

STEP_SPEC_BY_KEY: dict[str, StepSpec] = {s.key: s for s in STEP_SPECS}

PRESETS: dict[str, dict[str, Any]] = {
    "quick": {
        "id": "quick",
        "name": "Quick Tour",
        "description": "Core loop across cluster, deploy/heal, MonoFS, Doctor, and Atlas.",
        "est": "~4 min",
        "steps": ["overview", "control", "monofs", "doctor", "atlas"],
    },
    "sre": {
        "id": "sre",
        "name": "SRE & Incident Loop",
        "description": "Telemetry, OTel, alerts, on-call, status page, FCB paging, Kestrel, runbooks, chaos.",
        "est": "~4 min",
        "steps": ["doctor", "otel", "alerts", "oncall", "status", "fcb", "kestrel", "runbook", "chaos"],
    },
    "security": {
        "id": "security",
        "name": "Security & Post-Quantum",
        "description": "ML-KEM/ML-DSA post-quantum audit, metrics ACL, supply-chain verify, backup/DR, audit.",
        "est": "~2 min",
        "steps": ["pqc", "acl", "supplychain", "backup", "more"],
    },
    "capacity": {
        "id": "capacity",
        "name": "Capacity & FinOps",
        "description": "FOCUS cost rightsizing/forecast/anomaly plus Atlas multi-cloud & LLM gateway.",
        "est": "~2 min",
        "steps": ["finops", "atlas"],
    },
    "readonly": {
        "id": "readonly",
        "name": "Read-Only Inspection",
        "description": "Zero-mutation cluster check across overview, desired state, OTel, ACL, PQC, Agent.",
        "est": "~2 min",
        "steps": ["overview", "state", "otel", "acl", "pqc", "agent", "more", "roadmap"],
    },
    "all": {
        "id": "all",
        "name": "Full Platform Tour",
        "description": "Every Strata plane, workflow, and cleanup from start to finish.",
        "est": "~10 min",
        "steps": [s.key for s in STEP_SPECS],
    },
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
    STEPS: ClassVar[list[tuple[str, str, str]]] = [(s.key, s.title, s.method) for s in STEP_SPECS]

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
        self.ports: dict[str, int] = dict(PORTS)
        used: set[int] = set()
        for key in list(self.ports):
            if key == "monofs-server":
                used.add(self.ports[key])
                continue
            candidate = self.ports[key]
            while candidate in used or not port_free(candidate):
                candidate += 1
            self.ports[key] = candidate
            used.add(candidate)
        candidate = 28100 + (os.getpid() + int(time.time())) % 700
        while candidate in used or not port_free(candidate):
            candidate += 1
        self.demo_external_port = candidate
        self.demo_service_name = f"strata-demo-web-{candidate}"
        used.add(candidate)
        self._lazy_bins: dict[str, str] = {}
        self.log_lines: list[str] = []
        self.step_logs: dict[str, list[str]] = {s.key: [] for s in STEP_SPECS}
        self.last_headers: Any = None
        self._log_lock = threading.Lock()
        self.ui_checks: list[dict[str, Any]] = []
        self.step_states: dict[str, str] = {s.key: "pending" for s in STEP_SPECS}
        self.step_durations: dict[str, float] = {}
        self.step_counts: dict[str, dict[str, int]] = {
            s.key: {"ok": 0, "warn": 0, "error": 0} for s in STEP_SPECS
        }
        self.step_errors: dict[str, str] = {}
        self.current_step: str | None = None
        self.web_mode = bool(getattr(args, "web", False))
        self._preflight_done = False
        self.cancel_event = threading.Event()
        self._active_proc: subprocess.Popen[str] | None = None
        self._active_proc_lock = threading.Lock()
        self._gateway_cache: dict[str, Any] | None = None
        self._gateway_cache_at: float = 0.0
        self._gateway_lock = threading.Lock()

    @property
    def bin_guardianctl(self) -> str:
        return self.lazily("guardianctl", "guardian", "bin/guardianctl", "./cmd/guardianctl")

    @property
    def bin_monofs_admin(self) -> str:
        return self.lazily("monofs-admin", "monofs", "bin/monofs-admin", "./cmd/monofs-admin")

    @property
    def bin_lbctl(self) -> str:
        return self.lazily("lbctl", "lb", "bin/lbctl", "./cmd/lbctl")

    @property
    def bin_doctor_slo(self) -> str:
        return self.lazily("doctor-slo", "doctor", "bin/doctor-slo", "./cmd/doctor-slo")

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

    def request_cancel(self) -> None:
        """Signal any running step or subprocess to abort cleanly."""
        self.cancel_event.set()
        with self._active_proc_lock:
            proc = self._active_proc
        if proc and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass

    # ── output ───────────────────────────────────────────────────────────
    def banner(self, title: str) -> None:
        display_title = title
        if self.current_step and self.current_step in STEP_SPEC_BY_KEY:
            idx = next(
                (i for i, s in enumerate(STEP_SPECS, 1) if s.key == self.current_step),
                None,
            )
            if idx is not None:
                display_title = f"{idx}/{len(STEP_SPECS)} · {title}"
        line = "═" * 78
        print(f"\n{Color.CYAN}{line}{Color.RESET}")
        print(f"{Color.BOLD}{Color.CYAN}  {display_title}{Color.RESET}")
        print(f"{Color.CYAN}{line}{Color.RESET}")

    def section(self, title: str, note: str = "") -> None:
        print(f"\n{Color.MAGENTA}▸ {title}{Color.RESET}")
        if note:
            print(f"{Color.DIM}{textwrap.fill(note, width=78, initial_indent='  ', subsequent_indent='  ')}{Color.RESET}")

    def note(self, text: str) -> None:
        print(f"{Color.DIM}  {text}{Color.RESET}")

    def ok(self, text: str) -> None:
        if self.current_step and self.current_step in self.step_counts:
            self.step_counts[self.current_step]["ok"] += 1
        print(f"{Color.GREEN}  ✓ {text}{Color.RESET}")

    def warn(self, text: str) -> None:
        if self.current_step and self.current_step in self.step_counts:
            self.step_counts[self.current_step]["warn"] += 1
        print(f"{Color.YELLOW}  ! {text}{Color.RESET}")

    def error(self, text: str) -> None:
        if self.current_step and self.current_step in self.step_counts:
            self.step_counts[self.current_step]["error"] += 1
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
        lb_url = f"http://127.0.0.1:{self.ports['lb-http']}"
        status_url = f"http://127.0.0.1:{self.ports['doctor-status']}/status/strata-demo"
        guides: dict[str, list[dict[str, Any]]] = {
            "overview": [
                {
                    "title": "Guardian UI",
                    "url": "http://guardian.strata.local",
                    "checks": [
                        "Overview shows every partition and its health (expect Healthy/Stable).",
                        "Partitions include monofs, doctor, lb, agent, kestrel, fcb, legacy-observability, valkey, authentik, and (when enabled) atlas/opentelemetry.",
                        "Open monofs partition: expect node-a, node-b, node-c, router-a, router-b, fetcher-a, fetcher-b and monofs-s3.",
                    ],
                },
                {
                    "title": "MonoFS + Doctor + Agent + FCB + Grafana UIs",
                    "url": "http://monofs.strata.local",
                    "checks": [
                        "MonoFS UI -> Cluster shows 3 storage nodes, 2 routers, 2 fetchers; Overview/status is green.",
                        "Doctor UI (http://doctor.strata.local) -> Overview shows services, telemetry, and /atlas capacity.",
                        "Agent UI (http://agent.strata.local), Kestrel (http://kestrel.strata.local), and FCB (http://fcb.strata.local) load via Authentik SSO.",
                        "Grafana UI (http://grafana.strata.local) -> dashboards load with Prometheus/Doctor datasources.",
                        "Authentik UI (http://authentik.strata.local, akadmin / AUTHENTIK_BOOTSTRAP_PASSWORD) lists the monofs OAuth2 provider.",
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
                    "title": "Traffic plane (LB Edge) + Doctor view",
                    "url": "http://lb.strata.local",
                    "checks": [
                        f"LB Edge dashboard (also local forward {lb_url}) shows external port {self.demo_external_port} registered and healthy.",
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
            "otel": [
                {
                    "title": "Grafana + Prometheus + Doctor Telemetry",
                    "url": "http://grafana.strata.local",
                    "checks": [
                        "Grafana loads with Doctor and Prometheus datasources healthy.",
                        "Prometheus (http://prometheus.strata.local) targets page shows active scrape targets up.",
                        "Doctor UI (http://doctor.strata.local) receives spans/logs/metrics forwarded from otel-collector.",
                    ],
                }
            ],
            "pqc": [
                {
                    "title": "Post-Quantum Security Posture (Guardian + MonoFS)",
                    "url": "http://monofs.strata.local",
                    "checks": [
                        "Cluster workloads enforce STRATA_TLS_PQC (preferred or required) for ML-KEM TLS 1.3 key exchange.",
                        "strata-pq Secret holds X25519+ML-KEM-768 DEK wrapping and Ed25519+ML-DSA-65 signing/verifier bundles.",
                        "monofs-pqkey and monofs-backup pq-seal/pq-open verify quantum-resistant DEK wrapping and sealed backups.",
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
                    "url": "http://agent.strata.local",
                    "checks": [
                        f"Agent UI loads via Authentik OIDC at http://agent.strata.local (local forward: http://127.0.0.1:{self.ports['agent-ui']}).",
                        "Personas, model profiles, and registered tool catalog are visible.",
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
                    "title": "FCB On-Call Console (fcm-bridge)",
                    "url": "http://fcb.strata.local",
                    "checks": [
                        "fcm-bridge console loads via Authentik SSO (also exposed on LB port 8082).",
                        "On-call state and mobile alert relay targets are visible.",
                    ],
                },
                {
                    "title": "Doctor UI — FCB route + device ack",
                    "url": "http://doctor.strata.local/alerts",
                    "checks": [
                        "Alerts shows StrataDemoMobilePage; ack status flips acked then unacked (nack).",
                        "Routing tab shows partition strata-demo receivers mobile-fcb (target strata-demo-mobile) and kestrel-noncritical.",
                        "Delivery log shows outbox entries when delivery is enabled; FCB callback endpoint accepted ack/nack.",
                    ],
                },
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
        if self.cancel_event.is_set():
            raise StepCancelled("step cancelled")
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
        if self.cancel_event.is_set():
            raise StepCancelled("step cancelled")
        argv = [str(a) for a in args]
        shown = display or " ".join(shlex.quote(a) for a in argv)
        if show_command:
            print(f"{Color.DIM}$ {shown}{Color.RESET}")
        merged = os.environ.copy()
        if env:
            merged.update(env)
        if not capture:
            try:
                proc = subprocess.run(
                    argv,
                    cwd=str(cwd) if cwd else None,
                    env=merged,
                    text=True,
                    capture_output=False,
                    timeout=timeout,
                    check=False,
                )
            except FileNotFoundError:
                raise RuntimeError(f"command not found: {argv[0]}")
            except subprocess.TimeoutExpired:
                raise RuntimeError(f"command timed out after {timeout}s: {shown}")
            if check and proc.returncode != 0:
                raise RuntimeError(f"command failed ({proc.returncode}): {shown}")
            return proc

        try:
            popen = subprocess.Popen(
                argv,
                cwd=str(cwd) if cwd else None,
                env=merged,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        except FileNotFoundError:
            raise RuntimeError(f"command not found: {argv[0]}")

        with self._active_proc_lock:
            self._active_proc = popen

        stdout_chunks: list[str] = []
        stderr_chunks: list[str] = []

        def _drain(pipe: Any, sink: list[str]) -> None:
            if pipe is None:
                return
            try:
                sink.append(pipe.read())
            except Exception:
                pass

        t_out = threading.Thread(target=_drain, args=(popen.stdout, stdout_chunks), daemon=True)
        t_err = threading.Thread(target=_drain, args=(popen.stderr, stderr_chunks), daemon=True)
        t_out.start()
        t_err.start()

        deadline = (time.monotonic() + timeout) if timeout is not None else None
        cancelled = False
        timed_out = False
        try:
            while popen.poll() is None:
                if self.cancel_event.is_set():
                    cancelled = True
                    popen.terminate()
                    try:
                        popen.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        popen.kill()
                    break
                if deadline is not None and time.monotonic() > deadline:
                    timed_out = True
                    popen.terminate()
                    try:
                        popen.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        popen.kill()
                    break
                time.sleep(0.15)
        finally:
            t_out.join(timeout=2)
            t_err.join(timeout=2)
            for pipe in (popen.stdout, popen.stderr):
                if pipe is not None:
                    try:
                        pipe.close()
                    except OSError:
                        pass
            with self._active_proc_lock:
                if self._active_proc is popen:
                    self._active_proc = None

        stdout_text = "".join(stdout_chunks)
        stderr_text = "".join(stderr_chunks)
        if cancelled or self.cancel_event.is_set():
            raise StepCancelled(f"cancelled: {shown}")
        if timed_out:
            raise RuntimeError(f"command timed out after {timeout}s: {shown}\n{stdout_text}")

        proc = subprocess.CompletedProcess(argv, popen.returncode, stdout_text, stderr_text)
        out = (stdout_text + stderr_text).strip()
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
            "GUARDIAN_MONOFS_ROUTER": f"127.0.0.1:{self.ports['monofs-grpc']}",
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
                f"127.0.0.1:{self.ports['monofs-http']}",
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
                f"127.0.0.1:{self.ports['monofs-grpc']}",
                "--http-router",
                f"127.0.0.1:{self.ports['monofs-http']}",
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
                f"127.0.0.1:{self.ports['monofs-http']}",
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
                f"127.0.0.1:{self.ports['monofs-http']}",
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
            [self.bin_lbctl, "-registry-url", f"http://127.0.0.1:{self.ports['lb-http']}", *args],
            display=f"lbctl {' '.join(shlex.quote(str(a)) for a in args)}",
            **kwargs,
        )

    def doctor_slo_cli(self, args: list[Any], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.forward("doctor-sentinel", "svc/doctor-sentinel", self.ports["doctor-sentinel"], 18082)
        return self.run(
            [
                self.bin_doctor_slo,
                *args,
                "--sentinel-url",
                f"http://127.0.0.1:{self.ports['doctor-sentinel']}",
                "--token",
                self.secret("DOCTOR_BREAK_GLASS_TOKEN"),
            ],
            display=f"doctor-slo {' '.join(shlex.quote(str(a)) for a in args)}",
            **kwargs,
        )

    def atlasctl_cli(self, args: list[Any], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        binary = self.lazily("atlasctl", "atlas", "bin/atlasctl", "./cmd/atlasctl")
        env = {
            "ATLAS_MONOFS_ROUTER": f"127.0.0.1:{self.ports['monofs-grpc']}",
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
            if self.cancel_event.is_set():
                proc.terminate()
                raise StepCancelled(f"cancelled while starting port-forward for {key}")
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
            self.forward("monofs-http", "svc/monofs-router", self.ports["monofs-http"], 8080)
        elif base == "agent-ui":
            self.forward("agent-ui", "svc/lagent-frontend", self.ports["agent-ui"], 3000)
        elif base == "doctor":
            self.forward("doctor-query", "svc/doctor-query", self.ports["doctor-query"], 18080)
        elif base == "doctor-ingest":
            self.forward("doctor-ingest", "svc/doctor-ingest", self.ports["doctor-ingest"], 4318)
        elif base == "agent":
            self.forward("agent", "svc/lagent-backend", self.ports["agent"], 8090)
        elif base == "nightwatch":
            self.forward("nightwatch", "svc/lagent-nightwatch", self.ports["nightwatch"], 8091)
        elif base == "lb":
            self.forward("lb-http", "svc/lb-edge", self.ports["lb-http"], 18081)
        elif base == "guardian":
            self.forward("guardian", "svc/guardiand", self.ports["guardian"], 8090)
        elif base == "kestrel":
            self.forward("kestrel", "svc/kestrel", self.ports["kestrel"], 8080)
        elif base == "oncall":
            self.forward("doctor-oncall", "svc/doctor-oncall", self.ports["doctor-oncall"], 18083)
        elif base == "status":
            self.forward("doctor-status", "svc/doctor-status", self.ports["doctor-status"], 18084)
        elif base == "sentinel":
            self.forward("doctor-sentinel", "svc/doctor-sentinel", self.ports["doctor-sentinel"], 18082)
        elif base == "authentik":
            self.forward(
                "authentik",
                "svc/authentik",
                self.ports["authentik"],
                9000,
                namespace="authentik",
            )
        elif base == "atlas":
            self.forward("atlas", "svc/atlasd", self.ports["atlas"], 8088)
        elif base == "atlas-gateway":
            self.forward("atlas-gateway", "svc/atlas-gateway", self.ports["atlas-gateway"], 8080)
        elif base == "fcb":
            self.forward("fcb", "svc/fcm-bridge", self.ports["fcb"], 8080)
        elif base == "otel-health":
            self.forward("otel-health", "svc/otel-collector", self.ports["otel-health"], 13133)
        elif base == "otel-http":
            self.forward("otel-http", "svc/otel-collector", self.ports["otel-http"], 4318)
        elif base == "grafana":
            self.forward("grafana", "svc/grafana", self.ports["grafana"], 3000)
        elif base == "prometheus":
            self.forward("prometheus", "svc/prometheus", self.ports["prometheus"], 9090)
        else:
            raise RuntimeError(f"unknown forward base {base}")

    def forward_base_services(self) -> None:
        self.forward("monofs-grpc", "svc/monofs-router", self.ports["monofs-grpc"], 9090)
        if port_free(self.ports["monofs-server"]):
            self.forward(
                "monofs-server",
                "svc/monofs-server",
                self.ports["monofs-server"],
                9000,
            )
        else:
            self.can_push = False
            self.warn(
                f"local port {self.ports['monofs-server']} is busy; Guardian push steps "
                "will be skipped (guardianctl needs the node at :9000)"
            )
        self.forward("monofs-http", "svc/monofs-router", self.ports["monofs-http"], 8080)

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
            "monofs": self.ports["monofs-http"],
            "doctor": self.ports["doctor-query"],
            "doctor-ingest": self.ports["doctor-ingest"],
            "agent": self.ports["agent"],
            "nightwatch": self.ports["nightwatch"],
            "lb": self.ports["lb-http"],
            "guardian": self.ports["guardian"],
            "kestrel": self.ports["kestrel"],
            "oncall": self.ports["doctor-oncall"],
            "status": self.ports["doctor-status"],
            "sentinel": self.ports["doctor-sentinel"],
            "atlas": self.ports["atlas"],
            "atlas-gateway": self.ports["atlas-gateway"],
            "fcb": self.ports["fcb"],
            "otel-health": self.ports["otel-health"],
            "otel-http": self.ports["otel-http"],
            "grafana": self.ports["grafana"],
            "prometheus": self.ports["prometheus"],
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
            if self.cancel_event.is_set():
                raise StepCancelled(f"cancelled while waiting for {label}")
            try:
                if predicate():
                    self.ok(label)
                    return True
            except StepCancelled:
                raise
            except Exception:
                pass
            sleep_until = min(time.time() + interval, deadline)
            while time.time() < sleep_until:
                if self.cancel_event.is_set():
                    raise StepCancelled(f"cancelled while waiting for {label}")
                time.sleep(min(0.2, max(0.0, sleep_until - time.time())))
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
        self.banner("The big picture")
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
                f"127.0.0.1:{self.ports['monofs-grpc']}",
                "--http-router",
                f"127.0.0.1:{self.ports['monofs-http']}",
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
            ["fetchers", "--router", f"127.0.0.1:{self.ports['monofs-http']}"],
            max_lines=30,
            check=False,
        )
        self.monofs_admin(
            [
                "guardian",
                "--router",
                f"127.0.0.1:{self.ports['monofs-http']}",
                "--action",
                "clients",
            ],
            max_lines=20,
            check=False,
        )
        self.pause()

        self.section("The six planes at a glance", "Open these in a browser or use the Gateway Launchpad.")
        self.kubectl(["get", "svc"], max_lines=30)
        self.note("Guardian UI   http://guardian.strata.local")
        self.note("MonoFS UI     http://monofs.strata.local")
        self.note("Doctor UI     http://doctor.strata.local  (Atlas Capacity: /atlas)")
        self.note("LB Edge UI    http://lb.strata.local      (app ports: <port>.lb.strata.local)")
        self.note("Atlas API     http://atlas.strata.local   (gateway: http://atlas-gateway.strata.local)")
        self.note("Agent UI      http://agent.strata.local")
        self.note("Kestrel       http://kestrel.strata.local")
        self.note("FCB Console   http://fcb.strata.local")
        self.note("Grafana       http://grafana.strata.local (admin / GRAFANA_ADMIN_PASSWORD)")
        self.note("Prometheus    http://prometheus.strata.local (basic auth: strata-prometheus-auth)")
        self.note("Authentik     http://authentik.strata.local (akadmin; ./scripts/authentik-password.sh)")

    def step_desired_state(self) -> None:
        self.banner("Guardian desired state")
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
        self.banner("Guardian control loop (push → diff → apply → heal)")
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
        demo_svc_port = self.ports["demo-service"]
        self.forward("demo-service", f"deploy/{deploy}", demo_svc_port, 80)
        self.run(
            [
                "curl",
                "-s",
                "-o",
                "/dev/null",
                "-w",
                "http_status=%{http_code}\\n",
                f"http://127.0.0.1:{demo_svc_port}/",
            ],
            max_lines=3,
        )
        self.run(["curl", "-s", f"http://127.0.0.1:{demo_svc_port}/"], max_lines=5)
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
        self.wait_for("Guardian to restore replicas=1 after failure", replicas_one, timeout=90, interval=3)
        self.wait_for("probe web-health = up after heal", probe_up, timeout=95, interval=5)
        self.kubectl(["get", "deploy,pods", "-l", f"guardian.partition={DEMO_PARTITION}", "-o", "wide"], max_lines=20)
        self.pause()


    def demo_lb_checks(self) -> None:
        self.section(
            "TRAFFIC",
            "LB Edge watched the annotated Service and registered an external route.",
        )
        self.forward("lb-http", "svc/lb-edge", self.ports["lb-http"], 18081)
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
        self.banner("MonoFS — source + storage plane")
        self.section(
            "Storage health",
            "monofs-admin status reports router cluster health, nodes, fetchers, "
            "search indexer, and embedded KVS roles.",
        )
        self.monofs_admin(
            [
                "status",
                "--router",
                f"127.0.0.1:{self.ports['monofs-grpc']}",
                "--http-router",
                f"127.0.0.1:{self.ports['monofs-http']}",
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
                f"127.0.0.1:{self.ports['monofs-http']}",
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
                f"127.0.0.1:{self.ports['monofs-http']}",
                "--action",
                "partitions",
            ],
            max_lines=80,
            check=False,
        )
        self.monofs_admin(
            ["fetchers", "--router", f"127.0.0.1:{self.ports['monofs-http']}"],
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
                f"127.0.0.1:{self.ports['monofs-http']}",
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
                f"127.0.0.1:{self.ports['monofs-http']}",
                "--stats",
            ],
            max_lines=20,
        )
        self.monofs_admin(
            [
                "search",
                "--router",
                f"127.0.0.1:{self.ports['monofs-http']}",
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
                f"127.0.0.1:{self.ports['monofs-http']}",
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
                    f"127.0.0.1:{self.ports['monofs-http']}",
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
                f"127.0.0.1:{self.ports['monofs-grpc']}",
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
                f"127.0.0.1:{self.ports['monofs-http']}",
                "--source",
                str(directory),
                "--source-id",
                source_id,
            ],
            max_lines=20,
        )

    def step_doctor(self) -> None:
        self.banner("Doctor — privacy-first observability")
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
        self.banner("Sentinel log/trace alerting (P0-03)")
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
        self.banner("Metrics access control (P0-04)")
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
        self.banner("Supply-chain security (P0-05)")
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
        self.banner("Kestrel — issues, reviews, links, inbox, ledger")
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
        self.banner("FCB (fcm-bridge) receiver + device acknowledgement")
        self.section(
            "FCB console & bridge deployment",
            "fcm-bridge is Strata's first-class mobile receiver and on-call console, "
            "exposed at http://fcb.strata.local and on LB Edge port 8082.",
        )
        fcb_deploy = self.kubectl(
            ["get", "deploy,svc", "fcm-bridge"],
            max_lines=10,
            check=False,
            capture=True,
        )
        if fcb_deploy.returncode == 0:
            self.http("GET", "/healthz", base="fcb", max_lines=10, expect_ok=False)
            self.ok("fcm-bridge service is deployed and reachable")
        else:
            self.warn("fcm-bridge is not deployed in this release (enable fcb.enabled=true)")
        self.pause()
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
        self.banner("Assistants — Agent + Nightwatch")
        self.section(
            "Agent frontend & backend",
            "The assistant exposes an Authentik-backed UI at http://agent.strata.local "
            "alongside health, personas, model profiles, and the tool catalog.",
        )
        self.kubectl(
            ["get", "deploy,svc", "-l", "app in (lagent-backend,lagent-frontend,lagent-nightwatch)"],
            max_lines=15,
            check=False,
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
                        f"http://127.0.0.1:{self.ports['agent']}",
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
        self.banner("Backup + restore drill pipeline (P0-10)")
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
        self.banner("More surfaces — inventory, security, Kestrel")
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
        env = {"LB_EDGE_REGISTRY_URL": f"http://127.0.0.1:{self.ports['lb-http']}"}
        self.forward("lb-http", "svc/lb-edge", self.ports["lb-http"], 18081)
        self.run(
            [
                self.bin_guardianctl,
                "--monofs-router",
                f"127.0.0.1:{self.ports['monofs-grpc']}",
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
        self.banner("Application depth — RUM, profiling, error tracking")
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
                f"  kubectl -n {self.ns} set env deploy/doctor-query DOCTOR_RUM_ENABLED=true "
                "DOCTOR_RUM_ALLOWED_ORIGINS=http://localhost:3000"
            )
            self.note(f"  kubectl -n {self.ns} rollout status deploy/doctor-query")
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
        self.banner("On-call — schedules, overrides, escalation")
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
        self.banner("Status page — components, observations, updates")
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
        self.banner("Runbooks — validation, dry-run, approvals")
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
        self.banner("Chaos engineering — plan, guard, execute and verify (P0-08)")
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
        self.banner("FinOps + capacity — rightsize, forecast, anomaly")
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
                f"http://127.0.0.1:{self.ports['doctor-query']}",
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
        self.banner("Atlas capacity management — pools, plans, keys (P0-32)")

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
        def rate(pool: str, vcpu: float, mem: float, inp: float, outp: float) -> dict[str, Any]:
            return {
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

    def step_otel(self) -> None:
        self.banner("OTel Collector, Valkey prefetch & legacy observability")
        self.section(
            "Central OTel Collector pipeline",
            "otel-collector receives OTLP gRPC (:4317) and HTTP (:4318) and exports "
            "telemetry to Doctor ingest.",
        )
        otel_ns = self.ns
        otel_check = self.kubectl(
            ["get", "deploy,svc", "-l", "app.kubernetes.io/name=strata-otel-collector"],
            max_lines=12,
            check=False,
            capture=True,
        )
        if "otel-collector" not in otel_check.stdout:
            alt = self.kubectl(
                ["get", "deploy,svc", "-n", "otel"],
                namespace="otel",
                max_lines=12,
                check=False,
                capture=True,
            )
            if "otel-collector" in alt.stdout:
                otel_ns = "otel"
        try:
            self.forward("otel-health", "svc/otel-collector", self.ports["otel-health"], 13133, namespace=otel_ns)
            status, _, _ = self.http("GET", "/", base="otel-health", max_lines=10, expect_ok=False)
            if 200 <= status < 300:
                self.ok("otel-collector health endpoint responded 200")
            self.forward("otel-http", "svc/otel-collector", self.ports["otel-http"], 4318, namespace=otel_ns)
            now_ns = str(int(time.time() * 1_000_000_000))
            st, _, _ = self.http(
                "POST",
                "/v1/logs",
                base="otel-http",
                body={
                    "resourceLogs": [
                        {
                            "resource": {
                                "attributes": [
                                    {"key": "service.name", "value": {"stringValue": "strata-demo-otel"}},
                                ]
                            },
                            "scopeLogs": [
                                {
                                    "logRecords": [
                                        {
                                            "timeUnixNano": now_ns,
                                            "severityText": "INFO",
                                            "body": {"stringValue": "strata-demo otel-collector probe"},
                                        }
                                    ]
                                }
                            ],
                        }
                    ]
                },
                max_lines=5,
                expect_ok=False,
            )
            if 200 <= st < 300:
                self.ok("otel-collector OTLP/HTTP /v1/logs accepted test log")
            else:
                self.warn(f"otel-collector OTLP/HTTP returned HTTP {st}")
        except Exception as exc:
            self.warn(f"otel-collector check skipped: {exc}")
        self.pause()

        self.section(
            "Valkey L2 cache & predictive metric prefetch",
            "Valkey backs predictive metric prefetching and shared session/cache state.",
        )
        vk = self.kubectl(["get", "deploy,svc,pods", "-l", "app=valkey"], max_lines=15, check=False, capture=True)
        if vk.returncode == 0 and vk.stdout.strip():
            self.ok("valkey resources found")
        else:
            self.kubectl(["get", "pods", "-l", "guardian.partition=valkey"], max_lines=10, check=False)
        self.kubectl(
            [
                "get",
                "deploy",
                "doctor-query",
                "-o",
                "jsonpath={range .spec.template.spec.containers[0].env[*]}{.name}={.value}{'\\n'}{end}",
            ],
            max_lines=20,
            check=False,
        )
        self.pause()

        self.section(
            "Legacy observability (k8s-top, Prometheus, Grafana)",
            "Guardian's legacy-observability partition runs k8s-top, Prometheus, and Grafana.",
        )
        self.kubectl(
            ["get", "deploy,svc,pods", "-l", "guardian.partition=legacy-observability"],
            max_lines=20,
            check=False,
        )
        try:
            st, _, _ = self.http("GET", "/-/healthy", base="prometheus", max_lines=5, expect_ok=False)
            if 200 <= st < 300:
                self.ok("Prometheus /-/healthy responded 200")
            _, _, targets = self.http(
                "GET", "/api/v1/targets?state=active", base="prometheus", max_lines=25, expect_ok=False
            )
            if isinstance(targets, dict):
                active = ((targets.get("data") or {}).get("activeTargets") or [])
                up_count = sum(1 for t in active if isinstance(t, dict) and t.get("health") == "up")
                self.ok(f"Prometheus active targets: {up_count}/{len(active)} up")
        except Exception as exc:
            self.warn(f"Prometheus check skipped: {exc}")
        try:
            st, _, ghealth = self.http("GET", "/api/health", base="grafana", max_lines=10, expect_ok=False)
            if 200 <= st < 300:
                ver = ghealth.get("version") if isinstance(ghealth, dict) else "?"
                self.ok(f"Grafana /api/health OK (version={ver})")
        except Exception as exc:
            self.warn(f"Grafana check skipped: {exc}")

    def step_pqc(self) -> None:
        self.banner("Post-quantum cryptography (ML-KEM-768/1024, ML-DSA-65)")
        self.section(
            "Live cluster PQC transport & key posture",
            "Strata pairs FIPS 203 ML-KEM hybrid TLS 1.3 (STRATA_TLS_PQC) with FIPS 204 "
            "ML-DSA-65 commit/manifest signatures and ML-KEM-768 DEK wrapping (strata-pq).",
        )
        for deploy in (
            "monofs-router",
            "guardiand",
            "doctor-query",
            "lb-edge",
            "atlasd",
            "lagent-backend",
            "fcm-bridge",
        ):
            proc = self.kubectl(
                [
                    "get",
                    "deploy",
                    deploy,
                    "-o",
                    "jsonpath={.spec.template.spec.containers[0].env[?(@.name=='STRATA_TLS_PQC')].value}",
                ],
                capture=True,
                check=False,
                show_output=False,
                show_command=False,
            )
            if proc.returncode == 0:
                val = proc.stdout.strip() or "(unset)"
                self.ok(f"{deploy:16} STRATA_TLS_PQC={val}")
            else:
                self.note(f"{deploy:16} (not deployed)")

        commit_sig = self.kubectl(
            [
                "get",
                "deploy",
                "monofs-router",
                "-o",
                "jsonpath={.spec.template.spec.containers[0].env[?(@.name=='MONOFS_PQ_REQUIRE_COMMIT_SIG')].value}",
            ],
            capture=True,
            check=False,
            show_output=False,
            show_command=False,
        )
        if commit_sig.returncode == 0:
            self.note(f"MONOFS_PQ_REQUIRE_COMMIT_SIG={commit_sig.stdout.strip() or 'false'}")

        pq_sec = self.kubectl(
            ["get", "secret", "strata-pq", "-o", "jsonpath={.data}"],
            capture=True,
            check=False,
            show_output=False,
        )
        if pq_sec.returncode == 0 and pq_sec.stdout.strip():
            try:
                data_keys = sorted(json.loads(pq_sec.stdout).keys())
                self.ok(f"strata-pq Secret present with keys: {', '.join(data_keys)}")
            except Exception:
                self.ok("strata-pq Secret is present")
        else:
            self.warn("strata-pq Secret not found (enable pq.enabled=true or pass pq.existingSecret)")
        self.pause()

        self.section(
            "Hybrid ML-KEM-768 DEK wrapping & ML-DSA-65 signing (monofs-pqkey)",
            "Generate ephemeral hybrid keys in a temp directory, wrap & unwrap a 32-byte "
            "DEK, and build a router verifier bundle.",
        )
        pqc_dir = self.tmp / "pqc"
        pqc_dir.mkdir(exist_ok=True)
        kem_priv = pqc_dir / "demo.kem.json"
        kem_pub = pqc_dir / "demo.kem.pub.json"
        wrapped = pqc_dir / "demo.dek.wrapped"
        sig_priv = pqc_dir / "client-signing.json"
        sig_pub = pqc_dir / "client.pub.json"
        verifier = pqc_dir / "verifier.json"
        test_dek_hex = "0123456789abcdef" * 4
        pqkey_ok = False
        try:
            pqkey_bin = self.lazily("monofs-pqkey", "monofs", "bin/monofs-pqkey", "./cmd/monofs-pqkey")
            self.run(
                [pqkey_bin, "gen-kem", "-id", "strata-demo-kem", "-out", str(kem_priv), "-pub-out", str(kem_pub)],
                max_lines=10,
                check=True,
            )
            self.run(
                [pqkey_bin, "wrap-dek", "-pub", str(kem_pub), "-dek-hex", test_dek_hex, "-out", str(wrapped)],
                max_lines=10,
                check=True,
            )
            unwrap_proc = self.run(
                [pqkey_bin, "unwrap-dek", "-key", str(kem_priv), "-in", str(wrapped)],
                max_lines=10,
                check=True,
            )
            if test_dek_hex in unwrap_proc.stdout.lower():
                self.ok("X25519 + ML-KEM-768 DEK wrap/unwrap round-trip matched 32-byte DEK")
            else:
                self.warn("DEK unwrap output did not echo expected hex")
            self.run(
                [pqkey_bin, "gen-signing", "-id", "strata-demo-client", "-out", str(sig_priv), "-pub-out", str(sig_pub)],
                max_lines=10,
                check=True,
            )
            self.run(
                [pqkey_bin, "verifier", "-out", str(verifier), str(sig_pub)],
                max_lines=10,
                check=True,
            )
            if verifier.exists():
                self.ok("Ed25519 + ML-DSA-65 signing key & router verifier bundle generated")
            pqkey_ok = True
        except Exception as exc:
            self.warn(f"monofs-pqkey exercise skipped: {exc}")
        self.pause()

        if pqkey_ok and kem_pub.exists() and kem_priv.exists():
            self.section(
                "Post-quantum backup sealing (monofs-backup pq-seal / pq-open)",
                "Seal a sample payload with X25519+ML-KEM-768 + AAD, verify round-trip "
                "decryption, and confirm tampered AAD is rejected.",
            )
            try:
                backup_bin = self.lazily(
                    "monofs-backup", "monofs", "bin/monofs-backup", "./cmd/monofs-backup"
                )
                plain = pqc_dir / "sample.txt"
                sealed = pqc_dir / "sample.txt.pq"
                opened = pqc_dir / "sample.opened.txt"
                payload = "strata-demo post-quantum backup payload\n"
                plain.write_text(payload)
                self.run(
                    [
                        backup_bin,
                        "pq-seal",
                        "--pub",
                        str(kem_pub),
                        "--in",
                        str(plain),
                        "--out",
                        str(sealed),
                        "--aad",
                        "strata-demo",
                    ],
                    max_lines=10,
                    check=True,
                )
                self.run(
                    [
                        backup_bin,
                        "pq-open",
                        "--key",
                        str(kem_priv),
                        "--in",
                        str(sealed),
                        "--out",
                        str(opened),
                        "--aad",
                        "strata-demo",
                    ],
                    max_lines=10,
                    check=True,
                )
                if opened.exists() and opened.read_text() == payload:
                    self.ok("monofs-backup pq-seal -> pq-open round-trip verified")
                bad_open = self.run(
                    [
                        backup_bin,
                        "pq-open",
                        "--key",
                        str(kem_priv),
                        "--in",
                        str(sealed),
                        "--out",
                        str(pqc_dir / "bad.txt"),
                        "--aad",
                        "wrong-aad",
                    ],
                    max_lines=10,
                    check=False,
                )
                if bad_open.returncode != 0:
                    self.ok("tampered AAD rejected by ML-KEM-768 + AES-256-GCM AEAD")
            except Exception as exc:
                self.warn(f"monofs-backup pq-seal exercise skipped: {exc}")

        self.section(
            "Cryptographic boundaries",
            "Honest separation between what ships today vs upstream ecosystem limits.",
        )
        self.note("1. Hybrid TLS 1.3 (X25519MLKEM768 / ML-KEM-1024) protects transport today; X.509 cert chains remain ECDSA/Ed25519.")
        self.note("2. Python Agent configures ML-KEM groups on OpenSSL 3.5+ and fails closed when STRATA_TLS_PQC=required.")
        self.note("3. Application-layer Ed25519+ML-DSA-65 signatures authenticate MonoFS commits and backup manifests.")

    def step_roadmap(self) -> None:
        self.banner("Design-only SRE capabilities")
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
        self.banner("Cleanup")
        self.section("Remove the demo partition", "Partition deletion destroys the assets it owns.")
        if self.args.keep:
            self.warn("--keep was set; leaving the demo partition in place.")
        else:
            self.delete_demo_partition()
            self.ok("demo partition removed")
        self.section("Remove the demo SLO, rules, and on-call objects", "Use the same APIs the tour used.")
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
            alert_groups: list[str] = []
            alert_group = getattr(self, "demo_alert_group", "")
            if alert_group:
                alert_groups.append(alert_group)
            _, _, listed_alerts = self.http(
                "GET",
                f"/v1/alerts/rules?tenant=default&partition={DEMO_PARTITION}",
                base="sentinel",
                max_lines=20,
                expect_ok=False,
            )
            if isinstance(listed_alerts, dict):
                for grp in listed_alerts.get("groups") or []:
                    gname = str((grp.get("name") if isinstance(grp, dict) else "") or "")
                    if gname.startswith("strata-demo-alerts") and gname not in alert_groups:
                        alert_groups.append(gname)
            for grp_name in alert_groups:
                self.http(
                    "DELETE",
                    f"/v1/alerts/rules/default/{DEMO_PARTITION}/{grp_name}",
                    base="sentinel",
                    max_lines=10,
                    expect_ok=False,
                )
        except Exception as exc:
            self.warn(f"alert rule cleanup skipped: {exc}")
        try:
            for path in (
                "/v1/oncall/overrides/strata-demo-override",
                "/v1/oncall/escalations/strata-demo-policy",
                "/v1/oncall/schedules/strata-demo-primary",
            ):
                self.http(
                    "DELETE",
                    path + f"?tenant=default&partition={DEMO_PARTITION}",
                    base="oncall",
                    max_lines=5,
                    expect_ok=False,
                    quiet=True,
                )
        except Exception:
            pass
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

    def options_dict(self) -> dict[str, bool]:
        return {
            "keep": bool(self.keep),
            "verbose": bool(self.verbose),
            "stopOnError": bool(getattr(self.args, "stop_on_error", False)),
            "chat": bool(getattr(self.args, "chat", False)),
        }

    def update_options(self, payload: dict[str, Any]) -> dict[str, bool]:
        if "keep" in payload:
            val = bool(payload["keep"])
            self.keep = val
            self.args.keep = val
        if "verbose" in payload:
            val = bool(payload["verbose"])
            self.verbose = val
            self.args.verbose = val
        if "stopOnError" in payload:
            self.args.stop_on_error = bool(payload["stopOnError"])
        if "chat" in payload:
            self.args.chat = bool(payload["chat"])
        return self.options_dict()

    def gateway_catalog(self) -> list[dict[str, Any]]:
        """Return every Strata UI and API surface grouped across all planes."""
        return [
            {
                "id": "guardian",
                "name": "Guardian UI",
                "plane": "Deploy & Traffic",
                "description": "Declarative partitions, intents, DIFF/CHECK/APPLY, drift, probes, runbooks, supply chain.",
                "url": "http://guardian.strata.local",
                "tunnel": "guardian",
                "service": f"svc/guardiand.{self.ns}:8090",
                "auth": "Authentik SSO",
                "moduleKey": "guardian",
            },
            {
                "id": "monofs",
                "name": "MonoFS UI",
                "plane": "Source & Storage",
                "description": "Virtual monorepo, storage nodes, Raft/KVS quorum, fetchers, S3 backing, code search.",
                "url": "http://monofs.strata.local",
                "tunnel": "monofs",
                "service": f"svc/monofs-router.{self.ns}:8080",
                "auth": "Authentik SSO",
                "moduleKey": "monofs",
            },
            {
                "id": "doctor",
                "name": "Doctor UI",
                "plane": "Observability",
                "description": "Privacy-first OTLP logs, traces, metrics ACL, SLOs, Sentinel alerts, RUM, profiles, backups.",
                "url": "http://doctor.strata.local",
                "tunnel": "doctor",
                "service": f"svc/doctor-query.{self.ns}:18080",
                "auth": "Authentik SSO",
                "moduleKey": "doctor",
            },
            {
                "id": "atlas-ui",
                "name": "Atlas Capacity UI",
                "plane": "Capacity & FinOps",
                "description": "Pools, pool sets, PlacementPlans, DecisionTraces, spillover simulation, virtual keys.",
                "url": "http://doctor.strata.local/atlas",
                "tunnel": "doctor",
                "tunnelPath": "/atlas",
                "service": f"svc/doctor-query.{self.ns}:18080/atlas",
                "auth": "Authentik SSO",
                "moduleKey": "atlas",
            },
            {
                "id": "atlas",
                "name": "Atlas Control API",
                "plane": "Capacity & FinOps",
                "description": "Authenticated REST/gRPC API backed by MonoFS /atlas/v1.",
                "url": "http://atlas.strata.local/readyz",
                "tunnel": "atlas",
                "tunnelPath": "/readyz",
                "service": f"svc/atlasd.{self.ns}:8088",
                "auth": "Bearer ATLAS_TOKEN / OIDC",
                "moduleKey": "atlas",
            },
            {
                "id": "atlas-gateway",
                "name": "Atlas LLM Gateway",
                "plane": "Capacity & FinOps",
                "description": "OpenAI-compatible proxy enforcing virtual keys, pool-set ACLs, RPM/TPM & USD budgets.",
                "url": "http://atlas-gateway.strata.local/healthz",
                "tunnel": "atlas-gateway",
                "tunnelPath": "/healthz",
                "service": f"svc/atlas-gateway.{self.ns}:8080",
                "auth": "Virtual Key (sk-strata-...)",
                "moduleKey": "atlas_gateway",
            },
            {
                "id": "lb",
                "name": "LB Edge Dashboard",
                "plane": "Deploy & Traffic",
                "description": "L4 service registry, TCP proxy routes (<port>.lb.strata.local), and KVS-backed drains.",
                "url": "http://lb.strata.local",
                "tunnel": "lb",
                "service": f"svc/lb-edge.{self.ns}:18081",
                "auth": "Direct (local)",
                "moduleKey": "lb",
            },
            {
                "id": "agent-ui",
                "name": "Agent & Nightwatch UI",
                "plane": "Workspace & AI",
                "description": "Approval-gated platform assistant, personas, tool catalog, and Nightwatch shadow SRE.",
                "url": "http://agent.strata.local",
                "tunnel": "agent-ui",
                "service": f"svc/lagent-frontend.{self.ns}:3000",
                "auth": "Authentik OIDC / token",
                "moduleKey": "agent",
            },
            {
                "id": "kestrel",
                "name": "Kestrel Workspace",
                "plane": "Workspace & AI",
                "description": "Unified issues, deploy reviews, CI checks, evidence links, inbox, and event ledger.",
                "url": "http://kestrel.strata.local",
                "tunnel": "kestrel",
                "service": f"svc/kestrel.{self.ns}:8080",
                "auth": "Authentik SSO",
                "moduleKey": "kestrel",
            },
            {
                "id": "fcb",
                "name": "FCB On-Call Console",
                "plane": "Incident & SRE",
                "description": "fcm-bridge mobile paging receiver, on-call state, and signed ack/nack callbacks (:8082).",
                "url": "http://fcb.strata.local",
                "tunnel": "fcb",
                "service": f"svc/fcm-bridge.{self.ns}:8080",
                "auth": "Authentik SSO",
                "moduleKey": "fcb",
            },
            {
                "id": "status",
                "name": "Doctor Status Page",
                "plane": "Incident & SRE",
                "description": "Internal service status page backed by probes, SLOs, and incident updates.",
                "url": f"http://127.0.0.1:{self.ports['doctor-status']}/status/strata-demo",
                "tunnel": "status",
                "tunnelPath": "/status/strata-demo",
                "service": f"svc/doctor-status.{self.ns}:18084",
                "auth": "Internal",
                "moduleKey": "doctor",
            },
            {
                "id": "grafana",
                "name": "Grafana",
                "plane": "Observability",
                "description": "Dashboards wired to Doctor and Prometheus datasources.",
                "url": "http://grafana.strata.local",
                "tunnel": "grafana",
                "service": f"svc/grafana.{self.ns}:3000",
                "auth": "admin / GRAFANA_ADMIN_PASSWORD",
                "moduleKey": "legacy_observability",
            },
            {
                "id": "prometheus",
                "name": "Prometheus",
                "plane": "Observability",
                "description": "Scrapes cluster, k8s-top, and component metrics behind nginx basic auth.",
                "url": "http://prometheus.strata.local",
                "tunnel": "prometheus",
                "service": f"svc/prometheus.{self.ns}:9090",
                "auth": "admin / strata-prometheus-auth",
                "moduleKey": "legacy_observability",
            },
            {
                "id": "authentik",
                "name": "Authentik IdP",
                "plane": "Platform",
                "description": "OIDC identity provider issuing SSO sessions for MonoFS, Doctor, Guardian, Kestrel, Agent, FCB.",
                "url": "http://authentik.strata.local",
                "tunnel": "authentik",
                "service": "svc/authentik.authentik:9000",
                "auth": "akadmin / AUTHENTIK_BOOTSTRAP_PASSWORD",
                "moduleKey": "authentik",
            },
        ]

    def _tunnel_spec(self) -> dict[str, tuple[str, int, str]]:
        return {
            "guardian": ("guardian", self.ports["guardian"], ""),
            "monofs": ("monofs-http", self.ports["monofs-http"], ""),
            "doctor": ("doctor-query", self.ports["doctor-query"], ""),
            "atlas": ("atlas", self.ports["atlas"], "/readyz"),
            "atlas-gateway": ("atlas-gateway", self.ports["atlas-gateway"], "/healthz"),
            "lb": ("lb-http", self.ports["lb-http"], ""),
            "agent-ui": ("agent-ui", self.ports["agent-ui"], ""),
            "kestrel": ("kestrel", self.ports["kestrel"], ""),
            "fcb": ("fcb", self.ports["fcb"], ""),
            "status": ("doctor-status", self.ports["doctor-status"], "/status/strata-demo"),
            "grafana": ("grafana", self.ports["grafana"], ""),
            "prometheus": ("prometheus", self.ports["prometheus"], ""),
            "authentik": ("authentik", self.ports["authentik"], ""),
        }

    def active_tunnels(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for svc, (proc_key, port, path) in self._tunnel_spec().items():
            proc = self.procs.get(proc_key)
            if proc is not None and proc.poll() is None:
                out[svc] = {
                    "service": svc,
                    "port": port,
                    "url": f"http://127.0.0.1:{port}{path}",
                    "active": True,
                }
        return out

    def start_tunnel(self, service: str) -> dict[str, Any]:
        spec = self._tunnel_spec()
        if service not in spec:
            raise RuntimeError(f"unknown tunnel service: {service}")
        self.forward_for(service)
        _, port, path = spec[service]
        return {
            "service": service,
            "port": port,
            "url": f"http://127.0.0.1:{port}{path}",
            "active": True,
        }

    def stop_tunnel(self, service: str) -> dict[str, Any]:
        spec = self._tunnel_spec()
        if service not in spec:
            raise RuntimeError(f"unknown tunnel service: {service}")
        proc_key, port, path = spec[service]
        self.stop_forward(proc_key)
        return {
            "service": service,
            "port": port,
            "url": f"http://127.0.0.1:{port}{path}",
            "active": False,
        }

    def credentials_meta(self) -> list[dict[str, Any]]:
        return [
            {
                "id": "authentik",
                "label": "Authentik Admin (SSO)",
                "username": "akadmin",
                "secretRef": "authentik/authentik:AUTHENTIK_BOOTSTRAP_PASSWORD",
                "command": "./scripts/authentik-password.sh",
            },
            {
                "id": "grafana",
                "label": "Grafana Admin",
                "username": "admin",
                "secretRef": f"{self.ns}/{self.secret_name}:GRAFANA_ADMIN_PASSWORD",
                "command": f"kubectl -n {self.ns} get secret {self.secret_name} -o jsonpath='{{.data.GRAFANA_ADMIN_PASSWORD}}' | base64 -d",
            },
            {
                "id": "prometheus",
                "label": "Prometheus Basic Auth",
                "username": "admin",
                "secretRef": f"{self.ns}/strata-prometheus-auth:password",
                "command": f"kubectl -n {self.ns} get secret strata-prometheus-auth -o jsonpath='{{.data.password}}' | base64 -d",
            },
            {
                "id": "monofs_token",
                "label": "MonoFS / Guardian / Kestrel Token",
                "username": "Bearer",
                "secretRef": f"{self.ns}/{self.secret_name}:MONOFS_TOKEN",
                "command": f"kubectl -n {self.ns} get secret {self.secret_name} -o jsonpath='{{.data.MONOFS_TOKEN}}' | base64 -d",
            },
            {
                "id": "doctor_break_glass",
                "label": "Doctor Break-Glass Token",
                "username": "Bearer",
                "secretRef": f"{self.ns}/{self.secret_name}:DOCTOR_BREAK_GLASS_TOKEN",
                "command": f"kubectl -n {self.ns} get secret {self.secret_name} -o jsonpath='{{.data.DOCTOR_BREAK_GLASS_TOKEN}}' | base64 -d",
            },
            {
                "id": "atlas_token",
                "label": "Atlas Control Token",
                "username": "Bearer",
                "secretRef": f"{self.ns}/{self.secret_name}:ATLAS_TOKEN",
                "command": f"kubectl -n {self.ns} get secret {self.secret_name} -o jsonpath='{{.data.ATLAS_TOKEN}}' | base64 -d",
            },
            {
                "id": "agent_token",
                "label": "Agent API Token",
                "username": "Bearer",
                "secretRef": f"{self.ns}/{self.secret_name}:AGENT_API_TOKEN",
                "command": f"kubectl -n {self.ns} get secret {self.secret_name} -o jsonpath='{{.data.AGENT_API_TOKEN}}' | base64 -d",
            },
        ]

    def reveal_credential(self, cred_id: str) -> dict[str, Any]:
        meta = {item["id"]: item for item in self.credentials_meta()}
        if cred_id not in meta:
            raise ValueError(f"unknown credential id: {cred_id}")
        item = meta[cred_id]
        if cred_id == "authentik":
            proc = self._quick_cmd(
                [
                    "kubectl",
                    "-n",
                    "authentik",
                    "get",
                    "secret",
                    "authentik",
                    "-o",
                    "jsonpath={.data.AUTHENTIK_BOOTSTRAP_PASSWORD}",
                ]
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                raise RuntimeError("could not read authentik/authentik secret")
            val = base64.b64decode(proc.stdout.strip()).decode()
        elif cred_id == "prometheus":
            proc = self._quick_cmd(
                [
                    "kubectl",
                    "-n",
                    self.ns,
                    "get",
                    "secret",
                    "strata-prometheus-auth",
                    "-o",
                    "jsonpath={.data.password}",
                ]
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                raise RuntimeError(f"could not read {self.ns}/strata-prometheus-auth secret")
            val = base64.b64decode(proc.stdout.strip()).decode()
        else:
            key_map = {
                "grafana": "GRAFANA_ADMIN_PASSWORD",
                "monofs_token": "MONOFS_TOKEN",
                "doctor_break_glass": "DOCTOR_BREAK_GLASS_TOKEN",
                "atlas_token": "ATLAS_TOKEN",
                "agent_token": "AGENT_API_TOKEN",
            }
            val = self.secret(key_map[cred_id])
        return {
            "id": cred_id,
            "label": item["label"],
            "username": item["username"],
            "value": val,
            "command": item["command"],
        }

    def cli_cheatsheet(self) -> dict[str, Any]:
        return {
            "lifecycle": [
                {"label": "Build installer", "cmd": "make strata"},
                {"label": "Start local cluster (kind)", "cmd": "./bin/strata up"},
                {"label": "Start local dev build", "cmd": "./bin/strata up --local"},
                {"label": "Cluster & ingress status", "cmd": "./bin/strata status"},
                {"label": "Uninstall & delete cluster", "cmd": "./bin/strata down --delete-cluster"},
                {"label": "Gateway CLI summary", "cmd": "./scripts/strata-demo.py --gateway"},
                {"label": "Readiness check", "cmd": "./scripts/strata-demo.py --check"},
            ],
            "planes": [
                {"label": "Guardian partitions", "cmd": "guardianctl partition list"},
                {"label": "MonoFS cluster status", "cmd": f"monofs-admin status --router 127.0.0.1:{self.ports['monofs-grpc']} --http-router 127.0.0.1:{self.ports['monofs-http']}"},
                {"label": "MonoFS PQC keygen", "cmd": "monofs-pqkey gen-kem -id prod-at-rest -out at-rest.kem.json -pub-out at-rest.kem.pub.json"},
                {"label": "MonoFS PQ seal backup", "cmd": "monofs-backup pq-seal --pub at-rest.kem.pub.json --in backup.tar.zst --out backup.tar.zst.pq"},
                {"label": "Atlas placement explain", "cmd": "atlasctl explain strata-demo/web --tenant default"},
                {"label": "LB-Edge routes & drains", "cmd": f"lbctl -registry-url http://127.0.0.1:{self.ports['lb-http']} routes list"},
                {"label": "Doctor SLOs", "cmd": f"doctor-slo list --sentinel-url http://127.0.0.1:{self.ports['doctor-sentinel']}"},
                {"label": "Doctor FinOps rightsize", "cmd": "doctor-cost rightsize --usage usage.json --format json"},
                {"label": "Guardian runbook dry-run", "cmd": "guardian-runbook run --file runbook.yaml --dry-run --approve operator"},
                {"label": "Guardian chaos plan", "cmd": "guardian-chaos plan --file experiment.yaml"},
            ],
            "testing": [
                {"label": "UI smoke (read-only)", "cmd": "make e2e-ui"},
                {"label": "UI full journeys", "cmd": "make e2e-ui-full"},
                {"label": "API smoke tests", "cmd": "make e2e-api-smoke"},
                {"label": "Full API matrix", "cmd": "make e2e-api"},
                {"label": "OTel trace canary", "cmd": "make e2e-otel"},
                {"label": "E2E coverage report", "cmd": "make e2e-coverage"},
                {"label": "k6 load smoke", "cmd": "make load-smoke"},
                {"label": "k6 baseline (doctor-query)", "cmd": "make load-baseline SCENARIO=doctor-query"},
            ],
        }

    def _quick_cmd(self, argv: list[str], *, timeout: int = 5) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                argv,
                text=True,
                capture_output=True,
                timeout=timeout,
                check=False,
            )
        except FileNotFoundError:
            return subprocess.CompletedProcess(argv, 127, "", f"command not found: {argv[0]}")
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(argv, 124, "", f"timed out after {timeout}s")

    @staticmethod
    def _pod_ready(pod: dict[str, Any]) -> bool:
        status = pod.get("status") or {}
        if status.get("phase") == "Succeeded":
            return True
        if status.get("phase") != "Running":
            return False
        statuses = status.get("containerStatuses") or []
        return bool(statuses) and all(bool(cs.get("ready")) for cs in statuses)

    def probe_gateway(self, *, force: bool = False) -> dict[str, Any]:
        """Collect fast cluster, module, service, and /etc/hosts readiness."""
        with self._gateway_lock:
            now = time.monotonic()
            if not force and self._gateway_cache is not None and (now - self._gateway_cache_at) < 12.0:
                cached = dict(self._gateway_cache)
                cached["tunnels"] = self.active_tunnels()
                cached["options"] = self.options_dict()
                return cached

        ctx_proc = self._quick_cmd(["kubectl", "config", "current-context"], timeout=4)
        context = ctx_proc.stdout.strip() if ctx_proc.returncode == 0 else ""

        pods_proc = self._quick_cmd(
            ["kubectl", "-n", self.ns, "get", "pods", "-o", "json"], timeout=5
        )
        cluster_reachable = pods_proc.returncode == 0
        pods_items: list[dict[str, Any]] = []
        if cluster_reachable:
            try:
                pods_items = (json.loads(pods_proc.stdout) or {}).get("items") or []
            except Exception:
                pods_items = []

        auth_pods_proc = (
            self._quick_cmd(["kubectl", "-n", "authentik", "get", "pods", "-o", "json"], timeout=4)
            if cluster_reachable
            else subprocess.CompletedProcess([], 1, "", "")
        )
        auth_pods: list[dict[str, Any]] = []
        if auth_pods_proc.returncode == 0:
            try:
                auth_pods = (json.loads(auth_pods_proc.stdout) or {}).get("items") or []
            except Exception:
                auth_pods = []

        svc_names: set[str] = set()
        cron_names: set[str] = set()
        secret_names: set[str] = set()
        if cluster_reachable:
            svcs_proc = self._quick_cmd(
                ["kubectl", "-n", self.ns, "get", "svc", "-o", "jsonpath={.items[*].metadata.name}"],
                timeout=4,
            )
            if svcs_proc.returncode == 0:
                svc_names = set(svcs_proc.stdout.split())
            cron_proc = self._quick_cmd(
                ["kubectl", "-n", self.ns, "get", "cronjob", "-o", "jsonpath={.items[*].metadata.name}"],
                timeout=4,
            )
            if cron_proc.returncode == 0:
                cron_names = set(cron_proc.stdout.split())
            sec_proc = self._quick_cmd(
                ["kubectl", "-n", self.ns, "get", "secret", "-o", "jsonpath={.items[*].metadata.name}"],
                timeout=4,
            )
            if sec_proc.returncode == 0:
                secret_names = set(sec_proc.stdout.split())

        all_pods = pods_items + auth_pods
        ready_pods = sum(1 for p in all_pods if self._pod_ready(p))
        unhealthy = []
        for p in all_pods:
            if not self._pod_ready(p):
                meta = p.get("metadata") or {}
                st = p.get("status") or {}
                unhealthy.append(
                    {
                        "name": meta.get("name", "?"),
                        "namespace": meta.get("namespace", self.ns),
                        "phase": st.get("phase", "Unknown"),
                    }
                )

        def has_ready_pod(prefix: str, pool: list[dict[str, Any]] | None = None) -> str:
            target_pool = pool if pool is not None else pods_items
            matching = [
                p for p in target_pool if str((p.get("metadata") or {}).get("name", "")).startswith(prefix)
            ]
            if not matching:
                return "disabled"
            return "up" if all(self._pod_ready(p) for p in matching) else "degraded"

        modules = {
            "monofs": ("monofs-router" in svc_names) or has_ready_pod("monofs-") != "disabled",
            "guardian": ("guardiand" in svc_names) or has_ready_pod("guardiand") != "disabled",
            "doctor": ("doctor-query" in svc_names) or has_ready_pod("doctor-") != "disabled",
            "lb": ("lb-edge" in svc_names) or has_ready_pod("lb-edge") != "disabled",
            "atlas": ("atlasd" in svc_names) or has_ready_pod("atlasd") != "disabled",
            "atlas_gateway": ("atlas-gateway" in svc_names) or has_ready_pod("atlas-gateway") != "disabled",
            "agent": ("lagent-backend" in svc_names) or has_ready_pod("lagent-") != "disabled",
            "kestrel": ("kestrel" in svc_names) or has_ready_pod("kestrel") != "disabled",
            "fcb": ("fcm-bridge" in svc_names) or has_ready_pod("fcm-bridge") != "disabled",
            "authentik": bool(auth_pods),
            "valkey": ("valkey" in svc_names) or has_ready_pod("valkey") != "disabled",
            "otel_collector": ("otel-collector" in svc_names) or has_ready_pod("otel-collector") != "disabled",
            "legacy_observability": ("grafana" in svc_names) or ("prometheus" in svc_names),
            "backup": "monofs-backup" in cron_names,
            "chaos": ("guardian-chaos" in svc_names) or has_ready_pod("guardian-chaos") != "disabled",
            "runbook_worker": has_ready_pod("guardian-runbook") != "disabled",
            "pq_secret": "strata-pq" in secret_names,
        }

        pod_prefix_map = {
            "guardian": ("guardiand", pods_items),
            "monofs": ("monofs-", pods_items),
            "doctor": ("doctor-query", pods_items),
            "atlas-ui": ("atlasd", pods_items),
            "atlas": ("atlasd", pods_items),
            "atlas-gateway": ("atlas-gateway", pods_items),
            "lb": ("lb-edge", pods_items),
            "agent-ui": ("lagent-frontend", pods_items),
            "kestrel": ("kestrel", pods_items),
            "fcb": ("fcm-bridge", pods_items),
            "status": ("doctor-status", pods_items),
            "grafana": ("grafana", pods_items),
            "prometheus": ("prometheus", pods_items),
            "authentik": ("authentik", auth_pods),
        }

        tunnels = self.active_tunnels()
        services = []
        for entry in self.gateway_catalog():
            item = dict(entry)
            if not cluster_reachable:
                item["status"] = "offline"
            else:
                pref, pool = pod_prefix_map.get(item["id"], ("", pods_items))
                st = has_ready_pod(pref, pool) if pref else "disabled"
                if st == "disabled" and modules.get(item["moduleKey"]):
                    st = "up"
                item["status"] = st
            tun = tunnels.get(item["tunnel"])
            if tun:
                path_suffix = item.get("tunnelPath", "")
                item["tunnelUrl"] = f"http://127.0.0.1:{tun['port']}{path_suffix}"
                item["tunnelActive"] = True
            else:
                item["tunnelUrl"] = ""
                item["tunnelActive"] = False
            services.append(item)

        host_checks = []
        missing_hosts = []
        for h in STRATA_INGRESS_HOSTS:
            ip = ""
            resolved = False
            try:
                infos = socket.getaddrinfo(h, None, family=socket.AF_INET)
                if infos:
                    ip = str(infos[0][4][0])
                    resolved = True
            except OSError:
                resolved = False
            if not resolved:
                missing_hosts.append(h)
            host_checks.append({"host": h, "resolved": resolved, "ip": ip})

        hosts_cmd = (
            f'echo "127.0.0.1 {" ".join(STRATA_INGRESS_HOSTS)}" | sudo tee -a /etc/hosts'
        )
        result = {
            "checkedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "clusterReachable": cluster_reachable,
            "context": context or "(no kubectl context)",
            "namespace": self.ns,
            "secretName": self.secret_name,
            "pods": {
                "total": len(all_pods),
                "ready": ready_pods,
                "unhealthy": unhealthy[:12],
            },
            "modules": modules,
            "services": services,
            "hosts": host_checks,
            "missingHosts": missing_hosts,
            "hostsCommand": hosts_cmd,
            "tunnels": tunnels,
            "options": self.options_dict(),
        }
        with self._gateway_lock:
            self._gateway_cache = result
            self._gateway_cache_at = time.monotonic()
        return result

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
        self.cancel_event.clear()
        for name in names:
            if name in self.step_states:
                self.step_states[name] = "queued"
        stopped = False
        for idx, name in enumerate(names):
            if stopped or self.cancel_event.is_set():
                self.step_states[name] = "pending"
                continue
            title, fn = mapping[name]
            self.current_step = name
            self.ui_checks = []
            self.step_counts[name] = {"ok": 0, "warn": 0, "error": 0}
            self.step_errors.pop(name, None)
            with self._log_lock:
                self.step_logs[name] = []
            self.step_states[name] = "running"
            started = time.monotonic()
            try:
                getattr(self, fn)()
                self.step_states[name] = "done"
            except StepCancelled:
                self.step_states[name] = "stopped"
                self.warn(f"{title} cancelled")
                stopped = True
                for rest in names[idx + 1 :]:
                    if self.step_states.get(rest) == "queued":
                        self.step_states[rest] = "pending"
            except KeyboardInterrupt:
                self.step_states[name] = "stopped"
                for rest in names[idx + 1 :]:
                    if self.step_states.get(rest) == "queued":
                        self.step_states[rest] = "pending"
                raise
            except Exception as exc:
                self.step_states[name] = "error"
                self.step_errors[name] = str(exc)
                self.error(f"{title} failed: {exc}")
                if self.args.verbose or os.environ.get("STRATA_DEMO_TRACE"):
                    traceback.print_exc()
                if self.args.stop_on_error:
                    for rest in names[idx + 1 :]:
                        if self.step_states.get(rest) == "queued":
                            self.step_states[rest] = "pending"
                    raise
            finally:
                self.step_durations[name] = round(time.monotonic() - started, 2)
                self.show_ui_for(name)
                self.current_step = None
        if final_pause and not stopped and not self.cancel_event.is_set():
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
                step_key = self.demo.current_step
                if step_key and step_key in self.demo.step_logs:
                    buf = self.demo.step_logs[step_key]
                    buf.append(text)
                    if len(buf) > 2000:
                        del buf[: len(buf) - 2000]
        return len(text)

    def flush(self) -> None:
        if self.stream is not None:
            try:
                self.stream.flush()
            except Exception:
                pass


class DemoWebServer:
    """Small stdlib-only web UI for the Strata Gateway & Interactive Tour."""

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

            def _write_bytes(self, code: int, content_type: str, data: bytes) -> None:
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def _json(self, code: int, payload: Any) -> None:
                self._write_bytes(code, "application/json", json.dumps(payload).encode())

            def _html(self, code: int, body: str) -> None:
                self._write_bytes(code, "text/html; charset=utf-8", body.encode())

            def do_GET(self) -> None:
                parsed = urllib.parse.urlsplit(self.path)
                path = parsed.path
                query = urllib.parse.parse_qs(parsed.query)

                if path in ("/", "/index.html"):
                    self._html(200, DEMO_WEB_HTML)
                    return

                if path == "/api/gateway":
                    refresh = query.get("refresh", ["0"])[0] in ("1", "true", "yes")
                    gw = server.demo.probe_gateway(force=refresh)
                    gw["credentials"] = server.demo.credentials_meta()
                    gw["presets"] = list(PRESETS.values())
                    gw["cheatsheet"] = server.demo.cli_cheatsheet()
                    gw["loopback"] = server.host in ("127.0.0.1", "localhost", "::1")
                    self._json(200, gw)
                    return

                if path == "/api/steps":
                    self._json(
                        200,
                        {
                            "planes": PLANES,
                            "presets": list(PRESETS.values()),
                            "steps": [
                                {
                                    "index": idx,
                                    "key": spec.key,
                                    "title": spec.title,
                                    "summary": spec.summary,
                                    "plane": spec.plane,
                                    "mutates": spec.mutates,
                                    "estSeconds": spec.est_seconds,
                                    "tags": list(spec.tags),
                                    "requires": list(spec.requires),
                                    "status": server.demo.step_states.get(spec.key, "pending"),
                                    "duration": server.demo.step_durations.get(spec.key),
                                    "counts": server.demo.step_counts.get(spec.key, {"ok": 0, "warn": 0, "error": 0}),
                                    "error": server.demo.step_errors.get(spec.key, ""),
                                    "ui": server.demo.ui_checks_for(spec.key),
                                }
                                for idx, spec in enumerate(STEP_SPECS, 1)
                            ],
                        },
                    )
                    return

                if path == "/api/status":
                    with server.lock:
                        running = server.running
                        current = list(server.current)
                        error = server.last_error
                    step_filter = query.get("step", [""])[0]
                    with server.demo._log_lock:
                        if step_filter and step_filter in server.demo.step_logs:
                            log_text = "".join(server.demo.step_logs[step_filter])
                        else:
                            log_text = "".join(server.demo.log_lines)
                    self._json(
                        200,
                        {
                            "running": running,
                            "current": current,
                            "error": error,
                            "stepStatus": dict(server.demo.step_states),
                            "stepDurations": dict(server.demo.step_durations),
                            "stepCounts": {k: dict(v) for k, v in server.demo.step_counts.items()},
                            "stepErrors": dict(server.demo.step_errors),
                            "currentStep": server.demo.current_step,
                            "preflightDone": bool(server.demo._preflight_done),
                            "options": server.demo.options_dict(),
                            "tunnels": server.demo.active_tunnels(),
                            "ui": server.demo.ui_checks,
                            "log": log_text[-80000:],
                        },
                    )
                    return

                self._json(404, {"error": "not found"})

            def do_POST(self) -> None:
                parsed = urllib.parse.urlsplit(self.path)
                path = parsed.path
                length = int(self.headers.get("Content-Length", "0") or 0)
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    body = json.loads(raw.decode() or "{}")
                except Exception:
                    self._json(400, {"error": "invalid JSON"})
                    return
                if not isinstance(body, dict):
                    self._json(400, {"error": "JSON body must be an object"})
                    return

                if path == "/api/gateway/refresh":
                    gw = server.demo.probe_gateway(force=True)
                    gw["credentials"] = server.demo.credentials_meta()
                    gw["presets"] = list(PRESETS.values())
                    gw["cheatsheet"] = server.demo.cli_cheatsheet()
                    gw["loopback"] = server.host in ("127.0.0.1", "localhost", "::1")
                    self._json(200, gw)
                    return

                if path == "/api/run":
                    if any(k in body for k in ("keep", "verbose", "stopOnError", "chat")):
                        server.demo.update_options(body)
                    if body.get("all"):
                        names = [s.key for s in STEP_SPECS]
                    elif body.get("preset"):
                        preset_id = str(body["preset"])
                        if preset_id not in PRESETS:
                            self._json(400, {"error": f"unknown preset: {preset_id}"})
                            return
                        names = list(PRESETS[preset_id]["steps"])
                    else:
                        names = [str(x) for x in body.get("steps", [])]
                    valid = set(STEP_SPEC_BY_KEY)
                    names = [n for n in names if n in valid]
                    if not names:
                        self._json(400, {"error": "no valid steps selected"})
                        return
                    ok, msg = server.start(names)
                    self._json(200 if ok else 409, {"ok": ok, "message": msg, "steps": names})
                    return

                if path == "/api/stop":
                    server.demo.request_cancel()
                    self._json(200, {"ok": True, "message": "cancellation requested"})
                    return

                if path == "/api/preflight":
                    ok, msg = server.start_preflight()
                    self._json(200 if ok else 409, {"ok": ok, "message": msg})
                    return

                if path == "/api/cleanup":
                    ok, msg = server.start(["cleanup"])
                    self._json(200 if ok else 409, {"ok": ok, "message": msg})
                    return

                if path == "/api/options":
                    opts = server.demo.update_options(body)
                    self._json(200, {"ok": True, "options": opts})
                    return

                if path == "/api/log/clear":
                    step_key = str(body.get("step") or "")
                    with server.demo._log_lock:
                        if step_key and step_key in server.demo.step_logs:
                            server.demo.step_logs[step_key].clear()
                        else:
                            server.demo.log_lines.clear()
                            for buf in server.demo.step_logs.values():
                                buf.clear()
                    self._json(200, {"ok": True})
                    return

                if path == "/api/tunnel":
                    action = str(body.get("action") or "start")
                    service = str(body.get("service") or "")
                    try:
                        if action == "stop":
                            info = server.demo.stop_tunnel(service)
                        else:
                            info = server.demo.start_tunnel(service)
                        self._json(200, {"ok": True, "tunnel": info, "tunnels": server.demo.active_tunnels()})
                    except Exception as exc:
                        self._json(400, {"ok": False, "error": str(exc)})
                    return

                if path == "/api/credentials/reveal":
                    if server.host not in ("127.0.0.1", "localhost", "::1"):
                        self._json(
                            403,
                            {
                                "error": "Credential reveal is disabled when bound to a non-loopback host; "
                                "use --host 127.0.0.1 or run the kubectl command locally."
                            },
                        )
                        return
                    cred_id = str(body.get("id") or "")
                    try:
                        res = server.demo.reveal_credential(cred_id)
                        self._json(200, {"ok": True, **res})
                    except ValueError as exc:
                        self._json(400, {"ok": False, "error": str(exc)})
                    except Exception as exc:
                        self._json(500, {"ok": False, "error": str(exc)})
                    return

                self._json(404, {"error": "not found"})

        self.httpd = http.server.ThreadingHTTPServer((host, port), Handler)
        self.httpd.daemon_threads = True

    def start_preflight(self) -> tuple[bool, str]:
        with self.lock:
            if self.running:
                return False, "a demo operation is already running"
            self.running = True
            self.current = ["preflight"]
            self.last_error = ""
        self.demo.auto = True
        self.demo.cancel_event.clear()

        def worker() -> None:
            try:
                with contextlib.redirect_stdout(LogTee(sys.stdout, self.demo)):
                    self.demo._preflight_done = False
                    self.demo.ensure_preflight()
            except Exception as exc:
                self.last_error = str(exc)
                with contextlib.redirect_stdout(LogTee(sys.stdout, self.demo)):
                    self.demo.error(f"preflight failed: {exc}")
            finally:
                with self.lock:
                    self.running = False
                    self.current = []

        threading.Thread(target=worker, name="strata-demo-preflight", daemon=True).start()
        return True, "preflight started"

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
                    self.demo.run_selected(names, final_pause=False)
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
<title>Strata Gateway &amp; Interactive Tour</title>
<style>
  :root {
    color-scheme: dark;
    --bg: #080d1a;
    --surface: #0f1629;
    --surface-2: #151f38;
    --surface-3: #1b2847;
    --border: #253459;
    --border-hi: #3b538c;
    --text: #e2e9ff;
    --muted: #8fa1cc;
    --accent: #66b3ff;
    --accent-bg: #17345e;
    --green: #3ddc97;
    --green-bg: #113a2d;
    --amber: #f5b942;
    --amber-bg: #3d2e11;
    --red: #ff7b7b;
    --red-bg: #47181d;
    --purple: #b892ff;
    --purple-bg: #2c1e52;
    --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font: 13.5px/1.5 ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif;
    background: var(--bg);
    color: var(--text);
  }
  a { color: var(--accent); text-decoration: none; }
  a:hover { text-decoration: underline; }
  code { font-family: var(--mono); font-size: 12px; background: var(--surface-3); padding: 1px 5px; border-radius: 4px; }

  /* Header & Nav */
  header {
    position: sticky; top: 0; z-index: 20;
    background: rgba(11, 17, 34, 0.96);
    backdrop-filter: blur(8px);
    border-bottom: 1px solid var(--border);
    padding: 12px 20px;
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px;
  }
  .brand { display: flex; align-items: center; gap: 12px; }
  .brand-mark {
    width: 34px; height: 34px; border-radius: 9px;
    background: linear-gradient(135deg, #2563eb, #7c3aed);
    display: grid; place-items: center; font-weight: 800; font-size: 16px; color: #fff;
    box-shadow: 0 2px 12px rgba(64, 120, 255, 0.35);
  }
  .brand h1 { margin: 0; font-size: 17px; letter-spacing: -0.01em; }
  .brand p { margin: 0; font-size: 12px; color: var(--muted); }
  .nav-tabs { display: flex; gap: 6px; background: var(--surface); padding: 4px; border-radius: 10px; border: 1px solid var(--border); }
  .tab-btn {
    background: transparent; border: none; color: var(--muted);
    padding: 6px 14px; border-radius: 7px; font-weight: 600; cursor: pointer; font-size: 13px;
  }
  .tab-btn.active { background: var(--accent-bg); color: #fff; }
  .tab-btn:hover:not(.active) { color: var(--text); background: var(--surface-2); }
  .header-meta { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }

  /* Pills & Badges */
  .pill {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 600;
    background: var(--surface-2); border: 1px solid var(--border); color: var(--text);
  }
  .dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
  .dot.up, .dot.done { background: var(--green); }
  .dot.degraded, .dot.stopped { background: var(--amber); }
  .dot.offline, .dot.error { background: var(--red); }
  .dot.disabled, .dot.pending { background: #64748b; }
  .dot.running, .dot.queued { background: var(--purple); }

  .badge {
    display: inline-block; border-radius: 999px; padding: 1px 8px;
    font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.02em;
  }
  .badge.pending { background: #1e293b; color: #94a3b8; }
  .badge.queued { background: #26254a; color: #c4b5fd; }
  .badge.running { background: var(--purple-bg); color: #ddd6fe; }
  .badge.done, .badge.up { background: var(--green-bg); color: #9df2ce; }
  .badge.error, .badge.offline { background: var(--red-bg); color: #ffb3b3; }
  .badge.stopped, .badge.degraded { background: var(--amber-bg); color: #fde68a; }
  .badge.disabled { background: #1e293b; color: #94a3b8; }
  .badge.ro { background: #122a40; color: #7dd3fc; }
  .badge.rw { background: #332214; color: #fdba74; }

  /* Buttons & Inputs */
  button {
    background: var(--surface-3); color: var(--text);
    border: 1px solid var(--border-hi); border-radius: 8px;
    padding: 6px 12px; cursor: pointer; font-weight: 600; font-size: 12.5px;
    transition: background .12s, border-color .12s;
  }
  button:hover:not(:disabled) { background: #243661; }
  button:disabled { opacity: 0.45; cursor: not-allowed; }
  button.primary { background: #1a4780; border-color: #3b82f6; color: #fff; }
  button.primary:hover:not(:disabled) { background: #22599e; }
  button.run { background: #144437; border-color: #2b8a6d; color: #d1fae5; }
  button.run:hover:not(:disabled) { background: #195948; }
  button.all { background: #3b2461; border-color: #7c4dcc; color: #ede9fe; }
  button.all:hover:not(:disabled) { background: #4c2f7d; }
  button.stop { background: #6b1d24; border-color: #dc2626; color: #fee2e2; }
  button.stop:hover:not(:disabled) { background: #88242d; }
  button.cleanup { background: #472125; border-color: #9f3e43; color: #fecaca; }
  button.sm { padding: 4px 9px; font-size: 11.5px; border-radius: 6px; }
  button.ghost { background: transparent; border-color: var(--border); color: var(--muted); }
  button.ghost:hover:not(:disabled) { color: var(--text); background: var(--surface-2); }

  input[type="text"], input[type="search"] {
    background: var(--bg); color: var(--text);
    border: 1px solid var(--border); border-radius: 8px;
    padding: 6px 10px; font-size: 13px; outline: none;
  }
  input[type="text"]:focus, input[type="search"]:focus { border-color: var(--accent); }

  /* Layout */
  .container { max-width: 1520px; margin: 0 auto; padding: 16px 20px 36px; }
  .hidden { display: none !important; }
  .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 14px; }
  .grid-3 { display: grid; grid-template-columns: repeat(auto-fill, minmax(295px, 1fr)); gap: 12px; }
  .card {
    background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 14px;
  }
  .card h2, .card h3 { margin: 0 0 8px; font-size: 15px; display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .muted { color: var(--muted); }
  .hint { color: var(--muted); font-size: 12px; }
  .section-head {
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
    margin: 20px 0 10px; flex-wrap: wrap;
  }
  .section-head h2 { margin: 0; font-size: 15.5px; }

  /* Launchpad Cards */
  .svc-card {
    background: var(--surface); border: 1px solid var(--border); border-radius: 11px; padding: 13px;
    display: flex; flex-direction: column; justify-content: space-between; gap: 10px;
  }
  .svc-card:hover { border-color: var(--border-hi); }
  .svc-top { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }
  .svc-title { font-weight: 700; font-size: 14px; }
  .svc-plane { font-size: 11px; color: var(--purple); font-weight: 600; text-transform: uppercase; letter-spacing: .04em; }
  .svc-desc { font-size: 12.5px; color: var(--muted); margin: 4px 0; }
  .svc-meta { font-size: 11.5px; color: var(--muted); font-family: var(--mono); word-break: break-all; }
  .svc-actions { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }

  .module-chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
  .chip {
    font-size: 11.5px; padding: 2px 8px; border-radius: 6px;
    border: 1px solid var(--border); background: var(--surface-2); color: var(--muted);
  }
  .chip.on { border-color: #21614b; background: var(--green-bg); color: #9df2ce; }

  .cred-row {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 7px 0; border-bottom: 1px solid rgba(37, 52, 89, 0.55); flex-wrap: wrap;
  }
  .cred-row:last-child { border-bottom: none; }
  .cred-val { font-family: var(--mono); font-size: 12px; color: #fde68a; background: var(--bg); padding: 2px 7px; border-radius: 5px; border: 1px solid var(--border); max-width: 240px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

  /* Tour Layout */
  .tour-toolbar {
    background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 12px;
    margin-bottom: 14px; display: flex; flex-direction: column; gap: 10px;
  }
  .toolbar-row { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
  .btn-group { display: flex; gap: 7px; flex-wrap: wrap; align-items: center; }
  .toggles { display: flex; gap: 12px; flex-wrap: wrap; align-items: center; font-size: 12.5px; color: var(--muted); }
  .toggles label { display: inline-flex; align-items: center; gap: 5px; cursor: pointer; }
  .progress-wrap { height: 7px; background: var(--bg); border-radius: 999px; overflow: hidden; border: 1px solid var(--border); }
  .progress-bar { height: 100%; width: 0%; background: linear-gradient(90deg, #2563eb, #10b981); transition: width .25s ease; }

  .tour-split { display: grid; grid-template-columns: minmax(360px, 0.95fr) minmax(440px, 1.3fr); gap: 14px; align-items: start; }
  @media (max-width: 980px) {
    .tour-split { grid-template-columns: 1fr; }
    .inspector { position: static !important; height: auto !important; }
  }
  .filter-bar { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 10px; }
  .filter-pill {
    background: var(--surface); border: 1px solid var(--border); color: var(--muted);
    padding: 4px 10px; border-radius: 999px; font-size: 11.5px; font-weight: 600; cursor: pointer;
  }
  .filter-pill.active { background: var(--accent-bg); border-color: var(--accent); color: #fff; }

  .step-card {
    background: var(--surface); border: 1px solid var(--border); border-radius: 10px;
    padding: 10px 12px; margin-bottom: 8px; cursor: pointer; transition: border-color .12s, background .12s;
  }
  .step-card:hover { border-color: var(--border-hi); }
  .step-card.selected { border-color: var(--accent); background: #131d38; }
  .step-card.is-running { border-color: var(--purple); }
  .step-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }
  .step-left { display: flex; align-items: flex-start; gap: 9px; min-width: 0; }
  .step-title { font-weight: 700; font-size: 13.5px; line-height: 1.35; }
  .step-sub { font-size: 12px; color: var(--muted); margin-top: 2px; }
  .step-foot { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-top: 7px; flex-wrap: wrap; font-size: 11.5px; color: var(--muted); }
  .counts { display: inline-flex; gap: 6px; font-family: var(--mono); font-size: 11px; }
  .c-ok { color: var(--green); }
  .c-warn { color: var(--amber); }
  .c-err { color: var(--red); }

  /* Right Inspector */
  .inspector {
    background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 13px;
    position: sticky; top: 76px; height: calc(100vh - 94px); display: flex; flex-direction: column; gap: 10px;
  }
  .insp-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; border-bottom: 1px solid var(--border); padding-bottom: 9px; }
  .insp-head h2 { margin: 0 0 3px; font-size: 15.5px; }
  .ui-box {
    max-height: 29vh; overflow: auto; background: var(--bg);
    border: 1px solid var(--border); border-radius: 9px; padding: 10px;
  }
  .ui-guide { margin-bottom: 10px; }
  .ui-guide:last-child { margin-bottom: 0; }
  .ui-guide-title { font-weight: 700; font-size: 12.5px; color: var(--purple); margin-bottom: 3px; display: flex; justify-content: space-between; gap: 8px; }
  .chk-item { display: flex; align-items: flex-start; gap: 7px; font-size: 12.5px; color: #c8d5f5; margin: 4px 0; cursor: pointer; }
  .chk-item input { margin-top: 3px; }
  .chk-item.checked span { text-decoration: line-through; color: var(--muted); }

  .term-bar { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
  .term {
    flex: 1; overflow: auto; margin: 0; padding: 10px 12px;
    background: #050914; border: 1px solid var(--border); border-radius: 9px;
    color: #d6e2ff; font: 12px/1.48 var(--mono); white-space: pre-wrap; word-break: break-word;
  }
  .ansi-b { font-weight: 700; }
  .ansi-d { color: #7e8fb8; }
  .ansi-red { color: #ff8585; }
  .ansi-green { color: #4ade80; }
  .ansi-yellow { color: #facc15; }
  .ansi-blue { color: #60a5fa; }
  .ansi-magenta { color: #e879f9; }
  .ansi-cyan { color: #38bdf8; }

  .err-banner {
    background: var(--red-bg); border: 1px solid #8a2c32; color: #fecaca;
    border-radius: 8px; padding: 7px 10px; font-size: 12px; white-space: pre-wrap;
  }
  .err-banner:empty { display: none; }

  /* CLI table */
  .cmd-row {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    padding: 8px 0; border-bottom: 1px solid rgba(37, 52, 89, 0.5); flex-wrap: wrap;
  }
  .cmd-row:last-child { border-bottom: none; }
  .cmd-code {
    font-family: var(--mono); font-size: 12px; color: #bae6fd; background: #060b17;
    border: 1px solid var(--border); border-radius: 6px; padding: 5px 9px; flex: 1; min-width: 240px; overflow-x: auto;
  }

  /* Toast */
  .toast {
    position: fixed; right: 20px; bottom: 20px; z-index: 50;
    background: var(--surface-3); border: 1px solid var(--accent); color: #fff;
    padding: 9px 14px; border-radius: 9px; font-size: 12.5px; font-weight: 600;
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.45); opacity: 0; transform: translateY(8px);
    transition: opacity .18s, transform .18s; pointer-events: none;
  }
  .toast.show { opacity: 1; transform: translateY(0); }
</style>
</head>
<body>
<header>
  <div class="brand">
    <div class="brand-mark">S</div>
    <div>
      <h1>Strata Gateway</h1>
      <p id="hdrSub">Connecting six infrastructure planes · Launchpad, Guided Tour &amp; CLI</p>
    </div>
  </div>
  <nav class="nav-tabs" aria-label="Gateway sections">
    <button class="tab-btn active" id="tabBtn-launchpad" data-keep="1" onclick="switchTab('launchpad')">Launchpad</button>
    <button class="tab-btn" id="tabBtn-tour" data-keep="1" onclick="switchTab('tour')">Guided Tour</button>
    <button class="tab-btn" id="tabBtn-cli" data-keep="1" onclick="switchTab('cli')">CLI &amp; Testing</button>
  </nav>
  <div class="header-meta">
    <span class="pill" id="ctxPill"><span class="dot disabled"></span><span>checking cluster…</span></span>
    <span class="pill" id="runPill"><span class="dot pending"></span><span id="runstate">idle</span></span>
    <button class="sm" data-keep="1" onclick="refreshGateway(true)">Refresh</button>
  </div>
</header>

<div class="container">
  <!-- LAUNCHPAD TAB -->
  <section id="view-launchpad" class="view">
    <div class="grid-2">
      <div class="card">
        <h3>
          <span>Cluster &amp; Modules</span>
          <span class="badge pending" id="clusterBadge">probing</span>
        </h3>
        <div id="clusterSummary" class="hint">Checking kubectl context, pods, and enabled Strata planes…</div>
        <div class="module-chips" id="moduleChips"></div>
      </div>

      <div class="card">
        <h3>
          <span>Local Hostnames (<code>/etc/hosts</code>)</span>
          <span class="badge pending" id="hostsBadge">checking</span>
        </h3>
        <div id="hostsSummary" class="hint">Checking <code>*.strata.local</code> DNS resolution…</div>
        <div style="margin-top:10px; display:flex; gap:8px; flex-wrap:wrap; align-items:center;">
          <button class="sm primary" data-keep="1" id="copyHostsBtn" onclick="copyHostsCmd()">Copy /etc/hosts command</button>
          <span class="hint" id="hostsHint"></span>
        </div>
      </div>
    </div>

    <div class="section-head">
      <h2>Curated Journeys</h2>
      <span class="hint">Pick a focused path or launch the full guided tour</span>
    </div>
    <div class="grid-3" id="presetGrid"></div>

    <div class="section-head">
      <h2>Six-Plane Service Directory</h2>
      <div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap;">
        <input type="search" id="svcSearch" placeholder="Filter services…" oninput="renderLaunchpad()" style="width:200px">
      </div>
    </div>
    <div class="grid-3" id="serviceGrid"></div>

    <div class="section-head">
      <h2>Credentials &amp; API Tokens</h2>
      <span class="hint" id="credGuardHint">Secrets stay masked until revealed</span>
    </div>
    <div class="card" id="credCard"></div>
  </section>

  <!-- GUIDED TOUR TAB -->
  <section id="view-tour" class="view hidden">
    <div class="tour-toolbar">
      <div class="toolbar-row">
        <div class="btn-group">
          <button class="run" id="btnRunSel" onclick="runSelected()">Run selected (<span id="selCount">0</span>)</button>
          <button class="all" id="btnRunAll" onclick="runAll()">Run all steps</button>
          <button class="stop hidden" id="btnStop" data-keep="1" onclick="stopRun()">Stop</button>
          <button id="btnPreflight" onclick="runPreflight()">Preflight</button>
          <button class="cleanup" id="btnCleanup" onclick="cleanup()">Cleanup demo</button>
        </div>
        <div class="toggles">
          <label><input type="checkbox" id="optKeep" onchange="syncOptions()"> Keep demo partition</label>
          <label><input type="checkbox" id="optVerbose" onchange="syncOptions()"> Verbose output</label>
          <label><input type="checkbox" id="optStopErr" onchange="syncOptions()"> Stop on error</label>
          <label><input type="checkbox" id="optChat" onchange="syncOptions()"> Agent chat</label>
        </div>
      </div>
      <div class="toolbar-row">
        <div style="flex:1; min-width:220px;">
          <div class="progress-wrap"><div class="progress-bar" id="tourProgressBar"></div></div>
        </div>
        <span class="hint" id="tourProgressText">0 / 0 done</span>
      </div>
    </div>

    <div class="tour-split">
      <div>
        <div class="toolbar-row" style="margin-bottom:8px;">
          <input type="search" id="stepSearch" placeholder="Search steps (/)…" oninput="renderStepList()" style="flex:1; min-width:180px">
          <div class="btn-group">
            <button class="sm ghost" data-keep="1" onclick="selectVisibleSteps(true)">Select visible</button>
            <button class="sm ghost" data-keep="1" onclick="selectVisibleSteps(false)">Clear</button>
          </div>
        </div>
        <div class="filter-bar" id="planeFilters"></div>
        <div id="steps"></div>
      </div>

      <div class="inspector">
        <div class="insp-head">
          <div>
            <h2 id="inspTitle">Select a step</h2>
            <div class="hint" id="inspMeta"></div>
          </div>
          <div class="btn-group">
            <button class="sm run" id="inspRunBtn" onclick="runInspected()">Run step</button>
          </div>
        </div>
        <div class="hint" id="inspSummary"></div>
        <div class="ui-box" id="inspUi"></div>
        <div class="err-banner" id="err"></div>
        <div class="term-bar">
          <div class="btn-group">
            <button class="sm" data-keep="1" id="logScopeStep" onclick="setLogScope('step')">Step log</button>
            <button class="sm ghost" data-keep="1" id="logScopeAll" onclick="setLogScope('all')">All output</button>
            <label class="hint" style="display:inline-flex;align-items:center;gap:4px;cursor:pointer;">
              <input type="checkbox" id="optFollow" checked onchange="onFollowChange()"> Follow running
            </label>
            <label class="hint" style="display:inline-flex;align-items:center;gap:4px;cursor:pointer;">
              <input type="checkbox" id="optScroll" checked> Auto-scroll
            </label>
          </div>
          <div class="btn-group">
            <input type="search" id="logFilter" placeholder="Filter output…" oninput="renderLog()" style="width:140px;padding:4px 8px;font-size:12px">
            <button class="sm ghost" data-keep="1" onclick="copyLog()">Copy</button>
            <button class="sm ghost" data-keep="1" onclick="clearLog()">Clear</button>
          </div>
        </div>
        <pre class="term" id="log"></pre>
      </div>
    </div>
  </section>

  <!-- CLI & TESTING TAB -->
  <section id="view-cli" class="view hidden">
    <div class="grid-2">
      <div class="card">
        <h3><span>Active Local Port-Forwards</span><span class="badge pending" id="tunnelCountBadge">0 active</span></h3>
        <div id="tunnelsList" class="hint">No active tunnels. Start one from the Launchpad tab.</div>
      </div>
      <div class="card">
        <h3><span>Cluster Lifecycle</span></h3>
        <div id="cliLifecycle"></div>
      </div>
    </div>
    <div class="section-head"><h2>Plane CLIs &amp; Security Tools</h2></div>
    <div class="card" id="cliPlanes"></div>
    <div class="section-head"><h2>Automated E2E &amp; Load Testing</h2></div>
    <div class="card" id="cliTesting"></div>
  </section>
</div>

<div class="toast" id="toast"></div>

<script>
const CHECKS_STORAGE_KEY = 'strata-gateway-checks-v1';
let activeTab = 'launchpad';
let gatewayData = null;
let stepsData = [];
let presetsData = [];
let planesList = [];
let stepStatus = {};
let stepDurations = {};
let stepCounts = {};
let stepErrors = {};
let activeTunnels = {};
let selectedStepKeys = new Set();
let inspectedKey = '';
let activePlane = 'All';
let logScope = 'step';
let rawLogText = '';
let busy = false;
let revealedCreds = {};
let checkedMap = loadCheckedMap();
let renderedStepKeysSig = '';

function loadCheckedMap() {
  try {
    return JSON.parse(localStorage.getItem(CHECKS_STORAGE_KEY) || '{}') || {};
  } catch (_) {
    return {};
  }
}
function saveCheckedMap() {
  try {
    localStorage.setItem(CHECKS_STORAGE_KEY, JSON.stringify(checkedMap));
  } catch (_) {}
}

let toastTimer = null;
function toast(msg) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.classList.add('show');
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove('show'), 2600);
}

async function copyText(txt, label) {
  try {
    await navigator.clipboard.writeText(txt);
    toast('Copied ' + (label || 'to clipboard'));
  } catch (_) {
    toast('Copy failed — select and copy manually');
  }
}

function el(tag, attrs, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === 'class') node.className = v;
    else if (k === 'onclick') node.onclick = v;
    else if (k === 'onchange') node.onchange = v;
    else if (k === 'checked') node.checked = !!v;
    else if (k === 'disabled') node.disabled = !!v;
    else if (k === 'href') node.href = v;
    else if (k === 'target') node.target = v;
    else if (k === 'rel') node.rel = v;
    else if (k === 'type') node.type = v;
    else node.setAttribute(k, v);
  }
  for (const c of children) {
    if (c === null || c === undefined) continue;
    node.appendChild(typeof c === 'string' ? document.createTextNode(c) : c);
  }
  return node;
}

function stripAnsi(str) {
  return String(str || '').replace(/\x1b\[[0-9;]*m/g, '');
}

function escHtml(str) {
  return str.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function renderAnsiHtml(text) {
  const re = /\x1b\[([0-9;]*)m/g;
  let out = '';
  let last = 0;
  let openSpans = 0;
  const codeMap = {
    '1': 'ansi-b',
    '2': 'ansi-d',
    '31': 'ansi-red',
    '32': 'ansi-green',
    '33': 'ansi-yellow',
    '34': 'ansi-blue',
    '35': 'ansi-magenta',
    '36': 'ansi-cyan',
  };
  let m;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) {
      out += escHtml(text.slice(last, m.index));
    }
    const codes = (m[1] || '0').split(';');
    for (const c of codes) {
      if (c === '0' || c === '') {
        while (openSpans > 0) {
          out += '</span>';
          openSpans--;
        }
      } else if (codeMap[c]) {
        out += '<span class="' + codeMap[c] + '">';
        openSpans++;
      }
    }
    last = re.lastIndex;
  }
  if (last < text.length) out += escHtml(text.slice(last));
  while (openSpans > 0) {
    out += '</span>';
    openSpans--;
  }
  return out;
}

function switchTab(tab) {
  activeTab = tab;
  for (const name of ['launchpad', 'tour', 'cli']) {
    document.getElementById('view-' + name).classList.toggle('hidden', name !== tab);
    document.getElementById('tabBtn-' + name).classList.toggle('active', name === tab);
  }
  if (tab === 'tour') {
    renderInspector();
    renderLog();
  }
}

function renderLaunchpad() {
  if (!gatewayData) return;
  const g = gatewayData;

  const ctxPill = document.getElementById('ctxPill');
  ctxPill.innerHTML = '';
  ctxPill.appendChild(el('span', { class: 'dot ' + (g.clusterReachable ? 'up' : 'offline') }));
  ctxPill.appendChild(document.createTextNode((g.context || 'offline') + ' · ns:' + g.namespace));

  const cBadge = document.getElementById('clusterBadge');
  cBadge.className = 'badge ' + (g.clusterReachable ? 'up' : 'offline');
  cBadge.textContent = g.clusterReachable ? ((g.pods.ready || 0) + '/' + (g.pods.total || 0) + ' pods ready') : 'cluster unreachable';

  const cSum = document.getElementById('clusterSummary');
  if (g.clusterReachable) {
    const bad = (g.pods.unhealthy || []).map(p => p.name + ' (' + p.phase + ')').join(', ');
    cSum.textContent = bad ? ('Unhealthy pods: ' + bad) : 'All pods across ' + g.namespace + ' and authentik are healthy.';
  } else {
    cSum.textContent = 'kubectl could not reach a running cluster. Start one with ./bin/strata up or check KUBECONFIG.';
  }

  const chips = document.getElementById('moduleChips');
  chips.innerHTML = '';
  for (const [k, on] of Object.entries(g.modules || {})) {
    chips.appendChild(el('span', { class: 'chip ' + (on ? 'on' : '') }, k.replace(/_/g, '-')));
  }

  const missing = g.missingHosts || [];
  const hBadge = document.getElementById('hostsBadge');
  hBadge.className = 'badge ' + (missing.length === 0 ? 'up' : 'degraded');
  hBadge.textContent = missing.length === 0 ? 'all resolved' : (missing.length + ' missing');
  document.getElementById('hostsSummary').textContent = missing.length === 0
    ? 'All *.strata.local ingress hostnames resolve locally.'
    : 'Unresolved hostnames: ' + missing.slice(0, 5).join(', ') + (missing.length > 5 ? '…' : '') + '. You can still open any UI with a Local Tunnel below.';
  document.getElementById('hostsHint').textContent = missing.length ? 'Run in terminal to enable *.strata.local URLs' : 'Ingress DNS ready';

  // Presets
  const pGrid = document.getElementById('presetGrid');
  pGrid.innerHTML = '';
  for (const p of g.presets || []) {
    const card = el('div', { class: 'svc-card' });
    card.appendChild(el('div', {},
      el('div', { class: 'svc-top' },
        el('div', { class: 'svc-title' }, p.name),
        el('span', { class: 'badge pending' }, p.est || '')
      ),
      el('div', { class: 'svc-desc' }, p.description),
      el('div', { class: 'hint' }, (p.steps || []).length + ' steps: ' + (p.steps || []).slice(0, 5).join(', ') + ((p.steps || []).length > 5 ? '…' : ''))
    ));
    card.appendChild(el('div', { class: 'svc-actions' },
      el('button', { class: 'run sm', onclick: () => launchPreset(p.id) }, 'Start Journey ▶'),
      el('button', { class: 'sm ghost', 'data-keep': '1', onclick: () => previewPreset(p.id) }, 'Select in Tour')
    ));
    pGrid.appendChild(card);
  }

  // Services
  const q = (document.getElementById('svcSearch').value || '').trim().toLowerCase();
  const sGrid = document.getElementById('serviceGrid');
  sGrid.innerHTML = '';
  for (const svc of g.services || []) {
    if (q && !(svc.name + ' ' + svc.plane + ' ' + svc.description + ' ' + svc.url).toLowerCase().includes(q)) continue;
    const tun = activeTunnels[svc.tunnel];
    const tunUrl = tun ? (tun.url + (svc.tunnelPath && !tun.url.endsWith(svc.tunnelPath) ? svc.tunnelPath : '')) : (svc.tunnelUrl || '');
    const card = el('div', { class: 'svc-card' });
    const top = el('div', {},
      el('div', { class: 'svc-top' },
        el('div', {},
          el('div', { class: 'svc-plane' }, svc.plane),
          el('div', { class: 'svc-title' }, svc.name)
        ),
        el('span', { class: 'badge ' + (svc.status || 'disabled') }, svc.status || 'disabled')
      ),
      el('div', { class: 'svc-desc' }, svc.description),
      el('div', { class: 'svc-meta' }, 'Auth: ' + svc.auth + '\nTarget: ' + svc.service)
    );
    const acts = el('div', { class: 'svc-actions' },
      el('a', { href: svc.url, target: '_blank', rel: 'noreferrer' },
        el('button', { class: 'sm primary', type: 'button', 'data-keep': '1' }, 'Open ↗')
      )
    );
    if (tunUrl) {
      acts.appendChild(el('a', { href: tunUrl, target: '_blank', rel: 'noreferrer' },
        el('button', { class: 'sm run', type: 'button', 'data-keep': '1' }, 'Tunnel :' + tun.port + ' ↗')
      ));
      acts.appendChild(el('button', { class: 'sm ghost', onclick: () => toggleTunnel(svc.tunnel, 'stop') }, 'Stop'));
    } else {
      acts.appendChild(el('button', { class: 'sm', onclick: () => toggleTunnel(svc.tunnel, 'start') }, 'Local Tunnel'));
    }
    card.appendChild(top);
    card.appendChild(acts);
    sGrid.appendChild(card);
  }

  // Credentials
  const cCard = document.getElementById('credCard');
  cCard.innerHTML = '';
  document.getElementById('credGuardHint').textContent = g.loopback
    ? 'Secrets stay masked until revealed locally'
    : 'Reveal disabled on non-loopback host; copy kubectl commands instead';
  for (const cred of g.credentials || []) {
    const rev = revealedCreds[cred.id];
    const row = el('div', { class: 'cred-row' });
    row.appendChild(el('div', {},
      el('div', { style: 'font-weight:600;' }, cred.label + ' ', el('span', { class: 'hint' }, '(' + cred.username + ')')),
      el('div', { class: 'hint', style: 'font-family:var(--mono);' }, cred.secretRef)
    ));
    const right = el('div', { class: 'btn-group' });
    if (rev) {
      right.appendChild(el('span', { class: 'cred-val' }, rev.value));
      right.appendChild(el('button', { class: 'sm run', onclick: () => copyText(rev.value, cred.label) }, 'Copy'));
      right.appendChild(el('button', { class: 'sm ghost', onclick: () => { delete revealedCreds[cred.id]; renderLaunchpad(); } }, 'Hide'));
    } else {
      if (g.loopback) {
        right.appendChild(el('button', { class: 'sm', onclick: () => revealCred(cred.id) }, 'Reveal'));
      }
      right.appendChild(el('button', { class: 'sm ghost', onclick: () => copyText(cred.command, 'kubectl command') }, 'Copy CLI'));
    }
    row.appendChild(right);
    cCard.appendChild(row);
  }
}

function renderCliTab() {
  if (!gatewayData) return;
  const cs = gatewayData.cheatsheet || {};
  const renderList = (id, items) => {
    const box = document.getElementById(id);
    box.innerHTML = '';
    for (const item of items || []) {
      box.appendChild(el('div', { class: 'cmd-row' },
        el('div', { style: 'min-width:190px;font-weight:600;font-size:12.5px;' }, item.label),
        el('div', { class: 'cmd-code' }, item.cmd),
        el('button', { class: 'sm ghost', onclick: () => copyText(item.cmd, item.label) }, 'Copy')
      ));
    }
  };
  renderList('cliLifecycle', cs.lifecycle);
  renderList('cliPlanes', cs.planes);
  renderList('cliTesting', cs.testing);

  const tList = document.getElementById('tunnelsList');
  const entries = Object.values(activeTunnels || {});
  document.getElementById('tunnelCountBadge').textContent = entries.length + ' active';
  document.getElementById('tunnelCountBadge').className = 'badge ' + (entries.length ? 'up' : 'pending');
  tList.innerHTML = '';
  if (!entries.length) {
    tList.textContent = 'No active tunnels. Start one from any service card in the Launchpad.';
    return;
  }
  for (const t of entries) {
    tList.appendChild(el('div', { class: 'cmd-row' },
      el('div', { style: 'font-weight:600;' }, t.service),
      el('a', { href: t.url, target: '_blank', rel: 'noreferrer', style: 'font-family:var(--mono);font-size:12px;' }, t.url),
      el('button', { class: 'sm cleanup', onclick: () => toggleTunnel(t.service, 'stop') }, 'Stop')
    ));
  }
}

function renderPlaneFilters() {
  const bar = document.getElementById('planeFilters');
  bar.innerHTML = '';
  const allPlanes = ['All', ...planesList];
  for (const p of allPlanes) {
    const btn = el('button', {
      class: 'filter-pill ' + (activePlane === p ? 'active' : ''),
      'data-keep': '1',
      onclick: () => { activePlane = p; renderedStepKeysSig = ''; renderStepList(); renderPlaneFilters(); }
    }, p);
    bar.appendChild(btn);
  }
}

function visibleSteps() {
  const q = (document.getElementById('stepSearch').value || '').trim().toLowerCase();
  return stepsData.filter(s => {
    if (activePlane !== 'All' && s.plane !== activePlane) return false;
    if (q && !(s.key + ' ' + s.title + ' ' + s.summary + ' ' + (s.tags || []).join(' ')).toLowerCase().includes(q)) return false;
    return true;
  });
}

function updateSelectedCount() {
  document.getElementById('selCount').textContent = String(selectedStepKeys.size);
  document.getElementById('btnRunSel').disabled = busy || selectedStepKeys.size === 0;
}

function renderStepList() {
  const list = visibleSteps();
  const sig = list.map(s => s.key).join(',');
  const root = document.getElementById('steps');
  if (sig !== renderedStepKeysSig) {
    root.innerHTML = '';
    renderedStepKeysSig = sig;
    for (const s of list) {
      const cb = el('input', {
        type: 'checkbox',
        checked: selectedStepKeys.has(s.key),
        onclick: (ev) => ev.stopPropagation(),
        onchange: (ev) => {
          if (ev.target.checked) selectedStepKeys.add(s.key);
          else selectedStepKeys.delete(s.key);
          updateSelectedCount();
        }
      });
      cb.dataset.stepCb = s.key;
      const runBtn = el('button', {
        class: 'sm run',
        onclick: (ev) => { ev.stopPropagation(); runSteps([s.key]); }
      }, '▶');
      runBtn.dataset.stepRun = s.key;

      const card = el('div', {
        class: 'step-card',
        onclick: () => { inspectedKey = s.key; document.getElementById('optFollow').checked = false; renderStepList(); renderInspector(); fetchLog(); }
      },
        el('div', { class: 'step-head' },
          el('div', { class: 'step-left' },
            cb,
            el('div', {},
              el('div', { class: 'step-title' }, s.index + '. ' + s.title),
              el('div', { class: 'step-sub' }, s.summary)
            )
          ),
          runBtn
        ),
        el('div', { class: 'step-foot' },
          el('div', { style: 'display:flex;gap:5px;align-items:center;flex-wrap:wrap;' },
            el('span', { class: 'badge ' + (s.mutates ? 'rw' : 'ro') }, s.mutates ? 'writes demo' : 'read-only'),
            el('span', { class: 'badge pending', 'data-step-badge': s.key }, 'pending'),
            el('span', { class: 'hint' }, s.plane + ' · ~' + s.estSeconds + 's')
          ),
          el('div', { class: 'counts', 'data-step-counts': s.key })
        )
      );
      card.dataset.stepCard = s.key;
      root.appendChild(card);
    }
  }
  updateStepCardsInPlace();
}

function updateStepCardsInPlace() {
  for (const s of stepsData) {
    const card = document.querySelector('[data-step-card="' + s.key + '"]');
    if (!card) continue;
    const st = stepStatus[s.key] || s.status || 'pending';
    card.classList.toggle('selected', s.key === inspectedKey);
    card.classList.toggle('is-running', st === 'running');
    const cb = card.querySelector('[data-step-cb]');
    if (cb) cb.checked = selectedStepKeys.has(s.key);
    const badge = card.querySelector('[data-step-badge]');
    if (badge) {
      badge.className = 'badge ' + st;
      badge.textContent = st;
    }
    const runBtn = card.querySelector('[data-step-run]');
    if (runBtn) runBtn.disabled = busy;
    const cBox = card.querySelector('[data-step-counts]');
    if (cBox) {
      cBox.innerHTML = '';
      const dur = stepDurations[s.key];
      const cnt = stepCounts[s.key] || { ok: 0, warn: 0, error: 0 };
      if (dur !== undefined) cBox.appendChild(el('span', {}, dur + 's'));
      if (cnt.ok) cBox.appendChild(el('span', { class: 'c-ok' }, '✓' + cnt.ok));
      if (cnt.warn) cBox.appendChild(el('span', { class: 'c-warn' }, '!' + cnt.warn));
      if (cnt.error) cBox.appendChild(el('span', { class: 'c-err' }, '✗' + cnt.error));
    }
  }
  const doneCount = stepsData.filter(s => (stepStatus[s.key] || s.status) === 'done').length;
  const total = stepsData.length || 1;
  document.getElementById('tourProgressBar').style.width = Math.round((doneCount / total) * 100) + '%';
  document.getElementById('tourProgressText').textContent = doneCount + ' / ' + stepsData.length + ' done';
  updateSelectedCount();
}

function renderInspector() {
  const s = stepsData.find(x => x.key === inspectedKey) || stepsData[0];
  if (!s) return;
  inspectedKey = s.key;
  const st = stepStatus[s.key] || s.status || 'pending';
  document.getElementById('inspTitle').textContent = s.index + '. ' + s.title;
  const metaParts = [s.key, s.plane, s.mutates ? 'writes ephemeral demo state' : 'read-only', '~' + s.estSeconds + 's', 'status: ' + st];
  if ((s.requires || []).length) metaParts.push('requires: ' + s.requires.join(', '));
  document.getElementById('inspMeta').textContent = metaParts.join(' · ');
  document.getElementById('inspSummary').textContent = s.summary;
  document.getElementById('inspRunBtn').disabled = busy;

  const uiBox = document.getElementById('inspUi');
  uiBox.innerHTML = '';
  const guides = s.ui || [];
  if (!guides.length) {
    uiBox.appendChild(el('div', { class: 'hint' }, 'No UI checks defined for this step.'));
  } else {
    for (let gi = 0; gi < guides.length; gi++) {
      const g = guides[gi];
      const box = el('div', { class: 'ui-guide' });
      const totalC = (g.checks || []).length;
      let doneC = 0;
      (g.checks || []).forEach((_, ci) => { if (checkedMap[s.key + ':' + gi + ':' + ci]) doneC++; });
      box.appendChild(el('div', { class: 'ui-guide-title' },
        el('span', {}, g.title || 'Check in UI'),
        el('span', { class: 'hint' }, doneC + '/' + totalC + ' verified')
      ));
      box.appendChild(el('div', { style: 'margin-bottom:4px;' },
        el('a', { href: g.url, target: '_blank', rel: 'noreferrer' }, g.url + ' ↗')
      ));
      (g.checks || []).forEach((txt, ci) => {
        const cid = s.key + ':' + gi + ':' + ci;
        const isChk = !!checkedMap[cid];
        const lbl = el('label', { class: 'chk-item' + (isChk ? ' checked' : '') },
          el('input', {
            type: 'checkbox',
            checked: isChk,
            onchange: (ev) => {
              checkedMap[cid] = ev.target.checked;
              saveCheckedMap();
              renderInspector();
            }
          }),
          el('span', {}, txt)
        );
        box.appendChild(lbl);
      });
      uiBox.appendChild(box);
    }
  }
}

function setLogScope(scope) {
  logScope = scope;
  document.getElementById('logScopeStep').className = scope === 'step' ? 'sm' : 'sm ghost';
  document.getElementById('logScopeAll').className = scope === 'all' ? 'sm' : 'sm ghost';
  fetchLog();
}

function renderLog() {
  const pre = document.getElementById('log');
  const needle = (document.getElementById('logFilter').value || '').trim().toLowerCase();
  let txt = rawLogText || '';
  if (needle) {
    txt = txt.split('\n').filter(line => stripAnsi(line).toLowerCase().includes(needle)).join('\n');
  }
  pre.innerHTML = txt ? renderAnsiHtml(txt) : '<span class="ansi-d">No output yet for this view. Click Run step to execute.</span>';
  if (document.getElementById('optScroll').checked) {
    pre.scrollTop = pre.scrollHeight;
  }
}

function onFollowChange() {
  if (document.getElementById('optFollow').checked) refreshStatus();
}

async function fetchLog() {
  const qs = (logScope === 'step' && inspectedKey) ? ('?step=' + encodeURIComponent(inspectedKey)) : '';
  const st = await fetch('/api/status' + qs);
  if (!st.ok) return;
  const s = await st.json();
  rawLogText = s.log || '';
  renderLog();
}

async function refreshGateway(force) {
  try {
    const res = await fetch(force ? '/api/gateway/refresh' : '/api/gateway', {
      method: force ? 'POST' : 'GET',
      headers: force ? { 'Content-Type': 'application/json' } : {},
      body: force ? '{}' : undefined
    });
    if (res.ok) {
      gatewayData = await res.json();
      activeTunnels = gatewayData.tunnels || {};
      applyOptionsUI(gatewayData.options);
      renderLaunchpad();
      renderCliTab();
    }
  } catch (err) {
    toast('Gateway probe error: ' + err);
  }
}

function applyOptionsUI(opts) {
  if (!opts) return;
  document.getElementById('optKeep').checked = !!opts.keep;
  document.getElementById('optVerbose').checked = !!opts.verbose;
  document.getElementById('optStopErr').checked = !!opts.stopOnError;
  document.getElementById('optChat').checked = !!opts.chat;
}

async function loadSteps() {
  const sr = await fetch('/api/steps');
  if (!sr.ok) return;
  const data = await sr.json();
  stepsData = data.steps || [];
  planesList = data.planes || [];
  presetsData = data.presets || [];
  if (!inspectedKey && stepsData.length) inspectedKey = stepsData[0].key;
  renderPlaneFilters();
  renderStepList();
  renderInspector();
}

async function refreshStatus() {
  try {
    const follow = document.getElementById('optFollow').checked;
    const qs = (logScope === 'step' && inspectedKey) ? ('?step=' + encodeURIComponent(inspectedKey)) : '';
    const st = await fetch('/api/status' + qs);
    if (!st.ok) return;
    const s = await st.json();
    stepStatus = s.stepStatus || {};
    stepDurations = s.stepDurations || {};
    stepCounts = s.stepCounts || {};
    stepErrors = s.stepErrors || {};
    activeTunnels = s.tunnels || {};
    busy = !!s.running;

    if (follow && s.currentStep && s.currentStep !== inspectedKey) {
      inspectedKey = s.currentStep;
      renderInspector();
      const qs2 = '?step=' + encodeURIComponent(inspectedKey);
      const st2 = await fetch('/api/status' + qs2);
      if (st2.ok) {
        const s2 = await st2.json();
        rawLogText = s2.log || '';
      }
    } else {
      rawLogText = s.log || '';
    }

    const runPill = document.getElementById('runPill');
    runPill.querySelector('.dot').className = 'dot ' + (busy ? 'running' : 'pending');
    document.getElementById('runstate').textContent = busy ? ('running: ' + (s.current || []).join(', ')) : 'idle';
    document.getElementById('btnStop').classList.toggle('hidden', !busy);
    document.getElementById('btnRunAll').disabled = busy;
    document.getElementById('btnPreflight').disabled = busy;
    document.getElementById('btnCleanup').disabled = busy;
    document.getElementById('err').textContent = s.error || (stepErrors[inspectedKey] || '');
    applyOptionsUI(s.options);
    updateStepCardsInPlace();
    renderInspector();
    renderLog();
    if (activeTab === 'launchpad') renderLaunchpad();
    if (activeTab === 'cli') renderCliTab();
  } catch (err) {
    document.getElementById('err').textContent = String(err);
  }
}

async function post(path, body) {
  const res = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {})
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) toast(data.message || data.error || ('HTTP ' + res.status));
  return { ok: res.ok, data };
}

function getSelectedOptions() {
  return {
    keep: document.getElementById('optKeep').checked,
    verbose: document.getElementById('optVerbose').checked,
    stopOnError: document.getElementById('optStopErr').checked,
    chat: document.getElementById('optChat').checked
  };
}

async function syncOptions() {
  await post('/api/options', getSelectedOptions());
  toast('Run options updated');
}

async function runSteps(names) {
  const r = await post('/api/run', { steps: names, ...getSelectedOptions() });
  if (r.ok) {
    inspectedKey = names[0];
    document.getElementById('optFollow').checked = true;
    switchTab('tour');
    await refreshStatus();
  }
}
function runSelected() {
  const ordered = stepsData.map(s => s.key).filter(k => selectedStepKeys.has(k));
  if (ordered.length) runSteps(ordered);
}
function runInspected() {
  if (inspectedKey) runSteps([inspectedKey]);
}
async function runAll() {
  const r = await post('/api/run', { all: true, ...getSelectedOptions() });
  if (r.ok) {
    document.getElementById('optFollow').checked = true;
    switchTab('tour');
    await refreshStatus();
  }
}
async function launchPreset(presetId) {
  const p = (gatewayData && gatewayData.presets || []).find(x => x.id === presetId);
  if (p) selectedStepKeys = new Set(p.steps || []);
  const r = await post('/api/run', { preset: presetId, ...getSelectedOptions() });
  if (r.ok) {
    if (p && (p.steps || []).length) inspectedKey = p.steps[0];
    document.getElementById('optFollow').checked = true;
    switchTab('tour');
    renderStepList();
    await refreshStatus();
  }
}
function previewPreset(presetId) {
  const p = (gatewayData && gatewayData.presets || []).find(x => x.id === presetId);
  if (!p) return;
  selectedStepKeys = new Set(p.steps || []);
  if ((p.steps || []).length) inspectedKey = p.steps[0];
  switchTab('tour');
  renderStepList();
  renderInspector();
  toast('Selected ' + p.name + ' (' + selectedStepKeys.size + ' steps)');
}
function selectVisibleSteps(flag) {
  for (const s of visibleSteps()) {
    if (flag) selectedStepKeys.add(s.key);
    else selectedStepKeys.delete(s.key);
  }
  updateStepCardsInPlace();
}
async function stopRun() {
  const r = await post('/api/stop', {});
  if (r.ok) toast('Stopping current step…');
}
async function runPreflight() {
  const r = await post('/api/preflight', {});
  if (r.ok) {
    toast('Preflight started');
    setLogScope('all');
  }
}
async function cleanup() {
  await runSteps(['cleanup']);
}
async function clearLog() {
  await post('/api/log/clear', { step: logScope === 'step' ? inspectedKey : '' });
  rawLogText = '';
  renderLog();
}
function copyLog() {
  copyText(stripAnsi(rawLogText), 'terminal output');
}
function copyHostsCmd() {
  if (gatewayData && gatewayData.hostsCommand) copyText(gatewayData.hostsCommand, '/etc/hosts command');
}
async function toggleTunnel(service, action) {
  toast((action === 'stop' ? 'Stopping ' : 'Starting ') + service + ' tunnel…');
  const r = await post('/api/tunnel', { service, action });
  if (r.ok) {
    activeTunnels = r.data.tunnels || {};
    renderLaunchpad();
    renderCliTab();
    toast(action === 'stop' ? ('Stopped ' + service + ' tunnel') : ('Tunnel ready: ' + r.data.tunnel.url));
  }
}
async function revealCred(id) {
  const r = await post('/api/credentials/reveal', { id });
  if (r.ok) {
    revealedCreds[id] = r.data;
    renderLaunchpad();
  }
}

document.addEventListener('keydown', (ev) => {
  if (ev.key === '/' && activeTab === 'tour' && document.activeElement.tagName !== 'INPUT') {
    ev.preventDefault();
    document.getElementById('stepSearch').focus();
  }
});

(async function init() {
  await Promise.all([loadSteps(), refreshGateway(false)]);
  await refreshStatus();
  setInterval(refreshStatus, 1200);
  setInterval(() => { if (activeTab === 'launchpad') refreshGateway(false); }, 15000);
})();
</script>
</body>
</html>
"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Strata Gateway & guided interactive feature tour.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--namespace", default="strata", help="release namespace (default: strata)")
    parser.add_argument("--secret-name", default="strata-secrets", help="shared Secret name")
    parser.add_argument("--all", action="store_true", help="run every feature step")
    parser.add_argument(
        "--preset",
        choices=list(PRESETS.keys()),
        help="run a curated journey preset (e.g. quick, sre, security, capacity, readonly)",
    )
    parser.add_argument(
        "--step",
        action="append",
        choices=[s.key for s in STEP_SPECS],
        help="run only this step (repeatable)",
    )
    parser.add_argument("--list", action="store_true", help="list steps and presets and exit")
    parser.add_argument(
        "--gateway",
        "--urls",
        action="store_true",
        dest="gateway",
        help="print Strata plane URLs, cluster status, and /etc/hosts diagnostics and exit",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="check cluster, module, and /etc/hosts readiness and exit (0 if reachable)",
    )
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
        help="start the interactive browser Gateway (default when no step is selected)",
    )
    parser.add_argument(
        "--cli",
        action="store_true",
        help="use the terminal menu instead of the web Gateway",
    )
    parser.add_argument("--host", default="127.0.0.1", help="web dashboard bind address")
    parser.add_argument("--port", type=int, default=19099, help="web dashboard port")
    parser.add_argument("--no-open", action="store_true", help="do not open a browser automatically")
    return parser.parse_args()


def print_step_list() -> None:
    print(f"{Color.BOLD}Strata Gateway — Tour Steps ({len(STEP_SPECS)}){Color.RESET}\n")
    idx_by_key = {s.key: i for i, s in enumerate(STEP_SPECS, 1)}
    for plane in PLANES:
        group = [s for s in STEP_SPECS if s.plane == plane]
        if not group:
            continue
        print(f"{Color.CYAN}{Color.BOLD}{plane}{Color.RESET}")
        for spec in group:
            mode = f"{Color.GREEN}RO{Color.RESET}" if not spec.mutates else f"{Color.YELLOW}RW{Color.RESET}"
            print(
                f"  {idx_by_key[spec.key]:2d}. {spec.key:12} [{mode}] ~{spec.est_seconds:3d}s  {spec.title}"
            )
        print()
    print(f"{Color.BOLD}Curated Presets (--preset <name>):{Color.RESET}")
    for pid, p in PRESETS.items():
        print(f"  {pid:10} ({p['est']:>6}, {len(p['steps']):2d} steps)  {p['description']}")
    print("\nUse --step <key> (repeatable), --preset <name>, --gateway, or --all.")


def print_gateway_summary(demo: StrataDemo, *, check_mode: bool = False) -> bool:
    gw = demo.probe_gateway(force=True)
    reachable = bool(gw.get("clusterReachable"))
    pods = gw.get("pods") or {}
    print(f"\n{Color.BOLD}{Color.CYAN}Strata Gateway Summary{Color.RESET}")
    print(f"  Context:    {gw.get('context')}")
    print(f"  Namespace:  {gw.get('namespace')}")
    status_str = (
        f"{Color.GREEN}reachable ({pods.get('ready', 0)}/{pods.get('total', 0)} pods ready){Color.RESET}"
        if reachable
        else f"{Color.RED}unreachable{Color.RESET}"
    )
    print(f"  Cluster:    {status_str}")
    missing = gw.get("missingHosts") or []
    if missing:
        print(f"  /etc/hosts: {Color.YELLOW}{len(missing)} *.strata.local host(s) missing{Color.RESET}")
    else:
        print(f"  /etc/hosts: {Color.GREEN}all {len(STRATA_INGRESS_HOSTS)} hostnames resolved{Color.RESET}")

    print(f"\n{Color.BOLD}Six-Plane UIs & APIs:{Color.RESET}")
    for svc in gw.get("services") or []:
        st = svc.get("status", "disabled")
        color = Color.GREEN if st == "up" else (Color.YELLOW if st == "degraded" else Color.DIM)
        print(f"  [{color}{st:8}{Color.RESET}] {svc['name']:22} {svc['url']:38} ({svc['auth']})")

    print(f"\n{Color.BOLD}Credentials:{Color.RESET}")
    for cred in demo.credentials_meta():
        print(f"  {cred['label']:34} {Color.DIM}{cred['command']}{Color.RESET}")

    if missing and not check_mode:
        print(f"\n{Color.BOLD}Add missing hostnames to /etc/hosts:{Color.RESET}")
        print(f"  {gw.get('hostsCommand')}")

    if check_mode:
        unhealthy = pods.get("unhealthy") or []
        if unhealthy:
            print(f"\n{Color.YELLOW}Unhealthy pods:{Color.RESET}")
            for p in unhealthy:
                print(f"  - {p['namespace']}/{p['name']} ({p['phase']})")
    return reachable


def parse_cli_selection(choice: str) -> tuple[str, list[str]]:
    raw = choice.strip().lower()
    if raw in ("q", "quit", ""):
        return "quit", []
    if raw in ("g", "gateway", "urls"):
        return "gateway", []
    if raw in ("c", "cleanup"):
        return "run", ["cleanup"]
    if raw in ("a", "all"):
        return "run", [s.key for s in STEP_SPECS]
    if raw.startswith(("p ", "preset ")):
        pname = raw.split(None, 1)[1].strip()
        if pname in PRESETS:
            return "run", list(PRESETS[pname]["steps"])
        return "invalid", []

    tokens = [t.strip() for t in raw.split(",") if t.strip()]
    selected: list[str] = []
    for tok in tokens:
        if tok in STEP_SPEC_BY_KEY:
            if tok not in selected:
                selected.append(tok)
            continue
        try:
            idx = int(tok) - 1
            if 0 <= idx < len(STEP_SPECS):
                key = STEP_SPECS[idx].key
                if key not in selected:
                    selected.append(key)
                continue
        except ValueError:
            pass
        return "invalid", []
    return ("run", selected) if selected else ("invalid", [])


def main() -> int:
    args = parse_args()
    if args.no_color:
        Color.enabled = False
        for name in ("RESET", "BOLD", "DIM", "RED", "GREEN", "YELLOW", "BLUE", "MAGENTA", "CYAN"):
            setattr(Color, name, "")

    if args.list:
        print_step_list()
        return 0

    if not args.all and not args.step and not args.preset and not args.cli and not args.web and not args.gateway and not args.check:
        args.web = True

    demo = StrataDemo(args)
    try:
        if args.gateway or args.check:
            ok = print_gateway_summary(demo, check_mode=args.check)
            return 0 if (not args.check or ok) else 1

        if args.web and not args.all and not args.step and not args.preset:
            server = DemoWebServer(demo, args.host, args.port)
            url = f"http://{args.host}:{args.port}/"
            print(f"{Color.BOLD}{Color.CYAN}Strata Gateway dashboard:{Color.RESET} {url}")
            print(f"Namespace: {args.namespace} · Secret: {args.secret_name}")
            print("Tip: use Launchpad to open any UI/tunnel, or switch to Guided Tour.")
            print("CLI alternatives: --gateway | --check | --cli | --preset quick | --list")
            print("Press Ctrl+C to stop.")
            if not args.no_open:
                try:
                    webbrowser.open(url)
                except Exception:
                    pass
            server.serve_forever()
            return 0

        demo.ensure_preflight()
        if args.all:
            selected = [s.key for s in STEP_SPECS]
            demo.run_selected(selected)
            return 0
        if args.preset:
            demo.run_selected(list(PRESETS[args.preset]["steps"]))
            return 0
        if args.step:
            demo.run_selected(args.step)
            return 0

        # Terminal menu: keep the session alive after every step and return
        # to the menu until the user explicitly quits.
        idx_by_key = {s.key: i for i, s in enumerate(STEP_SPECS, 1)}
        status_sym = {
            "pending": f"{Color.DIM}·{Color.RESET}",
            "queued": f"{Color.DIM}…{Color.RESET}",
            "running": f"{Color.CYAN}▶{Color.RESET}",
            "done": f"{Color.GREEN}✓{Color.RESET}",
            "error": f"{Color.RED}✗{Color.RESET}",
            "stopped": f"{Color.YELLOW}!{Color.RESET}",
        }
        while True:
            print(f"\n{Color.BOLD}Strata Gateway — Select feature(s):{Color.RESET}")
            for plane in PLANES:
                group = [s for s in STEP_SPECS if s.plane == plane]
                if not group:
                    continue
                print(f"  {Color.CYAN}{plane}{Color.RESET}")
                for s in group:
                    sym = status_sym.get(demo.step_states.get(s.key, "pending"), "·")
                    print(f"    {idx_by_key[s.key]:2d}. [{sym}] {s.key:12} {s.title}")
            print(
                f"\n  Presets: {', '.join(PRESETS)}  (run with: p <name>)"
            )
            print("  Commands: [1-24 | key | 1,3,5]  p <preset>  g (gateway URLs)  c (cleanup)  a (all)  q (quit)")
            try:
                choice = input(f"\nChoice [1-{len(STEP_SPECS)}/p <preset>/g/c/a/q]: ")
            except EOFError:
                break
            action, selected = parse_cli_selection(choice)
            if action == "quit":
                break
            if action == "gateway":
                print_gateway_summary(demo)
                continue
            if action == "invalid":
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
