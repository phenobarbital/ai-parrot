"""Regression tests for whole-file validation and merge precedence."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from parrot.tools.dataset_manager.agent_file import (
    AgentDatasetsFileError,
    load_agent_datasets_file,
    merge_agent_datasets,
)
from parrot.tools.dataset_manager.config import DatasetManagerConfig
from parrot.tools.spec import ToolkitSpec

SENTINEL = "SENTINEL-9f3e7a1b"


def _write(assets: Path, text: str) -> Path:
    path = assets / "datasets.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_rejection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Check safe public failure without exposing input."""
    # Missing and empty files contribute nothing.
    assert load_agent_datasets_file(tmp_path) is None
    _write(tmp_path, "\n  \n")
    assert load_agent_datasets_file(tmp_path) is None
    _write(tmp_path, "# only a comment\n")
    assert load_agent_datasets_file(tmp_path) is None

    # Unreadable file is rejected (missing is not unreadable).
    denied = tmp_path / "denied"
    denied.mkdir()
    target = _write(denied, "datasources: []\n")
    target.chmod(0)
    try:
        with pytest.raises(AgentDatasetsFileError, match="could not be read"):
            load_agent_datasets_file(denied)
    finally:
        target.chmod(stat.S_IRUSR | stat.S_IWUSR)

    # Malformed YAML: parser excerpts never leak into the message.
    _write(tmp_path, f"datasources: [{{kind: sql, name: {SENTINEL}\n")
    with pytest.raises(AgentDatasetsFileError) as excinfo:
        load_agent_datasets_file(tmp_path)
    assert SENTINEL not in str(excinfo.value)

    # Top-level scalars / sequences are rejected.
    for bad in ("just a string\n", "- a\n- b\n", "42\n"):
        _write(tmp_path, bad)
        with pytest.raises(AgentDatasetsFileError, match="top-level mapping"):
            load_agent_datasets_file(tmp_path)

    # Circular aliases are rejected.
    _write(tmp_path, "datasources: &x [*x]\n")
    with pytest.raises(AgentDatasetsFileError, match="circular alias"):
        load_agent_datasets_file(tmp_path)
    _write(tmp_path, f"contexts: &x {{prod: *x, note: {SENTINEL}}}\n")
    with pytest.raises(AgentDatasetsFileError) as excinfo:
        load_agent_datasets_file(tmp_path)
    assert SENTINEL not in str(excinfo.value)

    # Unknown keys and invalid kinds are rejected with sanitized locations.
    _write(tmp_path, f"{SENTINEL}: true\n")
    with pytest.raises(AgentDatasetsFileError) as excinfo:
        load_agent_datasets_file(tmp_path)
    assert SENTINEL not in str(excinfo.value)
    _write(tmp_path, f"datasources:\n  - kind: {SENTINEL}\n    name: a\n")
    with pytest.raises(AgentDatasetsFileError) as excinfo:
        load_agent_datasets_file(tmp_path)
    assert SENTINEL not in str(excinfo.value)

    # Duplicate datasource names are rejected.
    _write(
        tmp_path, "datasources:\n  - {kind: query_slug, name: a, slug: s}\n  - {kind: query_slug, name: a, slug: t}\n"
    )
    with pytest.raises(AgentDatasetsFileError, match="valid dataset configuration"):
        load_agent_datasets_file(tmp_path)

    # Interpolation in datasource names (including names in contexts) is rejected.
    _write(tmp_path, 'datasources:\n  - kind: query_slug\n    name: "${NAME}"\n    slug: s\n')
    with pytest.raises(AgentDatasetsFileError, match="literal"):
        load_agent_datasets_file(tmp_path)
    _write(tmp_path, 'contexts:\n  prod:\n    - kind: query_slug\n      name: "${NAME}"\n      slug: s\n')
    with pytest.raises(AgentDatasetsFileError, match="literal"):
        load_agent_datasets_file(tmp_path)

    # Unset variables are reported by syntactically valid variable name only.
    monkeypatch.delenv("PARROT_TEST_UNSET_DSN", raising=False)
    _write(
        tmp_path,
        'datasources:\n  - kind: sql\n    name: a\n    driver: pg\n    dsn: "${PARROT_TEST_UNSET_DSN}"\n    sql: SELECT 1\n',
    )
    with pytest.raises(AgentDatasetsFileError, match=r"variable PARROT_TEST_UNSET_DSN"):
        load_agent_datasets_file(tmp_path)

    # Defaults apply and environment references expand in non-name values.
    monkeypatch.setenv("PARROT_TEST_DSN", "postgresql://example/db")
    monkeypatch.delenv("PARROT_TEST_MISSING", raising=False)
    _write(
        tmp_path,
        "datasources:\n"
        "  - kind: sql\n"
        "    name: literal_name\n"
        "    driver: pg\n"
        "    dsn: ${PARROT_TEST_DSN}\n"
        "    sql: SELECT 1\n"
        "  - kind: table\n"
        "    name: t\n"
        "    table: ${PARROT_TEST_MISSING:-public.fallback}\n"
        "    driver: pg\n",
    )
    config = load_agent_datasets_file(tmp_path)
    assert config is not None
    assert config.df_prefix == "df" and config.generate_guide is True
    assert config.datasources[0].name == "literal_name"
    assert config.datasources[0].dsn == "postgresql://example/db"
    assert config.datasources[1].table == "public.fallback"

    # Mapping keys are literal: an env-looking key is not expanded.
    monkeypatch.setenv("LITERAL_KEY", "expanded")
    _write(tmp_path, "contexts:\n  ${LITERAL_KEY}:\n    - {kind: query_slug, name: a, slug: s}\n")
    with pytest.raises(AgentDatasetsFileError):
        # '${LITERAL_KEY}' is not a valid context name; the key stayed literal.
        load_agent_datasets_file(tmp_path)


def test_merge(tmp_path: Path) -> None:
    """Verify explicit values, identity and stable secret paths."""
    file_config = DatasetManagerConfig.model_validate(
        {
            "df_prefix": "file_df",
            "generate_guide": False,
            "datasources": [
                {"kind": "query_slug", "name": "shared", "slug": "file_slug"},
                {"kind": "sql", "name": "file_only", "driver": "pg", "dsn": "postgresql://x", "sql": "SELECT 1"},
            ],
            "contexts": {"prod": [{"kind": "query_slug", "name": "c", "slug": "s"}]},
        }
    )
    spec = ToolkitSpec(
        slug="dataset_manager",
        params={
            "df_prefix": "inline_df",
            "expose_admin_tools": False,
            "datasources": [{"kind": "query_slug", "name": "shared", "slug": "inline_slug"}],
            "contexts": {"prod": [{"kind": "query_slug", "name": "inline_c", "slug": "s"}]},
        },
        secret_refs={"datasources.0.dsn": "toolkit_dataset_manager_agent"},
        vault_owner="agent",
        user_overridable=["df_prefix"],
    )
    original_dump = spec.model_dump(mode="python")

    effective, shadowed = merge_agent_datasets(spec, file_config)

    # Input identity and metadata are preserved; the input was not mutated.
    assert effective is not spec
    assert spec.model_dump(mode="python") == original_dump
    assert effective is not None
    assert effective.slug == "dataset_manager"
    assert effective.secret_refs == spec.secret_refs
    assert effective.vault_owner == "agent"
    assert effective.user_overridable == ["df_prefix"]

    # Inline precedence: colliding names are shadowed, file entries appended after inline ones.
    assert shadowed == ["shared"]
    names = [entry["name"] for entry in effective.params["datasources"]]
    assert names == ["shared", "file_only"]
    assert effective.params["datasources"][0]["slug"] == "inline_slug"

    # Definition contexts win by name; scalar flags contribute only when absent.
    assert effective.params["contexts"]["prod"][0]["name"] == "inline_c"
    assert effective.params["df_prefix"] == "inline_df"
    assert effective.params["generate_guide"] is False  # explicit false from the file
    assert effective.params["expose_admin_tools"] is False  # unmodeled inline option preserved

    # A fully shadowed file keeps the original spec object.
    fully_shadowed = DatasetManagerConfig.model_validate(
        {"datasources": [{"kind": "query_slug", "name": "shared", "slug": "file_slug"}]}
    )
    same, names_shadowed = merge_agent_datasets(spec, fully_shadowed)
    assert same is spec
    assert names_shadowed == ["shared"]

    # No contribution at all keeps the original spec object.
    empty = DatasetManagerConfig()
    same, no_shadow = merge_agent_datasets(spec, empty)
    assert same is spec and no_shadow == []

    # Without an inline spec the file builds a new dataset_manager spec.
    built, shadow = merge_agent_datasets(None, file_config)
    assert built is not None and built.slug == "dataset_manager"
    assert shadow == []
    assert built.params["df_prefix"] == "file_df"
    assert [entry["name"] for entry in built.params["datasources"]] == ["shared", "file_only"]

    # Incompatible catalog combinations keep the original spec.
    catalog_spec = ToolkitSpec(slug="dataset_manager", params={"expose_admin_tools": True})
    catalog_file = DatasetManagerConfig.model_validate({"data_catalog": {"categories": ["sales"]}})
    same, _ = merge_agent_datasets(catalog_spec, catalog_file)
    assert same is catalog_spec
    contexts_spec = ToolkitSpec(
        slug="dataset_manager",
        params={"contexts": {"prod": [{"kind": "query_slug", "name": "c", "slug": "s"}]}},
    )
    same, _ = merge_agent_datasets(contexts_spec, catalog_file)
    assert same is contexts_spec

    # A compatible file catalog contributes when the definition has none.
    plain_spec = ToolkitSpec(slug="dataset_manager", params={"df_prefix": "x"})
    effective, _ = merge_agent_datasets(plain_spec, catalog_file)
    assert effective is not None
    assert effective.params["data_catalog"] == {"categories": ["sales"]}


def test_undecodable_deep_and_context_interpolation_inputs(tmp_path: Path) -> None:
    """Reject undecodable bytes, runaway nesting and interpolated context members safely."""
    (tmp_path / "datasets.yaml").write_bytes(b"\xff\xfe " + SENTINEL.encode())
    with pytest.raises(AgentDatasetsFileError) as unreadable:
        load_agent_datasets_file(tmp_path)
    assert SENTINEL not in str(unreadable.value)

    _write(tmp_path, "datasources: " + "[" * 3000 + "\n")
    with pytest.raises(AgentDatasetsFileError):
        load_agent_datasets_file(tmp_path)

    _write(
        tmp_path,
        "datasources:\n"
        "  - {kind: sql, name: orders, driver: pg, dsn: 'postgres://x/y', sql: 'SELECT 1'}\n"
        "contexts:\n"
        "  sales: ['${CTX_MEMBER:-orders}']\n",
    )
    with pytest.raises(AgentDatasetsFileError, match="must be literal"):
        load_agent_datasets_file(tmp_path)
