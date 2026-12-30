"""
Catalog models for the Web Browsing subsystem.

A **site** groups a set of named, parameterized **actions** ("guiones"):
deterministic scripts expressed with the same BrowserAction DSL used by
``WebScrapingToolkit`` (``parrot_tools.scraping.models``). Actions are
stored on disk — one folder per site, one JSON file per action — so an
agent can resolve a natural-language request ("inicia sesión en Hooba")
to a concrete, replayable step sequence.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional
from urllib.parse import urlparse, urlsplit

from pydantic import BaseModel, Field, field_validator, model_validator

#: Kinds of catalogued actions:
#: - ``navigation``: pure page movement (go to dashboard, open CRM tab).
#: - ``operation``: does something on the site (refresh a dashboard,
#:   download a report, create an invoice draft).
#: - ``composite``: no steps of its own — references other actions of the
#:   same site in order, forming a deterministic flow.
ActionKind = Literal["navigation", "operation", "composite"]

#: Placeholder names reserved by the Loop executor
#: (``{{index}}``/``{{index_1}}`` and the loop's ``value_name``, which
#: defaults to ``value``). Action parameters must not shadow them.
RESERVED_PLACEHOLDERS = frozenset({"index", "index_1", "value"})

_SLUG_RE = re.compile(r"[^a-z0-9-]+")


def slugify(value: str) -> str:
    """Convert an arbitrary name into a filesystem-safe slug.

    Args:
        value: Raw name (site or action).

    Returns:
        Lowercase slug containing only ``[a-z0-9-]``.

    Raises:
        ValueError: If nothing remains after sanitization.
    """
    slug = _SLUG_RE.sub("-", value.strip().lower()).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)
    if not slug:
        raise ValueError(f"Cannot derive a slug from {value!r}")
    return slug


class ActionParam(BaseModel):
    """Declared parameter of a :class:`SiteAction`.

    Parameters are substituted into step string fields via ``{{name}}``
    placeholders before execution (see
    :func:`parrot_tools.browsing.templating.render_steps`).

    Args:
        description: What the parameter means — shown to the LLM so it
            can map user intent ("factura al cliente X") to parameters.
        required: Whether the caller must provide a value.
        default: Value used when the caller omits the parameter.
        example: Example value, purely documentational.
    """

    description: str = ""
    required: bool = True
    default: Optional[Any] = None
    example: Optional[str] = None


class ComposedRef(BaseModel):
    """One entry of a composite action: a reference to a sibling action.

    Args:
        action: Name (slug) of the referenced action in the same site.
        params: Parameter bindings for the referenced action. String
            values may contain ``{{name}}`` placeholders resolved against
            the *parent* composite's parameters.
    """

    action: str
    params: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("action")
    @classmethod
    def _slug_action(cls, v: str) -> str:
        return slugify(v)


class SiteInfo(BaseModel):
    """Metadata of a catalogued site (one folder in the catalog).

    Args:
        site: Slug identifying the site folder (auto-derived from
            ``base_url`` domain when omitted).
        base_url: Root URL of the site (e.g. ``https://hooba.es``).
        title: Human-friendly name ("Hooba").
        description: What the site is — helps natural-language matching.
        aliases: Alternative names users may employ ("hooba", "hooba.es").
        created_at: Creation timestamp (UTC).
        updated_at: Last modification timestamp (UTC).
    """

    site: str = ""
    base_url: str
    title: str = ""
    description: str = ""
    aliases: List[str] = Field(default_factory=list)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    updated_at: Optional[datetime] = None

    @property
    def domain(self) -> str:
        """Netloc of ``base_url`` (without credentials/port handling)."""
        return urlparse(self.base_url).netloc.lower()

    def model_post_init(self, __context: Any) -> None:
        """Auto-derive slug and title from the base URL when omitted."""
        if not self.site:
            self.site = slugify(self.domain or self.base_url)
        else:
            self.site = slugify(self.site)
        if not self.title:
            self.title = self.domain or self.site

    def matches(self, query: str) -> bool:
        """Check whether *query* plausibly refers to this site.

        Matches (case-insensitive) against slug, aliases, domain (with and
        without a ``www.`` prefix), base URL, and title.
        """
        q = query.strip().lower()
        if not q:
            return False
        domain = self.domain
        bare_domain = domain.removeprefix("www.")
        candidates = {
            self.site,
            domain,
            bare_domain,
            self.base_url.lower(),
            self.title.lower(),
            *(a.strip().lower() for a in self.aliases),
        }
        if q in candidates:
            return True
        try:
            return slugify(q) in {self.site, slugify(bare_domain) if bare_domain else ""}
        except ValueError:
            return False


class SiteAction(BaseModel):
    """A catalogued, deterministic script for one site.

    Non-composite actions carry ``steps`` — raw dicts in the BrowserAction
    DSL (the same shape ``ScrapingPlan.steps`` uses); call
    :meth:`validate_steps` to type-check them. Composite actions carry
    ``compose`` instead: an ordered list of references to sibling actions.

    Args:
        site: Site slug this action belongs to (set by the catalog).
        name: Action slug — unique within the site.
        title: Human-friendly name ("Iniciar sesión").
        description: Natural-language description of what the action does
            and when to use it. This is the LLM's matching material.
        kind: ``navigation`` / ``operation`` / ``composite``.
        params: Declared parameters keyed by name.
        steps: BrowserAction DSL steps (non-composite only).
        compose: Ordered references to sibling actions (composite only).
        requires: Names of prerequisite actions (e.g. ``["login"]``)
            executed beforehand unless already satisfied in the running
            sequence.
        tags: Free-form categorization tags.
        version: Script version string.
        source: Origin of the script (``user``, ``llm``, ``recorded``).
        created_at: Creation timestamp (UTC).
        updated_at: Last modification timestamp (UTC).
    """

    site: str = ""
    name: str
    title: str = ""
    description: str
    kind: ActionKind = "operation"
    params: Dict[str, ActionParam] = Field(default_factory=dict)
    steps: List[Dict[str, Any]] = Field(default_factory=list)
    compose: List[ComposedRef] = Field(default_factory=list)
    requires: List[str] = Field(default_factory=list)
    tags: List[str] = Field(default_factory=list)
    version: str = "1.0"
    source: str = "user"
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    updated_at: Optional[datetime] = None

    @field_validator("name")
    @classmethod
    def _slug_name(cls, v: str) -> str:
        return slugify(v)

    @field_validator("requires")
    @classmethod
    def _slug_requires(cls, v: List[str]) -> List[str]:
        return [slugify(item) for item in v]

    @field_validator("params")
    @classmethod
    def _reject_reserved_params(
        cls, v: Dict[str, ActionParam]
    ) -> Dict[str, ActionParam]:
        clashes = RESERVED_PLACEHOLDERS.intersection(v)
        if clashes:
            raise ValueError(
                f"Parameter name(s) {sorted(clashes)} are reserved by the "
                "Loop executor placeholders; rename them."
            )
        return v

    @model_validator(mode="after")
    def _check_shape(self) -> "SiteAction":
        if self.kind == "composite":
            if not self.compose:
                raise ValueError(
                    "composite action requires a non-empty 'compose' list"
                )
            if self.steps:
                raise ValueError(
                    "composite action must not carry 'steps' — put them in "
                    "the referenced actions instead"
                )
        else:
            if not self.steps:
                raise ValueError(
                    f"{self.kind} action requires a non-empty 'steps' list"
                )
            if self.compose:
                raise ValueError(
                    f"{self.kind} action must not carry 'compose' — use "
                    "kind='composite' for that"
                )
        return self

    def validate_steps(self) -> None:
        """Type-check ``steps`` against the BrowserAction DSL.

        Collects every step's validation error and raises once, so a
        malformed script fails at save time — before any browser opens.

        Raises:
            ValueError: One or more steps are invalid; the message names
                each offending step index.
        """
        if not self.steps:
            return
        from pydantic import ValidationError

        from parrot_tools.scraping.models import BrowserActionTypeAdapter

        errors: List[str] = []
        for idx, raw in enumerate(self.steps):
            try:
                BrowserActionTypeAdapter.validate_python(raw)
            except ValidationError as exc:
                errors.append(f"step {idx}: {exc}")
        if errors:
            raise ValueError(
                f"{len(errors)} invalid step(s):\n" + "\n".join(errors)
            )

    def summary(self) -> Dict[str, Any]:
        """Compact projection for catalog listings shown to the LLM."""
        return {
            "site": self.site,
            "name": self.name,
            "title": self.title,
            "kind": self.kind,
            "description": self.description,
            "params": {
                key: {
                    "description": p.description,
                    "required": p.required,
                    "default": p.default,
                    "example": p.example,
                }
                for key, p in self.params.items()
            },
            "requires": self.requires,
            "compose": [ref.action for ref in self.compose],
            "tags": self.tags,
            "version": self.version,
        }


class WebTaskEntry(BaseModel):
    """One step of a :class:`WebTaskRequest` plan.

    Args:
        action: Catalogued action name to execute.
        data: Parameter values for that action.
    """

    action: str
    data: Dict[str, Any] = Field(default_factory=dict)


def _as_utc(value: datetime) -> datetime:
    """Normalize an aware timestamp to UTC for deterministic RFC 3339 output."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must include a UTC offset")
    return value.astimezone(timezone.utc)


def http_origin(url: Any) -> str | None:
    """Normalize a URL to its HTTP(S) scheme, host and non-default port, or None."""
    try:
        parsed = urlsplit(str(url))
        host, port = parsed.hostname, parsed.port
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"} or not host:
        return None
    origin = f"{parsed.scheme}://[{host}]" if ":" in host else f"{parsed.scheme}://{host}"
    if port is not None and port != {"http": 80, "https": 443}[parsed.scheme]:
        origin = f"{origin}:{port}"
    return origin


class InspectionConfig(BaseModel):
    """Validate operator-only settings, origins and bounds, rejecting unknown options."""

    model_config = {"extra": "forbid", "strict": True}

    connection_mode: Literal["launch", "attach"] = "launch"
    cdp_endpoint_url: str | None = Field(default=None, max_length=4096)
    include_other_contexts: bool = False
    capture_console: bool = True
    capture_network: bool = True
    max_console_messages: int = Field(default=1000, ge=1, le=5000)
    max_network_requests: int = Field(default=500, ge=1, le=5000)
    allowed_origins: list[str] = Field(default_factory=list)
    allow_json_bodies: bool = False
    capture_websockets: bool = False
    allow_interception: bool = False

    @field_validator("allowed_origins")
    @classmethod
    def _normalize_origins(cls, origins: list[str]) -> list[str]:
        normalized: list[str] = []
        for origin in origins:
            if len(origin) > 4096:
                raise ValueError("allowed_origins must contain exact HTTP(S) origins")
            parsed = urlparse(origin)
            try:
                host = parsed.hostname
                port = parsed.port
            except ValueError as exc:
                raise ValueError("allowed_origins must contain exact HTTP(S) origins") from exc
            if (
                origin != origin.strip()
                or parsed.scheme not in {"http", "https"}
                or not host
                or "*" in host
                or port == 0
                or parsed.username is not None
                or parsed.password is not None
                or parsed.path not in {"", "/"}
                or parsed.params
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError("allowed_origins must contain exact HTTP(S) origins")
            normalized_origin = http_origin(origin)
            if normalized_origin not in normalized:
                normalized.append(normalized_origin)
        return normalized

    @model_validator(mode="after")
    def _validate_operator_policy(self) -> "InspectionConfig":
        if self.connection_mode == "attach" and not self.cdp_endpoint_url:
            raise ValueError("attach mode requires cdp_endpoint_url")
        if self.connection_mode == "launch" and self.cdp_endpoint_url is not None:
            raise ValueError("cdp_endpoint_url is only valid in attach mode")
        if (self.allow_json_bodies or self.allow_interception) and not self.allowed_origins:
            raise ValueError("advanced data access requires allowed_origins")
        if self.allow_json_bodies and not self.capture_network:
            raise ValueError("allow_json_bodies requires capture_network")
        return self


class TabInfo(BaseModel):
    """Expose scrubbed metadata for one authorized page."""

    model_config = {"extra": "forbid", "strict": True}

    tab_id: str = Field(min_length=1, max_length=4096)
    context_id: str = Field(min_length=1, max_length=4096)
    title: str = Field(max_length=4096)
    url: str = Field(max_length=4096)
    selected: bool


class ConsoleEntry(BaseModel):
    """Represent a bounded console event or uncaught exception."""

    model_config = {"extra": "forbid", "strict": True}

    id: str = Field(min_length=1, max_length=4096)
    seq: int = Field(ge=0)
    timestamp: datetime
    navigation: int = Field(ge=0)
    source: Literal["console", "pageerror"]
    level: Literal["debug", "info", "log", "warning", "error"]
    message: str = Field(max_length=4096)
    url: str | None = Field(default=None, max_length=4096)
    line: int | None = Field(default=None, ge=0)
    column: int | None = Field(default=None, ge=0)
    stack: str | None = Field(default=None, max_length=16384)
    truncated: bool

    _timestamp_utc = field_validator("timestamp")(_as_utc)


class NetworkEntry(BaseModel):
    """Represent the latest sanitized state of one HTTP hop."""

    model_config = {"extra": "forbid", "strict": True}

    request_id: str = Field(min_length=1, max_length=4096)
    seq: int = Field(ge=0)
    timestamp: datetime
    navigation: int = Field(ge=0)
    method: str = Field(max_length=4096)
    url: str = Field(max_length=4096)
    resource_type: str = Field(max_length=4096)
    state: Literal["pending", "headers", "finished", "failed"]
    status: int | None = Field(default=None, ge=100, le=599)
    mime: str | None = Field(default=None, max_length=4096)
    duration_ms: float | None = Field(default=None, ge=0)
    size_bytes: int | None = Field(default=None, ge=0)
    failure: str | None = Field(default=None, max_length=4096)
    redirected_from: str | None = Field(default=None, max_length=4096)
    redirected_to: str | None = Field(default=None, max_length=4096)
    intercepted: bool

    _timestamp_utc = field_validator("timestamp")(_as_utc)


class FrameEntry(BaseModel):
    """Represent direction, size and permitted sanitized text from one socket."""

    model_config = {"extra": "forbid", "strict": True}

    id: str = Field(min_length=1, max_length=4096)
    seq: int = Field(ge=0)
    timestamp: datetime
    navigation: int = Field(ge=0)
    socket_id: str = Field(min_length=1, max_length=4096)
    url: str = Field(max_length=4096)
    direction: Literal["sent", "received"]
    kind: Literal["text", "binary"]
    size_bytes: int = Field(ge=0)
    preview: str | None = Field(default=None, max_length=512)
    truncated: bool

    _timestamp_utc = field_validator("timestamp")(_as_utc)


class CapturePage(BaseModel):
    """Validate a bounded single-stream result, cursor and gap metadata."""

    model_config = {"extra": "forbid", "strict": True}

    capture_id: str = Field(min_length=1, max_length=4096)
    tab_id: str = Field(min_length=1, max_length=4096)
    started_at: datetime
    items: list[ConsoleEntry] | list[NetworkEntry] | list[FrameEntry] = Field(max_length=100)
    next_cursor: str | None = Field(max_length=4096)
    has_more: bool
    dropped: int = Field(ge=0)
    gap: bool

    _started_at_utc = field_validator("started_at")(_as_utc)

    @model_validator(mode="after")
    def _validate_stream_and_size(self) -> "CapturePage":
        if len({type(item) for item in self.items}) > 1:
            raise ValueError("items must contain exactly one stream type")
        if len(self.model_dump_json().encode("utf-8")) > 128 * 1024:
            raise ValueError("serialized capture page exceeds 128 KiB")
        return self


class WebTaskRequest(BaseModel):
    """Structured browsing request an LLM prepares from natural language.

    This is the single, deterministic contract between an agent and the
    toolkit: the LLM turns "register a customer at hooba" into
    ``{"site": "hooba", "action": "register-customer", "data": {...}}``
    and the toolkit resolves the site's catalog, loads the script and
    replays it with the provided data — no improvised navigation.

    Exactly ONE of ``action`` (single intent) or ``plan`` (ordered
    multi-action flow) must be set.

    Args:
        site: Site reference — slug, alias, domain or title ("hooba").
        action: Catalogued action to execute (single-intent form).
        data: Parameter values for ``action``; with ``plan``, shared
            values applied to every entry (entry data wins).
        plan: Ordered entries for a multi-action flow (alternative to
            ``action``).
        include_requires: Auto-run prerequisite actions (e.g. login).
        stop_on_error: Abort remaining actions when one fails.
    """

    site: str
    action: Optional[str] = None
    data: Dict[str, Any] = Field(default_factory=dict)
    plan: Optional[List[WebTaskEntry]] = None
    include_requires: bool = True
    stop_on_error: bool = True
    capture_id: str | None = None

    @model_validator(mode="after")
    def _exactly_one_target(self) -> "WebTaskRequest":
        if bool(self.action) == bool(self.plan):
            raise ValueError(
                "Provide exactly one of 'action' (single intent) or "
                "'plan' (ordered multi-action flow)."
            )
        return self


class ActionRunSummary(BaseModel):
    """Outcome of executing ONE resolved action within a sequence.

    Args:
        action: Action name (slug).
        kind: Action kind executed.
        success: Whether every step completed.
        error: Error message when the action failed.
        extracted_data: Data produced by Extract/GetText/... steps.
        elapsed_ms: Wall-clock execution time in milliseconds.
        injected: True when the action was auto-injected as a
            prerequisite (``requires``) rather than requested explicitly.
    """

    action: str
    kind: ActionKind = "operation"
    success: bool
    error: Optional[str] = None
    extracted_data: Dict[str, Any] = Field(default_factory=dict)
    elapsed_ms: int = 0
    injected: bool = False


class SequenceRunResult(BaseModel):
    """Outcome of a full (possibly composite) action run.

    Args:
        success: True when every executed action succeeded.
        site: Site slug the sequence ran against.
        requested: What the caller asked for (action names, in order).
        executed: Per-action outcomes, in execution order.
        extracted_data: Merged extraction output. Later actions win the
            bare key on conflicts; each displaced earlier value remains
            reachable under ``{earlier_action}.{key}`` (per-action data
            is also kept intact on each ``executed`` entry).
        stopped_early: True when execution aborted on a failed action.
    """

    success: bool
    site: str
    requested: List[str] = Field(default_factory=list)
    executed: List[ActionRunSummary] = Field(default_factory=list)
    extracted_data: Dict[str, Any] = Field(default_factory=dict)
    stopped_early: bool = False
