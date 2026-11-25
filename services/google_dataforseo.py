import os
import pandas as pd
import requests

from services.google_autocomplete import (
    classify_domain_type,
    summarize_domain_distribution,
    unwrap_google_url,
)

DATAFORSEO_BASE_URL = "https://api.dataforseo.com/v3"
KR_LOCATION_CODE = 2410
KR_LANGUAGE_CODE = "ko"
USD_TO_KRW_REF = 1400

_COMPETITION_MAP = {
    "LOW": "낮음",
    "MEDIUM": "중간",
    "HIGH": "높음",
}


def _get_auth(login: str | None, password: str | None) -> tuple[str, str]:
    user = (login or os.getenv("DATAFORSEO_LOGIN") or "").strip()
    pwd = (password or os.getenv("DATAFORSEO_PASSWORD") or "").strip()
    if not all([user, pwd]):
        raise ValueError("왼쪽 사이드바 API 키 설정에서 DataForSEO Login과 Password를 입력해주세요.")
    return user, pwd


def _check_response(response: requests.Response, label: str) -> dict:
    if response.status_code == 401:
        raise RuntimeError(
            f"DataForSEO {label} 인증 실패 (401): Login(이메일) 또는 API Password를 다시 확인해주세요."
        )
    if response.status_code == 402:
        raise RuntimeError(
            f"DataForSEO {label} 잔액 부족 (402): DataForSEO 계정의 크레딧 잔액을 확인해주세요."
        )
    if response.status_code != 200:
        raise RuntimeError(f"DataForSEO {label} API 오류 ({response.status_code}): {response.text[:300]}")

    payload = response.json()
    if payload.get("status_code") != 20000:
        raise RuntimeError(
            f"DataForSEO {label} 요청 오류 ({payload.get('status_code')}): {payload.get('status_message')}"
        )
    tasks = payload.get("tasks") or []
    if tasks and tasks[0].get("status_code") not in (20000, None):
        raise RuntimeError(
            f"DataForSEO {label} 작업 오류 ({tasks[0].get('status_code')}): {tasks[0].get('status_message')}"
        )
    return payload


def test_dataforseo_connection(
    login: str | None = None,
    password: str | None = None,
) -> dict:
    """Verify DataForSEO credentials and return remaining account credit balance."""
    try:
        auth = _get_auth(login, password)
    except ValueError as exc:
        return {"ok": False, "balance": None, "message": str(exc)}

    try:
        r = requests.get(f"{DATAFORSEO_BASE_URL}/appendix/user_data", auth=auth, timeout=15)
        payload = _check_response(r, "계정 확인")
        tasks = payload.get("tasks") or []
        results = tasks[0].get("result") or [] if tasks else []
        money = (results[0].get("money") or {}) if results else {}
        balance = money.get("balance")
        bal_txt = f"${float(balance):,.4f}" if balance is not None else "확인 불가"
        return {
            "ok": True,
            "balance": float(balance) if balance is not None else None,
            "message": f"DataForSEO 연결 성공! (남은 잔액: {bal_txt})",
        }
    except Exception as exc:
        return {"ok": False, "balance": None, "message": str(exc)}


def parse_dataforseo_volume_response(payload: dict, keyword: str) -> dict:
    """Parse DataForSEO google_ads/search_volume/live payload into structured metrics & 12m trend."""
    tasks = payload.get("tasks") or []
    items = tasks[0].get("result") or [] if tasks else []

    target_norm = keyword.replace(" ", "").lower()
    matched = None
    for item in items:
        kw = str(item.get("keyword", "")).replace(" ", "").lower()
        if kw == target_norm:
            matched = item
            break
    if matched is None and items:
        matched = items[0]

    if not matched:
        return {
            "keyword": keyword,
            "search_volume": 0,
            "cpc_usd": 0.0,
            "cpc_krw": 0,
            "competition": "-",
            "competition_index": 0,
            "monthly_df": pd.DataFrame(columns=["기간", "검색량", "월별비율(%)"]),
        }

    vol = int(matched.get("search_volume") or 0)
    cpc = float(matched.get("cpc") or 0.0)
    comp_raw = str(matched.get("competition") or "").upper()
    comp_ko = _COMPETITION_MAP.get(comp_raw, comp_raw or "-")
    comp_idx = int(matched.get("competition_index") or 0)

    monthly_raw = matched.get("monthly_searches") or []
    m_rows = []
    for m in monthly_raw:
        y = int(m.get("year") or 0)
        mo = int(m.get("month") or 0)
        sv = int(m.get("search_volume") or 0)
        if y and mo:
            m_rows.append({"기간": f"{y:04d}-{mo:02d}", "검색량": sv})

    monthly_df = pd.DataFrame(m_rows, columns=["기간", "검색량"])
    if not monthly_df.empty:
        monthly_df = monthly_df.sort_values("기간").reset_index(drop=True)
        total_year = int(monthly_df["검색량"].sum())
        monthly_df["월별비율(%)"] = (
            (monthly_df["검색량"] / max(total_year, 1) * 100.0).round(1)
        )
    else:
        monthly_df["월별비율(%)"] = []

    return {
        "keyword": str(matched.get("keyword") or keyword),
        "search_volume": vol,
        "cpc_usd": round(cpc, 2),
        "cpc_krw": int(round(cpc * USD_TO_KRW_REF)),
        "competition": comp_ko,
        "competition_index": comp_idx,
        "monthly_df": monthly_df,
    }


def get_google_keyword_metrics(
    keyword: str,
    login: str | None = None,
    password: str | None = None,
    location_code: int = KR_LOCATION_CODE,
    language_code: str = KR_LANGUAGE_CODE,
) -> dict:
    """Fetch Google monthly search volume, CPC, competition, and 12-month trend via DataForSEO."""
    auth = _get_auth(login, password)
    body = [
        {
            "keywords": [keyword.strip()],
            "location_code": location_code,
            "language_code": language_code,
            "search_partners": False,
        }
    ]
    r = requests.post(
        f"{DATAFORSEO_BASE_URL}/keywords_data/google_ads/search_volume/live",
        auth=auth,
        json=body,
        timeout=25,
    )
    payload = _check_response(r, "검색량/CPC")
    return parse_dataforseo_volume_response(payload, keyword.strip())


def parse_dataforseo_related_response(payload: dict, limit: int = 30) -> pd.DataFrame:
    """Parse DataForSEO keywords_for_keywords/live payload into a sorted DataFrame."""
    tasks = payload.get("tasks") or []
    items = tasks[0].get("result") or [] if tasks else []

    rows = []
    for item in items:
        kw = str(item.get("keyword") or "").strip()
        if not kw:
            continue
        vol = int(item.get("search_volume") or 0)
        cpc = float(item.get("cpc") or 0.0)
        comp_raw = str(item.get("competition") or "").upper()
        comp_ko = _COMPETITION_MAP.get(comp_raw, comp_raw or "-")
        comp_idx = int(item.get("competition_index") or 0)
        rows.append(
            {
                "키워드": kw,
                "월간검색량": vol,
                "CPC($)": round(cpc, 2),
                "예상CPC(원)": int(round(cpc * USD_TO_KRW_REF)),
                "경쟁정도": comp_ko,
                "경쟁지수": comp_idx,
            }
        )

    df = pd.DataFrame(rows, columns=["키워드", "월간검색량", "CPC($)", "예상CPC(원)", "경쟁정도", "경쟁지수"])
    if not df.empty:
        df = df.sort_values(by=["월간검색량", "CPC($)"], ascending=[False, False])
        df["_norm"] = df["키워드"].str.replace(" ", "", regex=False).str.lower()
        df = df.drop_duplicates(subset=["_norm"], keep="first").drop(columns=["_norm"])
        df = df.head(limit).reset_index(drop=True)
    return df


def get_google_related_keywords(
    keyword: str,
    login: str | None = None,
    password: str | None = None,
    location_code: int = KR_LOCATION_CODE,
    language_code: str = KR_LANGUAGE_CODE,
    limit: int = 30,
) -> pd.DataFrame:
    """Fetch related Google Ads keywords with search volume and CPC via DataForSEO."""
    auth = _get_auth(login, password)
    body = [
        {
            "keywords": [keyword.strip()],
            "location_code": location_code,
            "language_code": language_code,
            "search_partners": False,
        }
    ]
    r = requests.post(
        f"{DATAFORSEO_BASE_URL}/keywords_data/google_ads/keywords_for_keywords/live",
        auth=auth,
        json=body,
        timeout=25,
    )
    payload = _check_response(r, "연관 키워드")
    return parse_dataforseo_related_response(payload, limit=limit)


def parse_dataforseo_serp_response(payload: dict) -> dict:
    """Parse DataForSEO Google Organic Advanced SERP response into unified SERP dict."""
    tasks = payload.get("tasks") or []
    results = tasks[0].get("result") or [] if tasks else []
    res0 = results[0] if results else {}

    web_count = res0.get("se_results_count")
    items = res0.get("items") or []

    organic_rows: list[dict] = []
    has_ai_overview = False
    ai_overview_text = ""
    ai_refs_rows: list[dict] = []
    paa_list: list[str] = []
    related_searches: list[str] = []

    for item in items:
        itype = str(item.get("type") or "")
        if itype == "organic" and len(organic_rows) < 10:
            raw_url = unwrap_google_url(str(item.get("url") or ""))
            fallback_dom = str(item.get("domain") or "").strip()
            domain, site_type = classify_domain_type(raw_url or fallback_dom)
            if domain == "google.com" and fallback_dom and "google.com" not in fallback_dom.lower():
                domain, site_type = classify_domain_type(fallback_dom)
            organic_rows.append(
                {
                    "순위": len(organic_rows) + 1,
                    "제목": str(item.get("title") or "").strip(),
                    "도메인": domain,
                    "유형": site_type,
                    "링크": raw_url,
                }
            )
        elif itype == "ai_overview":
            has_ai_overview = True
            text_parts = []
            if item.get("text"):
                text_parts.append(str(item["text"]))
            for sub in item.get("items") or []:
                if isinstance(sub, dict) and sub.get("text"):
                    text_parts.append(str(sub["text"]))
                for ref in (sub.get("references") or []) if isinstance(sub, dict) else []:
                    ref_url = unwrap_google_url(str(ref.get("url") or ""))
                    ref_dom, ref_type = classify_domain_type(ref_url or str(ref.get("domain") or ""))
                    ai_refs_rows.append(
                        {
                            "출처": str(ref.get("source") or ref.get("title") or ref_dom),
                            "도메인": ref_dom,
                            "유형": ref_type,
                            "링크": ref_url,
                        }
                    )
            for ref in item.get("references") or []:
                ref_url = unwrap_google_url(str(ref.get("url") or ""))
                ref_dom, ref_type = classify_domain_type(ref_url or str(ref.get("domain") or ""))
                ai_refs_rows.append(
                    {
                        "출처": str(ref.get("source") or ref.get("title") or ref_dom),
                        "도메인": ref_dom,
                        "유형": ref_type,
                        "링크": ref_url,
                    }
                )
            ai_overview_text = " ".join(text_parts).strip()[:500]
        elif itype == "people_also_ask":
            for sub in item.get("items") or []:
                q = str(sub.get("title") or sub.get("question") or "").strip()
                if q and q not in paa_list:
                    paa_list.append(q)
        elif itype == "related_searches":
            for sub in item.get("items") or []:
                rq = str(sub).strip() if isinstance(sub, str) else str(sub.get("title") or "").strip()
                if rq and rq not in related_searches:
                    related_searches.append(rq)

    organic_df = pd.DataFrame(organic_rows, columns=["순위", "제목", "도메인", "유형", "링크"])
    domain_dist_df = summarize_domain_distribution(organic_df)

    ai_refs_df = pd.DataFrame(ai_refs_rows, columns=["출처", "도메인", "유형", "링크"])
    if not ai_refs_df.empty:
        ai_refs_df = ai_refs_df.drop_duplicates(subset=["링크", "도메인"]).reset_index(drop=True)

    return {
        "provider": "DataForSEO",
        "web_results_count": int(web_count) if web_count is not None else None,
        "organic_df": organic_df,
        "domain_dist_df": domain_dist_df,
        "has_ai_overview": has_ai_overview,
        "ai_overview_text": ai_overview_text,
        "ai_overview_refs_df": ai_refs_df,
        "paa_list": paa_list,
        "related_searches": related_searches,
    }


def get_google_serp_dataforseo(
    keyword: str,
    login: str | None = None,
    password: str | None = None,
    location_code: int = KR_LOCATION_CODE,
    language_code: str = KR_LANGUAGE_CODE,
    depth: int = 10,
) -> dict:
    """Fetch live Google Organic SERP (TOP 10, web results count, AI Overview, PAA) via DataForSEO."""
    auth = _get_auth(login, password)
    body = [
        {
            "keyword": keyword.strip(),
            "location_code": location_code,
            "language_code": language_code,
            "device": "desktop",
            "os": "windows",
            "depth": depth,
            "load_async_ai_overview": True,
        }
    ]
    r = requests.post(
        f"{DATAFORSEO_BASE_URL}/serp/google/organic/live/advanced",
        auth=auth,
        json=body,
        timeout=35,
    )
    payload = _check_response(r, "구글 SERP")
    return parse_dataforseo_serp_response(payload)
