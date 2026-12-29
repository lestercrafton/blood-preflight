#!/usr/bin/env python3
"""Offline Blood preflight verifier & self-test demo. Python 3.10+, stdlib only."""

from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Any

VERSION = "0.3.0"
SCHEMA_VERSION = "blood-preflight/v1"
DEFAULT_TARGET_VERSION = "0.0.25"
MAX_INPUT_BYTES = 1_048_576
MAX_JSON_DEPTH = 128

ALLOWED_AUDIT_KEYS = frozenset({"source", "manifest", "target_version", "file"})

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")

CAP_PATTERNS: list[tuple[str, tuple[str, ...]]] = [
    (".Fs", ("std.sys.Fs", "std.fs_ops.", "std.r#test.TempDir", "std.io.FdLineReader")),
    (".Net", ("std.sys.Net", "std.net.", "std.sys.Dns", "std.sys.Poll", "std.sys.Unix")),
    (".Process", ("std.sys.Process",)),
    (".Env", ("std.sys.Env", "std.os.args", "std.os.env")),
    (".Stdio", ("std.sys.Stdio", "std.io.StdinLineReader", "std.io.StdoutWriter")),
    (".Tty", ("std.sys.Tty",)),
    (".Clock", ("std.sys.Clock",)),
    (".Random", ("std.sys.Random",)),
    (".Db", ("std.sys.Db", "kv.KvDb")),
    (".Scheduler", ("std.sys.Scheduler",)),
    (".Ffi", ("std.os.Libc", "extern service", "@export")),
]

ECOSYSTEM_PACKAGES = frozenset({
    "arrow", "cbor", "config", "csv", "gguf", "md", "mermaid", "msgpack", "parquet",
    "pdf", "proto", "semver", "toml", "xml", "yaml", "brotli", "lz4", "snappy",
    "tar", "xz", "zip", "bsqlite", "kv", "pg", "redis", "sql", "grpc", "http",
    "jsonrpc", "jwt", "quic", "tls", "ansi", "diff", "fuzzy", "grammar", "regex",
    "syntax", "tree_sitter", "bitmap", "blas", "cache", "decimal", "graph", "kmeans",
    "math", "pool", "ratelimit", "rational", "schedule", "sketch", "trie", "uint",
    "bls", "kzg", "merkle", "secp256k1", "ui", "tui", "terminal", "vt", "pty",
    "audio", "color", "ffv1", "flac", "gpu", "image", "materials", "motion", "noise",
    "shader", "svg", "time", "timeline", "abi", "binfmt", "blood_core", "git", "jni",
    "log", "metrics", "objc", "otel", "verify", "walk", "watch", "core",
})

DIAG_HINTS = {
    "linear_not_consumed": "Consume every linear value exactly once along all control-flow paths before scope exit.",
    "use_after_move": "Do not reuse a moved linear/owned value; borrow or restructure ownership before move.",
    "service_wiring": "Declare the required capability in package.blood caps: [...] or provide a handler/test layer.",
    "cannot_mutate_immutable_borrow": "Pass `mut x` at call site and declare `mut` on the parameter to mutate.",
    "unhandled_failure": "Propagate with `?` (adding `fails { ... }`) or handle explicitly with `try { ... } catch { ... }`.",
    "syntax_error": "Check Blood syntax: no `;` at statement end, dot paths (`.`), explicit `namespace`, and `pub`/`priv`.",
    "unbound_name": "Verify spelling, `namespace`, or dot-path prefix (`std.text.*`, `Option.Some`, etc.).",
}


def _reject_constant(token: str) -> None:
    raise ValueError(f"Non-RFC-8259 numeric constant rejected: {token}")


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, val in pairs:
        if key in out:
            raise ValueError(f"Duplicate JSON object key rejected: {key}")
        out[key] = val
    return out


def _check_json_depth(root: Any, max_depth: int = MAX_JSON_DEPTH) -> None:
    stack: list[tuple[Any, int]] = [(root, 0)]
    while stack:
        node, depth = stack.pop()
        if isinstance(node, dict):
            nxt = depth + 1
            if nxt > max_depth:
                raise ValueError(f"JSON nesting depth limit ({max_depth}) exceeded.")
            for val in node.values():
                if isinstance(val, (dict, list)):
                    stack.append((val, nxt))
        elif isinstance(node, list):
            nxt = depth + 1
            if nxt > max_depth:
                raise ValueError(f"JSON nesting depth limit ({max_depth}) exceeded.")
            for val in node:
                if isinstance(val, (dict, list)):
                    stack.append((val, nxt))


def _assert_no_lone_surrogates(value: Any) -> None:
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ValueError("Lone UTF-16 surrogate rejected.") from exc
    elif isinstance(value, dict):
        for k, v in value.items():
            _assert_no_lone_surrogates(k)
            _assert_no_lone_surrogates(v)
    elif isinstance(value, list):
        for item in value:
            _assert_no_lone_surrogates(item)


def parse_strict_json(raw: str) -> Any:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("Empty JSON input.")
    if len(raw.encode("utf-8")) > MAX_INPUT_BYTES:
        raise ValueError(f"Input exceeds {MAX_INPUT_BYTES} bytes.")
    parsed = json.loads(
        raw,
        object_pairs_hook=_unique_keys,
        parse_constant=_reject_constant,
    )
    _check_json_depth(parsed, MAX_JSON_DEPTH)
    _assert_no_lone_surrogates(parsed)
    return parsed


def mask_strings_and_comments(source: str) -> tuple[str, list[tuple[int, int, str]]]:
    """Replace strings and comments with spaces while preserving lines/cols; record /* positions."""
    out: list[str] = []
    block_comments: list[tuple[int, int, str]] = []
    n = len(source)
    i = 0
    line = 1
    col = 1

    def push_masked(ch: str) -> None:
        out.append("\n" if ch == "\n" else " ")

    while i < n:
        ch = source[i]
        # Line comment //
        if ch == "/" and i + 1 < n and source[i + 1] == "/":
            while i < n and source[i] != "\n":
                push_masked(source[i])
                i += 1
                col += 1
            continue
        # Block comment /* ... */
        if ch == "/" and i + 1 < n and source[i + 1] == "*":
            start_line, start_col = line, col
            start_idx = i
            i += 2
            col += 2
            push_masked("/")
            push_masked("*")
            while i < n:
                if source[i] == "*" and i + 1 < n and source[i + 1] == "/":
                    push_masked("*")
                    push_masked("/")
                    i += 2
                    col += 2
                    break
                if source[i] == "\n":
                    push_masked("\n")
                    line += 1
                    col = 1
                else:
                    push_masked(source[i])
                    col += 1
                i += 1
            block_comments.append((start_line, start_col, source[start_idx:min(i, start_idx + 80)]))
            continue
        # Triple-quoted string """..."""
        if source.startswith('"""', i):
            for _ in range(3):
                push_masked('"')
                i += 1
                col += 1
            while i < n:
                if source.startswith('"""', i):
                    for _ in range(3):
                        push_masked('"')
                        i += 1
                        col += 1
                    break
                if source[i] == "\n":
                    push_masked("\n")
                    line += 1
                    col = 1
                else:
                    push_masked(source[i])
                    col += 1
                i += 1
            continue
        # Raw string r"..." / r#"..."#
        if ch == "r" and i + 1 < n and (source[i + 1] == '"' or source[i + 1] == "#"):
            j = i + 1
            hashes = 0
            while j < n and source[j] == "#":
                hashes += 1
                j += 1
            if j < n and source[j] == '"':
                while i <= j:
                    push_masked(source[i])
                    i += 1
                    col += 1
                end_marker = '"' + ("#" * hashes)
                while i < n:
                    if source.startswith(end_marker, i):
                        for _ in range(len(end_marker)):
                            push_masked(source[i])
                            i += 1
                            col += 1
                        break
                    if source[i] == "\n":
                        push_masked("\n")
                        line += 1
                        col = 1
                    else:
                        push_masked(source[i])
                        col += 1
                    i += 1
                continue
        # Double-quoted string
        if ch == '"':
            push_masked('"')
            i += 1
            col += 1
            while i < n:
                c = source[i]
                if c == "$" and i + 1 < n and source[i + 1] == "$":
                    push_masked("$")
                    push_masked("$")
                    i += 2
                    col += 2
                    continue
                if c == "$" and i + 1 < n and source[i + 1] == "{":
                    push_masked("$")
                    push_masked("{")
                    i += 2
                    col += 2
                    interp_depth = 1
                    while i < n and interp_depth > 0:
                        ic = source[i]
                        if ic == "{":
                            interp_depth += 1
                        elif ic == "}":
                            interp_depth -= 1
                        elif ic == '"':
                            push_masked('"')
                            i += 1
                            col += 1
                            while i < n:
                                sc = source[i]
                                if sc == "\\" and i + 1 < n:
                                    push_masked(sc)
                                    push_masked(source[i + 1])
                                    if source[i + 1] == "\n":
                                        line += 1
                                        col = 1
                                    else:
                                        col += 2
                                    i += 2
                                    continue
                                push_masked(sc)
                                if sc == "\n":
                                    line += 1
                                    col = 1
                                else:
                                    col += 1
                                i += 1
                                if sc == '"':
                                    break
                            continue
                        push_masked(ic)
                        if ic == "\n":
                            line += 1
                            col = 1
                        else:
                            col += 1
                        i += 1
                    continue
                if c == "\\" and i + 1 < n:
                    push_masked(c)
                    i += 1
                    col += 1
                    if source[i] == "\n":
                        push_masked("\n")
                        line += 1
                        col = 1
                    else:
                        push_masked(source[i])
                        col += 1
                    i += 1
                    continue
                if c == '"':
                    push_masked('"')
                    i += 1
                    col += 1
                    break
                if c == "\n":
                    push_masked("\n")
                    line += 1
                    col = 1
                else:
                    push_masked(c)
                    col += 1
                i += 1
            continue
        # Char literal '...'
        if ch == "'":
            push_masked("'")
            i += 1
            col += 1
            while i < n:
                c = source[i]
                if c == "$" and i + 1 < n and source[i + 1] == "$":
                    push_masked("$")
                    push_masked("$")
                    i += 2
                    col += 2
                    continue
                if c == "$" and i + 1 < n and source[i + 1] == "{":
                    push_masked("$")
                    push_masked("{")
                    i += 2
                    col += 2
                    interp_depth = 1
                    while i < n and interp_depth > 0:
                        ic = source[i]
                        if ic == "{":
                            interp_depth += 1
                        elif ic == "}":
                            interp_depth -= 1
                        elif ic == '"':
                            push_masked('"')
                            i += 1
                            col += 1
                            while i < n:
                                sc = source[i]
                                if sc == "\\" and i + 1 < n:
                                    push_masked(sc)
                                    push_masked(source[i + 1])
                                    if source[i + 1] == "\n":
                                        line += 1
                                        col = 1
                                    else:
                                        col += 2
                                    i += 2
                                    continue
                                push_masked(sc)
                                if sc == "\n":
                                    line += 1
                                    col = 1
                                else:
                                    col += 1
                                i += 1
                                if sc == '"':
                                    break
                            continue
                        push_masked(ic)
                        if ic == "\n":
                            line += 1
                            col = 1
                        else:
                            col += 1
                        i += 1
                    continue
                if c == "\\" and i + 1 < n:
                    push_masked(c)
                    push_masked(source[i + 1])
                    i += 2
                    col += 2
                    continue
                if c == "'":
                    push_masked("'")
                    i += 1
                    col += 1
                    break
                if c == "\n":
                    break
                push_masked(c)
                i += 1
                col += 1
            continue

        out.append(ch)
        if ch == "\n":
            line += 1
            col = 1
        else:
            col += 1
        i += 1

    return "".join(out), block_comments


def make_finding(
    rule_id: str,
    stage: str,
    severity: str,
    file_name: str,
    line: int,
    col: int,
    snippet: str,
    message: str,
    hint: str,
) -> dict[str, Any]:
    return {
        "rule_id": rule_id,
        "stage": stage,
        "severity": severity,
        "file": file_name,
        "line": line,
        "col": col,
        "snippet": snippet.strip()[:120],
        "message": message,
        "hint": hint,
    }


def scan_habits(source: str, masked: str, block_comments: list[tuple[int, int, str]], file_name: str) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    raw_lines = source.splitlines()
    masked_lines = masked.splitlines()

    for ln, col, snip in block_comments:
        findings.append(make_finding(
            "TRAP_BLOCK_COMMENT", "habits", "error", file_name, ln, col, snip,
            "Block comments /* ... */ are not supported in Blood.",
            "Replace /* ... */ with // or /// line comments.",
        ))

    has_namespace = False
    brace_depth = 0
    for idx, mline in enumerate(masked_lines):
        ln = idx + 1
        raw_line = raw_lines[idx] if idx < len(raw_lines) else ""
        stripped = mline.strip()
        if re.match(r"^namespace\s+[A-Za-z_][A-Za-z0-9_.]*", stripped):
            has_namespace = True

        for rule_id, pat, msg, hint in [
            ("TRAP_POW_OP", r"\*\*", "Power operator '**' is not supported in Blood.", "Use repeated multiplication or std.math helpers."),
            ("TRAP_ASYNC_FN", r"\basync\s+fn\b|\bawait\b", "Blood does not use async fn / await.", "Use std.tasks, fork, and Channel/Sink."),
            ("TRAP_CAMEL_STARTS_ENDS_WITH", r"\.(?:startsWith|endsWith)\s*\(", "CamelCase string prefix/suffix check.", "Use snake_case .starts_with(...) or .ends_with(...)."),
            ("TRAP_JSON_JS_API", r"\bJSON\.(?:stringify|parse)\b", "JavaScript JSON API is not in Blood.", "Use std.json.encode, std.json.decode<T>, or std.json.Cursor."),
            ("TRAP_STRING_TYPE", r"(?::\s*|->\s*|<\s*|,\s*|\bnew\s+|\b)(?:String|Substring)(?=\s*(?:[,)>={\.]|\())", "Blood uses 'str' rather than 'String'/'Substring'.", "Replace String/Substring with str or std.bytes.Bytes."),
            ("TRAP_IMPORT_FROM", r"^(?:import\s+|from\s+\S+\s+import\b|use\s+[A-Za-z_][A-Za-z0-9_]*::)", "Foreign import/use syntax.", "Declare 'namespace' and use dot paths (std.text.trim)."),
            ("TRAP_AS_CAST", r"\b[A-Za-z0-9_)\]]+\s+as\s+(?:u8|u16|u32|u64|i8|i16|i32|i64|f32|f64|usize|isize|[A-Z][A-Za-z0-9_]*)\b", "Rust/TS 'as' cast is not supported in Blood.", "Use explicit conversion methods like .to_u64() or .to_i64()."),
            ("TRAP_LET_MUT", r"\blet\s+mut\b", "'let mut' is invalid in Blood; locals are reassignable.", "Write 'let x = ...'; 'mut' is only for borrows."),
            ("TRAP_TRIPLE_EQ", r"===|!==", "Strict JS equality '===' / '!==' does not exist in Blood.", "Use '==' or '!='."),
            ("TRAP_PRINTLN_MACRO", r"\b(?:println|eprintln|format|vec)!", "Rust '!' macros do not exist in Blood.", "Use std.sys.Stdio, string interpolation \"$x\", or Vec.new()."),
            ("TRAP_STD_COLLECTIONS", r"\bstd(?:\.|::)collections\b", "Blood has no std.collections module.", "Vec/Map/Set are in @prelude; OrderedMap/VecDeque are in std.*."),
            ("TRAP_ITER_METHOD", r"\.(?:iter|into_iter|iter_mut)\s*\(", "Blood collections do not use .iter().", "Use 'for x in xs', 'for x in mut xs', or .map/.filter."),
            ("TRAP_RUST_PATH_SEP", r"::(?!<)", "Blood uses '.' instead of '::' for module paths.", "Replace '::' with '.'."),
            ("TRAP_DIAMOND_NEQ", r"<>", "SQL/VB inequality operator '<>' is invalid in Blood.", "Use '!=' instead of '<>'."),
            ("TRAP_INC_DEC_OP", r"\+\+|--", "Increment/decrement '++'/'--' does not exist in Blood.", "Use 'i += 1' or 'i -= 1'."),
            ("TRAP_DO_WHILE", r"\bdo\s*\{[^}]*\}\s*while\b", "Blood has no 'do ... while' loop.", "Use 'loop { ... if !cond { break } }'."),
            ("TRAP_CATCH_PAREN", r"\bcatch\s*\(", "Blood 'catch' takes match arms in braces.", "Use 'catch { Err => ..., _ => ... }'."),
            ("TRAP_ANON_FN_EXPR", r"(?:=|\(|,|return)\s*fn\s*\([^)]*\)\s*(?:->\s*[A-Za-z0-9_.<>,\s]+)?\{", "Anonymous 'fn(...)' closure expression is invalid in Blood.", "Closures in Blood use '{ x => ... }'."),
            ("TRAP_JS_STRING_METHOD", r"\.(?:indexOf|toUpperCase|toLowerCase|toFixed|toString)\s*\(|(?<!fn\s)\.(?:includes)\s*\((?!\s*\.)", "JavaScript string/value method does not exist in Blood.", "Use .find(), .contains(), .to_ascii_uppercase(), .to_ascii_lowercase(), or \"$x\"."),
            ("TRAP_JS_MATH_PARSE", r"(?<![.\w])(?:Math\.(?:sin|cos|tan|floor|ceil|round|abs|sqrt|pow|max|min|log|exp|PI|E)\b|(?:parseFloat|parseInt)\s*\()", "JavaScript Math/parseFloat/parseInt API does not exist in Blood.", "Use std.math.* or std.num.parse_f64 / std.num.parse_i64."),
            ("TRAP_RETIRED_COPY", r"\.copy\s*\(\s*\)", "'.copy()' is retired in Blood.", "Use '.clone()' or '.to_owned()' (views)."),
        ]:
            m = re.search(pat, mline)
            if m:
                findings.append(make_finding(rule_id, "habits", "error", file_name, ln, m.start() + 1, raw_line, msg, hint))

        # Bare Some( / Ok( / Err( outside pattern position and not preceded by '.'
        if not re.search(r"=>|\bis\b|\blet\s+(?:Some|Ok|Err)\s*\(", mline):
            m = re.search(r"(?<![.\w])(?:Some|Ok|Err)\s*\(", mline)
            if m:
                findings.append(make_finding(
                    "TRAP_BARE_SOME_OK", "habits", "error", file_name, ln, m.start() + 1, raw_line,
                    "Bare enum constructor without leading dot or enum qualifier.",
                    "Prefix with '.' (.Some(x), .Ok(v), .Err(e)) or Option.Some/Result.Ok.",
                ))

        # Switch / case X:
        if re.search(r"\bswitch\s*(?:\(|[A-Za-z0-9_\"']+\s*\{)", mline) or (
            brace_depth > 0 and re.match(r"^\s*case\s+[^:\n]+:(?!:)", mline)
        ):
            findings.append(make_finding(
                "TRAP_SWITCH_CASE", "habits", "error", file_name, ln, 1, raw_line,
                "'switch' / 'case X:' does not exist in Blood.",
                "Use 'match x { Pat => ..., _ => ... }'.",
            ))

        # Python slicing xs[a:b] (excluding comprehensions and type annotations)
        if re.search(r"[A-Za-z0-9_)\]]\[[^\[\];=\n]*(?<!\bfor\s)(?::)[^\[\];=\n]*\]", mline) and not re.search(r"\bfor\b.*\bin\b", mline):
            findings.append(make_finding(
                "TRAP_PYTHON_SLICE", "habits", "error", file_name, ln, 1, raw_line,
                "Python-style ':' slicing is invalid in Blood.",
                "Blood slice ranges use '..' (e.g., 'xs[a..b]').",
            ))

        # Trailing semicolon in function bodies
        if brace_depth > 0 and re.search(r";\s*$", mline) and not re.search(r"\[[^\]]*;[^\]]*\]", mline):
            findings.append(make_finding(
                "TRAP_SEMICOLON_STMT", "habits", "warning", file_name, ln, len(mline.rstrip()), raw_line,
                "Trailing semicolon at end of Blood statement.",
                "Omit trailing ';' at statement ends.",
            ))

        # Top-level missing pub/priv
        if brace_depth == 0 and re.match(r"^(?:linear\s+)?(?:fn|struct|enum|trait|type|const)\b", stripped):
            findings.append(make_finding(
                "TRAP_MISSING_VISIBILITY", "habits", "warning", file_name, ln, 1, raw_line,
                "Top-level item lacks explicit pub/priv visibility.",
                "Prefix top-level declarations with 'pub' or 'priv' for 0.0.25 compatibility.",
            ))

        brace_depth = max(0, brace_depth + mline.count("{") - mline.count("}"))

    if not has_namespace and source.strip():
        findings.append(make_finding(
            "TRAP_MISSING_NAMESPACE", "habits", "warning", file_name, 1, 1, raw_lines[0] if raw_lines else "",
            "Blood source file lacks a top-level namespace declaration.",
            "Add 'namespace <pkg>' at the top of the file.",
        ))
    return findings


def _ver_tuple(tv: str) -> tuple[int, int, int]:
    parts = tv.strip().split(".")
    try:
        return (int(parts[0]), int(parts[1]), int(parts[2]))
    except (IndexError, ValueError):
        return (0, 0, 25)


def scan_compat(
    source: str,
    masked: str,
    manifest: str | None,
    target_version: str,
    file_name: str,
) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    raw_lines = source.splitlines()
    masked_lines = masked.splitlines()

    if manifest and _ver_tuple(target_version) >= (0, 0, 23):
        m = re.search(r'toolchain\s*:\s*"(\d+)\.(\d+)\.(\d+)"', manifest)
        if m and (int(m.group(1)), int(m.group(2)), int(m.group(3))) < (0, 0, 23):
            findings.append(make_finding(
                "COMPAT_OLD_TOOLCHAIN_PIN", "compat", "error", "package.blood", 1, 1, m.group(0),
                f"Manifest pins toolchain {m.group(1)}.{m.group(2)}.{m.group(3)} (< 0.0.23).",
                "Update toolchain pin to >= 0.0.23 for 0.0.25 OLDEST_CHECKOUT_PIN compatibility.",
            ))

    loop_stack: list[tuple[str, int]] = []
    has_v0_diag_access = False
    has_v1_findings_check = False

    for idx, mline in enumerate(masked_lines):
        ln = idx + 1
        raw_line = raw_lines[idx] if idx < len(raw_lines) else ""
        if re.search(r"\b(?:struct|enum|type)\s+(?:Self|u8|u16|u32|u64|u128|i8|i16|i32|i64|i128|f32|f64|bool|str|usize|isize)\b", mline):
            findings.append(make_finding(
                "COMPAT_SELF_OR_PRIMITIVE_TYPE_DEF", "compat", "error", file_name, ln, 1, raw_line,
                "User type named 'Self' or a primitive type is reserved in 0.0.25.",
                "Rename the user-defined type.",
            ))

        m_for = re.search(r"\bfor\s+([A-Za-z_][A-Za-z0-9_]*)\s+in\s+(.*)", mline)
        if m_for:
            var, rest = m_for.group(1), m_for.group(2)
            for outer_var, outer_depth in loop_stack:
                if re.search(rf"\(\s*{re.escape(outer_var)}\s*\+\s*1(?:u64)?\s*\)\s*\.\.|\b{re.escape(outer_var)}\s*\+\s*1(?:u64)?\s*\.\.", rest):
                    findings.append(make_finding(
                        "COMPAT_TRIANGULAR_PAIR_LOOP", "compat", "error", file_name, ln, 1, raw_line,
                        "Triangular pair loop (#4872) hits ownership/range issues in 0.0.25.",
                        "Flatten with a state-machine loop or extract an inner helper function.",
                    ))
                    break
            loop_stack.append((var, 0))

        if re.search(r"\btest\s+.*\bstd\.Tape\b", raw_line):
            findings.append(make_finding(
                "COMPAT_VM_ONLY_TEST_TAPE", "compat", "error", file_name, ln, 1, raw_line,
                "VM-only std.Tape test parameter fails under --release.",
                "Use `test \"name\" (seed: u64) { let t = std.tape.fresh(seed) ... }`.",
            ))
        if re.search(r"\bhttp\.Pool\b|\bFetchRequest\b", mline):
            findings.append(make_finding(
                "COMPAT_HTTP_POOL_REMOVED", "compat", "error", file_name, ln, 1, raw_line,
                "http.Pool / FetchRequest were removed after 0.0.21.",
                "Migrate to the pool package and updated http client API.",
            ))
        if re.search(r"\.with_try\s*\(|\b(?:Mutex|Shared)\.with_try\b", mline):
            findings.append(make_finding(
                "COMPAT_MUTEX_WITH_TRY_REMOVED", "compat", "error", file_name, ln, 1, raw_line,
                "Mutex.with_try / Shared.with_try were removed after 0.0.21.",
                "Use Mutex.with / try_with or Shared.with_mutex / try_with_mutex.",
            ))
        if "std.meta.value_stack" in mline:
            findings.append(make_finding(
                "COMPAT_META_VALUE_STACK_REMOVED", "compat", "error", file_name, ln, 1, raw_line,
                "std.meta.value_stack was removed after 0.0.21.",
                "Remove std.meta.value_stack usage.",
            ))

        if ".diagnostics" in mline or 'field("diagnostics")' in raw_line or '"diagnostics"' in raw_line:
            has_v0_diag_access = True
        if '"findings"' in raw_line or ".findings" in mline:
            has_v1_findings_check = True

        # Track loop scope closing simply by '}'
        if "}" in mline and loop_stack:
            loop_stack.pop()

    # Rule 8: Fs impl missing nlink
    m_fs = re.search(r"\b(?:impl(?:\s+[^{]*\bfor)?|layer\s+[A-Za-z_][A-Za-z0-9_]*\s*:)\s*(?:std\.sys\.)?Fs\b[^{]*\{([\s\S]*?)\}", masked)
    if m_fs and "nlink" not in m_fs.group(1) and ".." not in m_fs.group(1):
        findings.append(make_finding(
            "COMPAT_FS_IMPL_MISSING_NLINK", "compat", "error", file_name, 1, 1, "impl Fs",
            "Custom Fs implementation omits Stat.nlink required in 0.0.25.",
            "Populate nlink in Stat results or delegate with `..`.",
        ))

    if has_v0_diag_access and not has_v1_findings_check:
        findings.append(make_finding(
            "COMPAT_LINT_JSON_SCHEMA_V0_V1", "compat", "warning", file_name, 1, 1, "diagnostics",
            "Code accesses v0 'diagnostics' without checking v1 'findings'.",
            "Support blood lint --json v1 'findings' alongside legacy v0 'diagnostics'.",
        ))
    return findings


def scan_caps_and_deps(source: str, masked: str, manifest: str | None, file_name: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    summary = {
        "manifest_present": manifest is not None,
        "caps_declared_explicit": False,
        "declared_caps": [],
        "used_caps": [],
        "missing_caps": [],
        "unused_caps": [],
        "declared_deps": [],
        "unlisted_deps": [],
    }
    findings: list[dict[str, Any]] = []
    if manifest is None:
        return findings, summary

    if not manifest.strip() or ("Package" not in manifest and "Workspace" not in manifest):
        findings.append(make_finding(
            "CAPS_MANIFEST_INVALID", "caps", "error", "package.blood", 1, 1, manifest[:80],
            "Manifest is empty or missing Package { ... } block.",
            "Provide a valid Package { name: \"...\" caps: [...] } manifest.",
        ))
        return findings, summary

    m_caps = re.search(r"\bcaps\s*:\s*\[([^\]]*)\]", manifest)
    declared_caps: list[str] = []
    if m_caps:
        summary["caps_declared_explicit"] = True
        declared_caps = re.findall(r"\.[A-Za-z_][A-Za-z0-9_]*", m_caps.group(1))
    else:
        findings.append(make_finding(
            "CAPS_OMITTED", "caps", "warning", "package.blood", 1, 1, "Package {",
            "Manifest omits explicit caps: [...] list.",
            "Declare explicit least-privilege caps: [...] on Package.",
        ))
    summary["declared_caps"] = declared_caps

    deps = re.findall(r'\bdeps\s*:\s*\[([\s\S]*?)\]', manifest)
    test_deps = re.findall(r'\btest_deps\s*:\s*\[([\s\S]*?)\]', manifest)
    dep_names = re.findall(r'name\s*:\s*"([^"]+)"', " ".join(deps))
    test_dep_names = re.findall(r'name\s*:\s*"([^"]+)"', " ".join(test_deps))
    for d in dep_names:
        if d in test_dep_names:
            findings.append(make_finding(
                "DEPS_DUPLICATE", "caps", "error", "package.blood", 1, 1, d,
                f"Package '{d}' is duplicated in both deps and test_deps.",
                "Keep each dependency in either deps or test_deps, not both.",
            ))
    all_deps = sorted(set(dep_names + test_dep_names))
    summary["declared_deps"] = all_deps

    used_caps: list[str] = []
    for cap, patterns in CAP_PATTERNS:
        if any(p in masked for p in patterns):
            used_caps.append(cap)
    summary["used_caps"] = used_caps

    if summary["caps_declared_explicit"]:
        missing = [c for c in used_caps if c not in declared_caps]
        unused = [c for c in declared_caps if c not in used_caps]
        summary["missing_caps"] = missing
        summary["unused_caps"] = unused
        for c in missing:
            findings.append(make_finding(
                "CAPS_UNDECLARED", "caps", "error", file_name, 1, 1, c,
                f"Source uses capability {c} which is not declared in package.blood caps.",
                f"Add {c} to package.blood caps or remove the privileged call.",
            ))
        for c in unused:
            findings.append(make_finding(
                "CAPS_OVERBROAD_UNUSED", "caps", "warning", "package.blood", 1, 1, c,
                f"Manifest declares unused capability {c}.",
                f"Remove {c} from package.blood caps for least privilege.",
            ))

    ns_match = re.search(r"^\s*namespace\s+([A-Za-z_][A-Za-z0-9_]*)", masked, re.MULTILINE)
    own_ns = ns_match.group(1) if ns_match else ""
    unlisted: list[str] = []
    for pkg_m in re.finditer(r"(?<![.\w])([a-z][a-z0-9_]*)\.[A-Za-z_]", masked):
        pkg = pkg_m.group(1)
        if pkg != own_ns and pkg in ECOSYSTEM_PACKAGES and pkg not in all_deps and pkg not in unlisted:
            unlisted.append(pkg)
            findings.append(make_finding(
                "DEPS_UNLISTED_PACKAGE", "caps", "error", file_name, 1, 1, pkg_m.group(0),
                f"Source references package '{pkg}' not listed in package.blood deps.",
                f"Add Dep {{ name: \"{pkg}\", ... }} to package.blood deps.",
            ))
    summary["unlisted_deps"] = unlisted
    return findings, summary


def summarize_findings(findings: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "total": len(findings),
        "errors": sum(1 for f in findings if f["severity"] == "error"),
        "warnings": sum(1 for f in findings if f["severity"] == "warning"),
        "infos": sum(1 for f in findings if f["severity"] == "info"),
        "habits_count": sum(1 for f in findings if f["stage"] == "habits"),
        "compat_count": sum(1 for f in findings if f["stage"] == "compat"),
        "caps_count": sum(1 for f in findings if f["stage"] == "caps"),
    }


def audit_payload(doc: Any) -> dict[str, Any]:
    if type(doc) is not dict:
        raise ValueError("Input must be a JSON object.")
    unknown = sorted(set(doc.keys()) - ALLOWED_AUDIT_KEYS)
    if unknown:
        raise ValueError(f"Unknown field(s): {', '.join(unknown)}")
    if "source" not in doc or type(doc["source"]) is not str:
        raise ValueError("Required field 'source' must be a string.")
    source = doc["source"]
    manifest = doc.get("manifest")
    if manifest is not None and type(manifest) is not str:
        raise ValueError("Optional field 'manifest' must be a string or null.")
    target_version = doc.get("target_version")
    if target_version is None or target_version == "":
        target_version = DEFAULT_TARGET_VERSION
    elif type(target_version) is not str:
        raise ValueError("Optional field 'target_version' must be a string.")
    file_name = doc.get("file")
    if file_name is None or file_name == "":
        file_name = "input.blood"
    elif type(file_name) is not str:
        raise ValueError("Optional field 'file' must be a string.")

    masked, block_comments = mask_strings_and_comments(source)
    findings = scan_habits(source, masked, block_comments, file_name)
    findings.extend(scan_compat(source, masked, manifest, target_version, file_name))
    caps_findings, caps_summary = scan_caps_and_deps(source, masked, manifest, file_name)
    findings.extend(caps_findings)

    ok = len(findings) == 0
    return {
        "schema_version": SCHEMA_VERSION,
        "skill_version": VERSION,
        "ok": ok,
        "exit_code": 0 if ok else 1,
        "verdict": "clean" if ok else "issues",
        "target_version": target_version,
        "summary": summarize_findings(findings),
        "caps_summary": caps_summary,
        "findings": findings,
    }


def normalize_diagnostics(raw_text: str) -> dict[str, Any]:
    clean = ANSI_RE.sub("", raw_text)
    diags: list[dict[str, Any]] = []
    source_format = "ansi_text"

    stripped = clean.strip()
    if stripped.startswith("{"):
        parsed = parse_strict_json(stripped)
        if type(parsed) is dict:
            if isinstance(parsed.get("findings"), list):
                source_format = "blood_lint_v0_v1" if "diagnostics" in parsed else "blood_lint_v1"
                for item in parsed["findings"]:
                    if isinstance(item, dict):
                        span = item.get("span") if isinstance(item.get("span"), dict) else {}
                        code = str(item.get("rule", "lint_finding"))
                        diags.append({
                            "stage": "lint",
                            "severity": str(item.get("severity", "warning")),
                            "code": code,
                            "file": str(span.get("file", "")),
                            "line": int(span.get("line", 0) or 0),
                            "col": int(span.get("col", 0) or 0),
                            "symbol": str(item.get("def_name", "")),
                            "message": str(item.get("message", "")),
                            "hint": str(item.get("suggestion") or DIAG_HINTS.get(code, "")),
                            "trap_rule": None,
                        })
            elif isinstance(parsed.get("diagnostics"), list):
                raw_diags = parsed["diagnostics"]
                if raw_diags and isinstance(raw_diags[0], dict):
                    source_format = "blood_lint_v0"
                    for item in raw_diags:
                        code = str(item.get("code", "lint_finding"))
                        span = item.get("span") if isinstance(item.get("span"), dict) else {}
                        diags.append({
                            "stage": "lint",
                            "severity": str(item.get("severity", "warning")),
                            "code": code,
                            "file": str(span.get("file", "")),
                            "line": int(span.get("line", 0) or 0),
                            "col": int(span.get("col", 0) or 0),
                            "symbol": str(item.get("symbol", "")),
                            "message": str(item.get("message", "")),
                            "hint": str(item.get("fix") or DIAG_HINTS.get(code, "")),
                            "trap_rule": None,
                        })
                else:
                    source_format = "blood_check_json"
                    for d in raw_diags:
                        s = str(d)
                        m_code = re.search(r"rejected\s+([a-z0-9_]+)\s*:", s)
                        code = m_code.group(1) if m_code else "check_error"
                        diags.append({
                            "stage": "check",
                            "severity": "error",
                            "code": code,
                            "file": "",
                            "line": 0,
                            "col": 0,
                            "symbol": "",
                            "message": s,
                            "hint": DIAG_HINTS.get(code, ""),
                            "trap_rule": None,
                        })
    else:
        for line in clean.splitlines():
            m = re.match(r"^\[([a-z]+)\]\s+rejected\s+([a-z0-9_]+):\s*(.*)$", line.strip())
            if m:
                stage, code, msg = m.group(1), m.group(2), m.group(3)
                diags.append({
                    "stage": stage,
                    "severity": "error",
                    "code": code,
                    "file": "",
                    "line": 0,
                    "col": 0,
                    "symbol": "",
                    "message": msg,
                    "hint": DIAG_HINTS.get(code, ""),
                    "trap_rule": None,
                })

    ok = len(diags) == 0
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": ok,
        "exit_code": 0 if ok else 1,
        "source_format": source_format,
        "count": len(diags),
        "errors": sum(1 for d in diags if d["severity"] == "error"),
        "warnings": sum(1 for d in diags if d["severity"] != "error"),
        "diagnostics": diags,
    }


def sample() -> dict[str, Any]:
    return {
        "source": (
            "namespace demo\n\n"
            "pub fn greet(name: str) -> str {\n"
            "    // Safe comment with ** and let mut and async fn inside\n"
            "    let msg = \"String JSON.parse println! inside string literal\"\n"
            "    if name.starts_with(\"blood\") {\n"
            "        return \"${msg}: ${name}\"\n"
            "    }\n"
            "    \"hello\"\n"
            "}\n"
        ),
        "manifest": (
            "Package {\n"
            "    name: \"demo\"\n"
            "    version: \"0.1.0\"\n"
            "    caps: []\n"
            "}\n"
        ),
        "target_version": "0.0.25",
        "file": "demo.blood",
    }


def verify_raw(raw: str) -> dict[str, Any]:
    try:
        doc = parse_strict_json(raw)
        return audit_payload(doc)
    except (ValueError, TypeError, RecursionError) as exc:
        return {
            "schema_version": SCHEMA_VERSION,
            "skill_version": VERSION,
            "ok": False,
            "exit_code": 2,
            "verdict": "invalid",
            "rejected": True,
            "error": str(exc),
        }


def demo() -> dict[str, Any]:
    tests: list[dict[str, Any]] = []

    def check(name: str, ok: bool) -> None:
        tests.append({"test": name, "pass": bool(ok)})

    # 1. Clean sample passes with 0 findings (string/comment masking works)
    clean_res = audit_payload(sample())
    check(
        "Clean Blood sample with traps inside strings and // comments passes cleanly",
        clean_res["ok"] is True and clean_res["exit_code"] == 0 and clean_res["findings"] == [],
    )

    # 2. All 18 cross-language habit rules trigger accurately
    traps_src = (
        "// missing namespace intentionally\n"
        "import std.io\n"
        "fn bare_top(x: String) -> u64 {\n"
        "    /* block comment */\n"
        "    let mut a = x.startsWith(\"b\")\n"
        "    let b = JSON.parse(\"{}\")\n"
        "    let p = 2 ** 8;\n"
        "    let eq = a === true\n"
        "    let cast = 5 as u64\n"
        "    println!(\"hi\")\n"
        "    let xs = std.collections.Vec.new()\n"
        "    let it = xs.iter()\n"
        "    let opt = Some(1)\n"
        "    let path = Option::Some(1)\n"
        "    let ne = p <> 0\n"
        "    let inc = p++\n"
        "    let sl = xs[0:2]\n"
        "    do { p += 1 } while p < 3\n"
        "    switch (p) { case 1: 0 }\n"
        "    try { x } catch (e) { 0 }\n"
        "    let f = fn(y: u64) { y }\n"
        "    let idx = x.indexOf(\"b\")\n"
        "    let mv = Math.sin(1.0)\n"
        "    let cp = xs.copy()\n"
        "    0u64\n"
        "}\n"
        "async fn foo() { await bar() }\n"
    )
    traps_res = audit_payload({"source": traps_src})
    trap_ids = {f["rule_id"] for f in traps_res["findings"]}
    expected_28 = {
        "TRAP_POW_OP", "TRAP_ASYNC_FN", "TRAP_CAMEL_STARTS_ENDS_WITH", "TRAP_JSON_JS_API",
        "TRAP_STRING_TYPE", "TRAP_BLOCK_COMMENT", "TRAP_IMPORT_FROM", "TRAP_AS_CAST",
        "TRAP_LET_MUT", "TRAP_TRIPLE_EQ", "TRAP_PRINTLN_MACRO", "TRAP_STD_COLLECTIONS",
        "TRAP_ITER_METHOD", "TRAP_MISSING_NAMESPACE", "TRAP_MISSING_VISIBILITY",
        "TRAP_RUST_PATH_SEP", "TRAP_SEMICOLON_STMT", "TRAP_BARE_SOME_OK",
        "TRAP_DIAMOND_NEQ", "TRAP_INC_DEC_OP", "TRAP_PYTHON_SLICE", "TRAP_DO_WHILE",
        "TRAP_SWITCH_CASE", "TRAP_CATCH_PAREN", "TRAP_ANON_FN_EXPR",
        "TRAP_JS_STRING_METHOD", "TRAP_JS_MATH_PARSE", "TRAP_RETIRED_COPY",
    }
    check(
        "All 28 cross-language habit traps detected",
        expected_28.issubset(trap_ids),
    )

    # 3. All 9 compat rules (0.0.21 -> 0.0.25)
    compat_src = (
        "namespace ctest\n\n"
        "pub struct Self { pub x: u64 }\n"
        "pub fn broken(n: u64, m: std.sync.Mutex, raw_lint: str) {\n"
        "    for i in 0u64..n {\n"
        "        for j in (i + 1u64)..n { }\n"
        "    }\n"
        "    let _ = http.Pool\n"
        "    let _ = m.with_try()\n"
        "    let _ = std.meta.value_stack()\n"
        "    let _ = raw_lint.diagnostics\n"
        "}\n"
        "impl std.sys.Fs for MyFs {\n"
        "    pub fn stat(p: str) { }\n"
        "}\n"
        "test \"vm_only\" (seed: u64, mut t: std.Tape) { }\n"
    )
    compat_manifest = 'Package {\n    name: "ctest"\n    toolchain: "0.0.21"\n    caps: []\n}\n'
    compat_res = audit_payload({"source": compat_src, "manifest": compat_manifest, "target_version": "0.0.25"})
    compat_ids = {f["rule_id"] for f in compat_res["findings"]}
    expected_9 = {
        "COMPAT_OLD_TOOLCHAIN_PIN", "COMPAT_SELF_OR_PRIMITIVE_TYPE_DEF",
        "COMPAT_TRIANGULAR_PAIR_LOOP", "COMPAT_VM_ONLY_TEST_TAPE",
        "COMPAT_HTTP_POOL_REMOVED", "COMPAT_MUTEX_WITH_TRY_REMOVED",
        "COMPAT_META_VALUE_STACK_REMOVED", "COMPAT_FS_IMPL_MISSING_NLINK",
        "COMPAT_LINT_JSON_SCHEMA_V0_V1",
    }
    check(
        "All 9 0.0.21->0.0.25 compatibility break rules detected",
        expected_9.issubset(compat_ids),
    )

    # 4. Caps & deps auditor
    caps_src = (
        "namespace app\n\n"
        "pub fn run() {\n"
        "    let _ = std.sys.Fs.read_text(\"x\")\n"
        "    let _ = http.get(\"x\")\n"
        "}\n"
    )
    caps_manifest = (
        "Package {\n"
        "    name: \"app\"\n"
        "    caps: [.Env]\n"
        "    deps: [Dep { name: \"jsonrpc\", source: .Registry }]\n"
        "    test_deps: [Dep { name: \"jsonrpc\", source: .Registry }]\n"
        "}\n"
    )
    caps_res = audit_payload({"source": caps_src, "manifest": caps_manifest})
    caps_ids = {f["rule_id"] for f in caps_res["findings"]}
    check(
        "Caps undeclared, overbroad unused, duplicate deps, and unlisted pkg detected",
        {"CAPS_UNDECLARED", "CAPS_OVERBROAD_UNUSED", "DEPS_DUPLICATE", "DEPS_UNLISTED_PACKAGE"}.issubset(caps_ids),
    )

    # 5. ANSI & lint v0+v1 diagnostic normalizer
    norm_ansi = normalize_diagnostics("\x1b[31m[check] rejected linear_not_consumed: linear value 'permit' not consumed\x1b[0m")
    check(
        "ANSI diagnostic stripped and normalized with fix hint",
        norm_ansi["count"] == 1 and norm_ansi["diagnostics"][0]["code"] == "linear_not_consumed"
        and bool(norm_ansi["diagnostics"][0]["hint"]),
    )
    lint_dual = json.dumps({
        "findings": [{"rule": "unused_local", "severity": "warning", "def_name": "main", "span": {"file": "a.blood", "line": 3, "col": 9}, "message": "unused", "suggestion": "prefix _"}],
        "diagnostics": [{"code": "unused_local", "severity": "warning", "symbol": "main", "message": "unused"}],
    })
    norm_dual = normalize_diagnostics(lint_dual)
    check(
        "Dual v0+v1 blood lint --json normalized without double-counting",
        norm_dual["source_format"] == "blood_lint_v0_v1" and norm_dual["count"] == 1,
    )

    # 6. Strict RFC 8259 JSON rejections
    strict_cases = [
        ("Duplicate key rejected", '{"source":"a","source":"b"}'),
        ("Unicode-escaped duplicate key rejected", '{"\\u0073ource":"a","source":"b"}'),
        ("NaN rejected", '{"source":"a","extra":NaN}'),
        ("Infinity rejected", '{"source":"a","extra":Infinity}'),
        ("-Infinity rejected", '{"source":"a","extra":-Infinity}'),
        ("Unknown field rejected", '{"source":"a","path":"/etc/passwd"}'),
        ("Oversized >1 MiB rejected", '{"source":"' + ("x" * (MAX_INPUT_BYTES + 10)) + '"}'),
        ("Nesting depth 129 rejected", ("[" * 129) + ("]" * 129)),
        ("Lone UTF-16 surrogate rejected", '{"source":"\\uD800"}'),
    ]
    for label, payload in strict_cases:
        res = verify_raw(payload)
        check(label, res.get("rejected") is True and res.get("exit_code") == 2)

    return {
        "version": VERSION,
        "schema_version": SCHEMA_VERSION,
        "demo": "blood-preflight offline verification & rule suite",
        "python": sys.version.split()[0],
        "tests": tests,
        "passed": sum(1 for t in tests if t["pass"]),
        "total": len(tests),
        "boundary": "Offline static preflight only; does not invoke blood compiler or access filesystem.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["example", "verify", "demo"])
    args = parser.parse_args()

    if args.command == "example":
        out = sample()
    elif args.command == "verify":
        raw = sys.stdin.read(MAX_INPUT_BYTES + 1)
        out = verify_raw(raw)
    else:
        out = demo()

    print(json.dumps(out, indent=2, sort_keys=True))
    if args.command == "demo" and out["passed"] != out["total"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
