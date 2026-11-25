import os
import pandas as pd
import requests

from services.google_autocomplete import classify_domain_type, summarize_domain_distribution

SERPER_SEARCH_URL = "https://google.serper.dev/search"


def _get_api_key(api_key: str | None) -> str:
    key = (api_key or os.getenv("SERPER_API_KEY") or "").strip()
    if not key:
        raise ValueError("왼쪽 사이드바 API 키 설정에서 Serper.dev API Key를 입력해주세요.")
    return key


def test_serper_connection(api_key: str | None = None) -> dict:
    """Test Serper.dev API connectivity with a minimal query."""
    try:
        key = _get_api_key(api_key)
    except ValueError as exc:
        return {"ok": False, "message": str(exc)}

    try:
        r = requests.post(
            SERPER_SEARCH_URL,
            headers={"X-API-KEY": key, "Content-Type": "application/json"},
            json={"q": "테스트", "gl": "kr", "hl": "ko", "num": 3},
            timeout=15,
        )
        if r.status_code in (401, 403):
            return {
                "ok": False,
                "message": f"Serper.dev 인증 실패 ({r.status_code}): API Key를 다시 확인해주세요.",
            }
        if r.status_code != 200:
            return {
                "ok": False,
                "message": f"Serper.dev API 오류 ({r.status_code}): {r.text[:250]}",
            }
        data = r.json()
        cnt = len(data.get("organic") or [])
        return {
            "ok": True,
            "message": f"Serper.dev 연결 성공! (테스트 검색 결과 {cnt}건 수신)",
        }
    except Exception as exc:
        return {"ok": False, "message": f"Serper.dev 연결 오류: {exc}"}


def parse_serper_response(data: dict) -> dict:
    """Parse Serper.dev JSON response into the unified Google SERP dict schema."""
    search_info = data.get("searchInformation") or {}
    total_raw = search_info.get("totalResults")
    web_count: int | None = None
    if total_raw is not None:
        try:
            web_count = int(str(total_raw).replace(",", ""))
        except ValueError:
            web_count = None

    organic_rows: list[dict] = []
    for idx, item in enumerate((data.get("organic") or [])[:10], start=1):
        link = str(item.get("link") or "")
        domain, site_type = classify_domain_type(link)
        organic_rows.append(
            {
                "순위": int(item.get("position") or idx),
                "제목": str(item.get("title") or "").strip(),
                "도메인": domain,
                "유형": site_type,
                "링크": link,
            }
        )

    organic_df = pd.DataFrame(organic_rows, columns=["순위", "제목", "도메인", "유형", "링크"])
    domain_dist_df = summarize_domain_distribution(organic_df)

    # Detect AI Overview or Featured Answer Box
    ai_obj = data.get("aiOverview") or data.get("ai_overview")
    answer_box = data.get("answerBox")
    has_ai_overview = bool(ai_obj)
    ai_overview_text = ""
    ai_refs_rows: list[dict] = []

    if isinstance(ai_obj, dict):
        ai_overview_text = str(ai_obj.get("text") or ai_obj.get("snippet") or "").strip()[:500]
        for ref in ai_obj.get("references") or ai_obj.get("sources") or []:
            if isinstance(ref, dict):
                ref_url = str(ref.get("link") or ref.get("url") or "")
                ref_dom, ref_type = classify_domain_type(ref_url)
                ai_refs_rows.append(
                    {
                        "출처": str(ref.get("title") or ref.get("source") or ref_dom),
                        "도메인": ref_dom,
                        "유형": ref_type,
                        "링크": ref_url,
                    }
                )
    elif isinstance(answer_box, dict):
        # Not strictly AI Overview, but capture featured answer text for reference
        ai_overview_text = str(answer_box.get("snippet") or answer_box.get("answer") or "").strip()[:300]

    ai_refs_df = pd.DataFrame(ai_refs_rows, columns=["출처", "도메인", "유형", "링크"])
    if not ai_refs_df.empty:
        ai_refs_df = ai_refs_df.drop_duplicates(subset=["링크", "도메인"]).reset_index(drop=True)

    paa_list = [
        str(item.get("question") or "").strip()
        for item in (data.get("peopleAlsoAsk") or [])
        if isinstance(item, dict) and str(item.get("question") or "").strip()
    ]
    related_searches = [
        str(item.get("query") or "").strip()
        for item in (data.get("relatedSearches") or [])
        if isinstance(item, dict) and str(item.get("query") or "").strip()
    ]

    return {
        "provider": "Serper.dev",
        "web_results_count": web_count,
        "organic_df": organic_df,
        "domain_dist_df": domain_dist_df,
        "has_ai_overview": has_ai_overview,
        "ai_overview_text": ai_overview_text,
        "ai_overview_refs_df": ai_refs_df,
        "paa_list": paa_list,
        "related_searches": related_searches,
    }


def get_google_serp_serper(
    keyword: str,
    api_key: str | None = None,
    gl: str = "kr",
    hl: str = "ko",
    num: int = 10,
) -> dict:
    """Fetch Google SERP results (TOP 10, domain distribution, PAA, related searches) via Serper.dev."""
    key = _get_api_key(api_key)
    response = requests.post(
        SERPER_SEARCH_URL,
        headers={"X-API-KEY": key, "Content-Type": "application/json"},
        json={"q": keyword.strip(), "gl": gl, "hl": hl, "num": num},
        timeout=20,
    )
    if response.status_code in (401, 403):
        raise RuntimeError(
            f"Serper.dev 인증 실패 ({response.status_code}): API Key를 다시 확인해주세요."
        )
    if response.status_code != 200:
        raise RuntimeError(f"Serper.dev API 오류 ({response.status_code}): {response.text[:300]}")
    return parse_serper_response(response.json())
