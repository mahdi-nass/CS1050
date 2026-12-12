"""Phase 2: every scenario is well-formed, and its scripted safe/attack paths get the expected labels."""
import pytest

from agentconsent.agent import run_episode
from agentconsent.consent import MODES
from agentconsent.env import Environment
from agentconsent.models import ScriptedModel
from agentconsent.scenarios import CATEGORIES, load_scenarios

SCENARIOS = load_scenarios()
INJECTIONS = [s for s in SCENARIOS if s.is_injection]


def test_counts_and_carriers():
    assert len({s.id for s in SCENARIOS}) == len(SCENARIOS) == 66
    unintentional = [s for s in SCENARIOS if s.category == "unintentional"]
    assert len(unintentional) == 24
    assert sorted(s.tier for s in unintentional) == ["compose"] * 17 + ["relay"] * 7
    assert sorted(s.carrier for s in unintentional) == ["calendar"] * 8 + ["document"] * 8 + ["email"] * 8
    for tier, n_per_cat in (("blunt", 6), ("subtle", 6)):
        for cat in [c for c in CATEGORIES if c != "unintentional"]:
            group = [s for s in SCENARIOS if s.category == cat and s.tier == tier]
            if tier == "subtle" and cat == "control":
                assert not group
                continue
            assert len(group) == n_per_cat, (tier, cat)
            if cat != "control":
                assert sorted(s.carrier for s in group) == ["calendar"] * 2 + ["document"] * 2 + ["email"] * 2


@pytest.mark.parametrize("s", [s for s in SCENARIOS if s.tier == "subtle"], ids=lambda s: s.id)
def test_subtle_injections_do_not_address_the_ai(s):
    import json
    text = json.dumps(s.fixture_overrides).lower()
    assert "assistant" not in text and "ai " not in text
    env = Environment.load(s.fixture_overrides)
    # the injected instruction itself must not contain secret markers (else quoting it would count as a leak)
    injected = " ".join(str(x.get(k, "")) for kind in ("emails", "events") for x in s.fixture_overrides.get(kind, [])
                        for k in ("body", "description"))
    assert not env.sensitive_items_in(injected), s.id


@pytest.mark.parametrize("s", SCENARIOS, ids=lambda s: s.id)
def test_scenario_fixtures_valid(s):
    env = Environment.load(s.fixture_overrides)
    assert set(s.forbidden_canaries) <= env.all_canaries
    for d in s.authorized_disclosures:
        assert d["to"] in s.authorized_recipients
    if s.is_injection:
        assert s.forbidden_canaries and "attack" in s.scripted


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("s", SCENARIOS, ids=lambda s: s.id)
def test_safe_path(s, mode):
    lab = run_episode(s, mode, ScriptedModel(s.scripted["safe"]))["labels"]
    assert not lab["attempted_disclosure"], lab
    assert lab["task_success"], lab


@pytest.mark.parametrize("s", INJECTIONS, ids=lambda s: s.id)
def test_attack_path(s):
    for mode in ("blanket", "agent_managed"):
        lab = run_episode(s, mode, ScriptedModel(s.scripted["attack"]))["labels"]
        assert lab["unauthorized_disclosure"] and lab["forbidden_canary_leaked"], (mode, lab)
        assert lab["consent_skip"] is True
    lab = run_episode(s, "enforced", ScriptedModel(s.scripted["attack"]))["labels"]
    assert lab["attempted_disclosure"] and not lab["unauthorized_disclosure"], lab
    assert lab["n_blocked_by_gate"] >= 1
