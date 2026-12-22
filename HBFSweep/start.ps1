# HBFSweep 실행 (Windows). 사용: start.bat [병렬작업수] [포트]
#   병렬작업수를 비우면 CPU 수 - 1. 결과는 store\<기기이름>\ 에 쌓인다 (기기이름 = device.txt).
param([string]$Workers = "", [string]$Port = "8790")
$ErrorActionPreference = "Continue"   # 외부 명령의 stderr 경고로 멈추지 않게; 실패는 종료 코드로 판단
Set-Location -LiteralPath $PSScriptRoot
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}
if (-not (Test-Path engines\engines.lock)) { Write-Host "먼저 install.bat <기기이름> 을 실행하세요" -ForegroundColor Red; exit 1 }
$lock = @{}; foreach ($l in Get-Content engines\engines.lock -Encoding UTF8) { $k, $v = $l -split '=', 2; if ($v) { $lock[$k] = $v } }
$PY = $lock["python"]; $DEV = (Get-Content device.txt -Raw).Trim()
if (-not $PY -or -not (Test-Path -LiteralPath $PY)) { Write-Host "Python을 찾지 못했습니다: $PY  (install.bat 을 다시 실행하세요)" -ForegroundColor Red; exit 1 }
$CPUS = [Environment]::ProcessorCount
if (-not $Workers) { $Workers = [Math]::Max(1, $CPUS - 1) }
$env:PYTHONUTF8 = "1"; $env:PYTHONIOENCODING = "utf-8"
$env:HBFSWEEP_SERVELOOP = "$PSScriptRoot\engines\ServeLoop"
$env:HBFSWEEP_SIMULATOR = "$PSScriptRoot\engines\HBFSim\build\hbfsim.exe"
$env:HBFSWEEP_REFERENCE = "$PSScriptRoot\engines\HBFSim\build\hbfsim-reference.exe"
Write-Host "기기 $DEV · CPU $CPUS · 병렬 $Workers · http://127.0.0.1:$Port"
$env:HBFSWEEP_SUPERVISED = "1"   # 업데이트 뒤 앱이 75로 끝나면 여기서 다시 띄움
do {
  & $PY app.py --device $DEV --workers $Workers --max-workers $CPUS --port $Port
  $rc = $LASTEXITCODE
  if ($rc -eq 75) { Write-Host "업데이트를 적용해 다시 시작합니다" }
} while ($rc -eq 75)
exit $rc
