# Builds the Windows program for people who don't have Python:
#   dist\TwitchStreamSummarySetup-<version>.exe       installer: Start menu/desktop shortcuts,
#                                                     uninstall from Windows' Installed apps
#   dist\TwitchStreamSummary-<version>-windows.zip   the same program without installing
#
# The installer needs Inno Setup 6 (free): winget install JRSoftware.InnoSetup
#
# Run from the project folder with the virtual environment set up (see README):
#   .\build.ps1

# Each step checks $LASTEXITCODE. "Stop" isn't used because Windows PowerShell 5.1 would treat
# harmless messages that pip and PyInstaller print on stderr as failures.
Set-Location $PSScriptRoot

$python = ".\.venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Set up .venv first (see README)." }

& $python -m pip install --quiet --upgrade pyinstaller
if ($LASTEXITCODE) { throw "Installing build tools failed." }

$version = & $python -c "import twitch_stream_summary; print(twitch_stream_summary.__version__)"
Write-Host "Building version $version"

# The program requires Twitch sign-in, so a copy without the Twitch app's Client ID is useless.
$clientId = & $python -c "from twitch_stream_summary import twitch_api; print(twitch_api.CLIENT_ID)"
if (-not $clientId) { throw "Set CLIENT_ID in src\twitch_stream_summary\twitch_api.py first (see README)." }

Remove-Item -Recurse -Force build, dist -ErrorAction SilentlyContinue

# Standalone Windows program (.exe)
& $python -m PyInstaller --noconfirm --clean --onefile --windowed `
    --name TwitchStreamSummary `
    --paths src `
    --collect-data certifi `
    --distpath build\exe --workpath build\pyinstaller --specpath build `
    packaging\exe_main.py
if ($LASTEXITCODE) { throw "Building the .exe failed." }

# Zip the program with the guide for people receiving it
$stage = "build\zip\TwitchStreamSummary"
New-Item -ItemType Directory -Force $stage | Out-Null
Copy-Item build\exe\TwitchStreamSummary.exe $stage
Copy-Item packaging\INSTALL.md "$stage\How to use.md"
New-Item -ItemType Directory -Force dist | Out-Null
$zip = "dist\TwitchStreamSummary-$version-windows.zip"
Compress-Archive -Path "$stage\*" -DestinationPath $zip -Force
if (-not (Test-Path $zip)) { throw "Creating $zip failed." }

# Installer
$iscc = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if ($iscc) {
    & $iscc /Q "/DAppVersion=$version" packaging\installer.iss
    if ($LASTEXITCODE) { throw "Building the installer failed." }
} else {
    Write-Warning "Inno Setup 6 not found, so no installer was built. Install it with: winget install JRSoftware.InnoSetup"
}

Write-Host ""
Write-Host "Done:"
Get-ChildItem dist | ForEach-Object { Write-Host ("  {0}  ({1:N1} MB)" -f $_.FullName, ($_.Length / 1MB)) }
