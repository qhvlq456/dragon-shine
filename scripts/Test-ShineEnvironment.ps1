#Requires -Version 5.1
<#
  dragon-shine-planning 1차 환경 점검(Windows). 파이썬이 없으면 doctor.py를 실행할 수 없으므로 이 스크립트가 먼저 확인한다.
  사용법: powershell -ExecutionPolicy Bypass -File Test-ShineEnvironment.ps1 [-Project <프로젝트 경로>]
  파이썬을 찾으면 doctor.py로 넘겨 나머지를 점검한다.
#>
param([string]$Project = (Get-Location).Path)

$minimum = [version]'3.9'
$candidates = @(
  @{ Exe = 'py'; Args = @('-3') },
  @{ Exe = 'python'; Args = @() },
  @{ Exe = 'python3'; Args = @() }
)

$found = $null
foreach ($candidate in $candidates) {
  if (-not (Get-Command $candidate.Exe -ErrorAction SilentlyContinue)) {
    continue
  }
  $text = & $candidate.Exe @($candidate.Args + '--version') 2>&1 | Out-String
  if ($text -match 'Python (\d+\.\d+)') {
    if ([version]$Matches[1] -ge $minimum) {
      $found = $candidate
      Write-Host "[통과] $($text.Trim()) ($($candidate.Exe))"
      break
    }
    Write-Host "[경고] $($text.Trim())는 $minimum 미만입니다." -ForegroundColor Yellow
  }
}

if ($null -eq $found) {
  Write-Host "[실패] 파이썬 $minimum 이상을 찾지 못했습니다." -ForegroundColor Red
  Write-Host "       → 설치: winget install Python.Python.3.12  (또는 python.org, 설치 화면에서 'Add python.exe to PATH' 체크)"
  Write-Host "       → 설치 후 새 터미널을 열고 다시 실행합니다. 자세한 내용은 SETUP.md 1장."
  exit 1
}

$doctor = Join-Path $PSScriptRoot 'doctor.py'
& $found.Exe @($found.Args + @($doctor, '--root', $Project))
exit $LASTEXITCODE
