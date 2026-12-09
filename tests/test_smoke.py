from importlib import import_module

import pytest


@pytest.mark.parametrize(
    "module_name",
    ["core", "intake", "rules", "ledger", "render", "glossary", "review", "fastmcp", "pydantic"],
)
def test_import_module(module_name):
    import_module(module_name)
