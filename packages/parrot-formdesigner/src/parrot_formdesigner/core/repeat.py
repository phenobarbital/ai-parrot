"""How a group of questions repeats inside a form (FEAT-1083).

A Loop is an ``ARRAY`` field whose ``item_template`` is a ``GROUP`` and that carries a ``repeat`` block.
The maximum number of entries is ``FieldConstraints.max_items``, or ``DEFAULT_MAX_ENTRIES`` when it is not set.
"""

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from .types import LocalizedString

DEFAULT_MAX_ENTRIES = 100


class RepeatNotSupportedError(ValueError):
    """A form with a Loop reached a channel that cannot fill it. ``str()`` is safe to show to a person."""


class RepeatConfig(BaseModel):
    """How an ``ARRAY`` of ``GROUP`` repeats.

    Attributes:
        mode: ``"button"`` adds entries by hand; ``"number"`` asks for as many as an INTEGER question says.
        count_field_id: The authored reference to that question. It goes stale on rename by design.
        count_field_uid: The resolved reference, authoritative once set (same pair as ``FieldCondition``).
        entry_label: Name of one entry, e.g. "Sale". Falls back to the template's label.
    """

    model_config = ConfigDict(extra="forbid")

    mode: Literal["button", "number"] = "button"
    count_field_id: str | None = None
    count_field_uid: uuid.UUID | None = None
    entry_label: LocalizedString | None = None

    @model_validator(mode="after")
    def _validate_mode(self) -> "RepeatConfig":
        """Require a driving question in ``number`` mode and refuse one in ``button`` mode."""
        has_reference = bool(self.count_field_id) or self.count_field_uid is not None
        if self.mode == "number" and not has_reference:
            raise ValueError("repeat mode='number' requires count_field_id or count_field_uid")
        if self.mode == "button" and has_reference:
            raise ValueError("repeat mode='button' does not use a count field")
        return self
