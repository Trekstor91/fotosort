# PyInstaller-Spezifikation – baut FotoSortierer für Windows (Ordner mit .exe) und macOS (.app).
# Aufruf aus dem Projektordner:  pyinstaller packaging/FotoSortierer.spec --noconfirm
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

ROOT = Path(SPECPATH).parent
exiftool_dir = ROOT / "packaging" / "exiftool"
datas = collect_data_files("pillow_heif")
if exiftool_dir.exists():
    datas.append((str(exiftool_dir), "exiftool"))
binaries = collect_dynamic_libs("pillow_heif")

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=["pillow_heif", "imagehash", "scipy.fftpack"],
    excludes=["tkinter", "matplotlib", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
              "PySide6.Qt3DCore", "PySide6.QtQuick", "PySide6.QtQml"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="FotoSortierer",
    console=False,
    icon=None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="FotoSortierer")

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="FotoSortierer.app",
        bundle_identifier="de.eigengebrauch.fotosortierer",
        info_plist={
            "CFBundleShortVersionString": "1.2.1",
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "11.0",
        },
    )
