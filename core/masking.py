import re
from collections.abc import Iterable

from pydantic import BaseModel


CORPORATE_MARKERS = (
    "주식회사", "(주)", "㈜", "은행", "신탁", "금고", "조합",
    "공사", "캐피탈", "보험", "농협", "수협", "신협",
)
_RESIDENT_NUMBER = re.compile(r"(\d{6})-[\d*]{7}")
_RECEIPT_NUMBER = re.compile(r"([0-9]{4}년\s*[0-9]{1,2}월\s*[0-9]{1,2}일\s+제\s*)[0-9]+(\s*호)")


def is_corporate(name: str) -> bool:
    return any(marker in name for marker in CORPORATE_MARKERS)


def mask_person(name: str) -> str:
    if is_corporate(name):
        return name
    return name[:1] + "O" * (len(name) - 1)


def mask(obj: object, names: Iterable[str]) -> object:
    """중첩 값의 개인 정보를 가리고 Pydantic 모델을 딕셔너리로 변환한다."""
    replacements = {name: mask_person(name) for name in names if name}
    # 이름이 겹치면 긴 이름부터 대조해 알려진 법인명 전체를 보존한다.
    ordered_names = sorted(replacements, key=lambda name: (-len(name), name))
    pattern = re.compile("|".join(map(re.escape, ordered_names))) if ordered_names else None

    def visit(value: object) -> object:
        if isinstance(value, str):
            if pattern is not None:
                value = pattern.sub(lambda match: replacements[match.group()], value)
            value = _RESIDENT_NUMBER.sub(r"\g<1>-*******", value)
            return _RECEIPT_NUMBER.sub(r"\g<1>***\g<2>", value)
        if isinstance(value, BaseModel):
            return visit(value.model_dump())
        if isinstance(value, dict):
            return {key: visit(item) for key, item in value.items()}
        if isinstance(value, list):
            return [visit(item) for item in value]
        if isinstance(value, tuple):
            return tuple(visit(item) for item in value)
        return value

    return visit(obj)
