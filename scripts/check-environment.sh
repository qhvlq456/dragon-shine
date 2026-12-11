#!/usr/bin/env sh
# dragon-shine-planning 1차 환경 점검(macOS·Linux·Git Bash). 파이썬을 찾으면 doctor.py로 넘긴다.
# 사용법: sh check-environment.sh [프로젝트 경로]
PROJECT="${1:-$(pwd)}"
HERE="$(cd "$(dirname "$0")" && pwd)"
for exe in python3 python; do
  if command -v "$exe" >/dev/null 2>&1; then
    if "$exe" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)'; then
      echo "[통과] $("$exe" --version 2>&1) ($exe)"
      exec "$exe" "$HERE/doctor.py" --root "$PROJECT"
    fi
    echo "[경고] $("$exe" --version 2>&1)는 3.9 미만입니다."
  fi
done
echo "[실패] 파이썬 3.9 이상을 찾지 못했습니다."
echo "       → macOS: brew install python  /  Ubuntu: sudo apt install python3  (SETUP.md 1장)"
exit 1
