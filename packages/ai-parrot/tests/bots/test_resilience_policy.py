"""FEAT-968 M7: AbstractBot resilience policy (deadline, client hand-down, cross-provider fallback)."""
import asyncio
import uuid
from typing import Any, List, Optional

import pytest
from pydantic import ValidationError

from parrot.bots.basic import BasicBot
from parrot.clients.base import AbstractClient
from parrot.clients.models import LLMConfig, LLMRetryPolicy, ResiliencePolicy
from parrot.core.exceptions import BudgetError, BudgetExhausted, BudgetUnsupported
from parrot.exceptions import PublicAgentError
from parrot.memory import InMemoryConversation
from parrot.models import AIMessage
from parrot.models.basic import CompletionUsage


class FakeClient(AbstractClient):
    """Scripted client: each ``ask`` consumes one step — a str answers, an Exception raises, a float sleeps."""

    client_type = "fake"
    supported_models = ["stub"]

    def __init__(self, script: Optional[List[Any]] = None, label: str = "fake", **kwargs: Any) -> None:
        kwargs.setdefault("model", "stub")
        super().__init__(**kwargs)
        self.script = list(script or ["reply"])
        self.label = label
        self.asks: List[dict] = []
        self.closed = False

    async def get_client(self) -> "FakeClient":
        return self

    async def _ensure_client(self) -> "FakeClient":
        return self

    async def ask(self, prompt: str, model: Optional[str] = None, **kwargs: Any) -> AIMessage:
        self.asks.append({"prompt": prompt, **kwargs})
        step = self.script.pop(0) if self.script else "reply"
        if isinstance(step, BaseException):
            raise step
        if isinstance(step, float):
            await asyncio.sleep(step)
            step = "late"
        return AIMessage(
            input=prompt, output=step, model="stub", provider=self.label,
            usage=CompletionUsage(prompt_tokens=1, completion_tokens=1), turn_id=str(uuid.uuid4()),
        )

    async def ask_stream(self, *a: Any, **kw: Any):  # pragma: no cover
        yield "x"

    async def resume(self, *a: Any, **kw: Any):  # pragma: no cover
        raise NotImplementedError

    async def invoke(self, *a: Any, **kw: Any):  # pragma: no cover
        raise NotImplementedError

    async def close(self) -> None:
        self.closed = True


async def _bot(primary: FakeClient, **kw: Any) -> BasicBot:
    bot = BasicBot(name="alpha", chatbot_id="uuid-1", llm=primary, memory_type="memory",
                   injection_detection=False, **kw)
    await bot.configure()
    bot.conversation_memory = InMemoryConversation()
    return bot


async def test_no_policy_is_passthrough():
    primary = FakeClient(["hello"])
    bot = await _bot(primary)
    assert bot.resilience is None
    response = await bot.execute_llm_call(primary, "ask", prompt="q")
    assert response.output == "hello" and primary.asks == [{"prompt": "q"}]
    assert (response.metadata or {}).get("model_switching") is None
    # a failure propagates untouched and nothing is built
    primary.script = [RuntimeError("boom")]
    with pytest.raises(RuntimeError, match="boom"):
        await bot.execute_llm_call(primary, "ask", prompt="q")
    assert bot._secondary_client is None
    assert getattr(primary, "retry_policy", None) is None


def test_resilience_kwarg_overrides_class_attr():
    class Declared(BasicBot):
        resilience = ResiliencePolicy(timeout=1)

    assert Declared(name="a", llm=FakeClient()).resilience.timeout == 1
    from_dict = Declared(name="a", llm=FakeClient(), resilience={"timeout": 9, "retry": {"max_attempts": 2}})
    assert from_dict.resilience.timeout == 9 and from_dict.resilience.retry.max_attempts == 2
    model = ResiliencePolicy(timeout=3)
    assert BasicBot(name="a", llm=FakeClient(), resilience=model).resilience is model
    with pytest.raises(ValidationError):
        BasicBot(name="a", llm=FakeClient(), resilience={"timeout": -1})
    assert BasicBot(name="a", llm=FakeClient()).resilience is None


@pytest.mark.parametrize(
    "bad_value",
    ["fast", 3, [1], object(), {"timeout": -1}, {"bogus": 1}],
    ids=["string", "integer", "list", "object", "invalid-field", "unknown-key"],
)
def test_invalid_resilience_value_rejected_at_construction(bad_value: Any) -> None:
    """A non-None resilience value that is not a valid policy fails during construction."""
    llm = FakeClient()
    with pytest.raises(ValidationError):
        BasicBot(name="a", llm=llm, resilience=bad_value)
    assert llm.asks == []  # rejected before any client invocation


def test_resilience_none_and_omission_semantics() -> None:
    """Explicit None opts out; omission keeps the inherited class declaration untouched."""

    class Declared(BasicBot):
        resilience = ResiliencePolicy(timeout=1)

    assert Declared(name="a", llm=FakeClient(), resilience=None).resilience is None
    assert Declared.resilience.timeout == 1  # class default is not mutated
    assert Declared(name="a", llm=FakeClient()).resilience.timeout == 1
    assert BasicBot(name="a", llm=FakeClient(), resilience=None).resilience is None


def test_policy_forwarded_to_client():
    policy = ResiliencePolicy(retry=LLMRetryPolicy(max_attempts=2), fallback_model="stub-lite")
    bot = BasicBot(name="a", llm=FakeClient(), resilience=policy)
    # class path: kwargs are handed to the client ctor
    client = bot._create_llm_client(LLMConfig(client_class=FakeClient, model="stub"))
    assert client.retry_policy is policy.retry and client._fallback_model == "stub-lite"
    # config.extra wins over the policy
    other = LLMRetryPolicy(max_attempts=7)
    client = bot._create_llm_client(
        LLMConfig(client_class=FakeClient, model="stub", extra={"retry_policy": other, "fallback_model": "x"})
    )
    assert client.retry_policy is other and client._fallback_model == "x"
    # injected instance: the bot declaration is assigned on it
    injected = FakeClient()
    bot._create_llm_client(LLMConfig(client_instance=injected))
    assert injected.retry_policy is policy.retry and injected._fallback_model == "stub-lite"
    # no policy: nothing is passed
    plain = BasicBot(name="a", llm=FakeClient())._create_llm_client(LLMConfig(client_class=FakeClient, model="stub"))
    assert plain.retry_policy is None


async def test_timeout_raises_timeout_error():
    primary = FakeClient([5.0])
    bot = await _bot(primary, resilience={"timeout": 0.05})
    with pytest.raises(TimeoutError):
        await bot.execute_llm_call(primary, "ask", prompt="q")


async def test_timeout_switches_to_secondary():
    primary, secondary = FakeClient([5.0], label="p"), FakeClient(["from-secondary"], label="s")
    bot = await _bot(primary, resilience=ResiliencePolicy(timeout=0.05, secondary_llm=secondary))
    events = []
    bot._trigger_event = lambda name, **kw: events.append((name, kw))
    response = await bot.execute_llm_call(primary, "ask", prompt="q")
    assert response.output == "from-secondary"
    payload = response.metadata["model_switching"]
    assert payload["switched"] is True and payload["primary"]["error_type"] == "TimeoutError"
    assert [e[0] for e in events] == ["model_switched"]
    # a healthy primary is annotated switched=False
    primary.script = ["fine"]
    ok = await bot.execute_llm_call(primary, "ask", prompt="q")
    assert ok.metadata["model_switching"]["switched"] is False


async def test_budget_error_never_switches():
    primary, secondary = FakeClient([BudgetExhausted("no budget")]), FakeClient(["nope"])
    bot = await _bot(primary, resilience=ResiliencePolicy(secondary_llm=secondary))
    with pytest.raises(BudgetExhausted):
        await bot.execute_llm_call(primary, "ask", prompt="q")
    assert secondary.asks == []
    primary.script = [asyncio.CancelledError()]
    with pytest.raises(asyncio.CancelledError):
        await bot.execute_llm_call(primary, "ask", prompt="q")
    assert secondary.asks == []


async def test_secondary_failure_raises_primary_error():
    primary = FakeClient([RuntimeError("primary down")])
    secondary = FakeClient([ValueError("secondary down")])
    bot = await _bot(primary, resilience=ResiliencePolicy(secondary_llm=secondary))
    with pytest.raises(RuntimeError, match="primary down") as info:
        await bot.execute_llm_call(primary, "ask", prompt="q")
    assert isinstance(info.value.__cause__, ValueError)


@pytest.mark.parametrize("error_type", [BudgetExhausted, BudgetUnsupported])
async def test_secondary_budget_error_propagates(error_type: type[BudgetError]) -> None:
    """Secondary budget failures reach callers without primary-error masking."""
    error = error_type("secondary budget")
    primary = FakeClient([RuntimeError("primary down")])
    secondary = FakeClient([error])
    bot = await _bot(primary, resilience=ResiliencePolicy(secondary_llm=secondary))
    with pytest.raises(error_type) as caught:
        await bot.execute_llm_call(primary, "ask", prompt="q")
    assert caught.value is error
    assert len(primary.asks) == len(secondary.asks) == 1


async def test_secondary_budget_error_on_context_entry_propagates() -> None:
    """A BudgetError raised while entering the secondary context propagates unchanged."""

    class EntryBudgetClient(FakeClient):
        async def __aenter__(self) -> "EntryBudgetClient":
            raise BudgetError("secondary entry budget")

    error_client = EntryBudgetClient(["never reached"])
    primary = FakeClient([RuntimeError("primary down")])
    bot = await _bot(primary, resilience=ResiliencePolicy(secondary_llm=error_client))
    with pytest.raises(BudgetError, match="secondary entry budget"):
        await bot.execute_llm_call(primary, "ask", prompt="q")
    assert error_client.asks == []  # failed before any secondary invocation


async def test_secondary_cancellation_propagates() -> None:
    """Secondary cancellation reaches the caller unchanged, with no extra provider attempts."""
    primary = FakeClient([RuntimeError("primary down")])
    secondary = FakeClient([asyncio.CancelledError()])
    bot = await _bot(primary, resilience=ResiliencePolicy(secondary_llm=secondary))
    with pytest.raises(asyncio.CancelledError):
        await bot.execute_llm_call(primary, "ask", prompt="q")
    assert len(primary.asks) == len(secondary.asks) == 1


async def test_secondary_in_tool_clients_and_cleanup():
    primary, secondary = FakeClient(), FakeClient()
    bot = await _bot(primary, resilience=ResiliencePolicy(secondary_llm=secondary))
    assert secondary in bot.tool_clients() and bot.tool_clients().count(secondary) == 1
    built = bot._secondary_client
    await bot.post_configure()  # idempotent: nothing rebuilt
    assert bot._secondary_client is built
    await bot.cleanup()
    assert secondary.closed is True and bot._secondary_client is None


async def test_agent_ask_with_full_policy():
    primary = FakeClient([5.0], label="p")
    secondary = FakeClient(["rescued"], label="s")
    bot = await _bot(
        primary,
        resilience=ResiliencePolicy(
            timeout=0.05, retry=LLMRetryPolicy(max_attempts=2), fallback_model="stub", secondary_llm=secondary
        ),
    )
    response = await bot.ask("hi", user_id="u", session_id="s", use_vector_context=False)
    assert "rescued" in str(response.output)
    assert response.metadata["model_switching"]["switched"] is True
    history = await bot.conversation_memory.get_history("u", "s", chatbot_id="uuid-1")
    assert len(history.turns) == 1


@pytest.mark.parametrize("as_class", [False, True], ids=["instance", "class"])
async def test_secondary_gets_only_retry_policy(as_class):
    """``fallback_model`` names a primary-provider model: it applies to the primary client alone."""
    retry = LLMRetryPolicy(max_attempts=2)
    spec = FakeClient if as_class else FakeClient()
    primary = FakeClient()
    bot = await _bot(
        primary, resilience=ResiliencePolicy(retry=retry, fallback_model="primary-fallback", secondary_llm=spec)
    )
    assert primary._fallback_model == "primary-fallback"
    assert bot._secondary_client.retry_policy == retry
    assert bot._secondary_client._fallback_model != "primary-fallback"
    assert bot._building_secondary is False


async def test_per_call_model_not_forwarded_to_secondary():
    class ModelSpy(FakeClient):
        models_seen: list = []

        async def ask(self, prompt: str, model: Optional[str] = None, **kwargs: Any) -> AIMessage:
            self.models_seen.append(model)
            return await super().ask(prompt, model=model, **kwargs)

    primary, secondary = FakeClient([RuntimeError("down")]), ModelSpy(["ok"])
    bot = await _bot(primary, resilience=ResiliencePolicy(secondary_llm=secondary))
    response = await bot.execute_llm_call(primary, "ask", prompt="q", model="primary-only-model")
    assert response.output == "ok"
    assert ModelSpy.models_seen == [None]


async def test_secondary_response_gets_cost_wiring():
    """The secondary response is costed like a primary one, and a stale primary cost never leaks onto it."""
    from parrot.observability.cost import last_call_cost

    class CostedSecondary(FakeClient):
        cost: Optional[float] = None

        async def ask(self, prompt: str, model: Optional[str] = None, **kwargs: Any) -> AIMessage:
            response = await super().ask(prompt, model=model, **kwargs)
            if self.cost is not None:
                last_call_cost.set(self.cost)
            return response

    class CostedPrimary(FakeClient):
        async def ask(self, prompt: str, model: Optional[str] = None, **kwargs: Any) -> AIMessage:
            last_call_cost.set(9.0)  # the failed primary attempt left a cost behind
            return await super().ask(prompt, model=model, **kwargs)

    secondary = CostedSecondary(["ok"])
    secondary.cost = 0.25
    primary = CostedPrimary([RuntimeError("down")])
    bot = await _bot(primary, resilience=ResiliencePolicy(secondary_llm=secondary))
    response = await bot.execute_llm_call(primary, "ask", prompt="q")
    assert response.usage.estimated_cost == 0.25

    secondary.cost, secondary.script, primary.script = None, ["ok"], [RuntimeError("down")]
    response = await bot.execute_llm_call(primary, "ask", prompt="q")
    assert response.usage.estimated_cost is None  # 9.0 from the primary must not be backfilled


async def test_should_switch_on_public_error():
    primary = FakeClient(["x"])
    bot = await _bot(primary, resilience=ResiliencePolicy(secondary_llm=FakeClient(["y"])))
    pub = PublicAgentError("Quota", code="quota")
    assert bot.should_switch_on(pub) is False
    wrapped = RuntimeError("wrap")
    wrapped.__cause__ = pub
    assert bot.should_switch_on(wrapped) is False
    assert bot.should_switch_on(RuntimeError("x")) is True


async def test_fallback_does_not_absorb_public_error():
    primary = FakeClient([PublicAgentError("Quota", code="quota")])
    secondary = FakeClient(["nope"])
    bot = await _bot(primary, resilience=ResiliencePolicy(secondary_llm=secondary))
    with pytest.raises(PublicAgentError):
        await bot.execute_llm_call(primary, "ask", prompt="q")
    assert secondary.asks == []
