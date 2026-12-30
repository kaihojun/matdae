import ast
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.schema import RawDocument, to_extracted

CORE = Path(__file__).resolve().parents[1] / "app" / "core"


def test_raw_text_is_kept_next_to_number(raw_order: dict[str, Any]) -> None:
    raw_order["lines"][3]["unit_price"] = "2,500"
    line = to_extracted(RawDocument.model_validate(raw_order)).lines[3]
    assert line.raw.unit_price == "2,500"
    assert line.unit_price == Decimal(2500)


def test_missing_values_stay_none(raw_order: dict[str, Any]) -> None:
    raw_order["lines"][0].update(unit=None, quantity=None)
    line = to_extracted(RawDocument.model_validate(raw_order)).lines[0]
    assert line.raw.unit is None
    assert line.quantity is None


def test_omitted_field_is_rejected(raw_order: dict[str, Any]) -> None:
    del raw_order["lines"][0]["unit"]
    with pytest.raises(ValidationError):
        RawDocument.model_validate(raw_order)


def test_json_number_is_rejected(raw_order: dict[str, Any]) -> None:
    raw_order["total_amount"] = 59400.0
    with pytest.raises(ValidationError):
        RawDocument.model_validate(raw_order)


def test_schema_sent_to_ai_has_no_float() -> None:
    assert '"number"' not in str(RawDocument.model_json_schema()).replace("'", '"')


def test_core_imports_only_allowed_packages() -> None:
    allowed = {"app", "pydantic"} | set(sys.stdlib_module_names)
    for path in CORE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            for name in names:
                assert name.split(".")[0] in allowed, f"{path.name}: {name}"
                assert not name.startswith("app") or name.startswith("app.core"), (
                    f"{path.name}: {name}"
                )
