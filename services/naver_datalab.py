import os
from datetime import date, timedelta
import requests
import pandas as pd

SEARCH_TREND_URL = "https://naverapihub.apigw.ntruss.com/search-trend/v1/search"
SHOPPING_KEYWORDS_URL = "https://naverapihub.apigw.ntruss.com/shopping/v1/category/keywords"
SHOPPING_DEVICE_URL = "https://naverapihub.apigw.ntruss.com/shopping/v1/category/keyword/device"
SHOPPING_GENDER_URL = "https://naverapihub.apigw.ntruss.com/shopping/v1/category/keyword/gender"
SHOPPING_AGE_URL = "https://naverapihub.apigw.ntruss.com/shopping/v1/category/keyword/age"

NAVER_SHOPPING_CATEGORIES: dict[str, str] = {
    "패션의류": "50000000",
    "패션잡화": "50000001",
    "화장품/미용": "50000002",
    "디지털/가전": "50000003",
    "가구/인테리어": "50000004",
    "출산/육아": "50000005",
    "식품": "50000006",
    "스포츠/레저": "50000007",
    "생활/건강": "50000008",
    "여가/생활편의": "50000009",
    "면세점": "50000010",
}

PERIOD_DAYS_MAP: dict[str, int] = {
    "3개월": 90,
    "6개월": 180,
    "1년": 365,
    "3년": 365 * 3,
}

TIME_UNIT_MAP: dict[str, str] = {
    "일간": "date",
    "주간": "week",
    "월간": "month",
}

DEVICE_MAP: dict[str, str] = {
    "전체": "",
    "PC": "pc",
    "모바일": "mo",
}

GENDER_MAP: dict[str, str] = {
    "전체": "",
    "여성": "f",
    "남성": "m",
}

_DEVICE_LABELS = {"pc": "PC", "mo": "모바일"}
_GENDER_LABELS = {"f": "여성", "m": "남성"}
_AGE_LABELS = {
    "10": "10대",
    "20": "20대",
    "30": "30대",
    "40": "40대",
    "50": "50대",
    "60": "60대+",
}


def compute_date_range(period_label: str, today: date | None = None) -> tuple[str, str]:
    """Return (start_date, end_date) ISO strings for a period preset."""
    end_dt = today or date.today()
    days = PERIOD_DAYS_MAP.get(period_label, 365)
    start_dt = end_dt - timedelta(days=days)
    return start_dt.strftime("%Y-%m-%d"), end_dt.strftime("%Y-%m-%d")


def _build_headers(client_id: str | None, client_secret: str | None) -> dict[str, str]:
    cid = (client_id or os.getenv("NCP_CLIENT_ID") or "").strip()
    csec = (client_secret or os.getenv("NCP_CLIENT_SECRET") or "").strip()
    if not all([cid, csec]):
        raise ValueError("왼쪽 사이드바에서 NCP Client ID와 Client Secret을 입력하고 저장해주세요.")
    return {
        "X-NCP-APIGW-API-KEY-ID": cid,
        "X-NCP-APIGW-API-KEY": csec,
        "Content-Type": "application/json",
    }


def _post_datalab(url: str, payload: dict, headers: dict[str, str], label: str) -> dict:
    response = requests.post(url, headers=headers, json=payload, timeout=15)
    if response.status_code != 200:
        hint = ""
        if response.status_code == 401:
            hint = " (NCP Client ID/Secret 및 Application API 활성화 여부를 확인해주세요.)"
        elif response.status_code == 403 or '"errorCode":"210"' in response.text:
            hint = " (NCP Application에 Data Lab API 권한이 활성화되어 있는지 확인해주세요.)"
        raise RuntimeError(f"NCP {label} API 오류 ({response.status_code}): {response.text}{hint}")
    return response.json()


def get_search_trend(
    keywords: list[str],
    start_date: str,
    end_date: str,
    time_unit: str = "month",
    device: str = "",
    gender: str = "",
    ages: list[str] | None = None,
    client_id: str | None = None,
    client_secret: str | None = None,
) -> pd.DataFrame:
    """Fetch relative search trend (0-100) for up to 5 keywords via NCP Search Trend API."""
    clean_keywords = [kw.strip() for kw in keywords if kw and kw.strip()][:5]
    if not clean_keywords:
        return pd.DataFrame(columns=["기간", "키워드", "검색지수"])

    headers = _build_headers(client_id, client_secret)
    payload: dict = {
        "startDate": start_date,
        "endDate": end_date,
        "timeUnit": time_unit,
        "keywordGroups": [
            {"groupName": kw, "keywords": [kw]} for kw in clean_keywords
        ],
    }
    if device:
        payload["device"] = device
    if gender:
        payload["gender"] = gender
    if ages:
        payload["ages"] = ages

    data = _post_datalab(SEARCH_TREND_URL, payload, headers, "검색어트렌드")

    rows = []
    for result in data.get("results", []):
        title = result.get("title", "")
        for point in result.get("data", []):
            rows.append(
                {
                    "기간": point.get("period", ""),
                    "키워드": title,
                    "검색지수": round(float(point.get("ratio", 0.0)), 2),
                }
            )

    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values(["기간", "키워드"]).reset_index(drop=True)
    return df


def get_shopping_keyword_trend(
    keyword: str,
    category_code: str,
    start_date: str,
    end_date: str,
    time_unit: str = "month",
    device: str = "",
    gender: str = "",
    ages: list[str] | None = None,
    client_id: str | None = None,
    client_secret: str | None = None,
) -> pd.DataFrame:
    """Fetch shopping click trend (0-100) for a keyword within a Naver Shopping category."""
    kw = keyword.strip()
    if not kw:
        return pd.DataFrame(columns=["기간", "클릭지수"])

    headers = _build_headers(client_id, client_secret)
    payload: dict = {
        "startDate": start_date,
        "endDate": end_date,
        "timeUnit": time_unit,
        "category": str(category_code),
        "keyword": [{"name": kw, "param": [kw]}],
    }
    if device:
        payload["device"] = device
    if gender:
        payload["gender"] = gender
    if ages:
        payload["ages"] = ages

    data = _post_datalab(SHOPPING_KEYWORDS_URL, payload, headers, "쇼핑인사이트")

    rows = []
    for result in data.get("results", []):
        for point in result.get("data", []):
            rows.append(
                {
                    "기간": point.get("period", ""),
                    "클릭지수": round(float(point.get("ratio", 0.0)), 2),
                }
            )

    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values("기간").reset_index(drop=True)
    return df


def _aggregate_group_share(data: dict, label_map: dict[str, str], col_name: str) -> pd.DataFrame:
    totals: dict[str, float] = {}
    for result in data.get("results", []):
        for point in result.get("data", []):
            grp = str(point.get("group", ""))
            totals[grp] = totals.get(grp, 0.0) + float(point.get("ratio", 0.0))

    grand_total = sum(totals.values())
    if grand_total <= 0:
        return pd.DataFrame(columns=[col_name, "비중(%)"])

    order = list(label_map.keys())
    rows = []
    for key in order:
        if key in totals:
            rows.append(
                {
                    col_name: label_map[key],
                    "비중(%)": round(totals[key] / grand_total * 100.0, 1),
                }
            )
    for key, val in totals.items():
        if key not in label_map:
            rows.append(
                {
                    col_name: key,
                    "비중(%)": round(val / grand_total * 100.0, 1),
                }
            )
    return pd.DataFrame(rows)


def get_shopping_keyword_demographics(
    keyword: str,
    category_code: str,
    start_date: str,
    end_date: str,
    time_unit: str = "month",
    client_id: str | None = None,
    client_secret: str | None = None,
) -> dict[str, pd.DataFrame]:
    """Fetch device, gender, and age click share breakdowns for a shopping keyword."""
    kw = keyword.strip()
    if not kw:
        return {
            "device": pd.DataFrame(columns=["기기", "비중(%)"]),
            "gender": pd.DataFrame(columns=["성별", "비중(%)"]),
            "age": pd.DataFrame(columns=["연령대", "비중(%)"]),
        }

    headers = _build_headers(client_id, client_secret)
    base_payload = {
        "startDate": start_date,
        "endDate": end_date,
        "timeUnit": time_unit,
        "category": str(category_code),
        "keyword": kw,
    }

    dev_data = _post_datalab(SHOPPING_DEVICE_URL, base_payload, headers, "쇼핑인사이트(기기)")
    gen_data = _post_datalab(SHOPPING_GENDER_URL, base_payload, headers, "쇼핑인사이트(성별)")
    age_data = _post_datalab(SHOPPING_AGE_URL, base_payload, headers, "쇼핑인사이트(연령)")

    return {
        "device": _aggregate_group_share(dev_data, _DEVICE_LABELS, "기기"),
        "gender": _aggregate_group_share(gen_data, _GENDER_LABELS, "성별"),
        "age": _aggregate_group_share(age_data, _AGE_LABELS, "연령대"),
    }
