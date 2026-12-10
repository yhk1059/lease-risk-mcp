import asyncio
import re
from pathlib import Path

import pytest


PROMPT_PATH = Path(__file__).resolve().parents[2] / "agent" / "prompts" / "에이전트.md"
if not PROMPT_PATH.is_file():
    pytest.skip("MCP 전용 저장소에는 에이전트 지시문이 없습니다.", allow_module_level=True)

from fastmcp import Client

from server import mcp


PROMPT = PROMPT_PATH.read_text(encoding="utf-8")


def test_prompt_matches_tool_schemas():
    async def list_tools():
        async with Client(mcp) as client:
            return await client.list_tools()

    calls = re.findall(r"`([a-z][a-z0-9_]*)\(([^()`\n]*)\)`", PROMPT)
    schemas = {tool.name: tool.input_schema for tool in asyncio.run(list_tools())}
    assert {name for name, _ in calls} == schemas.keys()
    for name, arguments in calls:
        names = {argument.split("=", 1)[0].strip() for argument in arguments.split(",")}
        assert names == schemas[name]["properties"].keys(), name


def test_prompt_has_draft_headings_and_detail_sections():
    headings = ("### 임대인에게", "### 중개사에게", "### 특약에 넣을 문장")
    sections = ("requests", "verdict", "ledger", "read", "notice")
    for heading in headings:
        assert f"`{heading}`" in PROMPT
    assert " → ".join(f"`{section}`" for section in sections) in PROMPT


def test_prompt_has_restricted_phrases():
    for phrase in ("안전합니다", "보장", "효력이 확실", "반드시 돌려받", "문제없", "괜찮", "안심"):
        assert f'"{phrase}"' in PROMPT


def test_prompt_omits_v10_fields_and_headings():
    for obsolete in ("review_input", "sections_md", "## 4.", "## 5."):
        assert obsolete not in PROMPT
