<#
.SYNOPSIS
  Copies examples\demo-task to a fresh folder (default D:\orchestrator-demo-run) and makes it a git repo,
  so validation runs never write task state into this repository.
#>
param([string]$Target = "D:\orchestrator-demo-run", [switch]$Force)
$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
if (Test-Path $Target) {
  if (-not $Force) { throw "$Target exists; pass -Force to replace it" }
  Remove-Item $Target -Recurse -Force
}
Copy-Item (Join-Path $Repo "examples\demo-task") $Target -Recurse
# Validation limits: at most one expert run, 15-minute cap. Per-workspace config wins over the user-level orchestrator.toml.
$relayDir = Join-Path $Target ".relay"
New-Item -ItemType Directory -Force $relayDir | Out-Null
$cfg = (Get-Content (Join-Path $Repo "config\orchestrator.example.toml") -Raw) `
  -replace 'max_escalations_per_task = \d+', 'max_escalations_per_task = 1' `
  -replace 'expert_timeout_sec = \d+', 'expert_timeout_sec = 900'
[IO.File]::WriteAllText((Join-Path $relayDir "relay.toml"), $cfg, (New-Object System.Text.UTF8Encoding($false)))
[IO.File]::WriteAllText((Join-Path $relayDir ".gitignore"), "*`n", (New-Object System.Text.UTF8Encoding($false)))
Push-Location $Target
try {
  git init -q
  git add .
  git -c user.name=orchestrator-demo -c user.email=orchestrator-demo@example.invalid commit -q -m "demo task baseline"
  Write-Host "Demo workspace ready: $Target"
  Write-Host "Baseline test run (expected to fail with NotImplementedError):"
  $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
  python -m unittest 2>&1 | Select-Object -Last 3
  $ErrorActionPreference = $prev
} finally { Pop-Location }
