# PyInstaller recipe for the engine the Electron app starts in the background.
# Build with packaging/build-mac.sh or packaging/build-windows.ps1 (they build the interface first,
# so src/chief_of_staff/webui is included). Result: dist/engine/cos-engine(.exe) plus its files.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

HERE = Path(SPECPATH)
sys.path.insert(0, str(HERE.parent / "src"))
if not (HERE.parent / "src" / "chief_of_staff" / "webui" / "index.html").is_file():
    raise SystemExit("Build the interface first: npm --prefix frontend ci && npm --prefix frontend run build")

hidden = collect_submodules("chief_of_staff") + collect_submodules("keyring.backends")
datas = collect_data_files("chief_of_staff") + copy_metadata("chief-of-staff") + copy_metadata("keyring")
try:  # the optional Claude drafter
    hidden += collect_submodules("anthropic")
    datas += copy_metadata("anthropic")
except Exception:
    pass

a = Analysis([str(HERE / "desktop_main.py")], pathex=[str(HERE.parent / "src")], hiddenimports=hidden, datas=datas,
             excludes=["pytest", "_pytest", "pyflakes", "tkinter", "_tkinter"], noarchive=False)
pyz = PYZ(a.pure)
# A console program: the desktop app reads the link it prints. Electron starts it hidden, so no console window appears.
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="cos-engine", console=True, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="engine", upx=False)
