import pytest

from glossary.terms import explain

_HUG = "https://www.khug.or.kr/hug/web/ig/dr/igdr000001.jsp"


@pytest.mark.parametrize(
    ("asked", "base"),
    [
        ("근저당권", "근저당"),
        ("근저당권설정", "근저당"),
        (" 근저당권설정 ", "근저당"),
        ("가압류등기", "가압류"),
        ("임의경매개시결정", "경매개시결정"),
        ("강제경매개시결정", "경매개시결정"),
        ("가처분", "가처분"),
        ("압류", "압류"),
    ],
)
def test_registry_wording_finds_same_explanation(asked, base):
    (got,) = explain([asked])
    (expected,) = explain([base])
    assert got["term"] == asked
    assert "unknown" not in got
    assert got["plain"] == expected["plain"]
    assert got["source"] == expected["source"]


@pytest.mark.parametrize("term", ["압류", "가압류", "가처분", "경매개시결정"])
def test_hug_rights_infringement_terms_cite_hug(term):
    (got,) = explain([term])
    assert got["source"] == _HUG
    assert "HUG" in got["plain"]


@pytest.mark.parametrize("term", ["소유권보존", "소유권이전", "전세권", "가상용어", "", "권"])
def test_terms_without_official_source_stay_unknown(term):
    assert explain([term]) == [{"term": term, "plain": None, "source": None, "unknown": True}]
