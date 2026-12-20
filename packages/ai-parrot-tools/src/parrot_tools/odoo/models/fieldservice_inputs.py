"""Inputs of the nine FEAT-936 field-service tools."""

from __future__ import annotations

import base64
import binascii
import re
from datetime import date as _date

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from .inputs import _OdooBaseInput

_PIN_RE = re.compile(r"[0-9]+")
_ISO_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _check_iso_date(value: str | None) -> str | None:
    """Return *value* when it is a strict ``YYYY-MM-DD`` date (or None)."""
    if value is None:
        return None
    if not _ISO_DATE_RE.fullmatch(value):
        raise ValueError("date must be an ISO date in YYYY-MM-DD format")
    try:
        _date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("date must be a valid calendar date in YYYY-MM-DD format") from exc
    return value


def _check_pin(value: str) -> str:
    """Return the PIN unchanged when it is a non-empty digit string; never echo it on failure."""
    if not isinstance(value, str) or _PIN_RE.fullmatch(value) is None:
        raise ValueError("pin must be a non-empty numeric string")
    return value


_DATA_URI = re.compile(r"^data:image/[a-z0-9.+-]+;base64,", re.IGNORECASE)
_HEIF_BRANDS = (b"heic", b"heix", b"hevc", b"heim", b"heis", b"mif1", b"msf1", b"avif")


def _is_image(data: bytes) -> bool:
    """True when *data* starts with a JPEG, PNG, GIF, WebP or HEIF/AVIF signature."""
    return (
        data.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"GIF87a", b"GIF89a"))
        or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")
        or (data[4:8] == b"ftyp" and data[8:12] in _HEIF_BRANDS)
    )


def _check_photo(value: str | None) -> str | None:
    """Accept a base64 image (bare, or a ``data:image/...;base64,`` URL); return the bare base64.

    A URL would make the server fetch whatever a caller (possibly a model) names — internal hosts
    included — so the caller sends the image bytes. Strict base64 alone is not enough: short words
    such as ``"test"`` decode too, so the bytes must carry an image signature.
    """
    if value is None:
        return None
    bare = _DATA_URI.sub("", value.strip(), count=1)
    try:
        decoded = base64.b64decode(bare, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("photo must be a base64-encoded image") from exc
    if not _is_image(decoded):
        raise ValueError("photo must be a base64-encoded JPEG, PNG, GIF, WebP or HEIF image")
    return bare


def _redact_pin_errors(exc: ValidationError) -> ValidationError:
    """Rebuild *exc* with every ``pin`` value masked in its ``input`` payloads (AC9).

    ``hide_input_in_errors`` only affects ``str(exc)``; ``errors()`` and ``json()`` would still carry the PIN.
    """
    details: list[Any] = []
    for err in exc.errors():
        raw = err.get("input")
        if isinstance(raw, dict):
            raw = {key: ("<redacted>" if key == "pin" else value) for key, value in raw.items()}
        elif "pin" in err["loc"]:
            raw = "<redacted>"
        item: dict[str, Any] = {"type": err["type"], "loc": err["loc"], "input": raw}
        if "ctx" in err:
            item["ctx"] = err["ctx"]
        details.append(item)
    return ValidationError.from_exception_data(exc.title, details)


class _PinInput(_OdooBaseInput):
    """Shared base of the two PIN-bearing inputs: numeric ``pin`` that never leaves through an error."""

    model_config = ConfigDict(hide_input_in_errors=True)  # AC9: validation errors must not echo the PIN

    rep_id: int = Field(..., ge=1)
    pin: str

    @model_validator(mode="wrap")
    @classmethod
    def _redact_errors(cls, data: Any, handler: Any) -> Any:
        """Re-raise validation failures with the PIN masked and no chained original exception."""
        sanitized: ValidationError | None = None
        try:
            return handler(data)
        except ValidationError as exc:
            sanitized = _redact_pin_errors(exc)
        raise sanitized

    @field_validator("pin")
    @classmethod
    def _validate_pin(cls, value: str) -> str:
        """Require a numeric PIN string without echoing it."""
        return _check_pin(value)


class ReturnLine(BaseModel):
    """Positive finite return quantity for a product with unambiguous original-move provenance."""

    product_id: int = Field(..., ge=1)
    quantity: float = Field(..., gt=0, allow_inf_nan=False)


class GetTodayFsosInput(_OdooBaseInput):
    """Input for get_today_fsos: the representative (``fsm.person`` id) whose business-day route is listed."""

    rep_id: int = Field(..., ge=1)


class GetLoadingSummaryInput(_OdooBaseInput):
    """Input for get_loading_summary; ``date`` is strict ISO YYYY-MM-DD, default today in the location timezone."""

    rep_id: int = Field(..., ge=1)
    date: str | None = None

    @field_validator("date")
    @classmethod
    def _validate_date(cls, value: str | None) -> str | None:
        """Require a strict ISO date or None."""
        return _check_iso_date(value)


class GetKioskInput(_OdooBaseInput):
    """Input for get_kiosk."""

    location_id: int = Field(..., ge=1)


class CreateReturnDraftInput(_OdooBaseInput):
    """Validate order, nonempty lines, nonblank reason and base64 photo before any mutation."""

    order_id: int = Field(..., ge=1)
    lines: list[ReturnLine] = Field(..., min_length=1)
    reason: str
    photo: str | None = None

    @field_validator("lines")
    @classmethod
    def _unique_products(cls, value: list[ReturnLine]) -> list[ReturnLine]:
        """Reject duplicate product lines (ambiguous provenance, spec §2)."""
        ids = [line.product_id for line in value]
        if len(ids) != len(set(ids)):
            raise ValueError("lines must not repeat a product_id")
        return value

    @field_validator("reason")
    @classmethod
    def _non_blank(cls, value: str) -> str:
        """Reject a blank reason."""
        stripped = value.strip()
        if not stripped:
            raise ValueError("reason must not be blank")
        return stripped

    @field_validator("photo")
    @classmethod
    def _validate_photo(cls, value: str | None) -> str | None:
        """Require a base64-encoded image (see ``_check_photo``)."""
        return _check_photo(value)


class ValidateLoadingPickInput(_PinInput):
    """Input for validate_loading_pick; ``pin`` is a numeric string (leading zeroes kept), never echoed."""


class ValidateReturnsInput(_PinInput):
    """Input for validate_returns; same PIN rules as ValidateLoadingPickInput."""


class GetReturnSummaryInput(_OdooBaseInput):
    """Input for get_return_summary; same date rules as GetLoadingSummaryInput."""

    rep_id: int = Field(..., ge=1)
    date: str | None = None

    @field_validator("date")
    @classmethod
    def _validate_date(cls, value: str | None) -> str | None:
        """Require a strict ISO date or None."""
        return _check_iso_date(value)


MAX_ACTIVITIES = 20  # the approval names every activity (FEAT-1044 §2.5)


def _unique_positive_ids(value: list[int]) -> list[int]:
    """Require every id >= 1 and no duplicates; the error names the offending id."""
    seen: set[int] = set()
    for item in value:
        if item < 1:
            raise ValueError(f"activity id must be >= 1, got {item}")
        if item in seen:
            raise ValueError(f"duplicate activity id {item}")
        seen.add(item)
    return value


class CompleteFsoInput(_OdooBaseInput):
    """Input for complete_fso."""

    order_id: int = Field(..., ge=1)
    activity_ids: list[int] = Field(default_factory=list, max_length=MAX_ACTIVITIES)

    @field_validator("activity_ids")
    @classmethod
    def _check_activity_ids(cls, value: list[int]) -> list[int]:
        """Unique, positive ids (FEAT-1044 §2.5)."""
        return _unique_positive_ids(value)


class CompleteFsoActivitiesInput(_OdooBaseInput):
    """Input for complete_fso_activities (FEAT-1044)."""

    order_id: int = Field(..., ge=1)
    activity_ids: list[int] = Field(..., min_length=1, max_length=MAX_ACTIVITIES)

    @field_validator("activity_ids")
    @classmethod
    def _check_activity_ids(cls, value: list[int]) -> list[int]:
        """Unique, positive ids (FEAT-1044 §2.5)."""
        return _unique_positive_ids(value)


class GetFsoDetailInput(_OdooBaseInput):
    """Input for get_fso_detail (v0.6)."""

    order_id: int = Field(..., ge=1)
