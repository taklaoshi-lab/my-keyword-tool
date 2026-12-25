import hmac
import importlib
import json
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
    "services.naver_cafe_activity",
    "services.naver_serp",
    "services.google_autocomplete",
    "services.history_store",
    "services.report_formatter",
    "services.naver_batch",
    "services.keyword_analysis",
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
from services.history_store import (
    SessionHistoryStore,
    clear_blog_volume_benchmarks,
    delete_history_entry,
    export_history_json,
    get_blog_volume_benchmark_summary,
    get_history_detail,
    get_history_stats,
    import_history_json,
    list_blog_volume_benchmarks,
    list_history,
    prune_history,
    save_blog_volume_benchmark,
    save_history_entry,
)
from services.keyword_scoring import (
    classify_saturation_tier,
    evaluate_google_opportunity,
    evaluate_keyword_opportunity,
    grade_keyword_row,
)
from services.naver_ad import (
    get_keyword_volumes,
    get_related_keywords,
    sanitize_api_key_value,
    test_naver_ad_connection,
)
from services.naver_autocomplete import collect_autocomplete_keywords
from services.naver_batch import (
    MAX_BATCH_KEYWORDS,
    analyze_keywords_batch,
    parse_keyword_list,
)
from services.naver_blog_activity import (
    analyze_top_blog_freshness,
    compare_30d_blog_volumes,
    estimate_30d_blog_volume,
)
from services.naver_cafe_activity import analyze_naver_cafe_activity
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
    test_ncp_cafe_connection,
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

APP_VERSION = "2.2.0"
_APP_DIR = os.path.dirname(os.path.abspath(__file__))
ENV_PATH = os.path.join(_APP_DIR, ".env")
EDITION_CONFIG_PATH = os.path.join(_APP_DIR, "edition_config.json")
load_dotenv(ENV_PATH)


def _load_edition_config() -> dict:
    """Load optional static edition defaults (used by Lite portable builds without touching user .env)."""
    if not os.path.exists(EDITION_CONFIG_PATH):
        return {}
    try:
        with open(EDITION_CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


_EDITION_CFG = _load_edition_config()


def _get_config(key: str, default: str = "") -> str:
    """Read configuration from Streamlit Cloud secrets, then OS/.env, then edition_config.json, then default."""
    try:
        if key in st.secrets:
            val = st.secrets[key]
            if val is not None:
                return str(val).strip()
        for sec_val in st.secrets.values():
            if hasattr(sec_val, "get") and key in sec_val:
                val = sec_val[key]
                if val is not None:
                    return str(val).strip()
    except Exception:
        pass
    env_val = os.getenv(key)
    if env_val is not None and str(env_val).strip() != "":
        return str(env_val).strip()
    if key in _EDITION_CFG and _EDITION_CFG[key] is not None:
        return str(_EDITION_CFG[key]).strip()
    return default.strip()


def _is_cloud_env() -> bool:
    """Return True when running on Streamlit Community Cloud / non-Windows server."""
    return bool(os.getenv("STREAMLIT_SHARING_MODE")) or os.name != "nt"


_IS_CLOUD = _is_cloud_env()
_APP_EDITION = _get_config("APP_EDITION", "pro").lower()
_IS_LITE = _APP_EDITION in ("lite", "public", "naver_lite")
_IS_PRO = not _IS_LITE
_LITE_USE_JAN25 = _get_config("LITE_USE_JAN25", "false").lower() in ("1", "true", "yes", "on")
_IS_SHARED_WEB = _IS_LITE and _IS_CLOUD
_APP_TITLE = "네이버 키워드 분석기 (Lite)" if _IS_LITE else "나만의 키워드 분석기"

st.set_page_config(
    page_title=_APP_TITLE,
    page_icon=":material/analytics:",
    layout="wide",
    initial_sidebar_state="auto",
)

_APP_PASSWORD = _get_config("APP_PASSWORD")

if _APP_PASSWORD and not st.session_state.get("authenticated", False):
    st.title(_APP_TITLE, icon=":material/lock:")
    st.caption("지정된 사용자 전용 대시보드입니다. 안내받은 접속 비밀번호를 입력해주세요.")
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
if "session_history_store" not in st.session_state:
    st.session_state["session_history_store"] = SessionHistoryStore()


def _hist_save(**kwargs) -> int:
    if _IS_SHARED_WEB:
        return st.session_state["session_history_store"].save_entry(**kwargs)
    return save_history_entry(**kwargs)


def _hist_list(**kwargs) -> pd.DataFrame:
    if _IS_SHARED_WEB:
        return st.session_state["session_history_store"].list_entries(**kwargs)
    return list_history(**kwargs)


def _hist_detail(record_id: int) -> dict | None:
    if _IS_SHARED_WEB:
        return st.session_state["session_history_store"].get_detail(record_id)
    return get_history_detail(record_id)


def _hist_delete(record_id: int) -> None:
    if _IS_SHARED_WEB:
        st.session_state["session_history_store"].delete_entry(record_id)
        return
    delete_history_entry(record_id)


def _hist_prune(older_than_days: int = 30) -> int:
    if _IS_SHARED_WEB:
        return st.session_state["session_history_store"].prune_entries(older_than_days=older_than_days)
    return prune_history(older_than_days=older_than_days)


def _hist_stats() -> dict:
    if _IS_SHARED_WEB:
        return st.session_state["session_history_store"].get_stats()
    return get_history_stats()


def _hist_export_json() -> bytes:
    if _IS_SHARED_WEB:
        return st.session_state["session_history_store"].export_json()
    return export_history_json()


def _hist_import_json(raw_bytes: bytes) -> int:
    if _IS_SHARED_WEB:
        return st.session_state["session_history_store"].import_json(raw_bytes)
    return import_history_json(raw_bytes)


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


@st.cache_data(ttl="10m", max_entries=256, show_spinner=False)
def _cached_blog_30d_volume(
    keyword: str,
    endpoint_url: str,
    _client_id: str,
    _client_secret: str,
) -> dict:
    return estimate_30d_blog_volume(
        keyword=keyword,
        client_id=_client_id,
        client_secret=_client_secret,
        endpoint_url=endpoint_url,
    )


@st.cache_data(ttl="10m", max_entries=256, show_spinner=False)
def _cached_blog_30d_compare(
    keyword: str,
    endpoint_url: str,
    _client_id: str,
    _client_secret: str,
    mode: str = "compare",
) -> dict:
    return compare_30d_blog_volumes(
        keyword=keyword,
        client_id=_client_id,
        client_secret=_client_secret,
        endpoint_url=endpoint_url,
        mode=mode,
    )


@st.cache_data(ttl="10m", max_entries=64, show_spinner=False)
def _cached_blog_freshness(
    keyword: str,
    endpoint_url: str,
    _client_id: str,
    _client_secret: str,
) -> dict:
    return analyze_top_blog_freshness(
        keyword=keyword,
        top_n=10,
        client_id=_client_id,
        client_secret=_client_secret,
        endpoint_url=endpoint_url,
    )


@st.cache_data(ttl="10m", max_entries=64, show_spinner=False)
def _cached_blog_activity(
    keyword: str,
    endpoint_url: str,
    _client_id: str,
    _client_secret: str,
) -> tuple[dict, dict]:
    vol_info = _cached_blog_30d_volume(
        keyword=keyword,
        endpoint_url=endpoint_url,
        _client_id=_client_id,
        _client_secret=_client_secret,
    )
    fresh_info = _cached_blog_freshness(
        keyword=keyword,
        endpoint_url=endpoint_url,
        _client_id=_client_id,
        _client_secret=_client_secret,
    )
    return vol_info, fresh_info


@st.cache_data(ttl="10m", max_entries=64, show_spinner=False)
def _cached_serp_layout(keyword: str) -> dict:
    return compare_pc_mobile_serp(keyword)


@st.cache_data(ttl="10m", max_entries=64, show_spinner=False)
def _cached_cafe_activity(
    keyword: str,
    _client_id: str,
    _client_secret: str,
) -> dict:
    return analyze_naver_cafe_activity(
        keyword=keyword,
        client_id=_client_id,
        client_secret=_client_secret,
    )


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

_saved_blog_url = _get_config("NCP_BLOG_SEARCH_URL", DEFAULT_BLOG_SEARCH_URL)
if _saved_blog_url.endswith("/v1/search/blog.json"):
    _saved_blog_url = DEFAULT_BLOG_SEARCH_URL

st.session_state.setdefault("ad_customer_id", _env_ad_id)
st.session_state.setdefault("ad_access_license", _env_ad_lic)
st.session_state.setdefault("ad_secret_key", _env_ad_sec)
st.session_state.setdefault("ncp_client_id", _env_ncp_id)
st.session_state.setdefault("ncp_client_secret", _env_ncp_sec)
st.session_state.setdefault("ncp_blog_url", _saved_blog_url)

# Apply pending imported API key file BEFORE sidebar text_inputs are instantiated
_pending_key_import = st.session_state.pop("_pending_api_key_import", None)
if isinstance(_pending_key_import, dict):
    for _sk, _sv in _pending_key_import.items():
        if _sk in (
            "ad_customer_id",
            "ad_access_license",
            "ad_secret_key",
            "ncp_client_id",
            "ncp_client_secret",
            "ncp_blog_url",
        ):
            st.session_state[_sk] = str(_sv or "").strip()

_cur_ad_id = st.session_state.get("ad_customer_id", _env_ad_id)
_cur_ad_lic = st.session_state.get("ad_access_license", _env_ad_lic)
_cur_ad_sec = st.session_state.get("ad_secret_key", _env_ad_sec)
_cur_ncp_id = st.session_state.get("ncp_client_id", _env_ncp_id)
_cur_ncp_sec = st.session_state.get("ncp_client_secret", _env_ncp_sec)
_naver_keys_ready = all([_cur_ad_id, _cur_ad_lic, _cur_ad_sec, _cur_ncp_id, _cur_ncp_sec])
_dfs_ready = all([_env_dfs_login, _env_dfs_pass])
_serper_ready = bool(_env_serper_key)

with st.sidebar:
    st.header(_APP_TITLE, icon=":material/analytics:")
    st.caption(f"v{APP_VERSION} · {'Naver Lite 공유 에디션' if _IS_LITE else 'Pro 에디션'}")
    with st.container(horizontal=True):
        if _naver_keys_ready:
            st.badge("네이버 준비됨", icon=":material/check_circle:", color="green")
        else:
            st.badge("네이버 키 필요", icon=":material/warning:", color="orange")

        if _IS_PRO:
            if _dfs_ready:
                st.badge("DataForSEO", icon=":material/check_circle:", color="blue")
            elif _serper_ready:
                st.badge("Serper.dev", icon=":material/check_circle:", color="blue")
            else:
                st.badge("구글 무료모드", icon=":material/public:", color="gray")

    with st.expander("네이버 API 키 설정", icon=":material/key:", expanded=not _naver_keys_ready):
        if _IS_CLOUD:
            st.caption("본인의 네이버 API 키 5개를 입력한 뒤 아래 적용 버튼을 누르거나, 저장해 둔 키 파일(.json)로 1초 만에 불러오세요.")
        else:
            st.caption("5개 키를 입력한 뒤 아래 저장 버튼을 누르면 다음 실행부터 자동으로 불러옵니다.")

        with st.form("naver_api_keys_form", border=False):
            ad_customer_id_in = st.text_input(
                "네이버 검색광고 CUSTOMER_ID",
                autocomplete="off",
                key="ad_customer_id",
            )
            ad_access_license_in = st.text_input(
                "네이버 검색광고 ACCESS_LICENSE",
                type="password",
                autocomplete="new-password",
                key="ad_access_license",
            )
            ad_secret_key_in = st.text_input(
                "네이버 검색광고 SECRET_KEY",
                type="password",
                autocomplete="new-password",
                key="ad_secret_key",
            )

            st.caption(
                "NCP 콘솔 → `All Services > Application Services > NAVER API HUB > Application > 인증 정보`의 "
                "**Client ID**(10자리) · **Client Secret**(40자리)"
            )
            ncp_client_id_in = st.text_input(
                "NCP Client ID",
                placeholder="예: 영문/숫자 10자리",
                autocomplete="off",
                key="ncp_client_id",
            )
            ncp_client_secret_in = st.text_input(
                "NCP Client Secret",
                placeholder="예: 영문/숫자 40자리",
                type="password",
                autocomplete="new-password",
                key="ncp_client_secret",
            )

            ncp_blog_url_in = st.text_input(
                "NCP 블로그 검색 URL",
                autocomplete="off",
                key="ncp_blog_url",
            )

            save_naver_submitted = st.form_submit_button(
                "네이버 API 키 적용하기" if _IS_CLOUD else "네이버 API 키 저장하기",
                type="primary",
                icon=":material/save:",
                width="stretch",
            )

        if save_naver_submitted:
            clean_ad_id = sanitize_api_key_value(ad_customer_id_in, numeric_only=True)
            clean_ad_lic = sanitize_api_key_value(ad_access_license_in)
            clean_ad_sec = sanitize_api_key_value(ad_secret_key_in)
            clean_ncp_id = sanitize_api_key_value(ncp_client_id_in)
            clean_ncp_sec = sanitize_api_key_value(ncp_client_secret_in)
            clean_blog_url = (ncp_blog_url_in or "").strip() or DEFAULT_BLOG_SEARCH_URL

            missing_labels = []
            if not clean_ad_id:
                missing_labels.append("CUSTOMER_ID")
            if not clean_ad_lic:
                missing_labels.append("ACCESS_LICENSE")
            if not clean_ad_sec:
                missing_labels.append("SECRET_KEY")
            if not clean_ncp_id:
                missing_labels.append("NCP Client ID")
            if not clean_ncp_sec:
                missing_labels.append("NCP Client Secret")

            sanitized_changed = (
                clean_ad_id != (ad_customer_id_in or "").strip()
                or clean_ad_lic != (ad_access_license_in or "").strip()
                or clean_ad_sec != (ad_secret_key_in or "").strip()
                or clean_ncp_id != (ncp_client_id_in or "").strip()
                or clean_ncp_sec != (ncp_client_secret_in or "").strip()
            )
            if sanitized_changed:
                st.session_state["_pending_api_key_import"] = {
                    "ad_customer_id": clean_ad_id,
                    "ad_access_license": clean_ad_lic,
                    "ad_secret_key": clean_ad_sec,
                    "ncp_client_id": clean_ncp_id,
                    "ncp_client_secret": clean_ncp_sec,
                    "ncp_blog_url": clean_blog_url,
                }

            if not _IS_CLOUD:
                if not os.path.exists(ENV_PATH):
                    open(ENV_PATH, "a", encoding="utf-8").close()
                set_key(ENV_PATH, "NAVER_AD_CUSTOMER_ID", clean_ad_id)
                set_key(ENV_PATH, "NAVER_AD_ACCESS_LICENSE", clean_ad_lic)
                set_key(ENV_PATH, "NAVER_AD_SECRET_KEY", clean_ad_sec)
                set_key(ENV_PATH, "NCP_CLIENT_ID", clean_ncp_id)
                set_key(ENV_PATH, "NCP_CLIENT_SECRET", clean_ncp_sec)
                set_key(ENV_PATH, "NCP_BLOG_SEARCH_URL", clean_blog_url)
                load_dotenv(ENV_PATH, override=True)

            if missing_labels:
                st.warning(f"아직 비어 있는 항목이 있습니다: {', '.join(missing_labels)}")
            else:
                st.toast(
                    "네이버 API 키가 적용되었습니다." if _IS_CLOUD else ".env 파일에 네이버 API 키 5개가 저장되었습니다.",
                    icon=":material/check_circle:",
                )
                st.session_state["_naver_save_feedback"] = (
                    "키가 적용되었습니다! 아래에서 연결 테스트 및 키 파일(.json) 저장을 진행해 주세요."
                    if _IS_CLOUD
                    else ".env 파일에 5개 키가 모두 저장되었습니다! 아래 「API 연결 테스트」로 확인해 보세요."
                )
                st.rerun()

        _save_msg = st.session_state.pop("_naver_save_feedback", None)
        if _save_msg:
            st.success(_save_msg)

        ad_customer_id = sanitize_api_key_value(ad_customer_id_in, numeric_only=True)
        ad_access_license = sanitize_api_key_value(ad_access_license_in)
        ad_secret_key = sanitize_api_key_value(ad_secret_key_in)
        ncp_client_id = sanitize_api_key_value(ncp_client_id_in)
        ncp_client_secret = sanitize_api_key_value(ncp_client_secret_in)
        ncp_blog_url = (ncp_blog_url_in or "").strip() or DEFAULT_BLOG_SEARCH_URL

    if _IS_PRO:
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
    else:
        dfs_login = ""
        dfs_password = ""
        serper_api_key = ""

    if _IS_CLOUD:
        with st.expander("내 API 키 파일 1초 저장 · 불러오기", icon=":material/upload_file:", expanded=not _naver_keys_ready):
            st.caption(
                "웹 버전은 보안상 서버에 키를 저장하지 않습니다. "
                "아래에서 **내 기기에 키 파일(.json)을 저장**해 두면 다음 접속 시 업로드 한 번으로 1초 만에 자동 입력됩니다."
            )
            key_file_payload = json.dumps(
                {
                    "ad_customer_id": ad_customer_id.strip(),
                    "ad_access_license": ad_access_license.strip(),
                    "ad_secret_key": ad_secret_key.strip(),
                    "ncp_client_id": ncp_client_id.strip(),
                    "ncp_client_secret": ncp_client_secret.strip(),
                    "ncp_blog_url": ncp_blog_url.strip() or DEFAULT_BLOG_SEARCH_URL,
                },
                ensure_ascii=False,
                indent=2,
            ).encode("utf-8")
            st.download_button(
                label="현재 입력된 키 파일(.json) 저장",
                data=key_file_payload,
                file_name="my_naver_api_keys.json",
                mime="application/json",
                icon=":material/download:",
                width="stretch",
                key="dl_api_key_file_btn",
                disabled=not all([ad_customer_id.strip(), ad_access_license.strip(), ad_secret_key.strip(), ncp_client_id.strip(), ncp_client_secret.strip()]),
            )
            uploaded_key_file = st.file_uploader(
                "저장해 둔 키 파일(.json) 불러오기",
                type=["json"],
                key="upload_api_key_file",
            )
            if uploaded_key_file is not None:
                if st.button("키 파일 적용하기", type="primary", icon=":material/key:", width="stretch", key="apply_api_key_file_btn"):
                    try:
                        parsed_keys = json.loads(uploaded_key_file.getvalue().decode("utf-8"))
                        if not isinstance(parsed_keys, dict):
                            raise ValueError("올바른 JSON 키 파일이 아닙니다.")
                        st.session_state["_pending_api_key_import"] = parsed_keys
                        st.toast("API 키를 불러왔습니다!", icon=":material/check_circle:")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"키 파일 불러오기 오류: {exc}")
        if _IS_PRO and _naver_keys_ready:
            st.caption("클라우드 배포 모드: 영구 API 키는 `Settings > Secrets`에서 자동 로드됩니다.")
    else:
        if _IS_PRO:
            if st.button(
                "구글 API 키 저장하기 (.env)",
                icon=":material/save:",
                width="stretch",
                key="save_google_keys_btn",
            ):
                if not os.path.exists(ENV_PATH):
                    open(ENV_PATH, "a", encoding="utf-8").close()
                set_key(ENV_PATH, "DATAFORSEO_LOGIN", dfs_login.strip())
                set_key(ENV_PATH, "DATAFORSEO_PASSWORD", dfs_password.strip())
                set_key(ENV_PATH, "SERPER_API_KEY", serper_api_key.strip())
                load_dotenv(ENV_PATH, override=True)
                st.toast(".env 파일에 구글 API 키가 저장되었습니다.", icon=":material/check_circle:")
                st.success(".env 파일에 저장되었습니다.")

            with st.expander("모바일(Cloud) 영구 키 복사 (PC 전용)", icon=":material/smartphone:", expanded=False):
                st.caption(
                    "아래 버튼으로 내 PC에 저장된 키를 Streamlit Cloud용 형식으로 한 번에 복사해 "
                    "`share.streamlit.io → 내 앱 → Settings → Secrets`에 붙여넣으면 모바일에서 매번 입력하지 않아도 됩니다."
                )
                mobile_pw = st.text_input(
                    "모바일 접속 비밀번호 (선택 · 권장)",
                    value=_get_config("APP_PASSWORD"),
                    type="password",
                    placeholder="원하는 비밀번호 (비워두면 잠금 없음)",
                    autocomplete="new-password",
                    key="mobile_secrets_pw_input",
                )
                show_secrets_toml = st.toggle(
                    "복사용 Secrets 코드 표시",
                    value=False,
                    key="show_mobile_secrets_toml",
                )
                if show_secrets_toml:
                    def _toml_q(v: str) -> str:
                        return v.strip().replace("\\", "\\\\").replace('"', '\\"')

                    toml_lines = []
                    if mobile_pw.strip():
                        toml_lines.append(f'APP_PASSWORD = "{_toml_q(mobile_pw)}"')
                    else:
                        toml_lines.append('# APP_PASSWORD = "원하는_접속비밀번호"')
                    toml_lines.extend(
                        [
                            f'NAVER_AD_CUSTOMER_ID = "{_toml_q(ad_customer_id)}"',
                            f'NAVER_AD_ACCESS_LICENSE = "{_toml_q(ad_access_license)}"',
                            f'NAVER_AD_SECRET_KEY = "{_toml_q(ad_secret_key)}"',
                            f'NCP_CLIENT_ID = "{_toml_q(ncp_client_id)}"',
                            f'NCP_CLIENT_SECRET = "{_toml_q(ncp_client_secret)}"',
                            f'NCP_BLOG_SEARCH_URL = "{_toml_q(ncp_blog_url)}"',
                            f'DATAFORSEO_LOGIN = "{_toml_q(dfs_login)}"',
                            f'DATAFORSEO_PASSWORD = "{_toml_q(dfs_password)}"',
                            f'SERPER_API_KEY = "{_toml_q(serper_api_key)}"',
                        ]
                    )
                    st.caption("오른쪽 위 **복사 아이콘(📋)** 클릭 후 Streamlit Cloud `Settings → Secrets`에 `Ctrl+V` → `Save` 하세요.")
                    st.code("\n".join(toml_lines), language="toml")

    if _IS_PRO:
        with st.expander("1/25 네이버 API 변경 대응", icon=":material/compare_arrows:", expanded=False):
            blog_vol_mode_label = st.radio(
                "블로그 30일 발행량 측정 방식",
                [
                    "동시 비교 (기존 NCP + 1/25 대응)",
                    "1/25 대응 방식 단독 (웹 기간분할)",
                    "기존 NCP API 단독",
                ],
                index=0,
                key="blog_vol_engine_mode",
                help="2027-01-25 네이버 검색 API 변경(sort=date 폐지·total 200 상한)에 대비해 두 방식을 동시 측정하고 정확도를 자동 누적 집계합니다.",
            )
            _blog_mode_map = {
                "동시 비교 (기존 NCP + 1/25 대응)": "compare",
                "1/25 대응 방식 단독 (웹 기간분할)": "web_only",
                "기존 NCP API 단독": "ncp_only",
            }
            blog_vol_mode = _blog_mode_map[blog_vol_mode_label]
            st.caption(
                "동시 비교 모드에서는 조회할 때마다 **기존 NCP vs 1/25 대응 방식** 수치가 자동 저장되며, "
                "**「1/25 비교 집계」** 탭에서 구간별 정확도를 누적 확인할 수 있습니다. "
                "(1/25 이후 기존 API가 오류를 반환하면 자동으로 1/25 대응 방식으로 전환됩니다.)"
            )
    else:
        blog_vol_mode = "web_only" if _LITE_USE_JAN25 else "ncp_only"

    with st.expander("API 연결 테스트", icon=":material/network_check:", expanded=False):
        if st.button(
            "네이버 검색광고 API 테스트",
            icon=":material/query_stats:",
            width="stretch",
            key="test_naver_ad_btn",
        ):
            with st.spinner("네이버 검색광고 API 연결 확인 중..."):
                ad_diag = test_naver_ad_connection(
                    customer_id=ad_customer_id,
                    access_license=ad_access_license,
                    secret_key=ad_secret_key,
                )
            if ad_diag["ok"]:
                st.success(ad_diag["message"])
            else:
                st.error(ad_diag["message"])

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
            "NCP 카페글 API 테스트",
            icon=":material/forum:",
            width="stretch",
            key="test_ncp_cafe_btn",
        ):
            with st.spinner("NCP 카페글 검색 API 활성화 여부 확인 중..."):
                c_diag = test_ncp_cafe_connection(
                    client_id=ncp_client_id,
                    client_secret=ncp_client_secret,
                )
            if c_diag["ok"]:
                st.success(c_diag["message"])
            else:
                st.warning(c_diag["message"])

        if _IS_PRO:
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
    cafe_info: dict | None = None,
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
            cafe_info=cafe_info,
            include_ai_prompt=include_prompt,
        )

        st.code(report_text, language="markdown")


def render_blog_cafe_comparison_card(
    main_keyword: str,
    monthly_search_vol: int | None,
    vol_info: dict | None,
    cafe_info: dict | None,
) -> None:
    """Render BlackKiwi-style Blog vs Cafe vs Total monthly publishing volume and saturation index."""
    if not vol_info and not cafe_info:
        return

    b_30d = int(vol_info["estimated_30d"]) if vol_info else 0
    c_30d = int(cafe_info["estimated_30d"]) if cafe_info else 0
    total_30d = b_30d + c_30d
    can_calc_sat = monthly_search_vol is not None and monthly_search_vol > 0
    denom = monthly_search_vol if can_calc_sat else 1

    b_sat_pct = (b_30d / denom * 100.0) if can_calc_sat else None
    c_sat_pct = (c_30d / denom * 100.0) if can_calc_sat else None
    t_sat_pct = (total_30d / denom * 100.0) if can_calc_sat else None

    b_tier = classify_saturation_tier(b_sat_pct)[0] if b_sat_pct is not None else "보류 (검색량 미확인)"
    c_tier = classify_saturation_tier(c_sat_pct)[0] if c_sat_pct is not None else "보류 (검색량 미확인)"
    t_tier = classify_saturation_tier(t_sat_pct)[0] if t_sat_pct is not None else "보류 (검색량 미확인)"

    col_left, col_right = st.columns(2)
    with col_left:
        with st.container(border=True):
            st.markdown("**:material/edit_note: 월간 콘텐츠 발행량 (최근 30일 · 블로그 + 카페)**")
            v1, v2, v3 = st.columns(3)
            v1.metric(
                "블로그",
                f"{b_30d:,}건" if vol_info else "-",
                vol_info.get("reliability_label", "") if vol_info else "조회 실패",
                delta_color="off",
                border=True,
                height="stretch",
            )
            v2.metric(
                "네이버 카페",
                f"{c_30d:,}건" if cafe_info else "-",
                cafe_info.get("reliability_label", "") if cafe_info else "조회 실패",
                delta_color="off",
                border=True,
                height="stretch",
            )
            v3.metric(
                "전체 합계",
                f"{total_30d:,}건",
                f"블로그 {round(b_30d / max(total_30d, 1) * 100)}% · 카페 {round(c_30d / max(total_30d, 1) * 100)}%"
                if total_30d > 0
                else "발행량 0건",
                delta_color="off",
                border=True,
                height="stretch",
            )
            if cafe_info:
                extra_docs = (
                    f" · 카페 누적 문서수 {int(cafe_info['total_docs']):,}건"
                    if cafe_info.get("total_docs") is not None
                    else ""
                )
                st.caption(
                    f"카페 30일 집계 (네이버 검색 노출 기준): {cafe_info['display_text']} "
                    f"(일평균 약 {cafe_info['daily_avg']:,.1f}건{extra_docs}) — "
                    f"{cafe_info['reliability_detail']} "
                    "(중고거래 대량 매물·비공개 카페글은 네이버 검색에서 제외되어 블랙키위와 차이가 날 수 있습니다.)"
                )

    with col_right:
        with st.container(border=True):
            st.markdown("**:material/pie_chart: 콘텐츠 포화 지수 (월간 발행량 ÷ 검색량)**")
            s1, s2, s3 = st.columns(3)
            s1.metric(
                "블로그 포화도",
                f"{b_sat_pct:.2f}%" if (vol_info and b_sat_pct is not None) else ("보류" if vol_info else "-"),
                b_tier if vol_info else "-",
                delta_color="off",
                border=True,
                height="stretch",
            )
            s2.metric(
                "카페 포화도",
                f"{c_sat_pct:.2f}%" if (cafe_info and c_sat_pct is not None) else ("보류" if cafe_info else "-"),
                c_tier if cafe_info else "-",
                delta_color="off",
                border=True,
                height="stretch",
            )
            s3.metric(
                "전체 포화도",
                f"{t_sat_pct:.2f}%" if t_sat_pct is not None else "보류",
                t_tier,
                delta_color="off",
                border=True,
                height="stretch",
            )
            st.caption(
                "블랙키위 기준: 5% 미만 매우 낮음 · 5~10% 낮음 · 10~30% 보통 · 30~50% 높음 · 50%+ 매우 높음"
            )


@st.fragment
def render_top_blogs_section(
    main_keyword: str,
    vol: dict | None,
    fresh: dict | None,
    cafe: dict | None = None,
) -> None:
    has_blog = bool(fresh and not fresh["top_df"].empty)
    has_cafe = bool(cafe and not cafe["top_df"].empty)
    if not has_blog and not has_cafe:
        return
    with st.container(border=True):
        st.subheader("상위 노출 콘텐츠 TOP 10 (블로그 · 카페)", icon=":material/article:")
        tab_top_blog, tab_top_cafe = st.tabs(
            [
                ":material/article: 블로그 TOP 10 (정확도순)",
                ":material/forum: 네이버 카페 TOP 10 (최근 30일)",
            ]
        )
        with tab_top_blog:
            if has_blog and fresh is not None:
                if vol:
                    rel_detail = vol.get("reliability_detail") or ""
                    st.caption(
                        f"블로그 30일 발행량 신뢰도: **{vol.get('reliability_label', '')}** — "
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
            else:
                st.caption("상위 노출 블로그 데이터가 없습니다.")

        with tab_top_cafe:
            if has_cafe and cafe is not None:
                st.caption(
                    f"카페 30일 발행량: **{cafe.get('display_text', '-')}** "
                    f"({cafe.get('reliability_label', '')}) — {cafe.get('reliability_detail', '')}"
                )
                st.dataframe(
                    cafe["top_df"],
                    hide_index=True,
                    alt=f"{main_keyword} 네이버 카페 최근 30일 상위 10개 게시글 표",
                    column_config={
                        "순위": st.column_config.NumberColumn(format="%d"),
                        "링크": st.column_config.LinkColumn("원문", display_text="열기"),
                    },
                )
            else:
                st.caption("최근 30일 내 검색된 네이버 카페글이 없습니다.")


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
    search_num = pd.to_numeric(batch_df["총검색량"], errors="coerce")
    valid_df = batch_df[search_num.notna() & (search_num > 0)]
    missing_cnt = int(search_num.isna().sum())

    b1, b2, b3, b4 = st.columns(4)
    b1.metric(
        "분석 완료 키워드",
        f"{len(batch_df)}개",
        f"확인 {len(valid_df)}개 · 미확인/오류 {missing_cnt}개" if missing_cnt > 0 else f"검색량 확인 {len(valid_df)}개",
        delta_color="off",
        border=True,
        height="stretch",
    )

    if not valid_df.empty:
        v_search = pd.to_numeric(valid_df["총검색량"], errors="coerce")
        top_search_row = valid_df.loc[v_search.idxmax()]
        b2.metric(
            "최다 검색 키워드",
            str(top_search_row["키워드"]),
            f"월 {int(top_search_row['총검색량']):,}회",
            delta_color="off",
            border=True,
            height="stretch",
        )
    else:
        b2.metric("최다 검색 키워드", "-", "확인된 검색량 없음", delta_color="off", border=True, height="stretch")

    if include_30d and "월간발행포화도" in valid_df.columns:
        m_sat_num = pd.to_numeric(valid_df["월간발행포화도"], errors="coerce").dropna()
        if not m_sat_num.empty:
            best_30d_row = valid_df.loc[m_sat_num.idxmin()]
            b3.metric(
                "최저 월간발행포화도",
                str(best_30d_row["키워드"]),
                f"포화도 {float(best_30d_row['월간발행포화도']):.2f} (30일 {int(best_30d_row['최근30일발행량']):,}건)",
                delta_color="off",
                border=True,
                height="stretch",
            )
        else:
            b3.metric("최저 월간발행포화도", "-", "계산 가능 항목 없음", delta_color="off", border=True, height="stretch")
    else:
        valid_means = search_num.dropna()
        avg_search = int(round(valid_means.mean())) if not valid_means.empty else 0
        b3.metric(
            "평균 월간 검색량",
            f"{avg_search:,}",
            "조회 성공 키워드 평균",
            delta_color="off",
            border=True,
            height="stretch",
        )

    cum_sat_num = pd.to_numeric(valid_df["누적포화도"], errors="coerce").dropna() if not valid_df.empty else pd.Series(dtype=float)
    if not cum_sat_num.empty:
        best_cum_row = valid_df.loc[cum_sat_num.idxmin()]
        b4.metric(
            "최저 누적포화도 (블루오션)",
            str(best_cum_row["키워드"]),
            f"누적 포화도 {float(best_cum_row['누적포화도']):.2f}",
            delta_color="off",
            border=True,
            height="stretch",
        )
    else:
        b4.metric("최저 누적포화도 (블루오션)", "-", "계산 가능 항목 없음", delta_color="off", border=True, height="stretch")

    with st.container(border=True):
        st.subheader("다중 키워드 비교 표 (1차 후보 선별 · 간이등급)", icon=":material/table_chart:")
        st.caption(
            "이 표의 **간이등급**은 검색량·블로그 문서수·30일 발행량 기준의 1차 후보 선별 등급입니다. "
            "최종 공략 키워드는 유망 후보를 **「네이버 키워드 분석」** 탭에서 종합 판정(카페·최신성·모바일 배치 반영)으로 최종 확인하세요. "
            "`검색량상태`가 **미확인·API오류**인 행은 수요가 0이 아니라 조회 불가 상태이므로 빈 값(`-`)으로 표시됩니다."
        )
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
            sorted_df = sorted_df.sort_values("총검색량", ascending=False, na_position="last")
        elif sort_by == "월간발행포화도 낮은순" and "월간발행포화도" in sorted_df.columns:
            sorted_df = sorted_df.sort_values(["월간발행포화도", "총검색량"], ascending=[True, False], na_position="last")
        elif sort_by == "누적포화도 낮은순":
            sorted_df = sorted_df.sort_values(["누적포화도", "총검색량"], ascending=[True, False], na_position="last")
        else:
            sorted_df = sorted_df.sort_values("입력순서", ascending=True, na_position="last")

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
            alt="다중 키워드 검색량, 검색량상태, 최근 30일 발행량, 블로그 누적 문서수, 포화도 및 간이등급 비교 표",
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
            bc_fmt, bc_prm = st.columns([1.6, 1.4], vertical_alignment="bottom")
            with bc_fmt:
                batch_copy_fmt = (
                    st.segmented_control(
                        "복사 형식",
                        ["마크다운 표 (전체)", "JSON 데이터 (전체)"],
                        default="마크다운 표 (전체)",
                        key="batch_ai_copy_fmt",
                    )
                    or "마크다운 표 (전체)"
                )
            with bc_prm:
                batch_prompt_on = st.toggle(
                    "AI TOP 3 추천 질문 문구 포함",
                    value=True,
                    disabled=batch_copy_fmt != "마크다운 표 (전체)",
                    key="batch_ai_prompt_toggle",
                )
            if batch_copy_fmt == "JSON 데이터 (전체)":
                cols_json = [c for c in sorted_df.columns if c != "입력순서"]
                batch_json = sorted_df[cols_json].to_json(orient="records", force_ascii=False, indent=2)
                st.caption(f"총 **{len(sorted_df)}개 전체** JSON 데이터입니다. 자동화·AI 전달용으로 복사하세요.")
                st.code(batch_json, language="json")
            else:
                batch_report = build_batch_ai_report(
                    sorted_df,
                    include_ai_prompt=batch_prompt_on,
                    max_rows=None,
                )
                st.caption(f"총 **{len(sorted_df)}개 전체** 마크다운 리포트입니다. 오른쪽 위 **복사 아이콘(📋)**을 눌러 붙여넣으세요.")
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
st.title(
    "네이버 키워드 분석기" if _IS_LITE else "키워드 분석 대시보드",
    icon=":material/analytics:",
)

if _IS_PRO:
    tab_naver, tab_batch, tab_google, tab_history, tab_bench = st.tabs(
        [
            ":material/search: 네이버 키워드 분석",
            ":material/playlist_play: 다중 키워드 일괄 분석",
            ":material/language: 구글 키워드 분석 · 비교",
            ":material/history: 조사 기록 · 로그",
            ":material/compare_arrows: 1/25 비교 집계",
        ]
    )
else:
    tab_naver, tab_batch, tab_history = st.tabs(
        [
            ":material/search: 네이버 키워드 분석",
            ":material/playlist_play: 다중 키워드 일괄 분석",
            ":material/history: 조사 기록 · 로그",
        ]
    )
    tab_google = None
    tab_bench = None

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
                "연관 조회 개수",
                min_value=5,
                max_value=50,
                value=15,
                step=5,
                help="상위 N개 연관 키워드의 최근 30일 월간 블로그 발행량, 월간발행포화도, 누적 문서수, 누적포화도 및 간이등급을 조회합니다. 개수가 클수록 조회 시간이 조금 더 걸립니다.",
                key="naver_top_n",
            )
        with col3:
            run_btn = st.form_submit_button(
                "분석 시작",
                type="primary",
                icon=":material/search:",
                width="stretch",
            )
        prioritize_longtail = st.toggle(
            "입력어 포함 세부 키워드 우선 조회 (블랙키위 방식)",
            value=True,
            help="켜면 '구찌 지갑 여성·남성·수선'처럼 입력한 키워드가 포함된 세부 롱테일 키워드의 문서수를 우선 조회합니다. 끄면 광범위 연관 키워드(검색량순)를 조회합니다.",
            key="naver_prioritize_longtail",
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
                input_tokens = [tok.lower() for tok in keyword.strip().split() if tok.strip()]
                norm_series = df["키워드"].astype(str).str.replace(" ", "", regex=False).str.lower()
                exact_mask = norm_series == clean_input.lower()
                contains_mask = norm_series.apply(
                    lambda s: all(tok in s for tok in input_tokens) if input_tokens else False
                )

                all_related_df = df.copy()
                all_related_df["세부포함"] = contains_mask

                exact_df = df[exact_mask].head(1).copy()
                rem_needed = max(int(top_n) - 1, 0)
                if prioritize_longtail:
                    lt_df = df[(~exact_mask) & contains_mask].head(rem_needed).copy()
                    if len(lt_df) < rem_needed:
                        fill_df = df[(~exact_mask) & (~contains_mask)].head(rem_needed - len(lt_df)).copy()
                        other_df = pd.concat([lt_df, fill_df], ignore_index=True)
                    else:
                        other_df = lt_df
                else:
                    other_df = df[~exact_mask].head(rem_needed).copy()

                if exact_df.empty:
                    exact_df = pd.DataFrame(
                        [
                            {
                                "키워드": clean_input,
                                "PC검색량": 0,
                                "모바일검색량": 0,
                                "총검색량": 0,
                                "검색량상태": "미확인",
                                "경쟁정도": "-",
                            }
                        ]
                    )

                target_df = pd.concat([exact_df, other_df], ignore_index=True)
                doc_counts: list[int | None] = []
                est_30d_list: list[int | None] = []
                web_30d_list: list[int | None] = []
                diff_pct_list: list[float | None] = []
                monthly_sats: list[float | None] = []
                cum_sats: list[float | None] = []
                vol_methods: list[str] = []
                vol_rels: list[str] = []
                grades: list[str] = []
                main_vol_bundle: dict | None = None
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
                progress = st.progress(0, text="연관 키워드 월간 블로그 발행량(기존+1/25대응) · 문서수 수집 중...")

                total_rows = len(target_df)
                for idx, row in target_df.iterrows():
                    kw = str(row["키워드"])
                    query_kw = keyword.strip() if idx == 0 else kw
                    progress.progress(
                        idx / max(total_rows, 1),
                        text=f"월간 블로그 발행량 · 문서수 수집 중... ({idx + 1}/{total_rows} · {query_kw})",
                    )

                    # 1) 누적 블로그 문서수 (1회 자동 재시도)
                    doc_cnt: int | None = None
                    for attempt in range(2):
                        try:
                            doc_cnt = get_blog_doc_count(
                                query_kw,
                                client_id=ncp_client_id,
                                client_secret=ncp_client_secret,
                                endpoint_url=ncp_blog_url,
                            )
                            break
                        except Exception:
                            if attempt == 0:
                                time.sleep(0.25)

                    # 2) 최근 30일 월간 블로그 발행량 (기존 NCP + 1/25 대응 동시 비교 또는 선택 모드)
                    vol_bundle: dict | None = None
                    for attempt in range(2):
                        try:
                            vol_bundle = _cached_blog_30d_compare(
                                query_kw,
                                ncp_blog_url,
                                ncp_client_id,
                                ncp_client_secret,
                                blog_vol_mode,
                            )
                            break
                        except Exception:
                            if attempt == 0:
                                time.sleep(0.25)

                    if idx == 0:
                        main_vol_bundle = vol_bundle

                    vol_30d = vol_bundle.get("primary") if vol_bundle else None
                    cmp_info = vol_bundle.get("comparison") if vol_bundle else None
                    if cmp_info and blog_vol_mode == "compare":
                        try:
                            save_blog_volume_benchmark(
                                cmp_info,
                                source_context="detail" if idx == 0 else "related",
                                ncp_reliability=(vol_bundle.get("ncp") or {}).get("reliability_label"),
                                web_reliability=(vol_bundle.get("web") or {}).get("reliability_label"),
                                ncp_error=vol_bundle.get("ncp_error"),
                                web_error=vol_bundle.get("web_error"),
                            )
                        except Exception:
                            pass

                    if doc_cnt is None and vol_30d is not None and vol_30d.get("total_docs") is not None:
                        doc_cnt = int(vol_30d["total_docs"])

                    search_st = str(row.get("검색량상태", "정상"))
                    is_unconfirmed = (
                        search_st in ("미확인", "not_found", "api_error")
                        or search_st.startswith("API오류")
                        or pd.isna(row.get("총검색량"))
                    )
                    total_search = None if is_unconfirmed else int(row["총검색량"])

                    if vol_30d is not None:
                        est_30d_val = int(vol_30d["estimated_30d"])
                        vol_methods.append(method_label_map.get(vol_30d.get("method", ""), "-"))
                        vol_rels.append(str(vol_30d.get("reliability_label") or "-"))
                    else:
                        est_30d_val = None
                        vol_methods.append("API오류")
                        vol_rels.append("조회 실패")

                    web_30d_list.append(cmp_info.get("web_30d") if cmp_info else None)
                    diff_pct_list.append(cmp_info.get("diff_pct") if cmp_info else None)

                    m_sat = (
                        round(est_30d_val / max(total_search, 1), 2)
                        if (est_30d_val is not None and total_search is not None and total_search > 0)
                        else None
                    )
                    c_sat = (
                        round(doc_cnt / max(total_search, 1), 2)
                        if (doc_cnt is not None and total_search is not None and total_search > 0)
                        else None
                    )

                    doc_counts.append(doc_cnt)
                    est_30d_list.append(est_30d_val)
                    monthly_sats.append(m_sat)
                    cum_sats.append(c_sat)
                    grades.append(
                        grade_keyword_row(
                            total_search,
                            doc_cnt,
                            est_30d=est_30d_val,
                            ad_competition=str(row.get("경쟁정도", "")),
                            search_status=search_st,
                        )
                    )
                    time.sleep(0.06)
                    progress.progress((idx + 1) / max(total_rows, 1))

                progress.empty()

                target_df["최근30일발행량"] = est_30d_list
                if blog_vol_mode == "compare":
                    target_df["1/25대응_30일발행량"] = web_30d_list
                    target_df["방식차이(%)"] = diff_pct_list
                target_df["월간발행포화도"] = monthly_sats
                target_df["블로그문서수"] = doc_counts
                target_df["누적포화도"] = cum_sats
                target_df["간이등급"] = grades
                target_df["발행량구분"] = vol_methods
                target_df["발행량신뢰도"] = vol_rels

                preferred_cols = [
                    "키워드",
                    "PC검색량",
                    "모바일검색량",
                    "총검색량",
                    "최근30일발행량",
                    "1/25대응_30일발행량",
                    "방식차이(%)",
                    "월간발행포화도",
                    "블로그문서수",
                    "누적포화도",
                    "간이등급",
                    "경쟁정도",
                    "발행량구분",
                    "발행량신뢰도",
                    "검색량상태",
                ]
                ordered_cols = [c for c in preferred_cols if c in target_df.columns] + [
                    c for c in target_df.columns if c not in preferred_cols and c != "검색량상태코드"
                ]
                target_df = target_df[ordered_cols]

                main_row_dict = target_df.iloc[0].to_dict()
                main_row_dict["포화도"] = main_row_dict.get("누적포화도")

                payload = {
                    "keyword": keyword.strip(),
                    "clean_input": clean_input,
                    "main_row": main_row_dict,
                    "main_vol_bundle": main_vol_bundle,
                    "target_df": target_df,
                    "all_related_df": all_related_df,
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
        cafe_info: dict | None = None
        serp_info: dict | None = None

        restored_at = analysis.get("restored_at")
        if restored_at:
            rc1, rc2 = st.columns([3.2, 1], vertical_alignment="center")
            with rc1:
                st.info(
                    f"**{restored_at}** 에 저장된 조사 기록을 보고 있습니다. (API 재호출 없음)",
                    icon=":material/history:",
                )
            with rc2:
                if st.button(
                    "최신 데이터로 다시 조회",
                    icon=":material/refresh:",
                    width="stretch",
                    key=f"refresh_restored_naver_{clean_input}",
                ):
                    analysis.pop("restored_at", None)
                    analysis.pop("restored_vol_info", None)
                    analysis.pop("restored_fresh_info", None)
                    analysis.pop("restored_cafe_info", None)
                    analysis.pop("restored_serp_info", None)
                    analysis["history_saved"] = False
                    st.rerun()

            vol_info = analysis.get("restored_vol_info")
            fresh_info = analysis.get("restored_fresh_info")
            cafe_info = analysis.get("restored_cafe_info")
            serp_info = analysis.get("restored_serp_info")
        else:
            vol_bundle = analysis.get("main_vol_bundle")
            try:
                with st.spinner("최근 30일 블로그 발행량 및 상위 노출 최신성 조회 중..."):
                    if vol_bundle is None:
                        vol_bundle = _cached_blog_30d_compare(
                            analysis["keyword"],
                            ncp_blog_url,
                            ncp_client_id,
                            ncp_client_secret,
                            blog_vol_mode,
                        )
                        analysis["main_vol_bundle"] = vol_bundle
                    vol_info = vol_bundle.get("primary") if vol_bundle else None
                    fresh_info = _cached_blog_freshness(
                        analysis["keyword"],
                        ncp_blog_url,
                        ncp_client_id,
                        ncp_client_secret,
                    )
            except Exception as exc:
                st.warning(f"최근 30일 블로그 발행량·최신성 조회 중 오류가 발생했습니다: {exc}")

            try:
                with st.spinner("최근 30일 네이버 카페 발행량 및 상위 카페글 조회 중..."):
                    cafe_info = _cached_cafe_activity(
                        analysis["keyword"],
                        ncp_client_id,
                        ncp_client_secret,
                    )
            except Exception:
                cafe_info = None

            try:
                with st.spinner("PC · 모바일 통합검색 섹션 배치 분석 중..."):
                    serp_info = _cached_serp_layout(analysis["keyword"])
            except Exception:
                serp_info = None

        m_search_status = str(m.get("검색량상태", "정상"))
        is_search_missing = m_search_status in ("미확인", "not_found", "api_error") or m_search_status.startswith("API오류")
        monthly_search_vol = None if is_search_missing else int(m["총검색량"])
        raw_doc_cnt = m.get("블로그문서수")
        main_doc_count = None if (raw_doc_cnt is None or pd.isna(raw_doc_cnt)) else int(raw_doc_cnt)
        eval_res = evaluate_keyword_opportunity(
            monthly_search=monthly_search_vol,
            doc_count=main_doc_count,
            vol_info=vol_info,
            fresh_info=fresh_info,
            serp_info=serp_info,
            cafe_info=cafe_info,
            ad_competition=str(m.get("경쟁정도", "")),
            search_status=m_search_status,
        )

        # Auto-save freshly executed Naver analysis to permanent SQLite history (once per run)
        if not analysis.get("history_saved"):
            try:
                b30 = int(vol_info["estimated_30d"]) if vol_info else None
                c30 = int(cafe_info["estimated_30d"]) if cafe_info else None
                comb_30 = (b30 or 0) + (c30 or 0)
                sat_pct_val = (
                    round(comb_30 / max(monthly_search_vol, 1) * 100.0, 2)
                    if (monthly_search_vol is not None and monthly_search_vol > 0 and (b30 is not None or c30 is not None))
                    else None
                )
                _hist_save(
                    mode="naver",
                    keyword=analysis["keyword"],
                    monthly_search=monthly_search_vol,
                    blog_30d=b30,
                    cafe_30d=c30,
                    doc_count=main_doc_count,
                    saturation_pct=sat_pct_val,
                    grade=str(eval_res.get("grade_label", "-")),
                    score=eval_res.get("score"),
                    verdict=str(eval_res.get("one_line_verdict", "")),
                    payload={
                        "keyword": analysis["keyword"],
                        "clean_input": clean_input,
                        "main_row": m,
                        "target_df": target_df,
                        "all_related_df": analysis.get("all_related_df"),
                        "vol_info": vol_info,
                        "fresh_info": fresh_info,
                        "cafe_info": cafe_info,
                        "serp_info": serp_info,
                        "eval_res": eval_res,
                    },
                )
                analysis["history_saved"] = True
            except Exception:
                pass

        if str(m.get("검색량상태", "정상")) == "미확인":
            st.warning(
                "네이버 검색광고 API에서 이 키워드의 검색량 데이터가 반환되지 않았습니다 (**검색량 상태: 미확인**). "
                "실제 검색 수요가 0인 것이 아니라 API 미등록/신조어일 수 있으니, 아래 자동완성·연관 키워드와 블로그/카페 발행량을 함께 참고하세요.",
                icon=":material/help:",
            )
        elif "10회 미만" in str(m.get("검색량상태", "")):
            st.info(
                "네이버 검색광고 API가 `< 10`으로 반환한 구간이 포함되어 **10회 미만(추정치 5)** 으로 표시됩니다.",
                icon=":material/info:",
            )

        # 종합 공략 판정 배너
        with st.container(border=True):
            h_left, h_right = st.columns([3, 1], vertical_alignment="center")
            with h_left:
                st.subheader(f"'{analysis['keyword']}' 핵심 지표 및 종합 판정", icon=":material/stars:")
            with h_right:
                score_txt = f" · {eval_res['score']}점" if eval_res.get("score") is not None else ""
                st.badge(
                    f"{eval_res['grade_label']}{score_txt}",
                    icon=":material/verified:",
                    color=eval_res["badge_color"],
                )
            if eval_res.get("one_line_verdict"):
                st.markdown(f"**한줄 판정:** {eval_res['one_line_verdict']}")
            if eval_res["reasons"]:
                st.markdown("\n".join(f"- {reason}" for reason in eval_res["reasons"]))
            dq_warnings = (eval_res.get("data_quality") or {}).get("warnings") or []
            high_med_warns = [w for w in dq_warnings if w.get("severity") in ("high", "medium")]
            if high_med_warns:
                st.warning(
                    "**데이터 품질 주의:** " + " / ".join(f"[{w['code']}] {w['message']}" for w in high_med_warns),
                    icon=":material/report_problem:",
                )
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
            if (vol_info and monthly_search_vol is not None and monthly_search_vol > 0)
            else None
        )
        monthly_sat_txt = (
            f"{monthly_sat_val:.2f} ({monthly_sat_val * 100:.0f}%)"
            if monthly_sat_val is not None
            else ("보류 (미확인)" if is_search_missing else "-")
        )

        # 1행: 월간 총 검색량 | 최근 30일 발행량 | 월간 발행 포화도 | 광고 경쟁정도
        r1c1, r1c2, r1c3, r1c4 = st.columns(4)
        r1c1.metric(
            "월간 총 검색량",
            "미확인" if is_search_missing else f"{m['총검색량']:,}",
            "API 미등록/조회불가" if is_search_missing else f"PC {m['PC검색량']:,} / MO {m['모바일검색량']:,}",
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
        cafe_total_docs = cafe_info.get("total_docs") if cafe_info else None
        r2c1, r2c2, r2c3, r2c4 = st.columns(4)
        r2c1.metric(
            "블로그 누적 문서수",
            f"{main_doc_count:,}" if main_doc_count is not None else "조회 실패",
            (
                f"카페 누적 {int(cafe_total_docs):,}건"
                if cafe_total_docs is not None
                else "전체 기간 누적"
            ),
            delta_color="off",
            border=True,
            height="stretch",
        )
        cum_sat_raw = m.get("누적포화도", m.get("포화도"))
        cum_sat_missing = is_search_missing or cum_sat_raw is None or pd.isna(cum_sat_raw)
        r2c2.metric(
            "포화도 (누적문서수/검색량)",
            "보류 (미확인)" if cum_sat_missing else f"{float(cum_sat_raw):.2f}",
            "검색량 미확인으로 보류" if cum_sat_missing else "누적 기준 경쟁도",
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

        active_bundle = analysis.get("main_vol_bundle")
        if _IS_PRO and active_bundle and isinstance(active_bundle.get("comparison"), dict):
            cmp_d = active_bundle["comparison"]
            if cmp_d.get("ncp_30d") is not None or cmp_d.get("web_30d") is not None:
                with st.container(border=True):
                    st.markdown("**:material/compare_arrows: 1/25 네이버 API 변경 대비 동시 비교 (기존 NCP vs 1/25 대응 방식)**")
                    cc1, cc2, cc3 = st.columns(3)
                    ncp_v_txt = f"{cmp_d['ncp_30d']:,}건" if cmp_d.get("ncp_30d") is not None else "오류/미조회"
                    web_v_txt = f"{cmp_d['web_30d']:,}건" if cmp_d.get("web_30d") is not None else "오류/미조회"
                    ncp_sub = (active_bundle.get("ncp") or {}).get("reliability_label") or (active_bundle.get("ncp_error") or "-")[:35]
                    web_sub = (active_bundle.get("web") or {}).get("reliability_label") or (active_bundle.get("web_error") or "-")[:35]
                    cc1.metric("기존 NCP 공식 API (~1/25)", ncp_v_txt, ncp_sub, delta_color="off")
                    cc2.metric("신규 1/25 대응 방식 (웹 기간분할)", web_v_txt, web_sub, delta_color="off")
                    if cmp_d.get("diff_abs") is not None and cmp_d.get("diff_pct") is not None:
                        diff_txt = f"{cmp_d['diff_abs']:+,}건 ({cmp_d['diff_pct']:+.1f}%)"
                    else:
                        diff_txt = "-"
                    cc3.metric("두 방식 차이", diff_txt, cmp_d.get("status_note") or "-", delta_color="off")
                    st.caption(
                        "비교 결과는 SQLite에 자동 누적되며, 상단 **「1/25 비교 집계」** 탭에서 전체·구간별 오차율 통계를 확인할 수 있습니다."
                    )

        render_blog_cafe_comparison_card(
            main_keyword=analysis["keyword"],
            monthly_search_vol=monthly_search_vol,
            vol_info=vol_info,
            cafe_info=cafe_info,
        )

        render_ai_copy_section(
            main_keyword=analysis["keyword"],
            main_row=m,
            eval_res=eval_res,
            vol_info=vol_info,
            fresh_info=fresh_info,
            serp_info=serp_info,
            related_df=target_df,
            cafe_info=cafe_info,
        )

        render_top_blogs_section(
            main_keyword=analysis["keyword"],
            vol=vol_info,
            fresh=fresh_info,
            cafe=cafe_info,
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
            all_rel_df = analysis.get("all_related_df")
            st.subheader(
                f"연관 키워드 분석 (월간 발행량 · 문서수 분석 {len(target_df)}개)",
                icon=":material/table_chart:",
            )
            st.caption(
                "상위 연관 키워드의 **최근 30일 월간 블로그 발행량 · 월간발행포화도 · 누적 문서수 · 누적포화도**를 모두 반영해 간이등급을 산출합니다."
            )
            rel_view = (
                st.segmented_control(
                    "연관 키워드 보기 방식",
                    [
                        "월간발행량 · 문서수 분석 표 (상위 N개)",
                        "입력어 포함 세부 키워드만",
                        "광범위 연관 키워드 전체",
                    ],
                    default="월간발행량 · 문서수 분석 표 (상위 N개)",
                    key=f"rel_view_mode_{clean_input}",
                )
                or "월간발행량 · 문서수 분석 표 (상위 N개)"
            )

            grade_col = "간이등급" if "간이등급" in target_df.columns else "추천등급"
            merge_cols = [
                c
                for c in [
                    "키워드",
                    "최근30일발행량",
                    "1/25대응_30일발행량",
                    "방식차이(%)",
                    "월간발행포화도",
                    "블로그문서수",
                    "누적포화도",
                    "포화도",
                    grade_col,
                    "발행량구분",
                    "발행량신뢰도",
                ]
                if c in target_df.columns
            ]
            if rel_view == "월간발행량 · 문서수 분석 표 (상위 N개)":
                display_rel_df = target_df
            elif rel_view == "입력어 포함 세부 키워드만":
                if isinstance(all_rel_df, pd.DataFrame) and not all_rel_df.empty and "세부포함" in all_rel_df.columns:
                    sub_lt = all_rel_df[all_rel_df["세부포함"]].drop(
                        columns=["세부포함", "검색량상태코드"], errors="ignore"
                    ).copy()
                    doc_lookup = target_df[merge_cols].drop_duplicates("키워드")
                    display_rel_df = sub_lt.merge(doc_lookup, on="키워드", how="left")
                else:
                    toks = [t.lower() for t in analysis["keyword"].split() if t.strip()]
                    display_rel_df = target_df[
                        target_df["키워드"].astype(str).str.replace(" ", "", regex=False).str.lower().apply(
                            lambda s: all(t in s for t in toks)
                        )
                    ].copy()
            else:
                if isinstance(all_rel_df, pd.DataFrame) and not all_rel_df.empty:
                    sub_all = all_rel_df.drop(
                        columns=["세부포함", "검색량상태코드"], errors="ignore"
                    ).copy()
                    doc_lookup = target_df[merge_cols].drop_duplicates("키워드")
                    display_rel_df = sub_all.merge(doc_lookup, on="키워드", how="left")
                else:
                    display_rel_df = target_df

            if display_rel_df.empty:
                st.info("입력어를 모두 포함한 연관 키워드가 없습니다. '월간발행량 · 문서수 분석 표' 또는 '광범위 연관 키워드 전체'를 확인해 주세요.")
            else:
                st.caption(f"현재 표시: **{len(display_rel_df):,}개** 키워드")
                rel_col_cfg: dict = {
                    "PC검색량": st.column_config.NumberColumn(format="%d"),
                    "모바일검색량": st.column_config.NumberColumn(format="%d"),
                    "총검색량": st.column_config.NumberColumn(format="%d"),
                }
                if "최근30일발행량" in display_rel_df.columns:
                    rel_col_cfg["최근30일발행량"] = st.column_config.NumberColumn("월간발행(기준)", format="%d")
                if "1/25대응_30일발행량" in display_rel_df.columns:
                    rel_col_cfg["1/25대응_30일발행량"] = st.column_config.NumberColumn("1/25대응(30일)", format="%d")
                if "방식차이(%)" in display_rel_df.columns:
                    rel_col_cfg["방식차이(%)"] = st.column_config.NumberColumn("방식차이(%)", format="%+.1f%%")
                if "월간발행포화도" in display_rel_df.columns:
                    rel_col_cfg["월간발행포화도"] = st.column_config.NumberColumn(format="%.2f")
                if "블로그문서수" in display_rel_df.columns:
                    rel_col_cfg["블로그문서수"] = st.column_config.NumberColumn(format="%d")
                if "누적포화도" in display_rel_df.columns:
                    rel_col_cfg["누적포화도"] = st.column_config.NumberColumn(format="%.2f")
                if "포화도" in display_rel_df.columns:
                    rel_col_cfg["포화도"] = st.column_config.NumberColumn(format="%.2f")

                st.dataframe(
                    display_rel_df,
                    hide_index=True,
                    alt="연관 키워드별 검색량, 월간 블로그 발행량, 월간발행포화도, 누적 문서수, 누적포화도, 광고 경쟁정도 및 간이등급 표",
                    column_config=rel_col_cfg,
                )

                csv_data = display_rel_df.to_csv(index=False).encode("utf-8-sig")
                st.download_button(
                    label="현재 표 CSV 다운로드",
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
                    blog_30d_engine="web" if blog_vol_mode == "web_only" else "ncp_auto",
                )
                progress.empty()

                st.session_state["batch_analysis"] = {
                    "df": batch_df,
                    "include_30d": batch_include_30d,
                }
                st.session_state["batch_trend_df"] = None
                try:
                    batch_label = (
                        f"{kw_list[0]} 외 {len(kw_list) - 1}건"
                        if len(kw_list) > 1
                        else kw_list[0]
                    )
                    s_nums = pd.to_numeric(batch_df["총검색량"], errors="coerce").dropna() if "총검색량" in batch_df.columns else pd.Series(dtype=float)
                    top_vol = int(s_nums.max()) if not s_nums.empty else None
                    g_col = "간이등급" if "간이등급" in batch_df.columns else "추천등급"
                    top_grade = str(batch_df[g_col].iloc[0]) if g_col in batch_df.columns and not batch_df.empty else "-"
                    _hist_save(
                        mode="batch",
                        keyword=batch_label,
                        monthly_search=top_vol,
                        grade=top_grade,
                        verdict=f"총 {len(batch_df)}개 키워드 일괄 비교 분석",
                        payload={
                            "df": batch_df,
                            "include_30d": batch_include_30d,
                            "keywords": kw_list,
                        },
                    )
                except Exception:
                    pass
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

if _IS_PRO and tab_google is not None:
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
            try:
                g_eval_save = evaluate_google_opportunity(
                    metrics=g_result["metrics"],
                    serp=g_result["serp"],
                    naver_cmp=g_result["naver_cmp"],
                )
                _hist_save(
                    mode="google",
                    keyword=kw_clean,
                    monthly_search=(
                        int(g_result["metrics"]["search_volume"])
                        if g_result["metrics"]
                        else None
                    ),
                    doc_count=(
                        int(g_result["serp"]["web_results_count"])
                        if g_result["serp"] and g_result["serp"].get("web_results_count") is not None
                        else None
                    ),
                    cpc_usd=(
                        float(g_result["metrics"]["cpc_usd"])
                        if g_result["metrics"]
                        else None
                    ),
                    grade=str(g_eval_save["grade_label"]) if g_eval_save else "-",
                    score=int(g_eval_save["score"]) if g_eval_save else None,
                    verdict=str(g_eval_save["one_line_verdict"]) if g_eval_save else "구글 자동완성 조회",
                    payload=g_result,
                )
            except Exception:
                pass

        g_data = st.session_state.get("google_analysis")
        if g_data:
            if g_data.get("restored_at"):
                st.info(
                    f"**{g_data['restored_at']}** 에 저장된 구글 조사 기록을 불러왔습니다. (DataForSEO 크레딧 추가 차감 없음)",
                    icon=":material/history:",
                )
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

with tab_history:
    h_stats = _hist_stats()
    if _IS_SHARED_WEB:
        st.caption(
            "공유 웹 모드에서는 **본인 브라우저 세션에만 조사 기록이 독립 보관**됩니다 (다른 사용자와 절대 섞이지 않습니다). "
            "브라우저를 닫기 전 아래 **「기록 백업 · 복원」**에서 JSON 파일로 저장해 두면 언제든 다시 불러올 수 있습니다."
        )
    else:
        st.caption(
            (
                "네이버·일괄분석에서 조회한 모든 키워드와 분석 결과가 로컬 SQLite DB(`data/keyword_history.db`)에 **자동으로 영구 저장**됩니다. "
                "과거 기록을 선택하면 API 재호출 없이 즉시 다시 확인할 수 있습니다."
                if _IS_LITE
                else "네이버·일괄분석·구글에서 조회한 모든 키워드와 분석 결과가 로컬 SQLite DB(`data/keyword_history.db`)에 **자동으로 영구 저장**됩니다. "
                "과거 기록을 선택하면 API 재호출(또는 유료 구글 크레딧 차감) 없이 즉시 다시 확인할 수 있습니다."
            )
        )
        if _IS_CLOUD:
            st.info(
                "클라우드(모바일) 환경은 서버 재시작 시 임시 저장소가 초기화될 수 있습니다. "
                "중요한 기록은 아래 **「기록 백업 · 복원」**에서 JSON 파일로 내려받아 영구 보관하세요.",
                icon=":material/cloud_sync:",
            )

    hs1, hs2, hs3, hs4 = st.columns(4)
    hs1.metric("전체 저장 기록", f"{h_stats['total']:,}건", f"최초: {h_stats['oldest_at'][:10]}", delta_color="off", border=True, height="stretch")
    hs2.metric("고유 키워드 수", f"{h_stats['unique_keywords']:,}개", "중복 제외 키워드", delta_color="off", border=True, height="stretch")
    hs3.metric(
        "채널별 기록",
        f"네이버 {h_stats['naver']}" if _IS_LITE else f"N {h_stats['naver']} · G {h_stats['google']}",
        f"일괄분석 {h_stats['batch']}건",
        delta_color="off",
        border=True,
        height="stretch",
    )
    hs4.metric(
        "세션 기록 용량" if _IS_SHARED_WEB else "영구 DB 용량",
        f"{h_stats['size_kb']:,.1f} KB",
        "개인 세션 독립 보관 중" if _IS_SHARED_WEB else "자동 영구 저장 중",
        delta_color="off",
        border=True,
        height="stretch",
    )

    with st.container(border=True):
        hf1, hf2, hf3 = st.columns([2.2, 1.3, 1.5], vertical_alignment="bottom")
        with hf1:
            period_choice = (
                st.segmented_control(
                    "조회 기간",
                    ["최근 7일", "최근 30일 (한 달)", "최근 90일", "전체 (영구 보관)"],
                    default="최근 30일 (한 달)",
                    key="history_period_choice",
                )
                or "최근 30일 (한 달)"
            )
        with hf2:
            mode_options = ["전체", "네이버", "일괄분석"] if _IS_LITE else ["전체", "네이버", "구글", "일괄분석"]
            mode_choice = st.selectbox(
                "분석 구분",
                mode_options,
                key="history_mode_choice",
            )
        with hf3:
            search_filter = st.text_input(
                "키워드 검색 필터",
                placeholder="예: 홈캠, 가습기" if _IS_LITE else "예: 구찌, 애드센스",
                key="history_search_filter",
            )

        period_days_map = {
            "최근 7일": 7,
            "최근 30일 (한 달)": 30,
            "최근 90일": 90,
            "전체 (영구 보관)": None,
        }
        mode_code_map = {
            "전체": "all",
            "네이버": "naver",
            "구글": "google",
            "일괄분석": "batch",
        }

        hist_df = _hist_list(
            days=period_days_map[period_choice],
            mode=mode_code_map[mode_choice],
            search_text=search_filter,
            limit=1000,
        )
        if _IS_LITE and not hist_df.empty:
            hist_df = hist_df[hist_df["구분"] != "구글"].drop(columns=["CPC($)"], errors="ignore").reset_index(drop=True)

        if hist_df.empty:
            st.info(
                "조건에 맞는 저장된 조사 기록이 없습니다. 네이버·일괄분석 탭에서 키워드를 분석하면 여기에 자동으로 쌓입니다."
                if _IS_LITE
                else "조건에 맞는 저장된 조사 기록이 없습니다. 네이버·일괄분석·구글 탭에서 키워드를 분석하면 여기에 자동으로 쌓입니다."
            )
        else:
            st.caption(f"조회된 기록: **{len(hist_df):,}건** (원하는 행을 클릭하면 아래에서 상세 결과 확인 및 탭 복원이 가능합니다)")
            sel_event = st.dataframe(
                hist_df,
                hide_index=True,
                on_select="rerun",
                selection_mode="single-row",
                key="history_table_select",
                alt="저장된 키워드 조사 기록 및 분석 결과 로그 표",
                column_config={
                    "ID": st.column_config.NumberColumn(format="%d", width="small"),
                    "월간검색량": st.column_config.NumberColumn(format="%d"),
                    "블로그30일": st.column_config.NumberColumn(format="%d"),
                    "카페30일": st.column_config.NumberColumn(format="%d"),
                    "누적문서수": st.column_config.NumberColumn(format="%d"),
                    "포화도(%)": st.column_config.NumberColumn(format="%.1f%%"),
                    "CPC($)": st.column_config.NumberColumn(format="$%.2f"),
                    "점수": st.column_config.NumberColumn(format="%d점"),
                },
            )

            selected_rows = sel_event.selection.rows if sel_event and hasattr(sel_event, "selection") else []
            active_idx = int(selected_rows[0]) if selected_rows else 0
            sel_id = int(hist_df.iloc[active_idx]["ID"])
            detail = _hist_detail(sel_id)
            if detail:
                st.divider()
                if not selected_rows:
                    st.caption("가장 최근 조사 기록을 표시 중입니다. 위 표에서 다른 행을 클릭하면 해당 기록의 전체 상세 결과가 바로 열립니다.")

                d_left, d_mid, d_right = st.columns([2.4, 1.3, 0.8], vertical_alignment="center")
                with d_left:
                    st.markdown(
                        f"### :material/description: '{detail['keyword']}' 상세 조사 결과 "
                        f"({detail['searched_at']})"
                    )
                with d_mid:
                    if st.button(
                        "원래 탭으로 복원 (추가 분석용)",
                        type="primary",
                        icon=":material/restore:",
                        width="stretch",
                        key=f"restore_hist_btn_{sel_id}",
                    ):
                        p = detail["payload"] or {}
                        if detail["mode"] == "naver":
                            st.session_state["naver_analysis"] = {
                                "keyword": p.get("keyword", detail["keyword"]),
                                "clean_input": p.get("clean_input", detail["keyword"].replace(" ", "")),
                                "main_row": p.get("main_row", {}),
                                "target_df": p.get("target_df", pd.DataFrame()),
                                "all_related_df": p.get("all_related_df"),
                                "restored_at": detail["searched_at"],
                                "restored_vol_info": p.get("vol_info"),
                                "restored_fresh_info": p.get("fresh_info"),
                                "restored_cafe_info": p.get("cafe_info"),
                                "restored_serp_info": p.get("serp_info"),
                                "history_saved": True,
                            }
                            st.toast("네이버 탭으로 복원했습니다!", icon=":material/check_circle:")
                            st.success("복원 완료! 상단 **「네이버 키워드 분석」** 탭에서 트렌드·자동완성·재조회를 이어서 할 수 있습니다.")
                        elif detail["mode"] == "google":
                            restored_g = dict(p)
                            restored_g["restored_at"] = detail["searched_at"]
                            st.session_state["google_analysis"] = restored_g
                            st.toast("구글 탭으로 복원했습니다!", icon=":material/check_circle:")
                            st.success("복원 완료! 상단 **「구글 키워드 분석 · 비교」** 탭에서 크레딧 소모 없이 이어서 볼 수 있습니다.")
                        elif detail["mode"] == "batch":
                            st.session_state["batch_analysis"] = {
                                "df": p.get("df", pd.DataFrame()),
                                "include_30d": bool(p.get("include_30d", True)),
                            }
                            st.toast("일괄 분석 탭으로 복원했습니다!", icon=":material/check_circle:")
                            st.success("복원 완료! 상단 **「다중 키워드 일괄 분석」** 탭에서 이어서 비교할 수 있습니다.")
                with d_right:
                    if st.button(
                        "기록 삭제",
                        icon=":material/delete:",
                        width="stretch",
                        key=f"del_hist_btn_{sel_id}",
                    ):
                        _hist_delete(sel_id)
                        st.toast("선택한 기록을 삭제했습니다.", icon=":material/delete:")
                        st.rerun()

                # Same-keyword trend comparison across past saved snapshots (if 2+ records exist)
                same_kw_df = _hist_list(
                    days=None,
                    mode=detail["mode"],
                    search_text=detail["keyword"],
                    limit=50,
                )
                same_kw_exact = same_kw_df[same_kw_df["키워드"] == detail["keyword"]]
                if len(same_kw_exact) >= 2:
                    with st.expander(
                        f"같은 키워드 과거 변화 추이 비교 ({len(same_kw_exact)}회 기록)",
                        icon=":material/timeline:",
                    ):
                        st.dataframe(
                            same_kw_exact[["조사일시", "월간검색량", "블로그30일", "카페30일", "누적문서수", "포화도(%)", "CPC($)", "등급", "점수"]],
                            hide_index=True,
                            alt=f"{detail['keyword']} 과거 조사 시점별 지표 변화 비교 표",
                        )

                p = detail["payload"] or {}

                # === 1. NAVER FULL RICH DETAIL VIEW ===
                if detail["mode"] == "naver" and p.get("main_row"):
                    hm = p["main_row"]
                    h_vol = p.get("vol_info")
                    h_fresh = p.get("fresh_info")
                    h_cafe = p.get("cafe_info")
                    h_serp = p.get("serp_info")
                    h_tdf = p.get("target_df") if isinstance(p.get("target_df"), pd.DataFrame) else pd.DataFrame()
                    h_eval = p.get("eval_res") or {
                        "grade_label": detail["grade"],
                        "score": detail["score"] or 0,
                        "badge_color": "blue",
                        "one_line_verdict": detail["verdict"],
                        "reasons": [],
                        "breakdown": [],
                    }
                    h_kw = p.get("keyword", detail["keyword"])
                    h_msearch = int(hm.get("총검색량", 0))

                    # Comprehensive Grade Card
                    with st.container(border=True):
                        hl, hr = st.columns([3, 1], vertical_alignment="center")
                        with hl:
                            st.subheader(f"'{h_kw}' 종합 판정", icon=":material/stars:")
                        with hr:
                            st.badge(
                                f"{h_eval.get('grade_label', detail['grade'])} · {h_eval.get('score', detail['score'] or 0)}점",
                                icon=":material/verified:",
                                color=h_eval.get("badge_color", "blue"),
                            )
                        if h_eval.get("one_line_verdict"):
                            st.markdown(f"**한줄 판정:** {h_eval['one_line_verdict']}")
                        if h_eval.get("reasons"):
                            st.markdown("\n".join(f"- {r}" for r in h_eval["reasons"]))
                        if h_eval.get("breakdown"):
                            with st.expander("항목별 배점표 보기", icon=":material/rule:"):
                                st.dataframe(
                                    pd.DataFrame(h_eval["breakdown"]),
                                    hide_index=True,
                                    alt=f"{h_kw} 저장 기록 항목별 배점표",
                                )

                    # 4x2 KPI Grid
                    hr1c1, hr1c2, hr1c3, hr1c4 = st.columns(4)
                    hr1c1.metric(
                        "월간 총 검색량",
                        f"{h_msearch:,}",
                        f"PC {int(hm.get('PC검색량', 0)):,} / MO {int(hm.get('모바일검색량', 0)):,}",
                        delta_color="off",
                        border=True,
                        height="stretch",
                    )
                    hr1c2.metric(
                        "블로그 30일 발행량",
                        h_vol["display_text"] if h_vol else "-",
                        f"일평균 약 {h_vol['daily_avg']:,.1f}건" if h_vol else "-",
                        delta_color="off",
                        border=True,
                        height="stretch",
                    )
                    hm_cum_sat = hm.get("누적포화도", hm.get("포화도"))
                    hm_cum_sat_txt = (
                        f"누적 포화도 {float(hm_cum_sat):.2f}"
                        if (hm_cum_sat is not None and not pd.isna(hm_cum_sat))
                        else "누적 포화도 보류"
                    )
                    hr1c3.metric(
                        "블로그 누적 문서수",
                        f"{int(hm.get('블로그문서수', 0)):,}",
                        hm_cum_sat_txt,
                        delta_color="off",
                        border=True,
                        height="stretch",
                    )
                    hr1c4.metric(
                        "광고 경쟁 · 최신성",
                        str(hm.get("경쟁정도", "-")),
                        (
                            f"상위 30일내 {h_fresh['within_30d_ratio']:.0f}% (평균 {h_fresh['avg_age_days']:.0f}일)"
                            if h_fresh and h_fresh.get("count")
                            else "최신성 정보 없음"
                        ),
                        delta_color="off",
                        border=True,
                        height="stretch",
                    )

                    # Blog + Cafe 2-column comparison card
                    render_blog_cafe_comparison_card(
                        main_keyword=h_kw,
                        monthly_search_vol=h_msearch,
                        vol_info=h_vol,
                        cafe_info=h_cafe,
                    )

                    # Detailed inner tabs for full inspection right inside History
                    ht_top, ht_serp, ht_rel, ht_ai = st.tabs(
                        [
                            ":material/article: 상위 블로그 · 카페 TOP 10",
                            ":material/view_agenda: PC · 모바일 섹션 배치",
                            f":material/table_chart: 연관 키워드 ({len(h_tdf)}개)",
                            ":material/content_copy: AI 복사용 리포트",
                        ]
                    )
                    with ht_top:
                        b_col, c_col = st.columns(2)
                        with b_col:
                            st.markdown("**상위 노출 블로그 TOP 10**")
                            if h_fresh and isinstance(h_fresh.get("top_df"), pd.DataFrame) and not h_fresh["top_df"].empty:
                                st.dataframe(
                                    h_fresh["top_df"],
                                    hide_index=True,
                                    alt=f"{h_kw} 저장된 상위 블로그 TOP 10",
                                    column_config={
                                        "순위": st.column_config.NumberColumn(format="%d"),
                                        "경과일": st.column_config.NumberColumn(format="%d일"),
                                        "링크": st.column_config.LinkColumn("원문", display_text="열기"),
                                    },
                                )
                            else:
                                st.caption("저장된 블로그 TOP 10 데이터 없음")
                        with c_col:
                            st.markdown("**상위 노출 네이버 카페 TOP 10**")
                            if h_cafe and isinstance(h_cafe.get("top_df"), pd.DataFrame) and not h_cafe["top_df"].empty:
                                st.dataframe(
                                    h_cafe["top_df"],
                                    hide_index=True,
                                    alt=f"{h_kw} 저장된 상위 카페 TOP 10",
                                    column_config={
                                        "순위": st.column_config.NumberColumn(format="%d"),
                                        "링크": st.column_config.LinkColumn("원문", display_text="열기"),
                                    },
                                )
                            else:
                                st.caption("저장된 카페 TOP 10 데이터 없음")

                    with ht_serp:
                        if h_serp and isinstance(h_serp.get("pc"), dict) and isinstance(h_serp.get("mobile"), dict):
                            sc_pc, sc_mo = st.columns(2)
                            with sc_pc:
                                pc_r = h_serp["pc"].get("first_blog_rank")
                                st.markdown(f"**PC 통합검색** (블로그 첫 노출: {f'{pc_r}번째' if pc_r else '미노출'} · 광고 {h_serp['pc'].get('ad_count', 0)}개)")
                                if isinstance(h_serp["pc"].get("sections_df"), pd.DataFrame) and not h_serp["pc"]["sections_df"].empty:
                                    st.dataframe(h_serp["pc"]["sections_df"], hide_index=True, alt=f"{h_kw} 저장된 PC 섹션 순서")
                            with sc_mo:
                                mo_r = h_serp["mobile"].get("first_blog_rank")
                                st.markdown(f"**모바일 통합검색** (블로그 첫 노출: {f'{mo_r}번째' if mo_r else '미노출'} · 광고 {h_serp['mobile'].get('ad_count', 0)}개)")
                                if isinstance(h_serp["mobile"].get("sections_df"), pd.DataFrame) and not h_serp["mobile"]["sections_df"].empty:
                                    st.dataframe(h_serp["mobile"]["sections_df"], hide_index=True, alt=f"{h_kw} 저장된 모바일 섹션 순서")
                        else:
                            st.caption("저장된 통합검색 섹션 배치 데이터가 없습니다.")

                    with ht_rel:
                        if not h_tdf.empty:
                            hist_rel_cfg = {
                                "PC검색량": st.column_config.NumberColumn(format="%d"),
                                "모바일검색량": st.column_config.NumberColumn(format="%d"),
                                "총검색량": st.column_config.NumberColumn(format="%d"),
                                "블로그문서수": st.column_config.NumberColumn(format="%d"),
                                "포화도": st.column_config.NumberColumn(format="%.2f"),
                            }
                            if "최근30일발행량" in h_tdf.columns:
                                hist_rel_cfg["최근30일발행량"] = st.column_config.NumberColumn("월간발행(기준)", format="%d")
                            if "1/25대응_30일발행량" in h_tdf.columns:
                                hist_rel_cfg["1/25대응_30일발행량"] = st.column_config.NumberColumn("1/25대응(30일)", format="%d")
                            if "방식차이(%)" in h_tdf.columns:
                                hist_rel_cfg["방식차이(%)"] = st.column_config.NumberColumn("방식차이(%)", format="%+.1f%%")
                            if "월간발행포화도" in h_tdf.columns:
                                hist_rel_cfg["월간발행포화도"] = st.column_config.NumberColumn(format="%.2f")
                            if "누적포화도" in h_tdf.columns:
                                hist_rel_cfg["누적포화도"] = st.column_config.NumberColumn(format="%.2f")
                            st.dataframe(
                                h_tdf,
                                hide_index=True,
                                alt=f"{h_kw} 저장된 연관 키워드 표",
                                column_config=hist_rel_cfg,
                            )
                            st.download_button(
                                label="이 기록 연관 키워드 CSV 다운로드",
                                data=h_tdf.to_csv(index=False).encode("utf-8-sig"),
                                file_name=f"history_naver_{h_kw.replace(' ', '')}_{sel_id}.csv",
                                mime="text/csv",
                                icon=":material/download:",
                                key=f"hist_rel_csv_{sel_id}",
                            )
                        else:
                            st.caption("저장된 연관 키워드 표가 없습니다.")

                    with ht_ai:
                        md_preview = build_naver_ai_report(
                            keyword=h_kw,
                            main_row=hm,
                            eval_res=h_eval,
                            selected_sections=list(REPORT_SECTION_OPTIONS),
                            vol_info=h_vol,
                            fresh_info=h_fresh,
                            serp_info=h_serp,
                            related_df=h_tdf,
                            cafe_info=h_cafe,
                            include_ai_prompt=True,
                        )
                        st.caption("오른쪽 위 **복사 아이콘(📋)**을 눌러 AI 채팅창에 바로 `Ctrl+V` 하세요.")
                        st.code(md_preview, language="markdown")

                # === 2. GOOGLE FULL RICH DETAIL VIEW ===
                elif detail["mode"] == "google":
                    hg_kw = p.get("keyword", detail["keyword"])
                    hg_m = p.get("metrics")
                    hg_s = p.get("serp")
                    hg_nv = p.get("naver_cmp")
                    hg_rel = p.get("related_df") if isinstance(p.get("related_df"), pd.DataFrame) else pd.DataFrame()
                    hg_ev = evaluate_google_opportunity(metrics=hg_m, serp=hg_s, naver_cmp=hg_nv)

                    if hg_ev:
                        with st.container(border=True):
                            gl, gr = st.columns([3, 1], vertical_alignment="center")
                            with gl:
                                st.subheader(f"'{hg_kw}' 구글 · 애드센스 종합 판정", icon=":material/stars:")
                            with gr:
                                st.badge(
                                    f"{hg_ev['grade_label']} · {hg_ev['score']}점",
                                    icon=":material/verified:",
                                    color=hg_ev["badge_color"],
                                )
                            st.markdown(f"**한줄 판정:** {hg_ev['one_line_verdict']}")
                            if hg_ev.get("channel_tip"):
                                st.badge(hg_ev["channel_tip"], icon=":material/campaign:", color="blue")
                            if hg_ev.get("reasons"):
                                st.markdown("\n".join(f"- {r}" for r in hg_ev["reasons"]))
                            if hg_ev.get("breakdown"):
                                with st.expander("항목별 배점표 보기", icon=":material/rule:"):
                                    st.dataframe(pd.DataFrame(hg_ev["breakdown"]), hide_index=True, alt=f"{hg_kw} 구글 배점표")

                    gk1, gk2, gk3, gk4 = st.columns(4)
                    gk1.metric("구글 월간 검색량", f"{hg_m['search_volume']:,}" if hg_m else "-", "한국(KR)", delta_color="off", border=True, height="stretch")
                    gk2.metric(
                        "예상 CPC",
                        f"${hg_m['cpc_usd']:.2f}" if hg_m else "-",
                        f"약 {hg_m['cpc_krw']:,}원" if hg_m else "-",
                        delta_color="off",
                        border=True,
                        height="stretch",
                    )
                    gk3.metric(
                        "구글 광고 경쟁",
                        hg_m["competition"] if hg_m else "-",
                        f"지수 {hg_m['competition_index']}/100" if hg_m else "-",
                        delta_color="off",
                        border=True,
                        height="stretch",
                    )
                    w_cnt = hg_s.get("web_results_count") if hg_s else None
                    gk4.metric(
                        "구글 웹문서 수",
                        f"{w_cnt:,}" if w_cnt is not None else "-",
                        ("AI 개요 노출" if hg_s.get("has_ai_overview") else "AI 개요 미노출") if hg_s else "-",
                        delta_color="off",
                        border=True,
                        height="stretch",
                    )

                    gt_serp, gt_trend, gt_rel, gt_ai = st.tabs(
                        [
                            ":material/travel_explore: 구글 TOP 10 · 도메인 · AI 개요",
                            ":material/trending_up: 12개월 트렌드 · 네이버 비교",
                            f":material/table_chart: 구글 연관 키워드 ({len(hg_rel)}개)",
                            ":material/content_copy: AI 복사용 리포트",
                        ]
                    )
                    with gt_serp:
                        if hg_s:
                            if hg_s.get("has_ai_overview") and hg_s.get("ai_overview_text"):
                                st.info(f"**AI 개요 요약:** {hg_s['ai_overview_text']}", icon=":material/auto_awesome:")
                            gs1, gs2 = st.columns([1.1, 1])
                            with gs1:
                                if isinstance(hg_s.get("domain_dist_df"), pd.DataFrame) and not hg_s["domain_dist_df"].empty:
                                    st.markdown("**도메인 유형 분포**")
                                    st.bar_chart(hg_s["domain_dist_df"], x="유형", y="개수", alt=f"{hg_kw} 저장된 도메인 분포")
                            with gs2:
                                st.markdown("**관련 질문 (PAA)**")
                                if hg_s.get("paa_list"):
                                    st.markdown("\n".join(f"- {q}" for q in hg_s["paa_list"][:8]))
                                else:
                                    st.caption("관련 질문 없음")
                            if isinstance(hg_s.get("organic_df"), pd.DataFrame) and not hg_s["organic_df"].empty:
                                st.markdown("**구글 검색 결과 TOP 10**")
                                st.dataframe(
                                    hg_s["organic_df"],
                                    hide_index=True,
                                    alt=f"{hg_kw} 저장된 구글 TOP 10",
                                    column_config={
                                        "순위": st.column_config.NumberColumn(format="%d"),
                                        "링크": st.column_config.LinkColumn("원문", display_text="열기"),
                                    },
                                )
                        else:
                            st.caption("저장된 구글 SERP 데이터가 없습니다.")

                    with gt_trend:
                        if hg_m and isinstance(hg_m.get("monthly_df"), pd.DataFrame) and not hg_m["monthly_df"].empty:
                            st.markdown("**구글 최근 12개월 검색량 추이**")
                            st.line_chart(hg_m["monthly_df"], x="기간", y="검색량", alt=f"{hg_kw} 저장된 12개월 트렌드")
                        if hg_nv:
                            nv_v = int(hg_nv.get("search_volume", 0))
                            g_v = int(hg_m["search_volume"]) if hg_m else 0
                            st.markdown(f"**네이버 vs 구글 검색량:** 네이버 **{nv_v:,}회** vs 구글 **{g_v:,}회**")
                            if hg_m:
                                st.bar_chart(
                                    pd.DataFrame([{"플랫폼": "네이버", "월간검색량": nv_v}, {"플랫폼": "구글", "월간검색량": g_v}]),
                                    x="플랫폼",
                                    y="월간검색량",
                                    alt=f"{hg_kw} 저장된 네이버 구글 비교",
                                )
                        if not hg_m and not hg_nv:
                            st.caption("저장된 트렌드·네이버 비교 데이터가 없습니다.")

                    with gt_rel:
                        if not hg_rel.empty:
                            st.dataframe(hg_rel, hide_index=True, alt=f"{hg_kw} 저장된 구글 연관 키워드")
                        else:
                            st.caption("저장된 구글 연관 키워드가 없습니다.")

                    with gt_ai:
                        md_preview = build_google_ai_report(
                            keyword=hg_kw,
                            metrics=hg_m,
                            serp=hg_s,
                            naver_cmp=hg_nv,
                            related_df=hg_rel,
                            eval_res=hg_ev,
                            include_ai_prompt=True,
                        )
                        st.code(md_preview, language="markdown")

                # === 3. BATCH FULL RICH DETAIL VIEW ===
                elif detail["mode"] == "batch" and isinstance(p.get("df"), pd.DataFrame):
                    hb_df = p["df"]
                    st.dataframe(hb_df, hide_index=True, alt="저장된 다중 키워드 일괄 분석 결과 표")
                    bc_dl1, bc_dl2 = st.columns([1, 2])
                    with bc_dl1:
                        st.download_button(
                            label="일괄 분석 CSV 다운로드",
                            data=hb_df.to_csv(index=False).encode("utf-8-sig"),
                            file_name=f"history_batch_{sel_id}.csv",
                            mime="text/csv",
                            icon=":material/download:",
                            key=f"hist_batch_csv_{sel_id}",
                        )
                    with st.expander("AI 복사용 일괄 분석 리포트"):
                        st.code(build_batch_ai_report(hb_df, include_ai_prompt=True), language="markdown")

    with st.expander("기록 백업 · 복원 · 기간 정리 (영구 보관 관리)", icon=":material/backup:"):
        bc1, bc2, bc3 = st.columns(3)
        with bc1:
            if not hist_df.empty:
                hist_csv = hist_df.to_csv(index=False).encode("utf-8-sig")
                st.download_button(
                    label="조회 로그 CSV 다운로드 (엑셀용)",
                    data=hist_csv,
                    file_name="keyword_search_history.csv",
                    mime="text/csv",
                    icon=":material/download:",
                    width="stretch",
                    key="hist_csv_dl",
                )
        with bc2:
            st.download_button(
                label="전체 기록 영구 백업 (JSON)",
                data=_hist_export_json(),
                file_name="keyword_history_backup.json",
                mime="application/json",
                icon=":material/cloud_download:",
                width="stretch",
                key="hist_json_dl",
            )
        with bc3:
            if st.button(
                "30일 이전 기록만 정리",
                icon=":material/auto_delete:",
                width="stretch",
                help="기본값은 영구 보관입니다. 30일이 지난 오래된 기록만 비우고 싶을 때 누르세요.",
                key="prune_30d_btn",
            ):
                deleted = _hist_prune(older_than_days=30)
                st.toast(f"30일 이전 기록 {deleted}건을 정리했습니다.", icon=":material/check_circle:")
                st.rerun()

        uploaded_backup = st.file_uploader(
            "백업 파일(.json) 불러오기 (기존 기록과 중복 없이 병합)",
            type=["json"],
            key="hist_json_upload",
        )
        if uploaded_backup is not None:
            if st.button("백업 기록 병합 실행", icon=":material/upload:", key="hist_json_import_btn"):
                try:
                    added_cnt = _hist_import_json(uploaded_backup.getvalue())
                    st.success(f"총 {added_cnt}건의 새로운 기록을 복원했습니다!")
                    st.rerun()
                except Exception as exc:
                    st.error(f"백업 파일 복원 오류: {exc}")

if _IS_PRO and tab_bench is not None:
    with tab_bench:
        st.subheader("1/25 네이버 API 변경 대비 비교 집계 (기존 NCP vs 1/25 대응 방식)", icon=":material/compare_arrows:")
        st.caption(
            "사이드바에서 **「동시 비교」** 모드가 켜진 상태로 키워드를 조회할 때마다 기존 NCP 공식 API(`sort=date`)와 "
            "1/25 대응 방식(`section.blog.naver.com` 기간 분할 + 웹 블로그탭 폴백)의 30일 블로그 발행량이 자동 저장·집계됩니다."
        )

        b_sum = get_blog_volume_benchmark_summary()
        bs1, bs2, bs3, bs4 = st.columns(4)
        bs1.metric(
            "누적 비교 표본",
            f"{b_sum['valid_pairs']:,}건",
            f"고유 키워드 {b_sum['unique_keywords']:,}개 · 총 {b_sum['total_rows']:,}건",
            delta_color="off",
            border=True,
            height="stretch",
        )
        bs2.metric(
            "중앙 절대 오차율",
            f"{b_sum['median_abs_err_pct']:.1f}%" if b_sum["median_abs_err_pct"] is not None else "-",
            f"평균 절대 오차 {b_sum['mean_abs_err_pct']:.1f}%" if b_sum["mean_abs_err_pct"] is not None else "표본 없음",
            delta_color="off",
            border=True,
            height="stretch",
        )
        bs3.metric(
            "±20% 이내 일치율",
            f"{b_sum['within_20pct_rate']:.1f}%" if b_sum["within_20pct_rate"] is not None else "-",
            f"±10% 이내 {b_sum['within_10pct_rate']:.1f}%" if b_sum["within_10pct_rate"] is not None else "표본 없음",
            delta_color="off",
            border=True,
            height="stretch",
        )
        bs4.metric(
            "평균 편차 (신규-기존)",
            f"{b_sum['mean_signed_bias_pct']:+.1f}%" if b_sum["mean_signed_bias_pct"] is not None else "-",
            f"실패 건수: NCP {b_sum['ncp_fail_count']} · 신규 {b_sum['web_fail_count']}",
            delta_color="off",
            border=True,
            height="stretch",
        )

        if not b_sum["tier_df"].empty:
            with st.container(border=True):
                st.markdown("**규모 구간별 정확도 비교 요약**")
                st.dataframe(
                    b_sum["tier_df"],
                    hide_index=True,
                    alt="월간 블로그 발행량 규모 구간별 기존 NCP 대비 1/25 대응 방식 정확도 요약 표",
                    column_config={
                        "비교건수": st.column_config.NumberColumn(format="%d"),
                        "평균절대오차(%)": st.column_config.NumberColumn(format="%.1f%%"),
                        "중앙절대오차(%)": st.column_config.NumberColumn(format="%.1f%%"),
                        "평균편차(%)": st.column_config.NumberColumn(format="%+.1f%%"),
                        "±15%이내(%)": st.column_config.NumberColumn(format="%.1f%%"),
                    },
                )
                st.caption(
                    "참고: **1,000~2,999건 구간**은 기존 NCP API가 1,000건 상한 때문에 추정치로 계산하는 반면, "
                    "신규 1/25 대응 방식은 10일씩 3구간으로 나누어 전수 합산(`section_split_exact`)하므로 오히려 신규 방식이 더 정확합니다."
                )

        with st.container(border=True):
            bf1, bf2, bf3 = st.columns([2, 1.3, 1.2], vertical_alignment="bottom")
            with bf1:
                bench_search = st.text_input(
                    "키워드 검색",
                    placeholder="예: 홈캠, 가습기",
                    key="bench_search_input",
                )
            with bf2:
                bench_tier = st.selectbox(
                    "규모 구간 필터",
                    ["전체", "100건 미만", "100~999건", "1,000~2,999건", "3,000~9,999건", "10,000건+"],
                    key="bench_tier_select",
                )
            with bf3:
                bench_limit = st.number_input(
                    "최대 표시 건수",
                    min_value=20,
                    max_value=1000,
                    value=200,
                    step=50,
                    key="bench_limit_input",
                )

            bench_df = list_blog_volume_benchmarks(
                limit=int(bench_limit),
                search_text=bench_search,
                tier=bench_tier,
            )
            if bench_df.empty:
                st.info(
                    "아직 누적된 비교 기록이 없습니다. **「네이버 키워드 분석」** 탭에서 키워드를 조회하면 "
                    "기존 NCP 방식과 1/25 대응 방식의 수치가 자동으로 나란히 기록됩니다.",
                    icon=":material/info:",
                )
            else:
                st.caption(f"표시 중: **{len(bench_df):,}건**")
                st.dataframe(
                    bench_df,
                    hide_index=True,
                    alt="키워드별 기존 NCP 대 신규 1/25 대응 방식 30일 블로그 발행량 비교 로그",
                    column_config={
                        "ID": st.column_config.NumberColumn(format="%d"),
                        "기존NCP_30일": st.column_config.NumberColumn(format="%d"),
                        "신규1/25_30일": st.column_config.NumberColumn(format="%d"),
                        "차이(건)": st.column_config.NumberColumn(format="%+d"),
                        "차이(%)": st.column_config.NumberColumn(format="%+.1f%%"),
                        "절대오차(%)": st.column_config.NumberColumn(format="%.1f%%"),
                    },
                )
                bd1, bd2 = st.columns([2, 1])
                with bd1:
                    st.download_button(
                        label="비교 집계 전체 CSV 다운로드",
                        data=bench_df.to_csv(index=False).encode("utf-8-sig"),
                        file_name="blog_volume_1_25_benchmark.csv",
                        mime="text/csv",
                        icon=":material/download:",
                        key="bench_csv_dl",
                    )
                with bd2:
                    if st.button(
                        "비교 집계 로그 초기화",
                        icon=":material/delete_sweep:",
                        width="stretch",
                        key="bench_clear_btn",
                    ):
                        clear_blog_volume_benchmarks()
                        st.toast("비교 집계 로그를 초기화했습니다.", icon=":material/check_circle:")
                        st.rerun()
