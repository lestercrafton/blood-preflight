#!/usr/bin/env python3
"""Stdio MCP bridge for blood-preflight (Python 3.10+ stdlib only, run with python3 -I)."""

from __future__ import annotations

import collections
import json
import os
import re
import selectors
import subprocess
import sys
import time
from typing import Any

SERVER_NAME = "blood-preflight"
SERVER_VERSION = "0.3.0"
MAX_LINE_BYTES = 1_048_576
MAX_BACKEND_LINE_BYTES = 4_194_304
MAX_JSON_DEPTH = 128
RATE_LIMIT_MAX_CALLS = 60
RATE_LIMIT_WINDOW_SEC = 10.0
SUBPROCESS_TIMEOUT_SEC = 10.0

SUPPORTED_PROTOCOL_VERSIONS = (
    "2026-07-28",
    "2025-11-25",
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
)
DEFAULT_PROTOCOL_VERSION = "2025-11-25"

_PATH_LIKE_RE = re.compile(r"(?:[A-Za-z]:)?(?:[/\\][^/\s\"']+){2,}")

READ_ONLY_ANNOTATIONS: dict[str, bool] = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "preflight_audit",
        "description": (
            "Fast offline pre-compiler gate for inline Blood source (and optional package.blood "
            "manifest). Catches 28 cross-language habit traps (9/9 #5817 + #7804 + retired .copy()), "
            "9 0.0.21->0.0.25 compat breaks, and caps:/deps mismatches before calling blood check. "
            "Set mode='compiler' to skip style-only checks (';', pub/priv)."
        ),
        "annotations": READ_ONLY_ANNOTATIONS,
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["source"],
            "properties": {
                "source": {
                    "type": "string",
                    "description": "Inline Blood source text to audit (<= 1 MiB).",
                },
                "manifest": {
                    "type": ["string", "null"],
                    "description": "Optional inline package.blood manifest text.",
                },
                "target_version": {
                    "type": ["string", "null"],
                    "description": "Optional target Blood version (defaults to '0.0.25').",
                },
                "file": {
                    "type": ["string", "null"],
                    "description": "Optional virtual label for findings (never read from disk).",
                },
                "mode": {
                    "type": ["string", "null"],
                    "enum": ["strict", "compiler", None],
                    "description": "Optional mode: 'strict' (default) or 'compiler' (suppresses TRAP_SEMICOLON_STMT & TRAP_MISSING_VISIBILITY).",
                },
            },
        },
    },
    {
        "name": "preflight_audit_package",
        "description": (
            "Multi-file Blood package audit over inline {file, source} entries and a shared "
            "package.blood manifest. Unions capability usage across all files before flagging "
            "CAPS_OVERBROAD_UNUSED, eliminating single-file false positives on least-privilege gates."
        ),
        "annotations": READ_ONLY_ANNOTATIONS,
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["sources"],
            "properties": {
                "sources": {
                    "type": "array",
                    "minItems": 1,
                    "description": "Inline package source files (cumulative UTF-8 size <= 1 MiB).",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["file", "source"],
                        "properties": {
                            "file": {"type": "string", "description": "Virtual file label."},
                            "source": {"type": "string", "description": "Inline Blood source text."},
                        },
                    },
                },
                "manifest": {
                    "type": ["string", "null"],
                    "description": "Optional inline package.blood manifest text.",
                },
                "target_version": {
                    "type": ["string", "null"],
                    "description": "Optional target Blood version (defaults to '0.0.25').",
                },
                "mode": {
                    "type": ["string", "null"],
                    "enum": ["strict", "compiler", None],
                    "description": "Optional mode: 'strict' (default) or 'compiler'.",
                },
            },
        },
    },
    {
        "name": "preflight_sarif",
        "description": (
            "Audit inline Blood source (single `source` or multi-file `sources`) and emit "
            "OASIS SARIF 2.1.0 JSON for GitHub Code Scanning, VS Code SARIF Viewer, and CI gates."
        ),
        "annotations": READ_ONLY_ANNOTATIONS,
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "source": {
                    "type": ["string", "null"],
                    "description": "Inline single Blood source text (provide source or sources).",
                },
                "sources": {
                    "type": ["array", "null"],
                    "minItems": 1,
                    "description": "Inline multi-file package source list (provide source or sources).",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["file", "source"],
                        "properties": {
                            "file": {"type": "string", "description": "Virtual file label."},
                            "source": {"type": "string", "description": "Inline Blood source text."},
                        },
                    },
                },
                "manifest": {
                    "type": ["string", "null"],
                    "description": "Optional inline package.blood manifest text.",
                },
                "target_version": {
                    "type": ["string", "null"],
                    "description": "Optional target Blood version (defaults to '0.0.25').",
                },
                "file": {
                    "type": ["string", "null"],
                    "description": "Optional virtual file label (single-source mode).",
                },
                "mode": {
                    "type": ["string", "null"],
                    "enum": ["strict", "compiler", None],
                    "description": "Optional mode: 'strict' (default) or 'compiler'.",
                },
            },
        },
    },
    {
        "name": "preflight_explain",
        "description": (
            "Compress and explain raw ANSI or JSON Blood compiler diagnostics with concrete Blood "
            "fix hints and cross-language trap_rule annotations (optionally enriched with inline source)."
        ),
        "annotations": READ_ONLY_ANNOTATIONS,
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["text"],
            "properties": {
                "text": {
                    "type": "string",
                    "description": "Raw ANSI or JSON Blood compiler diagnostic output (<= 1 MiB).",
                },
                "source": {
                    "type": ["string", "null"],
                    "description": "Optional inline Blood source text for extra trap/compat context.",
                },
            },
        },
    },
    {
        "name": "preflight_compat",
        "description": (
            "Check inline Blood source and optional package.blood manifest for 0.0.21 -> 0.0.25 "
            "breaking changes (toolchain pin, #4872 loops, removed APIs, lint JSON v0/v1)."
        ),
        "annotations": READ_ONLY_ANNOTATIONS,
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["source"],
            "properties": {
                "source": {
                    "type": "string",
                    "description": "Inline Blood source text to check (<= 1 MiB).",
                },
                "manifest": {
                    "type": ["string", "null"],
                    "description": "Optional inline package.blood manifest text.",
                },
                "target_version": {
                    "type": ["string", "null"],
                    "description": "Optional target Blood version (defaults to '0.0.25').",
                },
                "file": {
                    "type": ["string", "null"],
                    "description": "Optional virtual label for findings (never read from disk).",
                },
            },
        },
    },
    {
        "name": "preflight_normalize",
        "description": (
            "Strip ANSI escapes and telemetry from blood check/lint/test output (v0 & v1 JSON) "
            "into compact blood-preflight/v1 JSON to cut agent context tokens by ~50%+."
        ),
        "annotations": READ_ONLY_ANNOTATIONS,
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["raw"],
            "properties": {
                "raw": {
                    "type": "string",
                    "description": "Raw compiler text or JSON output to normalize (<= 1 MiB).",
                },
            },
        },
    },
]

TOOL_NAMES = frozenset(tool["name"] for tool in TOOLS)


class SessionBackendError(Exception):
    """Sanitized backend failure safe to surface in MCP tool error text."""


def _reject_constant(token: str) -> None:
    raise ValueError(f"Non-RFC-8259 numeric constant rejected: {token}")


def _assert_valid_utf8_str(s: str) -> None:
    try:
        s.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("Lone UTF-16 surrogate in JSON string rejected.") from exc


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, val in pairs:
        _assert_valid_utf8_str(key)
        if key in out:
            raise ValueError("Duplicate JSON object key rejected.")
        out[key] = val
    return out


def _check_json_depth(value: Any, max_depth: int = MAX_JSON_DEPTH) -> None:
    if isinstance(value, str):
        _assert_valid_utf8_str(value)
        return
    if not isinstance(value, (dict, list)):
        return
    stack: list[tuple[Any, int]] = [(value, 0)]
    while stack:
        cur, depth = stack.pop()
        if depth > max_depth:
            raise ValueError(f"JSON nesting depth exceeds {max_depth}.")
        if isinstance(cur, dict):
            nxt = depth + 1
            for child in cur.values():
                if isinstance(child, (dict, list)):
                    stack.append((child, nxt))
                elif isinstance(child, str):
                    _assert_valid_utf8_str(child)
        else:
            nxt = depth + 1
            for child in cur:
                if isinstance(child, (dict, list)):
                    stack.append((child, nxt))
                elif isinstance(child, str):
                    _assert_valid_utf8_str(child)


def parse_strict_json_bytes(raw: bytes) -> Any:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("Invalid UTF-8 in JSON input.") from exc
    if not text.strip():
        raise ValueError("Empty JSON input.")
    try:
        parsed = json.loads(
            text,
            object_pairs_hook=_unique_keys,
            parse_constant=_reject_constant,
        )
    except RecursionError as exc:
        raise ValueError(f"JSON nesting depth exceeds {MAX_JSON_DEPTH}.") from exc
    _check_json_depth(parsed, MAX_JSON_DEPTH)
    return parsed


def sanitize_error_text(msg: object) -> str:
    if not isinstance(msg, str) or not msg.strip():
        return "Request rejected."
    clean = msg.replace("\r", " ").replace("\n", " ").strip()
    clean = _PATH_LIKE_RE.sub("[redacted]", clean)
    for forbidden in ("Traceback", 'File "', "os.environ", "BLOOD_", "mcp_stdio", ".py"):
        if forbidden in clean:
            return "Request failed due to internal validation error."
    if len(clean) > 240:
        clean = clean[:237] + "..."
    return clean


def read_bounded_line(stream: Any) -> tuple[bytes | None, bool]:
    """Read one newline-delimited line up to MAX_LINE_BYTES without unbounded buffering."""
    chunk = stream.readline(MAX_LINE_BYTES + 1)
    if not chunk:
        return None, False
    if not chunk.endswith(b"\n"):
        if len(chunk) > MAX_LINE_BYTES:
            while True:
                more = stream.readline(65536)
                if not more or more.endswith(b"\n"):
                    break
            return b"", True
        line = chunk[:-1] if chunk.endswith(b"\r") else chunk
        return line, False
    line = chunk[:-1]
    if line.endswith(b"\r"):
        line = line[:-1]
    if len(line) > MAX_LINE_BYTES:
        return b"", True
    return line, False


class SlidingWindowRateLimiter:
    def __init__(self, max_calls: int, window_sec: float) -> None:
        self._max_calls = max_calls
        self._window_sec = window_sec
        self._timestamps: collections.deque[float] = collections.deque()

    def allow(self) -> bool:
        now = time.monotonic()
        cutoff = now - self._window_sec
        while self._timestamps and self._timestamps[0] <= cutoff:
            self._timestamps.popleft()
        if len(self._timestamps) >= self._max_calls:
            return False
        self._timestamps.append(now)
        return True


class BloodSessionClient:
    def __init__(self, bin_path: str | None = None) -> None:
        if bin_path:
            self._bin_path = bin_path
        else:
            env_bin = os.environ.get("BLOOD_PREFLIGHT_BIN", "").strip()
            if env_bin:
                self._bin_path = env_bin
            else:
                base_dir = os.path.dirname(os.path.abspath(__file__))
                self._bin_path = os.path.join(base_dir, "cli", "blood-preflight")
        self._proc: subprocess.Popen[bytes] | None = None
        self._rx_buf = bytearray()

    def close(self, force_kill: bool = False) -> None:
        proc = self._proc
        self._proc = None
        self._rx_buf.clear()
        if proc is None:
            return
        try:
            if proc.stdin is not None:
                proc.stdin.close()
        except OSError:
            pass
        try:
            if proc.stdout is not None:
                proc.stdout.close()
        except OSError:
            pass
        if force_kill:
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=2.0)
            except (OSError, subprocess.TimeoutExpired):
                pass
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=1.0)
            else:
                proc.wait(timeout=1.0)
        except (OSError, subprocess.TimeoutExpired):
            try:
                proc.kill()
                proc.wait(timeout=2.0)
            except (OSError, subprocess.TimeoutExpired):
                pass

    def _spawn_proc(self) -> subprocess.Popen[bytes]:
        if not os.path.isfile(self._bin_path) or not os.access(self._bin_path, os.X_OK):
            raise SessionBackendError("Preflight backend unavailable.")
        try:
            self._proc = subprocess.Popen(
                [self._bin_path, "--session"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env={
                    "BLOOD_TOOLCHAIN_AUTO": "0",
                    "BLOOD_OFFLINE": "1",
                    "PYTHONDONTWRITEBYTECODE": "1",
                },
                bufsize=0,
            )
        except OSError as exc:
            raise SessionBackendError("Failed to start preflight backend.") from exc
        self._rx_buf.clear()
        return self._proc

    def _ensure_proc(self) -> subprocess.Popen[bytes]:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        self.close()
        return self._spawn_proc()

    def _read_line(self, proc: subprocess.Popen[bytes], timeout_sec: float) -> bytes:
        if proc.stdout is None:
            raise SessionBackendError("Backend output stream unavailable.")
        fd = proc.stdout.fileno()
        deadline = time.monotonic() + timeout_sec
        sel = selectors.DefaultSelector()
        sel.register(fd, selectors.EVENT_READ)
        try:
            while True:
                nl_idx = self._rx_buf.find(b"\n")
                if nl_idx != -1:
                    line = bytes(self._rx_buf[:nl_idx])
                    del self._rx_buf[: nl_idx + 1]
                    return line
                remaining = deadline - time.monotonic()
                if remaining <= 0.0:
                    raise TimeoutError("Preflight backend timed out.")
                events = sel.select(timeout=remaining)
                if not events:
                    raise TimeoutError("Preflight backend timed out.")
                try:
                    chunk = os.read(fd, 65536)
                except OSError as exc:
                    raise SessionBackendError("Preflight backend read failed.") from exc
                if not chunk:
                    raise SessionBackendError("Preflight backend exited unexpectedly.")
                self._rx_buf.extend(chunk)
                if len(self._rx_buf) > MAX_BACKEND_LINE_BYTES:
                    raise SessionBackendError("Preflight backend output exceeded size limit.")
        finally:
            sel.close()

    def _respawn_best_effort(self, force_kill: bool = False) -> None:
        self.close(force_kill=force_kill)
        try:
            self._spawn_proc()
        except SessionBackendError:
            pass

    def request(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            encoded = json.dumps(
                payload,
                separators=(",", ":"),
                ensure_ascii=True,
                allow_nan=False,
            ).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise SessionBackendError("Invalid JSON request payload.") from exc

        if len(encoded) > MAX_BACKEND_LINE_BYTES:
            raise SessionBackendError("Serialized request exceeds session line limit.")

        proc = self._ensure_proc()
        if proc.stdin is None:
            self._respawn_best_effort()
            raise SessionBackendError("Backend input stream unavailable.")

        try:
            proc.stdin.write(encoded + b"\n")
            proc.stdin.flush()
            resp_line = self._read_line(proc, SUBPROCESS_TIMEOUT_SEC)
        except TimeoutError as exc:
            self._respawn_best_effort(force_kill=True)
            raise SessionBackendError("Preflight backend timed out.") from exc
        except SessionBackendError:
            self._respawn_best_effort()
            raise
        except OSError as exc:
            self._respawn_best_effort()
            raise SessionBackendError("Preflight backend communication failed.") from exc

        try:
            resp = parse_strict_json_bytes(resp_line)
        except ValueError as exc:
            self._respawn_best_effort()
            raise SessionBackendError("Preflight backend returned invalid JSON.") from exc

        if type(resp) is not dict:
            self._respawn_best_effort()
            raise SessionBackendError("Preflight backend returned invalid envelope.")
        return resp


def _write_json_rpc(payload: dict[str, Any]) -> None:
    line = json.dumps(payload, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    sys.stdout.buffer.write(line.encode("utf-8") + b"\n")
    sys.stdout.buffer.flush()


def _rpc_result(req_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _rpc_error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": code, "message": sanitize_error_text(message)},
    }


def _tool_error(message: str) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": sanitize_error_text(message)}],
        "isError": True,
    }


def _tool_success(result_obj: Any) -> dict[str, Any]:
    text = json.dumps(result_obj, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return {
        "content": [{"type": "text", "text": text}],
        "isError": False,
    }


def _optional_str_arg(arguments: dict[str, Any], key: str) -> tuple[bool, str | None, str]:
    if key not in arguments:
        return True, None, ""
    val = arguments[key]
    if val is None:
        return True, None, ""
    if type(val) is not str:
        return False, None, f"Argument '{key}' must be a string or null."
    return True, val, ""


def _validate_sources_arg(sources: Any) -> tuple[bool, list[dict[str, str]] | None, str]:
    if type(sources) is not list or len(sources) == 0:
        return False, None, "Argument 'sources' must be a non-empty array of {file, source}."
    total_bytes = 0
    cleaned: list[dict[str, str]] = []
    for entry in sources:
        if type(entry) is not dict:
            return False, None, "Each item in 'sources' must be an object."
        if set(entry.keys()) != {"file", "source"}:
            return False, None, "Each item in 'sources' must contain exactly 'file' and 'source'."
        f_val = entry["file"]
        s_val = entry["source"]
        if type(f_val) is not str or type(s_val) is not str:
            return False, None, "Fields 'file' and 'source' in 'sources' must be strings."
        total_bytes += len(s_val.encode("utf-8"))
        if total_bytes > MAX_LINE_BYTES:
            return False, None, "Cumulative 'sources' size exceeds 1 MiB limit."
        cleaned.append({"file": f_val, "source": s_val})
    return True, cleaned, ""


def _validate_mode_arg(arguments: dict[str, Any]) -> tuple[bool, str | None, str]:
    ok, val, err = _optional_str_arg(arguments, "mode")
    if not ok:
        return False, None, err
    if val is None or val == "":
        return True, None, ""
    if val not in ("strict", "compiler"):
        return False, None, "Argument 'mode' must be 'strict' or 'compiler'."
    return True, val, ""


def _build_session_payload(tool_name: str, arguments: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    if tool_name == "preflight_audit":
        allowed = {"source", "manifest", "target_version", "file", "mode"}
        unknown = sorted(set(arguments.keys()) - allowed)
        if unknown:
            return None, "Unexpected argument(s) for preflight_audit."
        source = arguments.get("source")
        if type(source) is not str:
            return None, "Required argument 'source' must be a string."
        if len(source.encode("utf-8")) > MAX_LINE_BYTES:
            return None, "Argument 'source' exceeds 1 MiB limit."
        payload: dict[str, Any] = {"op": "audit", "source": source}
        for opt_key in ("manifest", "target_version", "file"):
            ok, val, err = _optional_str_arg(arguments, opt_key)
            if not ok:
                return None, err
            if val is not None:
                if len(val.encode("utf-8")) > MAX_LINE_BYTES:
                    return None, f"Argument '{opt_key}' exceeds 1 MiB limit."
                payload[opt_key] = val
        ok_m, m_val, m_err = _validate_mode_arg(arguments)
        if not ok_m:
            return None, m_err
        if m_val is not None:
            payload["mode"] = m_val
        return payload, ""

    if tool_name == "preflight_audit_package":
        allowed = {"sources", "manifest", "target_version", "mode"}
        unknown = sorted(set(arguments.keys()) - allowed)
        if unknown:
            return None, "Unexpected argument(s) for preflight_audit_package."
        ok_s, srcs, s_err = _validate_sources_arg(arguments.get("sources"))
        if not ok_s or srcs is None:
            return None, s_err
        payload = {"op": "audit_package", "sources": srcs}
        for opt_key in ("manifest", "target_version"):
            ok, val, err = _optional_str_arg(arguments, opt_key)
            if not ok:
                return None, err
            if val is not None:
                if len(val.encode("utf-8")) > MAX_LINE_BYTES:
                    return None, f"Argument '{opt_key}' exceeds 1 MiB limit."
                payload[opt_key] = val
        ok_m, m_val, m_err = _validate_mode_arg(arguments)
        if not ok_m:
            return None, m_err
        if m_val is not None:
            payload["mode"] = m_val
        return payload, ""

    if tool_name == "preflight_sarif":
        allowed = {"source", "sources", "manifest", "target_version", "file", "mode"}
        unknown = sorted(set(arguments.keys()) - allowed)
        if unknown:
            return None, "Unexpected argument(s) for preflight_sarif."
        has_source = arguments.get("source") is not None
        has_sources = arguments.get("sources") is not None
        if not has_source and not has_sources:
            return None, "preflight_sarif requires either 'source' or 'sources'."
        if has_source and has_sources:
            return None, "preflight_sarif accepts either 'source' or 'sources', not both."
        payload = {"op": "sarif"}
        if has_sources:
            ok_s, srcs, s_err = _validate_sources_arg(arguments.get("sources"))
            if not ok_s or srcs is None:
                return None, s_err
            payload["sources"] = srcs
        else:
            src = arguments.get("source")
            if type(src) is not str:
                return None, "Argument 'source' must be a string."
            if len(src.encode("utf-8")) > MAX_LINE_BYTES:
                return None, "Argument 'source' exceeds 1 MiB limit."
            payload["source"] = src
        for opt_key in ("manifest", "target_version", "file"):
            ok, val, err = _optional_str_arg(arguments, opt_key)
            if not ok:
                return None, err
            if val is not None:
                if len(val.encode("utf-8")) > MAX_LINE_BYTES:
                    return None, f"Argument '{opt_key}' exceeds 1 MiB limit."
                payload[opt_key] = val
        ok_m, m_val, m_err = _validate_mode_arg(arguments)
        if not ok_m:
            return None, m_err
        if m_val is not None:
            payload["mode"] = m_val
        return payload, ""

    if tool_name == "preflight_compat":
        allowed = {"source", "manifest", "target_version", "file"}
        unknown = sorted(set(arguments.keys()) - allowed)
        if unknown:
            return None, f"Unexpected argument(s) for {tool_name}."
        source = arguments.get("source")
        if type(source) is not str:
            return None, "Required argument 'source' must be a string."
        if len(source.encode("utf-8")) > MAX_LINE_BYTES:
            return None, "Argument 'source' exceeds 1 MiB limit."
        payload = {"op": "compat", "source": source}
        for opt_key in ("manifest", "target_version", "file"):
            ok, val, err = _optional_str_arg(arguments, opt_key)
            if not ok:
                return None, err
            if val is not None:
                if len(val.encode("utf-8")) > MAX_LINE_BYTES:
                    return None, f"Argument '{opt_key}' exceeds 1 MiB limit."
                payload[opt_key] = val
        return payload, ""

    if tool_name == "preflight_explain":
        allowed = {"text", "source"}
        unknown = sorted(set(arguments.keys()) - allowed)
        if unknown:
            return None, "Unexpected argument(s) for preflight_explain."
        text = arguments.get("text")
        if type(text) is not str:
            return None, "Required argument 'text' must be a string."
        if len(text.encode("utf-8")) > MAX_LINE_BYTES:
            return None, "Argument 'text' exceeds 1 MiB limit."
        payload = {"op": "explain", "text": text}
        ok, src_val, err = _optional_str_arg(arguments, "source")
        if not ok:
            return None, err
        if src_val is not None:
            if len(src_val.encode("utf-8")) > MAX_LINE_BYTES:
                return None, "Argument 'source' exceeds 1 MiB limit."
            payload["source"] = src_val
        return payload, ""

    if tool_name == "preflight_normalize":
        if set(arguments.keys()) != {"raw"}:
            return None, "preflight_normalize requires exactly 'raw'."
        raw = arguments.get("raw")
        if type(raw) is not str:
            return None, "Required argument 'raw' must be a string."
        if len(raw.encode("utf-8")) > MAX_LINE_BYTES:
            return None, "Argument 'raw' exceeds 1 MiB limit."
        return {"op": "normalize", "raw": raw}, ""

    return None, "Unknown tool requested."


def _handle_tools_call(
    params: Any,
    limiter: SlidingWindowRateLimiter,
    client: BloodSessionClient,
) -> dict[str, Any]:
    if not limiter.allow():
        return _tool_error("Rate limit exceeded; retry later.")

    if type(params) is not dict:
        return _tool_error("Invalid tool call parameters.")

    tool_name = params.get("name")
    if type(tool_name) is not str or tool_name not in TOOL_NAMES:
        return _tool_error("Unknown tool requested.")

    arguments = params.get("arguments")
    if type(arguments) is not dict:
        return _tool_error("Tool arguments must be a JSON object.")

    payload, arg_err = _build_session_payload(tool_name, arguments)
    if payload is None:
        return _tool_error(arg_err)

    try:
        resp = client.request(payload)
    except SessionBackendError as exc:
        return _tool_error(str(exc))

    exit_code = resp.get("exit_code")
    if exit_code in (0, 1):
        return _tool_success(resp)

    err_msg = resp.get("error", "Validation failed.")
    return _tool_error(sanitize_error_text(err_msg))


def _is_valid_rpc_id(val: Any) -> bool:
    return val is None or type(val) in (str, int)


def handle_request(
    req: Any,
    limiter: SlidingWindowRateLimiter,
    client: BloodSessionClient,
) -> dict[str, Any] | None:
    if type(req) is not dict:
        return _rpc_error(None, -32600, "Invalid Request: expected JSON object.")

    has_id = "id" in req
    req_id = req.get("id")
    if has_id and not _is_valid_rpc_id(req_id):
        return _rpc_error(None, -32600, "Invalid Request: invalid id.")

    if req.get("jsonrpc") != "2.0":
        return _rpc_error(req_id if has_id else None, -32600, "Invalid Request: jsonrpc must be '2.0'.")

    method = req.get("method")
    if type(method) is not str:
        return _rpc_error(req_id if has_id else None, -32600, "Invalid Request: method must be string.")

    if method == "notifications/initialized":
        if has_id and req_id is not None:
            return _rpc_result(req_id, {})
        return None

    if not has_id:
        return None

    if method == "initialize":
        params = req.get("params")
        client_proto = None
        if type(params) is dict:
            pv = params.get("protocolVersion")
            if type(pv) is str and pv in SUPPORTED_PROTOCOL_VERSIONS:
                client_proto = pv
        proto = client_proto or DEFAULT_PROTOCOL_VERSION
        return _rpc_result(
            req_id,
            {
                "protocolVersion": proto,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        )

    if method == "ping":
        return _rpc_result(req_id, {})

    if method == "tools/list":
        return _rpc_result(req_id, {"tools": TOOLS})

    if method == "tools/call":
        result = _handle_tools_call(req.get("params"), limiter, client)
        return _rpc_result(req_id, result)

    return _rpc_error(req_id, -32601, "Method not found.")


def main() -> int:
    limiter = SlidingWindowRateLimiter(RATE_LIMIT_MAX_CALLS, RATE_LIMIT_WINDOW_SEC)
    client = BloodSessionClient()
    try:
        while True:
            raw_line, oversized = read_bounded_line(sys.stdin.buffer)
            if raw_line is None:
                break
            if oversized:
                _write_json_rpc(
                    _rpc_error(None, -32600, "Invalid Request: line exceeds 1 MiB limit.")
                )
                continue
            if not raw_line.strip():
                continue

            try:
                req = parse_strict_json_bytes(raw_line)
            except (ValueError, RecursionError):
                _write_json_rpc(_rpc_error(None, -32700, "Parse error: invalid JSON."))
                continue

            try:
                resp = handle_request(req, limiter, client)
            except Exception:
                req_id = req.get("id") if type(req) is dict and _is_valid_rpc_id(req.get("id")) else None
                resp = _rpc_error(req_id, -32603, "Internal error.")

            if resp is not None:
                _write_json_rpc(resp)
    finally:
        client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
