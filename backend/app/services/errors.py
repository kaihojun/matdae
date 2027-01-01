"""요청을 처리할 수 없는 이유. API가 알맞은 응답으로 바꾼다."""


class NotFoundError(Exception):
    """찾는 것이 없다."""


class ConflictError(Exception):
    """지금 상태에서는 할 수 없다."""


class LimitError(Exception):
    """하루에 쓸 수 있는 양을 넘었다."""


class UnfinishedError(ConflictError):
    """처리하지 않은 항목이 있어 완료할 수 없다."""

    def __init__(self, line_ids: list[int]) -> None:
        super().__init__(f"처리하지 않은 항목이 {len(line_ids)}개 있습니다")
        self.line_ids = line_ids
