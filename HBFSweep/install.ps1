# HBFSweep 엔진 설치 (Windows). 사용: install.bat [기기이름]   (비우면 컴퓨터 이름)
# GitHub의 고정 커밋 ServeLoop + FlashLab HBFSim을 engines\ 에 받아 MSYS2 UCRT64 GCC로 빌드한다. 원본 소스는 고치지 않는다.
# 다시 실행해도 안전: 이미 받은 저장소는 지정 커밋으로 맞추고 빌드만 갱신한다.
param([string]$Device = "")
$ErrorActionPreference = "Continue"   # 외부 명령의 stderr 경고로 멈추지 않게; 실패는 종료 코드로 판단
Set-Location -LiteralPath $PSScriptRoot
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}
$env:PYTHONUTF8 = "1"; $env:PYTHONIOENCODING = "utf-8"   # 0.7.7: 한글 사용자 이름이 든 Python 경로가 깨지지 않게

function Restore-Builds {   # 실패로 끝날 때: 옮겨 둔 예전 빌드를 되돌림
  foreach ($n in "HBFSim", "HBFSim-pagecount", "HBFSim-1d0d196", "HBFSim-1d0d196-pagecount", "HBFSim-2f76b46-mod1", "HBFSim-1d0d196-mod1") { $b = "engines\$n\build"
    if (Test-Path "$b.moved") { if (Test-Path $b) { Remove-Item $b -Recurse -Force }; Rename-Item "$b.moved" "build" } }
}
function Fail($m) { Restore-Builds; Write-Host "오류: $m" -ForegroundColor Red; exit 1 }
function Find-Cmd($names) { foreach ($n in $names) { $c = Get-Command $n -ErrorAction SilentlyContinue; if ($c) { return $c.Source } }; return $null }

if (-not $Device -and (Test-Path device.txt)) { $Device = (Get-Content device.txt -Raw).Trim() }
if (-not $Device) { $Device = ($env:COMPUTERNAME).ToLower(); Write-Host "기기 이름을 주지 않아 컴퓨터 이름을 씁니다: $Device (바꾸려면 install.bat <이름>)" }
$Device = $Device -replace '[^A-Za-z0-9._-]', '_'
[IO.File]::WriteAllText("$PSScriptRoot\device.txt", "$Device`n")

$HBFSIM_REF    = if ($env:HBFSIM_REF)    { $env:HBFSIM_REF }    else { "2f76b468490f4eff936d90d6b9acbca5fdce7191" }  # FlashLabAE/HBFSim main (2026-12-02)
$HBFSIM_NEW_REF = if ($env:HBFSIM_NEW_REF) { $env:HBFSIM_NEW_REF } else { "1d0d196cf4d3473979bddd3afe286134c674cf1f" }  # 앱에서 고를 수 있는 새 엔진: main (2026-12-22)
$SERVELOOP_REF = if ($env:SERVELOOP_REF) { $env:SERVELOOP_REF } else { "7d5d7a4b767d131225cd93bb6f8056f4ef67b278" }  # FlashLabAE/ServeLoop main (2026-10-31)

# 1) Python 3.10+ (py 런처 우선)
$PY = $null
foreach ($line in @("py -3", "python", "python3")) {
  $parts = $line -split ' '; $cmd = $parts[0]; $pre = @($parts | Select-Object -Skip 1)
  if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) { continue }
  try { $exe = & $cmd @pre -c "import sys; print(sys.executable if sys.version_info >= (3, 10) else '')" 2>$null | Select-Object -First 1 } catch { $exe = $null }
  if ($exe -and $exe.Trim() -and ($exe.Trim() -notmatch 'WindowsApps')) { $PY = $exe.Trim(); break }
}
if (-not $PY) { Fail "Python 3.10 이상이 필요합니다. https://www.python.org/downloads/windows/ 에서 설치 (Microsoft Store 판 대신)" }

# 2) git, cmake
$GIT = Find-Cmd @("git"); if (-not $GIT) { Fail "git 이 필요합니다 (https://git-scm.com/download/win 또는 winget install Git.Git)" }

# 3) MSYS2 UCRT64 GCC: PATH에 없으면 기본 설치 위치를 붙인다
$MSYS = if ($env:MSYS2_ROOT) { $env:MSYS2_ROOT } else { "C:\msys64" }
if (-not (Find-Cmd @("g++")) -and (Test-Path "$MSYS\ucrt64\bin\g++.exe")) { $env:PATH = "$MSYS\ucrt64\bin;$env:PATH" }
$CXX = Find-Cmd @("g++")
if (-not $CXX) { Fail "GCC(g++)가 없습니다. MSYS2(https://www.msys2.org) 설치 후 MSYS2 UCRT64 창에서:`n  pacman -S --needed mingw-w64-ucrt-x86_64-gcc mingw-w64-ucrt-x86_64-cmake mingw-w64-ucrt-x86_64-ninja" }
$CC = Join-Path (Split-Path $CXX) "gcc.exe"
$CMAKE = Find-Cmd @("cmake"); if (-not $CMAKE) { Fail "cmake 3.20+ 가 필요합니다 (위 pacman 명령, 또는 winget install Kitware.CMake)" }
$NINJA = Find-Cmd @("ninja"); $MAKE = Find-Cmd @("mingw32-make")
if ($NINJA) { $GEN = "Ninja" } elseif ($MAKE) { $GEN = "MinGW Makefiles" } else { Fail "ninja 또는 mingw32-make 가 필요합니다 (pacman -S mingw-w64-ucrt-x86_64-ninja)" }
$CMAKE_V = (& $CMAKE --version | Select-Object -First 1)
$GCC_V = (& $CXX --version | Select-Object -First 1)
Write-Host "Python $PY`ncmake  $CMAKE_V`ng++    $GCC_V ($GEN)"

# 4) 저장소 받기 (줄 끝 변환 끄기: 설정 파일을 LF 그대로)
New-Item -ItemType Directory -Force engines | Out-Null
function Get-Repo($name, $url, $ref) {
  if (-not (Test-Path "engines\$name\.git")) { & $GIT -c core.autocrlf=false clone --quiet $url "engines\$name"; if ($LASTEXITCODE) { Fail "$name 받기 실패" } }
  & $GIT -C "engines\$name" config core.autocrlf false
  & $GIT -C "engines\$name" fetch --quiet origin; if ($LASTEXITCODE) { Fail "$name fetch 실패" }
  & $GIT -C "engines\$name" checkout --quiet $ref; if ($LASTEXITCODE) { Fail "$name 커밋 $ref 체크아웃 실패" }
  Write-Host ("$name " + (& $GIT -C "engines\$name" log -1 --format='%h %ci'))
}
Get-Repo "HBFSim" "https://github.com/FlashLabAE/HBFSim.git" $HBFSIM_REF
Get-Repo "ServeLoop" "https://github.com/FlashLabAE/ServeLoop.git" $SERVELOOP_REF

# 5) 빌드 (정적 링크: 실행 파일이 MSYS2 DLL 없이 돈다)
$NCPU = [Environment]::ProcessorCount; $J = [Math]::Max(1, $NCPU - 1)
if ($env:TEMP -match '[^\x21-\x7E]') {   # 0.7.7: 임시 폴더 경로에 한글·공백이 있으면 빌드 동안만 앱 폴더 안을 쓴다
  New-Item -ItemType Directory -Force engines\tmp | Out-Null
  $env:TEMP = "$PSScriptRoot\engines\tmp"; $env:TMP = $env:TEMP
}
# 앱 폴더를 옮기거나 복사했으면 예전 위치 기준의 빌드 설정이 남아 cmake가 거부함 → 그때만 새로 빌드. 실패하면 예전 빌드를 되돌림
function Test-Moved($name) {
  $d = "engines\$name"; $c = "$d\build\CMakeCache.txt"
  if (-not (Test-Path $c)) { return }
  $m = Select-String -Path $c -Pattern '^CMAKE_HOME_DIRECTORY:INTERNAL=(.*)$' | Select-Object -First 1
  $now = "$PSScriptRoot\$d" -replace '\\', '/'
  if ($m -and ($m.Matches[0].Groups[1].Value -eq $now)) { return }
  Write-Host "앱 폴더 위치가 바뀌어 $name 을(를) 새로 빌드합니다"
  if (Test-Path "$d\build.moved") { Remove-Item "$d\build" -Recurse -Force } else { Rename-Item "$d\build" "build.moved" }
}
Test-Moved "HBFSim"; Test-Moved "HBFSim-pagecount"
$t0 = Get-Date
& $CMAKE -S engines/HBFSim -B engines/HBFSim/build -G $GEN -DCMAKE_BUILD_TYPE=Release `
  "-DCMAKE_C_COMPILER=$CC" "-DCMAKE_CXX_COMPILER=$CXX" "-DPython3_EXECUTABLE=$PY" `
  "-DCMAKE_EXE_LINKER_FLAGS=-static -static-libgcc -static-libstdc++" *> engines\cmake_configure.log
if ($LASTEXITCODE) { Get-Content engines\cmake_configure.log -Tail 25; Fail "cmake 구성 실패 (engines\cmake_configure.log)" }
& $CMAKE --build engines/HBFSim/build --parallel $J --target hbfsim hbfsim_reference *> engines\cmake_build.log
if ($LASTEXITCODE) { Get-Content engines\cmake_build.log -Tail 40; Fail "빌드 실패 (engines\cmake_build.log)" }
# 페이지별 횟수 집계용 엔진: 같은 커밋의 사본에만 패치를 넣어 따로 빌드 (원본 engines\HBFSim 은 그대로). 실패해도 나머지 기능은 됨
function Build-PageCount {
  $pc = "engines\HBFSim-pagecount"; $log = "engines\cmake_pagecount.log"
  if (-not (Test-Path "$pc\.git")) { & $GIT -c core.autocrlf=false clone --quiet --no-hardlinks "engines\HBFSim" $pc | Out-Host; if ($LASTEXITCODE) { return $false } }
  & $GIT -C $pc config core.autocrlf false
  & $GIT -C $pc fetch --quiet "$PSScriptRoot\engines\HBFSim" HEAD | Out-Host; if ($LASTEXITCODE) { return $false }
  $head = & $GIT -C "engines\HBFSim" rev-parse HEAD
  & $GIT -C $pc checkout --quiet --force $head | Out-Host; if ($LASTEXITCODE) { return $false }
  & $GIT -C $pc apply --ignore-whitespace "$PSScriptRoot\patches\hbfsim-page-counts.patch" | Out-Host; if ($LASTEXITCODE) { return $false }
  & $CMAKE -S engines/HBFSim-pagecount -B engines/HBFSim-pagecount/build -G $GEN -DCMAKE_BUILD_TYPE=Release `
    "-DCMAKE_C_COMPILER=$CC" "-DCMAKE_CXX_COMPILER=$CXX" "-DPython3_EXECUTABLE=$PY" `
    "-DCMAKE_EXE_LINKER_FLAGS=-static -static-libgcc -static-libstdc++" *> $log
  if ($LASTEXITCODE) { return $false }
  & $CMAKE --build engines/HBFSim-pagecount/build --parallel $J --target hbfsim hbfsim_reference *>> $log
  return ($LASTEXITCODE -eq 0)
}
Write-Host "페이지별 횟수 집계용 엔진 빌드 ..."
$PAGE_OK = if (Build-PageCount) { "yes" } else { "no" }
if ($PAGE_OK -eq "no") { Write-Host "주의: 페이지별 횟수 집계용 엔진을 만들지 못했습니다 (engines\cmake_pagecount.log). 나머지 기능은 그대로 됩니다" -ForegroundColor Yellow }
# 0.8.15: 새 엔진. 이전 엔진(engines\HBFSim)은 그대로 두고 옆에 따로 받아 빌드. 실패해도 이전 엔진으로는 전과 같이 돌아감
$NEW = "HBFSim-1d0d196"
function Build-One($name, $log) {
  & $CMAKE -S "engines/$name" -B "engines/$name/build" -G $GEN -DCMAKE_BUILD_TYPE=Release `
    "-DCMAKE_C_COMPILER=$CC" "-DCMAKE_CXX_COMPILER=$CXX" "-DPython3_EXECUTABLE=$PY" `
    "-DCMAKE_EXE_LINKER_FLAGS=-static -static-libgcc -static-libstdc++" *> $log
  if ($LASTEXITCODE) { return $false }
  & $CMAKE --build "engines/$name/build" --parallel $J --target hbfsim hbfsim_reference *>> $log
  return ($LASTEXITCODE -eq 0)
}
function Copy-Engine($from, $to, $what) {   # 옆 폴더로 복제하고 새 엔진 커밋으로 맞춤
  if (-not (Test-Path "engines\$to\.git")) { & $GIT -c core.autocrlf=false clone --quiet --no-hardlinks "engines\$from" "engines\$to" | Out-Host; if ($LASTEXITCODE) { return $false } }
  & $GIT -C "engines\$to" config core.autocrlf false
  & $GIT -C "engines\$to" fetch --quiet "$PSScriptRoot\engines\$from" $what | Out-Host; if ($LASTEXITCODE) { return $false }
  & $GIT -C "engines\$to" checkout --quiet --force $HBFSIM_NEW_REF | Out-Host; return ($LASTEXITCODE -eq 0)
}
function Build-New {
  if (-not (Copy-Engine "HBFSim" $NEW "refs/remotes/origin/main")) { return $false }
  Test-Moved $NEW | Out-Host
  return (Build-One $NEW "engines\cmake_new.log")
}
function Build-NewPageCount {
  if (-not (Copy-Engine $NEW "$NEW-pagecount" "HEAD")) { return $false }
  & $GIT -C "engines\$NEW-pagecount" apply --ignore-whitespace "$PSScriptRoot\patches\hbfsim-page-counts.patch" | Out-Host; if ($LASTEXITCODE) { return $false }
  Test-Moved "$NEW-pagecount" | Out-Host
  return (Build-One "$NEW-pagecount" "engines\cmake_new_pagecount.log")
}
Write-Host "새 엔진 (HBFSim 1d0d196) 빌드 ..."
$NEW_OK = if (Build-New) { "yes" } else { "no" }
$NEW_PAGE_OK = "no"
if ($NEW_OK -eq "yes") { if (Build-NewPageCount) { $NEW_PAGE_OK = "yes" } else { Write-Host "주의: 새 엔진의 페이지별 횟수 집계용 사본을 만들지 못했습니다 (engines\cmake_new_pagecount.log)" -ForegroundColor Yellow } }
else { Write-Host "주의: 새 엔진(HBFSim 1d0d196)을 만들지 못했습니다 (engines\cmake_new.log). 이전 엔진은 그대로 됩니다" -ForegroundColor Yellow }
# 0.8.17: ServeLoop 수정판. 원본(engines\ServeLoop)은 그대로 두고 7d5d7a4로 고정한 사본에만 패치를 넣음 (빌드 없음). 실패해도 원본으로는 전과 같이 돌아감
function Build-ServeLoopMod {
  $sl = "engines\ServeLoop-7d5d7a4-mod1"
  if (-not (Test-Path "$sl\.git")) { & $GIT -c core.autocrlf=false clone --quiet --no-hardlinks "engines\ServeLoop" $sl | Out-Host; if ($LASTEXITCODE) { return $false } }
  & $GIT -C $sl config core.autocrlf false
  & $GIT -C $sl fetch --quiet "$PSScriptRoot\engines\ServeLoop" HEAD | Out-Host; if ($LASTEXITCODE) { return $false }
  & $GIT -C $sl checkout --quiet --force 7d5d7a4b767d131225cd93bb6f8056f4ef67b278 | Out-Host; if ($LASTEXITCODE) { return $false }
  & $GIT -C $sl clean -fdq | Out-Host; if ($LASTEXITCODE) { return $false }
  & $GIT -C $sl apply --ignore-whitespace "$PSScriptRoot\patches\serveloop-recompute-target.patch" | Out-Host
  return ($LASTEXITCODE -eq 0)
}
$SLM_OK = if (Build-ServeLoopMod) { "yes" } else { "no" }
if ($SLM_OK -eq "no") { Write-Host "주의: ServeLoop 수정판을 만들지 못했습니다. 원본 ServeLoop은 그대로 됩니다" -ForegroundColor Yellow }
# 0.8.21: HBFSim 수정판 (시간별 온도 기록). 원본은 그대로 두고 커밋을 고정한 사본에만 패치를 넣어 빌드. 실패해도 원본으로는 전과 같이 돌아감
function Build-Mod($ref) {
  $v = $ref.Substring(0, 7) + "-mod1"; $n = "HBFSim-$v"; $d = "engines\$n"
  if (-not (Test-Path "$d\.git")) { & $GIT -c core.autocrlf=false clone --quiet --no-hardlinks "engines\HBFSim" $d | Out-Host; if ($LASTEXITCODE) { return $false } }
  & $GIT -C $d config core.autocrlf false
  & $GIT -C $d fetch --quiet "$PSScriptRoot\engines\HBFSim" "refs/remotes/origin/main" | Out-Host; if ($LASTEXITCODE) { return $false }
  & $GIT -C $d checkout --quiet --force $ref | Out-Host; if ($LASTEXITCODE) { return $false }
  & $GIT -C $d clean -fdq -e build -e build.moved | Out-Host; if ($LASTEXITCODE) { return $false }
  foreach ($p in "hbfsim-$v.patch", "hbfsim-page-counts.patch") { & $GIT -C $d apply --ignore-whitespace "$PSScriptRoot\patches\$p" | Out-Host; if ($LASTEXITCODE) { return $false } }
  Test-Moved $n | Out-Host
  return (Build-One $n "engines\cmake_$v.log")
}
Write-Host "HBFSim 수정판 (2f76b46-mod1, 1d0d196-mod1) 빌드 ..."
$MOD = @{}
foreach ($ref in "2f76b468490f4eff936d90d6b9acbca5fdce7191", "1d0d196cf4d3473979bddd3afe286134c674cf1f") {
  $v = $ref.Substring(0, 7) + "-mod1"; $MOD[$v] = "yes"
  if (-not (Build-Mod $ref)) {
    $MOD[$v] = "no"; Remove-Item "engines\HBFSim-$v\HBFSWEEP_VARIANT" -Force -ErrorAction SilentlyContinue   # 앱은 이 파일이 있어야 수정판으로 인정
    Write-Host "주의: HBFSim 수정판 $v 을(를) 만들지 못했습니다 (engines\cmake_$v.log). 원본 엔진은 그대로 됩니다" -ForegroundColor Yellow
  }
}
$BUILD_S = [int]((Get-Date) - $t0).TotalSeconds
$SIM = "engines\HBFSim\build\hbfsim.exe"
if (-not (Test-Path $SIM)) { Fail "빌드 결과 $SIM 이 없습니다" }
$ver = (& $SIM --version 2>&1 | Select-Object -First 1)
Write-Host "hbfsim: $ver"

$PYV = (& $PY -c "import platform; print(platform.python_version())")
$lock = @(
  "device=$Device", "python=$PY", "python_version=$PYV", "cmake=$CMAKE_V", "compiler=$GCC_V",
  "hbfsim=$(& $GIT -C engines/HBFSim rev-parse HEAD)", "serveloop=$(& $GIT -C engines/ServeLoop rev-parse HEAD)",
  "hbfsim_new=$HBFSIM_NEW_REF", "hbfsim_new_ok=$NEW_OK", "hbfsim_mod_ok=$($MOD['2f76b46-mod1'])", "hbfsim_new_mod_ok=$($MOD['1d0d196-mod1'])", "serveloop_mod_ok=$SLM_OK", "page_count_engine=$PAGE_OK", "page_count_engine_new=$NEW_PAGE_OK", "build_seconds=$BUILD_S", "installed=$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')", "platform=windows"
) -join "`n"
[IO.File]::WriteAllText("$PSScriptRoot\engines\engines.lock", "$lock`n")
foreach ($n in "HBFSim", "HBFSim-pagecount", "HBFSim-1d0d196", "HBFSim-1d0d196-pagecount", "HBFSim-2f76b46-mod1", "HBFSim-1d0d196-mod1") { if (Test-Path "engines\$n\build.moved") { Remove-Item "engines\$n\build.moved" -Recurse -Force } }
Write-Host "설치 완료 ($BUILD_S 초 빌드). 실행: HBFSweep.bat 더블클릭 또는 start.bat" -ForegroundColor Green
Write-Host $lock
