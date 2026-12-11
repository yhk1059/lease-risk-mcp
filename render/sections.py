import re
from collections.abc import Iterable, Sequence
from html import escape
from typing import cast

from core.criteria import Criterion, all_criteria, get
from core.masking import mask
from core.models import ContractTerms, Finding, LedgerLine, Registry, RequestRow, Result, SectionState
from core.money import format_korean, format_permille, format_won
from ledger.builder import LedgerEntry


_HUG_RULES = ("H1", "H2", "H3", "H4")
_RIGHTS_SECTIONS = ("갑구", "을구")
_GROUPS = ("이 집의 등기부 때문에", "모든 집 공통")
_COUNT_ITEMS = ("위험 건수", "확인 필요 건수", "읽지 못한 줄 수")
_RAW_AMOUNT = re.compile(r"(?:금\s*)?([0-9][0-9,]*)\s*원")


def summary_entries(findings: Sequence[Finding], reg: Registry) -> tuple[LedgerEntry, ...]:
    """절을 렌더링하기 전에 다른 항목과 함께 원장에 넣을 요약 집계를 만든다."""
    counts = (
        ("risk", _COUNT_ITEMS[0], sum(item.result == Result.RISK for item in findings), "판정 결과"),
        ("check", _COUNT_ITEMS[1], sum(item.result == Result.NEEDS_CHECK for item in findings), "판정 결과"),
        ("unread", _COUNT_ITEMS[2], len(reg.unread_lines), "등기부에서 읽지 못한 줄"),
        ("undetermined", "판정 불가 건수",
         sum(item.result == Result.UNDETERMINED for item in findings), "판정 결과"),
        ("hug_pass", "HUG 통과 건수",
         sum(item.rule in _HUG_RULES and item.result == Result.PASS for item in findings), "판정 결과"),
    )
    return tuple(
        LedgerEntry(
            key=f"summary.{key}", item=item, formula="건수 집계", value=value, unit="개",
            input_keys=(), criteria_refs=(), source=source,
        )
        for key, item, value, source in counts
    )


def _table(headers: tuple[str, ...], rows: Iterable[tuple[object, ...]]) -> str:
    def row_text(row: tuple[object, ...]) -> str:
        cells = (
            escape(str(cell), quote=False).replace("\\", "\\\\").replace("|", "\\|")
            .replace("\r\n", "\n").replace("\r", "\n").replace("\n", " / ")
            if cell is not None and cell != "" else "—"
            for cell in row
        )
        return "| " + " | ".join(cells) + " |"

    return "\n".join((row_text(headers), row_text(("---",) * len(headers)), *map(row_text, rows)))


def _value(line: LedgerLine, *, korean: bool = False) -> str:
    if line.value is None:
        return "—"
    if line.unit == "원":
        return format_korean(line.value) if korean else format_won(line.value)
    if line.unit == "천분율":
        return format_permille(line.value)
    return f"{line.value}{line.unit}"


def _source(criterion: Criterion) -> str:
    title = criterion.source_title or "공식 출처 미확인"
    if criterion.source_url:
        title = f"[{title}]({criterion.source_url})"
    date = f"열람 {criterion.viewed_on}" if criterion.viewed_on else "열람일 미확인"
    verification = "" if criterion.verified else " · 기준 미확인"
    return f"{title} ({date}{verification})"


def _summary(
    reg: Registry, findings: Sequence[Finding], ledger_lines: Sequence[LedgerLine],
) -> str:
    hug_results = {item.result for item in findings if item.rule in _HUG_RULES}
    incomplete = any(
        reg.sections.get(section, SectionState.INCOMPLETE) == SectionState.INCOMPLETE
        for section in _RIGHTS_SECTIONS
    )
    if Result.RISK in hug_results:
        status = "확인한 HUG 항목 중 미충족 있음"
        if incomplete:
            status += " · 점검 미완료"
    elif incomplete:
        status = "점검 미완료"
    elif Result.UNDETERMINED in hug_results:
        status = "확인한 HUG 항목 중 판정 불가 있음"
    else:
        status = "확인한 HUG 항목 통과 · 추가 확인 필요(건물·대지 소유, 위반건축물 등)"
    rules = {item.rule for item in findings}
    if "U1" in rules:
        status += " · 규칙이 다루지 않는 등기 기재 있음"
    if "L1" in rules:
        status += " · 임차권등기 있음"
    if "O2" in rules:
        status += " · 공유 주택"

    counts = {line.item: line for line in ledger_lines if line.item in _COUNT_ITEMS}
    risk, check, unread = (counts[item] for item in _COUNT_ITEMS)
    return (
        f"위험 {_value(risk)} · 확인 필요 {_value(check)} · {status}"
        f" · 읽지 못한 줄 {_value(unread)}"
        f" (원장 {risk.ref}, {check.ref}, {unread.ref})"
    )


def _request_sources(row: RequestRow, ledger: dict[str, LedgerLine]) -> tuple[str, ...]:
    if not row.source_lines:
        return ()

    amounts: dict[tuple[str, int], LedgerLine] = {}
    pending = list(reversed(row.ledger_refs))
    visited: set[str] = set()
    while pending:
        ref = pending.pop()
        if ref in visited:
            continue
        visited.add(ref)
        line = ledger[ref]
        source = line.source.split(maxsplit=2)
        if line.unit == "원" and line.value is not None and len(source) == 3 and source[0] == "을구":
            amounts[(source[1], line.value)] = line
        pending.extend(reversed(line.input_refs))

    def format_source(source: str) -> str:
        fields = source.split(maxsplit=1)
        rank = fields[0] if fields else ""

        def replace_amount(match: re.Match[str]) -> str:
            amount = int(match[1].replace(",", ""))
            line = amounts.get((rank, amount))
            if line is None:
                return "금액은 원본 참조"
            return f"{_value(line, korean=True)} ({line.ref})"

        return _RAW_AMOUNT.sub(replace_amount, source)

    return tuple(map(format_source, row.source_lines))


def _requests_md(
    summary: str, requests: Sequence[RequestRow], ledger: dict[str, LedgerLine],
) -> str:
    parts = ["## 받아야 할 것", summary]
    for group in _GROUPS:
        rows = [
            (
                row.id, row.when, row.to, row.what,
                " · ".join((*row.finding_ids, *row.ledger_refs, *_request_sources(row, ledger))),
                " · ".join(filter(None, (row.basis_kind, row.basis_ref))),
                row.check,
            )
            for row in requests if row.group == group
        ]
        parts.extend((
            f"### {group}",
            _table(("id", "언제", "누구에게", "무엇을", "이 집에서 왜", "요청 근거", "받으면 확인할 것"), rows)
            if rows else "해당 없음",
        ))
    return "\n\n".join(parts)


def _verdict_md(
    findings: Sequence[Finding], ledger: dict[str, LedgerLine],
    adjustment: LedgerLine | None, ref_band: LedgerLine | None,
) -> str:
    rows = []
    for finding in findings:
        evidence = []
        for ref in finding.ledger_refs:
            line = ledger[ref]
            evidence.append(
                f"{line.item} {_value(line, korean=True)} ({ref})" if line.value is not None else ref
            )
        explanation = " · ".join((finding.title, *evidence))
        sources = "\n".join(dict.fromkeys(_source(get(ref)) for ref in finding.criteria_refs))
        rows.append((finding.rule, finding.result.value, explanation, sources))
        if finding.rule == "H1" and adjustment is not None:
            message = (
                adjustment.formula if adjustment.value is None
                else f"{adjustment.item} {_value(adjustment, korean=True)}"
            )
            rows.append((
                "H1 가정", None,
                f"{message} ({adjustment.ref})\nH1만 본 가정이며 다른 항목의 결과는 바뀌지 않음",
                None,
            ))
    parts = ["## 판정 결과", _table(("규칙", "결과", "판정 문장", "기준 출처"), rows)]
    if ref_band is not None:
        parts.append(f"{ref_band.item} ({_value(ref_band)}) · 원장 {ref_band.ref}")
    return "\n\n".join(parts)


def _ledger_md(ledger_lines: Sequence[LedgerLine]) -> str:
    def criterion_ref(ref: str) -> str:
        return f"{ref} ({get(ref).viewed_on or '열람일 미확인'})"

    return "## 근거 원장\n\n" + _table(
        ("ref", "항목", "계산식", "값", "입력 참조", "기준 참조", "원본"),
        (
            (
                line.ref, line.item, line.formula, _value(line), ", ".join(line.input_refs),
                ", ".join(map(criterion_ref, line.criteria_refs)),
                line.source,
            )
            for line in ledger_lines
        ),
    )


def _read_md(terms: ContractTerms, reg: Registry) -> str:
    price = (
        f"{terms.price_basis or '근거 미확인'} {format_korean(terms.price_amount)}"
        if terms.price_amount is not None else None
    )
    parts = [
        "## 읽은 입력",
        "### 계약 조건",
        _table(("항목", "값"), (
            ("주택 유형", terms.house_type), ("지역", terms.region),
            ("보증금", format_korean(terms.deposit)), ("월세", format_korean(terms.monthly_rent)),
            ("주택가격", price), ("임대인", terms.landlord), ("잔금일", terms.balance_date),
        )),
        "### 등기부",
        _table(("항목", "값"), (
            ("소재지번", reg.address), ("건물 용도", reg.building_usage),
            ("소유자", reg.owner), ("열람일시", reg.viewed_at),
        )),
        _table(("구", "상태"), (
            (section, reg.sections.get(section, SectionState.INCOMPLETE).value)
            for section in ("표제부", *_RIGHTS_SECTIONS)
        )),
    ]
    if terms.house_type and reg.building_usage and terms.house_type != reg.building_usage:
        parts.append("확인 필요 · 계약 조건의 주택 유형과 등기부 건물 용도가 다릅니다.")
    for section in _RIGHTS_SECTIONS:
        rows = [
            (
                row.rank, row.purpose, row.receipt_date,
                format_korean(row.amount) if row.amount is not None else None, row.holder,
                f"말소됨({section} {row.cancelled_by}번)" if row.cancelled_by else
                "말소 행" if row.purpose.endswith("말소") else "말소 표시 없음",
            )
            for row in reg.rows if row.section == section
        ]
        parts.extend((
            f"### {section} 행",
            _table(("순위번호", "등기목적", "접수일", "금액", "권리자", "말소 여부"), rows)
            if rows else "해당 없음",
        ))
    parts.extend((
        "### 읽지 못한 줄",
        _table(("줄 번호", "원문"), reg.unread_lines) if reg.unread_lines else "해당 없음",
    ))
    return "\n\n".join(parts)


def _notice_md() -> str:
    return "\n\n".join((
        "## 안내",
        "- 법률 자문이 아님\n- 안전하다고 판정하지 않음\n- 등기부에 안 나오는 위험이 있음",
        *(
            heading + "\n\n" + "\n".join(
                f"- {criterion.id} · {criterion.description} · {_source(criterion)}"
                for criterion in all_criteria() if criterion.verified == verified
            )
            for heading, verified in (("### 검증된 기준", True), ("### 미확인 기준", False))
        ),
    ))


def render_sections(
    terms: ContractTerms, reg: Registry, findings: Sequence[Finding],
    ledger_lines: Sequence[LedgerLine], requests: Sequence[RequestRow],
    adjustment: LedgerLine | None, ref_band: LedgerLine | None,
) -> dict[str, str]:
    """요약 집계를 포함한 원장과 변환된 판정의 원장 참조로 고정 절을 만든다.

    adjustment와 ref_band는 해당 원장 줄을 전달하고, 없으면 None을 전달한다.
    """
    ledger = {line.ref: line for line in ledger_lines}
    sections = {
        "requests": _requests_md(_summary(reg, findings, ledger_lines), requests, ledger),
        "verdict": _verdict_md(findings, ledger, adjustment, ref_band),
        "ledger": _ledger_md(ledger_lines),
        "read": _read_md(terms, reg),
        "notice": _notice_md(),
    }
    names = (name for name in (terms.landlord, reg.owner, *(row.holder for row in reg.rows)) if name)
    return cast(dict[str, str], mask(sections, names))
