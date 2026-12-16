# Build with .desktop-venv/Scripts/pyinstaller distribution/Facto.spec
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_data_files
from PyInstaller.config import CONF

if (Path(CONF['distpath'])/'Facto'/'Donnees').exists():
    raise RuntimeError('Ce dossier contient des données utilisateur. Construire dans un dossier vide pour préserver Donnees/.')

root = Path(SPECPATH).parent
src = root/'facto'
datas, binaries, hiddenimports = [], [], []
for package in ('webview', 'pythonnet', 'clr_loader'):
    package_data, package_binaries, package_imports = collect_all(package)
    datas += package_data
    binaries += package_binaries
    hiddenimports += package_imports
datas += [(str(src/'static'),'static'), (str(src/'assets'),'assets')]
datas += [(str(src/'native'),'native')]
datas += collect_data_files('tzdata')
hiddenimports += ['remote']
a = Analysis([str(src/'desktop.py')], pathex=[str(src)], binaries=binaries,
    datas=datas, hiddenimports=hiddenimports,
    excludes=['PyQt5','PyQt6','PySide2','PySide6','cefpython3','gi','gtk','tkinter','webview.platforms.cef','webview.platforms.qt','webview.platforms.gtk','webview.platforms.cocoa','webview.platforms.android'],
    noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz,a.scripts,[],exclude_binaries=True,name='Facto',debug=False,
    bootloader_ignore_signals=False,strip=False,upx=False,console=False,
    icon=str(src/'assets'/'facto.ico'),version=str(root/'distribution'/'version-windows.txt'))
coll = COLLECT(exe,a.binaries,a.datas,strip=False,upx=False,name='Facto')
