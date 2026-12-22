#!/bin/bash
# 더블클릭 설치 (macOS). 필요한 도구를 확인하고, 없는 것은 안내하거나 대신 설치한 뒤 엔진을 받아 빌드한다.
# 처음 열 때 "확인되지 않은 개발자" 경고가 나오면: 파일을 오른쪽 클릭 → 열기 → 열기.
cd "$(dirname "$0")"
chmod +x install.sh start.sh HBFSweep.command 2>/dev/null
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
ask() { local a; read -r -p "$1 [Enter = 예 / n = 아니오] " a; [ -z "$a" ] || [ "$a" = "y" ] || [ "$a" = "Y" ] || [ "$a" = "예" ]; }
pause_exit() { echo; read -r -p "Enter 를 누르면 창을 닫습니다." _; exit "${1:-1}"; }

say "HBFSweep 설치 ($(cat VERSION 2>/dev/null))"

# 1) Xcode 명령줄 도구 (C++ 컴파일러, git)
if ! xcode-select -p >/dev/null 2>&1; then
  say "1/4 C++ 컴파일러(Xcode 명령줄 도구)가 없습니다. 설치 창을 엽니다 → '설치'를 누르세요."
  xcode-select --install 2>/dev/null
  echo "설치가 끝날 때까지 기다립니다 (몇 분) …"
  until xcode-select -p >/dev/null 2>&1; do sleep 10; done
fi
echo "[ok] 컴파일러 · git"

# 2) Python 3.10+
PY=""
for p in python3.15 python3.14 python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then PY="$(command -v "$p")"; break; fi
done
if [ -z "$PY" ]; then
  if command -v brew >/dev/null 2>&1 && ask "2/4 Python 3.10 이상이 없습니다. Homebrew로 설치할까요?"; then
    brew install python || pause_exit 1
    PY="$(brew --prefix)/bin/python3"
  else
    say "2/4 Python 3.10 이상이 필요합니다. 브라우저에서 python.org 설치 파일(.pkg)을 받아 설치한 뒤 이 파일을 다시 더블클릭하세요."
    open "https://www.python.org/downloads/macos/"
    pause_exit 1
  fi
fi
echo "[ok] Python $("$PY" -c 'import platform; print(platform.python_version())')"

# 3) cmake 3.20+ (없으면 Homebrew, 없으면 Python 패키지로 사용자 폴더에 설치 — 관리자 암호 불필요)
if ! command -v cmake >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1 && ask "3/4 cmake가 없습니다. Homebrew로 설치할까요?"; then
    brew install cmake || pause_exit 1
  elif ask "3/4 cmake가 없습니다. Python 패키지로 내 사용자 폴더에 설치할까요 (약 50 MB)?"; then
    "$PY" -m pip install --user --quiet cmake || "$PY" -m pip install --user --quiet --break-system-packages cmake || pause_exit 1
    export PATH="$("$PY" -m site --user-base)/bin:$PATH"
  else
    pause_exit 1
  fi
fi
echo "[ok] $(cmake --version | head -1)"

# 4) 기기 이름 → 엔진 받기 · 빌드
DEF="$( (cat device.txt 2>/dev/null || scutil --get LocalHostName 2>/dev/null || hostname -s) | head -1 | tr 'A-Z' 'a-z' | tr -c 'a-z0-9._\n-' '-')"
say "4/4 기기 이름 (결과 저장소 폴더 이름). 그대로 쓰려면 Enter"
read -r -p "기기 이름 [$DEF]: " DEV; DEV="${DEV:-$DEF}"
echo "엔진 두 개를 GitHub에서 받아 빌드합니다 (인터넷 필요, 1 – 수 분) …"
PATH="$(dirname "$PY"):$PATH" ./install.sh "$DEV" || { say "설치 실패: 위 메시지를 확인하세요 (engines/cmake_build.log)"; pause_exit 1; }

say "설치 끝. 다음부터는 HBFSweep.command 를 더블클릭하면 됩니다."
if ask "지금 실행할까요?"; then exec ./HBFSweep.command; fi
pause_exit 0
