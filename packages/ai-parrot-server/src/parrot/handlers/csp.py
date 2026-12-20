"""Content-Security-Policy header builder for infographic HTML serving (FEAT-197).

This helper constructs the full CSP header set required by the public
artifact-HTML endpoint (TASK-1322).  The policy is:

    default-src 'self';
    script-src 'self' 'unsafe-inline' [<cdn origins from js_bundles>];
    style-src 'self' 'unsafe-inline';
    img-src 'self' data:;
    object-src 'none';
    base-uri 'self';
    form-action 'none';
    frame-ancestors [<INFOGRAPHIC_FRAME_ANCESTORS env var or 'self'>];

Plus the non-negotiable security headers:
    X-Content-Type-Options: nosniff
    Referrer-Policy: no-referrer

The ``frame-ancestors`` value is driven by the ``INFOGRAPHIC_FRAME_ANCESTORS``
environment variable (comma-separated list, default ``'self'``).  The
``script-src`` CDN origins are derived from the template's ``JSBundle``
entries whose ``scope == 'cdn'``.

CSP MUST be set via HTTP *response header*, not via ``<meta http-equiv>`` —
this is the only way to ensure the policy is enforced before the page parses.

Design note on ``'unsafe-inline'`` in ``script-src``:
    ECharts requires inline JavaScript for chart initialisation (the
    ``echarts.init()`` call and dataset binding). ``'unsafe-inline'`` is
    intentionally included in ``script-src`` to allow this. As a consequence,
    hash-based inline script allowlisting cannot be used as an additional
    enforcement mechanism — any inline ``<script>`` block present in the
    rendered HTML will execute without restriction.

Mitigations in place:
    - External scripts are restricted to an explicit CDN allowlist enforced by SRI.
    - The ``validate_enhanced_html`` checker in ``_enhance_html_check.py`` blocks
      any external script source not present in the ``JSBundle`` whitelist.
    - ``object-src 'none'`` prevents plugin-based execution vectors.
    - ``base-uri 'self'`` prevents base-tag hijacking.
    - ``form-action 'none'`` prevents cross-origin form submission from the infographic.

Known limitation:
    CSS injection via LLM-generated ``color`` attributes is mitigated by
    ``_validate_css_color`` validators on all block models, but not fully eliminated.
"""
from __future__ import annotations

import os
from typing import Iterable, Mapping
from urllib.parse import urlparse


def _origin_of(url: str) -> str:
    """Extract the origin (scheme + host + optional port) from a URL.

    Args:
        url: Fully-qualified URL, e.g. ``https://cdn.jsdelivr.net/...``.

    Returns:
        Origin string, e.g. ``https://cdn.jsdelivr.net``.
    """
    parsed = urlparse(url)
    if parsed.port:
        return f"{parsed.scheme}://{parsed.hostname}:{parsed.port}"
    return f"{parsed.scheme}://{parsed.hostname}"


def build_report_csp_headers() -> Mapping[str, str]:
    """Build the sandbox headers for report HTML served from ``/static/reports/``.

    Report HTML is rendered from caller-controlled objects, so it must not run
    with the application origin. ``sandbox allow-scripts`` without
    ``allow-same-origin`` gives the document an opaque origin: chart scripts
    run, but cannot reach the application's DOM, storage or cookies.
    ``connect-src 'none'`` blocks network calls from scripts, which also blocks
    charts that fetch their data or tiles at view time (for example plotly geo and
    mapbox traces). ``allow-downloads`` keeps the chart toolbar export buttons working.

    The hosts below are the ones referenced by the HTML of the supported
    renderers (altair, plotly, folium). ``'unsafe-eval'`` is required by Vega's
    expression compiler.

    aiohttp applies these headers through the hook that ``BotManager``
    registers. A reverse proxy that serves these files directly must send the
    same headers, or serve them from a separate origin.

    Returns:
        Dict mapping header name to header value. ``Content-Security-Policy``
        must be *added* to a response, so that an existing policy stays
        enforced.
    """
    cdn = "https://cdn.jsdelivr.net https://cdnjs.cloudflare.com"
    styles = f"{cdn} https://netdna.bootstrapcdn.com"
    tiles = "https://tile.openstreetmap.org https://*.tile.openstreetmap.org https://*.basemaps.cartocdn.com"
    csp = (
        "sandbox allow-scripts allow-downloads; "
        "default-src 'none'; "
        f"script-src 'unsafe-inline' 'unsafe-eval' {cdn} https://cdn.plot.ly https://code.jquery.com; "
        f"style-src 'unsafe-inline' {styles}; "
        f"font-src data: {styles}; "
        f"img-src data: blob: {cdn} {tiles}; "
        "worker-src blob:; "
        "connect-src 'none'; "
        "object-src 'none'; "
        "base-uri 'none'; "
        "form-action 'none'"
    )
    return {
        "Content-Security-Policy": csp,
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    }


def build_csp_headers(
    *,
    js_bundles: Iterable[object] = (),
    frame_ancestors: str = "'self'",
) -> Mapping[str, str]:
    """Build the full CSP + security header set.

    Args:
        js_bundles: Iterable of ``JSBundle`` instances (may be empty).
            Only bundles with ``scope='cdn'`` and a non-empty ``url``
            contribute to ``script-src``.
        frame_ancestors: Space-separated ``frame-ancestors`` value.
            Defaults to ``'self'`` which prevents all embedding.
            Pass the value of ``INFOGRAPHIC_FRAME_ANCESTORS`` from env.

    Returns:
        Dict mapping header name → header value.  All keys are ready to
        be passed to ``web.Response(headers=...)``.
    """
    cdn_origins = " ".join(
        sorted({
            _origin_of(b.url)  # type: ignore[union-attr]
            for b in js_bundles
            if getattr(b, "scope", None) == "cdn" and getattr(b, "url", None)
        })
    )
    script_src = "'self' 'unsafe-inline'"
    if cdn_origins:
        script_src = f"{script_src} {cdn_origins}"

    csp = (
        f"default-src 'self'; "
        f"script-src {script_src}; "
        f"style-src 'self' 'unsafe-inline'; "
        f"img-src 'self' data:; "
        f"object-src 'none'; "
        f"base-uri 'self'; "
        f"form-action 'none'; "
        f"frame-ancestors {frame_ancestors}; "
    )
    return {
        "Content-Security-Policy": csp,
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    }


def frame_ancestors_from_env(
    env_var: str = "INFOGRAPHIC_FRAME_ANCESTORS",
    default: str = "'self'",
) -> str:
    """Read ``INFOGRAPHIC_FRAME_ANCESTORS`` and normalise to space-separated.

    Args:
        env_var: Environment variable name.
        default: Value to use when the env var is unset or empty.

    Returns:
        Space-separated ``frame-ancestors`` value, e.g.
        ``"https://a.example https://b.example"``.
    """
    raw = os.getenv(env_var, "").strip()
    if not raw:
        return default
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    return " ".join(parts) if parts else default
