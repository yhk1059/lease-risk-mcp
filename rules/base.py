from dataclasses import dataclass

from core.criteria import Criterion
from core.models import Finding, Result, SectionState
from ledger.builder import LedgerEntry


@dataclass(frozen=True)
class RuleOut:
    finding: Finding | None
    entries: tuple[LedgerEntry, ...]


def pass_result(
    *criteria: Criterion, section: SectionState = SectionState.COMPLETE,
) -> Result:
    if section == SectionState.INCOMPLETE or any(not criterion.verified for criterion in criteria):
        return Result.UNDETERMINED
    return Result.PASS
