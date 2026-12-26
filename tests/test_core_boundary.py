"""The line entitydb holds: it knows no data model.

Nothing in the package imports ``energydatamodel`` or ``energydb``. These
tests hold that by reading the source and by importing the package in a fresh
interpreter where neither can be imported at all.
"""

from __future__ import annotations

import ast
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parent.parent / "entitydb"
MODELS = {"energydatamodel", "energydb"}


def _imports(path: Path) -> set[str]:
    """Top-level names a module imports anywhere, type-checking blocks included."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module.split(".")[0])
    return found


def test_no_module_imports_a_data_model():
    offenders = sorted(path.name for path in PACKAGE.glob("*.py") if _imports(path) & MODELS)
    assert offenders == []


def _run(code: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-c", textwrap.dedent(code)], capture_output=True, text=True, timeout=120)


def test_the_package_imports_with_the_models_absent():
    result = _run(
        """
        import importlib, pkgutil, sys

        class Blocked:
            def find_spec(self, name, path=None, target=None):
                if name.split(".")[0] in ("energydatamodel", "energydb"):
                    raise ModuleNotFoundError(f"No module named {name!r}", name=name.split(".")[0])

        sys.meta_path.insert(0, Blocked())

        import entitydb
        for module in pkgutil.iter_modules(entitydb.__path__):
            importlib.import_module(f"entitydb.{module.name}")

        assert not {"energydatamodel", "energydb"} & set(sys.modules)
        assert entitydb.AsyncClient.create_node and entitydb.AsyncClient.list_nodes_raw
        assert entitydb.TimeSeries and entitydb.DataType
        assert entitydb.registered_object_model() is None
        print("ok")
        """
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "ok"


def test_a_typed_call_without_a_model_says_so():
    result = _run(
        """
        import entitydb
        from entitydb.objects import object_model

        try:
            object_model()
        except entitydb.ConfigurationError as exc:
            assert "no object model is registered" in str(exc)
        else:
            raise AssertionError("a model was registered by importing entitydb alone")
        print("ok")
        """
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "ok"


def test_registering_a_model_routes_the_typed_calls_to_it():
    from entitydb import objects

    class Model:
        def reconstruct_node(self, row):
            return ("node", row["node_type"])

        def reconstruct_edge(self, row):
            return ("edge", row["edge_type"])

        def reference(self, uuid):
            return ("ref", uuid)

        async def register_tree_under(self, conn, obj, *, parent_uuid, dry_run=False): ...

        async def create_edge(self, conn, obj, *, tree_root=None): ...

    before = objects.registered_object_model()
    try:
        model = Model()
        objects.register_object_model(model)
        assert objects.object_model() is model
        assert objects.object_model().reconstruct_node({"node_type": "thing"}) == ("node", "thing")
    finally:
        objects._model = before


def test_something_that_is_not_a_model_is_refused():
    from entitydb import ConfigurationError, objects

    with pytest.raises(ConfigurationError, match="reconstruct_node"):
        objects.register_object_model(object())  # ty: ignore[invalid-argument-type]
