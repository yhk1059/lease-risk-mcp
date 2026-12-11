import re
from collections import Counter
from datetime import date
from typing import Literal

from core.masking import is_corporate
from core.models import ContractTerms, FormatError, Registry, RegistryRow, SectionState
from core.money import parse_amount
from core.purposes import AMENDMENT_MARKERS, SENIOR_PREFIXES, is_cancellation, is_restoration


_SECTIONS = ("표제부", "갑구", "을구")
_SECTION_TITLE = re.compile(r"^【\s*(표\s*제\s*부|갑\s*구|을\s*구)\s*】")
_IGNORED = re.compile(
    r"^(?:등기사항전부증명서.*|고유번호(?:\s|:|$).*|"
    r"열\s*람\s*용|순위번호\s+등기목적.*|--\s*이\s*하\s*여\s*백\s*--|"
    r"(?:쪽\s*)?[0-9]+\s*/\s*[0-9]+|[0-9]+\s*쪽|※.*)$"
)
_VIEWED_AT = re.compile(r"^열람일시\s*:\s*(.+)$")
_ADDRESS = re.compile(r"^소재지번(?:\s*:\s*|\s+)(.+)$")
_BUILDING = re.compile(r"^건물내역(?:\s|:|$)")
_USAGE = re.compile(r"(?<![가-힣])(아파트|연립|다세대|오피스텔)(?=주택|[^가-힣]|$)")
_REGION = re.compile(
    r"^((?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주|"
    r"[가-힣]+[시도])\s+(?:[가-힣]+시\s+(?=[가-힣]+구\b))?[가-힣]+[시군구])(?:\s|$)"
)
_RANK = r"[0-9]+(?:-[0-9]+)?"
_CANCEL_PURPOSE = rf"{_RANK}\s*번\s*[가-힣][가-힣\s()]*?말소(?:회복)?"
_AMENDMENT_PURPOSE = (
    rf"{_RANK}\s*번\s*(?:{'|'.join(SENIOR_PREFIXES)})[^\s]*"
    rf"(?:{'|'.join(AMENDMENT_MARKERS)})[^\s]*"
)
_AUCTION_PURPOSE = r"(?:강제|임의)\s+경매개시결정\S*"
_ROW_START = re.compile(
    rf"^({_RANK})\s+({_CANCEL_PURPOSE}|{_AMENDMENT_PURPOSE}|{_AUCTION_PURPOSE}|[가-힣]\S*)(?=\s|$)"
)
_BARE_RANK = re.compile(rf"^{_RANK}$")
_CANCEL_TARGET = re.compile(rf"^({_RANK})\s*번")
_RIGHT_SUFFIX = re.compile(r"(?:설정|보존|이전|변경|경정)$")
_RECEIPT_DATE = re.compile(r"([0-9]{4})년\s*([0-9]{1,2})월\s*([0-9]{1,2})일")
_RECEIPT_NO = re.compile(r"제\s*([0-9]+)\s*호")
_AMOUNT = re.compile(r"금\s*([0-9][0-9,]*)\s*원")
_EULGU_AMOUNT = re.compile(rf"(?<!\S)(?:채권최고액|전세금|임차보증금)\s*({_AMOUNT.pattern})")
_HOLDER_LABEL = r"소유자|근저당권자|전세권자|임차권자|채권자|수탁자|가등기권자|권리자"
_HOLDER = re.compile(rf"(?<!\S)({_HOLDER_LABEL})(?:\s*:\s*|\s+)")
_TRAILING_HOLDER_LABEL = re.compile(rf"(?<!\S)(?:{_HOLDER_LABEL})\s*:?$")
_HOLDER_END = re.compile(
    rf"\s+(?=[0-9]{{6}}-[0-9*]{{7}}|(?:{_HOLDER_LABEL}|신탁원부|주소|채권최고액|청구금액)(?:\s|:|$))"
)
_SHARE_HOLDER = re.compile(r"(?<!\S)([가-힣]+)\s+[0-9]{6}-[0-9*]{7}(?!\S)")
_EMPTY_NOTICE = "기록사항 없음"


def _read_holder(text: str) -> str | None:
    labels = list(_HOLDER.finditer(text))
    if not labels:
        return None

    label = next((match for match in labels if match[1] == "수탁자"), labels[0])
    return _holder_name(text[label.end():])


def _holder_name(text: str) -> str | None:
    candidate = _HOLDER_END.split(text, maxsplit=1)[0].split()
    if not candidate or re.match(r"[0-9]{6}-[0-9*]{7}", candidate[0]):
        return None

    end = max((index for index, token in enumerate(candidate, start=1) if is_corporate(token)), default=1)
    if candidate[0] in ("주식회사", "(주)", "㈜") and len(candidate) > 1:
        end = max(end, 2)
    return " ".join(candidate[:end])


def registry_holder_names(reg: Registry) -> set[str]:
    """판정에 쓰지 않은 기재에서도 가리기에 필요한 권리자 이름을 읽는다."""
    unread = dict(reg.unread_lines)
    sources = [
        *(" ".join(row.raw.split()) for row in reg.rows),
        *(raw.strip() for raw in unread.values()),
    ]
    # 중복 순위로 제외된 행에서도 다음 줄로 넘어간 권리자 이름을 가린다.
    for number, raw in unread.items():
        following = unread.get(number + 1, "").strip()
        if following and not _ROW_START.match(following) and _TRAILING_HOLDER_LABEL.search(raw.rstrip()):
            sources.append(f"{raw.rstrip()} {following}")
    names = {
        name for source in sources for label in _HOLDER.finditer(source)
        if (name := _holder_name(source[label.end():])) is not None
    }
    # 공유자마다 권리자 표지가 반복되지 않아도 원문 인용에서는 이름을 가린다.
    names.update(
        name for source in sources if "공유자" in source or "지분" in source
        for name in _SHARE_HOLDER.findall(source)
    )
    return names


def _read_rights(
    section: Literal["갑구", "을구"], lines: list[tuple[int, str]]
) -> tuple[list[RegistryRow], list[tuple[int, str]]]:
    groups: list[tuple[re.Match[str], list[tuple[int, str]]]] = []
    unread: list[tuple[int, str]] = []
    for line in lines:
        if start := _ROW_START.match(line[1].strip()):
            groups.append((start, [line]))
        elif groups:
            groups[-1][1].append(line)
        else:
            unread.append(line)

    rank_counts = Counter(start[1] for start, _ in groups)
    rows: list[RegistryRow] = []
    for start, group in groups:
        rank, purpose = start.groups()
        if rank_counts[rank] > 1:
            # 같은 순위의 행은 대상을 확정할 수 없어 원본 줄만 남긴다.
            unread.extend(group)
            continue
        number = group[0][0]
        raw = "\n".join(line for _, line in group)
        details = " ".join(raw.lstrip()[start.end():].split())
        if purpose.startswith(("강제", "임의")):
            purpose = "".join(purpose.split())
        receipt_date = _RECEIPT_DATE.search(details)
        receipt_no = _RECEIPT_NO.search(details)
        if section == "을구":
            labeled_amount = _EULGU_AMOUNT.search(details)
            amount = labeled_amount[1] if labeled_amount else None
        else:
            first_amount = _AMOUNT.search(details)
            amount = first_amount[0] if first_amount else None

        parsed_date = parsed_amount = None
        invalid_value = False
        try:
            if receipt_date:
                parsed_date = date(*map(int, receipt_date.groups()))
        except ValueError:
            invalid_value = True
        try:
            if amount:
                parsed_amount = parse_amount(amount)
        except ValueError:
            invalid_value = True
        # 순위번호만 있는 줄이 이어지거나 접수번호·금액이 두 번 나오면 다른 등기가 흡수된 것일 수 있다.
        absorbed = (
            any(_BARE_RANK.match(line.strip()) for _, line in group[1:])
            or len(_RECEIPT_NO.findall(details)) > 1
            or len(_AMOUNT.findall(details)) > 1
        )
        if invalid_value or absorbed:
            # 쪼개진 값도 원본 줄을 따라 확인할 수 있게 남긴다.
            unread.extend(group)

        rows.append(RegistryRow(
            section=section, rank=rank, purpose=purpose, raw=raw, line_start=number,
            receipt_date=parsed_date, receipt_no=receipt_no[1] if receipt_no else None,
            amount=parsed_amount, holder=_read_holder(details),
        ))

    by_rank = {row.rank: index for index, row in enumerate(rows)}
    source_by_line = dict(lines)
    for row in rows:
        cancellation = is_cancellation(row.purpose)
        if not cancellation and not is_restoration(row.purpose):
            continue
        target = _CANCEL_TARGET.match(row.purpose)
        if target is None:
            continue
        index = by_rank.get(target[1])
        if target[1] == row.rank:
            index = None
        if cancellation:
            right = _RIGHT_SUFFIX.sub("", rows[index].purpose) if index is not None else ""
            cancellation_purpose = "".join(row.purpose[target.end():].split())
            if index is None or not right or right not in cancellation_purpose:
                line = (row.line_start, source_by_line[row.line_start])
                if line not in unread:
                    unread.append(line)
            else:
                rows[index] = rows[index].model_copy(update={"cancelled_by": row.rank})
        elif index is not None and rows[index].cancelled_by is not None:
            rows[index] = rows[index].model_copy(update={"cancelled_by": None})
    return rows, unread


def parse_registry(lines: list[tuple[int, str]]) -> Registry:
    sections = dict.fromkeys(_SECTIONS, SectionState.INCOMPLETE)
    contents: dict[str, list[tuple[int, str]]] = {}
    rows: list[RegistryRow] = []
    unread: list[tuple[int, str]] = []
    current = None
    address = fallback_address = building_usage = viewed_at = None
    current_only = False

    for number, raw in lines:
        line = raw.strip()
        if "주요 등기사항 요약" in line:
            break
        if line.startswith("등기사항전부증명서") and "현재유효사항" in "".join(line.split()):
            current_only = True
        if line.startswith("[집합건물]"):
            if fallback_address is None:
                fallback_address = line.removeprefix("[집합건물]").strip()
            continue
        if viewed := _VIEWED_AT.match(line):
            viewed_at = viewed_at or viewed[1]
            continue
        if not line or _IGNORED.match(line):
            continue
        if heading := _SECTION_TITLE.match(line):
            current = "".join(heading[1].split())
            contents.setdefault(current, [])
        elif current is not None:
            contents[current].append((number, raw))

    if current_only:
        unread = [line for body in contents.values() for line in body]
        return Registry(sections=sections, rows=[], unread_lines=sorted(unread))

    for section, body in contents.items():
        if len(body) == 1 and body[0][1].strip() == _EMPTY_NOTICE:
            sections[section] = SectionState.EXPLICITLY_EMPTY
            continue

        unknown = []
        data = [line for line in body if line[1].strip() != _EMPTY_NOTICE]
        if section == "표제부":
            for number, raw in data:
                line = raw.strip()
                if location := _ADDRESS.match(line):
                    address = address or location[1].strip()
                elif _BUILDING.match(line):
                    if usage := _USAGE.search(line):
                        building_usage = building_usage or usage[1]
                else:
                    unknown.append((number, raw))
        else:
            section_rows, leftovers = _read_rights(section, data)
            rows.extend(section_rows)
            unknown.extend(leftovers)

        if data and len(data) == len(body) and not unknown:
            sections[section] = SectionState.COMPLETE
        unread.extend(unknown)

    owner = next((
        row.holder for row in reversed(rows)
        if row.section == "갑구" and row.cancelled_by is None
        and row.purpose.startswith(("소유권보존", "소유권이전"))
        and not row.purpose.endswith("말소")
    ), None)
    return Registry(
        address=address or fallback_address, building_usage=building_usage, owner=owner,
        viewed_at=viewed_at, sections=sections, rows=rows, unread_lines=sorted(unread),
    )


def fill_from_registry(terms: ContractTerms, reg: Registry) -> ContractTerms | list[FormatError]:
    house_type = terms.house_type or reg.building_usage
    region = terms.region
    if region is None and (match := _REGION.match(reg.address or "")):
        region = " ".join(match[1].split())

    # 입력에 없는 칸이므로 계약 조건 제목 줄을 안내한다.
    line = max(1, min(terms.field_lines.values(), default=2) - 1)
    errors = [
        FormatError(line=line, message=f"{field} 칸을 입력하거나 등기부 표제부를 확인해 주세요.")
        for field, value in (("주택 유형", house_type), ("지역", region))
        if not value
    ]
    if errors:
        return errors
    return terms.model_copy(update={"house_type": house_type, "region": region})
