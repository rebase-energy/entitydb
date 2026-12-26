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
    assert "    turbines: list[WindTurbine] = parts()" in text  # a title that is the name is not written
    assert '    operator: Record | None = link(targets=["companies"])' in text  # a type outside the file
    assert "    neighbours: list[Record] = links()" in text
    assert '    field_class: str = select("Class", ["onshore", "offshore"], slug="class")' in text  # a keyword
    assert '    last_seen: datetime | None = field(slug="last-seen")' in text
    assert '    ends: tuple[Site, WindFarm] = between(directed=True, ends=("From", "To"))' in text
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
    assert 'latitude: float | None = field(role="latitude")' in code
    assert 'price: Money | None = field(type="money", currency="EUR")' in code
    assert 'score: float | None = field(type="formula", expression="capacity_kw * 2", result="number")' in code
    assert 'kind: str | None = select(["on", "off"], colours={"on": "blue"})' in code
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


# ---- Names that follow from the Python names, and what else a class may hold ---------------------------------------

HEAD = "from entitydb.datamodel import TimeSeries, field, parts, record_type, select, timeseries, total\n\n\n"


def test_a_type_and_its_fields_are_named_once() -> None:
    source = HEAD + (
        "@record_type\n"
        "class WindTurbine:\n"
        '    hub_height: float | None = field(unit="m")\n'
        '    state: str | None = select(["planned", "running"])\n'
        "\n\n"
        '@record_type(icon="🌬️")\n'
        "class PVSystem:\n"
        "    turbines: list[WindTurbine] = parts()\n"
    )
    turbine, pv = load_model_source(source)
    assert (turbine["name"], turbine["singular"], turbine["plural"]) == (
        "wind-turbines",
        "Wind turbine",
        "Wind turbines",
    )
    assert (pv["name"], pv["singular"], pv["plural"], pv["icon"]) == ("pv-systems", "PV system", "PV systems", "🌬️")
    assert [(a["slug"], a["title"]) for a in turbine["attributes"]] == [
        ("hub_height", "Hub height"),
        ("state", "State"),
    ]
    assert pv["attributes"][0]["targets"] == ["wind-turbines"]
    # And written back the same way: nothing that follows from a name is spelled out.
    code = render_model([turbine, pv])
    assert "@record_type\nclass WindTurbine:" in code
    assert '@record_type(icon="🌬️")\nclass PVSystem:' in code
    assert load_model_source(code) == [turbine, pv]


def test_a_name_that_differs_is_written_out() -> None:
    kept = [record_type("farms", "Wind farm", "Wind parks", [attribute("mw", "Capacity (MW)", "number")])]
    code = render_model(kept)
    assert '@record_type("farms", plural="Wind parks")\nclass WindFarm:' in code
    assert 'mw: float | None = field("Capacity (MW)")' in code
    assert load_model_source(code) == kept


def test_every_record_has_an_id_and_a_name(tmp_path: Path) -> None:
    source = HEAD + "@record_type\nclass Mast:\n    height: float | None = field()\n"
    namespace: dict[str, Any] = {}
    exec(compile(source, "model.py", "exec"), namespace)  # noqa: S102 - our own text
    mast = namespace["Mast"](name="M1", height=80.0)
    assert (mast.id, mast.name, mast.height) == (None, "M1", 80.0)
    # A field cannot take either name; one that a store calls so is given another.
    clash = HEAD + "@record_type\nclass Mast:\n    name: str | None = field()\n"
    with pytest.raises(DataModelError, match="every record has an id and a name already"):
        load_model_source(clash)
    stored = [record_type("masts", "Mast", "Masts", [attribute("name", "Label", "text")])]
    code = render_model(stored)
    assert 'field_name: str | None = field("Label", slug="name")' in code
    assert load_model_source(code) == stored


def test_a_class_may_have_methods_and_they_are_not_the_model() -> None:
    source = HEAD + (
        "@record_type\n"
        "class Mast:\n"
        "    height: float | None = field()\n"
        "\n"
        "    def doubled(self) -> float:\n"
        "        return (self.height or 0) * 2\n"
        "\n"
        "    @property\n"
        "    def tall(self) -> bool:\n"
        "        return (self.height or 0) > 50\n"
    )
    (mast,) = load_model_source(source)
    assert [a["slug"] for a in mast["attributes"]] == ["height"]
    namespace: dict[str, Any] = {}
    exec(compile(source, "model.py", "exec"), namespace)  # noqa: S102 - our own text
    assert namespace["Mast"](height=60.0).doubled() == 120.0 and namespace["Mast"](height=60.0).tall
    stray = HEAD + "@record_type\nclass Mast:\n    LIMIT = 3\n"
    with pytest.raises(DataModelError, match="holds fields"):
        load_model_source(stray)


def test_a_type_says_the_time_series_its_records_are_expected_to_have() -> None:
    source = HEAD + (
        "@record_type\n"
        "class WindFarm:\n"
        '    capacity: float | None = field(unit="MW")\n'
        '    power: TimeSeries = timeseries(unit="MW")\n'
        '    wind: TimeSeries = timeseries("Wind speed", unit="m/s", description="At hub height")\n'
    )
    (farm,) = load_model_source(source)
    assert farm["series"] == [
        {"name": "power", "title": "Power", "unit": "MW", "description": None},
        {"name": "wind", "title": "Wind speed", "unit": "m/s", "description": "At hub height"},
    ]
    code = render_model([farm])
    assert '    power: TimeSeries = timeseries(unit="MW")' in code
    assert load_model_source(code) == [farm]
    # A type that expects none says nothing, so a store that keeps none has the model it had.
    assert "series" not in load_model_source(HEAD + "@record_type\nclass Mast:\n    pass\n")[0]
    without = [{k: v for k, v in farm.items() if k != "series"}]
    assert diff_models([farm], without) == [
        "+ wind-farms.power: time series in MW",
        "+ wind-farms.wind: time series in m/s",
    ]
    assert diff_models(without, [farm]) == [
        "- wind-farms.power: time series no longer expected",
        "- wind-farms.wind: time series no longer expected",
    ]


def test_the_time_series_class_is_timedatamodels_own() -> None:
    import timedatamodel
    from entitydb import datamodel

    assert datamodel.TimeSeries is timedatamodel.TimeSeries


def catalogue(module: str, name: str) -> dict[str, Any] | None:
    """Standard types as a catalogue would hand them out."""
    if (module, name) != ("energydatamodel", "WindTurbine"):
        return None
    return record_type(
        "wind-turbines",
        "Wind turbine",
        "Wind turbines",
        [attribute("capacity", "Capacity", "number", unit="MW"), attribute("hub_height", "Hub height", "number")],
        icon="lucide:wind",
    )


EXTENDS = (
    "import energydatamodel as edm\n"
    "from entitydb.datamodel import field, record_type\n\n"
    'STANDARD = {"energydatamodel": "0.13"}\n\n\n'
    "@record_type\n"
    "class Turbine(edm.WindTurbine):\n"
    "    owner_code: str | None = field()\n"
)


def test_a_type_extends_a_standard_one_and_adds_to_it() -> None:
    (turbine,) = load_model_source(EXTENDS, standard=catalogue)
    # It is the standard type under the standard's own names, with one field more.
    assert (turbine["name"], turbine["singular"], turbine["icon"]) == ("wind-turbines", "Wind turbine", "lucide:wind")
    assert [a["slug"] for a in turbine["attributes"]] == ["capacity", "hub_height", "owner_code"]
    named = EXTENDS.replace("import energydatamodel as edm", "from energydatamodel import WindTurbine as Std")
    assert load_model_source(named.replace("(edm.WindTurbine)", "(Std)"), standard=catalogue) == [turbine]


def test_an_extension_cannot_change_what_the_standard_type_has() -> None:
    changed = EXTENDS + '    capacity: float | None = field(unit="kW")\n'
    with pytest.raises(DataModelError, match="an extension adds fields, it does not change the standard ones"):
        load_model_source(changed, standard=catalogue)


def test_a_base_that_is_not_a_standard_type_is_refused() -> None:
    with pytest.raises(DataModelError, match="is not a standard type known here"):
        load_model_source(EXTENDS)  # no catalogue to look it up in
    unknown = EXTENDS.replace("edm.WindTurbine", "edm.Reactor")
    with pytest.raises(DataModelError, match=r"edm.Reactor \(energydatamodel.Reactor\) is not a standard type"):
        load_model_source(unknown, standard=catalogue)
    local = EXTENDS.replace("(edm.WindTurbine)", "(Base)")
    with pytest.raises(DataModelError, match="is not a type this file imports"):
        load_model_source(local, standard=catalogue)


def test_a_file_that_extends_a_standard_type_names_the_version_it_was_written_against() -> None:
    here = {"energydatamodel": "0.13.4"}
    assert datamodel_file(EXTENDS, versions=here).pins == {"energydatamodel": "0.13"}
    unpinned = EXTENDS.replace('STANDARD = {"energydatamodel": "0.13"}\n', "")
    with pytest.raises(DataModelError, match='STANDARD = {"energydatamodel": "0.13"}'):
        load_model_source(unpinned, standard=catalogue, versions=here)
    # A later release is not taken by itself: the file says when it moves to it.
    later = {"energydatamodel": "0.14.0"}
    with pytest.raises(DataModelError, match="written against energydatamodel 0.13 and 0.14.0 is the one here"):
        load_model_source(EXTENDS, standard=catalogue, versions=later)
    moved = EXTENDS.replace('"0.13"', '"0.14"')
    assert load_model_source(moved, standard=catalogue, versions=later)[0]["name"] == "wind-turbines"
    # A file that extends nothing needs no pin.
    assert datamodel_file(HEAD + "@record_type\nclass Mast:\n    pass\n").pins == {}


def datamodel_file(source: str, **given: Any) -> Any:
    from entitydb.datamodel import read_model_file

    return read_model_file(source, standard=catalogue, **given)


RENAMED = HEAD + (
    "@record_type\n"
    "class WindTurbine:\n"
    '    capacity: float | None = field(unit="MW", was="capacity_kw")\n'
    "    hub_height: float | None = field()\n"
)


def test_a_field_says_what_it_was_called_and_is_not_dropped_and_added() -> None:
    read = datamodel_file(RENAMED)
    assert read.renames == {"wind-turbines": {"capacity": "capacity_kw"}}
    # The model is the end state alone: what a field was called is beside it.
    assert "was" not in read.model[0]["attributes"][0]
    live = [
        record_type(
            "wind-turbines",
            "Wind turbine",
            "Wind turbines",
            [
                attribute("capacity_kw", "Capacity kw", "number", unit="kW"),
                attribute("hub_height", "Hub height", "number"),
            ],
        )
    ]
    assert diff_models(read.model, live) == [
        "+ wind-turbines.capacity (number, 'Capacity')",
        "- wind-turbines.capacity_kw: no longer a field",
    ]
    assert diff_models(read.model, live, read.renames) == [
        "~ wind-turbines.capacity_kw -> wind-turbines.capacity: renamed, its values kept",
        "~ wind-turbines.capacity: title 'Capacity kw' -> 'Capacity'",
        "~ wind-turbines.capacity: unit 'kW' -> 'MW'",
    ]
    # Once the workspace has the new slug, the note in the file says nothing more.
    assert diff_models(read.model, read.model, read.renames) == []


def test_the_helpers_may_be_imported_from_rebase() -> None:
    source = (
        "from rebase import field, record_type\n\n\n@record_type\nclass Mast:\n    height: float | None = field()\n"
    )
    assert load_model_source(source)[0]["name"] == "masts"
