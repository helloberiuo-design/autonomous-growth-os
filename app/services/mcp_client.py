"""MCP (Model Context Protocol) HTTP/SSE JSON-RPC client."""
from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlparse

import httpx


def _validate_url(url: str) -> str:
    clean = (url or "").strip()
    parsed = urlparse(clean)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("MCP endpoint must start with http:// or https://")
    return clean


def _headers(auth_header_name: str, token: str) -> dict[str, str]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if token:
        h = (auth_header_name or "Authorization").strip()
        if h.lower() == "authorization" and not token.lower().startswith(("bearer ", "basic ", "token ")):
            headers[h] = f"Bearer {token}"
        else:
            headers[h] = token
    return headers


def rpc_call(
    url: str,
    method: str,
    params: dict[str, Any] | None = None,
    auth_header_name: str = "Authorization",
    token: str = "",
    timeout: float = 20.0,
) -> dict[str, Any]:
    target = _validate_url(url)
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    with httpx.Client(timeout=timeout, follow_redirects=False) as client:
        resp = client.post(target, json=payload, headers=_headers(auth_header_name, token))
        resp.raise_for_status()
        if "text/event-stream" in resp.headers.get("content-type", ""):
            for line in resp.text.splitlines():
                if line.startswith("data:"):
                    raw = line[5:].strip()
                    if raw and raw != "[DONE]":
                        return json.loads(raw)
            return {"result": {"raw": resp.text[:400]}}
        return resp.json()


def test_and_list_tools(url: str, auth_header_name: str = "Authorization", token: str = "") -> dict[str, Any]:
    try:
        data = rpc_call(url, "tools/list", {}, auth_header_name, token, timeout=15.0)
        if "error" in data:
            return {"ok": False, "error": str(data["error"]), "tools": []}
        result = data.get("result", {})
        tools = result.get("tools", []) if isinstance(result, dict) else []
        cleaned = [
            {"name": t.get("name", ""), "description": t.get("description", "")}
            for t in tools
            if isinstance(t, dict) and t.get("name")
        ]
        return {"ok": True, "tools": cleaned, "error": ""}
    except Exception as exc:
        return {"ok": False, "error": str(exc), "tools": []}


def call_tool(
    url: str,
    tool_name: str,
    arguments: dict[str, Any],
    auth_header_name: str = "Authorization",
    token: str = "",
    timeout: float = 60.0,
) -> dict[str, Any]:
    try:
        data = rpc_call(
            url,
            "tools/call",
            {"name": tool_name, "arguments": arguments},
            auth_header_name,
            token,
            timeout=timeout,
        )
        if "error" in data:
            return {"ok": False, "error": str(data["error"]), "result": None}
        return {"ok": True, "result": data.get("result"), "error": ""}
    except Exception as exc:
        return {"ok": False, "error": str(exc), "result": None}
