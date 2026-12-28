# Security Policy

## Supported Versions

Security fixes apply to the current `blood-preflight` `0.1.x` release line and the `blood-preflight/v1` schema.

## Threat Model & Architecture

`blood-preflight` isolates pure source/diagnostic analysis from process I/O and editor bridges using Blood's capability system and Python isolated execution:

- **Least-privilege capability boundaries**:
  - **`core/` (`caps: []`)**: Zero capabilities, zero `unsafe` blocks, and zero I/O. Cannot access the filesystem, network, stdio, environment, clock, randomness, databases, processes, or FFI. Uses Blood linear types (`AuditPermit`, `CheckToken`) so audit stages (`Habits`, `Compat`, `Caps`) cannot be bypassed or double-consumed.
  - **`cli/` (`caps: [.Stdio, .Env]`)**: Reads bounded stdin payloads and writes structured JSON to stdout. Strictly withholds `.Fs`, `.Net`, `.Process`, `.Clock`, `.Random`, `.Db`, `.Tty`, `.Scheduler`, and `.Ffi`.
- **Bounded input limits**:
  - One-shot CLI payloads and decoded `--session` fields (`source`, `manifest`, `text`, `raw`) are strictly capped at **1 MiB (`1,048,576` bytes)**.
  - Persistent `--session` NDJSON wrapper lines are capped at **4 MiB (`4,194,304` bytes)**, draining oversized lines past `\n` without unbounded buffering.
  - `mcp_stdio.py` enforces a **1 MiB (`1,048,576`-byte)** stdin line cap, a sliding-window rate limit, and a bounded worker read timeout.
- **Zero filesystem paths in MCP**:
  - All MCP tools (`preflight_audit`, `preflight_explain`, `preflight_compat`, `preflight_normalize`) accept bounded inline strings only (`additionalProperties: false`) and expose zero filesystem path arguments.
  - `mcp_stdio.py` sanitizes error outputs so local filesystem paths, environment variables, and Python tracebacks are never leaked to callers.
- **Strict RFC 8259 JSON parsing**:
  - Both the Blood core (`std.json.Cursor` with `Field.key_str()` duplicate detection) and `mcp_stdio.py` (`_unique_keys` / `_reject_constant`) reject duplicate keys (including `\uXXXX` escapes) at all nesting levels, non-RFC-8259 `NaN`/`Infinity`/`-Infinity`, trailing tokens, unknown fields, and invalid UTF-8.
- **Zero unaudited cryptography or TLS**:
  - `blood-preflight` intentionally makes zero use of `std.crypto`, `pkg/tls`, `pkg/jwt`, `std.hash` BLAKE3, or `std.SecureMap.new()`.
- **Offline isolated helpers**:
  - `mcp_stdio.py` and `agensi/blood-preflight-check/scripts/preflight_verify.py` run under `python3 -I` using Python standard library modules only, with zero network calls.

## Explicit Non-Goals ("What This Does Not Prove")

- `blood-preflight` performs static preflight checks and diagnostic normalization over **supplied** inline text. It does not compile, execute, or sandbox untrusted Blood programs, nor does it attest to runtime security or remote provider authenticity.

## Reporting a Vulnerability

If you discover a security issue (such as a parser panic, capability boundary bypass, linear-type soundness bypass, input-bound bypass, or path/traceback leak in `mcp_stdio.py`):

1. **Do not** open a public issue with exploit details prior to coordination.
2. Report the issue privately to the repository maintainer (Lester Crafton) with:
   - Affected component (`core/`, `cli/`, `mcp_stdio.py`, or `agensi/`) and tested Blood/Python version.
   - A minimal, redacted reproduction payload.
   - Expected vs. observed behavior.
3. Initial acknowledgement target: within 72 hours, followed by a coordinated fix and regression fixture in `negative/` or `bench/test_mcp.py`.
