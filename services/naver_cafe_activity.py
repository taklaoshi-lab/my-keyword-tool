from __future__ import annotations

import html as html_lib
import re
from datetime import datetime
import pandas as pd
import requests

from services.naver_hub import get_cafe_doc_count

NAVER_WEB_SEARCH_URL = "https://search.naver.com/search.naver"

_PC_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
}

_NEXT_URL_RE = re.compile(r"https://s\.search\.naver\.com/p/cafe/\d+/search\.naver[^\s\"'<>\\]+")
_TAG_RE = re.compile(r"<[^>]+>")


def _strip_tags(text: str) -> str:
    return html_lib.unescape(_TAG_RE.sub("", text or "")).strip()


def parse_korean_relative_age_days(raw: str, now: datetime | None = None) -> float | None:
    """Convert Naver Cafe date text ('4시간 전', '2일 전', '3주 전', '2026.11.15.') into elapsed days."""
    s = (raw or "").strip()
    if not s:
        return None
    if "방금" in s or "초 전" in s:
        return 0.01
    m = re.match(r"^(\d+)\s*분\s*전$", s)
    if m:
        return max(0.01, int(m.group(1)) / 1440.0)
    m = re.match(r"^(\d+)\s*시간\s*전$", s)
    if m:
        return max(0.04, int(m.group(1)) / 24.0)
    if s == "어제":
        return 1.0
    m = re.match(r"^(\d+)\s*일\s*전$", s)
    if m:
        return float(int(m.group(1)))
    m = re.match(r"^(\d+)\s*주\s*전$", s)
    if m:
        return float(int(m.group(1))) * 7.0
    m = re.match(r"^(\d{4})\.(\d{1,2})\.(\d{1,2})\.?$", s)
    if m:
        ref = (now or datetime.now()).date()
        try:
            dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).date()
            return float(max(0, (ref - dt).days))
        except ValueError:
            return None
    return None


def _extract_cafe_cards(html_chunk: str) -> list[dict]:
    """Extract cafe article cards (title, cafename, date, link) from Naver Cafe search HTML."""
    cards: list[dict] = []
    parts = re.split(r'<div class="view_wrap">', html_chunk)
    for chunk in parts[1:]:
        t_m = re.search(r'class="title_link"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', chunk, re.S)
        if not t_m:
            t_m = re.search(r'href="([^"]+)"[^>]*class="title_link"[^>]*>(.*?)</a>', chunk, re.S)
        link = html_lib.unescape(t_m.group(1)).strip() if t_m else ""
        title = _strip_tags(t_m.group(2)) if t_m else ""

        c_m = re.search(r'class="name"[^>]*>(.*?)</a>', chunk, re.S)
        cafename = _strip_tags(c_m.group(1)) if c_m else ""

        d_m = re.search(r'<span class="sub"[^>]*>([^<]+)</span>', chunk)
        date_str = html_lib.unescape(d_m.group(1)).strip() if d_m else ""

        s_m = re.search(r'class="dsc_link"[^>]*>(.*?)</a>', chunk, re.S)
        summary = _strip_tags(s_m.group(1)) if s_m else ""

        if title or link:
            cards.append(
                {
                    "title": title,
                    "cafename": cafename,
                    "date": date_str,
                    "link": link,
                    "summary": summary,
                }
            )
    return cards


def _crawl_cafe_pages(
    keyword: str,
    sort: str,
    period: str = "1m",
    max_pages: int = 6,
    timeout: int = 12,
) -> tuple[list[dict], bool]:
    """Fetch up to `max_pages` (30 items/page) of Naver Cafe search results."""
    r = requests.get(
        NAVER_WEB_SEARCH_URL,
        headers=_PC_HEADERS,
        params={
            "ssc": "tab.cafe.all",
            "query": keyword.strip(),
            "sm": "tab_opt",
            "nso": f"so:{sort},p:{period}",
        },
        timeout=timeout,
    )
    if r.status_code != 200:
        raise RuntimeError(f"네이버 카페 검색 조회 오류 ({r.status_code})")

    html_p1 = r.text
    cards: list[dict] = []
    seen: set[str] = set()

    for c in _extract_cafe_cards(html_p1):
        key = c["link"] or f"{c['cafename']}|{c['title']}"
        if key not in seen:
            seen.add(key)
            cards.append(c)

    next_matches = _NEXT_URL_RE.findall(html_p1)
    cur_url = html_lib.unescape(next_matches[0]) if next_matches else ""

    pages = 1
    while cur_url and pages < max_pages:
        rp = requests.get(
            cur_url,
            headers={**_PC_HEADERS, "Referer": "https://search.naver.com/"},
            timeout=timeout,
        )
        if rp.status_code != 200 or not rp.text.strip().startswith("{"):
            break
        data = rp.json()
        col = data.get("collection") or []
        chunk = col[0].get("html", "") if col and isinstance(col[0], dict) else ""
        new_cards = _extract_cafe_cards(chunk)
        added = 0
        for c in new_cards:
            key = c["link"] or f"{c['cafename']}|{c['title']}"
            if key not in seen:
                seen.add(key)
                cards.append(c)
                added += 1
        pages += 1
        cur_url = data.get("url") or ""
        if added == 0:
            cur_url = ""
            break

    truncated = bool(cur_url) and pages >= max_pages
    return cards, truncated


def _build_cafe_reliability(method: str, sample_days: float) -> tuple[str, str]:
    if method == "exact":
        return (
            "정확 집계",
            "최근 30일 네이버 카페 검색 결과를 전수 확인한 수치입니다.",
        )
    if method == "relevance_floor":
        return (
            "정확도순 1개월 집계",
            "최신순 필터에서 누락되는 소량 키워드를 보정하기 위해 정확도순 1개월 결과를 함께 반영했습니다.",
        )
    if method == "capped_high":
        return (
            "초고발행 · 참고용",
            "몇 시간 만에 수백 건 이상 올라오는 초대형 카페 키워드입니다.",
        )
    days_int = max(1, int(round(sample_days)))
    if sample_days >= 10.0:
        return (
            f"약 {days_int}일 표본 · 신뢰도 높음",
            f"최신 표본의 마지막 글이 약 {days_int}일 전으로 월간 환산 신뢰도가 양호합니다.",
        )
    if sample_days >= 3.0:
        return (
            f"약 {days_int}일 표본 · 신뢰도 보통",
            f"최근 약 {days_int}일간의 카페 발행 속도로 30일 발행량을 환산한 추정치입니다.",
        )
    hours_txt = f"{max(1, int(round(sample_days * 24)))}시간" if sample_days < 1.0 else f"{days_int}일"
    return (
        f"최근 {hours_txt} 표본 · 추정",
        f"최근 {hours_txt} 동안의 카페 발행 속도로 30일 발행량을 역산했습니다. 대략적인 카페 경쟁 규모 파악용으로 참고하세요.",
    )


def analyze_naver_cafe_activity(
    keyword: str,
    client_id: str | None = None,
    client_secret: str | None = None,
    max_pages: int = 6,
    now: datetime | None = None,
) -> dict:
    """Estimate 30-day Naver Cafe publishing volume and collect Top-10 cafe articles."""
    current_dt = now or datetime.now()
    kw = keyword.strip()

    # 1. Date-sorted 1-month crawl (up to 180 unique posts) for accurate 30d count/rate
    dd_cards, dd_truncated = _crawl_cafe_pages(kw, sort="dd", period="1m", max_pages=max_pages)

    # 2. Relevance-sorted 1-month crawl (1-2 pages) for TOP 10 + sparse-keyword floor check
    rel_cards, _ = _crawl_cafe_pages(kw, sort="r", period="1m", max_pages=2)
    top_source_cards = rel_cards if rel_cards else dd_cards

    # Optional NCP Cafe total cumulative doc count (works automatically if enabled in NCP Console)
    total_docs = get_cafe_doc_count(kw, client_id=client_id, client_secret=client_secret)

    dd_count = len(dd_cards)
    rel_count = len(rel_cards)

    if dd_truncated and dd_count > 0:
        # Compute elapsed span from the oldest valid date among the last few cards
        tail_ages = [
            age
            for c in dd_cards[-10:]
            if (age := parse_korean_relative_age_days(c["date"], current_dt)) is not None
        ]
        oldest_age = max(tail_ages) if tail_ages else 1.0
        oldest_label = dd_cards[-1]["date"] if dd_cards else "-"

        if oldest_age >= 27.0:
            est_30d = int(round(dd_count * (30.0 / max(oldest_age, 27.0))))
            daily_avg = round(est_30d / 30.0, 1)
            method = "extrapolated"
            display_text = f"약 {est_30d:,}건 (추정)"
            sample_days = min(30.0, oldest_age)
        else:
            effective_days = max(oldest_age, 0.125)  # floor at 3 hours to prevent blow-up
            daily_avg = round(dd_count / effective_days, 1)
            est_30d = int(round(daily_avg * 30.0))
            if est_30d >= 20000:
                method = "capped_high"
                display_text = "20,000건+ (초고발행)"
            else:
                method = "extrapolated"
                display_text = f"약 {est_30d:,}건 (추정)"
            sample_days = effective_days
    else:
        if rel_count > dd_count:
            est_30d = rel_count
            method = "relevance_floor"
            display_text = f"{est_30d:,}건 (정확도순)"
            oldest_label = rel_cards[-1]["date"] if rel_cards else "-"
        else:
            est_30d = dd_count
            method = "exact"
            display_text = f"{est_30d:,}건 (정확)"
            oldest_label = dd_cards[-1]["date"] if dd_cards else "-"
        daily_avg = round(est_30d / 30.0, 1)
        sample_days = 30.0

    rel_short, rel_detail = _build_cafe_reliability(method, sample_days)

    top_rows = [
        {
            "순위": idx,
            "제목": c["title"],
            "카페명": c["cafename"] or "-",
            "작성일": c["date"] or "-",
            "링크": c["link"],
        }
        for idx, c in enumerate(top_source_cards[:10], start=1)
    ]
    top_items = [
        {
            "rank": idx,
            "title": c["title"],
            "cafe_name": c["cafename"] or None,
            "post_date": c["date"] or None,
            "url": c["link"] or None,
            "summary": c.get("summary") or None,
        }
        for idx, c in enumerate(top_source_cards[:10], start=1)
    ]
    top_df = pd.DataFrame(top_rows, columns=["순위", "제목", "카페명", "작성일", "링크"])

    return {
        "estimated_30d": est_30d,
        "display_text": display_text,
        "method": method,
        "daily_avg": daily_avg,
        "sampled_count": dd_count,
        "oldest_sampled_label": oldest_label,
        "sample_days": round(sample_days, 1),
        "reliability_label": rel_short,
        "reliability_detail": rel_detail,
        "total_docs": total_docs,
        "ncp_cafe_enabled": total_docs is not None,
        "top_df": top_df,
        "top_items": top_items,
    }
