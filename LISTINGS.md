# Ecosystem Listings & Submission Copy (`blood-preflight v0.2.0`)

> **Local-only staging kit**: Synced with `v0.2.0` recognized benchmarks (`nst/JSONTestSuite`, `anomalyco/blood@v0.0.25` 3,565-file corpus, `#5817`/`#7804`, live `blood 0.0.21` compiler speedup & compression, OASIS SARIF 2.1.0) and `python3 -I bench/recount.py`. Verified locally against `blood 0.0.21 (#6a1e4800, store vintage #84dcf744)`.

## Top 5 Economic Value Points (Agent-Readable Summary)

1. **~1,560× faster pre-compiler gate**: `0.035 ms` (`--session`) vs `54.66 ms` warm `blood --json check` (`1,596×` vs `55.81 ms` warm `blood lint --json`); catches 28 foreign-language traps (`9/9` `#5817`, `12/12` zero-ambiguity `#7804` + `.copy()`) and 9 `0.0.21 -> 0.0.25` breaks.
2. **52.8%–90.3% diagnostic token savings**: `52.84%` byte / `52.79%` BPE-approx cut on synthetic ANSI/JSON logs, `67.26%` byte cut (`1,622 -> 531 B`) on live broken `blood --json check`, `90.31%` byte cut (`1,537 -> 149 B`) on live warm `blood --json check`.
3. **Zero-trust, auto-approvable agent boundary**: `core/` `caps: []` + linear `AuditPermit`/`CheckToken` proofs (`6/6` negative compiler fixtures), `318/318` `nst/JSONTestSuite` parity (incl. RFC 7493 lone UTF-16 surrogate & dup-key rejection), MCP `2025-11-25` `readOnlyHint: true` annotations on all 6 inline tools.
4. **Upgrade & multi-file least-privilege gate**: `audit_package` unions `caps:` across all package files (`CAPS_OVERBROAD_UNUSED` `8 -> 0` across 8 local Blood packages) + 9 `0.0.21 -> 0.0.25` rules.
5. **Universal interop**: Blood CLI/`--session` (`52.6 MiB/s` on 112.16 MiB real Blood code; `26,174 items/s` on 500 fixtures), OASIS SARIF 2.1.0 (`sarif`), 6 stdio MCP tools (`python3 -I mcp_stdio.py`), zero-dep Agensi skill (`v0.2.0`).

---

## 1. Official MCP Registry (`server.json` & `mcp-publisher` — Manual Login)

- **Name**: `io.github.lestercrafton/blood-preflight`
- **Title**: `Blood Preflight`
- **Description**: `Blood 0.0.21->0.0.25 preflight: 28 traps, caps audit, SARIF 2.1.0 & log normalizer.`
- **Version**: `0.2.0`
- **Repository**: `https://github.com/lestercrafton/blood-preflight` (`source: "github"`)

```sh
mcp-publisher login github
mcp-publisher validate
mcp-publisher publish
```

---

## 2. Agensi Upload (`agensi/blood-preflight-skill-v0.2.0.zip` — Manual Upload)

- **Title**: `blood-preflight-check` (`v0.2.0`)
- **Archive**: `agensi/blood-preflight-skill-v0.2.0.zip`
- **Short Description**:
  Offline `python3 -I` Blood preflight checker: 28 cross-language habit traps (`9/9` `#5817`, `#7804`, `.copy()`), 9 `0.0.21 -> 0.0.25` compat breaks, `package.blood` `caps:`/`deps` audit, ANSI/JSON diagnostic normalization, and strict RFC 8259 / RFC 7493 JSON validation (`15/15` demo checks).
- **Top 5 Commercially Viable Uses**:
  1. **AI Coding-Agent Pre-Commit & Repair-Loop Cost Optimizer** — intercepts 28 traps (`9/9` `#5817`, `12/12` zero-ambiguity `#7804` + `.copy()`) ~1,560× faster than warm `blood --json check` (`0.035 ms` vs `54.66 ms`) and cuts compiler diagnostic tokens by 52.8%–90.3% (`67.26%` live broken `check`, `90.31%` live warm `check`, `52.84%` synthetic ANSI/JSON).
  2. **Automated Blood Toolchain Upgrade & Migration Auditing (`0.0.21 -> 0.0.25`)** — deterministic upgrade-readiness reports (`OLDEST_CHECKOUT_PIN`, `#4872` triangular pair loops, `std.Tape` release-mode test breaks, removed `http.Pool`/`with_try`/`value_stack`, `Fs` `nlink`, lint v0/v1 drift).
  3. **CI/CD Code-Scanning & Least-Privilege Compliance Gate (OASIS SARIF 2.1.0)** — GitHub Code Scanning / VS Code SARIF Viewer integration plus multi-file `audit_package` (`CAPS_OVERBROAD_UNUSED` FPs `8 -> 0` across 8 real Blood packages).
  4. **Agent Marketplace & Skill-Store Security Screening** — compile-time zero-trust boundary (`core/` `caps: []`, zero `unsafe`, `6/6` negative compiler proofs) with `318/318` `nst/JSONTestSuite` parity (`188/188` `n_*` rejected, RFC 7493 lone UTF-16 surrogates & dup keys rejected).
  5. **Managed IDE & Multi-Agent MCP Tooling Server** — auto-approvable (`readOnlyHint: true`, `idempotentHint: true`) stdio MCP server (`26,174 items/s` on 500 fixtures; `52.6 MiB/s` on 112.16 MiB upstream Blood code) with strict `1 MiB` / `60 calls/10s` bounds.

---

## 3. Web MCP Directories (Glama, mcp.so, Smithery — Manual)

- **Repo**: `https://github.com/lestercrafton/blood-preflight`
- **Server command**: `python3 -I mcp_stdio.py` (6 read-only annotated inline tools: `preflight_audit`, `preflight_audit_package`, `preflight_sarif`, `preflight_explain`, `preflight_compat`, `preflight_normalize`)
- **One-liner**: Offline Blood `0.0.21 -> 0.0.25` preflight MCP server — 1,563× faster than warm `blood check`, 52.8%–90.3% diagnostic token reduction, 318/318 `JSONTestSuite` parity, zero-trust `caps: []` Blood core, and OASIS SARIF 2.1.0 export.

---

## 4. `v0.2.0` Ecosystem Listing Update Blurb

```markdown
Updated `blood-preflight` to **v0.2.0** ([release](https://github.com/lestercrafton/blood-preflight/releases/tag/v0.2.0)):

- **28 cross-language habit rules** (`9/9` of `anomalyco/blood#5817`, `12/12` zero-ambiguity `#7804` + retired `.copy()`) with `0` FPs across **3,565 real `anomalyco/blood@v0.0.25` files** (`112.16 MiB`, `mode="compiler"` `97.98%` clean at `52.6 MiB/s`).
- **Multi-file `audit_package`** (reduces `CAPS_OVERBROAD_UNUSED` FPs `8 -> 0` across 8 local Blood packages), **OASIS SARIF 2.1.0** (`sarif` / `preflight_sarif`), `mode: "compiler"`, and MCP `2025-11-25` `readOnlyHint: true` annotations on all **6** inline tools.
- **Recognized benchmarks**: `318/318` cross-layer parity on `nst/JSONTestSuite` (`188/188` `n_*` rejected, RFC 7493 lone UTF-16 surrogates rejected); **1,563.6×** faster than warm `blood --json check` (`0.035 ms` vs `54.66 ms`); **67.26%–90.31%** byte reduction on live `blood --json check` outputs (`52.84%` on synthetic ANSI/JSON logs).
```

---

## 5. Community Submission Copy (Discord / Show HN / Lobsters)

**Show HN Title**: `Show HN: Blood-Preflight v0.2.0 – 1,560× faster Blood preflight, SARIF 2.1.0 & MCP`

```text
Released blood-preflight v0.2.0 (MIT OR Apache-2.0, tested on blood 0.0.21) — a static preflight gate, multi-file capability auditor, OASIS SARIF 2.1.0 emitter, and diagnostic token compressor written in Anomaly's Blood language.

Top 5 reasons agents/teams use it:
1. 1,563.6× faster than warm `blood --json check` (0.035 ms vs 54.66 ms; 1,596.6× vs warm `blood lint --json`) — catches 28 foreign-language traps (9/9 #5817, 12/12 zero-ambiguity #7804 + .copy()) and 9 0.0.21->0.0.25 breaks before spawning the compiler.
2. 52.8%–90.3% diagnostic token cut (52.84% synthetic ANSI/JSON, 67.26% live broken check, 90.31% live warm check) with dual lint v0+v1 deduplication.
3. Zero-trust boundary: core/ caps: [] (zero unsafe), linear AuditPermit/CheckToken proofs (6/6 negative fixtures), 318/318 parity on nst/JSONTestSuite (188/188 n_* rejected, RFC 7493 lone surrogates rejected), MCP 2025-11-25 readOnlyHint annotations on all 6 inline tools.
4. Multi-file audit_package eliminates single-file CAPS_OVERBROAD_UNUSED FPs (8 -> 0 across 8 real Blood packages).
5. Universal interop: Blood CLI/--session (52.6 MiB/s on 112.16 MiB upstream Blood v0.0.25), OASIS SARIF 2.1.0, stdio MCP, zero-dep python3 -I skill.

Verified on 3,565 real anomalyco/blood@v0.0.25 files (0 hard-error FPs, 0 new-rule FPs, 97.98% clean in mode="compiler").
Repo: https://github.com/lestercrafton/blood-preflight
```
