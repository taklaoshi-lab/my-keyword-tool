"""UI-independent shared keyword analysis service for CLI, REST API, MCP, and Streamlit.

Zero Streamlit dependency. Reuses existing `services/*` collectors, scoring engine,
and SQLite storage (`search_history` for permanent snapshots, `analysis_cache` for TTL caching).
Paid Google DataForSEO APIs are NEVER invoked automatically by Naver analysis routines.
"""

from __future__ import annotations

import importlib.util
import math
import os
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import pandas as pd
from dotenv import load_dotenv

from services.history_store import (
    DEFAULT_DB_PATH,
    get_cached_analysis,
    get_history_detail,
    get_history_stats,
    list_history,
    make_cache_key,
    save_blog_volume_benchmark,
    save_history_entry,
    set_cached_analysis,
)
from services.keyword_scoring import (
    SCORING_VERSION,
    classify_saturation_tier,
    evaluate_keyword_opportunity,
    evaluate_preliminary_keyword,
    normalize_search_status,
    validate_keyword_data_quality,
)
from services.naver_ad import get_keyword_volumes_with_meta, get_related_keywords
from services.naver_autocomplete import collect_autocomplete_keywords
from services.naver_blog_activity import (
    analyze_top_blog_freshness,
    estimate_30d_blog_volume,
    estimate_30d_blog_volume_web,
)
from services.naver_cafe_activity import analyze_naver_cafe_activity
from services.naver_datalab import (
    DEVICE_MAP,
    GENDER_MAP,
    PERIOD_DAYS_MAP,
    TIME_UNIT_MAP,
    compute_date_range,
    get_search_trend,
)
from services.naver_hub import (
    DEFAULT_BLOG_SEARCH_URL,
    get_blog_doc_count,
    test_ncp_cafe_connection,
    test_ncp_connection,
)
from services.naver_serp import compare_pc_mobile_serp

SCHEMA_VERSION = "1.0"
KST = timezone(timedelta(hours=9))
_PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ENV_PATH = os.path.join(_PROJECT_DIR, ".env")

DEFAULT_CACHE_TTL: dict[str, int] = {
    "volume": 21600,        # 6h
    "related": 21600,       # 6h
    "autocomplete": 3600,   # 1h
    "batch_basic": 3600,    # 1h
    "batch_standard": 3600, # 1h
    "detail": 1800,         # 30m
    "serp": 1800,           # 30m
    "trend": 21600,         # 6h
}

_AD_COMP_EN_MAP = {
    "낮음": "low",
    "중간": "medium",
    "높음": "high",
}


def load_project_env() -> None:
    if os.path.exists(_ENV_PATH):
        load_dotenv(_ENV_PATH, override=False)


def now_iso() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def sanitize_json_value(val: Any) -> Any:
    """Recursively convert pandas/numpy/NaN/Inf values into strictly valid JSON primitives."""
    if val is None:
        return None
    if isinstance(val, bool):
        return val
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        if math.isnan(val) or math.isinf(val):
            return None
        return val
    if isinstance(val, str):
        return val
    if isinstance(val, pd.DataFrame):
        return [sanitize_json_value(rec) for rec in val.to_dict(orient="records")]
    if isinstance(val, dict):
        return {str(k): sanitize_json_value(v) for k, v in val.items()}
    if isinstance(val, (list, tuple)):
        return [sanitize_json_value(v) for v in val]
    if hasattr(val, "item") and callable(getattr(val, "item")):
        try:
            return sanitize_json_value(val.item())
        except Exception:
            pass
    try:
        if pd.isna(val):
            return None
    except Exception:
        pass
    return str(val)


def normalize_keyword_text(keyword: str) -> str:
    """Collapse internal whitespace while preserving word boundaries."""
    return re.sub(r"\s+", " ", (keyword or "").strip())


def normalize_keyword_key(keyword: str) -> str:
    """Space-stripped lowercase key for Naver Search Ad API matching."""
    return re.sub(r"\s+", "", (keyword or "").strip()).lower()


def deduplicate_keywords(keywords: list[str]) -> list[tuple[str, str]]:
    """Return ordered list of (original_clean_keyword, normalized_key) deduplicated by normalized_key.

    Preserves exact spacing intent (e.g. '무선 홈캠' stays '무선 홈캠' as display keyword),
    while avoiding duplicate API calls when exact whitespace/case variants are repeated.
    """
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw in keywords:
        clean = normalize_keyword_text(raw)
        if not clean:
            continue
        key = normalize_keyword_key(clean)
        if key not in seen:
            seen.add(key)
            out.append((clean, key))
    return out


def _map_ad_comp(raw: str | None) -> str | None:
    s = (raw or "").strip()
    if not s or s == "-":
        return None
    return _AD_COMP_EN_MAP.get(s, s)


def _safe_ratio(num: int | None, denom: int | None, search_status: str) -> tuple[float | None, float | None]:
    """Compute (ratio, percent) only when search volume is confirmed (ok/estimated) and > 0."""
    norm_st = normalize_search_status(search_status)
    if num is None or denom is None or norm_st not in ("ok", "estimated") or denom <= 0:
        return None, None
    ratio = round(num / denom, 4)
    pct = round(num / denom * 100.0, 2)
    return ratio, pct


def _build_envelope(
    command: str,
    status: str,
    results: Any,
    summary: dict,
    warnings: list[dict] | None = None,
    errors: list[dict] | None = None,
    api_usage: dict | None = None,
) -> dict:
    return sanitize_json_value(
        {
            "schema_version": SCHEMA_VERSION,
            "scoring_version": SCORING_VERSION,
            "command": command,
            "status": status,
            "analyzed_at": now_iso(),
            "summary": summary,
            "api_usage": api_usage or {"paid_apis_called": False, "calls": {}},
            "results": results,
            "warnings": warnings or [],
            "errors": errors or [],
        }
    )


def _retry_call(fn, *args, retries: int = 1, delay_sec: float = 0.3, **kwargs):
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:
            last_exc = exc
            msg = str(exc)
            # Do not retry authentication / credential errors
            if any(tok in msg for tok in ("401", "403", "인증", "입력하고 저장")):
                raise
            if attempt < retries:
                time.sleep(delay_sec * (attempt + 1))
    assert last_exc is not None
    raise last_exc


def _resolve_status(success_count: int, failed_count: int, total_count: int) -> str:
    if total_count == 0:
        return "success"
    if failed_count == 0:
        return "success"
    if success_count > 0:
        return "partial_success"
    return "error"


def _strip_compact(item: dict) -> dict:
    """Return a leaner copy for --compact mode while preserving core metrics and quality codes."""
    slim = dict(item)
    if isinstance(slim.get("evaluation"), dict):
        ev = dict(slim["evaluation"])
        ev.pop("breakdown", None)
        slim["evaluation"] = ev
    if isinstance(slim.get("related_keywords"), list):
        slim["related_keywords"] = slim["related_keywords"][:10]
    if isinstance(slim.get("autocomplete_keywords"), list):
        slim["autocomplete_keywords"] = slim["autocomplete_keywords"][:15]
    return slim


# ---------------------------------------------------------------------------
# 1. Volume-only analysis (lightweight Stage 1 screening)
# ---------------------------------------------------------------------------
def run_volume_analysis(
    keywords: list[str],
    force_refresh: bool = False,
    max_age_seconds: int | None = None,
    compact: bool = False,
    db_path: str = DEFAULT_DB_PATH,
) -> dict:
    load_project_env()
    deduped = deduplicate_keywords(keywords)
    ttl = DEFAULT_CACHE_TTL["volume"] if max_age_seconds is None else int(max_age_seconds)

    results_by_key: dict[str, dict] = {}
    to_fetch: list[tuple[str, str]] = []
    cache_hits = 0

    for orig_kw, norm_key in deduped:
        ckey, _ = make_cache_key("volume", orig_kw, {}, SCORING_VERSION)
        cached = None if force_refresh else get_cached_analysis(ckey, ttl, db_path=db_path)
        if cached:
            item = dict(cached["payload"])
            item["keyword"] = orig_kw
            item["cache"] = {"hit": True, "collected_at": cached["collected_at"]}
            results_by_key[norm_key] = item
            cache_hits += 1
        else:
            to_fetch.append((orig_kw, norm_key))

    api_calls_ad = 0
    top_errors: list[dict] = []
    top_warnings: list[dict] = []

    if to_fetch:
        try:
            vdf, meta = get_keyword_volumes_with_meta([orig for orig, _ in to_fetch])
            api_calls_ad = int(meta.get("api_calls", 0))
            for err_msg in meta.get("errors", []):
                top_errors.append({"code": "NAVER_AD_CHUNK_ERROR", "message": err_msg})

            lookup = {
                normalize_keyword_key(str(r["키워드_정규화"])): r.to_dict()
                for _, r in vdf.iterrows()
            } if not vdf.empty else {}

            collected_ts = now_iso()
            for orig_kw, norm_key in to_fetch:
                row = lookup.get(norm_key)
                if not row:
                    st_code = "not_found"
                    pc_v = mo_v = tot_v = None
                    ad_comp_ko = "-"
                    err_txt = ""
                else:
                    st_code = normalize_search_status(str(row.get("검색량상태코드") or row.get("검색량상태") or "not_found"))
                    pc_v = None if pd.isna(row.get("PC검색량")) else int(row["PC검색량"])
                    mo_v = None if pd.isna(row.get("모바일검색량")) else int(row["모바일검색량"])
                    tot_v = None if pd.isna(row.get("총검색량")) else int(row["총검색량"])
                    ad_comp_ko = str(row.get("경쟁정도") or "-")
                    err_txt = str(row.get("오류메시지") or "")

                dq = validate_keyword_data_quality(
                    monthly_search=tot_v,
                    search_status=st_code,
                    partial_errors=[err_txt] if err_txt else None,
                    requested_blog_total=False,
                )
                item_status = "error" if st_code == "api_error" else "success"
                item = {
                    "keyword": orig_kw,
                    "normalized_keyword": norm_key,
                    "status": item_status,
                    "search_volume": {
                        "pc": pc_v,
                        "mobile": mo_v,
                        "total": tot_v,
                        "status": st_code,
                        "is_estimated": st_code == "estimated",
                    },
                    "ad_competition": _map_ad_comp(ad_comp_ko),
                    "ad_competition_kr": ad_comp_ko if ad_comp_ko != "-" else None,
                    "data_quality": dq,
                    "error": err_txt or None,
                    "cache": {"hit": False, "collected_at": collected_ts},
                }
                results_by_key[norm_key] = item

                # Cache only non-error responses
                if st_code in ("ok", "estimated", "not_found"):
                    ckey, ohash = make_cache_key("volume", orig_kw, {}, SCORING_VERSION)
                    set_cached_analysis(ckey, "volume", orig_kw, ohash, SCORING_VERSION, item, collected_ts, db_path=db_path)

        except Exception as exc:
            top_errors.append({"code": "NAVER_AD_FATAL", "message": str(exc)})
            for orig_kw, norm_key in to_fetch:
                results_by_key[norm_key] = {
                    "keyword": orig_kw,
                    "normalized_keyword": norm_key,
                    "status": "error",
                    "search_volume": {"pc": None, "mobile": None, "total": None, "status": "api_error", "is_estimated": False},
                    "ad_competition": None,
                    "ad_competition_kr": None,
                    "data_quality": validate_keyword_data_quality(None, "api_error", partial_errors=[str(exc)]),
                    "error": str(exc),
                    "cache": {"hit": False, "collected_at": None},
                }

    ordered = [results_by_key[nk] for _, nk in deduped]
    success_cnt = sum(1 for r in ordered if r["status"] == "success")
    failed_cnt = len(ordered) - success_cnt
    not_found_cnt = sum(1 for r in ordered if r["search_volume"]["status"] == "not_found")
    if not_found_cnt > 0:
        top_warnings.append(
            {
                "code": "MISSING_SEARCH_VOLUME",
                "message": f"{not_found_cnt}개 키워드의 검색량을 네이버 검색광고 API에서 찾지 못했습니다 (null / not_found 처리).",
            }
        )

    return _build_envelope(
        command="volume",
        status=_resolve_status(success_cnt, failed_cnt, len(ordered)),
        results=[_strip_compact(r) if compact else r for r in ordered],
        summary={
            "requested_count": len(keywords),
            "deduplicated_count": len(deduped),
            "returned_count": len(ordered),
            "success_count": success_cnt,
            "failed_count": failed_cnt,
            "not_found_count": not_found_cnt,
            "cache_hits": cache_hits,
            "truncated": False,
        },
        warnings=top_warnings,
        errors=top_errors,
        api_usage={"paid_apis_called": False, "calls": {"naver_ad": api_calls_ad}},
    )


# ---------------------------------------------------------------------------
# 2. Related keywords analysis
# ---------------------------------------------------------------------------
def run_related_analysis(
    keyword: str,
    limit: int | None = None,
    only_containing: bool = False,
    force_refresh: bool = False,
    max_age_seconds: int | None = None,
    compact: bool = False,
    db_path: str = DEFAULT_DB_PATH,
) -> dict:
    load_project_env()
    clean_kw = normalize_keyword_text(keyword)
    ttl = DEFAULT_CACHE_TTL["related"] if max_age_seconds is None else int(max_age_seconds)
    ckey, ohash = make_cache_key("related", clean_kw, {}, SCORING_VERSION)

    cached = None if force_refresh else get_cached_analysis(ckey, ttl, db_path=db_path)
    api_calls = 0
    collected_ts: str | None = None
    all_rows: list[dict] = []

    if cached:
        all_rows = list(cached["payload"].get("items") or [])
        collected_ts = cached["collected_at"]
        cache_hit = True
    else:
        cache_hit = False
        try:
            api_calls = 1
            df = get_related_keywords(clean_kw)
            collected_ts = now_iso()
            tokens = [t.lower() for t in clean_kw.split() if t.strip()]
            for _, r in df.iterrows():
                kw_str = str(r.get("키워드") or "")
                nk = normalize_keyword_key(kw_str)
                st_code = normalize_search_status(str(r.get("검색량상태코드") or r.get("검색량상태") or "ok"))
                pc_v = None if pd.isna(r.get("PC검색량")) else int(r["PC검색량"])
                mo_v = None if pd.isna(r.get("모바일검색량")) else int(r["모바일검색량"])
                tot_v = None if pd.isna(r.get("총검색량")) else int(r["총검색량"])
                ad_ko = str(r.get("경쟁정도") or "-")
                all_rows.append(
                    {
                        "keyword": kw_str,
                        "normalized_keyword": nk,
                        "contains_seed": all(tok in nk for tok in tokens) if tokens else False,
                        "search_volume": {
                            "pc": pc_v,
                            "mobile": mo_v,
                            "total": tot_v,
                            "status": st_code,
                            "is_estimated": st_code == "estimated",
                        },
                        "ad_competition": _map_ad_comp(ad_ko),
                        "ad_competition_kr": ad_ko if ad_ko != "-" else None,
                    }
                )
            set_cached_analysis(ckey, "related", clean_kw, ohash, SCORING_VERSION, {"items": all_rows}, collected_ts, db_path=db_path)
        except Exception as exc:
            return _build_envelope(
                command="related",
                status="error",
                results=[],
                summary={"seed_keyword": clean_kw, "total_count": 0, "returned_count": 0, "truncated": False, "cache_hits": 0},
                errors=[{"code": "NAVER_AD_RELATED_ERROR", "message": str(exc)}],
                api_usage={"paid_apis_called": False, "calls": {"naver_ad": api_calls}},
            )

    filtered = [r for r in all_rows if r["contains_seed"]] if only_containing else all_rows
    total_available = len(filtered)
    truncated = False
    if limit is not None and limit > 0 and len(filtered) > limit:
        returned_rows = filtered[:limit]
        truncated = True
    else:
        returned_rows = filtered

    return _build_envelope(
        command="related",
        status="success",
        results=returned_rows,
        summary={
            "seed_keyword": clean_kw,
            "only_containing": only_containing,
            "total_available_count": len(all_rows),
            "filtered_count": total_available,
            "returned_count": len(returned_rows),
            "limit": limit,
            "truncated": truncated,
            "cache_hits": 1 if cache_hit else 0,
            "collected_at": collected_ts,
        },
        api_usage={"paid_apis_called": False, "calls": {"naver_ad": api_calls}},
    )


# ---------------------------------------------------------------------------
# 3. Autocomplete keywords analysis (free, no API keys required)
# ---------------------------------------------------------------------------
def run_autocomplete_analysis(
    keyword: str,
    expand_consonants: bool = False,
    limit: int | None = None,
    force_refresh: bool = False,
    max_age_seconds: int | None = None,
    db_path: str = DEFAULT_DB_PATH,
) -> dict:
    clean_kw = normalize_keyword_text(keyword)
    ttl = DEFAULT_CACHE_TTL["autocomplete"] if max_age_seconds is None else int(max_age_seconds)
    ckey, ohash = make_cache_key("autocomplete", clean_kw, {"expand": bool(expand_consonants)}, SCORING_VERSION)

    cached = None if force_refresh else get_cached_analysis(ckey, ttl, db_path=db_path)
    api_calls = 0
    if cached:
        items = list(cached["payload"].get("items") or [])
        collected_ts = cached["collected_at"]
        cache_hit = True
    else:
        cache_hit = False
        try:
            api_calls = 15 if expand_consonants else 1
            df = collect_autocomplete_keywords(clean_kw, expand_consonants=expand_consonants)
            collected_ts = now_iso()
            items = [
                {
                    "rank": int(r["순번"]),
                    "keyword": str(r["자동완성키워드"]),
                    "normalized_keyword": normalize_keyword_key(str(r["자동완성키워드"])),
                    "seed_keyword": clean_kw,
                    "source": str(r["수집구분"]),
                }
                for _, r in df.iterrows()
            ]
            set_cached_analysis(ckey, "autocomplete", clean_kw, ohash, SCORING_VERSION, {"items": items}, collected_ts, db_path=db_path)
        except Exception as exc:
            return _build_envelope(
                command="autocomplete",
                status="error",
                results=[],
                summary={"seed_keyword": clean_kw, "expand_consonants": expand_consonants, "returned_count": 0, "truncated": False, "cache_hits": 0},
                errors=[{"code": "NAVER_AUTOCOMPLETE_ERROR", "message": str(exc)}],
                api_usage={"paid_apis_called": False, "calls": {"naver_web_ac": api_calls}},
            )

    total_cnt = len(items)
    truncated = False
    if limit is not None and limit > 0 and len(items) > limit:
        returned = items[:limit]
        truncated = True
    else:
        returned = items

    return _build_envelope(
        command="autocomplete",
        status="success",
        results=returned,
        summary={
            "seed_keyword": clean_kw,
            "expand_consonants": expand_consonants,
            "total_count": total_cnt,
            "returned_count": len(returned),
            "limit": limit,
            "truncated": truncated,
            "cache_hits": 1 if cache_hit else 0,
            "collected_at": collected_ts,
        },
        api_usage={"paid_apis_called": False, "calls": {"naver_web_ac": api_calls}},
    )


# ---------------------------------------------------------------------------
# 4. Multi-keyword Batch analysis (volume | basic | standard, auto-split >50)
# ---------------------------------------------------------------------------
def run_batch_analysis(
    keywords: list[str],
    level: str = "standard",
    force_refresh: bool = False,
    max_age_seconds: int | None = None,
    save_history: bool = True,
    chunk_size: int = 50,
    compact: bool = False,
    db_path: str = DEFAULT_DB_PATH,
) -> dict:
    load_project_env()
    eff_level = (level or "standard").strip().lower()
    if eff_level not in ("volume", "basic", "standard"):
        raise ValueError("지원하지 않는 분석 수준입니다. 'volume', 'basic', 'standard' 중 하나를 선택하세요.")

    if eff_level == "volume":
        res = run_volume_analysis(
            keywords=keywords,
            force_refresh=force_refresh,
            max_age_seconds=max_age_seconds,
            compact=compact,
            db_path=db_path,
        )
        res["command"] = "batch"
        res["summary"]["level"] = "volume"
        return res

    deduped = deduplicate_keywords(keywords)
    include_30d = eff_level == "standard"
    cache_cmd = f"batch_{eff_level}"
    ttl = DEFAULT_CACHE_TTL[cache_cmd] if max_age_seconds is None else int(max_age_seconds)

    results_by_key: dict[str, dict] = {}
    to_fetch: list[tuple[str, str]] = []
    cache_hits = 0

    for orig_kw, norm_key in deduped:
        ckey, _ = make_cache_key(cache_cmd, orig_kw, {"level": eff_level}, SCORING_VERSION)
        cached = None if force_refresh else get_cached_analysis(ckey, ttl, db_path=db_path)
        if cached:
            item = dict(cached["payload"])
            item["keyword"] = orig_kw
            item["cache"] = {"hit": True, "collected_at": cached["collected_at"]}
            results_by_key[norm_key] = item
            cache_hits += 1
        else:
            to_fetch.append((orig_kw, norm_key))

    calls = {"naver_ad": 0, "ncp_blog": 0}
    top_errors: list[dict] = []
    top_warnings: list[dict] = []

    # Process uncached keywords in chunks (default 50)
    for c_start in range(0, len(to_fetch), max(1, int(chunk_size))):
        chunk = to_fetch[c_start : c_start + max(1, int(chunk_size))]

        vol_lookup: dict[str, dict] = {}
        ad_fatal_err: str | None = None
        try:
            vdf, meta = get_keyword_volumes_with_meta([orig for orig, _ in chunk])
            calls["naver_ad"] += int(meta.get("api_calls", 0))
            for err_msg in meta.get("errors", []):
                top_errors.append({"code": "NAVER_AD_CHUNK_ERROR", "message": err_msg})
            if not vdf.empty:
                vol_lookup = {
                    normalize_keyword_key(str(r["키워드_정규화"])): r.to_dict()
                    for _, r in vdf.iterrows()
                }
        except Exception as exc:
            ad_fatal_err = str(exc)
            top_errors.append({"code": "NAVER_AD_FATAL", "message": ad_fatal_err})

        for orig_kw, norm_key in chunk:
            item_errors: list[str] = []
            row = vol_lookup.get(norm_key)
            if ad_fatal_err:
                st_code = "api_error"
                pc_v = mo_v = tot_v = None
                ad_comp_ko = "-"
                item_errors.append(f"검색량 조회 실패: {ad_fatal_err}")
            elif not row:
                st_code = "not_found"
                pc_v = mo_v = tot_v = None
                ad_comp_ko = "-"
            else:
                st_code = normalize_search_status(str(row.get("검색량상태코드") or row.get("검색량상태") or "not_found"))
                pc_v = None if pd.isna(row.get("PC검색량")) else int(row["PC검색량"])
                mo_v = None if pd.isna(row.get("모바일검색량")) else int(row["모바일검색량"])
                tot_v = None if pd.isna(row.get("총검색량")) else int(row["총검색량"])
                ad_comp_ko = str(row.get("경쟁정도") or "-")
                if row.get("오류메시지"):
                    item_errors.append(f"검색량 오류: {row['오류메시지']}")

            blog_total: int | None = None
            vol_30d: dict | None = None

            if include_30d:
                try:
                    vol_30d = _retry_call(estimate_30d_blog_volume, orig_kw, retries=1)
                    calls["ncp_blog"] += int(vol_30d.get("api_calls", 1))
                    blog_total = int(vol_30d.get("total_docs", 0))
                except Exception as exc:
                    item_errors.append(f"블로그 30일 발행량 오류: {exc}")
                    try:
                        blog_total = _retry_call(get_blog_doc_count, orig_kw, retries=1)
                        calls["ncp_blog"] += 1
                    except Exception as exc2:
                        item_errors.append(f"블로그 누적 문서수 오류: {exc2}")
            else:
                try:
                    blog_total = _retry_call(get_blog_doc_count, orig_kw, retries=1)
                    calls["ncp_blog"] += 1
                except Exception as exc:
                    item_errors.append(f"블로그 누적 문서수 오류: {exc}")

            blog_30d = int(vol_30d["estimated_30d"]) if vol_30d else None
            cum_ratio, cum_pct = _safe_ratio(blog_total, tot_v, st_code)
            mon_ratio, mon_pct = _safe_ratio(blog_30d, tot_v, st_code) if include_30d else (None, None)

            prelim = evaluate_preliminary_keyword(
                monthly_search=tot_v,
                doc_count=blog_total,
                est_30d=blog_30d,
                ad_competition=ad_comp_ko,
                search_status=st_code,
                vol_info=vol_30d,
                partial_errors=item_errors or None,
            )

            collected_ts = now_iso()
            has_hard_err = bool(item_errors)
            item_status = "error" if (st_code == "api_error" and blog_total is None) else ("partial_success" if has_hard_err else "success")

            item = {
                "keyword": orig_kw,
                "normalized_keyword": norm_key,
                "status": item_status,
                "level": eff_level,
                "search_volume": {
                    "pc": pc_v,
                    "mobile": mo_v,
                    "total": tot_v,
                    "status": st_code,
                    "is_estimated": st_code == "estimated",
                },
                "competition": {
                    "blog_total": blog_total,
                    "blog_30d": blog_30d,
                    "blog_30d_status": ("ok" if vol_30d else "api_error") if include_30d else "not_requested",
                    "blog_30d_method": vol_30d.get("method") if vol_30d else None,
                    "blog_30d_reliability": vol_30d.get("reliability_label") if vol_30d else None,
                    "blog_30d_sample_days": vol_30d.get("sample_days") if vol_30d else None,
                    "cafe_30d": None,
                    "cafe_30d_status": "not_requested",
                    "monthly_saturation_ratio": mon_ratio,
                    "monthly_saturation_percent": mon_pct,
                    "cumulative_saturation_ratio": cum_ratio,
                    "cumulative_saturation_percent": cum_pct,
                    "ad_competition": _map_ad_comp(ad_comp_ko),
                    "ad_competition_kr": ad_comp_ko if ad_comp_ko != "-" else None,
                },
                "evaluation": {
                    "type": prelim["type"],
                    "grade": prelim["grade"],
                    "grade_label": prelim["grade_label"],
                    "score": prelim["score"],
                    "scoring_version": prelim["scoring_version"],
                    "used_metrics": prelim["used_metrics"],
                    "missing_metrics": prelim["missing_metrics"],
                    "reasons": prelim["reasons"],
                },
                "data_quality": prelim["data_quality"],
                "errors": item_errors,
                "cache": {"hit": False, "collected_at": collected_ts},
            }
            results_by_key[norm_key] = item

            # Cache only clean items (no API errors)
            if not has_hard_err and st_code in ("ok", "estimated", "not_found"):
                ckey, ohash = make_cache_key(cache_cmd, orig_kw, {"level": eff_level}, SCORING_VERSION)
                set_cached_analysis(ckey, cache_cmd, orig_kw, ohash, SCORING_VERSION, item, collected_ts, db_path=db_path)

            time.sleep(0.05)

    ordered = [results_by_key[nk] for _, nk in deduped]
    success_cnt = sum(1 for r in ordered if r["status"] == "success")
    partial_cnt = sum(1 for r in ordered if r["status"] == "partial_success")
    failed_cnt = sum(1 for r in ordered if r["status"] == "error")

    # Optionally save summary snapshot into search_history (compatible with Streamlit History tab)
    if save_history and ordered:
        try:
            hist_rows = []
            for i, r in enumerate(ordered, start=1):
                sv = r["search_volume"]
                cp = r["competition"]
                ev = r["evaluation"]
                row_d: dict[str, Any] = {
                    "입력순서": i,
                    "키워드": r["keyword"],
                    "검색량상태": sv["status"],
                    "PC검색량": sv["pc"],
                    "모바일검색량": sv["mobile"],
                    "총검색량": sv["total"],
                }
                if include_30d:
                    row_d["최근30일발행량"] = cp["blog_30d"]
                    row_d["월간발행포화도"] = cp["monthly_saturation_ratio"]
                    row_d["발행량구분"] = cp["blog_30d_method"] or "-"
                    row_d["발행량신뢰도"] = cp["blog_30d_reliability"] or "-"
                row_d["블로그누적문서수"] = cp["blog_total"]
                row_d["누적포화도"] = cp["cumulative_saturation_ratio"]
                row_d["광고경쟁정도"] = cp["ad_competition_kr"] or "-"
                row_d["간이등급"] = ev["grade_label"]
                hist_rows.append(row_d)
            hist_df = pd.DataFrame(hist_rows)
            label = f"{ordered[0]['keyword']} 외 {len(ordered) - 1}건" if len(ordered) > 1 else ordered[0]["keyword"]
            valid_vols = [r["search_volume"]["total"] for r in ordered if r["search_volume"]["total"] is not None]
            save_history_entry(
                mode="batch",
                keyword=label,
                monthly_search=max(valid_vols) if valid_vols else None,
                grade=ordered[0]["evaluation"]["grade_label"],
                verdict=f"CLI 일괄 분석 ({eff_level}, 총 {len(ordered)}개)",
                payload={"df": hist_df, "include_30d": include_30d, "keywords": [r["keyword"] for r in ordered]},
                db_path=db_path,
            )
        except Exception as exc:
            top_warnings.append({"code": "HISTORY_SAVE_FAILED", "message": f"조사 기록 저장 실패: {exc}"})

    overall_status = _resolve_status(success_cnt + partial_cnt, failed_cnt + partial_cnt if partial_cnt else failed_cnt, len(ordered))
    if partial_cnt > 0 and failed_cnt == 0:
        overall_status = "partial_success"

    return _build_envelope(
        command="batch",
        status=overall_status,
        results=[_strip_compact(r) if compact else r for r in ordered],
        summary={
            "level": eff_level,
            "requested_count": len(keywords),
            "deduplicated_count": len(deduped),
            "returned_count": len(ordered),
            "success_count": success_cnt,
            "partial_count": partial_cnt,
            "failed_count": failed_cnt,
            "cache_hits": cache_hits,
            "truncated": False,
        },
        warnings=top_warnings,
        errors=top_errors,
        api_usage={"paid_apis_called": False, "calls": calls},
    )


# ---------------------------------------------------------------------------
# 5. Single-keyword comprehensive detail analysis (matches Streamlit Naver tab)
# ---------------------------------------------------------------------------
def run_detail_analysis(
    keyword: str,
    include_related: bool = True,
    include_autocomplete: bool = True,
    include_cafe: bool = True,
    include_serp: bool = True,
    related_limit: int = 20,
    force_refresh: bool = False,
    max_age_seconds: int | None = None,
    save_history: bool = True,
    compact: bool = False,
    db_path: str = DEFAULT_DB_PATH,
) -> dict:
    load_project_env()
    clean_kw = normalize_keyword_text(keyword)
    norm_key = normalize_keyword_key(clean_kw)
    ttl = DEFAULT_CACHE_TTL["detail"] if max_age_seconds is None else int(max_age_seconds)
    opts = {
        "related": bool(include_related),
        "ac": bool(include_autocomplete),
        "cafe": bool(include_cafe),
        "serp": bool(include_serp),
        "related_limit": int(related_limit),
    }
    ckey, ohash = make_cache_key("detail", clean_kw, opts, SCORING_VERSION)

    cached = None if force_refresh else get_cached_analysis(ckey, ttl, db_path=db_path)
    if cached:
        item = dict(cached["payload"])
        item["cache"] = {"hit": True, "collected_at": cached["collected_at"]}
        return _build_envelope(
            command="detail",
            status=item.get("status", "success"),
            results=[_strip_compact(item) if compact else item],
            summary={"requested_count": 1, "returned_count": 1, "success_count": 1, "failed_count": 0, "cache_hits": 1},
            warnings=item.get("data_quality", {}).get("warnings", []),
            errors=[{"code": "PARTIAL_ERROR", "message": e} for e in item.get("errors", [])],
            api_usage={"paid_apis_called": False, "calls": {}},
        )

    calls = {"naver_ad": 0, "ncp_blog": 0, "naver_web_cafe": 0, "naver_web_serp": 0, "naver_web_ac": 0}
    partial_errors: list[str] = []

    # 1. Search volume & related keywords (single Naver Ad call!)
    rel_df = pd.DataFrame()
    pc_v: int | None = None
    mo_v: int | None = None
    tot_v: int | None = None
    ad_comp_ko = "-"
    search_st = "not_found"

    try:
        calls["naver_ad"] += 1
        rel_df = get_related_keywords(clean_kw)
        if not rel_df.empty:
            norm_s = rel_df["키워드"].astype(str).str.replace(" ", "", regex=False).str.lower()
            exact_rows = rel_df[norm_s == norm_key]
            if not exact_rows.empty:
                r0 = exact_rows.iloc[0]
                search_st = normalize_search_status(str(r0.get("검색량상태코드") or r0.get("검색량상태") or "ok"))
                pc_v = None if pd.isna(r0.get("PC검색량")) else int(r0["PC검색량"])
                mo_v = None if pd.isna(r0.get("모바일검색량")) else int(r0["모바일검색량"])
                tot_v = None if pd.isna(r0.get("총검색량")) else int(r0["총검색량"])
                ad_comp_ko = str(r0.get("경쟁정도") or "-")
    except Exception as exc:
        search_st = "api_error"
        partial_errors.append(f"네이버 검색광고 API 오류: {exc}")

    # 2. Blog 30d volume + cumulative doc count + Top-10 blog freshness
    vol_info: dict | None = None
    web_vol_info: dict | None = None
    web_vol_error: str | None = None
    blog_30d_comparison: dict | None = None
    fresh_info: dict | None = None
    blog_total: int | None = None

    try:
        vol_info = _retry_call(estimate_30d_blog_volume, clean_kw, retries=1)
        calls["ncp_blog"] += int(vol_info.get("api_calls", 1))
        if vol_info.get("total_docs") is not None:
            blog_total = int(vol_info["total_docs"])
    except Exception as exc:
        partial_errors.append(f"블로그 30일 발행량 오류: {exc}")
        try:
            blog_total = _retry_call(get_blog_doc_count, clean_kw, retries=1)
            calls["ncp_blog"] += 1
        except Exception as exc2:
            partial_errors.append(f"블로그 누적 문서수 오류: {exc2}")

    # Shadow benchmark: also measure post-2027-01-25 web blog 30d volume (non-fatal)
    if vol_info is None or vol_info.get("source") != "section_blog":
        try:
            web_vol_info = estimate_30d_blog_volume_web(clean_kw)
        except Exception as exc:
            web_vol_error = str(exc)
    else:
        web_vol_info = vol_info

    ncp_30d_val = (
        int(vol_info["estimated_30d"])
        if (vol_info is not None and vol_info.get("source", "ncp_api") == "ncp_api")
        else None
    )
    web_30d_val = int(web_vol_info["estimated_30d"]) if web_vol_info is not None else None
    if ncp_30d_val is not None or web_30d_val is not None:
        diff_abs = (web_30d_val - ncp_30d_val) if (ncp_30d_val is not None and web_30d_val is not None) else None
        diff_pct = (
            (0.0 if ncp_30d_val == 0 and web_30d_val == 0 else round(diff_abs / ncp_30d_val * 100.0, 2))
            if (diff_abs is not None and ncp_30d_val is not None and (ncp_30d_val > 0 or web_30d_val == 0))
            else None
        )
        ref_v = ncp_30d_val if ncp_30d_val is not None else web_30d_val
        tier = (
            "100건 미만" if ref_v < 100
            else "100~999건" if ref_v < 1000
            else "1,000~2,999건" if ref_v < 3000
            else "3,000~9,999건" if ref_v < 10000
            else "10,000건+"
        )
        blog_30d_comparison = {
            "keyword": clean_kw,
            "ncp_30d": ncp_30d_val,
            "web_30d": web_30d_val,
            "ncp_method": vol_info.get("method") if (vol_info and vol_info.get("source", "ncp_api") == "ncp_api") else None,
            "web_method": web_vol_info.get("method") if web_vol_info else None,
            "web_source": web_vol_info.get("source") if web_vol_info else None,
            "ncp_total_docs": blog_total,
            "web_total_docs": web_vol_info.get("total_docs") if web_vol_info else None,
            "web_total_capped": bool(web_vol_info.get("total_docs_capped", False)) if web_vol_info else False,
            "diff_abs": diff_abs,
            "diff_pct": diff_pct,
            "abs_err_pct": round(abs(diff_pct), 2) if diff_pct is not None else None,
            "volume_tier": tier,
            "both_ok": ncp_30d_val is not None and web_30d_val is not None,
            "status_note": "CLI 동시 비교 측정",
        }
        if save_history and (ncp_30d_val is not None and web_30d_val is not None):
            try:
                save_blog_volume_benchmark(
                    blog_30d_comparison,
                    source_context="cli_detail",
                    ncp_reliability=vol_info.get("reliability_label") if vol_info else None,
                    web_reliability=web_vol_info.get("reliability_label") if web_vol_info else None,
                    web_error=web_vol_error,
                    db_path=db_path,
                )
            except Exception:
                pass

    try:
        fresh_info = _retry_call(analyze_top_blog_freshness, clean_kw, top_n=10, retries=1)
        calls["ncp_blog"] += int(fresh_info.get("api_calls", 1))
    except Exception as exc:
        partial_errors.append(f"상위 블로그 최신성 오류: {exc}")

    # 3. Cafe 30d volume + Top-10 cafe posts
    cafe_info: dict | None = None
    if include_cafe:
        try:
            cafe_info = _retry_call(analyze_naver_cafe_activity, clean_kw, retries=1)
            calls["naver_web_cafe"] += 1
        except Exception as exc:
            partial_errors.append(f"네이버 카페 분석 오류: {exc}")

    # 4. PC/Mobile SERP section layout
    serp_info: dict | None = None
    if include_serp:
        try:
            serp_info = _retry_call(compare_pc_mobile_serp, clean_kw, retries=1)
            calls["naver_web_serp"] += 2
        except Exception as exc:
            partial_errors.append(f"통합검색 SERP 분석 오류: {exc}")

    # 5. Autocomplete
    ac_items: list[dict] = []
    if include_autocomplete:
        try:
            ac_df = collect_autocomplete_keywords(clean_kw, expand_consonants=False)
            calls["naver_web_ac"] += 1
            ac_items = [
                {
                    "rank": int(r["순번"]),
                    "keyword": str(r["자동완성키워드"]),
                    "source": str(r["수집구분"]),
                }
                for _, r in ac_df.iterrows()
            ]
        except Exception as exc:
            partial_errors.append(f"자동완성 수집 오류: {exc}")

    # 6. Comprehensive opportunity evaluation (exact same function as UI!)
    eval_res = evaluate_keyword_opportunity(
        monthly_search=tot_v,
        doc_count=blog_total,
        vol_info=vol_info,
        fresh_info=fresh_info,
        serp_info=serp_info,
        cafe_info=cafe_info,
        ad_competition=ad_comp_ko,
        search_status=search_st,
        partial_errors=partial_errors or None,
    )

    blog_30d = int(vol_info["estimated_30d"]) if vol_info else None
    cafe_30d = int(cafe_info["estimated_30d"]) if cafe_info else None
    total_content_30d = (
        (blog_30d or 0) + (cafe_30d or 0)
        if (blog_30d is not None or cafe_30d is not None)
        else None
    )

    blog_m_ratio, blog_m_pct = _safe_ratio(blog_30d, tot_v, search_st)
    cafe_m_ratio, cafe_m_pct = _safe_ratio(cafe_30d, tot_v, search_st)
    total_m_ratio, total_m_pct = _safe_ratio(total_content_30d, tot_v, search_st)
    cum_ratio, cum_pct = _safe_ratio(blog_total, tot_v, search_st)

    # Format SERP cleanly
    serp_out = None
    if serp_info:
        pc_d = serp_info.get("pc") or {}
        mo_d = serp_info.get("mobile") or {}
        serp_out = {
            "pc": {
                "first_blog_rank": pc_d.get("first_blog_rank"),
                "ad_count": pc_d.get("ad_count", 0),
                "total_sections": pc_d.get("total_sections", 0),
                "has_shopping": bool(pc_d.get("has_shopping")),
                "has_place": bool(pc_d.get("has_place")),
                "has_smartblock": bool(pc_d.get("has_smartblock")),
                "has_ai_briefing": bool(pc_d.get("has_ai_briefing")),
                "sections": sanitize_json_value(pc_d.get("sections_df")),
            },
            "mobile": {
                "first_blog_rank": mo_d.get("first_blog_rank"),
                "ad_count": mo_d.get("ad_count", 0),
                "total_sections": mo_d.get("total_sections", 0),
                "has_shopping": bool(mo_d.get("has_shopping")),
                "has_place": bool(mo_d.get("has_place")),
                "has_smartblock": bool(mo_d.get("has_smartblock")),
                "has_ai_briefing": bool(mo_d.get("has_ai_briefing")),
                "sections": sanitize_json_value(mo_d.get("sections_df")),
            },
        }

    # Format related keywords (seed-containing first, up to related_limit)
    related_out: list[dict] = []
    if include_related and not rel_df.empty:
        tokens = [t.lower() for t in clean_kw.split() if t.strip()]
        rel_rows_all = []
        for _, r in rel_df.iterrows():
            kw_s = str(r.get("키워드") or "")
            nk = normalize_keyword_key(kw_s)
            if nk == norm_key:
                continue
            r_st = normalize_search_status(str(r.get("검색량상태코드") or r.get("검색량상태") or "ok"))
            rel_rows_all.append(
                {
                    "keyword": kw_s,
                    "normalized_keyword": nk,
                    "contains_seed": all(t in nk for t in tokens) if tokens else False,
                    "search_volume": {
                        "pc": None if pd.isna(r.get("PC검색량")) else int(r["PC검색량"]),
                        "mobile": None if pd.isna(r.get("모바일검색량")) else int(r["모바일검색량"]),
                        "total": None if pd.isna(r.get("총검색량")) else int(r["총검색량"]),
                        "status": r_st,
                        "is_estimated": r_st == "estimated",
                    },
                    "ad_competition": _map_ad_comp(str(r.get("경쟁정도") or "-")),
                }
            )
        rel_rows_all.sort(key=lambda x: (not x["contains_seed"], -(x["search_volume"]["total"] or -1)))
        related_out = rel_rows_all[:related_limit] if related_limit > 0 else rel_rows_all

    collected_ts = now_iso()
    item_status = "partial_success" if partial_errors else "success"
    if search_st == "api_error" and blog_total is None and vol_info is None:
        item_status = "error"

    item = {
        "keyword": clean_kw,
        "normalized_keyword": norm_key,
        "status": item_status,
        "collected_at": collected_ts,
        "search_volume": {
            "pc": pc_v,
            "mobile": mo_v,
            "total": tot_v,
            "status": search_st,
            "is_estimated": search_st == "estimated",
        },
        "competition": {
            "blog_total": blog_total,
            "blog_30d": blog_30d,
            "blog_30d_method": vol_info.get("method") if vol_info else None,
            "blog_30d_daily_avg": vol_info.get("daily_avg") if vol_info else None,
            "blog_30d_sample_days": vol_info.get("sample_days") if vol_info else None,
            "blog_30d_reliability": vol_info.get("reliability_label") if vol_info else None,
            "blog_30d_reliability_detail": vol_info.get("reliability_detail") if vol_info else None,
            "blog_30d_comparison": blog_30d_comparison,
            "cafe_30d": cafe_30d,
            "cafe_30d_status": ("ok" if cafe_info else "api_error") if include_cafe else "not_requested",
            "cafe_30d_method": cafe_info.get("method") if cafe_info else None,
            "cafe_30d_reliability": cafe_info.get("reliability_label") if cafe_info else None,
            "cafe_total": cafe_info.get("total_docs") if cafe_info else None,
            "total_content_30d": total_content_30d,
            "blog_monthly_saturation_ratio": blog_m_ratio,
            "blog_monthly_saturation_percent": blog_m_pct,
            "cafe_monthly_saturation_ratio": cafe_m_ratio,
            "cafe_monthly_saturation_percent": cafe_m_pct,
            "total_monthly_saturation_ratio": total_m_ratio,
            "total_monthly_saturation_percent": total_m_pct,
            "total_saturation_tier": classify_saturation_tier(total_m_pct)[0] if total_m_pct is not None else None,
            "cumulative_saturation_ratio": cum_ratio,
            "cumulative_saturation_percent": cum_pct,
            "ad_competition": _map_ad_comp(ad_comp_ko),
            "ad_competition_kr": ad_comp_ko if ad_comp_ko != "-" else None,
        },
        "evaluation": {
            "type": eval_res["type"],
            "grade": eval_res["grade"],
            "grade_label": eval_res["grade_label"],
            "score": eval_res["score"],
            "scoring_version": eval_res["scoring_version"],
            "one_line_verdict": eval_res["one_line_verdict"],
            "used_metrics": eval_res["used_metrics"],
            "missing_metrics": eval_res["missing_metrics"],
            "reasons": eval_res["reasons"],
            "breakdown": eval_res["breakdown"],
        },
        "top_blogs": {
            "freshness": {
                "count": fresh_info.get("count", 0) if fresh_info else 0,
                "avg_age_days": fresh_info.get("avg_age_days") if fresh_info else None,
                "median_age_days": fresh_info.get("median_age_days") if fresh_info else None,
                "within_30d_count": fresh_info.get("within_30d_count") if fresh_info else None,
                "within_30d_ratio": fresh_info.get("within_30d_ratio") if fresh_info else None,
                "within_90d_count": fresh_info.get("within_90d_count") if fresh_info else None,
                "within_90d_ratio": fresh_info.get("within_90d_ratio") if fresh_info else None,
                "grade": fresh_info.get("freshness_grade") if fresh_info else None,
            },
            "items": fresh_info.get("top_items", []) if fresh_info else [],
        },
        "top_cafes": {
            "status": ("ok" if cafe_info else "api_error") if include_cafe else "not_requested",
            "items": cafe_info.get("top_items", []) if cafe_info else [],
        },
        "serp": serp_out,
        "related_keywords": related_out,
        "autocomplete_keywords": ac_items,
        "data_quality": eval_res["data_quality"],
        "errors": partial_errors,
        "cache": {"hit": False, "collected_at": collected_ts},
    }

    # Cache only when there were no partial API errors
    if not partial_errors:
        set_cached_analysis(ckey, "detail", clean_kw, ohash, SCORING_VERSION, item, collected_ts, db_path=db_path)

    # Save to permanent SQLite search_history (compatible with Streamlit History tab!)
    if save_history and item_status != "error":
        try:
            main_row_hist = {
                "키워드": clean_kw,
                "PC검색량": pc_v if pc_v is not None else 0,
                "모바일검색량": mo_v if mo_v is not None else 0,
                "총검색량": tot_v if tot_v is not None else 0,
                "검색량상태": search_st,
                "경쟁정도": ad_comp_ko,
                "블로그문서수": blog_total if blog_total is not None else 0,
                "포화도": cum_ratio if cum_ratio is not None else 0.0,
            }
            save_history_entry(
                mode="naver",
                keyword=clean_kw,
                monthly_search=tot_v,
                blog_30d=blog_30d,
                cafe_30d=cafe_30d,
                doc_count=blog_total,
                saturation_pct=total_m_pct,
                grade=eval_res["grade_label"],
                score=eval_res["score"],
                verdict=eval_res["one_line_verdict"],
                payload={
                    "keyword": clean_kw,
                    "clean_input": norm_key,
                    "main_row": main_row_hist,
                    "target_df": pd.DataFrame([main_row_hist]),
                    "all_related_df": rel_df if not rel_df.empty else None,
                    "vol_info": vol_info,
                    "fresh_info": fresh_info,
                    "cafe_info": cafe_info,
                    "serp_info": serp_info,
                    "eval_res": eval_res,
                },
                db_path=db_path,
            )
        except Exception as exc:
            partial_errors.append(f"조사 기록 저장 실패: {exc}")

    return _build_envelope(
        command="detail",
        status=item_status,
        results=[_strip_compact(item) if compact else item],
        summary={
            "requested_count": 1,
            "returned_count": 1,
            "success_count": 1 if item_status == "success" else 0,
            "partial_count": 1 if item_status == "partial_success" else 0,
            "failed_count": 1 if item_status == "error" else 0,
            "cache_hits": 0,
        },
        warnings=eval_res["data_quality"]["warnings"],
        errors=[{"code": "PARTIAL_ERROR", "message": e} for e in partial_errors],
        api_usage={"paid_apis_called": False, "calls": calls},
    )


# ---------------------------------------------------------------------------
# 6. Standalone SERP layout analysis
# ---------------------------------------------------------------------------
def run_serp_analysis(
    keyword: str,
    force_refresh: bool = False,
    max_age_seconds: int | None = None,
    db_path: str = DEFAULT_DB_PATH,
) -> dict:
    clean_kw = normalize_keyword_text(keyword)
    ttl = DEFAULT_CACHE_TTL["serp"] if max_age_seconds is None else int(max_age_seconds)
    ckey, ohash = make_cache_key("serp", clean_kw, {}, SCORING_VERSION)

    cached = None if force_refresh else get_cached_analysis(ckey, ttl, db_path=db_path)
    if cached:
        res = dict(cached["payload"])
        res["cache"] = {"hit": True, "collected_at": cached["collected_at"]}
        return _build_envelope(
            command="serp",
            status="success",
            results=[res],
            summary={"requested_count": 1, "returned_count": 1, "success_count": 1, "failed_count": 0, "cache_hits": 1},
            api_usage={"paid_apis_called": False, "calls": {"naver_web_serp": 0}},
        )

    try:
        serp = _retry_call(compare_pc_mobile_serp, clean_kw, retries=1)
        collected_ts = now_iso()
        pc_d = serp.get("pc") or {}
        mo_d = serp.get("mobile") or {}
        out = {
            "keyword": clean_kw,
            "collected_at": collected_ts,
            "pc": {
                "first_blog_rank": pc_d.get("first_blog_rank"),
                "ad_count": pc_d.get("ad_count", 0),
                "total_sections": pc_d.get("total_sections", 0),
                "has_shopping": bool(pc_d.get("has_shopping")),
                "has_place": bool(pc_d.get("has_place")),
                "has_smartblock": bool(pc_d.get("has_smartblock")),
                "has_ai_briefing": bool(pc_d.get("has_ai_briefing")),
                "sections": sanitize_json_value(pc_d.get("sections_df")),
            },
            "mobile": {
                "first_blog_rank": mo_d.get("first_blog_rank"),
                "ad_count": mo_d.get("ad_count", 0),
                "total_sections": mo_d.get("total_sections", 0),
                "has_shopping": bool(mo_d.get("has_shopping")),
                "has_place": bool(mo_d.get("has_place")),
                "has_smartblock": bool(mo_d.get("has_smartblock")),
                "has_ai_briefing": bool(mo_d.get("has_ai_briefing")),
                "sections": sanitize_json_value(mo_d.get("sections_df")),
            },
            "cache": {"hit": False, "collected_at": collected_ts},
        }
        set_cached_analysis(ckey, "serp", clean_kw, ohash, SCORING_VERSION, out, collected_ts, db_path=db_path)
        return _build_envelope(
            command="serp",
            status="success",
            results=[out],
            summary={"requested_count": 1, "returned_count": 1, "success_count": 1, "failed_count": 0, "cache_hits": 0},
            api_usage={"paid_apis_called": False, "calls": {"naver_web_serp": 2}},
        )
    except Exception as exc:
        return _build_envelope(
            command="serp",
            status="error",
            results=[],
            summary={"requested_count": 1, "returned_count": 0, "success_count": 0, "failed_count": 1, "cache_hits": 0},
            errors=[{"code": "NAVER_SERP_ERROR", "message": str(exc)}],
            api_usage={"paid_apis_called": False, "calls": {"naver_web_serp": 2}},
        )


# ---------------------------------------------------------------------------
# 7. Standalone Naver DataLab Search Trend
# ---------------------------------------------------------------------------
def run_trend_analysis(
    keywords: list[str],
    period: str = "1년",
    time_unit: str = "month",
    device: str = "",
    gender: str = "",
    force_refresh: bool = False,
    max_age_seconds: int | None = None,
    db_path: str = DEFAULT_DB_PATH,
) -> dict:
    load_project_env()
    deduped = deduplicate_keywords(keywords)[:5]
    kw_list = [orig for orig, _ in deduped]
    if not kw_list:
        return _build_envelope(
            command="trend",
            status="error",
            results=[],
            summary={"requested_count": 0, "returned_count": 0},
            errors=[{"code": "EMPTY_KEYWORDS", "message": "트렌드 분석할 키워드를 1~5개 입력해주세요."}],
        )

    eff_period = period if period in PERIOD_DAYS_MAP else "1년"
    eff_unit = TIME_UNIT_MAP.get(time_unit, time_unit)
    if eff_unit not in ("date", "week", "month"):
        eff_unit = "month"
    eff_device = DEVICE_MAP.get(device, device)
    eff_gender = GENDER_MAP.get(gender, gender)

    ttl = DEFAULT_CACHE_TTL["trend"] if max_age_seconds is None else int(max_age_seconds)
    opt = {"period": eff_period, "unit": eff_unit, "device": eff_device, "gender": eff_gender}
    ckey, ohash = make_cache_key("trend", "|".join(kw_list), opt, SCORING_VERSION)

    cached = None if force_refresh else get_cached_analysis(ckey, ttl, db_path=db_path)
    if cached:
        out = dict(cached["payload"])
        out["cache"] = {"hit": True, "collected_at": cached["collected_at"]}
        return _build_envelope(
            command="trend",
            status="success",
            results=[out],
            summary={"requested_count": len(kw_list), "returned_count": 1, "cache_hits": 1},
            api_usage={"paid_apis_called": False, "calls": {"ncp_datalab": 0}},
        )

    try:
        start_date, end_date = compute_date_range(eff_period)
        t_df = get_search_trend(
            keywords=kw_list,
            start_date=start_date,
            end_date=end_date,
            time_unit=eff_unit,
            device=eff_device,
            gender=eff_gender,
        )
        collected_ts = now_iso()
        series_map: dict[str, list[dict]] = {}
        for _, r in t_df.iterrows():
            k = str(r["키워드"])
            series_map.setdefault(k, []).append({"period": str(r["기간"]), "ratio": float(r["검색지수"])})

        out = {
            "keywords": kw_list,
            "start_date": start_date,
            "end_date": end_date,
            "time_unit": eff_unit,
            "device": eff_device or "all",
            "gender": eff_gender or "all",
            "series": series_map,
            "cache": {"hit": False, "collected_at": collected_ts},
        }
        set_cached_analysis(ckey, "trend", "|".join(kw_list), ohash, SCORING_VERSION, out, collected_ts, db_path=db_path)
        return _build_envelope(
            command="trend",
            status="success",
            results=[out],
            summary={"requested_count": len(kw_list), "returned_count": 1, "cache_hits": 0},
            api_usage={"paid_apis_called": False, "calls": {"ncp_datalab": 1}},
        )
    except Exception as exc:
        return _build_envelope(
            command="trend",
            status="error",
            results=[],
            summary={"requested_count": len(kw_list), "returned_count": 0, "cache_hits": 0},
            errors=[{"code": "NAVER_DATALAB_ERROR", "message": str(exc)}],
            api_usage={"paid_apis_called": False, "calls": {"ncp_datalab": 1}},
        )


# ---------------------------------------------------------------------------
# 8. History query (read-only access to existing SQLite search_history)
# ---------------------------------------------------------------------------
def run_history_query(
    keyword: str = "",
    days: int | None = 30,
    mode: str = "all",
    limit: int = 100,
    record_id: int | None = None,
    db_path: str = DEFAULT_DB_PATH,
) -> dict:
    if record_id is not None:
        detail = get_history_detail(int(record_id), db_path=db_path)
        if not detail:
            return _build_envelope(
                command="history",
                status="error",
                results=[],
                summary={"record_id": record_id, "returned_count": 0},
                errors=[{"code": "RECORD_NOT_FOUND", "message": f"ID={record_id} 기록을 찾을 수 없습니다."}],
            )
        return _build_envelope(
            command="history",
            status="success",
            results=[sanitize_json_value(detail)],
            summary={"record_id": record_id, "returned_count": 1},
        )

    df = list_history(days=days, mode=mode, search_text=keyword, limit=limit, db_path=db_path)
    stats = get_history_stats(db_path=db_path)
    records = sanitize_json_value(df)
    return _build_envelope(
        command="history",
        status="success",
        results=records,
        summary={
            "filter_keyword": keyword or None,
            "filter_days": days,
            "filter_mode": mode,
            "returned_count": len(records),
            "db_total_records": stats["total"],
            "db_unique_keywords": stats["unique_keywords"],
            "db_size_kb": stats["size_kb"],
        },
    )


# ---------------------------------------------------------------------------
# 9. Health check (zero secret exposure!)
# ---------------------------------------------------------------------------
def run_health_check(
    test_connections: bool = False,
    db_path: str = DEFAULT_DB_PATH,
) -> dict:
    load_project_env()

    env_flags = {
        "NAVER_AD_CUSTOMER_ID": bool((os.getenv("NAVER_AD_CUSTOMER_ID") or "").strip()),
        "NAVER_AD_ACCESS_LICENSE": bool((os.getenv("NAVER_AD_ACCESS_LICENSE") or "").strip()),
        "NAVER_AD_SECRET_KEY": bool((os.getenv("NAVER_AD_SECRET_KEY") or "").strip()),
        "NCP_CLIENT_ID": bool((os.getenv("NCP_CLIENT_ID") or "").strip()),
        "NCP_CLIENT_SECRET": bool((os.getenv("NCP_CLIENT_SECRET") or "").strip()),
        "DATAFORSEO_LOGIN": bool((os.getenv("DATAFORSEO_LOGIN") or "").strip()),
        "DATAFORSEO_PASSWORD": bool((os.getenv("DATAFORSEO_PASSWORD") or "").strip()),
        "SERPER_API_KEY": bool((os.getenv("SERPER_API_KEY") or "").strip()),
    }
    naver_ad_ready = all(
        env_flags[k] for k in ("NAVER_AD_CUSTOMER_ID", "NAVER_AD_ACCESS_LICENSE", "NAVER_AD_SECRET_KEY")
    )
    ncp_ready = all(env_flags[k] for k in ("NCP_CLIENT_ID", "NCP_CLIENT_SECRET"))

    deps = {
        pkg: bool(importlib.util.find_spec(pkg))
        for pkg in ("requests", "pandas", "dotenv", "sqlite3")
    }

    db_ok = False
    db_stats = {}
    db_err = None
    try:
        db_stats = get_history_stats(db_path=db_path)
        db_ok = True
    except Exception as exc:
        db_err = str(exc)

    conn_tests: dict[str, Any] = {}
    errors: list[dict] = []
    if test_connections:
        if ncp_ready:
            ncp_blog = test_ncp_connection(endpoint_url=os.getenv("NCP_BLOG_SEARCH_URL") or DEFAULT_BLOG_SEARCH_URL)
            conn_tests["ncp_blog"] = {"ok": bool(ncp_blog["ok"]), "message": ncp_blog["message"]}
            if not ncp_blog["ok"]:
                errors.append({"code": "NCP_BLOG_TEST_FAILED", "message": ncp_blog["message"]})
            ncp_cafe = test_ncp_cafe_connection()
            conn_tests["ncp_cafe_optional"] = {"ok": bool(ncp_cafe["ok"]), "message": ncp_cafe["message"]}
        if naver_ad_ready:
            try:
                vdf, _ = get_keyword_volumes_with_meta(["테스트"], delay=0.0, retries=0)
                ok_ad = not vdf.empty and str(vdf["검색량상태코드"].iloc[0]) != "api_error"
                conn_tests["naver_ad"] = {"ok": ok_ad, "message": "네이버 검색광고 API 연결 성공" if ok_ad else "응답 오류"}
                if not ok_ad:
                    errors.append({"code": "NAVER_AD_TEST_FAILED", "message": "네이버 검색광고 API 연결 실패"})
            except Exception as exc:
                conn_tests["naver_ad"] = {"ok": False, "message": str(exc)}
                errors.append({"code": "NAVER_AD_TEST_FAILED", "message": str(exc)})

    overall_ok = naver_ad_ready and ncp_ready and all(deps.values()) and db_ok and not errors
    result_obj = {
        "project_dir": _PROJECT_DIR,
        "env_file_exists": os.path.exists(_ENV_PATH),
        "credentials_configured": env_flags,
        "ready": {
            "naver_ad": naver_ad_ready,
            "ncp_hub": ncp_ready,
            "google_serper_optional": env_flags["SERPER_API_KEY"],
            "google_dataforseo_optional_paid": env_flags["DATAFORSEO_LOGIN"] and env_flags["DATAFORSEO_PASSWORD"],
        },
        "dependencies": deps,
        "storage": {
            "db_path": db_path,
            "accessible": db_ok,
            "error": db_err,
            "stats": db_stats,
        },
        "connection_tests": conn_tests if test_connections else None,
    }

    return _build_envelope(
        command="health",
        status="success" if overall_ok else ("partial_success" if (db_ok and all(deps.values())) else "error"),
        results=[result_obj],
        summary={
            "all_required_ready": overall_ok,
            "naver_ready": naver_ad_ready and ncp_ready,
            "db_accessible": db_ok,
            "tested_live_connections": test_connections,
        },
        errors=errors,
    )
