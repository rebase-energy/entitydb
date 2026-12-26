"""Registering an object model onto the database.

entitydb stores rows: a node or an edge has a type (a string, kept verbatim)
and ``data`` (a JSON object), and the methods ending in ``_raw`` read and write
exactly that. It attaches no meaning to a type.

An **object model** gives those rows a typed face: it turns a row into an
object of the class its type names, and an object (or a whole tree of them)
into rows. A model is registered once per process with
:func:`register_object_model`; from then on the typed entry points
(``register_tree``, ``get_tree``, ``query_nodes``, ``query_edges``,
``NodeScope.get`` / ``.add``, ``EdgeScope.get``, ``create_edge``) work through
it. With no model registered they raise
:class:`~entitydb.errors.ConfigurationError` and everything else works as
before.

The energy model is ``energydb``: importing it registers
``energydatamodel``'s classes here. :mod:`entitydb.extension` is what a model
builds its persistence on.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from entitydb.errors import ConfigurationError

if TYPE_CHECKING:
    from uuid import UUID

    from entitydb.diff import TreeDiff


@runtime_checkable
class ObjectModel(Protocol):
    """What a registered model does for the typed entry points.

    ``conn`` is an open psycopg async connection; the caller owns the
    transaction, so none of these commit.
    """

    def reconstruct_node(self, row: dict[str, Any]) -> Any:
        """The object for a node row (``uuid``, ``node_type``, ``name``, ``data``)."""
        ...

    def reconstruct_edge(self, row: dict[str, Any]) -> Any:
        """The object for an edge row (the node keys with ``edge_type``, plus
        ``from_node_uuid`` / ``to_node_uuid``)."""
        ...

    def reference(self, uuid: UUID) -> Any:
        """The model's stand-in for an object known only by its uuid (a member
        of an aggregate that was not loaded)."""
        ...

    async def register_tree_under(
        self, conn: Any, obj: Any, *, parent_uuid: UUID | None, dry_run: bool = False
    ) -> tuple[UUID, TreeDiff]:
        """Persist a tree of objects under ``parent_uuid`` (create-only);
        return the root's uuid and the diff of what was (or would be) created."""
        ...

    async def create_edge(self, conn: Any, obj: Any, *, tree_root: Any | None = None) -> UUID:
        """Upsert one edge object by its id; return its uuid."""
        ...


_model: ObjectModel | None = None


def register_object_model(model: ObjectModel) -> None:
    """Make ``model`` the process's object model.

    Registering the model that is already registered is a no-op; registering a
    different one replaces it. One model per process for now: the rows of
    every namespace are read through the same classes.
    """
    global _model
    if not isinstance(model, ObjectModel):
        missing = sorted(name for name in _REQUIRED if not hasattr(model, name))
        raise ConfigurationError(f"not an object model: it lacks {', '.join(missing)}")
    _model = model


def registered_object_model() -> ObjectModel | None:
    """The registered model, or ``None``."""
    return _model


def object_model() -> ObjectModel:
    """The registered model; :class:`~entitydb.errors.ConfigurationError` without one."""
    if _model is None:
        raise ConfigurationError(
            "this call takes or returns typed objects and no object model is registered. "
            "Import the package that provides one (for the energy model: `import energydb`), "
            "or use the methods ending in _raw, which work on plain rows."
        )
    return _model


_REQUIRED = ("reconstruct_node", "reconstruct_edge", "reference", "register_tree_under", "create_edge")
