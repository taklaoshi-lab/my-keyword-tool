import os
import requests

DEFAULT_BLOG_SEARCH_URL = "https://naverapihub.apigw.ntruss.com/search/v1/blog"
DEFAULT_CAFE_SEARCH_URL = "https://naverapihub.apigw.ntruss.com/search/v1/cafearticle"


def _validate_ncp_credentials(client_id: str, client_secret: str) -> list[str]:
    """Check common NCP NAVER API HUB credential input mistakes without exposing secrets."""
    warnings: list[str] = []

    if "@" in client_id or "." in client_id or not client_id.isalnum():
        warnings.append(
            "NCP Client ID에 영문/숫자 외 특수문자(`@`, `.` 등)가 포함되어 있습니다. "
            "네이버·NCP 로그인 아이디(이메일)가 아니라 "
            "`NAVER API HUB > Application > 인증 정보`의 **Client ID**(보통 영문/숫자 10자리)를 입력해주세요."
        )
    elif len(client_id) != 10:
        warnings.append(
            f"NCP Client ID 길이({len(client_id)}자)가 일반적인 값(10자)과 다릅니다. "
            "`NAVER API HUB > Application > 인증 정보`의 **Client ID**인지 확인해주세요."
        )

    if not client_secret.isalnum():
        warnings.append(
            "NCP Client Secret에 영문/숫자 외 특수문자가 포함되어 있습니다. "
            "로그인 비밀번호가 아니라 `NAVER API HUB > Application > 인증 정보`의 **Client Secret**(보통 영문/숫자 40자리)을 입력해주세요."
        )
    elif len(client_secret) < 20:
        warnings.append(
            f"NCP Client Secret 길이({len(client_secret)}자)가 일반적인 값(40자)보다 짧습니다. "
            "`NAVER API HUB > Application > 인증 정보`의 **Client Secret**인지 확인해주세요."
        )

    return warnings


def _format_api_error(status_code: int, response_text: str) -> str:
    base = f"NCP 블로그 검색 API 오류 ({status_code}): {response_text}"
    if status_code == 401:
        if "Authentication information are missing" in response_text:
            return (
                f"{base}\n\n"
                "원인 안내: 입력된 Client ID/Secret 형식이 NCP API Gateway 인증키 규격과 달라 인증 헤더가 인식되지 않았습니다. "
                "로그인 아이디/비밀번호가 자동완성으로 들어갔는지 확인하고, "
                "NCP 콘솔 `NAVER API HUB > Application > 인증 정보`의 Client ID(영문/숫자 10자리)와 Client Secret(영문/숫자 40자리)을 다시 복사해 저장해주세요."
            )
        if '"errorCode":"210"' in response_text or "Permission Denied" in response_text:
            return (
                f"{base}\n\n"
                "원인 안내: 인증키는 인식되었지만 해당 Application에 `NAVER 검색 - 블로그` API 권한이 없거나 호출 한도를 초과했습니다."
            )
        return (
            f"{base}\n\n"
            "원인 안내: NCP API Gateway에 요청은 도달했으나 Client ID 또는 Client Secret이 일치하지 않습니다. "
            "(구 네이버 개발자센터 키나 NCP 계정 Access Key가 아닌 `NAVER API HUB > Application > 인증 정보`의 키를 사용해야 합니다.)"
        )
    if status_code == 404:
        return (
            f"{base}\n\n"
            f"원인 안내: API URL이 잘못되었습니다. 고급 설정의 URL을 `{DEFAULT_BLOG_SEARCH_URL}`로 맞춰주세요."
        )
    return base


def test_ncp_connection(
    client_id: str | None = None,
    client_secret: str | None = None,
    endpoint_url: str | None = None,
) -> dict:
    """Run a lightweight connectivity and credential diagnostic against NCP Blog Search API."""
    cid = (client_id or os.getenv("NCP_CLIENT_ID") or "").strip()
    csec = (client_secret or os.getenv("NCP_CLIENT_SECRET") or "").strip()
    url = (endpoint_url or os.getenv("NCP_BLOG_SEARCH_URL") or DEFAULT_BLOG_SEARCH_URL).strip()

    if not all([cid, csec]):
        return {
            "ok": False,
            "status_code": None,
            "total": None,
            "warnings": [],
            "message": "NCP Client ID와 Client Secret을 모두 입력해주세요.",
        }

    warnings = _validate_ncp_credentials(cid, csec)

    headers = {
        "X-NCP-APIGW-API-KEY-ID": cid,
        "X-NCP-APIGW-API-KEY": csec,
    }
    params = {
        "query": "테스트",
        "display": 1,
    }

    try:
        response = requests.get(url, headers=headers, params=params, timeout=15)
    except requests.RequestException as exc:
        return {
            "ok": False,
            "status_code": None,
            "total": None,
            "warnings": warnings,
            "message": f"네트워크 연결 오류: {exc}",
        }

    if response.status_code == 200:
        total = int(response.json().get("total", 0))
        return {
            "ok": True,
            "status_code": 200,
            "total": total,
            "warnings": [],
            "message": f"NCP 블로그 검색 API 연결 성공! ('테스트' 문서수 {total:,}건 확인)",
        }

    return {
        "ok": False,
        "status_code": response.status_code,
        "total": None,
        "warnings": warnings,
        "message": _format_api_error(response.status_code, response.text),
    }


def get_blog_doc_count(
    keyword: str,
    client_id: str | None = None,
    client_secret: str | None = None,
    endpoint_url: str | None = None,
) -> int:
    client_id = (client_id or os.getenv("NCP_CLIENT_ID") or "").strip()
    client_secret = (client_secret or os.getenv("NCP_CLIENT_SECRET") or "").strip()
    url = (endpoint_url or os.getenv("NCP_BLOG_SEARCH_URL") or DEFAULT_BLOG_SEARCH_URL).strip()

    if not all([client_id, client_secret]):
        raise ValueError("왼쪽 사이드바에서 NCP Client ID와 Client Secret을 입력하고 저장해주세요.")

    headers = {
        "X-NCP-APIGW-API-KEY-ID": client_id,
        "X-NCP-APIGW-API-KEY": client_secret,
    }
    params = {
        "query": keyword,
        "display": 1,
    }

    response = requests.get(url, headers=headers, params=params, timeout=15)
    if response.status_code != 200:
        raise RuntimeError(_format_api_error(response.status_code, response.text))

    return int(response.json().get("total", 0))


def get_cafe_doc_count(
    keyword: str,
    client_id: str | None = None,
    client_secret: str | None = None,
    endpoint_url: str | None = None,
) -> int | None:
    """Return total Naver Cafe document count via NCP API if Cafe Search is enabled, else None."""
    cid = (client_id or os.getenv("NCP_CLIENT_ID") or "").strip()
    csec = (client_secret or os.getenv("NCP_CLIENT_SECRET") or "").strip()
    url = (endpoint_url or os.getenv("NCP_CAFE_SEARCH_URL") or DEFAULT_CAFE_SEARCH_URL).strip()

    if not all([cid, csec]):
        return None

    headers = {
        "X-NCP-APIGW-API-KEY-ID": cid,
        "X-NCP-APIGW-API-KEY": csec,
    }
    params = {
        "query": keyword,
        "display": 1,
    }

    try:
        response = requests.get(url, headers=headers, params=params, timeout=12)
        if response.status_code == 200:
            return int(response.json().get("total", 0))
    except requests.RequestException:
        return None
    return None


def test_ncp_cafe_connection(
    client_id: str | None = None,
    client_secret: str | None = None,
    endpoint_url: str | None = None,
) -> dict:
    """Test whether NCP NAVER API HUB Cafe Article Search API is enabled on this Application."""
    cid = (client_id or os.getenv("NCP_CLIENT_ID") or "").strip()
    csec = (client_secret or os.getenv("NCP_CLIENT_SECRET") or "").strip()
    url = (endpoint_url or os.getenv("NCP_CAFE_SEARCH_URL") or DEFAULT_CAFE_SEARCH_URL).strip()

    if not all([cid, csec]):
        return {"ok": False, "message": "NCP Client ID와 Client Secret을 먼저 입력해주세요."}

    try:
        response = requests.get(
            url,
            headers={
                "X-NCP-APIGW-API-KEY-ID": cid,
                "X-NCP-APIGW-API-KEY": csec,
            },
            params={"query": "테스트", "display": 1},
            timeout=15,
        )
    except requests.RequestException as exc:
        return {"ok": False, "message": f"네트워크 연결 오류: {exc}"}

    if response.status_code == 200:
        total = int(response.json().get("total", 0))
        return {
            "ok": True,
            "message": f"NCP 카페글 검색 API 연결 성공! ('테스트' 카페 누적 문서수 {total:,}건 확인)",
        }

    if response.status_code == 401 and "활성화되어 있지 않습니다" in response.text:
        return {
            "ok": False,
            "message": (
                "현재 NCP Application에 '카페글 검색' API가 꺼져 있습니다. "
                "NCP 콘솔 → NAVER API HUB → Application → [변경]에서 "
                "**검색 > 카페글** 체크박스를 켜고 저장하면 자동으로 카페 누적 문서수가 연동됩니다."
            ),
        }

    return {
        "ok": False,
        "message": f"NCP 카페글 검색 API 오류 ({response.status_code}): {response.text[:250]}",
    }
