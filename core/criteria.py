from pydantic import BaseModel, ConfigDict, Field


class Criterion(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    description: str
    numerator: int | None = Field(default=None, strict=True)
    denominator: int | None = Field(default=None, strict=True)
    amount: int | None = Field(default=None, strict=True)
    unit: str = ""
    targets: tuple[tuple[str, str], ...] = ()
    source_title: str | None = None
    source_url: str | None = None
    viewed_on: str | None = None
    effective_from: str | None = None
    verified: bool
    research_ref: str


_HUG_SOURCE = {
    "source_title": "HUG 전세보증금반환보증 상품개요",
    "source_url": "https://www.khug.or.kr/hug/web/ig/dr/igdr000001.jsp?tabMenu=Y",
    "viewed_on": "2026-12-09",
    "verified": True,
}

# 리서치 1-2·6-3절의 권리침해 항목에 대응하는 프로젝트 등기목적 낱말.
HUG_H4_MARKERS = ("경매개시결정", "압류", "가압류", "가처분", "가등기")

REF_BANDS = (
    # 리서치 1-3절
    Criterion(
        id="REF_BAND_70",
        description="참고: HUG 보증료율 부채비율 첫 번째 경계",
        numerator=700,
        denominator=1000,
        unit="천분율",
        research_ref="1-3",
        **_HUG_SOURCE,
    ),
    # 리서치 1-3절
    Criterion(
        id="REF_BAND_80",
        description="참고: HUG 보증료율 부채비율 두 번째 경계",
        numerator=800,
        denominator=1000,
        unit="천분율",
        research_ref="1-3",
        **_HUG_SOURCE,
    ),
)

_CRITERIA = (
    # 리서치 1-2·6-3절
    Criterion(
        id="HUG_JEONSE_RATIO",
        description="보증금과 선순위채권 합계에 적용하는 주택가격 대비 상한 비율",
        numerator=90,
        denominator=100,
        unit="퍼센트",
        research_ref="1-2·6-3",
        **_HUG_SOURCE,
    ),
    # 리서치 1-2·6-3절
    Criterion(
        id="HUG_SENIOR_RATIO",
        description="선순위채권의 주택가격 대비 상한 비율",
        numerator=60,
        denominator=100,
        unit="퍼센트",
        research_ref="1-2·6-3",
        **_HUG_SOURCE,
    ),
    # 리서치 1-2절
    Criterion(
        id="HUG_CAP_METRO",
        description="수도권 보증금 상한",
        amount=700_000_000,
        unit="원",
        research_ref="1-2",
        **_HUG_SOURCE,
    ),
    # 리서치 1-2절
    Criterion(
        id="HUG_CAP_OTHER",
        description="수도권 밖 보증금 상한",
        amount=500_000_000,
        unit="원",
        research_ref="1-2",
        **_HUG_SOURCE,
    ),
    # 리서치 1-2·6-3절
    Criterion(
        id="HUG_CONVERSION",
        description="신규 보증 신청 건에 적용하는 전월세전환율",
        numerator=65,
        denominator=1000,
        unit="천분율",
        effective_from="2026-07-01",
        research_ref="1-2·6-3",
        **_HUG_SOURCE,
    ),
    # 리서치 1-2·6-3절
    Criterion(
        id="HUG_H4_MARKERS",
        description="갑구 권리침해 기재 확인",
        research_ref="1-2·6-3",
        **_HUG_SOURCE,
    ),
    # 리서치 6-3절
    Criterion(
        id="PRICE_PUBLIC_140",
        description="공동주택가격 또는 오피스텔 기준시가에 적용하는 주택가격 배율",
        numerator=140,
        denominator=100,
        unit="배율",
        targets=(
            ("연립", "공동주택가격"),
            ("다세대", "공동주택가격"),
            ("아파트", "공동주택가격"),
            ("오피스텔", "기준시가"),
        ),
        research_ref="6-3",
        **_HUG_SOURCE,
    ),
    # 리서치 6-3절
    Criterion(
        id="PRICE_AS_IS",
        description="KB시세(오피스텔은 하위평균가) 또는 감정평가액을 그대로 적용",
        numerator=1,
        denominator=1,
        unit="배율",
        targets=(
            ("아파트", "KB시세"),
            ("오피스텔", "KB시세"),
            ("아파트", "감정평가"),
            ("연립", "감정평가"),
            ("다세대", "감정평가"),
            ("오피스텔", "감정평가"),
        ),
        research_ref="6-3",
        **_HUG_SOURCE,
    ),
    *REF_BANDS,
    # 리서치 1-2절은 상한만 제시하며 수도권 범위의 출처는 미확인.
    Criterion(
        id="METRO_REGION",
        description="수도권 범위의 공식 출처 미확인",
        verified=False,
        research_ref="1-2",
    ),
    # 리서치 1-4절의 확인 자료는 종전 기준이며 현행 시행령 원문은 미확인.
    Criterion(
        id="P1_PRIORITY_REPAYMENT",
        description="최우선변제의 현행 금액과 지역 구분 미확인",
        source_title="찾기쉬운생활법령(종전 기준 참고)",
        source_url="https://www.easylaw.go.kr/CSA/template/hwp/csm/629/5-2-2-10/parsed/content.view.html",
        verified=False,
        research_ref="1-4",
    ),
    Criterion(
        id="MOLIT_CHECKLIST",
        description="전세계약 단계별 권리관계·계약 상대·서류 확인",
        source_title="국토교통부 안심계약 3·3·3법칙 체크리스트",
        source_url="https://www.molit.go.kr/USR/NEWS/m_71/dtl.jsp?id=95091157",
        viewed_on="2026-12-09",
        verified=True,
        research_ref="1-1·6-4",
    ),
)
_CRITERIA_BY_ID = {criterion.id: criterion for criterion in _CRITERIA}


def get(id: str) -> Criterion:
    return _CRITERIA_BY_ID[id]


def price_rule(house_type: str | None, basis: str | None) -> Criterion | None:
    for criterion in _CRITERIA:
        if criterion.verified and (house_type, basis) in criterion.targets:
            return criterion
    return None


def all_criteria() -> tuple[Criterion, ...]:
    return _CRITERIA
