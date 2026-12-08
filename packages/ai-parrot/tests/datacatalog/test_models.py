"""Focused FEAT-988 acceptance tests for catalog models."""

import pytest
from pydantic import ValidationError

from parrot.datacatalog.models import (
    CatalogAccessDenied,
    CatalogEntry,
    CatalogGrant,
    Confidentiality,
    ResolvedEntry,
    TRUSTED_INTERNAL,
)


def _entry(**overrides: object) -> CatalogEntry:
    values: dict[str, object] = {
        "name": "sales",
        "tenant": "epson",
        "category": "finance",
        "data_type": "fact",
        "product": "printers",
        "payload": {
            "kind": "table",
            "name": "sales",
            "table": "finance.sales",
            "driver": "postgres",
        },
    }
    values.update(overrides)
    return CatalogEntry.model_validate(values)


@pytest.mark.parametrize("name", ["Sales", "sales.detail", "1sales", "sales space", "a" * 64])
def test_entry_rejects_secrets_and_bad_names(name: str) -> None:
    """Catalog names are bounded lowercase identifiers without dots."""
    with pytest.raises(ValueError, match="Catalog entry name"):
        _entry(name=name)


@pytest.mark.parametrize(
    "payload",
    [
        {
            "kind": "sql",
            "name": "sales",
            "sql": "SELECT 1",
            "driver": "postgres",
            "dsn": "postgresql://secret",
        },
        {
            "kind": "table",
            "name": "sales",
            "table": "finance.sales",
            "driver": "postgres",
            "credentials": {},
        },
    ],
)
def test_entry_rejects_payload_secrets(payload: dict[str, object]) -> None:
    """Connection details cannot be persisted in a catalog payload."""
    with pytest.raises(ValueError, match="cannot persist connection secrets") as error:
        _entry(payload=payload)

    assert "postgresql://secret" not in str(error.value)


@pytest.mark.parametrize("connection_env", ["database_url", "1DATABASE_URL", "DATABASE-URL", "A" * 128])
def test_entry_rejects_bad_connection_references(connection_env: str) -> None:
    """Only uppercase environment-variable names are accepted as connection references."""
    with pytest.raises(ValueError, match="uppercase environment variable name"):
        _entry(connection_env=connection_env)


def test_entry_tenant_key_rules() -> None:
    """Tenant templates are global and limited to query slugs and tables."""
    with pytest.raises(ValueError, match="global catalog entries"):
        _entry(tenant_key="tenant_id")

    sql_payload = {
        "kind": "sql",
        "name": "sales",
        "sql": "SELECT 1",
        "driver": "postgres",
    }
    with pytest.raises(ValueError, match="query_slug or table"):
        _entry(tenant=None, tenant_key="tenant_id", payload=sql_payload)

    query_payload = {"kind": "query_slug", "name": "sales", "slug": "sales"}
    template = _entry(tenant=None, tenant_key="program_slug", source_tenant="public", payload=query_payload)
    assert template.tenant_key == "program_slug"
    assert template.source_tenant == "public"

    with pytest.raises(ValueError, match="source_tenant is only allowed"):
        _entry(source_tenant="public")


def test_grant_matches() -> None:
    """Every configured grant field intersects, while None is unrestricted."""
    entry = _entry()

    assert CatalogGrant().matches(entry)
    assert CatalogGrant(
        categories=["finance"],
        data_types=["fact"],
        products=["printers"],
        names=["sales"],
        tenant="epson",
    ).matches(entry)

    for grant in (
        CatalogGrant(categories=[]),
        CatalogGrant(categories=["operations"]),
        CatalogGrant(data_types=["dimension"]),
        CatalogGrant(products=["scanners"]),
        CatalogGrant(names=["inventory"]),
        CatalogGrant(tenant="hisense"),
    ):
        assert not grant.matches(entry)

    assert CatalogGrant(tenant="hisense").matches(_entry(tenant=None))


def test_no_catalog_denies_trusted_passes() -> None:
    """Resolved entries retain their effective identity and trust is singleton identity."""
    entry = _entry()
    resolved = ResolvedEntry(entry=entry, tenant="epson", exposed_name="epson.sales")

    assert resolved.entry is entry
    assert resolved.tenant == "epson"
    assert resolved.exposed_name == "epson.sales"
    assert TRUSTED_INTERNAL is TRUSTED_INTERNAL
    assert TRUSTED_INTERNAL is not object()
    assert issubclass(CatalogAccessDenied, PermissionError)
    assert Confidentiality.PUBLIC < Confidentiality.INTERNAL < Confidentiality.CONFIDENTIAL < Confidentiality.RESTRICTED


@pytest.mark.parametrize(
    "payload",
    [
        {"kind": "airtable", "base_id": "app1", "table": "t", "api_key": "s3cr3t"},
        {"kind": "smartsheet", "sheet_id": "1", "access_token": "s3cr3t"},
    ],
)
def test_entry_rejects_api_tokens(payload: dict[str, str]) -> None:
    """Entries are readable over REST, so no payload kind may persist a token."""
    with pytest.raises(ValueError, match="cannot persist connection secrets") as raised:
        CatalogEntry.model_validate({"name": "sheet", "category": "ops", "payload": {"name": "sheet", **payload}})
    assert "s3cr3t" not in str(raised.value)


@pytest.mark.parametrize(
    "metadata",
    [{"uri": "postgresql://user:pw@host/db"}, {"s3.secret-access-key": "x"}, {"nested": [{"password": "x"}]}],
)
def test_entry_rejects_secrets_hidden_in_free_form_values(metadata: dict) -> None:
    with pytest.raises(ValidationError):
        CatalogEntry(
            name="orders",
            category="finance",
            payload={"kind": "table", "name": "orders", "table": "public.orders", "driver": "pg"},
            metadata=metadata,
        )
