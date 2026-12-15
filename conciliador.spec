# -*- mode: python ; coding: utf-8 -*-
# Fonte única do build (usada por build_exe.bat e pelo CI). upx=False: UPX infla falsos positivos de antivírus.
from PyInstaller.utils.hooks import collect_all, collect_submodules

datas = [('conciliador/assets', 'conciliador/assets')]
binaries = []
hiddenimports = []
# defusedxml: openpyxl so a usa se importavel (openpyxl.DEFUSEDXML); sem ela o app recusa XLSX. Pacote proprio inteiro, para pegar limites/leitura.
hiddenimports += collect_submodules('defusedxml') + collect_submodules('conciliador')
tmp_ret = collect_all('pdfplumber')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('pdfminer')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('pypdfium2')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('tkinterdnd2')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['run_gui.py'],
    pathex=[],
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
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='conciliador',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['conciliador/assets/icone.ico'],
)
