#!/bin/bash
# HBFSweep 실행. 사용: ./start.sh [병렬작업수] [포트]
#   병렬작업수를 비우면 CPU 수 - 1. 결과는 store/<기기이름>/ 에 쌓인다 (기기이름 = device.txt).
set -e
cd "$(dirname "$0")"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
[ -f engines/engines.lock ] || { echo "먼저 ./install.sh <기기이름> 을 실행하세요"; exit 1; }
PY=$(sed -n 's/^python=//p' engines/engines.lock)
DEV=$(cat device.txt)
CPUS=$("$PY" -c 'import os; print(os.cpu_count())')
WORKERS="${1:-}"; WORKERS="${WORKERS:-$(( CPUS > 1 ? CPUS - 1 : 1 ))}"
PORT="${2:-8790}"
export HBFSWEEP_SERVELOOP="$PWD/engines/ServeLoop" HBFSWEEP_SIMULATOR="$PWD/engines/HBFSim/build/hbfsim"
echo "기기 $DEV · CPU $CPUS · 병렬 $WORKERS · http://127.0.0.1:$PORT"
exec "$PY" app.py --device "$DEV" --workers "$WORKERS" --max-workers "$CPUS" --port "$PORT"
