from collections.abc import Mapping, Sequence

from core.agreements import (
    AGREEMENT_TEMPLATES,
    H1_WITHOUT_MORTGAGE,
    MORTGAGE_TARGET,
    OFFICIAL_CLAUSES,
)
from core.models import Agreement, ContractTerms, Finding, Registry
from ledger.builder import refs_for


def build_agreements(
    findings: Sequence[Finding], terms: ContractTerms, reg: Registry, key_to_ref: Mapping[str, str],
) -> list[Agreement]:
    """판정과 잔금일을 기준으로 협의할 조건과 필수 원장 참조를 만든다."""
    by_rule = {finding.rule: finding for finding in findings}
    agreements = []
    for template in AGREEMENT_TEMPLATES:
        finding = by_rule.get(template.rule)
        if template.official_clause_id is not None:
            if terms.balance_date is None:
                continue
        elif finding is None or finding.result != template.result:
            continue

        condition = template.condition_md
        required_refs: list[str] = []
        if template.rule == "H1":
            mortgages = [
                row for row in reg.rows
                if row.section == "을구" and row.cancelled_by is None
                and row.purpose.startswith("근저당권") and not row.purpose.endswith("말소")
            ]
            if not mortgages:
                condition = H1_WITHOUT_MORTGAGE
            else:
                targets = []
                for row in mortgages:
                    if row.amount is None:
                        targets.append(f"을구 {row.rank}번 근저당")
                    else:
                        keys = (key.format(rank=row.rank) for key in template.required_keys)
                        (ref,) = refs_for(keys, key_to_ref)
                        required_refs.append(ref)
                        targets.append(MORTGAGE_TARGET.format(rank=row.rank, ref=f"{{{ref}}}"))
                condition = condition.format(mortgages=" 및 ".join(targets))
        elif template.rule == "T1":
            assert finding is not None
            targets = []
            for row in reg.rows:
                if row.section != "갑구" or f"T1.row.갑구.{row.rank}" not in finding.ledger_refs:
                    continue
                keys = (key.format(rank=row.rank) for key in template.required_keys)
                (ref,) = refs_for(keys, key_to_ref)
                required_refs.append(ref)
                targets.append(f"갑구 {row.rank}번 신탁({{{ref}}})")
            condition = condition.format(trusts=" 및 ".join(targets))
        elif template.rule == "H4":
            assert finding is not None
            condition = condition.format(restrictions=" 및 ".join(
                f"갑구 {row.rank}번 {row.purpose}"
                for row in reg.rows
                if row.section == "갑구" and f"H4.row.갑구.{row.rank}" in finding.ledger_refs
            ))

        clause = OFFICIAL_CLAUSES.get(template.official_clause_id) if template.official_clause_id else None
        needs_official_check = clause is not None and clause.text is None
        if needs_official_check:
            condition += " (공식 원문 확인 필요)"
        agreements.append(Agreement(
            id=f"A{len(agreements) + 1}",
            finding_ids=(finding.id,) if finding is not None else (),
            condition_md=f"제안: {condition}",
            required_refs=tuple(required_refs),
            official_clause_id=template.official_clause_id,
            official_clause_text=clause.text if clause is not None else None,
            needs_official_check=needs_official_check,
        ))
    return agreements
