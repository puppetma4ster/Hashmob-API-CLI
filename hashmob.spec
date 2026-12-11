# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

datas = []  # Package data files bundled with the executable.
binaries = []  # Shared libraries and executable helpers to bundle.
hiddenimports = ['shellingham.posix', 'shellingham.nt']  # Runtime shell detection imports.
tmp_ret = collect_all('hashmob')  # Data, binaries, and imports to add for each package.
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('yaml')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('shellingham')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(  # Analyze the CLI entry point and collect its dependencies.
    ['src/hashmob/__main__.py'],
    pathex=['src'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)  # Archive of the collected pure-Python modules.

exe = EXE(  # Standalone console executable produced by PyInstaller.
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='hashmob',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
