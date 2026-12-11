from core.criteria import HUG_H4_MARKERS


SENIOR_PREFIXES = ("근저당권", "전세권", "임차권", "주택임차권")
AMENDMENT_MARKERS = ("변경", "이전", "경정")


def is_cancellation(purpose: str) -> bool:
    return purpose.endswith("말소")


def is_senior_base(purpose: str) -> bool:
    return (
        purpose.startswith(SENIOR_PREFIXES)
        and not any(marker in purpose for marker in AMENDMENT_MARKERS)
        and not is_cancellation(purpose)
    )


def is_senior_amendment(purpose: str) -> bool:
    return (
        any(prefix in purpose for prefix in SENIOR_PREFIXES)
        and any(marker in purpose for marker in AMENDMENT_MARKERS)
        and not is_cancellation(purpose)
    )


def is_known_eulgu(purpose: str) -> bool:
    return is_cancellation(purpose) or is_senior_base(purpose) or is_senior_amendment(purpose)


def is_known_gapgu(purpose: str, raw: str) -> bool:
    return (
        is_cancellation(purpose)
        or purpose.startswith(("소유권보존", "소유권이전"))
        or "신탁" in purpose or "신탁" in raw
        or any(marker in purpose for marker in HUG_H4_MARKERS)
    )
