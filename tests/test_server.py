import asyncio
import logging
from unittest.mock import patch

from fastmcp import Client

from server import mcp


def test_tool_list_and_calls(load_input, caplog):
    caplog.set_level(logging.INFO, logger="server")

    async def exercise():
        async with Client(mcp) as client:
            tools = {tool.name: tool for tool in await client.list_tools()}
            assert set(tools) == {"check_lease", "explain_terms", "check_suggestion"}
            for name, fields in {
                "check_lease": {"text": "string"},
                "explain_terms": {"terms": "array"},
                "check_suggestion": {"suggestion": "string", "review_input": "string"},
            }.items():
                properties = tools[name].input_schema["properties"]
                assert {field: schema["type"] for field, schema in properties.items()} == fields
                assert tools[name].description
            assert tools["explain_terms"].input_schema["properties"]["terms"]["items"]["type"] == "string"

            lease = (await client.call_tool("check_lease", {"text": load_input("S11")})).data
            assert lease["status"] == "ok"
            assert [row["id"] for row in lease["agreements"]] == ["A1", "A2", "A3", "A4"]

            terms = (await client.call_tool("explain_terms", {"terms": ["신탁", "가상용어"]})).data
            assert terms[0]["term"] == "신탁" and terms[0]["plain"]
            assert terms[0]["source"].startswith("https://www.molit.go.kr/")
            assert terms[1] == {"term": "가상용어", "plain": None, "source": None, "unknown": True}

            review = (await client.call_tool(
                "check_suggestion", {"suggestion": "가상 초안", "review_input": "잘못된 입력"},
            )).data
            assert review["ok"] is False
            assert [violation["kind"] for violation in review["violations"]] == ["bad_review_input"]

            drafts = ["## 4. AI 제안 (확인 필요)"]
            for recipient in ("임대인", "중개사"):
                drafts.append(f"### {recipient}에게")
                drafts.extend(
                    f"{row['what']}을 확인해 주실 수 있을까요? [{row['id']}]"
                    for row in lease["requests"] if row["to"] == recipient
                )
            drafts.append("## 5. 특약 초안")
            drafts.extend(f"[{row['id']}] {row['condition_md']}" for row in lease["agreements"])
            checked = (await client.call_tool(
                "check_suggestion",
                {"suggestion": "\n".join(drafts), "review_input": lease["review_input"]},
            )).data
            assert checked["ok"] and "6,000만 원" in checked["suggestion_md"]

    asyncio.run(exercise())
    records = [record for record in caplog.records if record.name == "server"]
    assert {record.getMessage().split()[0] for record in records} == {
        "check_lease", "explain_terms", "check_suggestion",
    }
    assert all(len(record.getMessage().split()) == 3 for record in records)
    assert "박가상" not in caplog.text and "60,000,000" not in caplog.text


def test_tool_failure_does_not_log_or_return_exception_details(caplog):
    async def exercise():
        async with Client(mcp) as client:
            with patch("server.run_check_lease", side_effect=ValueError("가상 비공개 입력")):
                result = await client.call_tool(
                    "check_lease", {"text": "가상 비공개 입력"}, raise_on_error=False,
                )
            assert result.is_error
            assert "가상 비공개 입력" not in str(result.content)

    asyncio.run(exercise())
    assert "가상 비공개 입력" not in caplog.text
