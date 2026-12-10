from hashlib import sha256


# 판정 규칙·기준·문구 틀을 바꾸면 버전을 올린다.
RULES_VERSION: str = "1.1.1"


def _normalize(text: str, *, preserve_detail_line: bool) -> tuple[str, bool]:
    body = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = body.split("\n")
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped == "자세히":
            if preserve_detail_line or index == len(lines) - 1:
                lines[index] = ""
            else:
                del lines[index]
            return "\n".join(lines), True
        break
    return body, False


def normalize(text: str) -> tuple[str, bool]:
    return _normalize(text, preserve_detail_line=True)


def analysis_id(text: str) -> str:
    # 출력 모드가 달라도 같은 계약 본문은 같은 식별자를 쓴다.
    body, _ = _normalize(text, preserve_detail_line=False)
    return sha256((body + RULES_VERSION).encode("utf-8")).hexdigest()[:16]
