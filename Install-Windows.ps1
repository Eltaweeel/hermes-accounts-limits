[CmdletBinding()]
param(
    [string]$HermesHome = $(if ($env:HERMES_HOME) { $env:HERMES_HOME } elseif ($env:LOCALAPPDATA -and (Test-Path (Join-Path $env:LOCALAPPDATA 'hermes\config.yaml'))) { Join-Path $env:LOCALAPPDATA 'hermes' } else { Join-Path $env:USERPROFILE '.hermes' }),
    [switch]$DesktopOnly,
    [switch]$SkipEnable
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

if (Test-Path -LiteralPath (Join-Path $HermesHome 'plugins\accounts-limits\.hermes-catalog.json')) {
    throw 'Accounts & Limits is managed by Hermes Market. Use hermes plugins update accounts-limits instead of overwriting it with the standalone edition.'
}

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$DesktopDir = Join-Path $HermesHome 'desktop-plugins\accounts-limits'

New-Item -ItemType Directory -Force -Path $DesktopDir | Out-Null
Copy-Item -Force (Join-Path $ScriptDir 'plugin.yaml') (Join-Path $DesktopDir 'plugin.yaml')
Copy-Item -Force (Join-Path $ScriptDir 'desktop\plugin.js') (Join-Path $DesktopDir 'plugin.js')
Write-Host "Installed Accounts & Limits Desktop UI to $DesktopDir"

$FullInstalled = $false
$HasBackend = (Test-Path (Join-Path $ScriptDir 'dashboard\plugin_api.py')) -and (Test-Path (Join-Path $ScriptDir 'plugin_init.py'))
if ($HasBackend -and -not $DesktopOnly) {
    $PluginDir = Join-Path $HermesHome 'plugins\accounts-limits'
    $DashDir = Join-Path $PluginDir 'dashboard'
    $UiDir = Join-Path $PluginDir 'desktop'
    New-Item -ItemType Directory -Force -Path $DashDir, $UiDir | Out-Null
    Copy-Item -Force (Join-Path $ScriptDir 'plugin.yaml') (Join-Path $PluginDir 'plugin.yaml')
    Copy-Item -Force (Join-Path $ScriptDir '__init__.py') (Join-Path $PluginDir '__init__.py')
    Copy-Item -Force (Join-Path $ScriptDir 'plugin_init.py') (Join-Path $PluginDir 'plugin_init.py')
    Copy-Item -Force (Join-Path $ScriptDir 'dashboard\*') $DashDir
    Copy-Item -Force (Join-Path $ScriptDir 'desktop\plugin.js') (Join-Path $UiDir 'plugin.js')
    $FullInstalled = $true
    Write-Host "Installed Accounts & Limits full Hermes plugin to $PluginDir"
}

$SkillSrc = Join-Path $ScriptDir 'skills\accounts-limits\SKILL.md'
if (Test-Path $SkillSrc) {
    $SkillDir = Join-Path $HermesHome 'skills\accounts-limits'
    $SkillScriptsDir = Join-Path $SkillDir 'scripts'
    New-Item -ItemType Directory -Force -Path $SkillScriptsDir | Out-Null
    Copy-Item -Force $SkillSrc (Join-Path $SkillDir 'SKILL.md')
    $SkillCliSrc = Join-Path $ScriptDir 'skills\accounts-limits\scripts\accounts_usage_cli.py'
    if (Test-Path $SkillCliSrc) {
        Copy-Item -Force $SkillCliSrc (Join-Path $SkillScriptsDir 'accounts_usage_cli.py')
    }
    Write-Host "Installed Accounts & Limits companion skill to $SkillDir"
}

if ($FullInstalled -and -not $SkipEnable) {
    $hermesCmd = Get-Command hermes -ErrorAction SilentlyContinue
    if ($hermesCmd) {
        $prevHome = $env:HERMES_HOME
        try {
            $env:HERMES_HOME = $HermesHome
            & $hermesCmd.Source plugins enable accounts-limits | Out-Null
            Write-Host "Enabled accounts-limits via 'hermes plugins enable accounts-limits'."
        } catch {
            Write-Host "Note: Run 'hermes plugins enable accounts-limits' to enable the backend plugin in Hermes."
        } finally {
            $env:HERMES_HOME = $prevHome
        }
    } else {
        Write-Host "Note: Run 'hermes plugins enable accounts-limits' on your Hermes host to enable the backend plugin."
    }
}

Write-Host "Next: In Hermes Desktop press Ctrl+K and run 'Reload desktop plugins', then enable 'Accounts & Limits' in Settings -> Plugins (and restart your Hermes dashboard/gateway if installed locally)."
