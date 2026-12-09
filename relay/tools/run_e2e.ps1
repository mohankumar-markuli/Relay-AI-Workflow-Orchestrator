<#
.SYNOPSIS
  Full local end-to-end verification of Relay (Windows PowerShell 5.1+).

.DESCRIPTION
  Requires MongoDB reachable at $env:MONGODB_URI (default mongodb://localhost:27017).
  Starts mock world, API and worker, then runs:
    1. scripts/validate_pack.py          (capstone data pack is intact)
    2. scripts/smoke_test.py             (fixed API contract + lifecycle)
    3. tools/e2e_scenarios.py            (AI triage, injections, approvals, chaos, step cap)
    4. kill -9 / resume drill + scripts/duplication_check.py (exactly-once)
  Output is also written to tools/e2e_report.txt.

.EXAMPLE
  cd relay
  .\tools\run_e2e.ps1
#>
param(
    [string]$Python = "python",
    [string]$Token = "relay-demo-token",
    [int]$ApiPort = 8080,
    [int]$WorldPort = 9210
)

$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$report = Join-Path $PSScriptRoot "e2e_report.txt"
"Relay E2E report - $(Get-Date -Format s)" | Out-File $report -Encoding utf8

if (-not $env:MONGODB_URI) { $env:MONGODB_URI = "mongodb://localhost:27017" }
$env:MONGODB_DB = "relay_e2e_$(Get-Random)"
$env:RELAY_API_TOKEN = $Token
$env:MOCK_WORLD_URL = "http://127.0.0.1:$WorldPort"
$env:RATE_LIMIT_REQUESTS_PER_MINUTE = "1000"
$env:MAX_NODE_RETRIES = "5"
$env:WORKER_EMBEDDED = "false"
if (-not $env:AI_PROVIDER_MODE) { $env:AI_PROVIDER_MODE = "mock" }

$api = "http://127.0.0.1:$ApiPort"
$world = "http://127.0.0.1:$WorldPort"
$auth = @{ Authorization = "Bearer $Token" }
$overall = 0

function Section($title) { $line = "`n==== $title ===="; Write-Host $line -ForegroundColor Cyan; $line | Out-File $report -Append -Encoding utf8 }
function Log($text) { Write-Host $text; $text | Out-File $report -Append -Encoding utf8 }
function Run-Step($title, [scriptblock]$block) {
    Section $title
    $out = & $block 2>&1 | Out-String
    $code = $LASTEXITCODE
    Write-Host $out; $out | Out-File $report -Append -Encoding utf8
    "exit code: $code" | Out-File $report -Append -Encoding utf8
    if ($code -ne 0) { $script:overall = 1 }
}
function Start-Worker { Start-Process -FilePath $Python -ArgumentList "-m", "src.worker.runner" -PassThru -WindowStyle Hidden -RedirectStandardError "$PSScriptRoot\worker.log" }

$procs = @()
try {
    $procs += Start-Process -FilePath $Python -ArgumentList "scripts/mock_world.py", "--port", "$WorldPort" -PassThru -WindowStyle Hidden -RedirectStandardOutput "$PSScriptRoot\world.log"
    $procs += Start-Process -FilePath $Python -ArgumentList "-m", "uvicorn", "src.api.app:app", "--host", "127.0.0.1", "--port", "$ApiPort" -PassThru -WindowStyle Hidden -RedirectStandardError "$PSScriptRoot\api.log"
    $worker = Start-Worker
    Start-Sleep -Seconds 5
    Invoke-RestMethod "$api/ready" | Out-Null

    Run-Step "1. validate_pack.py" { & $Python scripts/validate_pack.py }
    Run-Step "2. smoke_test.py" { & $Python scripts/smoke_test.py --url $api --token $Token --world $world }
    Run-Step "3. e2e_scenarios.py" { & $Python tools/e2e_scenarios.py --url $api --token $Token --world $world }

    Section "4. Kill-and-resume drill (wf_slow_fulfillment, payload pay_201)"
    Invoke-RestMethod -Method Post "$world/admin/reset" | Out-Null
    $body = '{"input": {"order_id": "ord_2003", "customer_email": "lena@example.com"}}'
    $runId = (Invoke-RestMethod -Method Post "$api/workflows/wf_slow_fulfillment/trigger" -Headers $auth -ContentType "application/json" -Body $body).run_id
    for ($i = 0; $i -lt 40; $i++) {
        Start-Sleep -Milliseconds 250
        if ((Invoke-RestMethod "$world/admin/ledger").entries | Where-Object { $_.action -eq "email.send" }) { break }
    }
    $msg = "Confirmation email in ledger -> force-killing worker PID $($worker.Id) during the 20s pack_delay (run $runId)"
    Write-Host $msg -ForegroundColor Yellow; $msg | Out-File $report -Append -Encoding utf8
    Stop-Process -Id $worker.Id -Force
    Start-Sleep -Seconds 3
    $worker = Start-Worker
    Log "Worker restarted as PID $($worker.Id)"
    $status = ""
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Seconds 1
        $status = (Invoke-RestMethod "$api/runs/$runId" -Headers $auth).status
        if ($status -in @("succeeded", "failed", "cancelled")) { break }
    }
    Log "Run $runId finished with status=$status"
    if ($status -ne "succeeded") { $overall = 1 }
    Run-Step "5. duplication_check.py" { & $Python scripts/duplication_check.py --url $world }
}
finally {
    foreach ($p in $procs + @($worker)) { if ($p) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue } }
}

Section "RESULT"
$final = if ($overall -eq 0) { "ALL CHECKS PASSED" } else { "SOME CHECKS FAILED - see $report" }
Write-Host $final -ForegroundColor ($(if ($overall -eq 0) { "Green" } else { "Red" }))
$final | Out-File $report -Append -Encoding utf8
exit $overall
