import time
import requests
import pandas as pd

AUTOCOMPLETE_URL = "https://ac.search.naver.com/nx/ac"

KOREAN_CONSONANTS: list[str] = [
    "ㄱ", "ㄴ", "ㄷ", "ㄹ", "ㅁ", "ㅂ", "ㅅ",
    "ㅇ", "ㅈ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ",
]

_DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.naver.com/",
}


def get_autocomplete_keywords(keyword: str, timeout: int = 10) -> list[str]:
    """Fetch Naver search autocomplete suggestions for a single query string."""
    q = keyword.strip()
    if not q:
        return []

    params = {
        "q": q,
        "con": "1",
        "frm": "nv",
        "ans": "2",
        "r_format": "json",
        "r_enc": "UTF-8",
        "r_unicode": "0",
        "t_koreng": "1",
        "run": "2",
        "rev": "4",
        "q_enc": "UTF-8",
        "st": "100",
    }

    response = requests.get(
        AUTOCOMPLETE_URL,
        headers=_DEFAULT_HEADERS,
        params=params,
        timeout=timeout,
    )
    if response.status_code != 200:
        raise RuntimeError(
            f"네이버 자동완성 API 오류 ({response.status_code}): {response.text[:200]}"
        )

    data = response.json()
    items = data.get("items", [])
    results: list[str] = []
    seen: set[str] = set()

    for group in items:
        if not isinstance(group, list):
            continue
        for entry in group:
            if isinstance(entry, list) and entry:
                kw = str(entry[0]).strip()
                if kw and kw not in seen:
                    seen.add(kw)
                    results.append(kw)

    return results


def collect_autocomplete_keywords(
    keyword: str,
    expand_consonants: bool = False,
    delay: float = 0.08,
) -> pd.DataFrame:
    """Collect Naver autocomplete keywords, optionally expanding with ㄱ~ㅎ consonants."""
    base_kw = keyword.strip()
    if not base_kw:
        return pd.DataFrame(columns=["순번", "자동완성키워드", "수집구분"])

    queries: list[tuple[str, str]] = [(base_kw, "기본")]
    if expand_consonants:
        for ch in KOREAN_CONSONANTS:
            queries.append((f"{base_kw} {ch}", f"확장({ch})"))

    rows: list[dict] = []
    seen_norm: set[str] = set()

    for idx, (q, source_label) in enumerate(queries):
        suggestions = get_autocomplete_keywords(q)
        for kw in suggestions:
            norm = kw.replace(" ", "").lower()
            if norm not in seen_norm:
                seen_norm.add(norm)
                rows.append(
                    {
                        "순번": len(rows) + 1,
                        "자동완성키워드": kw,
                        "수집구분": source_label,
                    }
                )
        if expand_consonants and idx < len(queries) - 1 and delay > 0:
            time.sleep(delay)

    return pd.DataFrame(rows, columns=["순번", "자동완성키워드", "수집구분"])
