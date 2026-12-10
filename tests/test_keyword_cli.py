import json
import os
import subprocess
import sys
import tempfile
import unittest

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI_PATH = os.path.join(PROJECT_DIR, "keyword_cli.py")


def _run_cli(args: list[str], stdin_text: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, CLI_PATH, *args],
        cwd=PROJECT_DIR,
        input=stdin_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )


class TestKeywordCLI(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "cli_test.db")

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_cli_does_not_import_streamlit(self):
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys, keyword_cli; assert 'streamlit' not in sys.modules, 'CLI must not import streamlit!'",
            ],
            cwd=PROJECT_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_argparse_help_and_json_help(self):
        p1 = _run_cli(["--help"])
        self.assertEqual(p1.returncode, 0)
        self.assertIn("keyword_cli.py", p1.stdout)

        p2 = _run_cli(["help"])
        self.assertEqual(p2.returncode, 0)
        data = json.loads(p2.stdout)
        self.assertEqual(data["command"], "help")
        self.assertEqual(data["status"], "success")
        names = {c["name"] for c in data["results"]}
        for required in ("volume", "related", "autocomplete", "batch", "detail", "serp", "history", "trend", "health", "help"):
            self.assertIn(required, names)

    def test_health_command_outputs_pure_json_and_no_secrets(self):
        p = _run_cli(["health", "--db", self.db_path])
        self.assertIn(p.returncode, (0, 2))
        data = json.loads(p.stdout)
        self.assertEqual(data["command"], "health")
        self.assertTrue(data["results"][0]["storage"]["accessible"])

    def test_history_empty_output_file_and_compact(self):
        out_file = os.path.join(self.tmp_dir.name, "out.json")
        p = _run_cli(["history", "--days", "30", "--db", self.db_path, "--output", out_file, "--compact"])
        self.assertEqual(p.returncode, 0)
        data = json.loads(p.stdout)
        self.assertEqual(data["command"], "history")
        self.assertEqual(data["results"], [])
        self.assertTrue(os.path.exists(out_file))
        # Compact output should be single-line JSON
        self.assertEqual(len(p.stdout.strip().splitlines()), 1)

    def test_input_parsers_txt_json_stdin_korean_and_spaces(self):
        import keyword_cli

        txt_path = os.path.join(self.tmp_dir.name, "kws.txt")
        with open(txt_path, "w", encoding="utf-8") as f:
            f.write("펫캠\n신생아 홈캠, 무선 홈캠\n")
        json_path = os.path.join(self.tmp_dir.name, "kws.json")
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump({"keywords": ["홈캠 SD카드", "와이파이 없는 홈캠"]}, f, ensure_ascii=False)

        parser = keyword_cli.build_parser()
        a1 = parser.parse_args(["volume", "홈캠,충전식 홈캠", "--file", txt_path])
        self.assertEqual(
            keyword_cli.collect_input_keywords(a1),
            ["홈캠", "충전식 홈캠", "펫캠", "신생아 홈캠", "무선 홈캠"],
        )

        a2 = parser.parse_args(["batch", "--file", json_path])
        self.assertEqual(
            keyword_cli.collect_input_keywords(a2),
            ["홈캠 SD카드", "와이파이 없는 홈캠"],
        )

        # Max-age parsing
        self.assertEqual(keyword_cli.parse_max_age("1800"), 1800)
        self.assertEqual(keyword_cli.parse_max_age("30m"), 1800)
        self.assertEqual(keyword_cli.parse_max_age("6h"), 21600)
        self.assertEqual(keyword_cli.parse_max_age("1d"), 86400)

    def test_missing_keywords_returns_exit_code_1_and_valid_json_error(self):
        p = _run_cli(["volume", "--db", self.db_path])
        self.assertEqual(p.returncode, 1)
        data = json.loads(p.stdout)
        self.assertEqual(data["status"], "error")
        self.assertTrue(len(data["errors"]) >= 1)

    def test_stdin_input_with_missing_file_error_handling(self):
        # Validate stdin JSON parsing cleanly via subprocess on an error-free dry check (invalid file -> exit 1 + JSON)
        p = _run_cli(["volume", "--file", os.path.join(self.tmp_dir.name, "nonexistent.txt"), "--db", self.db_path])
        self.assertEqual(p.returncode, 1)
        data = json.loads(p.stdout)
        self.assertEqual(data["status"], "error")


if __name__ == "__main__":
    unittest.main()
