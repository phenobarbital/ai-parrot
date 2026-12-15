"""Reverse Transfer (``stock.return.picking``) helpers for ``create_return_draft`` (FEAT-936 v0.6).

Private module: no tools, no exports. Verified call path in spec §8 Q2 and §6 "RPC shape constraints".
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from parrot.interfaces.odoointerface import OdooError

from .models.fieldservice_inputs import ReturnLine

Execute = Callable[..., Awaitable[Any]]

_WIZARD = "stock.return.picking"
_HEADER_FIELDS = ("location_id", "original_location_id", "parent_location_id", "company_id")
_TOLERANCE = 1e-9

#: onchange spec for the wizard header and its product_return_moves sub-fields; module-private.
_RETURN_ONCHANGE_SPEC: dict[str, str] = {
    "picking_id": "1",
    "location_id": "",
    "original_location_id": "",
    "parent_location_id": "",
    "company_id": "",
    "product_return_moves": "",
    "product_return_moves.product_id": "",
    "product_return_moves.quantity": "",
    "product_return_moves.move_id": "",
    "product_return_moves.uom_id": "",
    "product_return_moves.to_refund": "",
}


def _context(picking_id: int) -> dict[str, Any]:
    """Context that makes the wizard act on *picking_id* (Odoo's ``active_*`` convention)."""
    return {"active_model": "stock.picking", "active_id": picking_id, "active_ids": [picking_id]}


def _rel_id(value: Any) -> Any:
    """``[id, name]`` → ``id``; ``False`` → ``None``; anything else unchanged."""
    if isinstance(value, (list, tuple)):
        return value[0] if value else None
    return None if value is False else value


async def open_return_wizard(execute: Execute, picking_id: int) -> dict[str, Any]:
    """Run ``stock.return.picking.onchange`` for ``picking_id`` with named arguments (§6 RPC shape) and the
    active_model/active_id/active_ids context.

    Returns ``{"header": {...}, "lines": [...]}`` with relational values normalized to ids. A plain ``create``
    with only the context yields an empty wizard in the verified deployment; never rely on it.
    """
    result = await execute(
        _WIZARD,
        "onchange",
        [[]],
        {
            "values": {"picking_id": picking_id},
            "field_name": "picking_id",
            "field_onchange": _RETURN_ONCHANGE_SPEC,
            "context": _context(picking_id),
        },
    )
    value = (result or {}).get("value") or {}
    header = {key: _rel_id(value[key]) for key in _HEADER_FIELDS if value.get(key)}
    lines: list[dict[str, Any]] = []
    for command in value.get("product_return_moves") or []:
        if not (isinstance(command, (list, tuple)) and len(command) == 3 and command[0] == 0):
            continue
        vals = command[2] if isinstance(command[2], dict) else {}
        product_id = _rel_id(vals.get("product_id"))
        move_id = _rel_id(vals.get("move_id"))
        if product_id is None or move_id is None:
            continue
        lines.append(
            {
                "product_id": product_id,
                "move_id": move_id,
                "uom_id": _rel_id(vals.get("uom_id")),
                "quantity": float(vals.get("quantity") or 0.0),
                "to_refund": bool(vals.get("to_refund")),
            }
        )
    return {"header": header, "lines": lines}


_ANNOTATIONS = frozenset({"has_tracking", "move_uom_id"})  # read by the planner, never sent to Odoo


def plan_return_lines(
    wizard_lines: list[dict[str, Any]],
    requested: list[ReturnLine],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Map each requested product to exactly one wizard line; set its quantity, zero every other line.

    Returns the adjusted lines and warning codes (``product_not_delivered``, ``ambiguous_product``,
    ``exceeds_returnable``, ``tracked_product_unsupported``, ``unit_unverified``, ``uom_mismatch``, each suffixed ``:<product_id>``);
    any warning means the caller writes nothing. ``uom_mismatch``: in Odoo 16 the wizard line is in the product's
    base unit while the delivery move may be in another one (e.g. boxes), so the caller's quantity — read in the
    move's unit — would be compared and written in a different unit; refused rather than converted.
    """
    by_product: dict[int, list[dict[str, Any]]] = {}
    for line in wizard_lines:
        by_product.setdefault(int(line["product_id"]), []).append(line)
    wanted: dict[int, float] = {}
    warnings: list[str] = []
    for item in requested:
        candidates = by_product.get(item.product_id, [])
        if not candidates:
            warnings.append(f"product_not_delivered:{item.product_id}")
        elif len(candidates) > 1:
            warnings.append(f"ambiguous_product:{item.product_id}")
        elif candidates[0].get("has_tracking", "none") != "none":
            warnings.append(f"tracked_product_unsupported:{item.product_id}")
        elif candidates[0].get("move_uom_id") is None:
            warnings.append(f"unit_unverified:{item.product_id}")  # the move's unit could not be read
        elif candidates[0]["move_uom_id"] != candidates[0].get("uom_id"):
            warnings.append(f"uom_mismatch:{item.product_id}")
        elif item.quantity > float(candidates[0]["quantity"]) + _TOLERANCE:
            warnings.append(f"exceeds_returnable:{item.product_id}")
        else:
            wanted[int(candidates[0]["move_id"])] = item.quantity
    adjusted = [
        {key: val for key, val in line.items() if key not in _ANNOTATIONS}
        | {"quantity": wanted.get(int(line["move_id"]), 0.0)}
        for line in wizard_lines
    ]
    return adjusted, warnings


async def create_return(
    execute: Execute,
    picking_id: int,
    header: dict[str, Any],
    lines: list[dict[str, Any]],
) -> int:
    """Create the wizard with ``header`` + ``lines``, call ``create_returns``, return the action's ``res_id``.

    Raises ``OdooError`` when the response is not a ``stock.picking`` action with an integer ``res_id``.
    """
    context = _context(picking_id)
    values = {"picking_id": picking_id, **header, "product_return_moves": [[0, 0, line] for line in lines]}
    created = await execute(_WIZARD, "create", [values], {"context": context})
    wizard_id = created[0] if isinstance(created, list) else created
    action = await execute(_WIZARD, "create_returns", [[wizard_id]], {"context": context})
    if isinstance(action, dict) and action.get("res_model") == "stock.picking":
        res_id = action.get("res_id")
        if isinstance(res_id, int) and not isinstance(res_id, bool):
            return res_id
    raise OdooError("create_returns did not return a stock.picking action")
