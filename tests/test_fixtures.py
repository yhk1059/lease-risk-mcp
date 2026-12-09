import re

import pytest


ALLOWED_NAMES = {"김가상", "박가상", "가상은행", "가상신탁 주식회사"}
NAME_FIELD = re.compile(
    r"^임대인:[ \t]*(.*)$|(?<!\S)(?:소유자|근저당권자|채권자|수탁자|가등기권자)[ \t]+(.+)$",
    re.MULTILINE,
)
MASKED_NUMBER = re.compile(r"[ \t]+[0-9]{6}-\*{7}$")


@pytest.mark.parametrize("name", [f"S{number}" for number in range(1, 12)])
def test_scenario_input(load_input, name):
    lines = load_input(name).splitlines()
    for header in ("[계약 조건]", "[등기부]"):
        assert lines.count(header) == 1
    assert lines[0] == "[계약 조건]"

    registry_start = lines.index("[등기부]")
    assert lines[:registry_start].count("잔금일: 2027-01-15") == 1

    registry = lines[registry_start + 1:]
    assert registry[0] == "등기사항전부증명서(말소사항 포함) - 집합건물"
    assert "열람일시 : 2026년12월01일 10시00분00초" in registry
    summary = "주요 등기사항 요약 (참고용)"
    assert registry.count(summary) == 1
    assert registry.index(summary) > registry.index("-- 이 하 여 백 --")

    names = NAME_FIELD.findall("\n".join(lines))
    assert names
    for landlord, holder in names:
        person_or_company = MASKED_NUMBER.sub("", (landlord or holder).strip())
        assert person_or_company in ALLOWED_NAMES
