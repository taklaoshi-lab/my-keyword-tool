"""AI-ready CLI entrypoint for my-keyword-tool (Streamlit-free, pure JSON stdout).

Exit codes:
  0 - Complete success (`status == "success"`)
  2 - Partial success (`status == "partial_success"`)
  1 - Fatal error / invalid arguments (`status == "error"`)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from typing import Any

# Ensure project root is importable regardless of current working directory
_PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
if _PROJECT_DIR not in sys.path:
    sys.path.insert(0, _PROJECT_DIR)

# Enforce UTF-8 on Windows PowerShell / redirected pipes
for _stream in (sys.stdout, sys.stderr, sys.stdin):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

from services.history_store import DEFAULT_DB_PATH
from services.keyword_analysis import (
    DEFAULT_CACHE_TTL,
    SCHEMA_VERSION,
    now_iso,
    run_autocomplete_analysis,
    run_batch_analysis,
    run_detail_analysis,
    run_health_check,
    run_history_query,
    run_related_analysis,
    run_serp_analysis,
    run_trend_analysis,
    run_volume_analysis,
    sanitize_json_value,
)
from services.keyword_scoring import SCORING_VERSION


def parse_max_age(raw: str | None) -> int | None:
    """Parse duration string ('3600', '30m', '6h', '1d') into integer seconds."""
    if raw is None or not str(raw).strip():
        return None
    s = str(raw).strip().lower()
    m = re.match(r"^(\d+)\s*([smhd]?)$", s)
    if not m:
        raise ValueError(f"잘못된 --max-age 형식입니다: '{raw}' (예: 1800, 30m, 6h, 1d)")
    val = int(m.group(1))
    unit = m.group(2) or "s"
    mult = {"s": 1, "m": 60, "h": 3600, "d": 86400}[unit]
    return val * mult


def _split_text_keywords(text: str) -> list[str]:
    return [tok.strip() for tok in re.split(r"[\r\n,]+", text or "") if tok.strip()]


def _parse_json_keywords(text: str) -> list[str]:
    data = json.loads(text)
    if isinstance(data, list):
        out: list[str] = []
        for item in data:
            if isinstance(item, str) and item.strip():
                out.append(item.strip())
            elif isinstance(item, dict) and str(item.get("keyword") or "").strip():
                out.append(str(item["keyword"]).strip())
        return out
    if isinstance(data, dict):
        if isinstance(data.get("keywords"), list):
            return [str(k).strip() for k in data["keywords"] if str(k).strip()]
        if str(data.get("keyword") or "").strip():
            return [str(data["keyword"]).strip()]
    raise ValueError("JSON 입력은 문자열 배열 또는 {'keywords': [...]} 형식이어야 합니다.")


def collect_input_keywords(args: argparse.Namespace) -> list[str]:
    """Collect keywords from positional args, --file (.txt/.json), and/or --stdin."""
    collected: list[str] = []

    pos = getattr(args, "keywords", None)
    if isinstance(pos, list):
        for raw in pos:
            collected.extend(_split_text_keywords(raw))
    elif isinstance(pos, str) and pos.strip():
        collected.extend(_split_text_keywords(pos))

    file_path = getattr(args, "file", None)
    if file_path:
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"입력 파일을 찾을 수 없습니다: {file_path}")
        with open(file_path, "r", encoding="utf-8-sig") as f:
            raw_text = f.read()
        stripped = raw_text.strip()
        if file_path.lower().endswith(".json") or stripped.startswith(("[", "{")):
            collected.extend(_parse_json_keywords(stripped))
        else:
            collected.extend(_split_text_keywords(raw_text))

    if getattr(args, "stdin", False):
        raw_stdin = sys.stdin.read()
        stripped = raw_stdin.strip()
        if stripped:
            if stripped.startswith(("[", "{")):
                collected.extend(_parse_json_keywords(stripped))
            else:
                collected.extend(_split_text_keywords(raw_stdin))

    return collected


def _build_help_payload() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "scoring_version": SCORING_VERSION,
        "command": "help",
        "status": "success",
        "analyzed_at": now_iso(),
        "summary": {"available_commands": 10},
        "results": [
            {
                "name": "volume",
                "description": "다중 키워드의 네이버 월간 검색량·광고경쟁정도만 경량 조회 (블로그/카페/SERP 생략)",
                "usage": 'python keyword_cli.py volume "펫캠,홈캠,무선 홈캠"',
                "options": ["--file", "--stdin", "--force-refresh", "--max-age", "--output", "--compact"],
            },
            {
                "name": "related",
                "description": "네이버 검색광고 연관 키워드 및 검색량 수집",
                "usage": 'python keyword_cli.py related "홈캠" --limit 50 --only-containing',
                "options": ["--limit", "--only-containing", "--force-refresh", "--max-age", "--output"],
            },
            {
                "name": "autocomplete",
                "description": "네이버 자동완성 키워드 수집 (기본 10개 / --expand ㄱ~ㅎ 초성 확장)",
                "usage": 'python keyword_cli.py autocomplete "홈캠" --expand',
                "options": ["--expand", "--limit", "--force-refresh", "--max-age", "--output"],
            },
            {
                "name": "batch",
                "description": "다중 키워드 경쟁력 일괄 분석 (level: volume|basic|standard, 50개 초과 자동 분할)",
                "usage": 'python keyword_cli.py batch "펫캠,신생아 홈캠,무선 홈캠" --level standard',
                "options": ["--level", "--file", "--stdin", "--force-refresh", "--max-age", "--no-save", "--output", "--compact"],
            },
            {
                "name": "detail",
                "description": "개별 키워드 종합 상세 분석 (검색량·블로그30일·카페30일·SERP·상위 TOP10·종합등급·품질경고)",
                "usage": 'python keyword_cli.py detail "펫캠"',
                "options": ["--related-limit", "--no-related", "--no-autocomplete", "--no-cafe", "--no-serp", "--force-refresh", "--max-age", "--no-save", "--output", "--compact"],
            },
            {
                "name": "serp",
                "description": "PC·모바일 네이버 통합검색 섹션 배치 독립 조회",
                "usage": 'python keyword_cli.py serp "펫캠"',
                "options": ["--force-refresh", "--max-age", "--output"],
            },
            {
                "name": "trend",
                "description": "네이버 데이터랩 검색어 트렌드 조회 (최대 5개 키워드)",
                "usage": 'python keyword_cli.py trend "펫캠,홈캠" --period 1년 --unit month',
                "options": ["--period", "--unit", "--device", "--gender", "--force-refresh", "--max-age", "--output"],
            },
            {
                "name": "history",
                "description": "SQLite 영구 조사 기록 조회 (키워드·기간·구분·ID 상세)",
                "usage": 'python keyword_cli.py history --keyword "홈캠" --days 30',
                "options": ["--keyword", "--days", "--mode", "--limit", "--id", "--output"],
            },
            {
                "name": "health",
                "description": "API 키 설정 여부(값 미노출), 라이브러리, DB 접근성, 선택적 연결 테스트",
                "usage": "python keyword_cli.py health --test-connections",
                "options": ["--test-connections", "--output"],
            },
            {
                "name": "help",
                "description": "사용 가능한 명령어·옵션·종료코드·캐시 기본 정책을 JSON으로 출력",
                "usage": "python keyword_cli.py help",
                "options": ["--output"],
            },
        ],
        "exit_codes": {"0": "success", "2": "partial_success", "1": "error"},
        "default_cache_ttl_seconds": DEFAULT_CACHE_TTL,
        "warnings": [],
        "errors": [],
    }


def _add_common_flags(p: argparse.ArgumentParser, include_cache: bool = True, include_save: bool = False) -> None:
    if include_cache:
        p.add_argument("--force-refresh", action="store_true", help="캐시를 무시하고 실시간 재조회")
        p.add_argument("--max-age", type=str, default=None, help="캐시 허용 최대 경과시간 (예: 1800, 30m, 6h, 1d)")
    if include_save:
        p.add_argument("--no-save", action="store_true", help="SQLite search_history에 조사 기록을 저장하지 않음")
    p.add_argument("--output", "-o", type=str, default=None, help="결과 JSON을 저장할 파일 경로")
    p.add_argument("--compact", action="store_true", help="부가 상세 필드를 줄인 경량 JSON 출력")
    p.add_argument("--db", type=str, default=DEFAULT_DB_PATH, help=argparse.SUPPRESS)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="keyword_cli.py",
        description="나만의 키워드 분석기 AI 전용 CLI (stdout=순수 JSON, stderr=로그)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # volume
    p_vol = sub.add_parser("volume", help="다중 키워드 검색량만 경량 조회")
    p_vol.add_argument("keywords", nargs="*", help="키워드 (쉼표/줄바꿈 또는 복수 인자)")
    p_vol.add_argument("--file", "-f", type=str, default=None, help="UTF-8 텍스트 또는 JSON 입력 파일")
    p_vol.add_argument("--stdin", action="store_true", help="표준 입력(stdin)에서 키워드 읽기")
    _add_common_flags(p_vol, include_cache=True)

    # related
    p_rel = sub.add_parser("related", help="연관 키워드 수집")
    p_rel.add_argument("keyword", type=str, help="기준 키워드")
    p_rel.add_argument("--limit", type=int, default=None, help="반환할 최대 연관 키워드 수")
    p_rel.add_argument("--only-containing", action="store_true", help="기준 키워드 단어를 모두 포함한 세부 키워드만 반환")
    _add_common_flags(p_rel, include_cache=True)

    # autocomplete
    p_ac = sub.add_parser("autocomplete", help="네이버 자동완성 키워드 수집")
    p_ac.add_argument("keyword", type=str, help="기준 키워드")
    p_ac.add_argument("--expand", action="store_true", help="ㄱ~ㅎ 초성 확장 수집")
    p_ac.add_argument("--limit", type=int, default=None, help="반환할 최대 개수")
    _add_common_flags(p_ac, include_cache=True)

    # batch
    p_bat = sub.add_parser("batch", help="다중 키워드 경쟁력 일괄 분석")
    p_bat.add_argument("keywords", nargs="*", help="키워드 (쉼표/줄바꿈 또는 복수 인자)")
    p_bat.add_argument("--level", choices=["volume", "basic", "standard"], default="standard", help="분석 수준 (기본: standard)")
    p_bat.add_argument("--file", "-f", type=str, default=None, help="UTF-8 텍스트 또는 JSON 입력 파일")
    p_bat.add_argument("--stdin", action="store_true", help="표준 입력(stdin)에서 키워드 읽기")
    p_bat.add_argument("--chunk-size", type=int, default=50, help="자동 분할 단위 (기본: 50)")
    _add_common_flags(p_bat, include_cache=True, include_save=True)

    # detail
    p_det = sub.add_parser("detail", help="개별 키워드 종합 상세 분석")
    p_det.add_argument("keyword", type=str, help="상세 분석할 단일 키워드")
    p_det.add_argument("--related-limit", type=int, default=20, help="포함할 연관 키워드 수 (기본: 20)")
    p_det.add_argument("--no-related", action="store_true", help="연관 키워드 생략")
    p_det.add_argument("--no-autocomplete", action="store_true", help="자동완성 생략")
    p_det.add_argument("--no-cafe", action="store_true", help="네이버 카페 분석 생략")
    p_det.add_argument("--no-serp", action="store_true", help="PC/MO 통합검색 섹션 배치 생략")
    _add_common_flags(p_det, include_cache=True, include_save=True)

    # serp
    p_serp = sub.add_parser("serp", help="PC·모바일 통합검색 섹션 배치 분석")
    p_serp.add_argument("keyword", type=str, help="조회 키워드")
    _add_common_flags(p_serp, include_cache=True)

    # trend
    p_tr = sub.add_parser("trend", help="네이버 데이터랩 검색 트렌드 조회 (최대 5개)")
    p_tr.add_argument("keywords", nargs="*", help="키워드 1~5개 (쉼표 또는 복수 인자)")
    p_tr.add_argument("--file", "-f", type=str, default=None, help="UTF-8 텍스트 또는 JSON 입력 파일")
    p_tr.add_argument("--stdin", action="store_true", help="표준 입력(stdin)에서 키워드 읽기")
    p_tr.add_argument("--period", type=str, default="1년", help="기간 (1개월, 3개월, 6개월, 1년, 3년)")
    p_tr.add_argument("--unit", type=str, default="month", help="단위 (date, week, month)")
    p_tr.add_argument("--device", type=str, default="", help="기기 ('', pc, mo)")
    p_tr.add_argument("--gender", type=str, default="", help="성별 ('', m, f)")
    _add_common_flags(p_tr, include_cache=True)

    # history
    p_his = sub.add_parser("history", help="기존 SQLite 조사 기록 조회")
    p_his.add_argument("--keyword", "-k", type=str, default="", help="키워드 부분 일치 필터")
    p_his.add_argument("--days", type=int, default=30, help="최근 N일 (0이면 전체 영구 기록)")
    p_his.add_argument("--mode", choices=["all", "naver", "google", "batch"], default="all", help="분석 구분 필터")
    p_his.add_argument("--limit", type=int, default=100, help="최대 반환 건수")
    p_his.add_argument("--id", dest="record_id", type=int, default=None, help="특정 기록 ID 상세 스냅샷 조회")
    _add_common_flags(p_his, include_cache=False)

    # health
    p_hl = sub.add_parser("health", help="설정·의존성·DB 및 선택적 API 연결 상태 확인")
    p_hl.add_argument("--test-connections", action="store_true", help="실제 네이버 API 연결 테스트 실행")
    _add_common_flags(p_hl, include_cache=False)

    # help
    p_hp = sub.add_parser("help", help="명령어 목록 및 스키마 정보를 JSON으로 출력")
    _add_common_flags(p_hp, include_cache=False)

    return parser


def _emit_json(payload: dict, output_path: str | None = None, compact: bool = False) -> None:
    clean = sanitize_json_value(payload)
    json_str = (
        json.dumps(clean, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        if compact
        else json.dumps(clean, ensure_ascii=False, indent=2, allow_nan=False)
    )
    if output_path:
        out_dir = os.path.dirname(os.path.abspath(output_path))
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(json_str + "\n")
    sys.stdout.write(json_str + "\n")
    sys.stdout.flush()


def _exit_code_for(payload: dict) -> int:
    st = payload.get("status")
    if st == "success":
        return 0
    if st == "partial_success":
        return 2
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 1

    cmd = args.command
    output_path = getattr(args, "output", None)
    compact = bool(getattr(args, "compact", False))
    db_path = getattr(args, "db", DEFAULT_DB_PATH)

    try:
        max_age = parse_max_age(getattr(args, "max_age", None))
        force_refresh = bool(getattr(args, "force_refresh", False))

        if cmd == "help":
            payload = _build_help_payload()
        elif cmd == "health":
            payload = run_health_check(test_connections=bool(args.test_connections), db_path=db_path)
        elif cmd == "volume":
            kws = collect_input_keywords(args)
            if not kws:
                raise ValueError("조회할 키워드를 1개 이상 입력해주세요.")
            payload = run_volume_analysis(
                keywords=kws,
                force_refresh=force_refresh,
                max_age_seconds=max_age,
                compact=compact,
                db_path=db_path,
            )
        elif cmd == "related":
            payload = run_related_analysis(
                keyword=args.keyword,
                limit=args.limit,
                only_containing=bool(args.only_containing),
                force_refresh=force_refresh,
                max_age_seconds=max_age,
                compact=compact,
                db_path=db_path,
            )
        elif cmd == "autocomplete":
            payload = run_autocomplete_analysis(
                keyword=args.keyword,
                expand_consonants=bool(args.expand),
                limit=args.limit,
                force_refresh=force_refresh,
                max_age_seconds=max_age,
                db_path=db_path,
            )
        elif cmd == "batch":
            kws = collect_input_keywords(args)
            if not kws:
                raise ValueError("일괄 분석할 키워드를 1개 이상 입력해주세요.")
            payload = run_batch_analysis(
                keywords=kws,
                level=args.level,
                force_refresh=force_refresh,
                max_age_seconds=max_age,
                save_history=not bool(args.no_save),
                chunk_size=args.chunk_size,
                compact=compact,
                db_path=db_path,
            )
        elif cmd == "detail":
            payload = run_detail_analysis(
                keyword=args.keyword,
                include_related=not bool(args.no_related),
                include_autocomplete=not bool(args.no_autocomplete),
                include_cafe=not bool(args.no_cafe),
                include_serp=not bool(args.no_serp),
                related_limit=args.related_limit,
                force_refresh=force_refresh,
                max_age_seconds=max_age,
                save_history=not bool(args.no_save),
                compact=compact,
                db_path=db_path,
            )
        elif cmd == "serp":
            payload = run_serp_analysis(
                keyword=args.keyword,
                force_refresh=force_refresh,
                max_age_seconds=max_age,
                db_path=db_path,
            )
        elif cmd == "trend":
            kws = collect_input_keywords(args)
            payload = run_trend_analysis(
                keywords=kws,
                period=args.period,
                time_unit=args.unit,
                device=args.device,
                gender=args.gender,
                force_refresh=force_refresh,
                max_age_seconds=max_age,
                db_path=db_path,
            )
        elif cmd == "history":
            eff_days = None if (args.days is not None and args.days <= 0) else args.days
            payload = run_history_query(
                keyword=args.keyword,
                days=eff_days,
                mode=args.mode,
                limit=args.limit,
                record_id=args.record_id,
                db_path=db_path,
            )
        else:
            raise ValueError(f"알 수 없는 명령어입니다: {cmd}")

        _emit_json(payload, output_path=output_path, compact=compact)
        return _exit_code_for(payload)

    except Exception as exc:
        sys.stderr.write(f"[keyword_cli error] {exc}\n")
        err_payload = {
            "schema_version": SCHEMA_VERSION,
            "scoring_version": SCORING_VERSION,
            "command": cmd,
            "status": "error",
            "analyzed_at": now_iso(),
            "summary": {"requested_count": 0, "returned_count": 0, "success_count": 0, "failed_count": 1},
            "api_usage": {"paid_apis_called": False, "calls": {}},
            "results": [],
            "warnings": [],
            "errors": [{"code": "CLI_EXECUTION_ERROR", "message": str(exc)}],
        }
        _emit_json(err_payload, output_path=output_path, compact=compact)
        return 1


if __name__ == "__main__":
    sys.exit(main())
