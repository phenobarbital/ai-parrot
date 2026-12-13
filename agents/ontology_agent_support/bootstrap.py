"""Graph seed bootstrap, demo identity resolution, and finance dataset setup."""

from __future__ import annotations

import asyncio
import fcntl
import hashlib
import json
import logging
import os
from collections.abc import Mapping
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from parrot.knowledge.ontology.contracts import GraphDocumentStore
from parrot.knowledge.ontology.principal import Principal, PrincipalResolver
from parrot.knowledge.ontology.schema import TenantContext
from parrot.knowledge.ontology.seed import GraphSeedLoader, StaleSeedError
from parrot.tools.dataset_manager import DatasetManager

from .models import CompanyAgentConfig

_FINANCE_COLUMNS = ["tenant_id", "period_start", "account", "category", "amount", "currency"]
_LOGGER = logging.getLogger(__name__)


class _FinanceRow(BaseModel):
    """One exact synthetic finance record."""

    model_config = ConfigDict(extra="forbid")

    tenant_id: str
    period_start: date
    account: str
    category: Literal["revenue", "expense"]
    amount: str
    currency: Literal["EUR", "USD"]

    @field_validator("amount")
    @classmethod
    def _validate_amount(cls, value: str) -> str:
        """Require a non-negative two-decimal amount encoded as a string."""
        try:
            amount = Decimal(value)
        except InvalidOperation as exc:
            raise ValueError("amount must be a decimal string") from exc
        if amount < 0 or amount.as_tuple().exponent != -2:
            raise ValueError("amount must be non-negative with exactly two decimal places")
        return value


class _FinanceFixture(BaseModel):
    """Synthetic actual and budget rows with independently checked totals."""

    model_config = ConfigDict(extra="forbid")

    synthetic: Literal[True]
    finance_actuals: list[_FinanceRow]
    finance_budget: list[_FinanceRow]
    expected_totals: dict[str, dict[str, dict[str, str]]]

    @model_validator(mode="after")
    def _validate_coverage_and_totals(self) -> "_FinanceFixture":
        """Require two periods, two currencies, both categories and exact totals."""
        groups = {"actuals": self.finance_actuals, "budget": self.finance_budget}
        for group_name, rows in groups.items():
            periods = {row.period_start.isoformat() for row in rows}
            currencies = {row.currency for row in rows}
            categories = {row.category for row in rows}
            if periods != {"2026-01-01", "2026-02-01"}:
                raise ValueError(f"{group_name} must contain January and February 2026")
            if currencies != {"EUR", "USD"} or categories != {"revenue", "expense"}:
                raise ValueError(f"{group_name} must contain EUR/USD revenue and expense rows")
            totals: dict[str, dict[str, Decimal]] = {
                currency: {category: Decimal("0.00") for category in categories} for currency in currencies
            }
            for row in rows:
                if row.tenant_id != "demo-company":
                    raise ValueError("synthetic finance rows must belong to demo-company")
                totals[row.currency][row.category] += Decimal(row.amount)
            expected = self.expected_totals.get(group_name)
            if expected is None:
                raise ValueError(f"missing expected totals for {group_name}")
            normalized = {
                currency: {category: f"{amount:.2f}" for category, amount in values.items()}
                for currency, values in totals.items()
            }
            if normalized != expected:
                raise ValueError(f"expected totals do not match {group_name} rows")
        return self


def _asset_path(assets_dir: Path, relative_path: str) -> Path:
    """Resolve one required asset beneath ``assets_dir`` without using cwd."""
    root = assets_dir.resolve()
    path = (root / relative_path).resolve()
    if path != root and root not in path.parents:
        raise ValueError(f"asset path {relative_path!r} escapes assets_dir")
    return path


async def _read_text(path: Path) -> str:
    """Read a small committed asset without blocking the event loop."""
    return await asyncio.to_thread(path.read_text, encoding="utf-8")


def _validate_schema_sql(schema_sql: str, fixture: _FinanceFixture) -> None:
    """Check that administrative SQL is explicit and matches every fixture row."""
    required = (
        "CREATE SCHEMA IF NOT EXISTS company_demo",
        "CREATE TABLE IF NOT EXISTS company_demo.finance_actuals",
        "CREATE TABLE IF NOT EXISTS company_demo.finance_budget",
        "readonly",
    )
    if any(fragment not in schema_sql for fragment in required):
        raise ValueError("finance.schema.sql is incomplete")
    for table_name, rows in (("finance_actuals", fixture.finance_actuals), ("finance_budget", fixture.finance_budget)):
        if f"INSERT INTO company_demo.{table_name}" not in schema_sql:
            raise ValueError(f"finance.schema.sql is missing rows for {table_name}")
        for row in rows:
            values = (
                f"('{row.tenant_id}', '{row.period_start.isoformat()}', '{row.account}', "
                f"'{row.category}', {row.amount}, '{row.currency}')"
            )
            if values not in schema_sql:
                raise ValueError(f"finance.schema.sql does not match fixture row {values}")


async def _compute_extra_checksum(ctx: TenantContext, assets_dir: Path) -> str:
    """Validate finance assets and hash them together with operation skill texts."""
    finance_path = _asset_path(assets_dir, "finance.fixture.json")
    schema_path = _asset_path(assets_dir, "finance.schema.sql")
    skill_names = sorted({op.skill for op in ctx.ontology.operations.values() if op.skill})
    skill_paths = {name: _asset_path(assets_dir, f"skills/{name}/SKILL.md") for name in skill_names}
    finance_text, schema_sql, skill_values = await asyncio.gather(
        _read_text(finance_path),
        _read_text(schema_path),
        asyncio.gather(*(_read_text(path) for path in skill_paths.values())),
    )
    finance = _FinanceFixture.model_validate_json(finance_text)
    _validate_schema_sql(schema_sql, finance)
    skill_texts = dict(zip(skill_paths, skill_values, strict=True))
    payload = {
        "finance": finance.model_dump(mode="json"),
        "schema_sql": " ".join(schema_sql.split()),
        "skills": {name: "\n".join(line.rstrip() for line in text.splitlines()) for name, text in skill_texts.items()},
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _lock_seed(lock_path: Path) -> int:
    """Take the exclusive cross-process seed lock and return its descriptor."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def _remove_tenant_database(path: Path) -> None:
    """Delete a tenant database file together with its WAL sidecars."""
    for candidate in (path, path.with_name(f"{path.name}-wal"), path.with_name(f"{path.name}-shm")):
        candidate.unlink(missing_ok=True)


async def _resolve_demo_principal(
    config: CompanyAgentConfig,
    resolver: PrincipalResolver,
    documents: GraphDocumentStore,
    tenant_ctx: TenantContext,
    projection: Mapping[str, Any],
) -> Principal | None:
    """Explicitly enabled demo impersonation for HTTP callers; never changes tenants."""
    if not projection or projection.get("tenant_id") != tenant_ctx.tenant_id:
        return None
    user_id = projection.get("user_id")
    alias = (
        config.demo_principals.get(user_id)
        if config.mode == "demo" and projection.get("channel") == "http" and isinstance(user_id, str)
        else None
    )
    if alias is None:
        return await resolver.resolve(projection)

    governance = tenant_ctx.ontology.governance
    if governance is None or governance.principal is None:
        raise ValueError("Demo principal resolution requires governance.principal in the ontology.")
    principal_def = governance.principal
    entity = tenant_ctx.ontology.entities.get(principal_def.entity)
    if entity is None or not entity.collection:
        raise ValueError(f"Principal entity {principal_def.entity!r} has no declared collection.")

    collection = entity.collection
    user_field = principal_def.user_field
    employee = await documents.get_document(tenant_ctx, collection, alias)
    if employee is None:
        matches = await documents.query_documents(
            tenant_ctx,
            collection,
            filters={user_field: alias},
            limit=2,
        )
        if not matches:
            raise ValueError(f"Demo principal alias {alias!r} did not match any employee.")
        if len(matches) > 1:
            raise ValueError(f"Demo principal alias {alias!r} matched multiple employees.")
        employee = matches[0]

    emp_user_id = employee.get(user_field)
    emp_roles = employee.get("roles")
    if not isinstance(emp_user_id, str) or not emp_user_id.strip():
        raise ValueError(f"Demo principal {alias!r} has no valid {user_field!r}.")
    if not isinstance(emp_roles, (list, tuple, set, frozenset)) or not all(isinstance(role, str) for role in emp_roles):
        raise ValueError(f"Demo principal {alias!r} has invalid roles.")
    sorted_roles = sorted(set(emp_roles))

    demo_projection: dict[str, Any] = {
        "user_id": emp_user_id,
        "tenant_id": projection["tenant_id"],
        "roles": sorted_roles,
        "channel": projection.get("channel"),
    }
    if "login" in projection:
        demo_projection["login"] = dict(projection["login"])

    resolved = await resolver.resolve(demo_projection)
    if resolved is None or resolved.entity_key is None:
        raise ValueError(f"Demo principal alias {alias!r} resolved ambiguously or could not be bound.")
    _LOGGER.warning(
        "Demo identity mapping is active: HTTP user %s acts as %s (%s)",
        user_id,
        emp_user_id,
        ", ".join(sorted_roles),
    )
    return resolved


async def bootstrap_company_graph(
    store: GraphDocumentStore,
    ctx: TenantContext,
    assets_dir: Path,
    *,
    recreate_stale: bool = False,
) -> None:
    """Validate finance assets and seed the tenant graph through ``GraphSeedLoader``.

    Args:
        store: Graph document store owning the tenant graph.
        ctx: Tenant context resolved from the company ontology.
        assets_dir: Directory holding ``company.seed.json`` and finance/skill assets.
        recreate_stale: When true, a SQLite database seeded from another revision or
            checksum is deleted under the cross-process seed lock and reloaded. Only
            for databases holding nothing beyond the committed seed (demo mode).

    Raises:
        ValueError: If assets fail validation or persistence verification fails.
        StaleSeedError: If the database holds another revision or checksum and
            ``recreate_stale`` is false.
    """
    extra_checksum = await _compute_extra_checksum(ctx, assets_dir)
    loader = GraphSeedLoader(store, ctx)
    seed_path = _asset_path(assets_dir, "company.seed.json")
    if not recreate_stale:
        await loader.load(seed_path, extra_checksum=extra_checksum)
        return

    tenant_path_fn = getattr(store, "_tenant_path", None)
    if not callable(tenant_path_fn):
        await loader.load(seed_path, extra_checksum=extra_checksum)
        return

    # The store exposes no drop-tenant operation; SQLite opens one connection per
    # call, so the file can be replaced between calls under a cross-process lock.
    database_path = tenant_path_fn(ctx)
    descriptor = await asyncio.to_thread(_lock_seed, database_path.with_name(f"{database_path.name}.seed.lock"))
    try:
        try:
            await loader.load(seed_path, extra_checksum=extra_checksum)
        except StaleSeedError:
            _LOGGER.warning(
                "Company seed changed for tenant %r; recreating the demo graph database %s",
                ctx.tenant_id,
                database_path,
            )
            await asyncio.to_thread(_remove_tenant_database, database_path)
            await loader.load(seed_path, extra_checksum=extra_checksum)
    finally:
        await asyncio.to_thread(os.close, descriptor)


async def configure_finance_datasets(
    manager: DatasetManager,
    config: CompanyAgentConfig,
    assets_dir: Path,
) -> None:
    """Register synthetic frames or tenant-filtered read-only PostgreSQL tables."""
    if config.mode == "demo":
        fixture_text = await _read_text(_asset_path(assets_dir, "finance.fixture.json"))
        fixture = _FinanceFixture.model_validate_json(fixture_text)
        metadata = {
            "synthetic": True,
            "source": "finance.fixture.json",
            "tenant_id": config.tenant_id,
            "expected_totals": fixture.expected_totals,
        }
        manager.add_dataframe(
            "finance_actuals",
            pd.DataFrame([row.model_dump(mode="json") for row in fixture.finance_actuals], columns=_FINANCE_COLUMNS),
            description="Synthetic monthly finance actuals grouped by currency.",
            metadata={**metadata, "kind": "actuals"},
            usage_guidance={"do": ["Aggregate by period and currency"], "dont": ["Combine currencies"]},
        )
        manager.add_dataframe(
            "finance_budget",
            pd.DataFrame([row.model_dump(mode="json") for row in fixture.finance_budget], columns=_FINANCE_COLUMNS),
            description="Synthetic monthly finance budget grouped by currency.",
            metadata={**metadata, "kind": "budget"},
            usage_guidance={"do": ["Compare with actuals by period and currency"], "dont": ["Combine currencies"]},
        )
        return

    dsn = os.getenv("COMPANY_FINANCE_DSN", "").strip()
    if not dsn:
        raise ValueError("COMPANY_FINANCE_DSN is required in connected mode")
    common = {
        "driver": "pg",
        "dsn": dsn,
        "strict_schema": True,
        "permanent_filter": {"tenant_id": config.tenant_id},
        "allowed_columns": _FINANCE_COLUMNS,
        "no_cache": True,
        "metadata": {"synthetic": False, "tenant_id": config.tenant_id},
        "usage_guidance": {"do": ["Aggregate by period and currency"], "dont": ["Combine currencies"]},
    }
    await manager.add_table_source(
        "finance_actuals",
        "company_demo.finance_actuals",
        description="Read-only connected finance actuals.",
        **common,
    )
    await manager.add_table_source(
        "finance_budget",
        "company_demo.finance_budget",
        description="Read-only connected finance budget.",
        **common,
    )
    # The SQL is model-written: parse it, allow only the registered table and enforce the tenant filter.
    for name in ("finance_actuals", "finance_budget"):
        manager.get_dataset_entry(name).source.catalog_confined = True


__all__ = ["_resolve_demo_principal", "bootstrap_company_graph", "configure_finance_datasets"]
