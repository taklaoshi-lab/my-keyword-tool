import time
from urllib.parse import parse_qs, urlparse
import pandas as pd
import requests

GOOGLE_AUTOCOMPLETE_URL = "https://suggestqueries.google.com/complete/search"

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
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
}

_NEWS_DOMAINS = (
    "chosun.com", "joongang.co.kr", "donga.com", "hani.co.kr", "khan.co.kr",
    "yna.co.kr", "ytn.co.kr", "kbs.co.kr", "mbc.co.kr", "sbs.co.kr",
    "mk.co.kr", "hankyung.com", "mt.co.kr", "sedaily.com", "newsis.com",
    "news1.kr", "edaily.co.kr", "zdnet.co.kr", "etnews.com", "hankookilbo.com",
    "fnnews.com", "heraldcorp.com", "asiae.co.kr", "nocutnews.co.kr",
)

_COMMERCE_DOMAINS = (
    "coupang.com", "shopping.naver.com", "smartstore.naver.com", "brand.naver.com",
    "11st.co.kr", "gmarket.co.kr", "auction.co.kr", "oliveyoung.co.kr",
    "musinsa.com", "kurly.com", "ssg.com", "amazon.com", "aliexpress.com",
)

_COMMUNITY_DOMAINS = (
    "instagram.com", "facebook.com", "threads.net", "x.com", "twitter.com",
    "reddit.com", "dcinside.com", "clien.net", "ppomppu.co.kr", "fmkorea.com",
    "theqoo.net", "ruliweb.com", "blind.com", "teamblind.com", "quora.com",
)


def unwrap_google_url(url: str) -> str:
    """Unwrap Google /url?q=... redirect URLs into the real destination URL."""
    raw = (url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    if parsed.netloc.lower().endswith("google.com") and parsed.path == "/url":
        qs = parse_qs(parsed.query)
        target = (qs.get("q") or qs.get("url") or [None])[0]
        if target:
            return str(target).strip()
    return raw


def extract_domain(url_or_domain: str) -> str:
    raw = unwrap_google_url(url_or_domain)
    if not raw:
        return ""
    if "://" in raw:
        host = urlparse(raw).netloc.lower()
    else:
        host = raw.split("/")[0].lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def classify_domain_type(url_or_domain: str) -> tuple[str, str]:
    """Return (clean_domain, site_type_korean) for Google SERP domain analysis."""
    domain = extract_domain(url_or_domain)
    if not domain:
        return "", "기타"

    if domain.endswith("tistory.com"):
        return domain, "티스토리"
    if domain in ("blog.naver.com", "m.blog.naver.com"):
        return domain, "네이버 블로그"
    if domain in ("cafe.naver.com", "m.cafe.naver.com"):
        return domain, "네이버 카페"
    if domain in ("kin.naver.com", "m.kin.naver.com"):
        return domain, "네이버 지식iN"
    if domain.endswith("naver.com"):
        return domain, "네이버 서비스"
    if domain.endswith(("youtube.com", "youtu.be")):
        return domain, "유튜브"
    if domain.endswith(("namu.wiki", "wikipedia.org")):
        return domain, "위키/백과"
    if domain.endswith(("velog.io", "brunch.co.kr", "medium.com", "blogspot.com")):
        return domain, "외부 블로그"
    if domain.endswith(_COMMERCE_DOMAINS):
        return domain, "쇼핑/커머스"
    if domain.endswith(_COMMUNITY_DOMAINS):
        return domain, "SNS/커뮤니티"
    if domain.endswith((".go.kr", ".or.kr", ".ac.kr", ".gov", ".edu")):
        return domain, "공공/기관/교육"
    if domain.endswith(_NEWS_DOMAINS):
        return domain, "언론/뉴스"
    return domain, "일반 웹/워드프레스"


def summarize_domain_distribution(organic_df: pd.DataFrame) -> pd.DataFrame:
    """Summarize domain type counts and percentage shares from an organic TOP 10 table."""
    if organic_df.empty or "유형" not in organic_df.columns:
        return pd.DataFrame(columns=["유형", "개수", "비중(%)"])

    counts = organic_df["유형"].value_counts()
    total = int(counts.sum())
    rows = [
        {
            "유형": str(site_type),
            "개수": int(cnt),
            "비중(%)": round(int(cnt) / max(total, 1) * 100.0, 1),
        }
        for site_type, cnt in counts.items()
    ]
    return pd.DataFrame(rows, columns=["유형", "개수", "비중(%)"])


def get_google_autocomplete(
    keyword: str,
    hl: str = "ko",
    gl: str = "kr",
    timeout: int = 10,
) -> list[str]:
    """Fetch free Google search autocomplete suggestions for a single query."""
    q = keyword.strip()
    if not q:
        return []

    params = {
        "client": "chrome",
        "hl": hl,
        "gl": gl,
        "q": q,
    }
    response = requests.get(
        GOOGLE_AUTOCOMPLETE_URL,
        headers=_DEFAULT_HEADERS,
        params=params,
        timeout=timeout,
    )
    if response.status_code != 200:
        raise RuntimeError(f"구글 자동완성 조회 오류 ({response.status_code})")

    data = response.json()
    suggestions = data[1] if isinstance(data, list) and len(data) > 1 and isinstance(data[1], list) else []

    results: list[str] = []
    seen: set[str] = set()
    for item in suggestions:
        kw = str(item).strip()
        if kw and kw.lower() not in seen:
            seen.add(kw.lower())
            results.append(kw)
    return results


def collect_google_autocomplete(
    keyword: str,
    expand_consonants: bool = False,
    hl: str = "ko",
    gl: str = "kr",
    delay: float = 0.08,
) -> pd.DataFrame:
    """Collect free Google autocomplete keywords, optionally expanding with ㄱ~ㅎ consonants."""
    base_kw = keyword.strip()
    if not base_kw:
        return pd.DataFrame(columns=["순번", "구글자동완성키워드", "수집구분"])

    queries: list[tuple[str, str]] = [(base_kw, "기본")]
    if expand_consonants:
        for ch in KOREAN_CONSONANTS:
            queries.append((f"{base_kw} {ch}", f"확장({ch})"))

    rows: list[dict] = []
    seen_norm: set[str] = set()

    for idx, (q, source_label) in enumerate(queries):
        suggestions = get_google_autocomplete(q, hl=hl, gl=gl)
        for kw in suggestions:
            norm = kw.replace(" ", "").lower()
            if norm not in seen_norm:
                seen_norm.add(norm)
                rows.append(
                    {
                        "순번": len(rows) + 1,
                        "구글자동완성키워드": kw,
                        "수집구분": source_label,
                    }
                )
        if expand_consonants and idx < len(queries) - 1 and delay > 0:
            time.sleep(delay)

    return pd.DataFrame(rows, columns=["순번", "구글자동완성키워드", "수집구분"])
