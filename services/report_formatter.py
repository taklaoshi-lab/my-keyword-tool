from __future__ import annotations
from datetime import date
import pandas as pd

REPORT_SECTION_OPTIONS: list[str] = [
    "핵심 지표 & 종합 판정",
    "상위 노출 블로그 TOP 10",
    "상위 노출 카페 TOP 10",
    "통합검색 섹션 배치 (PC·모바일)",
    "연관 키워드 분석 표",
    "네이버 자동완성 키워드",
]


def _df_to_markdown_table(df: pd.DataFrame, max_rows: int | None = None) -> str:
    if df.empty:
        return "(데이터 없음)"
    sub = df.head(max_rows) if max_rows is not None else df
    cols = [str(c) for c in sub.columns]
    lines = [
        "| " + " | ".join(cols) + " |",
        "| " + " | ".join(["---"] * len(cols)) + " |",
    ]
    for _, row in sub.iterrows():
        vals = []
        for col in sub.columns:
            v = row[col]
            if pd.isna(v):
                vals.append("-")
            elif isinstance(v, float):
                vals.append(f"{v:,.2f}")
            elif isinstance(v, int):
                vals.append(f"{v:,}")
            else:
                vals.append(str(v).replace("|", "/").replace("\n", " "))
        lines.append("| " + " | ".join(vals) + " |")
    return "\n".join(lines)


def build_naver_ai_report(
    keyword: str,
    main_row: dict,
    eval_res: dict,
    selected_sections: list[str],
    vol_info: dict | None = None,
    fresh_info: dict | None = None,
    serp_info: dict | None = None,
    related_df: pd.DataFrame | None = None,
    autocomplete_df: pd.DataFrame | None = None,
    cafe_info: dict | None = None,
    include_ai_prompt: bool = True,
) -> str:
    """Build a clean Markdown report ready to copy & paste directly into any AI chat."""
    parts: list[str] = []

    if include_ai_prompt:
        parts.append(
            f"아래는 '{keyword}' 키워드의 네이버 분석 데이터입니다. "
            "이 데이터를 바탕으로 ① 공략 가치 판단, ② 상위 노출에 유리한 블로그 제목 5개, "
            "③ 글 구성(목차) 및 차별화 전략을 구체적으로 제안해 주세요.\n"
        )

    parts.append(f"# 네이버 키워드 분석 리포트: {keyword} ({date.today().isoformat()})")

    if "핵심 지표 & 종합 판정" in selected_sections:
        total_search = int(main_row.get("총검색량", 0))
        pc_cnt = int(main_row.get("PC검색량", 0))
        mo_cnt = int(main_row.get("모바일검색량", 0))
        doc_cnt = int(main_row.get("블로그문서수") or 0)
        raw_cum_sat = main_row.get("누적포화도", main_row.get("포화도"))
        cum_sat = None if (raw_cum_sat is None or pd.isna(raw_cum_sat)) else float(raw_cum_sat)
        comp = str(main_row.get("경쟁정도", "-"))

        sec = [
            "\n## 1. 핵심 지표 및 종합 판정 (최종 · 카페·최신성·모바일 배치 반영)",
            f"- **종합 추천 등급 (최종):** {eval_res.get('grade_label', '-')} ({eval_res.get('score', 0)}점 / 100점)",
            *(
                [f"- **한줄 판정:** {eval_res['one_line_verdict']}"]
                if eval_res.get("one_line_verdict")
                else []
            ),
            f"- **월간 총 검색량:** {total_search:,}회 (PC {pc_cnt:,} / 모바일 {mo_cnt:,} · 상태: {main_row.get('검색량상태', '정상')})",
        ]
        if vol_info:
            est_30d = int(vol_info.get("estimated_30d", 0))
            m_sat = est_30d / max(total_search, 1)
            rel_lbl = vol_info.get("reliability_label", "")
            sec.append(
                f"- **최근 30일 블로그 발행량:** {vol_info.get('display_text', '-')} "
                f"(일평균 약 {vol_info.get('daily_avg', 0):,.1f}건 · {rel_lbl})"
            )
            sec.append(f"- **블로그 월간 발행 포화도 (30일÷검색량):** {m_sat:.2f} ({m_sat * 100:.1f}%)")
        if cafe_info:
            c_30d = int(cafe_info.get("estimated_30d", 0))
            c_sat_pct = c_30d / max(total_search, 1) * 100.0
            c_rel = cafe_info.get("reliability_label", "")
            sec.append(
                f"- **최근 30일 네이버 카페 발행량:** {cafe_info.get('display_text', '-')} "
                f"(일평균 약 {cafe_info.get('daily_avg', 0):,.1f}건 · {c_rel} · 포화도 {c_sat_pct:.1f}%)"
            )
            if vol_info:
                comb_30d = int(vol_info.get("estimated_30d", 0)) + c_30d
                comb_sat_pct = comb_30d / max(total_search, 1) * 100.0
                sec.append(
                    f"- **전체(블로그+카페) 최근 30일 발행량:** {comb_30d:,}건 (전체 콘텐츠 포화 지수 {comb_sat_pct:.1f}%)"
                )
            if cafe_info.get("total_docs") is not None:
                sec.append(f"- **네이버 카페 누적 문서수:** {int(cafe_info['total_docs']):,}건")
        cum_sat_txt = f"{cum_sat:.2f}" if cum_sat is not None else "보류(검색량 미확인)"
        sec.append(f"- **블로그 누적 문서수:** {doc_cnt:,}건 (누적 포화도 {cum_sat_txt})")
        sec.append(f"- **네이버 검색광고 경쟁정도:** {comp}")

        if fresh_info and fresh_info.get("count", 0) > 0:
            sec.append(
                f"- **상위 10개 블로그 최신성:** 최근 30일 내 {fresh_info['within_30d_count']}/{fresh_info['count']} "
                f"({fresh_info['within_30d_ratio']:.0f}%), 평균 경과일 {fresh_info['avg_age_days']:.0f}일 "
                f"({fresh_info['freshness_grade']})"
            )

        reasons = eval_res.get("reasons") or []
        if reasons:
            sec.append("- **주요 판정 근거:**")
            for r in reasons:
                sec.append(f"  - {r}")

        parts.append("\n".join(sec))

    if "상위 노출 블로그 TOP 10" in selected_sections and fresh_info and not fresh_info["top_df"].empty:
        top_clean = fresh_info["top_df"][["순위", "제목", "블로그명", "작성일", "경과일"]].copy()
        parts.append("\n## 2. 상위 노출 블로그 TOP 10 (정확도순)\n" + _df_to_markdown_table(top_clean, max_rows=10))

    if "상위 노출 카페 TOP 10" in selected_sections and cafe_info and not cafe_info["top_df"].empty:
        cafe_clean = cafe_info["top_df"][["순위", "제목", "카페명", "작성일"]].copy()
        parts.append("\n## 2-2. 상위 노출 네이버 카페 TOP 10 (최근 30일)\n" + _df_to_markdown_table(cafe_clean, max_rows=10))

    if "통합검색 섹션 배치 (PC·모바일)" in selected_sections and serp_info:
        pc = serp_info.get("pc", {})
        mo = serp_info.get("mobile", {})
        pc_seq = (
            " → ".join(
                f"{r['순서']}.{r['섹션']}" for _, r in pc["sections_df"].iterrows()
            )
            if isinstance(pc.get("sections_df"), pd.DataFrame) and not pc["sections_df"].empty
            else "-"
        )
        mo_seq = (
            " → ".join(
                f"{r['순서']}.{r['섹션']}" for _, r in mo["sections_df"].iterrows()
            )
            if isinstance(mo.get("sections_df"), pd.DataFrame) and not mo["sections_df"].empty
            else "-"
        )
        parts.append(
            "\n## 3. 네이버 통합검색 섹션 배치\n"
            f"- **PC 블로그/UGC 첫 노출:** {pc.get('first_blog_rank') or '미노출'}번째 (광고 {pc.get('ad_count', 0)}개)\n"
            f"  - 순서: {pc_seq}\n"
            f"- **모바일 블로그/UGC 첫 노출:** {mo.get('first_blog_rank') or '미노출'}번째 (광고 {mo.get('ad_count', 0)}개)\n"
            f"  - 순서: {mo_seq}"
        )

    if "연관 키워드 분석 표" in selected_sections and isinstance(related_df, pd.DataFrame) and not related_df.empty:
        parts.append(
            f"\n## 4. 연관 키워드 분석 (총 {len(related_df)}개)\n"
            + _df_to_markdown_table(related_df, max_rows=None)
        )

    if "네이버 자동완성 키워드" in selected_sections and isinstance(autocomplete_df, pd.DataFrame) and not autocomplete_df.empty:
        kws = autocomplete_df["자동완성키워드"].tolist()
        parts.append(f"\n## 5. 네이버 자동완성 키워드 (총 {len(kws)}개)\n- " + ", ".join(str(k) for k in kws))

    return "\n".join(parts).strip()


def build_batch_ai_report(
    batch_df: pd.DataFrame,
    include_ai_prompt: bool = True,
    max_rows: int | None = None,
) -> str:
    """Build a clean Markdown comparison report for multi-keyword batch analysis (all rows by default)."""
    parts: list[str] = []
    if include_ai_prompt:
        parts.append(
            "아래는 여러 네이버 키워드를 일괄 비교 분석한 1차 후보 선별 데이터입니다. "
            "월간 검색량, 월간 발행 포화도(30일÷검색량), 누적 포화도, 간이등급을 종합해 "
            "지금 블로그로 공략하기 가장 좋은 TOP 3 키워드와 이유를 정리해 주세요.\n"
            "(주의: 표의 '간이등급'은 검색량·문서수·블로그 30일 발행량 기준 1차 선별 등급이며, "
            "최종 결정 전 상위 후보의 단일 종합 판정 확인을 권장합니다. "
            "또한 '검색량상태'가 '미확인'·'API오류'인 행은 수요가 0이 아니라 조회 불가 상태이므로 성급히 제외하지 말고 재조회 후보로 별도 표시해 주세요. "
            "'10회 미만(추정)'과 '발행량신뢰도'도 함께 고려해 판단해 주세요.)\n"
        )
    shown_cnt = len(batch_df) if max_rows is None else min(len(batch_df), max_rows)
    header_suffix = (
        f"총 {len(batch_df)}개 전체"
        if shown_cnt == len(batch_df)
        else f"총 {len(batch_df)}개 중 상위 {shown_cnt}개"
    )
    parts.append(f"# 다중 키워드 일괄 분석 리포트 ({date.today().isoformat()}, {header_suffix})")
    cols = [c for c in batch_df.columns if c != "입력순서"]
    parts.append(_df_to_markdown_table(batch_df[cols], max_rows=max_rows))
    return "\n\n".join(parts).strip()


def build_google_ai_report(
    keyword: str,
    metrics: dict | None = None,
    serp: dict | None = None,
    naver_cmp: dict | None = None,
    related_df: pd.DataFrame | None = None,
    eval_res: dict | None = None,
    include_ai_prompt: bool = True,
) -> str:
    """Build a clean Markdown report for Google keyword analysis & Naver comparison."""
    parts: list[str] = []
    if include_ai_prompt:
        parts.append(
            f"아래는 '{keyword}' 키워드의 구글(애드센스) 및 네이버 비교 분석 데이터입니다. "
            "이 데이터를 바탕으로 ① 애드센스 수익성 및 진입 난이도 판단, ② 구글 SEO에 유리한 글 제목 5개, "
            "③ 네이버 vs 구글 중 우선 공략 플랫폼과 콘텐츠 전략을 제안해 주세요.\n"
        )

    parts.append(f"# 구글 키워드 분석 리포트: {keyword} ({date.today().isoformat()})")

    sec = ["\n## 1. 구글 핵심 지표 및 종합 판정"]
    if eval_res:
        sec.append(
            f"- **구글·애드센스 추천 등급:** {eval_res.get('grade_label', '-')} "
            f"({eval_res.get('score', 0)}점 / 100점 · {eval_res.get('basis_label', '')})"
        )
        if eval_res.get("one_line_verdict"):
            sec.append(f"- **한줄 판정:** {eval_res['one_line_verdict']}")
        if eval_res.get("channel_tip"):
            sec.append(f"- **{eval_res['channel_tip']}**")
    if metrics:
        sec.append(f"- **구글 월간 검색량 (KR):** {metrics['search_volume']:,}회")
        sec.append(f"- **예상 CPC:** ${metrics['cpc_usd']:.2f} (약 {metrics['cpc_krw']:,}원)")
        sec.append(f"- **구글 광고 경쟁정도:** {metrics['competition']} (지수 {metrics['competition_index']}/100)")
    if serp:
        if serp.get("web_results_count") is not None:
            sec.append(f"- **구글 웹문서 수:** {serp['web_results_count']:,}건")
        sec.append(f"- **AI 개요(AI Overview):** {'노출' if serp.get('has_ai_overview') else '미노출'} ({serp.get('provider', '')})")
    if eval_res and eval_res.get("reasons"):
        sec.append("- **주요 판정 근거:**")
        for r in eval_res["reasons"]:
            sec.append(f"  - {r}")
    parts.append("\n".join(sec))

    if naver_cmp:
        g_vol = int(metrics["search_volume"]) if metrics else 0
        nv_vol = int(naver_cmp.get("search_volume", 0))
        tot = nv_vol + g_vol
        ratio_txt = f"네이버 {nv_vol / tot * 100:.0f}% : 구글 {g_vol / tot * 100:.0f}%" if metrics and tot > 0 else "-"
        parts.append(
            "\n## 2. 네이버 vs 구글 비교\n"
            f"- **네이버 월간 검색량:** {nv_vol:,}회 (PC {naver_cmp.get('pc', 0):,} / MO {naver_cmp.get('mobile', 0):,})\n"
            f"- **검색량 비중:** {ratio_txt}\n"
            f"- **네이버 블로그 문서수:** {naver_cmp.get('blog_docs') if naver_cmp.get('blog_docs') is not None else '-'}"
        )

    if serp and not serp["organic_df"].empty:
        dist_txt = ", ".join(
            f"{r['유형']} {r['개수']}개({r['비중(%)']}%)"
            for _, r in serp["domain_dist_df"].iterrows()
        )
        parts.append(
            "\n## 3. 구글 검색 결과 TOP 10 & 도메인 분포\n"
            f"- **도메인 유형 분포:** {dist_txt}\n\n"
            + _df_to_markdown_table(serp["organic_df"][["순위", "제목", "도메인", "유형"]], max_rows=10)
        )
        if serp.get("has_ai_overview") and not serp["ai_overview_refs_df"].empty:
            parts.append(
                "\n### AI 개요 인용 출처\n"
                + _df_to_markdown_table(serp["ai_overview_refs_df"][["출처", "도메인", "유형"]], max_rows=8)
            )

    if isinstance(related_df, pd.DataFrame) and not related_df.empty:
        parts.append(
            f"\n## 4. 구글 연관 키워드 (총 {len(related_df)}개)\n"
            + _df_to_markdown_table(related_df, max_rows=None)
        )

    return "\n".join(parts).strip()
