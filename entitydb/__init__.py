"""EntityDB: an object database with time series.

Nodes in a hierarchy, typed edges between them, and 3-dimensional time series
attached to either. Structure lives in PostgreSQL, values in ClickHouse (via
timedb). The database is domain-agnostic: a node's type is a string and its
``data`` a JSON object. A data model is registered onto it (see
:mod:`entitydb.objects`); ``energydb`` is entitydb with the energy model
registered.
"""

from dotenv import load_dotenv

# cwd only, no upward tree-walk. override=False so an already-set env var wins
# over this dev fallback.
load_dotenv(".env")

from timedatamodel import (  # noqa: E402
    DataShape,
    DataType,
    Frequency,
    TimeSeries,
    TimeSeriesType,
)

from entitydb._io import ReadResult, WriteResult  # noqa: E402
from entitydb._join import EdgeSeriesKey, SeriesKey, find  # noqa: E402
from entitydb._persist import DEFAULT_MEMBERSHIP_NAME, MEMBERSHIP_EDGE_TYPE  # noqa: E402
from entitydb._sync import Client  # noqa: E402
from entitydb._transaction import Transaction  # noqa: E402
from entitydb.client import AsyncClient  # noqa: E402
from entitydb.diff import EdgeChange, EdgeSnapshot, NodeChange, NodeSnapshot, TreeDiff  # noqa: E402
from entitydb.errors import (  # noqa: E402
    AlreadyExistsError,
    AmbiguousEdgeError,
    ConfigurationError,
    EdgeNotFoundError,
    EnergyDBError,
    EntityDBError,
    ManifestError,
    MembershipCycleError,
    NodeNotFoundError,
    NotFoundError,
    SeriesNotFoundError,
    UnchangedScopeError,
    UnknownElementTypeError,
    ValidationError,
)
from entitydb.objects import ObjectModel, register_object_model, registered_object_model  # noqa: E402
from entitydb.scope import EdgeScope, NodeScope  # noqa: E402
from entitydb.units import IncompatibleUnitError, UnknownUnitError  # noqa: E402

__all__ = [
    # Client
    "AsyncClient",
    "Client",
    "NodeScope",
    "EdgeScope",
    "Transaction",
    "ReadResult",
    "WriteResult",
    # By-path result keys
    "SeriesKey",
    "EdgeSeriesKey",
    "find",
    # Diff
    "TreeDiff",
    "NodeChange",
    "EdgeChange",
    "NodeSnapshot",
    "EdgeSnapshot",
    # Errors
    "EntityDBError",
    "EnergyDBError",
    "NotFoundError",
    "MembershipCycleError",
    "NodeNotFoundError",
    "EdgeNotFoundError",
    "SeriesNotFoundError",
    "AlreadyExistsError",
    "AmbiguousEdgeError",
    "ValidationError",
    "ManifestError",
    "UnchangedScopeError",
    "UnknownElementTypeError",
    "ConfigurationError",
    "IncompatibleUnitError",
    "UnknownUnitError",
    # Membership
    "MEMBERSHIP_EDGE_TYPE",
    "DEFAULT_MEMBERSHIP_NAME",
    # Object models
    "ObjectModel",
    "register_object_model",
    "registered_object_model",
    # Time series types
    "TimeSeries",
    "DataType",
    "DataShape",
    "Frequency",
    "TimeSeriesType",
]
