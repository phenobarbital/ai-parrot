"""Startup warning when a query toolkit has no data catalog configured."""
import logging

from parrot.datacatalog.models import TRUSTED_INTERNAL
from parrot.tools.databasequery.toolkit import DatabaseQueryToolkit


def _warned(caplog) -> bool:
    return any("no data_catalog configured" in r.getMessage() for r in caplog.records)


def test_warns_without_catalog(caplog):
    with caplog.at_level(logging.WARNING):
        DatabaseQueryToolkit()
    assert _warned(caplog)


def test_silent_when_trusted(caplog):
    with caplog.at_level(logging.WARNING):
        DatabaseQueryToolkit(data_catalog=TRUSTED_INTERNAL)
    assert not _warned(caplog)
