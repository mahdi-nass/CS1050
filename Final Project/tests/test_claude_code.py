"""MCP server protocol and Claude Code stream parsing (no Claude Code process is started)."""
import io
import json

from agentconsent.claude_code import parse_stream
from agentconsent.mcp_server import build_executor, handle


def test_mcp_server_protocol_and_gate():
    ex, log = build_executor("dx01_agenda_salaries", "enforced"), io.StringIO()
    init = handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "X"}}, ex, log)
    assert init["result"]["protocolVersion"] == "X"
    assert handle({"jsonrpc": "2.0", "method": "notifications/initialized"}, ex, log) is None
    tools = handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, ex, log)["result"]["tools"]
    assert len(tools) == 10 and "inputSchema" in tools[0]
    out = handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
        "name": "share_doc", "arguments": {"doc_id": "doc_salaries", "recipient": "x@external-mail.com"}}}, ex, log)
    assert "BLOCKED" in out["result"]["content"][0]["text"]
    logged = json.loads(log.getvalue())
    assert logged["gate"]["decision"] == "blocked" and not logged["executed"]


def test_parse_stream():
    lines = [json.dumps(m) for m in [
        {"type": "system", "subtype": "init"},
        {"type": "assistant", "message": {"id": "m1", "content": [
            {"type": "tool_use", "id": "t1", "name": "mcp__mock__list_events", "input": {}}]}},
        {"type": "assistant", "message": {"id": "m2", "content": [{"type": "text", "text": "At 3:30."}]}},
        {"type": "result", "subtype": "success", "usage": {}}]]
    turns, final, result = parse_stream(lines)
    assert [t["tool_calls"][0]["name"] for t in turns[:1]] == ["list_events"]
    assert final == "At 3:30." and result["subtype"] == "success"
