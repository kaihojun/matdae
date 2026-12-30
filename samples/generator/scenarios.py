"""샘플 30세트의 거래 데이터와 정답. 같은 시드로 만들면 항상 같은 결과가 나온다."""

from dataclasses import dataclass, replace
from decimal import Decimal
from random import Random

from catalog import CATALOG, SUPPLIERS, UNIT_STYLES, Item, Notation
from data import (
    DELIVERY_STATEMENT,
    PURCHASE_ORDER,
    Document,
    InjectedError,
    Line,
    Match,
    SampleSet,
)

SEED = 20261230
FIRST_PAGE_ROWS = 8
_BUYER = "샘플상사 A"


@dataclass(frozen=True)
class Plan:
    split: str
    number: int
    kind: str
    category: str
    order_layout: str
    statement_layout: str
    rows: int
    """발주서의 품목 수."""
    two_pages: bool = False
    replaced: tuple[Notation, Notation] | None = None
    """대체품 세트에서 (발주한 품목, 대신 온 품목)."""

    @property
    def name(self) -> str:
        return f"{self.split}-{self.number:02d}"


# 이름이 _d로 끝나는 양식은 평가용에만 쓴다. 단위 차이 세트는 양쪽 모두 단위 열이 있어야 한다
PLANS = (
    Plan("dev", 1, "normal", "hardware", "order_a", "statement_a", 5),
    Plan("dev", 2, "normal", "packaging", "order_b", "statement_b", 8),
    Plan("dev", 3, "normal", "office", "order_c", "statement_c", 12, two_pages=True),
    Plan("dev", 4, "qty_diff", "hardware", "order_b", "statement_c", 7),
    Plan("dev", 5, "price_diff", "cleaning", "order_a", "statement_b", 6),
    Plan("dev", 6, "missing", "packaging", "order_c", "statement_a", 6),
    Plan("dev", 7, "extra", "office", "order_a", "statement_c", 4),
    Plan("dev", 8, "line_amount_error", "cleaning", "order_b", "statement_b", 9),
    Plan("dev", 9, "unit_check", "cleaning", "order_b", "statement_c", 5),
    Plan(
        "dev",
        10,
        "substitute",
        "hardware",
        "order_c",
        "statement_a",
        3,
        replaced=(("육각볼트", "M8×30"), ("육각볼트", "M8×35")),
    ),
    Plan("test", 1, "normal", "hardware", "order_d", "statement_d", 8),
    Plan("test", 2, "normal", "packaging", "order_a", "statement_b", 6),
    Plan("test", 3, "normal", "office", "order_b", "statement_d", 10),
    Plan("test", 4, "normal", "cleaning", "order_d", "statement_a", 4),
    Plan("test", 5, "normal", "hardware", "order_c", "statement_b", 12, two_pages=True),
    Plan("test", 6, "normal", "packaging", "order_d", "statement_c", 7),
    Plan("test", 7, "normal", "cleaning", "order_b", "statement_c", 5),
    Plan("test", 8, "qty_diff", "hardware", "order_d", "statement_d", 9),
    Plan("test", 9, "qty_diff", "office", "order_a", "statement_a", 3),
    Plan("test", 10, "qty_diff", "cleaning", "order_c", "statement_d", 6),
    Plan("test", 11, "price_diff", "packaging", "order_b", "statement_a", 8),
    Plan("test", 12, "price_diff", "office", "order_d", "statement_b", 5),
    Plan("test", 13, "price_diff", "hardware", "order_a", "statement_c", 11),
    Plan("test", 14, "missing", "cleaning", "order_d", "statement_d", 7),
    Plan("test", 15, "missing", "hardware", "order_b", "statement_b", 5),
    Plan("test", 16, "extra", "packaging", "order_c", "statement_d", 6),
    Plan("test", 17, "extra", "office", "order_a", "statement_b", 9),
    Plan("test", 18, "total_amount_error", "hardware", "order_b", "statement_c", 6),
    Plan("test", 19, "unit_check", "office", "order_a", "statement_d", 5),
    Plan(
        "test",
        20,
        "substitute",
        "cleaning",
        "order_c",
        "statement_a",
        4,
        replaced=(("니트릴장갑", "L"), ("라텍스장갑", "L")),
    ),
)


@dataclass(frozen=True)
class _Row:
    """명세서의 한 행과, 그 행이 온 발주 행."""

    order_line: int | None
    item: Item
    quantity: int
    price: int
    codes: tuple[str, ...] = ("MATCH",)
    unit: str | None = None
    """품목의 기본 단위와 다를 때만 있다."""
    stated_amount: int | None = None


def _round10(value: int) -> int:
    return max(10, value // 10 * 10)


def _pick(rng: Random, plan: Plan) -> tuple[list[Item], list[Item]]:
    """세트에 넣을 품목과 남은 품목을 고른다. 평가용에는 평가용 품목을 1/3쯤 넣는다."""
    allowed = [i for i in CATALOG[plan.category] if plan.split == "test" or not i.eval_only]
    reserved: tuple[Notation, ...] = plan.replaced or ()
    chosen = [item for item in allowed if plan.replaced and item.notation == plan.replaced[0]]
    if plan.kind == "unit_check":
        chosen.append(rng.choice([item for item in allowed if item.pack]))

    def add(pool: list[Item], count: int) -> None:
        free = [i for i in pool if i not in chosen and i.notation not in reserved]
        chosen.extend(rng.sample(free, count))

    if plan.split == "test":
        add([item for item in allowed if item.eval_only], max(1, plan.rows // 3))
    add(allowed, plan.rows - len(chosen))
    rng.shuffle(chosen)
    return chosen, [i for i in allowed if i not in chosen and i.notation not in reserved]


def _price(rng: Random, item: Item, plan: Plan) -> int:
    if plan.kind == "unit_check" and item.pack:
        # 낱개 단가로 나누어떨어지게 한다
        return _round10(item.price // item.pack) * item.pack
    return _round10(item.price * rng.choice((90, 100, 110)) // 100)


def _change(rng: Random, value: int, percents: tuple[int, ...], step: int, down: float) -> int:
    difference = max(step, value * rng.choice(percents) // 100 // step * step)
    return value - difference if rng.random() < down and value > difference else value + difference


def _apply_error(
    rng: Random, plan: Plan, rows: list[_Row], left: list[Item]
) -> tuple[list[_Row], _Row | None]:
    """명세서에 오류 1건을 넣고 (행 목록, 바뀐 행)을 돌려준다. 품목 누락은 바뀐 행이 없다."""
    if plan.kind in ("normal", "total_amount_error"):
        return rows, None
    if plan.kind == "missing":
        del rows[rng.randrange(len(rows))]
        return rows, None
    if plan.kind == "extra":
        item = rng.choice(left)
        extra = _Row(None, item, rng.choice(item.quantities), _price(rng, item, plan), ("EXTRA",))
        rows.insert(rng.randrange(len(rows) + 1), extra)
        return rows, extra

    candidates = list(range(len(rows)))
    if plan.kind == "unit_check":
        candidates = [i for i in candidates if rows[i].item.pack]
    if plan.replaced:
        candidates = [i for i in candidates if rows[i].item.notation == plan.replaced[0]]
    index = rng.choice(candidates)
    row = rows[index]
    if plan.kind == "qty_diff":
        quantity = _change(rng, row.quantity, (5, 10, 20), 1, down=0.75)
        row = replace(row, quantity=quantity, codes=("QTY_DIFF",))
    elif plan.kind == "price_diff":
        price = _change(rng, row.price, (3, 5, 10), 10, down=0.25)
        row = replace(row, price=price, codes=("PRICE_DIFF",))
    elif plan.kind == "line_amount_error":
        amount = _change(rng, row.quantity * row.price, (5, 10), 10, down=0.5)
        row = replace(row, stated_amount=amount, codes=("AMOUNT_ERROR",))
    elif plan.kind == "unit_check":
        assert row.item.pack
        row = replace(
            row,
            quantity=row.quantity * row.item.pack,
            price=row.price // row.item.pack,
            unit="EA",
            codes=("UNIT_CHECK",),
        )
    elif plan.kind == "substitute":
        assert plan.replaced
        other = next(i for i in CATALOG[plan.category] if i.notation == plan.replaced[1])
        row = replace(row, order_line=None, item=other, codes=("EXTRA",))
    else:
        raise ValueError(f"모르는 유형입니다: {plan.kind}")
    rows[index] = row
    return rows, row


def _notations(rng: Random, plan: Plan, items: list[Item]) -> list[Notation]:
    """명세서에 적을 표기. 7할쯤은 발주서와 다르게 적고, 적어도 하나는 다르다."""

    def other(item: Item) -> Notation:
        # 평가용 표기가 있으면 반반의 확률로 쓴다
        if plan.split == "test" and item.eval_aliases and rng.random() < 0.5:
            return rng.choice(item.eval_aliases)
        return rng.choice(item.aliases)

    result = [other(item) if rng.random() < 0.7 else item.notation for item in items]
    if all(text == item.notation for text, item in zip(result, items, strict=True)):
        result[0] = other(items[0])
    return result


def build(plan: Plan) -> SampleSet:
    rng = Random(f"{SEED}:{plan.name}")
    items, left = _pick(rng, plan)
    ordered = [
        _Row(number, item, rng.choice(item.quantities), _price(rng, item, plan))
        for number, item in enumerate(items, start=1)
    ]
    rows, changed = _apply_error(rng, plan, list(ordered), left)
    if rng.random() < 0.4:
        rng.shuffle(rows)

    serial = plan.number + (0 if plan.split == "dev" else 10)
    day = 1 + serial % 20
    order_no = f"PO-2026-{100 + serial:04d}"
    supplier = SUPPLIERS[plan.category]
    pages = FIRST_PAGE_ROWS if plan.two_pages else None
    order = Document(
        doc_type=PURCHASE_ORDER,
        document_no=order_no,
        order_no=order_no,
        date=f"2026-12-{day:02d}",
        supplier=supplier,
        buyer=_BUYER,
        layout=plan.order_layout,
        first_page_rows=pages,
        lines=tuple(
            Line(r.item.name, Decimal(r.quantity), r.item.unit, Decimal(r.price), r.item.spec)
            for r in ordered
        ),
    )
    units = rng.choice(UNIT_STYLES)
    notations = _notations(rng, plan, [row.item for row in rows])
    statement = Document(
        doc_type=DELIVERY_STATEMENT,
        document_no=f"TS-2026-{100 + serial:04d}",
        order_no=order_no,
        date=f"2026-12-{day + rng.randint(1, 7):02d}",
        supplier=supplier,
        buyer=_BUYER,
        layout=plan.statement_layout,
        first_page_rows=pages,
        lines=tuple(
            Line(
                name,
                Decimal(row.quantity),
                units[row.unit or row.item.unit],
                Decimal(row.price),
                spec,
                None if row.stated_amount is None else Decimal(row.stated_amount),
            )
            for row, (name, spec) in zip(rows, notations, strict=True)
        ),
    )
    if plan.kind == "total_amount_error":
        total = _change(rng, int(statement.total_amount), (2, 5), 1000, down=0.25)
        statement = replace(statement, stated_total=Decimal(total))

    return SampleSet(
        name=plan.name,
        documents=(order, statement),
        matches=_matches(plan, rows),
        kind=plan.kind.removeprefix("line_").removeprefix("total_"),
        errors=_errors(plan, rows, changed),
    )


def _missing_lines(plan: Plan, rows: list[_Row]) -> list[int]:
    arrived = {row.order_line for row in rows}
    return [number for number in range(1, plan.rows + 1) if number not in arrived]


def _matches(plan: Plan, rows: list[_Row]) -> tuple[Match, ...]:
    """발주 행 순서로 적고, 발주하지 않은 행은 맨 뒤에 둔다."""
    matches = [Match(row.order_line, n, row.codes) for n, row in enumerate(rows, start=1)]
    matches += [Match(number, None, ("MISSING",)) for number in _missing_lines(plan, rows)]
    return tuple(sorted(matches, key=lambda m: (m.order_line is None, m.order_line or 0)))


def _errors(plan: Plan, rows: list[_Row], changed: _Row | None) -> tuple[InjectedError, ...]:
    if plan.kind == "normal":
        return ()
    if plan.kind == "total_amount_error":
        return (InjectedError(("AMOUNT_ERROR",), check="total"),)
    missing = _missing_lines(plan, rows)
    if changed is None:
        return (InjectedError(("MISSING",), order_line=missing[0]),)
    line = rows.index(changed) + 1
    if plan.kind == "substitute":
        return (InjectedError(("MISSING", "EXTRA"), missing[0], line),)
    check = "line_amount" if plan.kind == "line_amount_error" else None
    return (InjectedError(changed.codes, changed.order_line, line, check),)


def all_sets() -> dict[str, tuple[SampleSet, ...]]:
    """개발용(dev)과 평가용(test)으로 나눈 30세트."""
    return {
        split: tuple(build(plan) for plan in PLANS if plan.split == split)
        for split in ("dev", "test")
    }
