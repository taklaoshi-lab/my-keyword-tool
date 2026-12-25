from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any
import pandas as pd

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DB_PATH = os.path.join(_BASE_DIR, "data", "keyword_history.db")
KST = timezone(timedelta(hours=9))


@contextmanager
def _db_conn(db_path: str):
    """Open SQLite connection and guarantee explicit close() on exit (prevents Windows file locks)."""
    conn = sqlite3.connect(db_path, timeout=15)
    try:
        yield conn
    finally:
        conn.close()


def _ensure_db(db_path: str = DEFAULT_DB_PATH) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    with _db_conn(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS search_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                searched_at TEXT NOT NULL,
                mode TEXT NOT NULL,
                keyword TEXT NOT NULL,
                monthly_search INTEGER,
                blog_30d INTEGER,
                cafe_30d INTEGER,
                doc_count INTEGER,
                saturation_pct REAL,
                cpc_usd REAL,
                grade TEXT,
                score INTEGER,
                verdict TEXT,
                payload_json TEXT
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_history_searched_at ON search_history (searched_at DESC)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_history_mode_kw ON search_history (mode, keyword)"
        )
        # Separate cache table (role separation: history preserves snapshots, cache prevents redundant API calls)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS analysis_cache (
                cache_key TEXT PRIMARY KEY,
                command TEXT NOT NULL,
                keyword TEXT NOT NULL,
                options_hash TEXT NOT NULL,
                scoring_version TEXT NOT NULL,
                collected_at TEXT NOT NULL,
                payload_json TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_cache_cmd_kw ON analysis_cache (command, keyword)"
        )
        # Dual-engine comparison benchmark log (legacy NCP vs 2027-01-25 web patch)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS blog_volume_benchmarks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                measured_at TEXT NOT NULL,
                keyword TEXT NOT NULL,
                source_context TEXT NOT NULL DEFAULT 'detail',
                ncp_30d INTEGER,
                ncp_method TEXT,
                ncp_reliability TEXT,
                ncp_total_docs INTEGER,
                ncp_error TEXT,
                web_30d INTEGER,
                web_method TEXT,
                web_reliability TEXT,
                web_source TEXT,
                web_total_docs INTEGER,
                web_total_capped INTEGER DEFAULT 0,
                web_error TEXT,
                diff_abs INTEGER,
                diff_pct REAL,
                abs_err_pct REAL,
                volume_tier TEXT,
                status_note TEXT
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_bench_measured_at ON blog_volume_benchmarks (measured_at DESC)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_bench_kw ON blog_volume_benchmarks (keyword)"
        )
        conn.commit()
    return db_path


def make_cache_key(
    command: str,
    keyword: str,
    options: dict | None = None,
    scoring_version: str = "2.1",
) -> tuple[str, str]:
    """Build deterministic (cache_key, options_hash) keyed by command, normalized keyword, options, and scoring version."""
    norm_kw = " ".join((keyword or "").strip().lower().split())
    opt_str = json.dumps(options or {}, sort_keys=True, ensure_ascii=False)
    opt_hash = hashlib.sha256(opt_str.encode("utf-8")).hexdigest()[:16]
    raw_key = f"{command}|{norm_kw}|{opt_hash}|{scoring_version}"
    cache_key = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    return cache_key, opt_hash


def get_cached_analysis(
    cache_key: str,
    max_age_seconds: int,
    db_path: str = DEFAULT_DB_PATH,
) -> dict | None:
    """Return {'collected_at': str, 'payload': dict} if cache entry exists and is within max_age_seconds."""
    if max_age_seconds <= 0:
        return None
    _ensure_db(db_path)
    with _db_conn(db_path) as conn:
        row = conn.execute(
            "SELECT collected_at, payload_json FROM analysis_cache WHERE cache_key = ?",
            (cache_key,),
        ).fetchone()
    if not row:
        return None
    collected_at_str, payload_str = str(row[0]), str(row[1])
    try:
        collected_dt = datetime.fromisoformat(collected_at_str)
        if collected_dt.tzinfo is None:
            collected_dt = collected_dt.replace(tzinfo=KST)
        now_dt = datetime.now(KST)
        age_sec = (now_dt - collected_dt).total_seconds()
        if age_sec > max_age_seconds or age_sec < -60:
            return None
        payload = json.loads(payload_str)
        return {
            "collected_at": collected_dt.isoformat(timespec="seconds"),
            "age_seconds": round(max(0.0, age_sec), 1),
            "payload": payload,
        }
    except Exception:
        return None


def set_cached_analysis(
    cache_key: str,
    command: str,
    keyword: str,
    options_hash: str,
    scoring_version: str,
    payload: dict,
    collected_at: str | None = None,
    db_path: str = DEFAULT_DB_PATH,
) -> None:
    """Store a successful analysis payload in analysis_cache (callers must NOT cache error payloads)."""
    _ensure_db(db_path)
    ts = collected_at or datetime.now(KST).isoformat(timespec="seconds")
    payload_str = json.dumps(_serialize_obj(payload), ensure_ascii=False)
    with _db_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO analysis_cache (
                cache_key, command, keyword, options_hash, scoring_version, collected_at, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET
                collected_at = excluded.collected_at,
                payload_json = excluded.payload_json,
                scoring_version = excluded.scoring_version
            """,
            (cache_key, command, keyword.strip(), options_hash, scoring_version, ts, payload_str),
        )
        conn.commit()


def _serialize_obj(obj: Any) -> Any:
    """Recursively convert pandas DataFrames and numpy scalars into JSON-safe structures."""
    if isinstance(obj, pd.DataFrame):
        return {
            "__type__": "dataframe",
            "columns": [str(c) for c in obj.columns],
            "records": json.loads(obj.to_json(orient="records", force_ascii=False, date_format="iso")),
        }
    if isinstance(obj, dict):
        return {str(k): _serialize_obj(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_serialize_obj(v) for v in obj]
    if hasattr(obj, "item") and callable(getattr(obj, "item")):
        try:
            return obj.item()
        except Exception:
            pass
    if isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj
    return str(obj)


def _deserialize_obj(obj: Any) -> Any:
    """Restore JSON-serialized structures including pandas DataFrames."""
    if isinstance(obj, dict):
        if obj.get("__type__") == "dataframe":
            cols = obj.get("columns") or []
            recs = obj.get("records") or []
            return pd.DataFrame(recs, columns=cols) if recs else pd.DataFrame(columns=cols)
        return {k: _deserialize_obj(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_deserialize_obj(v) for v in obj]
    return obj


def save_history_entry(
    mode: str,
    keyword: str,
    monthly_search: int | None = None,
    blog_30d: int | None = None,
    cafe_30d: int | None = None,
    doc_count: int | None = None,
    saturation_pct: float | None = None,
    cpc_usd: float | None = None,
    grade: str = "-",
    score: int | None = None,
    verdict: str = "",
    payload: dict | None = None,
    searched_at: str | None = None,
    db_path: str = DEFAULT_DB_PATH,
) -> int:
    """Persist a keyword analysis record and full snapshot into SQLite."""
    _ensure_db(db_path)
    ts = searched_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    payload_str = json.dumps(_serialize_obj(payload or {}), ensure_ascii=False)

    with _db_conn(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO search_history (
                searched_at, mode, keyword, monthly_search, blog_30d, cafe_30d,
                doc_count, saturation_pct, cpc_usd, grade, score, verdict, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ts,
                mode,
                keyword.strip(),
                int(monthly_search) if monthly_search is not None else None,
                int(blog_30d) if blog_30d is not None else None,
                int(cafe_30d) if cafe_30d is not None else None,
                int(doc_count) if doc_count is not None else None,
                round(float(saturation_pct), 2) if saturation_pct is not None else None,
                round(float(cpc_usd), 2) if cpc_usd is not None else None,
                str(grade or "-"),
                int(score) if score is not None else None,
                str(verdict or ""),
                payload_str,
            ),
        )
        conn.commit()
        return int(cur.lastrowid or 0)


def list_history(
    days: int | None = 30,
    mode: str | None = None,
    search_text: str = "",
    limit: int = 500,
    db_path: str = DEFAULT_DB_PATH,
) -> pd.DataFrame:
    """Query saved keyword search history as a clean DataFrame (newest first)."""
    _ensure_db(db_path)
    clauses: list[str] = []
    params: list[Any] = []

    if days is not None and days > 0:
        cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
        clauses.append("searched_at >= ?")
        params.append(cutoff)

    if mode and mode != "all":
        clauses.append("mode = ?")
        params.append(mode)

    if search_text and search_text.strip():
        clauses.append("keyword LIKE ?")
        params.append(f"%{search_text.strip()}%")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"""
        SELECT
            id, searched_at, mode, keyword, monthly_search, blog_30d, cafe_30d,
            doc_count, saturation_pct, cpc_usd, grade, score, verdict
        FROM search_history
        {where_sql}
        ORDER BY searched_at DESC, id DESC
        LIMIT ?
    """
    params.append(int(limit))

    mode_label_map = {
        "naver": "네이버",
        "google": "구글",
        "batch": "일괄분석",
    }

    with _db_conn(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()

    records = []
    for r in rows:
        records.append(
            {
                "ID": int(r[0]),
                "조사일시": str(r[1]),
                "구분": mode_label_map.get(str(r[2]), str(r[2])),
                "키워드": str(r[3]),
                "월간검색량": r[4],
                "블로그30일": r[5],
                "카페30일": r[6],
                "누적문서수": r[7],
                "포화도(%)": r[8],
                "CPC($)": r[9],
                "등급": str(r[10] or "-"),
                "점수": r[11],
                "한줄판정": str(r[12] or ""),
            }
        )

    cols = [
        "ID", "조사일시", "구분", "키워드", "월간검색량", "블로그30일",
        "카페30일", "누적문서수", "포화도(%)", "CPC($)", "등급", "점수", "한줄판정",
    ]
    return pd.DataFrame(records, columns=cols)


def get_history_detail(record_id: int, db_path: str = DEFAULT_DB_PATH) -> dict | None:
    """Load one full saved analysis snapshot (with restored DataFrames) by ID."""
    _ensure_db(db_path)
    with _db_conn(db_path) as conn:
        row = conn.execute(
            """
            SELECT
                id, searched_at, mode, keyword, monthly_search, blog_30d, cafe_30d,
                doc_count, saturation_pct, cpc_usd, grade, score, verdict, payload_json
            FROM search_history
            WHERE id = ?
            """,
            (int(record_id),),
        ).fetchone()
    if not row:
        return None
    try:
        raw_payload = json.loads(row[13]) if row[13] else {}
        payload = _deserialize_obj(raw_payload)
    except Exception:
        payload = {}

    return {
        "id": int(row[0]),
        "searched_at": str(row[1]),
        "mode": str(row[2]),
        "keyword": str(row[3]),
        "monthly_search": row[4],
        "blog_30d": row[5],
        "cafe_30d": row[6],
        "doc_count": row[7],
        "saturation_pct": row[8],
        "cpc_usd": row[9],
        "grade": str(row[10] or "-"),
        "score": row[11],
        "verdict": str(row[12] or ""),
        "payload": payload,
    }


def delete_history_entry(record_id: int, db_path: str = DEFAULT_DB_PATH) -> None:
    _ensure_db(db_path)
    with _db_conn(db_path) as conn:
        conn.execute("DELETE FROM search_history WHERE id = ?", (int(record_id),))
        conn.commit()


def prune_history(older_than_days: int = 30, db_path: str = DEFAULT_DB_PATH) -> int:
    """Delete entries older than N days and return number of deleted rows."""
    _ensure_db(db_path)
    cutoff = (datetime.now() - timedelta(days=int(older_than_days))).strftime("%Y-%m-%d %H:%M:%S")
    with _db_conn(db_path) as conn:
        cur = conn.execute("DELETE FROM search_history WHERE searched_at < ?", (cutoff,))
        conn.commit()
        return int(cur.rowcount or 0)


def clear_all_history(db_path: str = DEFAULT_DB_PATH) -> None:
    _ensure_db(db_path)
    with _db_conn(db_path) as conn:
        conn.execute("DELETE FROM search_history")
        conn.commit()


def get_history_stats(db_path: str = DEFAULT_DB_PATH) -> dict:
    _ensure_db(db_path)
    with _db_conn(db_path) as conn:
        total = conn.execute("SELECT COUNT(*) FROM search_history").fetchone()[0]
        uniq_kw = conn.execute("SELECT COUNT(DISTINCT keyword) FROM search_history").fetchone()[0]
        oldest = conn.execute("SELECT MIN(searched_at) FROM search_history").fetchone()[0]
        mode_rows = conn.execute(
            "SELECT mode, COUNT(*) FROM search_history GROUP BY mode"
        ).fetchall()
    counts = {str(m): int(c) for m, c in mode_rows}
    size_kb = round(os.path.getsize(db_path) / 1024.0, 1) if os.path.exists(db_path) else 0.0
    return {
        "total": int(total),
        "unique_keywords": int(uniq_kw),
        "naver": counts.get("naver", 0),
        "google": counts.get("google", 0),
        "batch": counts.get("batch", 0),
        "oldest_at": str(oldest) if oldest else "-",
        "size_kb": size_kb,
    }


def export_history_json(db_path: str = DEFAULT_DB_PATH) -> bytes:
    """Export all saved history records as UTF-8 JSON bytes for permanent backup."""
    _ensure_db(db_path)
    with _db_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                searched_at, mode, keyword, monthly_search, blog_30d, cafe_30d,
                doc_count, saturation_pct, cpc_usd, grade, score, verdict, payload_json
            FROM search_history
            ORDER BY searched_at ASC, id ASC
            """
        ).fetchall()
    items = [
        {
            "searched_at": r[0],
            "mode": r[1],
            "keyword": r[2],
            "monthly_search": r[3],
            "blog_30d": r[4],
            "cafe_30d": r[5],
            "doc_count": r[6],
            "saturation_pct": r[7],
            "cpc_usd": r[8],
            "grade": r[9],
            "score": r[10],
            "verdict": r[11],
            "payload": json.loads(r[12]) if r[12] else {},
        }
        for r in rows
    ]
    return json.dumps({"version": 1, "records": items}, ensure_ascii=False, indent=2).encode("utf-8")


def import_history_json(raw_bytes: bytes, db_path: str = DEFAULT_DB_PATH) -> int:
    """Import records from an exported JSON backup (skipping exact timestamp+mode+keyword duplicates)."""
    _ensure_db(db_path)
    data = json.loads(raw_bytes.decode("utf-8"))
    records = data.get("records") if isinstance(data, dict) else []
    if not isinstance(records, list):
        return 0

    inserted = 0
    with _db_conn(db_path) as conn:
        for rec in records:
            ts = str(rec.get("searched_at") or "")
            mode = str(rec.get("mode") or "")
            kw = str(rec.get("keyword") or "")
            if not (ts and mode and kw):
                continue
            exists = conn.execute(
                "SELECT 1 FROM search_history WHERE searched_at = ? AND mode = ? AND keyword = ? LIMIT 1",
                (ts, mode, kw),
            ).fetchone()
            if exists:
                continue
            payload_str = json.dumps(rec.get("payload") or {}, ensure_ascii=False)
            conn.execute(
                """
                INSERT INTO search_history (
                    searched_at, mode, keyword, monthly_search, blog_30d, cafe_30d,
                    doc_count, saturation_pct, cpc_usd, grade, score, verdict, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ts,
                    mode,
                    kw,
                    rec.get("monthly_search"),
                    rec.get("blog_30d"),
                    rec.get("cafe_30d"),
                    rec.get("doc_count"),
                    rec.get("saturation_pct"),
                    rec.get("cpc_usd"),
                    str(rec.get("grade") or "-"),
                    rec.get("score"),
                    str(rec.get("verdict") or ""),
                    payload_str,
                ),
            )
            inserted += 1
        conn.commit()
    return inserted


def save_blog_volume_benchmark(
    comparison: dict,
    source_context: str = "detail",
    ncp_reliability: str | None = None,
    web_reliability: str | None = None,
    ncp_error: str | None = None,
    web_error: str | None = None,
    measured_at: str | None = None,
    db_path: str = DEFAULT_DB_PATH,
) -> int:
    """Persist one legacy-NCP vs post-2027-01-25 web blog-volume comparison record."""
    _ensure_db(db_path)
    ts = measured_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with _db_conn(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO blog_volume_benchmarks (
                measured_at, keyword, source_context,
                ncp_30d, ncp_method, ncp_reliability, ncp_total_docs, ncp_error,
                web_30d, web_method, web_reliability, web_source, web_total_docs, web_total_capped, web_error,
                diff_abs, diff_pct, abs_err_pct, volume_tier, status_note
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ts,
                str(comparison.get("keyword") or "").strip(),
                str(source_context or "detail"),
                comparison.get("ncp_30d"),
                comparison.get("ncp_method"),
                ncp_reliability,
                comparison.get("ncp_total_docs"),
                ncp_error,
                comparison.get("web_30d"),
                comparison.get("web_method"),
                web_reliability,
                comparison.get("web_source"),
                comparison.get("web_total_docs"),
                1 if comparison.get("web_total_capped") else 0,
                web_error,
                comparison.get("diff_abs"),
                comparison.get("diff_pct"),
                comparison.get("abs_err_pct"),
                comparison.get("volume_tier"),
                comparison.get("status_note"),
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def list_blog_volume_benchmarks(
    limit: int = 300,
    search_text: str | None = None,
    tier: str | None = None,
    db_path: str = DEFAULT_DB_PATH,
) -> pd.DataFrame:
    """Return accumulated comparison records between legacy NCP and post-2027-01-25 web engine."""
    _ensure_db(db_path)
    clauses: list[str] = []
    params: list[Any] = []
    if search_text and search_text.strip():
        clauses.append("keyword LIKE ?")
        params.append(f"%{search_text.strip()}%")
    if tier and tier != "전체":
        clauses.append("volume_tier = ?")
        params.append(tier)
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"""
        SELECT
            id, measured_at, keyword, source_context, volume_tier,
            ncp_30d, ncp_method, web_30d, web_method, web_source,
            diff_abs, diff_pct, abs_err_pct, status_note, ncp_error, web_error
        FROM blog_volume_benchmarks
        {where_sql}
        ORDER BY measured_at DESC, id DESC
        LIMIT ?
    """
    params.append(int(limit))
    with _db_conn(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()

    records = [
        {
            "ID": int(r[0]),
            "측정일시": str(r[1]),
            "키워드": str(r[2]),
            "구분": str(r[3]),
            "규모구간": str(r[4] or "-"),
            "기존NCP_30일": r[5],
            "기존방식": str(r[6] or "-"),
            "신규1/25_30일": r[7],
            "신규방식": str(r[8] or "-"),
            "신규소스": str(r[9] or "-"),
            "차이(건)": r[10],
            "차이(%)": r[11],
            "절대오차(%)": r[12],
            "비교메모": str(r[13] or ""),
            "오류": str(r[14] or r[15] or ""),
        }
        for r in rows
    ]
    cols = [
        "ID", "측정일시", "키워드", "구분", "규모구간",
        "기존NCP_30일", "기존방식", "신규1/25_30일", "신규방식", "신규소스",
        "차이(건)", "차이(%)", "절대오차(%)", "비교메모", "오류",
    ]
    return pd.DataFrame(records, columns=cols)


def get_blog_volume_benchmark_summary(db_path: str = DEFAULT_DB_PATH) -> dict:
    """Compute cumulative accuracy statistics comparing legacy NCP API vs post-2027-01-25 web engine."""
    _ensure_db(db_path)
    with _db_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT
                keyword, volume_tier, ncp_30d, ncp_method, web_30d, web_method,
                diff_pct, abs_err_pct, ncp_error, web_error
            FROM blog_volume_benchmarks
            """
        ).fetchall()

    total_rows = len(rows)
    unique_keywords = len({str(r[0]) for r in rows})
    ncp_fail = sum(1 for r in rows if r[2] is None)
    web_fail = sum(1 for r in rows if r[4] is None)

    valid_errs: list[float] = []
    valid_biases: list[float] = []
    tier_buckets: dict[str, list[tuple[int, int, str, str, float, float]]] = {}

    for r in rows:
        _, tier, ncp_v, ncp_m, web_v, web_m, dpct, aerr, _, _ = r
        if ncp_v is not None and web_v is not None and aerr is not None and dpct is not None:
            aerr_f = float(aerr)
            dpct_f = float(dpct)
            valid_errs.append(aerr_f)
            valid_biases.append(dpct_f)
            t_key = str(tier or "미확인")
            tier_buckets.setdefault(t_key, []).append(
                (int(ncp_v), int(web_v), str(ncp_m or ""), str(web_m or ""), dpct_f, aerr_f)
            )

    valid_pairs = len(valid_errs)
    if valid_pairs > 0:
        sorted_errs = sorted(valid_errs)
        mid = valid_pairs // 2
        med_err = (
            sorted_errs[mid]
            if valid_pairs % 2 == 1
            else (sorted_errs[mid - 1] + sorted_errs[mid]) / 2.0
        )
        mean_err = sum(valid_errs) / valid_pairs
        mean_bias = sum(valid_biases) / valid_pairs
        w10 = sum(1 for e in valid_errs if e <= 10.0) / valid_pairs * 100.0
        w20 = sum(1 for e in valid_errs if e <= 20.0) / valid_pairs * 100.0
    else:
        med_err = None
        mean_err = None
        mean_bias = None
        w10 = None
        w20 = None

    tier_order = ["100건 미만", "100~999건", "1,000~2,999건", "3,000~9,999건", "10,000건+", "미확인"]
    tier_rows = []
    for t in tier_order:
        items = tier_buckets.get(t)
        if not items:
            continue
        errs = sorted(x[5] for x in items)
        biases = [x[4] for x in items]
        split_exact_cnt = sum(1 for x in items if x[3] == "section_split_exact" and x[2] == "extrapolated")
        n = len(items)
        t_med = errs[n // 2] if n % 2 == 1 else (errs[n // 2 - 1] + errs[n // 2]) / 2.0
        t_mean = sum(errs) / n
        t_bias = sum(biases) / n
        t_w15 = sum(1 for e in errs if e <= 15.0) / n * 100.0
        if t == "1,000~2,999건" and split_exact_cnt > 0:
            eval_note = "신규 1/25 방식 우위 (10일 분할 전수 집계 vs 기존 추정치)"
        elif t_med <= 10.0:
            eval_note = "두 방식 매우 유사 (중앙 오차 10% 이하)"
        elif t_med <= 20.0:
            eval_note = "실무 대체 가능 수준 (중앙 오차 20% 이하)"
        else:
            eval_note = "단기 표본 변동 구간 (추이 비교 권장)"
        tier_rows.append(
            {
                "규모구간": t,
                "비교건수": n,
                "평균절대오차(%)": round(t_mean, 1),
                "중앙절대오차(%)": round(t_med, 1),
                "평균편차(%)": round(t_bias, 1),
                "±15%이내(%)": round(t_w15, 1),
                "판정": eval_note,
            }
        )

    tier_df = pd.DataFrame(
        tier_rows,
        columns=["규모구간", "비교건수", "평균절대오차(%)", "중앙절대오차(%)", "평균편차(%)", "±15%이내(%)", "판정"],
    )

    return {
        "total_rows": total_rows,
        "valid_pairs": valid_pairs,
        "unique_keywords": unique_keywords,
        "ncp_fail_count": ncp_fail,
        "web_fail_count": web_fail,
        "mean_abs_err_pct": round(mean_err, 1) if mean_err is not None else None,
        "median_abs_err_pct": round(med_err, 1) if med_err is not None else None,
        "mean_signed_bias_pct": round(mean_bias, 1) if mean_bias is not None else None,
        "within_10pct_rate": round(w10, 1) if w10 is not None else None,
        "within_20pct_rate": round(w20, 1) if w20 is not None else None,
        "tier_df": tier_df,
    }


def clear_blog_volume_benchmarks(db_path: str = DEFAULT_DB_PATH) -> None:
    _ensure_db(db_path)
    with _db_conn(db_path) as conn:
        conn.execute("DELETE FROM blog_volume_benchmarks")
        conn.commit()


class SessionHistoryStore:
    """In-memory per-browser-session history store for shared multi-user cloud deployments.

    Prevents different users on the same Streamlit Cloud instance from seeing each other's
    keyword history while keeping 100% JSON backup/restore compatibility with SQLite history.
    """

    def __init__(self) -> None:
        self._records: list[dict[str, Any]] = []
        self._next_id: int = 1

    def save_entry(
        self,
        mode: str,
        keyword: str,
        monthly_search: int | None = None,
        blog_30d: int | None = None,
        cafe_30d: int | None = None,
        doc_count: int | None = None,
        saturation_pct: float | None = None,
        cpc_usd: float | None = None,
        grade: str = "-",
        score: int | None = None,
        verdict: str = "",
        payload: dict | None = None,
        searched_at: str | None = None,
    ) -> int:
        ts = searched_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        payload_str = json.dumps(_serialize_obj(payload or {}), ensure_ascii=False)
        rec_id = self._next_id
        self._next_id += 1
        self._records.append(
            {
                "id": rec_id,
                "searched_at": ts,
                "mode": mode,
                "keyword": keyword.strip(),
                "monthly_search": monthly_search,
                "blog_30d": blog_30d,
                "cafe_30d": cafe_30d,
                "doc_count": doc_count,
                "saturation_pct": saturation_pct,
                "cpc_usd": cpc_usd,
                "grade": grade,
                "score": score,
                "verdict": verdict,
                "payload_json": payload_str,
            }
        )
        return rec_id

    def list_entries(
        self,
        days: int | None = 30,
        mode: str = "all",
        search_text: str | None = None,
        limit: int = 500,
    ) -> pd.DataFrame:
        cutoff = (
            (datetime.now() - timedelta(days=int(days))).strftime("%Y-%m-%d %H:%M:%S")
            if (days is not None and days > 0)
            else None
        )
        kw_q = (search_text or "").strip().lower()
        mode_label_map = {"naver": "네이버", "google": "구글", "batch": "일괄분석"}

        filtered = []
        for r in self._records:
            if cutoff and r["searched_at"] < cutoff:
                continue
            if mode and mode != "all" and r["mode"] != mode:
                continue
            if kw_q and kw_q not in r["keyword"].lower():
                continue
            filtered.append(r)

        filtered.sort(key=lambda x: (x["searched_at"], x["id"]), reverse=True)
        filtered = filtered[: int(limit)]

        rows = [
            {
                "ID": int(r["id"]),
                "조사일시": str(r["searched_at"]),
                "구분": mode_label_map.get(str(r["mode"]), str(r["mode"])),
                "키워드": str(r["keyword"]),
                "월간검색량": r["monthly_search"],
                "블로그30일": r["blog_30d"],
                "카페30일": r["cafe_30d"],
                "누적문서수": r["doc_count"],
                "포화도(%)": r["saturation_pct"],
                "CPC($)": r["cpc_usd"],
                "등급": str(r["grade"] or "-"),
                "점수": r["score"],
                "한줄판정": str(r["verdict"] or ""),
            }
            for r in filtered
        ]
        cols = [
            "ID", "조사일시", "구분", "키워드", "월간검색량", "블로그30일",
            "카페30일", "누적문서수", "포화도(%)", "CPC($)", "등급", "점수", "한줄판정",
        ]
        return pd.DataFrame(rows, columns=cols)

    def get_detail(self, record_id: int) -> dict | None:
        for r in self._records:
            if int(r["id"]) == int(record_id):
                try:
                    raw_payload = json.loads(r["payload_json"]) if r["payload_json"] else {}
                    payload = _deserialize_obj(raw_payload)
                except Exception:
                    payload = {}
                return {
                    "id": int(r["id"]),
                    "searched_at": str(r["searched_at"]),
                    "mode": str(r["mode"]),
                    "keyword": str(r["keyword"]),
                    "monthly_search": r["monthly_search"],
                    "blog_30d": r["blog_30d"],
                    "cafe_30d": r["cafe_30d"],
                    "doc_count": r["doc_count"],
                    "saturation_pct": r["saturation_pct"],
                    "cpc_usd": r["cpc_usd"],
                    "grade": str(r["grade"] or "-"),
                    "score": r["score"],
                    "verdict": str(r["verdict"] or ""),
                    "payload": payload,
                }
        return None

    def delete_entry(self, record_id: int) -> None:
        self._records = [r for r in self._records if int(r["id"]) != int(record_id)]

    def prune_entries(self, older_than_days: int = 30) -> int:
        cutoff = (datetime.now() - timedelta(days=int(older_than_days))).strftime("%Y-%m-%d %H:%M:%S")
        before = len(self._records)
        self._records = [r for r in self._records if r["searched_at"] >= cutoff]
        return before - len(self._records)

    def get_stats(self) -> dict:
        total = len(self._records)
        uniq_kw = len({r["keyword"] for r in self._records})
        oldest = min((r["searched_at"] for r in self._records), default="-")
        naver_c = sum(1 for r in self._records if r["mode"] == "naver")
        google_c = sum(1 for r in self._records if r["mode"] == "google")
        batch_c = sum(1 for r in self._records if r["mode"] == "batch")
        raw_bytes = sum(len(str(r.get("payload_json") or "").encode("utf-8")) for r in self._records)
        return {
            "total": total,
            "unique_keywords": uniq_kw,
            "naver": naver_c,
            "google": google_c,
            "batch": batch_c,
            "oldest_at": oldest,
            "size_kb": round(raw_bytes / 1024.0, 1),
        }

    def export_json(self) -> bytes:
        items = [
            {
                "searched_at": r["searched_at"],
                "mode": r["mode"],
                "keyword": r["keyword"],
                "monthly_search": r["monthly_search"],
                "blog_30d": r["blog_30d"],
                "cafe_30d": r["cafe_30d"],
                "doc_count": r["doc_count"],
                "saturation_pct": r["saturation_pct"],
                "cpc_usd": r["cpc_usd"],
                "grade": r["grade"],
                "score": r["score"],
                "verdict": r["verdict"],
                "payload": json.loads(r["payload_json"]) if r["payload_json"] else {},
            }
            for r in sorted(self._records, key=lambda x: (x["searched_at"], x["id"]))
        ]
        doc = {"exported_at": datetime.now().isoformat(), "count": len(items), "records": items}
        return json.dumps(doc, ensure_ascii=False, indent=2).encode("utf-8")

    def import_json(self, raw_bytes: bytes) -> int:
        doc = json.loads(raw_bytes.decode("utf-8"))
        records = doc.get("records", []) if isinstance(doc, dict) else []
        existing_keys = {(r["searched_at"], r["mode"], r["keyword"]) for r in self._records}
        inserted = 0
        for rec in records:
            ts = str(rec.get("searched_at") or "")
            mode = str(rec.get("mode") or "")
            kw = str(rec.get("keyword") or "")
            if not (ts and mode and kw) or (ts, mode, kw) in existing_keys:
                continue
            existing_keys.add((ts, mode, kw))
            rec_id = self._next_id
            self._next_id += 1
            self._records.append(
                {
                    "id": rec_id,
                    "searched_at": ts,
                    "mode": mode,
                    "keyword": kw,
                    "monthly_search": rec.get("monthly_search"),
                    "blog_30d": rec.get("blog_30d"),
                    "cafe_30d": rec.get("cafe_30d"),
                    "doc_count": rec.get("doc_count"),
                    "saturation_pct": rec.get("saturation_pct"),
                    "cpc_usd": rec.get("cpc_usd"),
                    "grade": str(rec.get("grade") or "-"),
                    "score": rec.get("score"),
                    "verdict": str(rec.get("verdict") or ""),
                    "payload_json": json.dumps(rec.get("payload") or {}, ensure_ascii=False),
                }
            )
            inserted += 1
        return inserted
