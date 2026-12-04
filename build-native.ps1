param([UInt32]$DeveloperId = 1193553710, [UInt32]$LocalId = 1796389201)
$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$releaseVersion = (Get-Content -Raw -LiteralPath (Join-Path $projectRoot 'version.txt')).Trim()
$nativeConfig = Get-Content -Raw -LiteralPath (Join-Path $projectRoot 'native/config.json') | ConvertFrom-Json
if ($nativeConfig.version -ne $releaseVersion) { throw 'native/config.json must match version.txt.' }
$cmakeExe = (Get-Command cmake -ErrorAction SilentlyContinue).Source
if (-not $cmakeExe) {
    $cmakeExe = 'C:\Program Files\Microsoft Visual Studio\18\Community\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe'
}
if (-not (Test-Path -LiteralPath $cmakeExe)) { throw 'CMake and Visual Studio C++ build tools are required.' }
if (-not (Test-Path -LiteralPath "$projectRoot\vendor\devkit-30\Support\Inc\ACAPinc.h")) {
    throw 'Download the Graphisoft Windows DevKit 30.3000 into vendor/devkit-30; see README.'
}
if ($DeveloperId -eq 1193553710) { Write-Warning 'Building with the SDK DEMO developer ID. Licensed Archicad needs your own Graphisoft-issued DeveloperId and LocalId.' }
$identity = "'MDID' 32500 `"ArchiGAD Identifier`" {`n    $DeveloperId`n    $LocalId`n}`n"
[IO.File]::WriteAllText("$projectRoot\native\RFIX\Identity.grc", $identity)
New-Item -ItemType Directory -Force -Path "$projectRoot\dist" | Out-Null
if (Test-Path -LiteralPath "$projectRoot\vendor\msvc\VC\Tools\MSVC") {
    & python "$projectRoot\tools\build_portable.py"
    if ($LASTEXITCODE -ne 0) { throw 'Portable native build failed.' }
} else {
    & $cmakeExe -S "$projectRoot\native" -B "$projectRoot\build\v143" -G 'Visual Studio 18 2026' -A x64 -T v143
    if ($LASTEXITCODE -ne 0) { throw 'CMake configuration failed. Install v143 or run python tools/fetch_msvc.py.' }
    & $cmakeExe --build "$projectRoot\build\v143" --config Release --parallel 4
    if ($LASTEXITCODE -ne 0) { throw 'Native build failed.' }
    Copy-Item -LiteralPath "$projectRoot\build\v143\Release\ArchiGAD.apx" -Destination "$projectRoot\dist\ArchiGAD.apx"
}
@{version=$releaseVersion; archicad=30; developerId=$DeveloperId; localId=$LocalId; demoOnly=($DeveloperId -eq 1193553710)} | ConvertTo-Json | Set-Content "$projectRoot\dist\native-build.json" -Encoding utf8
Write-Host "Built $projectRoot\dist\ArchiGAD.apx"
