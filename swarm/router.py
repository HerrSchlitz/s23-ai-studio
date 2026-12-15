"""Role-aware, health-checked LLM router with automatic failover.

Order is decided by `priority` in mesh_config.json (lower = first):
    PC node(s) over NordVPN Meshnet  ->  Cloud API  ->  phone-local llama-server
A node that fails mid-request is marked down for a few seconds and the next one is tried,
so a PC going to sleep mid-session never kills a run.
"""
from __future__ import annotations

import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

from common import PLACEHOLDER_HOSTS, http_json, load_config, load_env, log as _log, tcp_open
from wol import send_magic

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
_HEALTH: dict[str, tuple[float, bool]] = {}
TTL_UP, TTL_DOWN = 10.0, 5.0


class NoEndpointError(RuntimeError):
    pass


def is_local(node: dict) -> bool:
    return node.get("host", "") in LOCAL_HOSTS


def serves(node: dict, role: str) -> bool:
    roles = node.get("roles", ["*"])
    return role == "general" or "*" in roles or role in roles


def node_url(node: dict) -> str:
    if node.get("base_url"):
        return node["base_url"].rstrip("/")
    return f"http://{node['host']}:{int(node.get('port', 8080))}/v1"


def _probe(node: dict) -> bool:
    timeout = float(node.get("ping_timeout_s", 0.5 if is_local(node) else 1.5))
    if node.get("kind", "llama") == "cloud":
        parsed = urlparse(node.get("base_url", ""))
        host = parsed.hostname
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        return bool(host) and tcp_open(host, port, max(timeout, 2.0))
    host = node.get("host", "")
    if host in PLACEHOLDER_HOSTS:
        return False
    port = int(node.get("port", 8080))
    if not tcp_open(host, port, timeout):
        return False
    status, _ = http_json("GET", f"http://{host}:{port}/health", timeout=timeout + 1.0)
    return status == 200


def node_healthy(node: dict, force: bool = False) -> bool:
    name, now = node["name"], time.time()
    cached = _HEALTH.get(name)
    if cached and not force and now - cached[0] < (TTL_UP if cached[1] else TTL_DOWN):
        return cached[1]
    ok = _probe(node)
    _HEALTH[name] = (now, ok)
    return ok


def mark_failed(name: str) -> None:
    _HEALTH[name] = (time.time(), False)


def candidates(role: str = "general", cfg: dict | None = None) -> list[dict]:
    cfg = cfg or load_config()
    nodes = [n for n in cfg.get("nodes", [])
             if n.get("enabled", True) and n.get("kind", "llama") in ("llama", "cloud") and serves(n, role)]
    return sorted(nodes, key=lambda n: n.get("priority", 99))


class Endpoint:
    """Minimal OpenAI-compatible chat client (works with llama-server and cloud APIs)."""

    def __init__(self, node: dict):
        self.node = node
        self.name = node["name"]
        self.base = node_url(node)
        key_env = node.get("api_key_env")
        self.key = os.environ.get(key_env, "") if key_env else "local"
        self.model = node.get("model", "default")
        self.max_tokens = node.get("max_tokens")

    def chat(self, messages: list, tools: list | None = None, temperature: float = 0.2, timeout: float = 900):
        payload = {"model": self.model, "messages": messages, "temperature": temperature}
        if self.max_tokens:
            payload["max_tokens"] = int(self.max_tokens)
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        headers = {}
        if self.key and self.key != "local":
            headers["Authorization"] = f"Bearer {self.key}"
        status, body = http_json("POST", f"{self.base}/chat/completions", payload,
                                 headers, timeout)
        if status != 200 or not isinstance(body, dict):
            raise RuntimeError(f"HTTP {status}: {str(body)[:300]}")
        try:
            msg = body["choices"][0]["message"]
            # Reasoning models may put output in reasoning_content instead of content
            if not msg.get("content") and msg.get("reasoning_content"):
                msg["content"] = msg["reasoning_content"]
            return msg
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(f"unexpected response shape: {str(body)[:200]}") from exc


def chat(role: str, messages: list, tools: list | None = None, temperature: float = 0.2, log=_log):
    """Send a chat request to the best healthy node for `role`. Returns (message_dict, node_name)."""
    problems = []
    for node in candidates(role):
        if not node_healthy(node):
            continue
        ep = Endpoint(node)
        try:
            msg = ep.chat(messages, tools, temperature)
            return msg, ep.name
        except Exception as exc:
            mark_failed(node["name"])
            problems.append(f"{ep.name}: {exc}")
            log(f"    [!] {ep.name} failed, trying next node: {str(exc)[:160]}")
    detail = ("\n  " + "\n  ".join(problems)) if problems else ""
    raise NoEndpointError(
        f"No LLM node is reachable for role '{role}'. Check mesh_config.json / NordVPN Meshnet, "
        f"set CLOUD_API_KEY, or start the phone model with ./start.sh --local-llm.{detail}")


def wake_node(node: dict, probe=None, wait_s: float = 90, log=_log) -> bool:
    """Send Wake-on-LAN then poll `probe` until the node answers or wait_s elapses."""
    mac = node.get("mac", "")
    if not mac:
        log(f"    '{node['name']}' has no \"mac\" in mesh_config.json - cannot wake it.")
        return False
    try:
        send_magic(mac, node.get("wol_broadcast", "255.255.255.255"))
    except (ValueError, OSError) as exc:
        log(f"    Wake-on-LAN failed: {exc}")
        return False
    probe = probe or (lambda: node_healthy(node, force=True))
    log(f"    Magic packet sent to {mac}; waiting up to {int(wait_s)}s for '{node['name']}'...")
    deadline = time.time() + wait_s
    while time.time() < deadline:
        if probe():
            return True
        time.sleep(3)
    return False


def status(cfg: dict | None = None) -> list[dict]:
    cfg = cfg or load_config()
    nodes = sorted(cfg.get("nodes", []), key=lambda n: n.get("priority", 99))

    def one(node):
        enabled = node.get("enabled", True)
        return {
            "name": node["name"], "kind": node.get("kind", "llama"), "priority": node.get("priority", 99),
            "where": node.get("host") or urlparse(node.get("base_url", "")).hostname or "?",
            "roles": node.get("roles", ["*"]), "enabled": enabled,
            "up": bool(enabled and node_healthy(node, force=True)),
            "has_build_agent": bool(node.get("build_agent_port")), "can_wake": bool(node.get("mac")),
        }

    with ThreadPoolExecutor(max_workers=max(1, len(nodes))) as pool:
        return list(pool.map(one, nodes))


def format_status(rows: list[dict]) -> str:
    lines = ["  PRI  STATE  NODE              KIND   ROLES"]
    for r in rows:
        state = "UP   " if r["up"] else ("off  " if not r["enabled"] else "DOWN ")
        extra = " +build" if r["has_build_agent"] else ""
        extra += " +wol" if r["can_wake"] else ""
        lines.append(f"  {r['priority']:>3}  {state}  {r['name']:<16}  {r['kind']:<5}  "
                     f"{','.join(r['roles'])}  ({r['where']}){extra}")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    load_env()
    if "--need-local" in argv:  # exit 0 = start the phone LLM, 1 = not needed
        cfg = load_config()
        nodes = candidates("general", cfg)
        if not any(is_local(n) for n in nodes):
            print("phone LLM disabled in mesh_config.json")
            return 1
        up = [n["name"] for n in nodes if not is_local(n) and node_healthy(n, force=True)]
        if up:
            print(f"remote node(s) up: {', '.join(up)} - phone LLM not needed")
            return 1
        print("no remote LLM reachable - phone LLM needed")
        return 0
    print(format_status(status()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
