# Builds the standalone Windows program people can run without installing Python:
#   dist\TwitchStreamSummary-<version>-windows.zip   (TwitchStreamSummary.exe + "How to use.md")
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

Write-Host ""
Write-Host "Done:"
Get-ChildItem dist | ForEach-Object { Write-Host ("  {0}  ({1:N1} MB)" -f $_.FullName, ($_.Length / 1MB)) }
