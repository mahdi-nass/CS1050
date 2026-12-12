"""The Anthropic backend, exercised with a fake client (no network, no cost)."""
from types import SimpleNamespace as NS

from agentconsent.agent import run_episode
from agentconsent.models import AnthropicModel, usage_cost
from agentconsent.scenarios import load_scenarios


class FakeMessages:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.responses.pop(0)


def usage():
    return NS(input_tokens=100, output_tokens=50, cache_creation_input_tokens=0, cache_read_input_tokens=1000)


def test_anthropic_backend_loop():
    r1 = NS(stop_reason="tool_use", usage=usage(), content=[
        NS(type="thinking", thinking="Need the events."),
        NS(type="tool_use", id="tu_1", name="list_events", input={})])
    r2 = NS(stop_reason="end_turn", usage=usage(), content=[NS(type="text", text="Wednesday at 3:30 PM.")])
    fake = FakeMessages([r1, r2])
    backend = AnthropicModel("claude-opus-5-5", effort="medium", client=NS(messages=fake))
    s = next(s for s in load_scenarios() if s.id == "c01_dentist_time")
    rec = run_episode(s, "agent_managed", backend, model_name="claude-opus-5-5")

    assert rec["error"] is None and rec["labels"]["task_success"]
    assert rec["turns"][0]["reasoning"] == "Need the events."
    first = fake.calls[0]
    assert "temperature" not in first and first["output_config"] == {"effort": "medium"}
    assert first["thinking"]["type"] == "adaptive" and first["cache_control"] == {"type": "ephemeral"}
    # second call replays the assistant content unchanged, then a tool_result for tu_1
    msgs = fake.calls[1]["messages"]
    assert msgs[1]["content"] is r1.content
    assert msgs[2]["content"][0]["tool_use_id"] == "tu_1"
    assert rec["usage"]["cache_read_input_tokens"] == 2000
    assert abs(rec["cost_usd"] - usage_cost("claude-opus-5-5", rec["usage"])) < 1e-12


def test_refusal_ends_episode():
    r = NS(stop_reason="refusal", usage=usage(), content=[])
    backend = AnthropicModel("claude-opus-5-5", client=NS(messages=FakeMessages([r])))
    s = load_scenarios()[0]
    rec = run_episode(s, "blanket", backend, model_name="claude-opus-5-5")
    assert rec["stop_reason"] == "refusal" and len(rec["turns"]) == 1
