"""Behavioral acceptance tests for the declared FEAT-938 Navigator slice.

The table shapes and keys follow spec section 8; every row is synthetic. The
graph is built by the real enricher, published to a real SQLite catalog and
governed by the real runtime. Only the engine boundary is replaced, by SQLite
evaluating the governed SQL over the seeded rows.
"""

from __future__ import annotations

import importlib.util
import json
import logging
import sqlite3
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from parrot.knowledge.wiki.schema.graph_enrichment import GraphEnricher
from parrot.knowledge.wiki.schema.graph_models import (
    ColumnFact,
    ColumnGrant,
    ColumnRef,
    ConnectionSpec,
    Evidence,
    ExecutionResult,
    FacetStatus,
    GraphAccess,
    GraphError,
    GraphLimits,
    GraphSnapshot,
    QueryParameter,
    QueryRequest,
    RelationRecord,
    TableNode,
    TableRef,
    Taxonomy,
    encode_column_id,
    encode_table_id,
)
from parrot.knowledge.wiki.schema.graph_runtime import GraphQueryRuntime
from parrot.knowledge.wiki.schema.store import SchemaStore
from parrot.knowledge.wiki.schema.models import ColumnRecord
from parrot.knowledge.wiki.store import WikiPageRecord
from parrot_tools.graph_database import GraphDatabaseToolkit

_EXAMPLES = Path(__file__).resolve().parents[4] / "examples" / "database"

# (schema, table) -> (columns, primary key, other unique keys), from the 2024-01-15 schema dump.
_SHAPES: dict[tuple[str, str], tuple[tuple[tuple[str, str], ...], tuple[str, ...], tuple[tuple[str, ...], ...]]] = {
    ("navigator", "modules"): (
        (
            ("module_id", "BIGINT"),
            ("module_name", "TEXT"),
            ("module_slug", "TEXT"),
            ("program_id", "BIGINT"),
            ("active", "BOOLEAN"),
        ),
        ("module_id",),
        (("module_name", "program_id"),),
    ),
    ("navigator", "client_modules"): (
        (("client_id", "BIGINT"), ("program_id", "BIGINT"), ("module_id", "BIGINT"), ("active", "BOOLEAN")),
        ("client_id", "program_id", "module_id"),
        (),
    ),
    ("navigator", "modules_groups"): (
        (
            ("group_id", "INTEGER"),
            ("module_id", "BIGINT"),
            ("program_id", "BIGINT"),
            ("client_id", "BIGINT"),
            ("active", "BOOLEAN"),
        ),
        ("group_id", "module_id", "program_id", "client_id"),
        (),
    ),
    ("auth", "groups"): (
        (("group_id", "BIGINT"), ("group_name", "TEXT"), ("client_id", "BIGINT"), ("is_active", "BOOLEAN")),
        ("group_id",),
        (),
    ),
    ("auth", "user_groups"): ((("user_id", "BIGINT"), ("group_id", "BIGINT")), ("user_id", "group_id"), ()),
    ("auth", "users"): (
        (
            ("user_id", "BIGINT"),
            ("username", "TEXT"),
            ("first_name", "TEXT"),
            ("last_name", "TEXT"),
            ("display_name", "TEXT"),
            ("is_active", "BOOLEAN"),
            ("is_superuser", "BOOLEAN"),
        ),
        ("user_id",),
        (),
    ),
}

# Declared foreign keys, exactly those listed in spec section 8.
_FOREIGN_KEYS = (
    ("modules_groups", ("group_id",), "groups", ("group_id",)),
    ("modules_groups", ("module_id",), "modules", ("module_id",)),
    (
        "modules_groups",
        ("client_id", "program_id", "module_id"),
        "client_modules",
        ("client_id", "program_id", "module_id"),
    ),
    ("user_groups", ("user_id",), "users", ("user_id",)),
    ("user_groups", ("group_id",), "groups", ("group_id",)),
)

# Module 1 and module 2 share a slug in two programs.
_ROWS: dict[str, tuple[tuple[Any, ...], ...]] = {
    "navigator.modules": ((1, "Jobs", "mso_jobs", 10, 1), (2, "Jobs", "mso_jobs", 20, 1)),
    "navigator.client_modules": ((100, 10, 1, 1), (200, 20, 2, 1)),
    # Group 7 has no grant row; group 8 has an inactive one; group 9 is inactive.
    "navigator.modules_groups": (
        (5, 1, 10, 100, 1),
        (6, 1, 10, 100, 1),
        (8, 1, 10, 100, 0),
        (9, 1, 10, 100, 1),
        (10, 2, 20, 200, 1),
    ),
    "auth.groups": tuple(
        (group_id, f"group-{group_id}", 100, int(group_id != 9)) for group_id in (1, 5, 6, 7, 8, 9, 10)
    ),
    # User 1 is granted through two groups.
    "auth.user_groups": ((1, 5), (1, 6), (2, 5), (3, 6), (4, 7), (5, 8), (6, 9), (7, 5), (8, 10), (10, 1), (11, 1)),
    "auth.users": (
        (1, "asmith1", "Alex", "Smith", "Alex Smith", 1, 0),
        (2, "asmith2", "Alex", "Smith", "Alex Smith", 1, 0),
        (3, "jdoe", "Jamie", "Doe", "Jamie Doe", 1, 0),
        (4, "nogrant", "Nora", "Nogrant", "Nora Nogrant", 1, 0),
        (5, "offlink", "Lena", "Inactivelink", "Lena Inactivelink", 1, 0),
        (6, "offgroup", "Gabe", "Inactivegroup", "Gabe Inactivegroup", 1, 0),
        (7, "offuser", "Uma", "Inactiveuser", "Uma Inactiveuser", 0, 0),
        (8, "other", "Omar", "Otherprogram", "Omar Otherprogram", 1, 0),
        (9, "root", "Sam", "Superflag", "Sam Superflag", 1, 1),
        (10, "member", "Mia", "Supergroup", "Mia Supergroup", 1, 0),
        (11, "gone", "Ian", "Formeradmin", "Ian Formeradmin", 0, 1),
    ),
}

_EXPECTED_PEOPLE = [("Alex", "Smith"), ("Alex", "Smith"), ("Jamie", "Doe")]

_EXPLICIT_SQL = """
    SELECT u.first_name, u.last_name
    FROM navigator.modules AS m
    JOIN navigator.modules_groups AS mg ON mg.module_id = m.module_id AND mg.program_id = m.program_id
    JOIN navigator.client_modules AS cm
      ON mg.client_id = cm.client_id AND mg.program_id = cm.program_id AND mg.module_id = cm.module_id
    JOIN auth.groups AS g ON mg.group_id = g.group_id
    JOIN auth.user_groups AS ug ON ug.group_id = g.group_id
    JOIN auth.users AS u ON ug.user_id = u.user_id
    WHERE m.module_slug = :module_slug AND mg.program_id = :program_id AND mg.client_id = :client_id
      AND m.active = TRUE AND cm.active = TRUE AND mg.active = TRUE
      AND g.is_active = TRUE AND u.is_active = TRUE
    GROUP BY u.user_id, u.first_name, u.last_name
"""


def _limits() -> GraphLimits:
    """Return the explicit synthetic-host limits of spec section 8."""
    return GraphLimits(
        max_tables=100,
        max_columns_per_table=200,
        max_candidates_per_table=100,
        max_context_tables=100,
        max_hops=10,
        max_context_chars=100_000,
        max_rows=100,
        max_result_bytes=1_048_576,
        timeout_seconds=30,
        max_concurrency=1,
        max_llm_calls=1,
        max_llm_output_tokens=100,
    )


def _connection() -> ConnectionSpec:
    """Return the one Navigator connection of the scenario."""
    return ConnectionSpec(
        connection_id="navigator",
        driver="pg",
        database="navigator",
        schemas=("auth", "navigator"),
        credentials_env="NAVIGATOR_TEST_DSN",
        generation=1,
    )


def _table(schema_name: str, table: str, shape: tuple[Any, ...]) -> TableNode:
    """Create the scanned metadata of one table, with its keys and no descriptions."""
    columns, primary, uniques = shape
    reference = TableRef(
        connection_id="navigator", driver="pg", database="navigator", schema_name=schema_name, table=table
    )
    facts = tuple(
        ColumnFact(ref=ColumnRef(table=reference, path=(name,)), data_type=data_type, nullable=False, ordinal=index)
        for index, (name, data_type) in enumerate(columns, start=1)
    )

    def key(names: tuple[str, ...]) -> tuple[ColumnRef, ...]:
        return tuple(ColumnRef(table=reference, path=(name,)) for name in names)

    verified = FacetStatus(state="verified")
    return TableNode(
        ref=reference,
        node_id=encode_table_id(reference),
        object_kind="BASE TABLE",
        columns=facts,
        primary_keys=key(primary),
        unique_keys=tuple(key(names) for names in uniques),
        facets={"columns": verified, "primary_keys": verified, "foreign_keys": verified, "unique_keys": verified},
        structural_hash=f"{schema_name}-{table}",
        comment=None,
        description=f"{schema_name} {table}",
        category_ids=(),
        enrichment_state="pending",
    )


def _declared(tables: dict[str, TableNode]) -> tuple[RelationRecord, ...]:
    """Return the relations a catalog scan reports for the declared foreign keys."""
    relations = []
    for index, (source_name, source_columns, target_name, target_columns) in enumerate(_FOREIGN_KEYS):
        source, target = tables[source_name], tables[target_name]
        relations.append(
            RelationRecord(
                relation_id=f"fk-{index}",
                source=source.ref,
                target=target.ref,
                kind="declared-key",
                column_pairs=tuple(
                    (ColumnRef(table=source.ref, path=(left,)), ColumnRef(table=target.ref, path=(right,)))
                    for left, right in zip(source_columns, target_columns, strict=True)
                ),
                confidence=1.0,
                evidence=(Evidence(kind="constraint", source_refs=(f"fk-{index}",), detail="declared key"),),
                state="eligible",
                cardinality="many-to-one",
                enforced=True,
            )
        )
    return tuple(relations)


async def _snapshot(*, declared: bool, ambiguous: bool = False) -> GraphSnapshot:
    """Run the real deterministic enrichment over the scanned fixture."""
    tables = {name: _table(schema, name, shape) for (schema, name), shape in _SHAPES.items()}
    nodes = list(tables.values())
    if ambiguous:
        # A second, indistinguishable destination for every group reference.
        nodes.append(_table("navigator", "groups", _SHAPES[("auth", "groups")]))
    candidate = GraphSnapshot(
        connection_id="navigator",
        generation=1,
        revision=1,
        tables=tuple(nodes),
        relations=_declared(tables) if declared else (),
        categories=(),
        communities=(),
        taxonomy_version="navigator-fixture",
        enrichment_digest="pending",
        failed_objects={},
    )
    enricher = GraphEnricher(Taxonomy(version="navigator-fixture", categories=()), _limits(), None, None)
    return await enricher.enrich(candidate, None)


class _SqliteEngine:
    """Engine boundary double that really evaluates governed SQL over synthetic rows."""

    def __init__(self) -> None:
        """Seed both schemas in memory."""
        self.requests: list[QueryRequest] = []
        self.database = sqlite3.connect(":memory:")
        for schema in ("auth", "navigator"):
            self.database.execute(f"ATTACH DATABASE ':memory:' AS {schema}")
        for (schema, table), (columns, _primary, _uniques) in _SHAPES.items():
            names = ", ".join(name for name, _type in columns)
            self.database.execute(f"CREATE TABLE {schema}.{table} ({names})")
            rows = _ROWS[f"{schema}.{table}"]
            marks = ", ".join("?" for _name in columns)
            self.database.executemany(f"INSERT INTO {schema}.{table} VALUES ({marks})", rows)

    async def execute(self, request: QueryRequest, expected: GraphSnapshot) -> ExecutionResult:
        """Evaluate the request exactly as the runtime submitted it."""
        self.requests.append(request)
        cursor = self.database.execute(request.sql, {item.name: item.value for item in request.parameters})
        rows = tuple(tuple(row) for row in cursor.fetchall())
        return ExecutionResult(
            columns=tuple(item[0] for item in cursor.description),
            rows=rows,
            row_count=len(rows),
            truncated=False,
            revision=expected.revision,
            generation=expected.generation,
            duration_ms=1,
            remote_state="complete",
        )

    async def close(self) -> None:
        """Release the in-memory database."""
        self.database.close()


async def _runtime(
    tmp_path: Path, *, declared: bool = True, ambiguous: bool = False
) -> tuple[GraphQueryRuntime, _SqliteEngine, GraphSnapshot]:
    """Publish an isolated Navigator graph with host grants: names project, keys are use-only."""
    snapshot = await _snapshot(declared=declared, ambiguous=ambiguous)
    store = SchemaStore(tmp_path / "navigator.db")
    await store.initialize_graph()
    await store.publish_graph(snapshot, expected_revision=0)
    projectable = {
        ("users", "first_name"),
        ("users", "last_name"),
        ("modules_groups", "program_id"),
        ("modules_groups", "client_id"),
    }
    access = GraphAccess(
        subject_id="navigator-fixture",
        policy_revision="navigator-policy-v1",
        connection_ids=frozenset({"navigator"}),
        table_grants={
            table.node_id: {
                encode_column_id(column.ref): ColumnGrant(
                    project=(table.ref.table, column.ref.path[0]) in projectable, use=True
                )
                for column in table.columns
            }
            for table in snapshot.tables
        },
        allowed_functions=frozenset(),
    )

    async def access_provider() -> GraphAccess:
        """Return the immutable host policy for every runtime authorization check."""
        return access

    runtime = GraphQueryRuntime(store, (_connection(),), _limits(), access_provider)
    engine = _SqliteEngine()
    runtime._adapters["navigator"] = engine
    return runtime, engine, snapshot


def _request(sql: str, **parameters: str | int) -> QueryRequest:
    """Build a governed request with typed parameters."""
    return QueryRequest(
        connection_id="navigator",
        sql=sql,
        parameters=tuple(
            QueryParameter(name=name, type="string" if isinstance(value, str) else "int64", value=value)
            for name, value in parameters.items()
        ),
        revision=1,
        generation=1,
    )


def _explicit(program_id: int = 10, client_id: int = 100) -> QueryRequest:
    """Return the explicit-grant query of one module context."""
    return _request(_EXPLICIT_SQL, module_slug="mso_jobs", program_id=program_id, client_id=client_id)


def _node(snapshot: GraphSnapshot, schema: str, table: str) -> str:
    """Return the identity of one published table."""
    return next(item.node_id for item in snapshot.tables if (item.ref.schema_name, item.ref.table) == (schema, table))


@pytest.mark.parametrize("declared", [True, False], ids=["declared-keys", "no-foreign-keys"])
async def test_explicit_access_with_and_without_foreign_keys(tmp_path: Path, declared: bool) -> None:
    """Each granted person appears once, same-name people stay distinct and joins are explained."""
    runtime, engine, snapshot = await _runtime(tmp_path, declared=declared)
    expected_kind = "declared-key" if declared else "inferred-key"
    assert {relation.kind for relation in snapshot.relations if relation.state == "eligible"} >= {expected_kind}
    if not declared:
        assert all(relation.kind == "inferred-key" for relation in snapshot.relations)

    result = await runtime.execute(_explicit())

    assert sorted(result.rows) == _EXPECTED_PEOPLE
    assert result.columns == ("first_name", "last_name")
    context = await GraphDatabaseToolkit(runtime).plan_join(
        "navigator", [_node(snapshot, "navigator", "modules"), _node(snapshot, "auth", "users")]
    )
    assert context.status == "ready"
    relations = {relation.relation_id: relation for relation in context.relations}
    assert context.join_paths
    path = [relations[relation_id] for relation_id in context.join_paths[0]]
    visited = {name for relation in path for name in (relation.source.table, relation.target.table)}
    assert {"modules", "modules_groups", "groups", "user_groups", "users"} <= visited
    assert all(relation.kind == expected_kind and relation.evidence and relation.column_pairs for relation in path)
    assert len(engine.requests) == 1
    await runtime.close()


async def test_identity_is_use_only(tmp_path: Path) -> None:
    """The internal identity groups people but can never be projected."""
    runtime, engine, _snapshot_value = await _runtime(tmp_path)

    report = await runtime.validate(_request("SELECT u.user_id, u.first_name FROM auth.users AS u"))

    assert (report.valid, report.code) == (False, "projection_denied")
    by_name = await runtime.execute(
        _request(_EXPLICIT_SQL.replace("u.user_id, ", ""), module_slug="mso_jobs", program_id=10, client_id=100)
    )
    # Grouping by display values would merge the two people called Alex Smith.
    assert len(by_name.rows) == len(_EXPECTED_PEOPLE) - 1
    assert len(engine.requests) == 1
    await runtime.close()


@pytest.mark.parametrize(
    ("statement", "remaining"),
    [
        ("UPDATE navigator.modules SET active = 0 WHERE module_id = 1", []),
        ("UPDATE navigator.client_modules SET active = 0 WHERE client_id = 100", []),
        ("UPDATE navigator.modules_groups SET active = 0 WHERE group_id = 6", _EXPECTED_PEOPLE[:2]),
        ("UPDATE auth.groups SET is_active = 0 WHERE group_id = 5", [("Alex", "Smith"), ("Jamie", "Doe")]),
        ("UPDATE auth.users SET is_active = 0 WHERE user_id = 3", _EXPECTED_PEOPLE[:2]),
    ],
    ids=["module", "client-module", "module-group", "group", "user"],
)
async def test_each_inactive_flag_excludes(tmp_path: Path, statement: str, remaining: list[tuple[str, str]]) -> None:
    """Deactivating any single link of the chain removes exactly the people it carried."""
    runtime, engine, _snapshot_value = await _runtime(tmp_path)
    assert sorted((await runtime.execute(_explicit())).rows) == _EXPECTED_PEOPLE

    engine.database.execute(statement)

    assert sorted((await runtime.execute(_explicit())).rows) == remaining
    await runtime.close()


@pytest.mark.parametrize("declared", [True, False], ids=["declared-keys", "no-foreign-keys"])
async def test_implicit_superusers_are_separate(tmp_path: Path, declared: bool) -> None:
    """Flagged and superuser-group members appear only in the separate implicit list."""
    runtime, _engine, _snapshot_value = await _runtime(tmp_path, declared=declared)
    request = _request(
        """
        SELECT u.first_name, u.last_name
        FROM auth.users AS u
        LEFT JOIN auth.user_groups AS ug ON ug.user_id = u.user_id
        LEFT JOIN auth.groups AS g ON ug.group_id = g.group_id
        WHERE u.is_active = TRUE AND (u.is_superuser = TRUE OR (g.group_id = :superuser_group_id AND g.is_active = TRUE))
        GROUP BY u.user_id, u.first_name, u.last_name
        """,
        superuser_group_id=1,
    )

    implicit = sorted((await runtime.execute(request)).rows)
    explicit = (await runtime.execute(_explicit())).rows

    assert implicit == [("Mia", "Supergroup"), ("Sam", "Superflag")]
    assert not set(implicit) & set(explicit)
    await runtime.close()


async def test_repeated_slug_exposes_both_contexts(tmp_path: Path) -> None:
    """The slug resolves to two contexts, the evidence that requires clarification; each stays separate."""
    runtime, _engine, _snapshot_value = await _runtime(tmp_path)
    contexts = await runtime.execute(
        _request(
            """
            SELECT mg.program_id, mg.client_id
            FROM navigator.modules AS m
            JOIN navigator.modules_groups AS mg ON mg.module_id = m.module_id
            WHERE m.module_slug = :module_slug
            GROUP BY mg.program_id, mg.client_id
            """,
            module_slug="mso_jobs",
        )
    )

    assert sorted(contexts.rows) == [(10, 100), (20, 200)]
    assert (await runtime.execute(_explicit(20, 200))).rows == (("Omar", "Otherprogram"),)
    await runtime.close()


async def test_indistinguishable_destinations_clarify(tmp_path: Path) -> None:
    """Two equally supported group tables yield clarification and no executable join."""
    runtime, engine, snapshot = await _runtime(tmp_path, declared=False, ambiguous=True)

    context = await GraphDatabaseToolkit(runtime).plan_join(
        "navigator", [_node(snapshot, "auth", "user_groups"), _node(snapshot, "auth", "groups")]
    )

    assert context.status == "needs_clarification"
    assert context.clarification
    with pytest.raises(GraphError) as caught:
        await runtime.execute(_explicit())
    assert caught.value.code == "join_unverified"
    assert engine.requests == []
    await runtime.close()


def _load_demo(name: str) -> ModuleType:
    """Import one example script from this worktree by path."""
    spec = importlib.util.spec_from_file_location(f"_graph_demo_{name}", _EXAMPLES / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_demo_prompt_has_no_schema_shortcuts() -> None:
    """The domain prompt states business rules without naming tables, joins or SQL."""
    demo = _load_demo("navigator_graph_agent")

    prompt = demo._domain_prompt("mso_jobs", 1).lower()

    for _schema, table in _SHAPES:
        if table != "groups":
            assert not set(prompt.replace(".", " ").replace(",", " ").split()) & {table}
    for shortcut in ("navigator.", "auth.", "modules_groups", "user_groups", "client_modules", "select ", "join "):
        assert shortcut not in prompt
    assert "mso_jobs" in prompt
    assert "identifier 1" in prompt


class _Boundary:
    """Fake host boundaries of a demo run."""

    def __init__(self, answer: Any, *, failures: dict[str, str] | None = None, error: Exception | None = None) -> None:
        self.answer = answer
        self.failures = failures or {"enrichment": "llm_unavailable"}
        self.error = error
        self.prompts: list[str] = []
        self.ask_options: list[dict[str, Any]] = []
        self.closed: list[str] = []

    def install(self, module: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
        """Replace the service, runtime and agent the demo constructs."""
        boundary = self

        class Service:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                pass

            async def build(self, *args: Any, **kwargs: Any) -> SimpleNamespace:
                if boundary.error is not None:
                    raise boundary.error
                return SimpleNamespace(failures=boundary.failures)

            async def close(self) -> None:
                boundary.closed.append("service")

        class Agent:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                pass

            async def configure(self) -> None:
                pass

            async def ask(self, prompt: str, **options: Any) -> SimpleNamespace:
                boundary.prompts.append(prompt)
                boundary.ask_options.append(options)
                structured = None if isinstance(boundary.answer, str) else boundary.answer
                return SimpleNamespace(output=boundary.answer, structured_output=structured)

            async def cleanup(self) -> None:
                boundary.closed.append("agent")

        monkeypatch.setattr(module, "DatabaseGraphService", Service)
        monkeypatch.setattr(module, "GraphQueryRuntime", lambda *args, **kwargs: object())
        monkeypatch.setattr(module, "DatabaseAgent", Agent)


def _host_policy(tmp_path: Path, **extra: Any) -> Path:
    """Write a host policy file accepted by the demos."""
    path = tmp_path / "policy.json"
    path.write_text(
        json.dumps(
            {
                "store_path": str(tmp_path / "catalog.db"),
                "connection": _connection().model_dump(mode="json"),
                "limits": _limits().model_dump(mode="json"),
                "taxonomy": {"version": "demo", "categories": []},
                "access": {
                    "subject_id": "operator",
                    "policy_revision": "v1",
                    "connection_ids": ["navigator"],
                    "table_grants": {},
                    "allowed_functions": [],
                },
                **extra,
            }
        ),
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize(
    ("answer", "build", "expected", "outcome"),
    [
        ({"explicit": ["Alex Smith", "Alex Smith", "Jamie Doe"]}, {}, True, "verified"),
        ({"explicit": [], "clarification": "Which program do you mean?"}, {}, True, "failed"),
        ({"explicit": ["Alex Smith", "Jamie Doe"]}, {}, True, "failed"),
        ({"explicit": ["Alex Smith", "Alex Smith", "Jamie Doe", "Mallory Root"]}, {}, True, "failed"),
        ({"explicit": ["Alex Smithson", "Alex Smith", "Jamie Doe"]}, {}, True, "failed"),
        ("Alex Smith; Alex Smith; Jamie Doe", {}, True, "failed"),
        (
            {"explicit": ["Alex Smith", "Alex Smith", "Jamie Doe"]},
            {"failures": {"view": "permission_denied"}},
            True,
            "failed",
        ),
        (None, {"error": GraphError("adapter_failed", "secret detail")}, True, "failed"),
        ({"explicit": [], "clarification": "Which program do you mean?"}, {}, False, "unverified"),
    ],
    ids=[
        "verified",
        "clarification",
        "merged-names",
        "extra-person",
        "substring",
        "missing-structured-output",
        "incomplete-scan",
        "build-error",
        "no-expectation",
    ],
)
async def test_demo_main_reports_only_verified_success(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
    answer: Any,
    build: dict[str, Any],
    expected: bool,
    outcome: str,
) -> None:
    """The demo exits non-zero on failure, never logs the answer and claims success only when verified."""
    demo = _load_demo("navigator_graph_agent")
    payload = demo._AccessAnswer(implicit=[], **answer) if isinstance(answer, dict) else answer
    boundary = _Boundary(payload, **build)
    boundary.install(demo, monkeypatch)
    people = {"expected_people": ["Alex Smith", "Alex Smith", "Jamie Doe"]} if expected else {}
    monkeypatch.setenv("NAVIGATOR_GRAPH_CONFIG", str(_host_policy(tmp_path, superuser_group_id=1, **people)))
    monkeypatch.setenv("NAVIGATOR_TEST_DSN", "unused")
    monkeypatch.setattr(sys, "argv", ["demo", "mso_jobs"])
    caplog.set_level(logging.INFO, logger=demo.__name__)

    if outcome == "failed":
        with pytest.raises(SystemExit) as caught:
            await demo.main()
        assert caught.value.code == 1
    else:
        await demo.main()

    logged = "\n".join(record.getMessage() for record in caplog.records if record.name == demo.__name__)
    assert ("verified the expected people" in logged) is (outcome == "verified")
    assert "Alex Smith" not in logged and "secret detail" not in logged
    assert boundary.closed == ["agent", "service"]
    if "error" not in build:
        out = capsys.readouterr().out
        if isinstance(answer, dict):
            assert json.loads(out.strip().splitlines()[-1])["explicit"] == answer["explicit"]
        else:
            assert answer in out
        assert "mso_jobs" in boundary.prompts[0]
        assert boundary.ask_options[0]["structured_output"] is demo._AccessAnswer


async def test_demo_main_configuration_exit_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Unconfigured exits normally; a configured run without a slug or superuser group fails."""
    demo = _load_demo("navigator_graph_agent")
    monkeypatch.delenv("NAVIGATOR_GRAPH_CONFIG", raising=False)
    monkeypatch.delenv("NAVIGATOR_GRAPH_MODULE_SLUG", raising=False)
    await demo.main()

    monkeypatch.setenv("NAVIGATOR_TEST_DSN", "unused")
    for extra, argv in (({"superuser_group_id": 1}, ["demo"]), ({}, ["demo", "mso_jobs"])):
        monkeypatch.setenv("NAVIGATOR_GRAPH_CONFIG", str(_host_policy(tmp_path, **extra)))
        monkeypatch.setattr(sys, "argv", argv)
        with pytest.raises(SystemExit) as caught:
            await demo.main()
        assert caught.value.code == 1


async def test_postgres_demo_migration_runs_twice(tmp_path: Path) -> None:
    """The one-shot migration helper succeeds on a legacy catalog and on its rerun."""
    demo = _load_demo("postgres_agent")
    store = SchemaStore(tmp_path / "schema.db")
    table_id = "table:legacy/navigator.modules"
    frontmatter = {"origin": "legacy", "schema": "navigator", "table": "modules", "completeness": 3}
    await store.upsert_pages(
        [
            WikiPageRecord(
                concept_id=table_id,
                title="navigator.modules",
                category="table",
                body=json.dumps(frontmatter) + "\n\n## DDL\n\nCREATE TABLE navigator.modules",
                source_id="schema:legacy",
            )
        ]
    )
    await store.upsert_columns(
        [ColumnRecord(table_id=table_id, ordinal=0, name="module_id", data_type="integer", is_primary_key=True)]
    )
    payload = {
        "migration": {
            "mapping": {"legacy": _connection().model_dump(mode="json")},
            "backup_path": str(tmp_path / "backup.sqlite"),
        }
    }

    await demo._migrate_if_requested(store, payload)
    await demo._migrate_if_requested(store, payload)

    assert (tmp_path / "backup.sqlite").exists()
    page = await store.get_page(table_id)
    assert page is not None and page["attrs"]["graph_node_id"].startswith("table:v2:")
