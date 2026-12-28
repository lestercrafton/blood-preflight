#!/usr/bin/env python3
"""Python 3 stdlib baseline implementing blood-preflight rules and JSON schema."""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from typing import Any

SCHEMA_VERSION = "blood-preflight/v1"
DEFAULT_TARGET_VERSION = "0.0.25"
MAX_INPUT_BYTES = 1048576
MAX_SESSION_LINE_BYTES = 4194304
MAX_SNIPPET_BYTES = 120

RESERVED_TYPE_NAMES = frozenset({
    "Self", "u8", "u16", "u32", "u64", "u128",
    "i8", "i16", "i32", "i64", "i128",
    "f32", "f64", "bool", "str", "usize", "isize",
})

SIMULATED_TEST_VARIANTS = frozenset({
    "MemFs", "Capture", "CaptureControl", "Null", "Test", "TestControl",
    "Fixed", "FixedControl", "Empty", "Mock", "MockControl", "Mem",
    "InMemory", "Fake", "Stub", "Recording", "Replay",
})

ECOSYSTEM_PACKAGES = frozenset({
    "arrow", "cbor", "config", "csv", "gguf", "md", "mermaid", "msgpack",
    "parquet", "pdf", "proto", "semver", "toml", "xml", "yaml",
    "brotli", "lz4", "snappy", "tar", "xz", "zip",
    "bsqlite", "kv", "pg", "redis", "sql",
    "grpc", "http", "jsonrpc", "jwt", "quic", "tls",
    "ansi", "diff", "fuzzy", "grammar", "regex", "syntax", "tree_sitter",
    "bitmap", "blas", "cache", "decimal", "graph", "kmeans", "math", "pool",
    "ratelimit", "rational", "schedule", "sketch", "trie", "uint",
    "bls", "kzg", "merkle", "secp256k1",
    "ui", "tui", "terminal", "vt", "pty",
    "audio", "color", "ffv1", "flac", "gpu", "image", "materials", "motion",
    "noise", "shader", "svg", "time", "timeline",
    "abi", "binfmt", "blood_core", "git", "jni", "log", "metrics", "objc",
    "otel", "verify", "walk", "watch", "core",
})

CAP_NAMES = {
    "Fs": ".Fs", "Net": ".Net", "Process": ".Process", "Env": ".Env",
    "Stdio": ".Stdio", "Tty": ".Tty", "Clock": ".Clock", "Random": ".Random",
    "Db": ".Db", "Scheduler": ".Scheduler", "Ffi": ".Ffi",
}

NON_CAST_PREV_KWS = frozenset({
    "let", "fn", "struct", "enum", "trait", "type", "const", "for", "in",
    "pub", "priv", "import", "from", "use", "mut", "move", "return", "if",
    "else", "while", "match", "loop", "test", "service", "layer", "bundle",
    "extern", "is",
})

FIX_HINTS = {
    "syntax_error": "Check Blood syntax: use // comments (not /* */), omit trailing ';', use dot paths (not '::'), and parenthesize closures in control-flow headers.",
    "untyped_literal": "Annotate or suffix ambiguous literals once (e.g., 0u64, 5i64, or let x: u64 = 5).",
    "linear_not_consumed": "Consume every linear value along all control-flow paths before scope exit or '?' propagation.",
    "use_after_move": "Value was already moved; call .clone() before moving, pass by read borrow, or reorder uses.",
    "service_wiring": "Declare needed host services in 'fn ... needs { ... }' or provide layers at a root ('main' or 'test') via 'provide { ... } { ... }'.",
    "cannot_mutate_immutable_borrow": "Mark the parameter 'mut' at both declaration and call site (e.g., fn f(mut x: T) and f(mut x)).",
    "unhandled_failure": "Propagate with '?' and add the error type to 'fails { ... }', or handle it locally with 'try { ... } catch { ... }'.",
    "unbound_name": "Check spelling and full dot path; enum variants require a leading dot (.Some(x), .None) and Blood has no 'import' statements.",
    "dot_call": "Check receiver type and method name; Blood uses .len(), .push(), .starts_with(), and 'for x in xs' (no .iter()).",
    "moved_read_param": "Read-borrowed parameters cannot be moved; change parameter to 'move x: T' or call x.clone().",
    "region_escape_return": "Views or arena slices cannot escape their 'provide { std.mem.Arena }' block; copy into an owned value (.to_owned() or .clone()).",
    "loop_arity_mismatch": "Pass every stateful 'loop (...)' binding to 'continue(...)' in exact declaration order.",
    "infinite_loop_without_type": "Add a reachable 'break' or 'return' inside 'loop { ... }' (or provide an explicit diverging return type).",
    "totality_violation": "Ensure trait/contract helper methods terminate without disallowed side effects.",
    "missing_provider": "Add the missing service layer to 'provide { ... }' or declare it in 'needs { ... }' one level up.",
    "ambiguous_provider": "Remove duplicate providers for the same service in the 'provide { ... }' block.",
    "provider_cycle": "Break the circular dependency between service layer 'needs { ... }' clauses.",
    "unused_local": "Remove the unused local variable or prefix its name with '_'.",
    "workspace_refused": "Verify workspace.blood members/grants and package.blood manifests in the workspace root.",
    "no_project": "Run inside a directory containing package.blood or workspace.blood.",
    "SilentCatch": "Handle the error explicitly or return a typed fallback instead of silently swallowing it.",
    "EmptyCatchSwallow": "Handle the error explicitly or return a typed fallback instead of silently swallowing it.",
    "toolchain_pin": "Update 'toolchain' pin in package.blood/workspace.blood to >= 0.0.23 or run with the pinned Blood toolchain.",
    "OLDEST_CHECKOUT_PIN": "Update 'toolchain' pin in package.blood/workspace.blood to >= 0.0.23 or run with the pinned Blood toolchain.",
    "integer_overflow": "Use checked_add/checked_mul or saturating_add/saturating_sub, or annotate '@overflow(wrap)' if wrapping is intended.",
    "bounds_check": "Check index < len before indexing, or use .get(i)? / .get_view(i).",
    "assertion_failed": "Inspect the failing assertion or contract condition values.",
    "test_failed": "Inspect the failing test detail or trap code and verify 'provide { ... }' simulated test layers.",
    "test_trapped": "Inspect the failing test detail or trap code and verify 'provide { ... }' simulated test layers.",
    "test_refusal": "Inspect the failing test detail or trap code and verify 'provide { ... }' simulated test layers.",
}

ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")


class PreflightError(Exception):
    def __init__(self, msg: str) -> None:
        super().__init__(msg)
        self.msg = msg


def _reject_constant(val: str) -> Any:
    raise PreflightError(f"invalid JSON constant: {val}")


def _unique_object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise PreflightError(f"duplicate JSON key: {k}")
        out[k] = v
    return out


def parse_strict_json(raw: str, max_bytes: int = MAX_INPUT_BYTES) -> Any:
    raw_bytes = raw.encode("utf-8")
    if len(raw_bytes) > max_bytes:
        raise PreflightError(f"payload size {len(raw_bytes)} bytes exceeds limit {max_bytes} bytes")
    if not raw.strip():
        raise PreflightError("empty JSON input")
    try:
        return json.loads(
            raw,
            object_pairs_hook=_unique_object_pairs,
            parse_constant=_reject_constant,
        )
    except PreflightError:
        raise
    except Exception as exc:
        raise PreflightError(f"invalid JSON: {exc}") from exc


def truncate_snippet(s: str) -> str:
    t = s.strip()
    b = t.encode("utf-8")
    if len(b) <= MAX_SNIPPET_BYTES:
        return t
    return b[:MAX_SNIPPET_BYTES].decode("utf-8", errors="ignore")


def strip_ansi(s: str) -> str:
    if "\x1b" not in s:
        return s
    return ANSI_RE.sub("", s)


@dataclass(slots=True)
class Token:
    kind: str
    text: str
    line: int
    col: int
    line_idx: int
    bd: int
    pd: int
    kd: int


@dataclass(slots=True)
class BlockComment:
    line: int
    col: int
    line_idx: int


def lex_source(src: str) -> tuple[list[Token], list[str], list[BlockComment]]:
    n = len(src)
    tokens: list[Token] = []
    lines = src.splitlines()
    if not lines and src == "":
        lines = []
    block_comments: list[BlockComment] = []

    i = 0
    line = 1
    col = 1
    line_idx = 0
    bd = 0
    pd = 0
    kd = 0

    while i < n:
        ch = src[i]
        if ch == "\n":
            i += 1
            line += 1
            col = 1
            line_idx += 1
            continue
        if ch == "\r":
            i += 1
            continue
        if ch == " " or ch == "\t":
            i += 1
            col += 1
            continue
        # Line comment //
        if ch == "/" and i + 1 < n and src[i + 1] == "/":
            nl = src.find("\n", i + 2)
            if nl == -1:
                break
            i = nl
            continue
        # Block comment /* ... */
        if ch == "/" and i + 1 < n and src[i + 1] == "*":
            bc_line, bc_col, bc_lidx = line, col, line_idx
            i += 2
            col += 2
            while i < n:
                c = src[i]
                if c == "*" and i + 1 < n and src[i + 1] == "/":
                    i += 2
                    col += 2
                    break
                if c == "\n":
                    i += 1
                    line += 1
                    col = 1
                    line_idx += 1
                elif c == "\r":
                    i += 1
                else:
                    i += 1
                    col += 1
            block_comments.append(BlockComment(bc_line, bc_col, bc_lidx))
            continue
        # Multiline string """..."""
        if src.startswith('"""', i):
            tok_line, tok_col, tok_lidx = line, col, line_idx
            start = i
            i += 3
            col += 3
            while i < n:
                c = src[i]
                if c == "\\" and i + 1 < n:
                    if src[i + 1] == "\n":
                        i += 2
                        line += 1
                        col = 1
                        line_idx += 1
                    else:
                        i += 2
                        col += 2
                elif src.startswith('"""', i):
                    i += 3
                    col += 3
                    break
                elif c == "\n":
                    i += 1
                    line += 1
                    col = 1
                    line_idx += 1
                elif c == "\r":
                    i += 1
                else:
                    i += 1
                    col += 1
            tokens.append(Token("StrLit", src[start:i], tok_line, tok_col, tok_lidx, bd, pd, kd))
            continue
        # Raw string r"..." / r#"..."# / br"..." / br#"..."#
        raw_pref = 0
        if ch == "r":
            raw_pref = 1
        elif ch == "b" and i + 1 < n and src[i + 1] == "r":
            raw_pref = 2
        if raw_pref:
            p = i + raw_pref
            hashes = 0
            while p < n and src[p] == "#":
                hashes += 1
                p += 1
            if p < n and src[p] == '"':
                tok_line, tok_col, tok_lidx = line, col, line_idx
                start = i
                i = p + 1
                col += raw_pref + hashes + 1
                close_seq = '"' + ("#" * hashes)
                while i < n:
                    if src.startswith(close_seq, i):
                        i += len(close_seq)
                        col += len(close_seq)
                        break
                    c = src[i]
                    if c == "\n":
                        i += 1
                        line += 1
                        col = 1
                        line_idx += 1
                    elif c == "\r":
                        i += 1
                    else:
                        i += 1
                        col += 1
                tokens.append(Token("StrLit", src[start:i], tok_line, tok_col, tok_lidx, bd, pd, kd))
                continue
        # Normal string "..." or b"..."
        if ch == '"' or (ch == "b" and i + 1 < n and src[i + 1] == '"'):
            tok_line, tok_col, tok_lidx = line, col, line_idx
            start = i
            adv = 2 if ch == "b" else 1
            i += adv
            col += adv
            while i < n:
                c = src[i]
                if c == "\\" and i + 1 < n:
                    if src[i + 1] == "\n":
                        i += 2
                        line += 1
                        col = 1
                        line_idx += 1
                    else:
                        i += 2
                        col += 2
                elif c == '"':
                    i += 1
                    col += 1
                    break
                elif c == "\n":
                    i += 1
                    line += 1
                    col = 1
                    line_idx += 1
                elif c == "\r":
                    i += 1
                else:
                    i += 1
                    col += 1
            tokens.append(Token("StrLit", src[start:i], tok_line, tok_col, tok_lidx, bd, pd, kd))
            continue
        # Char literal '...' or b'...'
        if ch == "'" or (ch == "b" and i + 1 < n and src[i + 1] == "'"):
            qp = i + 1 if ch == "b" else i
            if qp + 1 < n and src[qp + 1] not in ("'", "\n", "\r"):
                if src[qp + 1] == "\\":
                    end_q = src.find("'", qp + 2, min(n, qp + 15))
                    if end_q != -1 and "\n" not in src[qp:end_q]:
                        end_pos = end_q + 1
                        tokens.append(Token("CharLit", src[i:end_pos], line, col, line_idx, bd, pd, kd))
                        col += end_pos - i
                        i = end_pos
                        continue
                elif qp + 2 < n and src[qp + 2] == "'":
                    end_pos = qp + 3
                    tokens.append(Token("CharLit", src[i:end_pos], line, col, line_idx, bd, pd, kd))
                    col += end_pos - i
                    i = end_pos
                    continue
        # Raw ident r#foo
        if ch == "r" and i + 2 < n and src[i + 1] == "#" and (src[i + 2].isalpha() or src[i + 2] == "_"):
            start = i
            j = i + 3
            while j < n and (src[j].isalnum() or src[j] == "_"):
                j += 1
            tokens.append(Token("Ident", src[start:j], line, col, line_idx, bd, pd, kd))
            col += j - i
            i = j
            continue
        # Ident
        if ch.isalpha() or ch == "_":
            start = i
            j = i + 1
            while j < n and (src[j].isalnum() or src[j] == "_"):
                j += 1
            tokens.append(Token("Ident", src[start:j], line, col, line_idx, bd, pd, kd))
            col += j - i
            i = j
            continue
        # Number
        if ch.isdigit():
            start = i
            j = i + 1
            while j < n:
                c = src[j]
                if c.isalnum() or c == "_":
                    j += 1
                elif c == "." and j + 1 < n and src[j + 1].isdigit():
                    j += 1
                elif c in "+-" and src[j - 1] in "eE":
                    j += 1
                else:
                    break
            tokens.append(Token("Number", src[start:j], line, col, line_idx, bd, pd, kd))
            col += j - i
            i = j
            continue

        # Punctuation
        tok_line, tok_col, tok_lidx = line, col, line_idx
        t_bd, t_pd, t_kd = bd, pd, kd
        w = 1
        kind = "Other"
        if ch == "(":
            kind = "LParen"
            pd += 1
        elif ch == ")":
            pd = max(0, pd - 1)
            t_pd = pd
            kind = "RParen"
        elif ch == "{":
            kind = "LBrace"
            bd += 1
        elif ch == "}":
            bd = max(0, bd - 1)
            t_bd = bd
            kind = "RBrace"
        elif ch == "[":
            kind = "LBracket"
            kd += 1
        elif ch == "]":
            kd = max(0, kd - 1)
            t_kd = kd
            kind = "RBracket"
        elif ch == ".":
            if src.startswith("..=", i):
                kind, w = "DotDotEq", 3
            elif src.startswith("..", i):
                kind, w = "DotDot", 2
            else:
                kind = "Dot"
        elif ch == ",":
            kind = "Comma"
        elif ch == ":":
            if src.startswith("::", i):
                kind, w = "ColonColon", 2
            else:
                kind = "Colon"
        elif ch == ";":
            kind = "Semi"
        elif ch == "@":
            kind = "At"
        elif ch == "!":
            if src.startswith("!==", i):
                kind, w = "BangEqEq", 3
            elif src.startswith("!=", i):
                kind, w = "BangEq", 2
            else:
                kind = "Bang"
        elif ch == "*":
            if src.startswith("**", i):
                kind, w = "StarStar", 2
            else:
                kind = "Star"
        elif ch == "=":
            if src.startswith("===", i):
                kind, w = "EqEqEq", 3
            elif src.startswith("==", i):
                kind, w = "EqEq", 2
            elif src.startswith("=>", i):
                kind, w = "FatArrow", 2
            else:
                kind = "Eq"
        elif ch == "+":
            kind = "Plus"
        elif ch == "-":
            if src.startswith("->", i):
                kind, w = "Arrow", 2
            else:
                kind = "Minus"
        elif ch == "<":
            if src.startswith("<=", i):
                kind, w = "Le", 2
            elif src.startswith("<<", i):
                kind, w = "Shl", 2
            else:
                kind = "Lt"
        elif ch == ">":
            if src.startswith(">=", i):
                kind, w = "Ge", 2
            elif src.startswith(">>", i):
                kind, w = "Shr", 2
            else:
                kind = "Gt"
        elif ch == "|":
            if src.startswith("||", i):
                kind, w = "PipePipe", 2
            else:
                kind = "Pipe"
        elif ch == "&":
            if src.startswith("&&", i):
                kind, w = "AmpAmp", 2
            else:
                kind = "Amp"

        tokens.append(Token(kind, src[i:i + w], tok_line, tok_col, tok_lidx, t_bd, t_pd, t_kd))
        i += w
        col += w

    return tokens, lines, block_comments


def line_snip(lines: list[str], lidx: int, fallback: str = "") -> str:
    if 0 <= lidx < len(lines):
        return truncate_snippet(lines[lidx])
    return truncate_snippet(fallback)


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
        "snippet": truncate_snippet(snippet),
        "message": message,
        "hint": hint,
    }


def is_manifest_source(tokens: list[Token], file_name: str) -> bool:
    if file_name.endswith("package.blood") or file_name.endswith("workspace.blood"):
        return True
    return len(tokens) >= 2 and tokens[0].kind == "Ident" and tokens[0].text in ("Package", "Workspace") and tokens[1].kind == "LBrace"


def is_string_type_trigger(tokens: list[Token], i: int) -> bool:
    n = len(tokens)
    if i > 0:
        prev = tokens[i - 1]
        if prev.kind in ("Colon", "Arrow", "Lt", "Comma", "LBracket", "LParen", "Eq"):
            return True
        if prev.kind == "Ident" and prev.text in ("for", "impl"):
            return True
    if i + 1 < n:
        nxt = tokens[i + 1]
        if nxt.kind in ("LParen", "LBrace", "ColonColon", "Gt"):
            return True
        if nxt.kind == "Dot" and i + 2 < n:
            mem = tokens[i + 2]
            if mem.kind == "Ident" and mem.text in ("new", "from", "with_capacity", "from_utf8"):
                return True
    return False


def is_bare_ctor_pattern_pos(tokens: list[Token], ctor_idx: int) -> bool:
    tok = tokens[ctor_idx]
    bd, pd = tok.bd, tok.pd
    k = ctor_idx
    crossed_eq = False
    while k > 0:
        k -= 1
        prev = tokens[k]
        if prev.bd < bd:
            break
        if prev.bd == bd and prev.pd <= pd:
            if prev.kind in ("Semi", "LBrace", "RBrace", "FatArrow"):
                break
            if prev.kind == "Eq":
                crossed_eq = True
                break
            if prev.kind == "Ident":
                if prev.text == "is":
                    return True
                if prev.text == "let" and not crossed_eq:
                    return True
                if prev.text in ("return", "else"):
                    break
    n = len(tokens)
    lp_idx = ctor_idx + 1
    if lp_idx >= n or tokens[lp_idx].kind != "LParen":
        return False
    inner_pd = tokens[lp_idx].pd
    p = lp_idx + 1
    while p < n:
        if tokens[p].kind == "RParen" and tokens[p].pd == inner_pd:
            p += 1
            break
        p += 1
    while p < n:
        t = tokens[p]
        if t.bd < bd or t.pd < pd:
            break
        if t.bd == bd and t.pd == pd:
            if t.kind == "FatArrow":
                return True
            if t.kind in ("Semi", "Comma", "RBrace", "Eq", "LBrace"):
                return False
        p += 1
    return False


def classify_lbrace_kind(tokens: list[Token], lbrace_idx: int, parent_kind: int) -> int:
    lb = tokens[lbrace_idx]
    bd = lb.bd
    saw_exec = False
    saw_decl = False
    k = lbrace_idx
    while k > 0:
        k -= 1
        t = tokens[k]
        if t.bd < bd:
            break
        if t.bd == bd:
            if t.kind in ("LBrace", "RBrace", "Semi", "FatArrow"):
                break
            if t.kind == "Ident" and t.pd == lb.pd:
                if t.text in ("fn", "test", "impl", "layer"):
                    saw_exec = True
                elif t.text in ("service", "trait", "extern", "struct", "enum", "bundle", "Package", "Workspace"):
                    saw_decl = True
    if saw_exec:
        return 1
    if saw_decl:
        return 0
    return 0 if bd == 0 else parent_kind


def is_enum_lbrace(tokens: list[Token], lbrace_idx: int) -> bool:
    lb = tokens[lbrace_idx]
    bd = lb.bd
    k = lbrace_idx
    while k > 0:
        k -= 1
        t = tokens[k]
        if t.bd < bd:
            break
        if t.bd == bd:
            if t.kind in ("LBrace", "RBrace", "Semi"):
                break
            if t.kind == "Ident":
                if t.text == "enum":
                    return True
                if t.text in ("fn", "struct", "impl", "match"):
                    return False
    return False


def line_starts_with_import_or_from(tokens: list[Token], idx: int) -> bool:
    tl = tokens[idx].line
    k = idx
    while k > 0 and tokens[k - 1].line == tl:
        k -= 1
    return tokens[k].kind == "Ident" and tokens[k].text in ("import", "from")


def scan_habits(tokens: list[Token], lines: list[str], bcs: list[BlockComment], file_name: str, is_snippet: bool, findings: list[dict[str, Any]]) -> None:
    is_manifest = False if is_snippet else is_manifest_source(tokens, file_name)
    for bc in bcs:
        findings.append(make_finding(
            "TRAP_BLOCK_COMMENT", "habits", "error", file_name, bc.line, bc.col,
            line_snip(lines, bc.line_idx),
            "Block comment '/* ... */' is not supported in Blood",
            "Blood only supports '//' and '///' comments (no '/* */' block comments).",
        ))

    n = len(tokens)
    has_namespace = False
    brace_exec_stack: list[int] = []
    enum_depth_stack: list[int] = []
    in_attr = False
    attr_pd = 0
    just_finished_attr = False

    for i, tok in enumerate(tokens):
        prev_after_attr = just_finished_attr
        just_finished_attr = False
        if in_attr:
            if tok.kind == "RParen" and tok.pd == attr_pd:
                in_attr = False
                just_finished_attr = True
            elif tok.pd == 0 and tok.kind == "Ident":
                if i + 1 >= n or tokens[i + 1].kind not in ("LParen", "Dot"):
                    in_attr = False
                    just_finished_attr = True
        elif tok.bd == 0 and tok.pd == 0 and tok.kd == 0 and tok.kind == "At":
            in_attr = True
            attr_pd = tok.pd
            continue

        if tok.kind == "LBrace":
            parent_exec = brace_exec_stack[-1] if brace_exec_stack else 0
            brace_exec_stack.append(classify_lbrace_kind(tokens, i, parent_exec))
            enum_depth_stack.append(1 if is_enum_lbrace(tokens, i) else 0)
        elif tok.kind == "RBrace":
            if brace_exec_stack:
                brace_exec_stack.pop()
            if enum_depth_stack:
                enum_depth_stack.pop()

        if tok.bd == 0 and tok.kind == "Ident" and tok.text == "namespace":
            if i + 1 < n and tokens[i + 1].kind == "Ident":
                has_namespace = True

        if tok.kind == "StarStar":
            findings.append(make_finding(
                "TRAP_POW_OP", "habits", "error", file_name, tok.line, tok.col,
                line_snip(lines, tok.line_idx, tok.text),
                "Exponentiation operator '**' does not exist in Blood",
                "Blood has no '**' operator; use repeated multiplication or std.math helpers.",
            ))
            continue
        if tok.kind in ("EqEqEq", "BangEqEq"):
            findings.append(make_finding(
                "TRAP_TRIPLE_EQ", "habits", "error", file_name, tok.line, tok.col,
                line_snip(lines, tok.line_idx, tok.text),
                "Strict equality operator '===' / '!==' does not exist in Blood",
                "Blood has no '===' / '!=='; use '==' or '!=' (via std.Eq).",
            ))
            continue
        if tok.kind == "ColonColon":
            findings.append(make_finding(
                "TRAP_RUST_PATH_SEP", "habits", "error", file_name, tok.line, tok.col,
                line_snip(lines, tok.line_idx, tok.text),
                "Rust path separator '::' is invalid in Blood",
                "Blood uses dot paths ('std.Vec', 'Option.Some(x)'), never '::'.",
            ))
            continue
        if tok.kind == "Dot" and i + 2 < n:
            mem, lp = tokens[i + 1], tokens[i + 2]
            if mem.kind == "Ident" and lp.kind == "LParen":
                if mem.text in ("startsWith", "endsWith"):
                    findings.append(make_finding(
                        "TRAP_CAMEL_STARTS_ENDS_WITH", "habits", "error", file_name, mem.line, mem.col,
                        line_snip(lines, mem.line_idx, mem.text),
                        "CamelCase string method '.startsWith'/'.endsWith' does not exist in Blood",
                        "Use snake_case '.starts_with(prefix)' or '.ends_with(suffix)'.",
                    ))
                    continue
                if mem.text in ("iter", "into_iter", "iter_mut"):
                    findings.append(make_finding(
                        "TRAP_ITER_METHOD", "habits", "error", file_name, mem.line, mem.col,
                        line_snip(lines, mem.line_idx, mem.text),
                        "Rust iterator method '.iter()' / '.into_iter()' / '.iter_mut()' does not exist in Blood",
                        "Blood Vec/Map have no .iter(); use 'for x in xs', 'for x in mut xs', 'for x in move xs', .map, .filter, .fold, or .for_each.",
                    ))
                    continue
        if tok.kind == "Semi" and tok.kd == 0:
            in_exec = bool(brace_exec_stack and brace_exec_stack[-1] == 1)
            if in_exec:
                is_trailing = (i + 1 >= n) or (tokens[i + 1].line != tok.line) or (tokens[i + 1].kind == "RBrace")
                if is_trailing:
                    findings.append(make_finding(
                        "TRAP_SEMICOLON_STMT", "habits", "error", file_name, tok.line, tok.col,
                        line_snip(lines, tok.line_idx, tok.text),
                        "Trailing ';' on statement inside Blood body",
                        "Blood omits ';' at statement ends.",
                    ))
            continue

        if tok.kind != "Ident":
            continue

        if tok.text == "async" and i + 1 < n and tokens[i + 1].kind == "Ident" and tokens[i + 1].text == "fn":
            findings.append(make_finding(
                "TRAP_ASYNC_FN", "habits", "error", file_name, tok.line, tok.col,
                line_snip(lines, tok.line_idx, tok.text),
                "'async fn' is not supported in Blood",
                "Blood has no async fn/await; use std.tasks, fork, and Channel/Sink.",
            ))
            continue
        if tok.text == "await":
            prev_is_fn = i > 0 and tokens[i - 1].kind == "Ident" and tokens[i - 1].text == "fn"
            next_is_colon = i + 1 < n and tokens[i + 1].kind == "Colon"
            if not prev_is_fn and not next_is_colon:
                findings.append(make_finding(
                    "TRAP_ASYNC_FN", "habits", "error", file_name, tok.line, tok.col,
                    line_snip(lines, tok.line_idx, tok.text),
                    "'await' keyword is not supported in Blood",
                    "Blood has no async fn/await; use std.tasks, fork, and Channel/Sink.",
                ))
                continue
        if tok.text == "JSON" and i + 2 < n and tokens[i + 1].kind == "Dot" and tokens[i + 2].kind == "Ident" and tokens[i + 2].text in ("stringify", "parse"):
            findings.append(make_finding(
                "TRAP_JSON_JS_API", "habits", "error", file_name, tok.line, tok.col,
                line_snip(lines, tok.line_idx, tok.text),
                "JavaScript 'JSON.stringify' / 'JSON.parse' API does not exist in Blood",
                "Use std.json.encode(val), std.json.decode<T>(s), or std.json.Cursor.new(bytes).",
            ))
            continue
        if tok.text in ("String", "Substring"):
            prev_is_dot = i > 0 and tokens[i - 1].kind == "Dot"
            in_enum_v = bool(enum_depth_stack and enum_depth_stack[-1] == 1 and tok.pd == 0 and tok.kd == 0 and i > 0 and tokens[i - 1].kind in ("LBrace", "Comma"))
            if not prev_is_dot and not in_enum_v and is_string_type_trigger(tokens, i):
                findings.append(make_finding(
                    "TRAP_STRING_TYPE", "habits", "error", file_name, tok.line, tok.col,
                    line_snip(lines, tok.line_idx, tok.text),
                    "Blood has no 'String' or 'Substring' type",
                    "Blood has no String/Substring; use str (24B owned UTF-8), view str, or std.bytes.Bytes.",
                ))
                continue

        is_line_start = (i == 0) or (tokens[i - 1].line != tok.line)
        if is_line_start and i + 1 < n:
            nxt = tokens[i + 1]
            if tok.text == "import" and nxt.kind in ("Ident", "StrLit", "LBrace", "Star"):
                findings.append(make_finding(
                    "TRAP_IMPORT_FROM", "habits", "error", file_name, tok.line, tok.col,
                    line_snip(lines, tok.line_idx, tok.text),
                    "'import' statements do not exist in Blood",
                    "Blood has no import/use; declare namespace and use full dot paths (std.text.trim) or @prelude names.",
                ))
                continue
            if tok.text == "from" and nxt.kind in ("Ident", "Dot") and any(t.kind == "Ident" and t.text == "import" for t in tokens[i + 1:] if t.line == tok.line):
                findings.append(make_finding(
                    "TRAP_IMPORT_FROM", "habits", "error", file_name, tok.line, tok.col,
                    line_snip(lines, tok.line_idx, tok.text),
                    "'from ... import' statements do not exist in Blood",
                    "Blood has no import/use; declare namespace and use full dot paths (std.text.trim) or @prelude names.",
                ))
                continue
            if tok.text == "use" and nxt.kind in ("Ident", "LBrace", "Star"):
                has_cc = any(t.kind == "ColonColon" for t in tokens[i + 1:] if t.line == tok.line)
                top_semi = tok.bd == 0 and any(t.kind == "Semi" for t in tokens[i + 1:] if t.line == tok.line)
                if has_cc or top_semi:
                    findings.append(make_finding(
                        "TRAP_IMPORT_FROM", "habits", "error", file_name, tok.line, tok.col,
                        line_snip(lines, tok.line_idx, tok.text),
                        "'use' import statements do not exist in Blood",
                        "Blood has no import/use; declare namespace and use full dot paths (std.text.trim) or @prelude names.",
                    ))
                    continue
            if tok.text == "pub" and nxt.kind == "Ident" and nxt.text == "use" and i + 2 < n and tokens[i + 2].kind in ("Ident", "LBrace"):
                if any(t.kind == "ColonColon" for t in tokens[i + 2:] if t.line == tok.line):
                    findings.append(make_finding(
                        "TRAP_IMPORT_FROM", "habits", "error", file_name, tok.line, tok.col,
                        line_snip(lines, tok.line_idx, tok.text),
                        "'pub use' import statements do not exist in Blood",
                        "Blood has no import/use; declare namespace and use full dot paths (std.text.trim) or @prelude names.",
                    ))
                    continue

        if tok.text == "as" and i > 0 and i + 1 < n:
            prev, nxt = tokens[i - 1], tokens[i + 1]
            prev_expr = prev.kind in ("Number", "StrLit", "CharLit", "RParen", "RBracket", "RBrace") or (prev.kind == "Ident" and prev.text not in NON_CAST_PREV_KWS)
            if prev.kind != "Dot" and prev_expr and nxt.kind in ("Ident", "Star", "LBracket") and not line_starts_with_import_or_from(tokens, i):
                findings.append(make_finding(
                    "TRAP_AS_CAST", "habits", "error", file_name, tok.line, tok.col,
                    line_snip(lines, tok.line_idx, tok.text),
                    "'as' cast operator does not exist in Blood",
                    "Blood has no 'as' cast operator; use .to_u64(), .to_i64(), .to_u8(), .to_f64(), etc.",
                ))
                continue

        if tok.text == "let" and i + 1 < n and tokens[i + 1].kind == "Ident" and tokens[i + 1].text == "mut":
            findings.append(make_finding(
                "TRAP_LET_MUT", "habits", "error", file_name, tok.line, tok.col,
                line_snip(lines, tok.line_idx, tok.text),
                "'let mut' is invalid in Blood",
                "In Blood 'let' locals are already reassignable (let x = ...); 'mut' is only for borrows (fn f(mut x: T), f(mut x), for x in mut xs).",
            ))
            continue

        if tok.text in ("println", "eprintln", "format", "vec") and i + 1 < n and tokens[i + 1].kind == "Bang":
            findings.append(make_finding(
                "TRAP_PRINTLN_MACRO", "habits", "error", file_name, tok.line, tok.col,
                line_snip(lines, tok.line_idx, tok.text),
                "Rust-style '!' macro is not valid in Blood",
                "Blood has no '!' macros; use std.sys.Stdio.eprintln(s) / write_out(s)?, \"$x\" string interpolation, or Vec.new().",
            ))
            continue

        if tok.text == "std" and i + 2 < n and tokens[i + 1].kind in ("Dot", "ColonColon") and tokens[i + 2].kind == "Ident" and tokens[i + 2].text == "collections":
            if i == 0 or tokens[i - 1].kind != "Dot":
                findings.append(make_finding(
                    "TRAP_STD_COLLECTIONS", "habits", "error", file_name, tok.line, tok.col,
                    line_snip(lines, tok.line_idx, tok.text),
                    "'std.collections' module does not exist in Blood",
                    "Blood has no std.collections; Vec, Map, Set are in @prelude, and std.OrderedMap/std.VecDeque/std.SecureMap are directly in std.*.",
                ))
                continue

        if tok.text in ("Some", "Ok", "Err") and i + 1 < n and tokens[i + 1].kind == "LParen":
            prev_dc = i > 0 and tokens[i - 1].kind in ("Dot", "ColonColon")
            prev_fn = i > 0 and tokens[i - 1].kind == "Ident" and tokens[i - 1].text == "fn"
            in_enum_v = bool(enum_depth_stack and enum_depth_stack[-1] == 1 and tok.pd == 0 and tok.kd == 0 and i > 0 and tokens[i - 1].kind in ("LBrace", "Comma"))
            if not prev_dc and not prev_fn and not in_enum_v and not is_bare_ctor_pattern_pos(tokens, i):
                findings.append(make_finding(
                    "TRAP_BARE_SOME_OK", "habits", "error", file_name, tok.line, tok.col,
                    line_snip(lines, tok.line_idx, tok.text),
                    "Bare enum constructor 'Some(...)' / 'Ok(...)' / 'Err(...)' without leading dot",
                    "Blood enum constructors require leading dot .Some(x) / .Ok(v) / .Err(e) or Option.Some(x) / Result.Ok(v).",
                ))
                continue

        if not is_snippet and not is_manifest and tok.bd == 0 and tok.pd == 0 and tok.kd == 0:
            is_decl = tok.text in ("fn", "struct", "enum", "trait", "type", "const")
            is_lin = tok.text == "linear" and i + 1 < n and tokens[i + 1].kind == "Ident" and tokens[i + 1].text in ("struct", "enum")
            prev_lin = i > 0 and tokens[i - 1].kind == "Ident" and tokens[i - 1].text == "linear"
            if (is_decl and not prev_lin) or is_lin:
                has_vis = False
                if i > 0:
                    prev = tokens[i - 1]
                    if prev.kind == "Ident" and prev.text in ("pub", "priv", "extern"):
                        has_vis = True
                    elif prev.kind == "StrLit" and i >= 2 and tokens[i - 2].kind == "Ident" and tokens[i - 2].text == "extern":
                        has_vis = True
                top_start = (i == 0 or prev_after_attr or tokens[i - 1].kind == "RBrace" or (tokens[i].line != tokens[i - 1].line and tokens[i - 1].kind not in ("Arrow", "Colon", "Eq", "Comma", "Plus", "Pipe", "Lt") and not (tokens[i - 1].kind == "Ident" and tokens[i - 1].text == "where")))
                if not has_vis and top_start:
                    findings.append(make_finding(
                        "TRAP_MISSING_VISIBILITY", "habits", "warning", file_name, tok.line, tok.col,
                        line_snip(lines, tok.line_idx, tok.text),
                        "Top-level declaration lacks explicit 'pub' or 'priv' visibility",
                        "Prefix top-level declarations with explicit 'pub' or 'priv' for 0.0.25 compatibility.",
                    ))

    if not is_snippet and not is_manifest and not has_namespace:
        findings.append(make_finding(
            "TRAP_MISSING_NAMESPACE", "habits", "error", file_name, 1, 1,
            line_snip(lines, 0),
            "Blood source file lacks top-level 'namespace' declaration",
            "Add 'namespace <pkg>' (e.g., 'namespace core') at the top of the file.",
        ))


def parse_semver_triple(v: str) -> tuple[int, int, int] | None:
    if not v:
        return None
    base = v.split("-", 1)[0].split("+", 1)[0]
    parts = base.split(".")
    if len(parts) != 3 or any(not p.isdigit() for p in parts):
        return None
    return (int(parts[0]), int(parts[1]), int(parts[2]))


def unquote_str(s: str) -> str:
    if s.startswith('"""') and s.endswith('"""') and len(s) >= 6:
        return s[3:-3]
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        return s[1:-1].replace('\\n', '\n').replace('\\r', '\r').replace('\\t', '\t').replace('\\"', '"').replace('\\\\', '\\')
    return s


def is_fs_path_at(tokens: list[Token], pos: int) -> bool:
    n = len(tokens)
    if pos >= n or tokens[pos].kind != "Ident":
        return False
    if tokens[pos].text == "Fs":
        return True
    return (
        pos + 4 < n and tokens[pos].text == "std" and tokens[pos + 1].kind == "Dot"
        and tokens[pos + 2].text == "sys" and tokens[pos + 3].kind == "Dot" and tokens[pos + 4].text == "Fs"
    )


def scan_compat(tokens: list[Token], lines: list[str], manifest: str | None, target_version: str, file_name: str, findings: list[dict[str, Any]]) -> None:
    tv = target_version or DEFAULT_TARGET_VERSION
    tv_triple = parse_semver_triple(tv)
    ge_23 = True if tv_triple is None else (tv_triple >= (0, 0, 23))
    if ge_23 and manifest:
        mtoks, mlines, _ = lex_source(manifest)
        for i in range(len(mtoks) - 2):
            t0, t1, t2 = mtoks[i], mtoks[i + 1], mtoks[i + 2]
            if t0.kind == "Ident" and t0.text == "toolchain" and t1.kind == "Colon" and t2.kind == "StrLit":
                ver = unquote_str(t2.text)
                tri = parse_semver_triple(ver)
                if tri is not None and tri < (0, 0, 23):
                    findings.append(make_finding(
                        "COMPAT_OLD_TOOLCHAIN_PIN", "compat", "error", "package.blood", t0.line, t0.col,
                        line_snip(mlines, t0.line_idx),
                        f"Manifest toolchain pin '{ver}' is rejected by Blood 0.0.25 (OLDEST_CHECKOUT_PIN >= 0.0.23)",
                        "Update toolchain pin for 0.0.25 (OLDEST_CHECKOUT_PIN rejects < 0.0.23 pins); run 'blood toolchain use 0.0.25' when upgrading.",
                    ))

    n = len(tokens)
    for_stack: list[tuple[str, int]] = []
    i = 0
    while i < n:
        tok = tokens[i]
        if tok.kind == "RBrace":
            while for_stack and for_stack[-1][1] == tok.bd:
                for_stack.pop()
            i += 1
            continue
        if tok.kind == "Dot" and i + 2 < n and tokens[i + 1].kind == "Ident" and tokens[i + 1].text == "with_try" and tokens[i + 2].kind == "LParen":
            mem = tokens[i + 1]
            findings.append(make_finding(
                "COMPAT_MUTEX_WITH_TRY_REMOVED", "compat", "error", file_name, mem.line, mem.col,
                line_snip(lines, mem.line_idx),
                "'.with_try(...)' was removed after Blood 0.0.21",
                "with_try was removed; use Mutex.with/try_with or Shared.with_mutex/try_with_mutex with an inline fallible closure (fails E).",
            ))
            i += 3
            continue
        if tok.kind != "Ident":
            i += 1
            continue

        if tok.text in ("struct", "enum", "type") and (i == 0 or tokens[i - 1].kind != "Dot") and i + 1 < n:
            nt = tokens[i + 1]
            not_field = i + 2 >= n or tokens[i + 2].kind != "Colon"
            if not_field and nt.kind == "Ident" and nt.text in RESERVED_TYPE_NAMES:
                findings.append(make_finding(
                    "COMPAT_SELF_OR_PRIMITIVE_TYPE_DEF", "compat", "error", file_name, nt.line, nt.col,
                    line_snip(lines, nt.line_idx),
                    "Type declaration uses reserved name 'Self' or primitive type name",
                    "Rename user type; 0.0.25 reserves Self and primitive names in type declarations.",
                ))
            i += 1
            continue

        if tok.text == "for" and (i == 0 or tokens[i - 1].kind != "Dot"):
            bd, pd, kd = tok.bd, tok.pd, tok.kd
            in_idx = None
            lb_idx = None
            p = i + 1
            while p < n:
                pt = tokens[p]
                if pt.bd < bd:
                    break
                if pt.bd == bd and pt.pd == pd and pt.kd == kd:
                    if pt.kind == "Ident" and pt.text == "in" and in_idx is None:
                        in_idx = p
                    elif pt.kind == "LBrace":
                        lb_idx = p
                        break
                    elif pt.kind == "Semi":
                        break
                p += 1
            if in_idx is not None and lb_idx is not None:
                if for_stack:
                    active_vars = {v for v, _ in for_stack if v}
                    one_lits = {"1", "1u64", "1i64", "1u32", "1i32", "1usize", "1isize", "1u16", "1u8"}
                    r = in_idx + 1
                    found_tri = False
                    while r + 2 < lb_idx:
                        rt0, rt1, rt2 = tokens[r], tokens[r + 1], tokens[r + 2]
                        v_p1 = rt0.kind == "Ident" and rt0.text in active_vars and rt1.kind == "Plus" and rt2.kind == "Number" and rt2.text in one_lits
                        p1_v = rt0.kind == "Number" and rt0.text in one_lits and rt1.kind == "Plus" and rt2.kind == "Ident" and rt2.text in active_vars
                        if (v_p1 or p1_v) and r + 3 < lb_idx:
                            rt3 = tokens[r + 3]
                            if rt3.kind in ("DotDot", "DotDotEq") or (rt3.kind == "RParen" and r + 4 < lb_idx and tokens[r + 4].kind in ("DotDot", "DotDotEq")):
                                found_tri = True
                                break
                        r += 1
                    if found_tri:
                        findings.append(make_finding(
                            "COMPAT_TRIANGULAR_PAIR_LOOP", "compat", "error", file_name, tok.line, tok.col,
                            line_snip(lines, tok.line_idx),
                            "Triangular pair loop pattern (#4872) causes codegen/borrow failure across Blood 0.0.21..0.0.25",
                            "Avoid #4872 triangular pair loops (for i in 0..n { for j in (i+1)..n }); flatten with loop (i: u64 = 0, j: u64 = 1) or extract inner helper function.",
                        ))
                vname = tokens[i + 1].text if (i + 1 < in_idx and tokens[i + 1].kind == "Ident") else ""
                for_stack.append((vname, bd))
            i += 1
            continue

        if tok.text == "test" and tok.bd == 0 and i + 2 < n and tokens[i + 1].kind == "StrLit" and tokens[i + 2].kind == "LParen":
            lp_pd = tokens[i + 2].pd
            p = i + 3
            while p < n:
                pt = tokens[p]
                if pt.kind == "RParen" and pt.pd == lp_pd:
                    break
                if pt.kind == "Ident" and pt.text == "std" and p + 2 < n and tokens[p + 1].kind == "Dot" and tokens[p + 2].text == "Tape":
                    findings.append(make_finding(
                        "COMPAT_VM_ONLY_TEST_TAPE", "compat", "error", file_name, pt.line, pt.col,
                        line_snip(lines, pt.line_idx),
                        "VM-only '(..., mut t: std.Tape)' test signature fails under '--release'",
                        "Remove mut t: std.Tape from test signature; use test \"name\" (seed: u64) { let t = std.tape.fresh(seed) ... } so --release works.",
                    ))
                    break
                p += 1
            i += 1
            continue

        if tok.text == "FetchRequest":
            findings.append(make_finding(
                "COMPAT_HTTP_POOL_REMOVED", "compat", "error", file_name, tok.line, tok.col,
                line_snip(lines, tok.line_idx),
                "'FetchRequest' was removed/replaced after Blood 0.0.21",
                "http.Pool and FetchRequest were removed/replaced after 0.0.21; migrate to pool package and updated http client API.",
            ))
            i += 1
            continue
        if tok.text == "http" and (i == 0 or tokens[i - 1].kind != "Dot") and i + 2 < n and tokens[i + 1].kind == "Dot" and tokens[i + 2].text == "Pool":
            findings.append(make_finding(
                "COMPAT_HTTP_POOL_REMOVED", "compat", "error", file_name, tok.line, tok.col,
                line_snip(lines, tok.line_idx),
                "'http.Pool' was removed/replaced after Blood 0.0.21",
                "http.Pool and FetchRequest were removed/replaced after 0.0.21; migrate to pool package and updated http client API.",
            ))
            i += 3
            continue

        if tok.text in ("Mutex", "Shared") and (i == 0 or tokens[i - 1].kind != "Dot") and i + 2 < n and tokens[i + 1].kind == "Dot" and tokens[i + 2].text == "with_try":
            findings.append(make_finding(
                "COMPAT_MUTEX_WITH_TRY_REMOVED", "compat", "error", file_name, tok.line, tok.col,
                line_snip(lines, tok.line_idx),
                "'Mutex.with_try' / 'Shared.with_try' was removed after Blood 0.0.21",
                "with_try was removed; use Mutex.with/try_with or Shared.with_mutex/try_with_mutex with an inline fallible closure (fails E).",
            ))
            i += 4 if (i + 3 < n and tokens[i + 3].kind == "LParen") else 3
            continue

        if tok.text == "std" and (i == 0 or tokens[i - 1].kind != "Dot") and i + 4 < n and tokens[i + 1].kind == "Dot" and tokens[i + 2].text == "meta" and tokens[i + 3].kind == "Dot" and tokens[i + 4].text == "value_stack":
            findings.append(make_finding(
                "COMPAT_META_VALUE_STACK_REMOVED", "compat", "error", file_name, tok.line, tok.col,
                line_snip(lines, tok.line_idx),
                "'std.meta.value_stack' was removed after Blood 0.0.21",
                "std.meta.value_stack was removed; remove internal meta stack access.",
            ))
            i += 5
            continue

        if tok.bd == 0 and tok.pd == 0 and tok.text in ("impl", "layer"):
            p = i + 1
            lb_idx = None
            while p < n:
                t = tokens[p]
                if t.bd == 0 and t.pd == 0 and t.kd == 0:
                    if t.kind == "LBrace":
                        if p > 0 and tokens[p - 1].kind == "Ident" and tokens[p - 1].text in ("needs", "fails", "from"):
                            p += 1
                            while p < n and not (tokens[p].kind == "RBrace" and tokens[p].bd == 0):
                                p += 1
                            p += 1
                            continue
                        lb_idx = p
                        break
                    if t.kind == "Semi" or (t.kind == "Ident" and t.text in ("pub", "priv", "fn", "struct", "enum", "trait", "test", "impl", "layer", "namespace")):
                        break
                p += 1
            if lb_idx is not None:
                targets_fs = False
                if tok.text == "impl":
                    if i + 1 < lb_idx and is_fs_path_at(tokens, i + 1):
                        targets_fs = True
                    else:
                        for k in range(i + 1, lb_idx):
                            if tokens[k].pd == 0 and (tokens[k].kind == "Colon" or (tokens[k].kind == "Ident" and tokens[k].text == "for")):
                                if k + 1 < lb_idx and is_fs_path_at(tokens, k + 1):
                                    targets_fs = True
                                    break
                else:
                    for k in range(i + 1, lb_idx):
                        if tokens[k].pd == 0 and tokens[k].kind == "Colon" and k + 1 < lb_idx and is_fs_path_at(tokens, k + 1):
                            targets_fs = True
                            break
                if targets_fs:
                    has_nlink = False
                    has_fwd = False
                    b = lb_idx + 1
                    while b < n:
                        bt = tokens[b]
                        if bt.kind == "RBrace" and bt.bd == 0:
                            break
                        if bt.kind == "Ident" and bt.text == "nlink":
                            has_nlink = True
                        elif bt.kind == "DotDot" and bt.bd == 1:
                            has_fwd = True
                        b += 1
                    if not has_nlink and not has_fwd:
                        findings.append(make_finding(
                            "COMPAT_FS_IMPL_MISSING_NLINK", "compat", "error", file_name, tok.line, tok.col,
                            line_snip(lines, tok.line_idx),
                            "Fs implementation/layer omits 'nlink' metadata field and has no '..' forwarding",
                            "0.0.25 Fs metadata / Stat implementations must populate nlink.",
                        ))
            i += 1
            continue
        i += 1

    # Rule 9: COMPAT_LINT_JSON_SCHEMA_V0_V1
    handles_v1 = False
    has_bc = False
    has_lint_ctx = False
    has_v0_aux = False
    has_diag_consume = False
    trigger_tok: Token | None = None
    for i, tok in enumerate(tokens):
        if tok.kind == "Ident":
            if tok.text in ("findings", "suggestion", "def_name"):
                handles_v1 = True
                break
            if "lint" in tok.text:
                has_lint_ctx = True
            if i > 0 and tokens[i - 1].kind == "Dot":
                if tok.text == "blocked_callers":
                    has_bc = True
                    trigger_tok = trigger_tok or tok
                elif tok.text == "diagnostics":
                    has_diag_consume = True
                    trigger_tok = trigger_tok or tok
                elif tok.text in ("fix", "symbol"):
                    has_v0_aux = True
                elif tok.text in ("field", "key_eq", "get", "lookup", "get_view_str") and i + 2 < n and tokens[i + 1].kind == "LParen" and tokens[i + 2].kind == "StrLit":
                    arg = unquote_str(tokens[i + 2].text)
                    if arg == "diagnostics":
                        has_diag_consume = True
                        trigger_tok = trigger_tok or tokens[i + 2]
                    elif arg == "blocked_callers":
                        has_bc = True
                        trigger_tok = trigger_tok or tokens[i + 2]
                    elif arg in ("fix", "symbol"):
                        has_v0_aux = True
        elif tok.kind == "StrLit":
            s = unquote_str(tok.text)
            if any(k in s for k in ("findings", "suggestion", "def_name")):
                handles_v1 = True
                break
            if any(k in s for k in ("blood lint", "lint --json", "lint[")):
                has_lint_ctx = True
            if "blocked_callers" in s:
                has_bc = True
                trigger_tok = trigger_tok or tok
    if not handles_v1 and trigger_tok is not None and (has_bc or (has_diag_consume and (has_lint_ctx or has_v0_aux))):
        findings.append(make_finding(
            "COMPAT_LINT_JSON_SCHEMA_V0_V1", "compat", "warning", file_name, trigger_tok.line, trigger_tok.col,
            line_snip(lines, trigger_tok.line_idx),
            "Consumes 'blood lint --json' v0-only schema keys without handling v1 'findings'/'suggestion'",
            "Handle blood lint --json v1 findings (rule, def_name, suggestion) alongside legacy v0 diagnostics (code, symbol, fix).",
        ))


def find_matching(tokens: list[Token], open_idx: int, open_k: str, close_k: str) -> int | None:
    depth = 0
    for i in range(open_idx, len(tokens)):
        if tokens[i].kind == open_k:
            depth += 1
        elif tokens[i].kind == close_k:
            depth -= 1
            if depth == 0:
                return i
            if depth < 0:
                return None
    return None


def scan_caps_and_deps(tokens: list[Token], lines: list[str], manifest: str | None, file_name: str, findings: list[dict[str, Any]]) -> dict[str, Any]:
    if manifest is None:
        return {
            "manifest_present": False, "caps_declared_explicit": False,
            "declared_caps": [], "used_caps": [], "missing_caps": [], "unused_caps": [],
            "declared_deps": [], "unlisted_deps": [],
        }
    if not manifest.strip():
        findings.append(make_finding("CAPS_MANIFEST_INVALID", "caps", "error", "package.blood", 1, 1, "", "manifest package.blood is empty", "Provide a valid Package { name: \"...\", caps: [...] } manifest in package.blood."))
        return {"manifest_present": True, "caps_declared_explicit": False, "declared_caps": [], "used_caps": [], "missing_caps": [], "unused_caps": [], "declared_deps": [], "unlisted_deps": []}

    mtoks, mlines, _ = lex_source(manifest)
    if len(mtoks) < 3 or mtoks[0].kind != "Ident" or mtoks[0].text != "Package" or mtoks[1].kind != "LBrace":
        findings.append(make_finding("CAPS_MANIFEST_INVALID", "caps", "error", "package.blood", 1, 1, truncate_snippet(manifest), "manifest must start with 'Package { ... }'", "Provide a valid Package { name: \"...\", caps: [...] } manifest in package.blood."))
        return {"manifest_present": True, "caps_declared_explicit": False, "declared_caps": [], "used_caps": [], "missing_caps": [], "unused_caps": [], "declared_deps": [], "unlisted_deps": []}

    # Check balanced delimiters and closed strings
    bb = bk = bp = 0
    for mt in mtoks:
        if mt.kind == "StrLit" and (len(mt.text) < 2 or not mt.text.endswith('"')):
            findings.append(make_finding("CAPS_MANIFEST_INVALID", "caps", "error", "package.blood", mt.line, mt.col, line_snip(mlines, mt.line_idx), "unterminated string literal in package.blood", "Provide a valid Package { name: \"...\", caps: [...] } manifest in package.blood."))
            return {"manifest_present": True, "caps_declared_explicit": False, "declared_caps": [], "used_caps": [], "missing_caps": [], "unused_caps": [], "declared_deps": [], "unlisted_deps": []}
        if mt.kind == "LBrace": bb += 1
        elif mt.kind == "RBrace": bb -= 1
        elif mt.kind == "LBracket": bk += 1
        elif mt.kind == "RBracket": bk -= 1
        elif mt.kind == "LParen": bp += 1
        elif mt.kind == "RParen": bp -= 1
        if bb < 0 or bk < 0 or bp < 0:
            findings.append(make_finding("CAPS_MANIFEST_INVALID", "caps", "error", "package.blood", mt.line, mt.col, line_snip(mlines, mt.line_idx), "unexpected closing delimiter in package.blood", "Provide a valid Package { name: \"...\", caps: [...] } manifest in package.blood."))
            return {"manifest_present": True, "caps_declared_explicit": False, "declared_caps": [], "used_caps": [], "missing_caps": [], "unused_caps": [], "declared_deps": [], "unlisted_deps": []}

    root_close = find_matching(mtoks, 1, "LBrace", "RBrace")
    if bb != 0 or bk != 0 or bp != 0 or root_close is None or root_close + 1 != len(mtoks):
        findings.append(make_finding("CAPS_MANIFEST_INVALID", "caps", "error", "package.blood", 1, 1, truncate_snippet(manifest), "malformed Package block in package.blood", "Provide a valid Package { name: \"...\", caps: [...] } manifest in package.blood."))
        return {"manifest_present": True, "caps_declared_explicit": False, "declared_caps": [], "used_caps": [], "missing_caps": [], "unused_caps": [], "declared_deps": [], "unlisted_deps": []}

    pkg_name = ""
    caps_explicit = False
    declared_caps: list[tuple[str, int, int, str]] = []
    declared_cap_names: list[str] = []
    test_caps: list[str] = []
    deps: list[tuple[str, int, int, str]] = []
    test_deps: list[tuple[str, int, int, str]] = []

    def add_cap_entry(canon: str, line: int, col: int, snip: str) -> None:
        if canon not in declared_cap_names:
            declared_cap_names.append(canon)
            declared_caps.append((canon, line, col, snip))

    def parse_deps(si: int, ei: int, out: list[tuple[str, int, int, str]]) -> None:
        seen_names = {x[0] for x in out}
        j = si + 1
        while j < ei:
            if mtoks[j].kind == "Ident" and mtoks[j].text == "Dep" and j + 1 < ei and mtoks[j + 1].kind == "LBrace":
                cb = find_matching(mtoks, j + 1, "LBrace", "RBrace")
                if cb is not None:
                    k = j + 2
                    while k + 2 < cb:
                        if mtoks[k].kind == "Ident" and mtoks[k].text == "name" and mtoks[k + 1].kind == "Colon" and mtoks[k + 2].kind == "StrLit":
                            dn = unquote_str(mtoks[k + 2].text)
                            if dn and dn not in seen_names:
                                seen_names.add(dn)
                                out.append((dn, mtoks[k + 2].line, mtoks[k + 2].col, line_snip(mlines, mtoks[k + 2].line_idx)))
                            break
                        k += 1
                    j = cb + 1
                    continue
            elif mtoks[j].kind == "StrLit" and mtoks[j].bd == 1:
                dn = unquote_str(mtoks[j].text)
                if dn and dn not in seen_names:
                    seen_names.add(dn)
                    out.append((dn, mtoks[j].line, mtoks[j].col, line_snip(mlines, mtoks[j].line_idx)))
            j += 1

    i = 2
    while i < root_close:
        t = mtoks[i]
        if t.bd == 1 and t.kd == 0 and t.kind == "Ident" and i + 1 < root_close and mtoks[i + 1].kind == "Colon":
            vi = i + 2
            if vi >= root_close:
                break
            vt = mtoks[vi]
            if t.text == "name":
                if vt.kind != "StrLit" or not unquote_str(vt.text):
                    findings.append(make_finding("CAPS_MANIFEST_INVALID", "caps", "error", "package.blood", vt.line, vt.col, line_snip(mlines, vt.line_idx), "invalid Package name", "Provide a valid Package { name: \"...\", caps: [...] } manifest in package.blood."))
                    return {"manifest_present": True, "caps_declared_explicit": False, "declared_caps": [], "used_caps": [], "missing_caps": [], "unused_caps": [], "declared_deps": [], "unlisted_deps": []}
                pkg_name = unquote_str(vt.text)
                i = vi + 1
                continue
            if t.text == "caps":
                if vt.kind != "LBracket":
                    findings.append(make_finding("CAPS_MANIFEST_INVALID", "caps", "error", "package.blood", vt.line, vt.col, line_snip(mlines, vt.line_idx), "caps must be [...]", "Provide a valid Package { name: \"...\", caps: [...] } manifest in package.blood."))
                    return {"manifest_present": True, "caps_declared_explicit": False, "declared_caps": [], "used_caps": [], "missing_caps": [], "unused_caps": [], "declared_deps": [], "unlisted_deps": []}
                cb = find_matching(mtoks, vi, "LBracket", "RBracket")
                assert cb is not None
                caps_explicit = True
                k = vi + 1
                while k + 1 < cb:
                    if mtoks[k].kind == "Dot" and mtoks[k + 1].kind == "Ident" and mtoks[k + 1].text in CAP_NAMES:
                        add_cap_entry(CAP_NAMES[mtoks[k + 1].text], mtoks[k].line, mtoks[k].col, line_snip(mlines, mtoks[k].line_idx))
                        k += 2
                    else:
                        k += 1
                i = cb + 1
                continue
            if t.text == "test_caps" and vt.kind == "LBracket":
                cb = find_matching(mtoks, vi, "LBracket", "RBracket")
                assert cb is not None
                k = vi + 1
                while k + 1 < cb:
                    if mtoks[k].kind == "Dot" and mtoks[k + 1].kind == "Ident" and mtoks[k + 1].text in CAP_NAMES:
                        cn = CAP_NAMES[mtoks[k + 1].text]
                        if cn not in test_caps:
                            test_caps.append(cn)
                        k += 2
                    else:
                        k += 1
                i = cb + 1
                continue
            if t.text == "deps" and vt.kind == "LBracket":
                cb = find_matching(mtoks, vi, "LBracket", "RBracket")
                assert cb is not None
                parse_deps(vi, cb, deps)
                i = cb + 1
                continue
            if t.text == "test_deps" and vt.kind == "LBracket":
                cb = find_matching(mtoks, vi, "LBracket", "RBracket")
                assert cb is not None
                parse_deps(vi, cb, test_deps)
                i = cb + 1
                continue
            if t.text in ("ffi", "allow_ffi"):
                if vt.kind == "Ident" and vt.text == "true":
                    add_cap_entry(".Ffi", t.line, t.col, line_snip(mlines, t.line_idx))
                elif vt.kind == "LBrace":
                    cb = find_matching(mtoks, vi, "LBrace", "RBrace")
                    if cb is not None:
                        add_cap_entry(".Ffi", t.line, t.col, line_snip(mlines, t.line_idx))
                        i = cb + 1
                        continue
            if t.text == "allow_callbacks" and vt.kind == "LBracket":
                cb = find_matching(mtoks, vi, "LBracket", "RBracket")
                if cb is not None:
                    if cb > vi + 1:
                        add_cap_entry(".Ffi", t.line, t.col, line_snip(mlines, t.line_idx))
                    i = cb + 1
                    continue
        i += 1

    if not pkg_name:
        findings.append(make_finding("CAPS_MANIFEST_INVALID", "caps", "error", "package.blood", 1, 1, truncate_snippet(manifest), "Package manifest missing required 'name' field", "Provide a valid Package { name: \"...\", caps: [...] } manifest in package.blood."))
        return {"manifest_present": True, "caps_declared_explicit": False, "declared_caps": [], "used_caps": [], "missing_caps": [], "unused_caps": [], "declared_deps": [], "unlisted_deps": []}

    dep_names = [d[0] for d in deps]
    all_declared_deps = list(dep_names)
    for td_name, td_line, td_col, td_snip in test_deps:
        if td_name in dep_names:
            findings.append(make_finding(
                "DEPS_DUPLICATE", "caps", "error", "package.blood", td_line, td_col, td_snip,
                f"Dependency '{td_name}' appears in both 'deps' and 'test_deps'.",
                f"Remove '{td_name}' from 'test_deps' (regular 'deps' are already available to tests).",
            ))
        if td_name not in all_declared_deps:
            all_declared_deps.append(td_name)

    if not caps_explicit:
        findings.append(make_finding(
            "CAPS_OMITTED", "caps", "warning", "package.blood", 1, 1, truncate_snippet(manifest),
            f"Package '{pkg_name}' omits explicit 'caps: [...]' declaration (unrestricted capability authority).",
            "Add an explicit 'caps: [...]' list (or 'caps: []' for pure packages) in package.blood.",
        ))

    ns_root = ""
    for k in range(len(tokens) - 1):
        if tokens[k].bd == 0 and tokens[k].kind == "Ident" and tokens[k].text == "namespace" and tokens[k + 1].kind == "Ident":
            ns_root = tokens[k + 1].text
            break
    pkg_name_root = pkg_name.split(".", 1)[0]

    cap_uses: list[tuple[str, int, int, str, bool]] = []
    bindings: list[tuple[int, str]] = []
    unlisted_seen: list[str] = []
    in_test = False
    test_end_idx = 0
    nt = len(tokens)
    i = 0

    while i < nt:
        tok = tokens[i]
        if in_test and i > test_end_idx:
            in_test = False
        while bindings and bindings[-1][0] > tok.bd:
            bindings.pop()

        if not in_test and tok.bd == 0 and tok.kind == "Ident" and tok.text == "test" and i + 1 < nt and tokens[i + 1].kind == "StrLit":
            probe = i + 2
            while probe < nt:
                pt = tokens[probe]
                if pt.kind == "Ident" and pt.text == "needs" and probe + 1 < nt and tokens[probe + 1].kind == "LBrace":
                    cb = find_matching(tokens, probe + 1, "LBrace", "RBrace")
                    if cb is not None:
                        probe = cb + 1
                        continue
                    break
                if pt.kind == "LBrace" and pt.bd == 0:
                    cb = find_matching(tokens, probe, "LBrace", "RBrace")
                    if cb is not None:
                        in_test = True
                        test_end_idx = cb
                    break
                if pt.kind == "Ident" and pt.text in ("fn", "pub", "priv"):
                    break
                probe += 1

        if tok.kind == "Ident":
            if tok.text == "let" and i + 1 < nt:
                j = i + 1
                if j < nt and tokens[j].kind == "Ident" and tokens[j].text == "mut":
                    j += 1
                while j < nt:
                    bt = tokens[j]
                    if bt.kind in ("Eq", "Semi") or (bt.kind == "Ident" and bt.text in ("fn", "pub", "priv", "test")):
                        break
                    if bt.kind == "Ident":
                        nk = tokens[j + 1].kind if j + 1 < nt else "Other"
                        if nk in ("Colon", "Eq", "Comma", "RParen", "RBrace") and bt.text != "_":
                            bindings.append((tok.bd, bt.text))
                    j += 1
            elif tok.text == "for" and i + 1 < nt:
                j = i + 1
                while j < nt:
                    bt = tokens[j]
                    if (bt.kind == "Ident" and bt.text == "in") or bt.kind == "LBrace":
                        break
                    if bt.kind == "Ident" and bt.text != "_":
                        bindings.append((tok.bd + 1, bt.text))
                    j += 1
            elif tok.text in ("fn", "struct", "enum", "type", "const", "service", "layer") and i + 1 < nt:
                nxt = tokens[i + 1]
                if nxt.kind == "Ident" and nxt.text != "_":
                    bindings.append((tok.bd, nxt.text))
                if tok.text == "fn":
                    p = i + 2
                    while p < nt and tokens[p].kind not in ("LParen", "LBrace"):
                        p += 1
                    if p < nt and tokens[p].kind == "LParen":
                        bpd = tokens[p].pd
                        q = p + 1
                        while q < nt and tokens[q].pd > bpd:
                            if tokens[q].kind == "Ident" and q + 1 < nt and tokens[q + 1].kind == "Colon" and tokens[q].pd == bpd + 1 and tokens[q].text != "_":
                                bindings.append((tok.bd + 1, tokens[q].text))
                            q += 1
            elif tok.text in ("mut", "move") and i + 2 < nt and tokens[i + 1].kind == "Ident" and tokens[i + 2].kind == "Colon":
                if tokens[i + 1].text != "_":
                    bindings.append((tok.bd + 1, tokens[i + 1].text))

        if tok.kind == "Ident" and i + 1 < nt and tokens[i + 1].kind == "FatArrow" and (i == 0 or tokens[i - 1].kind != "Dot"):
            if tok.text != "_":
                bindings.append((tok.bd, tok.text))

        if tok.kind == "At" and i + 1 < nt and tokens[i + 1].kind == "Ident" and tokens[i + 1].text == "export":
            cap_uses.append((".Ffi", tok.line, tok.col, line_snip(lines, tok.line_idx), in_test))
            i += 2
            continue
        if tok.kind == "Ident" and tok.text == "extern" and i + 1 < nt and ((tokens[i + 1].kind == "Ident" and tokens[i + 1].text in ("service", "fn")) or tokens[i + 1].kind == "StrLit"):
            cap_uses.append((".Ffi", tok.line, tok.col, line_snip(lines, tok.line_idx), in_test))
            i += 2
            continue

        prev_dc = i > 0 and tokens[i - 1].kind in ("Dot", "ColonColon")
        prev_ns = i > 0 and tokens[i - 1].kind == "Ident" and tokens[i - 1].text == "namespace"
        if tok.kind == "Ident" and not prev_dc and not prev_ns and i + 2 < nt and tokens[i + 1].kind == "Dot" and tokens[i + 2].kind == "Ident":
            root_name = tok.text
            seg1 = tokens[i + 2].text
            seg2 = tokens[i + 4].text if (i + 4 < nt and tokens[i + 3].kind == "Dot" and tokens[i + 4].kind == "Ident") else ""
            seg3 = tokens[i + 6].text if (i + 6 < nt and tokens[i + 5].kind == "Dot" and tokens[i + 6].kind == "Ident") else ""
            snip = line_snip(lines, tok.line_idx)
            if root_name == "std":
                if seg1 == "sys" and seg2:
                    is_sim = in_test and (seg2 == "MemFs" or seg3 in SIMULATED_TEST_VARIANTS)
                    if seg2 == "MemFs" or is_sim:
                        pass
                    elif seg2 in ("Fs", "write_text"):
                        cap_uses.append((".Fs", tok.line, tok.col, snip, in_test))
                    elif seg2 in ("Net", "Dns", "Poll", "Unix"):
                        cap_uses.append((".Net", tok.line, tok.col, snip, in_test))
                    elif seg2 == "Process":
                        cap_uses.append((".Process", tok.line, tok.col, snip, in_test))
                    elif seg2 == "Env":
                        cap_uses.append((".Env", tok.line, tok.col, snip, in_test))
                    elif seg2 == "Stdio":
                        cap_uses.append((".Stdio", tok.line, tok.col, snip, in_test))
                    elif seg2 == "Tty":
                        cap_uses.append((".Tty", tok.line, tok.col, snip, in_test))
                    elif seg2 == "Clock":
                        cap_uses.append((".Clock", tok.line, tok.col, snip, in_test))
                    elif seg2 == "Random":
                        cap_uses.append((".Random", tok.line, tok.col, snip, in_test))
                    elif seg2 == "Db":
                        cap_uses.append((".Db", tok.line, tok.col, snip, in_test))
                    elif seg2 == "Scheduler":
                        cap_uses.append((".Scheduler", tok.line, tok.col, snip, in_test))
                    elif seg2 == "Host" and not in_test:
                        for c in (".Fs", ".Net", ".Process", ".Env", ".Stdio", ".Clock", ".Random"):
                            cap_uses.append((c, tok.line, tok.col, snip, in_test))
                elif seg1 == "fs_ops":
                    cap_uses.append((".Fs", tok.line, tok.col, snip, in_test))
                elif seg1 == "net":
                    cap_uses.append((".Net", tok.line, tok.col, snip, in_test))
                elif seg1 == "os" and seg2 in ("args", "args_bytes", "env"):
                    cap_uses.append((".Env", tok.line, tok.col, snip, in_test))
                elif seg1 == "os" and seg2 == "Libc":
                    cap_uses.append((".Ffi", tok.line, tok.col, snip, in_test))
                elif seg1 == "io" and seg2 == "FdLineReader":
                    cap_uses.append((".Fs", tok.line, tok.col, snip, in_test))
                elif seg1 == "io" and seg2 in ("StdinLineReader", "StdoutWriter"):
                    cap_uses.append((".Stdio", tok.line, tok.col, snip, in_test))
                elif seg1 == "r#test" and seg2 == "TempDir":
                    cap_uses.append((".Fs", tok.line, tok.col, snip, in_test))
            else:
                if root_name == "kv" and seg1 == "KvDb":
                    cap_uses.append((".Db", tok.line, tok.col, snip, in_test))
                if root_name in ECOSYSTEM_PACKAGES:
                    is_own = root_name in (ns_root, pkg_name_root)
                    is_bound = any(b[1] == root_name for b in bindings)
                    is_decl = (root_name in all_declared_deps) or (f"{root_name}.{seg1}" in all_declared_deps)
                    if not is_own and not is_bound and not is_decl and root_name not in unlisted_seen:
                        unlisted_seen.append(root_name)
                        findings.append(make_finding(
                            "DEPS_UNLISTED_PACKAGE", "caps", "error", file_name, tok.line, tok.col, snip,
                            f"Package '{root_name}' is referenced via '{root_name}.{seg1}' but is not listed in 'deps' or 'test_deps' in package.blood.",
                            f"Add 'Dep {{ name: \"{root_name}\", source: .Blood }}' to package.blood (or run 'blood pkg add {root_name}').",
                        ))
        i += 1

    used_caps: list[str] = []
    missing_caps: list[str] = []
    unused_caps: list[str] = []
    for cap, line, col, snip, cu_test in cap_uses:
        if cap not in used_caps:
            used_caps.append(cap)
        if caps_explicit:
            allowed = (cap in declared_cap_names) or (cu_test and cap in test_caps)
            if not allowed and cap not in missing_caps:
                missing_caps.append(cap)
                findings.append(make_finding(
                    "CAPS_UNDECLARED", "caps", "error", file_name, line, col, snip,
                    f"Capability '{cap}' is used in source but not declared in package.blood 'caps: [...]'.",
                    f"Add '{cap}' to 'caps: [...]' in package.blood (or remove the privileged operation).",
                ))
    if caps_explicit:
        for cap, line, col, snip in declared_caps:
            if cap not in used_caps:
                unused_caps.append(cap)
                findings.append(make_finding(
                    "CAPS_OVERBROAD_UNUSED", "caps", "warning", "package.blood", line, col, snip,
                    f"Declared capability '{cap}' in package.blood is never referenced in source.",
                    f"Remove unused '{cap}' from 'caps: [...]' in package.blood to maintain least privilege.",
                ))

    return {
        "manifest_present": True,
        "caps_declared_explicit": caps_explicit,
        "declared_caps": declared_cap_names,
        "used_caps": used_caps,
        "missing_caps": missing_caps,
        "unused_caps": unused_caps,
        "declared_deps": all_declared_deps,
        "unlisted_deps": unlisted_seen,
    }


def summarize_findings(findings: list[dict[str, Any]]) -> dict[str, int]:
    errors = sum(1 for f in findings if f["severity"] == "error")
    warnings = sum(1 for f in findings if f["severity"] == "warning")
    infos = len(findings) - errors - warnings
    return {
        "total": len(findings),
        "errors": errors,
        "warnings": warnings,
        "infos": infos,
        "habits_count": sum(1 for f in findings if f["stage"] == "habits"),
        "compat_count": sum(1 for f in findings if f["stage"] == "compat"),
        "caps_count": sum(1 for f in findings if f["stage"] == "caps"),
    }


def run_audit(source: str, manifest: str | None, target_version: str, file_name: str) -> dict[str, Any]:
    tokens, lines, bcs = lex_source(source)
    findings: list[dict[str, Any]] = []
    scan_habits(tokens, lines, bcs, file_name, False, findings)
    scan_compat(tokens, lines, manifest, target_version, file_name, findings)
    caps_summary = scan_caps_and_deps(tokens, lines, manifest, file_name, findings)
    ok = len(findings) == 0
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": ok,
        "exit_code": 0 if ok else 1,
        "verdict": "clean" if ok else "issues",
        "target_version": target_version or DEFAULT_TARGET_VERSION,
        "summary": summarize_findings(findings),
        "caps_summary": caps_summary,
        "findings": findings,
    }


def run_compat(source: str, manifest: str | None, target_version: str, file_name: str) -> dict[str, Any]:
    tokens, lines, _ = lex_source(source)
    findings: list[dict[str, Any]] = []
    scan_compat(tokens, lines, manifest, target_version, file_name, findings)
    ok = len(findings) == 0
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": ok,
        "exit_code": 0 if ok else 1,
        "compatible": ok,
        "target_version": target_version or DEFAULT_TARGET_VERSION,
        "summary": summarize_findings(findings),
        "findings": findings,
    }


def synthesize_fix_hint(code: str, msg: str) -> str:
    if code in FIX_HINTS:
        return FIX_HINTS[code]
    if "/*" in msg:
        return "Blood only supports '//' and '///' comments (no '/* */' block comments)."
    if "String" in msg:
        return "Blood has no 'String' type; use 'str' or 'std.bytes.Bytes'."
    if "pins Blood" in msg:
        return "Update 'toolchain' pin in package.blood/workspace.blood or switch to the pinned Blood toolchain."
    if "no Blood workspace" in msg or "package.blood" in msg:
        return "Run inside a Blood package/workspace directory containing package.blood or workspace.blood."
    return "Inspect the Blood diagnostic message and check types, ownership, effects, and syntax."


def normalize_severity(raw_sev: str, default_sev: str = "warning") -> str:
    s = raw_sev.strip().lower()
    if s in ("error", "err", "fatal"):
        return "error"
    if s in ("warning", "warn"):
        return "warning"
    if s in ("advice", "note", "help", "info"):
        return "advice"
    return default_sev


def parse_file_line_col(spec: str) -> tuple[str, int, int] | None:
    t = spec.strip()
    parts = t.rsplit(":", 2)
    if len(parts) != 3 or not parts[0] or not parts[1].isdigit() or not parts[2].isdigit():
        return None
    return (parts[0], int(parts[1]), int(parts[2]))


def match_snippet_trap(snippet: str) -> str | None:
    if not snippet:
        return None
    tokens, lines, bcs = lex_source(snippet)
    tmp: list[dict[str, Any]] = []
    scan_habits(tokens, lines, bcs, "snippet.blood", True, tmp)
    return tmp[0]["rule_id"] if tmp else None


def parse_text_diagnostics(stripped: str, default_stage: str = "check") -> tuple[str, list[dict[str, Any]], list[str]]:
    trimmed = stripped.strip()
    if not trimmed:
        return "clean", [], []
    diags: list[dict[str, Any]] = []
    snippets: list[str] = []
    active: dict[str, Any] | None = None
    active_snip = ""
    saw_structured = False
    saw_toolchain = False
    first_non_empty = ""

    def flush_active() -> None:
        nonlocal active, active_snip
        if active is not None:
            if not active["hint"]:
                active["hint"] = synthesize_fix_hint(active["code"], active["message"])
            diags.append(active)
            snippets.append(active_snip)
            active = None
            active_snip = ""

    for raw_line in stripped.splitlines():
        tline = raw_line.strip()
        if not tline:
            continue
        if not first_non_empty:
            first_non_empty = tline

        if active is not None:
            if tline.startswith("--> "):
                flc = parse_file_line_col(tline[4:])
                if flc:
                    if not active["file"]:
                        active["file"] = flc[0]
                    if active["line"] == 0:
                        active["line"], active["col"] = flc[1], flc[2]
                    continue
            m_snip = re.match(r"^\s*(\d+)\s*\|\s*(.*)$", raw_line)
            if m_snip:
                sline, scode = int(m_snip.group(1)), m_snip.group(2).strip()
                if scode and (not active_snip or (active["line"] > 0 and sline == active["line"])):
                    active_snip = scode
                continue
            for pfx in ("| fix:", "fix:", "help:", "hint:"):
                if tline.startswith(pfx):
                    h = tline[len(pfx):].strip()
                    if not active["hint"] and h:
                        active["hint"] = h
                    break
            else:
                if tline == "|" or tline.startswith("| "):
                    continue
                pass
            if any(tline.startswith(pfx) for pfx in ("| fix:", "fix:", "help:", "hint:")):
                continue

        # lint text header
        if " lint[" in raw_line:
            lint_pos = tline.find(" lint[")
            prefix = tline[:lint_pos]
            if ":" in prefix:
                loc_part, sev_part = prefix.rsplit(":", 1)
                flc = parse_file_line_col(loc_part)
                cb = tline.find("]", lint_pos + 6)
                if flc and cb != -1:
                    flush_active()
                    code_s = tline[lint_pos + 6:cb].strip()
                    rem = tline[cb + 1:].strip()
                    sym_s = ""
                    if rem.startswith("(") and ")" in rem:
                        rp = rem.find(")")
                        sym_s = rem[1:rp].strip()
                        rem = rem[rp + 1:].strip()
                    if rem.startswith(":"):
                        rem = rem[1:].strip()
                    msg_s, hint_s = rem, ""
                    if " | fix:" in rem:
                        msg_s, hint_s = (x.strip() for x in rem.split(" | fix:", 1))
                    active = {
                        "stage": "lint", "severity": normalize_severity(sev_part, "warning"),
                        "code": code_s, "file": flc[0], "line": flc[1], "col": flc[2],
                        "symbol": sym_s, "message": msg_s, "hint": hint_s, "trap_rule": None,
                    }
                    saw_structured = True
                    continue

        # [stage] rejected <code>: <msg>
        m_rej = re.match(r"^(?:(.+?:\d+:\d+):\s*)?\[(\w+)\]\s+rejected\s+([^\s:(]+)(?:\s*\(([^)]+)\))?\s*:?\s*(.*)$", tline)
        if m_rej:
            flush_active()
            f_s, l_v, c_v = "", 0, 0
            if m_rej.group(1):
                flc = parse_file_line_col(m_rej.group(1))
                if flc:
                    f_s, l_v, c_v = flc
            elif m_rej.group(4):
                flc = parse_file_line_col(m_rej.group(4))
                if flc:
                    f_s, l_v, c_v = flc
            stg = m_rej.group(2) if m_rej.group(2) in ("load", "check", "lint", "test") else "check"
            code_s = m_rej.group(3)
            msg_s = m_rej.group(5).strip() or code_s
            active = {
                "stage": stg, "severity": "error", "code": code_s,
                "file": f_s, "line": l_v, "col": c_v, "symbol": "",
                "message": msg_s, "hint": "", "trap_rule": None,
            }
            saw_structured = True
            continue

        if tline.startswith("blood: ") and "pins Blood" in tline:
            flush_active()
            pp = tline.find(" pins Blood")
            pin_file = tline[7:pp].strip() if pp > 7 else ""
            active = {
                "stage": "toolchain", "severity": "error", "code": "toolchain_pin",
                "file": pin_file, "line": 0, "col": 0, "symbol": "",
                "message": tline, "hint": "", "trap_rule": None,
            }
            saw_toolchain = True
            continue

        if tline.startswith("blood failure:"):
            flush_active()
            msg_body = tline[14:].strip() or tline
            active = {
                "stage": "toolchain", "severity": "error", "code": "runtime_failure",
                "file": "", "line": 0, "col": 0, "symbol": "",
                "message": msg_body, "hint": "", "trap_rule": None,
            }
            saw_toolchain = True
            continue

        if tline.startswith("blood trap:"):
            flush_active()
            after = tline[11:].strip()
            tcode = re.split(r"[:\s(]", after, 1)[0] if after else "runtime_trap"
            active = {
                "stage": "toolchain", "severity": "error", "code": tcode or "runtime_trap",
                "file": "", "line": 0, "col": 0, "symbol": "",
                "message": after or tline, "hint": "", "trap_rule": None,
            }
            saw_toolchain = True
            continue

        if tline.startswith("error:") or tline.startswith("warning:"):
            flush_active()
            is_w = tline.startswith("warning:")
            msg_body = tline[8 if is_w else 6:].strip()
            is_no_proj = "no Blood workspace" in msg_body
            active = {
                "stage": "load" if is_no_proj else "toolchain",
                "severity": "warning" if is_w else "error",
                "code": "no_project" if is_no_proj else ("toolchain_warning" if is_w else "toolchain_error"),
                "file": "", "line": 0, "col": 0, "symbol": "",
                "message": msg_body, "hint": "", "trap_rule": None,
            }
            saw_toolchain = True
            continue

        if ": " in tline:
            cand, rest = tline.split(": ", 1)
            flc = parse_file_line_col(cand)
            if flc:
                flush_active()
                rest = rest.strip()
                sev_s, msg_s = "error", rest
                for pfx, sv in (("error:", "error"), ("warning:", "warning"), ("advice:", "advice"), ("note:", "advice")):
                    if rest.startswith(pfx):
                        sev_s, msg_s = sv, rest[len(pfx):].strip()
                        break
                active = {
                    "stage": default_stage, "severity": sev_s,
                    "code": "warning" if sev_s == "warning" else "compiler_error",
                    "file": flc[0], "line": flc[1], "col": flc[2], "symbol": "",
                    "message": msg_s, "hint": "", "trap_rule": None,
                }
                saw_structured = True
                continue

    flush_active()
    if not diags:
        if trimmed in ("ok", "OK") or trimmed.startswith("0 errors"):
            return "clean", [], []
        msg_s = first_non_empty or trimmed
        return "ansi_text", [{
            "stage": "unknown", "severity": "error", "code": "unparsed_diagnostic",
            "file": "", "line": 0, "col": 0, "symbol": "",
            "message": msg_s, "hint": synthesize_fix_hint("", msg_s), "trap_rule": None,
        }], [""]
    fmt = "toolchain_error" if (saw_toolchain and not saw_structured) else "ansi_text"
    return fmt, diags, snippets


def parse_lint_obj(item: dict[str, Any], is_v1: bool) -> tuple[dict[str, Any], str]:
    code_s = str(item.get("rule") or "") if is_v1 else ""
    if not code_s:
        code_s = str(item.get("code") or "")
    sev_s = normalize_severity(str(item.get("severity") or "warning"), "warning")
    sym_s = str(item.get("def_name") or "") if is_v1 else ""
    if not sym_s:
        sym_s = str(item.get("symbol") or "")
    file_s, line_v, col_v, snip_s = "", 0, 0, ""
    span = item.get("span")
    if isinstance(span, str):
        flc = parse_file_line_col(span)
        if flc:
            file_s, line_v, col_v = flc
        else:
            file_s = span
    elif isinstance(span, dict):
        file_s = str(span.get("file") or span.get("path") or "")
        line_v = int(span.get("line") or 0)
        col_v = int(span.get("col") or span.get("column") or 0)
        snip_s = str(span.get("snippet") or "")
    file_s = file_s or str(item.get("file") or "")
    line_v = line_v or int(item.get("line") or 0)
    col_v = col_v or int(item.get("col") or item.get("column") or 0)
    snip_s = snip_s or str(item.get("snippet") or "")
    msg_s = strip_ansi(str(item.get("message") or ""))
    hint_s = strip_ansi(str(item.get("suggestion") or item.get("fix") or ""))
    if not hint_s:
        hint_s = synthesize_fix_hint(code_s, msg_s)
    return ({
        "stage": "lint", "severity": sev_s, "code": code_s,
        "file": file_s, "line": line_v, "col": col_v,
        "symbol": sym_s, "message": msg_s, "hint": hint_s, "trap_rule": None,
    }, snip_s)


def run_normalize_raw(raw_text: str) -> dict[str, Any]:
    if len(raw_text.encode("utf-8")) > MAX_INPUT_BYTES:
        raise PreflightError("payload exceeds limit")
    stripped_ws = raw_text.strip()
    diags: list[dict[str, Any]] = []
    snippets: list[str] = []
    fmt = "clean"

    if not stripped_ws:
        fmt = "clean"
    elif stripped_ws.startswith("{"):
        obj = parse_strict_json(raw_text)
        if not isinstance(obj, dict):
            raise PreflightError("expected JSON object")
        if "findings" in obj:
            fmt = "blood_lint_v0_v1" if "diagnostics" in obj else "blood_lint_v1"
            for elem in obj.get("findings") or []:
                if isinstance(elem, dict):
                    d, sn = parse_lint_obj(elem, True)
                    diags.append(d)
                    snippets.append(sn)
        elif "diagnostics" in obj:
            raw_ds = obj.get("diagnostics") or []
            is_v0_lint = any(isinstance(e, dict) for e in raw_ds) or ("ok" not in obj and not any(isinstance(e, str) for e in raw_ds))
            fmt = "blood_lint_v0" if is_v0_lint else "blood_check_json"
            for elem in raw_ds:
                if isinstance(elem, dict):
                    d, sn = parse_lint_obj(elem, False)
                    diags.append(d)
                    snippets.append(sn)
                elif isinstance(elem, str):
                    _, sub_d, sub_sn = parse_text_diagnostics(strip_ansi(elem), "lint" if is_v0_lint else "check")
                    diags.extend(sub_d)
                    snippets.extend(sub_sn)
            if not is_v0_lint and not diags and obj.get("ok") is False and "error" in obj:
                fmt = "blood_check_refusal"
                code_s = str(obj.get("error") or "check_refusal")
                msg_s = strip_ansi(str(obj.get("message") or "")) or code_s
                diags.append({
                    "stage": "load", "severity": "error", "code": code_s,
                    "file": "", "line": 0, "col": 0, "symbol": "",
                    "message": msg_s, "hint": synthesize_fix_hint(code_s, msg_s), "trap_rule": None,
                })
                snippets.append("")
        elif "choices" in obj or "refusals" in obj or "failed" in obj:
            fmt = "blood_test_json"
            for r in obj.get("refusals") or []:
                if isinstance(r, str):
                    msg_s = strip_ansi(r)
                    diags.append({
                        "stage": "test", "severity": "error", "code": "test_refusal",
                        "file": "", "line": 0, "col": 0, "symbol": "",
                        "message": msg_s, "hint": synthesize_fix_hint("test_refusal", msg_s), "trap_rule": None,
                    })
                    snippets.append("")
                elif isinstance(r, dict):
                    name_s = str(r.get("name") or r.get("test") or "")
                    why_s = strip_ansi(str(r.get("why") or r.get("message") or r.get("detail") or r.get("reason") or ""))
                    if not why_s:
                        why_s = f"refused test '{name_s}'" if name_s else "test refused"
                    code_s = str(r.get("code") or "test_refusal")
                    diags.append({
                        "stage": "test", "severity": "error", "code": code_s,
                        "file": str(r.get("file") or ""), "line": int(r.get("line") or 0), "col": int(r.get("col") or 0),
                        "symbol": name_s, "message": why_s, "hint": synthesize_fix_hint(code_s, why_s), "trap_rule": None,
                    })
                    snippets.append("")
            for ch in obj.get("choices") or []:
                if not isinstance(ch, dict):
                    continue
                obs = ch.get("observation") if isinstance(ch.get("observation"), dict) else {}
                stop_s = str(obs.get("stop") or obs.get("status") or obs.get("outcome") or ch.get("stop") or ch.get("status") or "")
                if stop_s.lower() not in ("failed", "trapped", "error", "refused"):
                    continue
                name_s = str(ch.get("name") or ch.get("test") or "")
                det = strip_ansi(str(obs.get("detail") or obs.get("message") or obs.get("reason") or ch.get("detail") or ch.get("error") or ch.get("message") or ""))
                if stop_s.lower() == "trapped" and det.startswith("blood trap:"):
                    code_s = re.split(r"[:\s(]", det[11:].strip(), 1)[0] or "test_trapped"
                elif "assert failed" in det:
                    code_s = "assertion_failed"
                else:
                    code_s = "test_trapped" if stop_s.lower() == "trapped" else "test_failed"
                if not det:
                    det = f"test '{name_s}' {stop_s}" if name_s else f"test {stop_s}"
                diags.append({
                    "stage": "test", "severity": "error", "code": code_s,
                    "file": str(obs.get("file") or ""), "line": int(obs.get("line") or 0), "col": int(obs.get("col") or 0),
                    "symbol": name_s, "message": det, "hint": synthesize_fix_hint(code_s, det), "trap_rule": None,
                })
                snippets.append("")
        elif obj.get("ok") is False and "error" in obj:
            fmt = "blood_check_refusal"
            code_s = str(obj.get("error") or "check_refusal")
            msg_s = strip_ansi(str(obj.get("message") or "")) or code_s
            diags.append({
                "stage": "load", "severity": "error", "code": code_s,
                "file": "", "line": 0, "col": 0, "symbol": "",
                "message": msg_s, "hint": synthesize_fix_hint(code_s, msg_s), "trap_rule": None,
            })
            snippets.append("")
        elif obj.get("ok") is True:
            fmt = "blood_check_json"
        else:
            raise PreflightError("unrecognized Blood diagnostic JSON object")
    else:
        fmt, diags, snippets = parse_text_diagnostics(strip_ansi(raw_text), "check")

    for d, sn in zip(diags, snippets):
        if d["trap_rule"] is None and sn:
            d["trap_rule"] = match_snippet_trap(sn)

    errors = sum(1 for d in diags if d["severity"] == "error")
    warnings = sum(1 for d in diags if d["severity"] == "warning")
    ok = len(diags) == 0
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": ok,
        "exit_code": 0 if ok else 1,
        "source_format": fmt,
        "count": len(diags),
        "errors": errors,
        "warnings": warnings,
        "diagnostics": diags,
    }


def run_explain_raw(text: str, source: str | None) -> dict[str, Any]:
    norm = run_normalize_raw(text)
    source_findings: list[dict[str, Any]] = []
    if source is not None:
        tokens, lines, bcs = lex_source(source)
        scan_habits(tokens, lines, bcs, "input.blood", False, source_findings)
        scan_compat(tokens, lines, None, DEFAULT_TARGET_VERSION, "input.blood", source_findings)
        for d in norm["diagnostics"]:
            if d["trap_rule"] is None and d["line"] > 0:
                lidx = d["line"] - 1
                if 0 <= lidx < len(lines) and lines[lidx]:
                    d["trap_rule"] = match_snippet_trap(lines[lidx])
                if d["trap_rule"] is None:
                    for f in source_findings:
                        if f["stage"] == "habits" and f["line"] == d["line"]:
                            d["trap_rule"] = f["rule_id"]
                            break
    ok = len(norm["diagnostics"]) == 0 and len(source_findings) == 0
    return {
        "schema_version": SCHEMA_VERSION,
        "ok": ok,
        "exit_code": 0 if ok else 1,
        "source_format": norm["source_format"],
        "count": norm["count"],
        "errors": norm["errors"],
        "warnings": norm["warnings"],
        "diagnostics": norm["diagnostics"],
        "source_findings": source_findings,
    }


def validate_allowed_keys(obj: dict[str, Any], required: tuple[str, ...], allowed: frozenset[str]) -> None:
    if not isinstance(obj, dict):
        raise PreflightError("expected JSON object")
    for k in obj:
        if k not in allowed:
            raise PreflightError(f"unknown field: {k}")
    for rk in required:
        if rk not in obj or not isinstance(obj[rk], str):
            raise PreflightError(f"missing or invalid required field: {rk}")


def handle_session_line(line: str) -> dict[str, Any]:
    obj = parse_strict_json(line, MAX_SESSION_LINE_BYTES)
    allowed = frozenset({"op", "source", "manifest", "target_version", "file", "text", "raw"})
    validate_allowed_keys(obj, ("op",), allowed)
    op = obj["op"]
    if op == "ping":
        return {"ok": True, "exit_code": 0, "op": "ping", "schema_version": SCHEMA_VERSION}
    if op == "audit":
        src = obj.get("source")
        if not isinstance(src, str):
            raise PreflightError("missing required field: source")
        return run_audit(src, obj.get("manifest"), obj.get("target_version") or DEFAULT_TARGET_VERSION, obj.get("file") or "input.blood")
    if op == "compat":
        src = obj.get("source")
        if not isinstance(src, str):
            raise PreflightError("missing required field: source")
        return run_compat(src, obj.get("manifest"), obj.get("target_version") or DEFAULT_TARGET_VERSION, obj.get("file") or "input.blood")
    if op == "explain":
        txt = obj.get("text")
        if not isinstance(txt, str):
            raise PreflightError("missing required field: text")
        return run_explain_raw(txt, obj.get("source"))
    if op == "normalize":
        raw_t = obj.get("raw")
        if not isinstance(raw_t, str):
            raise PreflightError("missing required field: raw")
        return run_normalize_raw(raw_t)
    raise PreflightError(f"unknown session op: {op}")


def emit_json(obj: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(obj, separators=(",", ":"), ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> int:
    args = sys.argv[1:]
    if len(args) != 1:
        emit_json({"ok": False, "exit_code": 2, "error": "expected exactly 1 argument"})
        return 2
    subcmd = args[0]
    if subcmd == "--session":
        while True:
            line = sys.stdin.readline(MAX_SESSION_LINE_BYTES + 1)
            if not line:
                break
            if len(line.encode("utf-8")) > MAX_SESSION_LINE_BYTES:
                if not line.endswith("\n"):
                    while True:
                        chunk = sys.stdin.readline(65536)
                        if not chunk or chunk.endswith("\n"):
                            break
                emit_json({"ok": False, "exit_code": 2, "error": "session line exceeds 4 MiB limit"})
                continue
            if not line.strip():
                emit_json({"ok": False, "exit_code": 2, "error": "empty session request line"})
                continue
            try:
                res = handle_session_line(line)
                emit_json(res)
            except PreflightError as exc:
                emit_json({"ok": False, "exit_code": 2, "error": exc.msg})
        return 0

    if subcmd not in ("audit", "compat", "explain", "normalize"):
        emit_json({"ok": False, "exit_code": 2, "error": f"unknown subcommand: {subcmd}"})
        return 2

    raw_bytes = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
    if len(raw_bytes) > MAX_INPUT_BYTES:
        emit_json({"ok": False, "exit_code": 2, "error": "input exceeds 1 MiB limit"})
        return 2
    raw_text = raw_bytes.decode("utf-8", errors="strict")
    if not raw_text.strip():
        emit_json({"ok": False, "exit_code": 2, "error": "empty input on stdin"})
        return 2

    try:
        if subcmd in ("audit", "compat"):
            obj = parse_strict_json(raw_text)
            validate_allowed_keys(obj, ("source",), frozenset({"source", "manifest", "target_version", "file"}))
            fn = run_audit if subcmd == "audit" else run_compat
            res = fn(obj["source"], obj.get("manifest"), obj.get("target_version") or DEFAULT_TARGET_VERSION, obj.get("file") or "input.blood")
        elif subcmd == "normalize":
            st = raw_text.lstrip()
            if st.startswith("{"):
                obj = parse_strict_json(raw_text)
                if isinstance(obj, dict) and any(k in obj for k in ("diagnostics", "findings", "choices", "refusals")) or (isinstance(obj, dict) and "error" in obj and "ok" in obj):
                    res = run_normalize_raw(raw_text)
                else:
                    validate_allowed_keys(obj, ("raw",), frozenset({"raw"}))
                    res = run_normalize_raw(obj["raw"])
            else:
                res = run_normalize_raw(raw_text)
        else:  # explain
            st = raw_text.lstrip()
            if st.startswith("{"):
                obj = parse_strict_json(raw_text)
                if isinstance(obj, dict) and any(k in obj for k in ("diagnostics", "findings", "choices", "refusals")) or (isinstance(obj, dict) and "error" in obj and "ok" in obj):
                    res = run_explain_raw(raw_text, None)
                else:
                    validate_allowed_keys(obj, ("text",), frozenset({"text", "source"}))
                    res = run_explain_raw(obj["text"], obj.get("source"))
            else:
                res = run_explain_raw(raw_text, None)
        emit_json(res)
        return int(res["exit_code"])
    except PreflightError as exc:
        sys.stderr.write(f"blood-preflight error: {exc.msg}\n")
        emit_json({"ok": False, "exit_code": 2, "error": exc.msg})
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
