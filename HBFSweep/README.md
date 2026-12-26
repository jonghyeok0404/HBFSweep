# HBFSweep — FlashLab HBFSim + ServeLoop 실행·스윕 앱

엔진: GitHub 최신 FlashLabAE/HBFSim `2f76b46`(main, 2026-12-02), FlashLabAE/ServeLoop `7d5d7a4`(main, 2026-10-31). 원본 무수정.
0.8.15부터 HBFSim `1d0d196`(main, 2026-12-22)도 함께 설치되어 실행할 때 고를 수 있다. 기본은 이전 엔진 `2f76b46`.
0.8.17부터 ServeLoop 수정판 `7d5d7a4-mod1`도 함께 설치되어 고를 수 있다. 기본은 원본 `7d5d7a4`이고 원본 폴더는 고치지 않는다.
주의: ServeLoop 최신판의 번들 클라이언트는 HBFSim `332036a` 기준이라 최신 HBFSim과 커밋이 다르다(두 저장소 최신을 함께 쓰는 조합).

## 설치 (기기마다 한 번)
필요: macOS(또는 리눅스), Python 3.10+, cmake 3.20+, git, Xcode 명령줄 도구.
```
./install.sh my-mac      # 기기 이름 = 결과 저장소 폴더 이름 (자유, 예: lab-mac · laptop · win-desktop)
```
engines/에 두 저장소를 받고 HBFSim을 빌드한다. engines/engines.lock에 커밋·Python·빌드 시간이 남는다.

## 클릭 설치 (0.7.2)
- macOS: `Install HBFSweep.command` 더블클릭 (처음엔 오른쪽 클릭 → 열기). 컴파일러가 없으면 Apple 설치 창을 띄우고, Python이 없으면 Homebrew로 설치하거나 python.org를 열고, cmake가 없으면 Homebrew 또는 사용자 폴더(pip)로 설치. 기기 이름은 Enter = 컴퓨터 이름. 이후 `HBFSweep.command` 더블클릭.
- Windows: `Install-HBFSweep.bat` 더블클릭 (SmartScreen: 추가 정보 → 실행). 없는 도구는 물어본 뒤 winget으로 설치(Python 3.13, Git, MSYS2), MSYS2에서 GCC·CMake·Ninja 설치, 엔진 빌드, 바탕화면 바로가기 생성.
- 두 경우 모두 설치 중 한 번은 인터넷(GitHub)에서 엔진을 받음.

## 설치·실행 (Windows 10/11, 0.6.4)
필요 (한 번):
1. Python 3.10+ — python.org 설치판 (Microsoft Store 판 말고). 설치 때 "py launcher" 포함.
2. Git for Windows.
3. MSYS2 (https://www.msys2.org, 기본 위치 `C:\msys64`) → "MSYS2 UCRT64" 창에서
   `pacman -S --needed mingw-w64-ucrt-x86_64-gcc mingw-w64-ucrt-x86_64-cmake mingw-w64-ucrt-x86_64-ninja`
```
install.bat win-desktop       :: 엔진 받기 + HBFSim 빌드 (UCRT64 GCC, 정적 링크) → engines\engines.lock
HBFSweep.bat                  :: 더블클릭: 서버 + 브라우저 (창을 닫으면 서버 종료)
start.bat 8 8795              :: 병렬 수·포트 지정
```
- 엔진 원본은 고치지 않는다: HBFSim의 `unistd.h` 의존은 MinGW가 제공. 실행 파일은 `hbfsim.exe`, `hbfsim-reference.exe`.
- 앱의 Windows 처리: 하위 프로세스는 새 프로세스 그룹으로 띄우고 중단은 `taskkill /T`(그 스윕이 띄운 것만), CPU 시간·최대 메모리는 Win32 API(자식 프로세스 제외라 macOS 값보다 작게 나옴), 한글 파일은 `PYTHONUTF8=1`.
- 내보내기: 기본 폴더는 앱 폴더의 `exports`. 다른 폴더는 홈 폴더(`C:\Users\<이름>`)나 앱 폴더 안이어야 하고, 절대 경로(예: `C:\Users\me\Desktop\graphs`)나 `~\…`로 넣는다.
- 대안 (WSL2): `wsl --install -d Ubuntu` → Ubuntu에서 `sudo apt install python3 cmake g++ git` 후 이 폴더를 리눅스 쪽(예: `~/HBFSweep`)에 풀고 `./install.sh win-wsl`, `./start.sh` → Windows 브라우저에서 http://127.0.0.1:8790
- 압축을 풀 때 경로에 한글·공백이 없는 곳(예: `C:\HBFSweep`)을 권장.

## 실행
`HBFSweep.command` 더블클릭, 또는 `./start.sh [병렬수] [포트]` (기본: CPU−1, 포트 8790) → http://127.0.0.1:8790

## 화면
- 기본 실행: 모델·워크로드·구성(1H7F/2H6F/4H4F/6H2F/8H) + 시뮬레이션 종류(스냅샷/전체 구동)·코스트(빠름/보통/정밀) + 1차원 스윕(읽기 시간 tR, 쓰기 시간 tPROG, 쓰기 에너지 중 하나).
  쓰기 시간·쓰기 에너지는 HBF 쓰기가 생기는 전체 구동에서만 결과가 달라진다(스냅샷은 HBF 쓰기 0).
- 개발자 모드: 모든 인자 1·2차원 스윕, HBM 배치·요청 방식·코스트 세부값·GPU 가정 직접 지정.
- 그래프 결과값: 여러 개를 골라 각각 그래프로. 그래프 합치기: 같은 인자로 돌린 1차원 스윕 최대 7개를 한 그래프에(색 + 점 모양 + 선 끝 이름표), SVG/PNG 저장.

## 결과 저장소
store/<기기이름>/<스윕id>.json. 앱의 "결과 저장소" 탭에서 내보내기/가져오기로 기기끼리 합쳐 비교한다
(같은 "실험 키" = 기기·병렬 수를 뺀 설정이 같은 실험).

## 0.6.3: 그래프 배치와 내보내기
- 결과 머리의 "1열/2열/3열": 고른 결과값 그래프를 격자로 배치 (브라우저에 기억).
- "내보내기 ▾": 저장 폴더(앱이 도는 컴퓨터, 기본 `~/HBFSweep/exports`, 홈 폴더 안·숨김 폴더 제외), 하위 폴더(기본 `날짜_기기_스윕id`),
  형식 SVG·PNG·PDF·CSV·JSON, PNG·PDF 배율 1~3×, 대상(화면에 고른 결과값 / 값이 있는 모든 결과값),
  "그래프마다 따로" / "화면 배치대로 한 장(합본)". "폴더에 저장" = 서버가 그 폴더에 씀, "브라우저로 받기" = 다운로드 폴더.
  "기본으로" 버튼은 저장 폴더를 `settings.json`에 남겨 다음에도 씀 (환경변수 `HBFSWEEP_EXPORT_DIR`가 기본값을 바꿈).
- 같은 이름이 있으면 덮어쓰지 않고 `_2`를 붙임. 폴더마다 `manifest.json`(파일·스윕 id·결과값·시각).
- PDF는 브라우저가 그린 JPEG 한 장을 감싼 래스터 PDF. SVG가 원본 벡터.
- 저장소 기록(다른 기기에서 가져온 것 포함)도 그래프·CSV 내보내기 가능. "그래프 합치기"에도 "폴더에 저장".
- API: `GET/POST /api/export/settings`, `POST /api/export`, `GET /api/plot_grid.svg?id=&device=&metrics=a,b&cols=2`, `POST /api/pdf`.

## 0.8.17: ServeLoop 버전 고르기 (2026-12-27)
기본 실행과 개발자 모드의 "ServeLoop 버전"에서 고른다. 고르지 않으면 원본이고 결과·기록·실험 키·CSV가 전과 같다.

| 선택 | 버전 | 다시 계산하던 요청이 또 밀려날 때의 재계산 목표 |
|---|---|---|
| 원본 (기본) | `7d5d7a4` | 프롬프트 길이 (프롬프트를 넘겨 처리했으면 처리한 위치 + 1) |
| 수정판 | `7d5d7a4-mod1` | 프롬프트 길이 + 이미 만든 토큰 수 |

- 고친 곳은 `serveloop/engine.py`의 `_preempt()` 한 곳이다. 내용은 `patches/serveloop-recompute-target.patch`에 있고, 고친 자리에 `HBFSweep 7d5d7a4-mod1` 주석이 있다.
- 차이가 나는 조건: KV를 HBF로 옮기지 않아(HBM이 차면 KV를 버리고 다시 계산) 이미 토큰을 만든 요청이 재계산 도중 또 밀려날 때. 원본은 이때 "decode frontier is inconsistent"로 멈춘다. 그 밖의 실행은 두 버전의 결과가 같다.
- 이런 조건의 결과에는 같은 요청을 거듭 다시 계산한 시간이 들어 있으므로 HBM 용량만의 효과로 읽지 말 것. 밀려난 횟수는 CSV의 `preemptions`에 있다.
- 수정판을 고른 스윕에만 기록에 `serveloop`이 남고 CSV에 같은 이름의 열이 생긴다. `serveloop_version`도 `7d5d7a4-mod1`로 적힌다.
- 수정판은 `engines/ServeLoop-7d5d7a4-mod1`에 따로 둔다. 엔진 단독 모드는 ServeLoop을 거치지 않아 이 선택을 쓰지 않는다.
- 명령줄: `sweep_cli.py --serveloop 7d5d7a4-mod1`.

## 0.8.16: 결과 파일에 돌린 기기·걸린 시간·엔진 버전 (2026-12-27)
결과를 돌릴 때 남긴 저장소 기록에서 읽으므로 전에 돌린 결과도 다시 내보내면 들어간다. 지금 설치된 버전으로 채우지 않으며, 기록에 없으면 빈칸이다. 기존 열·키·값은 그대로다.

- CSV: 맨 끝에 `device`, `cpu`, `sweep_wall_s`(스윕 전체, 멈춰 있던 시간 제외), `app_version`, `hbfsim_version`, `serveloop_version`. 점마다 걸린 시간은 전처럼 `sec`.
- JSON(`_state.json`)과 공유 저장소: `device`, `machine`(CPU, 코어, 메모리, OS), `wall_s`, `workers`, `engines`. Origin 텍스트: 3행 설명 칸.
- 그래프(SVG·PNG·PDF)는 그림을 바꾸지 않고 폴더나 zip의 `manifest.json`에 파일마다 `run`으로 적음(합친 그래프는 `runs`). 브라우저로 그래프만 받으면 `<스윕id>_run_info.json`이 함께 내려감. RAW와 횟수 zip에는 `run_info.json`.

## 0.8.15: 시뮬레이션 엔진 고르기 (2026-12-25)
기본 실행과 개발자 모드의 "시뮬레이션 엔진과 HBF 스택"에서 고른다. 고르지 않으면 이전 엔진이고 결과·기록·실험 키·CSV가 전과 같다.

| 선택 | HBFSim | HBF 스택 | 열저항 (HBF·HBM) |
|---|---|---|---|
| 이전 엔진 (기본) | `2f76b46` | 256 뱅크 (die 16개 × 16) | 2.0 °C/W |
| 새 엔진, 새 기본 스택 | `1d0d196` | 1,024 뱅크 (die 16개 × 64), 스택당 주소 변환 작업자 8개 | 0.9 °C/W |
| 새 엔진, 이전 스택 | `1d0d196` | 이전 엔진과 같음 | 2.0 °C/W |

- ServeLoop에 든 설정 파일은 이전 구조라 엔진만 바꾸면 스택이 그대로다. 그래서 스택을 함께 고르고 함께 기록한다.
- 새 기본 스택은 엔진의 `configs/systems/*.cfg`와 같은 값이다. 개발자 모드에서는 고른 스택에 맞춰 열저항 칸의 기본값이 바뀌고, 직접 고친 값은 그대로 둔다.
- 새 엔진을 고른 스윕에만 기록에 `hbfsim`, `hbf_stack`이 남고 CSV에 같은 이름의 열이 생긴다. 새 기본 스택에서는 HBF·HBM 최고 온도도 나온다.
- 이전 엔진은 `engines/HBFSim`에 그대로 있고 새 엔진은 `engines/HBFSim-1d0d196`에 따로 빌드한다. 새 엔진 빌드가 실패해도 이전 엔진은 된다.
- 명령줄: `sweep_cli.py --hbfsim 1d0d196 --hbf-stack 1024`.

## 0.8.14: CPU 부하율 표시 (2026-12-25)

- 화면 위쪽 "CPU 18" 옆에 "CPU 부하 53%"처럼 앱이 도는 기기 전체의 CPU 사용률을 5초마다 보여 줌. 화면이 보일 때만 재고, 못 재면 표시를 숨김. 스윕과 결과에는 영향 없음.
- Mac: macmon이 있으면 macmon의 `cpu_active_ratio`(활성 상태 보기와 같은 뜻), 없거나 실패하면 운영체제 값. Linux(`/proc/stat`)와 Windows(`GetSystemTimes`)는 운영체제 값이라 따로 설치할 것이 없음.
- API: `GET /api/cpu` → `{"pct": 53.0, "source": "macmon"}`.

## 0.8.13: 여럿이 함께 쓰는 서버용 옵션 (2026-12-25)

- 환경변수 `HBFSWEEP_SERVER=1`을 주고 켰을 때만 적용됨. 기본은 꺼짐이고 개인 설치본의 화면과 동작은 전과 같음.
- "실행"과 "이어서"가 언제나 대기열로 들어가 스윕이 하나씩 차례대로 돎.
- 스윕 중단, 대기열에서 빼기, 일시정지는 작업 이름을 보여 주고 확인을 받음. 대기열을 한꺼번에 비우는 것은 막음.
- 업데이트 적용, 공유 저장소 주소와 저장 방식 바꾸기, GitHub 로그인은 화면에서 막음. 관리자가 서버에서 직접 함.
- 로그인이 없으므로 누가 눌렀는지는 가리지 못함. 확인하고 누르면 남의 작업도 멈출 수 있음.
- 모든 설치본: 다른 웹사이트가 브라우저를 통해 스윕을 시작·중단하거나 기록 가져오기·내보내기를 부르지 못하게 함. 화면과 명령줄 도구는 그대로 씀.

## 0.8.12: 공유 저장소에 저장 (2026-12-25)
- 기본 꺼짐. 결과 저장소 → 기기 "공유 저장소" → "이 앱의 결과를 공유 저장소에 저장"에서 "버튼을 누를 때만" 또는 "스윕이 끝나면 자동으로"를 고름. 설정은 설치본마다 따로(`shared.json`).
- 자동: 실행 버튼 위에 "내 이름"과 "공유 폴더(선택)" 칸이 생기고 이름이 없으면 실행하지 않음. 끝난 스윕을 올림(중단한 스윕은 제외). 버튼: 연 결과의 "공유 저장소에 저장"으로 예전 결과도 올릴 수 있음.
- 올리는 것: `<폴더>/<스윕id>_<기기>_<이름>/`에 `record.json`(앱에서 여는 기록), CSV와 `_state.json`(내보내기와 같은 분석용 값 포함), `README.md`(돌린 사람, 앱·엔진 버전, 조건, RAW 위치와 크기). 폴더를 비우면 이름이 폴더가 됨.
- RAW는 올리지 않고 돌린 컴퓨터의 `runs/`에 남음. 필요하면 그 앱의 내보내기에서 RAW ZIP으로 받음.
- 기존 결과를 덮어쓰지 않음: 새 폴더만 더하고 강제 push를 하지 않음. 두 곳에서 동시에 올리면 뒤엣것이 다시 받아 그 위에 올림. 이어서 돌려 바뀐 결과는 `_2`로 따로 올림.
- 올리지 못하면 남겨 두고 1분, 5분, 30분, 그 뒤 1시간마다 다시 시도. 앱을 껐다 켜도 이어짐. 스윕과 이 컴퓨터의 기록에는 영향 없음.
- 여럿이 쓰는 컴퓨터: 개인 로그인 대신 "배포 키 만들기" → 나온 공개 키를 저장소의 Settings → Deploy keys에 "Allow write access"를 켜고 등록. 비밀 키는 `.shared/deploy_key`(본인만 읽기)에만 있고 화면에 나오지 않음. 이 저장소 하나에만 쓸 수 있음.
- 관리자 고정: 환경변수 `HBFSWEEP_SHARED_REPO`(주소), `HBFSWEEP_SHARED_SAVE=off|manual|auto`를 주고 앱을 켜면 화면에서 바꿀 수 없음. 저장에는 git 2.8 이상이 필요함.
- 이름은 적은 그대로 믿음(로그인 확인이 아님). 이름을 넣은 스윕만 설정에 `share`가 붙고, 실험 키는 그대로임.

## 0.8.11: 공유 저장소 보기 (2026-12-24)
- 결과 저장소의 "기기"에서 "공유 저장소"를 고르면 공유된 폴더가 나오고, 폴더를 누르면 오른쪽 표에 그 안의 결과가 나옴. 결과를 누르면 그래프·표·CSV·내보내기가 다른 기록과 똑같이 됨. 고르기 전에는 아무것도 하지 않고, 이 컴퓨터의 `store/`에는 섞이지 않음. 올리기는 0.8.12.
- 비공개 저장소는 저장소 주인이 초대한 GitHub 계정이어야 열림. 이 컴퓨터의 git 로그인을 그대로 쓰고, 로그인이 없으면 바로 로그인으로 넘어감: Windows는 Git의 로그인 창, Mac은 화면에 나온 코드를 GitHub에 입력. Mac에 GitHub CLI(gh)가 없으면 버튼을 눌렀을 때 공식 배포 파일(버전·해시 고정)을 `.shared/gh`에 받음. 앱은 토큰을 읽거나 저장하지 않음(git과 gh가 보관).
- 주소: 배포판에는 정해진 주소가 없음. 화면의 "저장소 주소"에 넣으면 `shared.json`에 남고, 비우고 저장하면 지워짐. `update_config.json`에 `results_repo`를 넣으면 그 설치본의 기본값이 됨.
- 저장소 구조: 최상위 폴더 하나 = 화면의 폴더 하나. 폴더 안(하위 폴더 포함)의 결과 기록(`store/`의 JSON), "내보내기"로 만든 묶음, JSON 내보내기(`_state.json`)를 읽음. 폴더의 `README.md` 첫 문장이 설명으로 나옴. 최상위에 바로 둔 파일은 보이지 않음.
- 이 판에 없는 인자로 돌린 결과는 흐리게 보이고 열 수 없음. 형식이 틀린 파일은 빼고 개수만 표시. 인터넷이 끊기면 전에 받은 내용을 보여 줌.
- API: `GET /api/shared`, `GET /api/shared/folder?name=`, `POST /api/shared/refresh|repo|login`. 파일 `shared.py`.

## 0.8.10: CSV·JSON 내보내기에 분석용 값 추가 (2026-12-24)
- 같은 버튼, 같은 파일, 같은 행에 값만 더함. 기존 열·키·값은 그대로이고 CSV는 기존 열 뒤에 붙음. 시뮬레이션과 저장 방식은 바뀌지 않아 이미 돌린 결과에도 적용됨.
- 추가된 값: 요청·모델 설정, 적용된 열·대역폭·에너지 설정(`system.cfg`), 읽기·쓰기 바이트, 온도, 발열 제한 횟수와 시간, 쓰기 버퍼, 요청 분포. JSON은 점마다 `analysis`에 들어감(`spec`, `params`, `metrics`에 이미 있는 값은 되풀이하지 않음).
- 배치별 정보(ServeLoop): JSON은 점마다 `batch_stats` 배열, CSV는 `batch_stats` 한 칸에 같은 배열. 엑셀 한 칸 한도(32,767자)를 넘으면 CSV의 그 칸은 비우고 JSON에만 전체를 둠. 합계 `batch_max`, `steps`, `compute_s`, `prefill_s`, `mixed_s`, `decode_s`는 CSV에 항상 있음.
- 값이 없으면 0이 아니라 빈칸(JSON은 null). 원본을 지웠거나 다른 기기에서 가져온 결과, 그 실행 방식이 쓰지 않는 설정(예: 엔진 단독의 요청 수)이 그렇다.
- 전체 구동은 원본이 1 GB를 넘을 수 있어 첫 내보내기가 오래 걸릴 수 있음. 뽑은 값은 앱이 켜져 있는 동안 기억함.

## 0.8.9: 열저항 R 파라미터 (2026-12-24)
- 개발자 모드 고정값과 스윕 축에 HBF 열저항, HBM 열저항(스택→냉각수, °C/W)을 추가. 기본값은 둘 다 2.0이고, 기본값이면 엔진 설정·결과·CSV·기록이 전과 같음.
- 정상 온도 = 냉각수 온도 + 열저항 × 전력. HBF는 85 °C에 닿으면 엔진이 접근을 늦추므로 TPOT에 영향이 있을 수 있음. HBM은 엔진이 온도만 기록하고 속도는 바꾸지 않음.
- 열저항을 바꾼 스윕에는 결과값 "HBF 최고 온도", "HBM 최고 온도"가 함께 나옴(측정 구간의 스택 최고값). 온도는 실측으로 맞춘 값이 아니라 경향만 볼 것.
- HBF 열저항이 너무 커서 엔진이 거부하는 값(정적 전력만으로 80 °C 이상)은 실행 전에 이유를 알려 줌.
- 명령줄: `--x R_hbf 1 4 1 --metric tpot,T_hbf`, `--fixed R_hbm=3`.

## 0.8.8: 프리셋 HBM 예약분, 전체 구동 진행률 (2026-12-24)
- "ServeLoop 프리셋" 배치에서 HBF 컨트롤러의 HBM 예약분이 실행 여유(5 %)보다 크면(HBM이 작거나 1스택일 때) "exceeds application capacity"로 실패하던 것을 고침. 이때만 KV 풀을 예약분만큼 줄인 `placement.json`을 쓰고, 다른 구성은 프리셋 그대로라 결과가 같음.
- 전체 구동: 실행 전에 점마다 요청·출력 토큰·반복 수 범위를 보여 주고, 도는 동안 진행률·반복 수·남은 시간을 표시(`run_progress.py`, 점 폴더의 `progress.json`). 안내일 뿐이고 시간 제한은 없어 끝까지 돎. 결과값은 동일.
- 전체 구동을 다 돌고도 결과를 쓰는 단계에서 "a stratum without a counted observation cannot be reported"로 실패하던 ServeLoop 표본 집계 오류를 앱 쪽에서 피함(엔진 무수정). 직접 잰 값만 있는 층은 그 값을 그대로 씀.

## 0.8.7: 실행 전 예상 시간 (2026-12-23)
- 점 개수 안내 줄의 예상 시간을 이 컴퓨터에서 돌린 비슷한 기록의 범위로 보여 줌(기본 실행, 개발자 모드). 조건이 조금 다른 기록뿐이면 "근거 부족"과 이유를, 비슷한 기록이 없으면 "예상 시간 없음"을 표시. 처음 설치한 컴퓨터는 스윕을 돌리면서 기록이 쌓임.
- 스윕이 끝날 때와 앱을 켤 때 옵션·엔진 버전·병렬 수·구동 시간을 앱 폴더의 `runtimes/runtimes.csv`에 모음. 이미 저장된 결과도 처음 켤 때 채움. 결과를 지우거나 앱을 업데이트해도 남고, 이 컴퓨터 밖으로 보내지 않음. 필요 없으면 `runtimes` 폴더를 지워도 됨.
- 첫 점이 끝나기 전에도 남은 시간을 예상 범위로 보여 줌.
- 고침: "이 설정 불러오기"를 눌렀을 때, 기록에 고정값이 없는 항목은 화면에 있던 이전 값이 남던 문제. 이제 기본값으로 채움.
- 기록이나 계산이 실패해도 스윕과 결과에는 영향 없음. 엔진, 결과값, 저장소 기록은 0.8.6과 같음.

## 0.8.6: 화면 가시성과 편의 기능 (2026-12-23)
- `index.html`만 바뀜. 기능 위치, 서버 API, 시작할 때 보내는 요청 내용은 0.8.5와 같음.
- 이 설정 불러오기: 연 결과의 설정을 왼쪽 입력 칸에 채움 (실행은 하지 않음). 간격이 일정하지 않은 축이나 이 버전에 없는 값은 알려 줌.
- 실행 버튼 위에 점 개수와 한도 안내. 기본 실행은 이 기기에 같은 설정의 끝난 기록이 있으면 그 점당 평균 시간으로 예상 시간을 보임.
- 남은 시간 = 끝난 점의 평균 시간 × 남은 점 ÷ 병렬 수 (도는 점은 절반 남은 것으로 봄).
- 고른 그래프 결과값은 브라우저에 저장됨 (`hbfsweep_metrics`).

## 0.8.5: 페이지 값이 같은 블록 묶어서 저장 (2026-12-23)
- "페이지별 횟수까지" 아래 "페이지 값이 같은 블록은 묶어서 저장"(기본 꺼짐, API `page_group`). 256페이지의 값이 모두 같은 블록들을 한 묶음으로 적어 파일을 줄임. 잃는 값은 없고 결과값도 같음.
- `page_reads.csv` 대신 `page_reads_groups.csv`(묶음마다 블록 수와 페이지 값)와 `page_reads_blocks.csv`(`block_in_plane`, `plane_first`~`plane_last`, `group`)가 생김. 쓰기도 `page_programs_groups.csv`, `page_programs_blocks.csv`. 나머지 횟수 파일은 같음.
- 원래 파일로 되돌리기: `python3 page_groups.py expand <점 폴더>`. 이미 있는 결과를 묶기: `python3 page_groups.py pack <점 폴더>` (되돌려서 같은지 확인함, `--delete`를 붙이면 확인 뒤 원래 파일을 지움).
- 도는 중에 쓰는 임시 파일의 크기는 전과 같음.

## 0.8.4: 중단한 스윕 이어서 하기 (2026-12-22)
- 중단했거나 앱이 꺼져 멈춘 스윕을 같은 기록에 이어서 돌림. 끝난 점은 그대로 두고 남은 점만 돌림. 멈출 때 돌던 점은 그 점 처음부터 다시 돎. 실패한 점도 골라서 다시 돌릴 수 있음.
- 누르는 곳: 결과 화면 위 안내, 대기열의 "이어서 할 수 있는 작업", 결과 저장소에서 그 기록을 연 화면. "대기열에 추가"도 됨. API는 `POST /api/resume` {"id", "failed", "queue"}, CLI는 `--resume <스윕 id>` (`--resume-failed`).
- 시뮬레이터 버전이나 입력 파일이 처음과 다르면 앞뒤 점의 조건이 섞이므로 거부함(이유를 표시). 가져온 기록은 이어서 할 수 없음.
- 돌다 만 점 폴더는 `p003_stopped1`처럼 이름을 바꿔 남김. 총 시간은 멈춰 있던 동안을 빼고 셈. `state.json`에 이어서 한 시각과 점 수를 남김(`resumed`).

## 0.8.3: 집계용 로그 자동 정리, Windows 한글 경로 (2026-12-22)
- Windows에서 앱 폴더 경로에 한글이 있으면 "failed to write HBF wear JSON"으로 실패하거나 횟수 기록을 켰을 때 시작하지 못하던 것을 고침(`win_utf8.py`: 앱이 켜질 때 엔진 실행 파일에 UTF-8 사용 표시를 넣음. 다시 빌드하지 않음, Windows 10 1903 이상).
- 횟수 기록을 켠 점은 plane·블록·페이지별 횟수 파일을 만든 뒤, 집계에만 쓴 중간 기록을 지움: 배치 시각별 합계(`heat_sum.json`, `heat.jsonl`, `heat.pipe`), 엔진 마모 기록(`wear/`, `summary-hbf-wear/`). 기본으로 켜져 있음("끝나면 횟수 파일만 남기고 집계용 로그 지우기"를 끄면 전처럼 남김).
- 남는 것: 횟수 CSV, `plane_counts.json`, `metrics.json`, `result.json`·`summary.json`, 설정·명령 파일. 실패했거나 집계가 안 된 점과 이전에 돌린 결과는 건드리지 않음. API·CLI는 `trim_logs` (true/false).

## 0.8.2: 여러 결과 한 번에 내보내기, HBM 1스택 실패 수정 (2026-12-22)
- 내보내기 창의 "내보낼 결과"나 저장소 표의 체크 칸에서 결과를 여러 개 고를 수 있음. 폴더에 저장 = 결과마다 하위 폴더, 브라우저로 받기 = zip 하나. 고르지 않으면 전처럼 지금 열린 결과만.
- HBM 1스택 + HBF 7스택처럼 HBF 컨트롤러 예약분이 HBM 실행 여유(5 %)보다 큰 구성에서, KV가 HBM을 거의 채우면 "exceeds application capacity"로 실패하던 것을 고침. `paper_place.py`가 뺀 예약분을 ServeLoop이 한 번 더 빼던 것. KV 풀 크기·주소와 다른 구성의 배치는 그대로이고 엔진은 고치지 않음.

## 0.8.1: 대기열, 앱 안에서 업데이트 (2026-12-22)
- "대기열에 추가": 설정을 여러 개 넣어 두면 도는 스윕이 끝날 때마다 하나씩 시작. 순서 바꾸기·빼기·일시정지. 목록은 `queue.json`에 남고, 앱을 다시 켜면 멈춘 상태로 시작("계속"을 눌러 이어감). "실행"·"스윕 시작"은 전처럼 바로 시작.
- 오른쪽 위 "업데이트": 엔진과 앱 파일만 바꾸고 결과는 그대로 둠. 배포 저장소(`update_config.json`)에서 새 버전을 확인(시작할 때, 6시간마다)하고 버튼을 누르면 적용. 공개 저장소라 로그인은 필요 없음(다른 비공개 저장소를 쓰려면 설정에 `"private": true`를 넣고 이 컴퓨터의 Git 로그인 사용). 자동 확인 끄기: 환경변수 `HBFSWEEP_NO_UPDATE_CHECK=1`.
- 적용할 때 바뀌는 파일은 `backup_before_<버전>_<시각>/`에 백업하고, 패치·엔진 커밋·`ENGINE_RECIPE`가 바뀐 경우에만 엔진을 다시 빌드. 실패하면 파일을 되돌림. `engines/ runs/ store/ exports/ queue.json settings.json device.txt`는 건드리지 않음.

## 0.7.0 – 0.7.1: plane·블록별 횟수 기록, Origin · RAW 내보내기
- 기본 실행·개발자 모드의 "plane·블록별 읽기/쓰기/지우기 횟수 기록"을 켜면 점마다 다음을 남긴다 (끄면 이전과 똑같이 실행).
  - `plane_counts.csv`: plane마다 읽기 페이지 · 쓰기(프로그램) 페이지 · 지우기 블록 · GC 쓰기 페이지. plane 번호 순서 = stack → channel → die → plane.
  - `block_erase.csv`: 이번 실행에서 지워진 블록(블록 번호·좌표·이번 지우기·누적 지우기).
  - 결과값 추가: plane당 읽기·쓰기·지우기 최대/평균, 지워진 블록 수, 블록당 지우기 최대. 점 상세에서 CSV를 바로 받음.
  - 방법: 엔진 원본은 그대로, 이미 있는 관측 기능만 켬. ServeLoop 실행은 `plane_count.py`가 감싸 HBFSim의 물리 주소 heatmap(bin = plane)과 마모 기록 위치(`<점 폴더>/wear/`)를 켬. 엔진 단독은 `hbfsim-reference --address-heatmap-bins <plane 수>`.
  - 블록별 쓰기 횟수는 엔진이 내보내지 않아 없음 (plane별 쓰기는 정확).
  - 0.7.1: 이름 있는 파이프를 못 만드는 곳(WSL의 /mnt/c 같은 Windows 드라이브, 네트워크 드라이브)에서는 점 폴더의 heat.jsonl 파일로 받음 (0.7.0은 여기서 실패).
  - 마모 기록 wear.json·wear.html(블록 314만 개, 합쳐 약 32 MB)은 켜지 않아도 엔진이 ServeLoop/out/hbf-wear 에 쓰던 것이고, 켜면 점 폴더로 옮겨 씀.
- 내보내기 형식 추가:
  - Origin: 탭 구분 TXT (UTF-8). 1행 이름(Long Name), 2행 단위(Units), 3행 설명(스윕 id·모델·구성), 그다음 점마다 스윕 인자 + 고른 결과값. Origin에서 Import ASCII로 열면 머리 3행을 이름·단위·설명으로 지정.
  - RAW: 점별 원본 파일 (system.cfg, cmds.txt, placement.json, metrics.json, 엔진 result.json/summary.json, 횟수 CSV)과 스윕 공통 파일. 폴더 저장은 `raw_<스윕id>/`, 브라우저로 받기는 zip. 스윕을 돌린 기기에만 원본이 있음.

## 0.7.11: 페이지별 읽기·쓰기 횟수 (2026-12-22)
- "횟수 기록" 아래 "페이지별 횟수까지"(기본 꺼짐). 원본 엔진 `engines/HBFSim`은 고치지 않음: 설치 때 같은 커밋의 사본 `engines/HBFSim-pagecount`에만 `patches/hbfsim-page-counts.patch`를 넣어 따로 빌드하고, 이 옵션을 켠 실행의 시뮬레이션 단계만 그 사본으로 돌림.
- 점마다 `page_reads.csv`, `page_programs.csv`(한 줄 = 블록, 열 = 페이지), `block_counts.csv`(블록별 읽기·쓰기·지우기), `page_read_hist.csv`. 지우기는 블록 단위라 페이지별 값이 없음.
- 점 상세의 "횟수 파일 모두 받기 (ZIP)", API `/api/counts.zip?id=…[&p=p000]`.
- 앱 파일만 바꾼 경우 `install.sh`(Windows `install.bat`)를 한 번 다시 돌려야 이 옵션이 켜짐.

## 0.7.10: MSYS2 직접 설치 고침 (Windows)
- winget 없이 MSYS2를 받을 때 GitHub의 "최신" 조회 대신 확인된 버전(2026-12-16) 주소를 씀.

## 0.7.9: winget 없이도 자동 설치 (Windows)
- winget이 없거나 실패하면 공식 배포처(python.org, GitHub의 git-for-windows·msys2-installer)에서 설치 파일을 직접 받아 설치. 서명(Python) 또는 SHA-256(Git, MSYS2)이 맞을 때만 실행.
- winget 진행 막대가 다시 보임.

## 0.7.8: Windows 클릭 설치 고침 (winget)
- winget 출력이 화면에 안 보이고 설치 실패도 성공으로 넘어가던 것 고침. winget은 `--source winget`만 씀.
- 방금 설치한 Python이 PATH에 아직 없어도 표준 설치 위치에서 찾아 이어서 진행. Git도 설치 뒤 실제로 있는지 확인.

## 0.7.7: Windows 설치 고침
- 클릭 설치가 MSYS2 서명 키 준비(`pacman-key --init`, `--populate msys2`)와 갱신(`pacman -Syu` 2회)을 먼저 함. 직접 하는 방법은 `README_WINDOWS.txt`의 [MSYS2 키 오류].
- Windows 사용자 이름이 한글이어도 Python 경로가 깨지지 않게 함(설치·실행). 빌드 임시 폴더도 필요하면 앱 폴더 안을 씀.
- `install.bat`은 끝나도 창이 바로 닫히지 않음. 앱 폴더 경로에 한글·공백이 있으면 클릭 설치가 먼저 알림.
- 계산과 화면은 0.7.6과 같음.

## 0.7.6: 끝나면 바로 완료 표시 · 개발자 모드 선 그래프 합치기
- 시뮬레이션이 끝나면 새로고침 없이 바로 "완료"로 바뀜: 저장소 탭 목록은 탭이 열려 있는 동안 자동 갱신(진행 중 기록이 있으면 3초, 없으면 10초마다), 진행 중 기록을 열어 둔 화면도 3초마다 갱신되다 끝나면 멈춤. 다른 탭으로 가면 갱신 중지.
- 개발자 모드 "2축 그래프 모양"에서 "선 그래프 합치기"를 고르면 2축 스윕 결과가 기본 실행처럼 한 그래프에 선 여러 개로 나옴 (가로축 = 축 1, 색별 선 = 축 2 값, 축 2는 7개 이하). 기본값은 지금처럼 칸 그림(히트맵).

## 0.7.5: 그래프 닫기
- 결과 그래프 위에 마우스를 올리면 그 그래프 오른쪽 위에만 × 버튼이 나옴 → 누르면 그 그래프가 닫힘 ("그래프 결과값"에서 체크 해제와 같음, 다시 체크하면 다시 열림).

## 명령 한 줄 스윕
`engines/engines.lock`의 python으로: `python3 sweep_cli.py --server http://127.0.0.1:8790 --x stacks 2 6 2 --metric tpot,power`

## 0.6.0: 엔진 단독 모드 (시나리오 재생)
- 시뮬레이션 종류 `엔진 단독`: ServeLoop 없이 HBFSim 참조 실행기(`hbfsim-reference`, CMake 대상 `hbfsim_reference`)로 32 시퀀스의 디코드 단계를 재생.
- 트레이스(engine_mode.py): 층마다 가중치 읽기 + 시퀀스별 KV 읽기(문맥 길이만큼) + 새 토큰 KV 쓰기, `phase`로 층 직렬화, `compute_ns` = ServeLoop FLOPs 표 / (835 TFLOPS x 0.6). 시작 상태(가중치·기존 KV)는 `--initial-image-trace`로 채움.
- 시나리오: all-hbf(기본: 가중치·KV 모두 HBF), flat, direct-read, demand-fill, reuse-filtered, hbf-streaming, all-hbm.
- KV가 HBF에 쓰이므로 기본 실행의 쓰기 시간·쓰기 에너지 스윕이 의미를 가짐. 지우기는 HBF가 찰 만큼 오래 돌아야 생김.
- 코스트: 빠름 1단계 / 보통 2단계 / 정밀 4단계. Llama-3.1-70B 2단계 ≈ 3분/점 (Apple M5 Max 18코어 기준), 8B 1단계 ≈ 2초.
- dense 모델만 (MoE 미지원). 기존 설치는 `update_060.sh <폴더>`로 앱 파일 교체 + 참조 실행기 빌드.
