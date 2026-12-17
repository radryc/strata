#!/usr/bin/env python3
"""Synthetic-lab end-to-end backup/restore/drill benchmark for monofs-backup.

Creates a deterministic synthetic dataset (prefix units + optional SQLite unit),
runs the worker N times, then verifies chain/manifest, restores into an isolated
directory, and runs a signed restore drill. All timings are wall-clock and RSS
is measured with /usr/bin/time when available. Outputs JSON to stdout.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def run_measured(cmd: list[str], cwd: Path | None = None, env: dict | None = None, timefile: Path | None = None):
    env = {**(os.environ if env is None else env)}
    if timefile is not None and Path("/usr/bin/time").exists():
        actual = ["/usr/bin/time", "-f", "%U %S %M", "-o", str(timefile), *cmd]
    else:
        actual = cmd
    start = time.perf_counter()
    proc = subprocess.run(actual, cwd=str(cwd) if cwd else None, env=env, text=True, capture_output=True)
    wall_ms = (time.perf_counter() - start) * 1000.0
    cpu_user = cpu_sys = None
    max_rss_kb = None
    if timefile is not None and timefile.exists():
        parts = timefile.read_text().strip().split()
        if len(parts) >= 3:
            try:
                cpu_user = float(parts[0])
                cpu_sys = float(parts[1])
                max_rss_kb = int(parts[2])
            except ValueError:
                pass
    return {
        "cmd": " ".join(cmd),
        "returncode": proc.returncode,
        "wall_ms": round(wall_ms, 3),
        "cpu_user_s": cpu_user,
        "cpu_sys_s": cpu_sys,
        "max_rss_kb": max_rss_kb,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
    }


def make_dataset(root: Path, meta_files: int, guardian_files: int, make_sqlite: bool):
    rng = random.Random(42)
    units = {
        "monofs-meta": {"files": meta_files, "dirs": 20, "min_bytes": 512, "max_bytes": 8192},
        "guardian-state": {"files": guardian_files, "dirs": 10, "min_bytes": 512, "max_bytes": 4096},
    }
    total_bytes = 0
    total_files = 0
    for unit_name, spec in units.items():
        unit_dir = root / unit_name
        unit_dir.mkdir(parents=True, exist_ok=True)
        for i in range(spec["files"]):
            d = unit_dir / f"dir-{i % spec['dirs']:02d}"
            d.mkdir(exist_ok=True)
            size = rng.randint(spec["min_bytes"], spec["max_bytes"])
            payload = rng.randbytes(size)
            (d / f"file-{i:05d}.bin").write_bytes(payload)
            total_bytes += size
            total_files += 1
    sqlite_path = None
    if make_sqlite:
        source_dir = root / "source"
        source_dir.mkdir(exist_ok=True)
        sqlite_path = source_dir / "kestrel.db"
        conn = sqlite3.connect(sqlite_path)
        conn.execute("CREATE TABLE IF NOT EXISTS issues (id INTEGER PRIMARY KEY, title TEXT, body TEXT)")
        conn.execute("CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, issue_id INTEGER, payload TEXT)")
        for i in range(500):
            conn.execute("INSERT OR REPLACE INTO issues (id, title, body) VALUES (?, ?, ?)", (i, f"synthetic issue {i}", "synthetic lab payload " * 20))
            conn.execute("INSERT OR REPLACE INTO events (id, issue_id, payload) VALUES (?, ?, ?)", (i, i, f"synthetic event {i} " * 30))
        conn.commit()
        conn.close()
        total_files += 1
        total_bytes += sqlite_path.stat().st_size
    return total_files, total_bytes, sqlite_path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--monofs-dir", default=str(Path(__file__).resolve().parents[4] / "monofs"))
    parser.add_argument("--binary", default="")
    parser.add_argument("--work-dir", default="")
    parser.add_argument("--meta-files", type=int, default=600)
    parser.add_argument("--guardian-files", type=int, default=300)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--no-sqlite", action="store_true")
    parser.add_argument("--keep-workdir", action="store_true")
    parser.add_argument("--json-out", default="")
    args = parser.parse_args()

    monofs_dir = Path(args.monofs_dir).resolve()
    base_dir = Path(args.work_dir).resolve() if args.work_dir else Path(tempfile.mkdtemp(prefix="strata-backup-bench-", dir="/tmp/opencode" if Path("/tmp/opencode").exists() else None))
    base_dir.mkdir(parents=True, exist_ok=True)
    root = base_dir / "root"
    out_dir = base_dir / "manifests"
    root.mkdir(exist_ok=True)
    out_dir.mkdir(exist_ok=True)

    binary = Path(args.binary) if args.binary else base_dir / "monofs-backup"
    if not args.binary:
        build = subprocess.run(["go", "build", "-o", str(binary), "./cmd/monofs-backup"], cwd=str(monofs_dir), text=True, capture_output=True)
        if build.returncode != 0:
            sys.stderr.write(build.stderr)
            return 1

    make_sqlite = not args.no_sqlite and shutil.which("sqlite3") is not None
    total_files, total_bytes, sqlite_path = make_dataset(root, args.meta_files, args.guardian_files, make_sqlite)

    units_args = ["--unit=monofs-meta=monofs-meta", "--unit=guardian-state=guardian-state"]
    if make_sqlite:
        units_args += [f"--sqlite-unit=kestrel={sqlite_path}"]

    worker_runs = []
    for i in range(args.runs):
        if i > 0:
            time.sleep(0.01)
        res = run_measured(
            [
                str(binary), "worker", f"--dir={root}", f"--out={out_dir}", "--once",
                "--keep=10", "--encryption=age", "--id-prefix=synthetic-bench",
                *units_args,
            ],
            timefile=base_dir / f"time-worker-{i}.txt",
        )
        worker_runs.append(res)
        if res["returncode"] != 0:
            sys.stderr.write(res["stderr"] + "\n" + res["stdout"])
            return 1

    manifests = sorted(out_dir.glob("*.json"))
    latest = manifests[-1]
    m = json.loads(latest.read_text())
    unit_counts = {u["name"]: u.get("objects", 0) for u in m.get("units", [])}

    verify_chain = run_measured([str(binary), "verify-chain", f"--dir={out_dir}"], timefile=base_dir / "time-chain.txt")
    verify = run_measured([str(binary), "verify", f"--manifest={latest}", f"--dir={root}"], timefile=base_dir / "time-verify.txt")
    plan = run_measured([str(binary), "restore-plan", f"--manifest={latest}"], timefile=base_dir / "time-plan.txt")
    restore_target = base_dir / "restore"
    if restore_target.exists():
        shutil.rmtree(restore_target)
    restore = run_measured(
        [str(binary), "restore", f"--manifest={latest}", f"--dir={root}", f"--target={restore_target}", f"--out={base_dir / 'restore-report.json'}"],
        timefile=base_dir / "time-restore.txt",
    )
    restore_report = json.loads((base_dir / "restore-report.json").read_text()) if (base_dir / "restore-report.json").exists() else {}
    drill_out = base_dir / "drill.json"
    drill = run_measured(
        [str(binary), "drill", f"--manifest={latest}", f"--dir={root}", "--secret=synthetic-lab-bench-secret", f"--out={drill_out}"],
        timefile=base_dir / "time-drill.txt",
    )
    drill_result = json.loads(drill_out.read_text()) if drill_out.exists() else {}

    result = {
        "schema_version": 1,
        "source": "synthetic-lab",
        "date": time.strftime("%Y-%m-%d", time.gmtime()),
        "tool": "monofs-backup (local build from monofs/cmd/monofs-backup)",
        "dataset": {
            "files_including_sqlite": total_files,
            "bytes_including_sqlite": total_bytes,
            "units": ["monofs-meta", "guardian-state"] + (["kestrel (sqlite VACUUM INTO)"] if make_sqlite else []),
            "sqlite_unit_enabled": make_sqlite,
            "unit_object_counts": unit_counts,
        },
        "manifests": [p.name for p in manifests],
        "worker_runs": worker_runs,
        "verify_chain": verify_chain,
        "verify_manifest": verify,
        "restore_plan": plan,
        "restore": restore,
        "restore_report": {
            "duration_ms": restore_report.get("duration", 0) / 1e6 if restore_report.get("duration") else None,
            "units": restore_report.get("units", []),
        },
        "drill": drill,
        "drill_result": {
            "manifestId": drill_result.get("manifestId"),
            "passed": drill_result.get("passed"),
            "verified": drill_result.get("verified"),
            "rto_ms": drill_result.get("rto", 0) / 1e6 if drill_result.get("rto") else None,
            "duration_ms": drill_result.get("duration", 0) / 1e6 if drill_result.get("duration") else None,
            "signed": bool(drill_result.get("signature")),
        },
        "workdir": str(base_dir),
    }
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
    if not args.keep_workdir:
        # Keep manifests/results only if requested; clean large restore dir by default.
        shutil.rmtree(base_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
