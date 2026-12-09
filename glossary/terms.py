# 용어별 근거는 research/전월세_위험점검_리서치.md 1-1·1-2·1-5절에 있다.
_MOLIT = "https://www.molit.go.kr/USR/NEWS/m_71/dtl.jsp?id=95091157"
_HUG = "https://www.khug.or.kr/hug/web/ig/dr/igdr000001.jsp"
_TERMS = {
    "신탁": (
        "등기부에 부동산을 맡은 수탁자가 표시되는 기재입니다. 신탁원부에서 임대 권한과 수탁자 동의를 확인하세요.",
        _MOLIT,
    ),
    "가등기": (
        "나중에 할 본등기의 순위를 미리 확보해 두는 등기입니다. HUG는 갑구의 가등기를 권리침해 확인 항목에 포함합니다.",
        _HUG,
    ),
    "근저당": (
        "채무를 담보하기 위해 부동산에 설정하는 권리입니다. 을구에 적힌 채권최고액을 선순위채권 확인에 사용합니다.",
        _HUG,
    ),
    "채권최고액": (
        "근저당권이 담보하는 채권의 상한입니다. 등기부에 표시되며 실제 남은 빚은 별도로 확인해야 합니다.",
        _HUG,
    ),
}


def explain(terms: list[str]) -> list[dict]:
    """입력 순서대로 출처가 있는 용어 풀이를 돌려준다."""
    explanations = []
    for term in terms:
        definition = _TERMS.get(term.strip())
        if definition is None:
            explanations.append({"term": term, "plain": None, "source": None, "unknown": True})
        else:
            plain, source = definition
            explanations.append({"term": term, "plain": plain, "source": source})
    return explanations
