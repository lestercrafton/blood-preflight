#!/usr/bin/env python3
"""Deterministic 500-fixture corpus generator for blood-preflight benchmarks."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_PATH = REPO_ROOT / "bench" / "fixtures" / "corpus_500.jsonl"


def make_manifest(
    name: str,
    caps: list[str] | None = None,
    deps: list[str] | None = None,
    test_deps: list[str] | None = None,
    toolchain: str | None = "0.0.25",
    test_caps: list[str] | None = None,
    allow_ffi: bool = False,
) -> str:
    lines = ["Package {", f'    name: "{name}",', '    version: "0.1.0",']
    if toolchain is not None:
        lines.append(f'    toolchain: "{toolchain}",')
    if caps is not None:
        caps_s = ", ".join(caps)
        lines.append(f"    caps: [{caps_s}],")
    if test_caps is not None:
        tc_s = ", ".join(test_caps)
        lines.append(f"    test_caps: [{tc_s}],")
    if allow_ffi:
        lines.append("    allow_ffi: true,")
    if deps:
        dep_entries = ", ".join(f'Dep {{ name: "{d}", source: .Blood }}' for d in deps)
        lines.append(f"    deps: [{dep_entries}],")
    if test_deps:
        tdep_entries = ", ".join(f'Dep {{ name: "{d}", source: .Blood }}' for d in test_deps)
        lines.append(f"    test_deps: [{tdep_entries}],")
    lines.append("}")
    return "\n".join(lines) + "\n"


def build_clean_fixtures() -> list[dict[str, Any]]:
    fixtures: list[dict[str, Any]] = []

    # Reusable realistic Blood module templates modeled on blood-cassette, blood-mcp-http, and blood-preflight
    templates: list[tuple[str, list[str], list[str]]] = [
        # 0: Linear session state machine + JSON cursor
        (
            """namespace clean_mod_{idx}

pub const SCHEMA_VERSION: str = "blood-demo/v1"

@derive(Copy, Eq, Show)
pub enum State {{
    Init,
    Checked,
    Done,
}}

pub linear struct Permit_{idx} {{
    priv id: u64,
    priv checked: bool,
}}

@derive(Eq, Show, std.Json)
pub struct Record_{idx} {{
    pub key: str,
    pub count: u64,
    pub active: bool,
}}

pub fn Permit_{idx}.begin(id: u64) -> Permit_{idx} {{
    Permit_{idx} {{ id: id, checked: false }}
}}

pub fn Permit_{idx}.advance(move p: Permit_{idx}) -> Permit_{idx} {{
    let Permit_{idx} {{ id, checked: _ }} = move p
    Permit_{idx} {{ id: id, checked: true }}
}}

pub fn Permit_{idx}.finish(move p: Permit_{idx}) -> u64 {{
    let Permit_{idx} {{ id, checked }} = move p
    if checked {{ id }} else {{ 0u64 }}
}}

pub fn parse_record_{idx}(raw: [u8]) -> Option<Record_{idx}> {{
    let cur = std.json.Cursor.new(raw)
    let key = ""
    let count: u64 = 0u64
    let active = false
    loop {{
        let fo = try {{ cur.next_field()? }} catch {{ _ => return .None }}
        match fo {{
            .Some(f) => {{
                if f.key_eq("key") {{
                    key = try {{ f.value.as_str()? }} catch {{ _ => return .None }}
                }} else if f.key_eq("count") {{
                    count = try {{ f.value.as_u64()? }} catch {{ _ => return .None }}
                }} else if f.key_eq("active") {{
                    active = try {{ f.value.as_bool()? }} catch {{ _ => return .None }}
                }} else {{
                    let fv = f.value
                    try {{ fv.skip_value()? }} catch {{ _ => return .None }}
                }}
            }},
            .None => break,
        }}
    }}
    .Some(Record_{idx} {{ key: move key, count: count, active: active }})
}}
""",
            [],
            [],
        ),
        # 1: Trap-like text safely inside raw/multiline strings and comments + enum String(str)
        (
            """namespace clean_mod_{idx}

// Comment containing traps: let mut x = 1; ** async fn await /* ignored */
/// Doc comment: JSON.stringify(x); std.collections.HashMap; vec![1]; Some(1)

@derive(Eq, Show)
pub enum Token_{idx} {{
    Ident(str),
    String(str),
    Number(u64),
}}

pub const DOC_HELP_{idx}: str = \"\"\"
Example foreign traps inside a multiline literal:
  let mut x = 2 ** 8;
  async fn fetch() {{ await work(); }}
  /* block comment */
  println!("hi");
  import foo from "bar";
  if a === b {{ return Some(x as u64); }}
\"\"\"

pub const RAW_SAMPLE_{idx}: str = r#"
  use std::collections::HashMap;
  xs.iter(); s.startsWith("a"); JSON.parse(raw);
"#

pub fn inspect_token_{idx}(tok: Token_{idx}, mut out: std.bytes.Bytes) -> bool {{
    if tok is .String(inner) {{
        out.push_str(inner)
        return true
    }}
    match tok {{
        .Ident(s) => {{
            out.push_str(s)
            true
        }},
        .Number(n) => {{
            out.push_u64(n)
            false
        }},
        .String(_) => true,
    }}
}}
""",
            [],
            [],
        ),
        # 2: Service, trait, extern bodyless `;`, forwarding layer `..`, property test (seed: u64)
        (
            """namespace clean_mod_{idx}

pub trait Codec_{idx} {{
    fn encode_len(self) -> u64;
    fn tag(self) -> str;
}}

pub service Counter_{idx} {{
    fn next_seq(mut self) -> u64;
}}

extern "C" {{
    fn extern_probe_{idx}(ptr: u64, len: u64) -> u64;
}}

pub layer DryFs_{idx} : std.sys.Fs {{
    fn exists(self, path: str) -> bool {{
        let _ = path
        false
    }}
    ..
}}

pub fn sum_mut_slice_{idx}(mut xs: Vec<u64>) -> u64 {{
    let acc: u64 = 0u64
    for x in mut xs {{
        x = x.saturating_add(1u64)
        acc = acc.saturating_add(x)
    }}
    acc
}}

test "prop roundtrip {idx}" (seed: u64) {{
    let t = std.tape.fresh(seed)
    let v = t.u64() % 100u64
    let buf = [0u8; 16]
    let _ = buf[0u64]
    provide {{
        std.sys.MemFs,
        std.sys.Stdio.Capture,
        std.sys.Clock.Fixed {{ now_ms: 1000u64 }},
    }} {{
        std.sys.Stdio.println("seed=$v")
    }}
}}
""",
            [".Fs", ".Stdio"],
            [],
        ),
        # 3: Explicit Stdio + Clock + Env capabilities matching package.blood
        (
            """namespace clean_mod_{idx}

@derive(Eq, Show)
pub enum CliErr_{idx} {{
    MissingArg,
    IoFail {{ detail: str }},
}}

pub fn emit_banner_{idx}(label: str) -> u64 needs {{ std.sys.Stdio, std.sys.Clock, std.sys.Env }} fails {{ CliErr_{idx} }} {{
    let now = std.sys.Clock.now_ms()
    let args = std.os.args()
    if args.is_empty() {{
        fail .MissingArg
    }}
    let msg = "[$now] $label: ${{args[0u64]}}"
    try {{
        std.sys.Stdio.write_out(std.bytes.of_str(msg).view_of())?
    }} catch {{
        e => {{
            fail .IoFail {{ detail: "$e" }}
        }}
    }}
    now
}}
""",
            [".Stdio", ".Clock", ".Env"],
            [],
        ),
        # 4: Compact pure module (~300B base) with pattern positions for Some/Ok/Err
        (
            """namespace clean_mod_{idx}

pub fn decode_pair_{idx}(a: Option<u64>, b: Result<u64, str>) -> u64 {{
    let base: u64 = if a is Some(v) {{ v }} else {{ 0u64 }}
    let Ok(delta) = b else {{ return base }}
    match a {{
        Some(x) => x.saturating_add(delta),
        .None => delta,
    }}
}}
""",
            [],
            [],
        ),
        # 5: Package dependency declared in deps (`http`, `time`) + matching `.Net` cap
        (
            """namespace clean_mod_{idx}

@derive(Eq, Show)
pub struct ProbeCfg_{idx} {{
    pub endpoint: str,
    pub timeout_ms: u64,
}}

pub fn run_probe_{idx}(cfg: ProbeCfg_{idx}) -> u64 needs {{ std.sys.Net, std.sys.Clock }} {{
    let started = std.sys.Clock.now_ms()
    let dur = time.Duration.from_millis(cfg.timeout_ms)
    let _ = http.Client.default_timeout(dur)
    let _ = std.sys.Net.local_loopback()
    started
}}
""",
            [".Net", ".Clock"],
            ["http", "time"],
        ),
    ]

    # Extra pure helper blocks to scale sizes from ~300 bytes up to ~8 KB
    def extra_helper(k: int, idx: int) -> str:
        return (
            f"\npub fn helper_{idx}_{k}(x: u64, y: u64) -> u64 {{\n"
            f"    let acc: u64 = x.saturating_add({k + 1}u64)\n"
            f"    let buf = std.bytes.Bytes.with_capacity(64u64)\n"
            f"    buf.push_u64(acc)\n"
            f"    buf.push_str(\"item_{k}_ok\")\n"
            f"    let len_v = buf.len()\n"
            f"    if len_v > y {{ acc.saturating_add(len_v) }} else {{ y }}\n"
            f"}}\n"
        )

    for i in range(150):
        idx = i + 1
        tpl_idx = i % len(templates)
        body_tpl, caps, deps = templates[tpl_idx]
        src = body_tpl.format(idx=idx)
        # Vary sizes from ~300 bytes to ~8 KB deterministically
        target_extra = (i * 7) % 28  # 0..27 helper blocks (~220B each => ~300B..8KB)
        for k in range(target_extra):
            src += extra_helper(k, idx)
        manifest = make_manifest(
            name=f"clean_mod_{idx}",
            caps=caps,
            deps=deps,
            toolchain="0.0.25",
            allow_ffi=(tpl_idx == 2),
        )
        fixtures.append(
            {
                "item_id": f"clean_{idx:03d}",
                "category": "clean",
                "op": "audit",
                "expected_ok": True,
                "expected_rules": [],
                "payload": {
                    "source": src,
                    "manifest": manifest,
                    "target_version": "0.0.25",
                    "file": f"clean_{idx:03d}.blood",
                },
            }
        )
    return fixtures


def build_habits_fixtures() -> list[dict[str, Any]]:
    fixtures: list[dict[str, Any]] = []

    # Exact counts summing to 150 across all 18 TRAP_* rules:
    # 6 rules x 9 + 12 rules x 8 = 54 + 96 = 150
    habit_specs: list[tuple[str, int, list[str]]] = [
        (
            "TRAP_POW_OP",
            9,
            [
                "let p = base ** exp",
                "let mask = 2u64 ** bits",
                "let area = side ** 2u64",
                "let vol = edge ** 3u64",
                "let scale = 10u64 ** digits",
            ],
        ),
        (
            "TRAP_ASYNC_FN",
            9,
            [
                "pub async fn fetch_item(id: u64) -> u64 { id }",
                "priv async fn sync_state() -> bool { true }",
                "pub fn run_step(x: u64) -> u64 { await x }",
                "pub async fn handle_req(s: str) -> str { s }",
            ],
        ),
        (
            "TRAP_CAMEL_STARTS_ENDS_WITH",
            9,
            [
                'if path.startsWith("/v1") { return true }',
                'if name.endsWith(".blood") { return true }',
                'let ok = header.startsWith("Bearer ")',
                'let is_json = mime.endsWith("+json")',
            ],
        ),
        (
            "TRAP_JSON_JS_API",
            9,
            [
                "let out = JSON.stringify(item)",
                "let parsed = JSON.parse(raw_text)",
                "pub fn dump(v: u64) -> str { JSON.stringify(v) }",
                "pub fn load(s: str) -> u64 { JSON.parse(s) }",
            ],
        ),
        (
            "TRAP_STRING_TYPE",
            9,
            [
                "pub fn greet(name: String) -> str { name }",
                "pub fn make_label() -> String { \"ok\" }",
                "let items: Vec<String> = Vec.new()",
                "let s = String.new()",
                "pub fn slice_sub(part: Substring) -> str { part }",
            ],
        ),
        (
            "TRAP_BLOCK_COMMENT",
            9,
            [
                "/* block comment inside Blood */",
                "/* multi-line\n * C-style comment\n */",
                "let x: u64 = 1u64 /* inline */",
                "/** doc block comment */",
            ],
        ),
        (
            "TRAP_IMPORT_FROM",
            8,
            [
                "import std.text",
                "from std.bytes import Bytes",
                "use std::fs::File;",
                "pub use core::types::Finding;",
            ],
        ),
        (
            "TRAP_AS_CAST",
            8,
            [
                "let n = val as u64",
                "let byte_v = (code & 255u64) as u8",
                "let signed = total as i64",
                "let ratio = count as f64",
            ],
        ),
        (
            "TRAP_LET_MUT",
            8,
            [
                "let mut total: u64 = 0u64",
                "let mut buf = std.bytes.Bytes.new()",
                "let mut idx: u64 = 1u64",
                "let mut flag = false",
            ],
        ),
        (
            "TRAP_TRIPLE_EQ",
            8,
            [
                "if a === b { return 1u64 }",
                "if status !== 200u64 { return 0u64 }",
                "let exact = left === right",
                "let diff = tag !== expected",
            ],
        ),
        (
            "TRAP_PRINTLN_MACRO",
            8,
            [
                'println!("hello")',
                'eprintln!("warn")',
                'let msg = format!("id={}", n)',
                "let items = vec![1u64, 2u64]",
            ],
        ),
        (
            "TRAP_STD_COLLECTIONS",
            8,
            [
                "let m = std.collections.HashMap.new()",
                "let q = std::collections::VecDeque.new()",
                "let s = std.collections.BTreeSet.new()",
                "pub fn mk() -> u64 { let _ = std.collections.Map.new() 0u64 }",
            ],
        ),
        (
            "TRAP_ITER_METHOD",
            8,
            [
                "for item in xs.iter() { acc = acc + 1u64 }",
                "let moved = items.into_iter()",
                "for x in items.iter_mut() { acc = acc + 1u64 }",
                "let c = rows.iter()",
            ],
        ),
        (
            "TRAP_MISSING_NAMESPACE",
            8,
            [
                "pub fn no_ns_{k}(x: u64) -> u64 {{ x.saturating_add(1u64) }}",
                "pub struct NoNs_{k} {{ pub val: u64 }}",
            ],
        ),
        (
            "TRAP_MISSING_VISIBILITY",
            8,
            [
                "fn hidden_vis_{k}(x: u64) -> u64 {{ x }}",
                "struct MissingVis_{k} {{ pub id: u64 }}",
                "enum Mode_{k} {{ Fast, Slow }}",
                "const LIMIT_{k}: u64 = 64u64",
            ],
        ),
        (
            "TRAP_RUST_PATH_SEP",
            8,
            [
                "let v = std::Vec::new()",
                "let opt = Option::Some(1u64)",
                "let res = Result::Ok(true)",
                "let c = std::bytes::Bytes::new()",
            ],
        ),
        (
            "TRAP_SEMICOLON_STMT",
            8,
            [
                "let x: u64 = 42u64;",
                "acc = acc.saturating_add(1u64);",
                "return 0u64;",
                "buf.push_byte(10u8);",
            ],
        ),
        (
            "TRAP_BARE_SOME_OK",
            8,
            [
                "return Some(42u64)",
                "let res = Ok(count)",
                "return Err(\"bad\")",
                "let wrapped = Some(label)",
            ],
        ),
    ]

    idx = 0
    for rule_id, count, snippets in habit_specs:
        for k in range(count):
            idx += 1
            snip = snippets[k % len(snippets)]
            if rule_id == "TRAP_MISSING_NAMESPACE":
                src = snip.format(k=idx) + "\n"
            elif rule_id == "TRAP_MISSING_VISIBILITY":
                src = f"namespace trap_mod_{idx}\n\n{snip.format(k=idx)}\n"
            elif rule_id in ("TRAP_ASYNC_FN", "TRAP_IMPORT_FROM"):
                if "fn " in snip and not snip.startswith("pub ") and not snip.startswith("priv "):
                    src = f"namespace trap_mod_{idx}\n\npub fn wrapper_{idx}() -> u64 {{\n    {snip}\n    0u64\n}}\n"
                else:
                    src = f"namespace trap_mod_{idx}\n\n{snip}\npub fn ok_{idx}() -> u64 {{ 1u64 }}\n"
            elif rule_id == "TRAP_STRING_TYPE" and (snip.startswith("pub ") or snip.startswith("priv ")):
                src = f"namespace trap_mod_{idx}\n\n{snip}\n"
            elif rule_id == "TRAP_STD_COLLECTIONS" and snip.startswith("pub fn"):
                src = f"namespace trap_mod_{idx}\n\n{snip}\n"
            else:
                src = (
                    f"namespace trap_mod_{idx}\n\n"
                    f"pub fn check_habit_{idx}(val: u64, base: u64, exp: u64, bits: u64, side: u64, edge: u64, digits: u64, "
                    f"a: u64, b: u64, status: u64, left: u64, right: u64, tag: u64, expected: u64, "
                    f"path: str, name: str, header: str, mime: str, item: str, raw_text: str, label: str, "
                    f"xs: Vec<u64>, items: Vec<u64>, rows: Vec<u64>, mut buf: std.bytes.Bytes) -> u64 {{\n"
                    f"    let acc: u64 = val\n"
                    f"    {snip}\n"
                    f"    acc\n"
                    f"}}\n"
                )
            manifest = make_manifest(name=f"trap_mod_{idx}", caps=[], toolchain="0.0.25")
            fixtures.append(
                {
                    "item_id": f"habits_{idx:03d}",
                    "category": "habits",
                    "op": "audit",
                    "expected_ok": False,
                    "expected_rules": [rule_id],
                    "payload": {
                        "source": src,
                        "manifest": manifest,
                        "target_version": "0.0.25",
                        "file": f"habits_{idx:03d}.blood",
                    },
                }
            )
    return fixtures


def build_compat_fixtures() -> list[dict[str, Any]]:
    fixtures: list[dict[str, Any]] = []

    # 12 + 8*11 = 100
    compat_specs: list[tuple[str, int]] = [
        ("COMPAT_OLD_TOOLCHAIN_PIN", 12),
        ("COMPAT_SELF_OR_PRIMITIVE_TYPE_DEF", 11),
        ("COMPAT_TRIANGULAR_PAIR_LOOP", 11),
        ("COMPAT_VM_ONLY_TEST_TAPE", 11),
        ("COMPAT_HTTP_POOL_REMOVED", 11),
        ("COMPAT_MUTEX_WITH_TRY_REMOVED", 11),
        ("COMPAT_META_VALUE_STACK_REMOVED", 11),
        ("COMPAT_FS_IMPL_MISSING_NLINK", 11),
        ("COMPAT_LINT_JSON_SCHEMA_V0_V1", 11),
    ]

    old_pins = ["0.0.21", "0.0.20", "0.0.22", "0.0.19", "0.0.18"]
    bad_type_names = ["Self", "u64", "str", "bool", "u8", "i64", "f64", "usize", "isize", "u32", "i32"]

    idx = 0
    for rule_id, count in compat_specs:
        for k in range(count):
            idx += 1
            manifest: str | None = None
            if rule_id == "COMPAT_OLD_TOOLCHAIN_PIN":
                pin = old_pins[k % len(old_pins)]
                src = f"namespace compat_mod_{idx}\n\npub fn ping_{idx}() -> u64 {{ 1u64 }}\n"
                manifest = make_manifest(name=f"compat_mod_{idx}", caps=[], toolchain=pin)
            elif rule_id == "COMPAT_SELF_OR_PRIMITIVE_TYPE_DEF":
                tname = bad_type_names[k % len(bad_type_names)]
                if k % 3 == 0:
                    src = f"namespace compat_mod_{idx}\n\npub enum {tname} {{ A, B }}\n"
                elif k % 3 == 1:
                    src = f"namespace compat_mod_{idx}\n\npub type {tname} = u64\n"
                else:
                    src = f"namespace compat_mod_{idx}\n\npub struct {tname} {{ pub inner: u64 }}\n"
            elif rule_id == "COMPAT_TRIANGULAR_PAIR_LOOP":
                if k % 2 == 0:
                    src = (
                        f"namespace compat_mod_{idx}\n\n"
                        f"pub fn pairs_{idx}(n: u64) -> u64 {{\n"
                        f"    let acc: u64 = 0u64\n"
                        f"    for i in 0u64..n {{\n"
                        f"        for j in (i + 1u64)..n {{\n"
                        f"            acc = acc.saturating_add(i + j)\n"
                        f"        }}\n"
                        f"    }}\n"
                        f"    acc\n"
                        f"}}\n"
                    )
                else:
                    src = (
                        f"namespace compat_mod_{idx}\n\n"
                        f"pub fn scan_{idx}(limit: u64) -> u64 {{\n"
                        f"    let sum: u64 = 0u64\n"
                        f"    for row in 0..limit {{\n"
                        f"        for col in row+1..limit {{\n"
                        f"            sum = sum.saturating_add(col)\n"
                        f"        }}\n"
                        f"    }}\n"
                        f"    sum\n"
                        f"}}\n"
                    )
            elif rule_id == "COMPAT_VM_ONLY_TEST_TAPE":
                src = (
                    f"namespace compat_mod_{idx}\n\n"
                    f"test \"prop legacy tape {idx}\" (seed: u64, mut t: std.Tape) {{\n"
                    f"    let _ = seed\n"
                    f"    let v = t.u64()\n"
                    f"    assert(v >= 0u64)\n"
                    f"}}\n"
                )
            elif rule_id == "COMPAT_HTTP_POOL_REMOVED":
                if k % 2 == 0:
                    src = (
                        f"namespace compat_mod_{idx}\n\n"
                        f"pub fn mk_pool_{idx}() -> u64 {{\n"
                        f"    let _pool = http.Pool.new(8u64)\n"
                        f"    8u64\n"
                        f"}}\n"
                    )
                else:
                    src = (
                        f"namespace compat_mod_{idx}\n\n"
                        f"pub fn mk_req_{idx}(url: str) -> FetchRequest {{\n"
                        f"    FetchRequest {{ url: url }}\n"
                        f"}}\n"
                    )
            elif rule_id == "COMPAT_MUTEX_WITH_TRY_REMOVED":
                if k % 3 == 0:
                    src = (
                        f"namespace compat_mod_{idx}\n\n"
                        f"pub fn lock_step_{idx}(m: Mutex<u64>) -> u64 {{\n"
                        f"    m.with_try(|v| v)\n"
                        f"}}\n"
                    )
                elif k % 3 == 1:
                    src = (
                        f"namespace compat_mod_{idx}\n\n"
                        f"pub fn lock_ref_{idx}() -> u64 {{\n"
                        f"    let _f = Mutex.with_try\n"
                        f"    0u64\n"
                        f"}}\n"
                    )
                else:
                    src = (
                        f"namespace compat_mod_{idx}\n\n"
                        f"pub fn shared_ref_{idx}() -> u64 {{\n"
                        f"    let _f = Shared.with_try\n"
                        f"    0u64\n"
                        f"}}\n"
                    )
            elif rule_id == "COMPAT_META_VALUE_STACK_REMOVED":
                src = (
                    f"namespace compat_mod_{idx}\n\n"
                    f"pub fn depth_{idx}() -> u64 {{\n"
                    f"    std.meta.value_stack().len()\n"
                    f"}}\n"
                )
            elif rule_id == "COMPAT_FS_IMPL_MISSING_NLINK":
                if k % 2 == 0:
                    src = (
                        f"namespace compat_mod_{idx}\n\n"
                        f"layer CustomFs_{idx} : std.sys.Fs {{\n"
                        f"    fn stat(self, path: str) -> Stat {{\n"
                        f"        Stat {{ size: path.len(), mode: 0o644u32 }}\n"
                        f"    }}\n"
                        f"}}\n"
                    )
                else:
                    src = (
                        f"namespace compat_mod_{idx}\n\n"
                        f"impl std.sys.Fs for VirtualFs_{idx} {{\n"
                        f"    fn stat(self, path: str) -> Stat {{\n"
                        f"        Stat {{ size: path.len(), mtime_ms: 0u64 }}\n"
                        f"    }}\n"
                        f"}}\n"
                    )
            else:  # COMPAT_LINT_JSON_SCHEMA_V0_V1
                if k % 3 == 0:
                    src = (
                        f"namespace compat_mod_{idx}\n\n"
                        f"pub fn read_lint_{idx}(cur: std.json.Cursor) -> bool {{\n"
                        f"    cur.field(\"diagnostics\")\n"
                        f"    true\n"
                        f"}}\n"
                    )
                elif k % 3 == 1:
                    src = (
                        f"namespace compat_mod_{idx}\n\n"
                        f"pub fn count_lint_{idx}(report: LintOut) -> u64 {{\n"
                        f"    report.diagnostics.len()\n"
                        f"}}\n"
                    )
                else:
                    src = (
                        f"namespace compat_mod_{idx}\n\n"
                        f"pub fn check_callers_{idx}(report: LintOut) -> u64 {{\n"
                        f"    report.blocked_callers.len()\n"
                        f"}}\n"
                    )

            fixtures.append(
                {
                    "item_id": f"compat_{idx:03d}",
                    "category": "compat",
                    "op": "compat",
                    "expected_ok": False,
                    "expected_rules": [rule_id],
                    "payload": {
                        "source": src,
                        "manifest": manifest,
                        "target_version": "0.0.25",
                        "file": f"compat_{idx:03d}.blood",
                    },
                }
            )
    return fixtures


def build_caps_fixtures() -> list[dict[str, Any]]:
    fixtures: list[dict[str, Any]] = []
    idx = 0

    # 1. CAPS_UNDECLARED (10)
    undeclared_cases = [
        (".Fs", "let _ = std.sys.Fs.exists(\"a.txt\")", []),
        (".Net", "let _ = std.sys.Net.local_loopback()", []),
        (".Process", "let _ = std.sys.Process.pid()", []),
        (".Env", "let _ = std.os.args()", []),
        (".Clock", "let _ = std.sys.Clock.now_ms()", []),
        (".Random", "let _ = std.sys.Random.next_u64()", []),
        (".Db", "let _ = std.sys.Db.open(\"main\")", []),
        (".Tty", "let _ = std.sys.Tty.is_tty()", []),
        (".Scheduler", "let _ = std.sys.Scheduler.yield_now()", []),
        (".Ffi", "extern \"C\" fn c_probe(x: u64) -> u64;", []),
    ]
    for cap, stmt, declared in undeclared_cases:
        idx += 1
        if cap == ".Ffi":
            src = f"namespace caps_mod_{idx}\n\n{stmt}\npub fn ok_{idx}() -> u64 {{ 1u64 }}\n"
        else:
            src = f"namespace caps_mod_{idx}\n\npub fn run_{idx}() -> u64 {{\n    {stmt}\n    0u64\n}}\n"
        manifest = make_manifest(name=f"caps_mod_{idx}", caps=declared, toolchain="0.0.25")
        fixtures.append(
            {
                "item_id": f"caps_{idx:03d}",
                "category": "caps",
                "op": "audit",
                "expected_ok": False,
                "expected_rules": ["CAPS_UNDECLARED"],
                "payload": {
                    "source": src,
                    "manifest": manifest,
                    "target_version": "0.0.25",
                    "file": f"caps_{idx:03d}.blood",
                },
            }
        )

    # 2. CAPS_OVERBROAD_UNUSED (9)
    overbroad_caps = [
        [".Fs"],
        [".Net"],
        [".Process"],
        [".Env"],
        [".Stdio"],
        [".Clock"],
        [".Random"],
        [".Db", ".Fs"],
        [".Net", ".Tty"],
    ]
    for caps_list in overbroad_caps:
        idx += 1
        src = f"namespace caps_mod_{idx}\n\npub fn pure_add_{idx}(a: u64, b: u64) -> u64 {{ a.saturating_add(b) }}\n"
        manifest = make_manifest(name=f"caps_mod_{idx}", caps=caps_list, toolchain="0.0.25")
        fixtures.append(
            {
                "item_id": f"caps_{idx:03d}",
                "category": "caps",
                "op": "audit",
                "expected_ok": False,
                "expected_rules": ["CAPS_OVERBROAD_UNUSED"],
                "payload": {
                    "source": src,
                    "manifest": manifest,
                    "target_version": "0.0.25",
                    "file": f"caps_{idx:03d}.blood",
                },
            }
        )

    # 3. CAPS_OMITTED (8)
    for k in range(8):
        idx += 1
        src = f"namespace caps_mod_{idx}\n\npub fn pure_mul_{idx}(a: u64, b: u64) -> u64 {{ a.saturating_mul(b) }}\n"
        manifest = make_manifest(name=f"caps_mod_{idx}", caps=None, toolchain="0.0.25")
        fixtures.append(
            {
                "item_id": f"caps_{idx:03d}",
                "category": "caps",
                "op": "audit",
                "expected_ok": False,
                "expected_rules": ["CAPS_OMITTED"],
                "payload": {
                    "source": src,
                    "manifest": manifest,
                    "target_version": "0.0.25",
                    "file": f"caps_{idx:03d}.blood",
                },
            }
        )

    # 4. CAPS_MANIFEST_INVALID (7)
    bad_manifests = [
        "",
        "   \n  ",
        "Package { caps: [] }",
        'Package { name: "", caps: [] }',
        'Package { name: "bad_unclosed", caps: [',
        'NotAPackage { name: "x" }',
        'Package { name: "extra", caps: [] } trailing_token',
    ]
    for bm in bad_manifests:
        idx += 1
        src = f"namespace caps_mod_{idx}\n\npub fn ok_{idx}() -> u64 {{ 1u64 }}\n"
        fixtures.append(
            {
                "item_id": f"caps_{idx:03d}",
                "category": "caps",
                "op": "audit",
                "expected_ok": False,
                "expected_rules": ["CAPS_MANIFEST_INVALID"],
                "payload": {
                    "source": src,
                    "manifest": bm,
                    "target_version": "0.0.25",
                    "file": f"caps_{idx:03d}.blood",
                },
            }
        )

    # 5. DEPS_UNLISTED_PACKAGE (8)
    unlisted_calls = [
        ("http", "http.Client.default()"),
        ("toml", "toml.parse(raw)"),
        ("yaml", "yaml.decode(raw)"),
        ("regex", "regex.compile(\"^[a-z]+$\")"),
        ("time", "time.Duration.from_millis(50u64)"),
        ("semver", "semver.parse(\"0.0.25\")"),
        ("diff", "diff.lines(a, b)"),
        ("csv", "csv.parse_rows(raw)"),
    ]
    for pkg, call_expr in unlisted_calls:
        idx += 1
        src = (
            f"namespace caps_mod_{idx}\n\n"
            f"pub fn use_{pkg}_{idx}(raw: str, a: str, b: str) -> u64 {{\n"
            f"    let _ = {call_expr}\n"
            f"    raw.len().saturating_add(a.len()).saturating_add(b.len())\n"
            f"}}\n"
        )
        manifest = make_manifest(name=f"caps_mod_{idx}", caps=[], deps=[], toolchain="0.0.25")
        fixtures.append(
            {
                "item_id": f"caps_{idx:03d}",
                "category": "caps",
                "op": "audit",
                "expected_ok": False,
                "expected_rules": ["DEPS_UNLISTED_PACKAGE"],
                "payload": {
                    "source": src,
                    "manifest": manifest,
                    "target_version": "0.0.25",
                    "file": f"caps_{idx:03d}.blood",
                },
            }
        )

    # 6. DEPS_DUPLICATE (8)
    dup_pkgs = ["http", "kv", "toml", "regex", "time", "semver", "yaml", "csv"]
    for pkg in dup_pkgs:
        idx += 1
        if pkg == "kv":
            src = (
                f"namespace caps_mod_{idx}\n\n"
                f"pub fn run_{idx}() -> u64 needs {{ std.sys.Db }} {{\n"
                f"    let _ = kv.KvDb.open(\"test\")\n"
                f"    1u64\n"
                f"}}\n"
            )
            caps = [".Db"]
        else:
            src = (
                f"namespace caps_mod_{idx}\n\n"
                f"pub fn run_{idx}(s: str) -> u64 {{\n"
                f"    let _ = {pkg}.parse(s)\n"
                f"    1u64\n"
                f"}}\n"
            )
            caps = []
        manifest = make_manifest(
            name=f"caps_mod_{idx}",
            caps=caps,
            deps=[pkg],
            test_deps=[pkg],
            toolchain="0.0.25",
        )
        fixtures.append(
            {
                "item_id": f"caps_{idx:03d}",
                "category": "caps",
                "op": "audit",
                "expected_ok": False,
                "expected_rules": ["DEPS_DUPLICATE"],
                "payload": {
                    "source": src,
                    "manifest": manifest,
                    "target_version": "0.0.25",
                    "file": f"caps_{idx:03d}.blood",
                },
            }
        )

    return fixtures


def build_normalize_fixtures() -> list[dict[str, Any]]:
    fixtures: list[dict[str, Any]] = []
    idx = 0

    # 1. Raw ANSI blood check / lint / test logs (12)
    ansi_cases = [
        ("syntax_error", "let x = base ** 2u64", "unexpected token '**' in expression"),
        ("cannot_mutate_immutable_borrow", "f(x)", "cannot mutate immutable borrow parameter 'x'"),
        ("linear_not_consumed", "let p = begin_audit()", "linear variable 'p' is not consumed along all paths"),
        ("use_after_move", "use_val(move s)", "use of moved value 's'"),
        ("service_wiring", "std.sys.Stdio.println(\"hi\")", "missing required service std.sys.Stdio in needs clause"),
        ("unhandled_failure", "parse_val(raw)", "unhandled failure type PreflightError"),
        ("untyped_literal", "let n = 5", "ambiguous untyped integer literal '5'"),
        ("unbound_name", "let v = Some(1u64)", "unbound name 'Some' in current scope"),
        ("dot_call", "for x in xs.iter()", "no method named 'iter' on Vec<u64>"),
        ("moved_read_param", "consume(move arg)", "cannot move out of read-borrowed parameter 'arg'"),
        ("loop_arity_mismatch", "continue(acc)", "loop arity mismatch: expected 2 state arguments, got 1"),
        ("missing_provider", "run_app()", "missing provider for service std.sys.Clock"),
    ]
    for code, snip, msg in ansi_cases:
        idx += 1
        line_no = 10 + idx
        col_no = 5 + (idx % 12)
        raw_log = (
            f"\x1b[1;31m[check] rejected {code}\x1b[0m: {msg}\n"
            f"\x1b[36m --> \x1b[0msrc/mod_{idx}.blood:{line_no}:{col_no}\n"
            f"\x1b[34m   |\x1b[0m\n"
            f"\x1b[34m{line_no:2d} |\x1b[0m     {snip}\n"
            f"\x1b[34m   |\x1b[0m     \x1b[1;31m^^^^^^ {msg}\x1b[0m\n"
            f"\x1b[34m   |\x1b[0m\n"
            f"\x1b[1;32mnote\x1b[0m: compiled unit core.mod_{idx} in blood 0.0.21 (#6a1e4800)\n"
            f"\x1b[90mtelemetry: work=4281 causes=19 answers=714 head=0x104a8c00 roots=12\x1b[0m\n"
        )
        fixtures.append(
            {
                "item_id": f"norm_{idx:03d}",
                "category": "normalize",
                "op": "normalize",
                "expected_ok": False,
                "expected_rules": [code],
                "payload": {"raw": raw_log},
            }
        )

    # 2. Bloated `blood --json check` telemetry JSONs (14)
    check_codes = [
        ("syntax_error", "/* unsupported */", "unexpected token '/'"),
        ("linear_not_consumed", "let p = checkout()", "linear value 'p' dropped without consumption"),
        ("service_wiring", "std.sys.Fs.read_text(p)", "service std.sys.Fs not provided"),
        ("cannot_mutate_immutable_borrow", "buf.push_byte(1u8)", "cannot mutate immutable borrow 'buf'"),
        ("use_after_move", "encode(move req)", "value 'req' used after move"),
        ("unhandled_failure", "cur.next_field()", "unhandled failure std.json.Bad"),
        ("unbound_name", "let m = std.collections.Map", "unbound name 'collections'"),
    ]
    for k in range(14):
        idx += 1
        code, snip, msg = check_codes[k % len(check_codes)]
        telemetry_obj = {
            "ok": False,
            "diagnostics": [
                f"\x1b[31m[check] rejected {code}\x1b[0m: {msg}\n --> core/src/m_{idx}.blood:{12+k}:9\n{12+k} | {snip}"
            ],
            "work": {
                "checked_defs": 128 + k,
                "obligations": 940 + k * 7,
                "cache_hits": 412,
                "pass_timings_us": [120, 440, 890, 1520, 310],
            },
            "causes": [
                {"id": c, "kind": "obligation", "def": f"core.fn_{c}", "detail": "internal solver trace entry"}
                for c in range(8)
            ],
            "answers": [
                {"query": f"ty_check_{a}", "status": "solved", "cost_ns": 1420 + a * 17}
                for a in range(10)
            ],
            "head": {"branch": "main", "vintage": "#84dcf744", "compiler": "0.0.21"},
            "roots": [f"core.mod_{r}" for r in range(12)],
        }
        fixtures.append(
            {
                "item_id": f"norm_{idx:03d}",
                "category": "normalize",
                "op": "normalize",
                "expected_ok": False,
                "expected_rules": [code],
                "payload": {"raw": json.dumps(telemetry_obj, separators=(",", ":"))},
            }
        )

    # 3. `blood lint --json` v0+v1 outputs (10)
    lint_rules = [
        ("unused_local", "helper_a", "unused local variable 'tmp'"),
        ("SilentCatch", "parse_item", "catch arm silently discards error"),
        ("EmptyCatchSwallow", "load_cfg", "empty catch block swallows failure"),
        ("unused_local", "scan_loop", "unused local variable 'prev'"),
        ("SilentCatch", "read_sock", "catch arm returns default without logging"),
    ]
    for k in range(10):
        idx += 1
        rule, sym, msg = lint_rules[k % len(lint_rules)]
        lint_obj = {
            "schema_version": "0.0.21+v1",
            "findings": [
                {
                    "rule": rule,
                    "severity": "warning",
                    "def_name": f"core.{sym}_{idx}",
                    "span": {
                        "file": f"core/src/l_{idx}.blood",
                        "line": 20 + k,
                        "col": 7,
                        "snippet": "let tmp = compute(x)",
                    },
                    "message": f"\x1b[33m{msg}\x1b[0m",
                    "suggestion": "Remove or prefix with '_tmp'.",
                }
            ],
            "diagnostics": [
                {
                    "code": rule,
                    "severity": "warning",
                    "symbol": f"core.{sym}_{idx}",
                    "span": f"core/src/l_{idx}.blood:{20+k}:7",
                    "message": msg,
                    "fix": "Remove or prefix with '_tmp'.",
                }
            ],
            "blocked_callers": [f"cli.caller_{c}" for c in range(12)],
            "telemetry": {"lint_ms": 14, "defs_scanned": 210, "vintage": "#84dcf744"},
        }
        fixtures.append(
            {
                "item_id": f"norm_{idx:03d}",
                "category": "normalize",
                "op": "normalize",
                "expected_ok": False,
                "expected_rules": [rule],
                "payload": {"raw": json.dumps(lint_obj, separators=(",", ":"))},
            }
        )

    # 4. `blood test --json` refusal & failed choice logs (8)
    for k in range(8):
        idx += 1
        test_obj = {
            "engine": "vm" if k % 2 == 0 else "release",
            "passed": 24,
            "failed": 1,
            "choices": [
                {
                    "name": f"core.test_ok_{p}",
                    "observation": {"stop": "Passed", "detail": "ok"},
                    "duration_us": 120 + p * 10,
                }
                for p in range(10)
            ]
            + [
                {
                    "name": f"core.test_fail_{idx}",
                    "observation": {
                        "stop": "Failed" if k % 2 == 0 else "Trapped",
                        "detail": "\x1b[31massert failed: expected 42, got 0\x1b[0m"
                        if k % 2 == 0
                        else "blood trap: integer_overflow in add_count",
                        "file": f"core/src/t_{idx}.blood",
                        "line": 44 + k,
                        "col": 5,
                    },
                    "duration_us": 980,
                }
            ],
            "refusals": (
                [{"name": f"core.test_refused_{idx}", "why": "missing std.sys.Clock provider"}]
                if k % 3 == 0
                else []
            ),
        }
        expected_code = "test_refusal" if (k % 3 == 0) else ("assertion_failed" if k % 2 == 0 else "integer_overflow")
        fixtures.append(
            {
                "item_id": f"norm_{idx:03d}",
                "category": "normalize",
                "op": "normalize",
                "expected_ok": False,
                "expected_rules": [expected_code],
                "payload": {"raw": json.dumps(test_obj, separators=(",", ":"))},
            }
        )

    # 5. Toolchain pin / workspace refusal / runtime trap logs (6)
    toolchain_cases = [
        (
            "toolchain_pin",
            "\x1b[1;31mblood: ./package.blood pins Blood 0.0.21, but active toolchain is 0.0.25 (OLDEST_CHECKOUT_PIN=0.0.23)\x1b[0m\n"
            "hint: update toolchain pin or run BLOOD_TOOLCHAIN_AUTO=0",
        ),
        (
            "workspace_refused",
            json.dumps(
                {
                    "ok": False,
                    "error": "workspace_refused",
                    "message": "\x1b[31mcore package declares forbidden capability .Fs\x1b[0m",
                    "details": {"member": "core", "grant": ".Fs", "allowed": []},
                },
                separators=(",", ":"),
            ),
        ),
        (
            "no_project",
            "\x1b[31merror: no Blood workspace or package.blood found in current directory\x1b[0m\n"
            "hint: run from a directory containing workspace.blood or package.blood",
        ),
        (
            "bounds_check",
            "\x1b[1;31mblood trap: bounds_check\x1b[0m: index 16 out of bounds for slice of len 8\n"
            "  at core.read_header (core/src/hdr.blood:88:14)",
        ),
        (
            "runtime_failure",
            "\x1b[31mblood failure: unhandled panic in worker task #3\x1b[0m\n"
            "  backtrace frames: 14 (omitted)",
        ),
        (
            "no_project",
            json.dumps(
                {
                    "ok": False,
                    "error": "no_project",
                    "message": "no package.blood or workspace.blood found",
                    "searched": ["/tmp/demo", "/tmp"],
                },
                separators=(",", ":"),
            ),
        ),
    ]
    for code, raw_text in toolchain_cases:
        idx += 1
        fixtures.append(
            {
                "item_id": f"norm_{idx:03d}",
                "category": "normalize",
                "op": "normalize",
                "expected_ok": False,
                "expected_rules": [code],
                "payload": {"raw": raw_text},
            }
        )

    return fixtures


def main() -> int:
    clean = build_clean_fixtures()
    habits = build_habits_fixtures()
    compat = build_compat_fixtures()
    caps = build_caps_fixtures()
    norm = build_normalize_fixtures()

    all_fixtures = clean + habits + compat + caps + norm
    assert len(clean) == 150, len(clean)
    assert len(habits) == 150, len(habits)
    assert len(compat) == 100, len(compat)
    assert len(caps) == 50, len(caps)
    assert len(norm) == 50, len(norm)
    assert len(all_fixtures) == 500, len(all_fixtures)

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with OUT_PATH.open("w", encoding="utf-8") as fh:
        for row in all_fixtures:
            fh.write(json.dumps(row, separators=(",", ":"), ensure_ascii=False) + "\n")

    sizes = [len(f["payload"]["source"]) for f in clean]
    print(
        f"Generated {len(all_fixtures)} fixtures -> {OUT_PATH} "
        f"(clean size range: {min(sizes)}..{max(sizes)} bytes)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
