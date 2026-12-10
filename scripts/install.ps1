<#
.SYNOPSIS
  Installs Codex Expert Escalation (formerly Codex Orchestrator) for Codex (Desktop and CLI share
  %USERPROFILE%\.codex\config.toml).

  Default: as a Codex plugin.
  - Backs up config.toml.
  - Removes an older direct registration (see -Direct) if one is found, so it is not loaded twice.
  - Adds this folder as the plugin marketplace "codex-orchestrator" and installs the plugin
    "orchestrator" through Codex's own app-server API (marketplace/add, plugin/install). Codex
    copies the folder into %USERPROFILE%\.codex\plugins\cache; run this script again after
    updating the folder.
  - The plugin starts its MCP server with `python` from PATH, so Python 3.11+ must be on PATH.

  -Direct: the older registration without the plugin system.
  - Appends one [mcp_servers.orchestrator] table and copies the skill to
    %USERPROFILE%\.codex\skills\orchestrator.
  - Validates with `codex mcp list`; restores the backup automatically if Codex rejects the file.

  Both:
  - Creates the settings file %USERPROFILE%\.codex\orchestrator\orchestrator.toml if missing
    (from an older relay.toml if there is one, else from the example).
  - With -WithNativeAgent, also copies agents\orchestrator_expert.toml to %USERPROFILE%\.codex\agents\.
  - Creates "Codex Expert Escalation" shortcuts (Start menu and desktop) for the control panel,
    removing ones under the earlier names;
    -NoShortcut skips.

  Versions up to 0.2.0 were called "relay". Their registrations (plugin relay@codex-relay,
  [mcp_servers.relay], skills\relay, agents\relay_expert.toml, "Codex Relay" shortcuts) are
  removed and replaced; backups are kept as for every other change.

  Restart Codex Desktop afterwards (File > Quit, then open it). Windows PowerShell 5.1 compatible:
    powershell -ExecutionPolicy Bypass -File D:\Orchestrator\scripts\install.ps1
#>
param(
  [string]$Python = "",
  [string]$ServerName = "orchestrator",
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
$Backup = "$ConfigPath.orchestrator-backup-$Stamp"

function Find-Codex {
  $bins = Get-ChildItem (Join-Path $env:LOCALAPPDATA "OpenAI\Codex\bin") -Filter codex.exe -Recurse -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending
  if ($bins) { return $bins[0].FullName }
  $cmd = Get-Command codex -ErrorAction SilentlyContinue
  if ($cmd) { return $cmd.Source }
  return $null
}

function Invoke-Settings([string[]]$SettingsArgs) {
  # Runs `python -m relay.settings ...` (the code package is still named relay) and returns its JSON.
  Push-Location $Repo
  try {
    $prevEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    $out = & $Python -X utf8 -m relay.settings @SettingsArgs 2>&1 | ForEach-Object { "$_" } | Out-String
    $code = $LASTEXITCODE
    $ErrorActionPreference = $prevEap
  } finally { Pop-Location }
  if ($code -ne 0) { throw "relay.settings $($SettingsArgs -join ' ') failed (config.toml backup: $Backup):`n$out" }
  return ($out.Substring($out.IndexOf('{')) | ConvertFrom-Json)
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
if (-not $DryRun) { Copy-Item $ConfigPath $Backup; Write-Host "Backed up config.toml to $Backup" }

# 1. remove what would be loaded twice: an older direct registration (current or "relay" name),
#    and in direct mode an installed plugin. The plugin step below also drops relay@codex-relay.
#    Direct mode keeps its own current registration (step 2 leaves an existing table alone).
$text = [IO.File]::ReadAllText($ConfigPath)
$staleNames = if ($Direct) { @("relay") } else { @($ServerName, "relay") | Select-Object -Unique }
$hasDirect = $false
foreach ($n in $staleNames) {
  if ($text -match ('(?m)^\s*\[\s*mcp_servers\.' + [regex]::Escape($n) + '\s*\]')) { $hasDirect = $true }
  if (Test-Path (Join-Path $CodexHome "skills\$n")) { $hasDirect = $true }
}
if ($hasDirect) {
  Write-Host "Found an older direct registration ($($staleNames -join ', ')); removing it."
  $unArgs = @{ ServerNames = $staleNames; OnlyDirect = $true }
  if ($DryRun) { $unArgs.DryRun = $true }
  & (Join-Path $PSScriptRoot "uninstall.ps1") @unArgs
}

if ($Direct) {
  # 2. config.toml: append the MCP server table
  $text = [IO.File]::ReadAllText($ConfigPath)
  $header = "[mcp_servers.$ServerName]"
  if ($text -match [regex]::Escape($header)) {
    Write-Host "config.toml already has $header - left unchanged."
  } else {
    $entry = Join-Path $Repo "orchestrator_mcp.py"
    if ($Python.Contains("'") -or $entry.Contains("'")) { throw "Paths containing ' are not supported" }
    $block = @"

$header
command = '$Python'
args = ['-X', 'utf8', '$entry']
startup_timeout_sec = 20
tool_timeout_sec = $ToolTimeoutSec
"@
    if ($DryRun) {
      Write-Host "[dry-run] would append:"; Write-Host $block
    } else {
      $sep = if ($text.EndsWith("`n")) { "`n" } else { "`n`n" }
      [IO.File]::AppendAllText($ConfigPath, $sep + $block.TrimStart("`r", "`n") + "`n", $Utf8)
      Write-Host "Appended $header to config.toml"
      if ($Codex) {
        # PowerShell 5.1 turns native stderr into error records; don't let warnings abort the install.
        $prevEap = $ErrorActionPreference; $ErrorActionPreference = "Continue"
        $list = & $Codex mcp list 2>&1 | ForEach-Object { "$_" } | Out-String
        $ErrorActionPreference = $prevEap
        if ($LASTEXITCODE -ne 0 -or $list -match "Error loading config") {
          Copy-Item $Backup $ConfigPath -Force
          throw "Codex rejected the new config; restored the backup. Output:`n$list"
        }
        $line = ($list -split "`n" | Where-Object { $_ -match "^\s*$ServerName\s" }) -join "`n"
        Write-Host "codex mcp list -> $line"
      }
    }
  }

  # 3. skill
  $SkillSrc = Join-Path $Repo "skill\orchestrator"
  $SkillDst = Join-Path $CodexHome "skills\$ServerName"
  if ($DryRun) { Write-Host "[dry-run] would copy $SkillSrc -> $SkillDst" } else {
    if (Test-Path $SkillDst) { Move-Item $SkillDst "$SkillDst.bak-$Stamp"; Write-Host "Backed up existing skill to $SkillDst.bak-$Stamp" }
    New-Item -ItemType Directory -Force (Split-Path $SkillDst) | Out-Null
    Copy-Item $SkillSrc $SkillDst -Recurse
    Write-Host "Installed skill: $SkillDst"
  }
} else {
  # 2. marketplace + plugin through Codex's own API (also uninstalls relay@codex-relay)
  if ($DryRun) {
    Write-Host "[dry-run] would run: $Python -X utf8 -m relay.settings install-plugin `"$Repo`""
  } else {
    $st = Invoke-Settings @("install-plugin", $Repo)
    Write-Host "Installed plugin $($st.plugin_id) (enabled: $($st.enabled))"
    if ($st.legacy) { Write-Host "Still present from the relay version: $($st.legacy -join ', ')" }
  }
}

# 4. native expert agent (also replaces the relay-era agent if one is installed)
$OldAgent = Join-Path $CodexHome "agents\relay_expert.toml"
$AgentDst = Join-Path $CodexHome "agents\orchestrator_expert.toml"
if ($WithNativeAgent -or (Test-Path $OldAgent) -or (Test-Path $AgentDst)) {
  if ($DryRun) { Write-Host "[dry-run] would copy orchestrator_expert.toml -> $AgentDst" } else {
    New-Item -ItemType Directory -Force (Split-Path $AgentDst) | Out-Null
    $AgentSrc = Join-Path $Repo "agents\orchestrator_expert.toml"
    # Back up only a file that differs from the shipped one (step 5 re-applies the user's models).
    if ((Test-Path $AgentDst) -and ((Get-FileHash $AgentDst).Hash -ne (Get-FileHash $AgentSrc).Hash)) {
      Copy-Item $AgentDst "$AgentDst.bak-$Stamp"
    }
    Copy-Item $AgentSrc $AgentDst -Force
    Write-Host "Installed custom agent: $AgentDst"
    if (Test-Path $OldAgent) {
      Move-Item $OldAgent "$OldAgent.bak-$Stamp"
      Write-Host "Moved the relay-era agent aside: $OldAgent.bak-$Stamp"
    }
  }
}

# 5. own settings (outside the plugin copy, so updates keep them)
if ($DryRun) { Write-Host "[dry-run] would create $CodexHome\orchestrator\orchestrator.toml if missing" } else {
  $cfg = (Invoke-Settings @("init-config")).config_path
  Write-Host "Settings: $cfg (check the model names in it)"
  if (Test-Path $AgentDst) {
    # keep the agent's model in step with the settings file
    $roles = (Invoke-Settings @("status")).roles
    Invoke-Settings @("set-expert", $roles.expert_model, $roles.expert_reasoning_effort) | Out-Null
  }
}

# 6. control panel shortcuts (switch + expert model); ones under earlier names are removed
$LinkDirs = @([Environment]::GetFolderPath("Programs"), [Environment]::GetFolderPath("Desktop"))
foreach ($d in $LinkDirs) {
  foreach ($oldName in @("Codex Relay.lnk", "Codex Orchestrator.lnk")) {
    $old = Join-Path $d $oldName
    if (Test-Path $old) {
      if ($DryRun) { Write-Host "[dry-run] would remove $old" } else { Remove-Item $old -Force; Write-Host "Removed old shortcut $old" }
    }
  }
}
if (-not $NoShortcut) {
  $Pythonw = Join-Path (Split-Path $Python) "pythonw.exe"
  if (-not (Test-Path $Pythonw)) { $Pythonw = $Python }
  $Panel = Join-Path $Repo "orchestrator_panel.pyw"
  foreach ($d in $LinkDirs) {
    $lnk = Join-Path $d "Codex Expert Escalation.lnk"
    if ($DryRun) { Write-Host "[dry-run] would create shortcut $lnk"; continue }
    $sc = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
    $sc.TargetPath = $Pythonw
    $sc.Arguments = '"' + $Panel + '"'
    $sc.WorkingDirectory = $Repo
    $sc.Description = "Codex Expert Escalation: on/off switch, expert model and working style"
    $sc.Save()
    Write-Host "Shortcut: $lnk"
  }
}
Write-Host "Done. Restart Codex Desktop (File > Quit, then open it) so it picks up Orchestrator."
