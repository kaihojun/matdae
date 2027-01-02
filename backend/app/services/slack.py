"""확인할 항목이 있는 대조를 Slack으로 알린다.

방문자의 서류 내용이 밖으로 나가지 않도록 대조 번호와 항목 수만 보낸다.
"""

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field

TIMEOUT_SECONDS = 5.0


class SlackError(Exception):
    """보내지 못한 이유. Webhook 주소는 비밀번호와 같으므로 넣지 않는다."""


@dataclass(frozen=True)
class Slack:
    webhook_url: str = field(repr=False)
    public_url: str
    """알림의 링크로 열 화면의 주소."""
    timeout: float = TIMEOUT_SECONDS

    def notify(self, reconciliation_id: int, remaining: int) -> None:
        """한 번만 보낸다. 받지 못하면 SlackError를 낸다."""
        link = f"{self.public_url}/reconciliations/{reconciliation_id}"
        text = (
            f"*확인이 필요한 대조가 있습니다 (대조 {reconciliation_id})*\n"
            f"확인할 항목 {remaining}개\n"
            f"<{link}|결과 보기>"
        )
        request = urllib.request.Request(
            self.webhook_url,
            json.dumps({"text": text}).encode(),
            {"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout):
                pass
        except urllib.error.HTTPError as error:
            error.close()
            raise SlackError(f"HTTP {error.code}") from None
        except OSError as error:  # 연결 실패와 시간 초과
            raise SlackError(f"연결하지 못했습니다 ({type(error).__name__})") from None
