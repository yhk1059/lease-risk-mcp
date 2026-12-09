import pytest
from pydantic import ValidationError

from core.criteria import HUG_H4_MARKERS, REF_BANDS, Criterion, all_criteria, get, price_rule


@pytest.mark.parametrize(
    ("criterion_id", "numerator", "denominator", "amount"),
    [
        ("HUG_JEONSE_RATIO", 90, 100, None),
        ("HUG_SENIOR_RATIO", 60, 100, None),
        ("HUG_CAP_METRO", None, None, 700_000_000),
        ("HUG_CAP_OTHER", None, None, 500_000_000),
        ("HUG_CONVERSION", 65, 1000, None),
        ("HUG_H4_MARKERS", None, None, None),
        ("PRICE_PUBLIC_140", 140, 100, None),
        ("PRICE_AS_IS", 1, 1, None),
        ("REF_BAND_70", 700, 1000, None),
        ("REF_BAND_80", 800, 1000, None),
    ],
)
def test_verified_values(criterion_id, numerator, denominator, amount):
    criterion = get(criterion_id)
    assert isinstance(criterion, Criterion)
    assert (criterion.numerator, criterion.denominator, criterion.amount) == (
        numerator, denominator, amount,
    )
    assert criterion.verified is True
    assert criterion.source_title == "HUG 전세보증금반환보증 상품개요"
    assert criterion.source_url == "https://www.khug.or.kr/hug/web/ig/dr/igdr000001.jsp?tabMenu=Y"
    assert criterion.viewed_on == "2026-12-09"


def test_conversion_date_and_h4_markers():
    assert get("HUG_CONVERSION").effective_from == "2026-07-01"
    assert HUG_H4_MARKERS == ("경매개시결정", "압류", "가압류", "가처분", "가등기")


@pytest.mark.parametrize(
    ("house_type", "basis", "criterion_id"),
    [
        ("연립", "공동주택가격", "PRICE_PUBLIC_140"),
        ("다세대", "공동주택가격", "PRICE_PUBLIC_140"),
        ("아파트", "공동주택가격", "PRICE_PUBLIC_140"),
        ("오피스텔", "기준시가", "PRICE_PUBLIC_140"),
        ("아파트", "KB시세", "PRICE_AS_IS"),
        ("오피스텔", "KB시세", "PRICE_AS_IS"),
        ("아파트", "감정평가", "PRICE_AS_IS"),
        ("연립", "감정평가", "PRICE_AS_IS"),
        ("다세대", "감정평가", "PRICE_AS_IS"),
        ("오피스텔", "감정평가", "PRICE_AS_IS"),
    ],
)
def test_price_rule(house_type, basis, criterion_id):
    assert price_rule(house_type, basis) is get(criterion_id)
    assert (house_type, basis) in get(criterion_id).targets


@pytest.mark.parametrize(
    ("house_type", "basis"),
    [
        ("아파트", "매매가"),
        ("오피스텔", "공동주택가격"),
        ("다세대", "KB시세"),
        ("단독", "감정평가"),
        ("가상 주택", "공동주택가격"),
        ("아파트", None),
        (None, "감정평가"),
    ],
)
def test_price_rule_without_supported_pair(house_type, basis):
    assert price_rule(house_type, basis) is None


@pytest.mark.parametrize("criterion_id", ["METRO_REGION", "P1_PRIORITY_REPAYMENT"])
def test_unverified_values_are_empty(criterion_id):
    criterion = get(criterion_id)
    assert criterion.verified is False
    assert (criterion.numerator, criterion.denominator, criterion.amount) == (None, None, None)
    assert criterion.targets == ()


def test_reference_bands():
    assert REF_BANDS == (get("REF_BAND_70"), get("REF_BAND_80"))
    assert all("참고" in band.description and band.research_ref == "1-3" for band in REF_BANDS)


def test_fixed_order_and_frozen_criterion():
    assert tuple(criterion.id for criterion in all_criteria()) == (
        "HUG_JEONSE_RATIO", "HUG_SENIOR_RATIO", "HUG_CAP_METRO", "HUG_CAP_OTHER",
        "HUG_CONVERSION", "HUG_H4_MARKERS", "PRICE_PUBLIC_140", "PRICE_AS_IS",
        "REF_BAND_70", "REF_BAND_80", "METRO_REGION", "P1_PRIORITY_REPAYMENT",
        "MOLIT_CHECKLIST",
    )
    assert isinstance(all_criteria(), tuple)
    with pytest.raises(ValidationError, match="frozen_instance"):
        get("HUG_JEONSE_RATIO").numerator = 1
    with pytest.raises(KeyError):
        get("UNKNOWN")
