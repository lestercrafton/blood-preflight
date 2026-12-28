#!/usr/bin/env node
import fs from "node:fs";
import readline from "node:readline";

const SCHEMA_VERSION = "blood-preflight/v1";
const DEFAULT_TARGET_VERSION = "0.0.25";
const MAX_INPUT_BYTES = 1048576;
const MAX_SESSION_LINE_BYTES = 4194304;
const MAX_SNIPPET_BYTES = 120;

const RESERVED_TYPE_NAMES = new Set([
  "Self", "u8", "u16", "u32", "u64", "u128",
  "i8", "i16", "i32", "i64", "i128",
  "f32", "f64", "bool", "str", "usize", "isize",
]);

const SIMULATED_TEST_VARIANTS = new Set([
  "MemFs", "Capture", "CaptureControl", "Null", "Test", "TestControl",
  "Fixed", "FixedControl", "Empty", "Mock", "MockControl", "Mem",
  "InMemory", "Fake", "Stub", "Recording", "Replay",
]);

const ECOSYSTEM_PACKAGES = new Set([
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
]);

const CAP_NAMES = {
  Fs: ".Fs", Net: ".Net", Process: ".Process", Env: ".Env",
  Stdio: ".Stdio", Tty: ".Tty", Clock: ".Clock", Random: ".Random",
  Db: ".Db", Scheduler: ".Scheduler", Ffi: ".Ffi",
};

const NON_CAST_PREV_KWS = new Set([
  "let", "fn", "struct", "enum", "trait", "type", "const", "for", "in",
  "pub", "priv", "import", "from", "use", "mut", "move", "return", "if",
  "else", "while", "match", "loop", "test", "service", "layer", "bundle",
  "extern", "is",
]);

const FIX_HINTS = {
  syntax_error: "Check Blood syntax: use // comments (not /* */), omit trailing ';', use dot paths (not '::'), and parenthesize closures in control-flow headers.",
  untyped_literal: "Annotate or suffix ambiguous literals once (e.g., 0u64, 5i64, or let x: u64 = 5).",
  linear_not_consumed: "Consume every linear value along all control-flow paths before scope exit or '?' propagation.",
  use_after_move: "Value was already moved; call .clone() before moving, pass by read borrow, or reorder uses.",
  service_wiring: "Declare needed host services in 'fn ... needs { ... }' or provide layers at a root ('main' or 'test') via 'provide { ... } { ... }'.",
  cannot_mutate_immutable_borrow: "Mark the parameter 'mut' at both declaration and call site (e.g., fn f(mut x: T) and f(mut x)).",
  unhandled_failure: "Propagate with '?' and add the error type to 'fails { ... }', or handle it locally with 'try { ... } catch { ... }'.",
  unbound_name: "Check spelling and full dot path; enum variants require a leading dot (.Some(x), .None) and Blood has no 'import' statements.",
  dot_call: "Check receiver type and method name; Blood uses .len(), .push(), .starts_with(), and 'for x in xs' (no .iter()).",
  moved_read_param: "Read-borrowed parameters cannot be moved; change parameter to 'move x: T' or call x.clone().",
  region_escape_return: "Views or arena slices cannot escape their 'provide { std.mem.Arena }' block; copy into an owned value (.to_owned() or .clone()).",
  loop_arity_mismatch: "Pass every stateful 'loop (...)' binding to 'continue(...)' in exact declaration order.",
  infinite_loop_without_type: "Add a reachable 'break' or 'return' inside 'loop { ... }' (or provide an explicit diverging return type).",
  totality_violation: "Ensure trait/contract helper methods terminate without disallowed side effects.",
  missing_provider: "Add the missing service layer to 'provide { ... }' or declare it in 'needs { ... }' one level up.",
  ambiguous_provider: "Remove duplicate providers for the same service in the 'provide { ... }' block.",
  provider_cycle: "Break the circular dependency between service layer 'needs { ... }' clauses.",
  unused_local: "Remove the unused local variable or prefix its name with '_'.",
  workspace_refused: "Verify workspace.blood members/grants and package.blood manifests in the workspace root.",
  no_project: "Run inside a directory containing package.blood or workspace.blood.",
  SilentCatch: "Handle the error explicitly or return a typed fallback instead of silently swallowing it.",
  EmptyCatchSwallow: "Handle the error explicitly or return a typed fallback instead of silently swallowing it.",
  toolchain_pin: "Update 'toolchain' pin in package.blood/workspace.blood to >= 0.0.23 or run with the pinned Blood toolchain.",
  OLDEST_CHECKOUT_PIN: "Update 'toolchain' pin in package.blood/workspace.blood to >= 0.0.23 or run with the pinned Blood toolchain.",
  integer_overflow: "Use checked_add/checked_mul or saturating_add/saturating_sub, or annotate '@overflow(wrap)' if wrapping is intended.",
  bounds_check: "Check index < len before indexing, or use .get(i)? / .get_view(i).",
  assertion_failed: "Inspect the failing assertion or contract condition values.",
  test_failed: "Inspect the failing test detail or trap code and verify 'provide { ... }' simulated test layers.",
  test_trapped: "Inspect the failing test detail or trap code and verify 'provide { ... }' simulated test layers.",
  test_refusal: "Inspect the failing test detail or trap code and verify 'provide { ... }' simulated test layers.",
};

const ANSI_RE = /\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)/g;

class PreflightError extends Error {
  constructor(msg) {
    super(msg);
    this.msg = msg;
  }
}

function checkNoDuplicateJsonKeys(raw) {
  const n = raw.length;
  let i = 0;
  function skipWs() {
    while (i < n) {
      const c = raw.charCodeAt(i);
      if (c === 32 || c === 9 || c === 10 || c === 13) i++;
      else break;
    }
  }
  function parseStr() {
    const start = i;
    i++; // "
    while (i < n) {
      const c = raw.charCodeAt(i);
      if (c === 92) {
        i += 2;
      } else if (c === 34) {
        i++;
        return JSON.parse(raw.slice(start, i));
      } else {
        i++;
      }
    }
    throw new PreflightError("unterminated JSON string");
  }
  function scanVal(depth) {
    if (depth > 128) throw new PreflightError("JSON nesting depth exceeded");
    skipWs();
    if (i >= n) throw new PreflightError("unexpected end of JSON");
    const c = raw.charCodeAt(i);
    if (c === 123) { // {
      i++;
      skipWs();
      const seen = new Set();
      if (i < n && raw.charCodeAt(i) === 125) {
        i++;
        return;
      }
      while (i < n) {
        skipWs();
        if (raw.charCodeAt(i) !== 34) throw new PreflightError("expected string key");
        const k = parseStr();
        if (seen.has(k)) throw new PreflightError(`duplicate JSON key: ${k}`);
        seen.add(k);
        skipWs();
        if (raw.charCodeAt(i) !== 58) throw new PreflightError("expected ':'");
        i++;
        scanVal(depth + 1);
        skipWs();
        if (i < n && raw.charCodeAt(i) === 44) {
          i++;
        } else if (i < n && raw.charCodeAt(i) === 125) {
          i++;
          return;
        } else {
          throw new PreflightError("expected ',' or '}'");
        }
      }
      throw new PreflightError("unclosed object");
    } else if (c === 91) { // [
      i++;
      skipWs();
      if (i < n && raw.charCodeAt(i) === 93) {
        i++;
        return;
      }
      while (i < n) {
        scanVal(depth + 1);
        skipWs();
        if (i < n && raw.charCodeAt(i) === 44) {
          i++;
        } else if (i < n && raw.charCodeAt(i) === 93) {
          i++;
          return;
        } else {
          throw new PreflightError("expected ',' or ']'");
        }
      }
      throw new PreflightError("unclosed array");
    } else if (c === 34) {
      parseStr();
    } else {
      while (i < n) {
        const ch = raw.charCodeAt(i);
        if (ch === 44 || ch === 125 || ch === 93 || ch === 32 || ch === 9 || ch === 10 || ch === 13) break;
        i++;
      }
    }
  }
  scanVal(0);
}

function parseStrictJson(raw, maxBytes = MAX_INPUT_BYTES) {
  const blen = Buffer.byteLength(raw, "utf8");
  if (blen > maxBytes) {
    throw new PreflightError(`payload size ${blen} bytes exceeds limit ${maxBytes} bytes`);
  }
  if (!raw.trim()) throw new PreflightError("empty JSON input");
  let parsed;
  try {
    parsed = JSON.parse(raw);
  } catch (err) {
    throw new PreflightError(`invalid JSON: ${err.message}`);
  }
  checkNoDuplicateJsonKeys(raw);
  return parsed;
}

function truncateSnippet(s) {
  const t = s.trim();
  const buf = Buffer.from(t, "utf8");
  if (buf.length <= MAX_SNIPPET_BYTES) return t;
  return buf.subarray(0, MAX_SNIPPET_BYTES).toString("utf8").replace(/\uFFFD+$/, "");
}

function stripAnsi(s) {
  if (!s.includes("\x1b")) return s;
  return s.replace(ANSI_RE, "");
}

function isIdentStart(code) {
  return (code >= 65 && code <= 90) || (code >= 97 && code <= 122) || code === 95;
}
function isDigit(code) {
  return code >= 48 && code <= 57;
}
function isIdentCont(code) {
  return isIdentStart(code) || isDigit(code);
}

function lexSource(src) {
  const n = src.length;
  const tokens = [];
  const lines = src.length === 0 ? [] : src.split(/\r?\n/);
  const blockComments = [];
  let i = 0;
  let line = 1;
  let col = 1;
  let lineIdx = 0;
  let bd = 0;
  let pd = 0;
  let kd = 0;

  while (i < n) {
    const c = src.charCodeAt(i);
    if (c === 10) {
      i++;
      line++;
      col = 1;
      lineIdx++;
      continue;
    }
    if (c === 13) {
      i++;
      continue;
    }
    if (c === 32 || c === 9) {
      i++;
      col++;
      continue;
    }
    // // line comment
    if (c === 47 && i + 1 < n && src.charCodeAt(i + 1) === 47) {
      const nl = src.indexOf("\n", i + 2);
      if (nl === -1) break;
      i = nl;
      continue;
    }
    // /* block comment */
    if (c === 47 && i + 1 < n && src.charCodeAt(i + 1) === 42) {
      const bcLine = line;
      const bcCol = col;
      const bcLidx = lineIdx;
      i += 2;
      col += 2;
      while (i < n) {
        const ch = src.charCodeAt(i);
        if (ch === 42 && i + 1 < n && src.charCodeAt(i + 1) === 47) {
          i += 2;
          col += 2;
          break;
        }
        if (ch === 10) {
          i++;
          line++;
          col = 1;
          lineIdx++;
        } else if (ch === 13) {
          i++;
        } else {
          i++;
          col++;
        }
      }
      blockComments.push({ line: bcLine, col: bcCol, line_idx: bcLidx });
      continue;
    }
    // """..."""
    if (c === 34 && i + 2 < n && src.charCodeAt(i + 1) === 34 && src.charCodeAt(i + 2) === 34) {
      const tokLine = line, tokCol = col, tokLidx = lineIdx, start = i;
      i += 3;
      col += 3;
      while (i < n) {
        const ch = src.charCodeAt(i);
        if (ch === 92 && i + 1 < n) {
          if (src.charCodeAt(i + 1) === 10) {
            i += 2; line++; col = 1; lineIdx++;
          } else {
            i += 2; col += 2;
          }
        } else if (ch === 34 && i + 2 < n && src.charCodeAt(i + 1) === 34 && src.charCodeAt(i + 2) === 34) {
          i += 3; col += 3; break;
        } else if (ch === 10) {
          i++; line++; col = 1; lineIdx++;
        } else if (ch === 13) {
          i++;
        } else {
          i++; col++;
        }
      }
      tokens.push({ kind: "StrLit", text: src.slice(start, i), line: tokLine, col: tokCol, line_idx: tokLidx, bd, pd, kd });
      continue;
    }
    // r"..." / r#"..."# / br"..." / br#"..."#
    let rawPref = 0;
    if (c === 114) rawPref = 1;
    else if (c === 98 && i + 1 < n && src.charCodeAt(i + 1) === 114) rawPref = 2;
    if (rawPref > 0) {
      let p = i + rawPref;
      let hashes = 0;
      while (p < n && src.charCodeAt(p) === 35) {
        hashes++;
        p++;
      }
      if (p < n && src.charCodeAt(p) === 34) {
        const tokLine = line, tokCol = col, tokLidx = lineIdx, start = i;
        i = p + 1;
        col += rawPref + hashes + 1;
        const closeSeq = '"' + "#".repeat(hashes);
        while (i < n) {
          if (src.startsWith(closeSeq, i)) {
            i += closeSeq.length;
            col += closeSeq.length;
            break;
          }
          const ch = src.charCodeAt(i);
          if (ch === 10) {
            i++; line++; col = 1; lineIdx++;
          } else if (ch === 13) {
            i++;
          } else {
            i++; col++;
          }
        }
        tokens.push({ kind: "StrLit", text: src.slice(start, i), line: tokLine, col: tokCol, line_idx: tokLidx, bd, pd, kd });
        continue;
      }
    }
    // "..." or b"..."
    if (c === 34 || (c === 98 && i + 1 < n && src.charCodeAt(i + 1) === 34)) {
      const tokLine = line, tokCol = col, tokLidx = lineIdx, start = i;
      const adv = c === 98 ? 2 : 1;
      i += adv;
      col += adv;
      while (i < n) {
        const ch = src.charCodeAt(i);
        if (ch === 92 && i + 1 < n) {
          if (src.charCodeAt(i + 1) === 10) {
            i += 2; line++; col = 1; lineIdx++;
          } else {
            i += 2; col += 2;
          }
        } else if (ch === 34) {
          i++; col++; break;
        } else if (ch === 10) {
          i++; line++; col = 1; lineIdx++;
        } else if (ch === 13) {
          i++;
        } else {
          i++; col++;
        }
      }
      tokens.push({ kind: "StrLit", text: src.slice(start, i), line: tokLine, col: tokCol, line_idx: tokLidx, bd, pd, kd });
      continue;
    }
    // '...' or b'...'
    if (c === 39 || (c === 98 && i + 1 < n && src.charCodeAt(i + 1) === 39)) {
      const qp = c === 98 ? i + 1 : i;
      if (qp + 1 < n && src.charCodeAt(qp + 1) !== 39 && src.charCodeAt(qp + 1) !== 10 && src.charCodeAt(qp + 1) !== 13) {
        if (src.charCodeAt(qp + 1) === 92) {
          const endQ = src.indexOf("'", qp + 2);
          if (endQ !== -1 && endQ < qp + 15 && !src.slice(qp, endQ).includes("\n")) {
            const endPos = endQ + 1;
            tokens.push({ kind: "CharLit", text: src.slice(i, endPos), line, col, line_idx: lineIdx, bd, pd, kd });
            col += endPos - i;
            i = endPos;
            continue;
          }
        } else if (qp + 2 < n && src.charCodeAt(qp + 2) === 39) {
          const endPos = qp + 3;
          tokens.push({ kind: "CharLit", text: src.slice(i, endPos), line, col, line_idx: lineIdx, bd, pd, kd });
          col += endPos - i;
          i = endPos;
          continue;
        }
      }
    }
    // r#ident
    if (c === 114 && i + 2 < n && src.charCodeAt(i + 1) === 35 && isIdentStart(src.charCodeAt(i + 2))) {
      const start = i;
      let j = i + 3;
      while (j < n && isIdentCont(src.charCodeAt(j))) j++;
      tokens.push({ kind: "Ident", text: src.slice(start, j), line, col, line_idx: lineIdx, bd, pd, kd });
      col += j - i;
      i = j;
      continue;
    }
    // Ident
    if (isIdentStart(c)) {
      const start = i;
      let j = i + 1;
      while (j < n && isIdentCont(src.charCodeAt(j))) j++;
      tokens.push({ kind: "Ident", text: src.slice(start, j), line, col, line_idx: lineIdx, bd, pd, kd });
      col += j - i;
      i = j;
      continue;
    }
    // Number
    if (isDigit(c)) {
      const start = i;
      let j = i + 1;
      while (j < n) {
        const ch = src.charCodeAt(j);
        if (isIdentCont(ch)) j++;
        else if (ch === 46 && j + 1 < n && isDigit(src.charCodeAt(j + 1))) j++;
        else if ((ch === 43 || ch === 45) && (src.charCodeAt(j - 1) === 101 || src.charCodeAt(j - 1) === 69)) j++;
        else break;
      }
      tokens.push({ kind: "Number", text: src.slice(start, j), line, col, line_idx: lineIdx, bd, pd, kd });
      col += j - i;
      i = j;
      continue;
    }

    const tokLine = line, tokCol = col, tokLidx = lineIdx;
    let tBd = bd, tPd = pd, tKd = kd;
    let w = 1;
    let kind = "Other";
    if (c === 40) { kind = "LParen"; pd++; }
    else if (c === 41) { pd = Math.max(0, pd - 1); tPd = pd; kind = "RParen"; }
    else if (c === 123) { kind = "LBrace"; bd++; }
    else if (c === 125) { bd = Math.max(0, bd - 1); tBd = bd; kind = "RBrace"; }
    else if (c === 91) { kind = "LBracket"; kd++; }
    else if (c === 93) { kd = Math.max(0, kd - 1); tKd = kd; kind = "RBracket"; }
    else if (c === 46) {
      if (src.startsWith("..=", i)) { kind = "DotDotEq"; w = 3; }
      else if (src.startsWith("..", i)) { kind = "DotDot"; w = 2; }
      else kind = "Dot";
    }
    else if (c === 44) kind = "Comma";
    else if (c === 58) {
      if (src.startsWith("::", i)) { kind = "ColonColon"; w = 2; }
      else kind = "Colon";
    }
    else if (c === 59) kind = "Semi";
    else if (c === 64) kind = "At";
    else if (c === 33) {
      if (src.startsWith("!==", i)) { kind = "BangEqEq"; w = 3; }
      else if (src.startsWith("!=", i)) { kind = "BangEq"; w = 2; }
      else kind = "Bang";
    }
    else if (c === 42) {
      if (src.startsWith("**", i)) { kind = "StarStar"; w = 2; }
      else kind = "Star";
    }
    else if (c === 61) {
      if (src.startsWith("===", i)) { kind = "EqEqEq"; w = 3; }
      else if (src.startsWith("==", i)) { kind = "EqEq"; w = 2; }
      else if (src.startsWith("=>", i)) { kind = "FatArrow"; w = 2; }
      else kind = "Eq";
    }
    else if (c === 43) kind = "Plus";
    else if (c === 45) {
      if (src.startsWith("->", i)) { kind = "Arrow"; w = 2; }
      else kind = "Minus";
    }
    else if (c === 60) {
      if (src.startsWith("<=", i)) { kind = "Le"; w = 2; }
      else if (src.startsWith("<<", i)) { kind = "Shl"; w = 2; }
      else kind = "Lt";
    }
    else if (c === 62) {
      if (src.startsWith(">=", i)) { kind = "Ge"; w = 2; }
      else if (src.startsWith(">>", i)) { kind = "Shr"; w = 2; }
      else kind = "Gt";
    }
    else if (c === 124) {
      if (src.startsWith("||", i)) { kind = "PipePipe"; w = 2; }
      else kind = "Pipe";
    }
    else if (c === 38) {
      if (src.startsWith("&&", i)) { kind = "AmpAmp"; w = 2; }
      else kind = "Amp";
    }
    tokens.push({ kind, text: src.slice(i, i + w), line: tokLine, col: tokCol, line_idx: tokLidx, bd: tBd, pd: tPd, kd: tKd });
    i += w;
    col += w;
  }
  return { tokens, lines, blockComments };
}

function lineSnip(lines, lidx, fallback = "") {
  if (lidx >= 0 && lidx < lines.length) return truncateSnippet(lines[lidx]);
  return truncateSnippet(fallback);
}

function makeFinding(rule_id, stage, severity, file, line, col, snippet, message, hint) {
  return {
    rule_id, stage, severity, file, line, col,
    snippet: truncateSnippet(snippet), message, hint,
  };
}

function isManifestSource(tokens, fileName) {
  if (fileName.endsWith("package.blood") || fileName.endsWith("workspace.blood")) return true;
  return tokens.length >= 2 && tokens[0].kind === "Ident" && (tokens[0].text === "Package" || tokens[0].text === "Workspace") && tokens[1].kind === "LBrace";
}

function isStringTypeTrigger(tokens, i) {
  const n = tokens.length;
  if (i > 0) {
    const prev = tokens[i - 1];
    if (["Colon", "Arrow", "Lt", "Comma", "LBracket", "LParen", "Eq"].includes(prev.kind)) return true;
    if (prev.kind === "Ident" && (prev.text === "for" || prev.text === "impl")) return true;
  }
  if (i + 1 < n) {
    const nxt = tokens[i + 1];
    if (["LParen", "LBrace", "ColonColon", "Gt"].includes(nxt.kind)) return true;
    if (nxt.kind === "Dot" && i + 2 < n) {
      const mem = tokens[i + 2];
      if (mem.kind === "Ident" && ["new", "from", "with_capacity", "from_utf8"].includes(mem.text)) return true;
    }
  }
  return false;
}

function isBareCtorPatternPos(tokens, ctorIdx) {
  const tok = tokens[ctorIdx];
  const bd = tok.bd, pd = tok.pd;
  let k = ctorIdx;
  let crossedEq = false;
  while (k > 0) {
    k--;
    const prev = tokens[k];
    if (prev.bd < bd) break;
    if (prev.bd === bd && prev.pd <= pd) {
      if (["Semi", "LBrace", "RBrace", "FatArrow"].includes(prev.kind)) break;
      if (prev.kind === "Eq") { crossedEq = true; break; }
      if (prev.kind === "Ident") {
        if (prev.text === "is") return true;
        if (prev.text === "let" && !crossedEq) return true;
        if (prev.text === "return" || prev.text === "else") break;
      }
    }
  }
  const n = tokens.length;
  const lpIdx = ctorIdx + 1;
  if (lpIdx >= n || tokens[lpIdx].kind !== "LParen") return false;
  const innerPd = tokens[lpIdx].pd;
  let p = lpIdx + 1;
  while (p < n) {
    if (tokens[p].kind === "RParen" && tokens[p].pd === innerPd) {
      p++;
      break;
    }
    p++;
  }
  while (p < n) {
    const t = tokens[p];
    if (t.bd < bd || t.pd < pd) break;
    if (t.bd === bd && t.pd === pd) {
      if (t.kind === "FatArrow") return true;
      if (["Semi", "Comma", "RBrace", "Eq", "LBrace"].includes(t.kind)) return false;
    }
    p++;
  }
  return false;
}

function classifyLBraceKind(tokens, lbIdx, parentKind) {
  const lb = tokens[lbIdx];
  const bd = lb.bd;
  let sawExec = false, sawDecl = false;
  let k = lbIdx;
  while (k > 0) {
    k--;
    const t = tokens[k];
    if (t.bd < bd) break;
    if (t.bd === bd) {
      if (["LBrace", "RBrace", "Semi", "FatArrow"].includes(t.kind)) break;
      if (t.kind === "Ident" && t.pd === lb.pd) {
        if (["fn", "test", "impl", "layer"].includes(t.text)) sawExec = true;
        else if (["service", "trait", "extern", "struct", "enum", "bundle", "Package", "Workspace"].includes(t.text)) sawDecl = true;
      }
    }
  }
  if (sawExec) return 1;
  if (sawDecl) return 0;
  return bd === 0 ? 0 : parentKind;
}

function isEnumLBrace(tokens, lbIdx) {
  const lb = tokens[lbIdx];
  const bd = lb.bd;
  let k = lbIdx;
  while (k > 0) {
    k--;
    const t = tokens[k];
    if (t.bd < bd) break;
    if (t.bd === bd) {
      if (["LBrace", "RBrace", "Semi"].includes(t.kind)) break;
      if (t.kind === "Ident") {
        if (t.text === "enum") return true;
        if (["fn", "struct", "impl", "match"].includes(t.text)) return false;
      }
    }
  }
  return false;
}

function lineHas(tokens, startIdx, line, pred) {
  for (let k = startIdx; k < tokens.length && tokens[k].line === line; k++) {
    if (pred(tokens[k])) return true;
  }
  return false;
}

function lineStartsWithImportOrFrom(tokens, idx) {
  const tl = tokens[idx].line;
  let k = idx;
  while (k > 0 && tokens[k - 1].line === tl) k--;
  return tokens[k].kind === "Ident" && (tokens[k].text === "import" || tokens[k].text === "from");
}

function scanHabits(tokens, lines, bcs, fileName, isSnippet, findings) {
  const isManifest = isSnippet ? false : isManifestSource(tokens, fileName);
  for (const bc of bcs) {
    findings.push(makeFinding(
      "TRAP_BLOCK_COMMENT", "habits", "error", fileName, bc.line, bc.col,
      lineSnip(lines, bc.line_idx),
      "Block comment '/* ... */' is not supported in Blood",
      "Blood only supports '//' and '///' comments (no '/* */' block comments)."
    ));
  }

  const n = tokens.length;
  let hasNamespace = false;
  const braceExecStack = [];
  const enumDepthStack = [];
  let inAttr = false;
  let attrPd = 0;
  let justFinishedAttr = false;

  for (let i = 0; i < n; i++) {
    const tok = tokens[i];
    const prevAfterAttr = justFinishedAttr;
    justFinishedAttr = false;
    if (inAttr) {
      if (tok.kind === "RParen" && tok.pd === attrPd) {
        inAttr = false;
        justFinishedAttr = true;
      } else if (tok.pd === 0 && tok.kind === "Ident") {
        if (i + 1 >= n || (tokens[i + 1].kind !== "LParen" && tokens[i + 1].kind !== "Dot")) {
          inAttr = false;
          justFinishedAttr = true;
        }
      }
    } else if (tok.bd === 0 && tok.pd === 0 && tok.kd === 0 && tok.kind === "At") {
      inAttr = true;
      attrPd = tok.pd;
      continue;
    }

    if (tok.kind === "LBrace") {
      const parentExec = braceExecStack.length > 0 ? braceExecStack[braceExecStack.length - 1] : 0;
      braceExecStack.push(classifyLBraceKind(tokens, i, parentExec));
      enumDepthStack.push(isEnumLBrace(tokens, i) ? 1 : 0);
    } else if (tok.kind === "RBrace") {
      if (braceExecStack.length > 0) braceExecStack.pop();
      if (enumDepthStack.length > 0) enumDepthStack.pop();
    }

    if (tok.bd === 0 && tok.kind === "Ident" && tok.text === "namespace") {
      if (i + 1 < n && tokens[i + 1].kind === "Ident") hasNamespace = true;
    }

    if (tok.kind === "StarStar") {
      findings.push(makeFinding("TRAP_POW_OP", "habits", "error", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx, tok.text), "Exponentiation operator '**' does not exist in Blood", "Blood has no '**' operator; use repeated multiplication or std.math helpers."));
      continue;
    }
    if (tok.kind === "EqEqEq" || tok.kind === "BangEqEq") {
      findings.push(makeFinding("TRAP_TRIPLE_EQ", "habits", "error", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx, tok.text), "Strict equality operator '===' / '!==' does not exist in Blood", "Blood has no '===' / '!=='; use '==' or '!=' (via std.Eq)."));
      continue;
    }
    if (tok.kind === "ColonColon") {
      findings.push(makeFinding("TRAP_RUST_PATH_SEP", "habits", "error", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx, tok.text), "Rust path separator '::' is invalid in Blood", "Blood uses dot paths ('std.Vec', 'Option.Some(x)'), never '::'."));
      continue;
    }
    if (tok.kind === "Dot" && i + 2 < n) {
      const mem = tokens[i + 1], lp = tokens[i + 2];
      if (mem.kind === "Ident" && lp.kind === "LParen") {
        if (mem.text === "startsWith" || mem.text === "endsWith") {
          findings.push(makeFinding("TRAP_CAMEL_STARTS_ENDS_WITH", "habits", "error", fileName, mem.line, mem.col, lineSnip(lines, mem.line_idx, mem.text), "CamelCase string method '.startsWith'/'.endsWith' does not exist in Blood", "Use snake_case '.starts_with(prefix)' or '.ends_with(suffix)'."));
          continue;
        }
        if (mem.text === "iter" || mem.text === "into_iter" || mem.text === "iter_mut") {
          findings.push(makeFinding("TRAP_ITER_METHOD", "habits", "error", fileName, mem.line, mem.col, lineSnip(lines, mem.line_idx, mem.text), "Rust iterator method '.iter()' / '.into_iter()' / '.iter_mut()' does not exist in Blood", "Blood Vec/Map have no .iter(); use 'for x in xs', 'for x in mut xs', 'for x in move xs', .map, .filter, .fold, or .for_each."));
          continue;
        }
      }
    }
    if (tok.kind === "Semi" && tok.kd === 0) {
      const inExec = braceExecStack.length > 0 && braceExecStack[braceExecStack.length - 1] === 1;
      if (inExec) {
        const isTrailing = i + 1 >= n || tokens[i + 1].line !== tok.line || tokens[i + 1].kind === "RBrace";
        if (isTrailing) {
          findings.push(makeFinding("TRAP_SEMICOLON_STMT", "habits", "error", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx, tok.text), "Trailing ';' on statement inside Blood body", "Blood omits ';' at statement ends."));
        }
      }
      continue;
    }

    if (tok.kind !== "Ident") continue;

    if (tok.text === "async" && i + 1 < n && tokens[i + 1].kind === "Ident" && tokens[i + 1].text === "fn") {
      findings.push(makeFinding("TRAP_ASYNC_FN", "habits", "error", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx, tok.text), "'async fn' is not supported in Blood", "Blood has no async fn/await; use std.tasks, fork, and Channel/Sink."));
      continue;
    }
    if (tok.text === "await") {
      const prevIsFn = i > 0 && tokens[i - 1].kind === "Ident" && tokens[i - 1].text === "fn";
      const nextIsColon = i + 1 < n && tokens[i + 1].kind === "Colon";
      if (!prevIsFn && !nextIsColon) {
        findings.push(makeFinding("TRAP_ASYNC_FN", "habits", "error", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx, tok.text), "'await' keyword is not supported in Blood", "Blood has no async fn/await; use std.tasks, fork, and Channel/Sink."));
        continue;
      }
    }
    if (tok.text === "JSON" && i + 2 < n && tokens[i + 1].kind === "Dot" && tokens[i + 2].kind === "Ident" && (tokens[i + 2].text === "stringify" || tokens[i + 2].text === "parse")) {
      findings.push(makeFinding("TRAP_JSON_JS_API", "habits", "error", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx, tok.text), "JavaScript 'JSON.stringify' / 'JSON.parse' API does not exist in Blood", "Use std.json.encode(val), std.json.decode<T>(s), or std.json.Cursor.new(bytes)."));
      continue;
    }
    if (tok.text === "String" || tok.text === "Substring") {
      const prevIsDot = i > 0 && tokens[i - 1].kind === "Dot";
      const inEnumV = enumDepthStack.length > 0 && enumDepthStack[enumDepthStack.length - 1] === 1 && tok.pd === 0 && tok.kd === 0 && i > 0 && (tokens[i - 1].kind === "LBrace" || tokens[i - 1].kind === "Comma");
      if (!prevIsDot && !inEnumV && isStringTypeTrigger(tokens, i)) {
        findings.push(makeFinding("TRAP_STRING_TYPE", "habits", "error", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx, tok.text), "Blood has no 'String' or 'Substring' type", "Blood has no String/Substring; use str (24B owned UTF-8), view str, or std.bytes.Bytes."));
        continue;
      }
    }

    const isLineStart = i === 0 || tokens[i - 1].line !== tok.line;
    if (isLineStart && i + 1 < n) {
      const nxt = tokens[i + 1];
      if (tok.text === "import" && ["Ident", "StrLit", "LBrace", "Star"].includes(nxt.kind)) {
        findings.push(makeFinding("TRAP_IMPORT_FROM", "habits", "error", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx, tok.text), "'import' statements do not exist in Blood", "Blood has no import/use; declare namespace and use full dot paths (std.text.trim) or @prelude names."));
        continue;
      }
      if (tok.text === "from" && (nxt.kind === "Ident" || nxt.kind === "Dot") && lineHas(tokens, i + 1, tok.line, (t) => t.kind === "Ident" && t.text === "import")) {
        findings.push(makeFinding("TRAP_IMPORT_FROM", "habits", "error", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx, tok.text), "'from ... import' statements do not exist in Blood", "Blood has no import/use; declare namespace and use full dot paths (std.text.trim) or @prelude names."));
        continue;
      }
      if (tok.text === "use" && ["Ident", "LBrace", "Star"].includes(nxt.kind)) {
        const hasCc = lineHas(tokens, i + 1, tok.line, (t) => t.kind === "ColonColon");
        const topSemi = tok.bd === 0 && lineHas(tokens, i + 1, tok.line, (t) => t.kind === "Semi");
        if (hasCc || topSemi) {
          findings.push(makeFinding("TRAP_IMPORT_FROM", "habits", "error", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx, tok.text), "'use' import statements do not exist in Blood", "Blood has no import/use; declare namespace and use full dot paths (std.text.trim) or @prelude names."));
          continue;
        }
      }
      if (tok.text === "pub" && nxt.kind === "Ident" && nxt.text === "use" && i + 2 < n && (tokens[i + 2].kind === "Ident" || tokens[i + 2].kind === "LBrace")) {
        if (lineHas(tokens, i + 2, tok.line, (t) => t.kind === "ColonColon")) {
          findings.push(makeFinding("TRAP_IMPORT_FROM", "habits", "error", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx, tok.text), "'pub use' import statements do not exist in Blood", "Blood has no import/use; declare namespace and use full dot paths (std.text.trim) or @prelude names."));
          continue;
        }
      }
    }

    if (tok.text === "as" && i > 0 && i + 1 < n) {
      const prev = tokens[i - 1], nxt = tokens[i + 1];
      const prevExpr = ["Number", "StrLit", "CharLit", "RParen", "RBracket", "RBrace"].includes(prev.kind) || (prev.kind === "Ident" && !NON_CAST_PREV_KWS.has(prev.text));
      if (prev.kind !== "Dot" && prevExpr && ["Ident", "Star", "LBracket"].includes(nxt.kind) && !lineStartsWithImportOrFrom(tokens, i)) {
        findings.push(makeFinding("TRAP_AS_CAST", "habits", "error", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx, tok.text), "'as' cast operator does not exist in Blood", "Blood has no 'as' cast operator; use .to_u64(), .to_i64(), .to_u8(), .to_f64(), etc."));
        continue;
      }
    }

    if (tok.text === "let" && i + 1 < n && tokens[i + 1].kind === "Ident" && tokens[i + 1].text === "mut") {
      findings.push(makeFinding("TRAP_LET_MUT", "habits", "error", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx, tok.text), "'let mut' is invalid in Blood", "In Blood 'let' locals are already reassignable (let x = ...); 'mut' is only for borrows (fn f(mut x: T), f(mut x), for x in mut xs)."));
      continue;
    }

    if (["println", "eprintln", "format", "vec"].includes(tok.text) && i + 1 < n && tokens[i + 1].kind === "Bang") {
      findings.push(makeFinding("TRAP_PRINTLN_MACRO", "habits", "error", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx, tok.text), "Rust-style '!' macro is not valid in Blood", "Blood has no '!' macros; use std.sys.Stdio.eprintln(s) / write_out(s)?, \"$x\" string interpolation, or Vec.new()."));
      continue;
    }

    if (tok.text === "std" && i + 2 < n && (tokens[i + 1].kind === "Dot" || tokens[i + 1].kind === "ColonColon") && tokens[i + 2].kind === "Ident" && tokens[i + 2].text === "collections") {
      if (i === 0 || tokens[i - 1].kind !== "Dot") {
        findings.push(makeFinding("TRAP_STD_COLLECTIONS", "habits", "error", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx, tok.text), "'std.collections' module does not exist in Blood", "Blood has no std.collections; Vec, Map, Set are in @prelude, and std.OrderedMap/std.VecDeque/std.SecureMap are directly in std.*."));
        continue;
      }
    }

    if (["Some", "Ok", "Err"].includes(tok.text) && i + 1 < n && tokens[i + 1].kind === "LParen") {
      const prevDc = i > 0 && (tokens[i - 1].kind === "Dot" || tokens[i - 1].kind === "ColonColon");
      const prevFn = i > 0 && tokens[i - 1].kind === "Ident" && tokens[i - 1].text === "fn";
      const inEnumV = enumDepthStack.length > 0 && enumDepthStack[enumDepthStack.length - 1] === 1 && tok.pd === 0 && tok.kd === 0 && i > 0 && (tokens[i - 1].kind === "LBrace" || tokens[i - 1].kind === "Comma");
      if (!prevDc && !prevFn && !inEnumV && !isBareCtorPatternPos(tokens, i)) {
        findings.push(makeFinding("TRAP_BARE_SOME_OK", "habits", "error", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx, tok.text), "Bare enum constructor 'Some(...)' / 'Ok(...)' / 'Err(...)' without leading dot", "Blood enum constructors require leading dot .Some(x) / .Ok(v) / .Err(e) or Option.Some(x) / Result.Ok(v)."));
        continue;
      }
    }

    if (!isSnippet && !isManifest && tok.bd === 0 && tok.pd === 0 && tok.kd === 0) {
      const isDecl = ["fn", "struct", "enum", "trait", "type", "const"].includes(tok.text);
      const isLin = tok.text === "linear" && i + 1 < n && tokens[i + 1].kind === "Ident" && (tokens[i + 1].text === "struct" || tokens[i + 1].text === "enum");
      const prevLin = i > 0 && tokens[i - 1].kind === "Ident" && tokens[i - 1].text === "linear";
      if ((isDecl && !prevLin) || isLin) {
        let hasVis = false;
        if (i > 0) {
          const prev = tokens[i - 1];
          if (prev.kind === "Ident" && ["pub", "priv", "extern"].includes(prev.text)) hasVis = true;
          else if (prev.kind === "StrLit" && i >= 2 && tokens[i - 2].kind === "Ident" && tokens[i - 2].text === "extern") hasVis = true;
        }
        const topStart = i === 0 || prevAfterAttr || tokens[i - 1].kind === "RBrace" ||
          (tokens[i].line !== tokens[i - 1].line && !["Arrow", "Colon", "Eq", "Comma", "Plus", "Pipe", "Lt"].includes(tokens[i - 1].kind) && !(tokens[i - 1].kind === "Ident" && tokens[i - 1].text === "where"));
        if (!hasVis && topStart) {
          findings.push(makeFinding("TRAP_MISSING_VISIBILITY", "habits", "warning", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx, tok.text), "Top-level declaration lacks explicit 'pub' or 'priv' visibility", "Prefix top-level declarations with explicit 'pub' or 'priv' for 0.0.25 compatibility."));
        }
      }
    }
  }

  if (!isSnippet && !isManifest && !hasNamespace) {
    findings.push(makeFinding("TRAP_MISSING_NAMESPACE", "habits", "error", fileName, 1, 1, lineSnip(lines, 0), "Blood source file lacks top-level 'namespace' declaration", "Add 'namespace <pkg>' (e.g., 'namespace core') at the top of the file."));
  }
}

function parseSemverTriple(v) {
  if (!v) return null;
  const base = v.split("-", 1)[0].split("+", 1)[0];
  const parts = base.split(".");
  if (parts.length !== 3 || parts.some((p) => !/^\d+$/.test(p))) return null;
  return parts.map((p) => Number(p));
}

function unquoteStr(s) {
  if (s.startsWith('"""') && s.endsWith('"""') && s.length >= 6) return s.slice(3, -3);
  if (s.length >= 2 && s[0] === '"' && s[s.length - 1] === '"') {
    return s.slice(1, -1).replace(/\\n/g, "\n").replace(/\\r/g, "\r").replace(/\\t/g, "\t").replace(/\\"/g, '"').replace(/\\\\/g, "\\");
  }
  return s;
}

function isFsPathAt(tokens, pos) {
  const n = tokens.length;
  if (pos >= n || tokens[pos].kind !== "Ident") return false;
  if (tokens[pos].text === "Fs") return true;
  return pos + 4 < n && tokens[pos].text === "std" && tokens[pos + 1].kind === "Dot" &&
    tokens[pos + 2].text === "sys" && tokens[pos + 3].kind === "Dot" && tokens[pos + 4].text === "Fs";
}

function scanCompat(tokens, lines, manifest, targetVersion, fileName, findings) {
  const tv = targetVersion || DEFAULT_TARGET_VERSION;
  const tvTri = parseSemverTriple(tv);
  const ge23 = tvTri === null ? true : (tvTri[0] > 0 || tvTri[1] > 0 || tvTri[2] >= 23);
  if (ge23 && manifest) {
    const mlex = lexSource(manifest);
    const mtoks = mlex.tokens, mlines = mlex.lines;
    for (let i = 0; i + 2 < mtoks.length; i++) {
      const t0 = mtoks[i], t1 = mtoks[i + 1], t2 = mtoks[i + 2];
      if (t0.kind === "Ident" && t0.text === "toolchain" && t1.kind === "Colon" && t2.kind === "StrLit") {
        const ver = unquoteStr(t2.text);
        const tri = parseSemverTriple(ver);
        if (tri !== null && tri[0] === 0 && tri[1] === 0 && tri[2] < 23) {
          findings.push(makeFinding("COMPAT_OLD_TOOLCHAIN_PIN", "compat", "error", "package.blood", t0.line, t0.col, lineSnip(mlines, t0.line_idx), `Manifest toolchain pin '${ver}' is rejected by Blood 0.0.25 (OLDEST_CHECKOUT_PIN >= 0.0.23)`, "Update toolchain pin for 0.0.25 (OLDEST_CHECKOUT_PIN rejects < 0.0.23 pins); run 'blood toolchain use 0.0.25' when upgrading."));
        }
      }
    }
  }

  const n = tokens.length;
  const forStack = [];
  const oneLits = new Set(["1", "1u64", "1i64", "1u32", "1i32", "1usize", "1isize", "1u16", "1u8"]);
  let i = 0;
  while (i < n) {
    const tok = tokens[i];
    if (tok.kind === "RBrace") {
      while (forStack.length > 0 && forStack[forStack.length - 1][1] === tok.bd) forStack.pop();
      i++;
      continue;
    }
    if (tok.kind === "Dot" && i + 2 < n && tokens[i + 1].kind === "Ident" && tokens[i + 1].text === "with_try" && tokens[i + 2].kind === "LParen") {
      const mem = tokens[i + 1];
      findings.push(makeFinding("COMPAT_MUTEX_WITH_TRY_REMOVED", "compat", "error", fileName, mem.line, mem.col, lineSnip(lines, mem.line_idx), "'.with_try(...)' was removed after Blood 0.0.21", "with_try was removed; use Mutex.with/try_with or Shared.with_mutex/try_with_mutex with an inline fallible closure (fails E)."));
      i += 3;
      continue;
    }
    if (tok.kind !== "Ident") { i++; continue; }

    if (["struct", "enum", "type"].includes(tok.text) && (i === 0 || tokens[i - 1].kind !== "Dot") && i + 1 < n) {
      const nt = tokens[i + 1];
      const notField = i + 2 >= n || tokens[i + 2].kind !== "Colon";
      if (notField && nt.kind === "Ident" && RESERVED_TYPE_NAMES.has(nt.text)) {
        findings.push(makeFinding("COMPAT_SELF_OR_PRIMITIVE_TYPE_DEF", "compat", "error", fileName, nt.line, nt.col, lineSnip(lines, nt.line_idx), "Type declaration uses reserved name 'Self' or primitive type name", "Rename user type; 0.0.25 reserves Self and primitive names in type declarations."));
      }
      i++;
      continue;
    }

    if (tok.text === "for" && (i === 0 || tokens[i - 1].kind !== "Dot")) {
      const bd = tok.bd, pd = tok.pd, kd = tok.kd;
      let inIdx = null, lbIdx = null;
      let p = i + 1;
      while (p < n) {
        const pt = tokens[p];
        if (pt.bd < bd) break;
        if (pt.bd === bd && pt.pd === pd && pt.kd === kd) {
          if (pt.kind === "Ident" && pt.text === "in" && inIdx === null) inIdx = p;
          else if (pt.kind === "LBrace") { lbIdx = p; break; }
          else if (pt.kind === "Semi") break;
        }
        p++;
      }
      if (inIdx !== null && lbIdx !== null) {
        if (forStack.length > 0) {
          const activeVars = new Set(forStack.map((x) => x[0]).filter(Boolean));
          let r = inIdx + 1, foundTri = false;
          while (r + 2 < lbIdx) {
            const rt0 = tokens[r], rt1 = tokens[r + 1], rt2 = tokens[r + 2];
            const vp1 = rt0.kind === "Ident" && activeVars.has(rt0.text) && rt1.kind === "Plus" && rt2.kind === "Number" && oneLits.has(rt2.text);
            const p1v = rt0.kind === "Number" && oneLits.has(rt0.text) && rt1.kind === "Plus" && rt2.kind === "Ident" && activeVars.has(rt2.text);
            if ((vp1 || p1v) && r + 3 < lbIdx) {
              const rt3 = tokens[r + 3];
              if (rt3.kind === "DotDot" || rt3.kind === "DotDotEq" || (rt3.kind === "RParen" && r + 4 < lbIdx && (tokens[r + 4].kind === "DotDot" || tokens[r + 4].kind === "DotDotEq"))) {
                foundTri = true;
                break;
              }
            }
            r++;
          }
          if (foundTri) {
            findings.push(makeFinding("COMPAT_TRIANGULAR_PAIR_LOOP", "compat", "error", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx), "Triangular pair loop pattern (#4872) causes codegen/borrow failure across Blood 0.0.21..0.0.25", "Avoid #4872 triangular pair loops (for i in 0..n { for j in (i+1)..n }); flatten with loop (i: u64 = 0, j: u64 = 1) or extract inner helper function."));
          }
        }
        const vname = i + 1 < inIdx && tokens[i + 1].kind === "Ident" ? tokens[i + 1].text : "";
        forStack.push([vname, bd]);
      }
      i++;
      continue;
    }

    if (tok.text === "test" && tok.bd === 0 && i + 2 < n && tokens[i + 1].kind === "StrLit" && tokens[i + 2].kind === "LParen") {
      const lpPd = tokens[i + 2].pd;
      let p = i + 3;
      while (p < n) {
        const pt = tokens[p];
        if (pt.kind === "RParen" && pt.pd === lpPd) break;
        if (pt.kind === "Ident" && pt.text === "std" && p + 2 < n && tokens[p + 1].kind === "Dot" && tokens[p + 2].text === "Tape") {
          findings.push(makeFinding("COMPAT_VM_ONLY_TEST_TAPE", "compat", "error", fileName, pt.line, pt.col, lineSnip(lines, pt.line_idx), "VM-only '(..., mut t: std.Tape)' test signature fails under '--release'", "Remove mut t: std.Tape from test signature; use test \"name\" (seed: u64) { let t = std.tape.fresh(seed) ... } so --release works."));
          break;
        }
        p++;
      }
      i++;
      continue;
    }

    if (tok.text === "FetchRequest") {
      findings.push(makeFinding("COMPAT_HTTP_POOL_REMOVED", "compat", "error", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx), "'FetchRequest' was removed/replaced after Blood 0.0.21", "http.Pool and FetchRequest were removed/replaced after 0.0.21; migrate to pool package and updated http client API."));
      i++;
      continue;
    }
    if (tok.text === "http" && (i === 0 || tokens[i - 1].kind !== "Dot") && i + 2 < n && tokens[i + 1].kind === "Dot" && tokens[i + 2].text === "Pool") {
      findings.push(makeFinding("COMPAT_HTTP_POOL_REMOVED", "compat", "error", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx), "'http.Pool' was removed/replaced after Blood 0.0.21", "http.Pool and FetchRequest were removed/replaced after 0.0.21; migrate to pool package and updated http client API."));
      i += 3;
      continue;
    }
    if ((tok.text === "Mutex" || tok.text === "Shared") && (i === 0 || tokens[i - 1].kind !== "Dot") && i + 2 < n && tokens[i + 1].kind === "Dot" && tokens[i + 2].text === "with_try") {
      findings.push(makeFinding("COMPAT_MUTEX_WITH_TRY_REMOVED", "compat", "error", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx), "'Mutex.with_try' / 'Shared.with_try' was removed after Blood 0.0.21", "with_try was removed; use Mutex.with/try_with or Shared.with_mutex/try_with_mutex with an inline fallible closure (fails E)."));
      i += i + 3 < n && tokens[i + 3].kind === "LParen" ? 4 : 3;
      continue;
    }
    if (tok.text === "std" && (i === 0 || tokens[i - 1].kind !== "Dot") && i + 4 < n && tokens[i + 1].kind === "Dot" && tokens[i + 2].text === "meta" && tokens[i + 3].kind === "Dot" && tokens[i + 4].text === "value_stack") {
      findings.push(makeFinding("COMPAT_META_VALUE_STACK_REMOVED", "compat", "error", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx), "'std.meta.value_stack' was removed after Blood 0.0.21", "std.meta.value_stack was removed; remove internal meta stack access."));
      i += 5;
      continue;
    }
    if (tok.bd === 0 && tok.pd === 0 && (tok.text === "impl" || tok.text === "layer")) {
      let p = i + 1, lbIdx = null;
      while (p < n) {
        const t = tokens[p];
        if (t.bd === 0 && t.pd === 0 && t.kd === 0) {
          if (t.kind === "LBrace") {
            if (p > 0 && tokens[p - 1].kind === "Ident" && ["needs", "fails", "from"].includes(tokens[p - 1].text)) {
              p++;
              while (p < n && !(tokens[p].kind === "RBrace" && tokens[p].bd === 0)) p++;
              p++;
              continue;
            }
            lbIdx = p;
            break;
          }
          if (t.kind === "Semi" || (t.kind === "Ident" && ["pub", "priv", "fn", "struct", "enum", "trait", "test", "impl", "layer", "namespace"].includes(t.text))) break;
        }
        p++;
      }
      if (lbIdx !== null) {
        let targetsFs = false;
        if (tok.text === "impl") {
          if (i + 1 < lbIdx && isFsPathAt(tokens, i + 1)) targetsFs = true;
          else {
            for (let k = i + 1; k < lbIdx; k++) {
              if (tokens[k].pd === 0 && (tokens[k].kind === "Colon" || (tokens[k].kind === "Ident" && tokens[k].text === "for"))) {
                if (k + 1 < lbIdx && isFsPathAt(tokens, k + 1)) { targetsFs = true; break; }
              }
            }
          }
        } else {
          for (let k = i + 1; k < lbIdx; k++) {
            if (tokens[k].pd === 0 && tokens[k].kind === "Colon" && k + 1 < lbIdx && isFsPathAt(tokens, k + 1)) { targetsFs = true; break; }
          }
        }
        if (targetsFs) {
          let hasNlink = false, hasFwd = false, b = lbIdx + 1;
          while (b < n) {
            const bt = tokens[b];
            if (bt.kind === "RBrace" && bt.bd === 0) break;
            if (bt.kind === "Ident" && bt.text === "nlink") hasNlink = true;
            else if (bt.kind === "DotDot" && bt.bd === 1) hasFwd = true;
            b++;
          }
          if (!hasNlink && !hasFwd) {
            findings.push(makeFinding("COMPAT_FS_IMPL_MISSING_NLINK", "compat", "error", fileName, tok.line, tok.col, lineSnip(lines, tok.line_idx), "Fs implementation/layer omits 'nlink' metadata field and has no '..' forwarding", "0.0.25 Fs metadata / Stat implementations must populate nlink."));
          }
        }
      }
      i++;
      continue;
    }
    i++;
  }

  let handlesV1 = false, hasBc = false, hasLintCtx = false, hasV0Aux = false, hasDiagConsume = false, triggerTok = null;
  for (let idx = 0; idx < n; idx++) {
    const tok = tokens[idx];
    if (tok.kind === "Ident") {
      if (["findings", "suggestion", "def_name"].includes(tok.text)) { handlesV1 = true; break; }
      if (tok.text.includes("lint")) hasLintCtx = true;
      if (idx > 0 && tokens[idx - 1].kind === "Dot") {
        if (tok.text === "blocked_callers") { hasBc = true; triggerTok = triggerTok || tok; }
        else if (tok.text === "diagnostics") { hasDiagConsume = true; triggerTok = triggerTok || tok; }
        else if (tok.text === "fix" || tok.text === "symbol") hasV0Aux = true;
        else if (["field", "key_eq", "get", "lookup", "get_view_str"].includes(tok.text) && idx + 2 < n && tokens[idx + 1].kind === "LParen" && tokens[idx + 2].kind === "StrLit") {
          const arg = unquoteStr(tokens[idx + 2].text);
          if (arg === "diagnostics") { hasDiagConsume = true; triggerTok = triggerTok || tokens[idx + 2]; }
          else if (arg === "blocked_callers") { hasBc = true; triggerTok = triggerTok || tokens[idx + 2]; }
          else if (arg === "fix" || arg === "symbol") hasV0Aux = true;
        }
      }
    } else if (tok.kind === "StrLit") {
      const s = unquoteStr(tok.text);
      if (s.includes("findings") || s.includes("suggestion") || s.includes("def_name")) { handlesV1 = true; break; }
      if (s.includes("blood lint") || s.includes("lint --json") || s.includes("lint[")) hasLintCtx = true;
      if (s.includes("blocked_callers")) { hasBc = true; triggerTok = triggerTok || tok; }
    }
  }
  if (!handlesV1 && triggerTok !== null && (hasBc || (hasDiagConsume && (hasLintCtx || hasV0Aux)))) {
    findings.push(makeFinding("COMPAT_LINT_JSON_SCHEMA_V0_V1", "compat", "warning", fileName, triggerTok.line, triggerTok.col, lineSnip(lines, triggerTok.line_idx), "Consumes 'blood lint --json' v0-only schema keys without handling v1 'findings'/'suggestion'", "Handle blood lint --json v1 findings (rule, def_name, suggestion) alongside legacy v0 diagnostics (code, symbol, fix)."));
  }
}

function findMatching(tokens, openIdx, openK, closeK) {
  let depth = 0;
  for (let i = openIdx; i < tokens.length; i++) {
    if (tokens[i].kind === openK) depth++;
    else if (tokens[i].kind === closeK) {
      depth--;
      if (depth === 0) return i;
      if (depth < 0) return null;
    }
  }
  return null;
}

function scanCapsAndDeps(tokens, lines, manifest, fileName, findings) {
  if (manifest === null || manifest === undefined) {
    return { manifest_present: false, caps_declared_explicit: false, declared_caps: [], used_caps: [], missing_caps: [], unused_caps: [], declared_deps: [], unlisted_deps: [] };
  }
  if (!manifest.trim()) {
    findings.push(makeFinding("CAPS_MANIFEST_INVALID", "caps", "error", "package.blood", 1, 1, "", "manifest package.blood is empty", "Provide a valid Package { name: \"...\", caps: [...] } manifest in package.blood."));
    return { manifest_present: true, caps_declared_explicit: false, declared_caps: [], used_caps: [], missing_caps: [], unused_caps: [], declared_deps: [], unlisted_deps: [] };
  }
  const mlex = lexSource(manifest);
  const mtoks = mlex.tokens, mlines = mlex.lines;
  if (mtoks.length < 3 || mtoks[0].kind !== "Ident" || mtoks[0].text !== "Package" || mtoks[1].kind !== "LBrace") {
    findings.push(makeFinding("CAPS_MANIFEST_INVALID", "caps", "error", "package.blood", 1, 1, truncateSnippet(manifest), "manifest must start with 'Package { ... }'", "Provide a valid Package { name: \"...\", caps: [...] } manifest in package.blood."));
    return { manifest_present: true, caps_declared_explicit: false, declared_caps: [], used_caps: [], missing_caps: [], unused_caps: [], declared_deps: [], unlisted_deps: [] };
  }

  let bb = 0, bk = 0, bp = 0;
  for (const mt of mtoks) {
    if (mt.kind === "StrLit" && (mt.text.length < 2 || !mt.text.endsWith('"'))) {
      findings.push(makeFinding("CAPS_MANIFEST_INVALID", "caps", "error", "package.blood", mt.line, mt.col, lineSnip(mlines, mt.line_idx), "unterminated string literal in package.blood", "Provide a valid Package { name: \"...\", caps: [...] } manifest in package.blood."));
      return { manifest_present: true, caps_declared_explicit: false, declared_caps: [], used_caps: [], missing_caps: [], unused_caps: [], declared_deps: [], unlisted_deps: [] };
    }
    if (mt.kind === "LBrace") bb++;
    else if (mt.kind === "RBrace") bb--;
    else if (mt.kind === "LBracket") bk++;
    else if (mt.kind === "RBracket") bk--;
    else if (mt.kind === "LParen") bp++;
    else if (mt.kind === "RParen") bp--;
    if (bb < 0 || bk < 0 || bp < 0) {
      findings.push(makeFinding("CAPS_MANIFEST_INVALID", "caps", "error", "package.blood", mt.line, mt.col, lineSnip(mlines, mt.line_idx), "unexpected closing delimiter in package.blood", "Provide a valid Package { name: \"...\", caps: [...] } manifest in package.blood."));
      return { manifest_present: true, caps_declared_explicit: false, declared_caps: [], used_caps: [], missing_caps: [], unused_caps: [], declared_deps: [], unlisted_deps: [] };
    }
  }
  const rootClose = findMatching(mtoks, 1, "LBrace", "RBrace");
  if (bb !== 0 || bk !== 0 || bp !== 0 || rootClose === null || rootClose + 1 !== mtoks.length) {
    findings.push(makeFinding("CAPS_MANIFEST_INVALID", "caps", "error", "package.blood", 1, 1, truncateSnippet(manifest), "malformed Package block in package.blood", "Provide a valid Package { name: \"...\", caps: [...] } manifest in package.blood."));
    return { manifest_present: true, caps_declared_explicit: false, declared_caps: [], used_caps: [], missing_caps: [], unused_caps: [], declared_deps: [], unlisted_deps: [] };
  }

  let pkgName = "", capsExplicit = false;
  const declaredCaps = [], declaredCapNames = [], testCaps = [], deps = [], testDeps = [];
  function addCapEntry(canon, line, col, snip) {
    if (!declaredCapNames.includes(canon)) {
      declaredCapNames.push(canon);
      declaredCaps.push([canon, line, col, snip]);
    }
  }
  function parseDeps(si, ei, out) {
    const seen = new Set(out.map((x) => x[0]));
    let j = si + 1;
    while (j < ei) {
      if (mtoks[j].kind === "Ident" && mtoks[j].text === "Dep" && j + 1 < ei && mtoks[j + 1].kind === "LBrace") {
        const cb = findMatching(mtoks, j + 1, "LBrace", "RBrace");
        if (cb !== null) {
          for (let k = j + 2; k + 2 < cb; k++) {
            if (mtoks[k].kind === "Ident" && mtoks[k].text === "name" && mtoks[k + 1].kind === "Colon" && mtoks[k + 2].kind === "StrLit") {
              const dn = unquoteStr(mtoks[k + 2].text);
              if (dn && !seen.has(dn)) {
                seen.add(dn);
                out.push([dn, mtoks[k + 2].line, mtoks[k + 2].col, lineSnip(mlines, mtoks[k + 2].line_idx)]);
              }
              break;
            }
          }
          j = cb + 1;
          continue;
        }
      } else if (mtoks[j].kind === "StrLit" && mtoks[j].bd === 1) {
        const dn = unquoteStr(mtoks[j].text);
        if (dn && !seen.has(dn)) {
          seen.add(dn);
          out.push([dn, mtoks[j].line, mtoks[j].col, lineSnip(mlines, mtoks[j].line_idx)]);
        }
      }
      j++;
    }
  }

  let mi = 2;
  while (mi < rootClose) {
    const t = mtoks[mi];
    if (t.bd === 1 && t.kd === 0 && t.kind === "Ident" && mi + 1 < rootClose && mtoks[mi + 1].kind === "Colon") {
      const vi = mi + 2;
      if (vi >= rootClose) break;
      const vt = mtoks[vi];
      if (t.text === "name") {
        const uname = vt.kind === "StrLit" ? unquoteStr(vt.text) : "";
        if (!uname) {
          findings.push(makeFinding("CAPS_MANIFEST_INVALID", "caps", "error", "package.blood", vt.line, vt.col, lineSnip(mlines, vt.line_idx), "invalid Package name", "Provide a valid Package { name: \"...\", caps: [...] } manifest in package.blood."));
          return { manifest_present: true, caps_declared_explicit: false, declared_caps: [], used_caps: [], missing_caps: [], unused_caps: [], declared_deps: [], unlisted_deps: [] };
        }
        pkgName = uname; mi = vi + 1; continue;
      }
      if (t.text === "caps") {
        if (vt.kind !== "LBracket") {
          findings.push(makeFinding("CAPS_MANIFEST_INVALID", "caps", "error", "package.blood", vt.line, vt.col, lineSnip(mlines, vt.line_idx), "caps must be [...]", "Provide a valid Package { name: \"...\", caps: [...] } manifest in package.blood."));
          return { manifest_present: true, caps_declared_explicit: false, declared_caps: [], used_caps: [], missing_caps: [], unused_caps: [], declared_deps: [], unlisted_deps: [] };
        }
        const cb = findMatching(mtoks, vi, "LBracket", "RBracket");
        capsExplicit = true;
        let k = vi + 1;
        while (k + 1 < cb) {
          if (mtoks[k].kind === "Dot" && mtoks[k + 1].kind === "Ident" && CAP_NAMES[mtoks[k + 1].text]) {
            addCapEntry(CAP_NAMES[mtoks[k + 1].text], mtoks[k].line, mtoks[k].col, lineSnip(mlines, mtoks[k].line_idx));
            k += 2;
          } else k++;
        }
        mi = cb + 1; continue;
      }
      if (t.text === "test_caps" && vt.kind === "LBracket") {
        const cb = findMatching(mtoks, vi, "LBracket", "RBracket");
        let k = vi + 1;
        while (k + 1 < cb) {
          if (mtoks[k].kind === "Dot" && mtoks[k + 1].kind === "Ident" && CAP_NAMES[mtoks[k + 1].text]) {
            const cn = CAP_NAMES[mtoks[k + 1].text];
            if (!testCaps.includes(cn)) testCaps.push(cn);
            k += 2;
          } else k++;
        }
        mi = cb + 1; continue;
      }
      if (t.text === "deps" && vt.kind === "LBracket") {
        const cb = findMatching(mtoks, vi, "LBracket", "RBracket");
        parseDeps(vi, cb, deps); mi = cb + 1; continue;
      }
      if (t.text === "test_deps" && vt.kind === "LBracket") {
        const cb = findMatching(mtoks, vi, "LBracket", "RBracket");
        parseDeps(vi, cb, testDeps); mi = cb + 1; continue;
      }
      if (t.text === "ffi" || t.text === "allow_ffi") {
        if (vt.kind === "Ident" && vt.text === "true") addCapEntry(".Ffi", t.line, t.col, lineSnip(mlines, t.line_idx));
        else if (vt.kind === "LBrace") {
          const cb = findMatching(mtoks, vi, "LBrace", "RBrace");
          if (cb !== null) { addCapEntry(".Ffi", t.line, t.col, lineSnip(mlines, t.line_idx)); mi = cb + 1; continue; }
        }
      }
      if (t.text === "allow_callbacks" && vt.kind === "LBracket") {
        const cb = findMatching(mtoks, vi, "LBracket", "RBracket");
        if (cb !== null) {
          if (cb > vi + 1) addCapEntry(".Ffi", t.line, t.col, lineSnip(mlines, t.line_idx));
          mi = cb + 1; continue;
        }
      }
    }
    mi++;
  }

  if (!pkgName) {
    findings.push(makeFinding("CAPS_MANIFEST_INVALID", "caps", "error", "package.blood", 1, 1, truncateSnippet(manifest), "Package manifest missing required 'name' field", "Provide a valid Package { name: \"...\", caps: [...] } manifest in package.blood."));
    return { manifest_present: true, caps_declared_explicit: false, declared_caps: [], used_caps: [], missing_caps: [], unused_caps: [], declared_deps: [], unlisted_deps: [] };
  }

  const depNames = deps.map((d) => d[0]);
  const allDeclaredDeps = [...depNames];
  for (const [tdName, tdLine, tdCol, tdSnip] of testDeps) {
    if (depNames.includes(tdName)) {
      findings.push(makeFinding("DEPS_DUPLICATE", "caps", "error", "package.blood", tdLine, tdCol, tdSnip, `Dependency '${tdName}' appears in both 'deps' and 'test_deps'.`, `Remove '${tdName}' from 'test_deps' (regular 'deps' are already available to tests).`));
    }
    if (!allDeclaredDeps.includes(tdName)) allDeclaredDeps.push(tdName);
  }

  if (!capsExplicit) {
    findings.push(makeFinding("CAPS_OMITTED", "caps", "warning", "package.blood", 1, 1, truncateSnippet(manifest), `Package '${pkgName}' omits explicit 'caps: [...]' declaration (unrestricted capability authority).`, "Add an explicit 'caps: [...]' list (or 'caps: []' for pure packages) in package.blood."));
  }

  let nsRoot = "";
  for (let k = 0; k + 1 < tokens.length; k++) {
    if (tokens[k].bd === 0 && tokens[k].kind === "Ident" && tokens[k].text === "namespace" && tokens[k + 1].kind === "Ident") {
      nsRoot = tokens[k + 1].text; break;
    }
  }
  const pkgNameRoot = pkgName.split(".", 1)[0];

  const capUses = [], bindings = [], unlistedSeen = [];
  let inTest = false, testEndIdx = 0;
  const nt = tokens.length;
  let i = 0;
  while (i < nt) {
    const tok = tokens[i];
    if (inTest && i > testEndIdx) inTest = false;
    while (bindings.length > 0 && bindings[bindings.length - 1][0] > tok.bd) bindings.pop();

    if (!inTest && tok.bd === 0 && tok.kind === "Ident" && tok.text === "test" && i + 1 < nt && tokens[i + 1].kind === "StrLit") {
      let probe = i + 2;
      while (probe < nt) {
        const pt = tokens[probe];
        if (pt.kind === "Ident" && pt.text === "needs" && probe + 1 < nt && tokens[probe + 1].kind === "LBrace") {
          const cb = findMatching(tokens, probe + 1, "LBrace", "RBrace");
          if (cb !== null) { probe = cb + 1; continue; }
          break;
        }
        if (pt.kind === "LBrace" && pt.bd === 0) {
          const cb = findMatching(tokens, probe, "LBrace", "RBrace");
          if (cb !== null) { inTest = true; testEndIdx = cb; }
          break;
        }
        if (pt.kind === "Ident" && ["fn", "pub", "priv"].includes(pt.text)) break;
        probe++;
      }
    }

    if (tok.kind === "Ident") {
      if (tok.text === "let" && i + 1 < nt) {
        let j = i + 1;
        if (j < nt && tokens[j].kind === "Ident" && tokens[j].text === "mut") j++;
        while (j < nt) {
          const bt = tokens[j];
          if (bt.kind === "Eq" || bt.kind === "Semi" || (bt.kind === "Ident" && ["fn", "pub", "priv", "test"].includes(bt.text))) break;
          if (bt.kind === "Ident") {
            const nk = j + 1 < nt ? tokens[j + 1].kind : "Other";
            if (["Colon", "Eq", "Comma", "RParen", "RBrace"].includes(nk) && bt.text !== "_") bindings.push([tok.bd, bt.text]);
          }
          j++;
        }
      } else if (tok.text === "for" && i + 1 < nt) {
        let j = i + 1;
        while (j < nt) {
          const bt = tokens[j];
          if ((bt.kind === "Ident" && bt.text === "in") || bt.kind === "LBrace") break;
          if (bt.kind === "Ident" && bt.text !== "_") bindings.push([tok.bd + 1, bt.text]);
          j++;
        }
      } else if (["fn", "struct", "enum", "type", "const", "service", "layer"].includes(tok.text) && i + 1 < nt) {
        const nxt = tokens[i + 1];
        if (nxt.kind === "Ident" && nxt.text !== "_") bindings.push([tok.bd, nxt.text]);
        if (tok.text === "fn") {
          let p = i + 2;
          while (p < nt && tokens[p].kind !== "LParen" && tokens[p].kind !== "LBrace") p++;
          if (p < nt && tokens[p].kind === "LParen") {
            const bpd = tokens[p].pd;
            let q = p + 1;
            while (q < nt && tokens[q].pd > bpd) {
              if (tokens[q].kind === "Ident" && q + 1 < nt && tokens[q + 1].kind === "Colon" && tokens[q].pd === bpd + 1 && tokens[q].text !== "_") {
                bindings.push([tok.bd + 1, tokens[q].text]);
              }
              q++;
            }
          }
        }
      } else if ((tok.text === "mut" || tok.text === "move") && i + 2 < nt && tokens[i + 1].kind === "Ident" && tokens[i + 2].kind === "Colon") {
        if (tokens[i + 1].text !== "_") bindings.push([tok.bd + 1, tokens[i + 1].text]);
      }
    }

    if (tok.kind === "Ident" && i + 1 < nt && tokens[i + 1].kind === "FatArrow" && (i === 0 || tokens[i - 1].kind !== "Dot")) {
      if (tok.text !== "_") bindings.push([tok.bd, tok.text]);
    }
    if (tok.kind === "At" && i + 1 < nt && tokens[i + 1].kind === "Ident" && tokens[i + 1].text === "export") {
      capUses.push([".Ffi", tok.line, tok.col, lineSnip(lines, tok.line_idx), inTest]);
      i += 2; continue;
    }
    if (tok.kind === "Ident" && tok.text === "extern" && i + 1 < nt && ((tokens[i + 1].kind === "Ident" && ["service", "fn"].includes(tokens[i + 1].text)) || tokens[i + 1].kind === "StrLit")) {
      capUses.push([".Ffi", tok.line, tok.col, lineSnip(lines, tok.line_idx), inTest]);
      i += 2; continue;
    }

    const prevDc = i > 0 && (tokens[i - 1].kind === "Dot" || tokens[i - 1].kind === "ColonColon");
    const prevNs = i > 0 && tokens[i - 1].kind === "Ident" && tokens[i - 1].text === "namespace";
    if (tok.kind === "Ident" && !prevDc && !prevNs && i + 2 < nt && tokens[i + 1].kind === "Dot" && tokens[i + 2].kind === "Ident") {
      const rootName = tok.text;
      const seg1 = tokens[i + 2].text;
      const seg2 = i + 4 < nt && tokens[i + 3].kind === "Dot" && tokens[i + 4].kind === "Ident" ? tokens[i + 4].text : "";
      const seg3 = i + 6 < nt && tokens[i + 5].kind === "Dot" && tokens[i + 6].kind === "Ident" ? tokens[i + 6].text : "";
      const snip = lineSnip(lines, tok.line_idx);
      if (rootName === "std") {
        if (seg1 === "sys" && seg2) {
          const isSim = inTest && (seg2 === "MemFs" || SIMULATED_TEST_VARIANTS.has(seg3));
          if (seg2 === "MemFs" || isSim) { /* simulated */ }
          else if (seg2 === "Fs" || seg2 === "write_text") capUses.push([".Fs", tok.line, tok.col, snip, inTest]);
          else if (["Net", "Dns", "Poll", "Unix"].includes(seg2)) capUses.push([".Net", tok.line, tok.col, snip, inTest]);
          else if (seg2 === "Process") capUses.push([".Process", tok.line, tok.col, snip, inTest]);
          else if (seg2 === "Env") capUses.push([".Env", tok.line, tok.col, snip, inTest]);
          else if (seg2 === "Stdio") capUses.push([".Stdio", tok.line, tok.col, snip, inTest]);
          else if (seg2 === "Tty") capUses.push([".Tty", tok.line, tok.col, snip, inTest]);
          else if (seg2 === "Clock") capUses.push([".Clock", tok.line, tok.col, snip, inTest]);
          else if (seg2 === "Random") capUses.push([".Random", tok.line, tok.col, snip, inTest]);
          else if (seg2 === "Db") capUses.push([".Db", tok.line, tok.col, snip, inTest]);
          else if (seg2 === "Scheduler") capUses.push([".Scheduler", tok.line, tok.col, snip, inTest]);
          else if (seg2 === "Host" && !inTest) {
            for (const c of [".Fs", ".Net", ".Process", ".Env", ".Stdio", ".Clock", ".Random"]) capUses.push([c, tok.line, tok.col, snip, inTest]);
          }
        } else if (seg1 === "fs_ops") capUses.push([".Fs", tok.line, tok.col, snip, inTest]);
        else if (seg1 === "net") capUses.push([".Net", tok.line, tok.col, snip, inTest]);
        else if (seg1 === "os" && ["args", "args_bytes", "env"].includes(seg2)) capUses.push([".Env", tok.line, tok.col, snip, inTest]);
        else if (seg1 === "os" && seg2 === "Libc") capUses.push([".Ffi", tok.line, tok.col, snip, inTest]);
        else if (seg1 === "io" && seg2 === "FdLineReader") capUses.push([".Fs", tok.line, tok.col, snip, inTest]);
        else if (seg1 === "io" && ["StdinLineReader", "StdoutWriter"].includes(seg2)) capUses.push([".Stdio", tok.line, tok.col, snip, inTest]);
        else if (seg1 === "r#test" && seg2 === "TempDir") capUses.push([".Fs", tok.line, tok.col, snip, inTest]);
      } else {
        if (rootName === "kv" && seg1 === "KvDb") capUses.push([".Db", tok.line, tok.col, snip, inTest]);
        if (ECOSYSTEM_PACKAGES.has(rootName)) {
          const isOwn = rootName === nsRoot || rootName === pkgNameRoot;
          const isBound = bindings.some((b) => b[1] === rootName);
          const isDecl = allDeclaredDeps.includes(rootName) || allDeclaredDeps.includes(`${rootName}.${seg1}`);
          if (!isOwn && !isBound && !isDecl && !unlistedSeen.includes(rootName)) {
            unlistedSeen.push(rootName);
            findings.push(makeFinding("DEPS_UNLISTED_PACKAGE", "caps", "error", fileName, tok.line, tok.col, snip, `Package '${rootName}' is referenced via '${rootName}.${seg1}' but is not listed in 'deps' or 'test_deps' in package.blood.`, `Add 'Dep { name: "${rootName}", source: .Blood }' to package.blood (or run 'blood pkg add ${rootName}').`));
          }
        }
      }
    }
    i++;
  }

  const usedCaps = [], missingCaps = [], unusedCaps = [];
  for (const [cap, line, col, snip, cuTest] of capUses) {
    if (!usedCaps.includes(cap)) usedCaps.push(cap);
    if (capsExplicit) {
      const allowed = declaredCapNames.includes(cap) || (cuTest && testCaps.includes(cap));
      if (!allowed && !missingCaps.includes(cap)) {
        missingCaps.push(cap);
        findings.push(makeFinding("CAPS_UNDECLARED", "caps", "error", fileName, line, col, snip, `Capability '${cap}' is used in source but not declared in package.blood 'caps: [...]'.`, `Add '${cap}' to 'caps: [...]' in package.blood (or remove the privileged operation).`));
      }
    }
  }
  if (capsExplicit) {
    for (const [cap, line, col, snip] of declaredCaps) {
      if (!usedCaps.includes(cap)) {
        unusedCaps.push(cap);
        findings.push(makeFinding("CAPS_OVERBROAD_UNUSED", "caps", "warning", "package.blood", line, col, snip, `Declared capability '${cap}' in package.blood is never referenced in source.`, `Remove unused '${cap}' from 'caps: [...]' in package.blood to maintain least privilege.`));
      }
    }
  }

  return {
    manifest_present: true, caps_declared_explicit: capsExplicit,
    declared_caps: declaredCapNames, used_caps: usedCaps,
    missing_caps: missingCaps, unused_caps: unusedCaps,
    declared_deps: allDeclaredDeps, unlisted_deps: unlistedSeen,
  };
}

function summarizeFindings(findings) {
  let errors = 0, warnings = 0, infos = 0, habits = 0, compat = 0, caps = 0;
  for (const f of findings) {
    if (f.severity === "error") errors++;
    else if (f.severity === "warning") warnings++;
    else infos++;
    if (f.stage === "habits") habits++;
    else if (f.stage === "compat") compat++;
    else if (f.stage === "caps") caps++;
  }
  return { total: findings.length, errors, warnings, infos, habits_count: habits, compat_count: compat, caps_count: caps };
}

function runAudit(source, manifest, targetVersion, fileName) {
  const { tokens, lines, blockComments } = lexSource(source);
  const findings = [];
  scanHabits(tokens, lines, blockComments, fileName, false, findings);
  scanCompat(tokens, lines, manifest, targetVersion, fileName, findings);
  const capsSummary = scanCapsAndDeps(tokens, lines, manifest, fileName, findings);
  const ok = findings.length === 0;
  return {
    schema_version: SCHEMA_VERSION, ok, exit_code: ok ? 0 : 1,
    verdict: ok ? "clean" : "issues", target_version: targetVersion || DEFAULT_TARGET_VERSION,
    summary: summarizeFindings(findings), caps_summary: capsSummary, findings,
  };
}

function runCompat(source, manifest, targetVersion, fileName) {
  const { tokens, lines } = lexSource(source);
  const findings = [];
  scanCompat(tokens, lines, manifest, targetVersion, fileName, findings);
  const ok = findings.length === 0;
  return {
    schema_version: SCHEMA_VERSION, ok, exit_code: ok ? 0 : 1,
    compatible: ok, target_version: targetVersion || DEFAULT_TARGET_VERSION,
    summary: summarizeFindings(findings), findings,
  };
}

function synthesizeFixHint(code, msg) {
  if (FIX_HINTS[code]) return FIX_HINTS[code];
  if (msg.includes("/*")) return "Blood only supports '//' and '///' comments (no '/* */' block comments).";
  if (msg.includes("String")) return "Blood has no 'String' type; use 'str' or 'std.bytes.Bytes'.";
  if (msg.includes("pins Blood")) return "Update 'toolchain' pin in package.blood/workspace.blood or switch to the pinned Blood toolchain.";
  if (msg.includes("no Blood workspace") || msg.includes("package.blood")) return "Run inside a Blood package/workspace directory containing package.blood or workspace.blood.";
  return "Inspect the Blood diagnostic message and check types, ownership, effects, and syntax.";
}

function normalizeSeverity(rawSev, defaultSev = "warning") {
  const s = String(rawSev || "").trim().toLowerCase();
  if (s === "error" || s === "err" || s === "fatal") return "error";
  if (s === "warning" || s === "warn") return "warning";
  if (["advice", "note", "help", "info"].includes(s)) return "advice";
  return defaultSev;
}

function parseFileLineCol(spec) {
  const t = spec.trim();
  const c2 = t.lastIndexOf(":");
  if (c2 <= 0) return null;
  const c1 = t.lastIndexOf(":", c2 - 1);
  if (c1 <= 0) return null;
  const f = t.slice(0, c1), ls = t.slice(c1 + 1, c2), cs = t.slice(c2 + 1);
  if (!f || !/^\d+$/.test(ls) || !/^\d+$/.test(cs)) return null;
  return [f, Number(ls), Number(cs)];
}

function matchSnippetTrap(snippet) {
  if (!snippet) return null;
  const { tokens, lines, blockComments } = lexSource(snippet);
  const tmp = [];
  scanHabits(tokens, lines, blockComments, "snippet.blood", true, tmp);
  return tmp.length > 0 ? tmp[0].rule_id : null;
}

function parseTextDiagnostics(stripped, defaultStage = "check") {
  const trimmed = stripped.trim();
  if (!trimmed) return { fmt: "clean", diags: [], snippets: [] };
  const diags = [], snippets = [];
  let active = null, activeSnip = "", sawStructured = false, sawToolchain = false, firstNonEmpty = "";
  function flushActive() {
    if (active !== null) {
      if (!active.hint) active.hint = synthesizeFixHint(active.code, active.message);
      diags.push(active);
      snippets.push(activeSnip);
      active = null;
      activeSnip = "";
    }
  }

  for (const rawLine of stripped.split(/\r?\n/)) {
    const tline = rawLine.trim();
    if (!tline) continue;
    if (!firstNonEmpty) firstNonEmpty = tline;

    if (active !== null) {
      if (tline.startsWith("--> ")) {
        const flc = parseFileLineCol(tline.slice(4));
        if (flc) {
          if (!active.file) active.file = flc[0];
          if (active.line === 0) { active.line = flc[1]; active.col = flc[2]; }
          continue;
        }
      }
      const mSnip = /^\s*(\d+)\s*\|\s*(.*)$/.exec(rawLine);
      if (mSnip) {
        const sline = Number(mSnip[1]), scode = mSnip[2].trim();
        if (scode && (!activeSnip || (active.line > 0 && sline === active.line))) activeSnip = scode;
        continue;
      }
      let matchedHint = false;
      for (const pfx of ["| fix:", "fix:", "help:", "hint:"]) {
        if (tline.startsWith(pfx)) {
          const h = tline.slice(pfx.length).trim();
          if (!active.hint && h) active.hint = h;
          matchedHint = true;
          break;
        }
      }
      if (matchedHint || tline === "|" || tline.startsWith("| ")) continue;
    }

    if (rawLine.includes(" lint[")) {
      const lp = tline.indexOf(" lint[");
      const prefix = tline.slice(0, lp);
      const lc = prefix.lastIndexOf(":");
      const cb = tline.indexOf("]", lp + 6);
      if (lc > 0 && cb !== -1) {
        const flc = parseFileLineCol(prefix.slice(0, lc));
        if (flc) {
          flushActive();
          const codeS = tline.slice(lp + 6, cb).trim();
          let rem = tline.slice(cb + 1).trim();
          let symS = "";
          if (rem.startsWith("(") && rem.includes(")")) {
            const rp = rem.indexOf(")");
            symS = rem.slice(1, rp).trim();
            rem = rem.slice(rp + 1).trim();
          }
          if (rem.startsWith(":")) rem = rem.slice(1).trim();
          let msgS = rem, hintS = "";
          const fp = rem.indexOf(" | fix:");
          if (fp !== -1) {
            msgS = rem.slice(0, fp).trim();
            hintS = rem.slice(fp + 7).trim();
          }
          active = { stage: "lint", severity: normalizeSeverity(prefix.slice(lc + 1), "warning"), code: codeS, file: flc[0], line: flc[1], col: flc[2], symbol: symS, message: msgS, hint: hintS, trap_rule: null };
          sawStructured = true;
          continue;
        }
      }
    }

    const mRej = /^(?:(.+?:\d+:\d+):\s*)?\[(\w+)\]\s+rejected\s+([^\s:(]+)(?:\s*\(([^)]+)\))?\s*:?\s*(.*)$/.exec(tline);
    if (mRej) {
      flushActive();
      let fS = "", lV = 0, cV = 0;
      if (mRej[1]) {
        const flc = parseFileLineCol(mRej[1]);
        if (flc) [fS, lV, cV] = flc;
      } else if (mRej[4]) {
        const flc = parseFileLineCol(mRej[4]);
        if (flc) [fS, lV, cV] = flc;
      }
      const stg = ["load", "check", "lint", "test"].includes(mRej[2]) ? mRej[2] : "check";
      const codeS = mRej[3];
      const msgS = mRej[5].trim() || codeS;
      active = { stage: stg, severity: "error", code: codeS, file: fS, line: lV, col: cV, symbol: "", message: msgS, hint: "", trap_rule: null };
      sawStructured = true;
      continue;
    }

    if (tline.startsWith("blood: ") && tline.includes("pins Blood")) {
      flushActive();
      const pp = tline.indexOf(" pins Blood");
      const pinFile = pp > 7 ? tline.slice(7, pp).trim() : "";
      active = { stage: "toolchain", severity: "error", code: "toolchain_pin", file: pinFile, line: 0, col: 0, symbol: "", message: tline, hint: "", trap_rule: null };
      sawToolchain = true;
      continue;
    }
    if (tline.startsWith("blood failure:")) {
      flushActive();
      active = { stage: "toolchain", severity: "error", code: "runtime_failure", file: "", line: 0, col: 0, symbol: "", message: tline.slice(14).trim() || tline, hint: "", trap_rule: null };
      sawToolchain = true;
      continue;
    }
    if (tline.startsWith("blood trap:")) {
      flushActive();
      const after = tline.slice(11).trim();
      const tcode = after ? after.split(/[:\s(]/, 1)[0] : "runtime_trap";
      active = { stage: "toolchain", severity: "error", code: tcode || "runtime_trap", file: "", line: 0, col: 0, symbol: "", message: after || tline, hint: "", trap_rule: null };
      sawToolchain = true;
      continue;
    }
    if (tline.startsWith("error:") || tline.startsWith("warning:")) {
      flushActive();
      const isW = tline.startsWith("warning:");
      const msgBody = tline.slice(isW ? 8 : 6).trim();
      const isNoProj = msgBody.includes("no Blood workspace");
      active = {
        stage: isNoProj ? "load" : "toolchain",
        severity: isW ? "warning" : "error",
        code: isNoProj ? "no_project" : (isW ? "toolchain_warning" : "toolchain_error"),
        file: "", line: 0, col: 0, symbol: "", message: msgBody, hint: "", trap_rule: null,
      };
      sawToolchain = true;
      continue;
    }
    const fp = tline.indexOf(": ");
    if (fp > 0) {
      const flc = parseFileLineCol(tline.slice(0, fp));
      if (flc) {
        flushActive();
        const rest = tline.slice(fp + 2).trim();
        let sevS = "error", msgS = rest;
        for (const [pfx, sv] of [["error:", "error"], ["warning:", "warning"], ["advice:", "advice"], ["note:", "advice"]]) {
          if (rest.startsWith(pfx)) { sevS = sv; msgS = rest.slice(pfx.length).trim(); break; }
        }
        active = { stage: defaultStage, severity: sevS, code: sevS === "warning" ? "warning" : "compiler_error", file: flc[0], line: flc[1], col: flc[2], symbol: "", message: msgS, hint: "", trap_rule: null };
        sawStructured = true;
        continue;
      }
    }
  }
  flushActive();
  if (diags.length === 0) {
    if (trimmed === "ok" || trimmed === "OK" || trimmed.startsWith("0 errors")) return { fmt: "clean", diags: [], snippets: [] };
    const msgS = firstNonEmpty || trimmed;
    return { fmt: "ansi_text", diags: [{ stage: "unknown", severity: "error", code: "unparsed_diagnostic", file: "", line: 0, col: 0, symbol: "", message: msgS, hint: synthesizeFixHint("", msgS), trap_rule: null }], snippets: [""] };
  }
  return { fmt: sawToolchain && !sawStructured ? "toolchain_error" : "ansi_text", diags, snippets };
}

function parseLintObj(item, isV1) {
  let codeS = isV1 ? String(item.rule || "") : "";
  if (!codeS) codeS = String(item.code || "");
  const sevS = normalizeSeverity(String(item.severity || "warning"), "warning");
  let symS = isV1 ? String(item.def_name || "") : "";
  if (!symS) symS = String(item.symbol || "");
  let fileS = "", lineV = 0, colV = 0, snipS = "";
  const span = item.span;
  if (typeof span === "string") {
    const flc = parseFileLineCol(span);
    if (flc) [fileS, lineV, colV] = flc;
    else fileS = span;
  } else if (span && typeof span === "object") {
    fileS = String(span.file || span.path || "");
    lineV = Number(span.line || 0);
    colV = Number(span.col || span.column || 0);
    snipS = String(span.snippet || "");
  }
  fileS = fileS || String(item.file || "");
  lineV = lineV || Number(item.line || 0);
  colV = colV || Number(item.col || item.column || 0);
  snipS = snipS || String(item.snippet || "");
  const msgS = stripAnsi(String(item.message || ""));
  let hintS = stripAnsi(String(item.suggestion || item.fix || ""));
  if (!hintS) hintS = synthesizeFixHint(codeS, msgS);
  return [{ stage: "lint", severity: sevS, code: codeS, file: fileS, line: lineV, col: colV, symbol: symS, message: msgS, hint: hintS, trap_rule: null }, snipS];
}

function runNormalizeRaw(rawText) {
  if (Buffer.byteLength(rawText, "utf8") > MAX_INPUT_BYTES) throw new PreflightError("payload exceeds limit");
  const strippedWs = rawText.trim();
  let diags = [], snippets = [], fmt = "clean";
  if (!strippedWs) {
    fmt = "clean";
  } else if (strippedWs.startsWith("{")) {
    const obj = parseStrictJson(rawText);
    if (!obj || typeof obj !== "object" || Array.isArray(obj)) throw new PreflightError("expected JSON object");
    if ("findings" in obj) {
      fmt = "diagnostics" in obj ? "blood_lint_v0_v1" : "blood_lint_v1";
      for (const elem of obj.findings || []) {
        if (elem && typeof elem === "object") {
          const [d, sn] = parseLintObj(elem, true);
          diags.push(d); snippets.push(sn);
        }
      }
    } else if ("diagnostics" in obj) {
      const rawDs = obj.diagnostics || [];
      const isV0Lint = rawDs.some((e) => e && typeof e === "object") || (!("ok" in obj) && !rawDs.some((e) => typeof e === "string"));
      fmt = isV0Lint ? "blood_lint_v0" : "blood_check_json";
      for (const elem of rawDs) {
        if (elem && typeof elem === "object") {
          const [d, sn] = parseLintObj(elem, false);
          diags.push(d); snippets.push(sn);
        } else if (typeof elem === "string") {
          const sub = parseTextDiagnostics(stripAnsi(elem), isV0Lint ? "lint" : "check");
          diags.push(...sub.diags); snippets.push(...sub.snippets);
        }
      }
      if (!isV0Lint && diags.length === 0 && obj.ok === false && "error" in obj) {
        fmt = "blood_check_refusal";
        const codeS = String(obj.error || "check_refusal");
        const msgS = stripAnsi(String(obj.message || "")) || codeS;
        diags.push({ stage: "load", severity: "error", code: codeS, file: "", line: 0, col: 0, symbol: "", message: msgS, hint: synthesizeFixHint(codeS, msgS), trap_rule: null });
        snippets.push("");
      }
    } else if ("choices" in obj || "refusals" in obj || "failed" in obj) {
      fmt = "blood_test_json";
      for (const r of obj.refusals || []) {
        if (typeof r === "string") {
          const msgS = stripAnsi(r);
          diags.push({ stage: "test", severity: "error", code: "test_refusal", file: "", line: 0, col: 0, symbol: "", message: msgS, hint: synthesizeFixHint("test_refusal", msgS), trap_rule: null });
          snippets.push("");
        } else if (r && typeof r === "object") {
          const nameS = String(r.name || r.test || "");
          let whyS = stripAnsi(String(r.why || r.message || r.detail || r.reason || ""));
          if (!whyS) whyS = nameS ? `refused test '${nameS}'` : "test refused";
          const codeS = String(r.code || "test_refusal");
          diags.push({ stage: "test", severity: "error", code: codeS, file: String(r.file || ""), line: Number(r.line || 0), col: Number(r.col || 0), symbol: nameS, message: whyS, hint: synthesizeFixHint(codeS, whyS), trap_rule: null });
          snippets.push("");
        }
      }
      for (const ch of obj.choices || []) {
        if (!ch || typeof ch !== "object") continue;
        const obs = ch.observation && typeof ch.observation === "object" ? ch.observation : {};
        const stopS = String(obs.stop || obs.status || obs.outcome || ch.stop || ch.status || "");
        if (!["failed", "trapped", "error", "refused"].includes(stopS.toLowerCase())) continue;
        const nameS = String(ch.name || ch.test || "");
        let det = stripAnsi(String(obs.detail || obs.message || obs.reason || ch.detail || ch.error || ch.message || ""));
        let codeS;
        if (stopS.toLowerCase() === "trapped" && det.startsWith("blood trap:")) {
          codeS = det.slice(11).trim().split(/[:\s(]/, 1)[0] || "test_trapped";
        } else if (det.includes("assert failed")) {
          codeS = "assertion_failed";
        } else {
          codeS = stopS.toLowerCase() === "trapped" ? "test_trapped" : "test_failed";
        }
        if (!det) det = nameS ? `test '${nameS}' ${stopS}` : `test ${stopS}`;
        diags.push({ stage: "test", severity: "error", code: codeS, file: String(obs.file || ""), line: Number(obs.line || 0), col: Number(obs.col || 0), symbol: nameS, message: det, hint: synthesizeFixHint(codeS, det), trap_rule: null });
        snippets.push("");
      }
    } else if (obj.ok === false && "error" in obj) {
      fmt = "blood_check_refusal";
      const codeS = String(obj.error || "check_refusal");
      const msgS = stripAnsi(String(obj.message || "")) || codeS;
      diags.push({ stage: "load", severity: "error", code: codeS, file: "", line: 0, col: 0, symbol: "", message: msgS, hint: synthesizeFixHint(codeS, msgS), trap_rule: null });
      snippets.push("");
    } else if (obj.ok === true) {
      fmt = "blood_check_json";
    } else {
      throw new PreflightError("unrecognized Blood diagnostic JSON object");
    }
  } else {
    const res = parseTextDiagnostics(stripAnsi(rawText), "check");
    fmt = res.fmt; diags = res.diags; snippets = res.snippets;
  }

  for (let k = 0; k < diags.length; k++) {
    if (diags[k].trap_rule === null && snippets[k]) diags[k].trap_rule = matchSnippetTrap(snippets[k]);
  }
  const errors = diags.filter((d) => d.severity === "error").length;
  const warnings = diags.filter((d) => d.severity === "warning").length;
  const ok = diags.length === 0;
  return {
    schema_version: SCHEMA_VERSION, ok, exit_code: ok ? 0 : 1,
    source_format: fmt, count: diags.length, errors, warnings, diagnostics: diags,
  };
}

function runExplainRaw(text, source) {
  const norm = runNormalizeRaw(text);
  const sourceFindings = [];
  if (source !== null && source !== undefined) {
    const { tokens, lines, blockComments } = lexSource(source);
    scanHabits(tokens, lines, blockComments, "input.blood", false, sourceFindings);
    scanCompat(tokens, lines, null, DEFAULT_TARGET_VERSION, "input.blood", sourceFindings);
    for (const d of norm.diagnostics) {
      if (d.trap_rule === null && d.line > 0) {
        const lidx = d.line - 1;
        if (lidx >= 0 && lidx < lines.length && lines[lidx]) d.trap_rule = matchSnippetTrap(lines[lidx]);
        if (d.trap_rule === null) {
          const hit = sourceFindings.find((f) => f.stage === "habits" && f.line === d.line);
          if (hit) d.trap_rule = hit.rule_id;
        }
      }
    }
  }
  const ok = norm.diagnostics.length === 0 && sourceFindings.length === 0;
  return {
    schema_version: SCHEMA_VERSION, ok, exit_code: ok ? 0 : 1,
    source_format: norm.source_format, count: norm.count, errors: norm.errors, warnings: norm.warnings,
    diagnostics: norm.diagnostics, source_findings: sourceFindings,
  };
}

function validateAllowedKeys(obj, required, allowed) {
  if (!obj || typeof obj !== "object" || Array.isArray(obj)) throw new PreflightError("expected JSON object");
  for (const k of Object.keys(obj)) {
    if (!allowed.has(k)) throw new PreflightError(`unknown field: ${k}`);
  }
  for (const rk of required) {
    if (!(rk in obj) || typeof obj[rk] !== "string") throw new PreflightError(`missing or invalid required field: ${rk}`);
  }
}

function handleSessionLine(line) {
  const obj = parseStrictJson(line, MAX_SESSION_LINE_BYTES);
  const allowed = new Set(["op", "source", "manifest", "target_version", "file", "text", "raw"]);
  validateAllowedKeys(obj, ["op"], allowed);
  const op = obj.op;
  if (op === "ping") return { ok: true, exit_code: 0, op: "ping", schema_version: SCHEMA_VERSION };
  if (op === "audit") {
    if (typeof obj.source !== "string") throw new PreflightError("missing required field: source");
    return runAudit(obj.source, obj.manifest ?? null, obj.target_version || DEFAULT_TARGET_VERSION, obj.file || "input.blood");
  }
  if (op === "compat") {
    if (typeof obj.source !== "string") throw new PreflightError("missing required field: source");
    return runCompat(obj.source, obj.manifest ?? null, obj.target_version || DEFAULT_TARGET_VERSION, obj.file || "input.blood");
  }
  if (op === "explain") {
    if (typeof obj.text !== "string") throw new PreflightError("missing required field: text");
    return runExplainRaw(obj.text, obj.source ?? null);
  }
  if (op === "normalize") {
    if (typeof obj.raw !== "string") throw new PreflightError("missing required field: raw");
    return runNormalizeRaw(obj.raw);
  }
  throw new PreflightError(`unknown session op: ${op}`);
}

function writeLine(obj) {
  process.stdout.write(JSON.stringify(obj) + "\n");
}

async function main() {
  const args = process.argv.slice(2);
  if (args.length !== 1) {
    writeLine({ ok: false, exit_code: 2, error: "expected exactly 1 argument" });
    process.exitCode = 2;
    return;
  }
  const subcmd = args[0];
  if (subcmd === "--session") {
    const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
    for await (const line of rl) {
      if (Buffer.byteLength(line, "utf8") > MAX_SESSION_LINE_BYTES) {
        writeLine({ ok: false, exit_code: 2, error: "session line exceeds 4 MiB limit" });
        continue;
      }
      if (!line.trim()) {
        writeLine({ ok: false, exit_code: 2, error: "empty session request line" });
        continue;
      }
      try {
        writeLine(handleSessionLine(line));
      } catch (err) {
        writeLine({ ok: false, exit_code: 2, error: err instanceof PreflightError ? err.msg : String(err) });
      }
    }
    return;
  }

  if (!["audit", "compat", "explain", "normalize"].includes(subcmd)) {
    writeLine({ ok: false, exit_code: 2, error: `unknown subcommand: ${subcmd}` });
    process.exitCode = 2;
    return;
  }

  const rawBuf = fs.readFileSync(0);
  if (rawBuf.length > MAX_INPUT_BYTES) {
    writeLine({ ok: false, exit_code: 2, error: "input exceeds 1 MiB limit" });
    process.exitCode = 2;
    return;
  }
  const rawText = rawBuf.toString("utf8");
  if (!rawText.trim()) {
    writeLine({ ok: false, exit_code: 2, error: "empty input on stdin" });
    process.exitCode = 2;
    return;
  }

  try {
    let res;
    if (subcmd === "audit" || subcmd === "compat") {
      const obj = parseStrictJson(rawText);
      validateAllowedKeys(obj, ["source"], new Set(["source", "manifest", "target_version", "file"]));
      const fn = subcmd === "audit" ? runAudit : runCompat;
      res = fn(obj.source, obj.manifest ?? null, obj.target_version || DEFAULT_TARGET_VERSION, obj.file || "input.blood");
    } else if (subcmd === "normalize") {
      const st = rawText.trimStart();
      if (st.startsWith("{")) {
        const obj = parseStrictJson(rawText);
        if (obj && typeof obj === "object" && (["diagnostics", "findings", "choices", "refusals"].some((k) => k in obj) || ("error" in obj && "ok" in obj))) {
          res = runNormalizeRaw(rawText);
        } else {
          validateAllowedKeys(obj, ["raw"], new Set(["raw"]));
          res = runNormalizeRaw(obj.raw);
        }
      } else {
        res = runNormalizeRaw(rawText);
      }
    } else {
      const st = rawText.trimStart();
      if (st.startsWith("{")) {
        const obj = parseStrictJson(rawText);
        if (obj && typeof obj === "object" && (["diagnostics", "findings", "choices", "refusals"].some((k) => k in obj) || ("error" in obj && "ok" in obj))) {
          res = runExplainRaw(rawText, null);
        } else {
          validateAllowedKeys(obj, ["text"], new Set(["text", "source"]));
          res = runExplainRaw(obj.text, obj.source ?? null);
        }
      } else {
        res = runExplainRaw(rawText, null);
      }
    }
    writeLine(res);
    process.exitCode = res.exit_code;
  } catch (err) {
    const msg = err instanceof PreflightError ? err.msg : String(err);
    process.stderr.write(`blood-preflight error: ${msg}\n`);
    writeLine({ ok: false, exit_code: 2, error: msg });
    process.exitCode = 2;
  }
}

main();
