"""Units for entitydb: a thin wrapper around pint.

One place decides what a unit string means, whether two units measure the same
kind of thing, and how a number in one becomes a number in another. Time series
use it (a series has a canonical unit, and a write or read in another unit is
rescaled). So can anything else that holds a number with a unit: a record's own
values, a total over many records. Nothing here knows a domain: litres convert
as kilowatts do.

Moved from timedb so that timedb can drop the pint dependency.
"""

from __future__ import annotations

from collections.abc import Iterable
from functools import lru_cache

import pint
import polars as pl

from entitydb.errors import EntityDBError, ValidationError


class IncompatibleUnitError(EntityDBError, ValueError):
    """Raised when units cannot be converted to each other."""


@lru_cache(maxsize=256)
def compute_unit_factor(from_unit: str, to_unit: str) -> float | None:
    """Return the pint conversion factor from *from_unit* to *to_unit*.

    Returns ``None`` when no multiplication is needed (same unit, or a
    dimensionless input, where the caller decides what dimensionless means).
    Raises :class:`IncompatibleUnitError` when not dimensionally compatible.
    """
    if from_unit == to_unit or from_unit == "dimensionless":
        return None
    ureg = pint.application_registry.get()
    try:
        return float(ureg.Quantity(1, from_unit).to(to_unit).magnitude)
    except pint.DimensionalityError as exc:
        raise IncompatibleUnitError(
            f"Cannot convert {from_unit!r} to {to_unit!r}: units are not dimensionally compatible."
        ) from exc


def apply_unit_factor(df: pl.DataFrame, from_unit: str, to_unit: str) -> pl.DataFrame:
    """Scale ``value`` column from *from_unit* to *to_unit* if they differ."""
    factor = compute_unit_factor(from_unit, to_unit)
    if factor is None:
        return df
    return df.with_columns(pl.col("value") * factor)


class UnknownUnitError(ValidationError):
    """A unit string pint cannot read (``"kw"`` for ``"kW"``, ``"EUR"``)."""


def _registry() -> pint.UnitRegistry:
    return pint.application_registry.get()


@lru_cache(maxsize=1024)
def _unit(unit: str) -> pint.Unit:
    if not isinstance(unit, str) or not unit.strip():
        raise UnknownUnitError("a unit is a non-empty string, such as 'kW' or 'm**3'")
    try:
        return _registry().Unit(unit)
    except (pint.UndefinedUnitError, pint.errors.DefinitionSyntaxError, AssertionError, TypeError, ValueError) as exc:
        raise UnknownUnitError(
            f"{unit!r} is not a unit pint knows. Units are case-sensitive ('kW', not 'kw'); "
            "compound units are written with * / and ** ('m/s', 'm**3')."
        ) from exc


def validate_unit(unit: str) -> str:
    """``unit`` itself, if it is a unit; :class:`UnknownUnitError` otherwise."""
    _unit(unit)
    return unit


def unit_symbol(unit: str) -> str:
    """How a unit is written for a reader: ``"m**3"`` is ``"m³"``, ``"degC"`` is ``"°C"``."""
    return f"{_unit(unit):~P}"


def compatible(a: str, b: str) -> bool:
    """Whether a number in ``a`` can be expressed in ``b`` (kW and MW; not kW and kWh).

    The same dimensions are not the same meaning: a watt and a volt-ampere
    convert, and so do a turbine's power and a charger's. What two numbers
    *are* is for whoever declared them to say."""
    return bool(_unit(a).is_compatible_with(_unit(b)))


def convert(value: float, from_unit: str, to_unit: str) -> float:
    """``value`` in ``from_unit``, expressed in ``to_unit``.

    Raises :class:`IncompatibleUnitError` when the two measure different things."""
    if from_unit == to_unit:
        return float(value)
    try:
        return float(_registry().Quantity(value, _unit(from_unit)).to(_unit(to_unit)).magnitude)
    except pint.DimensionalityError as exc:
        raise IncompatibleUnitError(
            f"Cannot convert {from_unit!r} to {to_unit!r}: units are not dimensionally compatible."
        ) from exc


def compact(value: float, unit: str) -> tuple[float, str]:
    """``value`` in the prefix of ``unit`` a reader would choose: 1,286,832 kW is
    (1.286832, "GW"), 500 kW stays (500.0, "kW"). The unit comes back as its symbol.

    A unit without a prefix ladder (a percentage, a temperature) is returned as it is."""
    quantity = _registry().Quantity(value, _unit(unit))
    try:
        shorter = quantity.to_compact()
    except (pint.errors.PintError, ValueError, TypeError, ZeroDivisionError):
        shorter = quantity
    return float(shorter.magnitude), f"{shorter.units:~P}"


def total(amounts: Iterable[tuple[float, str]], *, unit: str | None = None) -> tuple[float, str] | None:
    """The sum of numbers given each in its own unit, as ``(value, unit)``.

    Expressed in ``unit``, or in the first amount's unit when none is asked
    for. ``None`` for no amounts and no unit: there is nothing to say a sum of
    nothing is in. Raises :class:`IncompatibleUnitError` when two amounts
    measure different things."""
    summed = 0.0
    into = unit
    for value, in_unit in amounts:
        if into is None:
            into = in_unit
        summed += convert(value, in_unit, into)
    return None if into is None else (summed, into)
