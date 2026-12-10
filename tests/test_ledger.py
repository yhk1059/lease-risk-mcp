import pytest
from pydantic import ValidationError

from ledger.builder import LedgerEntry, build_ledger, refs_for


@pytest.fixture
def price_entry():
    return LedgerEntry(
        key="price.input", item="입력 주택가격", formula="입력값", value=150_000_000,
        unit="원", input_keys=(), criteria_refs=(), source="계약 조건 주택가격",
    )


def test_build_ledger_preserves_order_and_resolves_references(price_entry):
    senior = price_entry.model_copy(update={"key": "senior.row.을구.1", "value": 60_000_000})
    limit = LedgerEntry(
        key="H1.limit", item="산식상 한도", formula="{price.input} - {senior.row.을구.1}",
        value=90_000_000, unit="원", input_keys=("price.input", senior.key),
        criteria_refs=("H1.기준",), source="가상 계산",
    )

    lines, mapping = build_ledger([price_entry, senior, price_entry.model_copy(), limit])

    assert mapping == {"price.input": "L1", senior.key: "L2", "H1.limit": "L3"}
    assert [line.ref for line in lines] == ["L1", "L2", "L3"]
    assert lines[-1].model_dump() == {
        "ref": "L3", "item": "산식상 한도", "formula": "L1 - L2", "value": 90_000_000,
        "unit": "원", "input_refs": ("L1", "L2"), "criteria_refs": ("H1.기준",),
        "source": "가상 계산",
    }
    assert refs_for((limit.key, senior.key, limit.key), mapping) == ("L3", "L2", "L3")


def test_build_ledger_rejects_conflicting_duplicate(price_entry):
    with pytest.raises(ValueError, match="price\\.input"):
        build_ledger([price_entry, price_entry.model_copy(update={"value": 1})])


@pytest.mark.parametrize("update", [{"formula": "{missing}"}, {"input_keys": ("missing",)}])
def test_build_ledger_rejects_unknown_reference(price_entry, update):
    with pytest.raises(ValueError, match="missing"):
        build_ledger([price_entry.model_copy(update=update)])


def test_ledger_entry_is_frozen_and_requires_integer_values(price_entry):
    with pytest.raises(ValidationError):
        price_entry.value = 0
    with pytest.raises(ValidationError):
        LedgerEntry(**(price_entry.model_dump() | {"value": 1.0}))
