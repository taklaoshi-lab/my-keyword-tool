import html
import json
import os
import re
from datetime import date, datetime, timedelta
from urllib.parse import quote
import pandas as pd
import requests

from services.naver_cafe_activity import parse_korean_relative_age_days
from services.naver_hub import DEFAULT_BLOG_SEARCH_URL, _format_api_error

_TAG_RE = re.compile(r"<[^>]+>")
SECTION_BLOG_SEARCH_URL = "https://section.blog.naver.com/ajax/SearchList.naver"
NAVER_WEB_BLOG_SEARCH_URL = "https://search.naver.com/search.naver"
_WEB_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
}
_BLOG_NEXT_URL_RE = re.compile(
    r"https://s\.search\.naver\.com/p/(?:blog|review)/\d+/search\.naver[^\s\"'<>\\]+"
)
_BLOG_POST_LINK_RE = re.compile(r'href="(https://blog\.naver\.com/[^"/?#]+/\d+)"')
_BLOG_DATE_TEXT_RE = re.compile(
    r">(\d+분 전|\d+시간 전|어제|\d+일 전|\d+주 전|\d{4}\.\d{2}\.\d{2}\.?)<"
)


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
    if method == "section_exact":
        return (
            "정확 집계 (1/25 대응)",
            "네이버 블로그 섹션 최근 30일 기간 조회(1,000건 미만)로 직접 확인한 정확한 수치입니다.",
        )
    if method == "section_split_exact":
        return (
            "30일 분할 정확 (1/25 대응)",
            "최근 30일을 10일씩 3구간으로 나누어 전수 합산한 정확한 수치입니다 (월 3,000건 이하 정확 집계).",
        )
    if method == "section_3d_extrapolated":
        return (
            "3일 표본 · 신뢰도 보통 (1/25 대응)",
            "최근 완료된 3일간(어제~3일 전) 블로그 발행 속도를 30일로 환산한 추정치입니다.",
        )
    if method == "section_1d_extrapolated":
        return (
            "1일 표본 · 참고용 (1/25 대응)",
            "어제 하루치 블로그 발행량을 30일로 환산한 추정치입니다 (월 1만~3만 건대 초대형 키워드).",
        )
    if method == "web_tab_exact":
        return (
            "웹 블로그탭 정확 (1/25 폴백)",
            "네이버 웹 블로그탭 최근 1개월 최신순 결과를 전수 확인한 수치입니다.",
        )
    if method == "web_tab_extrapolated":
        return (
            f"{max(sample_days, 1)}일 표본 · 웹 폴백 (1/25 대응)",
            f"네이버 웹 블로그탭 최신순 표본({max(sample_days, 1)}일)으로 30일 발행량을 환산한 추정치입니다.",
        )
    if method == "capped_high":
        return (
            "당일 1,000건+ · 초고발행",
            "하루 발행량만 1,000건을 넘어 월 3만 건 이상 쏟아지는 초대형 레드오션입니다.",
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


def _is_ncp_spec_limit_error(exc: Exception) -> bool:
    """Detect NCP Search API 2027-01-25 spec restriction errors (400 / sort=date / display>20 / start>181)."""
    msg = str(exc).lower()
    if "(400)" in msg or "400" in msg and ("display" in msg or "start" in msg or "sort" in msg or "invalid" in msg):
        return True
    if "invalid display" in msg or "invalid start" in msg or "invalid sort" in msg:
        return True
    return False


def _query_section_blog_count(
    keyword: str,
    start_date: str = "",
    end_date: str = "",
    order_by: str = "recentdate",
    timeout: int = 12,
) -> int:
    """Query Naver Blog Section web search endpoint and return totalCount (capped at 1,000 per query)."""
    kw = keyword.strip()
    headers = {
        **_WEB_HEADERS,
        "Referer": (
            "https://section.blog.naver.com/Search/Post.naver"
            f"?pageNo=1&rangeType=ALL&orderBy={order_by}&keyword={quote(kw)}"
        ),
    }
    params = {
        "countPerPage": 7,
        "currentPage": 1,
        "endDate": end_date,
        "keyword": kw,
        "orderBy": order_by,
        "startDate": start_date,
        "type": "post",
    }
    resp = requests.get(SECTION_BLOG_SEARCH_URL, headers=headers, params=params, timeout=timeout)
    if resp.status_code != 200:
        raise RuntimeError(f"네이버 블로그 섹션 검색 오류 ({resp.status_code})")
    raw = resp.text.strip()
    if raw.startswith(")]}',"):
        raw = raw[5:].strip()
    data = json.loads(raw)
    result = data.get("result")
    if not isinstance(result, dict) or "totalCount" not in result:
        raise RuntimeError("네이버 블로그 섹션 응답 형식 오류")
    return int(result.get("totalCount") or 0)


def _extract_web_blog_cards(html_chunk: str) -> list[dict]:
    cards: list[dict] = []
    parts = re.split(r'<div class="view_wrap">', html_chunk)
    if len(parts) > 1:
        for chunk in parts[1:]:
            t_m = re.search(r'class="title_link"[^>]*href="([^"]+)"', chunk, re.S)
            if not t_m:
                t_m = re.search(r'href="([^"]+)"[^>]*class="title_link"', chunk, re.S)
            d_m = re.search(r'<span class="sub"[^>]*>([^<]+)</span>', chunk)
            if t_m:
                cards.append(
                    {
                        "link": html.unescape(t_m.group(1)).strip(),
                        "date": html.unescape(d_m.group(1)).strip() if d_m else "",
                    }
                )
        if cards:
            return cards

    links = list(dict.fromkeys(_BLOG_POST_LINK_RE.findall(html_chunk)))
    dates = _BLOG_DATE_TEXT_RE.findall(html_chunk)
    for idx, link in enumerate(links):
        cards.append({"link": link, "date": dates[idx] if idx < len(dates) else ""})
    return cards


def _estimate_30d_blog_volume_web_tab(
    keyword: str,
    max_pages: int = 6,
    now: datetime | None = None,
    timeout: int = 12,
) -> dict:
    """Fallback 30-day blog estimator using Naver Web Blog tab (ssc=tab.blog.all, so:dd, p:1m)."""
    current_dt = now or datetime.now()
    r = requests.get(
        NAVER_WEB_BLOG_SEARCH_URL,
        headers=_WEB_HEADERS,
        params={
            "ssc": "tab.blog.all",
            "query": keyword.strip(),
            "sm": "tab_opt",
            "nso": "so:dd,p:1m",
        },
        timeout=timeout,
    )
    if r.status_code != 200:
        raise RuntimeError(f"네이버 웹 블로그탭 조회 오류 ({r.status_code})")

    calls = 1
    html_p1 = r.text
    cards = _extract_web_blog_cards(html_p1)
    seen = {c["link"] for c in cards}

    next_matches = _BLOG_NEXT_URL_RE.findall(html_p1)
    cur_url = html.unescape(next_matches[0]) if next_matches else ""

    pages = 1
    while cur_url and pages < max_pages:
        rp = requests.get(
            cur_url,
            headers={**_WEB_HEADERS, "Referer": "https://search.naver.com/"},
            timeout=timeout,
        )
        calls += 1
        if rp.status_code != 200 or not rp.text.strip().startswith("{"):
            break
        data = rp.json()
        col = data.get("collection") or []
        chunk = col[0].get("html", "") if col and isinstance(col[0], dict) else ""
        added = 0
        for c in _extract_web_blog_cards(chunk):
            if c["link"] not in seen:
                seen.add(c["link"])
                cards.append(c)
                added += 1
        pages += 1
        cur_url = data.get("url") or ""
        if added == 0:
            cur_url = ""
            break

    truncated = bool(cur_url) and pages >= max_pages
    count = len(cards)
    if truncated and count > 0:
        tail_ages = [
            age
            for c in cards[-10:]
            if (age := parse_korean_relative_age_days(c["date"], current_dt)) is not None
        ]
        oldest_age = max(tail_ages) if tail_ages else 1.0
        eff_days = max(oldest_age, 0.25)
        daily_avg = count / eff_days
        est = int(round(daily_avg * 30.0))
        sample_days = max(1, int(round(eff_days)))
        if est >= 30000:
            method = "capped_high"
            display_text = "30,000건+ (초고발행)"
        else:
            method = "web_tab_extrapolated"
            display_text = f"약 {est:,}건 (추정)"
        oldest_label = cards[-1]["date"] if cards else "-"
    else:
        est = count
        daily_avg = count / 30.0
        sample_days = 30
        method = "web_tab_exact"
        display_text = f"{est:,}건 (정확)"
        oldest_label = cards[-1]["date"] if cards else "-"

    rel_short, rel_detail = _build_reliability_meta(method, sample_days)
    return {
        "estimated_30d": est,
        "display_text": display_text,
        "method": method,
        "daily_avg": round(daily_avg, 1),
        "oldest_sampled_date": oldest_label,
        "sampled_rank": count,
        "sample_days": sample_days,
        "reliability_label": rel_short,
        "reliability_detail": rel_detail,
        "api_calls": calls,
        "total_docs": None,
        "total_docs_capped": False,
        "source": "web_blog_tab",
    }


def estimate_30d_blog_volume_web(
    keyword: str,
    now: datetime | None = None,
    include_all_total: bool = False,
) -> dict:
    """Post-2027-01-25 30-day blog volume estimator (1st: section.blog.naver.com split-window, 2nd: web blog tab).

    Uses date-range splitting to measure exact counts up to ~3,000/month and 3d/1d complete-day
    extrapolation up to 30,000/month without consuming NCP Search API quota.
    """
    current_dt = now or datetime.now()
    today = current_dt.date()
    d_today = today.strftime("%Y-%m-%d")
    d_30_start = (today - timedelta(days=29)).strftime("%Y-%m-%d")

    try:
        calls = 0
        c30 = _query_section_blog_count(keyword, d_30_start, d_today, order_by="recentdate")
        calls += 1

        total_docs_1000: int | None = None
        total_docs_capped = False
        if include_all_total:
            try:
                total_docs_1000 = _query_section_blog_count(keyword, "", "", order_by="sim")
                calls += 1
                total_docs_capped = total_docs_1000 >= 1000
            except Exception:
                total_docs_1000 = None

        if c30 < 1000:
            method = "section_exact"
            est = c30
            daily_avg = round(est / 30.0, 1)
            sample_days = 30
            display_text = f"{est:,}건 (정확)"
            oldest_str = d_30_start
        else:
            # Split 30 days into three 10-day windows -> exact count up to ~2,997 posts/month
            chunk_counts: list[int] = []
            any_capped = False
            for i in range(3):
                ce = (today - timedelta(days=i * 10)).strftime("%Y-%m-%d")
                cs = (today - timedelta(days=i * 10 + 9)).strftime("%Y-%m-%d")
                cc = _query_section_blog_count(keyword, cs, ce, order_by="recentdate")
                calls += 1
                chunk_counts.append(cc)
                if cc >= 1000:
                    any_capped = True
                    break

            if not any_capped:
                method = "section_split_exact"
                est = sum(chunk_counts)
                daily_avg = round(est / 30.0, 1)
                sample_days = 30
                display_text = f"{est:,}건 (분할 정확)"
                oldest_str = d_30_start
            else:
                # Try last 3 COMPLETE days (today-3d .. today-1d) to avoid partial-today skew
                e3 = (today - timedelta(days=1)).strftime("%Y-%m-%d")
                s3 = (today - timedelta(days=3)).strftime("%Y-%m-%d")
                c3 = _query_section_blog_count(keyword, s3, e3, order_by="recentdate")
                calls += 1
                if c3 < 1000:
                    daily_avg = round(c3 / 3.0, 1)
                    est = int(round(c3 / 3.0 * 30.0))
                    method = "section_3d_extrapolated"
                    sample_days = 3
                    display_text = f"약 {est:,}건 (3일 추정)"
                    oldest_str = s3
                else:
                    # Try yesterday (1 complete day) -> covers up to ~30,000/month
                    yday = (today - timedelta(days=1)).strftime("%Y-%m-%d")
                    c1 = _query_section_blog_count(keyword, yday, yday, order_by="recentdate")
                    calls += 1
                    if c1 < 1000:
                        daily_avg = float(c1)
                        est = int(c1 * 30)
                        method = "section_1d_extrapolated"
                        sample_days = 1
                        display_text = f"약 {est:,}건 (1일 추정)"
                        oldest_str = yday
                    else:
                        daily_avg = 1000.0
                        est = 30000
                        method = "capped_high"
                        sample_days = 1
                        display_text = "30,000건+ (초고발행)"
                        oldest_str = yday

        rel_short, rel_detail = _build_reliability_meta(method, sample_days)
        return {
            "estimated_30d": est,
            "display_text": display_text,
            "method": method,
            "daily_avg": daily_avg,
            "oldest_sampled_date": oldest_str,
            "sampled_rank": est,
            "sample_days": sample_days,
            "reliability_label": rel_short,
            "reliability_detail": rel_detail,
            "api_calls": calls,
            "total_docs": total_docs_1000,
            "total_docs_capped": total_docs_capped,
            "source": "section_blog",
        }
    except Exception:
        return _estimate_30d_blog_volume_web_tab(keyword, now=current_dt)


def estimate_30d_blog_volume_ncp(
    keyword: str,
    client_id: str | None = None,
    client_secret: str | None = None,
    endpoint_url: str | None = None,
    now: datetime | None = None,
) -> dict:
    """Legacy NCP Blog Search API 30-day estimator (sort=date, valid until 2027-01-25 16:00 KST)."""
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
        "source": "ncp_api",
    }


def estimate_30d_blog_volume(
    keyword: str,
    client_id: str | None = None,
    client_secret: str | None = None,
    endpoint_url: str | None = None,
    now: datetime | None = None,
    engine: str = "ncp_auto",
) -> dict:
    """Estimate 30-day blog publishing volume with automatic 2027-01-25 fallback.

    engine:
      - 'ncp_auto' (default): try legacy NCP API first; if NCP rejects with 2027-01-25 spec error,
        automatically fall back to `estimate_30d_blog_volume_web`.
      - 'web': use the post-2027-01-25 web engine (`section.blog.naver.com` + blog-tab fallback).
      - 'ncp': legacy NCP API only.
    """
    if engine == "web":
        return estimate_30d_blog_volume_web(keyword, now=now)
    try:
        res = estimate_30d_blog_volume_ncp(
            keyword=keyword,
            client_id=client_id,
            client_secret=client_secret,
            endpoint_url=endpoint_url,
            now=now,
        )
        res.setdefault("source", "ncp_api")
        return res
    except Exception as exc:
        if engine == "ncp_auto" and _is_ncp_spec_limit_error(exc):
            fallback = estimate_30d_blog_volume_web(keyword, now=now)
            fallback["ncp_fallback_reason"] = str(exc)
            return fallback
        raise


def _classify_volume_tier(ref_val: int | None) -> str:
    if ref_val is None:
        return "미확인"
    if ref_val < 100:
        return "100건 미만"
    if ref_val < 1000:
        return "100~999건"
    if ref_val < 3000:
        return "1,000~2,999건"
    if ref_val < 10000:
        return "3,000~9,999건"
    return "10,000건+"


def compare_30d_blog_volumes(
    keyword: str,
    client_id: str | None = None,
    client_secret: str | None = None,
    endpoint_url: str | None = None,
    mode: str = "compare",
    include_all_total: bool = False,
    now: datetime | None = None,
) -> dict:
    """Run legacy NCP API and post-2027-01-25 web estimator together and compute comparison metrics.

    mode:
      - 'compare': run both engines; use NCP as primary while available, auto-promote web if NCP fails.
      - 'web_only': run post-2027-01-25 web engine only.
      - 'ncp_only': run legacy NCP engine only (still auto-falls back if NCP returns 400 spec error).
    """
    ncp_res: dict | None = None
    ncp_err: str | None = None
    web_res: dict | None = None
    web_err: str | None = None

    if mode in ("compare", "ncp_only"):
        try:
            ncp_res = estimate_30d_blog_volume_ncp(
                keyword=keyword,
                client_id=client_id,
                client_secret=client_secret,
                endpoint_url=endpoint_url,
                now=now,
            )
            ncp_res.setdefault("source", "ncp_api")
        except Exception as exc:
            ncp_err = str(exc)

    if mode in ("compare", "web_only") or (mode == "ncp_only" and ncp_res is None):
        try:
            web_res = estimate_30d_blog_volume_web(
                keyword=keyword,
                now=now,
                include_all_total=include_all_total,
            )
        except Exception as exc:
            web_err = str(exc)

    if mode == "web_only":
        primary = web_res
    else:
        primary = ncp_res if ncp_res is not None else web_res

    ncp_30d = int(ncp_res["estimated_30d"]) if ncp_res is not None else None
    web_30d = int(web_res["estimated_30d"]) if web_res is not None else None

    diff_abs: int | None = None
    diff_pct: float | None = None
    abs_err_pct: float | None = None
    both_ok = ncp_30d is not None and web_30d is not None

    if both_ok:
        diff_abs = web_30d - ncp_30d
        if ncp_30d == 0 and web_30d == 0:
            diff_pct = 0.0
            abs_err_pct = 0.0
        elif ncp_30d > 0:
            diff_pct = round((diff_abs / ncp_30d) * 100.0, 2)
            abs_err_pct = round(abs(diff_pct), 2)

    ref_vol = ncp_30d if ncp_30d is not None else web_30d
    tier = _classify_volume_tier(ref_vol)

    if both_ok:
        if ncp_res.get("method") == "extrapolated" and web_res.get("method") == "section_split_exact":
            status_note = "1/25 대응 방식이 10일 분할 전수 집계(기존 API는 추정치)"
        elif abs_err_pct is not None and abs_err_pct <= 10.0:
            status_note = "거의 일치 (±10% 이내)"
        elif abs_err_pct is not None and abs_err_pct <= 25.0:
            status_note = "양호한 일치 (±25% 이내)"
        else:
            status_note = "차이 발생 (표본 구간·색인 차이 점검 필요)"
    elif ncp_res is None and web_res is not None:
        status_note = "기존 NCP 실패 → 1/25 대응 방식 자동 전환"
    elif ncp_res is not None and web_res is None:
        status_note = "1/25 대응 방식 조회 실패 (기존 NCP만 성공)"
    else:
        status_note = "두 방식 모두 조회 실패"

    comparison = {
        "keyword": keyword.strip(),
        "ncp_30d": ncp_30d,
        "web_30d": web_30d,
        "ncp_method": ncp_res.get("method") if ncp_res else None,
        "web_method": web_res.get("method") if web_res else None,
        "web_source": web_res.get("source") if web_res else None,
        "ncp_total_docs": ncp_res.get("total_docs") if ncp_res else None,
        "web_total_docs": web_res.get("total_docs") if web_res else None,
        "web_total_capped": bool(web_res.get("total_docs_capped", False)) if web_res else False,
        "diff_abs": diff_abs,
        "diff_pct": diff_pct,
        "abs_err_pct": abs_err_pct,
        "volume_tier": tier,
        "both_ok": both_ok,
        "status_note": status_note,
    }

    return {
        "primary": primary,
        "primary_source": (primary.get("source") if primary else None),
        "ncp": ncp_res,
        "ncp_error": ncp_err,
        "web": web_res,
        "web_error": web_err,
        "comparison": comparison,
    }


def analyze_top_blog_freshness(
    keyword: str,
    top_n: int = 10,
    client_id: str | None = None,
    client_secret: str | None = None,
    endpoint_url: str | None = None,
    today: date | None = None,
) -> dict:
    """Analyze publication recency of top-ranking blog posts (sort=sim, display<=20 compliant)."""
    ref_today = today or date.today()
    safe_top_n = min(max(int(top_n), 1), 20)
    data = _fetch_blog_page(keyword, 1, safe_top_n, "sim", client_id, client_secret, endpoint_url)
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
