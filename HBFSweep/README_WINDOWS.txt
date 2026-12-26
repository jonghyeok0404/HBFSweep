HBFSweep 0.8.15 - Windows 설치

경로에 한글·공백이 없는 곳에 풀기 (예: C:\HBFSweep)

[클릭 설치 (권장)]
1. 압축을 경로에 한글·공백이 없는 곳에 풀기 (예: C:\HBFSweep)
2. Install-HBFSweep.bat 더블클릭
   - "Windows의 PC 보호" 창이 뜨면: 추가 정보 → 실행
   - 없는 도구(Python, Git, MSYS2 + 컴파일러)는 하나씩 물어본 뒤 자동 설치 (Enter = 예). winget이 없거나 실패하면 공식 사이트에서 직접 받음
   - 기기 이름은 Enter 로 컴퓨터 이름 그대로
   - 끝나면 바탕화면에 HBFSweep 바로가기가 생김
3. 다음부터는 바탕화면 HBFSweep 더블클릭 → 브라우저가 열림

아래는 직접 설치하는 방법 (클릭 설치가 막힐 때)

[준비, 한 번]
1. Python 3.10 이상: https://www.python.org/downloads/windows/  (Microsoft Store 판 말고, "py launcher" 포함)
2. Git for Windows: https://git-scm.com/download/win
3. MSYS2: https://www.msys2.org  (기본 위치 C:\msys64)
   설치 후 시작 메뉴의 "MSYS2 UCRT64" 창에서 (키 오류가 나면 아래 [MSYS2 키 오류] 먼저):
   pacman -S --needed mingw-w64-ucrt-x86_64-gcc mingw-w64-ucrt-x86_64-cmake mingw-w64-ucrt-x86_64-ninja

[설치]
이 폴더에서 명령 프롬프트를 열고:
   install.bat win-desktop
(install.bat 을 그냥 더블클릭하면 기기 이름은 컴퓨터 이름으로 정해짐)
(기기 이름은 자유. 엔진 두 개를 GitHub에서 받고 HBFSim을 빌드. 몇 분 걸림)

[실행]
HBFSweep.bat 더블클릭 -> 브라우저가 http://127.0.0.1:8790 을 연다. 창을 닫으면 서버도 끝난다.
병렬 수·포트 지정: start.bat 8 8795

[MSYS2 키 오류]
"키링을 쓸 수 없음", "keyring is not writable", "invalid or corrupted database (PGP signature)" 가 나오면
시작 메뉴의 "MSYS2 UCRT64" 창에서 한 줄씩:
   pacman-key --init
   pacman-key --populate msys2
   pacman -Syu
   (창이 닫히면 "MSYS2 UCRT64"를 다시 열고 한 번 더)
   pacman -Syu
   pacman -S --needed mingw-w64-ucrt-x86_64-gcc mingw-w64-ucrt-x86_64-cmake mingw-w64-ucrt-x86_64-ninja
그다음 Install-HBFSweep.bat 를 다시 더블클릭. (0.7.7부터 클릭 설치가 이 과정을 자동으로 함)

[안 될 때]
- 빌드 실패: engines\cmake_configure.log, engines\cmake_build.log 의 마지막 줄 확인
- g++ 를 못 찾음: MSYS2를 C:\msys64 가 아닌 곳에 깔았다면  set MSYS2_ROOT=D:\msys64  후 install.bat
- 대안 WSL2: wsl --install -d Ubuntu -> Ubuntu에서 sudo apt install python3 cmake g++ git
  -> 이 폴더를 리눅스 쪽(~/HBFSweep)에 복사 -> ./install.sh win-wsl -> ./start.sh
자세한 내용은 README.md
