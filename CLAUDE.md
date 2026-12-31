# Matdae 작업 규칙

발주서와 거래명세서를 AI로 읽고 비교하는 포트폴리오 프로젝트다. 범위와 단계는 `PLAN.md`를 따른다. 설명, 문서, 커밋 메시지는 한국어로 쓴다.

## 진행 방식

- 한 번에 한 단계만 진행한다. 사용자가 말하기 전에 다음 단계로 넘어가지 않는다
- 파일을 만들거나 고치기 전에 바꿀 파일과 이유를 보여주고 승인을 받는다
- `PLAN.md`에 없는 기능이나 라이브러리는 먼저 제안하고 승인을 받는다
- 커밋과 푸시는 사용자가 요청할 때만 한다
- 완료 기준은 실제로 실행해서 확인한다. 실행하지 못한 것은 못 했다고 말한다

## 반드시 지킬 것

- 추출은 AI가, 계산과 비교는 코드가 한다. 금액 비교를 AI에 맡기지 않는다
- 금액과 수량에 `float`를 쓰지 않는다. `Decimal`을 쓴다
- AI가 읽은 원래 값을 덮어쓰지 않는다
- 보이지 않는 값은 `null`로 두고 추측하지 않는다
- `backend/app/core/`는 FastAPI, DB, AI SDK를 import하지 않는다
- 테스트와 CI에서 실제 AI API를 호출하지 않는다. 저장해 둔 응답을 쓴다
- 유료 AI 호출은 예상 비용을 먼저 보여주고 승인을 받는다
- 추출과 대조의 핵심 흐름에 LangGraph를 쓰지 않는다
- 평가용 세트의 결과를 보고 프롬프트나 규칙을 맞추지 않는다
- 테스트를 통과시키려고 정답 데이터나 기대값을 바꾸지 않는다
- 측정하지 않은 수치를 README나 문서에 쓰지 않는다
- `.env`를 읽어 출력하거나 커밋하지 않는다

## 외부 라이브러리

AI SDK와 모델, Next.js는 자주 바뀐다. 기억에 의존하지 말고 공식 문서를 확인한 뒤 구현한다.

## 기록

- 기술이나 방식을 고르면 `docs/decisions.md`에 선택지, 이유, 근거 수치를 적는다
- 놓친 사례와 버그는 `docs/failures.md`에 문제, 원인, 해결, 전후 결과를 적는다

## 검사 명령

`backend/`에서 실행한다. 0단계에서 설정한 뒤 실제 명령과 다르면 이 부분을 고친다.

```
uv run ruff check --config pyproject.toml . ../samples ../evaluate
uv run mypy app ../samples/generator ../evaluate
uv run pytest
```

화면은 `frontend/`에서 실행한다. 화면 테스트는 연습 모드로 고정한 별도 서버(3100번)와 별도 DB를 쓴다.

```
npm run lint
npm run typecheck
npm run e2e:up
npm run e2e
npm run e2e:down
```
