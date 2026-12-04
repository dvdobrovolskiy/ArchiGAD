"""Package the Windows companion and the matching Archicad bridge after build-native.ps1."""
from pathlib import Path
import json
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"


def archive(name, files):
    output = DIST / name
    with ZipFile(output, "w", ZIP_DEFLATED) as bundle:
        for path in sorted(files):
            bundle.write(path, path.relative_to(ROOT).as_posix())
    print(output)


if __name__ == "__main__":
    version = (ROOT / "version.txt").read_text().strip()
    manifest = json.loads((DIST / "native-build.json").read_text(encoding="utf-8-sig"))
    bridge = DIST / "ArchiGAD.apx"
    if manifest["version"] != version or not bridge.is_file():
        raise SystemExit("Build the matching native bridge with build-native.ps1 first.")
    files = [ROOT / f for f in ("install.ps1", "uninstall.ps1", "README.md", "LICENSE", "version.txt")]
    archive(f"ArchiGAD-{version}-Windows.zip", files + list((ROOT / "archigad").glob("*.py")))
    variant = "SDK-demo" if manifest["demoOnly"] else "native"
    archive(f"ArchiGAD-{version}-{variant}.zip", [bridge, DIST / "native-build.json", ROOT / "LICENSE"])
