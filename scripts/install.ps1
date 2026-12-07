<#
.SYNOPSIS
  Installs Codex Relay for Codex (Desktop and CLI share %USERPROFILE%\.codex\config.toml).

  Default: as a Codex plugin.
  - Backs up config.toml.
  - Removes an older direct registration (see -Direct) if one is found, so Relay is not loaded twice.
  - Adds this folder as the plugin marketplace "codex-relay" and installs the plugin "relay"
    through Codex's own app-server API (marketplace/add, plugin/install). Codex copies the folder
    into %USERPROFILE%\.codex\plugins\cache; run this script again after updating the folder.
  - The plugin starts its MCP server with `python` from PATH, so Python 3.11+ must be on PATH.

  -Direct: the older registration without the plugin system.
  - Appends one [mcp_servers.relay] table and copies the skill to %USERPROFILE%\.codex\skills\relay.
  - Validates with `codex mcp list`; restores the backup automatically if Codex rejects the file.

  Both:
  - Creates Relay's settings file %USERPROFILE%\.codex\relay\relay.toml if missing (from an older
    config\relay.toml in this folder if there is one, else from the example).
  - With -WithNativeAgent, also copies agents\relay_expert.toml to %USERPROFILE%\.codex\agents\.
  - Creates "Codex Relay" shortcuts (Start menu and desktop) for the control panel; -NoShortcut skips.

  Restart Codex Desktop afterwards (File > Quit, then open it). Windows PowerShell 5.1 compatible:
    powershell -ExecutionPolicy Bypass -File D:\Orchestrator\scripts\install.ps1
#>
param(
  [string]$Python = "",
  [string]$ServerName = "relay",
  [int]$ToolTimeoutSec = 3600,
  [switch]$Direct,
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

$PathPython = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $Python) {
  $Python = $PathPython
  if (-not $Python) { throw "python not found on PATH; install Python 3.11+ and add it to PATH (or pass -Python with -Direct)" }
}
$pyver = & $Python -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ([version]$pyver -lt [version]"3.11") { throw "Python 3.11+ required (found $pyver at $Python)" }
if (-not $Direct) {
  if (-not $PathPython) { throw 'The plugin runs "python" from PATH, and none was found. Add Python 3.11+ to PATH, or use -Direct -Python <path>.' }
  if ($PathPython -ne $Python) {
    $pathver = & $PathPython -c "import sys; print('%d.%d' % sys.version_info[:2])"
    if ([version]$pathver -lt [version]"3.11") { throw "The plugin runs 'python' from PATH ($PathPython, $pathver); it must be 3.11+." }
  }
}
$Codex = Find-Codex
Write-Host "Repo:        $Repo"
Write-Host "Codex home:  $CodexHome"
Write-Host "Python:      $Python ($pyver)"
Write-Host "Codex CLI:   $Codex"
Write-Host "Mode:        $(if ($Direct) { 'direct' } else { 'plugin' })"
if (-not (Test-Path $ConfigPath)) { throw "Codex config not found at $ConfigPath (start Codex once first)" }
$text = [IO.File]::ReadAllText($ConfigPath)
$header = "[mcp_servers.$ServerName]"

if ($Direct) {
  # 1. config.toml: append the MCP server table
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
} else {
  # 1. an older direct registration would load a second relay server and skill
  $hasDirect = ($text -match ('(?m)^\s*\[\s*mcp_servers\.' + [regex]::Escape($ServerName) + '\s*\]')) -or
               (Test-Path (Join-Path $CodexHome "skills\relay"))
  if ($hasDirect) {
    Write-Host "Found an older direct registration; removing it (backed up first)."
    $unArgs = @{ ServerName = $ServerName; OnlyDirect = $true }
    if ($DryRun) { $unArgs.DryRun = $true }
    & (Join-Path $PSScriptRoot "uninstall.ps1") @unArgs
  }

  # 2. marketplace + plugin through Codex's own API
  if ($DryRun) {
    Write-Host "[dry-run] would back up config.toml and run: $Python -X utf8 -m relay.settings install-plugin `"$Repo`""
  } else {
    Copy-Item $ConfigPath "$ConfigPath.relay-backup-$Stamp"
    Write-Host "Backed up config.toml to $ConfigPath.relay-backup-$Stamp"
    Push-Location $Repo
    try {
      $prevEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
      $out = & $Python -X utf8 -m relay.settings install-plugin $Repo 2>&1 | ForEach-Object { "$_" } | Out-String
      $code = $LASTEXITCODE
      $ErrorActionPreference = $prevEap
    } finally { Pop-Location }
    if ($code -ne 0) { throw "Plugin install failed (config.toml backup: $ConfigPath.relay-backup-$Stamp):`n$out" }
    $st = $out.Substring($out.IndexOf('{')) | ConvertFrom-Json
    Write-Host "Installed plugin $($st.plugin_id) (enabled: $($st.enabled))"
  }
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

# 4. Relay's own settings (outside the plugin copy, so updates keep them)
if ($DryRun) { Write-Host "[dry-run] would create $CodexHome\relay\relay.toml if missing" } else {
  Push-Location $Repo
  try { $cfg = (& $Python -X utf8 -m relay.settings init-config | Out-String | ConvertFrom-Json).config_path } finally { Pop-Location }
  Write-Host "Relay settings: $cfg (check the model names in it)"
}

# 5. control panel shortcuts (switch + expert model)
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
    $sc.Description = "Codex Relay switch and expert model"
    $sc.Save()
    Write-Host "Shortcut: $lnk"
  }
}
Write-Host "Done. Restart Codex Desktop (File > Quit, then open it) so it picks up Relay."
