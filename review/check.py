import re
from html import escape

from pydantic import TypeAdapter

from core.masking import mask
from core.models import Agreement, Finding, LedgerLine, RequestRow, Result
from core.money import format_korean, format_permille
from ledger.review_input import read_review_input
from review.phrases import CONTRADICTS_RISK, EFFECT_GUARANTEE


_REVIEW_ROWS = TypeAdapter(
    tuple[list[LedgerLine], list[Finding], list[RequestRow], list[Agreement]],
)
_REF = re.compile(r"\{(L[0-9]+)\}")
_DATE = re.compile(r"(?<![0-9])[0-9]{4}-[0-9]{2}-[0-9]{2}(?![0-9])")
_RAW_NUMBER = re.compile(
    r"(?<![A-Za-z0-9])(?:[0-9]{1,3}(?:,[0-9]{3})+(?![0-9])"
    r"|[0-9]+(?:\.[0-9]+)?[^\S\r\n]*[원만억천%]"
    r"|[0-9]{5,})"
)
# 등기 접수번호("제10001호")와 주민등록번호(응답에서 가림)는 금액이 아니므로 숫자 검사에서 뺀다.
_NOT_AMOUNT = re.compile(r"제[^\S\r\n]*[0-9]+[^\S\r\n]*호|(?<![0-9])[0-9]{6}-[0-9]{7}(?![0-9])")
_SECTION = re.compile(r"^[ \t]*##[ \t]+([^\n]*)$", re.MULTILINE)
_QUESTION_TAGS = re.compile(r"(?:\[R[0-9]+\][ \t]*)+$")
_REQUEST_ID = re.compile(r"\[(R[0-9]+)\]")
_AGREEMENT_TAG = re.compile(r"^\[(A[0-9]+)\]", re.MULTILINE)
_RECIPIENTS = ("임대인", "중개사")
_RECIPIENT_HEADINGS = {f"### {recipient}에게": recipient for recipient in _RECIPIENTS}


def _sections(suggestion: str) -> tuple[str, str]:
    bodies = {"4": [], "5": []}
    headings = list(_SECTION.finditer(suggestion))
    for index, heading in enumerate(headings):
        number = heading[1][:1]
        if number in bodies and heading[1].startswith(f"{number}."):
            end = headings[index + 1].start() if index + 1 < len(headings) else len(suggestion)
            bodies[number].append(suggestion[heading.end():end])
    return "\n".join(bodies["4"]), "\n".join(bodies["5"])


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


def _table_cell(text: str) -> str:
    return (
        escape(text, quote=False).replace("\\", "\\\\").replace("|", "\\|")
        .replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br>")
    )


def _fallback(requests: list[RequestRow], agreements: list[Agreement]) -> str:
    parts = ["## 4. AI 제안 (확인 필요)", "", "AI 제안 검사 미통과"]
    for recipient in _RECIPIENTS:
        questions = [
            f"- 요청 항목 ‘{row.what}’을 받을 수 있을까요? [{row.id}]"
            for row in requests if row.to == recipient
        ]
        if questions:
            parts.extend(("", f"### {recipient}에게", "", *questions))

    parts.extend((
        "", "## 5. 특약 초안 (AI 초안 — 계약서에 넣기 전 중개사·전문가 확인)",
        "", "AI 초안 검사 미통과",
    ))
    if agreements:
        parts.extend(("", "| id | 조건 | 공식 원문 |", "| --- | --- | --- |"))
        for row in agreements:
            condition = _table_cell(row.condition_md)
            official = _table_cell(row.official_clause_text or "원문 확인 필요")
            parts.append(f"| {row.id} | {condition} | {official} |")
    return "\n".join(parts)


def check(suggestion: str, review_input: str) -> dict:
    """원장·판정·요청표·합의 조건을 바탕으로 초안에 고정 검사 규칙을 적용한다."""
    try:
        data = read_review_input(review_input)
        ledger, findings, requests, agreements = _REVIEW_ROWS.validate_python(
            (data["ledger"], data["findings"], data["requests"], data["agreements"]),
        )
    except (ValueError, RecursionError):
        return mask({
            "ok": False,
            "suggestion_md": "",
            "fallback_md": _fallback([], []),
            "violations": [{"kind": "bad_review_input", "detail": "검사 입력을 확인할 수 없습니다."}],
        }, ())

    by_ref = {line.ref: line for line in ledger}
    section4, section5 = _sections(suggestion)
    questions = _questions(section4)
    clauses = _clauses(section5)
    violations = []

    if _RAW_NUMBER.search(_NOT_AMOUNT.sub(" ", _DATE.sub(" ", suggestion))):
        violations.append({"kind": "raw_number", "detail": "금액·비율은 원장 참조로 적어 주세요."})
    for ref in dict.fromkeys(_REF.findall(suggestion)):
        if ref not in by_ref:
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

    def replace_refs(text: str) -> str:
        return _REF.sub(lambda match: _ledger_value(by_ref[match[1]]) if match[1] in by_ref else match[0], text)

    return mask({
        "ok": not violations,
        "suggestion_md": "" if violations else replace_refs(suggestion),
        "fallback_md": replace_refs(_fallback(requests, agreements)),
        "violations": violations,
    }, ())
