param([string]$InstallRoot = "$env:APPDATA\ArchiGAD", [switch]$NoShortcuts)
$ErrorActionPreference = 'Stop'
$installPath = [IO.Path]::GetFullPath($InstallRoot).TrimEnd('\')
$manifestPath = Join-Path $installPath 'installation.json'
if (-not (Test-Path -LiteralPath $manifestPath)) { throw 'No ArchiGAD installation manifest found.' }
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
# Delete only the two known install-owned directories. User settings live alongside them.
foreach ($name in @('app', 'Add-On')) {
    $target = [IO.Path]::GetFullPath((Join-Path $installPath $name))
    if ((Split-Path $target -Parent) -ne $installPath) { throw 'Unsafe uninstall target.' }
    if (Test-Path -LiteralPath $target) {
        if ((Get-Item -LiteralPath $target).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Refusing to remove a linked directory.' }
        Remove-Item -LiteralPath $target -Recurse -Force
    }
}
if (-not $NoShortcuts) {
    $allowed = @((Join-Path $installPath 'ArchiGAD.lnk'), (Join-Path ([Environment]::GetFolderPath('Programs')) 'ArchiGAD.lnk'), (Join-Path ([Environment]::GetFolderPath('Desktop')) 'ArchiGAD.lnk'))
    foreach ($path in $manifest.shortcuts) { if ($path -in $allowed -and (Test-Path -LiteralPath $path)) { Remove-Item -LiteralPath $path -Force } }
}
Remove-Item -LiteralPath $manifestPath
Write-Host 'ArchiGAD removed. Settings, encrypted keys, notes, history and usage were preserved.'
