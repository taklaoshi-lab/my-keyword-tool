import os
import re
import time
import hmac
import hashlib
import base64
import requests
import pandas as pd

BASE_URL = "https://api.searchad.naver.com"

_LABEL_PREFIX_RE = re.compile(
    r"^(?:CUSTOMER[_\s-]*ID|고객\s*ID|액세스\s*라이선스|엑세스\s*라이선스|ACCESS[_\s-]*LICENSE|"
    r"비밀\s*키|SECRET[_\s-]*KEY|Client\s*ID|Client\s*Secret)\s*[:=\-]?\s*",
    re.IGNORECASE,
)


def sanitize_api_key_value(raw: str | None, *, numeric_only: bool = False) -> str:
    """Strip accidentally pasted Korean/English labels, colons, quotes, and whitespace from API keys."""
    text = (raw or "").strip()
    if not text:
        return ""
    # Remove leading label text repeatedly if user/agent copied label + value together
    for _ in range(3):
        cleaned = _LABEL_PREFIX_RE.sub("", text).strip()
        if cleaned == text:
            break
        text = cleaned
    text = text.strip(" \t\r\n\"'")
    # Remove any embedded Korean label characters or whitespace
    if numeric_only:
        digits = "".join(re.findall(r"\d+", text))
        return digits if digits else text
    # If multiple whitespace-separated tokens remain, keep the longest ASCII token (the actual key)
    tokens = [t.strip(" \"':") for t in re.split(r"\s+", text) if t.strip()]
    if len(tokens) > 1:
        ascii_tokens = [t for t in tokens if t.isascii() and len(t) >= 6]
        if ascii_tokens:
            return max(ascii_tokens, key=len)
    return text


def test_naver_ad_connection(
    customer_id: str | None = None,
    access_license: str | None = None,
    secret_key: str | None = None,
) -> dict:
    """Run a lightweight connectivity check against Naver Search Ad API (/keywordstool)."""
    cid = sanitize_api_key_value(customer_id or os.getenv("NAVER_AD_CUSTOMER_ID"), numeric_only=True)
    lic = sanitize_api_key_value(access_license or os.getenv("NAVER_AD_ACCESS_LICENSE"))
    sec = sanitize_api_key_value(secret_key or os.getenv("NAVER_AD_SECRET_KEY"))
    if not all([cid, lic, sec]):
        return {
            "ok": False,
            "message": "네이버 검색광고 CUSTOMER_ID, ACCESS_LICENSE, SECRET_KEY 3개를 모두 입력해주세요.",
        }
    try:
        df = get_related_keywords(
            "테스트",
            customer_id=cid,
            access_license=lic,
            secret_key=sec,
            retries=0,
        )
        return {
            "ok": True,
            "message": f"네이버 검색광고 API 연결 성공! (연관 키워드 {len(df):,}개 확인)",
        }
    except Exception as exc:
        return {
            "ok": False,
            "message": f"네이버 검색광고 API 연결 실패: {exc}",
        }


def _make_signature(timestamp: str, method: str, uri: str, secret_key: str) -> str:
    message = f"{timestamp}.{method}.{uri}"
    digest = hmac.new(
        secret_key.encode("utf-8"),
        message.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return base64.b64encode(digest).decode("utf-8")


def _parse_count_with_status(value) -> tuple[int | None, str]:
    """Parse Naver Search Ad count field strictly without fabricating 0 on parse failure.

    Returns (parsed_int_or_none, status_code):
    - ("< 10" string) -> (5, "estimated")
    - (valid non-negative int/digit string, including 0) -> (int_val, "ok")
    - (None, empty string, negative, or non-numeric garbage) -> (None, "api_error")
    """
    if value is None:
        return None, "api_error"
    if isinstance(value, bool):
        return None, "api_error"
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None, "api_error"
        if "<" in s:
            return 5, "estimated"
        try:
            num = int(s.replace(",", ""))
        except ValueError:
            return None, "api_error"
        return (num, "ok") if num >= 0 else (None, "api_error")
    if isinstance(value, (int, float)):
        try:
            num = int(value)
        except (TypeError, ValueError, OverflowError):
            return None, "api_error"
        return (num, "ok") if num >= 0 else (None, "api_error")
    return None, "api_error"


def _parse_count_with_flag(value) -> tuple[int, bool]:
    """Backward-compatible helper returning (int, is_estimated)."""
    val, st = _parse_count_with_status(value)
    return (val if val is not None else 0), (st == "estimated")


def _parse_count(value) -> int:
    cnt, _ = _parse_count_with_flag(value)
    return cnt


def _combine_pc_mo_status(pc_val: int | None, pc_st: str, mo_val: int | None, mo_st: str) -> tuple[int | None, str, str]:
    """Combine PC and Mobile parsed values into (total_or_none, status_code, korean_label)."""
    if pc_val is None or mo_val is None or pc_st == "api_error" or mo_st == "api_error":
        return None, "api_error", "API오류(응답 파싱 실패)"
    total = pc_val + mo_val
    if pc_st == "estimated" or mo_st == "estimated":
        return total, "estimated", "10회 미만(추정)"
    return total, "ok", "정상"


def _is_retryable_status(status_code: int) -> bool:
    return status_code in (429, 500, 502, 503, 504)


def get_related_keywords(
    keyword: str,
    customer_id: str | None = None,
    access_license: str | None = None,
    secret_key: str | None = None,
    retries: int = 1,
) -> pd.DataFrame:
    customer_id = (customer_id or os.getenv("NAVER_AD_CUSTOMER_ID") or "").strip()
    access_license = (access_license or os.getenv("NAVER_AD_ACCESS_LICENSE") or "").strip()
    secret_key = (secret_key or os.getenv("NAVER_AD_SECRET_KEY") or "").strip()

    if not all([customer_id, access_license, secret_key]):
        raise ValueError("왼쪽 사이드바에서 네이버 검색광고 API 키 3개를 먼저 입력하고 저장해주세요.")

    uri = "/keywordstool"
    method = "GET"
    clean_keyword = keyword.replace(" ", "").strip()
    params = {
        "hintKeywords": clean_keyword,
        "showDetail": "1",
    }

    response = None
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            timestamp = str(int(time.time() * 1000))
            signature = _make_signature(timestamp, method, uri, secret_key)
            headers = {
                "Content-Type": "application/json; charset=UTF-8",
                "X-Timestamp": timestamp,
                "X-API-KEY": access_license,
                "X-Customer": str(customer_id),
                "X-Signature": signature,
            }
            response = requests.get(f"{BASE_URL}{uri}", headers=headers, params=params, timeout=15)
            if response.status_code == 200:
                break
            if response.status_code in (401, 403):
                raise RuntimeError(f"네이버 검색광고 API 인증 오류 ({response.status_code}): {response.text}")
            if not _is_retryable_status(response.status_code) or attempt >= retries:
                raise RuntimeError(f"네이버 검색광고 API 오류 ({response.status_code}): {response.text}")
        except RuntimeError:
            raise
        except Exception as exc:
            last_exc = exc
            if attempt >= retries:
                raise RuntimeError(f"네이버 검색광고 API 연결 오류: {exc}") from exc
        time.sleep(0.4 * (attempt + 1))

    if response is None:
        raise RuntimeError(f"네이버 검색광고 API 응답 없음: {last_exc}")

    try:
        payload = response.json()
    except Exception as exc:
        raise RuntimeError(f"네이버 검색광고 API JSON 파싱 오류: {exc}") from exc

    data = payload.get("keywordList") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        raise RuntimeError("네이버 검색광고 API 응답 형식이 올바르지 않습니다 (keywordList 누락).")

    rows = []
    for item in data:
        if not isinstance(item, dict):
            continue
        pc_cnt, pc_st = _parse_count_with_status(item.get("monthlyPcQcCnt"))
        mo_cnt, mo_st = _parse_count_with_status(item.get("monthlyMobileQcCnt"))
        tot_cnt, status_code, status_ko = _combine_pc_mo_status(pc_cnt, pc_st, mo_cnt, mo_st)
        rows.append(
            {
                "키워드": str(item.get("relKeyword") or ""),
                "PC검색량": pc_cnt,
                "모바일검색량": mo_cnt,
                "총검색량": tot_cnt,
                "검색량상태": status_ko,
                "검색량상태코드": status_code,
                "경쟁정도": str(item.get("compIdx") or "-"),
            }
        )

    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.sort_values(by="총검색량", ascending=False, na_position="last").reset_index(drop=True)
    return df


def get_keyword_volumes_with_meta(
    keywords: list[str],
    customer_id: str | None = None,
    access_license: str | None = None,
    secret_key: str | None = None,
    delay: float = 0.12,
    retries: int = 1,
) -> tuple[pd.DataFrame, dict]:
    """Batch-fetch monthly PC/Mobile search volumes (5 per request) with status tracking and call metadata.

    Features:
    - Case-insensitive normalized lookup (e.g. '펫캠 cctv' matches '펫캠CCTV')
    - Strict status distinction: 'ok' | 'estimated' | 'not_found' | 'api_error'
    - Never fabricates 0 on parse failure, missing result, or API error (uses None)
    - Late-discovery updating: a keyword marked 'not_found' in an earlier chunk is updated if found in a later chunk
    - Limited retry for transient 429/5xx/network errors; never retries 401/403 auth errors
    """
    customer_id = (customer_id or os.getenv("NAVER_AD_CUSTOMER_ID") or "").strip()
    access_license = (access_license or os.getenv("NAVER_AD_ACCESS_LICENSE") or "").strip()
    secret_key = (secret_key or os.getenv("NAVER_AD_SECRET_KEY") or "").strip()

    if not all([customer_id, access_license, secret_key]):
        raise ValueError("왼쪽 사이드바에서 네이버 검색광고 API 키 3개를 먼저 입력하고 저장해주세요.")

    norm_to_query: dict[str, str] = {}
    for kw in keywords:
        raw_clean = kw.replace(" ", "").strip()
        norm_key = raw_clean.lower()
        if norm_key and norm_key not in norm_to_query:
            norm_to_query[norm_key] = raw_clean

    norm_list = list(norm_to_query.keys())
    cols = ["키워드_정규화", "PC검색량", "모바일검색량", "총검색량", "검색량상태", "검색량상태코드", "경쟁정도", "오류메시지"]
    meta: dict = {"api_calls": 0, "failed_chunks": 0, "errors": []}
    if not norm_list:
        return pd.DataFrame(columns=cols), meta

    uri = "/keywordstool"
    method = "GET"
    results: dict[str, dict] = {}

    for start in range(0, len(norm_list), 5):
        chunk_norms = norm_list[start : start + 5]
        chunk_queries = [norm_to_query[n] for n in chunk_norms]

        chunk_items: list[dict] | None = None
        last_err: str = ""
        for attempt in range(retries + 1):
            try:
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
                    "hintKeywords": ",".join(chunk_queries),
                    "showDetail": "1",
                }
                meta["api_calls"] += 1
                response = requests.get(f"{BASE_URL}{uri}", headers=headers, params=params, timeout=15)
                if response.status_code == 200:
                    payload = response.json()
                    kw_list = payload.get("keywordList") if isinstance(payload, dict) else None
                    if not isinstance(kw_list, list):
                        last_err = "응답 형식 오류 (keywordList 누락)"
                    else:
                        chunk_items = kw_list
                        break
                elif response.status_code in (401, 403):
                    raise RuntimeError(f"네이버 검색광고 API 인증 오류 ({response.status_code}): {response.text}")
                else:
                    last_err = f"HTTP {response.status_code}"
                    if not _is_retryable_status(response.status_code):
                        break
            except RuntimeError:
                raise
            except Exception as exc:
                last_err = str(exc)

            if attempt < retries:
                time.sleep(0.4 * (attempt + 1))

        if chunk_items is None:
            meta["failed_chunks"] += 1
            meta["errors"].append(f"검색광고 청크({', '.join(chunk_queries)}) 실패: {last_err}")
            for n in chunk_norms:
                # Don't overwrite already-resolved ok/estimated record from a prior chunk
                if n not in results or results[n]["검색량상태코드"] == "not_found":
                    results[n] = {
                        "키워드_정규화": norm_to_query[n],
                        "PC검색량": None,
                        "모바일검색량": None,
                        "총검색량": None,
                        "검색량상태": f"API오류({last_err})" if last_err else "API오류",
                        "검색량상태코드": "api_error",
                        "경쟁정도": "-",
                        "오류메시지": last_err,
                    }
        else:
            for item in chunk_items:
                if not isinstance(item, dict):
                    continue
                rel_norm = str(item.get("relKeyword") or "").replace(" ", "").lower()
                if rel_norm not in norm_to_query:
                    continue
                existing = results.get(rel_norm)
                # Allow updating if not yet present OR previously marked not_found/api_error (late discovery!)
                if existing is not None and existing["검색량상태코드"] in ("ok", "estimated"):
                    continue
                pc_cnt, pc_st = _parse_count_with_status(item.get("monthlyPcQcCnt"))
                mo_cnt, mo_st = _parse_count_with_status(item.get("monthlyMobileQcCnt"))
                tot_cnt, status_code, status_ko = _combine_pc_mo_status(pc_cnt, pc_st, mo_cnt, mo_st)
                results[rel_norm] = {
                    "키워드_정규화": norm_to_query[rel_norm],
                    "PC검색량": pc_cnt,
                    "모바일검색량": mo_cnt,
                    "총검색량": tot_cnt,
                    "검색량상태": status_ko,
                    "검색량상태코드": status_code,
                    "경쟁정도": str(item.get("compIdx") or "-"),
                    "오류메시지": "숫자 파싱 실패" if status_code == "api_error" else "",
                }

            for n in chunk_norms:
                if n not in results:
                    results[n] = {
                        "키워드_정규화": norm_to_query[n],
                        "PC검색량": None,
                        "모바일검색량": None,
                        "총검색량": None,
                        "검색량상태": "미확인",
                        "검색량상태코드": "not_found",
                        "경쟁정도": "-",
                        "오류메시지": "",
                    }

        if start + 5 < len(norm_list) and delay > 0:
            time.sleep(delay)

    ordered_rows = [results[n] for n in norm_list if n in results]
    return pd.DataFrame(ordered_rows, columns=cols), meta


def get_keyword_volumes(
    keywords: list[str],
    customer_id: str | None = None,
    access_license: str | None = None,
    secret_key: str | None = None,
    delay: float = 0.12,
    retries: int = 1,
) -> pd.DataFrame:
    """Backward-compatible wrapper returning the batch volume DataFrame."""
    df, _ = get_keyword_volumes_with_meta(
        keywords=keywords,
        customer_id=customer_id,
        access_license=access_license,
        secret_key=secret_key,
        delay=delay,
        retries=retries,
    )
    return df
