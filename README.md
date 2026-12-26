# EntityDB

An object database with time series. It stores three things in one connected system:

| Layer | What it holds |
| :---- | :--- |
| **Hierarchy** | An arbitrary-depth tree of nodes. Each node has a type (a string), a name, and `data` (a JSON object). |
| **Edges** | Typed, optionally named connections between any two nodes, with their own `data`. |
| **3-dimensional time series** | Series attached to any node or edge: valid time, knowledge time and change time, so actuals, versioned forecasts and corrections are all queryable as of any moment. |

Structure lives in PostgreSQL, values in ClickHouse (through [TimeDB](https://github.com/rebase-energy/timedb)).

## Domain-agnostic

EntityDB attaches no meaning to a type. `"wind-turbine"`, `"customer"` and `"meter"` are all just strings it stores and filters on. Every method ending in `_raw` reads and writes plain rows:

```python
import entitydb

async with entitydb.AsyncClient() as client:      # reads TIMEDB_PG_DSN / TIMEDB_CH_URL
    await client.create()
    site = await client.create_node(node_type="site", name="Offshore-1", parent=None, data={"country": "NO"})
    await client.create_node(node_type="turbine", name="T01", parent=site, data={"capacity": 3.5})
    rows = await client.list_nodes_raw(node_type="turbine")
```

Two ways for one record to group others are built in:

- **Containment.** A node's children live under it, are addressed by path (`Offshore-1/T01`) and are deleted with it.
- **Membership.** A node links to members that exist on their own, by an edge of type `entitydb.MEMBERSHIP_EDGE_TYPE`. A member can belong to many groups and outlives each of them.

## Registering a data model

A data model gives the rows a typed face: classes for the types, and trees of objects that persist in one call. A model is registered once per process:

```python
entitydb.register_object_model(model)   # anything implementing entitydb.ObjectModel
```

From then on `register_tree`, `get_tree`, `query_nodes`, `NodeScope.get` and the other typed entry points work through it. Without a model they raise `ConfigurationError`, and the raw methods are unaffected. `entitydb.extension` holds what a model builds its persistence on.

[EnergyDB](https://github.com/rebase-energy/energydb) is EntityDB with the [Energy Data Model](https://github.com/rebase-energy/energydatamodel) registered: `import energydb` is all it takes.

Registration is in code and per process for now. The model is not yet stored in the database, and the database does not validate `data` against it.

## Names that predate the split

EntityDB was extracted from EnergyDB, and existing databases keep working unchanged. For that reason a few names still say "energydb": the `ENERGYDB_SCHEMA` and `ENERGYDB_CH_*` environment variables, the `energydb.namespace` PostgreSQL setting that tenancy and row-level security read, and the ClickHouse meta-engine table name. `EnergyDBError` remains as an alias of `EntityDBError`.

## Development

The tests here need no data model. They run against a local PostgreSQL and ClickHouse (see `../energydb/local-db`):

```sh
ENERGYDB_SCHEMA=energydb uv run pytest tests
```

The larger suite that builds trees of typed objects lives in `../energydb/tests` and exercises this package through the energy model.
