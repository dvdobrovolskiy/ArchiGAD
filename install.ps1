param([switch]$Launch, [int]$Port = 0, [string]$InstallRoot = "$env:APPDATA\ArchiGAD", [switch]$NoShortcuts)
$ErrorActionPreference = 'Stop'
$pythonExe = (& python -c 'import sys; print(sys.executable)').Trim()
if ($LASTEXITCODE -ne 0) { throw 'Python 3.10+ with Tk is required.' }
& $pythonExe -c 'import sys, tkinter; assert sys.version_info >= (3,10)'
if ($LASTEXITCODE -ne 0) { throw 'Python 3.10+ with Tk is required.' }
$installPath = [IO.Path]::GetFullPath($InstallRoot)
$appPath = Join-Path $installPath 'app'
New-Item -ItemType Directory -Force -Path $appPath | Out-Null
Copy-Item -LiteralPath "$PSScriptRoot\archigad" -Destination $appPath -Recurse -Force
Copy-Item -LiteralPath "$PSScriptRoot\LICENSE", "$PSScriptRoot\README.md" -Destination $appPath -Force
$launcher = @'
import logging
import os
import sys
from pathlib import Path
root = Path(__file__).resolve().parent
sys.path.insert(0, str(root))
os.chdir(root)
try:
    from archigad.__main__ import main
    main()
except Exception:
    # Do not write provider payloads, keys or conversations to startup logs.
    import tkinter.messagebox
    tkinter.messagebox.showerror("ArchiGAD", "ArchiGAD could not start. Run python -m archigad from the source folder for diagnostics.")
    raise
'@
[IO.File]::WriteAllText((Join-Path $appPath 'launch.pyw'), $launcher)
$nativePath = Join-Path $installPath 'Add-On'
if (Test-Path -LiteralPath "$PSScriptRoot\dist\ArchiGAD.apx") {
    New-Item -ItemType Directory -Force -Path $nativePath | Out-Null
    Copy-Item -LiteralPath "$PSScriptRoot\dist\ArchiGAD.apx", "$PSScriptRoot\dist\native-build.json" -Destination $nativePath -Force
}
$pythonwExe = Join-Path (Split-Path $pythonExe) 'pythonw.exe'
$shortcutPaths = @()
if (-not $NoShortcuts) {
    $shellObject = New-Object -ComObject WScript.Shell
    $shortcutPaths = @((Join-Path $installPath 'ArchiGAD.lnk'), (Join-Path ([Environment]::GetFolderPath('Programs')) 'ArchiGAD.lnk'), (Join-Path ([Environment]::GetFolderPath('Desktop')) 'ArchiGAD.lnk'))
    foreach ($shortcutPath in $shortcutPaths) {
        $shortcut = $shellObject.CreateShortcut($shortcutPath)
        $shortcut.TargetPath = $pythonwExe
        $shortcut.Arguments = '"' + (Join-Path $appPath 'launch.pyw') + '"'
        $shortcut.WorkingDirectory = $appPath
        $shortcut.Description = 'AI assistant for Archicad'
        $shortcut.Save()
    }
}
@{ version=(Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot 'version.txt')).Trim(); appPath=$appPath; nativePath=$nativePath; python=$pythonExe; shortcuts=$shortcutPaths } | ConvertTo-Json | Set-Content (Join-Path $installPath 'installation.json') -Encoding utf8
Write-Host "Installed ArchiGAD to $installPath. Existing settings, keys, memory and history were preserved."
if ($Launch) {
    $launchArguments = '"' + (Join-Path $appPath 'launch.pyw') + '"'
    if ($Port) { $launchArguments += " --port $Port" }
    Start-Process -FilePath $pythonwExe -ArgumentList $launchArguments -WorkingDirectory $appPath -WindowStyle Hidden
}
