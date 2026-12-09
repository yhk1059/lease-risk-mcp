import logging
import os
from collections.abc import Callable
from time import monotonic_ns

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

from glossary.terms import explain
from pipeline import run_check_lease
from review.check import check


logger = logging.getLogger(__name__)
mcp = FastMCP("전월세 계약 전 위험 점검", mask_error_details=True)


def _call_tool[T](name: str, handler: Callable[..., T], *args: object) -> T:
    start = monotonic_ns()
    status = "error"
    try:
        result = handler(*args)
        status = "ok"
        if isinstance(result, dict):
            status = result.get("status", "rejected" if result.get("ok") is False else "ok")
        return result
    except Exception:
        raise ToolError("도구 처리 중 오류가 발생했습니다.") from None
    finally:
        logger.info("%s %s %dms", name, status, (monotonic_ns() - start) // 1_000_000)


@mcp.tool
def check_lease(text: str) -> dict:
    """사용자 입력 전체를 그대로 보내 판정·요청표·원장·합의 조건을 받습니다."""
    return _call_tool("check_lease", run_check_lease, text)


@mcp.tool
def explain_terms(terms: list[str]) -> list[dict]:
    """읽은 입력에 낯선 등기 용어가 있으면 용어 목록으로 풀이를 받습니다."""
    return _call_tool("explain_terms", explain, terms)


@mcp.tool
def check_suggestion(suggestion: str, review_input: str) -> dict:
    """AI 제안과 특약 초안을 check_lease가 준 검사 입력 문자열 그대로와 함께 검사합니다."""
    return _call_tool("check_suggestion", check, suggestion, review_input)


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    logger.setLevel(logging.INFO)
    mcp.run(
        transport="streamable-http", host="0.0.0.0", port=int(os.environ.get("PORT", "8000")),
        path="/mcp", stateless_http=True, json_response=True, show_banner=False,
        log_level="warning", uvicorn_config={"access_log": False},
    )
