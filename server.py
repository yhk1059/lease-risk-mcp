import logging
import os
from collections.abc import Callable
from time import monotonic_ns
from typing import Literal

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

from glossary.terms import explain
from pipeline import lease_response, section_response, suggestion_response


logger = logging.getLogger(__name__)
mcp = FastMCP("전월세 계약 전 위험 점검", mask_error_details=True)


def _call_tool[T](name: str, handler: Callable[..., T], *args: object) -> T:
    start = monotonic_ns()
    status = "error"
    try:
        result = handler(*args)
        status = "ok"
        if isinstance(result, dict):
            status = result.get("status", "ok")
            if "error" in result or result.get("ok") is False:
                status = "rejected"
        return result
    except Exception:
        raise ToolError("도구 처리 중 오류가 발생했습니다.") from None
    finally:
        logger.info("%s %s %dms", name, status, (monotonic_ns() - start) // 1_000_000)


@mcp.tool
def check_lease(text: str) -> dict:
    """사용자 입력 전체를 그대로 보내 기본 판정과 analysis_id를 받습니다.

    이후 호출에도 입력 전체와 받은 analysis_id를 그대로 넘기세요.
    """
    return _call_tool("check_lease", lease_response, text)


@mcp.tool
def get_section(
    text: str, section: Literal["requests", "verdict", "ledger", "read", "notice"],
    analysis_id: str, page: int = 1,
) -> dict:
    """받은 analysis_id와 같은 원문으로 requests/verdict/ledger/read/notice 절을 조회합니다.

    next_page가 있으면 해당 쪽을 이어서 조회하세요.
    """
    return _call_tool("get_section", section_response, text, section, analysis_id, page)


@mcp.tool
def explain_terms(terms: list[str]) -> list[dict]:
    """읽은 입력에 낯선 등기 용어가 있으면 용어 목록으로 풀이를 받습니다."""
    return _call_tool("explain_terms", explain, terms)


@mcp.tool
def check_suggestion(suggestion: str, text: str, analysis_id: str) -> dict:
    """같은 원문과 받은 analysis_id를 그대로 보내 초안을 검사합니다.

    제목은 ### 임대인에게, ### 중개사에게, ### 특약에 넣을 문장을 사용하세요.
    질문 끝에는 [R1]처럼 행 꼬리표를, 특약 앞에는 [A1]처럼 합의 조건 꼬리표를 붙이세요.
    """
    return _call_tool("check_suggestion", suggestion_response, suggestion, text, analysis_id)


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    logger.setLevel(logging.INFO)
    mcp.run(
        transport="streamable-http", host="0.0.0.0", port=int(os.environ.get("PORT", "8000")),
        path="/mcp", stateless_http=True, json_response=True, show_banner=False,
        log_level="warning", uvicorn_config={"access_log": False},
    )
