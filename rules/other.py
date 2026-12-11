from core.criteria import get
from core.models import ContractTerms, Finding, Registry, RegistryRow, Result, SectionState
from core.purposes import (
    is_cancellation, is_known_eulgu, is_known_gapgu, is_restoration, is_senior_base,
    is_tenancy_registration,
)
from ledger.builder import LedgerEntry
from rules.base import RuleOut, pass_result


_CHECKLIST = "MOLIT_CHECKLIST"
_COMMON_CHECKS = (
    ("C1", "확정일자 부여현황", "확정일자 부여현황에서 선순위 임대차 정보를 확인해 주세요."),
    ("C2", "전입세대확인서", "전입세대확인서에서 기존 전입세대를 확인해 주세요."),
    ("C3", "국세·지방세 완납증명", "국세·지방세 납세증명서에서 체납 여부를 확인해 주세요."),
    ("C4", "위반건축물", "건축물대장에서 위반건축물 표기 여부를 확인해 주세요."),
)


def _finding(
    rule: str, result: Result, title: str, hint: str,
    *entries: LedgerEntry, criterion: str | None = _CHECKLIST,
) -> RuleOut:
    return RuleOut(
        Finding(
            id=rule, rule=rule, result=result, title=title,
            ledger_refs=tuple(entry.key for entry in entries),
            ask_hints=(hint,), criteria_refs=(criterion,) if criterion else (),
        ),
        entries,
    )


def _entry(
    key: str, item: str, source: str, *, formula: str = "—",
    criterion: str | None = _CHECKLIST,
) -> LedgerEntry:
    return LedgerEntry(
        key=key, item=item, formula=formula, value=None, unit="",
        input_keys=(), criteria_refs=(criterion,) if criterion else (), source=source,
    )


def rule_t1(reg: Registry) -> RuleOut:
    section = reg.sections.get("갑구", SectionState.INCOMPLETE)
    entries = tuple(
        _entry(f"T1.row.갑구.{row.rank}", row.purpose, f"갑구 {row.rank} · {row.raw}")
        for row in reg.rows
        if row.section == "갑구" and row.cancelled_by is None
        and not row.purpose.endswith("말소")
        and ("신탁" in row.purpose or "신탁" in row.raw)
    )
    if section == SectionState.INCOMPLETE:
        result, title = Result.UNDETERMINED, "갑구 전체를 읽지 못해 신탁 여부 확인 불가"
    elif entries:
        result, title = Result.NEEDS_CHECK, "갑구에 신탁 기재 있음"
    else:
        result = pass_result(get(_CHECKLIST), section=section)
        title = "갑구에 신탁 기재 없음" if result == Result.PASS else "신탁 확인 기준의 출처 미확인"

    if not entries:
        entries = (_entry("T1.section", "갑구 신탁 확인", "갑구", formula=section.value),)
    return _finding("T1", result, title, "신탁 여부와 신탁원부·수탁자의 임대 동의를 확인해 주세요.", *entries)


def _co_owned_rows(reg: Registry) -> tuple[RegistryRow, ...]:
    return tuple(
        row for row in reg.rows
        if row.section == "갑구" and row.cancelled_by is None
        and not is_cancellation(row.purpose) and not is_restoration(row.purpose)
        and (row.purpose.startswith(("소유권보존", "소유권이전")) or "지분" in row.purpose)
        and ("공유자" in row.raw or "지분" in row.raw)
    )


def is_co_owned(reg: Registry) -> bool:
    return bool(_co_owned_rows(reg))


def rule_o1(terms: ContractTerms, reg: Registry) -> RuleOut:
    section = reg.sections.get("갑구", SectionState.INCOMPLETE)
    landlord = (terms.landlord or "").strip()
    owner = (reg.owner or "").strip()
    criterion = get(_CHECKLIST)
    if not landlord or terms.landlord_masked:
        result, title = Result.NEEDS_CHECK, "임대인 이름 확인 필요"
    elif section == SectionState.INCOMPLETE or not owner:
        result, title = Result.UNDETERMINED, "갑구 소유자 확인 불가"
    elif not criterion.verified:
        result, title = Result.UNDETERMINED, "소유자 대조 기준의 출처 미확인"
    elif landlord == owner:
        result, title = Result.PASS, "임대인 이름이 갑구 소유자 이름과 일치"
    else:
        result, title = Result.RISK, "임대인 이름이 갑구 소유자 이름과 다름"
    if section != SectionState.INCOMPLETE and result != Result.RISK and is_co_owned(reg):
        result, title = Result.NEEDS_CHECK, "공유 주택이라 임대인 권한 확인 필요"

    owner_row = next((
        row for row in reversed(reg.rows)
        if owner and (row.holder or "").strip() == owner
        and row.section == "갑구" and row.cancelled_by is None
        and row.purpose.startswith(("소유권보존", "소유권이전"))
        and not is_cancellation(row.purpose) and not is_restoration(row.purpose)
    ), None)
    source = f"갑구 {owner_row.rank} · {owner_row.raw}" if owner_row else "갑구 소유자"
    formula = "—"
    if owner_row and owner_row.purpose.startswith("소유권이전") and owner_row.receipt_date:
        formula = f"마지막 소유권 이전 접수 {owner_row.receipt_date.isoformat()}"
    entry = _entry("O1.owner", "갑구 소유자 확인", source, formula=formula)
    return _finding("O1", result, title, "등기부 소유자와 계약 상대의 이름 및 임대 권한을 확인해 주세요.", entry)


def rule_o2(reg: Registry) -> RuleOut:
    entries = tuple(
        _entry(f"O2.row.갑구.{row.rank}", row.purpose, f"갑구 {row.rank} {row.purpose}", criterion=None)
        for row in _co_owned_rows(reg)
    )
    if not entries:
        return RuleOut(None, ())
    return _finding(
        "O2", Result.NEEDS_CHECK, "갑구 소유권이 공유",
        "공유자 지분 과반의 임대 동의와 계약 상대의 대리 권한을 확인해 주세요.",
        *entries, criterion=None,
    )


def rule_l1(reg: Registry) -> RuleOut:
    entries = []
    for row in reg.rows:
        if row.section != "을구" or row.cancelled_by is not None or not is_tenancy_registration(row.purpose):
            continue
        source = f"을구 {row.rank} · {row.raw}"
        entries.append(_entry(f"L1.row.을구.{row.rank}", row.purpose, source, criterion=None))
    if not entries:
        return RuleOut(None, ())
    return _finding(
        "L1", Result.NEEDS_CHECK, "을구에 임차권등기 있음",
        "임차권등기의 보증금 반환·말소 여부와 겹치는 임차 부분을 확인해 주세요. "
        "이 등기 뒤에 같은 주택을 임차하면 소액임차인 최우선변제를 받지 못해요.",
        *entries, criterion=None,
    )


def rule_u1(reg: Registry) -> RuleOut:
    senior_ranks = {
        row.rank for row in reg.rows
        if row.section == "을구" and "-" not in row.rank and is_senior_base(row.purpose)
    }
    entries = []
    for row in reg.rows:
        if row.cancelled_by is not None:
            continue
        if row.section == "갑구":
            known = is_known_gapgu(row.purpose, row.raw)
        else:
            base_rank, subentry, _ = row.rank.partition("-")
            known = is_known_eulgu(row.purpose) or (
                bool(subentry) and base_rank in senior_ranks and not is_restoration(row.purpose)
            )
        if not known:
            entries.append(_entry(
                f"U1.row.{row.section}.{row.rank}", row.purpose, f"{row.section} {row.rank} · {row.raw}",
            ))
    if not entries:
        return RuleOut(None, ())
    return _finding(
        "U1", Result.NEEDS_CHECK, "규칙이 다루지 않는 등기 기재 있음",
        "규칙이 다루지 않는 등기 기재의 현재 효력과 계약에 미치는 영향을 확인해 주세요.",
        *entries,
    )


def rule_d1(terms: ContractTerms, reg: Registry) -> RuleOut:
    viewed_at = reg.viewed_at or "미확인"
    balance_date = terms.balance_date.isoformat() if terms.balance_date else "미확인"
    entry = _entry(
        "D1.dates", "열람일시·잔금일",
        f"등기부 열람일시 {viewed_at} · 계약 조건 잔금일 {balance_date}",
    )
    return _finding(
        "D1", Result.NEEDS_CHECK, "잔금 전 등기부 재열람",
        "잔금 전에 등기부를 다시 열람하고 권리관계가 바뀌었는지 확인해 주세요.", entry,
    )


def rule_p1(terms: ContractTerms) -> RuleOut:
    return _finding(
        "P1", Result.NEEDS_CHECK, "최우선변제 적용 여부 확인 필요",
        "지역, 보증금, 선순위 담보물권 설정일에 적용되는 최우선변제 기준을 확인해 주세요.",
        criterion="P1_PRIORITY_REPAYMENT",
    )


def rule_c(terms: ContractTerms) -> tuple[RuleOut, ...]:
    return tuple(
        _finding(rule, Result.NEEDS_CHECK, title, hint)
        for rule, title, hint in _COMMON_CHECKS
    )
