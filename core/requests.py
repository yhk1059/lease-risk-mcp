from dataclasses import dataclass
from typing import Literal

from core.models import Result


@dataclass(frozen=True)
class RequestTemplate:
    rule: str
    results: tuple[Result, ...]
    group: Literal["이 집의 등기부 때문에", "모든 집 공통"]
    when: Literal["계약 전", "계약 시", "잔금 전"]
    to: Literal["임대인", "중개사", "본인"]
    what: str
    basis_kind: str
    basis_ref: str
    check: str
    source_note: str
    related_rules: tuple[str, ...] = ()


_HOUSE = "이 집의 등기부 때문에"
_COMMON = "모든 집 공통"
_MOLIT = "국토부 안심계약 3·3·3 체크리스트"
_HUG = "HUG 전세보증금반환보증 상품개요"
_RISK = (Result.RISK,)
_CHECK = (Result.NEEDS_CHECK,)
_UNDETERMINED = (Result.UNDETERMINED,)

H1_WITHOUT_MORTGAGE = RequestTemplate(
    "H1", _RISK, _HOUSE, "계약 전", "임대인",
    "보증금 조정 협의", "당사자 합의", "특약",
    "보증금 조정이나 남아 있는 선순위채권 정리로 H1 산식을 맞출 수 있는지 확인",
    "1-2·6-5",
)


def object_particle(word: str) -> str:
    """한글 단어 끝 글자의 받침으로 목적격 조사 을/를을 고른다."""
    last = word.rstrip()[-1]
    if not "가" <= last <= "힣":
        return "를"
    return "을" if (ord(last) - ord("가")) % 28 else "를"


def _supplement(rule: str, what: str, check: str, source_note: str) -> RequestTemplate:
    return RequestTemplate(
        rule, _UNDETERMINED, _HOUSE, "계약 전", "본인", what,
        "근거 확인 필요", "", check, source_note,
    )


# H1·H2를 판정하지 못한 원인. 두 판정의 보완 요청은 한 행으로 묶는다.
SENIOR_GAPS = {
    "price": ("계약 조건에 주택가격이 없어요", "주택가격", "주택가격 근거(KB시세·공동주택가격 등)와 금액"),
    "eulgu": ("을구를 다 읽지 못했어요", "을구 전체", "말소사항 포함 등기부의 을구와 권리 금액"),
    "amendment": ("을구 권리에 변경 기재가 있어요", "변경 후 권리 금액", "변경 등기를 반영한 을구 권리 금액"),
    "unruled": ("을구에 규칙이 다루지 않는 권리가 있어요", "을구 권리 내용", "규칙이 다루지 않는 을구 권리의 내용과 금액"),
    "tenancy": ("을구에 임차권등기가 있어요", "임차권등기 보증금", "임차권등기의 보증금 반환·말소 여부"),
}


def senior_gap_request(rule: str, causes: tuple[str, ...]) -> RequestTemplate:
    supplement = [SENIOR_GAPS[cause] for cause in causes if cause in ("price", "eulgu")]
    confirm = [SENIOR_GAPS[cause] for cause in causes if cause in ("amendment", "unruled", "tenancy")]
    what, check = [], []
    if supplement:
        labels = "과 ".join(label for _, label, _ in supplement)
        inputs = " · ".join(item for _, _, item in supplement)
        what.append(f"{labels}{object_particle(labels)} 넣어 다시 점검")
        check.append(f"{inputs}{object_particle(inputs)} 넣어 다시 점검")
    if confirm:
        labels = " · ".join(label for _, label, _ in confirm)
        items = " · ".join(item for _, _, item in confirm)
        what.append(f"{labels} 확인")
        check.append(f"{items}{object_particle(items)} 임대인·중개사에게 확인")
    return _supplement(rule, " · ".join(what), " · ".join(check), "1-2")


# 갑구에 신탁이 있으면 등기부 소유자는 수탁자라 신분증 확인 대신 계약 권한을 묻는다.
O1_CHECK_WITH_TRUST = RequestTemplate(
    "O1", _CHECK, _HOUSE, "계약 전", "임대인",
    "계약 상대와 수탁자의 관계·계약 권한 서류", "공식 권고", _MOLIT,
    "등기부 소유자(수탁자)와 계약 상대의 대리 여부·권한 범위 확인", "1-1·1-5",
)

REQUEST_TEMPLATES = (
    RequestTemplate(
        "H1", _RISK, _HOUSE, "계약 전", "임대인",
        "을구 근저당의 잔금일 상환·말소 계획", "당사자 합의", "특약",
        "상환과 말소 일정, 잔금일 등기부에 말소가 반영됐는지 확인", "1-2·6-5",
    ),
    RequestTemplate(
        "H2", _RISK, _HOUSE, "계약 전", "임대인",
        "선순위채권 정리 계획", "당사자 합의", "특약",
        "정리 대상과 일정, 잔금일 등기부의 권리관계 확인", "1-2·6-5",
    ),
    RequestTemplate(
        "H3", _RISK, _HOUSE, "계약 전", "본인",
        "환산 보증금과 계약 조건 확인", "공식 권고", _HUG,
        "보증금·월세와 주택 소재 지역에 적용되는 보증 한도 확인", "1-2·6-3",
    ),
    _supplement("H3", "환산 보증금의 적용 기준 확인", "주택 소재 지역과 그 지역에 적용되는 한도 확인", "1-2·6-3"),
    RequestTemplate(
        "H4", _RISK, _HOUSE, "계약 전", "임대인",
        "가압류 등 권리침해 기재의 해제 여부와 증빙", "당사자 합의", "특약",
        "해제 대상과 일정, 잔금일 등기부에 해제가 반영됐는지 확인", "1-2·6-5",
    ),
    _supplement("H4", "갑구 입력 보완", "갑구 원문에서 권리침해 기재 확인", "1-2"),
    RequestTemplate(
        "T1", _CHECK, _HOUSE, "계약 전", "임대인",
        "신탁원부와 수탁자의 임대 동의", "공식 권고", _MOLIT,
        "수탁자와 임대 권한, 동의가 적용되는 호실과 계약 조건 확인", "1-1·1-5",
    ),
    _supplement("T1", "갑구 입력 보완", "갑구 원문에서 신탁 기재 확인", "1-5"),
    RequestTemplate(
        "O1", _RISK, _HOUSE, "계약 전", "임대인",
        "등기부 소유자와 계약 상대가 다른 이유와 계약 권한", "공식 권고", _MOLIT,
        "등기부 소유자 본인과 계약 상대의 대리 여부·권한 범위 확인", "1-1",
    ),
    RequestTemplate(
        "O1", _CHECK, _HOUSE, "계약 시", "임대인",
        "신분증으로 소유자 본인 확인", "공식 권고", _MOLIT,
        "신분증 진위와 등기부 소유자 이름 일치 여부 확인", "1-1",
    ),
    _supplement("O1", "갑구·임대인 입력 보완", "갑구 소유자와 계약서에 적힌 임대인 이름 확인", "1-1"),
    RequestTemplate(
        "O2", _CHECK, _HOUSE, "계약 전", "임대인",
        "공유자 지분 과반의 임대 동의서와 계약 상대의 위임장", "법령 요건", "민법 제265조",
        "공유자별 지분과 동의한 지분의 합이 절반을 넘는지, 대리 서명이면 위임 범위 확인",
        "등기부 신호 2",
    ),
    RequestTemplate(
        "L1", _CHECK, _HOUSE, "계약 전", "중개사",
        "임차권등기의 보증금 반환·말소 여부와 겹치는 임차 부분 설명",
        "법정 의무", "공인중개사법 제25조",
        "보증금 반환과 말소 완료 여부, 이 등기 뒤 임차인은 소액임차인 최우선변제를 받지 못함(주택임대차보호법 제3조의3) 확인",
        "등기부 신호 1",
    ),
    RequestTemplate(
        "U1", _CHECK, _HOUSE, "계약 전", "중개사",
        "규칙이 다루지 않는 등기 기재의 현재 효력과 계약 영향 설명",
        "법정 의무", "공인중개사법 제25조",
        "해당 기재가 말소 예정인지, 보증금 반환과 계약 권한에 영향을 주는지 확인", "6-2",
    ),
    RequestTemplate(
        "C1", _CHECK, _COMMON, "계약 전", "임대인",
        "확정일자 부여현황 정보 제공 요청과 미납 국세·지방세 열람 동의",
        "법이 정한 동의 경로", "주택임대차보호법 제3조의6 제4항·제3조의7 단서",
        "확정일자·차임·보증금과 국세·지방세 미납 여부 확인", "6-1", related_rules=("C3",),
    ),
    RequestTemplate(
        "C1", _CHECK, _COMMON, "계약 시", "임대인",
        "확정일자 부여 정보와 국세·지방세 납세증명서 제시",
        "법정 의무", "주택임대차보호법 제3조의7",
        "계약 체결 때 확정일자·차임·보증금 정보와 국세·지방세 납세 여부 확인", "6-1",
        related_rules=("C3",),
    ),
    RequestTemplate(
        "C1", _CHECK, _COMMON, "계약 시", "중개사",
        "권리관계 확인·설명과 근거자료", "법정 의무", "공인중개사법 제25조",
        "중개가 완성되기 전에 선순위 권리관계와 설명의 근거가 되는 자료 확인",
        "6-2", related_rules=("C2", "C3"),
    ),
    RequestTemplate(
        "C2", _CHECK, _COMMON, "계약 전", "임대인",
        "전입세대확인서", "공식 권고", _MOLIT,
        "계약 대상 주택의 기존 전입세대 확인", "1-1·6-2",
    ),
    RequestTemplate(
        "C4", _CHECK, _COMMON, "계약 전", "중개사",
        "위반건축물 여부", "공식 권고", _MOLIT,
        "건축물대장의 위반건축물 표시 확인", "1-1",
    ),
    RequestTemplate(
        "P1", _CHECK, _COMMON, "계약 전", "본인",
        "최우선변제 대상 여부 확인", "근거 확인 필요", "",
        "지역·보증금과 선순위 담보물권 설정일에 적용되는 기준 확인", "1-4",
    ),
    RequestTemplate(
        "D1", _CHECK, _COMMON, "잔금 전", "본인",
        "등기부 다시 떼서 바뀐 것 확인", "공식 권고", _MOLIT,
        "갑구·을구의 소유권과 담보권 등 권리관계가 바뀌었는지 확인", "1-1",
    ),
)
