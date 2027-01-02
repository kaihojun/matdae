"""규칙으로 잇지 못한 품목명을 뜻(임베딩)으로 견줄 준비를 한다."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from app.core.matching import (
    MEANING_AUTO_THRESHOLD,
    MEANING_CANDIDATE_THRESHOLD,
    Decisions,
    Fallback,
    match_lines,
)
from app.core.schema import ExtractedDocument
from app.core.specs import parse_item
from app.llm.base import LlmError
from app.llm.embeddings import Vector, cosine

PRACTICE = "연습 모드라 품목명의 뜻은 비교하지 않고 규칙으로만 연결했습니다"
NO_KEY = "GEMINI_API_KEY가 없어 규칙으로만 연결했습니다"


@dataclass
class Meaning:
    embed: Callable[[Sequence[str]], list[Vector]] | None
    """없으면 규칙만 쓴다."""
    reason: str = ""
    """임베딩을 쓰지 않는 이유."""
    _known: dict[str, Vector] = field(default_factory=dict)
    """같은 이름을 다시 보내지 않도록 서버가 켜져 있는 동안 기억한다."""

    def prepare(
        self, order: ExtractedDocument, statement: ExtractedDocument, decisions: Decisions
    ) -> tuple[Fallback | None, str | None]:
        """임베딩이 필요하면 준비하고, 쓰지 못하면 그 이유를 함께 돌려준다."""
        links = match_lines(order.lines, statement.lines, decisions=decisions).links
        done = {pair.order_line for pair in links}, {pair.statement_line for pair in links}
        left, right = (
            {
                parse_item(line.raw.item_name, line.raw.spec).name
                for number, line in enumerate(document.lines, start=1)
                if number not in linked
            }
            for document, linked in zip((order, statement), done, strict=True)
        )
        if not left or not right:
            return None, None  # 규칙으로 모두 이었거나 견줄 상대가 없다
        if self.embed is None:
            return None, self.reason
        missing = sorted((left | right) - self._known.keys())
        if missing:
            try:
                self._known.update(zip(missing, self.embed(missing), strict=True))
            except LlmError as error:
                return None, f"{error}. 규칙으로만 연결했습니다"
        return (
            Fallback(
                lambda a, b: cosine(self._known[a.name], self._known[b.name]),
                MEANING_AUTO_THRESHOLD,
                MEANING_CANDIDATE_THRESHOLD,
            ),
            None,
        )
