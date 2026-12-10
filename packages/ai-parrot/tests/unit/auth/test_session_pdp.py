"""FEAT-1005 M1 — fresh and assurance-aware PDP helpers (``parrot.auth.session_pdp``)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from navigator_auth.abac import pdp as pdp_module
from navigator_auth.abac.context import EvalContext
from navigator_auth.abac.policies.resources import ResourceType

from parrot.auth.pbac import setup_pbac
from parrot.auth.session_pdp import (
    ASSURANCE_CONDITION_KEYS,
    check_access_fresh,
    evaluator_cache_user,
    unmet_assurance_conditions,
)


class _RecordingEvaluator:
    """Records invalidate/check calls in order; ``check_access`` returns ``result`` or raises ``error``."""

    def __init__(self, result: Any = None, error: Exception | None = None) -> None:
        self.calls: list[tuple] = []
        self.result, self.error = result, error

    def invalidate_cache(self, *args: Any) -> None:
        self.calls.append(("invalidate", *args))

    def check_access(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append(("check", kwargs.get("org_id"), kwargs.get("client_id")))
        if self.error is not None:
            raise self.error
        return self.result


def _ctx(userinfo: Any) -> SimpleNamespace:
    return SimpleNamespace(userinfo=userinfo)


def _policy(name: str, **conditions: Any) -> SimpleNamespace:
    return SimpleNamespace(name=name, conditions=conditions)


def _evaluator_with(*policies: Any) -> SimpleNamespace:
    return SimpleNamespace(_index=SimpleNamespace(all=lambda: list(policies)))


def _allowed(name: Any) -> SimpleNamespace:
    return SimpleNamespace(allowed=True, matched_policy=name)


def _real_evaluator(tmp_path, monkeypatch, policy_yaml: str) -> tuple[web.Application, Any]:
    (tmp_path / "agent.yaml").write_text(policy_yaml, encoding="utf-8")
    monkeypatch.setattr(pdp_module, "AuditLog", MagicMock)  # no audit I/O; the PDP itself stays real
    app = web.Application()
    _pdp, evaluator, _guardian = setup_pbac(app, policy_dir=str(tmp_path))
    return app, evaluator


def _eval_ctx(app: web.Application, userinfo: dict) -> EvalContext:
    request = make_mocked_request("POST", "/x", app=app)
    return EvalContext(request=request, user=userinfo, userinfo=userinfo, session=None)


@pytest.mark.parametrize(
    ("userinfo", "expected"),
    [
        ({"username": "u", "user_id": 7}, "u"),
        ({"user_id": 7}, "7"),
        ({}, "anonymous"),
        (None, "anonymous"),
        ({"username": None}, "None"),
        ({"username": ""}, ""),
    ],
)
def test_cache_user_mirrors_evaluator(userinfo, expected) -> None:
    assert evaluator_cache_user(_ctx(userinfo)) == expected
    # an object without ``userinfo`` and a non-mapping userinfo (e.g. a list) -> "anonymous"
    assert evaluator_cache_user(SimpleNamespace()) == "anonymous"
    assert evaluator_cache_user(_ctx(["not", "a", "mapping"])) == "anonymous"


def test_fresh_check_invalidates_before_and_after() -> None:
    evaluator = _RecordingEvaluator(result="ok")
    out = check_access_fresh(
        evaluator, _ctx({"username": "u"}), ResourceType.AGENT, "alpha", "agent:chat", org_id=3, client_id=4
    )
    assert out == "ok"
    assert evaluator.calls == [("invalidate", "u"), ("check", 3, 4), ("invalidate", "u")]


def test_fresh_check_cleans_up_on_error() -> None:
    evaluator = _RecordingEvaluator(error=RuntimeError("boom"))
    with pytest.raises(RuntimeError, match="boom"):
        check_access_fresh(
            evaluator, _ctx({"username": "u"}), ResourceType.AGENT, "alpha", "agent:chat", org_id=1, client_id=1
        )
    assert evaluator.calls == [("invalidate", "u"), ("check", 1, 1), ("invalidate", "u")]


def test_fresh_check_empty_user_clears_all() -> None:
    evaluator = _RecordingEvaluator(result="ok")
    out = check_access_fresh(
        evaluator, _ctx({"username": ""}), ResourceType.AGENT, "alpha", "agent:chat", org_id=1, client_id=1
    )
    assert out == "ok"
    assert evaluator.calls == [("invalidate",), ("check", 1, 1), ("invalidate",)]


def test_fresh_check_keeps_other_users_entries(tmp_path, monkeypatch) -> None:
    policy_yaml = """\
version: "1.0"
defaults:
  effect: deny
policies:
  - name: allow_all
    effect: allow
    resources: ["agent:alpha"]
    actions: ["agent:chat"]
    subjects:
      groups: ["*"]
    priority: 1
"""
    app, evaluator = _real_evaluator(tmp_path, monkeypatch, policy_yaml)
    ctx_a = _eval_ctx(app, {"username": "user_a", "groups": ["g"]})
    ctx_b = _eval_ctx(app, {"username": "user_b", "groups": ["g"]})

    # Prime B's cache entry
    result_b1 = evaluator.check_access(ctx_b, ResourceType.AGENT, "alpha", "agent:chat")
    assert result_b1.allowed is True
    stats_before = evaluator.get_stats()
    hits_before = stats_before["cache_hits"]

    # Fresh check for A must not touch B's entry
    check_access_fresh(evaluator, ctx_a, ResourceType.AGENT, "alpha", "agent:chat", org_id=1, client_id=1)

    # B again — should hit the cache
    result_b2 = evaluator.check_access(ctx_b, ResourceType.AGENT, "alpha", "agent:chat")
    assert result_b2.allowed is True
    assert result_b2.cached is True
    stats_after = evaluator.get_stats()
    assert stats_after["cache_hits"] > hits_before


def test_assurance_not_allowed_or_unnamed() -> None:
    class _ExplodingIndex:
        @property
        def _index(self):
            raise AssertionError("_index must not be touched")

    evaluator = _ExplodingIndex()
    # denied result
    assert unmet_assurance_conditions(evaluator, SimpleNamespace(allowed=False, matched_policy="p"), _ctx({})) == ()
    # matched_policy None
    assert unmet_assurance_conditions(evaluator, SimpleNamespace(allowed=True, matched_policy=None), _ctx({})) == ()
    # matched_policy ""
    assert unmet_assurance_conditions(evaluator, SimpleNamespace(allowed=True, matched_policy=""), _ctx({})) == ()
    # matched_policy non-str
    assert unmet_assurance_conditions(evaluator, SimpleNamespace(allowed=True, matched_policy=7), _ctx({})) == ()


def test_assurance_mfa_rules() -> None:
    policy = _policy("p", mfa=True)
    evaluator = _evaluator_with(policy)
    result = _allowed("p")
    # context True -> satisfied
    assert unmet_assurance_conditions(evaluator, result, SimpleNamespace(mfa=True)) == ()
    # context False -> unmet
    assert unmet_assurance_conditions(evaluator, result, SimpleNamespace(mfa=False)) == ("mfa",)
    # context missing -> unmet
    assert unmet_assurance_conditions(evaluator, result, SimpleNamespace()) == ("mfa",)
    # mfa: false imposes nothing
    policy_false = _policy("p", mfa=False)
    evaluator_false = _evaluator_with(policy_false)
    assert unmet_assurance_conditions(evaluator_false, result, SimpleNamespace(mfa=False)) == ()


def test_assurance_auth_method_rules() -> None:
    result = _allowed("p")
    # str equality
    policy = _policy("p", auth_method="totp")
    evaluator = _evaluator_with(policy)
    assert unmet_assurance_conditions(evaluator, result, SimpleNamespace(auth_method="totp")) == ()
    assert unmet_assurance_conditions(evaluator, result, SimpleNamespace(auth_method="password")) == ("auth_method",)
    # collection membership
    policy_list = _policy("p", auth_method=["totp", "webauthn"])
    evaluator_list = _evaluator_with(policy_list)
    assert unmet_assurance_conditions(evaluator_list, result, SimpleNamespace(auth_method="totp")) == ()
    assert unmet_assurance_conditions(evaluator_list, result, SimpleNamespace(auth_method="password")) == (
        "auth_method",
    )
    # None / empty collection -> no requirement
    policy_none = _policy("p", auth_method=None)
    assert unmet_assurance_conditions(_evaluator_with(policy_none), result, SimpleNamespace()) == ()
    policy_empty = _policy("p", auth_method=[])
    assert unmet_assurance_conditions(_evaluator_with(policy_empty), result, SimpleNamespace()) == ()
    # malformed type -> unmet
    policy_bad = _policy("p", auth_method=42)
    assert unmet_assurance_conditions(_evaluator_with(policy_bad), result, SimpleNamespace(auth_method="totp")) == (
        "auth_method",
    )
    # missing context value -> unmet
    assert unmet_assurance_conditions(evaluator, result, SimpleNamespace()) == ("auth_method",)


def test_assurance_amr_rules() -> None:
    result = _allowed("p")
    # str containment
    policy = _policy("p", amr="mfa")
    evaluator = _evaluator_with(policy)
    assert unmet_assurance_conditions(evaluator, result, SimpleNamespace(amr=["mfa", "pwd"])) == ()
    assert unmet_assurance_conditions(evaluator, result, SimpleNamespace(amr=["pwd"])) == ("amr",)
    # collection overlap
    policy_list = _policy("p", amr=["mfa", "otp"])
    evaluator_list = _evaluator_with(policy_list)
    assert unmet_assurance_conditions(evaluator_list, result, SimpleNamespace(amr=["otp", "pwd"])) == ()
    assert unmet_assurance_conditions(evaluator_list, result, SimpleNamespace(amr=["pwd"])) == ("amr",)
    # non-collection context value -> unmet
    assert unmet_assurance_conditions(evaluator, result, SimpleNamespace(amr="mfa")) == ("amr",)
    # empty -> no requirement
    policy_empty = _policy("p", amr=[])
    assert unmet_assurance_conditions(_evaluator_with(policy_empty), result, SimpleNamespace()) == ()
    # None -> no requirement
    policy_none = _policy("p", amr=None)
    assert unmet_assurance_conditions(_evaluator_with(policy_none), result, SimpleNamespace()) == ()


ALLOW_AMR_ONLY = """\
version: "1.0"
defaults:
  effect: deny
policies:
  - name: allow_amr_only
    effect: allow
    resources: ["agent:alpha"]
    actions: ["agent:chat"]
    subjects:
      groups: ["*"]
    conditions:
      context:
        amr: [hwk, otp]
    priority: 1
"""


def test_assurance_amr_read_from_session_userinfo(tmp_path, monkeypatch) -> None:
    """navigator-auth's EvalContext has no ``amr`` attribute: the session userinfo supplies it."""
    app, evaluator = _real_evaluator(tmp_path, monkeypatch, ALLOW_AMR_ONLY)

    def unmet(**userinfo: Any) -> tuple[str, ...]:
        ctx = _eval_ctx(app, {"username": "u", "groups": ["g"], **userinfo})
        assert getattr(ctx, "amr", None) is None  # the premise: drop the fallback when this fails
        result = evaluator.check_access(ctx, ResourceType.AGENT, "alpha", "agent:chat")
        assert result.allowed is True
        return unmet_assurance_conditions(evaluator, result, ctx)

    assert unmet(amr=["pwd", "hwk"]) == ()
    assert unmet(amr=("otp",)) == ()
    assert unmet(amr=["pwd"]) == ("amr",)
    assert unmet() == ("amr",)
    assert unmet(amr=None) == ("amr",)
    assert unmet(amr="hwk") == ("amr",)  # a bare string is not a collection of methods


def test_assurance_amr_userinfo_fallback_rules() -> None:
    evaluator, result = _evaluator_with(_policy("p", amr="hwk")), _allowed("p")
    # mapping and attribute-object userinfo both supply amr
    assert unmet_assurance_conditions(evaluator, result, _ctx({"amr": ["hwk"]})) == ()
    assert unmet_assurance_conditions(evaluator, result, _ctx(SimpleNamespace(amr=["hwk"]))) == ()
    # a context attribute, when set, wins over the userinfo
    assert unmet_assurance_conditions(evaluator, result, SimpleNamespace(amr=["pwd"], userinfo={"amr": ["hwk"]})) == (
        "amr",
    )
    # no userinfo, or one without amr -> unmet
    for userinfo in (None, {}, {"amr": None}, SimpleNamespace()):
        assert unmet_assurance_conditions(evaluator, result, _ctx(userinfo)) == ("amr",)
    # auth_method gets no such fallback: navigator-auth already copies it onto the context
    evaluator_am = _evaluator_with(_policy("p", auth_method="totp"))
    assert unmet_assurance_conditions(evaluator_am, result, _ctx({"auth_method": "totp"})) == ("auth_method",)


@pytest.mark.parametrize("raw", ["false", "true", "False", 1, "1", [True], {"mfa": True}])
def test_assurance_mfa_needs_literal_true_in_userinfo(tmp_path, monkeypatch, raw) -> None:
    """navigator-auth stores ``bool(userinfo["mfa"])``; only the raw value ``True`` counts."""
    policy_yaml = ALLOW_AMR_ONLY.replace("amr: [hwk, otp]", "mfa: true")
    app, evaluator = _real_evaluator(tmp_path, monkeypatch, policy_yaml)
    ctx = _eval_ctx(app, {"username": "u", "groups": ["g"], "mfa": raw})
    assert ctx.mfa is True  # the premise: navigator-auth coerced the value
    result = evaluator.check_access(ctx, ResourceType.AGENT, "alpha", "agent:chat")
    assert result.allowed is True
    assert unmet_assurance_conditions(evaluator, result, ctx) == ("mfa",)


def test_assurance_mfa_raw_userinfo_rules() -> None:
    evaluator, result = _evaluator_with(_policy("p", mfa=True)), _allowed("p")
    assert unmet_assurance_conditions(evaluator, result, SimpleNamespace(mfa=True, userinfo={"mfa": True})) == ()
    assert unmet_assurance_conditions(evaluator, result, SimpleNamespace(mfa=True, userinfo={"mfa": "false"})) == (
        "mfa",
    )
    assert unmet_assurance_conditions(
        evaluator, result, SimpleNamespace(mfa=True, userinfo=SimpleNamespace(mfa="false"))
    ) == ("mfa",)
    # the userinfo has no mfa entry (or there is no userinfo): the context attribute decides
    assert unmet_assurance_conditions(evaluator, result, SimpleNamespace(mfa=True, userinfo={})) == ()
    assert unmet_assurance_conditions(evaluator, result, SimpleNamespace(mfa=True, userinfo=None)) == ()
    # the userinfo never grants what the context does not
    assert unmet_assurance_conditions(evaluator, result, SimpleNamespace(mfa=False, userinfo={"mfa": True})) == ("mfa",)
    assert unmet_assurance_conditions(evaluator, result, _ctx({"mfa": True})) == ("mfa",)


class _AttrMapping(dict):
    """A mapping that also exposes assurance values as attributes (not a plain ``dict`` lookup)."""

    def __init__(self, **attrs: Any) -> None:
        super().__init__(username="u")
        self.__dict__.update(attrs)


class _RaisingUserinfo:
    """A userinfo object whose assurance accessors raise something other than AttributeError."""

    @property
    def amr(self) -> Any:
        raise RuntimeError("session backend down")

    mfa = amr


def test_assurance_userinfo_lookup_fails_closed() -> None:
    result = _allowed("p")
    evaluator_mfa = _evaluator_with(_policy("p", mfa=True))
    evaluator_amr = _evaluator_with(_policy("p", amr="hwk"))
    # a mapping without the key but with the attribute: the attribute is the raw value
    assert unmet_assurance_conditions(
        evaluator_mfa, result, SimpleNamespace(mfa=True, userinfo=_AttrMapping(mfa="false"))
    ) == ("mfa",)
    assert (
        unmet_assurance_conditions(evaluator_mfa, result, SimpleNamespace(mfa=True, userinfo=_AttrMapping(mfa=True)))
        == ()
    )
    assert unmet_assurance_conditions(evaluator_amr, result, _ctx(_AttrMapping(amr=["hwk"]))) == ()
    # an accessor that raises is reported unmet; it never propagates (that would fail open over HTTP)
    assert unmet_assurance_conditions(evaluator_amr, result, _ctx(_RaisingUserinfo())) == ("amr",)
    assert unmet_assurance_conditions(
        evaluator_mfa, result, SimpleNamespace(mfa=True, userinfo=_RaisingUserinfo())
    ) == ("mfa",)


def test_shortcut_markers_present() -> None:
    """Spec section 7 declares two shortcuts; each implementation site carries its marker."""
    import inspect  # noqa: PLC0415

    assert "# shortcut: per-call invalidation" in inspect.getsource(check_access_fresh)
    assert "# shortcut: post-check through the private" in inspect.getsource(unmet_assurance_conditions)


@pytest.mark.parametrize(
    ("conditions", "context"),
    [
        ({"auth_method": [None]}, {}),
        ({"amr": [None]}, {"amr": [None]}),
        ({"amr": [["otp"]]}, {"amr": ["pwd"]}),
        ({"amr": ["otp"]}, {"amr": [{"method": "pwd"}]}),
        ({"auth_method": {"otp"}}, {"auth_method": ["otp"]}),
    ],
)
def test_assurance_odd_values_fail_closed(conditions, context) -> None:
    """A missing or unhashable value is reported unmet; it never satisfies and never raises."""
    evaluator = _evaluator_with(_policy("p", **conditions))
    assert unmet_assurance_conditions(evaluator, _allowed("p"), SimpleNamespace(**context)) == tuple(conditions)


def test_assurance_same_named_policies() -> None:
    result = _allowed("p")
    p1 = _policy("p", mfa=True)
    p2 = _policy("p", auth_method="totp")
    evaluator = _evaluator_with(p1, p2)
    # both unmet -> union in ASSURANCE_CONDITION_KEYS order, no duplicates
    assert unmet_assurance_conditions(evaluator, result, SimpleNamespace()) == ("mfa", "auth_method")
    # one satisfied -> only the other
    assert unmet_assurance_conditions(evaluator, result, SimpleNamespace(mfa=True)) == ("auth_method",)
    assert unmet_assurance_conditions(evaluator, result, SimpleNamespace(auth_method="totp")) == ("mfa",)
    # both satisfied -> ()
    assert unmet_assurance_conditions(evaluator, result, SimpleNamespace(mfa=True, auth_method="totp")) == ()


def test_assurance_non_assurance_conditions_ignored() -> None:
    result = _allowed("p")
    policy = _policy("p", ip_addr="10.0.0.1", custom="x")
    evaluator = _evaluator_with(policy)
    assert unmet_assurance_conditions(evaluator, result, SimpleNamespace()) == ()


def test_assurance_missing_index_raises() -> None:
    evaluator = SimpleNamespace()  # no _index
    result = _allowed("p")
    with pytest.raises(AttributeError):
        unmet_assurance_conditions(evaluator, result, SimpleNamespace(mfa=True))


def test_assurance_reads_attribute_not_item(tmp_path, monkeypatch) -> None:
    policy_yaml = """\
version: "1.0"
defaults:
  effect: deny
policies:
  - name: allow_mfa_only
    effect: allow
    resources: ["agent:alpha"]
    actions: ["agent:chat"]
    subjects:
      groups: ["*"]
    conditions:
      context:
        mfa: true
    priority: 1
"""
    app, evaluator = _real_evaluator(tmp_path, monkeypatch, policy_yaml)
    # userinfo with mfa=True -> allowed, no unmet conditions
    ctx_mfa = _eval_ctx(app, {"username": "u", "groups": ["g"], "mfa": True})
    result = evaluator.check_access(ctx_mfa, ResourceType.AGENT, "alpha", "agent:chat")
    assert result.allowed is True
    assert unmet_assurance_conditions(evaluator, result, ctx_mfa) == ()
    # userinfo without mfa -> allowed by engine (it ignores conditions.context), but mfa unmet
    ctx_no_mfa = _eval_ctx(app, {"username": "u", "groups": ["g"]})
    result2 = evaluator.check_access(ctx_no_mfa, ResourceType.AGENT, "alpha", "agent:chat")
    assert result2.allowed is True
    assert unmet_assurance_conditions(evaluator, result2, ctx_no_mfa) == ("mfa",)
