"""Promote verified `main` branch to `public` branch (for 30-user Lite edition) and optionally build Lite Portable ZIP.

Usage:
  python publish_public.py              # Interactive prompt
  python publish_public.py --yes        # Push main -> origin/public without prompts
  python publish_public.py --yes --zip  # Push main -> origin/public AND rebuild MyKeywordTool_NaverLite.zip
  python publish_public.py --yes --zip --jan25  # Rebuild Lite ZIP with post-1/25 blog volume engine enabled
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
os.chdir(PROJECT_DIR)


def run_git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=PROJECT_DIR,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Publish verified main branch to public (Naver Lite) branch")
    parser.add_argument("--yes", action="store_true", help="확인 질문 없이 바로 public 브랜치 반영")
    parser.add_argument("--zip", action="store_true", help="MyKeywordTool_NaverLite.zip 포터블 배포판도 함께 생성")
    parser.add_argument("--jan25", action="store_true", help="포터블 Lite 빌드 시 1/25 대응 엔진 켜기")
    args = parser.parse_args()

    print("==================================================")
    print("  공유용(Naver Lite) 버전 배포 — main -> public")
    print("==================================================\n")

    branch = run_git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if branch != "main":
        print(f"[오류] 현재 브랜치가 '{branch}'입니다. main 브랜치에서 실행해주세요.")
        return 1

    status = run_git("status", "--short").stdout.strip()
    if status:
        print("[주의] 아직 커밋되지 않은 변경사항이 있습니다:")
        print(status)
        print("\n먼저 '모바일_업데이트.bat'(또는 git commit)으로 main에 저장한 뒤 배포해주세요.")
        return 1

    head_info = run_git("log", "-1", "--oneline").stdout.strip()
    print(f"[배포 대상 커밋 (main)] {head_info}")

    if not args.yes:
        try:
            ans = input("\n이 버전을 공유용 'public' 브랜치(웹 링크 30명 자동 반영)로 배포할까요? (y/N): ").strip().lower()
        except EOFError:
            ans = "n"
        if ans not in ("y", "yes"):
            print("배포를 취소했습니다.")
            return 0

    print("\n[1/2] 로컬 public 브랜치 동기화 및 GitHub 업로드 중...")
    b_res = run_git("branch", "-f", "public", "main")
    if b_res.returncode != 0:
        print(f"[오류] public 브랜치 갱신 실패: {b_res.stderr.strip()}")
        return 1

    p_res = subprocess.run(["git", "push", "origin", "public"], cwd=PROJECT_DIR)
    if p_res.returncode != 0:
        print("[오류] GitHub(origin/public) 업로드 실패. 인터넷 연결 또는 로그인 상태를 확인해주세요.")
        return 1

    do_zip = args.zip
    if not args.yes and not do_zip:
        try:
            z_ans = input("\n윈도우 포터블 ZIP (MyKeywordTool_NaverLite.zip)도 함께 새로 만들까요? (y/N): ").strip().lower()
        except EOFError:
            z_ans = "n"
        do_zip = z_ans in ("y", "yes")

    if do_zip:
        print("\n[2/2] Naver Lite 포터블 ZIP 생성 중...")
        from build_portable import build_portable

        build_portable(edition="lite", lite_use_jan25=args.jan25)
    else:
        print("\n[2/2] 포터블 ZIP 빌드는 건너뛰었습니다. (필요 시 --zip 옵션으로 생성)")

    print("\n==================================================")
    print("  완료! 공유용 웹 링크(public 브랜치)는 10~30초 후")
    print("  자동으로 최신 버전이 반영됩니다.")
    print("==================================================")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
