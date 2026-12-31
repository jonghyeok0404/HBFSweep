#!/bin/bash
# HBFSweep 엔진 설치: GitHub 최신 커밋(아래 고정)의 ServeLoop + FlashLab HBFSim을 engines/에 받아 빌드한다.
# 사용: ./install.sh [기기이름]   (비우면 컴퓨터 이름)      예) ./install.sh my-mac
# 다시 실행해도 안전: 이미 받은 저장소는 지정 커밋으로 맞추고 빌드만 갱신한다. 원본 소스는 고치지 않는다.
set -euo pipefail
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
DEV="${1:-$(cat device.txt 2>/dev/null || true)}"
[ -n "$DEV" ] || { DEV="$( (scutil --get LocalHostName 2>/dev/null || hostname -s) | head -1 | tr "A-Z" "a-z" | tr -c "a-z0-9._\n-" "-")"; echo "기기 이름을 주지 않아 컴퓨터 이름을 씁니다: $DEV (바꾸려면 ./install.sh <이름>)"; }
echo "$DEV" > device.txt
HBFSIM_REF="${HBFSIM_REF:-2f76b468490f4eff936d90d6b9acbca5fdce7191}"      # FlashLabAE/HBFSim main (2026-12-02)
HBFSIM_NEW_REF="${HBFSIM_NEW_REF:-1d0d196cf4d3473979bddd3afe286134c674cf1f}"  # 앱에서 고를 수 있는 새 엔진: main (2026-12-22)
SERVELOOP_REF="${SERVELOOP_REF:-7d5d7a4b767d131225cd93bb6f8056f4ef67b278}"  # FlashLabAE/ServeLoop main (2026-10-31)
PY=""
for p in python3.15 python3.14 python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then PY="$(command -v "$p")"; break; fi
done
[ -n "$PY" ] || { echo "Python 3.10 이상이 필요합니다 (brew install python)"; exit 1; }
for t in git cmake c++; do command -v $t >/dev/null || { echo "$t 가 필요합니다 (brew install cmake / xcode-select --install)"; exit 1; }; done
CMAKE_V=$(cmake --version | head -1)
mkdir -p engines
get() {  # 이름 주소 커밋
  if [ ! -d "engines/$1/.git" ]; then git clone --quiet "$2" "engines/$1"; fi
  git -C "engines/$1" fetch --quiet origin
  git -C "engines/$1" checkout --quiet "$3"
  echo "$1 $(git -C "engines/$1" log -1 --format='%h %ci')"
}
get HBFSim https://github.com/FlashLabAE/HBFSim.git "$HBFSIM_REF"
get ServeLoop https://github.com/FlashLabAE/ServeLoop.git "$SERVELOOP_REF"
NCPU=$("$PY" -c 'import os; print(os.cpu_count())')
J=$(( NCPU > 2 ? NCPU - 1 : 1 ))
# 앱 폴더를 옮기거나 복사했으면 예전 위치 기준의 빌드 설정이 남아 cmake가 거부함 → 그때만 새로 빌드. 실패하면 예전 빌드를 되돌림
BUILD_DONE=no
check_moved() {
  local d="engines/$1" c="engines/$1/build/CMakeCache.txt" was
  [ -f "$c" ] || return 0
  was=$(sed -n 's/^CMAKE_HOME_DIRECTORY:INTERNAL=//p' "$c")
  [ "$was" = "$PWD/$d" ] || [ "$was" = "$(cd "$d" && pwd -P)" ] && return 0
  echo "앱 폴더 위치가 바뀌어 $1 을(를) 새로 빌드합니다"
  if [ -d "$d/build.moved" ]; then rm -rf "engines/$1/build"; else mv "$d/build" "$d/build.moved"; fi
}
finish_builds() {
  local n
  for n in HBFSim HBFSim-pagecount HBFSim-1d0d196 HBFSim-1d0d196-pagecount HBFSim-2f76b46-mod1 HBFSim-1d0d196-mod1; do
    [ -d "engines/$n/build.moved" ] || continue
    if [ "$BUILD_DONE" = yes ]; then rm -rf "engines/$n/build.moved"
    else rm -rf "engines/$n/build"; mv "engines/$n/build.moved" "engines/$n/build"; fi
  done
}
trap finish_builds EXIT
check_moved HBFSim; check_moved HBFSim-pagecount
T0=$(date +%s)
cmake -S engines/HBFSim -B engines/HBFSim/build -DCMAKE_BUILD_TYPE=Release -DPython3_EXECUTABLE="$PY" > engines/cmake_configure.log 2>&1 || { tail -20 engines/cmake_configure.log; exit 1; }
cmake --build engines/HBFSim/build --parallel "$J" --target hbfsim hbfsim_reference > engines/cmake_build.log 2>&1 || { tail -30 engines/cmake_build.log; exit 1; }
# 페이지별 횟수 집계용 엔진: 같은 커밋의 사본에만 패치를 넣어 따로 빌드 (원본 engines/HBFSim 은 그대로). 실패해도 나머지 기능은 됨
PC=engines/HBFSim-pagecount; PATCH="$PWD/patches/hbfsim-page-counts.patch"; PAGE_OK=no
if { [ -d "$PC/.git" ] || git clone --quiet --no-hardlinks engines/HBFSim "$PC"; } \
  && git -C "$PC" fetch --quiet "$PWD/engines/HBFSim" HEAD && git -C "$PC" checkout --quiet --force "$(git -C engines/HBFSim rev-parse HEAD)" \
  && git -C "$PC" apply "$PATCH" \
  && cmake -S "$PC" -B "$PC/build" -DCMAKE_BUILD_TYPE=Release -DPython3_EXECUTABLE="$PY" > engines/cmake_pagecount.log 2>&1 \
  && cmake --build "$PC/build" --parallel "$J" --target hbfsim hbfsim_reference >> engines/cmake_pagecount.log 2>&1; then PAGE_OK=yes
else echo "주의: 페이지별 횟수 집계용 엔진을 만들지 못했습니다 (engines/cmake_pagecount.log). 나머지 기능은 그대로 됩니다"; fi
# 0.8.15: 새 엔진. 이전 엔진(engines/HBFSim)은 그대로 두고 옆에 따로 받아 빌드. 실패해도 이전 엔진으로는 전과 같이 돌아감
NEW=HBFSim-1d0d196; NEW_OK=no; NEW_PAGE_OK=no
build_one() {  # 폴더 로그
  cmake -S "engines/$1" -B "engines/$1/build" -DCMAKE_BUILD_TYPE=Release -DPython3_EXECUTABLE="$PY" > "engines/$2" 2>&1 \
    && cmake --build "engines/$1/build" --parallel "$J" --target hbfsim hbfsim_reference >> "engines/$2" 2>&1
}
if { [ -d "engines/$NEW/.git" ] || git -c advice.detachedHead=false clone --quiet --no-hardlinks engines/HBFSim "engines/$NEW"; } \
  && git -C "engines/$NEW" fetch --quiet "$PWD/engines/HBFSim" refs/remotes/origin/main && git -C "engines/$NEW" checkout --quiet "$HBFSIM_NEW_REF" \
  && check_moved "$NEW" && build_one "$NEW" cmake_new.log; then
  NEW_OK=yes; echo "$NEW $(git -C "engines/$NEW" log -1 --format='%h %ci')"
  if { [ -d "engines/$NEW-pagecount/.git" ] || git -c advice.detachedHead=false clone --quiet --no-hardlinks "engines/$NEW" "engines/$NEW-pagecount"; } \
    && git -C "engines/$NEW-pagecount" fetch --quiet "$PWD/engines/$NEW" HEAD && git -C "engines/$NEW-pagecount" checkout --quiet --force "$HBFSIM_NEW_REF" \
    && git -C "engines/$NEW-pagecount" apply "$PATCH" && check_moved "$NEW-pagecount" && build_one "$NEW-pagecount" cmake_new_pagecount.log; then NEW_PAGE_OK=yes
  else echo "주의: 새 엔진의 페이지별 횟수 집계용 사본을 만들지 못했습니다 (engines/cmake_new_pagecount.log)"; fi
else echo "주의: 새 엔진(HBFSim 1d0d196)을 만들지 못했습니다 (engines/cmake_new.log). 이전 엔진은 그대로 됩니다"; fi
# 0.8.17: ServeLoop 수정판. 원본(engines/ServeLoop)은 그대로 두고 7d5d7a4로 고정한 사본에만 패치를 넣음 (빌드 없음). 실패해도 원본으로는 전과 같이 돌아감
SLM=ServeLoop-7d5d7a4-mod1; SLM_OK=no; SLPATCH="$PWD/patches/serveloop-recompute-target.patch"
if { [ -d "engines/$SLM/.git" ] || git -c advice.detachedHead=false clone --quiet --no-hardlinks engines/ServeLoop "engines/$SLM"; } \
  && git -C "engines/$SLM" fetch --quiet "$PWD/engines/ServeLoop" HEAD && git -C "engines/$SLM" checkout --quiet --force 7d5d7a4b767d131225cd93bb6f8056f4ef67b278 \
  && git -C "engines/$SLM" clean -fdq && git -C "engines/$SLM" apply "$SLPATCH"; then SLM_OK=yes
else echo "주의: ServeLoop 수정판을 만들지 못했습니다. 원본 ServeLoop은 그대로 됩니다"; fi
# 0.8.21: HBFSim 수정판 (시간별 온도 기록). 원본은 그대로 두고 커밋을 고정한 사본에만 패치를 넣어 빌드. 실패해도 원본으로는 전과 같이 돌아감
build_mod() {  # 커밋 → engines/HBFSim-<짧은 커밋>-mod1
  local v="${1:0:7}-mod1" d="engines/HBFSim-${1:0:7}-mod1"
  { [ -d "$d/.git" ] || git -c advice.detachedHead=false clone --quiet --no-hardlinks engines/HBFSim "$d"; } \
    && git -C "$d" fetch --quiet "$PWD/engines/HBFSim" refs/remotes/origin/main && git -C "$d" checkout --quiet --force "$1" \
    && git -C "$d" clean -fdq -e build -e build.moved && git -C "$d" apply "$PWD/patches/hbfsim-$v.patch" && git -C "$d" apply "$PATCH" \
    && check_moved "HBFSim-$v" && build_one "HBFSim-$v" "cmake_$v.log" && return 0
  rm -f "$d/HBFSWEEP_VARIANT"      # 앱은 이 파일이 있어야 수정판으로 인정
  echo "주의: HBFSim 수정판 $v 을(를) 만들지 못했습니다 (engines/cmake_$v.log). 원본 엔진은 그대로 됩니다"; return 1
}
MOD_OLD_OK=no; MOD_NEW_OK=no
if build_mod 2f76b468490f4eff936d90d6b9acbca5fdce7191; then MOD_OLD_OK=yes; fi
if build_mod 1d0d196cf4d3473979bddd3afe286134c674cf1f; then MOD_NEW_OK=yes; fi
BUILD_S=$(( $(date +%s) - T0 ))
[ -x engines/HBFSim/build/hbfsim ] || { echo "빌드 결과 build/hbfsim 이 없습니다"; exit 1; }
BUILD_DONE=yes
cat > engines/engines.lock <<J
device=$DEV
python=$PY
python_version=$("$PY" -c 'import platform; print(platform.python_version())')
cmake=$CMAKE_V
hbfsim=$(git -C engines/HBFSim rev-parse HEAD)
serveloop=$(git -C engines/ServeLoop rev-parse HEAD)
hbfsim_new=$(git -C "engines/$NEW" rev-parse HEAD 2>/dev/null || echo -)
hbfsim_new_ok=$NEW_OK
hbfsim_mod_ok=$MOD_OLD_OK
hbfsim_new_mod_ok=$MOD_NEW_OK
serveloop_mod_ok=$SLM_OK
serveloop_mod_patch=$(shasum -a 256 "$SLPATCH" | cut -c1-16)
page_count_engine=$PAGE_OK
page_count_engine_new=$NEW_PAGE_OK
page_count_patch=$(shasum -a 256 "$PATCH" | cut -c1-16)
build_seconds=$BUILD_S
installed=$(date '+%Y-%m-%d %H:%M:%S %z')
J
echo "설치 완료 ($BUILD_S 초 빌드). 실행: ./start.sh  또는 HBFSweep.command 더블클릭"
cat engines/engines.lock
