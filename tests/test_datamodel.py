"""The data model as Python: a file rendered from a model loads back to that model."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from entitydb.datamodel import DataModelError, diff_models, load_model, load_model_source, render_model


def attribute(slug: str, title: str, kind: str, **given: Any) -> dict[str, Any]:
    """An attribute as a store returns it: every key, the rest at its default."""
    return {
        "slug": slug,
        "title": title,
        "type": kind,
        "required": False,
        "options": None,
        "currency": None,
        "colours": None,
        "via": None,
        "expression": None,
        "result": None,
        "fallback": None,
        "targets": None,
        "relation": None,
        "directed": False,
        "ends": None,
        "description": None,
        "locked": False,
        "inherit": False,
        **given,
    }


def record_type(name: str, singular: str, plural: str, attributes: list[dict], **given: Any) -> dict[str, Any]:
    return {
        "name": name,
        "singular": singular,
        "plural": plural,
        "description": None,
        "icon": None,
        "kind": "custom",
        "template": None,
        "template_version": None,
        "active": True,
        "attributes": attributes,
        "stats": [],
        **given,
    }


def model() -> list[dict[str, Any]]:
    """A made-up workspace that uses every kind of attribute, link and total."""
    return [
        record_type(
            "sites",
            "Site",
            "Sites",
            [
                attribute("latitude", "Latitude", "number", required=True, locked=True),
                attribute(
                    "assets",
                    "Assets",
                    "objects",
                    targets=["wind-turbines", "wind-farms"],
                    relation="part",
                    locked=True,
                    description="The assets on this site. Parts: one site each, deleted with it, however long.",
                ),
            ],
            kind="standard",
            template="sites",
            template_version=3,
            icon="lucide:map-pin",
            description="A geographic location grouping one or more assets, written long enough to wrap the decorator.",
            stats=[{"name": "total_capacity_kw", "sum": "assets.capacity_kw"}],
        ),
        record_type(
            "wind-farms",
            "Wind farm",
            "Wind farms",
            [
                attribute("capacity_mw", "Capacity (MW)", "number"),
                attribute("location", "Location", "geometry"),
                attribute("commissioned", "Commissioned", "date"),
                attribute("last-seen", "Last seen", "timestamp"),
                attribute("class", "Class", "select", options=["onshore", "offshore"], required=True),
                attribute("curtailed", "Curtailed", "boolean", inherit=True),
                attribute("turbines", "Turbines", "objects", targets=["wind-turbines"], relation="part"),
                attribute("operator", "Operator", "object", targets=["companies"], relation="reference"),
                attribute("neighbours", "Neighbours", "objects", targets=None, relation="reference"),
                attribute("substation", "Substation", "object", targets=["sites"], relation="part", required=True),
            ],
            icon="🌬️",
        ),
        record_type(
            "wind-turbines",
            "Wind turbine",
            "Wind turbines",
            [attribute("capacity_kw", "Capacity (kW)", "number", required=True)],
            active=False,
        ),
        record_type(
            "lines",
            "Line",
            "Lines",
            [
                attribute(
                    "ends",
                    "Ends",
                    "between",
                    required=True,
                    directed=True,
                    ends=[{"title": "From", "targets": ["sites"]}, {"title": "To", "targets": ["wind-farms"]}],
                ),
                attribute("length_km", "Length (km)", "number"),
            ],
        ),
        record_type(
            "pairings",
            "Pairing",
            "Pairings",
            [attribute("pair", "Pair", "between", required=True, targets=["wind-turbines"])],
        ),
        record_type("PV systems", "PV system", "PV systems", []),
    ]


def test_a_rendered_model_loads_back_to_the_same_model(tmp_path: Path) -> None:
    path = tmp_path / "datamodel.py"
    path.write_text(render_model(model(), workspace="Test"), encoding="utf-8")

    assert load_model(path) == model()
    assert diff_models(load_model(path), model()) == []


def test_rendering_is_deterministic_and_stable_over_a_round_trip(tmp_path: Path) -> None:
    text = render_model(model())
    path = tmp_path / "datamodel.py"
    path.write_text(text, encoding="utf-8")

    assert render_model(model()) == text
    assert render_model(load_model(path)) == text


def test_the_file_reads_as_plain_dataclasses() -> None:
    text = render_model(model())

    assert "class WindFarm:" in text
    assert "class PVSystem:" in text  # an acronym keeps its capitals
    assert '    capacity_mw: float | None = field("Capacity (MW)")' in text
    assert '    turbines: list[WindTurbine] = parts("Turbines")' in text
    assert '    operator: Record | None = link("Operator", targets=["companies"])' in text  # a type outside the file
    assert '    neighbours: list[Record] = links("Neighbours")' in text
    assert '    field_class: str = select("Class", ["onshore", "offshore"], slug="class")' in text  # a keyword
    assert '    last_seen: datetime | None = field("Last seen", slug="last-seen")' in text
    assert '    ends: tuple[Site, WindFarm] = between("Ends", directed=True, ends=("From", "To"))' in text
    assert '    total_capacity_kw: float = total("assets.capacity_kw")' in text
    assert "from datetime import date, datetime" in text
    assert all(len(line) <= 120 or '"' in line for line in text.splitlines())


def test_the_classes_are_usable_dataclasses(tmp_path: Path) -> None:
    path = tmp_path / "model_classes.py"
    path.write_text(render_model(model()), encoding="utf-8")
    namespace: dict[str, Any] = {}
    exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), namespace)  # noqa: S102 - our own text

    farm = namespace["WindFarm"](capacity_mw=313.0)

    assert farm.capacity_mw == 313.0
    assert farm.turbines == []


def test_diff_names_what_a_file_would_change() -> None:
    live = model()
    wanted = model()
    farm = wanted[1]
    farm["plural"] = "Farms"
    farm["attributes"][0]["title"] = "Capacity"
    farm["attributes"].append(attribute("hub_height_m", "Hub height (m)", "number"))
    del farm["attributes"][1]
    farm["stats"] = [{"name": "turbines_capacity_kw", "sum": "turbines.capacity_kw"}]
    wanted.append(record_type("units", "Unit", "Units", []))
    del wanted[2]

    assert diff_models(wanted, live) == [
        "~ type wind-farms: plural 'Wind farms' -> 'Farms'",
        "~ wind-farms.capacity_mw: title 'Capacity (MW)' -> 'Capacity'",
        "+ wind-farms.hub_height_m (number, 'Hub height (m)')",
        "- wind-farms.location: no longer a field",
        "+ wind-farms.turbines_capacity_kw = total of turbines.capacity_kw",
        "+ type units (Units) with 0 attributes",
        "- type wind-turbines (Wind turbines): not in the file",
    ]


def test_a_reordered_field_is_a_change() -> None:
    wanted = model()
    wanted[1]["attributes"].reverse()

    assert diff_models(wanted, model()) == ["~ type wind-farms: attributes reordered"]


def test_a_field_without_a_helper_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "datamodel.py"
    path.write_text(
        "from entitydb.datamodel import record_type\n\n"
        '@record_type("units", singular="Unit", plural="Units")\n'
        "class Unit:\n"
        "    duid: str = 'x'\n",
        encoding="utf-8",
    )

    with pytest.raises(DataModelError, match="Unit.duid"):
        load_model(path)


def test_a_link_to_something_that_is_not_a_record_type_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "datamodel.py"
    path.write_text(
        "from entitydb.datamodel import parts, record_type\n\n"
        '@record_type("farms", singular="Farm", plural="Farms")\n'
        "class Farm:\n"
        '    turbines: list[int] = parts("Turbines")\n',
        encoding="utf-8",
    )

    with pytest.raises(DataModelError, match="Farm.turbines"):
        load_model(path)


def test_a_mistake_in_the_file_is_reported_with_its_line(tmp_path: Path) -> None:
    path = tmp_path / "datamodel.py"
    path.write_text(
        "from entitydb.datamodel import record_type\n\n"
        '@record_type("units", singular="Unit", plural="Units")\n'
        "class Unit:\n"
        '    fuel: str = select("Fuel", ["wind"])\n',
        encoding="utf-8",
    )

    with pytest.raises(DataModelError, match=r"datamodel\.py:5: Unit\.fuel: assign field\(\), select\(\)"):
        load_model(path)


def test_a_file_is_read_without_being_run(tmp_path: Path) -> None:
    marker = tmp_path / "ran"
    path = tmp_path / "datamodel.py"
    path.write_text(
        "from pathlib import Path\n"
        "from entitydb.datamodel import field, record_type\n\n"
        f"Path({str(marker)!r}).write_text('x')\n\n"
        '@record_type("units", singular="Unit", plural="Units")\n'
        "class Unit:\n"
        '    duid: str = field("Unit code")\n',
        encoding="utf-8",
    )

    assert [t["name"] for t in load_model(path)] == ["units"]
    assert not marker.exists()


def test_a_computed_value_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "datamodel.py"
    path.write_text(
        "from entitydb.datamodel import field, record_type\n\n"
        'TITLE = "Unit code"\n\n'
        '@record_type("units", singular="Unit", plural="Units")\n'
        "class Unit:\n"
        "    duid: str = field(TITLE)\n",
        encoding="utf-8",
    )

    with pytest.raises(DataModelError, match=r"datamodel\.py:7: Unit\.duid must be written out as a plain value"):
        load_model(path)


# ---- What a number says about itself, and the kinds an annotation cannot say ---------------------------------------


def measured_model() -> list[dict[str, Any]]:
    return [
        record_type(
            "wind-turbines",
            "Wind turbine",
            "Wind turbines",
            [
                attribute(
                    "capacity_kw", "Capacity (kW)", "number", required=True, unit="kW", quantity="power_capacity"
                ),
                attribute("hub_height_m", "Hub height (m)", "number", unit="m"),
                attribute("latitude", "Latitude", "number", role="latitude"),
                attribute("longitude", "Longitude", "number", role="longitude"),
                attribute("state", "State", "status", options=["planned", "running"], colours={"running": "green"}),
                attribute("tags", "Tags", "multiselect", options=["a", "b"]),
                attribute("price", "Price", "money", currency="EUR"),
                attribute("owner", "Owner", "user", fallback="state"),
                attribute("label", "Label", "formula", expression="concat(state, owner)", result="text"),
                attribute("score", "Score", "formula", expression="capacity_kw * 2", result="number"),
                attribute("kind", "Kind", "select", options=["on", "off"], colours={"on": "blue"}),
            ],
        ),
        record_type(
            "sites",
            "Site",
            "Sites",
            [
                attribute("turbines", "Turbines", "relationship", targets=["wind-turbines"], via="site"),
            ],
        ),
    ]


def test_units_roles_and_named_kinds_survive_the_round_trip() -> None:
    code = render_model(measured_model())
    assert 'capacity_kw: float = field("Capacity (kW)", unit="kW", quantity="power_capacity")' in code
    assert 'latitude: float | None = field("Latitude", role="latitude")' in code
    assert 'price: Money | None = field("Price", type="money", currency="EUR")' in code
    assert 'score: float | None = field("Score", type="formula", expression="capacity_kw * 2", result="number")' in code
    assert "from entitydb.datamodel import Money, Record, field, record_type, select" in code
    assert load_model_source(code) == measured_model()
    assert render_model(load_model_source(code)) == code


def test_a_number_without_a_unit_carries_no_unit_key() -> None:
    plain = [record_type("things", "Thing", "Things", [attribute("n", "N", "number")])]
    (thing,) = load_model_source(render_model(plain))
    assert "unit" not in thing["attributes"][0] and "role" not in thing["attributes"][0]


def test_a_unit_on_something_that_is_not_a_number_is_refused() -> None:
    source = (
        "from entitydb.datamodel import field, record_type\n"
        '@record_type("things", singular="Thing", plural="Things")\n'
        "class Thing:\n"
        '    name_: str | None = field("Name", unit="kW")\n'
    )
    with pytest.raises(DataModelError, match="unit, quantity and role are a number's"):
        load_model_source(source)


def test_a_declared_unit_shows_in_the_diff() -> None:
    live = [record_type("things", "Thing", "Things", [attribute("n", "N", "number")])]
    wanted = [record_type("things", "Thing", "Things", [attribute("n", "N", "number", unit="MW", quantity="power")])]
    assert diff_models(wanted, live) == ["~ things.n: unit None -> 'MW'", "~ things.n: quantity None -> 'power'"]


def test_a_file_written_for_the_toolkit_still_reads() -> None:
    old = render_model(measured_model()).replace("from entitydb.datamodel import", "from rebase.datamodel import")
    assert load_model_source(old) == measured_model()
