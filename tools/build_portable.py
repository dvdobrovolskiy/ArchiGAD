"""Build with the locally extracted v143 compiler and installed Windows SDK/CMake."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
vs = Path('C:/Program Files/Microsoft Visual Studio/18/Community')
cmake = Path(shutil.which('cmake') or vs / 'Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin/cmake.exe')
ninja = Path(shutil.which('ninja') or vs / 'Common7/IDE/CommonExtensions/Microsoft/CMake/Ninja/ninja.exe')
vc = sorted((root / 'vendor/msvc/VC/Tools/MSVC').glob('*'))[-1]
sdk = Path(os.environ.get('WindowsSdkDir') or 'C:/Program Files (x86)/Windows Kits/10')
sdkversions = sorted(p.name for p in (sdk / 'Include').glob('10.*') if (sdk / 'Lib' / p.name / 'um/x64/kernel32.lib').is_file())
if not sdkversions:
    raise SystemExit('Install the Windows SDK headers, x64 libraries and tools, or set WindowsSdkDir to their root.')
sdkversion = sdkversions[-1]
env = os.environ.copy()
env['PATH'] = ';'.join([str(vc/'bin/Hostx64/x64'), str(sdk/'bin'/sdkversion/'x64'), str(ninja.parent), env['PATH']])
env['INCLUDE'] = ';'.join(map(str, [vc/'include', sdk/'Include'/sdkversion/'ucrt', sdk/'Include'/sdkversion/'shared', sdk/'Include'/sdkversion/'um', sdk/'Include'/sdkversion/'winrt']))
env['LIB'] = ';'.join(map(str, [vc/'lib/x64', sdk/'Lib'/sdkversion/'ucrt/x64', sdk/'Lib'/sdkversion/'um/x64']))
build = root/'build/portable'
subprocess.run([str(cmake), '-S', str(root/'native'), '-B', str(build), '-G', 'Ninja',
    '-DCMAKE_BUILD_TYPE=Release', '-DCMAKE_C_COMPILER=cl', '-DCMAKE_CXX_COMPILER=cl',
    '-DPython3_EXECUTABLE='+sys.executable], env=env, check=True)
subprocess.run([str(cmake), '--build', str(build), '--parallel', '4'], env=env, check=True)
target = next(build.rglob('ArchiGAD.apx'))
(root/'dist').mkdir(exist_ok=True)
shutil.copy2(target, root/'dist/ArchiGAD.apx')
print('Built '+str(root/'dist/ArchiGAD.apx'))
