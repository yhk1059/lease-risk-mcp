from dataclasses import dataclass

from core.models import Result


@dataclass(frozen=True)
class AgreementTemplate:
    rule: str
    result: Result
    condition_md: str
    required_keys: tuple[str, ...] = ()
    official_clause_id: str | None = None


@dataclass(frozen=True)
class OfficialClause:
    title: str
    source: str
    text: str | None


OFFICIAL_CLAUSES = {
    "MOJ_2022_SECURITY_BAN": OfficialClause(
        title="담보권 설정 금지",
        source="법무부·국토부 보도자료 2022-11-21 5쪽",
        text=None,
    ),
}

_RELEASE_AND_RETURN = "이행하지 못하면 임차인이 계약을 해제하고 임대인은 보증금 전액을 반환한다."
MORTGAGE_TARGET = "을구 {rank}번 근저당({ref})"
H1_WITHOUT_MORTGAGE = (
    "H1 산식상 한도를 확인해 보증금 조정 조건을 합의한다. "
    "선순위채권이 남아 있으면 정리 조건도 합의한다. "
    + _RELEASE_AND_RETURN
)
AGREEMENT_TEMPLATES = (
    AgreementTemplate(
        "H1", Result.RISK,
        "{mortgages}을 잔금일까지 말소한다. " + _RELEASE_AND_RETURN,
        required_keys=("senior.row.을구.{rank}",),
    ),
    AgreementTemplate(
        "H4", Result.RISK,
        "{restrictions}의 권리침해를 잔금일까지 해제한다. " + _RELEASE_AND_RETURN,
    ),
    AgreementTemplate(
        "T1", Result.NEEDS_CHECK,
        "{trusts}에 대한 수탁자의 임대 동의서를 계약서에 첨부한다. " + _RELEASE_AND_RETURN,
        required_keys=("T1.row.갑구.{rank}",),
    ),
    AgreementTemplate(
        "O1", Result.RISK,
        "계약 상대의 계약 권한을 확인할 수 있는 서류를 계약서에 첨부한다.",
    ),
    AgreementTemplate(
        "D1", Result.NEEDS_CHECK,
        "임차인이 주택을 인도받고 전입신고와 확정일자를 갖추기로 한 날의 다음 날까지 "
        "임대인은 저당권 등 담보권을 설정하지 않는다.",
        official_clause_id="MOJ_2022_SECURITY_BAN",
    ),
)
