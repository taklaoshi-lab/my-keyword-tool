from __future__ import annotations
from datetime import date
import pandas as pd

REPORT_SECTION_OPTIONS: list[str] = [
    "핵심 지표 & 종합 판정",
    "상위 노출 블로그 TOP 10",
    "통합검색 섹션 배치 (PC·모바일)",
    "연관 키워드 분석 표",
    "네이버 자동완성 키워드",
]


def _df_to_markdown_table(df: pd.DataFrame, max_rows: int = 15) -> str:
    if df.empty:
        return "(데이터 없음)"
    sub = df.head(max_rows)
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
        doc_cnt = int(main_row.get("블로그문서수", 0))
        cum_sat = float(main_row.get("포화도", 0.0))
        comp = str(main_row.get("경쟁정도", "-"))

        sec = [
            "\n## 1. 핵심 지표 및 종합 판정",
            f"- **종합 추천 등급:** {eval_res.get('grade_label', '-')} ({eval_res.get('score', 0)}점 / 100점)",
            f"- **월간 총 검색량:** {total_search:,}회 (PC {pc_cnt:,} / 모바일 {mo_cnt:,})",
        ]
        if vol_info:
            est_30d = int(vol_info.get("estimated_30d", 0))
            m_sat = est_30d / max(total_search, 1)
            rel_lbl = vol_info.get("reliability_label", "")
            sec.append(
                f"- **최근 30일 발행량:** {vol_info.get('display_text', '-')} "
                f"(일평균 약 {vol_info.get('daily_avg', 0):,.1f}건 · {rel_lbl})"
            )
            sec.append(f"- **월간 발행 포화도 (30일÷검색량):** {m_sat:.2f} ({m_sat * 100:.0f}%)")
        sec.append(f"- **블로그 누적 문서수:** {doc_cnt:,}건 (누적 포화도 {cum_sat:.2f})")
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
        parts.append("\n## 4. 연관 키워드 분석 (상위 15개)\n" + _df_to_markdown_table(related_df, max_rows=15))

    if "네이버 자동완성 키워드" in selected_sections and isinstance(autocomplete_df, pd.DataFrame) and not autocomplete_df.empty:
        kws = autocomplete_df["자동완성키워드"].head(30).tolist()
        parts.append("\n## 5. 네이버 자동완성 키워드\n- " + ", ".join(str(k) for k in kws))

    return "\n".join(parts).strip()


def build_batch_ai_report(
    batch_df: pd.DataFrame,
    include_ai_prompt: bool = True,
    max_rows: int = 30,
) -> str:
    """Build a clean Markdown comparison report for multi-keyword batch analysis."""
    parts: list[str] = []
    if include_ai_prompt:
        parts.append(
            "아래는 여러 네이버 키워드를 일괄 비교 분석한 데이터입니다. "
            "월간 검색량, 월간 발행 포화도(30일÷검색량), 누적 포화도, 추천등급을 종합해 "
            "지금 블로그로 공략하기 가장 좋은 TOP 3 키워드와 이유를 정리해 주세요.\n"
        )
    parts.append(f"# 다중 키워드 일괄 분석 리포트 ({date.today().isoformat()}, 총 {len(batch_df)}개)")
    cols = [c for c in batch_df.columns if c != "입력순서"]
    parts.append(_df_to_markdown_table(batch_df[cols], max_rows=max_rows))
    return "\n\n".join(parts).strip()
