# 더블클릭 설치 (Windows): Install-HBFSweep.bat 가 부름.
# 없는 도구(Python, Git, MSYS2 + GCC·CMake·Ninja)는 물어본 뒤 winget으로 설치하고, 엔진을 빌드하고, 바탕화면 바로가기를 만든다.
$ErrorActionPreference = "Continue"
Set-Location -LiteralPath $PSScriptRoot
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}
$env:PYTHONUTF8 = "1"; $env:PYTHONIOENCODING = "utf-8"   # 0.7.7: 한글 사용자 이름이 든 Python 경로가 깨지지 않게

function Say($m) { Write-Host ""; Write-Host $m -ForegroundColor Cyan }
function Ask($q) { $a = Read-Host "$q [Enter = 예 / n = 아니오]"; return (-not $a) -or ($a -match '^(y|Y|예)$') }
function Done($code) { Write-Host ""; Read-Host "Enter 를 누르면 창을 닫습니다" | Out-Null; exit $code }
$EXTRA = @()    # 이 창에서 직접 찾아 넣은 경로 (PATH를 다시 읽어도 유지)
function RefreshPath { $env:PATH = (@($script:EXTRA) + [Environment]::GetEnvironmentVariable("PATH", "Machine") + [Environment]::GetEnvironmentVariable("PATH", "User")) -join ";" }
function AddPath($dir) { $script:EXTRA = @($dir) + $script:EXTRA; $env:PATH = "$dir;$env:PATH" }
function Has($c) { [bool](Get-Command $c -ErrorAction SilentlyContinue) }
$WINGET = Has "winget"
# 공식 사이트에서 직접 받기 (winget이 없거나 실패했을 때). 서명 또는 SHA-256이 맞을 때만 실행한다.
function GetLatestAsset($repo, $pattern) {
  $rel = Invoke-RestMethod -UseBasicParsing -Uri "https://api.github.com/repos/$repo/releases/latest" -UserAgent "HBFSweep-setup"
  $a = $rel.assets | Where-Object { $_.name -match $pattern } | Select-Object -First 1
  if (-not $a) { throw "$repo 최신 버전에서 설치 파일을 찾지 못함" }
  $sha = if ("$($a.digest)" -match '^sha256:([0-9a-fA-F]{64})$') { $Matches[1] } else { "" }
  return @{ url = $a.browser_download_url; sha = $sha }
}
function DownloadFile($url, $file) {
  Write-Host "받는 중: $url"
  $curl = "$env:SystemRoot\System32\curl.exe"
  if (Test-Path $curl) { & $curl -L --fail --retry 2 -o $file $url | Out-Host; if ($LASTEXITCODE) { throw "다운로드 실패 (curl $LASTEXITCODE)" } }
  else { $ProgressPreference = "SilentlyContinue"; Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $file }
}
function DirectInstall($kind) {
  $dir = Join-Path $PSScriptRoot "setup_download"
  try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    New-Item -ItemType Directory -Force $dir | Out-Null
    $file = Join-Path $dir "$kind.exe"; $sha = ""; $signer = ""
    if ($kind -eq "python") {
      $url = "https://www.python.org/ftp/python/3.13.17/python-3.13.17-amd64.exe"; $signer = "Python Software Foundation"
      $opt = @("/passive", "InstallAllUsers=0", "InstallLauncherAllUsers=0", "PrependPath=1", "Include_test=0")
    } elseif ($kind -eq "git") {
      $r = GetLatestAsset "git-for-windows/git" '^Git-[0-9.]+-64-bit\.exe$'; $url = $r.url; $sha = $r.sha
      $opt = @("/SILENT", "/NORESTART", "/NOCANCEL", "/SP-")
    } else {
      # 버전 고정: GitHub의 '최신' 조회로는 이 파일을 못 찾는 경우가 있었음. 설치 뒤 pacman -Syu 로 최신이 된다.
      $url = "https://github.com/msys2/msys2-installer/releases/download/2026-12-16/msys2-base-x86_64-20261216.sfx.exe"
      $sf = Join-Path $dir "msys2.sha256"; DownloadFile "$url.sha256" $sf
      if ((Get-Content $sf -Raw) -match '([0-9a-fA-F]{64})') { $sha = $Matches[1] } else { throw "MSYS2 해시 파일을 읽지 못함" }
      $opt = @("-y", "-oC:\")
    }
    DownloadFile $url $file
    if ($sha) { $ok = (Get-FileHash -Algorithm SHA256 -LiteralPath $file).Hash -eq $sha }
    else { $sig = Get-AuthenticodeSignature -LiteralPath $file; $ok = ($sig.Status -eq "Valid") -and $signer -and ($sig.SignerCertificate.Subject -like "*$signer*") }
    if (-not $ok) { throw "받은 파일의 서명/해시가 맞지 않아 실행하지 않음" }
    Write-Host "파일 확인됨. 설치하는 중 ... (권한 확인 창이 뜨면 '예')"
    $p = Start-Process -FilePath $file -ArgumentList $opt -Wait -PassThru
    if ($p.ExitCode) { throw "설치 프로그램 종료 코드 $($p.ExitCode)" }
  } catch { Write-Host "직접 설치 실패: $($_.Exception.Message)" -ForegroundColor Yellow }
  finally { Remove-Item -LiteralPath $dir -Recurse -Force -ErrorAction SilentlyContinue }
  RefreshPath
}
# winget → 안 되면 직접 받기. 성공 여부는 부른 쪽에서 실제로 있는지로 확인한다.
# (반환값을 쓰지 않아야 winget 진행 막대가 화면에 그대로 나온다)
function InstallTool($id, $what, $kind, $check) {
  if (-not (Ask "$what 이(가) 없습니다. 지금 설치할까요? (인터넷에서 받음)")) { return }
  if ($WINGET) {
    winget install -e --id $id --source winget --accept-package-agreements --accept-source-agreements
    RefreshPath
    if (& $check) { return }
    Write-Host "winget으로 설치되지 않아 공식 사이트에서 직접 받습니다." -ForegroundColor Yellow
  } else { Write-Host "winget이 없어 공식 사이트에서 직접 받습니다." }
  DirectInstall $kind
}

Say "HBFSweep 설치 ($(Get-Content VERSION -ErrorAction SilentlyContinue))"

if ($PSScriptRoot -match '[^\x21-\x7E]') {
  Say "이 폴더의 경로에 한글이나 공백이 있습니다: $PSScriptRoot"
  Write-Host "빌드나 실행이 실패할 수 있습니다. 폴더를 C:\HBFSweep 로 옮긴 뒤 다시 더블클릭하는 것을 권합니다."
  if ((Read-Host "그래도 여기서 계속하려면 y, 그만두려면 Enter") -notmatch '^[yY]') { Done 1 }
}

# 1) Python 3.10+
function FindPy { foreach ($l in @("py -3", "python")) { $p = $l -split ' '; if (-not (Has $p[0])) { continue }
    try { $e = & $p[0] @($p | Select-Object -Skip 1) -c "import sys; print(sys.executable if sys.version_info >= (3, 10) else '')" 2>$null | Select-Object -First 1 } catch { $e = $null }
    if ($e -and $e.Trim() -and ($e -notmatch 'WindowsApps')) { return $e.Trim() } }
  # 방금 설치해 PATH에 아직 없을 때: 표준 설치 위치를 직접 찾아 이 창의 PATH에 넣는다
  foreach ($d in @(Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*", "$env:ProgramFiles\Python3*" -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending)) {
    $x = Join-Path $d.FullName "python.exe"
    if (-not (Test-Path -LiteralPath $x)) { continue }
    & $x -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) { AddPath $d.FullName; return $x }
  }
  return $null }
if (-not (FindPy)) {
  InstallTool "Python.Python.3.13" "Python 3.13" "python" { FindPy }
  if (-not (FindPy)) { Say "Python을 설치하지 못했습니다. 열리는 페이지에서 직접 설치('Add python.exe to PATH' 체크)한 뒤 다시 더블클릭하세요."; Start-Process "https://www.python.org/downloads/windows/"; Done 1 }
}
Write-Host "[ok] Python $(FindPy)"

# 2) Git
function HasGit { if (Has "git") { return $true }
  if (Test-Path "$env:ProgramFiles\Git\cmd\git.exe") { AddPath "$env:ProgramFiles\Git\cmd"; return $true }; return $false }
if (-not (HasGit)) {
  InstallTool "Git.Git" "Git" "git" { HasGit }
  if (-not (HasGit)) { Say "Git을 설치하지 못했습니다. 열리는 페이지에서 직접 설치한 뒤 다시 더블클릭하세요."; Start-Process "https://git-scm.com/download/win"; Done 1 }
}
Write-Host "[ok] git"

# 3) MSYS2 + 컴파일러 (UCRT64 GCC, CMake, Ninja)
$MSYS = if ($env:MSYS2_ROOT) { $env:MSYS2_ROOT } else { "C:\msys64" }
if (-not (Test-Path "$MSYS\usr\bin\bash.exe")) {
  InstallTool "MSYS2.MSYS2" "MSYS2 (컴파일러 설치 도구)" "msys2" { Test-Path "$MSYS\usr\bin\bash.exe" }
}
if (-not (Test-Path "$MSYS\usr\bin\bash.exe")) { Say "MSYS2를 찾지 못했습니다 ($MSYS). https://www.msys2.org 에서 직접 설치할 수 있습니다. 다른 위치에 설치했다면 MSYS2_ROOT 환경 변수를 지정하세요."; Done 1 }
if (-not (Test-Path "$MSYS\ucrt64\bin\g++.exe") -or -not (Test-Path "$MSYS\ucrt64\bin\cmake.exe") -or -not (Test-Path "$MSYS\ucrt64\bin\ninja.exe")) {
  if (-not (Ask "GCC · CMake · Ninja (약 500 MB)를 MSYS2로 설치할까요? (열려 있는 MSYS2 창은 먼저 닫아 주세요)")) { Done 1 }
  # 0.7.7: 서명 키를 먼저 만든다 (없으면 "키링을 쓸 수 없음 / PGP 서명" 오류). 이미 있으면 그대로 둔다.
  $BASH = "$MSYS\usr\bin\bash.exe"
  Write-Host "MSYS2 서명 키 준비 ..."
  & $BASH -lc "pacman-key --init && pacman-key --populate msys2"
  # MSYS2 자체를 갱신하면 그 셸이 닫히므로 새 셸에서 한 번 더 실행한다.
  Write-Host "MSYS2 갱신 1/2 ..."; & $BASH -lc "pacman -Syu --noconfirm"
  Write-Host "MSYS2 갱신 2/2 ..."; & $BASH -lc "pacman -Syu --noconfirm"
  Write-Host "컴파일러 설치 ..."; & $BASH -lc "pacman -S --needed --noconfirm mingw-w64-ucrt-x86_64-gcc mingw-w64-ucrt-x86_64-cmake mingw-w64-ucrt-x86_64-ninja"
}
$env:PATH = "$MSYS\ucrt64\bin;$env:PATH"
if (-not (Test-Path "$MSYS\ucrt64\bin\g++.exe")) { Say "컴파일러 설치에 실패했습니다. 시작 메뉴의 'MSYS2 UCRT64'를 열어 README_WINDOWS.txt 의 [MSYS2 키 오류] 명령을 직접 실행하세요."; Done 1 }
Write-Host "[ok] GCC · CMake · Ninja"

# 4) 기기 이름 → 엔진 받기 · 빌드
$def = if (Test-Path device.txt) { (Get-Content device.txt -Raw).Trim() } else { ($env:COMPUTERNAME).ToLower() }
Say "기기 이름 (결과 저장소 폴더 이름). 그대로 쓰려면 Enter"
$dev = Read-Host "기기 이름 [$def]"; if (-not $dev) { $dev = $def }
Write-Host "엔진 두 개를 GitHub에서 받아 빌드합니다 (인터넷 필요, 수 분) …"
& powershell -NoProfile -ExecutionPolicy Bypass -File "$PSScriptRoot\install.ps1" $dev
if ($LASTEXITCODE) { Say "설치 실패: 위 메시지와 engines\cmake_build.log 를 확인하세요"; Done 1 }

# 5) 바탕화면 바로가기
try {
  $ws = New-Object -ComObject WScript.Shell
  $lnk = $ws.CreateShortcut([IO.Path]::Combine([Environment]::GetFolderPath("Desktop"), "HBFSweep.lnk"))
  $lnk.TargetPath = "$PSScriptRoot\HBFSweep.bat"; $lnk.WorkingDirectory = $PSScriptRoot; $lnk.Save()
  Write-Host "[ok] 바탕화면에 HBFSweep 바로가기를 만들었습니다"
} catch { Write-Host "바로가기를 만들지 못했습니다 (HBFSweep.bat 를 직접 더블클릭하세요)" }

Say "설치 끝. 다음부터는 바탕화면의 HBFSweep 를 더블클릭하면 됩니다."
if (Ask "지금 실행할까요?") { Start-Process "$PSScriptRoot\HBFSweep.bat" }
Done 0
