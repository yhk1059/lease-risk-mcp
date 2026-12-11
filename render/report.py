from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

from core.cards import (
    CHECK_CARDS, H1_ACTION_WITHOUT_MORTGAGE, H1_ADJUSTMENT_ACTION, RISK_CARDS, SENIOR_GAP_TITLE,
    TRUST_OWNER_CARD, UNDETERMINED_TITLES,
)
from core.criteria import HUG_H4_MARKERS, get
from core.masking import mask
from core.models import LedgerLine, Result
from core.money import format_korean
from core.requests import H1_WITHOUT_MORTGAGE, SENIOR_GAPS

if TYPE_CHECKING:
    from pipeline import Analysis


_HUG_RULES = ("H1", "H2", "H3", "H4")
_SAFETY_NOTICE = "안전 여부는 판정하지 않습니다."
_AMOUNT_KEY = re.compile(r"\{([\w.]+)\}")


def _headline(analysis: Analysis, ledger: dict[str, LedgerLine]) -> str:
    risk = ledger["summary.risk"].value
    check = ledger["summary.check"].value
    undetermined = ledger["summary.undetermined"].value
    hug_pass = ledger["summary.hug_pass"].value
    incomplete = analysis.status == "incomplete"
    if risk:
        opening = "계약금 보내기 전에 멈추세요."
    elif incomplete:
        opening = "점검을 끝내지 못했어요."
    elif undetermined:
        opening = "판정하지 못한 항목이 있어요."
    elif any(item.rule in ("U1", "L1", "O2") for item in analysis.findings):
        opening = "송금 전에 확인할 등기 기재가 있어요."
    else:
        opening = "확인한 HUG 항목은 통과했어요. 남은 확인이 있어요."

    details = []
    if incomplete and risk:
        details.append("점검 미완료")
    if undetermined:
        details.append(f"판정 불가 {undetermined}개")
    passed = "·".join(item.rule for item in analysis.findings
                      if item.rule in _HUG_RULES and item.result == Result.PASS)
    hug_summary = f"HUG 통과 {hug_pass}개" + (f"({passed})" if passed else "")
    details.extend((f"위험 {risk}개", f"확인 필요 {check}개", hug_summary))
    return opening + " " + " · ".join(details) + ". " + _SAFETY_NOTICE


def _format_amounts(template: str, ledger: dict[str, LedgerLine]) -> str:
    def amount(match: re.Match[str]) -> str:
        value = ledger[match[1]].value
        assert value is not None
        return format_korean(value)

    return _AMOUNT_KEY.sub(amount, template)


def _cards(analysis: Analysis, ledger: dict[str, LedgerLine], by_ref: dict[str, LedgerLine]) -> str:
    requests = {finding_id: row for row in analysis.requests for finding_id in row.finding_ids}
    trust = any(item.rule == "T1" and item.result == Result.NEEDS_CHECK for item in analysis.findings)
    owner_risk = any(item.rule == "O1" and item.result == Result.RISK for item in analysis.findings)
    gap_rules = [
        item.rule for item in analysis.findings
        if item.rule in ("H1", "H2") and item.result == Result.UNDETERMINED
    ]
    cards = []
    for finding in analysis.findings:
        rule = finding.rule
        if finding.result == Result.UNDETERMINED and rule in gap_rules:
            if rule != gap_rules[0]:
                continue
            # H1·H2 판정 불가는 원인(주택가격·을구)이 같으므로 카드 한 장으로 묶는다.
            title, action = SENIOR_GAP_TITLE, requests[finding.id].what
            # 요청 행은 원장 키로 원인을 골랐으므로 그 문구에서 원인을 다시 읽는다.
            evidence = " · ".join(reason for reason, label, _ in SENIOR_GAPS.values() if label in action)
            rule = "·".join(gap_rules)
        elif finding.result == Result.UNDETERMINED:
            title = UNDETERMINED_TITLES[rule]
            evidence, action = finding.title, requests[finding.id].check
        elif finding.result == Result.NEEDS_CHECK and rule in CHECK_CARDS:
            if (rule == "T1" and owner_risk) or (rule == "O1" and finding.id not in requests):
                continue
            template = CHECK_CARDS[rule]
            title, action = template.title, template.action
            if rule in ("U1", "L1", "O2"):
                entries = (by_ref[ref] for ref in finding.ledger_refs)
                evidence = template.evidence.format(entries=" · ".join(
                    f"{' '.join(line.source.split(maxsplit=2)[:2])} {line.item}" for line in entries
                ))
            else:
                evidence = template.evidence.format(
                    owner=analysis.reg.owner or "확인 못 함", landlord=analysis.terms.landlord or "입력 없음",
                )
        elif finding.result == Result.RISK:
            template = TRUST_OWNER_CARD if rule == "O1" and trust else RISK_CARDS[rule]
            title, evidence, action = template.title, template.evidence, template.action
            if rule in ("H1", "H2"):
                if ledger["senior.total"].value is not None:
                    senior_label = "선순위채권"
                else:
                    senior_label = "확인된 선순위채권 소계"
                    evidence = evidence.replace("{senior.total}", "{senior.known}")
                evidence = _format_amounts(evidence.replace("{senior_label}", senior_label), ledger)
            elif rule == "H3":
                evidence = _format_amounts(evidence, ledger)
            elif rule == "H4":
                restrictions = dict.fromkeys(
                    max((marker for marker in HUG_H4_MARKERS if marker in by_ref[ref].item), key=len)
                    for ref in finding.ledger_refs
                )
                evidence = evidence.format(restrictions="·".join(restrictions))
            elif rule == "O1":
                evidence = evidence.format(owner=analysis.reg.owner, landlord=analysis.terms.landlord)
                if trust:
                    rule += "·T1"
            if rule == "H1":
                if requests[finding.id].what == H1_WITHOUT_MORTGAGE.what:
                    action = H1_ACTION_WITHOUT_MORTGAGE
                if analysis.adjustment is not None:
                    if analysis.adjustment.value is None:
                        adjustment = analysis.adjustment.formula
                    else:
                        adjustment = _format_amounts(H1_ADJUSTMENT_ACTION, ledger)
                    action += f" · {adjustment}"
        else:
            continue
        cards.append(f"### {finding.result.value} · {title} ({rule})\n{evidence}  \n→ {action}")
    return "\n\n".join(cards)


def _footer(analysis: Analysis, ledger: dict[str, LedgerLine]) -> str:
    criteria = dict.fromkeys(ref for finding in analysis.findings for ref in finding.criteria_refs)
    if price := ledger.get("price.hug"):
        criteria.update(dict.fromkeys(price.criteria_refs))
    sources = {}
    for criterion_id in criteria:
        criterion = get(criterion_id)
        if not criterion.verified or not criterion.source_title or not criterion.viewed_on:
            continue
        # 기본 출력에는 출처의 짧은 제목을 쓴다.
        title = criterion.source_title.replace("HUG 전세보증금반환보증", "HUG 반환보증")
        if criterion_id == "MOLIT_CHECKLIST":
            title = "국토부 전세계약 체크리스트"
        sources[(title, criterion.viewed_on)] = None
    basis = " · ".join(f"{title} (열람 {viewed_on})" for title, viewed_on in sources)
    unread = ledger["summary.unread"].value
    footer = f"{basis}  \n법률 자문 아님 · 안전 판정 안 함 · 등기부 밖 위험 있음 · 읽지 못한 줄 {unread}개"
    if analysis.detail_mode:
        return footer
    return footer + "  \n전체 표를 보려면 첫 줄에 `자세히`를 붙이세요"


def render_report(analysis: Analysis) -> dict[str, str]:
    """공통 분석과 근거 원장으로 기본 출력의 고정 부분을 만든다."""
    by_ref = {line.ref: line for line in analysis.ledger}
    ledger = {key: by_ref[ref] for key, ref in analysis.key_to_ref.items()}
    report = cast(dict[str, str], mask({
        "headline": _headline(analysis, ledger),
        "cards": _cards(analysis, ledger, by_ref),
        "todo": "\n".join(("### 직접 할 일", *(f"- {row.what}" for row in analysis.requests if row.to == "본인"))),
        "footer": _footer(analysis, ledger),
    }, analysis.names))
    # 이름을 먼저 가린 뒤 카드에 섞인 HTML 시작 문자를 이스케이프한다.
    report["cards"] = report["cards"].replace("<", "&lt;")
    return report
