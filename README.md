# HBFSweep

FlashLab HBFSim과 ServeLoop로 HBM·HBF 구성을 스윕하는 앱입니다. 한 번 설치하면 그다음부터는 **앱 안의 "업데이트" 버튼**으로 새 버전을 받습니다.

**최신 버전 0.8.3** (2026-12-22) · [바뀐 점](#바뀐-점)

## 처음 설치

1. [**HBFSweep 0.8.3 받기**](docs/download/HBFSweep.zip?raw=1)를 누릅니다. 계정은 필요 없습니다. 그림이 있는 안내는 [다운로드 페이지](https://jonghyeok0404.github.io/HBFSweep/)에 있습니다.
2. 압축을 풀어 `HBFSweep` 폴더를 계속 둘 곳에 놓습니다. Windows는 `C:\HBFSweep`처럼 **한글과 공백이 없는 경로**에 두세요.
3. 폴더 안의 설치 파일을 더블클릭합니다. 설치가 끝나면 아래 실행 파일로 엽니다.

| | 설치 | 실행 |
|---|---|---|
| Windows | `Install-HBFSweep.bat` | 바탕화면의 HBFSweep 바로가기 |
| Mac | `Install HBFSweep.command` | `HBFSweep.command` |

- 없는 도구(Python, Git, 컴파일러)는 물어본 뒤 자동으로 설치하고, 엔진을 받아 빌드합니다. 처음에는 10분 넘게 걸릴 수 있습니다.
- Mac에서 "확인되지 않은 개발자"라며 막히면 시스템 설정 → 개인정보 보호 및 보안에서 **그래도 열기**를 누릅니다.

## 업데이트

1. 새 버전이 나오면 앱 오른쪽 위 버튼이 **새 버전 …** 으로 바뀝니다 (앱을 켤 때와 6시간마다 확인).
2. 버튼을 눌러 바뀐 점을 보고 **업데이트**를 누르면, 적용한 뒤 앱이 스스로 다시 시작합니다.

**엔진과 앱 화면만 바뀌고, 지금까지의 결과·대기열·설정은 그대로 남습니다.** 엔진이 바뀐 버전은 다시 빌드하느라 몇 분 걸립니다. 도는 스윕이 있으면 끝난 뒤에 업데이트할 수 있습니다.

## 바뀐 점

**0.8.3** · 2026-12-22

- 끝난 실행의 집계용 시간별 로그를 자동으로 지움(횟수 파일은 남음, 끌 수 있음)
- Windows: 앱 폴더 경로에 한글이 있을 때 실행이 실패하던 문제를 고침

**0.8.2** · 2026-12-22

- 내보내기에서 결과를 여러 개 골라 한 번에 저장하거나 zip 하나로 받기
- HBM 1스택 + HBF 7스택에서 KV가 HBM을 거의 채우면 실패하던 문제 수정 (다른 구성의 결과는 그대로)

**0.8.1** · 2026-12-22

- 대기열: 스윕을 여러 개 넣어 두면 하나씩 이어서 실행
- 앱 안에서 새 버전 확인과 업데이트 (결과는 그대로, 엔진과 앱 화면만 바뀜)
- 페이지별 Read/Program 횟수와 횟수 파일 받기
- Windows 설치 자동화: winget 없이도 Python, Git, 컴파일러 설치

## 라이선스

시뮬레이션 엔진은 FlashLab의 [HBFSim](https://github.com/FlashLabAE/HBFSim)과 [ServeLoop](https://github.com/FlashLabAE/ServeLoop)(MIT 라이선스)이며 설치할 때 각 저장소에서 받습니다. 포함된 HBFSim 패치의 고지는 [HBFSweep/THIRD_PARTY_NOTICES.txt](HBFSweep/THIRD_PARTY_NOTICES.txt)에 있습니다. 이 앱은 FlashLab의 공식 배포물이 아닙니다.
