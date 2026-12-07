<#
.SYNOPSIS
  Copies examples\demo-task to a fresh folder (default D:\relay-demo-run) and makes it a git repo,
  so validation runs never write task state into this repository.
#>
param([string]$Target = "D:\relay-demo-run", [switch]$Force)
$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
if (Test-Path $Target) {
  if (-not $Force) { throw "$Target exists; pass -Force to replace it" }
  Remove-Item $Target -Recurse -Force
}
Copy-Item (Join-Path $Repo "examples\demo-task") $Target -Recurse
Push-Location $Target
try {
  git init -q
  git add .
  git -c user.name=relay-demo -c user.email=relay-demo@example.invalid commit -q -m "demo task baseline"
  Write-Host "Demo workspace ready: $Target"
  Write-Host "Baseline test run (expected to fail with NotImplementedError):"
  $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
  python -m unittest 2>&1 | Select-Object -Last 3
  $ErrorActionPreference = $prev
} finally { Pop-Location }
