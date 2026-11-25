from __future__ import annotations


def _grade_from_score(score: int) -> tuple[str, str, str]:
    """Return (grade_code, grade_label, badge_color) for a 0-100 score."""
    if score >= 82:
        return "S", "S (강력 추천)", "green"
    if score >= 68:
        return "A", "A (공략 유리)", "blue"
    if score >= 52:
        return "B", "B (도전 가능)", "orange"
    if score >= 36:
        return "C", "C (경쟁 높음)", "orange"
    return "D", "D (진입 어려움)", "red"


def grade_keyword_row(
    monthly_search: int,
    doc_count: int,
    est_30d: int | None = None,
) -> str:
    """Fast per-row keyword opportunity grade for tables (related keywords & batch comparison)."""
    if monthly_search <= 10:
        return "D (수요 미미)"

    # Demand score (0-35)
    if monthly_search >= 5000:
        demand_pts = 35
    elif monthly_search >= 1500:
        demand_pts = 32
    elif monthly_search >= 500:
        demand_pts = 27
    elif monthly_search >= 150:
        demand_pts = 20
    else:
        demand_pts = 12

    # Cumulative saturation score (0-35)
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

    # 30-day monthly saturation score (0-30), aligned with real Naver SEO benchmarks
    if est_30d is not None:
        m_sat = est_30d / max(monthly_search, 1)
        if m_sat <= 0.10:
            m_pts = 30
        elif m_sat <= 0.30:
            m_pts = 24
        elif m_sat <= 0.60:
            m_pts = 16
        elif m_sat <= 1.00:
            m_pts = 8
        else:
            m_pts = 2
        total = demand_pts + cum_pts + m_pts
    else:
        total = int(round((demand_pts + cum_pts) / 70.0 * 100.0))

    _, label, _ = _grade_from_score(total)
    return label


def evaluate_keyword_opportunity(
    monthly_search: int,
    doc_count: int,
    vol_info: dict | None = None,
    fresh_info: dict | None = None,
    serp_info: dict | None = None,
) -> dict:
    """Compute comprehensive 0-100 keyword opportunity score, grade, and actionable takeaways."""
    reasons: list[str] = []

    # 1. Search demand (max 25)
    if monthly_search >= 5000:
        demand_pts = 25
        reasons.append(f"월간 검색량({monthly_search:,}회)이 충분해 상위 노출 시 유입 효과가 큽니다.")
    elif monthly_search >= 1000:
        demand_pts = 22
        reasons.append(f"월간 검색량({monthly_search:,}회)이 안정적인 중형 키워드입니다.")
    elif monthly_search >= 300:
        demand_pts = 17
        reasons.append(f"월간 검색량({monthly_search:,}회)이 적당한 틈새 키워드입니다.")
    elif monthly_search >= 50:
        demand_pts = 10
        reasons.append(f"월간 검색량({monthly_search:,}회)이 적은 편이라 세부 키워드 묶음 공략이 적합합니다.")
    else:
        demand_pts = 4
        reasons.append(f"월간 검색량({monthly_search:,}회)이 매우 적습니다.")

    # 2. Monthly publishing saturation (max 25, >= 1.00 / 100% = oversaturated)
    if vol_info:
        est_30d = int(vol_info.get("estimated_30d", 0))
        m_sat = est_30d / max(monthly_search, 1)
        m_pct = m_sat * 100.0
        if m_sat <= 0.10:
            m_pts = 25
            reasons.append(f"월간 발행 포화도 {m_sat:.2f} ({m_pct:.0f}%)로 신규 경쟁이 매우 적은 블루오션입니다.")
        elif m_sat <= 0.30:
            m_pts = 20
            reasons.append(f"월간 발행 포화도 {m_sat:.2f} ({m_pct:.0f}%)로 신규 글 진입 여력이 양호합니다.")
        elif m_sat <= 0.60:
            m_pts = 13
            reasons.append(f"월간 발행 포화도 {m_sat:.2f} ({m_pct:.0f}%)로 보통 수준의 경쟁입니다.")
        elif m_sat <= 1.00:
            m_pts = 6
            reasons.append(f"월간 발행 포화도 {m_sat:.2f} ({m_pct:.0f}%)로 경쟁이 치열해 차별화된 글이 필요합니다.")
        else:
            m_pts = 1
            reasons.append(
                f"월간 발행 포화도 {m_sat:.2f} ({m_pct:.0f}%)로 검색량보다 신규 발행량이 더 많은 과포화 상태입니다. 세부 키워드 우회를 추천합니다."
            )
    else:
        m_pts = 10

    # 3. Cumulative saturation (max 20)
    cum_sat = doc_count / max(monthly_search, 1)
    if cum_sat <= 1.0:
        cum_pts = 20
    elif cum_sat <= 5.0:
        cum_pts = 15
    elif cum_sat <= 15.0:
        cum_pts = 10
    elif cum_sat <= 50.0:
        cum_pts = 5
    else:
        cum_pts = 1

    # 4. Top-10 blog freshness (max 15)
    if fresh_info and fresh_info.get("count", 0) > 0:
        ratio_30 = float(fresh_info.get("within_30d_ratio", 0.0))
        avg_age = float(fresh_info.get("avg_age_days", 999.0))
        if ratio_30 >= 50.0 or avg_age <= 45.0:
            fresh_pts = 15
            reasons.append(f"상위 10개 중 30일 내 글이 {ratio_30:.0f}%로 최신 글 노출 기회가 높습니다.")
        elif float(fresh_info.get("within_90d_ratio", 0.0)) >= 50.0 or avg_age <= 150.0:
            fresh_pts = 10
        else:
            fresh_pts = 4
            reasons.append(f"상위 10개 평균 경과일이 {avg_age:.0f}일로 기존 고권위 글이 고정된 편입니다.")
    else:
        fresh_pts = 8

    # 5. Mobile SERP blog visibility (max 15)
    if serp_info and isinstance(serp_info.get("mobile"), dict):
        mo = serp_info["mobile"]
        mo_rank = mo.get("first_blog_rank")
        if mo_rank is not None and mo_rank <= 2:
            serp_pts = 15
            reasons.append(f"모바일 통합검색 {mo_rank}번째에 블로그/UGC가 바로 노출되어 클릭 효율이 높습니다.")
        elif mo_rank is not None and mo_rank <= 4:
            serp_pts = 11
            reasons.append(f"모바일 통합검색 {mo_rank}번째에 블로그/UGC가 노출됩니다.")
        elif mo_rank is not None and mo_rank <= 6:
            serp_pts = 6
            if mo.get("has_smartblock"):
                reasons.append(f"모바일 {mo_rank}번째 노출 — 상단 경쟁을 피해 스마트블록 주제 공략을 추천합니다.")
            else:
                reasons.append(f"모바일 {mo_rank}번째 노출로 상단에 광고·플레이스·쇼핑이 먼저 배치되어 있습니다.")
        else:
            serp_pts = 2
            reasons.append("모바일 통합검색에서 블로그 노출 순위가 하위권이므로 세부 롱테일 키워드 우회가 유리합니다.")
    else:
        serp_pts = 8

    total_score = max(0, min(100, demand_pts + m_pts + cum_pts + fresh_pts + serp_pts))
    grade_code, grade_label, badge_color = _grade_from_score(total_score)

    return {
        "score": total_score,
        "grade": grade_code,
        "grade_label": grade_label,
        "badge_color": badge_color,
        "reasons": reasons[:4],
    }
