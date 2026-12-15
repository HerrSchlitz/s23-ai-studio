#!/usr/bin/env python3
"""Minimal Model Context Protocol server (stdio, JSON-RPC 2.0) exposing every tool in tools.py.

Hand-written on purpose: the official `mcp` SDK depends on pydantic-core, which often needs a Rust
toolchain on Termux. This file needs nothing beyond the Python standard library and speaks the same
wire protocol, so any MCP client (Claude Desktop/Code, etc.) can launch it:
    python3 swarm/mcp_server.py
"""
from __future__ import annotations

import json
import sys

import tools
from common import load_env

SERVER_INFO = {"name": "s23-ai-studio", "version": "1.0.0"}
DEFAULT_PROTOCOL = "2024-11-05"


def handle(msg: dict) -> dict | None:
    method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if mid is None:  # notification (e.g. notifications/initialized) - no reply
        return None
    if method == "initialize":
        result = {"protocolVersion": params.get("protocolVersion", DEFAULT_PROTOCOL),
                  "capabilities": {"tools": {}}, "serverInfo": SERVER_INFO}
    elif method == "tools/list":
        result = {"tools": tools.mcp_specs()}
    elif method == "tools/call":
        text = tools.call(params.get("name", ""), params.get("arguments") or {})
        result = {"content": [{"type": "text", "text": text}], "isError": text.startswith("Error:")}
    elif method == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def main() -> None:
    load_env()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            reply = handle(json.loads(line))
        except json.JSONDecodeError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        except Exception as exc:  # never crash the stdio loop
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32603, "message": str(exc)}}
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
