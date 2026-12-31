# Path from repository root: tools/test_install.ps1
# Windows installer scenarios: clean install, upgrade with user data, uninstall.
# It installs and uninstalls for real, so it only runs on a throwaway machine.
param([Parameter(Mandatory)][string]$Setup, [string]$Previous)
$ErrorActionPreference = "Stop"

$app = Join-Path $env:LOCALAPPDATA "Programs\Bibliotheque"
$library = Join-Path ([Environment]::GetFolderPath("MyDocuments")) "Bibliotheque"
$cache = Join-Path $env:LOCALAPPDATA "bibliotheque"
$settings = "HKCU\Software\bibliotheque"
$menus = "HKCU\Software\Classes\*\shell\Bibliotheque.Preview", "HKCU\Software\Classes\Directory\shell\Bibliotheque.Search"

if ($env:CI -ne "true") { throw "Run this on a CI runner or a disposable virtual machine (set CI=true there)." }
# Reading a setting is enough to create an empty key (the release tests do): only values are data.
$keys = @(Get-Item "HKCU:\Software\bibliotheque" -ErrorAction SilentlyContinue) +
    @(Get-ChildItem "HKCU:\Software\bibliotheque" -Recurse -ErrorAction SilentlyContinue)
$found = @($app, $library | Where-Object { Test-Path $_ })
if ($keys | Where-Object { $_.ValueCount -gt 0 }) { $found += $settings }
if ($found) { throw "This machine already has Bibliotheque or its data ($($found -join ', ')): nothing was done." }

function Assert($condition, $message) { if (-not $condition) { throw $message } }

function Invoke-Program($path, $arguments) {
    $process = Start-Process -FilePath $path -ArgumentList $arguments -Wait -PassThru
    Assert ($process.ExitCode -eq 0) "$path exited with $($process.ExitCode)"
}

function Install($installer) { Invoke-Program $installer "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART" }

function Test-Installed {
    $report = Join-Path $env:TEMP "selftest.txt"
    $process = Start-Process "$app\Bibliotheque.exe" -ArgumentList "--self-test `"$report`"" -Wait -PassThru
    Get-Content $report
    Assert ($process.ExitCode -eq 0) "The installed application failed its self-test"
}

function Uninstall {
    Invoke-Program "$app\unins000.exe" "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART"
    for ($i = 0; $i -lt 30 -and (Test-Path $app); $i++) { Start-Sleep 1 }
    Assert (-not (Test-Path $app)) "Uninstalling left files in $app"
}

function Get-UserData {
    $files = Get-ChildItem $library, $cache -Recurse -File | Sort-Object FullName |
        ForEach-Object { "$($_.FullName) $((Get-FileHash -LiteralPath $_.FullName).Hash)" }
    @($files) + @(reg query $settings /s)
}

function Assert-Same($before) {
    $changes = Compare-Object $before (Get-UserData)
    Assert (-not $changes) "User data changed: $($changes | Out-String)"
}

Write-Host "== Clean install and uninstall"
Install $Setup
Test-Installed
Uninstall

Write-Host "== Upgrade with user data, then uninstall"
if (-not $Previous) { $Previous = $Setup; Write-Host "No earlier installer: installing the same one twice." }
Install $Previous
New-Item -ItemType Directory -Force "$library\bibliothèque\primaire_1", "$cache\bureau\cache" | Out-Null
"texte" | Set-Content -Encoding utf8 "$library\bibliothèque\primaire_1\avoir.txt"
"{}" | Set-Content "$library\index.json"
"{}" | Set-Content "$library\modifications.json"
"cache" | Set-Content "$cache\bureau\cache\library.db"
reg add "$settings\bureau" /v favs /d "[]" /f | Out-Null
reg add "$settings\global-search" /v shortcut /d "Ctrl+Shift+Space" /f | Out-Null
$before = Get-UserData
"old" | Set-Content "$app\_internal\stale-from-previous-version.txt"

Install $Setup
Test-Installed
Assert-Same $before
Assert (-not (Test-Path "$app\_internal\stale-from-previous-version.txt")) "A file of the previous version remains"

foreach ($key in $menus) { reg add $key /ve /d "test" /f | Out-Null }  # as if turned on in Settings
Uninstall
Assert-Same $before
foreach ($key in $menus) {
    Assert (-not (Test-Path -LiteralPath "Registry::$($key -replace '^HKCU', 'HKEY_CURRENT_USER')")) "$key remains"
}
Write-Host "Installer scenarios passed."
