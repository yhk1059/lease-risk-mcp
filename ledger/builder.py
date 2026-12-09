import re
from collections.abc import Iterable, Mapping

from pydantic import BaseModel, ConfigDict, Field

from core.models import LedgerLine


_FORMULA_KEY = re.compile(r"\{([^{}]+)\}")


class LedgerEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str
    item: str
    formula: str
    value: int | None = Field(strict=True)
    unit: str
    input_keys: tuple[str, ...]
    criteria_refs: tuple[str, ...]
    source: str


def _ref_for(key: str, mapping: Mapping[str, str]) -> str:
    try:
        return mapping[key]
    except KeyError:
        raise ValueError(f"원장에 없는 키입니다 ({key}).") from None


def refs_for(keys: Iterable[str], mapping: Mapping[str, str]) -> tuple[str, ...]:
    return tuple(_ref_for(key, mapping) for key in keys)


def build_ledger(entries: list[LedgerEntry]) -> tuple[list[LedgerLine], dict[str, str]]:
    unique: dict[str, LedgerEntry] = {}
    for entry in entries:
        if unique.setdefault(entry.key, entry) != entry:
            raise ValueError(f"같은 원장 키에 서로 다른 내용이 있습니다 ({entry.key}).")

    mapping = {key: f"L{index}" for index, key in enumerate(unique, start=1)}
    lines = [
        LedgerLine(
            ref=mapping[entry.key],
            item=entry.item,
            formula=_FORMULA_KEY.sub(lambda match: _ref_for(match[1], mapping), entry.formula),
            value=entry.value,
            unit=entry.unit,
            input_refs=refs_for(entry.input_keys, mapping),
            criteria_refs=entry.criteria_refs,
            source=entry.source,
        )
        for entry in unique.values()
    ]
    return lines, mapping
