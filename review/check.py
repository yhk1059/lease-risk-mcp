import json
import re
from typing import TYPE_CHECKING, cast

from core.masking import mask
from core.models import Agreement, Finding, LedgerLine, RequestRow, Result
from core.requests import object_particle
from core.money import format_korean, format_permille
from review.phrases import CONTRADICTS_RISK, EFFECT_GUARANTEE

if TYPE_CHECKING:
    from pipeline import Analysis


_REF = re.compile(r"\{(L[0-9]+)\}")
_DATE = re.compile(r"(?<![0-9])[0-9]{4}-[0-9]{2}-[0-9]{2}(?![0-9])")
_RAW_NUMBER = re.compile(
    r"(?<![A-Za-z0-9])(?:[0-9]{1,3}(?:,[0-9]{3})+(?![0-9])"
    r"|[0-9]+(?:\.[0-9]+)?[^\S\r\n]*[원만억천%]"
    r"|[0-9]{5,})"
)
# 등기 접수번호("제10001호")와 주민등록번호(응답에서 가림)는 금액이 아니므로 숫자 검사에서 뺀다.
_NOT_AMOUNT = re.compile(r"제[^\S\r\n]*[0-9]+[^\S\r\n]*호|(?<![0-9])[0-9]{6}-[0-9]{7}(?![0-9])")
_QUESTION_TAGS = re.compile(r"(?:\[R[0-9]+\][ \t]*)+$")
_REQUEST_ID = re.compile(r"\[(R[0-9]+)\]")
_AGREEMENT_TAG = re.compile(r"^\[(A[0-9]+)\]", re.MULTILINE)
_RECIPIENTS = ("임대인", "중개사")
_RECIPIENT_HEADINGS = {f"### {recipient}에게": recipient for recipient in _RECIPIENTS}
_CLAUSE_HEADING = "### 특약에 넣을 문장"
_DRAFT_HEADING = re.compile(r"(?m)^([ \t]*#{1,6}[ \t]+[^\r\n]*)")
_TAG = re.compile(r"\[([RA][0-9]+)\]")
# 값이 없는 원장 줄을 괄호로 단 참조는 문장에서 뺀다(예: "신탁({L15})" → "신탁").
_VALUELESS_REF = re.compile(r"[ \t]*\(\{(L[0-9]+)\}\)")
_OFFICIAL_CHECK = "(공식 원문 확인 필요)"
_DRAFT_LIMIT = 2500
_RESPONSE_BUDGET = 3000
_VIOLATION_LIMIT = 10


def _questions(section: str) -> set[tuple[str, str]]:
    questions = set()
    recipient = None
    for line in section.splitlines():
        line = line.strip()
        if line.startswith("#"):
            recipient = _RECIPIENT_HEADINGS.get(line)
        elif recipient and "?" in line:
            tags = _QUESTION_TAGS.search(line)
            if tags:
                questions.update((recipient, tag) for tag in _REQUEST_ID.findall(tags[0]))
    return questions


def _clauses(section: str) -> dict[str, str]:
    clauses = {}
    tags = list(_AGREEMENT_TAG.finditer(section))
    for index, tag in enumerate(tags):
        end = tags[index + 1].start() if index + 1 < len(tags) else len(section)
        clauses.setdefault(tag[1], section[tag.end():end])
    return clauses


def _ledger_value(line: LedgerLine) -> str:
    if line.value is None:
        return f"원장 {line.ref}"
    if line.unit == "원":
        return format_korean(line.value)
    if line.unit == "천분율":
        return format_permille(line.value)
    return f"{line.value}{line.unit}"


def _violations(
    suggestion: str, allowed_refs: set[str], findings: list[Finding],
    requests: list[RequestRow], agreements: list[Agreement],
    questions: set[tuple[str, str]], clauses: dict[str, str],
) -> list[dict[str, str]]:
    violations = []

    if _RAW_NUMBER.search(_NOT_AMOUNT.sub(" ", _DATE.sub(" ", suggestion))):
        violations.append({"kind": "raw_number", "detail": "금액·비율은 원장 참조로 적어 주세요."})
    for ref in dict.fromkeys(_REF.findall(suggestion)):
        if ref not in allowed_refs:
            violations.append({"kind": "unknown_ref", "detail": f"원장에 {ref}가 없습니다."})
    for row in requests:
        if row.to != "본인" and (row.to, row.id) not in questions:
            violations.append({
                "kind": "request_without_question", "detail": f"{row.to}에게 묻는 [{row.id}] 질문이 없습니다.",
            })
    if any(row.result == Result.RISK for row in findings) and any(
        phrase in suggestion for phrase in CONTRADICTS_RISK
    ):
        violations.append({"kind": "contradicts_verdict", "detail": "위험 판정과 반대되는 표현이 있습니다."})
    for row in agreements:
        clause = clauses.get(row.id, "")
        if not clause.strip():
            violations.append({"kind": "agreement_missing", "detail": f"[{row.id}] 특약 문장이 없습니다."})
            continue
        for ref in row.required_refs:
            if f"{{{ref}}}" not in clause:
                violations.append({
                    "kind": "agreement_ref_missing", "detail": f"[{row.id}]에 {{{ref}}}가 필요합니다.",
                })
        if row.official_clause_text and row.official_clause_text not in clause:
            violations.append({
                "kind": "official_clause_altered", "detail": f"[{row.id}]에 공식 원문을 그대로 넣어 주세요.",
            })
    if any(phrase in suggestion for phrase in EFFECT_GUARANTEE):
        violations.append({"kind": "effect_guarantee", "detail": "효력을 단정하는 표현이 있습니다."})
    return violations


_FALLBACK_NOTICE = "AI 문안이 검사를 통과하지 못해 기본 문안을 보여 드려요."
_CLAUSE_NOTICE = "넣기 전에 중개사·전문가 확인"


def _draft_fallback(requests: list[RequestRow], agreements: list[Agreement]) -> str:
    parts = [_FALLBACK_NOTICE]
    for heading, recipient in _RECIPIENT_HEADINGS.items():
        questions = [
            f"{row.what}{object_particle(row.what)} 확인해 주실 수 있을까요? [{row.id}]"
            for row in requests if row.to == recipient
        ]
        if questions:
            parts.extend(("", heading, "", *questions))
    parts.extend(("", _CLAUSE_HEADING, "", _CLAUSE_NOTICE))
    for row in agreements:
        # 꼬리표 정리가 목록 기호와 "(공식 원문 확인 필요)"를 다시 붙인다.
        condition = row.condition_md.removeprefix("제안: ").removesuffix(" (공식 원문 확인 필요)")
        parts.append(f"[{row.id}] {condition}")
        if row.official_clause_text:
            parts.append(row.official_clause_text)
    return "\n".join(parts)


def _clean_draft(
    text: str, by_ref: dict[str, LedgerLine], known_tags: set[str], official_checks: set[str],
) -> str:
    sections = _DRAFT_HEADING.split(text)
    for index in range(1, len(sections), 2):
        if sections[index].strip() != _CLAUSE_HEADING:
            continue
        clauses = _AGREEMENT_TAG.split(sections[index + 1])
        for clause_index in range(1, len(clauses), 2):
            body = clauses[clause_index + 1]
            if clauses[clause_index] in official_checks and _OFFICIAL_CHECK not in body:
                end = len(body.rstrip())
                clauses[clause_index + 1] = f"{body[:end]} {_OFFICIAL_CHECK}{body[end:]}"
            clauses[clause_index] = f"[{clauses[clause_index]}]"
        sections[index + 1] = "".join(clauses)

    text = "".join(sections)
    # 꼬리표가 붙은 질문·특약 줄은 꼬리표를 지운 뒤 한 문단으로 합쳐 보이지 않게 목록 항목으로 만든다.
    # 꼬리표 없는 이어지는 줄(공식 원문의 둘째 줄 등)은 글자 그대로 둔다.
    text = "\n".join(
        f"- {line.strip()}" if _is_tagged_line(line, known_tags) and not line.strip().startswith("- ") else line
        for line in text.split("\n")
    )
    text = _TAG.sub(lambda match: "" if match[1] in known_tags else match[0], text)
    text = _VALUELESS_REF.sub(
        lambda match: "" if match[1] in by_ref and by_ref[match[1]].value is None else match[0], text,
    )
    text = _REF.sub(lambda match: _draft_value(by_ref[match[1]]) if match[1] in by_ref else match[0], text)
    # 줄 앞 꼬리표를 지우면 목록 기호 뒤에 빈칸이 하나 더 남는다.
    return "\n".join(re.sub(r"^- {2,}", "- ", line.strip()) for line in text.splitlines())


def _is_tagged_line(line: str, known_tags: set[str]) -> bool:
    stripped = line.strip()
    start = _AGREEMENT_TAG.match(stripped)
    if start is not None and start[1] in known_tags:
        return True
    end = _QUESTION_TAGS.search(stripped)
    return end is not None and any(tag in known_tags for tag in _TAG.findall(end[0]))


def _draft_value(line: LedgerLine) -> str:
    return line.item if line.value is None else _ledger_value(line)


def _within_budget(result: dict) -> bool:
    return len(json.dumps(result, ensure_ascii=False, separators=(",", ":"))) <= _RESPONSE_BUDGET


def check_draft(suggestion: str, analysis: "Analysis") -> dict:
    """v1.1 초안을 검사하고 표시할 문안과 제한된 위반 목록을 돌려준다."""
    by_ref = {line.ref: line for line in analysis.ledger}
    known_tags = {row.id for row in (*analysis.requests, *analysis.agreements)}
    official_checks = {row.id for row in analysis.agreements if row.needs_official_check}
    allowed_refs = {row["ref"] for row in analysis.refs}
    allowed_refs.update(ref for row in analysis.agreements for ref in row.required_refs)
    result = {"ok": False, "suggestion_md": "", "fallback_md": "", "violations": [], "violations_more": 0}

    if len(suggestion) > _DRAFT_LIMIT:
        violations = [{"kind": "too_long", "detail": "초안을 2,500자 이하로 줄여 주세요."}]
    else:
        sections = _DRAFT_HEADING.split(suggestion)
        headings = [heading.strip() for heading in sections[1::2]]
        questions, clauses = set(), {}
        if all(heading in _RECIPIENT_HEADINGS or heading == _CLAUSE_HEADING for heading in headings):
            questions = _questions(suggestion)
            for heading, body in zip(headings, sections[2::2]):
                if heading == _CLAUSE_HEADING:
                    for tag, clause in _clauses(body).items():
                        clauses.setdefault(tag, clause)
        violations = _violations(
            suggestion, allowed_refs, analysis.findings, analysis.requests, analysis.agreements, questions, clauses,
        )
        for tag in dict.fromkeys(_TAG.findall(suggestion)):
            if tag not in known_tags:
                violations.append({"kind": "unknown_tag", "detail": f"알 수 없는 꼬리표 [{tag[:20]}]입니다."})

    if not violations:
        cleaned = _clean_draft(suggestion, by_ref, known_tags, official_checks)
        success = cast(dict, mask({**result, "ok": True, "suggestion_md": cleaned}, analysis.names))
        if _within_budget(success):
            return success
        violations = [{"kind": "too_long", "detail": "표시할 문안이 길어요. 초안을 줄여 주세요."}]

    fallback = _draft_fallback(analysis.requests, analysis.agreements)
    cleaned = _clean_draft(fallback, by_ref, known_tags, official_checks)
    result["fallback_md"] = re.sub(r"<br\s*/?>", " / ", cleaned, flags=re.IGNORECASE)
    result["violations"] = [
        {**violation, "detail": violation["detail"][:120]}
        for violation in violations[:_VIOLATION_LIMIT]
    ]
    result["violations_more"] = max(0, len(violations) - _VIOLATION_LIMIT)
    result = cast(dict, mask(result, analysis.names))
    if not _within_budget(result):
        result["fallback_md"] = (
            f"{_FALLBACK_NOTICE}\n\n"
            "대체 문안이 길어요. 첫 줄에 `자세히`를 붙여 다시 보내 요청표 전체를 확인해 주세요."
        )
    return result
