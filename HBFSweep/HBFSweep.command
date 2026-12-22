#!/bin/bash
# 더블클릭 실행: 서버를 띄우고 브라우저를 연다. 이 창을 닫으면 서버도 끝난다.
cd "$(dirname "$0")"
PORT=8790
( sleep 2; open "http://127.0.0.1:$PORT" ) &
./start.sh "" "$PORT"
