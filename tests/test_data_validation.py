import json
import math
import os
import sys
import unittest
from unittest.mock import patch

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

from services.keyword_analysis import sanitize_json_value
from services.keyword_scoring import (
    SCORING_VERSION,
    evaluate_keyword_opportunity,
    evaluate_preliminary_keyword,
    grade_keyword_row,
    validate_keyword_data_quality,
)
from services.naver_ad import _parse_count_with_status, get_keyword_volumes_with_meta


class _FakeResponse:
    def __init__(self, status_code: int, payload, text: str = ""):
        self.status_code = status_code
        self._payload = payload
        self.text = text or str(payload)

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class TestDataValidation(unittest.TestCase):
    def test_parse_count_distinguishes_zero_estimated_and_errors(self):
        self.assertEqual(_parse_count_with_status(0), (0, "ok"))
        self.assertEqual(_parse_count_with_status("0"), (0, "ok"))
        self.assertEqual(_parse_count_with_status("1,250"), (1250, "ok"))
        self.assertEqual(_parse_count_with_status("< 10"), (5, "estimated"))
        self.assertEqual(_parse_count_with_status(None), (None, "api_error"))
        self.assertEqual(_parse_count_with_status(""), (None, "api_error"))
        self.assertEqual(_parse_count_with_status("abc"), (None, "api_error"))
        self.assertEqual(_parse_count_with_status(-10), (None, "api_error"))
        self.assertEqual(_parse_count_with_status(True), (None, "api_error"))

    def test_volume_exceeds_total_docs_and_low_reliability_warnings(self):
        # Real-world case from spec: 와이파이 없는 홈캠 (30d=30,747 > total=14,708)
        dq = validate_keyword_data_quality(
            monthly_search=1200,
            search_status="ok",
            doc_count=14708,
            vol_info={
                "estimated_30d": 30747,
                "method": "extrapolated",
                "sample_days": 2,
                "reliability_label": "2일 표본 · 참고용(변동 큼)",
            },
            cafe_info={"estimated_30d": 120, "method": "exact", "sample_days": 30},
            partial_errors=["SERP timeout"],
        )
        codes = dq["warning_codes"]
        self.assertIn("VOLUME_EXCEEDS_TOTAL_DOCS", codes)
        self.assertIn("LOW_ESTIMATION_RELIABILITY", codes)
        self.assertIn("API_PARTIAL_FAILURE", codes)
        self.assertIn("INCONSISTENT_SOURCE_SCOPE", codes)
        self.assertTrue(dq["has_high_severity_warning"])

    def test_missing_search_volume_withholds_comprehensive_and_preliminary_grades(self):
        comp = evaluate_keyword_opportunity(
            monthly_search=None,
            doc_count=5000,
            vol_info={"estimated_30d": 100, "method": "exact", "sample_days": 30},
            search_status="not_found",
        )
        self.assertEqual(comp["type"], "comprehensive")
        self.assertEqual(comp["grade"], "PENDING")
        self.assertIsNone(comp["score"])
        self.assertEqual(comp["scoring_version"], SCORING_VERSION)
        self.assertIn("MISSING_SEARCH_VOLUME", comp["data_quality"]["warning_codes"])

        prelim = evaluate_preliminary_keyword(monthly_search=None, doc_count=5000, search_status="not_found")
        self.assertEqual(prelim["type"], "preliminary")
        self.assertEqual(prelim["grade"], "PENDING")
        self.assertIsNone(prelim["score"])
        self.assertEqual(grade_keyword_row(None, 5000, search_status="not_found"), "미확인 (검색량 없음)")

    def test_true_zero_search_volume_preserved_distinct_from_missing(self):
        comp = evaluate_keyword_opportunity(
            monthly_search=0,
            doc_count=500,
            search_status="ok",
        )
        self.assertEqual(comp["grade"], "D-")
        self.assertEqual(comp["score"], 0)
        self.assertNotIn("MISSING_SEARCH_VOLUME", comp["data_quality"]["warning_codes"])

        prelim = evaluate_preliminary_keyword(monthly_search=0, doc_count=500, search_status="ok")
        self.assertEqual(prelim["grade"], "D-")
        self.assertEqual(prelim["score"], 0)

    def test_late_discovery_updates_earlier_not_found(self):
        call_idx = {"n": 0}

        def fake_get(url, headers=None, params=None, timeout=15):
            call_idx["n"] += 1
            if call_idx["n"] == 1:
                # Chunk 1 misses '신규키워드'
                return _FakeResponse(
                    200,
                    {"keywordList": [{"relKeyword": "펫캠", "monthlyPcQcCnt": 400, "monthlyMobileQcCnt": 1500, "compIdx": "높음"}]},
                )
            # Chunk 2 happens to return '신규키워드' as a related keyword!
            return _FakeResponse(
                200,
                {
                    "keywordList": [
                        {"relKeyword": "홈캠", "monthlyPcQcCnt": 1000, "monthlyMobileQcCnt": 3000, "compIdx": "높음"},
                        {"relKeyword": "신규키워드", "monthlyPcQcCnt": 120, "monthlyMobileQcCnt": 380, "compIdx": "중간"},
                    ]
                },
            )

        with patch("services.naver_ad.requests.get", side_effect=fake_get):
            df, meta = get_keyword_volumes_with_meta(
                ["펫캠", "신규키워드", "키3", "키4", "키5", "홈캠"],
                customer_id="1",
                access_license="2",
                secret_key="3",
                delay=0.0,
                retries=0,
            )
        self.assertEqual(meta["api_calls"], 2)
        row = df[df["키워드_정규화"] == "신규키워드"].iloc[0]
        self.assertEqual(row["총검색량"], 500)
        self.assertEqual(row["검색량상태코드"], "ok")

    def test_auth_error_does_not_retry_while_rate_limit_retries_once(self):
        auth_calls = {"n": 0}

        def fake_401(*args, **kwargs):
            auth_calls["n"] += 1
            return _FakeResponse(401, {"error": "unauthorized"}, text="unauthorized")

        with patch("services.naver_ad.requests.get", side_effect=fake_401):
            with self.assertRaises(RuntimeError):
                get_keyword_volumes_with_meta(["펫캠"], customer_id="1", access_license="2", secret_key="3", retries=2, delay=0.0)
        self.assertEqual(auth_calls["n"], 1)  # Must NOT retry auth errors!

        rl_calls = {"n": 0}

        def fake_429_then_200(*args, **kwargs):
            rl_calls["n"] += 1
            if rl_calls["n"] == 1:
                return _FakeResponse(429, {"error": "rate limit"})
            return _FakeResponse(200, {"keywordList": [{"relKeyword": "펫캠", "monthlyPcQcCnt": 100, "monthlyMobileQcCnt": 200, "compIdx": "중간"}]})

        with patch("services.naver_ad.requests.get", side_effect=fake_429_then_200), patch("services.naver_ad.time.sleep"):
            df, _ = get_keyword_volumes_with_meta(["펫캠"], customer_id="1", access_license="2", secret_key="3", retries=1, delay=0.0)
        self.assertEqual(rl_calls["n"], 2)
        self.assertEqual(int(df["총검색량"].iloc[0]), 300)

    def test_json_sanitizer_eliminates_nan_and_infinity(self):
        dirty = {"a": float("nan"), "b": float("inf"), "c": float("-inf"), "d": [1, float("nan"), {"e": 2.5}]}
        cleaned = sanitize_json_value(dirty)
        dumped = json.dumps(cleaned, allow_nan=False)
        parsed = json.loads(dumped)
        self.assertIsNone(parsed["a"])
        self.assertIsNone(parsed["b"])
        self.assertIsNone(parsed["c"])
        self.assertIsNone(parsed["d"][1])
        self.assertEqual(parsed["d"][2]["e"], 2.5)


if __name__ == "__main__":
    unittest.main()
