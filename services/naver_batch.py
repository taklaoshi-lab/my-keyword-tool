import re
import time
from typing import Callable
import pandas as pd

from services.keyword_scoring import grade_keyword_row
from services.naver_ad import get_keyword_volumes
from services.naver_blog_activity import estimate_30d_blog_volume
from services.naver_hub import get_blog_doc_count

MAX_BATCH_KEYWORDS = 50


def parse_keyword_list(raw_text: str, max_keywords: int = MAX_BATCH_KEYWORDS) -> list[str]:
    """Parse newline- or comma-separated keywords into a deduplicated ordered list."""
    if not raw_text:
        return []
    tokens = re.split(r"[\r\n,]+", raw_text)
    result: list[str] = []
    seen_norm: set[str] = set()
    for token in tokens:
        kw = re.sub(r"\s+", " ", token).strip()
        if not kw:
            continue
        norm = kw.replace(" ", "").lower()
        if norm not in seen_norm:
            seen_norm.add(norm)
            result.append(kw)
        if len(result) >= max_keywords:
            break
    return result


def analyze_keywords_batch(
    keywords: list[str],
    include_30d: bool = True,
    customer_id: str | None = None,
    access_license: str | None = None,
    secret_key: str | None = None,
    ncp_client_id: str | None = None,
    ncp_client_secret: str | None = None,
    endpoint_url: str | None = None,
    delay: float = 0.08,
    progress_callback: Callable[[int, int, str], None] | None = None,
    blog_30d_engine: str = "ncp_auto",
) -> pd.DataFrame:
    """Batch-analyze multiple keywords with explicit data-status and reliability tracking."""
    clean_kws = [kw.strip() for kw in keywords if kw and kw.strip()]
    if not clean_kws:
        return pd.DataFrame()

    # 1. Batch-fetch monthly search volumes from Naver Search Ad API (5 per request)
    vol_df = get_keyword_volumes(
        keywords=clean_kws,
        customer_id=customer_id,
        access_license=access_license,
        secret_key=secret_key,
    )
    vol_lookup: dict[str, dict] = {}
    if not vol_df.empty:
        for _, row in vol_df.iterrows():
            key_norm = str(row["키워드_정규화"]).replace(" ", "").lower()
            vol_lookup[key_norm] = row.to_dict()

    method_label_map = {
        "exact": "정확",
        "binary_exact": "정확",
        "extrapolated": "추정",
        "section_exact": "정확(1/25)",
        "section_split_exact": "분할정확(1/25)",
        "section_3d_extrapolated": "3일추정(1/25)",
        "section_1d_extrapolated": "1일추정(1/25)",
        "web_tab_exact": "웹정확(1/25)",
        "web_tab_extrapolated": "웹추정(1/25)",
        "capped_high": "초고발행(3만+)",
    }

    rows: list[dict] = []
    total_cnt = len(clean_kws)

    for idx, kw in enumerate(clean_kws, start=1):
        if progress_callback:
            progress_callback(idx - 1, total_cnt, kw)

        norm_key = kw.replace(" ", "").lower()
        ad_info = vol_lookup.get(norm_key)

        if not ad_info:
            pc_cnt = None
            mo_cnt = None
            total_search = None
            search_status = "미확인"
            comp_idx = "-"
        else:
            search_status = str(ad_info.get("검색량상태") or "정상")
            raw_tot = ad_info.get("총검색량")
            if raw_tot is None or pd.isna(raw_tot):
                pc_cnt = None
                mo_cnt = None
                total_search = None
            else:
                pc_cnt = int(ad_info.get("PC검색량", 0))
                mo_cnt = int(ad_info.get("모바일검색량", 0))
                total_search = int(raw_tot)
            comp_idx = str(ad_info.get("경쟁정도", "-"))

        # Fetch cumulative blog doc count (with 1 automatic retry)
        doc_count: int | None = None
        for attempt in range(2):
            try:
                doc_count = get_blog_doc_count(
                    kw,
                    client_id=ncp_client_id,
                    client_secret=ncp_client_secret,
                    endpoint_url=endpoint_url,
                )
                break
            except Exception:
                if attempt == 0:
                    time.sleep(0.3)

        cum_sat = (
            round(doc_count / max(total_search, 1), 2)
            if (doc_count is not None and total_search is not None and total_search > 0)
            else None
        )

        row_data: dict = {
            "입력순서": idx,
            "키워드": kw,
            "검색량상태": search_status,
            "PC검색량": pc_cnt,
            "모바일검색량": mo_cnt,
            "총검색량": total_search,
        }

        est_30d_val: int | None = None
        if include_30d:
            vol_30d = None
            for attempt in range(2):
                try:
                    vol_30d = estimate_30d_blog_volume(
                        kw,
                        client_id=ncp_client_id,
                        client_secret=ncp_client_secret,
                        endpoint_url=endpoint_url,
                        engine=blog_30d_engine,
                    )
                    break
                except Exception:
                    if attempt == 0:
                        time.sleep(0.3)

            if vol_30d is not None:
                est_30d_val = int(vol_30d["estimated_30d"])
                row_data["최근30일발행량"] = est_30d_val
                row_data["월간발행포화도"] = (
                    round(est_30d_val / max(total_search, 1), 2)
                    if (total_search is not None and total_search > 0)
                    else None
                )
                row_data["발행량구분"] = method_label_map.get(vol_30d["method"], "-")
                row_data["발행량신뢰도"] = str(vol_30d.get("reliability_label") or "-")
            else:
                row_data["최근30일발행량"] = None
                row_data["월간발행포화도"] = None
                row_data["발행량구분"] = "API오류"
                row_data["발행량신뢰도"] = "조회 실패"

        row_data["블로그누적문서수"] = doc_count
        row_data["누적포화도"] = cum_sat
        row_data["광고경쟁정도"] = comp_idx
        row_data["간이등급"] = grade_keyword_row(
            total_search,
            doc_count,
            est_30d_val,
            ad_competition=comp_idx,
            search_status=search_status,
        )
        rows.append(row_data)

        if progress_callback:
            progress_callback(idx, total_cnt, kw)

        if idx < total_cnt and delay > 0:
            time.sleep(delay)

    return pd.DataFrame(rows)
