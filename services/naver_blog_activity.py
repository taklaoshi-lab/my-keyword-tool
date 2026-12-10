import html
import os
import re
from datetime import date, datetime, timedelta
import pandas as pd
import requests

from services.naver_hub import DEFAULT_BLOG_SEARCH_URL, _format_api_error

_TAG_RE = re.compile(r"<[^>]+>")


def _clean_html(text: str) -> str:
    return html.unescape(_TAG_RE.sub("", text or "")).strip()


def _parse_postdate(raw: str | None) -> date | None:
    if not raw or len(str(raw).strip()) != 8:
        return None
    try:
        return datetime.strptime(str(raw).strip(), "%Y%m%d").date()
    except ValueError:
        return None


def _fetch_blog_page(
    keyword: str,
    start: int,
    display: int,
    sort: str,
    client_id: str | None = None,
    client_secret: str | None = None,
    endpoint_url: str | None = None,
) -> dict:
    cid = (client_id or os.getenv("NCP_CLIENT_ID") or "").strip()
    csec = (client_secret or os.getenv("NCP_CLIENT_SECRET") or "").strip()
    url = (endpoint_url or os.getenv("NCP_BLOG_SEARCH_URL") or DEFAULT_BLOG_SEARCH_URL).strip()

    if not all([cid, csec]):
        raise ValueError("왼쪽 사이드바에서 NCP Client ID와 Client Secret을 입력하고 저장해주세요.")

    headers = {
        "X-NCP-APIGW-API-KEY-ID": cid,
        "X-NCP-APIGW-API-KEY": csec,
    }
    params = {
        "query": keyword.strip(),
        "start": start,
        "display": display,
        "sort": sort,
    }
    response = requests.get(url, headers=headers, params=params, timeout=15)
    if response.status_code != 200:
        raise RuntimeError(_format_api_error(response.status_code, response.text))
    return response.json()


def _extract_dates(items: list[dict]) -> list[date]:
    parsed: list[date] = []
    for item in items:
        dt = _parse_postdate(item.get("postdate"))
        if dt is not None:
            parsed.append(dt)
    return parsed


def _build_reliability_meta(method: str, sample_days: int) -> tuple[str, str]:
    """Return (short_label, detailed_explanation) for 30-day volume reliability."""
    if method == "exact":
        return (
            "정확 집계",
            "최신 100건 이내에서 30일 경계를 직접 확인한 정확한 수치입니다.",
        )
    if method == "binary_exact":
        return (
            "정확 집계",
            "최신 1,000건 이내에서 이진 탐색으로 30일 경계를 직접 확인한 정확한 수치입니다.",
        )
    if method == "capped_high":
        return (
            "당일 1,000건+ · 초고발행",
            "오늘 하루 발행량만 네이버 API 상한(1,000건)을 넘어 월 3만 건 이상 쏟아지는 초대형 레드오션입니다.",
        )
    if sample_days >= 10:
        return (
            f"{sample_days}일 표본 · 신뢰도 높음",
            f"최신 1,000번째 글이 {sample_days}일 전으로 표본 기간이 충분합니다 (예상 오차 ±10~20%).",
        )
    if sample_days >= 4:
        return (
            f"{sample_days}일 표본 · 신뢰도 보통",
            f"최신 1,000번째 글이 {sample_days}일 전 기준 일평균 역산치입니다 (예상 오차 ±20~30%).",
        )
    return (
        f"{max(sample_days, 1)}일 표본 · 참고용(변동 큼)",
        f"최근 {max(sample_days, 1)}일 발행량으로 한 달을 역산해 주말·이슈에 따른 오차(±30~50%)가 클 수 있습니다. 월 수천~1만 건대 경쟁 규모 파악용으로 참고하세요.",
    )


def estimate_30d_blog_volume(
    keyword: str,
    client_id: str | None = None,
    client_secret: str | None = None,
    endpoint_url: str | None = None,
    now: datetime | None = None,
) -> dict:
    """Estimate or exactly count blog posts published in the last 30 days using sort=date."""
    current_dt = now or datetime.now()
    today = current_dt.date()
    cutoff_30d = today - timedelta(days=29)
    fraction_of_today = max(0.2, min(1.0, (current_dt.hour + current_dt.minute / 60.0) / 24.0))

    api_calls = 0

    # Page 1: newest 100 posts
    p1 = _fetch_blog_page(keyword, 1, 100, "date", client_id, client_secret, endpoint_url)
    api_calls += 1
    total_docs = int(p1.get("total", 0))
    items_1 = p1.get("items", [])
    dates_1 = _extract_dates(items_1)

    if not dates_1:
        rel_short, rel_detail = _build_reliability_meta("exact", 30)
        return {
            "estimated_30d": 0,
            "display_text": "0건 (정확)",
            "method": "exact",
            "daily_avg": 0.0,
            "oldest_sampled_date": "-",
            "sampled_rank": 0,
            "sample_days": 30,
            "reliability_label": rel_short,
            "reliability_detail": rel_detail,
            "api_calls": api_calls,
            "total_docs": total_docs,
        }

    in_30d_p1 = sum(1 for d in dates_1 if d >= cutoff_30d)
    oldest_p1 = min(dates_1)

    # Exact count found within the first 100 posts
    if len(items_1) < 100 or oldest_p1 < cutoff_30d:
        rel_short, rel_detail = _build_reliability_meta("exact", 30)
        return {
            "estimated_30d": in_30d_p1,
            "display_text": f"{in_30d_p1:,}건 (정확)",
            "method": "exact",
            "daily_avg": round(in_30d_p1 / 30.0, 1),
            "oldest_sampled_date": oldest_p1.strftime("%Y-%m-%d"),
            "sampled_rank": len(items_1),
            "sample_days": 30,
            "reliability_label": rel_short,
            "reliability_detail": rel_detail,
            "api_calls": api_calls,
            "total_docs": total_docs,
        }

    # Check page 10 (ranks 901..1000) to see if 30d volume is >1,000 or between 100..1,000
    p10 = _fetch_blog_page(keyword, 901, 100, "date", client_id, client_secret, endpoint_url)
    api_calls += 1
    items_10 = p10.get("items", [])
    dates_10 = _extract_dates(items_10)

    if dates_10:
        deepest_rank = 900 + len(items_10)
        oldest_p10 = min(dates_10)

        if oldest_p10 >= cutoff_30d:
            # More than ~1,000 posts in the last 30 days -> extrapolate from elapsed days
            if oldest_p10 >= today:
                est = max(30000, int(round(deepest_rank / fraction_of_today * 30.0)))
                rel_short, rel_detail = _build_reliability_meta("capped_high", 1)
                return {
                    "estimated_30d": est,
                    "display_text": "30,000건+ (초고발행)",
                    "method": "capped_high",
                    "daily_avg": round(deepest_rank / fraction_of_today, 1),
                    "oldest_sampled_date": oldest_p10.strftime("%Y-%m-%d"),
                    "sampled_rank": deepest_rank,
                    "sample_days": 1,
                    "reliability_label": rel_short,
                    "reliability_detail": rel_detail,
                    "api_calls": api_calls,
                    "total_docs": total_docs,
                }

            span_days_int = max(1, (today - oldest_p10).days + 1)
            elapsed_days = (today - oldest_p10).days + fraction_of_today
            daily_avg = deepest_rank / elapsed_days
            est = int(round(daily_avg * 30.0))
            rel_short, rel_detail = _build_reliability_meta("extrapolated", span_days_int)
            return {
                "estimated_30d": est,
                "display_text": f"약 {est:,}건 (추정)",
                "method": "extrapolated",
                "daily_avg": round(daily_avg, 1),
                "oldest_sampled_date": oldest_p10.strftime("%Y-%m-%d"),
                "sampled_rank": deepest_rank,
                "sample_days": span_days_int,
                "reliability_label": rel_short,
                "reliability_detail": rel_detail,
                "api_calls": api_calls,
                "total_docs": total_docs,
            }

    # Cutoff is between page 2 and page 10 -> binary search pages 2..9 (at most 3 calls)
    lo, hi = 2, 10
    boundary_page = 10
    boundary_in_30d = sum(1 for d in dates_10 if d >= cutoff_30d) if dates_10 else 0
    boundary_oldest = min(dates_10) if dates_10 else oldest_p1

    while lo < hi:
        mid = (lo + hi) // 2
        start_idx = (mid - 1) * 100 + 1
        pm = _fetch_blog_page(keyword, start_idx, 100, "date", client_id, client_secret, endpoint_url)
        api_calls += 1
        items_m = pm.get("items", [])
        dates_m = _extract_dates(items_m)

        if not dates_m:
            hi = mid
            boundary_page = mid
            boundary_in_30d = 0
            continue

        in_30d_m = sum(1 for d in dates_m if d >= cutoff_30d)
        oldest_m = min(dates_m)

        if len(items_m) < 100 or oldest_m < cutoff_30d:
            # Boundary is on this page or earlier
            hi = mid
            boundary_page = mid
            boundary_in_30d = in_30d_m
            boundary_oldest = oldest_m
        else:
            # All items on mid page are still within 30 days -> look further right
            lo = mid + 1

    exact_count = (boundary_page - 1) * 100 + boundary_in_30d
    rel_short, rel_detail = _build_reliability_meta("binary_exact", 30)
    return {
        "estimated_30d": exact_count,
        "display_text": f"{exact_count:,}건 (정확)",
        "method": "binary_exact",
        "daily_avg": round(exact_count / 30.0, 1),
        "oldest_sampled_date": boundary_oldest.strftime("%Y-%m-%d"),
        "sampled_rank": boundary_page * 100,
        "sample_days": 30,
        "reliability_label": rel_short,
        "reliability_detail": rel_detail,
        "api_calls": api_calls,
        "total_docs": total_docs,
    }


def analyze_top_blog_freshness(
    keyword: str,
    top_n: int = 10,
    client_id: str | None = None,
    client_secret: str | None = None,
    endpoint_url: str | None = None,
    today: date | None = None,
) -> dict:
    """Analyze publication recency of top-ranking blog posts (sort=sim)."""
    ref_today = today or date.today()
    data = _fetch_blog_page(keyword, 1, top_n, "sim", client_id, client_secret, endpoint_url)
    items = data.get("items", [])

    rows: list[dict] = []
    top_items: list[dict] = []
    ages: list[int] = []

    for idx, item in enumerate(items, start=1):
        dt = _parse_postdate(item.get("postdate"))
        age_days = max(0, (ref_today - dt).days) if dt else None
        if age_days is not None:
            ages.append(age_days)
        clean_title = _clean_html(item.get("title", ""))
        clean_author = _clean_html(item.get("bloggername", ""))
        clean_summary = _clean_html(item.get("description", ""))
        post_url = str(item.get("link") or "").strip()
        post_date_str = dt.strftime("%Y-%m-%d") if dt else None
        rows.append(
            {
                "순위": idx,
                "제목": clean_title,
                "블로그명": clean_author,
                "작성일": post_date_str or "-",
                "경과일": age_days,
                "링크": post_url,
            }
        )
        top_items.append(
            {
                "rank": idx,
                "title": clean_title,
                "blogger_name": clean_author,
                "post_date": post_date_str,
                "age_days": age_days,
                "url": post_url or None,
                "summary": clean_summary or None,
            }
        )

    top_df = pd.DataFrame(rows, columns=["순위", "제목", "블로그명", "작성일", "경과일", "링크"])

    if not ages:
        return {
            "count": len(rows),
            "avg_age_days": None,
            "median_age_days": None,
            "within_30d_count": 0,
            "within_30d_ratio": 0.0,
            "within_90d_count": 0,
            "within_90d_ratio": 0.0,
            "freshness_grade": "데이터 없음",
            "top_df": top_df,
            "top_items": top_items,
            "api_calls": 1,
        }

    ages_sorted = sorted(ages)
    mid_i = len(ages_sorted) // 2
    median_age = (
        float(ages_sorted[mid_i])
        if len(ages_sorted) % 2 == 1
        else (ages_sorted[mid_i - 1] + ages_sorted[mid_i]) / 2.0
    )
    avg_age = sum(ages) / len(ages)
    within_30 = sum(1 for a in ages if a <= 30)
    within_90 = sum(1 for a in ages if a <= 90)
    ratio_30 = within_30 / len(ages) * 100.0
    ratio_90 = within_90 / len(ages) * 100.0

    if ratio_30 >= 50.0 or avg_age <= 45.0:
        grade = "최신 글 우대 (진입 기회 높음)"
    elif ratio_90 >= 50.0 or avg_age <= 150.0:
        grade = "보통 (최신성·품질 균형)"
    else:
        grade = "기존 글 고정 (상위권 경합 높음)"

    return {
        "count": len(ages),
        "avg_age_days": round(avg_age, 1),
        "median_age_days": round(median_age, 1),
        "within_30d_count": within_30,
        "within_30d_ratio": round(ratio_30, 1),
        "within_90d_count": within_90,
        "within_90d_ratio": round(ratio_90, 1),
        "freshness_grade": grade,
        "top_df": top_df,
        "top_items": top_items,
        "api_calls": 1,
    }
