import asyncio
import json
import logging
from unittest.mock import patch

import pytest
from fastmcp import Client

from server import mcp


SECTIONS = ("requests", "verdict", "ledger", "read", "notice")
OPERATING_SCENARIOS = ("S1", "S2", "S3", "S4", "S5", "S7", "S9", "S10", "S11")


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


async def call(client, name, **arguments):
    result = await client.call_tool(name, arguments)
    assert len(compact(result.data)) <= 3000
    assert result.structured_content is not None
    assert len(compact(result.structured_content)) <= 3000
    assert result.content and all(block.type == "text" for block in result.content)
    assert sum(len(block.text) for block in result.content) <= 3000
    assert json.loads("".join(block.text for block in result.content)) == result.data
    return result.data


def test_tool_list_and_calls(load_input, caplog):
    caplog.set_level(logging.INFO, logger="server")

    async def exercise():
        async with Client(mcp) as client:
            tools = {tool.name: tool for tool in await client.list_tools()}
            expected = {
                "check_lease": {"text": "string"},
                "get_section": {"text": "string", "section": "string", "analysis_id": "string", "page": "integer"},
                "explain_terms": {"terms": "array"},
                "check_suggestion": {"suggestion": "string", "text": "string", "analysis_id": "string"},
            }
            assert tools.keys() == expected.keys()
            for name, fields in expected.items():
                schema = tools[name].input_schema
                assert {field: value["type"] for field, value in schema["properties"].items()} == fields
                assert set(schema["required"]) == fields.keys() - {"page"}
                assert tools[name].description
            section_fields = tools["get_section"].input_schema["properties"]
            assert section_fields["page"]["default"] == 1
            assert section_fields["section"]["enum"] == list(SECTIONS)
            assert tools["explain_terms"].input_schema["properties"]["terms"]["items"]["type"] == "string"

            raw = "자세히\n" + load_input("S11")
            lease = await call(client, "check_lease", text=raw)
            assert lease["status"] == "ok" and not lease["overflow"]
            assert [row["id"] for row in lease["agreements"]] == ["A1", "A2", "A3", "A4"]
            assert "박가상" not in compact(lease) and "김가상" not in compact(lease)
            terms = await call(client, "explain_terms", terms=["신탁", "가" * 21, "가상용어"])
            assert terms[0]["term"] == "신탁" and terms[0]["plain"]
            assert terms[0]["source"].startswith("https://www.molit.go.kr/")
            assert terms[1] == {"term": "가상용어", "plain": None, "source": None, "unknown": True}
            assert terms[2] == {"term": None, "skipped": 1}

            drafts = []
            for recipient in ("임대인", "중개사"):
                drafts.append(f"### {recipient}에게")
                drafts.extend(
                    f"{row['what']}을 확인해 주실 수 있을까요? [{row['id']}]"
                    for row in lease["requests"] if row["to"] == recipient
                )
            drafts.append("### 특약에 넣을 문장")
            drafts.extend(f"[{row['id']}] {row['condition_md']}" for row in lease["agreements"])
            arguments = {"text": raw, "analysis_id": lease["analysis_id"]}
            checked = await call(client, "check_suggestion", suggestion="\n".join(drafts), **arguments)
            assert checked["ok"] and "6,000만 원" in checked["suggestion_md"]
            assert all(tag not in checked["suggestion_md"] for tag in ("[A", "[R", "{L"))

            for section in SECTIONS:
                result = await call(client, "get_section", section=section, **arguments)
                assert result["page"] == 1
                while result["next_page"] is not None:
                    page = result["next_page"]
                    assert page == result["page"] + 1
                    result = await call(client, "get_section", section=section, page=page, **arguments)
                    assert result["page"] == page
                assert result["md"]

            arguments["text"] = raw.replace("보증금: 1억5천", "보증금: 1억6천")
            assert await call(client, "get_section", section="read", **arguments) == {"error": "input_mismatch"}
            rejected = await call(client, "check_suggestion", suggestion="", **arguments)
            assert not rejected["ok"] and not rejected["fallback_md"]
            assert rejected["violations"] == [{"kind": "input_mismatch"}]

    asyncio.run(exercise())
    records = [record for record in caplog.records if record.name == "server"]
    assert {record.getMessage().split()[0] for record in records} == {
        "check_lease", "get_section", "explain_terms", "check_suggestion",
    }
    assert all(len(record.getMessage().split()) == 3 for record in records)
    assert "박가상" not in caplog.text and "60,000,000" not in caplog.text


def large_input(base, variant):
    if variant == "errors":
        return base.replace("[등기부]", "가상 미인식 칸\n" * 400 + "[등기부]", 1)
    if variant in ("unread", "long_line"):
        long_line = '가상 미인식 | "\\'.ljust(3100, "가")
        unread = "가상 미인식 항목\n" * 400 if variant == "unread" else long_line + "\n"
        return base.replace("1 근저당권설정", unread + "1 근저당권설정", 1)
    if variant == "long_owner":
        return base.replace("가상신탁 주식회사", "가상신탁 주식회사" + "가" * 3100)
    if variant == "purposes":
        rows = "".join(f"{i} 가상등기{i}{'가' * 21} 2021년5월10일 제20001호\n" for i in range(2, 402))
    else:
        rows = "".join(
            f"{i} 근저당권설정 2021년5월10일 제20001호 "
            "채권최고액 금100,000원 근저당권자 가상은행\n"
            for i in range(2, int(variant) + 2)
        )
    return base.replace("-- 이 하 여 백 --", rows + "-- 이 하 여 백 --", 1)


@pytest.mark.parametrize("variant", [
    *(f"S{i}" for i in range(1, 12)), "50", "400", "purposes", "errors", "unread", "long_line", "long_owner",
])
def test_response_budget_on_actual_mcp_calls(load_input, variant):
    raw = load_input(variant) if variant.startswith("S") else large_input(load_input("S11"), variant)

    async def exercise():
        async with Client(mcp) as client:
            lease = await call(client, "check_lease", text=raw)
            if variant in OPERATING_SCENARIOS:
                assert not lease["overflow"]
                for _ in range(2):
                    assert compact(await call(client, "check_lease", text=raw)) == compact(lease)
            if variant in ("400", "long_owner"):
                assert lease["overflow"] and "자세히" in lease["report_md"]["headline"]
                assert not any(lease[key] for key in ("requests", "agreements", "refs"))
            if variant == "purposes":
                assert lease["overflow"]
                assert "(U1)" in lease["report_md"]["cards"]
                assert lease["entry_purposes"] == []
                assert lease["entry_purposes_more"] == 403
            aid = lease.get("analysis_id", "")
            for section in SECTIONS:
                page = await call(client, "get_section", section=section, text=raw, analysis_id=aid)
                if variant == "errors":
                    assert page == lease
                else:
                    assert page["section"] == section and page["md"]
                    while page["next_page"] is not None:
                        next_page = page["next_page"]
                        assert next_page == page["page"] + 1
                        page = await call(client, "get_section", section=section, text=raw, analysis_id=aid,
                                          page=next_page)
                        assert page["page"] == next_page and page["md"]
            result = await call(client, "check_suggestion", suggestion="", text=raw, analysis_id=aid)
            assert not result["ok"]
            if variant == "errors":
                assert lease["status"] == "error"
                assert len(lease["errors"]) == 20 and lease["errors_more"] == 380
                assert result["violations"] == [{"kind": "input_error"}]
            terms = await call(client, "explain_terms", terms=["경매개시결정"] * 11 + ["가" * 21])
            assert len(terms) == 11 and terms[-1] == {"term": None, "skipped": 2}

    asyncio.run(exercise())


def test_tool_failure_does_not_log_or_return_exception_details(caplog):
    async def exercise():
        async with Client(mcp) as client:
            with patch("server.lease_response", side_effect=ValueError("가상 비공개 입력")):
                result = await client.call_tool(
                    "check_lease", {"text": "가상 비공개 입력"}, raise_on_error=False,
                )
            assert result.is_error
            assert "가상 비공개 입력" not in str(result.content)

    asyncio.run(exercise())
    assert "가상 비공개 입력" not in caplog.text
