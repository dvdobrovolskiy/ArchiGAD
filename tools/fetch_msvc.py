"""Extract the official v143 x64 compiler to vendor/, using installed VS catalog hashes.
Does not change Visual Studio, PATH, registry or system settings. Run with Python 3.10+.
"""
import hashlib
import json
from pathlib import Path
import urllib.request
import zipfile
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]


def main():
    catalogs = sorted(Path('C:/ProgramData/Microsoft/VisualStudio/Packages/_Instances').glob('*/catalog.json'), key=lambda p: p.stat().st_mtime, reverse=True)
    if not catalogs: raise RuntimeError('Install Visual Studio C++ tools first.')
    packages = json.loads(catalogs[0].read_text(encoding='utf-8-sig'))['packages']
    wanted = ["Microsoft.VC.14.44.17.14." + part for part in ('Tools.HostX64.TargetX64.base', 'Tools.HostX64.TargetX64.Res.base', 'CRT.Headers.base', 'CRT.x64.Desktop.base', 'CRT.x64.Store.base', 'CRT.Headers.Resources')]
    destination = ROOT / 'vendor/msvc'
    cache = ROOT / 'vendor/downloads'
    cache.mkdir(parents=True, exist_ok=True)
    for name in wanted:
        choices = [p for p in packages if p['id'].lower() == name.lower() and p.get('language', 'en-US').lower() == 'en-us']
        if not choices: raise RuntimeError('Missing official package in VS catalog: '+name)
        for payload in choices[0]['payloads']:
            if urlparse(payload['url']).hostname != 'download.visualstudio.microsoft.com': raise RuntimeError('Unexpected package origin')
            archive = cache / (name + '.vsix')
            if not archive.exists(): urllib.request.urlretrieve(payload['url'], archive)
            if hashlib.sha256(archive.read_bytes()).hexdigest().lower() != payload['sha256'].lower(): raise RuntimeError('Package checksum mismatch: '+name)
            with zipfile.ZipFile(archive) as z:
                for entry in z.infolist():
                    path = entry.filename.replace('\\', '/')
                    if not path.startswith('Contents/') or entry.is_dir(): continue
                    out = (destination / path[len('Contents/'):]).resolve()
                    if not out.is_relative_to(destination.resolve()): raise RuntimeError('Unsafe archive path')
                    out.parent.mkdir(parents=True, exist_ok=True)
                    data = z.read(entry)
                    if not out.exists() or out.read_bytes() != data: out.write_bytes(data)
            print('Verified and extracted '+name, flush=True)
    print('Portable compiler: '+str(destination))


if __name__ == '__main__': main()
