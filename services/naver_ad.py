import os
import time
import hmac
import hashlib
import base64
import requests
import pandas as pd

BASE_URL = "https://api.searchad.naver.com"


def _make_signature(timestamp: str, method: str, uri: str, secret_key: str) -> str:
    message = f"{timestamp}.{method}.{uri}"
    digest = hmac.new(
        secret_key.encode("utf-8"),
        message.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return base64.b64encode(digest).decode("utf-8")


def _parse_count(value) -> int:
    if isinstance(value, str) and "<" in value:
        return 5
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def get_related_keywords(
    keyword: str,
    customer_id: str | None = None,
    access_license: str | None = None,
    secret_key: str | None = None,
) -> pd.DataFrame:
    customer_id = (customer_id or os.getenv("NAVER_AD_CUSTOMER_ID") or "").strip()
    access_license = (access_license or os.getenv("NAVER_AD_ACCESS_LICENSE") or "").strip()
    secret_key = (secret_key or os.getenv("NAVER_AD_SECRET_KEY") or "").strip()

    if not all([customer_id, access_license, secret_key]):
        raise ValueError("왼쪽 사이드바에서 네이버 검색광고 API 키 3개를 먼저 입력하고 저장해주세요.")

    uri = "/keywordstool"
    method = "GET"
    timestamp = str(int(time.time() * 1000))
    signature = _make_signature(timestamp, method, uri, secret_key)

    headers = {
        "Content-Type": "application/json; charset=UTF-8",
        "X-Timestamp": timestamp,
        "X-API-KEY": access_license,
        "X-Customer": str(customer_id),
        "X-Signature": signature,
    }

    clean_keyword = keyword.replace(" ", "")
    params = {
        "hintKeywords": clean_keyword,
        "showDetail": "1",
    }

    response = requests.get(f"{BASE_URL}{uri}", headers=headers, params=params, timeout=15)
    if response.status_code != 200:
        raise RuntimeError(f"네이버 검색광고 API 오류 ({response.status_code}): {response.text}")

    data = response.json().get("keywordList", [])
    rows = []
    for item in data:
        pc_cnt = _parse_count(item.get("monthlyPcQcCnt"))
        mo_cnt = _parse_count(item.get("monthlyMobileQcCnt"))
        rows.append(
            {
                "키워드": item.get("relKeyword", ""),
                "PC검색량": pc_cnt,
                "모바일검색량": mo_cnt,
                "총검색량": pc_cnt + mo_cnt,
                "경쟁정도": item.get("compIdx", "-"),
            }
        )

    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values(by="총검색량", ascending=False).reset_index(drop=True)
    return df


def get_keyword_volumes(
    keywords: list[str],
    customer_id: str | None = None,
    access_license: str | None = None,
    secret_key: str | None = None,
    delay: float = 0.12,
) -> pd.DataFrame:
    """Batch-fetch monthly PC/Mobile search volumes for a list of keywords (5 per request)."""
    customer_id = (customer_id or os.getenv("NAVER_AD_CUSTOMER_ID") or "").strip()
    access_license = (access_license or os.getenv("NAVER_AD_ACCESS_LICENSE") or "").strip()
    secret_key = (secret_key or os.getenv("NAVER_AD_SECRET_KEY") or "").strip()

    if not all([customer_id, access_license, secret_key]):
        raise ValueError("왼쪽 사이드바에서 네이버 검색광고 API 키 3개를 먼저 입력하고 저장해주세요.")

    cleaned_map: dict[str, str] = {}
    for kw in keywords:
        clean = kw.replace(" ", "").strip()
        if clean and clean not in cleaned_map:
            cleaned_map[clean] = kw.strip()

    clean_list = list(cleaned_map.keys())
    if not clean_list:
        return pd.DataFrame(columns=["키워드_정규화", "PC검색량", "모바일검색량", "총검색량", "경쟁정도"])

    uri = "/keywordstool"
    method = "GET"
    matched: dict[str, dict] = {}

    for start in range(0, len(clean_list), 5):
        chunk = clean_list[start : start + 5]
        timestamp = str(int(time.time() * 1000))
        signature = _make_signature(timestamp, method, uri, secret_key)
        headers = {
            "Content-Type": "application/json; charset=UTF-8",
            "X-Timestamp": timestamp,
            "X-API-KEY": access_license,
            "X-Customer": str(customer_id),
            "X-Signature": signature,
        }
        params = {
            "hintKeywords": ",".join(chunk),
            "showDetail": "1",
        }
        response = requests.get(f"{BASE_URL}{uri}", headers=headers, params=params, timeout=15)
        if response.status_code != 200:
            raise RuntimeError(f"네이버 검색광고 API 오류 ({response.status_code}): {response.text}")

        for item in response.json().get("keywordList", []):
            rel_kw = str(item.get("relKeyword", "")).replace(" ", "")
            if rel_kw in cleaned_map and rel_kw not in matched:
                pc_cnt = _parse_count(item.get("monthlyPcQcCnt"))
                mo_cnt = _parse_count(item.get("monthlyMobileQcCnt"))
                matched[rel_kw] = {
                    "키워드_정규화": rel_kw,
                    "PC검색량": pc_cnt,
                    "모바일검색량": mo_cnt,
                    "총검색량": pc_cnt + mo_cnt,
                    "경쟁정도": item.get("compIdx", "-"),
                }

        if start + 5 < len(clean_list) and delay > 0:
            time.sleep(delay)

    return pd.DataFrame(
        list(matched.values()),
        columns=["키워드_정규화", "PC검색량", "모바일검색량", "총검색량", "경쟁정도"],
    )
