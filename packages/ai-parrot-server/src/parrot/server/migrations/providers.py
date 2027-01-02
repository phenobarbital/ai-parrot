"""Fixed navigator ownership for optional server sets."""

from parrot.migrations.models import MigrationSet


def ui_surfaces_set() -> MigrationSet:
    """Own navigator.ui_surfaces and navigator.ui_surface_shares only."""
    return MigrationSet(
        name="ui_surfaces",
        package="parrot.server.migrations",
        resource_dir="sql/ui_surfaces",
        tables=("navigator.ui_surfaces", "navigator.ui_surface_shares"),
    )


def crew_definitions_set() -> MigrationSet:
    """Own navigator.crew_definitions only."""
    return MigrationSet(
        name="crew_definitions",
        package="parrot.server.migrations",
        resource_dir="sql/crew_definitions",
        tables=("navigator.crew_definitions",),
    )


def metric_definitions_set() -> MigrationSet:
    """Own navigator.metric_definitions only."""
    return MigrationSet(
        name="metric_definitions",
        package="parrot.server.migrations",
        resource_dir="sql/metric_definitions",
        tables=("navigator.metric_definitions",),
    )


def data_catalog_set() -> MigrationSet:
    """Own the data catalog migration set with its historical identity.

    The name, resource directory and ``tables`` tuple are stable identities recorded in the
    migration ledger, so they stay exactly as they were for databases already stamped at 001.
    Migration 002 (``002_agent_query_slugs.sql``) introduces the agent-private relation
    ``navigator.agent_catalog_query_slugs`` in the same versioned resource directory. It is not
    listed in ``tables``, so the recorded target identity of 001 remains unchanged.
    """
    return MigrationSet(
        name="data_catalog",
        package="parrot.server.migrations",
        resource_dir="sql/data_catalog",
        tables=("navigator.data_catalog",),
    )


def recipes_set() -> MigrationSet:
    """Own navigator.infographic_recipes only."""
    return MigrationSet(
        name="recipes",
        package="parrot.server.migrations",
        resource_dir="sql/recipes",
        tables=("navigator.infographic_recipes",),
    )


def scheduler_set() -> MigrationSet:
    """Own navigator.service_scheduler only."""
    return MigrationSet(
        name="scheduler",
        package="parrot.server.migrations",
        resource_dir="sql/scheduler",
        tables=("navigator.service_scheduler",),
    )
