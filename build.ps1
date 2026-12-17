# Downloads the official Python and VB-CABLE installers, then builds SoundboardSetup.exe
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
Set-Location $PSScriptRoot
New-Item -ItemType Directory -Force payload | Out-Null
foreach ($v in 311, 312, 313, 314) {
    if (-not (Test-Path "wheels\numpy-*-cp$v-*.whl")) { throw "Files are missing. Extract BOTH zip parts into the same folder." }
}

Write-Host "Downloading Python..."
$python = "payload\python-installer.exe"
Invoke-WebRequest "https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe" -OutFile $python -UseBasicParsing
if ((Get-AuthenticodeSignature $python).Status -ne "Valid") { throw "The Python download has no valid signature." }

Write-Host "Downloading VB-CABLE..."
Invoke-WebRequest "https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack46.zip" -OutFile payload\vbcable.zip -UseBasicParsing
if (Test-Path payload\vbcable) { Remove-Item payload\vbcable -Recurse -Force }
Expand-Archive payload\vbcable.zip payload\vbcable
if (-not (Test-Path payload\vbcable\VBCABLE_Setup_x64.exe)) { throw "VB-CABLE setup not found in the download." }

function Find-Nsis {
    "${env:ProgramFiles(x86)}\NSIS\makensis.exe", "$env:ProgramFiles\NSIS\makensis.exe" |
        Where-Object { Test-Path $_ } | Select-Object -First 1
}
$nsis = Find-Nsis
if (-not $nsis) {
    Write-Host "Installing NSIS (the free tool that builds installers)..."
    winget install --id NSIS.NSIS -e --accept-source-agreements --accept-package-agreements
    $nsis = Find-Nsis
}
if (-not $nsis) { throw "Install NSIS from https://nsis.sourceforge.io then run this again." }

Write-Host "Building installer..."
& $nsis /V2 installer.nsi
if ($LASTEXITCODE -ne 0) { throw "The build failed." }
Write-Host "Done: SoundboardSetup.exe" -ForegroundColor Green
