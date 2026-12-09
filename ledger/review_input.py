import json
from collections.abc import Sequence
from hashlib import sha256

from pydantic import BaseModel

from core.models import Agreement, Finding, LedgerLine, RequestRow


_PAYLOAD_FIELDS = ("ledger", "findings", "requests", "agreements")


def _canonical_json(data: dict) -> str:
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _digest(data: dict) -> str:
    return sha256(_canonical_json(data).encode("utf-8")).hexdigest()


def make_review_input(
    ledger: Sequence[LedgerLine | dict],
    findings: Sequence[Finding | dict],
    requests: Sequence[RequestRow | dict],
    agreements: Sequence[Agreement | dict],
) -> str:
    payload = {
        field: [row.model_dump(mode="json") if isinstance(row, BaseModel) else row for row in rows]
        for field, rows in zip(_PAYLOAD_FIELDS, (ledger, findings, requests, agreements), strict=True)
    }
    return _canonical_json({**payload, "digest": _digest(payload)})


def read_review_input(s: str) -> dict:
    data = json.loads(s)
    if not isinstance(data, dict) or data.keys() != {*_PAYLOAD_FIELDS, "digest"}:
        raise ValueError("검사 입력의 필드 구성이 올바르지 않습니다.")

    payload = {field: data[field] for field in _PAYLOAD_FIELDS}
    if any(not isinstance(rows, list) for rows in payload.values()):
        raise ValueError("검사 입력의 원장·판정·요청·합의 조건은 목록이어야 합니다.")
    if data["digest"] != _digest(payload):
        raise ValueError("검사 입력의 digest가 일치하지 않습니다.")
    return data
