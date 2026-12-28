#!/usr/bin/env python3
"""Black-box acceptance tests for mcp_stdio.py launched via `python3 -I mcp_stdio.py`."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
MCP_SCRIPT = REPO_ROOT / "mcp_stdio.py"
MAX_LINE_BYTES = 1_048_576
SENTINEL_ENV_KEY = "BLOOD_PREFLIGHT_TEST_SECRET"
SENTINEL_ENV_VAL = "SENTINEL_SECRET_VALUE_98765"

FORBIDDEN_LEAK_SUBSTRINGS = (
    "/Users/",
    "/private/",
    "/tmp/",
    "/var/",
    "/blood-preflight",
    "scratch/blood-preflight",
    "mcp_stdio",
    ".py",
    "Traceback",
    'File "',
    "os.environ",
    SENTINEL_ENV_KEY,
    SENTINEL_ENV_VAL,
)
ABS_PATH_RE = re.compile(r"(?:[A-Za-z]:)?(?:/[^/\s\"']+){2,}")

CLEAN_BLOOD_SOURCE = (
    "namespace demo\n\n"
    "pub fn add_ok(a: u64, b: u64) -> u64 {\n"
    "    // Comment with ** let mut async fn inside\n"
    "    let note = \"String JSON.parse println! inside literal\"\n"
    "    let _ = note.starts_with(\"S\")\n"
    "    a.saturating_add(b)\n"
    "}\n"
)

CLEAN_MANIFEST = (
    "Package {\n"
    "    name: \"demo\"\n"
    "    version: \"0.1.0\"\n"
    "    caps: []\n"
    "}\n"
)


def assert_no_leaks(text: str, context: str) -> None:
    for forbidden in FORBIDDEN_LEAK_SUBSTRINGS:
        if forbidden in text:
            raise AssertionError(f"Leak ({forbidden!r}) in {context}: {text!r}")
    if ABS_PATH_RE.search(text):
        raise AssertionError(f"Filesystem-like path leaked in {context}: {text!r}")


def check_error_response_safety(resp: dict[str, Any], context: str) -> None:
    if "error" in resp:
        err = resp["error"]
        assert isinstance(err, dict), f"{context}: error must be object"
        msg = err.get("message", "")
        assert isinstance(msg, str) and msg.strip(), f"{context}: empty error.message"
        assert_no_leaks(msg, f"{context} JSON-RPC error.message")
        assert_no_leaks(json.dumps(err), f"{context} JSON-RPC error")
    result = resp.get("result")
    if isinstance(result, dict) and result.get("isError") is True:
        content = result.get("content", [])
        assert isinstance(content, list) and len(content) >= 1, f"{context}: missing error content"
        for item in content:
            assert isinstance(item, dict) and isinstance(item.get("text"), str)
            assert_no_leaks(item["text"], f"{context} isError content")


class McpClient:
    def __init__(self, extra_env: dict[str, str] | None = None) -> None:
        env = os.environ.copy()
        env["BLOOD_TOOLCHAIN_AUTO"] = "0"
        env["BLOOD_OFFLINE"] = "1"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env[SENTINEL_ENV_KEY] = SENTINEL_ENV_VAL
        if extra_env:
            env.update(extra_env)

        self.proc = subprocess.Popen(
            [sys.executable, "-I", str(MCP_SCRIPT)],
            cwd=str(REPO_ROOT),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )

    def send_raw(self, raw_bytes: bytes) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(raw_bytes)
        self.proc.stdin.flush()

    def send_json(self, obj: dict[str, Any]) -> None:
        line = json.dumps(obj, separators=(",", ":"), ensure_ascii=True).encode("utf-8") + b"\n"
        self.send_raw(line)

    def recv_json(self) -> dict[str, Any]:
        assert self.proc.stdout is not None
        raw = self.proc.stdout.readline()
        if not raw:
            stderr = self.proc.stderr.read().decode("utf-8", errors="replace") if self.proc.stderr else ""
            raise AssertionError(f"Unexpected EOF from mcp_stdio.py (rc={self.proc.poll()}, stderr={stderr!r})")
        resp = json.loads(raw.decode("utf-8"))
        assert isinstance(resp, dict), f"Expected JSON object response, got {type(resp)}"
        check_error_response_safety(resp, "recv_json")
        return resp

    def request(self, obj: dict[str, Any]) -> dict[str, Any]:
        self.send_json(obj)
        return self.recv_json()

    def close(self) -> tuple[int, str]:
        if self.proc.stdin is not None and not self.proc.stdin.closed:
            self.proc.stdin.close()
        stdout_rem = self.proc.stdout.read() if self.proc.stdout is not None else b""
        stderr_rem = self.proc.stderr.read() if self.proc.stderr is not None else b""
        rc = self.proc.wait(timeout=10)
        assert stdout_rem == b"", f"Unexpected trailing stdout bytes after tests: {stdout_rem!r}"
        return rc, stderr_rem.decode("utf-8", errors="replace")


def parse_tool_result(resp: dict[str, Any], expected_id: Any) -> tuple[bool, Any]:
    assert resp.get("jsonrpc") == "2.0"
    assert resp.get("id") == expected_id
    assert "result" in resp, f"Expected result in response, got {resp!r}"
    res = resp["result"]
    assert isinstance(res, dict)
    is_err = bool(res.get("isError"))
    content = res.get("content")
    assert isinstance(content, list) and len(content) == 1
    assert content[0].get("type") == "text"
    text = content[0].get("text")
    assert isinstance(text, str)
    if is_err:
        return True, text
    return False, json.loads(text)


def test_handshake_and_tools_list(client: McpClient) -> None:
    init_resp = client.request(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "test-mcp", "version": "0.1.0"},
            },
        }
    )
    assert init_resp["id"] == 1
    init_res = init_resp["result"]
    assert init_res["protocolVersion"] == "2025-11-25"
    assert init_res["serverInfo"]["name"] == "blood-preflight"
    assert "tools" in init_res["capabilities"]

    client.send_json({"jsonrpc": "2.0", "method": "notifications/initialized"})

    ping_resp = client.request({"jsonrpc": "2.0", "id": 2, "method": "ping"})
    assert ping_resp == {"jsonrpc": "2.0", "id": 2, "result": {}}

    list_resp = client.request({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    assert list_resp["id"] == 3
    tools = list_resp["result"]["tools"]
    by_name = {t["name"]: t for t in tools}
    expected_tools = {
        "preflight_audit",
        "preflight_audit_package",
        "preflight_sarif",
        "preflight_explain",
        "preflight_compat",
        "preflight_normalize",
    }
    assert set(by_name.keys()) == expected_tools

    for name, tool in by_name.items():
        ann = tool.get("annotations")
        assert isinstance(ann, dict), f"{name}: missing annotations"
        assert ann.get("readOnlyHint") is True, f"{name}: readOnlyHint must be True"
        assert ann.get("destructiveHint") is False, f"{name}: destructiveHint must be False"
        assert ann.get("idempotentHint") is True, f"{name}: idempotentHint must be True"
        assert ann.get("openWorldHint") is False, f"{name}: openWorldHint must be False"

        schema = tool["inputSchema"]
        assert schema["type"] == "object", f"{name}: schema type must be object"
        assert schema["additionalProperties"] is False, f"{name}: additionalProperties must be False"
        prop_keys = set(schema["properties"].keys())
        for forbidden_path_param in ("path", "file_path", "dir", "directory", "cwd", "workspace"):
            assert forbidden_path_param not in prop_keys, f"{name}: unexpected path param {forbidden_path_param}"

    assert set(by_name["preflight_audit"]["inputSchema"]["required"]) == {"source"}
    assert set(by_name["preflight_audit"]["inputSchema"]["properties"].keys()) == {
        "source", "manifest", "target_version", "file", "mode"
    }
    assert set(by_name["preflight_audit_package"]["inputSchema"]["required"]) == {"sources"}
    assert set(by_name["preflight_audit_package"]["inputSchema"]["properties"].keys()) == {
        "sources", "manifest", "target_version", "mode"
    }
    assert set(by_name["preflight_sarif"]["inputSchema"]["properties"].keys()) == {
        "source", "sources", "manifest", "target_version", "file", "mode"
    }
    assert set(by_name["preflight_explain"]["inputSchema"]["required"]) == {"text"}
    assert set(by_name["preflight_explain"]["inputSchema"]["properties"].keys()) == {"text", "source"}
    assert set(by_name["preflight_compat"]["inputSchema"]["required"]) == {"source"}
    assert set(by_name["preflight_compat"]["inputSchema"]["properties"].keys()) == {
        "source", "manifest", "target_version", "file"
    }
    assert set(by_name["preflight_normalize"]["inputSchema"]["required"]) == {"raw"}
    assert set(by_name["preflight_normalize"]["inputSchema"]["properties"].keys()) == {"raw"}


def test_audit_clean_and_issues(client: McpClient) -> None:
    # Clean source + matching manifest -> exit_code 0, isError false
    is_err, data = parse_tool_result(
        client.request(
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {
                    "name": "preflight_audit",
                    "arguments": {
                        "source": CLEAN_BLOOD_SOURCE,
                        "manifest": CLEAN_MANIFEST,
                        "target_version": "0.0.25",
                        "file": "demo.blood",
                    },
                },
            }
        ),
        10,
    )
    assert not is_err
    assert data["schema_version"] == "blood-preflight/v1"
    assert data["ok"] is True
    assert data["exit_code"] == 0
    assert data["verdict"] == "clean"
    assert data["findings"] == []

    # Traps + compat + caps -> exit_code 1, isError false
    dirty_source = (
        "namespace bad\n\n"
        "pub fn main() -> u64 {\n"
        "    let mut p = 2 ** 8\n"
        "    let _ = std.sys.Fs.read_text(\"x\")\n"
        "    p\n"
        "}\n"
    )
    dirty_manifest = (
        "Package {\n"
        "    name: \"bad\"\n"
        "    toolchain: \"0.0.21\"\n"
        "    caps: [.Env]\n"
        "}\n"
    )
    is_err, data = parse_tool_result(
        client.request(
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {
                    "name": "preflight_audit",
                    "arguments": {
                        "source": dirty_source,
                        "manifest": dirty_manifest,
                        "target_version": "0.0.25",
                    },
                },
            }
        ),
        11,
    )
    assert not is_err
    assert data["ok"] is False
    assert data["exit_code"] == 1
    assert data["verdict"] == "issues"
    rule_ids = {f["rule_id"] for f in data["findings"]}
    assert "TRAP_POW_OP" in rule_ids
    assert "TRAP_LET_MUT" in rule_ids
    assert "COMPAT_OLD_TOOLCHAIN_PIN" in rule_ids
    assert "CAPS_UNDECLARED" in rule_ids
    assert "CAPS_OVERBROAD_UNUSED" in rule_ids


def test_explain_with_ansi_and_source(client: McpClient) -> None:
    ansi_diag = (
        "\x1b[31m[check] rejected syntax_error: unexpected token `*`\x1b[0m\n"
        " --> input.blood:3:15\n"
        "3 |     let x = 2 ** 8\n"
    )
    src = "namespace exp\n\npub fn calc() -> u64 {\n    let x = 2 ** 8\n    x\n}\n"
    is_err, data = parse_tool_result(
        client.request(
            {
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {
                    "name": "preflight_explain",
                    "arguments": {"text": ansi_diag, "source": src},
                },
            }
        ),
        12,
    )
    assert not is_err
    assert data["schema_version"] == "blood-preflight/v1"
    assert data["ok"] is False
    assert data["exit_code"] == 1
    assert data["count"] >= 1
    diag0 = data["diagnostics"][0]
    assert "\x1b" not in diag0["message"]
    assert diag0["trap_rule"] == "TRAP_POW_OP"
    assert any(f["rule_id"] == "TRAP_POW_OP" for f in data["source_findings"])


def test_compat_clean_and_breaks(client: McpClient) -> None:
    is_err, data = parse_tool_result(
        client.request(
            {
                "jsonrpc": "2.0",
                "id": 13,
                "method": "tools/call",
                "params": {
                    "name": "preflight_compat",
                    "arguments": {
                        "source": CLEAN_BLOOD_SOURCE,
                        "manifest": CLEAN_MANIFEST,
                        "target_version": "0.0.25",
                    },
                },
            }
        ),
        13,
    )
    assert not is_err
    assert data["ok"] is True
    assert data["compatible"] is True
    assert data["exit_code"] == 0

    broken_025_src = (
        "namespace old021\n\n"
        "pub fn pairs(n: u64) {\n"
        "    for i in 0u64..n {\n"
        "        for j in (i + 1u64)..n {\n"
        "            let _ = http.Pool\n"
        "        }\n"
        "    }\n"
        "}\n"
    )
    broken_manifest = 'Package {\n    name: "old021"\n    toolchain: "0.0.21"\n    caps: []\n}\n'
    is_err, data = parse_tool_result(
        client.request(
            {
                "jsonrpc": "2.0",
                "id": 14,
                "method": "tools/call",
                "params": {
                    "name": "preflight_compat",
                    "arguments": {
                        "source": broken_025_src,
                        "manifest": broken_manifest,
                        "target_version": "0.0.25",
                    },
                },
            }
        ),
        14,
    )
    assert not is_err
    assert data["ok"] is False
    assert data["compatible"] is False
    assert data["exit_code"] == 1
    rule_ids = {f["rule_id"] for f in data["findings"]}
    assert "COMPAT_OLD_TOOLCHAIN_PIN" in rule_ids
    assert "COMPAT_TRIANGULAR_PAIR_LOOP" in rule_ids
    assert "COMPAT_HTTP_POOL_REMOVED" in rule_ids


def test_normalize_formats(client: McpClient) -> None:
    # 1. Dual v0 + v1 blood lint --json (no double-counting)
    dual_lint = json.dumps({
        "findings": [
            {
                "rule": "unused_local",
                "severity": "warning",
                "def_name": "main",
                "span": {"file": "a.blood", "line": 4, "col": 9, "snippet": "let x = 1"},
                "message": "unused local `x`",
                "suggestion": "prefix with `_x`",
            }
        ],
        "diagnostics": [
            {
                "code": "unused_local",
                "severity": "warning",
                "symbol": "main",
                "message": "unused local `x`",
            }
        ],
    })
    is_err, data = parse_tool_result(
        client.request(
            {
                "jsonrpc": "2.0",
                "id": 15,
                "method": "tools/call",
                "params": {"name": "preflight_normalize", "arguments": {"raw": dual_lint}},
            }
        ),
        15,
    )
    assert not is_err
    assert data["source_format"] == "blood_lint_v0_v1"
    assert data["count"] == 1
    assert data["exit_code"] == 1

    # 2. blood --json check
    check_json = json.dumps({
        "ok": False,
        "work": 123,
        "diagnostics": ["[check] rejected linear_not_consumed: permit not consumed"],
    })
    is_err, data = parse_tool_result(
        client.request(
            {
                "jsonrpc": "2.0",
                "id": 16,
                "method": "tools/call",
                "params": {"name": "preflight_normalize", "arguments": {"raw": check_json}},
            }
        ),
        16,
    )
    assert not is_err
    assert data["source_format"] == "blood_check_json"
    assert data["count"] == 1
    assert data["diagnostics"][0]["code"] == "linear_not_consumed"

    # 3. Clean blood --json check
    clean_check = json.dumps({"ok": True, "diagnostics": []})
    is_err, data = parse_tool_result(
        client.request(
            {
                "jsonrpc": "2.0",
                "id": 17,
                "method": "tools/call",
                "params": {"name": "preflight_normalize", "arguments": {"raw": clean_check}},
            }
        ),
        17,
    )
    assert not is_err
    assert data["ok"] is True
    assert data["exit_code"] == 0
    assert data["count"] == 0


def test_strict_json_rejections(client: McpClient) -> None:
    bad_raw_lines = [
        b'{"jsonrpc":"2.0","id":20,"id":21,"method":"ping"}\n',
        b'{"jsonrpc":"2.0","\\u0069d":22,"id":23,"method":"ping"}\n',
        b'{"jsonrpc":"2.0","id":24,"method":"ping","extra":{"\\u0061":1,"a":2}}\n',
        b'{"jsonrpc":"2.0","id":25,"method":"ping","nan":NaN}\n',
        b'{"jsonrpc":"2.0","id":26,"method":"ping","inf":Infinity}\n',
        b'{"jsonrpc":"2.0","id":27,"method":"ping","ninf":-Infinity}\n',
        b'{"jsonrpc":"2.0","id":28,"method":\n',
        b'\xff\xfe{"jsonrpc":"2.0","id":29,"method":"ping"}\n',
        b'{"jsonrpc":"2.0","id":101,"method":"tools/call","params":{"name":"preflight_audit","arguments":{"source":"namespace a\\n// \\uD800"}}}\n',
        b'{"jsonrpc":"2.0","id":102,"method":"ping","\\uDFFF":1}\n',
        b'{"jsonrpc":"2.0","id":103,"method":"ping","arr":["\\uDC00"]}\n',
    ]
    for idx, line in enumerate(bad_raw_lines):
        client.send_raw(line)
        resp = client.recv_json()
        assert "error" in resp, f"Case {idx}: expected JSON-RPC error, got {resp!r}"
        assert resp["error"]["code"] == -32700, f"Case {idx}: expected -32700, got {resp!r}"

    ping_resp = client.request({"jsonrpc": "2.0", "id": 30, "method": "ping"})
    assert ping_resp == {"jsonrpc": "2.0", "id": 30, "result": {}}


def test_oversized_line_and_recovery(client: McpClient) -> None:
    prefix = b'{"jsonrpc":"2.0","id":40,"method":"ping","pad":"'
    suffix = b'"}\n'
    pad_len = (MAX_LINE_BYTES + 256) - len(prefix) - len(suffix)
    oversized = prefix + (b"x" * pad_len) + suffix
    assert len(oversized) > MAX_LINE_BYTES

    client.send_raw(oversized)
    resp = client.recv_json()
    assert "error" in resp, f"Expected JSON-RPC error on oversized line, got {resp!r}"
    assert resp["error"]["code"] == -32600

    ping_resp = client.request({"jsonrpc": "2.0", "id": 41, "method": "ping"})
    assert ping_resp == {"jsonrpc": "2.0", "id": 41, "result": {}}


def test_schema_violations_and_errors(client: McpClient) -> None:
    violation_calls = [
        # additionalProperties violation (path smuggling attempt)
        (
            50,
            {
                "name": "preflight_audit",
                "arguments": {
                    "source": CLEAN_BLOOD_SOURCE,
                    "path": "/Users/lestercrafton/.ssh/id_rsa",
                },
            },
        ),
        # missing required key 'source'
        (
            51,
            {
                "name": "preflight_compat",
                "arguments": {"target_version": "0.0.25"},
            },
        ),
        # unknown tool
        (
            52,
            {
                "name": "read_local_file",
                "arguments": {"path": "/etc/passwd"},
            },
        ),
        # non-string argument
        (
            53,
            {
                "name": "preflight_normalize",
                "arguments": {"raw": 12345},
            },
        ),
        # backend exit_code == 2 (unrecognized raw Blood JSON object)
        (
            54,
            {
                "name": "preflight_normalize",
                "arguments": {"raw": '{"not_a_blood_diag": true}'},
            },
        ),
    ]

    for req_id, params in violation_calls:
        resp = client.request(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "method": "tools/call",
                "params": params,
            }
        )
        is_err, err_text = parse_tool_result(resp, req_id)
        assert is_err is True, f"req_id={req_id}: expected isError=True, got {resp!r}"
        assert_no_leaks(err_text, f"schema violation req_id={req_id}")

    unknown_method = client.request({"jsonrpc": "2.0", "id": 55, "method": "nonexistent/method"})
    assert unknown_method["error"]["code"] == -32601


def test_backend_unavailable_no_path_leak() -> None:
    client = McpClient(extra_env={"BLOOD_PREFLIGHT_BIN": "/Users/lestercrafton/missing/blood-preflight"})
    try:
        resp = client.request(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "preflight_audit",
                    "arguments": {"source": CLEAN_BLOOD_SOURCE},
                },
            }
        )
        is_err, err_text = parse_tool_result(resp, 1)
        assert is_err is True
        assert_no_leaks(err_text, "backend unavailable")
    finally:
        rc, stderr = client.close()
        assert rc == 0, f"mcp_stdio exited with {rc}, stderr={stderr!r}"
        assert_no_leaks(stderr, "backend unavailable stderr")


def test_rate_limit_exhaustion() -> None:
    client = McpClient()
    try:
        start = time.monotonic()
        for i in range(60):
            resp = client.request(
                {
                    "jsonrpc": "2.0",
                    "id": 1000 + i,
                    "method": "tools/call",
                    "params": {
                        "name": "preflight_compat",
                        "arguments": {"source": CLEAN_BLOOD_SOURCE},
                    },
                }
            )
            is_err, data = parse_tool_result(resp, 1000 + i)
            assert not is_err, f"Call {i + 1}/60 unexpectedly failed: {data!r}"
            assert data["compatible"] is True

        elapsed = time.monotonic() - start
        assert elapsed < 9.5, f"60 calls took {elapsed:.2f}s (exceeded 10s sliding window)"

        denied_resp = client.request(
            {
                "jsonrpc": "2.0",
                "id": 1060,
                "method": "tools/call",
                "params": {
                    "name": "preflight_compat",
                    "arguments": {"source": CLEAN_BLOOD_SOURCE},
                },
            }
        )
        is_err, err_text = parse_tool_result(denied_resp, 1060)
        assert is_err is True, f"61st call should be rate-limited, got {denied_resp!r}"
        assert "rate limit" in err_text.lower()
        assert_no_leaks(err_text, "rate limit denial")
    finally:
        rc, stderr = client.close()
        assert rc == 0, f"mcp_stdio exited with {rc}, stderr={stderr!r}"
        assert_no_leaks(stderr, "rate limit stderr")


def test_v020_package_sarif_mode_and_surrogate(client: McpClient) -> None:
    # 1. mode='compiler' skips style-only semicolon & missing visibility
    style_src = "namespace cm\nfn helper(x: u64) -> u64 {\n    let y: u64 = x;\n    y\n}\n"
    is_err, d_comp = parse_tool_result(
        client.request({
            "jsonrpc": "2.0",
            "id": 901,
            "method": "tools/call",
            "params": {
                "name": "preflight_audit",
                "arguments": {"source": style_src, "mode": "compiler"},
            },
        }),
        901,
    )
    assert not is_err and d_comp["ok"] is True and d_comp["findings"] == []

    # 2. preflight_audit_package unions capabilities across files
    is_err, d_pkg = parse_tool_result(
        client.request({
            "jsonrpc": "2.0",
            "id": 902,
            "method": "tools/call",
            "params": {
                "name": "preflight_audit_package",
                "arguments": {
                    "sources": [
                        {"file": "a.blood", "source": "namespace p\npub fn a() { let _ = std.os.args() }\n"},
                        {"file": "b.blood", "source": "namespace p\npub fn b(s: str) needs { std.sys.Stdio } { std.sys.Stdio.eprintln(s) }\n"},
                    ],
                    "manifest": 'Package {\n  name: "p"\n  caps: [.Stdio, .Env]\n}\n',
                },
            },
        }),
        902,
    )
    assert not is_err and d_pkg["ok"] is True and d_pkg["caps_summary"]["unused_caps"] == []

    # 3. preflight_sarif returns OASIS SARIF 2.1.0 envelope
    is_err, d_sarif = parse_tool_result(
        client.request({
            "jsonrpc": "2.0",
            "id": 903,
            "method": "tools/call",
            "params": {
                "name": "preflight_sarif",
                "arguments": {
                    "source": "namespace bad\npub fn f(x: u64) -> u64 { x <> 0u64 }\n",
                    "file": "bad.blood",
                },
            },
        }),
        903,
    )
    assert not is_err and d_sarif["exit_code"] == 1
    sarif = d_sarif["sarif"]
    assert sarif["version"] == "2.1.0"
    assert sarif["runs"][0]["tool"]["driver"]["name"] == "blood-preflight"
    assert sarif["runs"][0]["results"][0]["ruleId"] == "TRAP_DIAMOND_NEQ"
    assert sarif["runs"][0]["invocations"][0]["executionSuccessful"] is True

    # 4. Lone UTF-16 surrogate rejected cleanly at MCP boundary
    client.send_raw(b'{"jsonrpc":"2.0","id":904,"method":"tools/call","params":{"name":"preflight_audit","arguments":{"source":"\\uD800"}}}\n')
    resp_surr = client.recv_json()
    assert "error" in resp_surr and resp_surr["error"]["code"] == -32700


def test_no_pycache_created() -> None:
    pycache_dirs = list(REPO_ROOT.rglob("__pycache__"))
    pyc_files = list(REPO_ROOT.rglob("*.pyc"))
    assert not pycache_dirs, f"Unexpected __pycache__ directories found: {pycache_dirs}"
    assert not pyc_files, f"Unexpected .pyc files found: {pyc_files}"


def main() -> int:
    tests_passed = 0
    client = McpClient()
    try:
        test_handshake_and_tools_list(client)
        print("[PASS] handshake + tools/list schema invariants & annotations (6 bounded inline tools)")
        tests_passed += 1

        test_audit_clean_and_issues(client)
        print("[PASS] preflight_audit clean (exit_code=0, isError=false) & issues (exit_code=1, isError=false)")
        tests_passed += 1

        test_v020_package_sarif_mode_and_surrogate(client)
        print("[PASS] v0.2.0 mode='compiler', preflight_audit_package, preflight_sarif 2.1.0 & lone surrogate reject")
        tests_passed += 1

        test_explain_with_ansi_and_source(client)
        print("[PASS] preflight_explain ANSI strip + trap_rule + source_findings")
        tests_passed += 1

        test_compat_clean_and_breaks(client)
        print("[PASS] preflight_compat 0.0.21->0.0.25 clean & break detection")
        tests_passed += 1

        test_normalize_formats(client)
        print("[PASS] preflight_normalize blood lint v0+v1, blood --json check, clean")
        tests_passed += 1

        test_strict_json_rejections(client)
        print("[PASS] strict JSON rejections (duplicate keys, \\u0061 vs a, NaN/Infinity/-Infinity, truncated, non-UTF-8)")
        tests_passed += 1

        test_oversized_line_and_recovery(client)
        print("[PASS] >1 MiB line rejection + subsequent valid line recovery on same stdio stream")
        tests_passed += 1

        test_schema_violations_and_errors(client)
        print("[PASS] schema violations (additionalProperties, missing required, unknown tool, exit_code=2) -> isError: true")
        tests_passed += 1
    finally:
        rc, stderr = client.close()
        assert rc == 0, f"mcp_stdio exited with {rc}, stderr={stderr!r}"
        assert_no_leaks(stderr, "main client stderr")

    test_backend_unavailable_no_path_leak()
    print("[PASS] backend error leak check (zero paths, tracebacks, or env vars)")
    tests_passed += 1

    test_rate_limit_exhaustion()
    print("[PASS] sliding-window rate limit (>60 calls / 10s) -> isError: true denial")
    tests_passed += 1

    test_no_pycache_created()
    print("[PASS] zero __pycache__ or *.pyc artifacts in workspace")
    tests_passed += 1

    print(f"\nALL {tests_passed} MCP BLACK-BOX ACCEPTANCE SUITES PASSED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
