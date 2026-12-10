import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch
import pandas as pd

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

from services.keyword_analysis import (
    SCHEMA_VERSION,
    run_autocomplete_analysis,
    run_batch_analysis,
    run_detail_analysis,
    run_health_check,
    run_history_query,
    run_related_analysis,
    run_serp_analysis,
    run_trend_analysis,
    run_volume_analysis,
)


class TestKeywordAnalysisService(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test_analysis.db")

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_volume_cache_hit_force_refresh_and_over_50_keywords(self):
        kws = [f"키워드{i}" for i in range(1, 56)]  # 55 keywords + duplicate
        kws_with_dup = kws + ["키워드1", "  키워드2  "]

        def fake_volumes(kw_list, **kwargs):
            rows = [
                {
                    "키워드_정규화": k.replace(" ", ""),
                    "PC검색량": 100,
                    "모바일검색량": 400,
                    "총검색량": 500,
                    "검색량상태": "정상",
                    "검색량상태코드": "ok",
                    "경쟁정도": "중간",
                    "오류메시지": "",
                }
                for k in kw_list
            ]
            return pd.DataFrame(rows), {"api_calls": (len(kw_list) + 4) // 5, "failed_chunks": 0, "errors": []}

        with patch("services.keyword_analysis.get_keyword_volumes_with_meta", side_effect=fake_volumes) as mocked:
            r1 = run_volume_analysis(kws_with_dup, db_path=self.db_path)
            self.assertEqual(r1["schema_version"], SCHEMA_VERSION)
            self.assertEqual(r1["status"], "success")
            self.assertEqual(r1["summary"]["deduplicated_count"], 55)
            self.assertEqual(r1["summary"]["returned_count"], 55)
            self.assertEqual(r1["summary"]["cache_hits"], 0)
            self.assertEqual(r1["api_usage"]["calls"]["naver_ad"], 11)
            self.assertFalse(r1["api_usage"]["paid_apis_called"])

            # Second call should be 100% cache hit (0 API calls)
            r2 = run_volume_analysis(kws[:10], db_path=self.db_path)
            self.assertEqual(r2["summary"]["cache_hits"], 10)
            self.assertEqual(r2["api_usage"]["calls"]["naver_ad"], 0)
            self.assertEqual(mocked.call_count, 1)

            # Force refresh bypasses cache
            r3 = run_volume_analysis(kws[:5], force_refresh=True, db_path=self.db_path)
            self.assertEqual(r3["summary"]["cache_hits"], 0)
            self.assertEqual(mocked.call_count, 2)

    def test_error_responses_are_not_cached(self):
        with patch("services.keyword_analysis.get_keyword_volumes_with_meta", side_effect=RuntimeError("network down")):
            r1 = run_volume_analysis(["펫캠"], db_path=self.db_path)
            self.assertEqual(r1["status"], "error")
            self.assertEqual(r1["results"][0]["search_volume"]["status"], "api_error")

        # Next call must NOT serve cached error
        ok_df = pd.DataFrame(
            [{"키워드_정규화": "펫캠", "PC검색량": 400, "모바일검색량": 1500, "총검색량": 1900, "검색량상태": "정상", "검색량상태코드": "ok", "경쟁정도": "높음", "오류메시지": ""}]
        )
        with patch("services.keyword_analysis.get_keyword_volumes_with_meta", return_value=(ok_df, {"api_calls": 1, "failed_chunks": 0, "errors": []})):
            r2 = run_volume_analysis(["펫캠"], db_path=self.db_path)
            self.assertEqual(r2["status"], "success")
            self.assertFalse(r2["results"][0]["cache"]["hit"])
            self.assertEqual(r2["results"][0]["search_volume"]["total"], 1900)

    def test_batch_levels_and_partial_failure_resilience(self):
        vol_df = pd.DataFrame(
            [
                {"키워드_정규화": "펫캠", "PC검색량": 430, "모바일검색량": 1520, "총검색량": 1950, "검색량상태": "정상", "검색량상태코드": "ok", "경쟁정도": "높음", "오류메시지": ""},
                {"키워드_정규화": "미등록키워드", "PC검색량": None, "모바일검색량": None, "총검색량": None, "검색량상태": "미확인", "검색량상태코드": "not_found", "경쟁정도": "-", "오류메시지": ""},
            ]
        )
        with (
            patch("services.keyword_analysis.get_keyword_volumes_with_meta", return_value=(vol_df, {"api_calls": 1, "failed_chunks": 0, "errors": []})),
            patch("services.keyword_analysis.get_blog_doc_count", side_effect=[20032, 500]),
        ):
            r_basic = run_batch_analysis(["펫캠", "미등록키워드"], level="basic", save_history=True, db_path=self.db_path)
        self.assertEqual(r_basic["summary"]["level"], "basic")
        self.assertEqual(r_basic["summary"]["returned_count"], 2)
        pet = r_basic["results"][0]
        unk = r_basic["results"][1]
        self.assertEqual(pet["competition"]["blog_30d_status"], "not_requested")
        self.assertEqual(pet["evaluation"]["type"], "preliminary")
        self.assertEqual(unk["search_volume"]["status"], "not_found")
        self.assertIsNone(unk["search_volume"]["total"])
        self.assertIsNone(unk["competition"]["cumulative_saturation_ratio"])
        self.assertEqual(unk["evaluation"]["grade"], "PENDING")

        # Verify history query sees the saved batch entry
        hist = run_history_query(mode="batch", days=30, db_path=self.db_path)
        self.assertEqual(hist["summary"]["returned_count"], 1)

    def test_detail_analysis_full_schema_and_no_paid_apis(self):
        rel_df = pd.DataFrame(
            [
                {"키워드": "펫캠", "PC검색량": 430, "모바일검색량": 1520, "총검색량": 1950, "검색량상태": "정상", "검색량상태코드": "ok", "경쟁정도": "높음"},
                {"키워드": "펫캠추천", "PC검색량": 100, "모바일검색량": 300, "총검색량": 400, "검색량상태": "정상", "검색량상태코드": "ok", "경쟁정도": "중간"},
            ]
        )
        vol_30d = {
            "estimated_30d": 853,
            "display_text": "853건 (정확)",
            "method": "binary_exact",
            "daily_avg": 28.4,
            "sample_days": 30,
            "reliability_label": "정확 집계",
            "reliability_detail": "정확",
            "api_calls": 4,
            "total_docs": 20032,
        }
        fresh = {
            "count": 10,
            "avg_age_days": 22.0,
            "median_age_days": 15.0,
            "within_30d_count": 7,
            "within_30d_ratio": 70.0,
            "within_90d_count": 9,
            "within_90d_ratio": 90.0,
            "freshness_grade": "최신 글 우대",
            "top_df": pd.DataFrame([{"순위": 1, "제목": "펫캠 후기", "블로그명": "블로거A", "작성일": "2026-12-01", "경과일": 9, "링크": "https://blog.naver.com/a/1"}]),
            "top_items": [{"rank": 1, "title": "펫캠 후기", "blogger_name": "블로거A", "post_date": "2026-12-01", "age_days": 9, "url": "https://blog.naver.com/a/1", "summary": "요약문"}],
            "api_calls": 1,
        }
        cafe = {
            "estimated_30d": 120,
            "display_text": "120건 (정확)",
            "method": "exact",
            "daily_avg": 4.0,
            "sample_days": 30.0,
            "reliability_label": "정확 집계",
            "reliability_detail": "정확",
            "total_docs": None,
            "top_df": pd.DataFrame([{"순위": 1, "제목": "펫캠 질문", "카페명": "반려견카페", "작성일": "2일 전", "링크": "https://cafe.naver.com/dog/1"}]),
            "top_items": [{"rank": 1, "title": "펫캠 질문", "cafe_name": "반려견카페", "post_date": "2일 전", "url": "https://cafe.naver.com/dog/1", "summary": "카페 요약"}],
        }
        serp = {
            "pc": {"first_blog_rank": 4, "ad_count": 2, "total_sections": 8, "has_shopping": True, "has_place": False, "has_smartblock": False, "has_ai_briefing": False, "sections_df": pd.DataFrame([{"순서": 1, "섹션": "파워링크"}])},
            "mobile": {"first_blog_rank": 3, "ad_count": 2, "total_sections": 7, "has_shopping": True, "has_place": False, "has_smartblock": False, "has_ai_briefing": False, "sections_df": pd.DataFrame([{"순서": 1, "섹션": "파워링크"}])},
        }
        ac_df = pd.DataFrame([{"순번": 1, "자동완성키워드": "펫캠 추천", "수집구분": "기본"}])

        with (
            patch("services.keyword_analysis.get_related_keywords", return_value=rel_df),
            patch("services.keyword_analysis.estimate_30d_blog_volume", return_value=vol_30d),
            patch("services.keyword_analysis.analyze_top_blog_freshness", return_value=fresh),
            patch("services.keyword_analysis.analyze_naver_cafe_activity", return_value=cafe),
            patch("services.keyword_analysis.compare_pc_mobile_serp", return_value=serp),
            patch("services.keyword_analysis.collect_autocomplete_keywords", return_value=ac_df),
        ):
            res = run_detail_analysis("펫캠", db_path=self.db_path)

        self.assertEqual(res["status"], "success")
        self.assertFalse(res["api_usage"]["paid_apis_called"])
        item = res["results"][0]
        self.assertEqual(item["evaluation"]["type"], "comprehensive")
        self.assertIsNotNone(item["evaluation"]["score"])
        self.assertEqual(item["top_blogs"]["items"][0]["url"], "https://blog.naver.com/a/1")
        self.assertEqual(item["top_blogs"]["items"][0]["summary"], "요약문")
        self.assertEqual(item["top_cafes"]["items"][0]["url"], "https://cafe.naver.com/dog/1")
        self.assertEqual(item["serp"]["mobile"]["first_blog_rank"], 3)
        self.assertEqual(len(item["related_keywords"]), 1)
        self.assertEqual(len(item["autocomplete_keywords"]), 1)

    def test_related_autocomplete_serp_trend_and_health_no_secret_leak(self):
        with patch("services.keyword_analysis.collect_autocomplete_keywords", return_value=pd.DataFrame([{"순번": 1, "자동완성키워드": "홈캠 추천", "수집구분": "기본"}])):
            ac = run_autocomplete_analysis("홈캠", db_path=self.db_path)
            self.assertEqual(ac["summary"]["returned_count"], 1)

        with patch("services.keyword_analysis.get_related_keywords", return_value=pd.DataFrame([
            {"키워드": "홈캠추천", "PC검색량": 200, "모바일검색량": 800, "총검색량": 1000, "검색량상태": "정상", "검색량상태코드": "ok", "경쟁정도": "중간"},
            {"키워드": "cctv", "PC검색량": 500, "모바일검색량": 1500, "총검색량": 2000, "검색량상태": "정상", "검색량상태코드": "ok", "경쟁정도": "높음"},
        ])):
            rel = run_related_analysis("홈캠", limit=1, only_containing=True, db_path=self.db_path)
            self.assertEqual(rel["summary"]["returned_count"], 1)
            self.assertEqual(rel["results"][0]["keyword"], "홈캠추천")

        with patch("services.keyword_analysis.get_search_trend", return_value=pd.DataFrame([{"기간": "2026-11-01", "키워드": "홈캠", "검색지수": 88.5}])):
            tr = run_trend_analysis(["홈캠"], db_path=self.db_path)
            self.assertEqual(tr["status"], "success")
            self.assertEqual(tr["results"][0]["series"]["홈캠"][0]["ratio"], 88.5)

        # Ensure health NEVER exposes real secret values
        with patch.dict(os.environ, {"NAVER_AD_SECRET_KEY": "SUPER_SECRET_VALUE_999", "NCP_CLIENT_SECRET": "NCP_SECRET_VALUE_888"}):
            hl = run_health_check(test_connections=False, db_path=self.db_path)
            raw_json = json.dumps(hl, ensure_ascii=False)
            self.assertNotIn("SUPER_SECRET_VALUE_999", raw_json)
            self.assertNotIn("NCP_SECRET_VALUE_888", raw_json)


if __name__ == "__main__":
    unittest.main()
