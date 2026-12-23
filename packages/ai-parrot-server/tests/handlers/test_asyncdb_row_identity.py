"""Each asyncdb row keeps its own original values, so writes address their own primary key."""

import copy
import logging
import uuid
from typing import Any, Callable, NamedTuple

import pytest

pytest.importorskip("asyncdb")
products = pytest.importorskip("parrot_tools.products")

from asyncdb.drivers.pg import pg  # noqa: E402
from parrot.handlers.models.notification_batches import NotificationBatchRecipient  # noqa: E402
from parrot.handlers.models.notification_templates import NotificationTemplate  # noqa: E402
from parrot.handlers.models.skills_catalog import SkillCatalogEntry  # noqa: E402
from parrot.handlers.models.studio_drafts import StudioDraft  # noqa: E402
from parrot.handlers.models.users_bots import UserBotModel  # noqa: E402
from parrot.handlers.models.users_prompts import UserPrompts  # noqa: E402
from parrot.models.bots import BotModel, ChatbotFeedback, ChatbotUsage, PromptLibrary  # noqa: E402
from parrot.scheduler.models import ServiceSchedule  # noqa: E402


class Case(NamedTuple):
    """How to build one row of a model, and which field to mutate on it."""

    model: type
    build: Callable[[int], dict[str, Any]]
    field: str
    keys: tuple[str, ...]


def _uuid(index: int) -> uuid.UUID:
    return uuid.UUID(int=0xABCDEF0000 + index)


CASES = [
    Case(BotModel, lambda i: {"chatbot_id": _uuid(i), "name": f"bot-{i}"}, "name", ("chatbot_id",)),
    Case(
        ChatbotUsage,
        lambda i: {"chatbot_id": _uuid(i), "user_id": 700000 + i, "sid": _uuid(10 + i), "question": f"q-{i}"},
        "question",
        ("chatbot_id", "user_id", "sid"),
    ),
    Case(
        ChatbotFeedback,
        lambda i: {"chatbot_id": f"chatbot-{i}", "turn_id": f"turn-{i}", "feedback": f"f-{i}"},
        "feedback",
        ("chatbot_id", "turn_id"),
    ),
    Case(PromptLibrary, lambda i: {"prompt_id": _uuid(i), "title": f"t-{i}", "query": "q"}, "title", ("prompt_id",)),
    Case(
        ServiceSchedule,
        lambda i: {
            "schedule_id": _uuid(i),
            "target_kind": "service",
            "target_name": f"svc-{i}",
            "schedule_type": "interval",
            "schedule_config": {"minutes": 5},
        },
        "target_name",
        ("schedule_id",),
    ),
    Case(
        StudioDraft,
        lambda i: {"draft_id": _uuid(i), "name": f"d-{i}", "file_path": "d.py", "owner_user_id": "u"},
        "name",
        ("draft_id",),
    ),
    Case(
        SkillCatalogEntry,
        lambda i: {"skill_id": _uuid(i), "name": f"s-{i}", "description": "d", "owner": "o", "body": "b"},
        "name",
        ("skill_id",),
    ),
    Case(
        UserBotModel,
        lambda i: {"chatbot_id": _uuid(i), "user_id": 700000 + i, "name": f"u-{i}"},
        "name",
        ("chatbot_id", "user_id"),
    ),
    Case(
        UserPrompts,
        lambda i: {"prompt_id": _uuid(i), "user_id": 700000 + i, "chatbot_id": "c", "title": f"t-{i}", "query": "q"},
        "title",
        ("prompt_id", "user_id"),
    ),
    Case(
        NotificationTemplate,
        lambda i: {"template_id": _uuid(i), "name": f"n-{i}", "template_string": "x"},
        "name",
        ("template_id",),
    ),
    Case(
        NotificationBatchRecipient,
        lambda i: {"id": _uuid(i), "batch_id": _uuid(20), "provider": f"p-{i}", "status": "queued"},
        "provider",
        ("id",),
    ),
]


class _RecordingConnection:
    """Record the statements asyncdb's pg driver sends."""

    def __init__(self) -> None:
        self.sql: list[str] = []

    async def execute(self, sentence: str) -> str:
        self.sql.append(sentence)
        return "DELETE 1"

    async def prepare(self, sentence: str) -> "_RecordingConnection":
        self.sql.append(sentence)
        return self

    async def fetchrow(self, *_args: object, **_kwargs: object) -> None:
        return None

    def get_statusmsg(self) -> str:
        return "UPDATE 1"


def _driver() -> Any:
    driver = pg.__new__(pg)
    driver._connection = _RecordingConnection()
    driver._logger = logging.getLogger(__name__)
    return driver


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.model.__name__)
def test_rows_keep_independent_original_values(case: Case) -> None:
    """Interleaved changes never leak one row's original values into the other."""
    first = case.model(**case.build(1))
    second = case.model(**case.build(2))
    first_original = getattr(first, case.field)
    second_original = getattr(second, case.field)
    assert first_original != second_original

    setattr(first, case.field, "changed-first")
    setattr(second, case.field, "changed-second")
    setattr(first, case.field, "changed-again")

    assert first.__values__ is not second.__values__
    assert first.old_value(case.field) == first_original
    assert second.old_value(case.field) == second_original
    for key in case.keys:
        assert first.old_value(key) == case.build(1)[key]
        assert second.old_value(key) == case.build(2)[key]


@pytest.mark.parametrize("write", ["_delete_", "_update_"])
@pytest.mark.parametrize("case", CASES, ids=lambda case: case.model.__name__)
async def test_writes_select_their_own_key(case: Case, write: str) -> None:
    """update()/delete() filter on each row's key, for the first row built and for the second."""
    values = [case.build(1), case.build(2)]
    rows = [case.model(**value) for value in values]

    for own, other in ((1, 0), (0, 1)):
        driver = _driver()
        await getattr(driver, write)(rows[own])

        condition = driver._connection.sql[0].split("WHERE", 1)[1]
        for key in case.keys:
            assert str(values[own][key]) in condition
            assert str(values[other][key]) not in condition


def test_product_response_rows_are_isolated() -> None:
    """``ProductResponse`` rows own their original values.

    Allocated without ``__init__``: datamodel cannot validate its ``Optional[Any]`` field, so the
    constructor raises ``TypeError`` for any input. It also declares no primary key, so it has no
    ``update()``/``delete()`` key to select.
    """
    model = products.ProductResponse
    first, second = model.__new__(model), model.__new__(model)

    first.agent_id = "a-1"
    second.agent_id = "a-2"
    first.agent_id = "changed"

    assert first.old_value("agent_id") == "a-1"
    assert second.old_value("agent_id") == "a-2"


def test_derived_model_inherits_isolation() -> None:
    """A subclass gets its own generated ``__init__`` and still isolates its rows."""

    class DerivedTemplate(NotificationTemplate):
        """Template subclass used only by this test."""

        class Meta:
            driver = "pg"
            name = "notification_templates"
            strict = True
            frozen = False

    first = DerivedTemplate(template_id=_uuid(1), name="one", template_string="x")
    second = DerivedTemplate(template_id=_uuid(2), name="two", template_string="x")

    assert first.__values__ is not second.__values__
    assert second.old_value("template_id") == _uuid(2)


def test_legacy_bot_columns_still_fold() -> None:
    """The row-state hook leaves ``BotModel``'s constructor argument handling alone."""
    bot = BotModel(name="legacy", model_name="m-1")

    assert bot.model_config["model"] == "m-1"


def test_shallow_copy_owns_its_original_values() -> None:
    row = PromptLibrary(prompt_id=_uuid(1), title="t-1", query="q")

    clone = copy.copy(row)
    clone.__values__["prompt_id"] = _uuid(2)

    assert clone.title == "t-1"
    assert row.__values__["prompt_id"] == _uuid(1)


def test_product_response_can_be_constructed() -> None:
    response = products.ProductResponse(model="X1", output={"a": 1}, attributes={"k": "v"})

    assert response.output == {"a": 1}
    assert response.attributes == {"k": "v"}
    assert products.ProductResponse().status == "success"
