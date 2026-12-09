from datetime import date
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator


class Result(str, Enum):
    RISK = "위험"
    PASS = "통과"
    NEEDS_CHECK = "확인 필요"
    UNDETERMINED = "판정 불가"


class SectionState(str, Enum):
    COMPLETE = "확인 완료"
    EXPLICITLY_EMPTY = "권리 없음 명시"
    INCOMPLETE = "누락·해석 불가"


class _FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True)


class FormatError(_FrozenModel):
    line: int
    message: str


class ContractTerms(_FrozenModel):
    deposit: int
    monthly_rent: int = 0
    landlord: str | None = None
    landlord_masked: bool = Field(default=False, validate_default=True)
    balance_date: date | None = None
    house_type: str | None = None
    region: str | None = None
    price_basis: str | None = None
    price_amount: int | None = None
    field_lines: dict[str, int]

    @field_validator("landlord_masked")
    @classmethod
    def derive_landlord_masked(cls, _value: bool, info: ValidationInfo) -> bool:
        name = info.data.get("landlord") or ""
        return any(marker in name for marker in "O○*")


class RegistryRow(_FrozenModel):
    section: Literal["갑구", "을구"]
    rank: str
    purpose: str
    receipt_date: date | None = None
    receipt_no: str | None = None
    amount: int | None = None
    holder: str | None = None
    raw: str
    line_start: int
    cancelled_by: str | None = None


class Registry(_FrozenModel):
    address: str | None = None
    building_usage: str | None = None
    owner: str | None = None
    viewed_at: str | None = None
    sections: dict[str, SectionState]
    rows: list[RegistryRow]
    unread_lines: list[tuple[int, str]]


class LedgerLine(_FrozenModel):
    ref: str
    item: str
    formula: str
    value: int | None
    unit: str
    input_refs: tuple[str, ...]
    criteria_refs: tuple[str, ...]
    source: str


class Finding(_FrozenModel):
    id: str
    rule: str
    result: Result
    title: str
    ledger_refs: tuple[str, ...]
    ask_hints: tuple[str, ...]
    criteria_refs: tuple[str, ...]


class RequestRow(_FrozenModel):
    id: str
    group: Literal["이 집의 등기부 때문에", "모든 집 공통"]
    when: Literal["계약 전", "계약 시", "잔금 전"]
    to: Literal["임대인", "중개사", "본인"]
    what: str
    finding_ids: tuple[str, ...]
    ledger_refs: tuple[str, ...]
    source_lines: tuple[str, ...]
    basis_kind: str
    basis_ref: str
    check: str


class Agreement(_FrozenModel):
    id: str
    finding_ids: tuple[str, ...]
    condition_md: str
    required_refs: tuple[str, ...]
    official_clause_id: str | None = None
    official_clause_text: str | None = None
    needs_official_check: bool = False
