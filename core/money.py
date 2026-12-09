import re


_NUMBER = re.compile(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)")
_EOK = 100_000_000
_MAN = 10_000


def _parse_number(text: str) -> int:
    if not _NUMBER.fullmatch(text):
        raise ValueError("금액의 숫자 표기가 올바르지 않습니다.")
    return int(text.replace(",", ""))


def parse_amount(text: str) -> int:
    amount = "".join(text.split())
    has_won = amount.endswith("원")
    amount = amount.removesuffix("원")
    if amount.startswith("금") and has_won:
        return _parse_number(amount[1:])
    if _NUMBER.fullmatch(amount):
        return _parse_number(amount)

    eok, has_eok, rest = amount.partition("억")
    total = _parse_number(eok) * _EOK if has_eok else 0
    if not has_eok:
        rest = amount

    # 억 뒤의 천은 만이 생략된 표기로 읽는다.
    if has_eok and "만" not in rest and rest.endswith("천"):
        rest += "만"

    man, has_man, won = rest.partition("만")
    if has_man:
        if man.endswith("천"):
            thousands = _parse_number(man.removesuffix("천"))
            total += thousands * 1_000 * _MAN
        else:
            total += _parse_number(man) * _MAN
    else:
        won = rest

    if not (has_eok or has_man) or (won and not has_won):
        raise ValueError("금액의 단위 표기가 올바르지 않습니다.")
    if won:
        total += _parse_number(won)
    return total


def format_korean(won: int) -> str:
    eok, rest = divmod(abs(won), _EOK)
    man, remainder = divmod(rest, _MAN)

    parts = []
    if eok:
        parts.append(f"{eok}억")
    if man:
        parts.append(f"{man:,}만")
    parts.append(format_won(remainder) if remainder or not parts else "원")

    sign = "-" if won < 0 else ""
    return sign + " ".join(parts)


def format_won(won: int) -> str:
    return f"{won:,}원"


def format_permille(p: int) -> str:
    whole, tenth = divmod(abs(p), 10)
    sign = "-" if p < 0 else ""
    fraction = f".{tenth}" if tenth else ""
    return f"{sign}{whole}{fraction}%"
