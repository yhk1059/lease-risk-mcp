import pytest

from core.models import ContractTerms, Result
from intake.contract import parse_contract, split_input
from intake.registry import fill_from_registry, parse_registry
from ledger.builder import build_ledger, refs_for
from rules import hug
from rules.base import RuleOut


def _read_input(text):
    parts = split_input(text)
    assert isinstance(parts, tuple)
    contract, registry = parts
    terms = parse_contract(contract)
    assert isinstance(terms, ContractTerms)
    reg = parse_registry(registry)
    terms = fill_from_registry(terms, reg)
    assert isinstance(terms, ContractTerms)
    return terms, reg


def _run(terms, reg):
    price = hug.house_price(terms)
    senior = hug.senior_sum(reg)
    h1 = hug.rule_h1(terms, reg, price, senior)
    return (
        price, senior, h1, hug.rule_h2(terms, reg, price, senior),
        hug.rule_h3(terms), hug.rule_h4(reg),
        hug.ref_band(terms, price, senior), hug.deposit_adjustment(h1, reg, terms),
    )


@pytest.mark.parametrize(
    ("scenario", "expected_results", "expected_values"),
    [
        ("S1", ("통과", "통과", "통과", "통과"), {
            "price.hug": 280_000_000, "H1.threshold": 252_000_000, "ref.band": 715,
        }),
        ("S2", ("위험", "통과", "통과", "통과"), {
            "price.hug": 210_000_000, "H1.threshold": 189_000_000,
            "H1.total": 210_000_000, "H1.limit": 129_000_000,
            "H1.adjustment": 21_000_000, "H2.threshold": 126_000_000,
            "senior.total": 60_000_000,
        }),
        ("S3", ("통과", "통과", "통과", "위험"), {}),
        ("S5", ("통과", "통과", "통과", "통과"), {"senior.total": 0}),
        ("S9", ("판정 불가", "판정 불가", "통과", "통과"), {}),
        ("S10", ("통과", "통과", "통과", "통과"), {"H3.converted": 292_307_692}),
    ],
)
def test_scenario(load_input, scenario, expected_results, expected_values):
    terms, reg = _read_input(load_input(scenario))
    outputs = _run(terms, reg)
    assert all(isinstance(out, RuleOut) for out in outputs)
    assert all(out.finding is None for out in (*outputs[:2], *outputs[6:]))
    assert [out.finding.result.value for out in outputs[2:6]] == list(expected_results)
    assert outputs == _run(terms, reg) == _run(terms, reg)

    entries = [entry for out in outputs for entry in out.entries]
    _, mapping = build_ledger(entries)
    for out in outputs[2:6]:
        assert refs_for(out.finding.ledger_refs, mapping)
        assert out.finding.ask_hints
        assert out.finding.criteria_refs
    by_key = {entry.key: entry for entry in entries}
    assert {key: by_key[key].value for key in expected_values} == expected_values
    assert ("H1.adjustment" in by_key) == (scenario == "S2")
    if scenario == "S1":
        assert by_key["ref.band"].item == "참고 구간 · 80% 이하"
        assert by_key["ref.band"].unit == "천분율"
    elif scenario == "S2":
        assert by_key["price.hug"].criteria_refs == ("PRICE_PUBLIC_140",)
        assert by_key["senior.total"].input_keys == ("senior.row.을구.1",)
        assert by_key["H1.adjustment"].input_keys == ("deposit", "H1.limit")
    elif scenario == "S3":
        source = by_key["H4.row.갑구.2"].source
        assert "갑구 2" in source
        assert "2025년8월1일" in source
        assert reg.rows[1].raw in source
    elif scenario == "S5":
        excluded = by_key["senior.row.을구.1"]
        assert excluded.value is None
        assert excluded.formula == "제외됨"
        assert "을구 2" in excluded.source
        assert "1번근저당권설정등기말소" in excluded.source
        assert by_key["senior.total"].input_keys == ()


@pytest.mark.parametrize(("extra_won", "result"), [(0, Result.PASS), (1, Result.RISK)])
def test_h1_at_boundary(load_input, extra_won, result):
    terms, reg = _read_input(load_input("S2"))
    terms = terms.model_copy(update={"deposit": 129_000_000 + extra_won})
    h1 = _run(terms, reg)[2]
    assert h1.finding.result == result


@pytest.mark.parametrize(
    ("deposit", "result"),
    [
        (500_000_000, Result.PASS),
        (500_000_001, Result.UNDETERMINED),
        (700_000_000, Result.UNDETERMINED),
        (700_000_001, Result.RISK),
    ],
)
def test_h3_without_verified_region_criterion(load_input, deposit, result):
    terms, _ = _read_input(load_input("S1"))
    out = hug.rule_h3(terms.model_copy(update={"deposit": deposit}))
    assert out.finding.result == result


@pytest.mark.parametrize(
    ("replacement", "reason"),
    [
        ("", "계약 조건에 주택가격 없음"),
        ("주택가격: 매매가 2억\n", "이 주택 유형·가격 근거의 산정 기준 출처 미확인"),
    ],
)
def test_unavailable_price(load_input, replacement, reason):
    terms, reg = _read_input(load_input("S1").replace("주택가격: 공동주택가격 2억\n", replacement))
    price, _, h1, h2, _, _, band, adjustment = _run(terms, reg)
    missing, = price.entries
    assert (missing.key, missing.value, missing.formula) == ("price.missing", None, reason)
    assert h1.finding.result == h2.finding.result == Result.UNDETERMINED
    assert not band.entries
    assert not adjustment.entries


def test_adjustment_when_limit_is_zero(load_input):
    text = load_input("S2").replace("금60,000,000원", "금189,000,000원")
    terms, reg = _read_input(text)
    adjustment, = _run(terms, reg)[-1].entries
    assert adjustment.value is None
    assert "보증금 조정만으로는 H1을 맞출 수 없음" in adjustment.formula


def test_active_right_without_amount_prevents_pass(load_input):
    text = load_input("S2").replace("채권최고액 금60,000,000원", "채권최고액")
    terms, reg = _read_input(text)
    _, senior, h1, h2, _, _, band, adjustment = _run(terms, reg)
    assert next(entry.value for entry in senior.entries if entry.key == "senior.total") is None
    assert h1.finding.result == h2.finding.result == Result.UNDETERMINED
    assert not band.entries
    assert not adjustment.entries


def test_senior_sum_includes_lease_rights_in_known_subtotal(load_input):
    text = load_input("S2").replace(
        "-- 이 하 여 백 --",
        "2 전세권설정 2025년1월1일 전세금 금20,000,000원\n"
        "3 주택임차권등기 2025년2월1일 임차보증금 금10,000,000원\n-- 이 하 여 백 --",
    )
    _, reg = _read_input(text)
    entries = {entry.key: entry for entry in hug.senior_sum(reg).entries}
    assert entries["senior.total"].value is None
    subtotal = entries["senior.known"]
    assert subtotal.value == 90_000_000
    assert subtotal.input_keys == ("senior.row.을구.1", "senior.row.을구.2", "senior.row.을구.3")


def test_incomplete_section_keeps_known_risk(load_input):
    text = load_input("S2").replace(
        "1 근저당권설정 2021년5월10일", "해석할 수 없는 줄\n1 근저당권설정 2021년5월10일",
        1,
    ).replace("금60,000,000원", "금190,000,000원")
    terms, reg = _read_input(text)
    _, _, h1, h2, _, _, band, adjustment = _run(terms, reg)
    assert h1.finding.result == h2.finding.result == Result.RISK
    assert not band.entries
    assert not adjustment.entries


def test_h4_excludes_cancelled_row_and_reports_missing_section(load_input):
    text = load_input("S3").replace(
        "【 을 구 】", "3 2번가압류등기말소 2025년9월1일 제30002호\n【 을 구 】",
    )
    _, reg = _read_input(text)
    assert hug.rule_h4(reg).finding.result == Result.PASS
    _, reg = _read_input(text.replace("【 갑 구 】", "가상 구 제목"))
    assert hug.rule_h4(reg).finding.result == Result.UNDETERMINED


def test_unverified_criterion_prevents_pass(load_input, monkeypatch):
    terms, reg = _read_input(load_input("S1"))
    get_criterion = hug.get

    def get_unverified(criterion_id):
        criterion = get_criterion(criterion_id)
        if criterion_id == "HUG_JEONSE_RATIO":
            return criterion.model_copy(update={"verified": False})
        return criterion

    monkeypatch.setattr(hug, "get", get_unverified)
    assert _run(terms, reg)[2].finding.result == Result.UNDETERMINED


@pytest.mark.parametrize(
    ("deposit", "cites_region"),
    [(200_000_000, False), (600_000_000, True), (800_000_000, False)],
)
def test_h3_cites_region_criterion_only_when_region_decides(load_input, deposit, cites_region):
    terms, _ = _read_input(load_input("S1"))
    out = hug.rule_h3(terms.model_copy(update={"deposit": deposit}))
    assert ("METRO_REGION" in out.finding.criteria_refs) is cites_region


@pytest.mark.parametrize(
    ("extra_won", "band"),
    [(0, "참고 구간 · 70% 이하"), (1, "참고 구간 · 80% 이하")],
)
def test_ref_band_compares_exact_ratio(load_input, extra_won, band):
    terms, reg = _read_input(load_input("S1"))
    price, senior = hug.house_price(terms), hug.senior_sum(reg)
    price_won = next(entry.value for entry in price.entries if entry.key == "price.hug")
    terms = terms.model_copy(update={"deposit": price_won * 7 // 10 + extra_won})
    (entry,) = [e for e in hug.ref_band(terms, price, senior).entries if e.key == "ref.band"]
    assert entry.item == band
