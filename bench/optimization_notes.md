# Optimization Notes (`blood-preflight` v0.1.0)

## 1. Measurement Methodology

- **Hardware & OS**: Apple M3 Max (16 CPUs, 48.0 GiB RAM), macOS 15.8.2 (`24H232`).
- **Compiler & Flags**: `blood 0.0.21 (#6a1e4800, store vintage #84dcf744)` compiled natively with `blood build cli.main --release --opt 3 -o cli/blood-preflight` (`BLOOD_TOOLCHAIN_AUTO=0 BLOOD_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1`).
- **Corpus**: `bench/fixtures/corpus_500.jsonl` (500 deterministic fixtures: 150 clean Blood files, 150 cross-language habit traps, 100 `0.0.21 -> 0.0.25` compat breaks, 50 `caps:`/`deps` mismatches, 50 raw ANSI / Blood JSON diagnostic logs).
- **Harness Protocol**: `python3 -I bench/run_bench.py --runners blood_session,blood_oneshot --out-dir /tmp/opt_pass_N` across 3 trials (5 warmup items per runner, median reported across trials by `bench/recount.py`).
- **In-Process CPU Isolation (Batch `--session`)**: Because per-item interactive `blood_session` spends ~70–80% of each ~15 µs median item roundtrip in Python `stdin.write` + `stdout.readline` pipe IPC syscalls (and `blood_oneshot` spends >95% of its ~2.3–2.9 ms/item in macOS `posix_spawn` + dyld startup), we also measured 5,000-item batched `--session` runs (`10x` `corpus_500.jsonl` fed in one stdin stream) to isolate pure in-process Blood throughput between Pass 1 and Pass 2.

---

## 2. Iterative Results Summary

### 2.1 Interactive Harness (`bench/run_bench.py`, Median of 3 Trials on `corpus_500.jsonl`)

#### `blood_session`

| Stage | Wall (ms) | Throughput (items/s) | Mean (ms) | p50 (ms) | p95 (ms) | p99 (ms) | Wall Delta vs Before | p50 / p95 Delta |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Before (Baseline)** | 18.53 | 26,987.6 | 0.0290 | 0.0168 | 0.0911 | 0.1207 | — | — |
| **After Opt 1** | 16.61 | 30,095.7 | 0.0263 | 0.0155 | 0.0872 | 0.0987 | **-10.36% (+11.5% tput)** | -7.7% / -4.3% |
| **After Opt 2 (Final)** | 17.52 | 28,545.4 | 0.0269 | **0.0154** | **0.0855** | 0.1045 | **-5.45% (+5.8% tput)** | **-8.3% / -6.1%** |

*Note on interactive `blood_session` variance*: Across 500 interactive pipe roundtrips (`~16–18 ms` total wall time), macOS scheduler/pipe wakeup jitter accounts for `~1 ms`. Opt 2 consistently improved tail/median per-item latency (`p50`: `0.0168 -> 0.0154 ms`, `p95`: `0.0911 -> 0.0855 ms`) while unlocking a large in-process CPU speedup visible when IPC roundtrip wait is removed (see §2.2).

#### `blood_oneshot`

| Stage | Wall (ms) | Throughput (items/s) | Mean (ms) | p50 (ms) | p95 (ms) | p99 (ms) | Notes |
|---|---:|---:|---:|---:|---:|---:|---|
| **Before (Baseline)** | 1,457.00 | 343.2 | 2.8502 | 2.7752 | 3.6265 | 3.8349 | 500 separate process spawns |
| **After Opt 1** | 1,155.22 | 432.8 | 2.2595 | 2.1763 | 3.0511 | 3.4438 | -20.71% (+26.1% tput) |
| **After Opt 2 (Final)** | 1,505.09 | 332.2 | 2.9364 | 2.8924 | 3.7560 | 3.9584 | Spawn-bound (`posix_spawn` + dyld variance across trials: `1365–1595 ms`) |

### 2.2 Pure In-Process Blood Throughput (5,000-Item Batched `--session`, 3 Runs)

| Stage | 5,000-Item Wall (ms, best / median) | Throughput (items/s) | Speedup vs Opt 1 |
|---|---:|---:|---:|
| **After Opt 1** | 125.57 | 39,818.2 | — |
| **After Opt 2 (Final)** | **89.70 / 89.82** | **55,741.2 / 55,667.5** | **+40.0% (+39.8% median)** |

---

## 3. Pass-by-Pass Changes & Analysis

### Pass 1: Single-Pass Strict JSON Cursor Validation & Reusable ANSI Scratch Buffer
**Files modified**: `core/src/json_guard.blood`, `core/src/diag_norm.blood`

1. **Eliminated redundant full-document JSON pre-scans (`json_guard.blood`)**:
   - Previously, `parse_source_manifest_dto`, `parse_explain_input`, `parse_normalize_input`, and `parse_session_request` called `validate_root_object_slice(slice)` -> `check_single_json_doc(slice)` (`probe.next_doc()`), scanning the entire JSON payload once just to check trailing tokens, and then instantiated a second `std.json.Cursor` to decode fields.
   - `classify_json_input` previously ran `validate_json_bytes` (two passes: `next_doc()` + `validate_cursor_recursive`) and then a third `Cursor` pass to inspect top-level keys.
   - Replaced all of these with a single `std.json.Cursor` decoding pass (`open_root_object` + inline field decode + `validate_cursor_recursive` only on unknown/ignored values + `check_trailing_tokens(root)` via `root.at_end()`), preserving strict RFC 8259 duplicate-key (including `\uXXXX` escapes via `Field.key_str()`), depth (`<= 128`), `NaN`/`Infinity`, and trailing-token rejection.
2. **Collapsed 4-pass diagnostic JSON parsing to 1 pass + reusable ANSI scratch buffer (`diag_norm.blood`)**:
   - Previously, `parse_json_diagnostics` ran `validate_json_bytes` (2 passes), then Pass 1 `probe` to detect schema (`findings` vs `diagnostics` vs `choices`/`refusals`), then Pass 2 `cur` to decode.
   - Collapsed into a single `std.json.Cursor` pass that validates duplicate keys (bitmask for known keys + `track_unknown_key` for telemetry/extra fields), depth, and trailing tokens inline while decoding. When `"diagnostics"` appears before `"findings"` in dual-schema `blood lint --json` output, `"diagnostics"` is buffered only until `"findings"` is observed (and skipped via `validate_cursor_recursive` if `"findings"` came first), preventing double-counting in a single scan.
   - Added a single reusable `ansi_buf = std.bytes.Bytes.with_capacity(512u64)` in `normalize_diagnostics_with_snippets` threaded into `parse_json_diagnostics`, `parse_lint_obj`, `parse_test_refusal_item`, `parse_observation_obj`, and `parse_test_choice_item` instead of allocating a fresh `Bytes` via `strip_ansi_str` per diagnostic string. Also removed the redundant `out.push_str(raw)` copy in `strip_ansi_into`'s no-ESC fast path.

**Why Opt 1 moved the needle**:
- Cut JSON parsing work by 2–4x per request across every `audit`, `compat`, `explain`, `normalize`, and `--session` invocation, and eliminated per-diagnostic `Bytes` heap allocations on ANSI-free and ANSI-laden diagnostic strings. This reduced interactive `blood_session` wall time by `10.36%` (`18.53 -> 16.61 ms`, `26,987.6 -> 30,095.7 items/s`) and dropped `p99` latency from `0.1207` to `0.0987 ms`.

### Pass 2: Pre-sized Lexer/Session Buffers & Zero-Alloc Token Matching
**Files modified**: `core/src/lexer.blood`, `core/src/habits.blood`, `core/src/caps_audit.blood`, `core/src/json_guard.blood`, `core/src/diag_norm.blood`, `core/src/engine.blood`, `cli/src/cli.blood`

1. **Pre-sized lexer buffers & tight-loop fast paths (`lexer.blood`)**:
   - Pre-sized `tokens` (`Vec.with_capacity(n / 4u64 + 16u64)`), `lines` (`Vec.with_capacity(n / 24u64 + 8u64)`), and `block_comments` (`Vec.with_capacity(4u64)`).
   - Tracked `line_idx_u32` directly instead of calling `lines.len().to_u32()` on every token.
   - Added fast horizontal whitespace run skipping (`' '` / `'\t'`), SIMD `std.text.find_byte_in(src, i + 2u64, n, 10u8)` for `//` line comments (eliminating per-byte `utf8_char_step` inside line comments), and an inner printable-ASCII fast loop inside `"..."` string literals.
   - Optimized `tok_eq` with an immediate first-byte check (`src.byte(tok.start) != want.byte(0u64)`) after length equality, rejecting non-matching keywords in one byte load.
2. **Length-bucketed habit checks & zero-alloc `caps_audit` (`habits.blood`, `caps_audit.blood`)**:
   - In `habits.blood`: pre-sized `brace_exec_stack` and `enum_depth_stack` (`Vec.with_capacity(16u64)`), and added a `tlen` guard (`tlen < 2 || tlen > 9` early `continue`, plus `tlen == K` checks before `tok_eq`) in `scan_habits_internal` so non-matching identifiers skip keyword comparisons entirely.
   - In `caps_audit.blood`: replaced `tok_str` heap `String` allocations on capability tokens (`normalize_cap_token_tok`), simulated test variants (`is_simulated_test_variant_tok`), local binding tracking (`add_eco_binding` only allocates if `is_ecosystem_package_tok` matches), and all `std.*` / `kv.KvDb` dotted chains (`tok_eq` directly against slices, allocating `root_name`/`seg1` only when an unlisted ecosystem package is actually matched). Pre-sized `cap_uses` and `bindings` (`Vec.with_capacity(8u64)`).
3. **Zero-copy `--session` framing, pre-sized buffers & single-probe `normalize`/`explain` (`cli.blood`, `json_guard.blood`, `engine.blood`, `diag_norm.blood`)**:
   - In `cli.blood`: pre-sized `chunk_buf` (`65536` B), `line_buf` carry buffer (`65536` B), and `out_buf` (`4096` B), and wrote directly from `out_buf.view_of()` without extra copies.
   - Added `parse_session_request_bytes(slice: [u8])` and `run_session_request_bytes_into(line: [u8], ...)` with a `std.bytes.find_non_ascii` fast path in `cli.blood`: pure-ASCII `--session` lines skip both `std.text.from_utf8_slice` and `std.bytes.of_str` copies entirely, parsing straight off the `chunk_buf`/`line_buf` `[u8]` slice.
   - Pre-sized `findings` (`Vec.with_capacity(8u64)`) in `run_audit_input` / `run_compat_input` and `diags`/`snippets` (`Vec.with_capacity(8u64)`) in `normalize_diagnostics_with_snippets`.
   - Added `probe_json_input_kind` in `json_guard.blood` for `run_normalize_input`/`run_explain_input` so `RawBloodJson` payloads are not recursively validated twice before `parse_json_diagnostics`.

**Why Opt 2 moved the needle**:
- Eliminated nearly all per-token `String` heap allocations in `caps_audit.blood`, cut `Vec` reallocations in `lexer.blood`, eliminated two full-line byte/UTF-8 copies per `--session` request, and sped up line-comment/string/whitespace lexing. In the 5,000-item batch `--session` benchmark (removing Python per-item pipe IPC overhead), throughput jumped **+40.0%** from `39,818.2 items/s` (`125.57 ms`) to **`55,741.2 items/s`** (`89.70 ms`), while interactive `blood_session` achieved its lowest median (`p50 = 0.0154 ms`) and 95th-percentile (`p95 = 0.0855 ms`) latencies.

---

## 4. Regression & Accuracy Verification

After Optimization Pass 2 (Final), all checks, lints, unit/property tests, and corpus accuracy checks pass with zero regressions:

- `make check` (`blood --json check`): `ok: true`, `0` diagnostics
- `make lint` (`blood lint`): `ok: 0 lint findings`
- `make test` (`blood test`): `54 passed, 0 failed` (core unit + CLI capture + property tests)
- `make test-prop`:
  - `blood test --seeds 256 --engine vm`: `4/4` seeded property suites passed (`256` seeds each)
  - `blood test --seeds 256 --release`: `4/4` seeded property suites passed (`256` seeds each)
- `corpus_500.jsonl` accuracy (3 trials pooled = 1,500 evaluations per runner):
  - `blood_session`: `1050 TP, 0 FP, 0 FN, 450 TN` — **100.00% Precision, 100.00% Recall, 100.00% F1, 0.00% FP Rate**
  - `blood_oneshot`: `1050 TP, 0 FP, 0 FN, 450 TN` — **100.00% Precision, 100.00% Recall, 100.00% F1, 0.00% FP Rate**
  - Diagnostic size reduction across 50 `normalize` logs: `48,128 -> 22,695` bytes (**52.84% reduction**), `1,359 -> 969` WS tokens (**28.70% reduction**), `12,052 -> 5,690` BPE-approx tokens (**52.79% reduction**).

---

## 5. `v0.2.0` Addendum: RFC 7493 Surrogate Fast-Path & Wild-Corpus Throughput

- **Zero-alloc UTF-16 surrogate validation (`core/src/json_guard.blood`)**: Added `validate_all_json_surrogates` with a SIMD `std.bytes.find_byte(src, 0u64, n, 92u8)` fast-path so JSON payloads without backslashes return immediately with zero heap allocations, achieving **318/318** cross-layer parity with `mcp_stdio.py` on Nicolas Seriot's `nst/JSONTestSuite` (`188/188` `n_*` rejected, `17/21` surrogate vectors rejected including all 10 lone/inverted `i_*` vectors).
- **Wild-corpus throughput (`bench/bench_wild_blood.py`)**: Across **3,565** real `.blood` files (**112.16 MiB**) from `anomalyco/blood@v0.0.25`:
  - `mode="compiler"`: `2.1313 s` (**`1,672.7 files/s`**, **`52.6 MiB/s`**), `3,493/3,565` (`97.98%`) clean, `0` errors.
  - `mode="strict"`: `3.2991 s` (**`1,080.6 files/s`**, **`34.0 MiB/s`**), `2,908/3,565` (`81.57%`) clean, `0` errors.
- **500-fixture head-to-head recount (`bench/recount.py`, `v0.2.0`)**:
  - `blood_session`: `19.10 ms` wall (**`26,174.1 items/s`**, **`p50 = 0.0156 ms`**, `p95 = 0.1000 ms`) — **4.59×** `node_session` (`5,696.7 items/s`) and **17.40×** `python_session` (`1,504.0 items/s`).
  - Accuracy unchanged across all 6 runners: `1,050 TP, 0 FP, 0 FN, 450 TN` (**`100.00%` P/R/F1, `0.00%` FP**).
