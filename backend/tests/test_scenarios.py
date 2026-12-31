"""50세트의 정답이 맞는지 확인한다.

평가용(test2)으로는 대조 프로그램을 돌리지 않는다. 최종 측정 전에 결과를 보게 되기 때문이다.
"""

import json
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from catalog import CATALOG, UNIT_STYLES, Item, Notation
from catalog_test2 import NEW_ALIASES, NEW_ITEMS, NEW_UNIT_STYLE
from conftest import SAMPLES
from data import CHECK_SETS, SampleSet
from render import to_labels
from scenarios import PLANS, all_sets

ROOT = SAMPLES.parent
SETS = all_sets()
ALL = [(split, sample) for split, samples in SETS.items() for sample in samples]
KINDS = {
    # 유형: (개발용, 평가용 한 벌). PLAN.md 6장의 표. test와 test2는 개수가 같다
    "normal": (3, 7),
    "qty_diff": (1, 3),
    "price_diff": (1, 3),
    "missing": (1, 2),
    "extra": (1, 2),
    "amount_error": (1, 1),
    "unit_check": (1, 1),
    "substitute": (1, 1),
}
CODES = {
    "qty_diff": ["QTY_DIFF"],
    "price_diff": ["PRICE_DIFF"],
    "missing": ["MISSING"],
    "extra": ["EXTRA"],
    "amount_error": ["AMOUNT_ERROR"],
    "unit_check": ["UNIT_CHECK"],
    "substitute": ["MISSING", "EXTRA"],
}

each_set = pytest.mark.parametrize(("split", "sample"), ALL, ids=[s.name for _, s in ALL])


def load(split: str, name: str) -> dict[str, Any]:
    labels: dict[str, Any] = json.loads(
        (ROOT / split / name / "labels.json").read_text(encoding="utf-8")
    )
    return labels


def test_counts_match_plan() -> None:
    for index, split in enumerate(("dev", "test", "test2")):
        folders = sorted(path.name for path in (ROOT / split).iterdir())
        assert folders == [sample.name for sample in SETS[split]]
        counts = Counter(load(split, name)["type"] for name in folders)
        assert counts == {kind: numbers[min(index, 1)] for kind, numbers in KINDS.items()}


def test_same_seed_gives_same_data() -> None:
    assert all_sets() == SETS


@pytest.mark.parametrize(
    ("split", "sample"),
    [*ALL, *(("check", sample) for sample in CHECK_SETS)],
    ids=lambda value: value.name if isinstance(value, SampleSet) else value,
)
def test_saved_labels_match_generator(split: str, sample: SampleSet) -> None:
    # to_labels의 튜플은 JSON에서 목록이 된다
    assert load(split, sample.name) == json.loads(json.dumps(to_labels(sample)))


@each_set
def test_injected_error(split: str, sample: SampleSet) -> None:
    labels = load(split, sample.name)
    different = [match for match in labels["matches"] if match["codes"] != ["MATCH"]]
    if labels["type"] == "normal":
        assert labels["errors"] == [] and different == []
        return
    (error,) = labels["errors"]
    assert error["codes"] == CODES[labels["type"]]
    if error["check"] == "total":
        assert different == []
    elif labels["type"] == "substitute":
        assert different == [
            {"order_line": error["order_line"], "statement_line": None, "codes": ["MISSING"]},
            {"order_line": None, "statement_line": error["statement_line"], "codes": ["EXTRA"]},
        ]
    else:
        assert different == [{key: error[key] for key in ("order_line", "statement_line", "codes")}]


@each_set
def test_matches_cover_every_line_once(split: str, sample: SampleSet) -> None:
    labels = load(split, sample.name)
    for key, name in (("order_line", "purchase_order"), ("statement_line", "delivery_statement")):
        used = [match[key] for match in labels["matches"] if match[key] is not None]
        assert sorted(used) == list(range(1, len(labels["documents"][f"{name}.pdf"]["lines"]) + 1))


@each_set
def test_values_differ_only_where_labelled(split: str, sample: SampleSet) -> None:
    """정답에 MATCH라고 적은 행은 실제로 같고, 다르다고 적은 행은 실제로 다르다."""
    labels = load(split, sample.name)
    order = labels["documents"]["purchase_order.pdf"]["lines"]
    statement = labels["documents"]["delivery_statement.pdf"]["lines"]
    unit_names = {
        name: base for style in (*UNIT_STYLES, NEW_UNIT_STYLE) for base, name in style.items()
    }  # 표기가 달라도 뜻이 같은 단위
    for match in labels["matches"]:
        if match["order_line"] is None or match["statement_line"] is None:
            continue
        a, b = order[match["order_line"] - 1], statement[match["statement_line"] - 1]
        codes = match["codes"]
        same_unit = not (a["unit"] and b["unit"]) or unit_names[a["unit"]] == unit_names[b["unit"]]
        assert same_unit == ("UNIT_CHECK" not in codes)
        if same_unit:
            assert (a["quantity"] != b["quantity"]) == ("QTY_DIFF" in codes)
            assert (a["unit_price"] != b["unit_price"]) == ("PRICE_DIFF" in codes)
        else:
            # 단위만 다르고 값은 같다. 실제 차이를 함께 넣지 않았는지 확인한다
            assert a["amount"] == b["amount"]


@each_set
def test_arithmetic(split: str, sample: SampleSet) -> None:
    """계산 오류 세트의 정해진 한 곳을 빼고 모든 계산이 맞는다."""
    labels = load(split, sample.name)
    wrong = []
    for name, document in labels["documents"].items():
        for number, line in enumerate(document["lines"], start=1):
            if Decimal(line["quantity"]) * Decimal(line["unit_price"]) != Decimal(line["amount"]):
                wrong.append((name, "line_amount", number))
        supply, tax, total = (
            Decimal(document[key]) for key in ("supply_amount", "tax_amount", "total_amount")
        )
        assert supply == sum(Decimal(line["amount"]) for line in document["lines"])
        assert tax * 10 == supply and tax == int(tax)
        if supply + tax != total:
            wrong.append((name, "total", None))
    expected = [
        ("delivery_statement.pdf", error["check"], error["statement_line"])
        for error in labels["errors"]
        if error["check"]
    ]
    assert wrong == expected


@each_set
def test_pdf_pages(split: str, sample: SampleSet) -> None:
    labels = load(split, sample.name)
    for name, document in labels["documents"].items():
        data = Path(ROOT / split / sample.name / name).read_bytes()
        pages = max(line["page"] for line in document["lines"])
        assert len(re.findall(rb"/Type\s*/Page\b", data)) == pages


def test_evaluation_only_parts_stay_out_of_dev() -> None:
    """평가용에만 쓰기로 한 양식, 품목, 표기가 개발용에 섞이지 않는다."""
    items = [item for group in CATALOG.values() for item in group]
    hidden = {item.notation for item in items if item.eval_only}
    hidden |= {alias for item in items for alias in item.eval_aliases}

    def used(split: str) -> tuple[set[str], set[tuple[str, str | None]]]:
        documents = [doc for sample in SETS[split] for doc in sample.documents]
        return {doc.layout for doc in documents}, {
            (line.item_name, line.spec) for doc in documents for line in doc.lines
        }

    dev_layouts, dev_items = used("dev")
    test_layouts, test_items = used("test")
    assert test_layouts - dev_layouts == {"order_d", "statement_d"}
    assert not dev_items & hidden
    assert test_items & hidden

    test2_layouts, test2_items = used("test2")
    new_items = [item for group in NEW_ITEMS.values() for item in group]
    new = {item.notation for item in new_items}
    new |= {alias for item in new_items for alias in (*item.aliases, *item.eval_aliases)}
    new |= {alias for aliases in NEW_ALIASES.values() for alias in aliases}
    assert test2_layouts - dev_layouts - test_layouts == {"order_e", "statement_e"}
    assert not (dev_items | test_items) & new
    assert test2_items & new


def notations(item: Item) -> set[Notation]:
    return {
        item.notation,
        *item.aliases,
        *item.eval_aliases,
        *NEW_ALIASES.get(item.notation, ()),
    }


def test_one_notation_means_one_item() -> None:
    """같은 표기가 두 품목을 가리키면 연결 정답을 정할 수 없다. 띄어쓰기는 무시한다."""
    items = [item for group in (CATALOG, NEW_ITEMS) for part in group.values() for item in part]
    owners: dict[str, set[Notation]] = {}
    for item in items:
        for name, spec in notations(item):
            text = re.sub(r"\s", "", f"{name}{spec or ''}")
            owners.setdefault(text, set()).add(item.notation)
    assert {text: found for text, found in owners.items() if len(found) > 1} == {}
    # 새 표기를 붙인 품목이 실제로 있어야 한다
    assert NEW_ALIASES.keys() <= {item.notation for item in items}


def test_row_counts() -> None:
    assert {plan.rows for plan in PLANS} <= set(range(3, 13))
    assert sum(plan.two_pages for plan in PLANS) == 3
