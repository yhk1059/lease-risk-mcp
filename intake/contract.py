import re
from datetime import date

from core.models import ContractTerms, FormatError
from core.money import parse_amount
from core.normalize import normalize


_CONTRACT_HEADER = "[계약 조건]"
_REGISTRY_HEADER = "[등기부]"
_FIELD_NAMES = {
    "주택 유형": "house_type",
    "지역": "region",
    "보증금": "deposit",
    "월세": "monthly_rent",
    "주택가격": "price_amount",
    "임대인": "landlord",
    "잔금일": "balance_date",
}
_HOUSE_TYPES = {"아파트", "연립", "다세대", "오피스텔"}
_PRICE_BASES = {"KB시세", "공동주택가격", "기준시가", "감정평가", "매매가"}
_DATE_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def split_input(
    text: str,
) -> tuple[list[tuple[int, str]], list[tuple[int, str]]] | list[FormatError]:
    body, _ = normalize(text)
    sections: dict[str, list[tuple[int, str]]] = {}
    errors: list[FormatError] = []
    current = None

    for number, raw in enumerate(body.splitlines(), start=1):
        header = raw.strip()
        if header in (_CONTRACT_HEADER, _REGISTRY_HEADER):
            if header in sections:
                errors.append(FormatError(line=number, message=f"{header} 제목 중복입니다."))
            current = sections.setdefault(header, [])
        elif current is not None:
            current.append((number, raw))

    for header in (_CONTRACT_HEADER, _REGISTRY_HEADER):
        if header not in sections:
            errors.append(FormatError(line=1, message=f"{header} 제목이 누락되었습니다."))

    if errors:
        return errors
    return sections[_CONTRACT_HEADER], sections[_REGISTRY_HEADER]


def _parse_money(field: str, value: str) -> int:
    try:
        return parse_amount(value)
    except ValueError:
        raise ValueError(f"{field} 금액을 읽을 수 없습니다.") from None


def _parse_balance_date(value: str) -> date:
    if not _DATE_PATTERN.fullmatch(value):
        raise ValueError("잔금일은 YYYY-MM-DD 형식으로 입력해야 합니다.")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError("잔금일이 달력에 있는 날짜가 아닙니다.") from None


def parse_contract(lines: list[tuple[int, str]]) -> ContractTerms | list[FormatError]:
    values = {}
    field_lines: dict[str, int] = {}
    errors: list[FormatError] = []

    for number, raw in lines:
        if not raw.strip():
            continue
        name, colon, value = raw.partition(":")
        name, value = name.strip(), value.strip()
        try:
            if not colon or not name:
                raise ValueError("칸 이름: 값 형식으로 입력해야 합니다.")
            if name not in _FIELD_NAMES:
                raise ValueError("알 수 없는 칸 이름입니다.")
            if name in field_lines:
                raise ValueError(f"{name} 칸이 중복되었습니다.")
            field_lines[name] = number
            if not value:
                raise ValueError(f"{name} 값을 입력해야 합니다.")

            model_field = _FIELD_NAMES[name]
            if name in ("보증금", "월세"):
                values[model_field] = _parse_money(name, value)
            elif name == "잔금일":
                values[model_field] = _parse_balance_date(value)
            elif name == "주택가격":
                parts = value.split(maxsplit=1)
                if len(parts) != 2:
                    raise ValueError("주택가격은 <근거> <금액> 형식으로 입력해야 합니다.")
                basis, amount = parts
                if basis not in _PRICE_BASES:
                    raise ValueError("주택가격 근거는 KB시세, 공동주택가격, 기준시가, 감정평가, 매매가 중 하나여야 합니다.")
                values[model_field] = _parse_money(name, amount)
                values["price_basis"] = basis
            elif name == "주택 유형" and value not in _HOUSE_TYPES:
                raise ValueError("주택 유형은 아파트, 연립, 다세대, 오피스텔 중 하나여야 합니다.")
            else:
                values[model_field] = value
        except ValueError as error:
            errors.append(FormatError(line=number, message=str(error)))

    if "보증금" not in field_lines:
        # 빠진 칸의 위치는 계약 조건 제목으로 안내한다.
        header_line = max(1, lines[0][0] - 1) if lines else 1
        errors.append(FormatError(line=header_line, message="보증금은 필수 칸입니다."))
    if errors:
        return errors
    return ContractTerms(field_lines=field_lines, **values)
