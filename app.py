import hmac
import importlib
import os
import sys
import threading
import time
import pandas as pd
import streamlit as st
from dotenv import load_dotenv, set_key

_SERVICE_MODULES = (
    "services.keyword_scoring",
    "services.naver_ad",
    "services.naver_autocomplete",
    "services.naver_blog_activity",
    "services.naver_datalab",
    "services.naver_hub",
    "services.naver_serp",
    "services.google_autocomplete",
    "services.report_formatter",
    "services.naver_batch",
    "services.google_dataforseo",
    "services.google_serper",
)


def _sync_service_modules() -> None:
    """Reload cached service submodules automatically when source files change."""
    reloaded_any = False
    for mod_name in _SERVICE_MODULES:
        mod = sys.modules.get(mod_name)
        if mod is None:
            continue
        mod_file = getattr(mod, "__file__", None)
        if not mod_file or not os.path.exists(mod_file):
            continue
        mtime = os.path.getmtime(mod_file)
        if reloaded_any or getattr(mod, "__app_loaded_mtime__", None) != mtime:
            mod = importlib.reload(mod)
            mod.__app_loaded_mtime__ = mtime
            reloaded_any = True


_sync_service_modules()

from services.google_autocomplete import collect_google_autocomplete
from services.google_dataforseo import (
    get_google_keyword_metrics,
    get_google_related_keywords,
    get_google_serp_dataforseo,
    test_dataforseo_connection,
)
from services.google_serper import (
    get_google_serp_serper,
    test_serper_connection,
)
from services.keyword_scoring import (
    evaluate_google_opportunity,
    evaluate_keyword_opportunity,
    grade_keyword_row,
)
from services.naver_ad import get_keyword_volumes, get_related_keywords
from services.naver_autocomplete import collect_autocomplete_keywords
from services.naver_batch import (
    MAX_BATCH_KEYWORDS,
    analyze_keywords_batch,
    parse_keyword_list,
)
from services.naver_blog_activity import (
    analyze_top_blog_freshness,
    estimate_30d_blog_volume,
)
from services.naver_datalab import (
    DEVICE_MAP,
    GENDER_MAP,
    NAVER_SHOPPING_CATEGORIES,
    PERIOD_DAYS_MAP,
    TIME_UNIT_MAP,
    compute_date_range,
    get_search_trend,
    get_shopping_keyword_demographics,
    get_shopping_keyword_trend,
)
from services.naver_hub import (
    DEFAULT_BLOG_SEARCH_URL,
    get_blog_doc_count,
    test_ncp_connection,
)
from services.naver_serp import compare_pc_mobile_serp
from services.report_formatter import (
    REPORT_SECTION_OPTIONS,
    build_batch_ai_report,
    build_google_ai_report,
    build_naver_ai_report,
)

for _mod_name in _SERVICE_MODULES:
    _mod = sys.modules.get(_mod_name)
    _mod_file = getattr(_mod, "__file__", None) if _mod is not None else None
    if _mod is not None and _mod_file and os.path.exists(_mod_file):
        if getattr(_mod, "__app_loaded_mtime__", None) is None:
            _mod.__app_loaded_mtime__ = os.path.getmtime(_mod_file)

ENV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
load_dotenv(ENV_PATH)

st.set_page_config(
    page_title="나만의 키워드 분석기",
    page_icon=":material/analytics:",
    layout="wide",
    initial_sidebar_state="auto",
)


def _get_config(key: str, default: str = "") -> str:
    """Read configuration from Streamlit Cloud secrets first, then fall back to local .env."""
    try:
        if key in st.secrets:
            val = st.secrets[key]
            if val is not None:
                return str(val).strip()
    except Exception:
        pass
    return (os.getenv(key) or default).strip()


def _is_cloud_env() -> bool:
    """Return True when running on Streamlit Community Cloud / non-Windows server."""
    return bool(os.getenv("STREAMLIT_SHARING_MODE")) or os.name != "nt"


_IS_CLOUD = _is_cloud_env()
_APP_PASSWORD = _get_config("APP_PASSWORD")

if _APP_PASSWORD and not st.session_state.get("authenticated", False):
    st.title("나만의 키워드 분석기", icon=":material/lock:")
    st.caption("개인 전용 대시보드입니다. 설정한 접속 비밀번호를 입력해주세요.")
    with st.form("app_password_form", border=True):
        entered_pw = st.text_input(
            "접속 비밀번호",
            type="password",
            placeholder="비밀번호 입력 후 Enter",
            autocomplete="current-password",
            key="login_password_input",
        )
        unlock_btn = st.form_submit_button(
            "잠금 해제",
            type="primary",
            icon=":material/lock_open:",
            width="stretch",
        )
    if unlock_btn:
        if hmac.compare_digest(entered_pw.strip(), _APP_PASSWORD):
            st.session_state["authenticated"] = True
            st.rerun()
        else:
            st.error("비밀번호가 올바르지 않습니다.")
    st.stop()

st.session_state.setdefault("naver_analysis", None)
st.session_state.setdefault("recent_analyses", {})
st.session_state.setdefault("shopping_insight_result", None)
st.session_state.setdefault("autocomplete_volumes", {})
st.session_state.setdefault("batch_analysis", None)
st.session_state.setdefault("batch_trend_df", None)
st.session_state.setdefault("google_analysis", None)


@st.cache_data(ttl="10m", max_entries=64, show_spinner=False)
def _cached_search_trend(
    keywords: tuple[str, ...],
    start_date: str,
    end_date: str,
    time_unit: str,
    device: str,
    gender: str,
    _client_id: str,
    _client_secret: str,
) -> pd.DataFrame:
    return get_search_trend(
        keywords=list(keywords),
        start_date=start_date,
        end_date=end_date,
        time_unit=time_unit,
        device=device,
        gender=gender,
        client_id=_client_id,
        client_secret=_client_secret,
    )


@st.cache_data(ttl="10m", max_entries=64, show_spinner=False)
def _cached_shopping_insight(
    keyword: str,
    category_code: str,
    start_date: str,
    end_date: str,
    time_unit: str,
    _client_id: str,
    _client_secret: str,
) -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    trend_df = get_shopping_keyword_trend(
        keyword=keyword,
        category_code=category_code,
        start_date=start_date,
        end_date=end_date,
        time_unit=time_unit,
        client_id=_client_id,
        client_secret=_client_secret,
    )
    demo = get_shopping_keyword_demographics(
        keyword=keyword,
        category_code=category_code,
        start_date=start_date,
        end_date=end_date,
        time_unit=time_unit,
        client_id=_client_id,
        client_secret=_client_secret,
    )
    return trend_df, demo


@st.cache_data(ttl="10m", max_entries=64, show_spinner=False)
def _cached_autocomplete(keyword: str, expand_consonants: bool) -> pd.DataFrame:
    return collect_autocomplete_keywords(
        keyword=keyword,
        expand_consonants=expand_consonants,
    )


@st.cache_data(ttl="10m", max_entries=64, show_spinner=False)
def _cached_google_autocomplete(keyword: str, expand_consonants: bool) -> pd.DataFrame:
    return collect_google_autocomplete(
        keyword=keyword,
        expand_consonants=expand_consonants,
    )


@st.cache_data(ttl="10m", max_entries=32, show_spinner=False)
def _cached_keyword_volumes(
    keywords: tuple[str, ...],
    _customer_id: str,
    _access_license: str,
    _secret_key: str,
) -> pd.DataFrame:
    return get_keyword_volumes(
        keywords=list(keywords),
        customer_id=_customer_id,
        access_license=_access_license,
        secret_key=_secret_key,
    )


@st.cache_data(ttl="10m", max_entries=64, show_spinner=False)
def _cached_blog_activity(
    keyword: str,
    endpoint_url: str,
    _client_id: str,
    _client_secret: str,
) -> tuple[dict, dict]:
    vol_info = estimate_30d_blog_volume(
        keyword=keyword,
        client_id=_client_id,
        client_secret=_client_secret,
        endpoint_url=endpoint_url,
    )
    fresh_info = analyze_top_blog_freshness(
        keyword=keyword,
        top_n=10,
        client_id=_client_id,
        client_secret=_client_secret,
        endpoint_url=endpoint_url,
    )
    return vol_info, fresh_info


@st.cache_data(ttl="10m", max_entries=64, show_spinner=False)
def _cached_serp_layout(keyword: str) -> dict:
    return compare_pc_mobile_serp(keyword)


@st.cache_data(ttl="1h", max_entries=64, show_spinner=False)
def _cached_dfs_metrics(keyword: str, _login: str, _password: str) -> dict:
    return get_google_keyword_metrics(keyword, login=_login, password=_password)


@st.cache_data(ttl="1h", max_entries=64, show_spinner=False)
def _cached_dfs_related(keyword: str, limit: int, _login: str, _password: str) -> pd.DataFrame:
    return get_google_related_keywords(keyword, login=_login, password=_password, limit=limit)


@st.cache_data(ttl="1h", max_entries=64, show_spinner=False)
def _cached_dfs_serp(keyword: str, _login: str, _password: str) -> dict:
    return get_google_serp_dataforseo(keyword, login=_login, password=_password)


@st.cache_data(ttl="1h", max_entries=64, show_spinner=False)
def _cached_serper_serp(keyword: str, _api_key: str) -> dict:
    return get_google_serp_serper(keyword, api_key=_api_key)


def _select_recent_keyword(kw: str) -> None:
    cached = st.session_state["recent_analyses"].get(kw)
    if cached:
        st.session_state["naver_analysis"] = cached
        st.session_state["shopping_insight_result"] = None


# --- 사이드바: API 상태, 키 설정, 제어 ---
_env_ad_id = _get_config("NAVER_AD_CUSTOMER_ID")
_env_ad_lic = _get_config("NAVER_AD_ACCESS_LICENSE")
_env_ad_sec = _get_config("NAVER_AD_SECRET_KEY")
_env_ncp_id = _get_config("NCP_CLIENT_ID")
_env_ncp_sec = _get_config("NCP_CLIENT_SECRET")
_env_dfs_login = _get_config("DATAFORSEO_LOGIN")
_env_dfs_pass = _get_config("DATAFORSEO_PASSWORD")
_env_serper_key = _get_config("SERPER_API_KEY")

_naver_keys_ready = all([_env_ad_id, _env_ad_lic, _env_ad_sec, _env_ncp_id, _env_ncp_sec])
_dfs_ready = all([_env_dfs_login, _env_dfs_pass])
_serper_ready = bool(_env_serper_key)

with st.sidebar:
    st.header("나만의 키워드 분석기", icon=":material/analytics:")
    with st.container(horizontal=True):
        if _naver_keys_ready:
            st.badge("네이버 준비됨", icon=":material/check_circle:", color="green")
        else:
            st.badge("네이버 키 필요", icon=":material/warning:", color="orange")

        if _dfs_ready:
            st.badge("DataForSEO", icon=":material/check_circle:", color="blue")
        elif _serper_ready:
            st.badge("Serper.dev", icon=":material/check_circle:", color="blue")
        else:
            st.badge("구글 무료모드", icon=":material/public:", color="gray")

    with st.expander("네이버 API 키 설정", icon=":material/key:", expanded=not _naver_keys_ready):
        st.caption("한 번 저장하면 다음 실행부터 자동으로 불러옵니다.")

        ad_customer_id = st.text_input(
            "네이버 검색광고 CUSTOMER_ID",
            value=_env_ad_id,
            autocomplete="off",
            key="ad_customer_id",
        )
        ad_access_license = st.text_input(
            "네이버 검색광고 ACCESS_LICENSE",
            value=_env_ad_lic,
            type="password",
            autocomplete="new-password",
            key="ad_access_license",
        )
        ad_secret_key = st.text_input(
            "네이버 검색광고 SECRET_KEY",
            value=_env_ad_sec,
            type="password",
            autocomplete="new-password",
            key="ad_secret_key",
        )

        st.caption(
            "NCP 콘솔 → `NAVER API HUB > Application > 인증 정보`의 "
            "**Client ID**(10자리) · **Client Secret**(40자리)"
        )
        ncp_client_id = st.text_input(
            "NCP Client ID",
            value=_env_ncp_id,
            placeholder="예: 영문/숫자 10자리",
            autocomplete="off",
            key="ncp_client_id",
        )
        ncp_client_secret = st.text_input(
            "NCP Client Secret",
            value=_env_ncp_sec,
            placeholder="예: 영문/숫자 40자리",
            type="password",
            autocomplete="new-password",
            key="ncp_client_secret",
        )

        saved_blog_url = _get_config("NCP_BLOG_SEARCH_URL", DEFAULT_BLOG_SEARCH_URL)
        if saved_blog_url.endswith("/v1/search/blog.json"):
            saved_blog_url = DEFAULT_BLOG_SEARCH_URL

        ncp_blog_url = st.text_input(
            "NCP 블로그 검색 URL",
            value=saved_blog_url,
            autocomplete="off",
            key="ncp_blog_url",
        )

    with st.expander("구글 API 키 설정 (선택 · 하이브리드)", icon=":material/language:", expanded=False):
        st.caption(
            "**DataForSEO** 입력 시 검색량·CPC·트렌드·TOP 10·AI 개요 전체 작동 / "
            "**Serper.dev** 입력 시 무료 2,500회로 TOP 10·도메인 분포·AI 개요 작동"
        )
        dfs_login = st.text_input(
            "DataForSEO Login (이메일)",
            value=_env_dfs_login,
            placeholder="예: user@example.com",
            autocomplete="off",
            key="dfs_login",
        )
        dfs_password = st.text_input(
            "DataForSEO API Password",
            value=_env_dfs_pass,
            type="password",
            autocomplete="new-password",
            key="dfs_password",
        )
        serper_api_key = st.text_input(
            "Serper.dev API Key",
            value=_env_serper_key,
            type="password",
            autocomplete="new-password",
            key="serper_api_key",
        )

    if _IS_CLOUD:
        st.caption(
            "클라우드 배포 모드: 영구 API 키는 Streamlit Cloud의 `Settings > Secrets`에서 관리됩니다."
        )
    else:
        if st.button(
            "모든 API 키 저장하기",
            type="primary",
            icon=":material/save:",
            width="stretch",
            key="save_keys_btn",
        ):
            if not os.path.exists(ENV_PATH):
                open(ENV_PATH, "a", encoding="utf-8").close()
            set_key(ENV_PATH, "NAVER_AD_CUSTOMER_ID", ad_customer_id.strip())
            set_key(ENV_PATH, "NAVER_AD_ACCESS_LICENSE", ad_access_license.strip())
            set_key(ENV_PATH, "NAVER_AD_SECRET_KEY", ad_secret_key.strip())
            set_key(ENV_PATH, "NCP_CLIENT_ID", ncp_client_id.strip())
            set_key(ENV_PATH, "NCP_CLIENT_SECRET", ncp_client_secret.strip())
            set_key(ENV_PATH, "NCP_BLOG_SEARCH_URL", ncp_blog_url.strip())
            set_key(ENV_PATH, "DATAFORSEO_LOGIN", dfs_login.strip())
            set_key(ENV_PATH, "DATAFORSEO_PASSWORD", dfs_password.strip())
            set_key(ENV_PATH, "SERPER_API_KEY", serper_api_key.strip())
            load_dotenv(ENV_PATH, override=True)
            st.toast(".env 파일에 API 키가 저장되었습니다.", icon=":material/check_circle:")
            st.success(".env 파일에 저장되었습니다.")

    with st.expander("API 연결 테스트", icon=":material/network_check:", expanded=False):
        if st.button(
            "NCP 블로그 API 테스트",
            icon=":material/check:",
            width="stretch",
            key="test_ncp_btn",
        ):
            with st.spinner("NCP 블로그 검색 API 연결 확인 중..."):
                diag = test_ncp_connection(
                    client_id=ncp_client_id,
                    client_secret=ncp_client_secret,
                    endpoint_url=ncp_blog_url,
                )
            for warn in diag["warnings"]:
                st.warning(warn)
            if diag["ok"]:
                st.success(diag["message"])
            else:
                st.error(diag["message"])

        if st.button(
            "DataForSEO 연결 · 잔액 테스트",
            icon=":material/account_balance_wallet:",
            width="stretch",
            key="test_dfs_btn",
        ):
            with st.spinner("DataForSEO 연결 및 잔액 확인 중..."):
                res = test_dataforseo_connection(login=dfs_login, password=dfs_password)
            if res["ok"]:
                st.success(res["message"])
            else:
                st.error(res["message"])

        if st.button(
            "Serper.dev 연결 테스트",
            icon=":material/travel_explore:",
            width="stretch",
            key="test_serper_btn",
        ):
            with st.spinner("Serper.dev 연결 확인 중..."):
                res = test_serper_connection(api_key=serper_api_key)
            if res["ok"]:
                st.success(res["message"])
            else:
                st.error(res["message"])

    if _APP_PASSWORD:
        st.space("small")
        if st.button(
            "화면 잠금 (로그아웃)",
            icon=":material/lock:",
            width="stretch",
            key="logout_app_btn",
        ):
            st.session_state["authenticated"] = False
            st.rerun()

    if not _IS_CLOUD:
        st.space("small")
        if st.button(
            "프로그램 종료",
            icon=":material/power_settings_new:",
            width="stretch",
            help="백그라운드에서 실행 중인 키워드 분석기 서버를 종료합니다.",
            key="shutdown_app_btn",
        ):
            st.info("프로그램을 종료합니다. 이 브라우저 탭을 닫아주세요.")
            threading.Timer(0.8, os._exit, args=(0,)).start()


@st.fragment
def render_ai_copy_section(
    main_keyword: str,
    main_row: dict,
    eval_res: dict,
    vol_info: dict | None,
    fresh_info: dict | None,
    serp_info: dict | None,
    related_df: pd.DataFrame,
) -> None:
    with st.expander("AI에게 전달할 분석 결과 복사하기 (Ctrl+V용)", icon=":material/content_copy:"):
        st.caption(
            "원하는 항목만 골라 정리된 마크다운 텍스트를 생성합니다. "
            "아래 코드 상자 오른쪽 위의 **복사 아이콘(📋)**을 누른 뒤 AI 채팅창에 `Ctrl+V`로 붙여넣으세요."
        )

        c_pre, c_prm = st.columns([2, 1.5], vertical_alignment="bottom")
        with c_pre:
            preset = (
                st.segmented_control(
                    "복사 범위 선택",
                    ["핵심 요약만", "전체 리포트", "직접 선택"],
                    default="핵심 요약만",
                    key=f"ai_copy_preset_{main_keyword}",
                )
                or "핵심 요약만"
            )
        with c_prm:
            include_prompt = st.toggle(
                "AI 블로그 공략 질문 문구 포함",
                value=True,
                key=f"ai_copy_prompt_{main_keyword}",
            )

        if preset == "핵심 요약만":
            chosen_sections = [
                "핵심 지표 & 종합 판정",
                "통합검색 섹션 배치 (PC·모바일)",
            ]
        elif preset == "전체 리포트":
            chosen_sections = list(REPORT_SECTION_OPTIONS)
        else:
            chosen_sections = (
                st.pills(
                    "포함할 분석 항목 선택",
                    REPORT_SECTION_OPTIONS,
                    selection_mode="multi",
                    default=REPORT_SECTION_OPTIONS[:3],
                    key=f"ai_copy_pills_{main_keyword}",
                )
                or []
            )

        if not chosen_sections:
            st.info("복사할 항목을 1개 이상 선택해주세요.")
            return

        ac_df_for_report: pd.DataFrame | None = None
        if "네이버 자동완성 키워드" in chosen_sections:
            try:
                ac_df_for_report = _cached_autocomplete(main_keyword, False)
            except Exception:
                ac_df_for_report = None

        report_text = build_naver_ai_report(
            keyword=main_keyword,
            main_row=main_row,
            eval_res=eval_res,
            selected_sections=chosen_sections,
            vol_info=vol_info,
            fresh_info=fresh_info,
            serp_info=serp_info,
            related_df=related_df,
            autocomplete_df=ac_df_for_report,
            include_ai_prompt=include_prompt,
        )

        st.code(report_text, language="markdown")


@st.fragment
def render_top_blogs_section(
    main_keyword: str,
    vol: dict | None,
    fresh: dict | None,
) -> None:
    if not fresh or fresh["top_df"].empty:
        return
    with st.container(border=True):
        st.subheader("상위 노출 블로그 TOP 10 (정확도순)", icon=":material/article:")
        if vol:
            rel_detail = vol.get("reliability_detail") or ""
            st.caption(
                f"30일 발행량 신뢰도 안내: **{vol.get('reliability_label', '')}** — "
                f"{rel_detail} (블로그 API {vol['api_calls'] + 1}회 호출)"
            )
        st.dataframe(
            fresh["top_df"],
            hide_index=True,
            alt=f"{main_keyword} 네이버 블로그 정확도순 상위 10개 최신성 분석 표",
            column_config={
                "순위": st.column_config.NumberColumn(format="%d"),
                "경과일": st.column_config.NumberColumn(format="%d일"),
                "링크": st.column_config.LinkColumn("원문", display_text="열기"),
            },
        )


@st.fragment
def render_serp_section(main_keyword: str, serp: dict | None) -> None:
    with st.container(border=True):
        st.subheader("네이버 통합검색 섹션 배치 (PC · 모바일)", icon=":material/view_agenda:")
        if not serp:
            st.caption("통합검색 섹션 배치 정보를 불러오지 못했습니다.")
            return

        pc = serp["pc"]
        mo = serp["mobile"]

        pc_rank = pc["first_blog_rank"]
        mo_rank = mo["first_blog_rank"]
        pc_rank_txt = f"{pc_rank}번째" if pc_rank else "미노출"
        mo_rank_txt = f"{mo_rank}번째" if mo_rank else "미노출"

        if mo_rank is not None and mo_rank <= 3:
            st.badge(
                f"모바일 상위 노출 유리 (블로그/UGC {mo_rank}번째)",
                icon=":material/thumb_up:",
                color="green",
            )
        elif mo_rank is not None and mo_rank <= 5:
            st.badge(
                f"모바일 중간 노출 (블로그/UGC {mo_rank}번째)",
                icon=":material/info:",
                color="blue",
            )
        else:
            st.badge(
                f"상단 광고·플레이스·쇼핑 밀집 (모바일 {mo_rank_txt}) — 세부 키워드 추천",
                icon=":material/warning:",
                color="orange",
            )

        features: list[str] = []
        if pc["has_ai_briefing"] or mo["has_ai_briefing"]:
            features.append("AI 브리핑")
        if pc["has_smartblock"] or mo["has_smartblock"]:
            features.append("스마트블록")
        if pc["has_place"] or mo["has_place"]:
            features.append("플레이스")
        if pc["has_shopping"] or mo["has_shopping"]:
            features.append("쇼핑")
        feature_txt = " · ".join(features) if features else "일반 통합검색"

        k1, k2, k3, k4 = st.columns(4)
        k1.metric(
            "PC 블로그/UGC 첫 노출",
            pc_rank_txt,
            f"전체 {pc['total_sections']}개 섹션 중",
            delta_color="off",
            border=True,
            height="stretch",
        )
        k2.metric(
            "모바일 블로그/UGC 첫 노출",
            mo_rank_txt,
            f"전체 {mo['total_sections']}개 섹션 중",
            delta_color="off",
            border=True,
            height="stretch",
        )
        k3.metric(
            "광고 섹션 수",
            f"PC {pc['ad_count']} / MO {mo['ad_count']}",
            "파워링크 · 브랜드콘텐츠",
            delta_color="off",
            border=True,
            height="stretch",
        )
        k4.metric(
            "핵심 노출 블록",
            feature_txt,
            "상위 노출 전략 참고",
            delta_color="off",
            border=True,
            height="stretch",
        )

        with st.expander("PC · 모바일 전체 섹션 순서 자세히 보기", icon=":material/view_list:"):
            col_pc, col_mo = st.columns(2)
            with col_pc:
                st.markdown("**PC 통합검색 섹션 순서**")
                if not pc["sections_df"].empty:
                    st.dataframe(
                        pc["sections_df"],
                        hide_index=True,
                        alt=f"{main_keyword} 네이버 PC 통합검색 섹션 배치 순서 표",
                        column_config={"순서": st.column_config.NumberColumn(format="%d")},
                    )
                else:
                    st.caption("PC 섹션 정보를 찾지 못했습니다.")

            with col_mo:
                st.markdown("**모바일 통합검색 섹션 순서**")
                if not mo["sections_df"].empty:
                    st.dataframe(
                        mo["sections_df"],
                        hide_index=True,
                        alt=f"{main_keyword} 네이버 모바일 통합검색 섹션 배치 순서 표",
                        column_config={"순서": st.column_config.NumberColumn(format="%d")},
                    )
                else:
                    st.caption("모바일 섹션 정보를 찾지 못했습니다.")


@st.fragment
def render_search_trend_section(
    main_keyword: str,
    related_keywords: list[str],
    client_id: str,
    client_secret: str,
) -> None:
    with st.container(border=True):
        st.subheader("검색어 트렌드 추이 (Data Lab)", icon=":material/trending_up:")
        st.caption("선택한 기간 내 최고 검색량을 100으로 환산한 상대 검색 추이입니다.")

        f1, f2, f3, f4 = st.columns([1.4, 1.1, 1.1, 1.1])
        with f1:
            period_label = (
                st.segmented_control(
                    "조회 기간",
                    list(PERIOD_DAYS_MAP.keys()),
                    default="1년",
                    key="trend_period",
                )
                or "1년"
            )
        with f2:
            unit_label = (
                st.segmented_control(
                    "집계 단위",
                    list(TIME_UNIT_MAP.keys()),
                    default="월간",
                    key="trend_unit",
                )
                or "월간"
            )
        with f3:
            device_label = (
                st.segmented_control(
                    "기기",
                    list(DEVICE_MAP.keys()),
                    default="전체",
                    key="trend_device",
                )
                or "전체"
            )
        with f4:
            gender_label = (
                st.segmented_control(
                    "성별",
                    list(GENDER_MAP.keys()),
                    default="전체",
                    key="trend_gender",
                )
                or "전체"
            )

        options = list(dict.fromkeys([main_keyword, *related_keywords]))
        selected_kws = st.multiselect(
            "비교할 키워드 (최대 5개)",
            options=options,
            default=[main_keyword],
            max_selections=5,
            key=f"trend_compare_{main_keyword}",
        )

        if not selected_kws:
            st.info("추이를 확인할 키워드를 1개 이상 선택해주세요.")
            return

        start_date, end_date = compute_date_range(period_label)
        try:
            with st.spinner("검색어 트렌드 조회 중..."):
                trend_df = _cached_search_trend(
                    tuple(selected_kws),
                    start_date,
                    end_date,
                    TIME_UNIT_MAP[unit_label],
                    DEVICE_MAP[device_label],
                    GENDER_MAP[gender_label],
                    client_id,
                    client_secret,
                )

            if trend_df.empty:
                st.warning("조회된 검색어 트렌드 데이터가 없습니다.")
                return

            pivot_df = (
                trend_df.pivot(index="기간", columns="키워드", values="검색지수")
                .reset_index()
                .sort_values("기간")
            )
            value_cols = [kw for kw in selected_kws if kw in pivot_df.columns]
            st.line_chart(
                pivot_df,
                x="기간",
                y=value_cols,
                x_label="기간",
                y_label="상대 검색지수 (0~100)",
                alt=f"{', '.join(value_cols)} 기간별 네이버 검색어 트렌드 추이",
            )

            main_series = trend_df[trend_df["키워드"] == selected_kws[0]]
            if not main_series.empty:
                peak_row = main_series.loc[main_series["검색지수"].idxmax()]
                latest_row = main_series.iloc[-1]
                avg_val = main_series["검색지수"].mean()
                st.caption(
                    f"기준 키워드 **{selected_kws[0]}** ({start_date} ~ {end_date}) — "
                    f"최고점: **{peak_row['기간']} ({peak_row['검색지수']:.1f})** · "
                    f"최근 구간: **{latest_row['기간']} ({latest_row['검색지수']:.1f})** · "
                    f"평균 지수: **{avg_val:.1f}**"
                )
        except Exception as exc:
            st.error(f"검색어 트렌드 조회 중 오류가 발생했습니다: {exc}")


@st.fragment
def render_shopping_insight_section(
    default_keyword: str,
    client_id: str,
    client_secret: str,
) -> None:
    with st.container(border=True):
        st.subheader("쇼핑 인사이트 분석 (Data Lab)", icon=":material/shopping_bag:")
        st.caption(
            "커머스/상품 관련 키워드의 네이버 쇼핑 클릭 추이와 기기·성별·연령대 비중을 확인합니다."
        )

        s1, s2, s3, s4 = st.columns([2, 1.5, 1.2, 1.2], vertical_alignment="bottom")
        with s1:
            shop_keyword = st.text_input(
                "쇼핑 분석 키워드",
                value=default_keyword,
                key=f"shop_kw_{default_keyword}",
            )
        with s2:
            category_name = st.selectbox(
                "쇼핑 카테고리 (1차 분야)",
                options=list(NAVER_SHOPPING_CATEGORIES.keys()),
                index=6,
                key="shop_category",
            )
        with s3:
            shop_period = st.selectbox(
                "기간",
                options=list(PERIOD_DAYS_MAP.keys()),
                index=2,
                key="shop_period",
            )
        with s4:
            fetch_shop = st.button(
                "쇼핑 추이 조회",
                type="secondary",
                icon=":material/query_stats:",
                width="stretch",
                key="fetch_shop_btn",
            )

        if fetch_shop and shop_keyword.strip():
            start_date, end_date = compute_date_range(shop_period)
            cat_code = NAVER_SHOPPING_CATEGORIES[category_name]
            try:
                with st.spinner("쇼핑 인사이트 데이터 조회 중..."):
                    trend_df, demo = _cached_shopping_insight(
                        shop_keyword.strip(),
                        cat_code,
                        start_date,
                        end_date,
                        "month",
                        client_id,
                        client_secret,
                    )
                st.session_state["shopping_insight_result"] = {
                    "keyword": shop_keyword.strip(),
                    "category_name": category_name,
                    "start_date": start_date,
                    "end_date": end_date,
                    "trend_df": trend_df,
                    "demo": demo,
                }
            except Exception as exc:
                st.error(f"쇼핑 인사이트 조회 중 오류가 발생했습니다: {exc}")

        result = st.session_state.get("shopping_insight_result")
        if not result:
            return

        trend_df = result["trend_df"]
        demo = result["demo"]
        st.caption(
            f"조회 결과: **{result['keyword']}** · 카테고리 **{result['category_name']}** "
            f"({result['start_date']} ~ {result['end_date']})"
        )

        if trend_df.empty:
            st.warning(
                "해당 카테고리에서 이 키워드의 쇼핑 클릭 데이터가 집계되지 않았습니다. "
                "다른 쇼핑 카테고리를 선택해 다시 조회해보세요."
            )
            return

        st.line_chart(
            trend_df,
            x="기간",
            y="클릭지수",
            x_label="기간",
            y_label="쇼핑 클릭지수 (0~100)",
            alt=f"{result['keyword']} 네이버 쇼핑 클릭 추이",
        )

        d1, d2, d3 = st.columns(3)
        with d1:
            st.markdown("**기기별 클릭 비중 (%)**")
            if not demo["device"].empty:
                st.bar_chart(
                    demo["device"],
                    x="기기",
                    y="비중(%)",
                    alt=f"{result['keyword']} 기기별 쇼핑 클릭 비중",
                )
            else:
                st.caption("데이터 없음")

        with d2:
            st.markdown("**성별 클릭 비중 (%)**")
            if not demo["gender"].empty:
                st.bar_chart(
                    demo["gender"],
                    x="성별",
                    y="비중(%)",
                    alt=f"{result['keyword']} 성별 쇼핑 클릭 비중",
                )
            else:
                st.caption("데이터 없음")

        with d3:
            st.markdown("**연령대별 클릭 비중 (%)**")
            if not demo["age"].empty:
                st.bar_chart(
                    demo["age"],
                    x="연령대",
                    y="비중(%)",
                    alt=f"{result['keyword']} 연령대별 쇼핑 클릭 비중",
                )
            else:
                st.caption("데이터 없음")


@st.fragment
def render_autocomplete_section(
    main_keyword: str,
    clean_input: str,
    existing_df: pd.DataFrame,
    customer_id: str,
    access_license: str,
    secret_key: str,
) -> None:
    with st.container(border=True):
        st.subheader("네이버 자동완성 키워드 수집", icon=":material/auto_awesome:")
        st.caption(
            "네이버 검색창 자동완성에서 실제 사용자가 자주 입력하는 세부 키워드를 발굴합니다."
        )

        c_mode, c_btn = st.columns([2, 1.3], vertical_alignment="bottom")
        with c_mode:
            mode = (
                st.segmented_control(
                    "수집 범위",
                    ["기본 (상위 10개)", "ㄱ~ㅎ 초성 확장 수집"],
                    default="기본 (상위 10개)",
                    key=f"ac_mode_{main_keyword}",
                )
                or "기본 (상위 10개)"
            )
        with c_btn:
            fetch_vol_btn = st.button(
                "자동완성 검색량 조회 (최대 30개)",
                icon=":material/query_stats:",
                width="stretch",
                key=f"ac_vol_btn_{main_keyword}",
            )

        expand = mode == "ㄱ~ㅎ 초성 확장 수집"
        try:
            spinner_text = (
                "ㄱ~ㅎ 초성 확장 자동완성 키워드 수집 중..."
                if expand
                else "네이버 자동완성 키워드 수집 중..."
            )
            with st.spinner(spinner_text):
                ac_df = _cached_autocomplete(main_keyword, expand)
        except Exception as exc:
            st.error(f"자동완성 키워드 수집 중 오류가 발생했습니다: {exc}")
            return

        if ac_df.empty:
            st.info("수집된 자동완성 키워드가 없습니다.")
            return

        display_df = ac_df.copy()
        display_df["키워드_정규화"] = display_df["자동완성키워드"].str.replace(" ", "", regex=False)

        vol_cache_key = f"{main_keyword}_{'exp' if expand else 'base'}"
        if fetch_vol_btn:
            target_kws = tuple(display_df["자동완성키워드"].head(30).tolist())
            try:
                with st.spinner("자동완성 키워드 월간 검색량 조회 중..."):
                    vol_df = _cached_keyword_volumes(
                        target_kws,
                        customer_id,
                        access_license,
                        secret_key,
                    )
                st.session_state["autocomplete_volumes"][vol_cache_key] = vol_df
            except Exception as exc:
                st.error(f"자동완성 검색량 조회 중 오류가 발생했습니다: {exc}")

        vol_sources: list[pd.DataFrame] = []
        if not existing_df.empty and "키워드" in existing_df.columns:
            base_vol = existing_df[["키워드", "PC검색량", "모바일검색량", "총검색량", "경쟁정도"]].copy()
            base_vol = base_vol.rename(columns={"키워드": "키워드_정규화"})
            vol_sources.append(base_vol)

        fetched_vol = st.session_state["autocomplete_volumes"].get(vol_cache_key)
        if isinstance(fetched_vol, pd.DataFrame) and not fetched_vol.empty:
            vol_sources.append(fetched_vol)

        if vol_sources:
            merged_vol = (
                pd.concat(vol_sources, ignore_index=True)
                .drop_duplicates(subset=["키워드_정규화"], keep="last")
            )
            display_df = display_df.merge(merged_vol, on="키워드_정규화", how="left")

        display_df = display_df.drop(columns=["키워드_정규화"])

        st.caption(
            f"**'{main_keyword}'** 기준 총 **{len(display_df)}개** 자동완성 키워드 수집 완료"
            + (" (검색광고 API 검색량 매칭 포함)" if "총검색량" in display_df.columns else "")
        )

        col_cfg: dict = {}
        for col in ("PC검색량", "모바일검색량", "총검색량"):
            if col in display_df.columns:
                col_cfg[col] = st.column_config.NumberColumn(format="%d")

        st.dataframe(
            display_df,
            hide_index=True,
            alt=f"{main_keyword} 네이버 자동완성 키워드 목록 표",
            column_config=col_cfg,
        )

        ac_csv = display_df.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            label="자동완성 CSV 다운로드",
            data=ac_csv,
            file_name=f"naver_autocomplete_{clean_input}.csv",
            mime="text/csv",
            icon=":material/download:",
            key=f"ac_dl_{vol_cache_key}",
        )


@st.fragment
def render_batch_results_section(
    batch_df: pd.DataFrame,
    include_30d: bool,
    client_id: str,
    client_secret: str,
) -> None:
    valid_df = batch_df[batch_df["총검색량"] > 0]
    ref_df = valid_df if not valid_df.empty else batch_df

    top_search_row = ref_df.loc[ref_df["총검색량"].idxmax()]
    best_cum_row = ref_df.loc[ref_df["누적포화도"].idxmin()]

    b1, b2, b3, b4 = st.columns(4)
    b1.metric(
        "분석 완료 키워드",
        f"{len(batch_df)}개",
        f"검색량 확인 {len(valid_df)}개",
        delta_color="off",
        border=True,
        height="stretch",
    )
    b2.metric(
        "최다 검색 키워드",
        str(top_search_row["키워드"]),
        f"월 {int(top_search_row['총검색량']):,}회",
        delta_color="off",
        border=True,
        height="stretch",
    )
    if include_30d and "월간발행포화도" in ref_df.columns:
        best_30d_row = ref_df.loc[ref_df["월간발행포화도"].idxmin()]
        b3.metric(
            "최저 월간발행포화도",
            str(best_30d_row["키워드"]),
            f"포화도 {best_30d_row['월간발행포화도']:.2f} (30일 {int(best_30d_row['최근30일발행량']):,}건)",
            delta_color="off",
            border=True,
            height="stretch",
        )
    else:
        avg_search = int(round(batch_df["총검색량"].mean())) if not batch_df.empty else 0
        b3.metric(
            "평균 월간 검색량",
            f"{avg_search:,}",
            "입력 키워드 전체 평균",
            delta_color="off",
            border=True,
            height="stretch",
        )
    b4.metric(
        "최저 누적포화도 (블루오션)",
        str(best_cum_row["키워드"]),
        f"누적 포화도 {best_cum_row['누적포화도']:.2f}",
        delta_color="off",
        border=True,
        height="stretch",
    )

    with st.container(border=True):
        st.subheader("다중 키워드 비교 표", icon=":material/table_chart:")
        sort_options = ["총검색량 높은순"]
        if include_30d and "월간발행포화도" in batch_df.columns:
            sort_options.append("월간발행포화도 낮은순")
        sort_options.extend(["누적포화도 낮은순", "입력순서"])

        sort_by = (
            st.segmented_control(
                "정렬 기준",
                sort_options,
                default="총검색량 높은순",
                key="batch_sort_by",
            )
            or "총검색량 높은순"
        )

        sorted_df = batch_df.copy()
        if sort_by == "총검색량 높은순":
            sorted_df = sorted_df.sort_values("총검색량", ascending=False)
        elif sort_by == "월간발행포화도 낮은순" and "월간발행포화도" in sorted_df.columns:
            sorted_df = sorted_df.sort_values(["월간발행포화도", "총검색량"], ascending=[True, False])
        elif sort_by == "누적포화도 낮은순":
            sorted_df = sorted_df.sort_values(["누적포화도", "총검색량"], ascending=[True, False])
        else:
            sorted_df = sorted_df.sort_values("입력순서", ascending=True)

        sorted_df = sorted_df.reset_index(drop=True)

        col_cfg: dict = {
            "입력순서": st.column_config.NumberColumn(format="%d"),
            "PC검색량": st.column_config.NumberColumn(format="%d"),
            "모바일검색량": st.column_config.NumberColumn(format="%d"),
            "총검색량": st.column_config.NumberColumn(format="%d"),
            "블로그누적문서수": st.column_config.NumberColumn(format="%d"),
            "누적포화도": st.column_config.NumberColumn(format="%.2f"),
        }
        if "최근30일발행량" in sorted_df.columns:
            col_cfg["최근30일발행량"] = st.column_config.NumberColumn(format="%d")
        if "월간발행포화도" in sorted_df.columns:
            col_cfg["월간발행포화도"] = st.column_config.NumberColumn(format="%.2f")

        st.dataframe(
            sorted_df,
            hide_index=True,
            alt="다중 키워드 검색량, 최근 30일 발행량, 블로그 누적 문서수, 포화도 및 추천등급 비교 표",
            column_config=col_cfg,
        )

        batch_csv = sorted_df.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            label="일괄 분석 CSV 다운로드",
            data=batch_csv,
            file_name="naver_batch_keywords.csv",
            mime="text/csv",
            icon=":material/download:",
            key="batch_csv_dl",
        )

        with st.expander("AI에게 전달할 일괄 분석 결과 복사하기 (Ctrl+V용)", icon=":material/content_copy:"):
            batch_prompt_on = st.toggle(
                "AI TOP 3 추천 질문 문구 포함",
                value=True,
                key="batch_ai_prompt_toggle",
            )
            batch_report = build_batch_ai_report(
                sorted_df,
                include_ai_prompt=batch_prompt_on,
                max_rows=30,
            )
            st.caption("오른쪽 위 **복사 아이콘(📋)**을 눌러 AI 채팅창에 `Ctrl+V`로 붙여넣으세요.")
            st.code(batch_report, language="markdown")

    with st.container(border=True):
        st.subheader("선택 키워드 검색어 트렌드 비교 (최대 5개)", icon=":material/show_chart:")
        st.caption("일괄 분석한 키워드 중 최대 5개를 골라 최근 1년 월간 검색 추이를 한 그래프에서 비교합니다.")

        all_kws = sorted_df["키워드"].tolist()
        t_col1, t_col2 = st.columns([3, 1], vertical_alignment="bottom")
        with t_col1:
            selected_batch_kws = st.multiselect(
                "트렌드 비교할 키워드 선택",
                options=all_kws,
                default=all_kws[: min(5, len(all_kws))],
                max_selections=5,
                key="batch_trend_select",
            )
        with t_col2:
            run_batch_trend = st.button(
                "트렌드 비교 조회",
                icon=":material/show_chart:",
                width="stretch",
                key="batch_trend_btn",
            )

        if run_batch_trend and selected_batch_kws:
            start_date, end_date = compute_date_range("1년")
            try:
                with st.spinner("선택 키워드 검색어 트렌드 비교 조회 중..."):
                    t_df = _cached_search_trend(
                        tuple(selected_batch_kws),
                        start_date,
                        end_date,
                        "month",
                        "",
                        "",
                        client_id,
                        client_secret,
                    )
                st.session_state["batch_trend_df"] = {
                    "keywords": selected_batch_kws,
                    "df": t_df,
                }
            except Exception as exc:
                st.error(f"트렌드 비교 조회 중 오류가 발생했습니다: {exc}")

        trend_state = st.session_state.get("batch_trend_df")
        if trend_state and isinstance(trend_state.get("df"), pd.DataFrame) and not trend_state["df"].empty:
            t_df = trend_state["df"]
            pivot_df = (
                t_df.pivot(index="기간", columns="키워드", values="검색지수")
                .reset_index()
                .sort_values("기간")
            )
            val_cols = [kw for kw in trend_state["keywords"] if kw in pivot_df.columns]
            if val_cols:
                st.line_chart(
                    pivot_df,
                    x="기간",
                    y=val_cols,
                    x_label="기간",
                    y_label="상대 검색지수 (0~100)",
                    alt=f"{', '.join(val_cols)} 다중 키워드 월간 검색어 트렌드 비교",
                )


@st.fragment
def render_google_autocomplete_section(google_keyword: str) -> None:
    with st.container(border=True):
        st.subheader("구글 자동완성 키워드 수집 (무료 · 키 불필요)", icon=":material/auto_awesome:")
        st.caption("구글 검색창 자동완성에서 애드센스·구글 SEO용 세부 롱테일 키워드를 무료로 발굴합니다.")

        g_mode = (
            st.segmented_control(
                "구글 자동완성 수집 범위",
                ["기본 (상위 10개)", "ㄱ~ㅎ 초성 확장 수집"],
                default="기본 (상위 10개)",
                key=f"g_ac_mode_{google_keyword}",
            )
            or "기본 (상위 10개)"
        )
        expand = g_mode == "ㄱ~ㅎ 초성 확장 수집"

        try:
            with st.spinner("구글 자동완성 키워드 수집 중..."):
                g_ac_df = _cached_google_autocomplete(google_keyword, expand)
        except Exception as exc:
            st.error(f"구글 자동완성 수집 중 오류가 발생했습니다: {exc}")
            return

        if g_ac_df.empty:
            st.info("수집된 구글 자동완성 키워드가 없습니다.")
            return

        st.caption(f"**'{google_keyword}'** 기준 총 **{len(g_ac_df)}개** 구글 자동완성 키워드 수집 완료")
        st.dataframe(
            g_ac_df,
            hide_index=True,
            alt=f"{google_keyword} 구글 자동완성 키워드 목록 표",
            column_config={"순번": st.column_config.NumberColumn(format="%d")},
        )

        clean_kw = google_keyword.replace(" ", "")
        g_ac_csv = g_ac_df.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            label="구글 자동완성 CSV 다운로드",
            data=g_ac_csv,
            file_name=f"google_autocomplete_{clean_kw}.csv",
            mime="text/csv",
            icon=":material/download:",
            key=f"g_ac_dl_{google_keyword}_{expand}",
        )


# --- 메인 화면 ---
st.title("키워드 분석 대시보드", icon=":material/analytics:")

tab_naver, tab_batch, tab_google = st.tabs(
    [
        ":material/search: 네이버 키워드 분석",
        ":material/playlist_play: 다중 키워드 일괄 분석",
        ":material/language: 구글 키워드 분석 · 비교",
    ]
)

with tab_naver:
    with st.form("naver_search_form", border=False):
        col1, col2, col3 = st.columns([3, 1, 1], vertical_alignment="bottom")
        with col1:
            keyword = st.text_input(
                "분석할 키워드 입력",
                placeholder="예: 세종시 맛집 (입력 후 Enter로 바로 분석)",
                key="naver_keyword_input",
            )
        with col2:
            top_n = st.number_input(
                "문서수 조회 개수",
                min_value=5,
                max_value=50,
                value=15,
                step=5,
                help="월간 검색량 상위 N개 연관 키워드의 블로그 누적 문서수와 포화도를 조회합니다. 개수가 클수록 더 많은 키워드를 비교하지만 조회 시간이 조금 더 걸립니다.",
                key="naver_top_n",
            )
        with col3:
            run_btn = st.form_submit_button(
                "분석 시작",
                type="primary",
                icon=":material/search:",
                width="stretch",
            )

    recent_map: dict = st.session_state["recent_analyses"]
    if recent_map:
        with st.container(horizontal=True, vertical_alignment="center"):
            st.caption("최근 분석:")
            for rkw in list(recent_map.keys())[-6:][::-1]:
                st.button(
                    rkw,
                    key=f"recent_kw_{rkw}",
                    type="tertiary",
                    icon=":material/history:",
                    on_click=_select_recent_keyword,
                    args=(rkw,),
                )

    if run_btn and keyword.strip():
        try:
            with st.spinner("네이버 검색광고 데이터 조회 중..."):
                df = get_related_keywords(
                    keyword.strip(),
                    customer_id=ad_customer_id,
                    access_license=ad_access_license,
                    secret_key=ad_secret_key,
                )

            if df.empty:
                st.warning("조회된 키워드 데이터가 없습니다.")
            else:
                clean_input = keyword.replace(" ", "").strip()
                norm_series = df["키워드"].astype(str).str.replace(" ", "", regex=False).str.lower()
                exact_mask = norm_series == clean_input.lower()
                exact_df = df[exact_mask].head(1).copy()
                other_df = df[~exact_mask].head(max(int(top_n) - 1, 0)).copy()

                if exact_df.empty:
                    exact_df = pd.DataFrame(
                        [
                            {
                                "키워드": clean_input,
                                "PC검색량": 0,
                                "모바일검색량": 0,
                                "총검색량": 0,
                                "경쟁정도": "-",
                            }
                        ]
                    )

                target_df = pd.concat([exact_df, other_df], ignore_index=True)
                doc_counts = []
                progress = st.progress(0, text="블로그 문서수 수집 중...")

                for idx, kw in enumerate(target_df["키워드"]):
                    query_kw = keyword.strip() if idx == 0 else kw
                    doc_counts.append(
                        get_blog_doc_count(
                            query_kw,
                            client_id=ncp_client_id,
                            client_secret=ncp_client_secret,
                            endpoint_url=ncp_blog_url,
                        )
                    )
                    time.sleep(0.1)
                    progress.progress((idx + 1) / len(target_df))

                progress.empty()

                target_df["블로그문서수"] = doc_counts
                target_df["포화도"] = (
                    target_df["블로그문서수"] / target_df["총검색량"].replace(0, 1)
                ).round(2)
                target_df["추천등급"] = [
                    grade_keyword_row(int(r["총검색량"]), int(r["블로그문서수"]))
                    for _, r in target_df.iterrows()
                ]

                main_row_dict = target_df.iloc[0].to_dict()

                payload = {
                    "keyword": keyword.strip(),
                    "clean_input": clean_input,
                    "main_row": main_row_dict,
                    "target_df": target_df,
                }
                st.session_state["naver_analysis"] = payload
                st.session_state["recent_analyses"][keyword.strip()] = payload
                st.session_state["shopping_insight_result"] = None

        except Exception as e:
            st.error(f"오류가 발생했습니다: {e}")

    analysis = st.session_state.get("naver_analysis")
    if analysis:
        m = analysis["main_row"]
        target_df = analysis["target_df"]
        clean_input = analysis["clean_input"]

        vol_info: dict | None = None
        fresh_info: dict | None = None
        serp_info: dict | None = None

        try:
            with st.spinner("최근 30일 발행량 및 상위 노출 최신성 조회 중..."):
                vol_info, fresh_info = _cached_blog_activity(
                    analysis["keyword"],
                    ncp_blog_url,
                    ncp_client_id,
                    ncp_client_secret,
                )
        except Exception as exc:
            st.warning(f"최근 30일 발행량·최신성 조회 중 오류가 발생했습니다: {exc}")

        try:
            with st.spinner("PC · 모바일 통합검색 섹션 배치 분석 중..."):
                serp_info = _cached_serp_layout(analysis["keyword"])
        except Exception:
            serp_info = None

        monthly_search_vol = int(m["총검색량"])
        eval_res = evaluate_keyword_opportunity(
            monthly_search=monthly_search_vol,
            doc_count=int(m["블로그문서수"]),
            vol_info=vol_info,
            fresh_info=fresh_info,
            serp_info=serp_info,
        )

        # 종합 공략 판정 배너
        with st.container(border=True):
            h_left, h_right = st.columns([3, 1], vertical_alignment="center")
            with h_left:
                st.subheader(f"'{analysis['keyword']}' 핵심 지표 및 종합 판정", icon=":material/stars:")
            with h_right:
                st.badge(
                    f"{eval_res['grade_label']} · {eval_res['score']}점",
                    icon=":material/verified:",
                    color=eval_res["badge_color"],
                )
            if eval_res.get("one_line_verdict"):
                st.markdown(f"**한줄 판정:** {eval_res['one_line_verdict']}")
            if eval_res["reasons"]:
                st.markdown("\n".join(f"- {reason}" for reason in eval_res["reasons"]))
            if eval_res.get("breakdown"):
                with st.expander("점수 산출 기준 · 항목별 배점 보기 (15단계 S+ ~ D-)", icon=":material/rule:"):
                    st.dataframe(
                        pd.DataFrame(eval_res["breakdown"]),
                        hide_index=True,
                        alt=f"{analysis['keyword']} 네이버 키워드 등급 항목별 배점 표",
                    )
                    st.caption(
                        "블랙키위 공개 포화도 기준(<5% 매우 낮음 · 5~10% 낮음 · 10~30% 보통 · 30~50% 높음 · 50%+ 매우 높음)과 "
                        "검색량·상위 최신성·모바일 섹션 배치를 합산해 15단계(S+ ~ D-)로 산출합니다. "
                        "등급은 공략 우선순위 참고 지표이며, 실제 상위 노출은 글 품질·블로그 지수·검색 의도 일치도에 따라 달라집니다."
                    )

        monthly_sat_val = (
            vol_info["estimated_30d"] / max(monthly_search_vol, 1)
            if vol_info
            else None
        )
        monthly_sat_txt = (
            f"{monthly_sat_val:.2f} ({monthly_sat_val * 100:.0f}%)"
            if monthly_sat_val is not None
            else "-"
        )

        # 1행: 월간 총 검색량 | 최근 30일 발행량 | 월간 발행 포화도 | 광고 경쟁정도
        r1c1, r1c2, r1c3, r1c4 = st.columns(4)
        r1c1.metric(
            "월간 총 검색량",
            f"{m['총검색량']:,}",
            f"PC {m['PC검색량']:,} / MO {m['모바일검색량']:,}",
            delta_color="off",
            border=True,
            height="stretch",
        )
        r1c2.metric(
            "최근 30일 발행량",
            vol_info["display_text"] if vol_info else "-",
            (
                f"일평균 약 {vol_info['daily_avg']:,.1f}건 · {vol_info.get('reliability_label', '')}"
                if vol_info
                else "조회 실패"
            ),
            delta_color="off",
            help=(
                "네이버 API는 날짜순 최대 1,000건까지 조회됩니다.\n"
                "• 1,000건 이하: (정확) 실제 발행량 직접 집계\n"
                "• 10~29일 표본 (추정): 신뢰도 높음 (±10~20%)\n"
                "• 1~3일 표본 (추정): 단기 변동 큼 (경쟁 규모 참고용)\n"
                "• 당일 1,000건+: (초고발행) 월 3만 건 이상 레드오션"
            ),
            border=True,
            height="stretch",
        )
        r1c3.metric(
            "월간 발행 포화도 (30일÷검색량)",
            monthly_sat_txt,
            "낮을수록 신규 진입 유리",
            delta_color="off",
            border=True,
            height="stretch",
        )
        r1c4.metric(
            "광고 경쟁정도",
            str(m["경쟁정도"]),
            "네이버 검색광고 기준",
            delta_color="off",
            border=True,
            height="stretch",
        )

        # 2행: 블로그 누적 문서수 | 누적 포화도 | 상위 10개 최신 글 비중 | 상위 10개 평균 경과일
        r2c1, r2c2, r2c3, r2c4 = st.columns(4)
        r2c1.metric(
            "블로그 누적 문서수",
            f"{m['블로그문서수']:,}",
            "전체 기간 누적",
            delta_color="off",
            border=True,
            height="stretch",
        )
        r2c2.metric(
            "포화도 (누적문서수/검색량)",
            f"{m['포화도']:.2f}",
            "누적 기준 경쟁도",
            delta_color="off",
            border=True,
            height="stretch",
        )
        r2c3.metric(
            "상위 10개 최신 글 비중 (30일 내)",
            (
                f"{fresh_info['within_30d_count']}/{fresh_info['count']} ({fresh_info['within_30d_ratio']:.0f}%)"
                if fresh_info
                else "-"
            ),
            fresh_info["freshness_grade"] if fresh_info else "조회 실패",
            delta_color="off",
            border=True,
            height="stretch",
        )
        r2c4.metric(
            "상위 10개 평균 경과일",
            f"{fresh_info['avg_age_days']:.0f}일" if fresh_info else "-",
            (
                f"중앙값 {fresh_info['median_age_days']:.0f}일 · 90일 내 {fresh_info['within_90d_ratio']:.0f}%"
                if fresh_info
                else "조회 실패"
            ),
            delta_color="off",
            border=True,
            height="stretch",
        )

        if vol_info and vol_info.get("reliability_detail"):
            st.caption(
                f"30일 발행량 신뢰도 ({vol_info.get('reliability_label', '')}): "
                f"{vol_info['reliability_detail']}"
            )

        render_ai_copy_section(
            main_keyword=analysis["keyword"],
            main_row=m,
            eval_res=eval_res,
            vol_info=vol_info,
            fresh_info=fresh_info,
            serp_info=serp_info,
            related_df=target_df,
        )

        render_top_blogs_section(
            main_keyword=analysis["keyword"],
            vol=vol_info,
            fresh=fresh_info,
        )

        render_serp_section(main_keyword=analysis["keyword"], serp=serp_info)

        render_search_trend_section(
            main_keyword=analysis["keyword"],
            related_keywords=target_df["키워드"].tolist(),
            client_id=ncp_client_id,
            client_secret=ncp_client_secret,
        )

        render_shopping_insight_section(
            default_keyword=analysis["keyword"],
            client_id=ncp_client_id,
            client_secret=ncp_client_secret,
        )

        render_autocomplete_section(
            main_keyword=analysis["keyword"],
            clean_input=clean_input,
            existing_df=target_df,
            customer_id=ad_customer_id,
            access_license=ad_access_license,
            secret_key=ad_secret_key,
        )

        with st.container(border=True):
            st.subheader(
                f"연관 키워드 분석 (상위 {len(target_df)}개)",
                icon=":material/table_chart:",
            )
            st.dataframe(
                target_df,
                hide_index=True,
                alt="연관 키워드별 검색량, 블로그 문서수, 포화도, 광고 경쟁정도 및 추천등급 표",
                column_config={
                    "PC검색량": st.column_config.NumberColumn(format="%d"),
                    "모바일검색량": st.column_config.NumberColumn(format="%d"),
                    "총검색량": st.column_config.NumberColumn(format="%d"),
                    "블로그문서수": st.column_config.NumberColumn(format="%d"),
                    "포화도": st.column_config.NumberColumn(format="%.2f"),
                },
            )

            csv_data = target_df.to_csv(index=False).encode("utf-8-sig")
            st.download_button(
                label="CSV 다운로드",
                data=csv_data,
                file_name=f"naver_keyword_{clean_input}.csv",
                mime="text/csv",
                icon=":material/download:",
            )

with tab_batch:
    st.caption(
        f"여러 키워드를 한 번에 붙여넣어 검색량·최근 30일 발행량·누적 문서수·포화도·추천등급을 비교합니다. (최대 {MAX_BATCH_KEYWORDS}개)"
    )

    with st.form("batch_search_form", border=False):
        raw_batch_text = st.text_area(
            "분석할 키워드 목록 (줄바꿈 또는 쉼표로 구분)",
            height=140,
            placeholder="세종시 맛집\n세종시 카페\n세종시 브런치\n세종시 한정식",
            key="batch_keywords_input",
        )
        bc1, bc2 = st.columns([2.2, 1], vertical_alignment="bottom")
        with bc1:
            batch_include_30d = st.toggle(
                "최근 30일 발행량 · 월간발행포화도 포함",
                value=True,
                help="켜면 각 키워드의 최근 30일 발행량과 월간발행포화도까지 함께 계산합니다. 키워드가 많고 빠른 조회만 원할 때는 끌 수 있습니다.",
                key="batch_include_30d",
            )
        with bc2:
            run_batch_btn = st.form_submit_button(
                "일괄 분석 시작",
                type="primary",
                icon=":material/playlist_play:",
                width="stretch",
            )

    if run_batch_btn:
        kw_list = parse_keyword_list(raw_batch_text, max_keywords=MAX_BATCH_KEYWORDS)
        if not kw_list:
            st.warning("분석할 키워드를 1개 이상 입력해주세요.")
        else:
            try:
                progress = st.progress(0, text=f"0/{len(kw_list)} 키워드 일괄 분석 준비 중...")

                def _on_progress(done: int, total: int, cur_kw: str) -> None:
                    progress.progress(
                        done / max(total, 1),
                        text=f"{done}/{total} '{cur_kw}' 분석 중...",
                    )

                batch_df = analyze_keywords_batch(
                    keywords=kw_list,
                    include_30d=batch_include_30d,
                    customer_id=ad_customer_id,
                    access_license=ad_access_license,
                    secret_key=ad_secret_key,
                    ncp_client_id=ncp_client_id,
                    ncp_client_secret=ncp_client_secret,
                    endpoint_url=ncp_blog_url,
                    progress_callback=_on_progress,
                )
                progress.empty()

                st.session_state["batch_analysis"] = {
                    "df": batch_df,
                    "include_30d": batch_include_30d,
                }
                st.session_state["batch_trend_df"] = None
            except Exception as exc:
                st.error(f"일괄 분석 중 오류가 발생했습니다: {exc}")

    batch_state = st.session_state.get("batch_analysis")
    if batch_state and isinstance(batch_state.get("df"), pd.DataFrame) and not batch_state["df"].empty:
        render_batch_results_section(
            batch_df=batch_state["df"],
            include_30d=batch_state["include_30d"],
            client_id=ncp_client_id,
            client_secret=ncp_client_secret,
        )

with tab_google:
    has_dfs = bool(dfs_login.strip() and dfs_password.strip())
    has_serper = bool(serper_api_key.strip())
    has_naver_ad = bool(ad_customer_id.strip() and ad_access_license.strip() and ad_secret_key.strip())

    with st.container(horizontal=True, vertical_alignment="center"):
        st.caption("활성 기능:")
        st.badge("구글 자동완성 (무료)", icon=":material/check_circle:", color="green")
        if has_dfs:
            st.badge("DataForSEO (검색량·CPC·트렌드·SERP)", icon=":material/check_circle:", color="blue")
        else:
            st.badge("DataForSEO 미연동", icon=":material/lock:", color="gray")
        if has_serper:
            st.badge("Serper.dev (SERP·TOP 10)", icon=":material/check_circle:", color="blue")
        else:
            st.badge("Serper.dev 미연동", icon=":material/lock:", color="gray")

    if not has_dfs and not has_serper:
        st.info(
            "현재 **무료 구글 자동완성** 모드로 바로 사용 가능합니다. "
            "왼쪽 사이드바의 **「구글 API 키 설정」**에 **Serper.dev**(무료 2,500회) 키를 넣으면 구글 TOP 10·도메인 분포·AI 개요·관련 질문이, "
            "**DataForSEO**(무료 $1 체험) 계정을 넣으면 구글 월간 검색량·애드센스 CPC·12개월 트렌드·연관 키워드·네이버 비교까지 모두 자동 활성화됩니다.",
            icon=":material/tips_and_updates:",
        )

    with st.form("google_search_form", border=False):
        gc1, gc2, gc3 = st.columns([2.6, 1.4, 1], vertical_alignment="bottom")
        with gc1:
            g_keyword = st.text_input(
                "구글 분석 키워드 입력",
                placeholder="예: 애드센스 승인 방법 (입력 후 Enter로 바로 분석)",
                key="google_keyword_input",
            )
        with gc2:
            serp_mode = st.selectbox(
                "구글 SERP 소스",
                options=[
                    "자동 선택 (무료 Serper 우선)",
                    "Serper.dev (무료 2,500회)",
                    "DataForSEO (AI 개요 포함 · ~$0.03)",
                    "SERP 생략 (자동완성만)",
                ],
                key="google_serp_mode",
            )
        with gc3:
            run_g_btn = st.form_submit_button(
                "구글 분석 시작",
                type="primary",
                icon=":material/search:",
                width="stretch",
            )

        g_opt1, g_opt2, g_opt3 = st.columns(3)
        with g_opt1:
            include_google_vol = st.toggle(
                "구글 검색량 · CPC 조회 (~$0.075)",
                value=has_dfs,
                disabled=not has_dfs,
                help="DataForSEO로 구글 월간 검색량, 애드센스 CPC, 12개월 트렌드를 조회합니다. 동일 키워드는 1시간 캐시되어 재과금되지 않습니다.",
                key="google_include_vol",
            )
        with g_opt2:
            include_google_related = st.toggle(
                "구글 연관 키워드 포함 (~$0.075)",
                value=False,
                disabled=not has_dfs,
                help="추가로 구글 연관 키워드와 각 CPC 표를 가져옵니다. 크레딧 절약을 위해 필요할 때만 켜세요.",
                key="google_include_related",
            )
        with g_opt3:
            include_naver_cmp = st.toggle(
                "네이버 검색량과 동시 비교 (무료)",
                value=has_naver_ad,
                disabled=not has_naver_ad,
                key="google_include_naver_cmp",
            )

    if run_g_btn and g_keyword.strip():
        kw_clean = g_keyword.strip()
        g_result: dict = {
            "keyword": kw_clean,
            "metrics": None,
            "related_df": pd.DataFrame(),
            "serp": None,
            "naver_cmp": None,
            "errors": [],
        }

        # 1. DataForSEO Search Volume / CPC / 12m Trend (1h cached)
        if has_dfs and include_google_vol:
            try:
                with st.spinner("DataForSEO 구글 월간 검색량 · CPC · 12개월 트렌드 조회 중..."):
                    g_result["metrics"] = _cached_dfs_metrics(
                        kw_clean,
                        dfs_login,
                        dfs_password,
                    )
            except Exception as exc:
                g_result["errors"].append(f"구글 검색량/CPC 조회 오류: {exc}")

        if has_dfs and include_google_related:
            try:
                with st.spinner("DataForSEO 구글 연관 키워드 조회 중..."):
                    g_result["related_df"] = _cached_dfs_related(
                        kw_clean,
                        30,
                        dfs_login,
                        dfs_password,
                    )
            except Exception as exc:
                g_result["errors"].append(f"구글 연관 키워드 조회 오류: {exc}")

        # 2. Google SERP (Prefer free Serper.dev first in auto mode to save DataForSEO credits)
        chosen_serp = None
        if serp_mode.startswith("자동 선택"):
            if has_serper:
                chosen_serp = "Serper.dev"
            elif has_dfs:
                chosen_serp = "DataForSEO"
        elif serp_mode.startswith("DataForSEO") and has_dfs:
            chosen_serp = "DataForSEO"
        elif serp_mode.startswith("Serper.dev") and has_serper:
            chosen_serp = "Serper.dev"

        if chosen_serp == "DataForSEO":
            try:
                with st.spinner("DataForSEO 구글 SERP (TOP 10 · AI 개요) 조회 중..."):
                    g_result["serp"] = _cached_dfs_serp(
                        kw_clean,
                        dfs_login,
                        dfs_password,
                    )
            except Exception as exc:
                g_result["errors"].append(f"DataForSEO SERP 오류: {exc}")
        elif chosen_serp == "Serper.dev":
            try:
                with st.spinner("Serper.dev 구글 SERP (TOP 10 · 도메인 분포) 조회 중..."):
                    g_result["serp"] = _cached_serper_serp(
                        kw_clean,
                        serper_api_key,
                    )
            except Exception as exc:
                g_result["errors"].append(f"Serper.dev SERP 오류: {exc}")

        # 3. Naver Search Volume Comparison (optional)
        if include_naver_cmp and has_naver_ad:
            try:
                with st.spinner("네이버 검색량 · 블로그 문서수 비교 조회 중..."):
                    nv_vol_df = get_keyword_volumes(
                        [kw_clean],
                        customer_id=ad_customer_id,
                        access_license=ad_access_license,
                        secret_key=ad_secret_key,
                    )
                    nv_search = int(nv_vol_df["총검색량"].iloc[0]) if not nv_vol_df.empty else 0
                    nv_pc = int(nv_vol_df["PC검색량"].iloc[0]) if not nv_vol_df.empty else 0
                    nv_mo = int(nv_vol_df["모바일검색량"].iloc[0]) if not nv_vol_df.empty else 0
                    nv_comp = str(nv_vol_df["경쟁정도"].iloc[0]) if not nv_vol_df.empty else "-"
                    nv_docs = None
                    if ncp_client_id.strip() and ncp_client_secret.strip():
                        nv_docs = get_blog_doc_count(
                            kw_clean,
                            client_id=ncp_client_id,
                            client_secret=ncp_client_secret,
                            endpoint_url=ncp_blog_url,
                        )
                    g_result["naver_cmp"] = {
                        "search_volume": nv_search,
                        "pc": nv_pc,
                        "mobile": nv_mo,
                        "competition": nv_comp,
                        "blog_docs": nv_docs,
                    }
            except Exception as exc:
                g_result["errors"].append(f"네이버 비교 조회 오류: {exc}")

        st.session_state["google_analysis"] = g_result

    g_data = st.session_state.get("google_analysis")
    if g_data:
        g_kw = g_data["keyword"]
        g_metrics = g_data["metrics"]
        g_serp = g_data["serp"]
        g_rel_df = g_data["related_df"]
        nv_cmp = g_data["naver_cmp"]

        for err_msg in g_data["errors"]:
            st.warning(err_msg)

        g_eval = evaluate_google_opportunity(
            metrics=g_metrics,
            serp=g_serp,
            naver_cmp=nv_cmp,
        )

        if g_eval:
            with st.container(border=True):
                gh_left, gh_right = st.columns([3, 1], vertical_alignment="center")
                with gh_left:
                    st.subheader(
                        f"'{g_kw}' 구글 · 애드센스 종합 판정",
                        icon=":material/stars:",
                    )
                with gh_right:
                    st.badge(
                        f"{g_eval['grade_label']} · {g_eval['score']}점",
                        icon=":material/verified:",
                        color=g_eval["badge_color"],
                    )
                st.markdown(f"**한줄 판정:** {g_eval['one_line_verdict']}")
                if g_eval["channel_tip"]:
                    st.badge(
                        g_eval["channel_tip"],
                        icon=":material/campaign:",
                        color="blue",
                    )
                if g_eval["reasons"]:
                    st.markdown("\n".join(f"- {reason}" for reason in g_eval["reasons"]))
                st.caption(f"평가 기준: {g_eval['basis_label']}")
                if g_eval.get("breakdown"):
                    with st.expander("점수 산출 기준 · 항목별 배점 보기 (15단계 S+ ~ D-)", icon=":material/rule:"):
                        st.dataframe(
                            pd.DataFrame(g_eval["breakdown"]),
                            hide_index=True,
                            alt=f"{g_kw} 구글 키워드 등급 항목별 배점 표",
                        )
                        st.caption(
                            "블랙키위 구글 등급 기준(검색량·웹문서량·SERP 상위 콘텐츠 유형)에 "
                            "글로벌 SEO 지표(AI 개요 리스크·12개월 추세)와 수익형 애드센스 CPC를 결합해 15단계(S+ ~ D-)로 산출합니다. "
                            "무료 탐색 모드(검색량·CPC 미포함)에서는 조회된 항목 비중으로 100점 환산됩니다."
                        )
        else:
            st.subheader(f"'{g_kw}' 구글 핵심 지표", icon=":material/language:")

        web_cnt = g_serp["web_results_count"] if g_serp else None
        web_cnt_txt = f"{web_cnt:,}" if web_cnt is not None else "-"
        ai_txt = (
            ("AI 개요 노출" if g_serp["has_ai_overview"] else "AI 개요 미노출")
            if g_serp
            else "SERP 키 입력 시 표시"
        )

        gm1, gm2, gm3, gm4 = st.columns(4)
        gm1.metric(
            "구글 월간 검색량",
            f"{g_metrics['search_volume']:,}" if g_metrics else "-",
            "한국(KR) 기준" if g_metrics else "DataForSEO 키 필요",
            delta_color="off",
            border=True,
            height="stretch",
        )
        gm2.metric(
            "예상 CPC (애드센스 참고)",
            f"${g_metrics['cpc_usd']:.2f}" if g_metrics else "-",
            f"약 {g_metrics['cpc_krw']:,}원 (1달러=1,400원 기준)" if g_metrics else "DataForSEO 키 필요",
            delta_color="off",
            border=True,
            height="stretch",
        )
        gm3.metric(
            "구글 광고 경쟁정도",
            g_metrics["competition"] if g_metrics else "-",
            f"경쟁지수 {g_metrics['competition_index']}/100" if g_metrics else "DataForSEO 키 필요",
            delta_color="off",
            border=True,
            height="stretch",
        )
        gm4.metric(
            "구글 웹문서 수",
            web_cnt_txt,
            ai_txt,
            delta_color="off",
            border=True,
            height="stretch",
        )

        with st.expander("AI에게 전달할 구글 분석 결과 복사하기 (Ctrl+V용)", icon=":material/content_copy:"):
            g_prompt_on = st.toggle(
                "애드센스 · 구글 SEO 전략 질문 문구 포함",
                value=True,
                key=f"g_ai_prompt_{g_kw}",
            )
            g_report_md = build_google_ai_report(
                keyword=g_kw,
                metrics=g_metrics,
                serp=g_serp,
                naver_cmp=nv_cmp,
                related_df=g_rel_df,
                eval_res=g_eval,
                include_ai_prompt=g_prompt_on,
            )
            st.caption("오른쪽 위 **복사 아이콘(📋)**을 눌러 AI 채팅창에 `Ctrl+V`로 붙여넣으세요.")
            st.code(g_report_md, language="markdown")

        # 네이버 vs 구글 동시 비교 카드
        if nv_cmp:
            with st.container(border=True):
                st.subheader("네이버 vs 구글 동시 비교", icon=":material/compare_arrows:")
                g_vol = int(g_metrics["search_volume"]) if g_metrics else 0
                nv_vol = int(nv_cmp["search_volume"])
                total_both = nv_vol + g_vol
                nv_share = round(nv_vol / total_both * 100.0, 1) if total_both > 0 else 0.0
                g_share = round(g_vol / total_both * 100.0, 1) if total_both > 0 else 0.0

                cmp_c1, cmp_c2, cmp_c3, cmp_c4 = st.columns(4)
                cmp_c1.metric(
                    "네이버 월간 검색량",
                    f"{nv_vol:,}",
                    f"PC {nv_cmp['pc']:,} / MO {nv_cmp['mobile']:,}",
                    delta_color="off",
                    border=True,
                    height="stretch",
                )
                cmp_c2.metric(
                    "구글 월간 검색량",
                    f"{g_vol:,}" if g_metrics else "-",
                    f"전체 비중 {g_share:.1f}%" if g_metrics and total_both > 0 else "DataForSEO 키 필요",
                    delta_color="off",
                    border=True,
                    height="stretch",
                )
                cmp_c3.metric(
                    "네이버 vs 구글 검색 비중",
                    f"{nv_share:.0f}% : {g_share:.0f}%" if g_metrics and total_both > 0 else "네이버 단독",
                    "구글 비중이 높을수록 애드센스 유리",
                    delta_color="off",
                    border=True,
                    height="stretch",
                )
                cmp_c4.metric(
                    "네이버 블로그 문서수",
                    f"{nv_cmp['blog_docs']:,}" if nv_cmp["blog_docs"] is not None else "-",
                    f"네이버 광고경쟁: {nv_cmp['competition']}",
                    delta_color="off",
                    border=True,
                    height="stretch",
                )

                if g_metrics:
                    cmp_chart_df = pd.DataFrame(
                        [
                            {"플랫폼": "네이버", "월간검색량": nv_vol},
                            {"플랫폼": "구글", "월간검색량": g_vol},
                        ]
                    )
                    st.bar_chart(
                        cmp_chart_df,
                        x="플랫폼",
                        y="월간검색량",
                        alt=f"{g_kw} 네이버와 구글 월간 검색량 비교 차트",
                    )

        # 12개월 검색량 트렌드 & 월별 검색 비율
        if g_metrics and not g_metrics["monthly_df"].empty:
            with st.container(border=True):
                st.subheader("구글 12개월 검색량 트렌드 & 월별 검색 비율", icon=":material/trending_up:")
                tc1, tc2 = st.columns(2)
                with tc1:
                    st.markdown("**월간 검색량 추이 (최근 12개월)**")
                    st.line_chart(
                        g_metrics["monthly_df"],
                        x="기간",
                        y="검색량",
                        x_label="연월",
                        y_label="월간 검색량",
                        alt=f"{g_kw} 구글 최근 12개월 월간 검색량 추이",
                    )
                with tc2:
                    st.markdown("**월별 검색 비율 (%) — 성수기 파악**")
                    st.bar_chart(
                        g_metrics["monthly_df"],
                        x="기간",
                        y="월별비율(%)",
                        x_label="연월",
                        y_label="연간 대비 비중 (%)",
                        alt=f"{g_kw} 구글 월별 검색 비율 차트",
                    )

        # 구글 SERP TOP 10 · 도메인/유형 분포 · AI 개요 · 관련 질문
        if g_serp:
            with st.container(border=True):
                st.subheader(
                    f"구글 검색 결과 TOP 10 · 도메인 분포 · AI 개요 ({g_serp['provider']})",
                    icon=":material/travel_explore:",
                )

                if g_serp["has_ai_overview"]:
                    st.badge(
                        "AI 개요(AI Overview) 노출 키워드 — 아래 인용 출처를 확인하세요",
                        icon=":material/auto_awesome:",
                        color="orange",
                    )
                    if g_serp["ai_overview_text"]:
                        st.caption(f"AI 개요 요약: {g_serp['ai_overview_text']}")
                    if not g_serp["ai_overview_refs_df"].empty:
                        st.markdown("**AI 개요 인용 출처 도메인**")
                        st.dataframe(
                            g_serp["ai_overview_refs_df"],
                            hide_index=True,
                            alt=f"{g_kw} 구글 AI 개요 인용 출처 도메인 표",
                            column_config={
                                "링크": st.column_config.LinkColumn("원문", display_text="열기")
                            },
                        )
                else:
                    st.badge(
                        "AI 개요 미노출 — 일반 검색 결과(블로그·웹사이트) 클릭 유리",
                        icon=":material/check_circle:",
                        color="green",
                    )

                sc1, sc2 = st.columns([1.2, 1])
                with sc1:
                    st.markdown("**상위 10개 도메인/유형별 분포**")
                    if not g_serp["domain_dist_df"].empty:
                        st.bar_chart(
                            g_serp["domain_dist_df"],
                            x="유형",
                            y="개수",
                            alt=f"{g_kw} 구글 상위 10개 결과 도메인 유형별 분포",
                        )
                    else:
                        st.caption("도메인 분포 데이터 없음")

                with sc2:
                    st.markdown("**구글 관련 질문 (People Also Ask)**")
                    if g_serp["paa_list"]:
                        st.markdown("\n".join(f"- {q}" for q in g_serp["paa_list"][:8]))
                    else:
                        st.caption("표시된 관련 질문 없음")

                    if g_serp["related_searches"]:
                        st.markdown("**구글 하단 관련 검색어**")
                        st.caption(" · ".join(g_serp["related_searches"][:10]))

                if not g_serp["organic_df"].empty:
                    st.markdown("**구글 검색 결과 TOP 10**")
                    st.dataframe(
                        g_serp["organic_df"],
                        hide_index=True,
                        alt=f"{g_kw} 구글 오가닉 검색 결과 상위 10개 표",
                        column_config={
                            "순위": st.column_config.NumberColumn(format="%d"),
                            "링크": st.column_config.LinkColumn("원문", display_text="열기"),
                        },
                    )

        # 구글 연관 키워드 표 (DataForSEO)
        if isinstance(g_rel_df, pd.DataFrame) and not g_rel_df.empty:
            with st.container(border=True):
                st.subheader(
                    f"구글 연관 키워드 · CPC 분석 (상위 {len(g_rel_df)}개)",
                    icon=":material/table_chart:",
                )
                st.dataframe(
                    g_rel_df,
                    hide_index=True,
                    alt=f"{g_kw} 구글 연관 키워드 월간 검색량 및 CPC 분석 표",
                    column_config={
                        "월간검색량": st.column_config.NumberColumn(format="%d"),
                        "CPC($)": st.column_config.NumberColumn(format="$%.2f"),
                        "예상CPC(원)": st.column_config.NumberColumn(format="%d원"),
                        "경쟁지수": st.column_config.NumberColumn(format="%d"),
                    },
                )
                g_rel_csv = g_rel_df.to_csv(index=False).encode("utf-8-sig")
                st.download_button(
                    label="구글 연관 키워드 CSV 다운로드",
                    data=g_rel_csv,
                    file_name=f"google_related_{g_kw.replace(' ', '')}.csv",
                    mime="text/csv",
                    icon=":material/download:",
                    key="g_rel_csv_dl",
                )

        # 무료 구글 자동완성 키워드 수집
        render_google_autocomplete_section(g_kw)
