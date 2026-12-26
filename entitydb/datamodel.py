"""A data model as Python: one dataclass per record type.

A data model is a set of record types: each with its fields, the links it holds to
other types and the totals it computes. A store holds it as JSON. This module is the
same model written as code, so it can live in a Git repository and be registered
from there, and the directions between the two:

- ``render_model`` writes the Python file for a model held as JSON;
- ``load_model`` reads a Python file back into that JSON, by parsing it: a model
  file is never run, so one that came from a repository is safe to read;
- ``diff_models`` says what registering a file would change.

The two are exact inverses: a file rendered from a model loads back to the model it
was rendered from. That round trip is what lets Git be the source of truth.

A model file looks like this::

    from __future__ import annotations

    from entitydb.datamodel import Geometry, TimeSeries, field, parts, record_type, timeseries, total


    @record_type(icon="🌬️")
    class WindFarm:
        capacity: float | None = field(unit="MW", quantity="power_capacity")
        location: Geometry | None = field()
        turbines: list[WindTurbine] = parts()
        turbines_capacity: float = total("turbines.capacity")
        power: TimeSeries = timeseries(unit="MW")

        def capacity_factor(self, mean_power: float) -> float:
            return mean_power / self.capacity

A class is a record type, and each is an ordinary dataclass a program can import and
use. Its name gives the type's slug, singular and plural (``wind-farms``, "Wind farm",
"Wind farms"), and a field's name its slug and title ("Capacity"); any of them is
written out only where it differs. Every record has an ``id`` and a ``name`` beside
what is declared. An annotation is the field's type (``| None`` unless a value is
required), and the helper it is assigned says what it is: a value (``field``,
``select``), a link (``link``, ``links``: a record that stands on its own; ``part``,
``parts``: one that belongs to this one and is deleted with it), the two ends of a
connecting type (``between``), a computed total (``total``) or a time series every
record is expected to have (``timeseries``).

A number says what it is measured in (``unit``, as pint writes it), which numbers of
other types are the same thing (``quantity``) and whether it is one of the two that
place the record on a map (``role``). A field of a kind its annotation cannot say
(an amount of money, a status, a formula) names it with ``type=``.

A type may extend a standard one, ``class WindTurbine(edm.WindTurbine)``: it has the
standard type's fields and adds its own, and cannot change the ones it was given. A
class may have methods; they are the program's, and no part of the model.

Nothing here knows a domain, and nothing beyond the standard library is imported.
"""

from __future__ import annotations

import ast
import dataclasses
import json
import keyword
import re
import typing
from pathlib import Path
from typing import Any

# The module a model file imports its helpers from, and the name it had while the
# format lived in the Rebase Toolkit: files written then still read.
MODULE = "entitydb.datamodel"
# `rebase` is where a program that uses the Rebase Toolkit finds the same helpers.
_MODULES = (MODULE, "rebase.datamodel", "rebase")
# The name a model file says the versions of its standard types under:
# `STANDARD = {"energydatamodel": "0.13"}`.
PIN = "STANDARD"
_SPEC = "entitydb"
_TYPE = "__entitydb_type__"


class Geometry(dict):
    """A GeoJSON geometry: a point, a line or an area."""


class Record:
    """Any record, of whichever type: what a link holds when it names no type."""


class Money(dict):
    """An amount and the currency it is in."""


class DataModelError(ValueError):
    """A model file that cannot be read as a data model, with what is wrong and where."""


# ---- Names a declaration may leave out -----------------------------------------------------------------------------
#
# A type and a field say their names once, as Python names. What a reader sees (a
# title, a singular and a plural) and the slug follow from those unless said.


def _words(class_name: str) -> list[str]:
    return re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z0-9]+|[A-Z]+", class_name) or [class_name]


def _plural(singular: str) -> str:
    """ "Battery" is "Batteries", "Bus" "Buses"; anything else takes an s. A plural
    this gets wrong is written out, like any name that is not the default."""
    lower = singular.lower()
    if lower.endswith("y") and len(lower) > 1 and lower[-2] not in "aeiou":
        return f"{singular[:-1]}ies"
    if lower.endswith(("s", "x", "z", "ch", "sh")):
        return f"{singular}es"
    return f"{singular}s"


def default_names(class_name: str) -> tuple[str, str, str]:
    """A type's slug, singular and plural from its class name: ``WindTurbine`` is
    ``wind-turbines``, "Wind turbine" and "Wind turbines"; an acronym keeps its capitals
    in what is read, and the slug is the plural in lower case."""
    words = _words(class_name)
    said = [words[0], *(w if len(w) > 1 and w.isupper() else w.lower() for w in words[1:])]
    singular = " ".join(said)
    plural = _plural(singular)
    return plural.lower().replace(" ", "-"), singular, plural


def default_title(name: str) -> str:
    """A field's title from its Python name: ``hub_height`` is "Hub height"."""
    return name.replace("_", " ").strip().capitalize() or name


# Every record has these two beside the fields its type declares.
ENVELOPE = ("id", "name")


# ---- Declaring a model -------------------------------------------------------------------------------------------


def record_type(
    slug: Any = None,
    *,
    singular: str | None = None,
    plural: str | None = None,
    icon: str | None = None,
    description: str | None = None,
    standard: str | None = None,
    template_version: int | None = None,
    active: bool = True,
) -> Any:
    """Declare a class as a record type: ``@record_type`` on its own, or with what differs
    from the defaults. ``slug`` is the type's name in URLs and in the API.

    The slug, singular and plural follow from the class name (``WindTurbine``:
    ``wind-turbines``, "Wind turbine", "Wind turbines"). Every record has an ``id`` and
    a ``name`` beside the fields declared. ``standard`` names the template a type was
    first copied from, where the store keeps such a thing.
    """

    def decorate(cls: type) -> type:
        default_slug, default_singular, default_plural = default_names(cls.__name__)
        setattr(
            cls,
            _TYPE,
            {
                "name": slug if isinstance(slug, str) else default_slug,
                "singular": singular or default_singular,
                "plural": plural or default_plural,
                "description": description,
                "icon": icon,
                "kind": "standard" if standard else "custom",
                "template": standard,
                "template_version": template_version,
                "active": active,
            },
        )
        annotations = dict(cls.__dict__.get("__annotations__", {}))
        for key, annotation in (("name", "str | None"), ("id", "UUID | None")):
            # A class that extends one with an id and a name of its own keeps those.
            given = any(key in getattr(base, "__dataclass_fields__", {}) for base in cls.__mro__[1:])
            if key not in annotations and not given and not hasattr(cls, key):
                annotations = {key: annotation, **annotations}
                setattr(cls, key, None)
        cls.__annotations__ = annotations
        # Keyword-only, so a field with a default may come before one without.
        return dataclasses.dataclass(kw_only=True)(cls)

    if isinstance(slug, type):  # used bare: @record_type
        cls, slug = slug, None
        return decorate(cls)
    return decorate


def _declare(kind: str, title: str | None, *, default: Any = None, factory: Any = None, **spec: Any) -> Any:
    metadata = {_SPEC: {"kind": kind, "title": title, **spec}}
    if factory is not None:
        return dataclasses.field(default_factory=factory, metadata=metadata)
    return dataclasses.field(default=default, metadata=metadata)


def field(
    title: str | None = None,
    *,
    type: str | None = None,  # noqa: A002 - the model's own word for it
    unit: str | None = None,
    quantity: str | None = None,
    role: str | None = None,
    currency: str | None = None,
    options: list[str] | None = None,
    colours: dict[str, str] | None = None,
    targets: list[str] | None = None,
    via: str | None = None,
    expression: str | None = None,
    result: str | None = None,
    fallback: str | None = None,
    description: str | None = None,
    locked: bool = False,
    inherit: bool = False,
    slug: str | None = None,
    was: str | None = None,
) -> Any:
    """A value: text, a number, a yes/no, a date, a time or a geometry, by its annotation.

    ``type`` names a kind the annotation cannot say on its own (``"money"``,
    ``"status"``, ``"formula"``), and the keywords that kind takes follow it.
    ``unit``, ``quantity`` and ``role`` are a number's: what it is measured in, the
    name it shares with the numbers that are the same thing, and ``"latitude"`` or
    ``"longitude"`` when it is one of the two that place the record.
    ``fallback``: the field shown in this one's place where it is empty.
    ``inherit``: a part with no value of its own shows its owner's under the same slug.
    ``slug`` is only needed when the slug is not a Python name.
    ``was`` is the slug the field had before it was renamed: its values are kept
    and move with it, where dropping one field and adding another would lose them.
    """
    del was  # what the field was called is the reader's to act on, not the class's
    return _declare(
        "value",
        title,
        type=type,
        unit=unit,
        quantity=quantity,
        role=role,
        currency=currency,
        options=options,
        colours=colours,
        targets=targets,
        via=via,
        expression=expression,
        result=result,
        fallback=fallback,
        description=description,
        locked=locked,
        inherit=inherit,
        slug=slug,
    )


def select(
    *said: Any,
    title: str | None = None,
    options: list[str] | None = None,
    colours: dict[str, str] | None = None,
    fallback: str | None = None,
    description: str | None = None,
    locked: bool = False,
    inherit: bool = False,
    slug: str | None = None,
    was: str | None = None,
) -> Any:
    """One of a fixed list of options: ``select(["a", "b"])``, or ``select("Title", ["a", "b"])``
    when the title is not the field's name. ``colours`` gives an option the colour it is shown in."""
    del was
    if len(said) == 2:
        title, options = said
    elif len(said) == 1:
        title, options = (said[0], options) if isinstance(said[0], str) else (title, said[0])
    return _declare(
        "select",
        title,
        options=options,
        colours=colours,
        fallback=fallback,
        description=description,
        locked=locked,
        inherit=inherit,
        slug=slug,
    )


def _link(kind: str, relation: str, many: bool) -> typing.Callable[..., Any]:
    def declare(
        title: str | None = None,
        *,
        fallback: str | None = None,
        description: str | None = None,
        locked: bool = False,
        targets: list[str] | None = None,
        slug: str | None = None,
    ) -> Any:
        return _declare(
            kind,
            title,
            factory=list if many else None,
            relation=relation,
            many=many,
            fallback=fallback,
            description=description,
            locked=locked,
            targets=targets,
            slug=slug,
        )

    return declare


link = _link("link", "reference", many=False)
link.__doc__ = "One other record that stands on its own."
links = _link("link", "reference", many=True)
links.__doc__ = "A list of other records that stand on their own."
part = _link("link", "part", many=False)
part.__doc__ = "One record that belongs to this one and is deleted with it."
parts = _link("link", "part", many=True)
parts.__doc__ = "The records that belong to this one and are deleted with it."


def between(
    title: str | None = None,
    *,
    directed: bool = False,
    ends: tuple[str, str] | None = None,
    description: str | None = None,
    locked: bool = False,
    targets: list[str] | None = None,
    slug: str | None = None,
) -> Any:
    """The two records a record of this type sits between: a line between two substations.

    Annotated ``tuple[A, B]``. ``ends`` names the two positions when they play different roles.
    """
    return _declare(
        "between",
        title,
        directed=directed,
        ends=ends,
        description=description,
        locked=locked,
        targets=targets,
        slug=slug,
    )


def total(sum: str) -> Any:  # noqa: A002 - the model's own word for it
    """A number computed over a record's parts: ``"turbines.capacity_kw"``."""
    return dataclasses.field(default=0.0, init=False, metadata={_SPEC: {"kind": "total", "sum": sum}})


def timeseries(
    title: str | None = None,
    *,
    unit: str | None = None,
    description: str | None = None,
    slug: str | None = None,
) -> Any:
    """A time series every record of the type is expected to have: a farm's power.

    Annotated ``TimeSeries``. ``unit`` is what its values are measured in.
    """
    return dataclasses.field(
        default=None,
        metadata={_SPEC: {"kind": "series", "title": title, "unit": unit, "description": description, "slug": slug}},
    )


def __getattr__(name: str) -> Any:
    # The class a model file annotates a time series with is timedatamodel's own,
    # fetched when asked for: reading a model file needs nothing but the standard library.
    if name == "TimeSeries":
        from timedatamodel import TimeSeries

        return TimeSeries
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# ---- Reading a model file ----------------------------------------------------------------------------------------
#
# A model file is read, never run. It is parsed and only what a model is made of is
# accepted: record-type classes whose body is annotated fields assigned one of the
# helpers above, with plain literals as arguments. That keeps a file a description
# rather than a program, and lets a server read a file from a repository without
# executing code it was sent.

_VALUE_TYPES = {
    "str": "text",
    "float": "number",
    "int": "number",
    "bool": "boolean",
    "date": "date",
    "datetime": "timestamp",
    "Geometry": "geometry",
}
# What only a number says about itself.
_NUMBER_KEYWORDS = ("unit", "quantity", "role")
# What a field of a kind named with `type=` may carry, beside what every field may.
_KIND_KEYWORDS = ("currency", "options", "colours", "targets", "via", "expression", "result")
_HELPERS = ("field", "select", "link", "links", "part", "parts", "between", "total", "timeseries")
_HELPER_POSITIONAL = {"select": ("title", "options"), "total": ("sum",)}
_HELPER_KEYWORDS = {
    "field": {
        "type",
        *_NUMBER_KEYWORDS,
        *_KIND_KEYWORDS,
        "fallback",
        "description",
        "locked",
        "inherit",
        "slug",
        "was",
    },
    "select": {"title", "options", "colours", "fallback", "description", "locked", "inherit", "slug", "was"},
    "link": {"fallback", "description", "locked", "targets", "slug"},
    "between": {"directed", "ends", "description", "locked", "targets", "slug"},
    "total": set(),
    "timeseries": {"unit", "description", "slug"},
}
_TYPE_KEYWORDS = {"singular", "plural", "icon", "description", "standard", "template_version", "active"}


def _attribute(**given: Any) -> dict[str, Any]:
    """An attribute as a store returns it: every key present, but a number's unit,
    quantity and role, which are there only when the number says them."""
    out = {
        "slug": given["slug"],
        "title": given["title"],
        "type": given["type"],
        "required": given.get("required", False),
        "options": given.get("options"),
        "currency": given.get("currency"),
        "colours": given.get("colours"),
        "via": given.get("via"),
        "expression": given.get("expression"),
        "result": given.get("result"),
        "fallback": given.get("fallback"),
        "targets": given.get("targets"),
        "relation": given.get("relation"),
        "directed": given.get("directed", False),
        "ends": given.get("ends"),
        "description": given.get("description"),
        "locked": given.get("locked", False),
        "inherit": given.get("inherit", False),
    }
    for key in ("role", "unit", "quantity"):
        if given.get(key) is not None:
            out[key] = given[key]
    return out


class _Reader:
    """One model file being read: its source, and where in it a complaint points."""

    def __init__(
        self,
        source: str,
        filename: str,
        standard: StandardTypes | None = None,
        versions: dict[str, str] | None = None,
    ) -> None:
        self.filename = filename
        self.standard = standard
        self.versions = versions
        # Every other name the file imports, as (module, name): where a base class comes from.
        self.imported: dict[str, tuple[str, str | None]] = {}
        # type slug -> {the field's slug now: the slug it had}, for every field that says `was=`.
        self.renames: dict[str, dict[str, str]] = {}
        # The versions of its standard types the file says it was written against.
        self.pins: dict[str, str] = {}
        self._was: str | None = None
        try:
            self.tree = ast.parse(source, filename=filename)
        except SyntaxError as exc:
            raise DataModelError(f"{filename}:{exc.lineno}: {exc.msg}") from exc
        # What each helper is called here: `from entitydb.datamodel import field as f`.
        self.helpers: dict[str, str] = {}
        self.modules: set[str] = set()
        for node in self.tree.body:
            if isinstance(node, ast.ImportFrom) and node.module in _MODULES:
                for alias in node.names:
                    self.helpers[alias.asname or alias.name] = alias.name
            elif isinstance(node, ast.Assign) and [getattr(t, "id", None) for t in node.targets] == [PIN]:
                pins = self.literal(node.value, PIN)
                if not isinstance(pins, dict) or not all(
                    isinstance(k, str) and isinstance(v, str) for k, v in pins.items()
                ):
                    self.fail(node, f'{PIN} names a version for each package: {PIN} = {{"energydatamodel": "0.13"}}')
                self.pins = pins
            elif isinstance(node, ast.ImportFrom) and node.module:
                for alias in node.names:
                    self.imported[alias.asname or alias.name] = (node.module, alias.name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name in _MODULES and alias.asname:
                        self.modules.add(alias.asname)
                    else:
                        self.imported[alias.asname or alias.name.split(".")[0]] = (alias.name, None)

    def fail(self, node: ast.AST, message: str) -> typing.NoReturn:
        raise DataModelError(f"{self.filename}:{getattr(node, 'lineno', '?')}: {message}")

    def helper(self, func: ast.expr) -> str | None:
        """Which of this module's helpers a call names, if any."""
        if isinstance(func, ast.Name):
            return self.helpers.get(func.id)
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id in self.modules:
            return func.attr
        return None

    def literal(self, node: ast.expr, what: str) -> Any:
        try:
            return ast.literal_eval(node)
        except ValueError:
            self.fail(node, f"{what} must be written out as a plain value, not computed")

    def arguments(self, call: ast.Call, what: str) -> tuple[list[Any], dict[str, Any]]:
        if any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords):
            self.fail(call, f"{what}: arguments are written out one by one, without * or **")
        positional = [self.literal(a, what) for a in call.args]
        keywords = {str(k.arg): self.literal(k.value, f"{what}: {k.arg}") for k in call.keywords}
        return positional, keywords

    # -- annotations

    def alternatives(self, node: ast.expr) -> list[str | None]:
        """The names an annotation offers: ``A | B | None`` -> ``["A", "B", None]``."""
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            return self.alternatives(node.left) + self.alternatives(node.right)
        if isinstance(node, ast.Constant) and node.value is None:
            return [None]
        if isinstance(node, ast.Constant) and isinstance(node.value, str):  # a quoted forward reference
            try:
                return self.alternatives(ast.parse(node.value, mode="eval").body)
            except SyntaxError:
                self.fail(node, f"{node.value!r} is not a type")
        if isinstance(node, ast.Name):
            return [node.id]
        if isinstance(node, ast.Attribute):  # datetime.date
            return [node.attr]
        self.fail(node, "an annotation is a type, a union of types with |, list[...] or tuple[A, B]")

    def optional(self, node: ast.expr) -> bool:
        """Whether an annotation of any shape ends in ``| None``."""
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            return self.optional(node.left) or self.optional(node.right)
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            try:
                return self.optional(ast.parse(node.value, mode="eval").body)
            except SyntaxError:
                return False
        return isinstance(node, ast.Constant) and node.value is None

    def subscript(self, node: ast.expr, container: str) -> ast.expr | None:
        """The inside of ``list[...]`` or ``tuple[...]``, when the annotation is one."""
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id == container:
            return node.slice
        return None

    def targets(self, names: list[str | None], slugs: dict[str, str], node: ast.AST, where: str) -> list[str] | None:
        """The record types an annotation names, by slug; None for ``Record`` (any type)."""
        out: list[str] = []
        for name in names:
            if name == "Record":
                return None
            if name is None or name not in slugs:
                self.fail(node, f"{where}: {name} is not a record type declared in this file")
            out.append(slugs[name])
        return out

    # -- one attribute

    def attribute(self, owner: str, stmt: ast.AnnAssign, slugs: dict[str, str]) -> tuple[str, dict[str, Any]]:
        """``("attribute", {...})`` or ``("total", {...})`` for one line of a class."""
        name = stmt.target.id if isinstance(stmt.target, ast.Name) else "?"
        where = f"{owner}.{name}"
        call = stmt.value
        helper = self.helper(call.func) if isinstance(call, ast.Call) else None
        if not isinstance(call, ast.Call) or helper not in _HELPERS:
            self.fail(
                stmt,
                f"{where}: assign field(), select(), link(), links(), part(), parts(), between(), total() "
                f"or timeseries(), imported from {MODULE}",
            )
        positional, keywords = self.arguments(call, where)
        names = _HELPER_POSITIONAL.get(helper, ("title",))
        if len(positional) > len(names):
            self.fail(call, f"{where}: {helper}() takes {', '.join(names)} and keywords")
        if helper == "select" and len(positional) == 1 and not isinstance(positional[0], str):
            names = ("options",)  # select(["a", "b"]): the title is the field's name
        given = dict(zip(names, positional, strict=False)) | keywords
        allowed = _HELPER_KEYWORDS["link" if helper in ("link", "links", "part", "parts") else helper]
        unknown = set(given) - allowed - set(names)
        # A title may be left out; what a helper cannot do without is the rest.
        missing = [n for n in {"select": ("options",), "total": ("sum",)}.get(helper, ()) if n not in given]
        if unknown or missing:
            problem = f"does not take {', '.join(sorted(unknown))}" if unknown else f"needs {', '.join(missing)}"
            self.fail(call, f"{where}: {helper}() {problem}")
        self._was = given.pop("was", None)
        if self._was is not None and not isinstance(self._was, str):
            self.fail(call, f"{where}: was= is the slug the field had")
        if name in ENVELOPE and given.get("slug") is None:
            self.fail(stmt, f"{where}: every record has an id and a name already; give this field another name")
        if helper != "total" and given.get("title") is None:
            given["title"] = default_title(name)
        if helper == "timeseries":
            if self.alternatives(stmt.annotation) != ["TimeSeries"]:
                self.fail(stmt, f"{where}: timeseries() is annotated TimeSeries")
            return "series", {
                "name": given.get("slug") or name,
                "title": given["title"],
                "unit": given.get("unit"),
                "description": given.get("description"),
            }

        if helper == "total":
            return "total", {"name": name, "sum": given["sum"]}

        annotation = stmt.annotation
        common = {
            "slug": given.get("slug") or name,
            "title": given["title"],
            "description": given.get("description"),
            "locked": given.get("locked", False),
        }
        common["fallback"] = given.get("fallback")
        if helper == "field" and given.get("type") is not None:
            # A kind the annotation cannot say: the annotation only says whether a value is required.
            kind = given["type"]
            if not isinstance(kind, str) or kind in ("object", "objects", "between"):
                self.fail(stmt, f"{where}: type= names a kind of value; a link is link(), part() or between()")
            extra = {k: given.get(k) for k in (*_NUMBER_KEYWORDS, *_KIND_KEYWORDS)}
            return "attribute", _attribute(
                **common,
                **extra,
                type=kind,
                required=not self.optional(annotation),
                inherit=given.get("inherit", False),
            )
        if helper in ("field", "select"):
            names_ = self.alternatives(annotation)
            inner = [n for n in names_ if n is not None]
            if len(inner) != 1 or inner[0] not in _VALUE_TYPES:
                self.fail(
                    stmt,
                    f"{where}: a field is annotated str, float, bool, date, datetime or Geometry, "
                    "with | None when optional, or names its kind with type=",
                )
            required = None not in names_
            inherit = given.get("inherit", False)
            if helper == "select":
                if inner[0] != "str":
                    self.fail(stmt, f"{where}: a select is annotated str")
                return "attribute", _attribute(
                    **common,
                    type="select",
                    required=required,
                    options=given["options"],
                    colours=given.get("colours"),
                    inherit=inherit,
                )
            kind = _VALUE_TYPES[inner[0]]
            said = sorted(k for k in _KIND_KEYWORDS if given.get(k) is not None)
            if said:
                self.fail(stmt, f"{where}: {', '.join(said)} belongs to a kind named with type=")
            numbers = {k: given.get(k) for k in _NUMBER_KEYWORDS}
            if kind != "number" and any(v is not None for v in numbers.values()):
                self.fail(stmt, f"{where}: unit, quantity and role are a number's")
            return "attribute", _attribute(**common, **numbers, type=kind, required=required, inherit=inherit)

        spelled = given.get("targets")
        if helper in ("link", "links", "part", "parts"):
            relation = "part" if helper.startswith("part") else "reference"
            if helper.endswith("s"):
                held = self.subscript(annotation, "list")
                if held is None:
                    self.fail(stmt, f"{where}: {helper}() is annotated list[...]")
                targets = spelled if spelled is not None else self.targets(self.alternatives(held), slugs, stmt, where)
                return "attribute", _attribute(**common, type="objects", targets=targets, relation=relation)
            names_ = self.alternatives(annotation)
            inner = [n for n in names_ if n is not None]
            targets = spelled if spelled is not None else self.targets(list(inner), slugs, stmt, where)
            return "attribute", _attribute(
                **common, type="object", required=None not in names_, targets=targets, relation=relation
            )

        sides = self.subscript(annotation, "tuple")
        if not isinstance(sides, ast.Tuple) or len(sides.elts) != 2:
            self.fail(stmt, f"{where}: between() is annotated tuple[A, B]")
        first, second = sides.elts
        directed = given.get("directed", False)
        if given.get("ends") is None:
            targets = spelled if spelled is not None else self.targets(self.alternatives(first), slugs, stmt, where)
            return "attribute", _attribute(**common, type="between", required=True, targets=targets, directed=directed)
        if len(given["ends"]) != 2:
            self.fail(call, f"{where}: ends names the two positions")
        ends = [
            {"title": title, "targets": self.targets(self.alternatives(side), slugs, stmt, where)}
            for title, side in zip(given["ends"], (first, second), strict=True)
        ]
        return "attribute", _attribute(
            **common, type="between", required=True, targets=spelled, directed=directed, ends=ends
        )

    # -- the file

    def decorator(self, node: ast.ClassDef) -> ast.expr | None:
        """The ``record_type`` on a class, used bare or called, if it has one."""
        for d in node.decorator_list:
            if self.helper(d.func if isinstance(d, ast.Call) else d) == "record_type":
                return d
        return None

    def base(self, node: ast.ClassDef) -> dict[str, Any] | None:
        """The standard type a class extends, as the catalogue it was read with knows it."""
        bases = [b for b in node.bases if not (isinstance(b, ast.Name) and self.helper(b) == "Record")]
        if not bases:
            return None
        if len(bases) > 1 or node.keywords:
            self.fail(node, f"{node.name}: a record type extends one standard type at most")
        spelled = bases[0]
        if isinstance(spelled, ast.Attribute):
            # edm.WindTurbine, or edm.wind.WindTurbine: the module it is found in, then its name.
            inner, path = spelled.value, []
            while isinstance(inner, ast.Attribute):
                inner, path = inner.value, [inner.attr, *path]
            root = self.imported.get(inner.id, (None, None))[0] if isinstance(inner, ast.Name) else None
            module, name = (".".join([root, *path]) if root else None), spelled.attr
        elif isinstance(spelled, ast.Name):
            module, name = self.imported.get(spelled.id, (None, None))
        else:
            module, name = None, None
        said = ast.unparse(spelled)
        if module is None or name is None:
            self.fail(node, f"{node.name}: {said} is not a type this file imports")
        found = self.standard(module, name) if self.standard is not None else None
        if found is None:
            self.fail(node, f"{node.name}: {said} ({module}.{name}) is not a standard type known here")
        # A standard type is whatever its package says it is at one version: the file names that
        # version, so a later release never changes a model nobody touched.
        package = module.split(".")[0]
        pinned, here = self.pins.get(package), (self.versions or {}).get(package)
        if pinned is None:
            example = _minor(here) if here else "0.13"
            self.fail(
                node,
                f"{node.name}: say which version of {package} the file is written against: "
                f'{PIN} = {{"{package}": "{example}"}}',
            )
        if here is not None and _minor(pinned) != _minor(here):
            self.fail(
                node,
                f"{node.name}: the file is written against {package} {pinned} and {here} is the one here; "
                f"change {PIN} to {_minor(here)!r} to take its standard types as they are now",
            )
        return found

    def model(self) -> list[dict[str, Any]]:
        declared: list[tuple[ast.ClassDef, dict[str, Any], dict[str, Any] | None]] = []
        for node in self.tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            decorator = self.decorator(node)
            if decorator is None:
                continue
            positional: list[Any] = []
            keywords: dict[str, Any] = {}
            if isinstance(decorator, ast.Call):
                positional, keywords = self.arguments(decorator, f"{node.name}: record_type()")
            unknown = set(keywords) - _TYPE_KEYWORDS - {"slug"}
            if len(positional) > 1 or unknown:
                self.fail(decorator, f"{node.name}: record_type() takes the slug and keywords, not {sorted(unknown)}")
            extended = self.base(node)
            # What the type is called follows from what it extends, else from the class name.
            slug, singular, plural = (
                (extended["name"], extended["singular"], extended["plural"])
                if extended is not None
                else default_names(node.name)
            )
            slug = positional[0] if positional else keywords.get("slug", slug)
            if not isinstance(slug, str):
                self.fail(decorator, f"{node.name}: the slug is text")
            standard = keywords.get("standard")
            inherited = extended or {}
            declared.append(
                (
                    node,
                    {
                        "name": slug,
                        "singular": keywords.get("singular", singular),
                        "plural": keywords.get("plural", plural),
                        "description": keywords.get("description", inherited.get("description")),
                        "icon": keywords.get("icon", inherited.get("icon")),
                        "kind": "standard" if standard else "custom",
                        "template": standard,
                        "template_version": keywords.get("template_version"),
                        "active": keywords.get("active", True),
                    },
                    extended,
                )
            )
        slugs = {node.name: head["name"] for node, head, _ in declared}
        model = []
        for node, head, extended in declared:
            inherited = extended or {}
            attributes = [dict(a) for a in inherited.get("attributes", [])]
            stats = [dict(s) for s in inherited.get("stats", [])]
            series = [dict(s) for s in inherited.get("series", [])]
            fixed = {a["slug"] for a in attributes} | {s["name"] for s in stats} | {s["name"] for s in series}
            for stmt in node.body:
                if isinstance(stmt, ast.Pass) or (
                    isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant)  # a docstring
                ):
                    continue
                if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue  # what a record can do is the class's own business, not the model's
                if not isinstance(stmt, ast.AnnAssign) or stmt.value is None:
                    self.fail(
                        stmt,
                        f"{node.name}: a record type holds fields, each `name: type = helper(...)`, and methods",
                    )
                kind, read = self.attribute(node.name, stmt, slugs)
                said = read["slug"] if kind == "attribute" else read["name"]
                if said in fixed:
                    self.fail(
                        stmt,
                        f"{node.name}.{said}: {inherited['singular']} already has this; an extension adds "
                        "fields, it does not change the standard ones",
                    )
                if self._was is not None and kind == "attribute" and self._was != said:
                    self.renames.setdefault(head["name"], {})[said] = self._was
                {"total": stats, "series": series}.get(kind, attributes).append(read)
            entry = {**head, "attributes": attributes, "stats": stats}
            if series:
                # Only where a type declares some: a store that keeps none has the same model as before.
                entry["series"] = series
            model.append(entry)
        return model


# A catalogue of standard types: given the module and the name a class extends, the
# type as a model holds it (name, singular, plural, attributes, stats, series), or None.
StandardTypes = typing.Callable[[str, str], "dict[str, Any] | None"]


def _minor(version: str) -> str:
    """The part of a version a standard type may change with: "0.13.2" is "0.13"."""
    return ".".join(version.split(".")[:2])


@dataclasses.dataclass
class ModelFile:
    """Everything a model file says: the model, and what a model alone cannot hold."""

    model: list[dict[str, Any]]
    # type slug -> {a field's slug now: the slug it had}: fields the file renames (`was=`).
    renames: dict[str, dict[str, str]]
    # package -> the version of its standard types the file is written against.
    pins: dict[str, str]


def read_model_file(
    source: str,
    *,
    filename: str = "datamodel.py",
    standard: StandardTypes | None = None,
    versions: dict[str, str] | None = None,
) -> ModelFile:
    """Read a model file's text: its model, the fields it renames and the versions it names.

    ``versions`` says which version of each package ``standard`` describes. A file
    that extends a standard type names the version it was written against
    (``STANDARD = {"energydatamodel": "0.13"}``), and is refused when that is not
    the one here: taking a newer release's types is a change the file makes.
    """
    reader = _Reader(source, filename, standard, versions)
    return ModelFile(model=reader.model(), renames=reader.renames, pins=reader.pins)


def load_model_source(
    source: str,
    *,
    filename: str = "datamodel.py",
    standard: StandardTypes | None = None,
    versions: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Read a model file's text: the record types it declares, as the model's JSON, in file order.

    The text is parsed, not run, so it is safe to read a file that came from somewhere else.
    ``standard`` is the catalogue a class that extends a standard type is looked up in
    (``class WindTurbine(edm.WindTurbine)``); without one, a file cannot extend anything.
    """
    return _Reader(source, filename, standard, versions).model()


def load_model(path: str | Path, *, standard: StandardTypes | None = None) -> list[dict[str, Any]]:
    """Read a model file: the record types it declares, as the model's JSON, in file order."""
    path = Path(path)
    return load_model_source(path.read_text(encoding="utf-8"), filename=str(path), standard=standard)


# ---- Writing a model file ----------------------------------------------------------------------------------------

_ANNOTATION = {
    "text": "str",
    "number": "float",
    "boolean": "bool",
    "date": "date",
    "timestamp": "datetime",
    "geometry": "Geometry",
    "select": "str",
}
# Kinds named with `type=`: the annotation says what a value of the kind looks like in Python.
_KIND_ANNOTATION = {
    "currency": "str",
    "money": "Money",
    "multiselect": "list[str]",
    "status": "str",
    "user": "str",
    "phone": "str",
    "rating": "int",
    "relationship": "list[Record]",
}


def _class_name(singular: str, slug: str, taken: set[str]) -> str:
    """``Wind farm`` -> ``WindFarm``; an acronym keeps its capitals (``PV system`` -> ``PVSystem``)."""
    words = re.findall(r"[A-Za-z0-9]+", singular) or re.findall(r"[A-Za-z0-9]+", slug) or ["Type"]
    name = "".join(w[0].upper() + w[1:] for w in words)
    if name[0].isdigit():
        name = f"Type{name}"
    base, n = name, 2
    while name in taken or keyword.iskeyword(name):
        name, n = f"{base}{n}", n + 1
    taken.add(name)
    return name


class _Literal(str):
    """Text written into the file as it is, not as a quoted string."""


_OFF = _Literal("False")
_NONE = _Literal("None")


def _text(value: Any) -> str:
    """A Python literal for a string, a list of strings, a number, a boolean or None."""
    if isinstance(value, _Literal):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        inner = ", ".join(_text(v) for v in value)
        return f"({inner})" if isinstance(value, tuple) else f"[{inner}]"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{_text(k)}: {_text(v)}" for k, v in value.items()) + "}"
    return repr(value)


_LINE = 120


def _call(prefix: str, helper: str, *positional: Any, **keywords: Any) -> str:
    """``prefix helper("Title", key=value)``, leaving out keywords at their default.

    On one line when it fits, else one argument to a line, as a formatter would leave it.
    """
    args = [_text(p) for p in positional if p is not None]
    args += [f"{k}={_text(v)}" for k, v in keywords.items() if v is not None and v is not False]
    if not args and prefix == "@":
        return f"@{helper}"
    line = f"{prefix}{helper}({', '.join(args)})"
    if len(line) <= _LINE:
        return line
    indent = " " * (len(prefix) - len(prefix.lstrip(" ")))
    inner = "".join(f"{indent}    {arg},\n" for arg in args)
    return f"{prefix}{helper}(\n{inner}{indent})"


def render_model(model: list[dict[str, Any]], *, workspace: str | None = None) -> str:
    """The Python file for a model held as JSON. Deterministic: the same model, the same text."""
    taken: set[str] = set()
    class_of = {t["name"]: _class_name(t["singular"], t["name"], taken) for t in model}
    used: set[str] = {"record_type"}
    dates: set[str] = set()

    def held(targets: list[str] | None) -> tuple[str, list[str] | None]:
        """The annotation for what a link holds, and the targets to spell out when it cannot say them."""
        if not targets:
            used.add("Record")
            return "Record", targets if targets == [] else None
        if any(t not in class_of for t in targets):
            used.add("Record")
            return "Record", targets
        return " | ".join(class_of[t] for t in targets), None

    blocks = []
    for t in model:
        lines = []
        # A record's own id and name are taken: a field of that slug gets another Python name.
        names: set[str] = set(ENVELOPE)

        def attr_name(slug: str, names: set[str] = names) -> tuple[str, str | None]:
            """A Python name for a slug, and the slug itself when the name had to differ."""
            name = re.sub(r"\W", "_", slug)
            if not name or name[0].isdigit() or keyword.iskeyword(name) or name in names:
                name = f"field_{name}"
            while name in names:
                name += "_"
            names.add(name)
            return name, (slug if name != slug else None)

        for a in t["attributes"]:
            name, slug = attr_name(a["slug"])
            # Said only where it is not what the name gives.
            title = a["title"] if a["title"] != default_title(name) else None
            shared = {
                "fallback": a.get("fallback"),
                "description": a["description"],
                "locked": a["locked"],
                "slug": slug,
            }
            kind = a["type"]
            if kind in ("object", "objects"):
                annotation, spelled = held(a["targets"])
                helper = {
                    ("object", "part"): "part",
                    ("objects", "part"): "parts",
                    ("object", "reference"): "link",
                    ("objects", "reference"): "links",
                }[(kind, a["relation"] or "reference")]
                if kind == "objects":
                    annotation = f"list[{annotation}]"
                elif not a["required"]:
                    annotation += " | None"
                call = (helper, (title,), {**shared, "targets": spelled})
            elif kind == "between":
                helper = "between"
                if a["ends"]:
                    sides = [held(e.get("targets"))[0] for e in a["ends"]]
                    ends: tuple[str, ...] | None = tuple(e["title"] for e in a["ends"])
                    spelled = a["targets"]
                else:
                    side, spelled = held(a["targets"])
                    sides, ends = [side, side], None
                annotation = f"tuple[{', '.join(sides)}]"
                keywords = {"directed": a["directed"], "ends": ends, **shared, "targets": spelled}
                keywords.pop("fallback")
                call = (helper, (title,), keywords)
            elif kind in _ANNOTATION:
                helper = "select" if kind == "select" else "field"
                annotation = _ANNOTATION[kind] + ("" if a["required"] else " | None")
                if kind in ("date", "timestamp"):
                    dates.add(_ANNOTATION[kind])
                if kind == "geometry":
                    used.add("Geometry")
                if kind == "select":
                    positional: tuple[Any, ...] = (title, a["options"] if a["options"] is not None else _NONE)
                    said = {"colours": a.get("colours")}
                else:
                    positional = (title,)
                    said = {k: a.get(k) for k in _NUMBER_KEYWORDS}
                call = (helper, positional, {**said, **shared, "inherit": a["inherit"]})
            else:
                # Any other kind is named, with what it carries: one a later store adds reads the same way.
                helper = "field"
                if kind == "formula":
                    annotation = "float" if a.get("result") == "number" else "str"
                else:
                    annotation = _KIND_ANNOTATION.get(kind, "str")
                for name_used in ("Money", "Record"):
                    if name_used in annotation:
                        used.add(name_used)
                annotation += "" if a["required"] else " | None"
                said = {k: a.get(k) for k in (*_NUMBER_KEYWORDS, *_KIND_KEYWORDS)}
                call = (helper, (title,), {"type": kind, **said, **shared, "inherit": a["inherit"]})
            used.add(helper)
            lines.append(_call(f"    {name}: {annotation} = ", call[0], *call[1], **call[2]))
        for s in t["stats"]:
            name, _ = attr_name(s["name"])
            used.add("total")
            lines.append(_call(f"    {name}: float = ", "total", s["sum"]))
        for series in t.get("series", ()):
            name, slug = attr_name(series["name"])
            used.update(("TimeSeries", "timeseries"))
            title = series["title"] if series["title"] != default_title(name) else None
            lines.append(
                _call(
                    f"    {name}: TimeSeries = ",
                    "timeseries",
                    title,
                    unit=series.get("unit"),
                    description=series.get("description"),
                    slug=slug,
                )
            )

        default_slug, default_singular, default_plural = default_names(class_of[t["name"]])
        decorator = _call(
            "@",
            "record_type",
            t["name"] if t["name"] != default_slug else None,
            singular=t["singular"] if t["singular"] != default_singular else None,
            plural=t["plural"] if t["plural"] != default_plural else None,
            icon=t["icon"],
            description=t["description"],
            standard=t["template"],
            template_version=t["template_version"],
            # Only said when a type is switched off.
            active=None if t["active"] else _OFF,
        )
        body = "\n".join(lines) if lines else "    pass"
        blocks.append(f"{decorator}\nclass {class_of[t['name']]}:\n{body}\n")

    title = f"Data model of the {workspace} workspace." if workspace else "Data model of the workspace."
    header = [
        f'"""{title}',
        "",
        "One class per record type. This file is read, never run: registering it makes the",
        'workspace hold the model it describes."""',
        "",
        "from __future__ import annotations",
        "",
    ]
    if dates:
        header += [f"from datetime import {', '.join(sorted(dates))}", ""]
    # Classes before functions, each in alphabetical order: how an import sorter leaves them.
    imported = sorted(used, key=lambda n: (n[0].islower(), n))
    header += [f"from {MODULE} import {', '.join(imported)}", "", "", ""]
    return "\n".join(header) + "\n\n".join(blocks)


# ---- What a file would change ------------------------------------------------------------------------------------

_TYPE_PROPERTIES = ("singular", "plural", "icon", "description", "kind", "template", "template_version", "active")
_ATTRIBUTE_PROPERTIES = (
    "title",
    "type",
    "required",
    "options",
    "targets",
    "relation",
    "directed",
    "ends",
    "description",
    "locked",
    "inherit",
    "currency",
    "colours",
    "via",
    "expression",
    "result",
    "fallback",
    "role",
    "unit",
    "quantity",
)


def diff_models(
    wanted: list[dict[str, Any]],
    live: list[dict[str, Any]],
    renames: dict[str, dict[str, str]] | None = None,
) -> list[str]:
    """What applying ``wanted`` (a file) to ``live`` (the workspace) would change, one line each.

    An empty list means the two are the same model. Lines that remove something start
    with ``-``, additions with ``+`` and changes with ``~``, so a removal is easy to spot.
    ``renames`` (a ``ModelFile``'s) says which fields are the same field under a new
    slug: such a field is one line that says so, where it would be one dropped and one added.
    """
    lines: list[str] = []
    have = {t["name"]: t for t in live}
    want = {t["name"]: t for t in wanted}
    for slug, t in want.items():
        if slug not in have:
            lines.append(f"+ type {slug} ({t['plural']}) with {len(t['attributes'])} attributes")
            continue
        old = have[slug]
        for key in _TYPE_PROPERTIES:
            if t[key] != old[key]:
                lines.append(f"~ type {slug}: {key} {old[key]!r} -> {t[key]!r}")
        before = {a["slug"]: a for a in old["attributes"]}
        after = {a["slug"]: a for a in t["attributes"]}
        # A rename the workspace has yet to see: the old slug is there, the new one is not.
        moved = {
            new: was
            for new, was in (renames or {}).get(slug, {}).items()
            if new in after and new not in before and was in before and was not in after
        }
        for new, was in moved.items():
            lines.append(f"~ {slug}.{was} -> {slug}.{new}: renamed, its values kept")
        # Under its new slug the field stands where it stood, so a rename alone is not a reordering.
        back = {was: new for new, was in moved.items()}
        before = {back.get(name, name): a for name, a in before.items()}
        for name, a in after.items():
            if name not in before:
                lines.append(f"+ {slug}.{name} ({a['type']}, {a['title']!r})")
                continue
            for key in _ATTRIBUTE_PROPERTIES:
                if a.get(key) != before[name].get(key):
                    lines.append(f"~ {slug}.{name}: {key} {before[name].get(key)!r} -> {a.get(key)!r}")
        for name in before:
            if name not in after:
                lines.append(f"- {slug}.{name}: no longer a field")
        kept = [n for n in before if n in after]
        if kept != [n for n in after if n in before]:
            lines.append(f"~ type {slug}: attributes reordered")
        old_stats = {s["name"]: s["sum"] for s in old["stats"]}
        new_stats = {s["name"]: s["sum"] for s in t["stats"]}
        for name, expr in new_stats.items():
            if name not in old_stats:
                lines.append(f"+ {slug}.{name} = total of {expr}")
            elif expr != old_stats[name]:
                lines.append(f"~ {slug}.{name}: total of {old_stats[name]} -> {expr}")
        lines += [f"- {slug}.{name}: total removed" for name in old_stats if name not in new_stats]
        old_series = {x["name"]: x for x in old.get("series", ())}
        new_series = {x["name"]: x for x in t.get("series", ())}
        for name, x in new_series.items():
            if name not in old_series:
                lines.append(f"+ {slug}.{name}: time series" + (f" in {x['unit']}" if x.get("unit") else ""))
            elif x != old_series[name]:
                lines.append(f"~ {slug}.{name}: time series changed")
        lines += [f"- {slug}.{name}: time series no longer expected" for name in old_series if name not in new_series]
    for slug, t in have.items():
        if slug not in want:
            lines.append(f"- type {slug} ({t['plural']}): not in the file")
    return lines


# ---- The workspace's own model -----------------------------------------------------------------------------------
