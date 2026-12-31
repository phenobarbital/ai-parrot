"""Shared fixtures for ``handlers/studio/*`` tests (FEAT-467 TASK-2511)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from aiohttp import web
from parrot.handlers.studio import setup_studio_routes
from parrot.handlers.studio._base._pbac import _StudioPbacMixin


class _AllowAll:
    """PDP double that allows every Studio action."""

    def check_access(self, ctx, resource_type, resource_name, action):
        return SimpleNamespace(allowed=True)


def pytest_configure(config):
    config.addinivalue_line("markers", "no_studio_pdp: run without the default allow-all Studio PDP")


@pytest.fixture(autouse=True)
def _studio_pdp(request, monkeypatch):
    """Give apps without their own ``app['abac']`` an allow-all PDP.

    Studio denies when no decision can be made (FEAT-1089), and these suites test
    other behaviour. A test that installs ``app['abac']`` keeps its own.
    """
    if request.node.get_closest_marker("no_studio_pdp"):
        return
    own_evaluator = _StudioPbacMixin._get_pbac_evaluator
    own_context = _StudioPbacMixin._build_eval_context

    def _installed(view):
        return isinstance(view.request.app.get("abac"), SimpleNamespace) or own_evaluator(view) is not None

    def _evaluator(view):
        return own_evaluator(view) if _installed(view) else _AllowAll()

    async def _context(view):
        return await own_context(view) if _installed(view) else object()

    monkeypatch.setattr(_StudioPbacMixin, "_get_pbac_evaluator", _evaluator)
    monkeypatch.setattr(_StudioPbacMixin, "_build_eval_context", _context)


@pytest.fixture
def studio_app() -> web.Application:
    """A bare aiohttp Application with ``setup_studio_routes`` applied.

    TASK-2511 registers no concrete endpoints yet — later tasks
    (TASK-2512..TASK-2521) add their own ``add_view`` calls inside
    ``setup_studio_routes``. This fixture exists so later Studio test
    suites can build on it without re-deriving the wiring pattern.
    """
    app = web.Application()
    setup_studio_routes(app)
    return app
