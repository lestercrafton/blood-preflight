#!/usr/bin/env python3
"""Zero-dependency offline recount script reading ONLY bench/results/trial_*.csv and environment.json."""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RESULTS_DIR = REPO_ROOT / "bench" / "results"

RUNNER_ORDER = (
    "blood_session",
    "blood_oneshot",
    "python_session",
    "python_oneshot",
    "node_session",
    "node_oneshot",
)

CATEGORIES = ("clean", "habits", "compat", "caps", "normalize")


def percentile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = (len(sorted_vals) - 1) * q
    lo = int(idx)
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = idx - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def safe_div(num: float, den: float) -> float:
    return num / den if den > 0.0 else 0.0


def main() -> int:
    parser = argparse.ArgumentParser(description="Recount blood-preflight benchmark CSV results.")
    parser.add_argument("--results-dir", default=str(DEFAULT_RESULTS_DIR), help="Directory with trial_*.csv and environment.json")
    args = parser.parse_args()

    results_dir = Path(args.results_dir)
    csv_files = sorted(results_dir.glob("trial_*.csv"))
    if not csv_files:
        print(f"ERROR: no trial_*.csv files found in {results_dir}", file=sys.stderr)
        return 2

    env_path = results_dir / "environment.json"
    if env_path.is_file():
        env_meta = json.loads(env_path.read_text(encoding="utf-8"))
        print("=== Benchmark Environment ===")
        print(f"Hardware: {env_meta.get('hardware')} ({env_meta.get('cpus')} CPUs, {env_meta.get('memory_gib')} GiB RAM)")
        print(f"OS:       {env_meta.get('os')}")
        rts = env_meta.get("runtimes", {})
        print(f"Runtimes: {rts.get('blood')} | {rts.get('python')} | {rts.get('node')}")
        print(
            f"Protocol: {env_meta.get('trials')} interleaved trials x {env_meta.get('items_per_trial')} items "
            f"(warmup={env_meta.get('warmup_items')} items)"
        )
        print()

    grouped: dict[tuple[str, int], list[dict[str, str]]] = defaultdict(list)
    for csv_path in csv_files:
        with csv_path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                grouped[(row["runner"], int(row["trial"]))].append(row)

    trials = sorted({t for (_, t) in grouped.keys()})
    present_runners = [r for r in RUNNER_ORDER if any((r, t) in grouped for t in trials)]

    print(f"Loaded {len(csv_files)} CSV file(s), trials={trials}, runners={present_runners}")
    print()

    # 1. Latency & Throughput Table
    print("### Latency & Throughput (Median Across Trials)")
    print("| Runner | Wall (ms) | Throughput (items/s) | Mean (ms) | p50 (ms) | p95 (ms) | p99 (ms) |")
    print("|---|---:|---:|---:|---:|---:|---:|")

    for runner in present_runners:
        t_walls: list[float] = []
        t_tputs: list[float] = []
        t_means: list[float] = []
        t_p50s: list[float] = []
        t_p95s: list[float] = []
        t_p99s: list[float] = []
        for t in trials:
            rows = grouped.get((runner, t), [])
            if not rows:
                continue
            lats = sorted(float(r["latency_ms"]) for r in rows)
            wall_ms = float(rows[0]["trial_wall_ms"])
            tput = (len(rows) / (wall_ms / 1000.0)) if wall_ms > 0.0 else 0.0
            t_walls.append(wall_ms)
            t_tputs.append(tput)
            t_means.append(statistics.mean(lats))
            t_p50s.append(percentile(lats, 0.50))
            t_p95s.append(percentile(lats, 0.95))
            t_p99s.append(percentile(lats, 0.99))

        print(
            f"| `{runner}` | {statistics.median(t_walls):.2f} | {statistics.median(t_tputs):.1f} | "
            f"{statistics.median(t_means):.4f} | {statistics.median(t_p50s):.4f} | "
            f"{statistics.median(t_p95s):.4f} | {statistics.median(t_p99s):.4f} |"
        )
    print()

    # 2. Accuracy Table (per category & overall)
    print("### Accuracy (All Trials Pooled)")
    print("| Runner | Category | TP | FP | FN | TN | Precision | Recall | F1 | FP Rate |")
    print("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|")

    all_ok = True
    for runner in present_runners:
        all_rows = [row for t in trials for row in grouped.get((runner, t), [])]
        by_cat: dict[str, list[dict[str, str]]] = defaultdict(list)
        for row in all_rows:
            by_cat[row["category"]].append(row)

        for cat in (*CATEGORIES, "OVERALL"):
            c_rows = all_rows if cat == "OVERALL" else by_cat.get(cat, [])
            if not c_rows:
                continue
            tp = sum(int(r["tp"]) for r in c_rows)
            fp = sum(int(r["fp"]) for r in c_rows)
            fn = sum(int(r["fn"]) for r in c_rows)
            tn = sum(int(r["tn"]) for r in c_rows)
            prec = 100.0 * safe_div(tp, tp + fp) if (tp + fp) > 0 else (100.0 if fp == 0 else 0.0)
            rec = 100.0 * safe_div(tp, tp + fn) if (tp + fn) > 0 else 100.0
            f1 = (2.0 * prec * rec / (prec + rec)) if (prec + rec) > 0 else (100.0 if (fp == 0 and fn == 0) else 0.0)
            fpr = 100.0 * safe_div(fp, fp + tn) if (fp + tn) > 0 else 0.0
            if fp > 0 or fn > 0:
                all_ok = False
            cat_label = f"**{cat}**" if cat == "OVERALL" else cat
            print(
                f"| `{runner}` | {cat_label} | {tp} | {fp} | {fn} | {tn} | "
                f"{prec:.2f}% | {rec:.2f}% | {f1:.2f}% | {fpr:.2f}% |"
            )
    print()

    # 3. Diagnostic Size & Approximate Token Reduction
    print("### Diagnostic Size & Approximate Token Reduction (Across `normalize` Logs)")
    print("| Runner | Scope | Items | Raw Bytes | Compact Bytes | Byte Reduction | Raw WS Tokens | Compact WS Tokens | WS Token Reduction | Raw BPE-Approx | Compact BPE-Approx | Approx Token Reduction |")
    print("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")

    for runner in present_runners:
        # Use trial 1 (deterministic across trials) or average per trial
        t0 = trials[0]
        rows = grouped.get((runner, t0), [])
        norm_rows = [r for r in rows if r["category"] == "normalize"]
        for scope, srows in (("normalize", norm_rows), ("overall", rows)):
            if not srows:
                continue
            rb = sum(int(r["raw_bytes"]) for r in srows)
            cb = sum(int(r["compact_bytes"]) for r in srows)
            rw = sum(int(r["raw_ws_tokens"]) for r in srows)
            cw = sum(int(r["compact_ws_tokens"]) for r in srows)
            ra = sum(int(r["raw_approx_tokens"]) for r in srows)
            ca = sum(int(r["compact_approx_tokens"]) for r in srows)
            b_red = 100.0 * (1.0 - safe_div(cb, rb)) if rb > 0 else 0.0
            w_red = 100.0 * (1.0 - safe_div(cw, rw)) if rw > 0 else 0.0
            a_red = 100.0 * (1.0 - safe_div(ca, ra)) if ra > 0 else 0.0
            print(
                f"| `{runner}` | {scope} | {len(srows)} | {rb} | {cb} | {b_red:.2f}% | "
                f"{rw} | {cw} | {w_red:.2f}% | {ra} | {ca} | {a_red:.2f}% |"
            )
    print()

    if not all_ok:
        print("RECOUNT FAILED: false positives or false negatives detected!", file=sys.stderr)
        return 1
    print("RECOUNT PASSED: 100.00% recall, 0.00% false-positive rate across all runners.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
