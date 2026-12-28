#!/usr/bin/env python3
"""Benchmark blood-preflight v0.2.0 against upstream anomalyco/blood@v0.0.25 and local real packages."""

from __future__ import annotations

import argparse
import collections
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
BLOOD_BIN = REPO_ROOT / "cli" / "blood-preflight"
DEFAULT_OUT = REPO_ROOT / "bench" / "results" / "wild_blood_v0.2.0.json"
TOOLCHAIN_EXAMPLES = Path("/Users/lestercrafton/.blood/toolchains/v0.0.21/share/skill/examples")
LOCAL_PACKAGES = [
    REPO_ROOT / "core",
    REPO_ROOT / "cli",
    Path("/Users/lestercrafton/.gemini/antigravity/scratch/blood-cassette/core"),
    Path("/Users/lestercrafton/.gemini/antigravity/scratch/blood-cassette/cli"),
    Path("/Users/lestercrafton/.gemini/antigravity/scratch/blood-mcp-http/core"),
    Path("/Users/lestercrafton/.gemini/antigravity/scratch/blood-mcp-http/cli"),
    Path("/Users/lestercrafton/aplaceforagents/blood-planner/core"),
    Path("/Users/lestercrafton/aplaceforagents/blood-outages/core"),
]


def start_session() -> subprocess.Popen[bytes]:
    return subprocess.Popen(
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


def scan_dir(files: list[tuple[str, Path]], mode: str) -> dict[str, Any]:
    proc = start_session()
    assert proc.stdin is not None and proc.stdout is not None
    total_bytes = 0
    clean = 0
    flagged = 0
    errors = 0
    by_rule: collections.Counter[str] = collections.Counter()
    samples: dict[str, list[str]] = collections.defaultdict(list)
    t0 = time.perf_counter()
    try:
        for rel, path in files:
            raw = path.read_bytes()
            if len(raw) > 1_000_000:
                continue
            src = raw.decode("utf-8", errors="replace")
            total_bytes += len(raw)
            req = json.dumps(
                {"op": "audit", "source": src, "target_version": "0.0.25", "file": rel, "mode": mode},
                ensure_ascii=False,
            ).encode("utf-8") + b"\n"
            proc.stdin.write(req)
            proc.stdin.flush()
            resp = json.loads(proc.stdout.readline().decode("utf-8"))
            if resp.get("exit_code") == 2:
                errors += 1
                continue
            findings = resp.get("findings", [])
            if not findings:
                clean += 1
            else:
                flagged += 1
                for f in findings:
                    r = f["rule_id"]
                    by_rule[r] += 1
                    if len(samples[r]) < 3:
                        samples[r].append(f"{rel}:{f['line']}:{f['col']} {f['snippet']!r}")
    finally:
        proc.stdin.close()
        proc.wait(timeout=15)
    elapsed = time.perf_counter() - t0
    tested = clean + flagged
    return {
        "mode": mode,
        "tested_files": tested,
        "total_bytes": total_bytes,
        "elapsed_sec": round(elapsed, 4),
        "files_per_sec": round(tested / elapsed, 1) if elapsed > 0 else 0.0,
        "mib_per_sec": round((total_bytes / 1048576.0) / elapsed, 1) if elapsed > 0 else 0.0,
        "clean_files": clean,
        "clean_pct": round(100.0 * clean / tested, 2) if tested else 0.0,
        "flagged_files": flagged,
        "errors": errors,
        "by_rule": dict(by_rule.most_common()),
        "samples": dict(samples),
    }


def collect_blood_files(root: Path, subdirs: list[str]) -> list[tuple[str, Path]]:
    out: list[tuple[str, Path]] = []
    for d in subdirs:
        p = root / d
        if not p.is_dir():
            continue
        for dp, dns, fns in os.walk(p):
            dns[:] = sorted(dn for dn in dns if dn not in (".git", ".blood", "target"))
            for fn in sorted(fns):
                if fn.endswith(".blood") and fn not in ("package.blood", "workspace.blood"):
                    fp = Path(dp) / fn
                    out.append((str(fp.relative_to(root)), fp))
    return out


def compare_single_vs_package_caps() -> dict[str, Any]:
    proc = start_session()
    assert proc.stdin is not None and proc.stdout is not None
    single_overbroad = 0
    pkg_overbroad = 0
    details: list[dict[str, Any]] = []
    try:
        for pkg_dir in LOCAL_PACKAGES:
            manifest_path = pkg_dir / "package.blood"
            if not manifest_path.is_file():
                continue
            manifest = manifest_path.read_text(encoding="utf-8")
            src_files: list[dict[str, str]] = []
            for dp, dns, fns in os.walk(pkg_dir):
                dns[:] = sorted(dn for dn in dns if dn not in (".git", ".blood", "target"))
                for fn in sorted(fns):
                    if fn.endswith(".blood") and fn not in ("package.blood", "workspace.blood"):
                        fp = Path(dp) / fn
                        src_files.append({
                            "file": str(fp.relative_to(pkg_dir)),
                            "source": fp.read_text(encoding="utf-8"),
                        })
            if not src_files:
                continue

            # Single-file audit
            pkg_single_ob = 0
            for entry in src_files:
                req = json.dumps(
                    {"op": "audit", "source": entry["source"], "manifest": manifest, "file": entry["file"]},
                    ensure_ascii=False,
                ).encode("utf-8") + b"\n"
                proc.stdin.write(req)
                proc.stdin.flush()
                resp = json.loads(proc.stdout.readline().decode("utf-8"))
                pkg_single_ob += sum(1 for f in resp.get("findings", []) if f["rule_id"] == "CAPS_OVERBROAD_UNUSED")
            single_overbroad += pkg_single_ob

            # Multi-file audit_package
            req_pkg = json.dumps(
                {"op": "audit_package", "sources": src_files, "manifest": manifest},
                ensure_ascii=False,
            ).encode("utf-8") + b"\n"
            proc.stdin.write(req_pkg)
            proc.stdin.flush()
            resp_pkg = json.loads(proc.stdout.readline().decode("utf-8"))
            ob_findings = [f for f in resp_pkg.get("findings", []) if f["rule_id"] == "CAPS_OVERBROAD_UNUSED"]
            pkg_overbroad += len(ob_findings)
            details.append({
                "package": f"{pkg_dir.parent.name}/{pkg_dir.name}",
                "files": len(src_files),
                "single_file_overbroad": pkg_single_ob,
                "audit_package_overbroad": len(ob_findings),
                "unused_caps": resp_pkg.get("caps_summary", {}).get("unused_caps", []),
            })
    finally:
        proc.stdin.close()
        proc.wait(timeout=15)
    return {
        "packages_tested": len(details),
        "single_file_CAPS_OVERBROAD_UNUSED": single_overbroad,
        "audit_package_CAPS_OVERBROAD_UNUSED": pkg_overbroad,
        "details": details,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream-dir", default="/tmp/bp_bench_probe/blood-v0.0.25")
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args()

    upstream_root = Path(args.upstream_dir)
    upstream_files = collect_blood_files(upstream_root, ["examples", "std", "pkg", "apps", "bench"])
    strict_res = scan_dir(upstream_files, "strict")
    compiler_res = scan_dir(upstream_files, "compiler")

    ex_files = collect_blood_files(TOOLCHAIN_EXAMPLES.parent, ["examples"])
    examples_strict = scan_dir(ex_files, "strict")

    caps_res = compare_single_vs_package_caps()

    out = {
        "benchmark": "anomalyco/blood@v0.0.25 wild corpus + local packages",
        "version": "0.2.0",
        "upstream_strict": strict_res,
        "upstream_compiler": compiler_res,
        "toolchain_0_0_21_examples_strict": examples_strict,
        "local_packages_caps_comparison": caps_res,
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")

    print(f"=== Upstream anomalyco/blood@v0.0.25 ({strict_res['tested_files']} files, {strict_res['total_bytes']/1048576:.2f} MiB) ===")
    print(f"  strict:   {strict_res['clean_files']}/{strict_res['tested_files']} clean ({strict_res['clean_pct']}%), {strict_res['files_per_sec']} files/s ({strict_res['mib_per_sec']} MiB/s), rules={strict_res['by_rule']}")
    print(f"  compiler: {compiler_res['clean_files']}/{compiler_res['tested_files']} clean ({compiler_res['clean_pct']}%), {compiler_res['files_per_sec']} files/s ({compiler_res['mib_per_sec']} MiB/s), rules={compiler_res['by_rule']}")
    print(f"=== Local 0.0.21 toolchain examples ({examples_strict['tested_files']} files) ===")
    print(f"  strict:   {examples_strict['clean_files']}/{examples_strict['tested_files']} clean, rules={examples_strict['by_rule']}")
    print(f"=== Local packages CAPS_OVERBROAD_UNUSED ({caps_res['packages_tested']} packages) ===")
    print(f"  single-file audit: {caps_res['single_file_CAPS_OVERBROAD_UNUSED']} -> audit_package: {caps_res['audit_package_CAPS_OVERBROAD_UNUSED']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
