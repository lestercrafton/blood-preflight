# Ecosystem Listings & Submission Copy (`blood-preflight v0.1.0`)

> **Local-only staging kit**: All submission drafts below are synced with the M5 `python3 -I bench/recount.py` benchmark results and ready for manual submission. No external PRs, issues, or posts have been published automatically. Verified locally against `blood 0.0.21 (#6a1e4800, store vintage #84dcf744)`.

---

## 1. `hashgraph-online/awesome-blood`

```markdown
- [blood-preflight](https://github.com/lestercrafton/blood-preflight) - Cross-version (`0.0.21 -> 0.0.25`) Blood compatibility checker, `package.blood` capability/dependency auditor, 18-rule cross-language habit trap engine, and normalized JSON diagnostic adapter in Blood (`v0.1.0`, pre-alpha, tested on Blood `0.0.21`).
```

---

## 2. `ExtraBinoss/awesome-blood`

```markdown
- [blood-preflight](https://github.com/lestercrafton/blood-preflight) — Static Blood preflight engine with linear-type audit stage enforcement (`AuditPermit`, `CheckToken`), 18 cross-language habit trap rules (`#5817`/`#7804`), 9 `0.0.21 -> 0.0.25` compatibility checks (`#4790`/`#4872`), `package.blood` `caps:`/`deps` auditing (`#952`/`#1601`), and normalized `blood-preflight/v1` JSON diagnostics (`#4123`). Least-privilege split: `core/` `caps: []`, `cli/` `caps: [.Stdio, .Env]`. Pre-alpha; verified on `blood 0.0.21`.
```

---

## 3. `neiii/awesome-blood` (`projects.json`)

```json
{
  "name": "blood-preflight",
  "description": "Cross-version (0.0.21 -> 0.0.25) Blood compatibility checker, 18-rule cross-language habit trap engine, package.blood caps/deps auditor, and normalized JSON diagnostic adapter with persistent --session mode and python3 -I stdio MCP bridge (v0.1.0, pre-alpha, tested on blood 0.0.21).",
  "url": "https://github.com/lestercrafton/blood-preflight",
  "category": "Developer Tooling & Diagnostics",
  "license": "MIT OR Apache-2.0",
  "blood_version": "0.0.21",
  "status": "pre-alpha",
  "tags": ["compatibility", "diagnostics", "capabilities", "linear-types", "linting", "mcp", "preflight"]
}
```

---

## 4. `build-on-blood/awesome-blood`

```markdown
- [blood-preflight](https://github.com/lestercrafton/blood-preflight) — Blood `0.0.21 -> 0.0.25` compatibility checker, `package.blood` `caps:`/`deps` auditor, 18-rule foreign-language trap hint engine, and ANSI/`--json` diagnostic normalizer built in Blood `0.0.21` (`v0.1.0`, pre-alpha). Zero-capability `core/` (`caps: []`, zero `unsafe`), minimal `cli/` (`caps: [.Stdio, .Env]`), linear `AuditPermit`/`CheckToken` pipeline, 6 negative compiler fixtures, and `python3 -I` stdio MCP bridge.
```

---

## 5. `build-on-blood/blood-skills`

```markdown
- [blood-preflight-check](https://github.com/lestercrafton/blood-preflight/tree/main/agensi/blood-preflight-check) (`v0.1.0`) — Zero-dependency `python3 -I` Blood preflight skill (`SKILL.md` + `scripts/preflight_verify.py` supporting `demo`, `example`, `verify`). Detects 18 cross-language traps, 9 `0.0.21 -> 0.0.25` compat breaks, `package.blood` `caps:`/`deps` mismatches, and normalizes ANSI/`blood lint --json` v0+v1 diagnostics offline with strict RFC 8259 JSON validation.
```

---

## 6. `TensorBlock/awesome-mcp-servers`

```markdown
- [blood-preflight](https://github.com/lestercrafton/blood-preflight) 🔌 🏠 — Offline Blood language preflight, `0.0.21 -> 0.0.25` compatibility, capability audit, and diagnostic normalization MCP server (`preflight_audit`, `preflight_explain`, `preflight_compat`, `preflight_normalize`). Runs via `python3 -I mcp_stdio.py` backed by a least-privilege Blood `0.0.21` binary (`caps: [.Stdio, .Env]`, no `.Fs`/`.Net`), with 1 MiB line caps, 60/10s rate limiting, and strict RFC 8259 JSON validation.
```

---

## 7. Official MCP Registry (`server.json` & `mcp-publisher` — Manual Login)

- **Name**: `io.github.lestercrafton/blood-preflight`
- **Title**: `Blood Preflight`
- **Description (88 chars, `< 100` char limit)**: `Blood 0.0.21->0.0.25 compat, cross-language trap, caps audit, and diagnostic MCP server.`
- **Version**: `0.1.0`
- **Repository**: `https://github.com/lestercrafton/blood-preflight` (`source: "github"`)

Steps:
1. Install `mcp-publisher` and run `mcp-publisher login github`.
2. `mcp-publisher validate` (against `https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json`).
3. `mcp-publisher publish`.

---

## 8. Agensi Upload (`agensi/blood-preflight-skill-v0.1.0.zip` — Manual Upload)

- **Title**: `blood-preflight-check` (`v0.1.0`)
- **Short Description**:
  Audit Blood source and `package.blood` manifests offline under `python3 -I` for 18 cross-language habit traps, 9 `0.0.21 -> 0.0.25` compatibility breaks, `caps:`/`deps` mismatches, and ANSI/JSON compiler diagnostics.
- **Verification**:
  - `python3 -I agensi/blood-preflight-check/scripts/preflight_verify.py demo` (`14/14` offline checks passing)
  - `python3 -I agensi/blood-preflight-check/scripts/preflight_verify.py example | python3 -I agensi/blood-preflight-check/scripts/preflight_verify.py verify` (`exit_code: 0`, `verdict: "clean"`)

---

## 9. `anomalyco/blood` Issue Comments (`#4790`, `#5817`, `#4123` — Ready to Paste)

### On `anomalyco/blood#4790` (`0.0.21 -> 0.0.25` upgrade / `OLDEST_CHECKOUT_PIN` & API breaks)

```markdown
Built a standalone offline preflight checker [`blood-preflight`](https://github.com/lestercrafton/blood-preflight) (`v0.1.0`, `MIT OR Apache-2.0`, tested on `blood 0.0.21`) targeting the `0.0.21 -> 0.0.25` migration checks:

- `COMPAT_OLD_TOOLCHAIN_PIN`: flags `< 0.0.23` `toolchain` pins (`OLDEST_CHECKOUT_PIN`).
- `COMPAT_SELF_OR_PRIMITIVE_TYPE_DEF`: flags `Self` and primitive type declarations.
- `COMPAT_TRIANGULAR_PAIR_LOOP`: flags `#4872` `for i in 0..n { for j in (i+1)..n }` loops.
- `COMPAT_VM_ONLY_TEST_TAPE`: flags `(mut t: std.Tape)` test signatures that fail `--release`, recommending `test "name" (seed: u64)` + `std.tape.fresh(seed)`.
- Removed APIs: `http.Pool` / `FetchRequest`, `Mutex.with_try` / `Shared.with_try`, `std.meta.value_stack`, custom `Fs` impls missing `nlink`, and `blood lint --json` v0-only `diagnostics` consumers missing v1 `findings`.

Runs via `cli/blood-preflight compat` (`caps: [.Stdio, .Env]`) or `preflight_compat` over stdio MCP.
```

### On `anomalyco/blood#5817` (Cross-language habit traps & parse-error hints)

```markdown
Built an offline preflight hint engine [`blood-preflight`](https://github.com/lestercrafton/blood-preflight) (`v0.1.0`, `MIT OR Apache-2.0`, tested on `blood 0.0.21`) that catches 18 recurring Rust/Python/TypeScript/Go habits before or alongside `blood check`:

- `**`, `async fn`/`await`, `.startsWith`/`.endsWith`, `JSON.stringify`/`JSON.parse`, `String`/`Substring`, `/* */` block comments, `import`/`from`/`use ::`, `as` casts, `let mut`, `===`/`!==`, `println!`/`format!`/`vec!`, `std.collections`, `.iter()`, missing `namespace`, missing `pub`/`priv`, `::` paths, trailing `;`, and bare `Some(`/ `Ok(`/ `Err(`.
- Uses a single-pass Blood lexer (`core/src/lexer.blood`) so string literals (`"..."`, `"""..."""`, `r#"..."#`) and `//` comments never false-positive, and attaches `trap_rule` annotations directly to normalized `blood check` syntax errors (`explain`).
```

### On `anomalyco/blood#4123` (Normalized JSON diagnostic schema & v0/v1 adapter)

```markdown
To help agents and editors consume Blood compiler output deterministically across versions, [`blood-preflight`](https://github.com/lestercrafton/blood-preflight) (`v0.1.0`, `MIT OR Apache-2.0`) implements a normalized `blood-preflight/v1` JSON adapter (`core/src/diag_norm.blood`):

- Strips ANSI escapes and compiler telemetry (`work`, `causes`, `answers`, `head`, `roots`).
- Auto-detects raw ANSI text, `blood --json check`, early `ok:false` refusals (`workspace_refused`, `no_project`), `blood lint --json` v0 (`diagnostics`), dual v0+v1 (`findings` + `diagnostics` without double-counting), and `blood test --json`.
- Emits compact `NormalizedDiagnostic` entries (`stage`, `severity`, `code`, `file`, `line`, `col`, `symbol`, `message`, `hint`, `trap_rule`).
```

---

## 10. Discord (`#blood-lang` — Ready to Paste)

```text
Shipped `blood-preflight v0.1.0` (MIT OR Apache-2.0, pre-alpha on `blood 0.0.21`)!

What it does:
- **18 cross-language habit trap rules** (`**`, `let mut`, `String`, `/* */`, `as`, `::`, `;`, `.iter()`, missing `namespace`/`pub`/`priv`, bare `Some`/`Ok`/`Err`, etc.) ignoring strings & `//` comments.
- **9 `0.0.21 -> 0.0.25` compatibility checks** (`OLDEST_CHECKOUT_PIN` `< 0.0.23`, `Self`/primitive defs, `#4872` triangular pair loops, `std.Tape` tests, `http.Pool`, `with_try`, `std.meta.value_stack`, `Fs` `nlink`, `blood lint --json` v0/v1).
- **Manifest `caps:` & `deps` auditor**: static check of `package.blood` against `std.sys.*` / `std.os.*` and ecosystem packages.
- **Normalized `blood-preflight/v1` diagnostics**: strips ANSI/telemetry and handles `blood check`, `blood lint --json` (v0 & v1 without double-counting), and `blood test --json`.
- **Compile-time guarantees**: `core/` has `caps: []` and zero `unsafe`; `cli/` has `caps: [.Stdio, .Env]`; `AuditPermit` / `CheckToken` linear state machine enforced by 6 negative compiler fixtures; `python3 -I mcp_stdio.py` exposes 4 bounded inline tools.

- **Verified M5 numbers (`python3 -I bench/recount.py`, 3 interleaved trials x 500 fixtures on Apple M3 Max / macOS 15.8.2)**:
  - `blood_session`: `31,755.4 items/s` (`p50 = 0.0147 ms`, `p95 = 0.0757 ms`) — `5.58x` Node (`5,690.2 items/s`) and `21.06x` Python (`1,508.2 items/s`); batched 5k CPU throughput `55,741.2 items/s` after Opt 2 (`+40.0%` vs Opt 1).
  - Corpus accuracy (all 6 runners): `100.00%` recall (`1,050/1,050` across traps/compat/caps/normalize), `0.00%` FP (`0/450` on clean Blood fixtures).
  - Diagnostic log normalization (50 `normalize` logs): `48,128 -> 22,695` bytes (`52.84%` reduction), `12,052 -> 5,690` BPE-approx tokens (`52.79%` reduction).
Repo: https://github.com/lestercrafton/blood-preflight
```

---

## 11. Show HN Draft (Ready to Paste)

**Title**: Show HN: Blood-Preflight – Static 0.0.21->0.0.25 compat, capability & diagnostic normalizer in Blood

```text
Hi HN,

I built `blood-preflight v0.1.0` (MIT OR Apache-2.0, pre-alpha), a static preflight checker, `package.blood` capability/dependency auditor, and ANSI/JSON diagnostic normalizer written in Anomaly's Blood language (`blood 0.0.21`).

Architecture highlights:
1. Compile-time linear audit pipeline (`core/src/linear.blood`): every audit acquires a linear `AuditPermit` and must pass through `CheckToken` stages (`Habits`, `Compat`, `Caps`) before emitting a `PreflightReport`. Skipping or double-consuming a linear token fails compilation (`linear_not_consumed`, `use_after_move`), verified by 6 negative compiler fixtures.
2. Least-privilege capabilities (`core/` `caps: []` with zero `unsafe`; `cli/` `caps: [.Stdio, .Env]` with no `.Fs`, `.Net`, `.Process`, or `.Ffi`) plus a `python3 -I` stdio MCP bridge (`mcp_stdio.py`) exposing 4 strictly inline tools (`preflight_audit`, `preflight_explain`, `preflight_compat`, `preflight_normalize`) with 1 MiB line caps, 60/10s rate limits, and strict RFC 8259 JSON validation.
3. 18 cross-language habit trap rules, 9 `0.0.21 -> 0.0.25` upgrade compatibility checks (including `#4872` triangular pair loops and `OLDEST_CHECKOUT_PIN`), manifest `caps:`/`deps` cross-checking, and compact `blood-preflight/v1` diagnostic normalization.

Verified M5 numbers (`python3 -I bench/recount.py`, 3 interleaved trials x 500-fixture corpus on Apple M3 Max / macOS 15.8.2):
- Accuracy: 100.00% recall (1,050/1,050 labeled traps/compat/caps/normalize) and 0.00% false positives (0/450 clean Blood fixtures).
- Performance: `blood_session` runs at 31,755.4 items/s (`p50 = 0.0147 ms`, `p95 = 0.0757 ms`) — 5.58x faster than Node.js (`5,690.2 items/s`) and 21.06x faster than Python (`1,508.2 items/s`), reaching 55,741.2 items/s in 5k-item batched CPU isolation after two optimization passes (+40.0% vs Opt 1).
- Diagnostic compression: `normalize` reduces raw ANSI/JSON logs from 48,128 bytes to 22,695 bytes (52.84% byte reduction) and from 12,052 to 5,690 BPE-approx tokens (52.79% reduction).

Limitations: pre-alpha compiler (`0.0.21`; `0.0.25` rules are grounded in issue specs/changelogs rather than a live `0.0.25` binary), static source/manifest/diagnostic analysis only (does not replace `blood check` or runtime execution), synthetic/idiom-based 500-fixture corpus, 1 MiB per-field input bound.

Repo: https://github.com/lestercrafton/blood-preflight
```

---

## 12. Lobsters Draft (Ready to Paste)

**Title**: `blood-preflight`: Linear-typed Blood compat, capability & diagnostic normalizer

```text
Built `blood-preflight v0.1.0` (MIT OR Apache-2.0, pre-alpha on `blood 0.0.21`) as a standalone preflight engine for Blood codebases and AI coding agents:

- `core/` (`caps: []`, zero `unsafe`) enforces a linear `AuditPermit` / `CheckToken` state machine across 3 stages (`habits`: 18 foreign-language traps; `compat`: 9 `0.0.21 -> 0.0.25` breaks; `caps`: manifest `caps:` and `deps` cross-checks), backed by 6 negative compiler fixtures (`linear_not_consumed`, `use_after_move`, `service_wiring` x2, `cannot_mutate_immutable_borrow`, `unhandled_failure`).
- `diag_norm.blood` strips ANSI escapes and normalizes `blood check`, `blood lint --json` (v0 `diagnostics` and v1 `findings` without double-counting), and `blood test --json` into a compact `blood-preflight/v1` JSON schema with fix hints and `trap_rule` annotations.
- `cli/` (`caps: [.Stdio, .Env]`) runs both one-shot subcommands and a persistent `--session` NDJSON worker behind `mcp_stdio.py` (`python3 -I`, 4 bounded inline tools, 1 MiB line cap, 60/10s rate limit, strict RFC 8259 JSON guard).

Verified M5 results (`python3 -I bench/recount.py`, 3 interleaved trials x 500-fixture corpus on Apple M3 Max / macOS 15.8.2):
- Accuracy: 100.00% recall (1,050/1,050) and 0.00% false positives (0/450 clean Blood fixtures).
- Latency & throughput: `blood_session` achieves 31,755.4 items/s (`p50 = 0.0147 ms`, `p95 = 0.0757 ms`) vs Node.js `5,690.2 items/s` (`p50 = 0.1022 ms`) and Python `1,508.2 items/s` (`p50 = 0.2938 ms`), and 55,741.2 items/s in 5k-item batched CPU isolation (+40.0% after Opt 2 vs Opt 1).
- Diagnostic size & token reduction: 48,128 -> 22,695 bytes (52.84% byte reduction) and 12,052 -> 5,690 BPE-approx tokens (52.79% reduction) across 50 raw compiler logs.

Limitations: pre-alpha compiler (`0.0.21`; `0.0.25` rules grounded in issue specs/changelogs rather than a live `0.0.25` binary), static analysis only (does not execute Blood code or replace `blood check` typechecking), synthetic/idiom-based corpus, 1 MiB input bound.

Repo: https://github.com/lestercrafton/blood-preflight
```
