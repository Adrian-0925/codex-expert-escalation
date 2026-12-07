<#
.SYNOPSIS
  Registers Codex Relay with Codex (Desktop and CLI share %USERPROFILE%\.codex\config.toml).

  - Backs up config.toml, then appends one [mcp_servers.relay] table (nothing else is changed).
  - Validates with `codex mcp list`; restores the backup automatically if Codex rejects the file.
  - Copies the `relay` skill to %USERPROFILE%\.codex\skills\relay (backing up any existing copy).
  - With -WithNativeAgent, also copies agents\relay_expert.toml to %USERPROFILE%\.codex\agents\.
  - Creates config\relay.toml from the example if it does not exist.
  - Creates "Codex Relay" shortcuts (Start menu and desktop) for the control panel; -NoShortcut skips.

  Windows PowerShell 5.1 compatible. Run from anywhere:
    powershell -ExecutionPolicy Bypass -File D:\Orchestrator\scripts\install.ps1
#>
param(
  [string]$Python = "",
  [string]$ServerName = "relay",
  [int]$ToolTimeoutSec = 3600,
  [switch]$WithNativeAgent,
  [switch]$NoShortcut,
  [switch]$DryRun
)
$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$CodexHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE ".codex" }
$ConfigPath = Join-Path $CodexHome "config.toml"
$Stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$Utf8 = New-Object System.Text.UTF8Encoding($false)

function Find-Codex {
  $bins = Get-ChildItem (Join-Path $env:LOCALAPPDATA "OpenAI\Codex\bin") -Filter codex.exe -Recurse -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending
  if ($bins) { return $bins[0].FullName }
  $cmd = Get-Command codex -ErrorAction SilentlyContinue
  if ($cmd) { return $cmd.Source }
  return $null
}

if (-not $Python) {
  $Python = (Get-Command python -ErrorAction SilentlyContinue).Source
  if (-not $Python) { throw "python not found on PATH; pass -Python <path to python.exe> (3.11+)" }
}
$pyver = & $Python -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ([version]$pyver -lt [version]"3.11") { throw "Python 3.11+ required (found $pyver at $Python)" }
$Codex = Find-Codex
Write-Host "Repo:        $Repo"
Write-Host "Codex home:  $CodexHome"
Write-Host "Python:      $Python ($pyver)"
Write-Host "Codex CLI:   $Codex"

# 1. config.toml: append the MCP server table
if (-not (Test-Path $ConfigPath)) { throw "Codex config not found at $ConfigPath (start Codex once first)" }
$text = [IO.File]::ReadAllText($ConfigPath)
$header = "[mcp_servers.$ServerName]"
if ($text -match [regex]::Escape($header)) {
  Write-Host "config.toml already has $header - left unchanged."
} else {
  $entry = Join-Path $Repo "relay_mcp.py"
  if ($Python.Contains("'") -or $entry.Contains("'")) { throw "Paths containing ' are not supported" }
  $block = @"

$header
command = '$Python'
args = ['-X', 'utf8', '$entry']
startup_timeout_sec = 20
tool_timeout_sec = $ToolTimeoutSec
"@
  $backup = "$ConfigPath.relay-backup-$Stamp"
  if ($DryRun) {
    Write-Host "[dry-run] would back up to $backup and append:"; Write-Host $block
  } else {
    Copy-Item $ConfigPath $backup
    $sep = if ($text.EndsWith("`n")) { "`n" } else { "`n`n" }
    [IO.File]::AppendAllText($ConfigPath, $sep + $block.TrimStart("`r", "`n") + "`n", $Utf8)
    Write-Host "Appended $header to config.toml (backup: $backup)"
    if ($Codex) {
      # PowerShell 5.1 turns native stderr into error records; don't let warnings abort the install.
      $prevEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
      $list = & $Codex mcp list 2>&1 | ForEach-Object { "$_" } | Out-String
      $ErrorActionPreference = $prevEap
      if ($LASTEXITCODE -ne 0 -or $list -match "Error loading config") {
        Copy-Item $backup $ConfigPath -Force
        throw "Codex rejected the new config; restored the backup. Output:`n$list"
      }
      $line = ($list -split "`n" | Where-Object { $_ -match "^\s*$ServerName\s" }) -join "`n"
      Write-Host "codex mcp list -> $line"
    }
  }
}

# 2. skill
$SkillSrc = Join-Path $Repo "skill\relay"
$SkillDst = Join-Path $CodexHome "skills\relay"
if ($DryRun) { Write-Host "[dry-run] would copy $SkillSrc -> $SkillDst" } else {
  if (Test-Path $SkillDst) { Move-Item $SkillDst "$SkillDst.bak-$Stamp"; Write-Host "Backed up existing skill to $SkillDst.bak-$Stamp" }
  New-Item -ItemType Directory -Force (Split-Path $SkillDst) | Out-Null
  Copy-Item $SkillSrc $SkillDst -Recurse
  Write-Host "Installed skill: $SkillDst"
}

# 3. optional native expert agent
if ($WithNativeAgent) {
  $AgentDst = Join-Path $CodexHome "agents\relay_expert.toml"
  if ($DryRun) { Write-Host "[dry-run] would copy relay_expert.toml -> $AgentDst" } else {
    New-Item -ItemType Directory -Force (Split-Path $AgentDst) | Out-Null
    if (Test-Path $AgentDst) { Copy-Item $AgentDst "$AgentDst.bak-$Stamp" }
    Copy-Item (Join-Path $Repo "agents\relay_expert.toml") $AgentDst -Force
    Write-Host "Installed custom agent: $AgentDst"
  }
}

# 4. local relay config
$LocalCfg = Join-Path $Repo "config\relay.toml"
if (-not (Test-Path $LocalCfg) -and -not $DryRun) {
  Copy-Item (Join-Path $Repo "config\relay.example.toml") $LocalCfg
  Write-Host "Created $LocalCfg from the example; check the model names in it."
}
# 5. control panel shortcuts (switch + default models)
if (-not $NoShortcut) {
  $Pythonw = Join-Path (Split-Path $Python) "pythonw.exe"
  if (-not (Test-Path $Pythonw)) { $Pythonw = $Python }
  $Panel = Join-Path $Repo "relay_panel.pyw"
  $Links = @(
    (Join-Path ([Environment]::GetFolderPath("Programs")) "Codex Relay.lnk"),
    (Join-Path ([Environment]::GetFolderPath("Desktop")) "Codex Relay.lnk")
  )
  foreach ($lnk in $Links) {
    if ($DryRun) { Write-Host "[dry-run] would create shortcut $lnk"; continue }
    $sc = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
    $sc.TargetPath = $Pythonw
    $sc.Arguments = '"' + $Panel + '"'
    $sc.WorkingDirectory = $Repo
    $sc.Description = "Codex Relay switch and default models"
    $sc.Save()
    Write-Host "Shortcut: $lnk"
  }
}
Write-Host "Done. Restart Codex Desktop (or open a new thread) so it picks up the MCP server and skill."
