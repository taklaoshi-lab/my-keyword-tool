import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from streamlit.testing.v1 import AppTest

from services.history_store import SessionHistoryStore
from services.naver_ad import sanitize_api_key_value

ROOT = Path(__file__).resolve().parent.parent
APP_FILE = str(ROOT / "app.py")


class TestEditionModesAndSessionHistory(unittest.TestCase):
    def test_session_history_store_isolated_crud_and_json_roundtrip(self):
        store_a = SessionHistoryStore()
        store_b = SessionHistoryStore()

        rid = store_a.save_entry(
            mode="naver",
            keyword="가열식 가습기",
            monthly_search=134300,
            blog_30d=8500,
            doc_count=177271,
            saturation_pct=6.3,
            grade="B+",
            score=58,
            verdict="테스트 판정",
            payload={"keyword": "가열식 가습기", "target_df": pd.DataFrame([{"키워드": "가열식가습기", "총검색량": 134300}])},
        )
        self.assertEqual(rid, 1)
        # User B's session store must remain 100% isolated from User A
        self.assertTrue(store_b.list_entries().empty)
        self.assertEqual(len(store_a.list_entries()), 1)

        detail = store_a.get_detail(rid)
        self.assertIsNotNone(detail)
        self.assertIsInstance(detail["payload"]["target_df"], pd.DataFrame)
        self.assertEqual(detail["payload"]["target_df"].iloc[0]["키워드"], "가열식가습기")

        # Export JSON from A -> import into B -> verify duplicate skip on 2nd import
        raw = store_a.export_json()
        added1 = store_b.import_json(raw)
        added2 = store_b.import_json(raw)
        self.assertEqual(added1, 1)
        self.assertEqual(added2, 0)
        self.assertEqual(store_b.get_stats()["naver"], 1)

        store_a.delete_entry(rid)
        self.assertTrue(store_a.list_entries().empty)

    def test_app_pro_edition_renders_5_top_level_tabs(self):
        with patch.dict(os.environ, {"APP_EDITION": "pro", "APP_PASSWORD": ""}, clear=False):
            at = AppTest.from_file(APP_FILE, default_timeout=25)
            at.run()
        self.assertFalse(at.exception, f"Pro AppTest exception: {at.exception}")
        tab_labels = [t.label for t in at.tabs]
        self.assertTrue(any("네이버 키워드 분석" in l for l in tab_labels))
        self.assertTrue(any("다중 키워드 일괄 분석" in l for l in tab_labels))
        self.assertTrue(any("구글 키워드 분석" in l for l in tab_labels))
        self.assertTrue(any("조사 기록" in l for l in tab_labels))
        self.assertTrue(any("1/25 비교 집계" in l for l in tab_labels))

    def test_app_lite_edition_renders_only_3_naver_tabs_and_hides_pro_ui(self):
        with patch.dict(
            os.environ,
            {"APP_EDITION": "lite", "LITE_USE_JAN25": "false", "APP_PASSWORD": ""},
            clear=False,
        ):
            at = AppTest.from_file(APP_FILE, default_timeout=25)
            at.run()
        self.assertFalse(at.exception, f"Lite AppTest exception: {at.exception}")
        tab_labels = [t.label for t in at.tabs]
        self.assertTrue(any("네이버 키워드 분석" in l for l in tab_labels))
        self.assertTrue(any("다중 키워드 일괄 분석" in l for l in tab_labels))
        self.assertTrue(any("조사 기록" in l for l in tab_labels))
        self.assertFalse(any("구글 키워드 분석" in l for l in tab_labels))
        self.assertFalse(any("1/25 비교 집계" in l for l in tab_labels))

    def test_app_lite_shared_cloud_mode_uses_session_isolation_and_key_file_ui(self):
        with patch.dict(
            os.environ,
            {
                "APP_EDITION": "lite",
                "STREAMLIT_SHARING_MODE": "true",
                "LITE_USE_JAN25": "false",
                "APP_PASSWORD": "",
            },
            clear=False,
        ):
            at = AppTest.from_file(APP_FILE, default_timeout=25)
            at.run()
        self.assertFalse(at.exception, f"Lite Cloud AppTest exception: {at.exception}")
        tab_labels = [t.label for t in at.tabs]
        self.assertFalse(any("구글 키워드 분석" in l for l in tab_labels))
        self.assertFalse(any("1/25 비교 집계" in l for l in tab_labels))
        # Verify shared cloud session starts with clean isolated session store (0 records)
        self.assertIn("session_history_store", at.session_state)
        self.assertEqual(at.session_state["session_history_store"].get_stats()["total"], 0)

    def test_sanitize_api_key_value_strips_accidental_korean_labels(self):
        self.assertEqual(sanitize_api_key_value("CUSTOMER_ID: 4429081", numeric_only=True), "4429081")
        self.assertEqual(sanitize_api_key_value("고객ID 4429081 ", numeric_only=True), "4429081")
        self.assertEqual(
            sanitize_api_key_value("엑세스라이선스 0100000000abcdef123456"),
            "0100000000abcdef123456",
        )
        self.assertEqual(
            sanitize_api_key_value("비밀키: AQAAAAD0xyz987654\n"),
            "AQAAAAD0xyz987654",
        )
        self.assertEqual(
            sanitize_api_key_value("Client ID: abcd123456"),
            "abcd123456",
        )
        self.assertEqual(sanitize_api_key_value("  clean_key_value  "), "clean_key_value")


if __name__ == "__main__":
    unittest.main()
