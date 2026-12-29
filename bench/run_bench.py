#!/usr/bin/env python3
"""Run interleaved 500-fixture head-to-head benchmarks across Blood, Python, and Node."""

from __future__ import annotations

import argparse
import csv
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES_PATH = REPO_ROOT / "bench" / "fixtures" / "corpus_500.jsonl"
DEFAULT_RESULTS_DIR = REPO_ROOT / "bench" / "results"
BLOOD_BIN = REPO_ROOT / "cli" / "blood-preflight"
PY_BASELINE = REPO_ROOT / "bench" / "baseline.py"
NODE_BASELINE = REPO_ROOT / "bench" / "baseline.mjs"

WARMUP_ITEMS = 5
DEFAULT_TRIALS = 3

ALL_RUNNERS = (
    "blood_session",
    "blood_oneshot",
    "python_session",
    "python_oneshot",
    "node_session",
    "node_oneshot",
)

CSV_FIELDS = [
    "trial",
    "runner",
    "item_id",
    "category",
    "op",
    "expected_ok",
    "actual_ok",
    "tp",
    "fp",
    "fn",
    "tn",
    "rule_matched",
    "latency_ms",
    "trial_wall_ms",
    "raw_bytes",
    "raw_ws_tokens",
    "raw_approx_tokens",
    "compact_bytes",
    "compact_ws_tokens",
    "compact_approx_tokens",
]


def load_corpus() -> list[dict[str, Any]]:
    if not FIXTURES_PATH.is_file():
        raise FileNotFoundError(f"Missing fixture corpus: {FIXTURES_PATH}")
    rows: list[dict[str, Any]] = []
    with FIXTURES_PATH.open("r", encoding="utf-8") as fh:
        for line in fh:
            s = line.strip()
            if s:
                rows.append(json.loads(s))
    return rows


def score_response(
    item: dict[str, Any],
    resp: dict[str, Any],
    resp_bytes: bytes,
    latency_ms: float,
    runner: str,
    trial: int,
) -> dict[str, Any]:
    exp_ok = bool(item["expected_ok"])
    act_ok = bool(resp.get("ok", False))
    op = item["op"]

    if exp_ok:
        rule_matched = int(act_ok)
        tp = 0
        fn = 0
        tn = 1 if act_ok else 0
        fp = 0 if act_ok else 1
    else:
        if op == "normalize":
            got_codes = {str(d.get("code", "")) for d in resp.get("diagnostics", [])}
        else:
            got_codes = {str(f.get("rule_id", "")) for f in resp.get("findings", [])}
        exp_rules = [str(r) for r in item.get("expected_rules", [])]
        matched = (not act_ok) and all(r in got_codes for r in exp_rules)
        rule_matched = 1 if matched else 0
        tp = 1 if matched else 0
        fn = 0 if matched else 1
        fp = 0
        tn = 0

    if item["category"] == "normalize":
        raw_text = str(item["payload"]["raw"])
        raw_b = len(raw_text.encode("utf-8"))
        raw_ws = len(raw_text.split())
        raw_approx = (raw_b + 3) // 4
        compact_str = resp_bytes.decode("utf-8").strip()
        compact_b = len(compact_str.encode("utf-8"))
        compact_ws = len(compact_str.split())
        compact_approx = (compact_b + 3) // 4
    else:
        raw_b = 0
        raw_ws = 0
        raw_approx = 0
        compact_b = 0
        compact_ws = 0
        compact_approx = 0

    return {
        "trial": trial,
        "runner": runner,
        "item_id": item["item_id"],
        "category": item["category"],
        "op": op,
        "expected_ok": "true" if exp_ok else "false",
        "actual_ok": "true" if act_ok else "false",
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "rule_matched": rule_matched,
        "latency_ms": f"{latency_ms:.6f}",
        "trial_wall_ms": "0",
        "raw_bytes": raw_b,
        "raw_ws_tokens": raw_ws,
        "raw_approx_tokens": raw_approx,
        "compact_bytes": compact_b,
        "compact_ws_tokens": compact_ws,
        "compact_approx_tokens": compact_approx,
    }


def make_env() -> dict[str, str]:
    env = os.environ.copy()
    env["BLOOD_TOOLCHAIN_AUTO"] = "0"
    env["BLOOD_OFFLINE"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def run_oneshot_suite(
    runtime: str,
    base_cmd: list[str],
    corpus: list[dict[str, Any]],
    oneshot_bytes: list[bytes],
    trial: int,
) -> list[dict[str, Any]]:
    runner = f"{runtime}_oneshot"
    env = make_env()

    for i in range(WARMUP_ITEMS):
        cmd = base_cmd + [corpus[i]["op"]]
        subprocess.run(cmd, input=oneshot_bytes[i], capture_output=True, env=env, check=False)

    records: list[dict[str, Any]] = []
    t_suite_start = time.perf_counter_ns()
    for item, payload in zip(corpus, oneshot_bytes):
        cmd = base_cmd + [item["op"]]
        t0 = time.perf_counter_ns()
        proc = subprocess.run(cmd, input=payload, capture_output=True, env=env, check=False)
        t1 = time.perf_counter_ns()
        latency_ms = (t1 - t0) / 1_000_000.0
        if proc.returncode not in (0, 1):
            raise RuntimeError(
                f"{runner} failed rc={proc.returncode} item={item['item_id']} "
                f"stdout={proc.stdout!r} stderr={proc.stderr!r}"
            )
        resp_bytes = proc.stdout.strip()
        resp = json.loads(resp_bytes.decode("utf-8"))
        records.append(score_response(item, resp, resp_bytes, latency_ms, runner, trial))
    t_suite_end = time.perf_counter_ns()
    wall_ms = (t_suite_end - t_suite_start) / 1_000_000.0
    wall_str = f"{wall_ms:.6f}"
    for rec in records:
        rec["trial_wall_ms"] = wall_str
    return records


def run_session_suite(
    runtime: str,
    session_cmd: list[str],
    corpus: list[dict[str, Any]],
    session_lines: list[bytes],
    trial: int,
) -> list[dict[str, Any]]:
    runner = f"{runtime}_session"
    env = make_env()

    proc = subprocess.Popen(
        session_cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    assert proc.stdin is not None and proc.stdout is not None
    try:
        for i in range(WARMUP_ITEMS):
            proc.stdin.write(session_lines[i])
            proc.stdin.flush()
            warm_resp = proc.stdout.readline()
            if not warm_resp:
                raise RuntimeError(f"{runner} closed during warmup")

        records: list[dict[str, Any]] = []
        t_suite_start = time.perf_counter_ns()
        for item, req_line in zip(corpus, session_lines):
            t0 = time.perf_counter_ns()
            proc.stdin.write(req_line)
            proc.stdin.flush()
            resp_line = proc.stdout.readline()
            t1 = time.perf_counter_ns()
            if not resp_line:
                raise RuntimeError(f"{runner} EOF on item={item['item_id']}")
            latency_ms = (t1 - t0) / 1_000_000.0
            resp_bytes = resp_line.strip()
            resp = json.loads(resp_bytes.decode("utf-8"))
            if resp.get("exit_code") not in (0, 1):
                raise RuntimeError(f"{runner} error item={item['item_id']}: {resp}")
            records.append(score_response(item, resp, resp_bytes, latency_ms, runner, trial))
        t_suite_end = time.perf_counter_ns()
        proc.stdin.close()
        rc = proc.wait(timeout=15)
        if rc != 0:
            stderr = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
            raise RuntimeError(f"{runner} exited {rc}: {stderr}")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()

    wall_ms = (t_suite_end - t_suite_start) / 1_000_000.0
    wall_str = f"{wall_ms:.6f}"
    for rec in records:
        rec["trial_wall_ms"] = wall_str
    return records


def collect_environment(trials: int, corpus_size: int) -> dict[str, Any]:
    def run_out(args: list[str]) -> str:
        try:
            p = subprocess.run(args, capture_output=True, text=True, timeout=5)
            return p.stdout.strip()
        except Exception:
            return "unknown"

    env = make_env()
    blood_ver = subprocess.run(
        [os.environ.get("BLOOD_BIN", os.path.expanduser("~/.blood/bin/blood")), "--version"],
        capture_output=True,
        text=True,
        env=env,
    ).stdout.strip()
    py_ver = run_out([sys.executable, "--version"])
    node_ver = run_out(["node", "--version"])
    cpu_brand = run_out(["sysctl", "-n", "machdep.cpu.brand_string"])
    ncpu = run_out(["sysctl", "-n", "hw.ncpu"])
    mem_bytes = run_out(["sysctl", "-n", "hw.memsize"])
    os_ver = run_out(["sw_vers", "-productVersion"])
    os_build = run_out(["sw_vers", "-buildVersion"])

    mem_gib = round(int(mem_bytes) / (1024 ** 3), 1) if mem_bytes.isdigit() else 0
    return {
        "hardware": cpu_brand or platform.machine(),
        "cpus": int(ncpu) if ncpu.isdigit() else os.cpu_count(),
        "memory_bytes": int(mem_bytes) if mem_bytes.isdigit() else 0,
        "memory_gib": mem_gib,
        "os": f"macOS {os_ver} ({os_build})",
        "runtimes": {
            "blood": blood_ver,
            "python": py_ver,
            "node": f"Node.js {node_ver}",
        },
        "warmup_items": WARMUP_ITEMS,
        "trials": trials,
        "items_per_trial": corpus_size,
        "interleaved": True,
        "fixture": "bench/fixtures/corpus_500.jsonl",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run 500-fixture blood-preflight benchmarks.")
    parser.add_argument(
        "--runners",
        default=",".join(ALL_RUNNERS),
        help="Comma-separated list of runners to execute (default: all 6).",
    )
    parser.add_argument("--trials", type=int, default=DEFAULT_TRIALS, help="Number of trials (default: 3).")
    parser.add_argument("--single-trial", action="store_true", help="Alias for --trials 1.")
    parser.add_argument("--out-dir", default=str(DEFAULT_RESULTS_DIR), help="Output directory for CSVs.")
    args = parser.parse_args()

    selected_runners = [r.strip() for r in args.runners.split(",") if r.strip()]
    for r in selected_runners:
        if r not in ALL_RUNNERS:
            raise ValueError(f"Unknown runner: {r} (valid: {', '.join(ALL_RUNNERS)})")
    selected_set = set(selected_runners)

    trials = 1 if args.single_trial else args.trials
    if trials < 1:
        raise ValueError("--trials must be >= 1")

    if any(r.startswith("blood_") for r in selected_runners) and not BLOOD_BIN.is_file():
        raise FileNotFoundError(f"Missing built Blood binary: {BLOOD_BIN}")

    corpus = load_corpus()
    if len(corpus) != 500:
        raise ValueError(f"Expected 500 fixtures, found {len(corpus)}")

    oneshot_bytes = [
        json.dumps(item["payload"], separators=(",", ":"), ensure_ascii=False).encode("utf-8") + b"\n"
        for item in corpus
    ]
    session_lines = [
        json.dumps({"op": item["op"], **item["payload"]}, separators=(",", ":"), ensure_ascii=False).encode("utf-8") + b"\n"
        for item in corpus
    ]

    results_dir = Path(args.out_dir)
    results_dir.mkdir(parents=True, exist_ok=True)
    for old_csv in results_dir.glob("trial_*.csv"):
        old_csv.unlink()

    env_meta = collect_environment(trials, len(corpus))
    (results_dir / "environment.json").write_text(
        json.dumps(env_meta, indent=2) + "\n", encoding="utf-8"
    )

    runtime_cmds = {
        "blood": ([str(BLOOD_BIN)], [str(BLOOD_BIN), "--session"]),
        "python": ([sys.executable, "-I", str(PY_BASELINE)], [sys.executable, "-I", str(PY_BASELINE), "--session"]),
        "node": (["node", str(NODE_BASELINE)], ["node", str(NODE_BASELINE), "--session"]),
    }

    orders = [
        ("blood", "python", "node"),
        ("python", "node", "blood"),
        ("node", "blood", "python"),
    ]

    for trial in range(1, trials + 1):
        trial_rows: list[dict[str, Any]] = []
        order = orders[(trial - 1) % len(orders)]
        print(f"=== Trial {trial}/{trials} (order: {', '.join(order)}) ===", flush=True)
        for rt in order:
            base_cmd, session_cmd = runtime_cmds[rt]
            if f"{rt}_session" in selected_set:
                sess_rows = run_session_suite(rt, session_cmd, corpus, session_lines, trial)
                trial_rows.extend(sess_rows)
                wall = float(sess_rows[0]["trial_wall_ms"])
                print(
                    f"  [{rt}_session] wall={wall:.2f}ms ({len(corpus) / (wall / 1000.0):.1f} items/s)",
                    flush=True,
                )
            if f"{rt}_oneshot" in selected_set:
                one_rows = run_oneshot_suite(rt, base_cmd, corpus, oneshot_bytes, trial)
                trial_rows.extend(one_rows)
                wall = float(one_rows[0]["trial_wall_ms"])
                print(
                    f"  [{rt}_oneshot] wall={wall:.2f}ms ({len(corpus) / (wall / 1000.0):.1f} items/s)",
                    flush=True,
                )

        out_csv = results_dir / f"trial_{trial}.csv"
        with out_csv.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
            writer.writeheader()
            writer.writerows(trial_rows)
        print(f"Wrote {len(trial_rows)} rows -> {out_csv}", flush=True)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
