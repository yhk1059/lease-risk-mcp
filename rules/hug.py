from core.criteria import HUG_H4_MARKERS, REF_BANDS, Criterion, get, price_rule
from core.models import ContractTerms, Finding, Registry, Result, SectionState
from core.money import format_permille, format_won
from ledger.builder import LedgerEntry
from rules.base import RuleOut, pass_result


_SENIOR_PURPOSES = ("근저당권", "전세권", "임차권", "주택임차권")
_MONTHS_IN_YEAR = 12


def _entry(
    key: str, item: str, value: int | None, *, formula: str = "—",
    inputs: tuple[str, ...] = (), criteria: tuple[str, ...] = (),
    source: str = "—", unit: str = "원",
) -> LedgerEntry:
    return LedgerEntry(
        key=key, item=item, formula=formula, value=value, unit=unit,
        input_keys=inputs, criteria_refs=criteria, source=source,
    )


def _find(
    rule: str, result: Result, title: str, keys: tuple[str, ...],
    criteria: tuple[str, ...], hint: str, *entries: LedgerEntry,
) -> RuleOut:
    return RuleOut(
        Finding(
            id=rule, rule=rule, result=result, title=title, ledger_refs=keys,
            ask_hints=(hint,), criteria_refs=criteria,
        ),
        entries,
    )


def _value(out: RuleOut, key: str) -> int | None:
    return next((entry.value for entry in out.entries if entry.key == key), None)


def _deposit(terms: ContractTerms) -> LedgerEntry:
    return _entry("deposit", "보증금", terms.deposit, source="계약 조건 보증금")


def house_price(terms: ContractTerms) -> RuleOut:
    amount = terms.price_amount
    criterion = price_rule(terms.house_type, terms.price_basis)
    if amount is None or criterion is None:
        reason = (
            "공공 API에서 주택가격을 받지 못함" if amount is None
            else "이 주택 유형·가격 근거의 산정 기준 출처 미확인"
        )
        return RuleOut(None, (
            _entry("price.missing", "주택가격 산정 불가", None, formula=reason, unit="",
                   source="계약 조건 주택가격"),
        ))

    numerator, denominator = criterion.numerator, criterion.denominator
    assert numerator is not None and denominator is not None
    return RuleOut(None, (
        _entry("price.input", "입력 주택가격", amount, source="계약 조건 주택가격"),
        _entry("price.hug", "HUG 산정 주택가격", amount * numerator // denominator,
               formula=f"{{price.input}} × {numerator} // {denominator}",
               inputs=("price.input",), criteria=(criterion.id,)),
    ))


def senior_sum(reg: Registry) -> RuleOut:
    rows = {row.rank: row for row in reg.rows if row.section == "을구"}
    entries = []
    included_keys = []
    amount = 0
    incomplete = reg.sections.get("을구", SectionState.INCOMPLETE) == SectionState.INCOMPLETE
    for row in reg.rows:
        if (row.section != "을구" or not row.purpose.startswith(_SENIOR_PURPOSES)
                or row.purpose.endswith("말소")):
            continue

        key = f"senior.row.을구.{row.rank}"
        source = f"을구 {row.rank} {row.purpose}"
        if row.cancelled_by is not None:
            cancellation = rows.get(row.cancelled_by)
            cancellation_source = f"을구 {row.cancelled_by} 말소 행"
            if cancellation is not None:
                cancellation_source += f": {cancellation.raw}"
            entries.append(_entry(
                key, "말소된 선순위 권리", None, formula="제외됨", unit="",
                source=f"{source} · {cancellation_source}",
            ))
        elif row.amount is None:
            incomplete = True
            entries.append(_entry(
                key, "선순위 권리 금액 확인 불가", None, formula="금액을 읽지 못함",
                source=source,
            ))
        else:
            entries.append(_entry(key, "선순위 권리 금액", row.amount,
                                  source=f"{source} 금{format_won(row.amount)}"))
            included_keys.append(key)
            amount += row.amount

    keys = tuple(included_keys)
    formula = " + ".join(f"{{{key}}}" for key in keys) or "해당 권리 없음"
    if incomplete:
        if keys:
            entries.append(_entry("senior.known", "확인된 선순위채권 소계", amount,
                                  formula=formula, inputs=keys, source="을구"))
        entries.append(_entry("senior.total", "선순위채권 합계", None,
                              formula="을구 또는 권리 금액 확인 필요", source="을구"))
    else:
        entries.append(_entry("senior.total", "선순위채권 합계", amount,
                              formula=formula, inputs=keys, source="을구"))
    return RuleOut(None, tuple(entries))


def _price_threshold(rule: str, price: RuleOut, criterion: Criterion) -> LedgerEntry | None:
    price_won = _value(price, "price.hug")
    if price_won is None or not criterion.verified:
        return None

    numerator, denominator = criterion.numerator, criterion.denominator
    assert numerator is not None and denominator is not None
    return _entry(
        f"{rule}.threshold", f"{rule} 기준액", price_won * numerator // denominator,
        formula=f"{{price.hug}} × {numerator} // {denominator}",
        inputs=("price.hug",), criteria=(criterion.id,),
    )


def rule_h1(terms: ContractTerms, reg: Registry, price: RuleOut, senior: RuleOut) -> RuleOut:
    criterion = get("HUG_JEONSE_RATIO")
    criteria = (criterion.id,)
    hint = "보증금과 선순위채권을 확인하고 해당 권리의 상환·말소 계획을 물어보세요."
    threshold = _price_threshold("H1", price, criterion)
    if threshold is None:
        return _find("H1", Result.UNDETERMINED, "H1 기준액을 확인할 수 없음",
                     tuple(entry.key for entry in price.entries), criteria, hint)

    senior_won = _value(senior, "senior.total")
    senior_key = "senior.total" if senior_won is not None else "senior.known"
    known_won = _value(senior, senior_key)
    if known_won is None:
        return _find("H1", Result.UNDETERMINED, "선순위채권을 확인할 수 없음",
                     (threshold.key, "senior.total"), criteria, hint, threshold)

    assert threshold.value is not None
    total = _entry(
        "H1.total", "보증금 + 선순위채권" if senior_won is not None else "보증금 + 확인된 선순위채권",
        terms.deposit + known_won, formula=f"{{deposit}} + {{{senior_key}}}",
        inputs=("deposit", senior_key),
    )
    entries = [_deposit(terms), threshold, total]
    if senior_won is not None:
        entries.append(_entry("H1.limit", "H1 산식상 한도", threshold.value - senior_won,
                              formula="{H1.threshold} − {senior.total}",
                              inputs=("H1.threshold", "senior.total"), criteria=criteria))

    section = reg.sections.get("을구", SectionState.INCOMPLETE)
    if terms.deposit + known_won > threshold.value:
        result, title = Result.RISK, "보증금과 확인된 선순위채권 합계가 H1 기준액을 넘음"
    elif senior_won is None or pass_result(criterion, section=section) != Result.PASS:
        result, title = Result.UNDETERMINED, "을구 선순위채권 전체를 확인할 수 없음"
    else:
        result, title = Result.PASS, "보증금과 선순위채권 합계가 H1 기준액 이내"

    keys = tuple(entry.key for entry in entries) + (senior_key,)
    return _find("H1", result, title, keys, criteria, hint, *entries)


def rule_h2(terms: ContractTerms, reg: Registry, price: RuleOut, senior: RuleOut) -> RuleOut:
    criterion = get("HUG_SENIOR_RATIO")
    criteria = (criterion.id,)
    hint = "을구 선순위채권 금액과 상환·말소 계획을 확인해 주세요."
    threshold = _price_threshold("H2", price, criterion)
    if threshold is None:
        return _find("H2", Result.UNDETERMINED, "H2 기준액을 확인할 수 없음",
                     tuple(entry.key for entry in price.entries), criteria, hint)

    senior_won = _value(senior, "senior.total")
    senior_key = "senior.total" if senior_won is not None else "senior.known"
    known_won = _value(senior, senior_key)
    section = reg.sections.get("을구", SectionState.INCOMPLETE)
    assert threshold.value is not None
    if known_won is not None and known_won > threshold.value:
        result, title = Result.RISK, "확인된 선순위채권이 H2 기준액을 넘음"
    elif senior_won is None or pass_result(criterion, section=section) != Result.PASS:
        result, title = Result.UNDETERMINED, "을구 선순위채권 전체를 확인할 수 없음"
    else:
        result, title = Result.PASS, "선순위채권이 H2 기준액 이내"

    keys = (threshold.key, senior_key if known_won is not None else "senior.total")
    return _find("H2", result, title, keys, criteria, hint, threshold)


def rule_h3(terms: ContractTerms) -> RuleOut:
    conversion = get("HUG_CONVERSION")
    other = get("HUG_CAP_OTHER")
    metro = get("HUG_CAP_METRO")
    region = get("METRO_REGION")
    criteria = (conversion.id, other.id, metro.id)
    hint = "환산 보증금에 적용되는 지역 상한과 계약 조건을 확인해 주세요."
    if pass_result(conversion, other, metro) != Result.PASS:
        deposit = _deposit(terms)
        return _find("H3", Result.UNDETERMINED, "환산 보증금 기준의 출처 미확인",
                     (deposit.key,), criteria, hint, deposit)

    numerator, denominator = conversion.numerator, conversion.denominator
    assert numerator is not None and denominator is not None
    assert other.amount is not None and metro.amount is not None
    converted = terms.deposit + terms.monthly_rent * _MONTHS_IN_YEAR * denominator // numerator
    entries = (
        _deposit(terms),
        _entry("monthly_rent", "월세", terms.monthly_rent, source="계약 조건 월세"),
        _entry("H3.converted", "환산 보증금", converted,
               formula=f"{{deposit}} + {{monthly_rent}} × {_MONTHS_IN_YEAR} × {denominator} // {numerator}",
               inputs=("deposit", "monthly_rent"), criteria=(conversion.id,)),
        _entry("H3.cap.other", "수도권 밖 상한", other.amount, criteria=(other.id,)),
        _entry("H3.cap.metro", "수도권 상한", metro.amount, criteria=(metro.id,)),
    )
    if converted <= other.amount:
        result, title = Result.PASS, "환산 보증금이 두 지역 상한 이내"
    elif converted > metro.amount:
        result, title = Result.RISK, "환산 보증금이 두 지역 상한을 넘음"
    else:
        result, title = Result.UNDETERMINED, "환산 보증금에 적용할 수도권 구분 기준 미확인"
        criteria = (*criteria, region.id)
    return _find("H3", result, title, tuple(entry.key for entry in entries[2:]),
                 criteria, hint, *entries)


def rule_h4(reg: Registry) -> RuleOut:
    criterion = get("HUG_H4_MARKERS")
    section = reg.sections.get("갑구", SectionState.INCOMPLETE)
    entries = tuple(
        _entry(f"H4.row.갑구.{row.rank}", row.purpose, None, unit="",
               criteria=(criterion.id,), source=f"갑구 {row.rank} · {row.raw}")
        for row in reg.rows
        if row.section == "갑구" and row.cancelled_by is None
        and not row.purpose.endswith("말소")
        and any(marker in row.purpose for marker in HUG_H4_MARKERS)
    )
    if entries and criterion.verified:
        result, title = Result.RISK, "갑구에 권리침해 기재 있음"
    else:
        result = pass_result(criterion, section=section)
        title = "갑구에 권리침해 기재 없음" if result == Result.PASS else "갑구 권리침해 확인 불가"
    if not entries:
        entries = (_entry("H4.section", "갑구 권리침해 확인", None, formula=section.value,
                          criteria=(criterion.id,), source="갑구", unit=""),)
    return _find("H4", result, title, tuple(entry.key for entry in entries),
                 (criterion.id,), "갑구 권리침해 기재와 해제 여부를 확인해 주세요.", *entries)


def ref_band(terms: ContractTerms, price: RuleOut, senior: RuleOut) -> RuleOut:
    price_won, senior_won = _value(price, "price.hug"), _value(senior, "senior.total")
    lower, upper = REF_BANDS
    if not price_won or senior_won is None or pass_result(lower, upper) != Result.PASS:
        return RuleOut(None, ())

    scale = lower.denominator
    assert scale is not None and lower.numerator is not None and upper.numerator is not None
    # 올림으로 구해야 경계 비교가 실제 비율과 같아진다(70.01%를 70% 이하로 두지 않음).
    ratio = -(-(terms.deposit + senior_won) * scale // price_won)
    if ratio <= lower.numerator:
        band = f"참고 구간 · {format_permille(lower.numerator)} 이하"
    elif ratio <= upper.numerator:
        band = f"참고 구간 · {format_permille(upper.numerator)} 이하"
    else:
        band = f"참고 구간 · {format_permille(upper.numerator)} 초과"
    return RuleOut(None, (
        _deposit(terms),
        _entry("ref.band", band, ratio, unit="천분율",
               formula=f"({{deposit}} + {{senior.total}}) × {scale} ÷ {{price.hug}} (올림)",
               inputs=("deposit", "senior.total", "price.hug"), criteria=(lower.id, upper.id)),
    ))


def deposit_adjustment(h1_out: RuleOut, reg: Registry, terms: ContractTerms) -> RuleOut:
    finding = h1_out.finding
    limit = _value(h1_out, "H1.limit")
    section = reg.sections.get("을구", SectionState.INCOMPLETE)
    criterion = get("HUG_JEONSE_RATIO")
    if (finding is None or finding.result != Result.RISK or limit is None
            or pass_result(criterion, section=section) != Result.PASS):
        return RuleOut(None, ())

    if limit <= 0:
        entry = _entry(
            "H1.adjustment", "보증금 조정(가정)", None,
            formula="보증금 조정만으로는 H1을 맞출 수 없음",
            inputs=("H1.limit",), unit="",
        )
    else:
        entry = _entry(
            "H1.adjustment", "보증금 조정액(가정)", terms.deposit - limit,
            formula="{deposit} − {H1.limit}", inputs=("deposit", "H1.limit"),
            source="계약 조건 보증금",
        )
    return RuleOut(None, (entry,))
