from __future__ import annotations

import pandas as pd

SCORING_VERSION = "2.1"


def normalize_search_status(status: str | None) -> str:
    """Normalize Korean or English search-volume status strings to standard codes.

    Standard codes: 'ok' | 'estimated' | 'not_found' | 'api_error' | 'not_requested'
    """
    raw = (status or "").strip()
    low = raw.lower()
    if low in ("ok", "정상", ""):
        return "ok"
    if low in ("estimated",) or "10회 미만" in raw or "추정" in raw:
        return "estimated"
    if low in ("not_found", "미확인"):
        return "not_found"
    if low in ("not_requested", "미요청"):
        return "not_requested"
    if low.startswith("api_error") or raw.startswith("API오류") or "오류" in raw:
        return "api_error"
    return "ok"


def validate_keyword_data_quality(
    monthly_search: int | None = None,
    search_status: str = "ok",
    doc_count: int | None = None,
    vol_info: dict | None = None,
    cafe_info: dict | None = None,
    fresh_info: dict | None = None,
    serp_info: dict | None = None,
    partial_errors: list[str] | None = None,
    requested_blog_total: bool = True,
    requested_blog_30d: bool = False,
    requested_cafe: bool = False,
    requested_serp: bool = False,
) -> dict:
    """Inspect keyword metrics for inconsistencies, low reliability, and missing fields.

    Never mutates or deletes raw data; returns structured quality warnings and missing fields.
    """
    norm_st = normalize_search_status(search_status)
    warnings: list[dict] = []
    missing_fields: list[str] = []

    if monthly_search is None or norm_st in ("not_found", "api_error", "not_requested"):
        missing_fields.append("search_volume.total")
        warnings.append(
            {
                "code": "MISSING_SEARCH_VOLUME",
                "severity": "high",
                "message": f"월간 검색량이 확인되지 않아({norm_st}) 포화도 및 검색량 기반 등급 판정을 보류했습니다.",
            }
        )
    elif monthly_search < 0:
        warnings.append(
            {
                "code": "NEGATIVE_METRIC_VALUE",
                "severity": "high",
                "message": f"월간 검색량이 음수({monthly_search})로 비정상 값입니다.",
            }
        )
    elif norm_st == "estimated":
        warnings.append(
            {
                "code": "INCONSISTENT_SOURCE_SCOPE",
                "severity": "low",
                "message": "네이버 검색광고 API가 10회 미만('< 10')으로 반환해 추정치(5)로 계산되었으므로 포화도 해석에 주의가 필요합니다.",
            }
        )

    if doc_count is None:
        if requested_blog_total:
            missing_fields.append("competition.blog_total")
    elif doc_count < 0:
        warnings.append(
            {
                "code": "NEGATIVE_METRIC_VALUE",
                "severity": "high",
                "message": f"블로그 누적 문서수가 음수({doc_count})로 비정상 값입니다.",
            }
        )

    if vol_info:
        blog_30d = vol_info.get("estimated_30d")
        method = str(vol_info.get("method") or "")
        sample_days = vol_info.get("sample_days")
        if blog_30d is not None and blog_30d < 0:
            warnings.append(
                {
                    "code": "NEGATIVE_METRIC_VALUE",
                    "severity": "high",
                    "message": f"최근 30일 블로그 발행량이 음수({blog_30d})로 비정상 값입니다.",
                }
            )
        if blog_30d is not None and doc_count is not None and doc_count >= 0 and blog_30d > doc_count:
            warnings.append(
                {
                    "code": "VOLUME_EXCEEDS_TOTAL_DOCS",
                    "severity": "high",
                    "message": (
                        f"최근 30일 블로그 발행량({blog_30d:,}건)이 누적 문서수({doc_count:,}건)를 초과했습니다. "
                        "단기 표본 역산 오차 또는 검색 색인 범위 차이이므로 포화도·등급 해석에 주의하세요."
                    ),
                }
            )
        if method == "capped_high" or (method == "extrapolated" and sample_days is not None and float(sample_days) <= 3.0):
            warnings.append(
                {
                    "code": "LOW_ESTIMATION_RELIABILITY",
                    "severity": "medium",
                    "message": (
                        f"최근 30일 블로그 발행량이 단기 표본({sample_days}일 · {vol_info.get('reliability_label', '')}) "
                        "기반 추정치이므로 변동 오차가 클 수 있습니다."
                    ),
                }
            )
    elif requested_blog_30d:
        missing_fields.append("competition.blog_30d")

    if cafe_info:
        c_method = str(cafe_info.get("method") or "")
        c_days = cafe_info.get("sample_days")
        if vol_info:
            warnings.append(
                {
                    "code": "INCONSISTENT_SOURCE_SCOPE",
                    "severity": "low",
                    "message": (
                        "블로그 30일 발행량(NCP 공식 블로그 API)과 카페 30일 발행량(네이버 웹 카페 검색 노출 기준)은 "
                        "수집 출처와 필터링 범위가 서로 다릅니다."
                    ),
                }
            )
        if c_method == "capped_high" or (c_method == "extrapolated" and c_days is not None and float(c_days) < 3.0):
            warnings.append(
                {
                    "code": "LOW_ESTIMATION_RELIABILITY",
                    "severity": "medium",
                    "message": (
                        f"최근 30일 카페 발행량이 단기 표본({c_days}일 · {cafe_info.get('reliability_label', '')}) "
                        "기반 추정치이므로 참고용으로만 활용하세요."
                    ),
                }
            )
    elif requested_cafe:
        missing_fields.append("competition.cafe_30d")

    if requested_serp and not serp_info:
        missing_fields.append("serp")

    if fresh_info is None and requested_blog_30d:
        missing_fields.append("top_blogs")

    if partial_errors:
        warnings.append(
            {
                "code": "API_PARTIAL_FAILURE",
                "severity": "medium",
                "message": f"일부 하위 분석 API 호출이 실패했습니다 ({len(partial_errors)}건): {'; '.join(partial_errors[:3])}",
            }
        )

    # Deduplicate warning codes while keeping distinct messages
    seen_pairs: set[tuple[str, str]] = set()
    unique_warnings: list[dict] = []
    for w in warnings:
        pair = (w["code"], w["message"])
        if pair not in seen_pairs:
            seen_pairs.add(pair)
            unique_warnings.append(w)

    return {
        "warnings": unique_warnings,
        "warning_codes": list(dict.fromkeys(w["code"] for w in unique_warnings)),
        "missing_fields": list(dict.fromkeys(missing_fields)),
        "has_high_severity_warning": any(w["severity"] == "high" for w in unique_warnings),
    }


def _grade_from_score(score: int) -> tuple[str, str, str]:
    """Return (grade_code, grade_label, badge_color) on a BlackKiwi-style 15-tier scale (S+ ~ D-)."""
    if score >= 93:
        return "S+", "S+ (최상급 블루오션)", "green"
    if score >= 87:
        return "S", "S (강력 추천)", "green"
    if score >= 82:
        return "S-", "S- (매우 유리)", "green"
    if score >= 77:
        return "A+", "A+ (공략 추천)", "blue"
    if score >= 71:
        return "A", "A (공략 유리)", "blue"
    if score >= 66:
        return "A-", "A- (공략 양호)", "blue"
    if score >= 60:
        return "B+", "B+ (도전 유망)", "orange"
    if score >= 54:
        return "B", "B (도전 가능)", "orange"
    if score >= 48:
        return "B-", "B- (차별화 필요)", "orange"
    if score >= 42:
        return "C+", "C+ (경쟁 다소 높음)", "orange"
    if score >= 36:
        return "C", "C (경쟁 높음)", "orange"
    if score >= 30:
        return "C-", "C- (진입 부담)", "red"
    if score >= 22:
        return "D+", "D+ (진입 어려움)", "red"
    if score >= 14:
        return "D", "D (매우 어려움)", "red"
    return "D-", "D- (비추천)", "red"


def evaluate_preliminary_keyword(
    monthly_search: int | None,
    doc_count: int | None,
    est_30d: int | None = None,
    ad_competition: str | None = None,
    search_status: str = "ok",
    vol_info: dict | None = None,
    partial_errors: list[str] | None = None,
) -> dict:
    """Structured preliminary screening evaluation (간이 평가) used by batch, related tables, and CLI."""
    norm_st = normalize_search_status(search_status)
    eff_vol_info = vol_info if vol_info is not None else (
        {"estimated_30d": est_30d, "method": "unknown"} if est_30d is not None else None
    )
    dq = validate_keyword_data_quality(
        monthly_search=monthly_search,
        search_status=norm_st,
        doc_count=doc_count,
        vol_info=eff_vol_info,
        partial_errors=partial_errors,
    )

    used_metrics: list[str] = []
    missing_metrics: list[str] = ["cafe_30d", "top_blog_freshness", "mobile_serp_layout"]

    if norm_st == "api_error":
        return {
            "type": "preliminary",
            "grade": "ERROR",
            "grade_label": "오류 (재조회 필요)",
            "score": None,
            "badge_color": "red",
            "scoring_version": SCORING_VERSION,
            "used_metrics": used_metrics,
            "missing_metrics": ["search_volume"] + missing_metrics,
            "reasons": ["검색량 API 호출 오류로 간이 등급 판정을 보류했습니다."],
            "data_quality": dq,
        }

    if monthly_search is None or norm_st in ("not_found", "not_requested"):
        return {
            "type": "preliminary",
            "grade": "PENDING",
            "grade_label": "미확인 (검색량 없음)",
            "score": None,
            "badge_color": "gray",
            "scoring_version": SCORING_VERSION,
            "used_metrics": used_metrics,
            "missing_metrics": ["search_volume"] + missing_metrics,
            "reasons": ["검색량이 미확인 상태이므로 간이 등급 판정을 보류했습니다."],
            "data_quality": dq,
        }

    if doc_count is None:
        return {
            "type": "preliminary",
            "grade": "PENDING",
            "grade_label": "판정 보류 (문서수 없음)",
            "score": None,
            "badge_color": "gray",
            "scoring_version": SCORING_VERSION,
            "used_metrics": ["monthly_search"],
            "missing_metrics": ["blog_total_docs", "blog_30d"] + missing_metrics,
            "reasons": ["블로그 누적 문서수가 없어 간이 등급 판정을 보류했습니다."],
            "data_quality": dq,
        }

    used_metrics.extend(["monthly_search", "blog_total_docs"])
    if est_30d is not None:
        used_metrics.append("blog_30d")
    else:
        missing_metrics.insert(0, "blog_30d")
    if ad_competition and ad_competition != "-":
        used_metrics.append("ad_competition")

    if monthly_search == 0:
        return {
            "type": "preliminary",
            "grade": "D-",
            "grade_label": "D- (수요 없음)",
            "score": 0,
            "badge_color": "red",
            "scoring_version": SCORING_VERSION,
            "used_metrics": used_metrics,
            "missing_metrics": missing_metrics,
            "reasons": ["월간 검색량이 실제 0회로 확인되었습니다."],
            "data_quality": dq,
        }

    if monthly_search <= 10:
        lbl = "D- (10회 미만)" if norm_st == "estimated" else "D- (수요 미미)"
        return {
            "type": "preliminary",
            "grade": "D-",
            "grade_label": lbl,
            "score": 8,
            "badge_color": "red",
            "scoring_version": SCORING_VERSION,
            "used_metrics": used_metrics,
            "missing_metrics": missing_metrics,
            "reasons": ["월간 검색량이 10회 이하로 매우 적습니다."],
            "data_quality": dq,
        }

    # Demand score (0-35)
    if monthly_search >= 5000:
        demand_pts = 35
    elif monthly_search >= 1500:
        demand_pts = 31
    elif monthly_search >= 500:
        demand_pts = 26
    elif monthly_search >= 150:
        demand_pts = 19
    else:
        demand_pts = 11

    # Cumulative saturation score (0-35) with absolute document-volume competition cap
    cum_sat = doc_count / max(monthly_search, 1)
    if cum_sat <= 1.0:
        cum_pts = 35
    elif cum_sat <= 5.0:
        cum_pts = 29
    elif cum_sat <= 20.0:
        cum_pts = 22
    elif cum_sat <= 80.0:
        cum_pts = 14
    elif cum_sat <= 250.0:
        cum_pts = 7
    else:
        cum_pts = 2

    if doc_count >= 500_000:
        cum_pts = min(cum_pts, 2)
    elif doc_count >= 100_000:
        cum_pts = min(cum_pts, 7)
    elif doc_count >= 30_000:
        cum_pts = min(cum_pts, 14)

    reasons: list[str] = [f"월간 검색량 {monthly_search:,}회 · 누적 포화도 {cum_sat:.2f} ({doc_count:,}건)"]

    # 30-day monthly saturation score (0-30)
    if est_30d is not None:
        m_sat = est_30d / max(monthly_search, 1)
        if m_sat < 0.05:
            m_pts = 30
        elif m_sat < 0.10:
            m_pts = 26
        elif m_sat < 0.30:
            m_pts = 19
        elif m_sat < 0.50:
            m_pts = 11
        elif m_sat < 1.00:
            m_pts = 5
        else:
            m_pts = 1
        total = demand_pts + cum_pts + m_pts
        reasons.append(f"블로그 30일 발행 포화도 {m_sat * 100:.1f}% ({est_30d:,}건)")
    else:
        total = int(round((demand_pts + cum_pts) / 70.0 * 100.0))

    if (ad_competition or "").strip() == "높음":
        if doc_count >= 100_000:
            total -= 12
        elif doc_count >= 30_000:
            total -= 7
        else:
            total -= 3

    total = max(0, min(100, total))
    grade_code, grade_label, badge_color = _grade_from_score(total)
    return {
        "type": "preliminary",
        "grade": grade_code,
        "grade_label": grade_label,
        "score": total,
        "badge_color": badge_color,
        "scoring_version": SCORING_VERSION,
        "used_metrics": used_metrics,
        "missing_metrics": missing_metrics,
        "reasons": reasons,
        "data_quality": dq,
    }


def grade_keyword_row(
    monthly_search: int | None,
    doc_count: int | None,
    est_30d: int | None = None,
    ad_competition: str | None = None,
    search_status: str = "정상",
) -> str:
    """Fast per-row screening grade label (간이 평가) delegating to evaluate_preliminary_keyword."""
    res = evaluate_preliminary_keyword(
        monthly_search=monthly_search,
        doc_count=doc_count,
        est_30d=est_30d,
        ad_competition=ad_competition,
        search_status=search_status,
    )
    return str(res["grade_label"])


def classify_saturation_tier(sat_pct: float) -> tuple[str, str]:
    """Return (korean_tier_label, badge_color) matching BlackKiwi monthly saturation bands."""
    if sat_pct < 5.0:
        return "매우 낮음", "green"
    if sat_pct < 10.0:
        return "낮음", "green"
    if sat_pct < 30.0:
        return "보통", "blue"
    if sat_pct < 50.0:
        return "높음", "orange"
    if sat_pct < 100.0:
        return "매우 높음", "red"
    return "과포화", "red"


def evaluate_keyword_opportunity(
    monthly_search: int | None,
    doc_count: int | None,
    vol_info: dict | None = None,
    fresh_info: dict | None = None,
    serp_info: dict | None = None,
    cafe_info: dict | None = None,
    ad_competition: str | None = None,
    search_status: str = "ok",
    partial_errors: list[str] | None = None,
) -> dict:
    """Compute comprehensive 0-100 Naver keyword opportunity score (15-tier S+ ~ D-).

    Withholds grade (`grade="PENDING"`, `score=None`) when search volume is missing/unconfirmed
    instead of silently treating missing data as 0 searches. Preserves true 0 when status == 'ok'.
    """
    norm_st = normalize_search_status(search_status)
    dq = validate_keyword_data_quality(
        monthly_search=monthly_search,
        search_status=norm_st,
        doc_count=doc_count,
        vol_info=vol_info,
        cafe_info=cafe_info,
        fresh_info=fresh_info,
        serp_info=serp_info,
        partial_errors=partial_errors,
        requested_blog_30d=True,
        requested_cafe=True,
        requested_serp=True,
    )

    used_metrics: list[str] = []
    missing_metrics: list[str] = []
    if monthly_search is not None and norm_st in ("ok", "estimated"):
        used_metrics.append("monthly_search")
    else:
        missing_metrics.append("monthly_search")
    if doc_count is not None:
        used_metrics.append("blog_total_docs")
    else:
        missing_metrics.append("blog_total_docs")
    if vol_info:
        used_metrics.append("blog_30d")
    else:
        missing_metrics.append("blog_30d")
    if cafe_info:
        used_metrics.append("cafe_30d")
    else:
        missing_metrics.append("cafe_30d")
    if fresh_info and fresh_info.get("count", 0) > 0:
        used_metrics.append("top_blog_freshness")
    else:
        missing_metrics.append("top_blog_freshness")
    if serp_info and isinstance(serp_info.get("mobile"), dict):
        used_metrics.append("mobile_serp_layout")
    else:
        missing_metrics.append("mobile_serp_layout")

    if monthly_search is None or norm_st in ("not_found", "api_error", "not_requested"):
        pending_lbl = (
            "판정 보류 (검색량 API 오류)"
            if norm_st == "api_error"
            else "판정 보류 (검색량 미확인)"
        )
        return {
            "type": "comprehensive",
            "score": None,
            "grade": "ERROR" if norm_st == "api_error" else "PENDING",
            "grade_label": pending_lbl,
            "badge_color": "red" if norm_st == "api_error" else "gray",
            "scoring_version": SCORING_VERSION,
            "used_metrics": used_metrics,
            "missing_metrics": missing_metrics,
            "one_line_verdict": (
                "월간 검색량을 확인하지 못해 종합 등급 및 포화도 판정을 보류했습니다. "
                "발행량·상위 블로그·자동완성·연관 키워드를 함께 참고하거나 재조회해 주세요."
            ),
            "reasons": [
                f"월간 검색량 상태가 '{norm_st}'이므로 포화도 및 종합등급 계산을 보류했습니다."
            ],
            "breakdown": [],
            "data_quality": dq,
        }

    if doc_count is None:
        doc_count = 0

    if monthly_search == 0 and norm_st == "ok":
        return {
            "type": "comprehensive",
            "score": 0,
            "grade": "D-",
            "grade_label": "D- (수요 없음)",
            "badge_color": "red",
            "scoring_version": SCORING_VERSION,
            "used_metrics": used_metrics,
            "missing_metrics": missing_metrics,
            "one_line_verdict": "월간 검색량이 실제 0회로 확인되어 단독 공략 수요가 없습니다.",
            "reasons": ["월간 검색량이 실제 0회(정상 조회)로 확인되었습니다."],
            "breakdown": [
                {"평가 항목": "월간 검색량", "획득/배점": "0 / 25", "측정값": "0회 (정상 조회)", "판정": "수요 없음"}
            ],
            "data_quality": dq,
        }

    reasons: list[str] = []
    breakdown: list[dict] = []

    # 1. Search demand (max 25)
    if monthly_search >= 5000:
        demand_pts = 25
        demand_note = "대형 수요"
        reasons.append(f"월간 검색량({monthly_search:,}회)이 충분해 상위 노출 시 유입 효과가 큽니다.")
    elif monthly_search >= 1000:
        demand_pts = 21
        demand_note = "안정 중형"
        reasons.append(f"월간 검색량({monthly_search:,}회)이 안정적인 중형 키워드입니다.")
    elif monthly_search >= 300:
        demand_pts = 16
        demand_note = "적정 틈새"
        reasons.append(f"월간 검색량({monthly_search:,}회)이 적당한 틈새 키워드입니다.")
    elif monthly_search >= 50:
        demand_pts = 10
        demand_note = "소규모 수요"
        reasons.append(f"월간 검색량({monthly_search:,}회)이 적은 편이라 세부 키워드 묶음 공략이 적합합니다.")
    else:
        demand_pts = 4
        demand_note = "수요 미미"
        reasons.append(f"월간 검색량({monthly_search:,}회)이 매우 적습니다.")

    breakdown.append(
        {
            "평가 항목": "월간 검색량",
            "획득/배점": f"{demand_pts} / 25",
            "측정값": f"{monthly_search:,}회",
            "판정": demand_note,
        }
    )

    # 2. Monthly publishing saturation (max 25, Blog + Cafe combined like BlackKiwi!)
    if vol_info or cafe_info:
        blog_30d = int(vol_info.get("estimated_30d", 0)) if vol_info else 0
        cafe_30d = int(cafe_info.get("estimated_30d", 0)) if cafe_info else 0
        combined_30d = blog_30d + cafe_30d

        b_pct = blog_30d / max(monthly_search, 1) * 100.0
        c_pct = cafe_30d / max(monthly_search, 1) * 100.0
        m_sat = combined_30d / max(monthly_search, 1)
        m_pct = m_sat * 100.0

        scope_label = "블로그+카페" if (vol_info and cafe_info) else ("블로그" if vol_info else "카페")
        measure_txt = (
            f"전체 {m_pct:.1f}% (블로그 {b_pct:.1f}% + 카페 {c_pct:.1f}%)"
            if (vol_info and cafe_info)
            else f"{m_pct:.1f}%"
        )

        if m_sat < 0.05:
            m_pts = 25
            m_note = "매우 낮음 (<5%)"
            reasons.append(f"월간 콘텐츠 포화도({scope_label}) {m_pct:.1f}% — 매우 낮음 구간으로 블루오션입니다.")
        elif m_sat < 0.10:
            m_pts = 22
            m_note = "낮음 (5~10%)"
            reasons.append(f"월간 콘텐츠 포화도({scope_label}) {m_pct:.1f}% — 낮음 구간으로 신규 진입이 유리합니다.")
        elif m_sat < 0.30:
            m_pts = 16
            m_note = "보통 (10~30%)"
            reasons.append(f"월간 콘텐츠 포화도({scope_label}) {m_pct:.1f}% — 보통 수준의 경쟁입니다.")
        elif m_sat < 0.50:
            m_pts = 9
            m_note = "높음 (30~50%)"
            reasons.append(f"월간 콘텐츠 포화도({scope_label}) {m_pct:.1f}% — 높음 구간으로 경쟁이 치열합니다.")
        elif m_sat < 1.00:
            m_pts = 4
            m_note = "매우 높음 (50~100%)"
            reasons.append(
                f"월간 콘텐츠 포화도({scope_label}) {m_pct:.1f}% — 매우 높음 구간이라 세부 키워드 우회가 필요합니다."
            )
        else:
            m_pts = 1
            m_note = "과포화 (100%+)"
            reasons.append(
                f"월간 콘텐츠 포화도({scope_label}) {m_pct:.1f}%로 검색량보다 신규 발행량이 더 많은 과포화 상태입니다."
            )
        breakdown.append(
            {
                "평가 항목": f"월간 콘텐츠 포화도 ({scope_label})",
                "획득/배점": f"{m_pts} / 25",
                "측정값": measure_txt,
                "판정": m_note,
            }
        )
    else:
        m_pts = 10
        breakdown.append(
            {
                "평가 항목": "월간 콘텐츠 포화도 (블로그+카페)",
                "획득/배점": "10 / 25",
                "측정값": "미조회",
                "판정": "기본값 적용",
            }
        )

    # 3. Cumulative saturation (max 20) + absolute cumulative doc-volume competition cap
    cum_sat = doc_count / max(monthly_search, 1)
    if cum_sat <= 1.0:
        cum_pts, cum_note = 20, "매우 낮음 (≤1)"
    elif cum_sat <= 5.0:
        cum_pts, cum_note = 15, "낮음 (≤5)"
    elif cum_sat <= 15.0:
        cum_pts, cum_note = 10, "보통 (≤15)"
    elif cum_sat <= 50.0:
        cum_pts, cum_note = 5, "높음 (≤50)"
    else:
        cum_pts, cum_note = 1, "매우 높음 (50+)"

    if doc_count >= 500_000 and cum_pts > 2:
        cum_pts, cum_note = 2, "초대형 누적 문서 (50만건+)"
    elif doc_count >= 100_000 and cum_pts > 5:
        cum_pts, cum_note = 5, "대형 누적 문서 (10만건+)"
    elif doc_count >= 30_000 and cum_pts > 10:
        cum_pts, cum_note = 10, "누적 문서 많음 (3만건+)"

    breakdown.append(
        {
            "평가 항목": "누적 포화도 · 문서 규모",
            "획득/배점": f"{cum_pts} / 20",
            "측정값": f"{cum_sat:.2f} ({doc_count:,}건)",
            "판정": cum_note,
        }
    )

    is_heavy_commercial = (ad_competition or "").strip() == "높음" and doc_count >= 100_000

    # 4. Top-10 blog freshness (max 15; capped on heavy commercial keywords where shops post daily)
    if fresh_info and fresh_info.get("count", 0) > 0:
        ratio_30 = float(fresh_info.get("within_30d_ratio", 0.0))
        avg_age = float(fresh_info.get("avg_age_days", 999.0))
        if ratio_30 >= 50.0 or avg_age <= 45.0:
            if is_heavy_commercial:
                fresh_pts, fresh_note = 8, "최신글 활발 (대형 상업 키워드 가점 제한)"
            else:
                fresh_pts, fresh_note = 15, "신규 글 진입 매우 활발"
                reasons.append(f"상위 10개 중 30일 내 글이 {ratio_30:.0f}%로 최신 글 노출 기회가 높습니다.")
        elif float(fresh_info.get("within_90d_ratio", 0.0)) >= 50.0 or avg_age <= 150.0:
            fresh_pts, fresh_note = 8 if is_heavy_commercial else 10, "신규·기존 글 혼재"
        else:
            fresh_pts, fresh_note = 4, "기존 고권위 글 고정"
            reasons.append(f"상위 10개 평균 경과일이 {avg_age:.0f}일로 기존 고권위 글이 고정된 편입니다.")
        breakdown.append(
            {
                "평가 항목": "상위 10개 최신성",
                "획득/배점": f"{fresh_pts} / 15",
                "측정값": f"30일내 {ratio_30:.0f}% · 평균 {avg_age:.0f}일",
                "판정": fresh_note,
            }
        )
    else:
        fresh_pts = 8
        breakdown.append(
            {
                "평가 항목": "상위 10개 최신성",
                "획득/배점": "8 / 15",
                "측정값": "미조회",
                "판정": "기본값 적용",
            }
        )

    # 5. Mobile SERP blog visibility (max 15) + Commercial/SERP crowding realism adjustment
    commercial_penalty = 0
    penalty_notes: list[str] = []

    if serp_info and isinstance(serp_info.get("mobile"), dict):
        mo = serp_info["mobile"]
        mo_rank = mo.get("first_blog_rank")
        mo_has_shop = bool(mo.get("has_shopping"))
        mo_has_place = bool(mo.get("has_place"))
        mo_ad_cnt = int(mo.get("ad_count", 0))

        if mo_rank is not None and mo_rank <= 2:
            serp_pts, serp_note = 15, f"모바일 {mo_rank}번째 (최상단)"
            reasons.append(f"모바일 통합검색 {mo_rank}번째에 블로그/UGC가 바로 노출되어 클릭 효율이 높습니다.")
        elif mo_rank is not None and mo_rank <= 4:
            serp_pts, serp_note = 11, f"모바일 {mo_rank}번째 (상단)"
            reasons.append(f"모바일 통합검색 {mo_rank}번째에 블로그/UGC가 노출됩니다.")
            if mo_rank == 4 and (mo_has_shop or mo_has_place):
                commercial_penalty -= 4
                penalty_notes.append("상단 쇼핑·플레이스 배치")
        elif mo_rank is not None and mo_rank <= 6:
            serp_pts, serp_note = 6, f"모바일 {mo_rank}번째 (중하단)"
            commercial_penalty -= 10
            penalty_notes.append(f"모바일 {mo_rank}번째 지연 노출")
            if mo.get("has_smartblock"):
                reasons.append(f"모바일 {mo_rank}번째 노출 — 상단 경쟁을 피해 스마트블록 주제 공략을 추천합니다.")
            else:
                reasons.append(f"모바일 {mo_rank}번째 노출로 상단에 광고·플레이스·쇼핑이 먼저 배치되어 있습니다.")
        else:
            serp_pts, serp_note = 2, "하위 노출/미노출"
            commercial_penalty -= 14
            penalty_notes.append("블로그 하위권/미노출")
            reasons.append("모바일 통합검색에서 블로그 노출 순위가 하위권이므로 세부 롱테일 키워드 우회가 유리합니다.")

        if mo_has_shop and mo_ad_cnt >= 2 and (mo_rank is None or mo_rank >= 5):
            commercial_penalty -= 6
            penalty_notes.append("상단 브랜드광고·파워링크·쇼핑 점령")

        breakdown.append(
            {
                "평가 항목": "모바일 블로그 섹션 배치",
                "획득/배점": f"{serp_pts} / 15",
                "측정값": f"{mo_rank}번째" if mo_rank else "미노출",
                "판정": serp_note,
            }
        )
    else:
        serp_pts = 8
        breakdown.append(
            {
                "평가 항목": "모바일 블로그 섹션 배치",
                "획득/배점": "8 / 15",
                "측정값": "미조회",
                "판정": "기본값 적용",
            }
        )

    if (ad_competition or "").strip() == "높음":
        if doc_count >= 30_000:
            commercial_penalty -= 5
            penalty_notes.append("광고경쟁 높음 + 대형 문서")
        else:
            commercial_penalty -= 2
            penalty_notes.append("광고경쟁 높음")

    if cafe_info and vol_info:
        blog_30 = int(vol_info.get("estimated_30d", 0))
        cafe_30 = int(cafe_info.get("estimated_30d", 0))
        if cafe_30 >= 20 and cafe_30 >= max(blog_30 * 2, 1):
            reasons.append(
                f"최근 30일 카페 발행량({cafe_info.get('display_text', f'{cafe_30:,}건')})이 블로그({blog_30:,}건)보다 많아 카페·커뮤니티 중심 대화 키워드입니다."
            )

    commercial_penalty = max(-25, commercial_penalty)
    if commercial_penalty < 0:
        breakdown.append(
            {
                "평가 항목": "상단 노출 · 상업 경쟁 보정",
                "획득/배점": f"{commercial_penalty}점",
                "측정값": " · ".join(penalty_notes),
                "판정": "실제 블로그 클릭 난이도 반영",
            }
        )
        if commercial_penalty <= -12:
            reasons.insert(
                0,
                "상단에 브랜드광고·쇼핑·클립 등이 먼저 배치되고 상업 경쟁이 높아 실제 블로그 클릭 유입이 제한적입니다.",
            )

    total_score = max(0, min(100, demand_pts + m_pts + cum_pts + fresh_pts + serp_pts + commercial_penalty))
    grade_code, grade_label, badge_color = _grade_from_score(total_score)
    tier = grade_code[0]

    if tier == "S":
        one_line = "블루오션 공략 강력 추천! 수요 대비 신규 발행 경쟁이 낮아 지금 바로 글을 써볼 만합니다."
    elif tier == "A":
        one_line = "공략 유리! 검색 수요와 상위 노출 여건이 좋아 네이버 블로그 핵심 글로 추천합니다."
    elif tier == "B":
        one_line = "도전 가능! 경쟁이 적당히 있으므로 직접 사진·체험 후기나 세부 소제목으로 차별화하세요."
    elif tier == "C":
        one_line = "경쟁 부담! 이 키워드 단독보다 아래 연관·자동완성에서 세부 롱테일 키워드로 쪼개 공략하세요."
    else:
        one_line = "진입 어려움! 과포화이거나 수요가 적어 다른 틈새 키워드를 선택하는 편이 효율적입니다."

    return {
        "type": "comprehensive",
        "score": total_score,
        "grade": grade_code,
        "grade_label": grade_label,
        "badge_color": badge_color,
        "scoring_version": SCORING_VERSION,
        "used_metrics": used_metrics,
        "missing_metrics": missing_metrics,
        "one_line_verdict": one_line,
        "reasons": reasons[:4],
        "breakdown": breakdown,
        "data_quality": dq,
    }


_GOOGLE_BLOG_TYPES = {"티스토리", "네이버 블로그", "외부 블로그"}
_GOOGLE_INDIE_TYPES = {"일반 웹/워드프레스"}
_GOOGLE_HEAVY_TYPES = {
    "공공/기관/교육",
    "언론/뉴스",
    "쇼핑/커머스",
    "위키/백과",
    "유튜브",
    "네이버 서비스",
}


def _compute_google_trend_momentum(monthly_df: pd.DataFrame | None) -> float | None:
    """Return % change of recent 3-month average vs prior months average, or None if insufficient data."""
    if not isinstance(monthly_df, pd.DataFrame) or monthly_df.empty or "검색량" not in monthly_df.columns:
        return None
    vols = [int(v) for v in monthly_df["검색량"].tolist() if pd.notna(v)]
    if len(vols) < 6:
        return None
    recent_avg = sum(vols[-3:]) / 3.0
    prior_slice = vols[:-3]
    prior_avg = sum(prior_slice) / len(prior_slice)
    if prior_avg <= 0:
        return None
    return (recent_avg - prior_avg) / prior_avg * 100.0


def evaluate_google_opportunity(
    metrics: dict | None = None,
    serp: dict | None = None,
    naver_cmp: dict | None = None,
) -> dict | None:
    """Compute a 0-100 Google/AdSense opportunity score (15-tier S+ ~ D-) aligned with BlackKiwi + SEO criteria."""
    has_metrics = bool(metrics)
    has_serp = bool(serp) and hasattr(serp.get("organic_df"), "empty") and not serp["organic_df"].empty

    if not has_metrics and not has_serp:
        return None

    earned_pts = 0
    max_pts = 0
    reasons: list[str] = []
    breakdown: list[dict] = []

    g_vol = int(metrics.get("search_volume", 0)) if (has_metrics and metrics is not None) else 0

    # 1. Google Search Volume (max 20) + 2. CPC (max 20) + 3. 12m Trend (max 10) + 4. Ad Bidding (max 5)
    if has_metrics and metrics is not None:
        cpc_usd = float(metrics.get("cpc_usd", 0.0))
        cpc_krw = int(metrics.get("cpc_krw", 0))
        comp_idx = int(metrics.get("competition_index", 0))

        max_pts += 20
        if g_vol >= 3000:
            v_pts, v_note = 20, "풍부한 수요"
            reasons.append(f"구글 월간 검색량({g_vol:,}회)이 풍부해 상위 노출 시 꾸준한 유입을 기대할 수 있습니다.")
        elif g_vol >= 1000:
            v_pts, v_note = 17, "탄탄한 중형"
            reasons.append(f"구글 월간 검색량({g_vol:,}회)이 탄탄한 수익형 중형 키워드입니다.")
        elif g_vol >= 300:
            v_pts, v_note = 13, "적정 틈새"
            reasons.append(f"구글 월간 검색량({g_vol:,}회)이 적당한 틈새 공략 키워드입니다.")
        elif g_vol >= 100:
            v_pts, v_note = 8, "소규모 수요"
            reasons.append(f"구글 월간 검색량({g_vol:,}회)이 소규모라 관련 글 묶음으로 공략하는 게 좋습니다.")
        else:
            v_pts, v_note = 3, "수요 매우 적음"
            reasons.append(f"구글 월간 검색량({g_vol:,}회)이 매우 적어 단독 글로는 유입이 제한적입니다.")
        earned_pts += v_pts
        breakdown.append(
            {
                "평가 항목": "구글 월간 검색량",
                "획득/배점": f"{v_pts} / 20",
                "측정값": f"{g_vol:,}회",
                "판정": v_note,
            }
        )

        max_pts += 20
        if cpc_usd >= 1.50:
            c_pts, c_note = 20, "고단가 (≥$1.5)"
            reasons.append(f"예상 클릭 단가(CPC)가 ${cpc_usd:.2f}(약 {cpc_krw:,}원)로 고단가 애드센스 수익 키워드입니다.")
        elif cpc_usd >= 0.70:
            c_pts, c_note = 16, "양호 ($0.7~$1.5)"
            reasons.append(f"예상 클릭 단가(CPC)가 ${cpc_usd:.2f}(약 {cpc_krw:,}원)로 애드센스 수익성이 양호합니다.")
        elif cpc_usd >= 0.30:
            c_pts, c_note = 11, "보통 ($0.3~$0.7)"
            reasons.append(f"예상 클릭 단가(CPC)가 ${cpc_usd:.2f}(약 {cpc_krw:,}원)로 무난한 수준입니다.")
        elif cpc_usd > 0:
            c_pts, c_note = 6, "저단가 (<$0.3)"
            reasons.append(f"예상 클릭 단가(CPC)가 ${cpc_usd:.2f}(약 {cpc_krw:,}원)로 낮은 편이라 조회수 확보가 중요합니다.")
        else:
            c_pts, c_note = 4, "단가 데이터 없음"
            reasons.append("예상 클릭 단가(CPC) 정보가 없어 광고 수익이 낮거나 정보성 성격일 수 있습니다.")
        earned_pts += c_pts
        breakdown.append(
            {
                "평가 항목": "애드센스 예상 CPC",
                "획득/배점": f"{c_pts} / 20",
                "측정값": f"${cpc_usd:.2f} (약 {cpc_krw:,}원)",
                "판정": c_note,
            }
        )

        # 12-month search trend momentum (max 10)
        trend_pct = _compute_google_trend_momentum(metrics.get("monthly_df"))
        if trend_pct is not None:
            max_pts += 10
            if trend_pct >= 20.0:
                t_pts, t_note = 10, f"상승 추세 (+{trend_pct:.0f}%)"
                reasons.append(f"최근 3개월 구글 검색량이 이전 평균 대비 +{trend_pct:.0f}% 상승 중인 성장 키워드입니다.")
            elif trend_pct >= -10.0:
                t_pts, t_note = 7, f"안정 추세 ({trend_pct:+.0f}%)"
            elif trend_pct >= -30.0:
                t_pts, t_note = 4, f"하락 추세 ({trend_pct:.0f}%)"
                reasons.append(f"최근 3개월 구글 검색량이 이전 대비 {trend_pct:.0f}% 하락세입니다.")
            else:
                t_pts, t_note = 2, f"급감/비수기 ({trend_pct:.0f}%)"
                reasons.append(f"최근 3개월 구글 검색량이 {trend_pct:.0f}% 급감해 비수기 또는 관심 하락 구간입니다.")
            earned_pts += t_pts
            breakdown.append(
                {
                    "평가 항목": "12개월 검색 추세",
                    "획득/배점": f"{t_pts} / 10",
                    "측정값": f"최근 3개월 {trend_pct:+.0f}%",
                    "판정": t_note,
                }
            )

        # Google Ads bidding activity (max 5)
        max_pts += 5
        if 20 <= comp_idx <= 75:
            a_pts, a_note = 5, "광고주 입찰 활발"
        elif comp_idx > 75:
            a_pts, a_note = 3, "상업 경쟁 치열"
        else:
            a_pts, a_note = 2, "광고 입찰 적음"
        earned_pts += a_pts
        breakdown.append(
            {
                "평가 항목": "광고주 입찰 활성도",
                "획득/배점": f"{a_pts} / 5",
                "측정값": f"경쟁지수 {comp_idx}/100",
                "판정": a_note,
            }
        )

    # 5. Google Web Document Volume (max 10) + 6. 1st-page Blog Entry Room (max 25) + 7. AI Overview (max 10)
    if has_serp and serp is not None:
        web_cnt = serp.get("web_results_count")
        if web_cnt is not None:
            max_pts += 10
            if has_metrics and g_vol > 0:
                doc_ratio = web_cnt / max(g_vol, 1)
                if doc_ratio <= 50:
                    w_pts, w_note = 10, "매우 적음 (경쟁 유리)"
                elif doc_ratio <= 300:
                    w_pts, w_note = 8, "적정 수준"
                elif doc_ratio <= 2000:
                    w_pts, w_note = 5, "다소 많음"
                elif doc_ratio <= 10000:
                    w_pts, w_note = 3, "많음 (경쟁 높음)"
                else:
                    w_pts, w_note = 1, "매우 방대"
                w_measure = f"{web_cnt:,}건 (검색량 대비 {doc_ratio:,.0f}배)"
            else:
                if web_cnt <= 50_000:
                    w_pts, w_note = 10, "적음 (5만건 이하)"
                elif web_cnt <= 300_000:
                    w_pts, w_note = 8, "보통 (30만건 이하)"
                elif web_cnt <= 2_000_000:
                    w_pts, w_note = 5, "다소 많음 (200만 이하)"
                elif web_cnt <= 10_000_000:
                    w_pts, w_note = 3, "많음 (1천만 이하)"
                else:
                    w_pts, w_note = 1, "매우 방대 (1천만+)"
                w_measure = f"{web_cnt:,}건"
            earned_pts += w_pts
            breakdown.append(
                {
                    "평가 항목": "구글 웹 문서량",
                    "획득/배점": f"{w_pts} / 10",
                    "측정값": w_measure,
                    "판정": w_note,
                }
            )

        organic_df = serp["organic_df"]
        total_top = len(organic_df)
        types_series = organic_df["유형"].astype(str) if "유형" in organic_df.columns else []
        blog_cnt = sum(1 for t in types_series if t in _GOOGLE_BLOG_TYPES)
        indie_cnt = sum(1 for t in types_series if t in _GOOGLE_INDIE_TYPES)
        heavy_cnt = sum(1 for t in types_series if t in _GOOGLE_HEAVY_TYPES)

        max_pts += 25
        if blog_cnt >= 3 or (blog_cnt >= 2 and heavy_cnt <= 3):
            s_pts, s_note = 25, f"개인 블로그 {blog_cnt}개 (진입 매우 유리)"
            reasons.append(
                f"구글 1페이지에 개인 블로그가 {blog_cnt}개 노출 중이라 개인 블로그 진입 여지가 큽니다."
            )
        elif blog_cnt >= 1 and heavy_cnt <= 5:
            s_pts, s_note = 19, f"블로그 {blog_cnt} · 대형 {heavy_cnt} (공략 가능)"
            reasons.append(
                f"구글 1페이지에 개인 블로그({blog_cnt}개)·일반 사이트가 섞여 있어 공략해 볼 만합니다."
            )
        elif heavy_cnt <= 5:
            s_pts, s_note = 14, f"일반웹 {indie_cnt} · 대형 {heavy_cnt} (전문글 도전)"
            reasons.append(
                f"1페이지에 일반 웹/워드프레스({indie_cnt}개) 비중이 높아 전문 정보글로 도전할 수 있습니다."
            )
        elif heavy_cnt <= 7:
            s_pts, s_note = 7, f"대형 사이트 {heavy_cnt}/{total_top} (난이도 높음)"
            reasons.append(
                f"1페이지에 대형 사이트(뉴스·쇼핑·위키·기관 등 {heavy_cnt}개)가 많아 상위 노출 난이도가 높습니다."
            )
        else:
            s_pts, s_note = 2, f"대형 사이트 장악 ({heavy_cnt}/{total_top})"
            reasons.append(
                f"1페이지 대부분({heavy_cnt}/{total_top}개)이 대형 사이트로 채워져 있어 세부 키워드 우회가 유리합니다."
            )
        earned_pts += s_pts
        breakdown.append(
            {
                "평가 항목": "1페이지 도메인 유형 경쟁도",
                "획득/배점": f"{s_pts} / 25",
                "측정값": f"블로그 {blog_cnt} / 일반웹 {indie_cnt} / 대형 {heavy_cnt}",
                "판정": s_note,
            }
        )

        max_pts += 10
        if serp.get("has_ai_overview"):
            ai_pts, ai_note = 3, "AI 요약 노출 (클릭 분산 주의)"
            reasons.append(
                "상단에 구글 AI 요약이 노출되어 단순 요약글은 클릭이 줄 수 있으니, 직접 경험·비교표 중심으로 차별화하세요."
            )
            ai_measure = f"노출 ({serp.get('provider', '')})"
        elif serp.get("provider") == "DataForSEO":
            ai_pts, ai_note = 10, "AI 요약 미노출 (클릭 유리)"
            reasons.append("구글 AI 요약이 뜨지 않아 일반 블로그·웹사이트 클릭 유입에 유리합니다.")
            ai_measure = "미노출 (DataForSEO 확인)"
        else:
            ai_pts, ai_note = 8, "미노출 (Serper 기준)"
            ai_measure = "미노출 (Serper 기준)"
        earned_pts += ai_pts
        breakdown.append(
            {
                "평가 항목": "구글 AI 개요(AI Overview)",
                "획득/배점": f"{ai_pts} / 10",
                "측정값": ai_measure,
                "판정": ai_note,
            }
        )

    total_score = int(round((earned_pts / max(max_pts, 1)) * 100.0))
    total_score = max(0, min(100, total_score))
    grade_code, grade_label, badge_color = _grade_from_score(total_score)
    tier = grade_code[0]

    if has_metrics and has_serp:
        basis_label = "검색량·CPC·12개월 추세 + 웹문서량·1페이지 경쟁도 종합"
    elif has_serp:
        basis_label = "1페이지 경쟁도·웹문서량(무료 SERP) 기준"
    else:
        basis_label = "검색량·CPC·12개월 추세 기준"

    if has_metrics:
        if tier == "S":
            one_line = "애드센스 강력 추천! 검색량·클릭 단가가 좋고 개인 블로그 진입 여지도 우수합니다."
        elif tier == "A":
            one_line = "공략 유리! 티스토리·워드프레스 수익형 글로 작성해 볼 만한 좋은 키워드입니다."
        elif tier == "B":
            one_line = "도전 가능! 경쟁이 다소 있으니 경험담·비교표·관련 질문(PAA) 답변으로 차별화하세요."
        elif tier == "C":
            one_line = "경쟁 부담! 그대로 쓰기보다 아래 자동완성·관련 질문에서 세부 키워드로 쪼개 공략하세요."
        else:
            one_line = "진입 비추천! 수익성이나 1페이지 장벽이 높아 다른 틈새 키워드를 찾는 편이 효율적입니다."
    else:
        if tier in ("S", "A"):
            one_line = "1페이지 개인 블로그 진입 여지 양호! 글 쓰기 전 '구글 검색량·CPC'를 켜서 수익성만 최종 확인해 보세요."
        elif tier == "B":
            one_line = "1페이지 경쟁 보통! 차별화된 정보글로 도전 가능하며, 검색량·CPC를 함께 확인해 보세요."
        else:
            one_line = "1페이지가 대형 사이트 위주입니다. 아래 구글 자동완성에서 세부 롱테일 키워드로 우회하세요."

    channel_tip = ""
    if naver_cmp and has_metrics and metrics is not None:
        nv_vol = int(naver_cmp.get("search_volume", 0))
        total_both = nv_vol + g_vol
        if total_both > 0:
            g_share = g_vol / total_both * 100.0
            if g_share >= 45.0:
                channel_tip = f"추천 채널: 구글 비중({g_share:.0f}%)이 높아 워드프레스·티스토리(애드센스) 우선 공략 추천"
            elif g_share >= 20.0:
                channel_tip = f"추천 채널: 네이버({100.0 - g_share:.0f}%)·구글({g_share:.0f}%) 양쪽 수요가 있어 동시 공략 유리"
            elif nv_vol >= 500:
                channel_tip = f"추천 채널: 네이버 비중({100.0 - g_share:.0f}%)이 압도적이라 네이버 블로그를 메인으로 추천"

    return {
        "score": total_score,
        "grade": grade_code,
        "grade_label": grade_label,
        "badge_color": badge_color,
        "one_line_verdict": one_line,
        "channel_tip": channel_tip,
        "basis_label": basis_label,
        "reasons": reasons[:4],
        "breakdown": breakdown,
    }
