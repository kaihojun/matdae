"""검사 환경이 동작하는지만 확인한다."""

import importlib

import pytest


@pytest.mark.parametrize("name", ["core", "llm", "api", "db", "services"])
def test_package_can_be_imported(name: str) -> None:
    importlib.import_module(f"app.{name}")
