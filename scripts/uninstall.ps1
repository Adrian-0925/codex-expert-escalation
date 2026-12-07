<#
.SYNOPSIS
  Removes what install.ps1 added. config.toml is backed up first.
  - The plugin: uninstalled through Codex's own API (plugin/uninstall, marketplace/remove), which
    also deletes Codex's cached copy of it. This folder itself is not touched.
  - An older direct registration: the [mcp_servers.relay] table (and any [mcp_servers.relay.*]
    sub-tables), the panel's [[skills.config]] entry for the relay skill, and the skill copy in
    %USERPROFILE%\.codex\skills\relay.
  - The relay_expert agent and the "Codex Relay" shortcuts.
  Relay's settings (%USERPROFILE%\.codex\relay\) and project-level .relay\ folders (task records)
  are left in place; delete them by hand if wanted.

  -OnlyDirect removes just the direct registration (install.ps1 uses this when switching to the plugin).

  To roll back to the exact pre-install file instead, copy the newest
  config.toml.relay-backup-<timestamp> over config.toml (this also drops any later edits).
#>
param([string]$ServerName = "relay", [string]$Python = "", [switch]$OnlyDirect, [switch]$DryRun)
$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$CodexHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE ".codex" }
$ConfigPath = Join-Path $CodexHome "config.toml"
$Stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$Utf8 = New-Object System.Text.UTF8Encoding($false)

# 1. the plugin
if (-not $OnlyDirect -and (Test-Path $ConfigPath)) {
  $hasPlugin = [IO.File]::ReadAllText($ConfigPath) -match '(?m)^\s*\[\s*(plugins\.)?"?relay@|^\s*\[\s*marketplaces\.codex-relay\s*\]'
  if ($hasPlugin) {
    if (-not $Python) { $Python = (Get-Command python -ErrorAction SilentlyContinue).Source }
    if (-not $Python) { throw "python not found on PATH; pass -Python <path to python.exe>" }
    if ($DryRun) { Write-Host "[dry-run] would run: $Python -X utf8 -m relay.settings uninstall-plugin" } else {
      Copy-Item $ConfigPath "$ConfigPath.relay-uninstall-backup-$Stamp"
      Push-Location $Repo
      try {
        $prevEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
        $out = & $Python -X utf8 -m relay.settings uninstall-plugin 2>&1 | ForEach-Object { "$_" } | Out-String
        $code = $LASTEXITCODE
        $ErrorActionPreference = $prevEap
      } finally { Pop-Location }
      if ($code -ne 0) { throw "Plugin uninstall failed (config.toml backup: $ConfigPath.relay-uninstall-backup-$Stamp):`n$out" }
      Write-Host "Uninstalled the relay plugin and removed the codex-relay marketplace. Backup: $ConfigPath.relay-uninstall-backup-$Stamp"
    }
  } else { Write-Host "Relay plugin not installed." }
}

# 2. direct registration
if (Test-Path $ConfigPath) {
  $lines = [IO.File]::ReadAllLines($ConfigPath)
  $out = New-Object System.Collections.Generic.List[string]
  $removed = 0
  $pattern = '^\s*\[\s*mcp_servers\.' + [regex]::Escape($ServerName) + '(\s*\]|\.)'
  # Split into blocks (a header plus the lines after it), then drop our blocks: the MCP server
  # table(s) and a [[skills.config]] entry that the control panel's switch may have added.
  $blocks = New-Object System.Collections.Generic.List[object]
  $cur = New-Object System.Collections.Generic.List[string]
  foreach ($l in $lines) {
    if ($l -match '^\s*\[' -and $cur.Count -gt 0) { $blocks.Add($cur); $cur = New-Object System.Collections.Generic.List[string] }
    $cur.Add($l)
  }
  if ($cur.Count -gt 0) { $blocks.Add($cur) }
  foreach ($b in $blocks) {
    $head = $b[0]
    $ours = ($head -match $pattern) -or
      ($head -match '^\s*\[\[\s*skills\.config\s*\]\]' -and (($b -join "`n") -match 'skills[\\/]+relay[\\/]+SKILL\.md'))
    if ($ours) { $removed += $b.Count } else { foreach ($l in $b) { $out.Add($l) } }
  }
  if ($removed -gt 0) {
    if ($DryRun) { Write-Host "[dry-run] would remove $removed lines of [mcp_servers.$ServerName]" } else {
      Copy-Item $ConfigPath "$ConfigPath.relay-uninstall-backup-$Stamp" -Force
      [IO.File]::WriteAllText($ConfigPath, (($out -join "`n").TrimEnd() + "`n"), $Utf8)
      Write-Host "Removed [mcp_servers.$ServerName] ($removed lines). Backup: $ConfigPath.relay-uninstall-backup-$Stamp"
    }
  } else { Write-Host "No [mcp_servers.$ServerName] table found." }
}
$paths = @((Join-Path $CodexHome "skills\relay"))
if (-not $OnlyDirect) {
  $paths += (Join-Path $CodexHome "agents\relay_expert.toml")
  $paths += (Join-Path ([Environment]::GetFolderPath("Programs")) "Codex Relay.lnk")
  $paths += (Join-Path ([Environment]::GetFolderPath("Desktop")) "Codex Relay.lnk")
}
foreach ($p in $paths) {
  if (Test-Path $p) {
    if ($DryRun) { Write-Host "[dry-run] would remove $p" } else { Remove-Item $p -Recurse -Force; Write-Host "Removed $p" }
  }
}
if (-not $OnlyDirect) { Write-Host "Done. Restart Codex Desktop." }
