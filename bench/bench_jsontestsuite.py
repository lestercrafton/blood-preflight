#!/usr/bin/env python3
"""Benchmark Blood core json_guard and mcp_stdio.py against Nicolas Seriot's JSONTestSuite."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(REPO_ROOT))
import mcp_stdio  # noqa: E402

BLOOD_BIN = REPO_ROOT / "cli" / "blood-preflight"
DEFAULT_OUT = REPO_ROOT / "bench" / "results" / "jsontestsuite_v0.2.0.json"


def run_suite(suite_dir: Path) -> dict[str, Any]:
    files = sorted(p for p in suite_dir.iterdir() if p.suffix == ".json")
    if not files:
        raise FileNotFoundError(f"No .json vectors found in {suite_dir}")

    mcp_stats: dict[str, Any] = {"y_accept": 0, "y_reject": [], "n_reject": 0, "n_accept": [], "i_accept": 0, "i_reject": 0}
    blood_stats: dict[str, Any] = {"y_accept": 0, "y_reject": [], "n_reject": 0, "n_accept": [], "i_accept": 0, "i_reject": 0}
    divergences: list[dict[str, Any]] = []
    surrogate_rejected_blood = 0
    surrogate_total = 0

    proc = subprocess.Popen(
        [str(BLOOD_BIN), "--session"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={
            "BLOOD_TOOLCHAIN_AUTO": "0",
            "BLOOD_OFFLINE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        },
    )
    assert proc.stdin is not None and proc.stdout is not None
    try:
        for path in files:
            name = path.name
            raw = path.read_bytes()
            is_surrogate_vec = "surrogate" in name
            if is_surrogate_vec:
                surrogate_total += 1

            # 1. mcp_stdio.py
            try:
                mcp_stdio.parse_strict_json_bytes(raw)
                m_ok = True
            except Exception:
                m_ok = False

            # 2. Blood core json_guard via normalize wrapper
            try:
                raw_str = raw.decode("utf-8")
                wrapped = '{"diagnostics":[],"v":' + raw_str + '}'
                req = json.dumps({"op": "normalize", "raw": wrapped}, ensure_ascii=False).encode("utf-8") + b"\n"
                proc.stdin.write(req)
                proc.stdin.flush()
                resp = json.loads(proc.stdout.readline().decode("utf-8"))
                b_ok = resp.get("exit_code") in (0, 1)
            except UnicodeDecodeError:
                b_ok = False

            if is_surrogate_vec and not b_ok:
                surrogate_rejected_blood += 1

            if m_ok != b_ok:
                divergences.append({"file": name, "blood_accepted": b_ok, "mcp_accepted": m_ok})

            for stats, ok in ((mcp_stats, m_ok), (blood_stats, b_ok)):
                if name.startswith("y_"):
                    if ok:
                        stats["y_accept"] += 1
                    else:
                        stats["y_reject"].append(name)
                elif name.startswith("n_"):
                    if not ok:
                        stats["n_reject"] += 1
                    else:
                        stats["n_accept"].append(name)
                else:
                    if ok:
                        stats["i_accept"] += 1
                    else:
                        stats["i_reject"] += 1
    finally:
        proc.stdin.close()
        rc = proc.wait(timeout=15)
        if rc != 0:
            raise RuntimeError(f"blood-preflight --session exited {rc}")

    return {
        "benchmark": "nst/JSONTestSuite (test_parsing)",
        "version": "0.2.0",
        "total_vectors": len(files),
        "parity_matches": len(files) - len(divergences),
        "parity_divergences": divergences,
        "surrogate_vectors_rejected_by_blood": surrogate_rejected_blood,
        "surrogate_vectors_total": surrogate_total,
        "blood_core": blood_stats,
        "mcp_stdio": mcp_stats,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite-dir", default="/tmp/bp_bench_probe/JSONTestSuite/test_parsing")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args()

    res = run_suite(Path(args.suite_dir))
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")

    b = res["blood_core"]
    m = res["mcp_stdio"]
    print(f"=== JSONTestSuite ({res['total_vectors']} vectors) ===")
    print(f"Blood core: y={b['y_accept']}/{b['y_accept']+len(b['y_reject'])} (dup-key rejects={b['y_reject']}), n={b['n_reject']}/{b['n_reject']+len(b['n_accept'])}, i={b['i_reject']} rejected / {b['i_accept']} accepted")
    print(f"MCP stdio:  y={m['y_accept']}/{m['y_accept']+len(m['y_reject'])} (dup-key rejects={m['y_reject']}), n={m['n_reject']}/{m['n_reject']+len(m['n_accept'])}, i={m['i_reject']} rejected / {m['i_accept']} accepted")
    print(f"Surrogate rejection (Blood core): {res['surrogate_vectors_rejected_by_blood']}/{res['surrogate_vectors_total']}")
    print(f"Cross-layer parity: {res['parity_matches']}/{res['total_vectors']} identical decisions")
    if res["parity_divergences"]:
        print(f"DIVERGENCES: {res['parity_divergences']}", file=sys.stderr)
        return 1
    if b["n_accept"] or m["n_accept"]:
        print(f"UNEXPECTED n_* ACCEPTS: blood={b['n_accept']} mcp={m['n_accept']}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
