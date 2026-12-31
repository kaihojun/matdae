"""코드를 사람이 읽는 말로 바꾼다."""

from app.core.reconcile import ResultCode
from app.core.validation import Check

RESULT_NAMES = {
    ResultCode.MATCH: "일치",
    ResultCode.QTY_DIFF: "수량 다름",
    ResultCode.PRICE_DIFF: "단가 다름",
    ResultCode.MISSING: "명세서에 없음",
    ResultCode.EXTRA: "발주하지 않은 품목",
    ResultCode.UNIT_CHECK: "단위가 달라 확인 필요",
    ResultCode.AMOUNT_ERROR: "계산이 맞지 않음, 원본 확인",
}
CHECK_NAMES = {
    Check.LINE_AMOUNT: "수량×단가",
    Check.SUPPLY_SUM: "품목 금액의 합",
    Check.TOTAL: "공급가액+세액",
    Check.TAX: "공급가액의 10%",
}
FIELD_NAMES = {
    "item_name": "품목명",
    "spec": "규격",
    "quantity": "수량",
    "unit": "단위",
    "unit_price": "단가",
    "amount": "금액",
    "supply_amount": "공급가액",
    "tax_amount": "세액",
    "total_amount": "합계",
}
