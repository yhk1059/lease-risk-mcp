# mcp-server
빌더 MCP Server에 Git 소스(+ Dockerfile)로 배포하는 MCP 서버 (ADR-004). Python + FastMCP (ADR-010).
- 요건: Streamable HTTP, 컨테이너 포트 1024~65535(8080 불가, 기본 8000)
- 도구 세 개
  - `check_lease`는 입력을 읽고 규칙을 판정해 근거 원장·요청표·합의 조건과 1·2·3·6·7절을 만든다.
  - `explain_terms`는 등기 용어를 쉽게 풀이한다.
  - `check_suggestion`은 4절 AI 제안과 5절 특약 초안을 검사한다.
- 판정 로직은 순수 함수로 두고 단위 테스트한다. 기준 수치는 `core/criteria.py`에 출처·열람일과 함께 둔다

## 로컬 테스트

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest -q
```

테스트 입력(`tests/inputs/`, 프로젝트에서는 `agent/test_inputs/`)은 모두 가상 데이터다.
