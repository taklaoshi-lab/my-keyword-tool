import os
import tempfile
import unittest
from datetime import datetime
from unittest.mock import patch

from services.history_store import (
    clear_blog_volume_benchmarks,
    get_blog_volume_benchmark_summary,
    list_blog_volume_benchmarks,
    save_blog_volume_benchmark,
)
from services.naver_blog_activity import (
    compare_30d_blog_volumes,
    estimate_30d_blog_volume,
    estimate_30d_blog_volume_web,
)


class TestBlogVolumePostJan25Patch(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmpdir.name, "test_bench.db")
        self.now = datetime(2026, 12, 25, 12, 0, 0)

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_web_estimator_under_1000_exact_in_single_call(self):
        with patch("services.naver_blog_activity._query_section_blog_count", return_value=807) as mock_q:
            res = estimate_30d_blog_volume_web("펫캠", now=self.now)
        self.assertEqual(mock_q.call_count, 1)
        self.assertEqual(res["estimated_30d"], 807)
        self.assertEqual(res["method"], "section_exact")
        self.assertEqual(res["source"], "section_blog")

    def test_web_estimator_1000_to_3000_uses_10d_split_exact(self):
        # First 30d call hits 1000 cap -> 3 x 10d calls return 457, 370, 390 -> exact sum 1217
        with patch(
            "services.naver_blog_activity._query_section_blog_count",
            side_effect=[1000, 457, 370, 390],
        ) as mock_q:
            res = estimate_30d_blog_volume_web("쿠쿠가열식가습기", now=self.now)
        self.assertEqual(mock_q.call_count, 4)
        self.assertEqual(res["estimated_30d"], 1217)
        self.assertEqual(res["method"], "section_split_exact")
        self.assertEqual(res["sample_days"], 30)

    def test_web_estimator_3000_to_10000_uses_3d_complete_window(self):
        # 30d=1000 -> first 10d chunk=1000 (breaks immediately) -> 3d complete=600 -> 600/3*30=6000
        with patch(
            "services.naver_blog_activity._query_section_blog_count",
            side_effect=[1000, 1000, 600],
        ):
            res = estimate_30d_blog_volume_web("대형키워드", now=self.now)
        self.assertEqual(res["estimated_30d"], 6000)
        self.assertEqual(res["method"], "section_3d_extrapolated")
        self.assertEqual(res["sample_days"], 3)

    def test_web_estimator_10000_to_30000_uses_1d_and_caps_at_30000(self):
        with patch(
            "services.naver_blog_activity._query_section_blog_count",
            side_effect=[1000, 1000, 1000, 784],
        ):
            res = estimate_30d_blog_volume_web("가열식 가습기", now=self.now)
        self.assertEqual(res["estimated_30d"], 23520)
        self.assertEqual(res["method"], "section_1d_extrapolated")

        with patch(
            "services.naver_blog_activity._query_section_blog_count",
            side_effect=[1000, 1000, 1000, 1000],
        ):
            res_cap = estimate_30d_blog_volume_web("초대형키워드", now=self.now)
        self.assertEqual(res_cap["estimated_30d"], 30000)
        self.assertEqual(res_cap["method"], "capped_high")

    def test_auto_fallback_when_ncp_returns_jan25_400_error(self):
        web_stub = {
            "estimated_30d": 807,
            "display_text": "807건 (정확)",
            "method": "section_exact",
            "daily_avg": 26.9,
            "oldest_sampled_date": "2026-11-26",
            "sampled_rank": 807,
            "sample_days": 30,
            "reliability_label": "정확 집계 (1/25 대응)",
            "reliability_detail": "정확",
            "api_calls": 1,
            "total_docs": None,
            "total_docs_capped": False,
            "source": "section_blog",
        }
        with (
            patch(
                "services.naver_blog_activity.estimate_30d_blog_volume_ncp",
                side_effect=RuntimeError("NCP 블로그 검색 API 오류 (400): Invalid sort value (date not supported)"),
            ),
            patch("services.naver_blog_activity.estimate_30d_blog_volume_web", return_value=web_stub),
        ):
            res = estimate_30d_blog_volume("펫캠", engine="ncp_auto")
            cmp_res = compare_30d_blog_volumes("펫캠", mode="compare")

        self.assertEqual(res["source"], "section_blog")
        self.assertEqual(res["estimated_30d"], 807)
        self.assertIn("400", res["ncp_fallback_reason"])
        self.assertEqual(cmp_res["primary"]["estimated_30d"], 807)
        self.assertEqual(cmp_res["primary_source"], "section_blog")
        self.assertFalse(cmp_res["comparison"]["both_ok"])

    def test_compare_and_sqlite_benchmark_summary_aggregation(self):
        pairs = [
            ("충전식 홈캠", 160, "binary_exact", 156, "section_exact"),
            ("펫캠", 818, "binary_exact", 807, "section_exact"),
            ("쿠쿠가열식가습기", 1240, "extrapolated", 1217, "section_split_exact"),
        ]
        for kw, ncp_v, ncp_m, web_v, web_m in pairs:
            ncp_stub = {"estimated_30d": ncp_v, "method": ncp_m, "reliability_label": "기존", "total_docs": 5000, "source": "ncp_api"}
            web_stub = {"estimated_30d": web_v, "method": web_m, "reliability_label": "신규", "total_docs": None, "total_docs_capped": False, "source": "section_blog"}
            with (
                patch("services.naver_blog_activity.estimate_30d_blog_volume_ncp", return_value=ncp_stub),
                patch("services.naver_blog_activity.estimate_30d_blog_volume_web", return_value=web_stub),
            ):
                bundle = compare_30d_blog_volumes(kw, mode="compare")
            save_blog_volume_benchmark(bundle["comparison"], source_context="detail", db_path=self.db_path)

        df = list_blog_volume_benchmarks(db_path=self.db_path)
        self.assertEqual(len(df), 3)

        summary = get_blog_volume_benchmark_summary(db_path=self.db_path)
        self.assertEqual(summary["valid_pairs"], 3)
        self.assertEqual(summary["unique_keywords"], 3)
        self.assertLess(summary["median_abs_err_pct"], 3.0)
        self.assertEqual(summary["within_10pct_rate"], 100.0)
        self.assertEqual(len(summary["tier_df"]), 2)  # 100~999건, 1,000~2,999건

        clear_blog_volume_benchmarks(db_path=self.db_path)
        self.assertEqual(len(list_blog_volume_benchmarks(db_path=self.db_path)), 0)


if __name__ == "__main__":
    unittest.main()
