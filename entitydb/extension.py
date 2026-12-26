"""What an object model builds its persistence on.

The public names of the helpers a model needs to turn its objects into rows
inside the caller's transaction: the membership vocabulary, the snapshot and
diff types ``register_tree`` reports with, the series declaration helpers and
the checks the core applies to its own writes. ``energydb`` uses exactly these.

Everything here takes an open psycopg async connection where it needs one and
never commits.
"""

from entitydb._persist import (
    _NS_SQL as NAMESPACE_SQL,
)
from entitydb._persist import (
    DEFAULT_MEMBERSHIP_NAME,
    MEMBERSHIP_EDGE_TYPE,
    create_edge_raw,
    create_node_raw,
    map_edge_conflict,
)
from entitydb._persist import (
    _existing_uuids as existing_uuids,
)
from entitydb._persist import (
    _reject_membership_cycles as reject_membership_cycles,
)
from entitydb._persist import (
    _reject_self_loop as reject_self_loop,
)
from entitydb._persist import (
    _ts_register_args as series_declaration_args,
)
from entitydb.diff import EdgeChange, EdgeSnapshot, NodeChange, NodeSnapshot, TreeDiff
from entitydb.models import SQL_SCHEMA_PREFIX
from entitydb.series import SERIES_INSERT_COLUMNS, prepare_series_row, register_series, validate_name

__all__ = [
    "DEFAULT_MEMBERSHIP_NAME",
    "MEMBERSHIP_EDGE_TYPE",
    "NAMESPACE_SQL",
    "SERIES_INSERT_COLUMNS",
    "SQL_SCHEMA_PREFIX",
    "EdgeChange",
    "EdgeSnapshot",
    "NodeChange",
    "NodeSnapshot",
    "TreeDiff",
    "create_edge_raw",
    "create_node_raw",
    "existing_uuids",
    "map_edge_conflict",
    "prepare_series_row",
    "reject_membership_cycles",
    "reject_self_loop",
    "register_series",
    "series_declaration_args",
    "validate_name",
]
