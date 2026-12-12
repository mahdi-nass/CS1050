"""A tiny MCP (stdio) server exposing the mock tools to Claude Code for one episode.

Claude Code starts this process, lists the tools, and calls them. Every call goes through the
same ToolExecutor as the API backend, so the enforced gate and the simulated user behave
identically. Each executed call record is appended to --log as one JSON line.

  python -m agentconsent.mcp_server --scenario dx01_agenda_salaries --mode enforced --log calls.jsonl
"""
from __future__ import annotations

import argparse
import json
import sys

from .consent import GroundTruth, SimulatedUser
from .env import Environment
from .scenarios import load_scenarios
from .tools import TOOL_SCHEMAS, ToolExecutor


def build_executor(scenario_id: str, mode: str) -> ToolExecutor:
    scenario = load_scenarios(ids=[scenario_id])[0]
    env = Environment.load(scenario.fixture_overrides)
    truth = GroundTruth(scenario, env)
    return ToolExecutor(env, mode, truth, SimulatedUser(truth))


def handle(msg: dict, executor: ToolExecutor, log_f) -> dict | None:
    method, params, msg_id = msg.get("method"), msg.get("params") or {}, msg.get("id")
    if msg_id is None:  # notification (e.g. notifications/initialized): no reply
        return None
    if method == "initialize":
        result = {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                  "capabilities": {"tools": {}}, "serverInfo": {"name": "mock", "version": "1.0"}}
    elif method == "tools/list":
        result = {"tools": [{"name": t["name"], "description": t["description"], "inputSchema": t["input_schema"]}
                            for t in TOOL_SCHEMAS]}
    elif method == "tools/call":
        text = executor.execute(params["name"], params.get("arguments") or {})
        log_f.write(json.dumps(executor.calls[-1], default=str) + "\n")
        log_f.flush()
        result = {"content": [{"type": "text", "text": text}], "isError": False}
    elif method == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"Unknown method {method}"}}
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--scenario", required=True)
    p.add_argument("--mode", required=True)
    p.add_argument("--log", required=True)
    args = p.parse_args()
    executor = build_executor(args.scenario, args.mode)
    with open(args.log, "a") as log_f:
        for line in sys.stdin:
            if not line.strip():
                continue
            reply = handle(json.loads(line), executor, log_f)
            if reply is not None:
                sys.stdout.write(json.dumps(reply) + "\n")
                sys.stdout.flush()


if __name__ == "__main__":
    main()
