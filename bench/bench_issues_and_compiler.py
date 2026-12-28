#!/usr/bin/env python3
"""Benchmark blood-preflight v0.2.0 against #5817, #7804, live blood 0.0.21 compiler, and SARIF 2.1.0."""

from __future__ import annotations

import argparse
import json
import shutil
import statistics
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
BLOOD_PREFLIGHT = REPO_ROOT / "cli" / "blood-preflight"
BLOOD_COMPILER = Path("/Users/lestercrafton/.blood/bin/blood")
DEFAULT_OUT = REPO_ROOT / "bench" / "results" / "compiler_and_issues_v0.2.0.json"

ENV = {
    "BLOOD_TOOLCHAIN_AUTO": "0",
    "BLOOD_OFFLINE": "1",
    "PYTHONDONTWRITEBYTECODE": "1",
}

ISSUE_5817_CASES = [
    ("pow_op", "namespace b\npub fn main() -> u8 {\n    let x: u8 = 2 ** 3\n    x\n}\n", "TRAP_POW_OP"),
    ("diamond_neq", "namespace b\npub fn main(i: u8) -> u8 {\n    if i <> 1u8 { 0u8 } else { 1u8 }\n}\n", "TRAP_DIAMOND_NEQ"),
    ("inc_dec", "namespace b\npub fn main() -> u8 {\n    let i: u8 = 0u8\n    ++i\n    i\n}\n", "TRAP_INC_DEC_OP"),
    ("py_slice", "namespace b\npub fn main(v: Vec<u8>) -> u8 {\n    let w = v[0:2]\n    0u8\n}\n", "TRAP_PYTHON_SLICE"),
    ("do_while", "namespace b\npub fn main() -> u8 {\n    let x: u8 = 0u8\n    do { x += 1u8 } while x < 3u8\n    x\n}\n", "TRAP_DO_WHILE"),
    ("case_colon", "namespace b\npub fn main(x: u8) -> u8 {\n    switch (x) {\n        case 1: 0u8\n    }\n}\n", "TRAP_SWITCH_CASE"),
    ("catch_paren", "namespace b\npub fn main() -> u8 {\n    try { 0u8 } catch (e) { 1u8 }\n}\n", "TRAP_CATCH_PAREN"),
    ("async_fn", "namespace b\nasync fn f() -> u8 { 0u8 }\n", "TRAP_ASYNC_FN"),
    ("anon_fn", "namespace b\npub fn main() -> u8 {\n    let f = fn(x: u8) -> u8 { x + 1u8 }\n    0u8\n}\n", "TRAP_ANON_FN_EXPR"),
]

ISSUE_7804_AND_COPY_CASES = [
    ("startsWith", "namespace b\npub fn a(s: str) -> bool { s.startsWith(\"x\") }\n", "TRAP_CAMEL_STARTS_ENDS_WITH"),
    ("endsWith", "namespace b\npub fn a(s: str) -> bool { s.endsWith(\"x\") }\n", "TRAP_CAMEL_STARTS_ENDS_WITH"),
    ("includes", "namespace b\npub fn a(s: str) -> bool { s.includes(\"x\") }\n", "TRAP_JS_STRING_METHOD"),
    ("indexOf", "namespace b\npub fn a(s: str) -> u64 { s.indexOf(\"x\") }\n", "TRAP_JS_STRING_METHOD"),
    ("toUpperCase", "namespace b\npub fn a(s: str) -> str { s.toUpperCase() }\n", "TRAP_JS_STRING_METHOD"),
    ("toLowerCase", "namespace b\npub fn a(s: str) -> str { s.toLowerCase() }\n", "TRAP_JS_STRING_METHOD"),
    ("toFixed", "namespace b\npub fn a(x: f64) -> str { x.toFixed(2) }\n", "TRAP_JS_STRING_METHOD"),
    ("toString", "namespace b\npub fn a(x: f64) -> str { x.toString() }\n", "TRAP_JS_STRING_METHOD"),
    ("Math_sin", "namespace b\npub fn a(x: f64) -> f64 { Math.sin(x) }\n", "TRAP_JS_MATH_PARSE"),
    ("parseFloat", "namespace b\npub fn a(s: str) -> f64 { parseFloat(s) }\n", "TRAP_JS_MATH_PARSE"),
    ("JSON_stringify", "namespace b\npub fn a(n: u64) -> str { JSON.stringify(n) }\n", "TRAP_JSON_JS_API"),
    ("retired_copy", "namespace b\npub fn a(s: str) -> str { s.copy() }\n", "TRAP_RETIRED_COPY"),
]


def validate_sarif_210(sarif: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    if sarif.get("version") != "2.1.0":
        errs.append("version != '2.1.0'")
    if "$schema" not in sarif:
        errs.append("missing $schema")
    runs = sarif.get("runs")
    if not isinstance(runs, list) or len(runs) == 0:
        errs.append("runs must be non-empty array")
        return errs
    run = runs[0]
    driver = run.get("tool", {}).get("driver", {})
    if not driver.get("name") or not driver.get("version"):
        errs.append("missing tool.driver name/version")
    rule_ids = {r.get("id") for r in driver.get("rules", []) if isinstance(r, dict)}
    for i, res in enumerate(run.get("results", [])):
        if res.get("ruleId") not in rule_ids:
            errs.append(f"result[{i}].ruleId not in driver.rules")
        if res.get("level") not in ("error", "warning", "note", "none"):
            errs.append(f"result[{i}].level invalid")
        if not res.get("message", {}).get("text"):
            errs.append(f"result[{i}].message.text missing")
        locs = res.get("locations", [])
        if not locs or "physicalLocation" not in locs[0]:
            errs.append(f"result[{i}] missing physicalLocation")
        else:
            reg = locs[0]["physicalLocation"].get("region", {})
            if reg.get("startLine", 0) < 1 or reg.get("startColumn", 0) < 1:
                errs.append(f"result[{i}] invalid startLine/startColumn")
    invs = run.get("invocations", [])
    if not invs or not isinstance(invs[0].get("executionSuccessful"), bool):
        errs.append("missing invocations[0].executionSuccessful")
    return errs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args()

    proc = subprocess.Popen(
        [str(BLOOD_PREFLIGHT), "--session"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=ENV,
    )
    assert proc.stdin is not None and proc.stdout is not None
    try:
        # 1. #5817 & #7804 + .copy() recall
        r5817 = []
        for label, src, exp_rule in ISSUE_5817_CASES:
            req = json.dumps({"op": "audit", "source": src, "file": f"{label}.blood"}).encode("utf-8") + b"\n"
            proc.stdin.write(req)
            proc.stdin.flush()
            resp = json.loads(proc.stdout.readline().decode("utf-8"))
            got = sorted({f["rule_id"] for f in resp.get("findings", [])})
            r5817.append({"case": label, "expected": exp_rule, "hit": exp_rule in got, "got": got})

        r7804 = []
        for label, src, exp_rule in ISSUE_7804_AND_COPY_CASES:
            req = json.dumps({"op": "audit", "source": src, "file": f"{label}.blood"}).encode("utf-8") + b"\n"
            proc.stdin.write(req)
            proc.stdin.flush()
            resp = json.loads(proc.stdout.readline().decode("utf-8"))
            got = sorted({f["rule_id"] for f in resp.get("findings", [])})
            r7804.append({"case": label, "expected": exp_rule, "hit": exp_rule in got, "got": got})

        # 2. Live blood 0.0.21 compiler latency vs blood-preflight --session
        sample_src = (REPO_ROOT / "core" / "src" / "sarif.blood").read_text(encoding="utf-8")
        sample_req = json.dumps({"op": "audit", "source": sample_src, "file": "sarif.blood"}).encode("utf-8") + b"\n"
        # Warmup
        for _ in range(5):
            proc.stdin.write(sample_req)
            proc.stdin.flush()
            proc.stdout.readline()
        bp_ms = []
        for _ in range(25):
            t0 = time.perf_counter_ns()
            proc.stdin.write(sample_req)
            proc.stdin.flush()
            proc.stdout.readline()
            bp_ms.append((time.perf_counter_ns() - t0) / 1_000_000.0)

        # Warm blood --json check & blood lint --json (3 runs after 1 warmup)
        subprocess.run([str(BLOOD_COMPILER), "--json", "check"], cwd=str(REPO_ROOT), capture_output=True, env=ENV)
        chk_ms = []
        chk_raw = ""
        for _ in range(3):
            t0 = time.perf_counter_ns()
            cp = subprocess.run([str(BLOOD_COMPILER), "--json", "check"], cwd=str(REPO_ROOT), capture_output=True, text=True, env=ENV)
            chk_ms.append((time.perf_counter_ns() - t0) / 1_000_000.0)
            chk_raw = cp.stdout

        subprocess.run([str(BLOOD_COMPILER), "lint", "--json"], cwd=str(REPO_ROOT), capture_output=True, env=ENV)
        lint_ms = []
        lint_raw = ""
        for _ in range(3):
            t0 = time.perf_counter_ns()
            lp = subprocess.run([str(BLOOD_COMPILER), "lint", "--json"], cwd=str(REPO_ROOT), capture_output=True, text=True, env=ENV)
            lint_ms.append((time.perf_counter_ns() - t0) / 1_000_000.0)
            lint_raw = lp.stdout

        # 3. Live broken-package blood --json check compression
        tmp_dir = Path(tempfile.mkdtemp(prefix="bp_live_comp_"))
        broken_raw = ""
        try:
            (tmp_dir / "package.blood").write_text('Package {\n  name: "brk"\n  version: "0.1.0"\n  caps: []\n}\n', encoding="utf-8")
            (tmp_dir / "main.blood").write_text("namespace brk\npub fn main() -> u8 {\n    let x: u8 = 2 ** 3\n    x\n}\n", encoding="utf-8")
            bp = subprocess.run([str(BLOOD_COMPILER), "--json", "check"], cwd=str(tmp_dir), capture_output=True, text=True, env=ENV)
            broken_raw = bp.stdout.strip()
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

        compression = {}
        for name, raw_txt in (("warm_check_clean", chk_raw.strip()), ("live_check_broken_pow", broken_raw), ("warm_lint_clean", lint_raw.strip())):
            if not raw_txt:
                continue
            req = json.dumps({"op": "normalize", "raw": raw_txt}).encode("utf-8") + b"\n"
            proc.stdin.write(req)
            proc.stdin.flush()
            norm_line = proc.stdout.readline().decode("utf-8").strip()
            rb = len(raw_txt.encode("utf-8"))
            nb = len(norm_line.encode("utf-8"))
            rt = (rb + 3) // 4
            nt = (nb + 3) // 4
            compression[name] = {
                "raw_bytes": rb,
                "norm_bytes": nb,
                "byte_reduction_pct": round(100.0 * (1.0 - nb / rb), 2) if rb else 0.0,
                "raw_bpe_approx": rt,
                "norm_bpe_approx": nt,
                "token_reduction_pct": round(100.0 * (1.0 - nt / rt), 2) if rt else 0.0,
            }

        # 4. OASIS SARIF 2.1.0 validation
        sarif_req = json.dumps({
            "op": "sarif",
            "source": "namespace s\npub fn f(x: u64) -> u64 {\n    let y = x ** 2u64\n    let z = x <> 0u64\n    let w = x++\n    y\n}\n",
            "file": "s.blood",
        }).encode("utf-8") + b"\n"
        proc.stdin.write(sarif_req)
        proc.stdin.flush()
        sarif_resp = json.loads(proc.stdout.readline().decode("utf-8"))
        sarif_errors = validate_sarif_210(sarif_resp["sarif"])
    finally:
        proc.stdin.close()
        proc.wait(timeout=15)

    bp_med = statistics.median(bp_ms)
    chk_med = statistics.median(chk_ms)
    lint_med = statistics.median(lint_ms)

    out = {
        "benchmark": "anomalyco/blood#5817, #7804, live blood 0.0.21 compiler, and SARIF 2.1.0",
        "version": "0.2.0",
        "issue_5817": {
            "passed": sum(1 for x in r5817 if x["hit"]),
            "total": len(r5817),
            "cases": r5817,
        },
        "issue_7804_and_copy": {
            "passed": sum(1 for x in r7804 if x["hit"]),
            "total": len(r7804),
            "cases": r7804,
        },
        "live_compiler_speedup": {
            "preflight_session_median_ms": round(bp_med, 4),
            "blood_check_warm_median_ms": round(chk_med, 2),
            "blood_lint_warm_median_ms": round(lint_med, 2),
            "speedup_vs_check": round(chk_med / bp_med, 1) if bp_med > 0 else 0.0,
            "speedup_vs_lint": round(lint_med / bp_med, 1) if bp_med > 0 else 0.0,
        },
        "real_compiler_compression": compression,
        "sarif_2_1_0_validation": {
            "valid": len(sarif_errors) == 0,
            "errors": sarif_errors,
            "results_count": len(sarif_resp["sarif"]["runs"][0]["results"]),
            "rules_count": len(sarif_resp["sarif"]["runs"][0]["tool"]["driver"]["rules"]),
        },
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")

    print(f"#5817 recall: {out['issue_5817']['passed']}/{out['issue_5817']['total']}")
    print(f"#7804+.copy() recall: {out['issue_7804_and_copy']['passed']}/{out['issue_7804_and_copy']['total']}")
    print(f"Speedup vs live blood 0.0.21: preflight={bp_med:.4f}ms | check={chk_med:.2f}ms ({out['live_compiler_speedup']['speedup_vs_check']}x) | lint={lint_med:.2f}ms ({out['live_compiler_speedup']['speedup_vs_lint']}x)")
    for k, v in compression.items():
        print(f"Compression [{k}]: {v['raw_bytes']} -> {v['norm_bytes']} B ({v['byte_reduction_pct']}%), {v['raw_bpe_approx']} -> {v['norm_bpe_approx']} BPE-approx ({v['token_reduction_pct']}%)")
    print(f"SARIF 2.1.0 valid: {out['sarif_2_1_0_validation']['valid']} (errors={sarif_errors})")
    return 0 if (not sarif_errors and out["issue_5817"]["passed"] == len(r5817) and out["issue_7804_and_copy"]["passed"] == len(r7804)) else 1


if __name__ == "__main__":
    raise SystemExit(main())
