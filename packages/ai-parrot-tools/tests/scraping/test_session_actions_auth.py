"""Tests for session_actions — authenticate + cookies (Module 1, part 1/3).

FEAT-453 TASK-2384.
"""

from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from parrot_tools.scraping.executor import _dispatch_step
from parrot_tools.scraping.models import (
    Authenticate,
    BrowserActionTypeAdapter,
    Click,
    GetCookies,
    Loop,
    ScrapingStep,
    SetCookies,
)
from parrot_tools.scraping.session_actions import (
    exec_authenticate,
    exec_get_cookies,
    exec_set_cookies,
)


@pytest.fixture
def mock_driver():
    """An AsyncMock-backed AbstractDriver fake (mirrors test_executor.py)."""
    driver = AsyncMock()
    driver.fill = AsyncMock(return_value=None)
    driver.click = AsyncMock(return_value=None)
    driver.press_key = AsyncMock(return_value=None)
    driver.navigate = AsyncMock(return_value=None)
    driver.wait_for_load_state = AsyncMock(return_value=None)
    driver.execute_script = AsyncMock(return_value="session=abc123; other=xyz")
    driver.current_url = "https://example.test/login"
    return driver


@pytest.fixture
def failing_driver():
    """A driver whose interactive methods raise, simulating a broken page."""
    driver = AsyncMock()
    driver.fill = AsyncMock(side_effect=RuntimeError("element not found"))
    driver.click = AsyncMock(side_effect=RuntimeError("element not found"))
    driver.current_url = "https://example.test/login"
    return driver


class TestExecAuthenticate:
    async def test_form_login_fills_and_submits(self, mock_driver):
        action = Authenticate(username="u", password="p")
        assert await exec_authenticate(mock_driver, action, dispatch_step_fn=None) is True
        mock_driver.fill.assert_any_await("#username", "u")
        mock_driver.click.assert_awaited_with(action.submit_selector, timeout=10)

    async def test_enter_on_username_multistep(self, mock_driver):
        action = Authenticate(username="u", password="p", enter_on_username=True)
        await exec_authenticate(mock_driver, action, dispatch_step_fn=None)
        mock_driver.press_key.assert_awaited_with("Enter")

    async def test_never_logs_password(self, mock_driver, caplog):
        await exec_authenticate(
            mock_driver,
            Authenticate(username="u", password="hunter2"),
            dispatch_step_fn=None,
        )
        assert "hunter2" not in caplog.text

    async def test_returns_false_on_failure(self, failing_driver):
        assert (
            await exec_authenticate(failing_driver, Authenticate(username="u", password="p"), dispatch_step_fn=None)
            is False
        )

    async def test_missing_credentials_returns_false(self, mock_driver):
        assert await exec_authenticate(mock_driver, Authenticate(), dispatch_step_fn=None) is False

    async def test_basic_auth_navigates_with_embedded_credentials(self, mock_driver):
        action = Authenticate(method="basic", username="u", password="p")
        assert await exec_authenticate(mock_driver, action, dispatch_step_fn=None) is True
        mock_driver.navigate.assert_awaited_once()
        (navigated_url,), _kwargs = mock_driver.navigate.call_args
        assert navigated_url.startswith("https://u:p@example.test/login")

    async def test_custom_method_dispatches_custom_steps(self, mock_driver):
        step_action = Authenticate(method="form", username="a", password="b")
        action = Authenticate(method="custom", custom_steps=[step_action])
        dispatch = AsyncMock(return_value=True)
        assert await exec_authenticate(mock_driver, action, dispatch_step_fn=dispatch) is True
        dispatch.assert_awaited_once()

    async def test_custom_method_without_steps_fails_closed(self, mock_driver):
        action = Authenticate(method="custom", custom_steps=None)
        assert await exec_authenticate(mock_driver, action, dispatch_step_fn=AsyncMock()) is False

    async def test_oauth_without_dispatch_fn_fails_closed(self, mock_driver):
        step_action = Authenticate(method="form", username="a", password="b")
        action = Authenticate(method="oauth", custom_steps=[step_action])
        assert await exec_authenticate(mock_driver, action, dispatch_step_fn=None) is False

    async def test_credential_resolver_overrides_literals(self, mock_driver):
        resolver = AsyncMock(return_value=("resolved-user", "resolved-pass"))
        action = Authenticate(username="literal-user", password="literal-pass")
        assert await exec_authenticate(mock_driver, action, dispatch_step_fn=None, credential_resolver=resolver) is True
        mock_driver.fill.assert_any_await("#username", "resolved-user")

    async def test_credential_resolver_failure_fails_closed(self, mock_driver):
        resolver = AsyncMock(side_effect=RuntimeError("broker down"))
        action = Authenticate(username="u", password="p")
        assert (
            await exec_authenticate(mock_driver, action, dispatch_step_fn=None, credential_resolver=resolver) is False
        )


class TestCustomStepsTyping:
    """``Authenticate.custom_steps`` resolves dict steps to their concrete action (issue:9e04199b55a8)."""

    NESTED_LOOP = {
        "action": "loop",
        "iterations": 2,
        "start_index": 1,
        "actions": [{"action": "click", "selector": "#next"}],
    }

    @pytest.mark.parametrize(
        "parse",
        [
            lambda step: Authenticate(method="custom", custom_steps=[step]),
            lambda step: ScrapingStep.from_dict(
                {"action": "authenticate", "method": "custom", "custom_steps": [step]}
            ).action,
            lambda step: BrowserActionTypeAdapter.validate_python(
                {"action": "authenticate", "method": "custom", "custom_steps": [step]}
            ),
        ],
        ids=["constructor", "from_dict", "type_adapter"],
    )
    def test_nested_loop_keeps_subclass_fields(self, parse):
        loop = parse(self.NESTED_LOOP).custom_steps[0]
        assert isinstance(loop, Loop)
        assert loop.start_index == 1
        assert isinstance(loop.actions[0], Click)
        assert loop.actions[0].selector == "#next"

    @pytest.mark.parametrize(
        "bad_step",
        [{"action": "bogus"}, {"action": "click"}, {"selector": "#next"}],
        ids=["unknown_action", "missing_required_field", "missing_action"],
    )
    def test_invalid_custom_step_is_rejected(self, bad_step):
        with pytest.raises(ValidationError):
            Authenticate(method="custom", custom_steps=[bad_step])

    async def test_nested_loop_runs_through_dispatcher(self, mock_driver):
        step = ScrapingStep.from_dict(
            {"action": "authenticate", "method": "custom", "custom_steps": [self.NESTED_LOOP]}
        )
        assert await _dispatch_step(mock_driver, step, "", 10, {}) is True
        assert [call.args[0] for call in mock_driver.click.await_args_list] == ["#next", "#next"]


class TestCookies:
    async def test_roundtrip(self, mock_driver):
        result = await exec_get_cookies(mock_driver, GetCookies())
        cookies = result["cookies"]
        assert cookies == [
            {"name": "session", "value": "abc123"},
            {"name": "other", "value": "xyz"},
        ]
        assert await exec_set_cookies(mock_driver, SetCookies(cookies=cookies)) is True

    async def test_get_cookies_filters_by_name(self, mock_driver):
        result = await exec_get_cookies(mock_driver, GetCookies(names=["session"]))
        assert result["cookies"] == [{"name": "session", "value": "abc123"}]

    async def test_get_cookies_failure_returns_empty(self):
        driver = AsyncMock()
        driver.execute_script = AsyncMock(side_effect=RuntimeError("no page"))
        result = await exec_get_cookies(driver, GetCookies())
        assert result == {"cookies": []}

    async def test_set_cookies_failure_returns_false(self):
        driver = AsyncMock()
        driver.execute_script = AsyncMock(side_effect=RuntimeError("no page"))
        assert await exec_set_cookies(driver, SetCookies(cookies=[{"name": "a", "value": "b"}])) is False

    async def test_set_cookies_skips_entries_without_name(self, mock_driver):
        assert await exec_set_cookies(mock_driver, SetCookies(cookies=[{"value": "no-name-here"}])) is True
        mock_driver.execute_script.assert_not_awaited()
