import re
import time
from html.parser import HTMLParser
import pandas as pd
import requests

PC_SERP_URL = "https://search.naver.com/search.naver"
MO_SERP_URL = "https://m.search.naver.com/search.naver"

PC_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
    "Referer": "https://www.naver.com/",
}

MO_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) "
        "Version/17.0 Mobile/15E148 Safari/604.1"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9",
    "Referer": "https://m.naver.com/",
}

_VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img",
    "input", "link", "meta", "param", "source", "track", "wbr",
}

_NOISE_TITLES = {"더보기", "안내", "관련 광고", "클립", "이미지", "뉴스", "인플루언서"}

_FEED_SUFFIX_MAP = {
    "b": "블로그",
    "c": "카페",
    "w": "웹사이트",
    "k": "지식iN",
    "v": "동영상",
    "p": "포스트",
}


class _SerpContainerParser(HTMLParser):
    """Extract direct child blocks of Naver SERP main container (#main_pack or #ct)."""

    def __init__(self, target_ids: tuple[str, ...]):
        super().__init__()
        self.target_ids = set(target_ids)
        self.in_target = False
        self.target_depth = 0
        self.cur_depth = 0
        self.in_ignored = 0
        self.blocks: list[dict] = []
        self.cur_block: dict | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_d = {k: (v or "") for k, v in attrs}
        if tag in ("script", "style", "svg"):
            self.in_ignored += 1

        if not self.in_target:
            if attrs_d.get("id") in self.target_ids:
                self.in_target = True
                self.target_depth = self.cur_depth
                self.cur_depth += 1
                return
            if tag not in _VOID_TAGS:
                self.cur_depth += 1
            return

        rel_depth = self.cur_depth - self.target_depth
        if rel_depth == 1:
            self.cur_block = {
                "tag": tag,
                "id": attrs_d.get("id", ""),
                "class": attrs_d.get("class", ""),
                "data": {k: v for k, v in attrs_d.items() if k.startswith("data-")},
                "headings": [],
                "capture_h": False,
                "h_buf": [],
            }
        elif self.cur_block is not None:
            cls = attrs_d.get("class", "")
            if tag in ("h2", "h3") or any(
                token in cls
                for token in (
                    "api_title",
                    "sds-comps-text-type-headline",
                    "fds-comps-header-headline",
                    "tit_area",
                )
            ):
                self.cur_block["capture_h"] = True
                self.cur_block["h_buf"] = []
            for dk in (
                "data-slog-container",
                "data-nlog-area",
                "data-laim-exp-id",
                "data-dss-logarea",
                "data-meta-area",
                "data-meta-ssuid",
                "data-block-id",
            ):
                if dk in attrs_d and dk not in self.cur_block["data"]:
                    self.cur_block["data"][dk] = attrs_d[dk]

        if tag not in _VOID_TAGS:
            self.cur_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "svg") and self.in_ignored > 0:
            self.in_ignored -= 1
        if tag in _VOID_TAGS:
            return
        self.cur_depth -= 1
        if not self.in_target:
            return
        rel_depth = self.cur_depth - self.target_depth
        if self.cur_block is not None and self.cur_block["capture_h"]:
            txt = re.sub(r"\s+", " ", "".join(self.cur_block["h_buf"])).strip()
            if txt and len(txt) <= 80 and txt not in self.cur_block["headings"]:
                self.cur_block["headings"].append(txt)
            self.cur_block["capture_h"] = False
            self.cur_block["h_buf"] = []
        if rel_depth == 1 and self.cur_block is not None:
            self.blocks.append(self.cur_block)
            self.cur_block = None
        elif rel_depth == 0:
            self.in_target = False

    def handle_data(self, data: str) -> None:
        if not self.in_target or self.cur_block is None or self.in_ignored > 0:
            return
        if self.cur_block["capture_h"]:
            self.cur_block["h_buf"].append(data)


def _decode_feed_mix(slog_id: str) -> list[str]:
    if "*" not in slog_id:
        return []
    suffix = slog_id.split("*", 1)[1].lower()
    found: list[str] = []
    for ch, label in _FEED_SUFFIX_MAP.items():
        if ch in suffix and label not in found:
            found.append(label)
    return found


def _first_meaningful_heading(headings: list[str]) -> str:
    for h in headings:
        cleaned = h.replace("플레이스 검색결과 안내", "").replace("안내", "").strip()
        if cleaned and cleaned not in _NOISE_TITLES and len(cleaned) >= 2:
            return cleaned
    return ""


def _classify_block(block: dict, slog_id: str) -> dict | None:
    tag = block["tag"]
    bid = block["id"]
    cls = block["class"]
    data = block["data"]
    headings = block["headings"]

    # Skip technical / invisible / pagination nodes
    if tag == "script":
        return None
    if bid == "snb" or bid.startswith("S:"):
        return None
    if "_scrollLog" in cls or "ct_feed_wrap" in cls or "api_sc_page_wrap" in cls or "sp_page" in cls:
        return None

    ssuid = data.get("data-meta-ssuid", "").lower()
    area = (
        data.get("data-meta-area")
        or data.get("data-slog-container")
        or data.get("data-nlog-area")
        or data.get("data-laim-exp-id")
        or slog_id
        or ""
    )
    block_id = data.get("data-block-id", "").lower()
    heading = _first_meaningful_heading(headings)

    if area in ("opt", "pag") or ssuid == "qra" or area.startswith("kwX_"):
        return None

    # 1. Unified UGC/Web Feed (check before review/ad checks so nested card attrs don't override)
    if "spw_fsolid" in cls or area.startswith(("urB_bo", "urB_b1", "urB_b2", "urB_b3", "urB_co")):
        mix = _decode_feed_mix(slog_id)
        return {
            "name": "인기글 · 통합 피드",
            "category": "블로그/UGC" if (not mix or "블로그" in mix or "카페" in mix) else "웹/정보",
            "detail": " · ".join(mix) if mix else (heading or "블로그·카페·웹 피드"),
            "is_feed": True,
            "feed_mix": mix,
        }

    # 2. Brand Search / Powerlink / Ads
    if area.startswith("brd_") or "브랜드검색" in headings:
        return {"name": "브랜드검색", "category": "광고", "detail": "공식 브랜드검색 광고", "is_feed": False, "feed_mix": []}

    if area.startswith("pwl") or "ad_light_mode" in cls:
        return {"name": "파워링크", "category": "광고", "detail": "검색 광고 영역", "is_feed": False, "feed_mix": []}

    if area.startswith("ugB_pk") or "powercontents" in block_id:
        return {
            "name": "브랜드 콘텐츠 (파워콘텐츠)",
            "category": "광고",
            "detail": heading or "브랜드/파워콘텐츠",
            "is_feed": False,
            "feed_mix": [],
        }

    # 2. Place / Local
    if bid == "place-app-root" or area.startswith(("nmb_", "nop_", "plc_", "mpl_")):
        if "새로 오픈했어요" in headings or area.startswith("nop_"):
            return {"name": "플레이스 (신규 오픈)", "category": "플레이스", "detail": "새로 오픈했어요", "is_feed": False, "feed_mix": []}
        return {"name": "네이버 플레이스", "category": "플레이스", "detail": "지도·업체 리스트", "is_feed": False, "feed_mix": []}

    # 3. Shopping
    if area.startswith(("shp_", "shs_")) or bid.startswith(("shp_", "shs_")):
        detail = heading or ("네이버플러스 스토어" if area.startswith("shs_") else "네이버 쇼핑")
        name = "네이버플러스 스토어" if area.startswith("shs_") else "네이버 쇼핑"
        return {"name": name, "category": "쇼핑", "detail": detail, "is_feed": False, "feed_mix": []}

    # 4. AI Briefing / Related Questions
    if area.startswith("seL_") or any("AI 브리핑" in h for h in headings):
        sub = [h for h in headings if "AI 브리핑" not in h]
        return {"name": "AI 브리핑", "category": "AI/정보", "detail": sub[0] if sub else "AI 요약 응답", "is_feed": False, "feed_mix": []}

    if ssuid == "fuq" or area.startswith("fqL_") or "related-questions" in block_id:
        sub = [h for h in headings if h != "관련질문"]
        return {"name": "AI 관련질문", "category": "AI/정보", "detail": sub[0] if sub else "관련질문 요약", "is_feed": False, "feed_mix": []}

    # 5. SmartBlock / IntentBlock (Blog / UGC topic blocks)
    if ssuid == "intentblock" or area.startswith("ubB_") or "ugc_experience" in block_id:
        return {
            "name": "스마트블록 (인기주제)",
            "category": "블로그/UGC",
            "detail": heading or "주제별 UGC 블록",
            "is_feed": False,
            "feed_mix": ["블로그"],
        }

    # 6. Influencer
    if ssuid == "influencer" or area.startswith("ink_") or "influencer" in block_id:
        return {"name": "인플루언서", "category": "블로그/UGC", "detail": "네이버 인플루언서 콘텐츠", "is_feed": False, "feed_mix": ["블로그"]}

    # 8. Clip / Video
    if ssuid == "clip" or area.startswith("vdB_cp") or "clip" in block_id:
        return {"name": "네이버 클립", "category": "미디어/뉴스", "detail": "숏폼 영상", "is_feed": False, "feed_mix": []}

    if ssuid == "video" or area.startswith("vdB_") or "video" in block_id:
        return {"name": "동영상", "category": "미디어/뉴스", "detail": heading or "동영상 결과", "is_feed": False, "feed_mix": []}

    # 9. News
    if ssuid == "news" or area.startswith("nws_") or "news" in block_id:
        return {"name": "뉴스", "category": "미디어/뉴스", "detail": "언론사 뉴스", "is_feed": False, "feed_mix": []}

    # 10. Image
    if ssuid == "image" or area.startswith("urB_im") or "image" in block_id:
        return {"name": "이미지", "category": "미디어/뉴스", "detail": "이미지 갤러리", "is_feed": False, "feed_mix": []}

    # 11. Knowledge / Kin / Snippet / Encyclopedia
    if ssuid == "kin" or area.startswith("kin_"):
        return {"name": "지식iN", "category": "블로그/UGC", "detail": heading or "Q&A 결과", "is_feed": False, "feed_mix": []}

    if data.get("data-dss-logarea") or slog_id.startswith("nco_") or "_fe_kin_snippet" in cls:
        return {"name": "지식스니펫 · 요약정보", "category": "AI/정보", "detail": heading or "공식 요약 카드", "is_feed": False, "feed_mix": []}

    if ssuid == "web" or area.startswith("web_"):
        return {"name": "웹사이트", "category": "웹/정보", "detail": heading or "웹문서 검색결과", "is_feed": False, "feed_mix": []}

    # Fallback for any other visible section with an explicit heading
    if heading:
        return {"name": heading, "category": "기타", "detail": area or "-", "is_feed": False, "feed_mix": []}

    return None


def parse_serp_sections(html_text: str, device: str = "pc") -> dict:
    """Parse ordered Naver SERP sections and compute SEO visibility summary."""
    target_ids = ("main_pack",) if device == "pc" else ("ct", "main_pack")
    parser = _SerpContainerParser(target_ids)
    parser.feed(html_text)

    raw_items: list[dict] = []
    blocks = parser.blocks

    for idx, block in enumerate(blocks):
        # Peek ahead for the immediately following _scrollLog marker
        slog_id = ""
        for j in range(idx + 1, min(idx + 5, len(blocks))):
            nxt = blocks[j]
            if "_scrollLog" in nxt["class"]:
                slog_id = nxt["data"].get("data-slog-id", "")
                break
            if nxt["tag"] != "script":
                break

        classified = _classify_block(block, slog_id)
        if classified is None:
            continue

        # Merge consecutive unified feed blocks into one clean entry with combined mix
        if classified["is_feed"] and raw_items and raw_items[-1]["is_feed"]:
            prev = raw_items[-1]
            prev["feed_count"] += 1
            for m in classified["feed_mix"]:
                if m not in prev["feed_mix"]:
                    prev["feed_mix"].append(m)
            if "블로그" in prev["feed_mix"] or "카페" in prev["feed_mix"]:
                prev["category"] = "블로그/UGC"
            mix_str = " · ".join(prev["feed_mix"]) if prev["feed_mix"] else "블로그·카페·웹"
            prev["detail"] = f"{mix_str} ({prev['feed_count']}개 블록)"
        else:
            classified["feed_count"] = 1
            raw_items.append(classified)

    rows = []
    first_blog_rank: int | None = None
    has_smartblock = False
    has_ai_briefing = False
    has_shopping = False
    has_place = False
    ad_count = 0

    for rank, item in enumerate(raw_items, start=1):
        name = item["name"]
        cat = item["category"]
        rows.append(
            {
                "순서": rank,
                "섹션": name,
                "구분": cat,
                "상세 내용 / 구성": item["detail"],
            }
        )
        if cat == "광고":
            ad_count += 1
        if cat == "블로그/UGC" and first_blog_rank is None:
            first_blog_rank = rank
        if "스마트블록" in name:
            has_smartblock = True
        if "AI 브리핑" in name:
            has_ai_briefing = True
        if cat == "쇼핑":
            has_shopping = True
        if cat == "플레이스":
            has_place = True

    df = pd.DataFrame(rows, columns=["순서", "섹션", "구분", "상세 내용 / 구성"])
    return {
        "device": device,
        "sections_df": df,
        "total_sections": len(rows),
        "first_blog_rank": first_blog_rank,
        "has_smartblock": has_smartblock,
        "has_ai_briefing": has_ai_briefing,
        "has_shopping": has_shopping,
        "has_place": has_place,
        "ad_count": ad_count,
    }


def fetch_naver_serp_sections(
    keyword: str,
    device: str = "pc",
    timeout: int = 15,
) -> dict:
    """Fetch and parse live Naver integrated search section layout for PC or Mobile."""
    kw = keyword.strip()
    if not kw:
        return parse_serp_sections("", device=device)

    if device == "mobile":
        url = MO_SERP_URL
        headers = MO_HEADERS
        params = {"where": "m", "query": kw}
    else:
        url = PC_SERP_URL
        headers = PC_HEADERS
        params = {"where": "nexearch", "query": kw}

    response = requests.get(url, headers=headers, params=params, timeout=timeout)
    if response.status_code != 200:
        raise RuntimeError(
            f"네이버 통합검색 조회 오류 ({response.status_code}): 요청이 일시적으로 제한되었습니다."
        )
    return parse_serp_sections(response.text, device=device)


def compare_pc_mobile_serp(keyword: str, delay: float = 0.15) -> dict:
    """Fetch both PC and Mobile Naver SERP section layouts for side-by-side comparison."""
    pc_res = fetch_naver_serp_sections(keyword, device="pc")
    if delay > 0:
        time.sleep(delay)
    mo_res = fetch_naver_serp_sections(keyword, device="mobile")
    return {"pc": pc_res, "mobile": mo_res}
