"""Units: what a unit string means, what converts into what, and sums across units."""

from __future__ import annotations

import entitydb
import pytest
from entitydb import units


def test_a_unit_pint_knows_is_valid_and_one_it_does_not_is_refused():
    for unit in ("kW", "MWh", "m", "m**3", "degC", "percent", "m/s", "MVA"):
        assert units.validate_unit(unit) == unit
    for unit in ("kw", "EUR", "not a unit", "", "   "):
        with pytest.raises(entitydb.UnknownUnitError):
            units.validate_unit(unit)


def test_an_unknown_unit_is_an_entitydb_validation_error():
    with pytest.raises(entitydb.ValidationError, match="case-sensitive"):
        units.validate_unit("kw")
    assert issubclass(entitydb.UnknownUnitError, ValueError)


def test_units_of_one_kind_are_compatible_and_others_are_not():
    assert units.compatible("kW", "MW")
    assert units.compatible("l", "m**3")
    assert not units.compatible("kW", "kWh")
    assert not units.compatible("m", "kW")


def test_a_number_converts_between_compatible_units():
    assert units.convert(3600, "kW", "MW") == pytest.approx(3.6)
    assert units.convert(1, "m**3", "l") == pytest.approx(1000)
    assert units.convert(5, "kW", "kW") == 5.0
    with pytest.raises(entitydb.IncompatibleUnitError):
        units.convert(1, "kW", "kWh")


def test_compact_picks_the_prefix_a_reader_would():
    assert units.compact(1_286_832, "kW") == (pytest.approx(1.286832), "GW")
    assert units.compact(500, "kW") == (500.0, "kW")
    assert units.compact(1500, "m") == (pytest.approx(1.5), "km")
    assert units.compact(2.5e9, "kWh") == (pytest.approx(2.5), "TWh")
    assert units.compact(0, "kW") == (0.0, "kW")


def test_a_unit_is_written_as_its_symbol():
    assert units.unit_symbol("m**3") == "m³"
    assert units.unit_symbol("degC") == "°C"
    assert units.unit_symbol("kW") == "kW"


def test_a_total_adds_amounts_given_in_different_units():
    assert units.total([(3600, "kW"), (4.2, "MW")]) == (pytest.approx(7800), "kW")
    assert units.total([(3600, "kW"), (4.2, "MW")], unit="MW") == (pytest.approx(7.8), "MW")
    # Nothing to add, and a unit to say it in: zero of that.
    assert units.total([], unit="MW") == (0.0, "MW")
    assert units.total([]) is None


def test_a_total_of_things_that_do_not_add_is_refused():
    with pytest.raises(entitydb.IncompatibleUnitError):
        units.total([(1, "kW"), (1, "kWh")])


def test_the_series_conversion_factor_is_unchanged():
    assert units.compute_unit_factor("MW", "kW") == pytest.approx(1000)
    assert units.compute_unit_factor("kW", "kW") is None
    assert units.compute_unit_factor("dimensionless", "kW") is None
