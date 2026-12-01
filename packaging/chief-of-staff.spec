# PyInstaller recipe for the Chief of Staff desktop app.
# Build with packaging/build-mac.sh or packaging/build-windows.ps1 (they install PyInstaller first).
# Mac: dist/Chief of Staff.app   Windows: dist/ChiefOfStaff.exe (one file, no install needed)
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

HERE = Path(SPECPATH)
ICONS = HERE / "icons"
sys.path.insert(0, str(HERE.parent / "src"))
from importlib.metadata import version as _v  # noqa: E402
VERSION = _v("chief-of-staff")

hidden = collect_submodules("chief_of_staff") + collect_submodules("keyring.backends")
datas = collect_data_files("chief_of_staff") + copy_metadata("chief-of-staff") + copy_metadata("keyring")
try:  # the optional Claude drafter
    hidden += collect_submodules("anthropic")
    datas += copy_metadata("anthropic")
except Exception:
    pass

a = Analysis([str(HERE / "desktop_main.py")], pathex=[str(HERE.parent / "src")], hiddenimports=hidden, datas=datas,
             excludes=["pytest", "_pytest", "pyflakes"], noarchive=False)
pyz = PYZ(a.pure)

if sys.platform == "darwin":
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="ChiefOfStaff", console=False,
              argv_emulation=False, icon=str(ICONS / "icon.icns"))
    coll = COLLECT(exe, a.binaries, a.datas, name="ChiefOfStaff")
    app = BUNDLE(coll, name="Chief of Staff.app", icon=str(ICONS / "icon.icns"),
                 bundle_identifier="io.chiefofstaff.desktop", version=VERSION,
                 info_plist={"CFBundleShortVersionString": VERSION, "CFBundleVersion": VERSION,
                             "CFBundleDisplayName": "Chief of Staff", "LSMinimumSystemVersion": "11.0",
                             "NSHighResolutionCapable": True, "LSApplicationCategoryType": "public.app-category.productivity"})
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="ChiefOfStaff", console=False, upx=False,
              icon=str(ICONS / "icon.ico"), version=None)
