"""정답 파일이 PLAN.md 5장의 기준 예시와 같은지 확인한다."""

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from conftest import SAMPLES

from app.cli import load_label

PDFS = sorted(SAMPLES.glob("*/*.pdf"))


def rows(labels: dict[str, Any], name: str) -> list[tuple[str, str, str | None, str]]:
    return [
        (line["item_name"], line["quantity"], line["unit"], line["unit_price"])
        for line in labels["documents"][name]["lines"]
    ]


def totals(labels: dict[str, Any], name: str) -> tuple[str, str, str]:
    doc = labels["documents"][name]
    return doc["supply_amount"], doc["tax_amount"], doc["total_amount"]


def test_baseline_matches_plan(baseline_labels: dict[str, Any]) -> None:
    assert rows(baseline_labels, "purchase_order.pdf") == [
        ("볼트 M8×30", "100", "EA", "150"),
        ("너트 M8", "100", "EA", "80"),
        ("평와셔 M8", "200", "EA", "30"),
        ("육각렌치 5mm", "10", "EA", "2500"),
    ]
    assert rows(baseline_labels, "delivery_statement.pdf") == [
        ("M8볼트 30mm", "90", None, "150"),
        ("너트(M8)", "100", None, "80"),
        ("와셔 평 M8", "200", None, "35"),
        ("육각렌치 5mm", "10", None, "2500"),
    ]
    assert totals(baseline_labels, "purchase_order.pdf") == ("54000", "5400", "59400")
    assert totals(baseline_labels, "delivery_statement.pdf") == ("53500", "5350", "58850")
    codes = [match["codes"] for match in baseline_labels["matches"]]
    assert codes == [["QTY_DIFF"], ["MATCH"], ["PRICE_DIFF"], ["MATCH"]]


@pytest.mark.parametrize("pdf", PDFS, ids=lambda pdf: f"{pdf.parent.name}/{pdf.name}")
def test_label_arithmetic(pdf: Path) -> None:
    label = load_label(pdf)
    assert label is not None
    amounts = []
    for line in label.lines:
        assert line.quantity is not None and line.unit_price is not None
        assert line.amount == line.quantity * line.unit_price
        amounts.append(line.amount)
    assert label.supply_amount == sum(amounts)
    assert label.supply_amount is not None and label.tax_amount is not None
    assert label.tax_amount == label.supply_amount * Decimal("0.1")
    assert label.total_amount == label.supply_amount + label.tax_amount


def test_every_label_has_pdf() -> None:
    assert len(PDFS) == 3
    for path in SAMPLES.glob("*/labels.json"):
        for name in json.loads(path.read_text(encoding="utf-8"))["documents"]:
            assert path.with_name(name).exists()
