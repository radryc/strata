#!/usr/bin/env python3
"""Unit and smoke tests for scripts/strata-demo.py."""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

SCRIPT_PATH = Path(__file__).resolve().parent / "strata-demo.py"


def load_module():
    spec = importlib.util.spec_from_file_location("strata_demo", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    import sys

    sys.modules["strata_demo"] = mod
    spec.loader.exec_module(mod)
    return mod


sd = load_module()


def make_args(**overrides):
    ns = sd.argparse.Namespace(
        namespace="strata",
        secret_name="strata-secrets",
        all=False,
        preset=None,
        step=None,
        list=False,
        gateway=False,
        check=False,
        yes=True,
        keep=False,
        auto_cleanup=False,
        stop_on_error=False,
        verbose=False,
        chat=False,
        no_color=True,
        web=False,
        cli=False,
        host="127.0.0.1",
        port=0,
        no_open=True,
    )
    for k, v in overrides.items():
        setattr(ns, k, v)
    return ns


class RegistryAndInitTests(unittest.TestCase):
    def test_step_specs_and_presets_consistent(self) -> None:
        self.assertEqual(len(sd.STEP_SPECS), 24)
        keys = [s.key for s in sd.STEP_SPECS]
        self.assertEqual(len(keys), len(set(keys)), "duplicate step keys")
        self.assertEqual([k for k, _, _ in sd.StrataDemo.STEPS], keys)

        demo = sd.StrataDemo(make_args())
        try:
            for spec in sd.STEP_SPECS:
                self.assertIn(spec.plane, sd.PLANES)
                self.assertTrue(hasattr(demo, spec.method), f"missing method {spec.method}")
                self.assertTrue(callable(getattr(demo, spec.method)))
                ui = demo.ui_checks_for(spec.key)
                self.assertTrue(ui, f"expected non-empty ui_checks_for({spec.key})")
                for entry in ui:
                    self.assertIn("title", entry)
                    self.assertIn("url", entry)
                    self.assertTrue(entry.get("checks"))

            for pid, preset in sd.PRESETS.items():
                self.assertEqual(preset["id"], pid)
                self.assertTrue(preset["steps"])
                for skey in preset["steps"]:
                    self.assertIn(skey, sd.STEP_SPEC_BY_KEY)
        finally:
            demo.cleanup()

    def test_lazy_binary_resolution_and_unique_ports(self) -> None:
        # PORTS definition has no duplicates
        self.assertEqual(len(sd.PORTS.values()), len(set(sd.PORTS.values())))
        self.assertNotEqual(sd.PORTS["demo-service"], sd.PORTS["atlas-gateway"])

        with mock.patch.object(sd, "which_or_build", side_effect=AssertionError("should not build eagerly")):
            demo = sd.StrataDemo(make_args())
        try:
            self.assertEqual(len(demo.ports.values()), len(set(demo.ports.values())))
            self.assertNotIn(demo.demo_external_port, demo.ports.values())
        finally:
            demo.cleanup()


class CancellationTests(unittest.TestCase):
    def test_wait_for_respects_cancel_event(self) -> None:
        demo = sd.StrataDemo(make_args())
        try:
            demo.cancel_event.set()
            with self.assertRaises(sd.StepCancelled):
                demo.wait_for("never", lambda: False, timeout=10, interval=1.0)
        finally:
            demo.cleanup()

    def test_run_aborts_subprocess_on_cancel(self) -> None:
        demo = sd.StrataDemo(make_args())
        try:
            timer = threading.Timer(0.25, demo.request_cancel)
            timer.start()
            try:
                with self.assertRaises(sd.StepCancelled):
                    demo.run(["python3", "-c", "import time; time.sleep(10)"], show_output=False)
            finally:
                timer.cancel()
        finally:
            demo.cleanup()

    def test_run_selected_resets_remaining_queued_on_cancel(self) -> None:
        demo = sd.StrataDemo(make_args())
        try:
            def cancel_step():
                demo.request_cancel()
                demo.pause("should cancel")

            with mock.patch.object(demo, "step_overview", side_effect=cancel_step):
                demo.run_selected(["overview", "state", "roadmap"], final_pause=False)
            self.assertEqual(demo.step_states["overview"], "stopped")
            self.assertEqual(demo.step_states["state"], "pending")
            self.assertEqual(demo.step_states["roadmap"], "pending")
        finally:
            demo.cleanup()


class WebServerTests(unittest.TestCase):
    def _req(self, port: int, method: str, path: str, body: dict | None = None):
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, resp.read().decode()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode()

    def test_web_api_routes_and_security_guardrails(self) -> None:
        demo = sd.StrataDemo(make_args())
        server = sd.DemoWebServer(demo, "127.0.0.1", 0)
        port = server.httpd.server_address[1]
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        try:
            code, html_body = self._req(port, "GET", "/")
            self.assertEqual(code, 200)
            self.assertIn("Strata Gateway", html_body)
            self.assertIn("Launchpad", html_body)
            self.assertIn("Guided Tour", html_body)
            self.assertIn("CLI &amp; Testing", html_body)

            code, steps_raw = self._req(port, "GET", "/api/steps")
            self.assertEqual(code, 200)
            steps_json = json.loads(steps_raw)
            self.assertEqual(len(steps_json["steps"]), 24)
            self.assertTrue(steps_json["presets"])

            with demo._log_lock:
                demo.step_logs["overview"].append("hello overview\n")
            code, st_raw = self._req(port, "GET", "/api/status?step=overview")
            self.assertEqual(code, 200)
            st_json = json.loads(st_raw)
            self.assertIn("hello overview", st_json["log"])
            self.assertIn("stepCounts", st_json)
            self.assertIn("options", st_json)

            real_getaddrinfo = socket.getaddrinfo

            def fake_getaddrinfo(host, *args, **kwargs):
                if str(host).endswith(".strata.local"):
                    raise OSError("unresolved")
                return real_getaddrinfo(host, *args, **kwargs)

            with (
                mock.patch.object(
                    demo,
                    "_quick_cmd",
                    return_value=subprocess.CompletedProcess(["kubectl"], 1, "", "offline"),
                ),
                mock.patch("socket.getaddrinfo", side_effect=fake_getaddrinfo),
            ):
                code, gw_raw = self._req(port, "GET", "/api/gateway?refresh=1")
            self.assertEqual(code, 200)
            gw_json = json.loads(gw_raw)
            self.assertFalse(gw_json["clusterReachable"])
            self.assertEqual(len(gw_json["hosts"]), len(sd.STRATA_INGRESS_HOSTS))
            self.assertTrue(gw_json["services"])
            self.assertTrue(gw_json["credentials"])

            code, opt_raw = self._req(
                port,
                "POST",
                "/api/options",
                {"keep": True, "verbose": True, "stopOnError": True, "chat": True},
            )
            self.assertEqual(code, 200)
            self.assertTrue(json.loads(opt_raw)["options"]["keep"])

            code, _ = self._req(port, "POST", "/api/run", {"steps": ["does-not-exist"]})
            self.assertEqual(code, 400)
            code, _ = self._req(port, "POST", "/api/run", {"preset": "bad-preset"})
            self.assertEqual(code, 400)
            code, _ = self._req(port, "POST", "/api/credentials/reveal", {"id": "nonexistent"})
            self.assertEqual(code, 400)
        finally:
            server.httpd.shutdown()
            server.httpd.server_close()
            demo.cleanup()

    def test_credentials_reveal_blocked_on_non_loopback_host(self) -> None:
        demo = sd.StrataDemo(make_args())
        # Bind socket to 127.0.0.1 in test while checking server.host policy
        server = sd.DemoWebServer(demo, "127.0.0.1", 0)
        server.host = "0.0.0.0"
        port = server.httpd.server_address[1]
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        try:
            code, body = self._req(port, "POST", "/api/credentials/reveal", {"id": "authentik"})
            self.assertEqual(code, 403)
            self.assertIn("non-loopback", body)
        finally:
            server.httpd.shutdown()
            server.httpd.server_close()
            demo.cleanup()


class MockedStepExecutionTests(unittest.TestCase):
    def test_step_pqc_mocked(self) -> None:
        demo = sd.StrataDemo(make_args())
        try:
            def fake_run(args, **kwargs):
                argv = [str(a) for a in args]
                if "kubectl" in argv[0]:
                    if "secret" in argv:
                        return subprocess.CompletedProcess(
                            argv,
                            0,
                            json.dumps({"at-rest.kem.json": "e30=", "verifier.json": "e30="}),
                            "",
                        )
                    return subprocess.CompletedProcess(argv, 0, "preferred", "")
                if "monofs-pqkey" in argv[0]:
                    cmd = argv[1]
                    if cmd in ("gen-kem", "gen-signing"):
                        out_idx = argv.index("-out") + 1
                        pub_idx = argv.index("-pub-out") + 1
                        Path(argv[out_idx]).write_text("{}")
                        Path(argv[pub_idx]).write_text("{}")
                    elif cmd == "wrap-dek":
                        Path(argv[argv.index("-out") + 1]).write_bytes(b"wrapped")
                    elif cmd == "unwrap-dek":
                        return subprocess.CompletedProcess(argv, 0, "0123456789abcdef" * 4, "")
                    elif cmd == "verifier":
                        Path(argv[argv.index("-out") + 1]).write_text("{}")
                    return subprocess.CompletedProcess(argv, 0, "ok", "")
                if "monofs-backup" in argv[0]:
                    sub = argv[1]
                    if sub == "pq-seal":
                        Path(argv[argv.index("--out") + 1]).write_bytes(b"sealed")
                        return subprocess.CompletedProcess(argv, 0, "sealed", "")
                    if sub == "pq-open":
                        aad = argv[argv.index("--aad") + 1]
                        if aad == "wrong-aad":
                            return subprocess.CompletedProcess(argv, 1, "", "bad aad")
                        Path(argv[argv.index("--out") + 1]).write_text(
                            "strata-demo post-quantum backup payload\n"
                        )
                        return subprocess.CompletedProcess(argv, 0, "opened", "")
                return subprocess.CompletedProcess(argv, 0, "", "")

            with (
                mock.patch.object(demo, "run", side_effect=fake_run),
                mock.patch.object(
                    demo,
                    "lazily",
                    side_effect=lambda name, *_a: f"/mock/{name}",
                ),
            ):
                demo.run_selected(["pqc"], final_pause=False)
            self.assertEqual(demo.step_states["pqc"], "done")
            self.assertGreaterEqual(demo.step_counts["pqc"]["ok"], 8)
            self.assertEqual(demo.step_counts["pqc"]["error"], 0)
        finally:
            demo.cleanup()

    def test_step_otel_mocked(self) -> None:
        demo = sd.StrataDemo(make_args())
        try:
            def fake_kubectl(args, **kwargs):
                return subprocess.CompletedProcess(args, 0, "otel-collector\nvalkey", "")

            def fake_http(method, path, **kwargs):
                if path == "/api/v1/targets?state=active":
                    return 200, "{}", {"data": {"activeTargets": [{"health": "up"}]}}
                if path == "/api/health":
                    return 200, "{}", {"version": "11.0.0"}
                return 200, "{}", {}

            with (
                mock.patch.object(demo, "kubectl", side_effect=fake_kubectl),
                mock.patch.object(demo, "forward", return_value=13133),
                mock.patch.object(demo, "http", side_effect=fake_http),
            ):
                demo.run_selected(["otel"], final_pause=False)
            self.assertEqual(demo.step_states["otel"], "done")
            self.assertGreaterEqual(demo.step_counts["otel"]["ok"], 5)
        finally:
            demo.cleanup()

    def test_step_fcb_mocked(self) -> None:
        demo = sd.StrataDemo(make_args())
        try:
            demo.secrets["DOCTOR_SENTINEL_FCB_WEBHOOK_SECRET"] = "test-fcb-secret"
            with (
                mock.patch.object(
                    demo,
                    "kubectl",
                    return_value=subprocess.CompletedProcess(["kubectl"], 0, "fcm-bridge", ""),
                ),
                mock.patch.object(
                    demo,
                    "http",
                    return_value=(200, "{}", {"alert": {"id": "alert-1"}}),
                ) as mock_http,
            ):
                demo.run_selected(["fcb"], final_pause=False)
            self.assertEqual(demo.step_states["fcb"], "done")
            self.assertGreaterEqual(demo.step_counts["fcb"]["ok"], 1)
            bases = [call.kwargs.get("base") for call in mock_http.call_args_list]
            self.assertIn("fcb", bases)
            self.assertIn("sentinel", bases)
        finally:
            demo.cleanup()


class CliSelectionAndJsTests(unittest.TestCase):
    def test_parse_cli_selection(self) -> None:
        self.assertEqual(sd.parse_cli_selection("q"), ("quit", []))
        self.assertEqual(sd.parse_cli_selection("g"), ("gateway", []))
        self.assertEqual(sd.parse_cli_selection("1,pqc"), ("run", ["overview", "pqc"]))
        self.assertEqual(sd.parse_cli_selection("p quick"), ("run", sd.PRESETS["quick"]["steps"]))
        self.assertEqual(sd.parse_cli_selection("bad-token"), ("invalid", []))

    def test_embedded_js_syntax(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        match = re.search(r"<script>(.*)</script>", sd.DEMO_WEB_HTML, re.DOTALL)
        self.assertIsNotNone(match, "missing <script> block in DEMO_WEB_HTML")
        assert match is not None
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as tf:
            tf.write(match.group(1))
            tmp_js = Path(tf.name)
        try:
            proc = subprocess.run([node, "--check", str(tmp_js)], text=True, capture_output=True, check=False)
            self.assertEqual(proc.returncode, 0, proc.stderr)
        finally:
            tmp_js.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
