from dataclasses import dataclass


@dataclass(frozen=True)
class CardTemplate:
    title: str
    evidence: str
    action: str


RISK_CARDS = {
    "H1": CardTemplate(
        "보증금과 빚이 보증 기준을 넘어요",
        "보증금 {deposit} + {senior_label} {senior.total} = {H1.total} > 기준 {H1.threshold}",
        "잔금일까지 근저당 말소 협의",
    ),
    "H2": CardTemplate(
        "먼저 갚아야 할 빚이 보증보험 기준을 넘어요",
        "{senior_label} {senior.total} > 기준 {H2.threshold}",
        "선순위채권 정리 대상과 일정 확인",
    ),
    "H3": CardTemplate(
        "월세를 반영한 보증금이 보증보험 한도를 넘어요",
        "환산 보증금 {H3.converted} > 수도권 상한 {H3.cap.metro}",
        "보증금·월세와 적용되는 지역 한도 확인",
    ),
    "H4": CardTemplate(
        "갑구에 권리침해 기재가 있어요",
        "갑구에 남아 있는 권리침해 기재 ({restrictions})",
        "잔금일까지 권리침해 해제 여부와 증빙 확인",
    ),
    "O1": CardTemplate(
        "계약 상대가 등기부상 주인이 아니에요",
        "소유자 {owner} · 임대인 {landlord}",
        "등기부 소유자와 계약 상대의 계약 권한 서류 확인",
    ),
}

TRUST_OWNER_CARD = CardTemplate(
    RISK_CARDS["O1"].title,
    RISK_CARDS["O1"].evidence + " · 갑구 신탁",
    "신탁원부·수탁자의 임대 동의서·계약 권한 서류 확인",
)

H1_ACTION_WITHOUT_MORTGAGE = "H1 산식상 한도와 계약 조건 확인"
H1_ADJUSTMENT_ACTION = (
    "보증금을 {H1.adjustment} 낮추는 협의 (H1만 본 가정) · 다른 판정은 그대로"
)

# 이 집의 등기부에서 나온 확인 필요 판정만 카드로 보여 준다 (모든 집 공통 C·D1·P1은 제외).
CHECK_CARDS = {
    "T1": CardTemplate(
        "갑구에 신탁이 있어 등기부상 주인이 수탁자예요",
        "갑구 신탁 · 소유자 {owner}",
        "신탁원부와 수탁자의 임대 동의서 확인",
    ),
    "O1": CardTemplate(
        "계약서의 임대인 이름을 대조하지 못했어요",
        "소유자 {owner} · 임대인 {landlord}",
        "임대인 칸에 계약서의 이름을 넣어 다시 점검",
    ),
    "O2": CardTemplate(
        "집주인이 여러 명이에요(공유)",
        "{entries}",
        "임대인에게 공유자 과반 동의서 받기",
    ),
    "L1": CardTemplate(
        "을구에 임차권등기가 있어요",
        "{entries}",
        "중개사에게 반환·말소 여부 확인",
    ),
    "U1": CardTemplate(
        "규칙이 다루지 않는 등기 기재가 있어요",
        "{entries}",
        "중개사에게 현재 효력과 계약 영향 확인",
    ),
}

SENIOR_GAP_TITLE = "보증금과 빚을 보증 기준에 대조하지 못했어요"

# 판정 불가 사유는 판정에서, 보완할 내용은 요청표에서 가져온다.
UNDETERMINED_TITLES = {
    "H1": "보증금과 빚의 합계를 기준에 대조하지 못했어요",
    "H2": "선순위채권을 기준에 대조하지 못했어요",
    "H3": "월세를 반영한 보증금의 기준을 확인하지 못했어요",
    "H4": "갑구의 권리침해 여부를 확인하지 못했어요",
    "T1": "신탁 여부를 확인하지 못했어요",
    "O1": "등기부 소유자와 계약 상대를 대조하지 못했어요",
}
