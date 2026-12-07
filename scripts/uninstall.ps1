<#
.SYNOPSIS
  Removes what install.ps1 added: the [mcp_servers.relay] table (and any [mcp_servers.relay.*]
  sub-tables), the relay skill, and the relay_expert agent. config.toml is backed up first.
  Project-level .relay\ folders (task records) are left in place; delete them by hand if wanted.

  To roll back to the exact pre-install file instead, copy the newest
  config.toml.relay-backup-<timestamp> over config.toml (this also drops any later edits).
#>
param([string]$ServerName = "relay", [switch]$DryRun)
$ErrorActionPreference = "Stop"
$CodexHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE ".codex" }
$ConfigPath = Join-Path $CodexHome "config.toml"
$Stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$Utf8 = New-Object System.Text.UTF8Encoding($false)

if (Test-Path $ConfigPath) {
  $lines = [IO.File]::ReadAllLines($ConfigPath)
  $out = New-Object System.Collections.Generic.List[string]
  $skip = $false; $removed = 0
  $pattern = '^\s*\[\s*mcp_servers\.' + [regex]::Escape($ServerName) + '(\s*\]|\.)'
  foreach ($l in $lines) {
    if ($l -match '^\s*\[') { $skip = $l -match $pattern }
    if ($skip) { $removed++ } else { $out.Add($l) }
  }
  if ($removed -gt 0) {
    if ($DryRun) { Write-Host "[dry-run] would remove $removed lines of [mcp_servers.$ServerName]" } else {
      Copy-Item $ConfigPath "$ConfigPath.relay-uninstall-backup-$Stamp"
      [IO.File]::WriteAllText($ConfigPath, (($out -join "`n").TrimEnd() + "`n"), $Utf8)
      Write-Host "Removed [mcp_servers.$ServerName] ($removed lines). Backup: $ConfigPath.relay-uninstall-backup-$Stamp"
    }
  } else { Write-Host "No [mcp_servers.$ServerName] table found." }
}
foreach ($p in @((Join-Path $CodexHome "skills\relay"), (Join-Path $CodexHome "agents\relay_expert.toml"))) {
  if (Test-Path $p) {
    if ($DryRun) { Write-Host "[dry-run] would remove $p" } else { Remove-Item $p -Recurse -Force; Write-Host "Removed $p" }
  }
}
Write-Host "Done. Restart Codex Desktop."
