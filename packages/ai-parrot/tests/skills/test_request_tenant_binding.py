import pytest

from parrot.skills import tenancy as skills_tenancy
from parrot.utils import tenancy as neutral


class _Ctx:
    def __init__(self, tenant):
        self.kwargs = {"tenant": tenant}


def test_resolution_order():
    """explicit > ctx > bound > default."""
    token = neutral.bind_request_tenant("bound")
    try:
        assert neutral.resolve_request_tenant("explicit", _Ctx("ctx"), "dflt") == "explicit"
        assert neutral.resolve_request_tenant(None, _Ctx("ctx"), "dflt") == "ctx"
        assert neutral.resolve_request_tenant(None, None, "dflt") == "bound"
    finally:
        neutral.reset_request_tenant(token)
    assert neutral.resolve_request_tenant(None, None, "dflt") == "dflt"
    assert neutral.resolve_request_tenant() is None


def test_invalid_tenant_raises():
    with pytest.raises(ValueError):
        neutral.resolve_request_tenant("../escape")
    with pytest.raises(ValueError):
        neutral.resolve_request_tenant("glossary")


def test_select_does_not_validate():
    assert neutral.select_request_tenant("../escape") == "../escape"


def test_skill_aliases_are_the_same_objects():
    assert skills_tenancy.validate_tenant_id is neutral.validate_tenant_id
    assert skills_tenancy.RESERVED_TENANT_NAMES is neutral.RESERVED_TENANT_NAMES
    token = skills_tenancy.bind_skill_tenant("acme")
    try:
        assert neutral.current_request_tenant() == "acme"
    finally:
        skills_tenancy.reset_skill_tenant(token)
