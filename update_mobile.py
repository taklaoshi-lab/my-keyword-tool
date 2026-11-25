import os
import subprocess
import sys
from datetime import datetime

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
os.chdir(PROJECT_DIR)


def run_git(*args: str, check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=PROJECT_DIR,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=check,
    )


def main() -> int:
    print("==================================================")
    print("  모바일(Streamlit Cloud) 자동 업데이트 시작")
    print("==================================================\n")

    ver = run_git("--version")
    if ver.returncode != 0:
        print("[오류] Git이 설치되어 있지 않습니다.")
        return 1

    add_res = run_git("add", ".")
    if add_res.returncode != 0:
        print(f"[오류] git add 실패: {add_res.stderr.strip()}")
        return 1

    staged_res = run_git("diff", "--cached", "--name-only")
    staged_files = [line.strip() for line in staged_res.stdout.splitlines() if line.strip()]

    # Security guard: never allow .env or secrets.toml to be committed
    for fpath in staged_files:
        norm = fpath.replace("\\", "/").lower()
        if norm == ".env" or norm.startswith(".env.") or norm.endswith("secrets.toml") or norm.startswith(".venv/"):
            print(f"[보안 차단] 민감 파일({fpath})이 감지되어 업로드를 중단했습니다!")
            run_git("reset", "HEAD", fpath)
            return 1

    if not staged_files:
        print("변경된 파일이 없습니다. 모바일이 이미 최신 상태입니다!")
        return 0

    print(f"[업로드 예정 변경 파일 ({len(staged_files)}개)]")
    status_res = run_git("status", "--short")
    print(status_res.stdout.strip())
    print()

    try:
        memo = input("업데이트 메모 입력 (그냥 Enter 누르면 자동 기록): ").strip()
    except EOFError:
        memo = ""

    if not memo:
        memo = f"Update app ({datetime.now().strftime('%Y-%m-%d %H:%M')})"

    print("\n[1/2] 변경 내용 저장 중...")
    commit_res = run_git("commit", "-m", memo)
    if commit_res.returncode != 0:
        print(f"[오류] 커밋 실패:\n{commit_res.stdout}\n{commit_res.stderr}")
        return 1

    print("[2/3] 원격(GitHub) 최신 상태와 동기화 중...")
    pull_res = run_git("pull", "--rebase", "origin", "main")
    if pull_res.returncode != 0:
        print(f"[오류] 원격 동기화 실패:\n{pull_res.stdout}\n{pull_res.stderr}")
        return 1

    print("[3/3] GitHub로 업로드 중... (모바일 자동 반영)")
    push_res = subprocess.run(["git", "push", "origin", "main"], cwd=PROJECT_DIR)
    if push_res.returncode != 0:
        print("\n[오류] GitHub 업로드에 실패했습니다. 인터넷 연결 또는 로그인 상태를 확인해주세요.")
        return 1

    print("\n==================================================")
    print("  완료! 10~30초 후 핸드폰에서 새로고침하면")
    print("  최신 기능이 자동으로 반영됩니다.")
    print("==================================================")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
