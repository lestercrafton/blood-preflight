# `blood-preflight` (`v0.1.0`)

[![License: MIT OR Apache-2.0](https://img.shields.io/badge/license-MIT%20OR%20Apache--2.0-blue.svg)](LICENSE-MIT)
[![Version: v0.1.0](https://img.shields.io/badge/version-v0.1.0-informational.svg)](workspace.blood)
[![Blood Toolchain: 0.0.21](https://img.shields.io/badge/blood-0.0.21%20tested%20%7C%200.0.25%20idioms-orange.svg)](workspace.blood)
[![Indexed on TensorBlock MCP Index](https://mcp-index.tensorblock.co/v1/servers/github-lestercrafton-blood-preflight-cc3a725d/badge.svg)](https://www.tensorblock.co/mcp/servers/github-lestercrafton-blood-preflight-cc3a725d)


Static cross-version (`0.0.21 -> 0.0.25`) compatibility checker, 18-rule cross-language habit & parse-error hint engine, `package.blood` `caps:`/`deps` auditor, and normalized JSON diagnostic adapter written in Anomaly's [Blood](https://github.com/anomalyco/blood) programming language, dual-licensed under **MIT OR Apache-2.0**.

> **Status**: Pre-alpha (`v0.1.0`). Compiled, linted, and verified offline against `blood 0.0.21 (#6a1e4800, store vintage #84dcf744)` on `macOS 15.8.2 (24H232)` (`arm64`) using `0.0.25`-compatible idioms and grounded in `anomalyco/blood` issues `#4790`, `#4872`, `#4123`, `#5817`, `#7804`, `#952`, and `#1601`.

---

## Overview: 4 Engines + Compile-Time Linear State Machine

`blood-preflight` catches Blood ecosystem pitfalls before or alongside `blood check` / `blood lint` / `blood test`, and compresses raw ANSI or multi-version compiler output into a single compact `blood-preflight/v1` JSON schema:

1. **Cross-Language Habit & Parse-Error Hint Engine (`core/src/habits.blood`, `#5817`/`#7804`)**: Single-pass lexer-backed scanner detecting **18** recurring Rust/Python/TypeScript/Go traps (`**`, `async fn`/`await`, `.startsWith`/`.endsWith`, `JSON.stringify`/`JSON.parse`, `String`/`Substring`, `/* */`, `import`/`from`/`use`, `as`, `let mut`, `===`/`!==`, `println!`, `std.collections`, `.iter()`, missing `namespace`, missing `pub`/`priv`, `::`, trailing `;`, bare `Some`/`Ok`/`Err`) while ignoring string literals (`"..."`, `"""..."""`, `r#"..."#`) and `//` line comments.
2. **Cross-Version `0.0.21 -> 0.0.25` Compatibility Analyzer (`core/src/compat.blood`, `#4790`, `#4872`)**: Detects **9** upgrade breaks (`OLDEST_CHECKOUT_PIN` `< 0.0.23`, `Self`/primitive type definitions, `#4872` triangular pair loops, VM-only `mut t: std.Tape` test signatures, removed `http.Pool`/`FetchRequest`, removed `Mutex.with_try`/`Shared.with_try`, removed `std.meta.value_stack`, custom `Fs` impls missing `nlink`, and `blood lint --json` v0-only consumers missing v1 `findings`).
3. **Manifest `caps:` & Dependency Auditor (`core/src/caps_audit.blood`, `#952`/`#1601`)**: Cross-checks `package.blood` `caps: [...]` / `test_caps` and `deps` / `test_deps` against `std.sys.*`, `std.os.*`, `std.net.*`, `kv.KvDb`, and ecosystem package references, flagging undeclared capabilities, over-broad unused grants, omitted `caps:`, invalid manifests, duplicate deps, and unlisted packages.
4. **Normalized JSON Diagnostic Adapter (`core/src/diag_norm.blood`, `#4123`)**: Strips ANSI escapes and compiler telemetry (`work`, `causes`, `answers`, `head`, `roots`), auto-detects raw ANSI text, `blood --json check`, early `ok:false` refusals, `blood lint --json` (v0 `diagnostics` and dual v0+v1 `findings` without double-counting), and `blood test --json`, emitting compact `NormalizedDiagnostic` entries with Blood fix hints and `trap_rule` annotations.
5. **Compile-Time Linear Audit State Machine (`core/src/linear.blood`)**: Enforces at compile time via linear structs `AuditPermit` and `CheckToken` (with `priv` fields) that every `audit` invocation traverses `Habits -> Compat -> Caps` before `emit_preflight_report` can construct a `PreflightReport`.

---

## Compiler & Runtime Compatibility

- **Verified Blood toolchain**: `blood 0.0.21 (#6a1e4800, store vintage #84dcf744)`
- **Verified host environment**: `macOS 15.8.2 (24H232)` on Apple M3 Max (16 CPUs, 48.0 GiB RAM), `Python 3.13.1` (`python3 -I`), `Node.js v25.4.0`
- **`0.0.25`-compatible idioms enforced across `core/` and `cli/`**:
  - Top-of-file `namespace` (`namespace core`, `namespace cli`) and explicit `pub`/`priv` visibility on all items and struct fields, with public accessor methods (`AuditPermit.id`, `CheckToken.stage`, `PreflightError.message`, etc.) for cross-package reads.
  - No user-defined types named `Self` or root primitives (`u8`..`u64`, `i8`..`i64`, `f32`, `f64`, `bool`, `str`).
  - No `#4872` triangular pair loops (`for i in 0..n { for j in (i+1)..n { ... } }`).
  - Release-compatible seeded property tests using `test "name" (seed: u64)` with `let t = std.tape.fresh(seed)` inside the body (passing across both `--engine vm` and `--release` for 256 seeds).
  - Strict single-pass `std.json.Cursor` parsing on all untrusted JSON inputs (rejecting duplicate keys including `\uXXXX` escapes via `Field.key_str()`, `NaN`/`Infinity`, trailing tokens, unknown fields, nesting depth `> 128`, and `> 1 MiB` payloads).
  - Overflow-safe integer math (`checked_add`, `checked_mul`, `saturating_add`, `saturating_sub`) and explicit `try { ... } catch` boundaries around live linear values.
  - Zero `unsafe` blocks and zero unaudited cryptography/TLS (`std.crypto`, `pkg/tls`, `pkg/jwt`, `std.hash` BLAKE3, `std.SecureMap.new()`).

---

## Architecture & Least-Privilege Containment

```text
blood-preflight/
├── workspace.blood                 # Toolchain "0.0.21", members ["core", "cli"]
├── Makefile                        # Offline pinned build, test, negative, MCP, bench & recount targets
├── core/                           # caps: [] (zero unsafe, zero I/O)
│   ├── package.blood
│   └── src/
│       ├── types.blood             # blood-preflight/v1 DTOs, Finding, PreflightReport, PreflightError
│       ├── linear.blood            # Linear AuditPermit / CheckToken stage machine
│       ├── lexer.blood             # Single-pass Blood lexer (strings, raw strings, // and /* */ comments)
│       ├── json_guard.blood        # Strict RFC 8259 Cursor validator & DTO decoder
│       ├── habits.blood            # 18 cross-language habit trap rules (#5817/#7804)
│       ├── compat.blood            # 9 0.0.21 -> 0.0.25 compatibility rules (#4790/#4872)
│       ├── caps_audit.blood        # Manifest caps:/deps & source capability auditor (#952/#1601)
│       ├── diag_norm.blood         # ANSI & Blood JSON normalizer + trap_rule enrichment (#4123)
│       ├── engine.blood            # Audit/Compat/Explain/Normalize entrypoints
│       └── core_tests.blood        # Unit & 256-seed property tests
├── cli/                            # caps: [.Stdio, .Env]
│   ├── package.blood
│   └── src/
│       ├── cli.blood               # Bounded 1 MiB one-shot CLI & 4 MiB NDJSON --session loop
│       └── cli_tests.blood         # CLI tests under Stdio.Capture & Env.Test
├── mcp_stdio.py                    # python3 -I stdlib-only stdio MCP bridge over --session
├── server.json                     # Official MCP Registry manifest (schema 2025-12-11)
├── negative/                       # 6 compile-time rejection fixtures (bench/verify_negative.py)
├── antigravity/blood-preflight/    # Antigravity plugin.json & mcp_config.json
├── agensi/                         # Offline python3 -I skill bundle (SKILL.md + preflight_verify.py + zip)
├── bench/                          # 500-fixture corpus, Python/Node baselines, optimization_notes, recount.py
└── LISTINGS.md                     # Ecosystem directory & community submission drafts
```

### Capability & Bridge Boundaries

- **`core/` (`caps: []`, zero `unsafe`)**: Pure computation over in-memory strings and byte slices; cannot perform filesystem, network, stdio, environment, clock, random, database, or FFI operations.
- **`cli/` (`caps: [.Stdio, .Env]`)**: Only reads stdin (`<= 1 MiB` one-shot, `<= 4 MiB` NDJSON session line with `<= 1 MiB` decoded fields) and CLI args (`std.os.args()` requires `.Env` in `blood 0.0.21`); strictly withholds `.Fs`, `.Net`, `.Process`, `.Clock`, `.Random`, `.Db`, `.Tty`, `.Scheduler`, and `.Ffi`.
- **`mcp_stdio.py` (`python3 -I`, stdlib only)**: Spawns `./cli/blood-preflight --session` with a `10.0 s` read timeout and automatic respawn, bounds stdin lines at `1,048,576` bytes (`readline(MAX_LINE_BYTES + 1)` + bounded drain), enforces a `60 calls / 10.0 s` sliding-window rate limit, rejects duplicate keys (including `\uXXXX` escapes), `NaN`/`Infinity`, and invalid UTF-8, sanitizes paths/tracebacks/env vars from errors, and exposes **4 strictly inline tools** (`additionalProperties: false`, zero filesystem path arguments): `preflight_audit`, `preflight_explain`, `preflight_compat`, and `preflight_normalize`.

---

## Quickstart

Always pin offline, non-updating toolchain settings when running Blood or Python locally:

```sh
export BLOOD_TOOLCHAIN_AUTO=0 BLOOD_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1
```

### Build & Verify (`Makefile`)

```sh
make check         # blood --json check
make lint          # blood lint
make test          # blood test (54 unit + CLI Stdio.Capture/Env.Test + property tests)
make test-prop     # blood test --seeds 256 --engine vm && --release (4/4 suites each)
make build         # blood build cli.main --release --opt 3 -o cli/blood-preflight
make negative      # 6/6 negative compiler fixtures via python3 -I bench/verify_negative.py
make test-mcp      # 11 black-box stdio MCP acceptance suites via python3 -I bench/test_mcp.py
make agensi-check  # Offline python3 -I agensi skill demo + example | verify
make bench         # 3 fresh interleaved trials on 500-fixture corpus (Blood/Python/Node)
make recount       # Reproduce accuracy, latency/throughput & token-reduction tables
```

### CLI Subcommands & Exit Codes (`./cli/blood-preflight`)

| Subcommand | Stdin Input | Exit `0` | Exit `1` | Exit `2` |
|---|---|---|---|---|
| `audit` | `{"source":str,"manifest"?:str\|null,"target_version"?:str,"file"?:str}` | `verdict == "clean"` (`ok: true`) | `verdict == "issues"` (`ok: false`) | CLI / size / JSON / schema error |
| `compat` | `{"source":str,"manifest"?:str\|null,"target_version"?:str,"file"?:str}` | `compatible == true` (`ok: true`) | `compatible == false` (`ok: false`) | CLI / size / JSON / schema error |
| `explain` | `{"text":str,"source"?:str\|null}` OR raw ANSI/JSON Blood compiler output | `0` diagnostics & `0` findings | Diagnostics or findings present | CLI / size / JSON / schema error |
| `normalize` | `{"raw":str}` OR raw ANSI/JSON Blood compiler output | `0` diagnostics (`ok: true`) | Diagnostics present (`ok: false`) | CLI / size / JSON / schema error |
| `--session` | NDJSON `{"op":"audit"\|"compat"\|"explain"\|"normalize"\|"ping", ...}` | Emits 1 JSON line per request (`exit_code: 0\|1\|2`); exits `0` on EOF | — | Malformed/oversize line emits `exit_code: 2` & keeps session alive |

Examples:

```sh
# 1. One-shot audit
printf '%s\n' '{"source":"namespace demo\n\npub fn add(a: u64, b: u64) -> u64 {\n    a.saturating_add(b)\n}\n","manifest":"Package {\n    name: \"demo\"\n    caps: []\n}\n","target_version":"0.0.25","file":"demo.blood"}' \
  | ./cli/blood-preflight audit

# 2. Explain raw ANSI compiler error alongside source
printf '[check] rejected syntax_error: unexpected token `*`\n --> input.blood:3:15\n3 |     let x = 2 ** 8\n' \
  | ./cli/blood-preflight explain

# 3. Persistent NDJSON --session
printf '%s\n' '{"op":"ping"}' '{"op":"compat","source":"namespace t\npub fn f(n: u64) { for i in 0u64..n { for j in (i+1u64)..n {} } }","target_version":"0.0.25"}' \
  | ./cli/blood-preflight --session
```

### Stdio MCP Bridge & Agensi Skill

```sh
# Stdio MCP server (4 bounded inline tools, zero filesystem paths)
PYTHONDONTWRITEBYTECODE=1 python3 -I mcp_stdio.py

# Offline Agensi companion verifier (agensi/blood-preflight-skill-v0.1.0.zip)
PYTHONDONTWRITEBYTECODE=1 python3 -I agensi/blood-preflight-check/scripts/preflight_verify.py demo
PYTHONDONTWRITEBYTECODE=1 python3 -I agensi/blood-preflight-check/scripts/preflight_verify.py example \
  | PYTHONDONTWRITEBYTECODE=1 python3 -I agensi/blood-preflight-check/scripts/preflight_verify.py verify
```

Editor MCP configs live in `antigravity/blood-preflight/{plugin.json,mcp_config.json}`, and the MCP Registry manifest (`2025-12-11` schema) lives in `server.json`.

---

## Exact Rules & Normalized Schema (`blood-preflight/v1`)

### 1. Cross-Language Habit Rules (`core/src/habits.blood` — 18 Rules)

All rules run over tokens outside string literals (`"..."`, `"""..."""`, `r#"..."#`, `b"..."`, `'...'`) and `//` line comments; `/*` emits `TRAP_BLOCK_COMMENT` once and skips to `*/` without cascading inner traps.

| # | `rule_id` | Trigger | Replacement Hint |
|---:|---|---|---|
| 1 | `TRAP_POW_OP` | `**` operator | Repeated multiplication or `std.math` helpers |
| 2 | `TRAP_ASYNC_FN` | `async fn` or standalone `await` | `std.tasks`, `fork`, and `Channel`/`Sink` |
| 3 | `TRAP_CAMEL_STARTS_ENDS_WITH` | `.startsWith(` or `.endsWith(` | `.starts_with(...)` / `.ends_with(...)` |
| 4 | `TRAP_JSON_JS_API` | `JSON.stringify` or `JSON.parse` | `std.json.encode`, `std.json.decode<T>`, or `std.json.Cursor` |
| 5 | `TRAP_STRING_TYPE` | `String`/`Substring` type or constructor (excludes `.String` / `Token.String`) | `str`, `view str`, or `std.bytes.Bytes` |
| 6 | `TRAP_BLOCK_COMMENT` | `/* ... */` block comment | Use `//` or `///` line comments |
| 7 | `TRAP_IMPORT_FROM` | Leading `import `, `from ... import`, or `use ...::` | Declare `namespace` and use dot paths (`std.text.trim`) |
| 8 | `TRAP_AS_CAST` | Standalone `as` cast between expr and type | `.to_u64()`, `.to_i64()`, `.to_u8()`, `.to_f64()`, etc. |
| 9 | `TRAP_LET_MUT` | `let mut ` binding | Plain `let` (locals are reassignable; `mut` is for borrows) |
| 10 | `TRAP_TRIPLE_EQ` | `===` or `!==` | `==` or `!=` |
| 11 | `TRAP_PRINTLN_MACRO` | `println!`, `eprintln!`, `format!`, or `vec!` | `std.sys.Stdio.eprintln`, `"$x"` interpolation, or `Vec.new()` |
| 12 | `TRAP_STD_COLLECTIONS` | `std.collections` or `std::collections` | `@prelude` (`Vec`/`Map`/`Set`) or `std.OrderedMap`/`VecDeque`/`SecureMap` |
| 13 | `TRAP_ITER_METHOD` | `.iter()`, `.into_iter()`, or `.iter_mut()` | `for x in xs` / `mut xs` / `move xs`, `.map`, `.filter`, `.fold` |
| 14 | `TRAP_MISSING_NAMESPACE` | Missing top-level `namespace <pkg>` | Add `namespace <pkg>` at top of file |
| 15 | `TRAP_MISSING_VISIBILITY` | Top-level `fn`/`struct`/`enum`/`trait`/`type`/`const`/`linear` without `pub`/`priv` | Prefix with explicit `pub` or `priv` |
| 16 | `TRAP_RUST_PATH_SEP` | `::` path separator | Dot paths (`std.Vec`, `Option.Some(x)`) |
| 17 | `TRAP_SEMICOLON_STMT` | Trailing `;` on statement lines (exempts `[T; N]` and bodyless signatures) | Omit `;` at statement ends |
| 18 | `TRAP_BARE_SOME_OK` | Bare `Some(`, `Ok(`, `Err(` in expression position (exempts `match`/`is`/`let ... else` patterns) | `.Some(x)` / `.Ok(v)` / `.Err(e)` or `Option.Some(x)` |

### 2. Cross-Version `0.0.21 -> 0.0.25` Compatibility Rules (`core/src/compat.blood` — 9 Rules)

| # | `rule_id` | Trigger | Migration Guidance |
|---:|---|---|---|
| 1 | `COMPAT_OLD_TOOLCHAIN_PIN` | `toolchain: "0.0.X"` (`X < 23`) when `target_version >= 0.0.23` | Update pin for `0.0.25` (`OLDEST_CHECKOUT_PIN` rejects `< 0.0.23`) |
| 2 | `COMPAT_SELF_OR_PRIMITIVE_TYPE_DEF` | User type named `Self`, `u8`..`u128`, `i8`..`i128`, `f32`, `f64`, `bool`, `str`, `usize`, `isize` | Rename user type (`0.0.25` reserves `Self` & primitive names) |
| 3 | `COMPAT_TRIANGULAR_PAIR_LOOP` | Nested `for j in (i + 1)..` inside `for i in ...` (`#4872`) | Flatten with `loop (...)` or extract an inner helper function |
| 4 | `COMPAT_VM_ONLY_TEST_TAPE` | `test "..." (... std.Tape)` parameter | Use `test "name" (seed: u64)` + `std.tape.fresh(seed)` for `--release` |
| 5 | `COMPAT_HTTP_POOL_REMOVED` | `http.Pool` or `FetchRequest` | Migrate to `pool` package and updated `http` client API |
| 6 | `COMPAT_MUTEX_WITH_TRY_REMOVED` | `.with_try(`, `Mutex.with_try`, or `Shared.with_try` | Use `Mutex.with`/`try_with` or `Shared.with_mutex`/`try_with_mutex` |
| 7 | `COMPAT_META_VALUE_STACK_REMOVED` | `std.meta.value_stack` | Remove internal meta stack access |
| 8 | `COMPAT_FS_IMPL_MISSING_NLINK` | `impl`/`layer` for `Fs` / `std.sys.Fs` omitting `nlink` (exempts `..` forwarding) | Populate `nlink` in `Stat`/metadata implementations |
| 9 | `COMPAT_LINT_JSON_SCHEMA_V0_V1` | Consuming `blood lint --json` v0 `diagnostics`/`blocked_callers` without `findings`/`suggestion` | Handle v1 `findings` (`rule`, `def_name`, `suggestion`) alongside v0 |

### 3. Manifest `caps:` & Dependency Audit Rules (`core/src/caps_audit.blood` — 6 Rules)

Checks `Package { ... }` `caps: [...]`, `test_caps`, `deps`, and `test_deps` against `11` capability tokens (`.Fs`, `.Net`, `.Process`, `.Env`, `.Stdio`, `.Tty`, `.Clock`, `.Random`, `.Db`, `.Scheduler`, `.Ffi`) and known Blood ecosystem packages (exempting `test` blocks with `provide { std.sys.MemFs | Stdio.Capture | Stdio.Null | Env.Test | Clock.Fixed | Clock.Test | Random.Fixed | Fs.Empty }` and local bindings):

- `CAPS_UNDECLARED` (`error`): source uses a capability not in `declared_caps` (or `test_caps` inside `test`).
- `CAPS_OVERBROAD_UNUSED` (`warning`): explicit `caps:` grants a capability never referenced in source.
- `CAPS_OMITTED` (`warning`): `Package { ... }` omits `caps:` entirely.
- `CAPS_MANIFEST_INVALID` (`error`): supplied manifest is empty or malformed.
- `DEPS_UNLISTED_PACKAGE` (`error`): source calls `<pkg>.<Member>` for a known ecosystem package missing from `deps`/`test_deps`.
- `DEPS_DUPLICATE` (`error`): same package listed in both `deps` and `test_deps`.

### 4. Normalized Diagnostic Schema (`blood-preflight/v1`)

`normalize` and `explain` auto-detect `source_format` (`ansi_text`, `blood_check_json`, `blood_check_refusal`, `blood_lint_v0`, `blood_lint_v1`, `blood_lint_v0_v1` — preferring `findings` without double-counting `diagnostics`, `blood_test_json`, `toolchain_error`, `clean`) and emit compact `NormalizedDiagnostic` records (for `explain`, shown below, `ExplainReport` also includes `source_findings`):

```json
{
  "schema_version": "blood-preflight/v1",
  "ok": false,
  "exit_code": 1,
  "source_format": "ansi_text",
  "count": 1,
  "errors": 1,
  "warnings": 0,
  "diagnostics": [
    {
      "stage": "check",
      "severity": "error",
      "code": "syntax_error",
      "file": "input.blood",
      "line": 3,
      "col": 15,
      "symbol": "",
      "message": "unexpected token `*`",
      "hint": "Check Blood syntax: use // comments (not /* */), omit trailing ';', use dot paths (not '::'), and parenthesize closures in control-flow headers.",
      "trap_rule": "TRAP_POW_OP"
    }
  ],
  "source_findings": []
}
```

---

## Optimization & 500-Fixture Benchmark Results

All numbers below are reproduced offline from `bench/results/trial_{1,2,3}.csv` and `bench/results/environment.json` via `python3 -I bench/recount.py`, and from `bench/optimization_notes.md`:

- **Environment**: Apple M3 Max (16 CPUs, 48.0 GiB RAM), `macOS 15.8.2 (24H232)`, `blood 0.0.21 (#6a1e4800, store vintage #84dcf744)`, `Python 3.13.1`, `Node.js v25.4.0`.
- **Corpus (`bench/fixtures/corpus_500.jsonl`)**: 500 deterministic fixtures (`150` clean Blood files modeled on `blood-cassette`/`blood-mcp-http` idioms + matching `package.blood`, `150` cross-language habit traps across all 18 rules, `100` `0.0.21 -> 0.0.25` compat breaks across all 9 rules, `50` `caps:`/`deps` mismatch fixtures, `50` raw ANSI & bloated `blood --json` diagnostic logs), run across 3 fresh interleaved trials with 5 warmup items per runner.

### 1. Iterative Optimization Pass (`bench/optimization_notes.md`)

1. **Opt 1 (Single-pass `std.json.Cursor` & reusable ANSI buffer)**: Eliminated redundant `probe.next_doc()` / recursive pre-scans in `json_guard.blood` and collapsed 4-pass diagnostic JSON decoding to 1 pass with a single reusable `Bytes` ANSI scratch buffer in `diag_norm.blood`.
2. **Opt 2 (Pre-sized buffers, SIMD comment scan & zero-copy ASCII `--session`)**: Pre-sized lexer/finding/session `Bytes` and `Vec` buffers, added SIMD `find_byte_in(..., 10u8)` for `//` comments and first-byte `tok_eq` rejection in `lexer.blood`, length-bucketed habit/cap checks (`caps_audit.blood` zero-alloc slice matching), and added a `std.bytes.find_non_ascii` zero-copy `--session` parser in `cli.blood`.

| Workload | Stage | Wall (ms) | Throughput (items/s) | p50 (ms) | p95 (ms) |
|---|---|---:|---:|---:|---:|
| Interactive `blood_session` (500 items, median of 3) | Before (Baseline) | `18.53` | `26,987.6` | `0.0168` | `0.0911` |
| Interactive `blood_session` (500 items, median of 3) | After Opt 1 | `16.61` | `30,095.7` | `0.0155` | `0.0872` |
| Interactive `blood_session` (500 items, median of 3) | After Opt 2 (Opt bench) | `17.52` | `28,545.4` | `0.0154` | `0.0855` |
| 5,000-item batched `--session` (CPU isolation) | After Opt 1 | `125.57` | `39,818.2` | — | — |
| 5,000-item batched `--session` (CPU isolation) | After Opt 2 (Final) | **`89.70` / `89.82`** (best / med) | **`55,741.2` / `55,667.5`** (+40.0% / +39.8%) | — | — |

### 2. Head-to-Head Latency & Throughput (`python3 -I bench/recount.py`, Median Across 3 Trials)

| Runner | Wall (ms) | Throughput (items/s) | Mean (ms) | p50 (ms) | p95 (ms) | p99 (ms) |
|---|---:|---:|---:|---:|---:|---:|
| `blood_session` | `15.75` | **`31,755.4`** | `0.0242` | **`0.0147`** | `0.0757` | `0.0980` |
| `blood_oneshot` | `1,298.76` | `385.0` | `2.5306` | `2.4479` | `3.3087` | `3.7174` |
| `node_session` | `87.87` | `5,690.2` | `0.1623` | `0.1022` | `0.4403` | `1.0425` |
| `node_oneshot` | `32,108.37` | `15.6` | `64.1276` | `63.8387` | `67.9027` | `70.0513` |
| `python_session` | `331.51` | `1,508.2` | `0.6487` | `0.2938` | `2.9714` | `3.1404` |
| `python_oneshot` | `21,521.69` | `23.2` | `42.9207` | `42.6849` | `46.5613` | `48.2810` |

- `blood_session` is **5.58× faster** in throughput (**6.95×** lower p50) than `node_session`, and **21.06× faster** (**19.99×** lower p50) than `python_session`.
- `blood_oneshot` is **16.59× faster** in throughput (**17.44×** lower p50) than `python_oneshot`, and **24.68× faster** (**26.08×** lower p50) than `node_oneshot`.

### 3. Corpus Accuracy (3 Trials Pooled = 1,500 Evaluations per Runner)

All 6 runners (`blood_session`, `blood_oneshot`, `python_session`, `python_oneshot`, `node_session`, `node_oneshot`) achieved identical accuracy across all 5 categories:

| Category | TP | FP | FN | TN | Precision | Recall | F1 | FP Rate |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `clean` | `0` | `0` | `0` | `450` | `100.00%` | `100.00%` | `100.00%` | `0.00%` |
| `habits` | `450` | `0` | `0` | `0` | `100.00%` | `100.00%` | `100.00%` | `0.00%` |
| `compat` | `300` | `0` | `0` | `0` | `100.00%` | `100.00%` | `100.00%` | `0.00%` |
| `caps` | `150` | `0` | `0` | `0` | `100.00%` | `100.00%` | `100.00%` | `0.00%` |
| `normalize` | `150` | `0` | `0` | `0` | `100.00%` | `100.00%` | `100.00%` | `0.00%` |
| **OVERALL** | **`1,050`** | **`0`** | **`0`** | **`450`** | **`100.00%`** | **`100.00%`** | **`100.00%`** | **`0.00%`** |

### 4. Diagnostic Size & Approximate Token Reduction (50 `normalize` Logs)

Measured identically across all 6 runners (`BPE-approx` defined as `(len(utf8_bytes) + 3) // 4`):

| Metric | Raw Logs | Compact `blood-preflight/v1` | Reduction |
|---|---:|---:|---:|
| **Bytes** | `48,128` | `22,695` | **`52.84%`** |
| **Whitespace tokens** | `1,359` | `969` | **`28.70%`** |
| **BPE-approx tokens** | `12,052` | `5,690` | **`52.79%`** |

---

## Negative Compiler Proofs & MCP / Agensi Verification

### Negative Compiler Fixtures (`make negative` — `6/6` Rejected)

`python3 -I bench/verify_negative.py` compiles 6 isolated workspaces with `blood --json check` and verifies exact compiler refusals:

| Fixture | Expected & Verified Error Code | Invariant Proven |
|---|---|---|
| `negative/linear_permit_skipped.txt` | `linear_not_consumed` | Cannot drop a linear `AuditPermit` without completing stages |
| `negative/linear_token_double_use.txt` | `use_after_move` | Cannot double-consume a linear `CheckToken` |
| `negative/cli_fs_escape.txt` | `service_wiring` | `cli/` (`caps: [.Stdio, .Env]`) cannot access `std.sys.Fs` |
| `negative/core_stdio_escape.txt` | `service_wiring` | `core/` (`caps: []`) cannot wire or invoke `std.sys.Stdio` |
| `negative/immutable_borrow_mut.txt` | `cannot_mutate_immutable_borrow` | Non-`mut` bindings/borrows cannot be mutated |
| `negative/unhandled_preflight_error.txt` | `unhandled_failure` | Callers cannot ignore `fails { PreflightError }` without handling |

### MCP Bridge & Agensi Skill Checks

- `make test-mcp`: `11/11` black-box acceptance suites pass against `python3 -I mcp_stdio.py` (handshake & 4 inline schemas with `additionalProperties: false`, `preflight_audit`, `preflight_explain`, `preflight_compat`, `preflight_normalize`, strict JSON rejections for duplicate keys / `\u0061` escapes / `NaN` / `Infinity` / invalid UTF-8, `> 1 MiB` line rejection + stream recovery, schema violations, backend error sanitization with zero path/env/traceback leaks, `60/10s` sliding-window rate limit, and zero `__pycache__`/`*.pyc` creation).
- `make agensi-check`: `python3 -I agensi/blood-preflight-check/scripts/preflight_verify.py` passes `demo` (`14/14` offline checks) and `example | verify` (`exit_code: 0`, `verdict: "clean"`), packaged in `agensi/blood-preflight-skill-v0.1.0.zip`.

---

## What This Does Not Prove

- **Static preflight only — does not replace `blood check`, `blood lint`, or `blood test`**: `blood-preflight` performs lexical, manifest, and diagnostic normalization checks over supplied inline text. It does not perform full type inference, borrow/linearity checking, effect/provider resolution, or codegen, and cannot verify runtime behavior or dynamic macro-free semantics across unsubmitted project files.
- **Compiled only on Blood `0.0.21` locally**: All Blood builds, tests, negative fixtures, and benchmarks were executed against `blood 0.0.21 (#6a1e4800, store vintage #84dcf744)`. The `0.0.21 -> 0.0.25` rules (`COMPAT_*`) are grounded in `anomalyco/blood` issue specifications and changelogs (`#4790`, `#4872`, `#4123`, etc.) rather than compiled or validated against a live `0.0.25` Blood compiler binary.
- **Synthetic/idiom-based 500-fixture corpus**: `bench/fixtures/corpus_500.jsonl` consists of deterministically generated fixtures authored from Blood `0.0.21` rules, issue specifications, and `blood-cassette`/`blood-mcp-http` idioms rather than an unbiased external crawl of wild Blood repositories; `100.00%` recall and `0.00%` FP reflect accuracy on that fixture corpus and do not guarantee zero false positives or zero false negatives on arbitrary unseen codebases.
- **Same-machine stdlib baselines**: `bench/baseline.py` and `bench/baseline.mjs` are stdlib implementations written for comparison on the same Apple M3 Max / macOS 15.8.2 host, and `mcp_stdio.py` / `preflight_verify.py` are stdlib Python wrappers whose security/boundary invariants are tested via black-box suites rather than Blood's compiler-checked `caps:`/`linear` guarantees.
- **Bounded 1 MiB payloads**: One-shot CLI inputs, decoded `--session` payload fields, and `mcp_stdio.py` lines are capped at `1,048,576` bytes (`4,194,304` bytes for raw `--session` NDJSON wrapper lines); larger files are rejected cleanly rather than buffered unboundedly.

---

## License

Dual-licensed under **MIT OR Apache-2.0** ([`LICENSE-MIT`](LICENSE-MIT), [`LICENSE-APACHE`](LICENSE-APACHE)).
