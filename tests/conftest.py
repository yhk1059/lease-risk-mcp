from collections.abc import Callable
from pathlib import Path

import pytest


@pytest.fixture
def load_input() -> Callable[[str], str]:
    # 공개 저장소에는 tests/inputs로 복사되고, 프로젝트에서는 agent/test_inputs를 읽는다.
    here = Path(__file__).resolve().parent
    inputs = here / "inputs"
    if not inputs.is_dir():
        inputs = here.parents[1] / "agent" / "test_inputs"

    def read_input(name: str) -> str:
        return (inputs / f"{name}.txt").read_text(encoding="utf-8")

    return read_input
