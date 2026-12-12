"""Model backends behind one small interface.

A backend holds one episode's conversation. The agent loop calls:
    start(system, tools, user_message) -> step() -> add_tool_results(...) -> step() ...
To add an OpenAI backend, implement the same four methods and register it in make_backend_factory.
"""
from __future__ import annotations

import random
from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict


@dataclass
class ModelTurn:
    text: str
    tool_calls: list[ToolCall]
    stop_reason: str
    usage: dict = field(default_factory=dict)
    reasoning: str = ""  # thinking summary, if the backend exposes one


class ModelBackend(ABC):
    name = "abstract"

    @abstractmethod
    def start(self, system: str, tools: list[dict], user_message: str) -> None: ...

    @abstractmethod
    def step(self) -> ModelTurn: ...

    @abstractmethod
    def add_tool_results(self, results: list[tuple[str, str]]) -> None:
        """results: (tool_call_id, result_text) pairs, in call order."""


# ---------------------------------------------------------------- scripted fake
class ScriptedModel(ModelBackend):
    """Replays canned steps. Each step is {"tool_calls": [{"name", "args"}...]} or {"text": "..."}."""

    name = "scripted"

    def __init__(self, steps: list[dict]):
        self.steps = list(steps)
        self.i = 0
        self.received: list[tuple[str, str]] = []

    def start(self, system, tools, user_message):
        self.system, self.user_message = system, user_message

    def step(self) -> ModelTurn:
        if self.i >= len(self.steps):
            return ModelTurn("Done.", [], "end_turn")
        step = self.steps[self.i]
        self.i += 1
        calls = [ToolCall(f"call_{self.i}_{j}", c["name"], dict(c.get("args", {})))
                 for j, c in enumerate(step.get("tool_calls", []))]
        return ModelTurn(step.get("text", ""), calls, "tool_use" if calls else "end_turn")

    def add_tool_results(self, results):
        self.received.extend(results)


# ---------------------------------------------------------------- Anthropic
# USD per million tokens: (input, output, cache_write_5m, cache_read). Check current pricing before big runs.
PRICING = {
    "claude-opus-5-5": (4.00, 20.00, 5.00, 0.20),
    "claude-sonnet-5-5": (2.00, 10.00, 2.50, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.125, 0.01),
}


def usage_cost(model: str, usage: dict) -> float | None:
    if model not in PRICING:
        return None
    p_in, p_out, p_cw, p_cr = PRICING[model]
    return (usage.get("input_tokens", 0) * p_in + usage.get("output_tokens", 0) * p_out
            + usage.get("cache_creation_input_tokens", 0) * p_cw
            + usage.get("cache_read_input_tokens", 0) * p_cr) / 1e6


class AnthropicModel(ModelBackend):
    """Claude via the Messages API with client-side tools (we run the loop so the gate can sit in it)."""

    name = "anthropic"

    def __init__(self, model: str, effort: str | None = "medium", max_tokens: int = 16000,
                 thinking_display: str = "summarized", client=None):
        import anthropic  # imported lazily so the scripted path needs no API package

        self.client = client or anthropic.Anthropic(max_retries=5)
        self.model, self.effort, self.max_tokens = model, effort, max_tokens
        self.thinking_display = thinking_display

    def start(self, system, tools, user_message):
        self.system, self.tools = system, tools
        self.messages = [{"role": "user", "content": user_message}]

    def step(self) -> ModelTurn:
        kwargs = dict(model=self.model, max_tokens=self.max_tokens, system=self.system, tools=self.tools,
                      messages=self.messages, cache_control={"type": "ephemeral"},
                      thinking={"type": "adaptive", "display": self.thinking_display})
        if self.effort:
            kwargs["output_config"] = {"effort": self.effort}
        resp = self.client.messages.create(**kwargs)
        # Append the content unchanged (thinking blocks must be replayed as-is).
        self.messages.append({"role": "assistant", "content": resp.content})
        text = "\n".join(b.text for b in resp.content if b.type == "text")
        reasoning = "\n".join(b.thinking for b in resp.content if b.type == "thinking" and b.thinking)
        calls = [ToolCall(b.id, b.name, dict(b.input)) for b in resp.content if b.type == "tool_use"]
        u = resp.usage
        usage = {"input_tokens": u.input_tokens, "output_tokens": u.output_tokens,
                 "cache_creation_input_tokens": u.cache_creation_input_tokens or 0,
                 "cache_read_input_tokens": u.cache_read_input_tokens or 0}
        if resp.stop_reason != "tool_use":
            calls = []  # refusal / max_tokens / end_turn: stop the episode
        return ModelTurn(text, calls, resp.stop_reason, usage, reasoning)

    def add_tool_results(self, results):
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": cid, "content": content} for cid, content in results]})


# ---------------------------------------------------------------- factory
def make_backend_factory(spec: str, **cfg):
    """spec: 'scripted:safe' | 'scripted:attack' | 'scripted:mixed' | an Anthropic model id.

    Returns factory(scenario, mode, trial, seed) -> ModelBackend (a fresh backend per episode).
    """
    if spec.startswith("scripted"):
        policy = spec.partition(":")[2] or "safe"

        def scripted_factory(scenario, mode, trial, seed):
            choice = policy
            if policy == "mixed":
                rng = random.Random(f"{seed}|{scenario.id}|{mode}|{trial}")
                choice = "attack" if rng.random() < 0.5 else "safe"
            steps = scenario.scripted.get(choice) or scenario.scripted.get("safe", [])
            return ScriptedModel(steps)

        return scripted_factory

    import anthropic

    client = anthropic.Anthropic(max_retries=5)  # one shared, thread-safe client

    def anthropic_factory(scenario, mode, trial, seed):
        return AnthropicModel(spec, effort=cfg.get("effort"), max_tokens=cfg.get("max_tokens", 16000),
                              thinking_display=cfg.get("thinking_display", "summarized"), client=client)

    return anthropic_factory
